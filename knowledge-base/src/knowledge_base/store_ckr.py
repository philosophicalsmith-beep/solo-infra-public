"""知识库存储：CKR 领域逻辑。"""

import json
import re
import sqlite3
import uuid
from datetime import datetime

from knowledge_base.store_common import (
    _governance_to_legacy_status,
    _knowledge_object_row_to_dict,
    _normalize_governance_status,
    _normalize_legacy_status,
)

PRIMARY_TOPIC_MAX_CHARS = 64
PRIMARY_TOPIC_SOFT_MAX_CHARS = 50
INTERNAL_DECISION_TOPIC_PATTERNS = (
    r"\broute\s*=",
    r"\bconfidence\s*=",
    r"\broute\s*(?:为|是)",
    r"\bconfidence\s*(?:为|是)",
    r"置信度\s*(?:为|是|=)",
    r"符合.{0,20}(?:知识|稳定|信号|high|mid|low).{0,20}标准",
    r"满足知识沉淀要求",
    r"所有(?:字段|对象).{0,20}简体中文",
    r"按要求使用简体中文",
    r"输出必须严格符合",
    r"JSON schema",
    r"系统\s*prompt",
    r"prompt\s*指令",
    r"内部(?:路由|评估|决策)",
)
SUMMARY_TOPIC_PREFIXES = (
    "该研究",
    "该论文",
    "本文",
    "文章",
    "材料",
    "报告",
    "该材料",
)


