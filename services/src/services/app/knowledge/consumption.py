"""Deterministic knowledge-layer consumption contracts.

These builders keep CKR as the source of truth and expose structured material
packs for agents/skills without generating narrative drafts or mutating CKR.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import json
from pathlib import Path
import sqlite3
from typing import Any

from services.app.knowledge.feedback_lane import list_feedback, record_feedback
from services.app.knowledge.frontdoor import build_knowledge_maintenance_candidates_bundle
from services.app.knowledge.governance_status import effective_governance_status
from services.app.knowledge.review_stats import build_knowledge_review_stats, empty_knowledge_review_stats
from services.knowledge.runtime import open_existing_knowledge_db
from services.knowledge.store_api import list_knowledge_object_lightweight


KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME = "knowledge_context_pack_v1"
KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME = "knowledge_object_decision_card_v1"
KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME = "knowledge_learning_pack_v1"
KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME = "knowledge_governance_attention_pack_v1"
KNOWLEDGE_FEEDBACK_CONTRACT_NAME = "knowledge_feedback_v1"
PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME = "preview_knowledge_governance_decisions_v1"
INSPECT_KNOWLEDGE_FEEDBACK_RECEIPTS_CONTRACT_NAME = "inspect_knowledge_feedback_receipts_v1"
KNOWLEDGE_OBJECT_LIST_CONTRACT_NAME = "knowledge_object_list_v1"

DEFAULT_CONTEXT_LIMIT = 8
DEFAULT_LEARNING_LIMIT = 12
DEFAULT_GOVERNANCE_LIMIT = 8

_CONTRADICTION_RELATIONS = {"contradicts", "conflicts_with", "disputes"}
_UPDATE_RELATIONS = {"updates", "supersedes", "replaces"}


def build_knowledge_context_pack(
    *,
    runtime_config: dict | None,
    query: str = "",
    topic: str = "",
    use_case: str = "",
    limit: int = DEFAULT_CONTEXT_LIMIT,
    authority_floor: str = "",
    include_raw: bool = False,
    freshness_window: str = "",
    now: datetime | None = None,
    vector_search_handler=None,
) -> dict:
    """Return a structured CKR context pack for writing/research skills."""

    current = _now(now)
    normalized_query = str(query or "").strip()
    normalized_topic = str(topic or "").strip()
    normalized_use_case = str(use_case or "").strip()
    normalized_limit = _positive_int(limit, DEFAULT_CONTEXT_LIMIT)
    db_path = _resolve_knowledge_db_path(runtime_config)
    base_payload = {
        "contract_name": KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
        "query": normalized_query,
        "topic": normalized_topic,
        "use_case": normalized_use_case,
        "generated_at": current.isoformat(),
    }
    if not any([normalized_query, normalized_topic, normalized_use_case]):
        return {
            "status": "missing_input",
            "reason": "query_or_topic_or_use_case_required",
            **base_payload,
            **_empty_context_pack_body(vector_status={"status": "not_requested"}),
        }
    if not _db_exists(db_path):
        return {
            "status": "degraded",
            "reason": "knowledge_base_not_initialized",
            **base_payload,
            **_empty_context_pack_body(vector_status={"status": "unavailable", "reason": "knowledge_base_not_initialized"}),
        }

    vector_result = _run_vector_search(
        runtime_config=runtime_config,
        query=normalized_query or normalized_topic or normalized_use_case,
        limit=normalized_limit,
        vector_search_handler=vector_search_handler,
    )
    try:
        with _open_db(db_path) as conn:
            rows = _search_knowledge_objects(
                conn,
                query=normalized_query,
                topic=normalized_topic,
                use_case=normalized_use_case,
                limit=normalized_limit,
                authority_floor=authority_floor,
                freshness_window=freshness_window,
                now=current,
            )
            document_map = _load_documents_for_objects(conn, rows)
            views = _load_registered_views(conn, limit=50)
            relations = _load_relations_for_objects(conn, [str(row["id"]) for row in rows])
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "reason": "knowledge_schema_not_ready",
            **base_payload,
            **_empty_context_pack_body(vector_status=vector_result["vector_status"]),
        }

    context_items = [
        _build_context_item(
            row,
            views=views,
            document_map=document_map,
            include_raw=include_raw,
        )
        for row in rows
    ]
    evidence_items = [
        item
        for item in context_items
        if item["object_type"] in {"claim", "procedure"}
        or item["authority_level"] in {"formal", "promoted"}
        or item["governance_status"] == "promoted"
    ]
    background_items = [
        item
        for item in context_items
        if item["object_type"] in {"topic", "event", "note"}
        and item not in evidence_items
    ]
    counterpoints = _build_counterpoints(relations=relations, context_items=context_items)
    source_basis = _build_source_basis(context_items, vector_result=vector_result)
    return {
        "status": "ok",
        **base_payload,
        "context_items": context_items,
        "evidence_items": evidence_items,
        "background_items": background_items,
        "counterpoints": counterpoints,
        "open_questions": _build_open_questions(context_items=context_items, counterpoints=counterpoints),
        "source_basis": source_basis,
        "trust_summary": _build_trust_summary(context_items=context_items, vector_status=vector_result["vector_status"]),
        "wiki_refs": _build_wiki_refs_for_context(context_items=context_items, views=views),
        "vector_status": vector_result["vector_status"],
        "suggested_next_actions": _build_context_next_actions(context_items=context_items, vector_status=vector_result["vector_status"]),
    }


def build_knowledge_object_decision_card(
    *,
    runtime_config: dict | None,
    knowledge_id: str,
    now: datetime | None = None,
) -> dict:
    """Return a preview-only decision card for a single CKR object."""

    current = _now(now)
    normalized_id = str(knowledge_id or "").strip()
    base_payload = {
        "contract_name": KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
        "knowledge_id": normalized_id,
    }
    if not normalized_id:
        return {"status": "missing_input", "reason": "knowledge_id_required", **base_payload}
    db_path = _resolve_knowledge_db_path(runtime_config)
    if not _db_exists(db_path):
        return {"status": "degraded", "reason": "knowledge_base_not_initialized", **base_payload}
    try:
        with _open_db(db_path) as conn:
            row = _get_knowledge_object_row(conn, normalized_id)
            if row is None:
                return {"status": "not_found", "reason": "knowledge_object_not_found", **base_payload}
            views = _load_registered_views(conn, limit=80)
            document_map = _load_documents_for_objects(conn, [row])
            relations = _load_relations_for_objects(conn, [normalized_id], enrich=True)
            feedback_items = _list_feedback(conn, knowledge_id=normalized_id, limit=20)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {"status": "degraded", "reason": "knowledge_schema_not_ready", **base_payload}

    item = _row_to_object(row)
    source_refs = _normalize_source_refs(item.get("source_refs"))
    wiki_status = _derive_wiki_status(item, views)
    index_status = _derive_index_status(item)
    feedback_summary = _build_feedback_summary(feedback_items)
    trust = _build_object_trust_explanation(
        item,
        feedback_summary=feedback_summary,
        index_status=index_status,
        wiki_status=wiki_status,
    )
    return {
        "status": "ok",
        **base_payload,
        "title": str(item.get("title") or ""),
        "object_type": str(item.get("object_type") or ""),
        "canonical_text": str(item.get("canonical_text") or ""),
        "authority_level": str(item.get("authority_level") or ""),
        "governance_status": effective_governance_status(item),
        "confidence": str(item.get("confidence") or ""),
        "source_refs": source_refs,
        "relations": relations,
        "feedback_summary": feedback_summary,
        "index_status": index_status,
        "wiki_status": wiki_status,
        "trust_explanation": trust,
        "usage_recommendation": _build_usage_recommendation(item, trust),
        "safe_actions": _build_object_safe_actions(item, generated_at=current.isoformat()),
        "source_basis": _build_object_source_basis(item, document_map=document_map),
    }


def build_knowledge_learning_pack(
    *,
    runtime_config: dict | None,
    topic: str,
    limit: int = DEFAULT_LEARNING_LIMIT,
    min_authority: str = "",
    now: datetime | None = None,
) -> dict:
    """Return a structured learning path for a topic."""

    current = _now(now)
    normalized_topic = str(topic or "").strip()
    normalized_limit = _positive_int(limit, DEFAULT_LEARNING_LIMIT)
    base_payload = {
        "contract_name": KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
        "topic": normalized_topic,
        "generated_at": current.isoformat(),
    }
    if not normalized_topic:
        return {"status": "missing_input", "reason": "topic_required", **base_payload, **_empty_learning_pack_body()}
    db_path = _resolve_knowledge_db_path(runtime_config)
    if not _db_exists(db_path):
        return {"status": "degraded", "reason": "knowledge_base_not_initialized", **base_payload, **_empty_learning_pack_body()}
    try:
        with _open_db(db_path) as conn:
            rows = _search_knowledge_objects(
                conn,
                query="",
                topic=normalized_topic,
                use_case="learning",
                limit=normalized_limit,
                authority_floor=min_authority,
                freshness_window="",
                now=current,
                include_rejected_governance=True,
            )
            views = _load_registered_views(conn, limit=80)
            relations = _load_relations_for_objects(conn, [str(row["id"]) for row in rows], enrich=True)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {"status": "degraded", "reason": "knowledge_schema_not_ready", **base_payload, **_empty_learning_pack_body()}

    items = [_build_learning_item(row, views=views) for row in rows]
    contradictions = [
        relation
        for relation in relations
        if str(relation.get("relation_type") or "") in _CONTRADICTION_RELATIONS
    ]
    recommended_views = _views_for_topic(views, normalized_topic)
    consumable_items = [item for item in items if item["governance_status"] != "rejected"]
    return {
        "status": "ok",
        **base_payload,
        "core_claims": [item for item in consumable_items if item["object_type"] == "claim"],
        "procedures": [item for item in consumable_items if item["object_type"] == "procedure"],
        "events": [item for item in consumable_items if item["object_type"] == "event"],
        "related_topics": [item for item in consumable_items if item["object_type"] == "topic"],
        "contradictions": contradictions,
        "outdated_or_weak_items": _build_outdated_or_weak_items(items),
        "recommended_views": [_build_view_ref(view) for view in recommended_views],
        "wiki_targets": _build_wiki_targets(topic=normalized_topic, views=recommended_views),
        "study_order": _build_study_order(items=consumable_items, views=recommended_views),
        "open_questions": _build_learning_open_questions(items=consumable_items, contradictions=contradictions),
    }


def build_knowledge_governance_attention_pack(
    *,
    runtime_config: dict | None,
    limit: int = DEFAULT_GOVERNANCE_LIMIT,
    now: datetime | None = None,
) -> dict:
    """Return a read-only maintenance attention queue for CKR governance."""

    current = _now(now)
    maintenance = build_knowledge_maintenance_candidates_bundle(
        runtime_config=dict(runtime_config or {}),
        limit=_positive_int(limit, DEFAULT_GOVERNANCE_LIMIT),
        now=current,
    )
    index_health = dict(maintenance.get("index_health") or {})
    wiki_health = dict(maintenance.get("wiki_health") or {})
    search_health = dict(maintenance.get("search_health") or {})
    processing_backlog = dict(maintenance.get("processing_backlog") or {})
    review_stats = _load_review_queue_stats(runtime_config=dict(runtime_config or {}), now=current)
    promote_candidates = list(maintenance.get("promotable_candidates") or [])
    return {
        "status": maintenance.get("status", "degraded"),
        "contract_name": KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
        "surface": "knowledge_governance_attention",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "promote_candidates": promote_candidates,
        "review_queue_summary": {
            "under_review_total": int(review_stats.get("review_under_review_total") or 0),
            "candidate_total": int(review_stats.get("review_candidate_total") or 0),
            "visible_promote_candidate_count": len(promote_candidates),
            "promote_candidates_are_recommendations_only": True,
            "suggested_tool": "knowledge_review_queue_list",
        },
        "hold_candidates": list(maintenance.get("hold_candidates") or []),
        "merge_candidates_hint": dict(
            maintenance.get("ckr_merge_candidates")
            or {
                "status": "hint",
                "tool_name": "ckr_merge_health_check",
            }
        ),
        "source_repair_items": _build_source_repair_items(maintenance),
        "index_repair_items": _build_index_repair_items(index_health=index_health, maintenance=maintenance),
        "wiki_refresh_items": _build_wiki_refresh_items(wiki_health=wiki_health),
        "backlog_health": {
            "processing_backlog": processing_backlog,
            "index_health": index_health,
            "wiki_health": wiki_health,
            "search_health": search_health,
        },
        "recommended_actions": _governance_attention_actions(maintenance),
    }


def _load_review_queue_stats(*, runtime_config: dict | None, now: datetime) -> dict[str, Any]:
    db_path = _resolve_knowledge_db_path(runtime_config)
    if not _db_exists(db_path):
        return empty_knowledge_review_stats(now=now)
    try:
        with _open_db(db_path) as conn:
            return build_knowledge_review_stats(conn, now=now)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
    return empty_knowledge_review_stats(now=now)


def record_knowledge_feedback_contract(
    *,
    runtime_config: dict | None,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str = "",
    reason: str = "",
    request_id: str = "",
    actor: str = "",
    now: datetime | None = None,
) -> dict:
    """Append one CKR feedback receipt without changing CKR ranking/content."""

    current = _now(now)
    normalized_id = str(knowledge_id or "").strip()
    normalized_feedback_type = str(feedback_type or "").strip()
    normalized_text = str(feedback_text or reason or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_actor = str(actor or "").strip()
    base_payload = {
        "contract_name": KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
        "risk_tier": "L1",
        "tool_access": "append_only_write",
        "knowledge_id": normalized_id,
        "feedback_type": normalized_feedback_type,
        "request_id": normalized_request_id,
        "actor": normalized_actor,
    }
    if not normalized_id:
        return {"status": "invalid_input", "reason": "knowledge_id_required", "receipt": {}, **base_payload}
    if not normalized_feedback_type:
        return {"status": "invalid_input", "reason": "feedback_type_required", "receipt": {}, **base_payload}
    if not normalized_text:
        return {"status": "invalid_input", "reason": "feedback_text_required", "receipt": {}, **base_payload}
    if not normalized_request_id:
        return {"status": "invalid_input", "reason": "request_id_required", "receipt": {}, **base_payload}
    if not normalized_actor:
        return {"status": "invalid_input", "reason": "actor_required", "receipt": {}, **base_payload}
    db_path = _resolve_knowledge_db_path(runtime_config)
    existing_feedback = _find_knowledge_feedback_by_request_id(db_path, normalized_request_id)
    if existing_feedback:
        if _knowledge_feedback_matches(
            existing_feedback,
            knowledge_id=normalized_id,
            feedback_type=normalized_feedback_type,
            feedback_text=normalized_text,
            actor=normalized_actor,
        ):
            return {
                "status": "ok",
                **base_payload,
                "feedback_text": normalized_text,
                "idempotent_replay": True,
                "receipt": _knowledge_feedback_receipt_from_row(
                    existing_feedback,
                    request_id=normalized_request_id,
                ),
            }
        return {
            "status": "conflict",
            "reason": "request_id_conflict",
            **base_payload,
            "feedback_text": normalized_text,
            "existing_receipt_id": str(existing_feedback.get("id") or ""),
            "conflict_fields": _knowledge_feedback_conflict_fields(
                existing_feedback,
                knowledge_id=normalized_id,
                feedback_type=normalized_feedback_type,
                feedback_text=normalized_text,
                actor=normalized_actor,
            ),
            "receipt": {},
        }
    try:
        result = record_feedback(
            db_path,
            knowledge_id=normalized_id,
            feedback_type=normalized_feedback_type,
            feedback_text=normalized_text,
            created_by=normalized_actor,
            source_run_id=normalized_request_id,
            now=current,
        )
    except ValueError as exc:
        return {"status": "invalid_input", "reason": str(exc), "receipt": {}, **base_payload}
    if result.get("status") != "ok":
        return {**base_payload, **result, "receipt": {}}
    feedback = dict(result.get("feedback") or {})
    receipt = {
        "receipt_id": str(result.get("feedback_id") or feedback.get("id") or ""),
        "request_id": normalized_request_id,
        "knowledge_id": normalized_id,
        "feedback_type": normalized_feedback_type,
        "feedback_text": normalized_text,
        "actor": normalized_actor,
        "created_at": str(feedback.get("created_at") or result.get("recorded_at") or current.isoformat()),
        "effect": {
            "ranking_changed": False,
            "governance_status_changed": False,
            "ckr_content_changed": False,
            "append_only": True,
        },
    }
    return {
        "status": "ok",
        **base_payload,
        "feedback_text": normalized_text,
        "idempotent_replay": False,
        "receipt": receipt,
    }


def inspect_knowledge_feedback_receipts_contract(
    *,
    runtime_config: dict | None,
    request_id: str = "",
    knowledge_id: str = "",
    limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """Read CKR feedback receipts without modifying any state."""
    current = _now(now)
    normalized_request_id = str(request_id or "").strip()
    normalized_knowledge_id = str(knowledge_id or "").strip()
    normalized_limit = _positive_int(limit, 20)
    db_path = _resolve_knowledge_db_path(runtime_config)
    if not _db_exists(db_path):
        return {
            "status": "degraded",
            "reason": "knowledge_base_not_initialized",
            "count": 0,
            "items": [],
        }
    try:
        result = list_feedback(
            db_path,
            knowledge_id=normalized_knowledge_id,
            limit=normalized_limit,
            request_id=normalized_request_id,
            now=current,
        )
    except Exception:
        return {"status": "error", "reason": "knowledge_feedback_query_failed", "count": 0, "items": []}
    if result.get("status") != "ok":
        return {"status": "degraded", "reason": result.get("reason", "unknown"), "count": 0, "items": []}
    raw_items = result.get("items") or []
    feedback_effect = {
        "ranking_changed": False,
        "governance_status_changed": False,
        "ckr_content_changed": False,
        "append_only": True,
    }
    items = []
    for row in raw_items:
        items.append({
            "receipt_id": str(row.get("id") or ""),
            "request_id": str(row.get("source_run_id") or ""),
            "knowledge_id": str(row.get("knowledge_id") or ""),
            "feedback_type": str(row.get("feedback_type") or ""),
            "feedback_text": str(row.get("feedback_text") or ""),
            "actor": str(row.get("created_by") or ""),
            "created_at": str(row.get("created_at") or ""),
            "effect": feedback_effect,
        })
    return {"status": "ok", "count": len(items), "items": items}


def build_knowledge_object_list(
    *,
    runtime_config: dict | None,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
    authority_filter: str = "",
    updated_before: str = "",
    updated_after: str = "",
    timezone: str = "Asia/Shanghai",
    limit: int = 100,
    offset: int = 0,
    now: datetime | None = None,
) -> dict:
    """Return a lightweight paginated list of knowledge objects for browsing."""
    current = _now(now)
    db_path = _resolve_knowledge_db_path(runtime_config)
    normalized_limit = max(int(limit or 100), 1)
    normalized_offset = max(int(offset or 0), 0)
    normalized_timezone = str(timezone or "Asia/Shanghai").strip()
    normalized_updated_before = _normalize_time_bound(updated_before, timezone_name=normalized_timezone)
    normalized_updated_after = _normalize_time_bound(updated_after, timezone_name=normalized_timezone)
    if not _db_exists(db_path):
        return {
            "status": "degraded",
            "reason": "knowledge_base_not_initialized",
            "generated_at": current.isoformat(),
            "total_count": 0,
            "limit": normalized_limit,
            "offset": normalized_offset,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }
    try:
        with _open_db(db_path) as conn:
            items = list_knowledge_object_lightweight(
                conn,
                topic_filter=str(topic_filter or "").strip(),
                object_type_filter=str(object_type_filter or "").strip(),
                governance_status_filter=str(governance_status_filter or "").strip(),
                authority_filter=str(authority_filter or "").strip(),
                updated_before=normalized_updated_before,
                updated_after=normalized_updated_after,
                limit=normalized_limit + 1,
                offset=normalized_offset,
            )
    except Exception:
        return {
            "status": "error",
            "reason": "knowledge_object_list_query_failed",
            "generated_at": current.isoformat(),
            "total_count": 0,
            "limit": normalized_limit,
            "offset": normalized_offset,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }
    has_more = len(items) > normalized_limit
    if has_more:
        items = items[:normalized_limit]
    next_offset = normalized_offset + len(items) if has_more else None
    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "total_count": len(items),
        "limit": normalized_limit,
        "offset": normalized_offset,
        "next_offset": next_offset,
        "has_more": has_more,
        "filters": {
            "updated_before": normalized_updated_before,
            "updated_after": normalized_updated_after,
            "timezone": normalized_timezone,
            "timezone_applied": _timezone_applied(updated_before, timezone_name=normalized_timezone)
            or _timezone_applied(updated_after, timezone_name=normalized_timezone),
        },
        "items": items,
    }


def _find_knowledge_feedback_by_request_id(db_path: str, request_id: str) -> dict[str, Any] | None:
    path = Path(str(db_path or "")).expanduser()
    if not path.exists():
        return None
    with _open_db(str(path)) as conn:
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_feedback'"
        ).fetchone()
        if table is None:
            return None
        row = conn.execute(
            """
            SELECT *
            FROM knowledge_feedback
            WHERE source_run_id = ?
            ORDER BY created_at ASC, id ASC
            LIMIT 1
            """,
            (request_id,),
        ).fetchone()
    return dict(row) if row else None


def _knowledge_feedback_matches(
    row: dict[str, Any],
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    actor: str,
) -> bool:
    expected = {
        "knowledge_id": knowledge_id,
        "feedback_type": feedback_type,
        "feedback_text": feedback_text,
        "created_by": actor,
    }
    return all(str(row.get(key) or "") == value for key, value in expected.items())


def _knowledge_feedback_conflict_fields(
    row: dict[str, Any],
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    actor: str,
) -> list[str]:
    expected = {
        "knowledge_id": knowledge_id,
        "feedback_type": feedback_type,
        "feedback_text": feedback_text,
        "created_by": actor,
    }
    return [key for key, value in expected.items() if str(row.get(key) or "") != value]


def _knowledge_feedback_receipt_from_row(row: dict[str, Any], *, request_id: str) -> dict[str, Any]:
    return {
        "receipt_id": str(row.get("id") or ""),
        "request_id": request_id,
        "knowledge_id": str(row.get("knowledge_id") or ""),
        "feedback_type": str(row.get("feedback_type") or ""),
        "feedback_text": str(row.get("feedback_text") or ""),
        "actor": str(row.get("created_by") or ""),
        "created_at": str(row.get("created_at") or ""),
        "effect": {
            "ranking_changed": False,
            "governance_status_changed": False,
            "ckr_content_changed": False,
            "append_only": True,
        },
    }


def _empty_context_pack_body(*, vector_status: dict) -> dict:
    return {
        "context_items": [],
        "evidence_items": [],
        "background_items": [],
        "counterpoints": [],
        "open_questions": [],
        "source_basis": {"source_ref_count": 0, "document_ids": [], "provenance": [], "vector_result_count": 0},
        "trust_summary": {
            "level": "unknown",
            "authority_distribution": {},
            "governance_distribution": {},
            "risk_flags": ["no_ckr_context"],
        },
        "wiki_refs": [],
        "vector_status": vector_status,
        "suggested_next_actions": [],
    }


def _empty_learning_pack_body() -> dict:
    return {
        "core_claims": [],
        "procedures": [],
        "events": [],
        "related_topics": [],
        "contradictions": [],
        "outdated_or_weak_items": [],
        "recommended_views": [],
        "wiki_targets": [],
        "study_order": [],
        "open_questions": [],
    }


def _resolve_knowledge_db_path(runtime_config: dict | None) -> str:
    knowledge_base_config = dict((runtime_config or {}).get("knowledge_base", {}) or {})
    return str(knowledge_base_config.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db").strip()


def _db_exists(db_path: str) -> bool:
    return bool(str(db_path or "").strip()) and Path(str(db_path)).expanduser().exists()


def _open_db(db_path: str) -> sqlite3.Connection:
    return open_existing_knowledge_db(db_path)


def _now(now: datetime | None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.replace(microsecond=0)


def _positive_int(value: int, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(parsed, 1)


def _normalize_limit(value: int, default: int = DEFAULT_CONTEXT_LIMIT) -> int:
    return min(_positive_int(value, default), 50)


def _authority_rank(authority_level: str) -> int:
    return {
        "raw": 1,
        "compiled": 2,
        "formal": 3,
        "promoted": 3,
    }.get(str(authority_level or "").strip(), 0)


def _freshness_cutoff(value: str, *, now: datetime) -> datetime | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    try:
        if normalized.endswith("d"):
            return now - timedelta(days=int(normalized[:-1]))
        if normalized.endswith("h"):
            return now - timedelta(hours=int(normalized[:-1]))
        parsed = datetime.fromisoformat(normalized.replace("z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _normalize_time_bound(raw_value: str, *, timezone_name: str) -> str:
    text = str(raw_value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        if not timezone_name:
            return text
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
        except ZoneInfoNotFoundError:
            parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _timezone_applied(raw_value: str, *, timezone_name: str) -> bool:
    text = str(raw_value or "").strip()
    if not text or not timezone_name:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is None


def _parse_dt(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _search_knowledge_objects(
    conn: sqlite3.Connection,
    *,
    query: str,
    topic: str,
    use_case: str,
    limit: int,
    authority_floor: str,
    freshness_window: str,
    now: datetime,
    include_rejected_governance: bool = False,
) -> list[dict]:
    normalized_limit = _normalize_limit(limit)
    clauses = ["COALESCE(status, '') != 'rejected'"]
    params: list[Any] = []
    floor_rank = _authority_rank(authority_floor)
    cutoff = _freshness_cutoff(freshness_window, now=now)
    if not include_rejected_governance:
        clauses.append("COALESCE(governance_status, '') != 'rejected'")
    if floor_rank:
        allowed_authorities = [
            authority
            for authority in ("raw", "compiled", "formal", "promoted")
            if _authority_rank(authority) >= floor_rank
        ]
        clauses.append(
            "COALESCE(authority_level, '') IN ("
            + ",".join("?" for _ in allowed_authorities)
            + ")"
        )
        params.extend(allowed_authorities)
    if cutoff is not None:
        clauses.append("COALESCE(updated_at, '') >= ?")
        params.append(cutoff.isoformat())
    text_terms = [str(item or "").strip() for item in (query, topic, use_case) if str(item or "").strip()]
    if text_terms:
        term_clauses: list[str] = []
        for term in text_terms:
            like = f"%{term}%"
            term_clauses.append(
                "(title LIKE ? OR canonical_text LIKE ? OR primary_topic LIKE ? OR object_type LIKE ?)"
            )
            params.extend([like, like, like, like])
        clauses.append("(" + " OR ".join(term_clauses) + ")")
    sql = f"""
        SELECT *
        FROM knowledge_objects
        WHERE {' AND '.join(clauses)}
        ORDER BY
            CASE COALESCE(governance_status, status, '')
                WHEN 'rejected' THEN 1
                ELSE 0
            END ASC,
            CASE COALESCE(authority_level, '')
                WHEN 'formal' THEN 4
                WHEN 'promoted' THEN 4
                WHEN 'compiled' THEN 3
                WHEN 'raw' THEN 2
                ELSE 1
            END DESC,
            updated_at DESC
        LIMIT ?
    """
    params.append(normalized_limit * 5)
    rows = [_row_to_object(row) for row in conn.execute(sql, params).fetchall()]
    filtered: list[dict] = []
    for row in rows:
        if not include_rejected_governance and effective_governance_status(row) == "rejected":
            continue
        if floor_rank and _authority_rank(str(row.get("authority_level") or "")) < floor_rank:
            continue
        if cutoff is not None:
            updated_at = _parse_dt(str(row.get("updated_at") or ""))
            if updated_at is None or updated_at < cutoff:
                continue
        filtered.append(row)
        if len(filtered) >= normalized_limit:
            break
    return filtered


def _get_knowledge_object_row(conn: sqlite3.Connection, knowledge_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM knowledge_objects WHERE id = ?", (knowledge_id,)).fetchone()
    return None if row is None else _row_to_object(row)


def _row_to_object(row: sqlite3.Row | dict) -> dict:
    data = dict(row)
    data["facets"] = _loads_json(data.pop("facets_json", data.get("facets", {})), default={})
    data["source_refs"] = _loads_json(data.pop("source_refs_json", data.get("source_refs", [])), default=[])
    data["processing_status"] = str(data.get("processing_status") or "written")
    data["governance_status"] = effective_governance_status(data)
    data["index_sync_status"] = str(data.get("index_sync_status") or "pending")
    return data


def _loads_json(value: Any, *, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def _normalize_source_refs(value: Any) -> list[dict]:
    refs: list[dict] = []
    for raw in list(value or []):
        if isinstance(raw, dict):
            ref = dict(raw)
        else:
            ref = {"value": str(raw or "").strip()}
        document_id = str(ref.get("document_id") or ref.get("doc_id") or "").strip()
        provenance = ref.get("provenance") or ref.get("source") or ref.get("url") or ""
        refs.append(
            {
                **ref,
                "document_id": document_id,
                "provenance": provenance,
            }
        )
    return refs


def _load_documents_for_objects(conn: sqlite3.Connection, rows: list[dict]) -> dict[str, dict]:
    document_ids = sorted(
        {
            str(ref.get("document_id") or "").strip()
            for row in rows
            for ref in _normalize_source_refs(row.get("source_refs"))
            if str(ref.get("document_id") or "").strip()
        }
    )
    if not document_ids or not _table_exists(conn, "documents"):
        return {}
    placeholders = ",".join("?" for _ in document_ids)
    rows = conn.execute(
        f"""
        SELECT id, title, url, source_type, file_path, metadata_json, created_at
        FROM documents
        WHERE id IN ({placeholders})
        """,
        document_ids,
    ).fetchall()
    result: dict[str, dict] = {}
    for row in rows:
        data = dict(row)
        metadata = _loads_json(data.pop("metadata_json", "{}"), default={})
        result[str(data.get("id") or "")] = {**data, "metadata": metadata}
    return result


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_registered_views(conn: sqlite3.Connection, *, limit: int) -> list[dict]:
    if not _table_exists(conn, "knowledge_view_registry"):
        return []
    rows = conn.execute(
        """
        SELECT *
        FROM knowledge_view_registry
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (_normalize_limit(limit, 50),),
    ).fetchall()
    views: list[dict] = []
    for row in rows:
        data = dict(row)
        data["generation_params"] = _loads_json(data.pop("generation_params_json", "{}"), default={})
        data["depends_on"] = _loads_json(data.pop("depends_on_json", "[]"), default=[])
        data["dependency_state"] = _loads_json(data.pop("dependency_state_json", "{}"), default={})
        data["allow_auto_refresh"] = bool(int(data.get("allow_auto_refresh") or 0))
        views.append(data)
    return views


