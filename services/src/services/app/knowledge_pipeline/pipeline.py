"""Wave 1 CKR write pipeline.

This module intentionally stays on the `services` side of the seam and writes
through a plain SQLite connection, so `services` does not take a package
dependency on `knowledge-base`.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
import uuid

from services.app.knowledge.governance_status import effective_governance_status
from services.app.knowledge_pipeline.semantic_triage import (
    sanitize_candidate_primary_topic,
    sanitize_primary_topic,
    sanitize_triage_result_topics,
)
from services.app.knowledge_pipeline.schemas import TriageCandidate, TriageResult


def process_wave1_knowledge(
    *,
    conn: sqlite3.Connection,
    triage_result: TriageResult,
    source_refs: list[dict],
    lane: str = "shadow",
) -> dict:
    """Write Wave 1 CKR objects and minimal relations."""
    if triage_result.route not in {"knowledge", "review"}:
        return {
            "written_count": 0,
            "relation_count": 0,
            "shadow_only_count": 0,
            "object_ids_by_type": {},
        }

    created_ids: dict[str, str] = {}
    relation_count = 0
    shadow_only_count = 0
    normalized_lane = str(lane or "shadow").strip() or "shadow"
    object_columns = _knowledge_object_columns(conn)
    review_route = str(triage_result.route or "").strip() == "review"
    triage_result = sanitize_triage_result_topics(triage_result)
    global_primary_topic = sanitize_primary_topic(
        triage_result.primary_topic,
        candidates=list(triage_result.object_candidates or []),
    )

    for candidate in triage_result.object_candidates:
        status = normalized_lane
        primary_topic = (
            sanitize_candidate_primary_topic(candidate, fallback_topic=global_primary_topic)
            or _extract_primary_topic(candidate)
        )
        if candidate.object_type == "claim" and _is_orphan_claim(
            candidate=candidate,
            primary_topic=primary_topic,
            source_refs=source_refs,
            existing_ids=created_ids,
        ):
            shadow_only_count += 1
            status = "shadow"

        object_id = _insert_knowledge_object(
            conn,
            candidate=candidate,
            primary_topic=primary_topic,
            source_refs=source_refs,
            status=status,
            review_route=review_route,
            object_columns=object_columns,
        )
        created_ids[candidate.object_type] = object_id

    topic_id = created_ids.get("topic")
    event_id = created_ids.get("event")
    claim_id = created_ids.get("claim")
    procedure_id = created_ids.get("procedure")

    if event_id and topic_id:
        _insert_relation(conn, subject_id=event_id, relation_type="belongs_to", object_id=topic_id)
        relation_count += 1
    if claim_id and event_id:
        _insert_relation(conn, subject_id=claim_id, relation_type="derived_from", object_id=event_id)
        relation_count += 1
    if claim_id and topic_id:
        _insert_relation(conn, subject_id=claim_id, relation_type="about", object_id=topic_id)
        relation_count += 1
    if procedure_id and event_id:
        _insert_relation(conn, subject_id=procedure_id, relation_type="derived_from", object_id=event_id)
        relation_count += 1

    conn.commit()
    return {
        "written_count": len(created_ids),
        "relation_count": relation_count,
        "shadow_only_count": shadow_only_count,
        "object_ids_by_type": created_ids,
    }


def _insert_knowledge_object(
    conn: sqlite3.Connection,
    *,
    candidate: TriageCandidate,
    primary_topic: str | None,
    source_refs: list[dict],
    status: str,
    review_route: bool,
    object_columns: set[str],
) -> str:
    object_id = _stable_knowledge_object_id(
        candidate=candidate,
        primary_topic=primary_topic,
        source_refs=source_refs,
    )
    now = datetime.now(UTC).isoformat()
    select_columns = ["authority_level", "status"]
    if "governance_status" in object_columns:
        select_columns.append("governance_status")
    existing_row = conn.execute(
        f"SELECT {', '.join(select_columns)} FROM knowledge_objects WHERE id = ?",
        (object_id,),
    ).fetchone()
    authority_level = "compiled"
    effective_status = _normalize_legacy_status(status)
    resolved_governance_status = effective_governance_status(
        {},
        legacy_status=effective_status,
        authority_level=authority_level,
    )
    if review_route:
        resolved_governance_status = "under_review"
    if existing_row is not None:
        if str(existing_row["authority_level"] or "").strip() == "formal":
            authority_level = "formal"
        existing_governance_status = (
            str(existing_row["governance_status"] or "").strip()
            if "governance_status" in object_columns
            else ""
        )
        if existing_governance_status in {"promoted", "rejected"}:
            resolved_governance_status = existing_governance_status
            effective_status = _governance_to_legacy_status(existing_governance_status)
        elif str(existing_row["status"] or "").strip() in {"promoted", "rejected"}:
            effective_status = str(existing_row["status"] or "").strip()
            resolved_governance_status = effective_governance_status(
                {},
                legacy_status=effective_status,
                authority_level=authority_level,
            )
        elif review_route:
            resolved_governance_status = "under_review"
    insert_columns = [
        "id",
        "object_type",
        "title",
        "canonical_text",
        "authority_level",
        "confidence",
        "primary_topic",
        "facets_json",
        "source_refs_json",
        "status",
    ]
    insert_values: list[object] = [
        object_id,
        candidate.object_type,
        candidate.title,
        candidate.canonical_text,
        authority_level,
        candidate.confidence,
        str(primary_topic or "").strip(),
        json.dumps(dict(candidate.facets or {}), ensure_ascii=False, sort_keys=True),
        json.dumps(list(source_refs or []), ensure_ascii=False, sort_keys=True),
        effective_status,
    ]
    update_clauses = [
        "title = excluded.title",
        "canonical_text = excluded.canonical_text",
        "authority_level = excluded.authority_level",
        "confidence = excluded.confidence",
        "primary_topic = excluded.primary_topic",
        "facets_json = excluded.facets_json",
        "source_refs_json = excluded.source_refs_json",
        "status = excluded.status",
    ]
    if "processing_status" in object_columns:
        insert_columns.append("processing_status")
        insert_values.append("written")
        update_clauses.append("processing_status = excluded.processing_status")
    if "governance_status" in object_columns:
        insert_columns.append("governance_status")
        insert_values.append(resolved_governance_status)
        update_clauses.append("governance_status = excluded.governance_status")
    if "index_sync_status" in object_columns:
        insert_columns.append("index_sync_status")
        insert_values.append("pending")
        update_clauses.append("index_sync_status = excluded.index_sync_status")
    insert_columns.extend(["created_at", "updated_at"])
    insert_values.extend([now, now])
    placeholders = ", ".join("?" for _ in insert_columns)
    conn.execute(
        f"""
        INSERT INTO knowledge_objects (
            {", ".join(insert_columns)}
        )
        VALUES ({placeholders})
        ON CONFLICT(id) DO UPDATE SET
            {", ".join(update_clauses)},
            updated_at = excluded.updated_at
        """,
        insert_values,
    )
    return object_id


def _insert_relation(
    conn: sqlite3.Connection,
    *,
    subject_id: str,
    relation_type: str,
    object_id: str,
) -> None:
    relation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{subject_id}|{relation_type}|{object_id}"))
    conn.execute(
        """
        INSERT INTO knowledge_relations (
            id, subject_id, relation_type, object_id, created_at
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (
            relation_id,
            subject_id,
            relation_type,
            object_id,
            datetime.now(UTC).isoformat(),
        ),
    )