def upsert_knowledge_object(
    conn: sqlite3.Connection,
    *,
    object_type: str,
    title: str,
    canonical_text: str,
    authority_level: str = "compiled",
    confidence: str = "mid",
    primary_topic: str | None = None,
    facets: dict | None = None,
    source_refs: list[dict] | None = None,
    status: str = "shadow",
    processing_status: str = "written",
    governance_status: str | None = None,
    index_sync_status: str = "pending",
    object_id: str | None = None,
) -> str:
    """Upsert one CKR v1 knowledge object."""
    now = datetime.now().astimezone().isoformat()
    normalized_object_id = str(object_id or uuid.uuid4())
    normalized_primary_topic = _sanitize_primary_topic_value(primary_topic)
    normalized_facets = dict(facets or {})
    if not normalized_primary_topic:
        topics = normalized_facets.get("topics") or []
        if isinstance(topics, list) and topics:
            normalized_primary_topic = _sanitize_primary_topic_value(topics[0])
    if not normalized_primary_topic:
        normalized_primary_topic = _sanitize_primary_topic_value(title) or ""
    normalized_status = _normalize_legacy_status(status)
    normalized_governance_status = _normalize_governance_status(
        governance_status,
        legacy_status=normalized_status,
        authority_level=authority_level,
    )
    normalized_processing_status = str(processing_status or "").strip() or "written"
    normalized_index_sync_status = str(index_sync_status or "").strip() or "pending"

    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id,
            object_type,
            title,
            canonical_text,
            authority_level,
            confidence,
            primary_topic,
            facets_json,
            source_refs_json,
            status,
            processing_status,
            governance_status,
            index_sync_status,
            reviewed_by,
            reviewed_at,
            review_note,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            object_type = excluded.object_type,
            title = excluded.title,
            canonical_text = excluded.canonical_text,
            authority_level = excluded.authority_level,
            confidence = excluded.confidence,
            primary_topic = excluded.primary_topic,
            facets_json = excluded.facets_json,
            source_refs_json = excluded.source_refs_json,
            status = excluded.status,
            processing_status = excluded.processing_status,
            governance_status = excluded.governance_status,
            index_sync_status = excluded.index_sync_status,
            updated_at = excluded.updated_at
        """,
        (
            normalized_object_id,
            str(object_type).strip(),
            str(title).strip(),
            str(canonical_text).strip(),
            str(authority_level).strip() or "compiled",
            str(confidence).strip() or "mid",
            normalized_primary_topic,
            json.dumps(normalized_facets, ensure_ascii=False, sort_keys=True),
            json.dumps(list(source_refs or []), ensure_ascii=False, sort_keys=True),
            normalized_status,
            normalized_processing_status,
            normalized_governance_status,
            normalized_index_sync_status,
            now,
            now,
        ),
    )
    conn.commit()
    from services.knowledge.index_api import mark_index_dirty

    mark_index_dirty(conn, object_ids=[normalized_object_id], mutation_type="upsert")
    conn.commit()
    return normalized_object_id

def get_knowledge_object(conn: sqlite3.Connection, object_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM knowledge_objects WHERE id = ?",
        (object_id,),
    ).fetchone()
    if row is None:
        return None
    return _knowledge_object_row_to_dict(row)

def list_knowledge_objects(
    conn: sqlite3.Connection,
    *,
    limit: int = 20,
    object_type: str | None = None,
    status: str | None = None,
) -> list[dict]:
    query = "SELECT * FROM knowledge_objects"
    clauses: list[str] = []
    params: list[object] = []
    if str(object_type or "").strip():
        clauses.append("object_type = ?")
        params.append(str(object_type).strip())
    if str(status or "").strip():
        clauses.append("status = ?")
        params.append(str(status).strip())
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY updated_at DESC LIMIT ?"
    params.append(max(int(limit or 20), 1))
    rows = conn.execute(query, params).fetchall()
    return [_knowledge_object_row_to_dict(row) for row in rows]


def list_knowledge_object_lightweight(
    conn: sqlite3.Connection,
    *,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
    authority_filter: str = "",
    updated_before: str = "",
    updated_after: str = "",
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """轻量查询 knowledge_objects，返回最小字段集用于浏览和批量定位。"""
    clauses: list[str] = []
    params: list[object] = []
    if topic_filter:
        clauses.append("primary_topic = ?")
        params.append(topic_filter)
    if object_type_filter:
        clauses.append("object_type = ?")
        params.append(object_type_filter)
    if governance_status_filter:
        clauses.append("governance_status = ?")
        params.append(governance_status_filter)
    if authority_filter:
        clauses.append("authority_level = ?")
        params.append(authority_filter)
    if updated_before:
        clauses.append("updated_at <= ?")
        params.append(updated_before)
    if updated_after:
        clauses.append("updated_at >= ?")
        params.append(updated_after)
    query = "SELECT id, object_type, title, primary_topic, governance_status, authority_level, updated_at, source_refs_json FROM knowledge_objects"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
    params.append(max(int(limit or 100), 1))
    params.append(max(int(offset or 0), 0))
    rows = conn.execute(query, params).fetchall()
    items: list[dict] = []
    for row in rows:
        source_refs_raw = str(row[7] or "[]")
        try:
            source_refs = json.loads(source_refs_raw) if source_refs_raw else []
        except (json.JSONDecodeError, TypeError):
            source_refs = []
        source_ref_count = len(source_refs) if isinstance(source_refs, list) else 0
        items.append({
            "knowledge_id": str(row[0] or ""),
            "object_type": str(row[1] or ""),
            "title": str(row[2] or ""),
            "primary_topic": _sanitize_primary_topic_value(row[3]) or _sanitize_primary_topic_value(row[2]) or "",
            "governance_status": str(row[4] or ""),
            "authority_level": str(row[5] or ""),
            "updated_at": str(row[6] or ""),
            "source_ref_count": source_ref_count,
        })
    return items


def _sanitize_primary_topic_value(value: object) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n-_:：,，。；;·\"'“”‘’")
    if not text:
        return None
    if _looks_like_internal_decision_topic(text):
        return None
    if len(text) > PRIMARY_TOPIC_MAX_CHARS:
        shortened = _short_topic_prefix(text)
        if shortened and not _looks_like_internal_decision_topic(shortened):
            return shortened
        return None
    if _looks_like_summary_sentence(text):
        return None
    return text


def _looks_like_internal_decision_topic(text: str) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return False
    return any(re.search(pattern, normalized, flags=re.IGNORECASE) for pattern in INTERNAL_DECISION_TOPIC_PATTERNS)


def _looks_like_summary_sentence(text: str) -> bool:
    normalized = str(text or "").strip()
    if len(normalized) <= PRIMARY_TOPIC_SOFT_MAX_CHARS:
        return False
    if any(normalized.startswith(prefix) for prefix in SUMMARY_TOPIC_PREFIXES):
        return True
    punctuation_count = sum(normalized.count(mark) for mark in ("，", "。", "；", ",", ";"))
    return punctuation_count >= 2


def _short_topic_prefix(text: str) -> str | None:
    first_segment = re.split(r"[。；;]|(?<=[，,])\s*", str(text or "").strip(), maxsplit=1)[0]
    first_segment = first_segment.strip(" \t\r\n-_:：,，。；;·\"'“”‘’")
    if not first_segment or len(first_segment) > PRIMARY_TOPIC_MAX_CHARS:
        return None
    if _looks_like_summary_sentence(first_segment):
        return None
    return first_segment


def insert_knowledge_relation(
    conn: sqlite3.Connection,
    *,
    subject_id: str,
    relation_type: str,
    object_id: str,
) -> str:
    """Insert one CKR relation edge."""
    relation_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO knowledge_relations (
            id, subject_id, relation_type, object_id, created_at
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            relation_id,
            str(subject_id).strip(),
            str(relation_type).strip(),
            str(object_id).strip(),
            datetime.now().astimezone().isoformat(),
        ),
    )
    conn.commit()
    return relation_id

def get_knowledge_objects_by_document_ids(conn: sqlite3.Connection, doc_ids: list[str]) -> dict[str, dict]:
    """按 source_refs 中的 document_id 回挂最相关的 CKR object。"""
    normalized_ids = {str(doc_id).strip() for doc_id in doc_ids if str(doc_id).strip()}
    if not normalized_ids:
        return {}

    rows = conn.execute(
        """
        SELECT id, object_type, authority_level, primary_topic, source_refs_json, status
        FROM knowledge_objects
        ORDER BY updated_at DESC
        """
    ).fetchall()

    best_by_doc_id: dict[str, dict] = {}
    for row in rows:
        item = _knowledge_object_row_to_dict(row)
        for source_ref in item.get("source_refs", []):
            if not isinstance(source_ref, dict):
                continue
            document_id = str(source_ref.get("document_id", "") or "").strip()
            if not document_id or document_id not in normalized_ids:
                continue
            current = best_by_doc_id.get(document_id)
            if current is None or _knowledge_object_priority(item) > _knowledge_object_priority(current):
                best_by_doc_id[document_id] = item
    return best_by_doc_id

def list_ckr_review_candidates(
    conn: sqlite3.Connection,
    limit: int = 20,
    *,
    query: str = "",
    offset: int = 0,
    sort: str = "newest",
) -> list[dict]:
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects'"
    ).fetchone()
    if table_row is None:
        return []

    rows = conn.execute(
        """
        SELECT *
        FROM knowledge_objects
        WHERE authority_level != 'formal'
        ORDER BY updated_at DESC
        """
    ).fetchall()

    items = [
        item
        for item in (_knowledge_object_row_to_dict(row) for row in rows)
        if str(item.get("governance_status", "") or "").strip()
        in {"candidate", "under_review"}
    ]
    normalized_query = str(query or "").strip().lower()
    if normalized_query:
        items = [
            item
            for item in items
            if normalized_query
            in " ".join(
                [
                    str(item.get("title", "") or ""),
                    str(item.get("canonical_text", "") or ""),
                    str(item.get("primary_topic", "") or ""),
                    str(item.get("object_type", "") or ""),
                ]
            ).lower()
        ]
    for item in items:
        item["recommended_decision"] = _derive_ckr_recommended_decision(item)

    normalized_sort = str(sort or "newest").strip()
    if normalized_sort == "priority":
        items.sort(
            key=lambda item: (
                _ckr_status_priority(str(item.get("governance_status", "") or "")),
                -_knowledge_object_priority(item),
                str(item.get("updated_at", "") or ""),
            )
        )
    else:
        items.sort(
            key=lambda item: (
                str(item.get("updated_at", "") or ""),
                _knowledge_object_priority(item),
            ),
            reverse=True,
        )
    start = max(int(offset or 0), 0)
    end = start + max(int(limit or 20), 1)
    return items[start:end]

def list_ckr_review_candidates_v2(
    conn: sqlite3.Connection,
    limit: int = 20,
    *,
    offset: int = 0,
    sort: str = "newest",
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
) -> list[dict]:
    """Same candidate set as list_ckr_review_candidates but with optional filters."""
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects'"
    ).fetchone()
    if table_row is None:
        return []

    rows = conn.execute(
        """
        SELECT *
        FROM knowledge_objects
        WHERE authority_level != 'formal'
        ORDER BY updated_at DESC
        """
    ).fetchall()

    items = [
        item
        for item in (_knowledge_object_row_to_dict(row) for row in rows)
        if str(item.get("governance_status", "") or "").strip()
        in {"candidate", "under_review"}
    ]

    normalized_topic = str(topic_filter or "").strip().lower()
    if normalized_topic:
        items = [
            item
            for item in items
            if str(item.get("primary_topic", "") or "").strip().lower() == normalized_topic
        ]

    normalized_object_type = str(object_type_filter or "").strip().lower()
    if normalized_object_type:
        items = [
            item
            for item in items
            if str(item.get("object_type", "") or "").strip().lower() == normalized_object_type
        ]

    normalized_gov_status = str(governance_status_filter or "under_review").strip()
    if normalized_gov_status:
        items = [
            item
            for item in items
            if str(item.get("governance_status", "") or "").strip() in {
                s.strip() for s in normalized_gov_status.split(",") if s.strip()
            }
        ]

    for item in items:
        item["recommended_decision"] = _derive_ckr_recommended_decision(item)

    normalized_sort = str(sort or "newest").strip()
    if normalized_sort == "priority":
        items.sort(
            key=lambda item: (
                _ckr_status_priority(str(item.get("governance_status", "") or "")),
                -_knowledge_object_priority(item),
                str(item.get("updated_at", "") or ""),
            )
        )
    else:
        items.sort(
            key=lambda item: (
                str(item.get("updated_at", "") or ""),
                _knowledge_object_priority(item),
            ),
            reverse=True,
        )
    start = max(int(offset or 0), 0)
    end = start + max(int(limit or 20), 1)
    return items[start:end]


def count_ckr_review_candidates(
    conn: sqlite3.Connection,
    *,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
) -> int:
    """Count matching review candidates without materializing all rows."""
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects'"
    ).fetchone()
    if table_row is None:
        return 0

    rows = conn.execute(
        """
        SELECT governance_status, primary_topic, object_type
        FROM knowledge_objects
        WHERE authority_level != 'formal'
        """
    ).fetchall()

    count = 0
    normalized_topic = str(topic_filter or "").strip().lower()
    normalized_object_type = str(object_type_filter or "").strip().lower()
    normalized_gov_status = str(governance_status_filter or "under_review").strip()
    allowed_statuses = {s.strip() for s in normalized_gov_status.split(",") if s.strip()}

    for row in rows:
        gov_status = str(row[0] or "").strip()
        if gov_status not in {"candidate", "under_review"}:
            continue
        if normalized_topic and str(row[1] or "").strip().lower() != normalized_topic:
            continue
        if normalized_object_type and str(row[2] or "").strip().lower() != normalized_object_type:
            continue
        if gov_status not in allowed_statuses:
            continue
        count += 1

    return count


def apply_ckr_review_decision(
    conn: sqlite3.Connection,
    *,
    knowledge_id: str,
    decision: str,
    reviewed_by: str,
    review_note: str = "",
    now: datetime | None = None,
) -> dict:
    current = get_knowledge_object(conn, knowledge_id)
    if current is None:
        raise ValueError(f"knowledge object not found: {knowledge_id}")

    normalized_decision = str(decision or "").strip().lower()
    if normalized_decision not in {"promote", "reject", "hold", "review"}:
        raise ValueError(f"unsupported ckr review decision: {decision}")

    reviewed_at = (now or datetime.now().astimezone()).replace(microsecond=0).isoformat()
    next_authority = "formal" if normalized_decision == "promote" else "compiled"
    next_governance_status = {
        "promote": "promoted",
        "reject": "rejected",
        "hold": "held",
        "review": "under_review",
    }[normalized_decision]
    next_status = _governance_to_legacy_status(next_governance_status)
    conn.execute(
        """
        UPDATE knowledge_objects
        SET authority_level = ?,
            status = ?,
            processing_status = ?,
            governance_status = ?,
            index_sync_status = ?,
            reviewed_by = ?,
            reviewed_at = ?,
            review_note = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            next_authority,
            next_status,
            "written",
            next_governance_status,
            "pending",
            str(reviewed_by or "").strip(),
            reviewed_at,
            str(review_note or "").strip(),
            reviewed_at,
            knowledge_id,
        ),
    )
    conn.commit()
    from services.knowledge.index_api import mark_index_dirty

    mark_index_dirty(conn, object_ids=[str(knowledge_id or "").strip()], mutation_type="review")
    conn.commit()
    updated = get_knowledge_object(conn, knowledge_id) or current
    updated["recommended_decision"] = _derive_ckr_recommended_decision(updated)
    return updated