def _load_relations_for_objects(conn: sqlite3.Connection, object_ids: list[str], *, enrich: bool = False) -> list[dict]:
    normalized_ids = sorted({str(item or "").strip() for item in object_ids if str(item or "").strip()})
    if not normalized_ids or not _table_exists(conn, "knowledge_relations"):
        return []
    placeholders = ",".join("?" for _ in normalized_ids)
    rows = conn.execute(
        f"""
        SELECT *
        FROM knowledge_relations
        WHERE subject_id IN ({placeholders}) OR object_id IN ({placeholders})
        ORDER BY created_at DESC
        """,
        normalized_ids + normalized_ids,
    ).fetchall()
    relations = [dict(row) for row in rows]
    if not enrich:
        return relations
    related_ids = sorted(
        {
            str(value or "").strip()
            for relation in relations
            for value in (relation.get("subject_id"), relation.get("object_id"))
            if str(value or "").strip()
        }
    )
    if not related_ids:
        return relations
    related_placeholders = ",".join("?" for _ in related_ids)
    related_rows = conn.execute(
        f"""
        SELECT id, title, object_type, authority_level, governance_status, status
        FROM knowledge_objects
        WHERE id IN ({related_placeholders})
        """,
        related_ids,
    ).fetchall()
    related_map = {str(row["id"]): _row_to_object(row) for row in related_rows}
    return [
        {
            **relation,
            "subject": _relation_object_ref(related_map.get(str(relation.get("subject_id") or ""))),
            "object": _relation_object_ref(related_map.get(str(relation.get("object_id") or ""))),
        }
        for relation in relations
    ]