def _extract_primary_topic(candidate: TriageCandidate) -> str | None:
    topics = candidate.facets.get("topics") if isinstance(candidate.facets, dict) else None
    if isinstance(topics, list) and topics:
        return str(topics[0]).strip() or None
    return None


def _is_orphan_claim(
    *,
    candidate: TriageCandidate,
    primary_topic: str | None,
    source_refs: list[dict],
    existing_ids: dict[str, str],
) -> bool:
    if candidate.object_type != "claim":
        return False
    if existing_ids.get("event"):
        return False
    if str(primary_topic or "").strip():
        return False
    if source_refs:
        return False
    facets = dict(candidate.facets or {})
    topics = facets.get("topics") or []
    if isinstance(topics, list) and any(str(topic).strip() for topic in topics):
        return False
    return True


def _stable_knowledge_object_id(
    *,
    candidate: TriageCandidate,
    primary_topic: str | None,
    source_refs: list[dict],
) -> str:
    source_bits = []
    for item in list(source_refs or []):
        if not isinstance(item, dict):
            continue
        source_bits.append(
            "|".join(
                [
                    str(item.get("document_id", "") or "").strip(),
                    str(item.get("run_id", "") or "").strip(),
                    str(item.get("source_type", "") or "").strip(),
                ]
            )
        )
    stable_key = "::".join(
        [
            str(candidate.object_type or "").strip(),
            str(primary_topic or "").strip(),
            str(candidate.title or "").strip(),
            str(candidate.canonical_text or "").strip(),
            "||".join(sorted(source_bits)),
        ]
    )
    return str(uuid.uuid5(uuid.NAMESPACE_URL, stable_key))


def _normalize_legacy_status(status: str) -> str:
    normalized = str(status or "").strip()
    return normalized or "shadow"

def _governance_to_legacy_status(governance_status: str) -> str:
    normalized = str(governance_status or "").strip()
    return {
        "candidate": "review_pending",
        "under_review": "review_pending",
        "held": "shadow",
        "promoted": "promoted",
        "rejected": "rejected",
    }.get(normalized, "shadow")


def _knowledge_object_columns(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("PRAGMA table_info(knowledge_objects)").fetchall()
    return {
        str(row["name"] if isinstance(row, sqlite3.Row) else row[1]).strip()
        for row in rows
    }