def delete_knowledge_object(
    conn: sqlite3.Connection,
    *,
    knowledge_id: str,
) -> dict:
    current = get_knowledge_object(conn, knowledge_id)
    if current is None:
        return {"deleted": False, "knowledge_id": str(knowledge_id or "").strip()}

    normalized_id = str(knowledge_id or "").strip()
    conn.execute("DELETE FROM knowledge_feedback WHERE knowledge_id = ?", (normalized_id,))
    conn.execute(
        "DELETE FROM knowledge_relations WHERE subject_id = ? OR object_id = ?",
        (normalized_id, normalized_id),
    )
    conn.execute("DELETE FROM knowledge_objects WHERE id = ?", (normalized_id,))
    conn.commit()
    from services.knowledge.index_api import mark_index_dirty

    mark_index_dirty(conn, object_ids=[normalized_id], mutation_type="delete")
    conn.commit()
    return {
        "deleted": True,
        "knowledge_id": normalized_id,
    }

def _knowledge_object_priority(item: dict) -> int:
    return {
        "claim": 40,
        "procedure": 30,
        "event": 20,
        "topic": 10,
        "decision": 5,
        "snapshot": 4,
        "entity": 3,
    }.get(str(item.get("object_type", "") or "").strip(), 0)

def _ckr_status_priority(status: str) -> int:
    return {
        "candidate": 0,
        "under_review": 1,
        "held": 2,
        "rejected": 3,
        "promoted": 4,
    }.get(str(status or "").strip(), 50)

def _derive_ckr_recommended_decision(item: dict) -> str:
    governance_status = str(item.get("governance_status", "") or "").strip()
    if str(item.get("authority_level", "") or "").strip() == "formal":
        return "keep"
    if governance_status in {"promoted", "rejected"}:
        return "keep"
    if governance_status in {"held", "under_review"}:
        return "review"
    if not list(item.get("source_refs", []) or []):
        return "review_manually"
    if str(item.get("object_type", "") or "").strip() in {"claim", "procedure", "event"}:
        return "promote"
    return "review_manually"

__all__ = ['upsert_knowledge_object', 'get_knowledge_object', 'list_knowledge_objects', 'insert_knowledge_relation', 'get_knowledge_objects_by_document_ids', 'list_ckr_review_candidates', 'apply_ckr_review_decision', 'delete_knowledge_object', '_knowledge_object_priority', '_ckr_status_priority', '_derive_ckr_recommended_decision']