def _relation_object_ref(item: dict | None) -> dict:
    if not item:
        return {}
    return {
        "knowledge_id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "object_type": str(item.get("object_type") or ""),
        "authority_level": str(item.get("authority_level") or ""),
        "governance_status": effective_governance_status(item),
    }


def _derive_index_status(item: dict) -> dict:
    status = str(item.get("index_sync_status") or "pending").strip() or "pending"
    return {
        "status": status,
        "is_searchable": status == "synced",
        "explanation": (
            "FTS/vector index is marked synced."
            if status == "synced"
            else "CKR is readable; derived machine index may lag and can be rebuilt."
        ),
    }


def _derive_wiki_status(item: dict, views: list[dict]) -> dict:
    knowledge_id = str(item.get("id") or "").strip()
    topic = str(item.get("primary_topic") or "").strip()
    matched = []
    for view in views:
        params = dict(view.get("generation_params") or {})
        depends_on = {str(value or "").strip() for value in list(view.get("depends_on") or [])}
        if knowledge_id in depends_on or str(params.get("knowledge_id") or "").strip() == knowledge_id:
            matched.append(view)
            continue
        if topic and str(params.get("topic") or "").strip() == topic:
            matched.append(view)
    compiled_count = sum(1 for view in matched if str(view.get("last_compiled_at") or "").strip())
    status = "available" if compiled_count else "registered" if matched else "missing"
    return {
        "status": status,
        "view_count": len(matched),
        "compiled_view_count": compiled_count,
        "view_ids": [str(view.get("view_id") or "") for view in matched],
        "explanation": (
            "wiki view is compiled and available."
            if status == "available"
            else "wiki view is registered but not compiled yet; context pack remains usable."
            if status == "registered"
            else "wiki 覆盖状态缺失；这只是 Wiki 覆盖提示，不影响 context_pack 使用。"
        ),
    }


def _build_context_item(
    row: dict,
    *,
    views: list[dict],
    document_map: dict[str, dict],
    include_raw: bool,
) -> dict:
    item = _row_to_object(row)
    source_refs = _normalize_source_refs(item.get("source_refs"))
    document_ids = [str(ref.get("document_id") or "") for ref in source_refs if str(ref.get("document_id") or "")]
    payload = {
        "knowledge_id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "object_type": str(item.get("object_type") or ""),
        "summary": _summary(str(item.get("canonical_text") or ""), 260),
        "authority_level": str(item.get("authority_level") or ""),
        "governance_status": effective_governance_status(item),
        "confidence": str(item.get("confidence") or ""),
        "primary_topic": str(item.get("primary_topic") or ""),
        "source_refs": source_refs,
        "document_id": document_ids[0] if document_ids else "",
        "document_ids": document_ids,
        "provenance": [
            _document_provenance(document_map.get(document_id), fallback_ref=source_refs[index] if index < len(source_refs) else {})
            for index, document_id in enumerate(document_ids)
        ],
        "index_status": _derive_index_status(item),
        "wiki_status": _derive_wiki_status(item, views),
        "updated_at": str(item.get("updated_at") or ""),
    }
    if include_raw:
        payload["canonical_text"] = str(item.get("canonical_text") or "")
    return payload


def _document_provenance(document: dict | None, *, fallback_ref: dict) -> dict:
    if document:
        return {
            "document_id": str(document.get("id") or ""),
            "title": str(document.get("title") or ""),
            "url": str(document.get("url") or ""),
            "source_type": str(document.get("source_type") or ""),
            "file_path": str(document.get("file_path") or ""),
            "created_at": str(document.get("created_at") or ""),
        }
    return {
        "document_id": str(fallback_ref.get("document_id") or ""),
        "title": str(fallback_ref.get("title") or ""),
        "url": str(fallback_ref.get("url") or ""),
        "source_type": str(fallback_ref.get("source_type") or ""),
        "file_path": str(fallback_ref.get("file_path") or ""),
        "created_at": str(fallback_ref.get("created_at") or ""),
    }


def _summary(value: str, limit: int) -> str:
    return " ".join(str(value or "").split())[: max(int(limit or 0), 1)]


def _build_counterpoints(*, relations: list[dict], context_items: list[dict]) -> list[dict]:
    ids = {str(item.get("knowledge_id") or "") for item in context_items}
    titles = {str(item.get("knowledge_id") or ""): str(item.get("title") or "") for item in context_items}
    counterpoints: list[dict] = []
    for relation in relations:
        relation_type = str(relation.get("relation_type") or "").strip()
        if relation_type not in _CONTRADICTION_RELATIONS and relation_type not in _UPDATE_RELATIONS:
            continue
        subject_id = str(relation.get("subject_id") or "")
        object_id = str(relation.get("object_id") or "")
        if subject_id not in ids and object_id not in ids:
            continue
        counterpoints.append(
            {
                "relation_type": relation_type,
                "subject_id": subject_id,
                "subject_title": titles.get(subject_id, ""),
                "object_id": object_id,
                "object_title": titles.get(object_id, ""),
            }
        )
    return counterpoints


def _build_open_questions(*, context_items: list[dict], counterpoints: list[dict]) -> list[dict]:
    questions: list[dict] = []
    if not context_items:
        questions.append({"question": "当前 CKR 没有命中可复用知识对象。", "reason": "no_context_items"})
    if counterpoints:
        questions.append({"question": "命中的知识对象存在冲突或更新关系，需要人工判断采用哪一版。", "reason": "counterpoints_present"})
    weak_count = sum(1 for item in context_items if item["authority_level"] in {"", "raw"} or item["confidence"] == "low")
    if weak_count:
        questions.append({"question": "部分材料权威级别或置信度偏低，使用前应补来源。", "reason": "weak_authority_or_confidence", "count": weak_count})
    if not any(item["authority_level"] in {"formal", "promoted"} or item["governance_status"] == "promoted" for item in context_items):
        questions.append({"question": "当前材料还没有 formal/promoted 级别对象。", "reason": "no_promoted_object"})
    return questions


def _build_source_basis(context_items: list[dict], *, vector_result: dict) -> dict:
    source_refs = [
        ref
        for item in context_items
        for ref in list(item.get("source_refs") or [])
    ]
    document_ids = sorted({str(ref.get("document_id") or "") for ref in source_refs if str(ref.get("document_id") or "")})
    provenance = [
        provenance
        for item in context_items
        for provenance in list(item.get("provenance") or [])
        if any(str(value or "").strip() for value in provenance.values())
    ]
    return {
        "source_ref_count": len(source_refs),
        "document_ids": document_ids,
        "provenance": provenance,
        "vector_result_count": int(vector_result.get("result_count") or 0),
    }


def _build_trust_summary(*, context_items: list[dict], vector_status: dict) -> dict:
    authority_distribution = Counter(str(item.get("authority_level") or "") for item in context_items)
    governance_distribution = Counter(str(item.get("governance_status") or "") for item in context_items)
    source_ref_count = sum(len(list(item.get("source_refs") or [])) for item in context_items)
    risk_flags: list[str] = []
    if not context_items:
        risk_flags.append("no_ckr_context")
    if source_ref_count == 0:
        risk_flags.append("no_source_refs")
    if any(str(item.get("index_status", {}).get("status") or "") == "failed" for item in context_items):
        risk_flags.append("index_failed")
    if str(vector_status.get("status") or "") not in {"ok", "available"}:
        risk_flags.append(f"vector_{str(vector_status.get('status') or 'unknown')}")
    if governance_distribution.get("promoted", 0) or authority_distribution.get("formal", 0) or authority_distribution.get("promoted", 0):
        level = "high" if source_ref_count else "medium"
    elif authority_distribution.get("compiled", 0):
        level = "medium"
    elif context_items:
        level = "low"
    else:
        level = "unknown"
    return {
        "level": level,
        "authority_distribution": dict(authority_distribution),
        "governance_distribution": dict(governance_distribution),
        "source_ref_count": source_ref_count,
        "risk_flags": risk_flags,
    }


def _build_wiki_refs_for_context(*, context_items: list[dict], views: list[dict]) -> list[dict]:
    refs: dict[str, dict] = {}
    for item in context_items:
        for view_id in list((item.get("wiki_status") or {}).get("view_ids") or []):
            view = next((candidate for candidate in views if str(candidate.get("view_id") or "") == view_id), None)
            if view is not None:
                refs[view_id] = _build_view_ref(view)
    return list(refs.values())


def _build_view_ref(view: dict) -> dict:
    params = dict(view.get("generation_params") or {})
    return {
        "view_id": str(view.get("view_id") or ""),
        "view_type": str(view.get("view_type") or ""),
        "title": str(params.get("title") or params.get("topic") or params.get("knowledge_id") or view.get("view_id") or ""),
        "output_path": str(view.get("output_path") or ""),
        "last_compiled_at": str(view.get("last_compiled_at") or ""),
        "depends_on": list(view.get("depends_on") or []),
    }


def _build_context_next_actions(*, context_items: list[dict], vector_status: dict) -> list[dict]:
    actions = [
        {
            "action_type": "use_context_pack",
            "label": "把 context_items 作为 skill 的材料输入",
            "risk_tier": "L0",
            "tool_access": "read_only",
            "requires_approval": False,
        }
    ]
    if str(vector_status.get("status") or "") not in {"ok", "available"}:
        actions.append(
            {
                "action_type": "repair_vector_index_if_needed",
                "label": "如需语义检索，单独检查 embedding/vector 配置",
                "risk_tier": "L0",
                "tool_access": "read_only",
                "requires_approval": False,
            }
        )
    if any(item["governance_status"] in {"candidate", "under_review", "held"} for item in context_items):
        actions.append(
            {
                "action_type": "request_governance_preview",
                "label": "治理状态未定的对象只能走 preview -> execute -> receipt",
                "risk_tier": "L2",
                "tool_access": "preview_only",
                "requires_approval": True,
            }
        )
    return actions


def _run_vector_search(
    *,
    runtime_config: dict | None,
    query: str,
    limit: int,
    vector_search_handler=None,
) -> dict:
    normalized_query = str(query or "").strip()
    if not normalized_query:
        return {"vector_status": {"status": "not_requested"}, "result_count": 0, "results": []}
    handler = vector_search_handler
    if handler is None:
        from services.app.knowledge.base_search import search_private_knowledge_base

        handler = search_private_knowledge_base
    config = dict(runtime_config or {})
    embedding_config = dict(config.get("embedding") or {})
    kb_config = dict(config.get("knowledge_base") or {})
    result = handler(
        normalized_query,
        db_path=str(kb_config.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db"),
        vector_store_path=str(kb_config.get("vector_store_path", "~/.solo-infra/knowledge/vectors") or "~/.solo-infra/knowledge/vectors"),
        embedding_api_key=str(embedding_config.get("api_key", "") or ""),
        embedding_model=str(embedding_config.get("model", "Pro/BAAI/bge-m3") or "Pro/BAAI/bge-m3"),
        embedding_base_url=str(embedding_config.get("base_url", "https://api.siliconflow.cn/v1") or "https://api.siliconflow.cn/v1"),
        top_k=_normalize_limit(limit),
        filters=dict(kb_config.get("filters") or {}) or None,
    )
    status = str(result.get("status") or "unknown")
    return {
        "vector_status": {
            "status": status,
            **({"reason": str(result.get("error") or result.get("reason") or "")} if status != "ok" else {}),
        },
        "result_count": int(result.get("result_count") or len(result.get("results") or [])),
        "results": list(result.get("results") or []),
    }


def _list_feedback(conn: sqlite3.Connection, *, knowledge_id: str, limit: int) -> list[dict]:
    if not _table_exists(conn, "knowledge_feedback"):
        return []
    rows = conn.execute(
        """
        SELECT *
        FROM knowledge_feedback
        WHERE knowledge_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (knowledge_id, _normalize_limit(limit, 20)),
    ).fetchall()
    return [dict(row) for row in rows]


def _build_feedback_summary(feedback_items: list[dict]) -> dict:
    distribution = Counter(str(item.get("feedback_type") or "") for item in feedback_items)
    return {
        "feedback_count": len(feedback_items),
        "feedback_type_distribution": dict(distribution),
        "latest_feedback_at": str(feedback_items[0].get("created_at") or "") if feedback_items else "",
        "items": [
            {
                "feedback_type": str(item.get("feedback_type") or ""),
                "feedback_text": str(item.get("feedback_text") or ""),
                "created_by": str(item.get("created_by") or ""),
                "created_at": str(item.get("created_at") or ""),
            }
            for item in feedback_items[:5]
        ],
    }


def _build_object_trust_explanation(
    item: dict,
    *,
    feedback_summary: dict,
    index_status: dict,
    wiki_status: dict,
) -> dict:
    source_count = len(_normalize_source_refs(item.get("source_refs")))
    risk_flags: list[str] = []
    if source_count == 0:
        risk_flags.append("no_source_refs")
    if effective_governance_status(item) in {"candidate", "under_review", "held"}:
        risk_flags.append(f"governance_{effective_governance_status(item)}")
    if str(index_status.get("status") or "") == "failed":
        risk_flags.append("index_failed")
    if int(feedback_summary.get("feedback_count") or 0) > 0:
        risk_flags.append("has_feedback")
    if str(item.get("authority_level") or "") in {"formal", "promoted"} and effective_governance_status(item) == "promoted":
        level = "high"
    elif str(item.get("authority_level") or "") == "compiled":
        level = "medium"
    else:
        level = "low"
    return {
        "level": level,
        "reason": _trust_reason(level=level, source_count=source_count, item=item),
        "source_ref_count": source_count,
        "risk_flags": risk_flags,
        "index_status": str(index_status.get("status") or ""),
        "wiki_status": str(wiki_status.get("status") or ""),
    }


def _trust_reason(*, level: str, source_count: int, item: dict) -> str:
    governance_status = effective_governance_status(item)
    authority_level = str(item.get("authority_level") or "")
    if level == "high":
        return "对象已 promoted/formal，可作为较稳定材料使用。"
    if level == "medium":
        return f"对象为 {authority_level or 'unknown'} / {governance_status}，可用但应保留来源解释。"
    if source_count == 0:
        return "对象缺少 source_refs，不能当作强事实使用。"
    return "对象仍处于低权威或未治理状态，只适合做线索。"


def _build_usage_recommendation(item: dict, trust: dict) -> dict:
    level = str(trust.get("level") or "")
    if level == "high":
        return {
            "recommendation": "usable_as_evidence",
            "explanation": "可进入写作/研究材料包，但仍应显示来源。",
            "allowed_use_cases": ["writing_context", "research_evidence", "learning"],
        }
    if level == "medium":
        return {
            "recommendation": "usable_with_caution",
            "explanation": "适合作为背景或待核对证据，不应单独承担关键结论。",
            "allowed_use_cases": ["research_context", "draft_support", "learning"],
        }
    return {
        "recommendation": "use_as_lead_only",
        "explanation": "只作为线索或开放问题，不作为正式论据。",
        "allowed_use_cases": ["lead", "open_question"],
    }


def _build_object_safe_actions(item: dict, *, generated_at: str) -> list[dict]:
    knowledge_id = str(item.get("id") or "")
    return [
        {
            "action_type": "read_object",
            "label": "读取 CKR 对象详情",
            "risk_tier": "L0",
            "tool_access": "read_only",
            "requires_approval": False,
            "contract_name": KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
            "knowledge_id": knowledge_id,
            "generated_at": generated_at,
        },
        {
            "action_type": "record_feedback",
            "label": "追加反馈 receipt",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "requires_approval": False,
            "contract_name": KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
            "knowledge_id": knowledge_id,
        },
        {
            "action_type": "preview_governance_decision",
            "label": "只预览 promote/hold/reject 等治理动作",
            "risk_tier": "L2",
            "tool_access": "preview_only",
            "requires_approval": True,
            "contract_name": PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
            "knowledge_id": knowledge_id,
        },
    ]


def _build_object_source_basis(item: dict, *, document_map: dict[str, dict]) -> dict:
    refs = _normalize_source_refs(item.get("source_refs"))
    return {
        "source_ref_count": len(refs),
        "document_ids": [str(ref.get("document_id") or "") for ref in refs if str(ref.get("document_id") or "")],
        "provenance": [
            _document_provenance(document_map.get(str(ref.get("document_id") or "")), fallback_ref=ref)
            for ref in refs
        ],
    }


def _build_learning_item(row: dict, *, views: list[dict]) -> dict:
    item = _row_to_object(row)
    return {
        "knowledge_id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "object_type": str(item.get("object_type") or ""),
        "summary": _summary(str(item.get("canonical_text") or ""), 260),
        "authority_level": str(item.get("authority_level") or ""),
        "governance_status": effective_governance_status(item),
        "confidence": str(item.get("confidence") or ""),
        "source_refs": _normalize_source_refs(item.get("source_refs")),
        "index_status": _derive_index_status(item),
        "wiki_status": _derive_wiki_status(item, views),
        "updated_at": str(item.get("updated_at") or ""),
    }


def _build_outdated_or_weak_items(items: list[dict]) -> list[dict]:
    weak: list[dict] = []
    for item in items:
        reasons: list[str] = []
        if item["authority_level"] in {"", "raw"}:
            reasons.append("low_authority")
        if item["governance_status"] in {"candidate", "under_review", "held", "rejected"}:
            reasons.append(f"governance_{item['governance_status']}")
        if item["confidence"] == "low":
            reasons.append("low_confidence")
        if item["index_status"]["status"] == "failed":
            reasons.append("index_failed")
        if reasons:
            weak.append({"knowledge_id": item["knowledge_id"], "title": item["title"], "reasons": reasons})
    return weak


def _views_for_topic(views: list[dict], topic: str) -> list[dict]:
    normalized_topic = str(topic or "").strip()
    return [
        view
        for view in views
        if str((view.get("generation_params") or {}).get("topic") or "").strip() == normalized_topic
        or normalized_topic in {str(value or "").strip() for value in list(view.get("depends_on") or [])}
    ]


def _build_wiki_targets(*, topic: str, views: list[dict]) -> list[dict]:
    existing_types = {str(view.get("view_type") or "") for view in views}
    targets = [_build_view_ref(view) for view in views]
    for view_type in ("topic_wiki", "topic_chronicle"):
        if view_type not in existing_types:
            targets.append(
                {
                    "view_id": "",
                    "view_type": view_type,
                    "title": topic,
                    "output_path": "",
                    "last_compiled_at": "",
                    "status": "not_registered",
                }
            )
    return targets


def _build_study_order(*, items: list[dict], views: list[dict]) -> list[dict]:
    order: list[dict] = []
    if views:
        order.extend(
            {
                "step": len(order) + 1,
                "kind": "view",
                "title": str((view.get("generation_params") or {}).get("title") or (view.get("generation_params") or {}).get("topic") or view.get("view_id") or ""),
                "view_id": str(view.get("view_id") or ""),
                "reason": "先读已注册 Wiki/view，建立主题地图。",
            }
            for view in views[:3]
        )
    for object_type, reason in (
        ("topic", "先看主题定义。"),
        ("claim", "再看核心结论。"),
        ("procedure", "再看可执行方法。"),
        ("event", "最后补事件脉络。"),
    ):
        for item in [candidate for candidate in items if candidate["object_type"] == object_type][:4]:
            order.append(
                {
                    "step": len(order) + 1,
                    "kind": "knowledge_object",
                    "knowledge_id": item["knowledge_id"],
                    "title": item["title"],
                    "reason": reason,
                }
            )
    return order


def _build_learning_open_questions(*, items: list[dict], contradictions: list[dict]) -> list[dict]:
    questions: list[dict] = []
    if not items:
        questions.append({"question": "这个 topic 还没有 CKR 学习材料。", "reason": "empty_topic"})
    if contradictions:
        questions.append({"question": "这个 topic 下存在互相冲突的对象，需要先比较来源和权威级别。", "reason": "contradictions_present"})
    if not any(item["object_type"] == "claim" for item in items):
        questions.append({"question": "缺少核心 claim，学习路径只能先从背景材料开始。", "reason": "core_claims_missing"})
    return questions


def _build_source_repair_items(maintenance: dict) -> list[dict]:
    items = []
    for key in ("candidate_knowledge_objects", "hold_candidates"):
        for item in list(maintenance.get(key) or []):
            if not str(item.get("authority_level") or "").strip():
                items.append({"knowledge_id": item.get("knowledge_id", ""), "title": item.get("title", ""), "reason": "authority_level_missing"})
    return items


def _build_index_repair_items(*, index_health: dict, maintenance: dict) -> list[dict]:
    if str(index_health.get("status") or "") == "healthy":
        return []
    return [
        {
            "status": str(index_health.get("status") or ""),
            "pending_count": int(index_health.get("pending_count") or 0),
            "failed_count": int(index_health.get("failed_count") or 0),
            "suggested_tool": "knowledge_maintenance_candidates_bundle",
            "reason": "derived_index_needs_attention",
        }
    ]


def _build_wiki_refresh_items(*, wiki_health: dict) -> list[dict]:
    if str(wiki_health.get("status") or "") == "healthy":
        return []
    return [
        {
            "status": str(wiki_health.get("status") or ""),
            "registered_view_count": int(wiki_health.get("registered_view_count") or 0),
            "pending_count": int(wiki_health.get("pending_count") or 0),
            "suggested_tool": "knowledge_views_bundle",
            "reason": "registered_views_need_refresh_or_registration",
        }
    ]


def _governance_attention_actions(maintenance: dict) -> list[dict]:
    actions = [
        {
            **dict(action),
            "write_boundary": "read_only_attention_pack",
        }
        for action in list(maintenance.get("recommended_actions") or [])
    ]
    actions.append(
        {
            "action_name": "respect_preview_execute_receipt",
            "suggested_tool": "preview_knowledge_governance_decisions",
            "reason": "任何 promote/hold/reject/merge 都不得绕过 preview -> execute -> receipt。",
            "write_boundary": "approval_gated",
        }
    )
    return actions
