"""知识库存储：knowledge inbox 领域逻辑。"""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from services.youtube.detector import is_youtube_url

from knowledge_base.store_common import (
    _coerce_optional_bool,
    _json_to_dict,
    _json_to_string,
    _normalize_provenance_tags,
    _row_to_dict,
)

DEFAULT_KNOWLEDGE_STALE_CLAIM_MINUTES = 30

# 结构性不可重试 error_kind：这些失败是由来源本身的结构决定的（封锁页、不支持的内容类型等），
# 无论重试多少次都不会成功，应拦截 rescue 请求而非无效重置。
_STRUCTURAL_NON_RETRYABLE_ERROR_KINDS: frozenset[str] = frozenset({
    "blocked_page",              # Reuters/Cloudflare/登录墙等封锁页
    "unsupported_vision_extract",  # 不支持的视觉提取
    "unsupported_content",       # 内容类型不支持
    "longform_blocked",          # 长文章被封锁
})

def _normalize_inbox_item(*, item: dict[str, Any], now: str) -> dict[str, Any]:
    source_type = str(item.get("source_type") or "").strip()
    title = str(item.get("title") or "").strip()
    if not source_type:
        raise ValueError("knowledge inbox item requires source_type")
    if not title:
        raise ValueError("knowledge inbox item requires title")

    source_channel = str(item.get("source_channel") or "").strip()
    url = str(item.get("url") or "").strip()
    extract_status = str(item.get("extract_status") or "").strip() or "pending"
    triage_status = str(item.get("triage_status") or "").strip() or "pending"
    route_decision = str(item.get("route_decision") or "").strip()
    write_status = str(item.get("write_status") or "").strip()
    if not write_status:
        write_status = "done" if triage_status == "done" and route_decision and route_decision != "knowledge" else "pending"
    lane = str(item.get("lane") or "").strip() or _default_knowledge_inbox_lane(
        source_type=source_type,
        source_channel=source_channel,
        url=url,
    )
    priority_value = item.get("priority", None)
    priority = (
        int(priority_value)
        if priority_value not in (None, "")
        else _default_knowledge_inbox_priority(
            source_type=source_type,
            source_channel=source_channel,
            lane=lane,
            url=url,
        )
    )
    provenance = _normalize_cleanup_provenance(
        item=item,
        provenance=_json_to_dict(item.get("provenance_json", item.get("provenance", {})), default={}),
    )

    return {
        "id": str(item.get("id") or uuid.uuid4()),
        "source_type": source_type,
        "source_channel": source_channel,
        "source_item_id": str(item.get("source_item_id") or "").strip(),
        "title": title,
        "url": url,
        "content_hash": str(item.get("content_hash") or "").strip(),
        "raw_content": str(item.get("raw_content") or ""),
        "raw_payload_json": _json_to_string(item.get("raw_payload_json", item.get("raw_payload", {})), default={}),
        "provenance_json": _json_to_string(provenance, default={}),
        "document_id": str(item.get("document_id") or "").strip(),
        "route_hint": str(item.get("route_hint") or "").strip(),
        "route_decision": route_decision,
        "triage_payload_json": _json_to_string(item.get("triage_payload_json", item.get("triage_payload", {})), default={}),
        "priority": priority,
        "lane": lane,
        "ingest_status": str(item.get("ingest_status") or "").strip() or "received",
        "extract_status": extract_status,
        "triage_status": triage_status,
        "write_status": write_status,
        "attempt_count": int(item.get("attempt_count", 0) or 0),
        "next_retry_at": str(item.get("next_retry_at") or "").strip(),
        "claimed_by": str(item.get("claimed_by") or "").strip(),
        "claimed_at": str(item.get("claimed_at") or "").strip(),
        "last_error": str(item.get("last_error") or "").strip(),
        "created_at": str(item.get("created_at") or now),
        "updated_at": str(item.get("updated_at") or now),
    }

def _normalize_cleanup_provenance(*, item: dict[str, Any], provenance: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(provenance or {})
    cleanup_scope = str(item.get("cleanup_scope") or normalized.get("cleanup_scope") or "").strip()
    cleanup_note = str(item.get("cleanup_note") or normalized.get("cleanup_note") or "").strip()
    provenance_tags = _normalize_provenance_tags(
        item.get("provenance_tags", normalized.get("provenance_tags", normalized.get("cleanup_tags", [])))
    )
    synthetic = _coerce_optional_bool(item.get("synthetic", normalized.get("synthetic")))
    cleanup_candidate = _coerce_optional_bool(item.get("cleanup_candidate", normalized.get("cleanup_candidate")))
    inferred_marker = bool(cleanup_scope or cleanup_note or provenance_tags)
    if provenance_tags:
        normalized["provenance_tags"] = provenance_tags
    if cleanup_scope:
        normalized["cleanup_scope"] = cleanup_scope
    if cleanup_note:
        normalized["cleanup_note"] = cleanup_note
    if synthetic is not None:
        normalized["synthetic"] = synthetic
    elif inferred_marker:
        normalized["synthetic"] = True
    if cleanup_candidate is not None:
        normalized["cleanup_candidate"] = cleanup_candidate
    elif inferred_marker or bool(normalized.get("synthetic")):
        normalized["cleanup_candidate"] = True
    return normalized

def _find_existing_inbox_item(
    conn: sqlite3.Connection,
    *,
    source_type: str,
    source_item_id: str,
    url: str,
    content_hash: str,
) -> sqlite3.Row | None:
    if source_item_id:
        row = conn.execute(
            """
            SELECT *
            FROM knowledge_inbox
            WHERE source_type = ? AND source_item_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (source_type, source_item_id),
        ).fetchone()
        if row is not None:
            return row

    if url:
        row = conn.execute(
            """
            SELECT *
            FROM knowledge_inbox
            WHERE url = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (url,),
        ).fetchone()
        if row is not None:
            return row

    if content_hash:
        row = conn.execute(
            """
            SELECT *
            FROM knowledge_inbox
            WHERE content_hash = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (content_hash,),
        ).fetchone()
        if row is not None:
            return row

    return None

def _resolve_inbox_stage(stage: str) -> dict[str, str]:
    normalized = str(stage or "").strip().lower()
    mapping = {
        "extract": {
            "column": "extract_status",
            "ready_sql": "document_id = ''",
        },
        "triage": {
            "column": "triage_status",
            "ready_sql": "extract_status = 'done' AND document_id != ''",
        },
        "write": {
            "column": "write_status",
            "ready_sql": "triage_status = 'done' AND route_decision IN ('knowledge', 'review')",
        },
    }
    if normalized not in mapping:
        raise ValueError(f"unsupported inbox stage: {stage}")
    return mapping[normalized]

def _default_knowledge_inbox_lane(*, source_type: str, source_channel: str, url: str = "") -> str:
    normalized_type = str(source_type or "").strip().lower()
    normalized_channel = str(source_channel or "").strip().lower()
    if is_youtube_url(url) or normalized_type in {"youtube_url", "youtube_transcript", "longform_video", "podcast_audio"}:
        return "longform_video"
    if normalized_type in {"telegram_url", "telegram_longtext", "telegram_note", "telegram_text", "telegram_image", "telegram_attachment"}:
        return "interactive"
    if normalized_channel in {"webui", "manual", "cli"}:
        return "interactive"
    if normalized_type == "wiki_bridge":
        return "system_bridge"
    return "routine"

def _default_knowledge_inbox_priority(*, source_type: str, source_channel: str, lane: str, url: str = "") -> int:
    normalized_type = str(source_type or "").strip().lower()
    normalized_lane = str(lane or "").strip().lower() or _default_knowledge_inbox_lane(
        source_type=source_type,
        source_channel=source_channel,
        url=url,
    )
    if normalized_lane == "interactive":
        if normalized_type in {"telegram_longtext", "telegram_note", "telegram_text"}:
            return 15
        if normalized_type in {"telegram_image", "telegram_attachment"}:
            return 16
        return 10
    if normalized_lane in {"system_bridge", "longform_video"}:
        return 20
    return 100

def _knowledge_inbox_youtube_url_sql() -> str:
    return (
        "("
        "lower(COALESCE(url, '')) LIKE 'https://youtu.be/%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://youtu.be/%' "
        "OR lower(COALESCE(url, '')) LIKE 'https://www.youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://www.youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'https://youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'https://m.youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://m.youtube.com/watch%' "
        "OR lower(COALESCE(url, '')) LIKE 'https://www.youtube.com/embed/%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://www.youtube.com/embed/%' "
        "OR lower(COALESCE(url, '')) LIKE 'https://youtube.com/embed/%' "
        "OR lower(COALESCE(url, '')) LIKE 'http://youtube.com/embed/%'"
        ")"
    )

def _knowledge_inbox_effective_lane_sql() -> str:
    return f"""
        CASE
            WHEN COALESCE(NULLIF(lane, ''), '') <> '' THEN lane
            WHEN source_type IN ('youtube_url', 'youtube_transcript', 'longform_video', 'podcast_audio')
                 OR {_knowledge_inbox_youtube_url_sql()} THEN 'longform_video'
            WHEN source_type = 'wiki_bridge' THEN 'system_bridge'
            WHEN source_type IN ('telegram_url', 'telegram_longtext', 'telegram_note', 'telegram_text', 'telegram_image', 'telegram_attachment') THEN 'interactive'
            WHEN lower(COALESCE(source_channel, '')) IN ('webui', 'manual', 'cli') THEN 'interactive'
            ELSE 'routine'
        END
    """.strip()

def _knowledge_inbox_order_sql() -> str:
    effective_lane_sql = _knowledge_inbox_effective_lane_sql()
    return (
        "CASE "
        f"WHEN {effective_lane_sql} = 'interactive' THEN 0 "
        f"WHEN {effective_lane_sql} = 'system_bridge' THEN 1 "
        f"WHEN {effective_lane_sql} = 'routine' THEN 2 "
        f"WHEN {effective_lane_sql} = 'longform_video' THEN 9 "
        "ELSE 5 END, "
        "priority ASC, "
        "CASE WHEN next_retry_at = '' THEN created_at ELSE next_retry_at END ASC, "
        "created_at ASC"
    )

def enqueue_knowledge_inbox_item(
    conn: sqlite3.Connection,
    item: dict[str, Any],
    *,
    now: str | None = None,
) -> dict[str, Any]:
    now_value = str(now or datetime.now().astimezone().isoformat())
    normalized = _normalize_inbox_item(item=item, now=now_value)
    existing = _find_existing_inbox_item(
        conn,
        source_type=normalized["source_type"],
        source_item_id=normalized["source_item_id"],
        url=normalized["url"],
        content_hash=normalized["content_hash"],
    )
    if existing is not None:
        existing_row = _row_to_dict(existing)
        existing_id = existing_row.get("id", "")
        existing_source_item_id = str(existing_row.get("source_item_id") or "")
        return {
            "status": "duplicate",
            "inbox_id": str(existing_id or ""),
            "existing_source_item_id": existing_source_item_id,
        }

    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, source_channel, source_item_id, title, url, content_hash,
            raw_content, raw_payload_json, provenance_json, document_id, route_hint, lane,
            route_decision, triage_payload_json, priority, ingest_status, extract_status,
            triage_status, write_status, attempt_count, next_retry_at, claimed_by,
            claimed_at, last_error, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            normalized["id"],
            normalized["source_type"],
            normalized["source_channel"],
            normalized["source_item_id"],
            normalized["title"],
            normalized["url"],
            normalized["content_hash"],
            normalized["raw_content"],
            normalized["raw_payload_json"],
            normalized["provenance_json"],
            normalized["document_id"],
            normalized["route_hint"],
            normalized["lane"],
            normalized["route_decision"],
            normalized["triage_payload_json"],
            int(normalized["priority"]),
            normalized["ingest_status"],
            normalized["extract_status"],
            normalized["triage_status"],
            normalized["write_status"],
            int(normalized["attempt_count"]),
            normalized["next_retry_at"],
            normalized["claimed_by"],
            normalized["claimed_at"],
            normalized["last_error"],
            normalized["created_at"],
            normalized["updated_at"],
        ),
    )
    conn.commit()
    return {"status": "received", "inbox_id": normalized["id"]}

def claim_knowledge_inbox_items(
    conn: sqlite3.Connection,
    *,
    stage: str,
    worker_name: str,
    limit: int = 20,
    allowed_lanes: list[str] | tuple[str, ...] | None = None,
    extra_where_sql: str | None = None,
    extra_params: list[Any] | tuple[Any, ...] | None = None,
    now: str | None = None,
    max_attempts: int = 0,
) -> list[dict[str, Any]]:
    stage_config = _resolve_inbox_stage(stage)
    now_value = str(now or datetime.now().astimezone().isoformat())
    requeue_stale_knowledge_inbox_claims(
        conn,
        stage=stage,
        now=now_value,
        max_attempts=max_attempts,
    )
    lane_filters = tuple(str(lane).strip() for lane in (allowed_lanes or ()) if str(lane).strip())
    lane_clause = ""
    params: list[Any] = [now_value]
    if lane_filters:
        placeholders = ", ".join("?" for _ in lane_filters)
        lane_clause = f" AND {_knowledge_inbox_effective_lane_sql()} IN ({placeholders})"
        params.extend(lane_filters)
    extra_clause = ""
    if str(extra_where_sql or "").strip():
        extra_clause = f" AND ({str(extra_where_sql).strip()})"
        params.extend(list(extra_params or ()))
    params.extend([worker_name, max(1, int(limit))])
    rows = conn.execute(
        f"""
        SELECT *
        FROM knowledge_inbox
        WHERE {stage_config["column"]} IN ('pending', 'failed')
          AND ingest_status = 'received'
          AND (next_retry_at = '' OR next_retry_at <= ?)
          AND ({stage_config["ready_sql"]})
          {lane_clause}
          {extra_clause}
          AND (claimed_by = '' OR claimed_by = ?)
        ORDER BY {_knowledge_inbox_order_sql()}
        LIMIT ?
        """,
        params,
    ).fetchall()
    claimed: list[dict[str, Any]] = []
    for row in rows:
        inbox_id = row["id"] if not isinstance(row, tuple) else row[0]
        updated = conn.execute(
            f"""
            UPDATE knowledge_inbox
            SET {stage_config["column"]} = 'processing',
                claimed_by = ?,
                claimed_at = ?,
                updated_at = ?,
                last_error = ''
            WHERE id = ?
              AND {stage_config["column"]} IN ('pending', 'failed')
              AND ingest_status = 'received'
              AND (next_retry_at = '' OR next_retry_at <= ?)
              AND ({stage_config["ready_sql"]})
              AND (claimed_by = '' OR claimed_by = ?)
            """,
            (worker_name, now_value, now_value, inbox_id, now_value, worker_name),
        )
        if updated.rowcount:
            claimed.append(_row_to_dict(conn.execute("SELECT * FROM knowledge_inbox WHERE id = ?", (inbox_id,)).fetchone()))
    conn.commit()
    return claimed

def requeue_stale_knowledge_inbox_claims(
    conn: sqlite3.Connection,
    *,
    stage: str,
    now: str | None = None,
    stale_after_minutes: int = DEFAULT_KNOWLEDGE_STALE_CLAIM_MINUTES,
    max_attempts: int = 0,
) -> int:
    """Reset stale processing claims so another worker can pick them up.

    Items that have exceeded *max_attempts* (when > 0) are moved to
    'dead_letter' instead of being re-queued to 'pending'.  This prevents
    pathologically-crashing items from looping forever.

    Returns the total number of rows updated (reclaimed + dead-lettered).
    """
    stage_config = _resolve_inbox_stage(stage)
    now_dt = datetime.now().astimezone() if not now else datetime.fromisoformat(str(now))
    now_value = now_dt.isoformat()
    cutoff = (now_dt - timedelta(minutes=max(1, int(stale_after_minutes or 1)))).isoformat()
    normalized_max = max(0, int(max_attempts or 0))
    if normalized_max > 0:
        cursor = conn.execute(
            f"""
            UPDATE knowledge_inbox
            SET {stage_config["column"]} = CASE
                    WHEN attempt_count >= ? THEN 'dead_letter'
                    ELSE 'pending'
                END,
                claimed_by = '',
                claimed_at = '',
                next_retry_at = '',
                last_error = CASE
                    WHEN attempt_count >= ? THEN 'stale_claim_dead_lettered'
                    ELSE 'stale_claim_requeued'
                END,
                updated_at = ?
            WHERE {stage_config["column"]} = 'processing'
              AND claimed_at <> ''
              AND claimed_at < ?
            """,
            (normalized_max, normalized_max, now_value, cutoff),
        )
    else:
        cursor = conn.execute(
            f"""
            UPDATE knowledge_inbox
            SET {stage_config["column"]} = 'pending',
                claimed_by = '',
                claimed_at = '',
                next_retry_at = '',
                last_error = 'stale_claim_requeued',
                updated_at = ?
            WHERE {stage_config["column"]} = 'processing'
              AND claimed_at <> ''
              AND claimed_at < ?
            """,
            (now_value, cutoff),
        )
    conn.commit()
    return int(cursor.rowcount or 0)

def mark_knowledge_inbox_extract_done(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    document_id: str,
    raw_content: str | None = None,
    title: str | None = None,
    url: str | None = None,
    provenance_updates: dict[str, Any] | None = None,
    now: str | None = None,
) -> None:
    normalized_document_id = str(document_id or "").strip()
    if not normalized_document_id:
        raise ValueError("knowledge inbox extract_done requires non-empty document_id")
    now_value = str(now or datetime.now().astimezone().isoformat())
    merged_provenance = _merge_knowledge_inbox_provenance(
        conn,
        inbox_id=str(inbox_id or "").strip(),
        updates=provenance_updates,
    )
    conn.execute(
        """
        UPDATE knowledge_inbox
        SET document_id = ?,
            raw_content = CASE WHEN ? IS NULL THEN raw_content ELSE ? END,
            title = CASE WHEN ? IS NULL OR ? = '' THEN title ELSE ? END,
            url = CASE WHEN ? IS NULL OR ? = '' THEN url ELSE ? END,
            provenance_json = CASE WHEN ? IS NULL THEN provenance_json ELSE ? END,
            extract_status = 'done',
            triage_status = CASE WHEN triage_status = 'done' THEN triage_status ELSE 'pending' END,
            attempt_count = 0,
            claimed_by = '',
            claimed_at = '',
            next_retry_at = '',
            last_error = '',
            updated_at = ?
        WHERE id = ?
        """,
        (
            normalized_document_id,
            raw_content,
            str(raw_content or ""),
            title,
            str(title or ""),
            str(title or ""),
            url,
            str(url or ""),
            str(url or ""),
            merged_provenance,
            str(merged_provenance or ""),
            now_value,
            str(inbox_id or "").strip(),
        ),
    )
    conn.commit()

def mark_knowledge_inbox_triage_done(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    route_decision: str,
    triage_payload: dict[str, Any] | None = None,
    now: str | None = None,
) -> None:
    normalized_route = str(route_decision or "").strip() or "archive_only"
    if normalized_route not in {"knowledge", "review", "outbox", "action", "archive_only"}:
        raise ValueError(f"unsupported knowledge inbox route_decision: {route_decision}")
    next_write_status = "pending" if normalized_route in {"knowledge", "review"} else "done"
    now_value = str(now or datetime.now().astimezone().isoformat())
    conn.execute(
        """
        UPDATE knowledge_inbox
        SET route_decision = ?,
            triage_payload_json = ?,
            triage_status = 'done',
            write_status = CASE WHEN write_status = 'done' THEN write_status ELSE ? END,
            attempt_count = 0,
            claimed_by = '',
            claimed_at = '',
            next_retry_at = '',
            last_error = '',
            updated_at = ?
        WHERE id = ?
        """,
        (
            normalized_route,
            json.dumps(dict(triage_payload or {}), ensure_ascii=False, sort_keys=True),
            next_write_status,
            now_value,
            str(inbox_id or "").strip(),
        ),
    )
    conn.commit()

def mark_knowledge_inbox_write_done(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    now: str | None = None,
) -> None:
    now_value = str(now or datetime.now().astimezone().isoformat())
    conn.execute(
        """
        UPDATE knowledge_inbox
        SET write_status = 'done',
            attempt_count = 0,
            claimed_by = '',
            claimed_at = '',
            next_retry_at = '',
            last_error = '',
            updated_at = ?
        WHERE id = ?
        """,
        (now_value, str(inbox_id or "").strip()),
    )
    conn.commit()

def mark_knowledge_inbox_failed(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    stage: str,
    error_message: str,
    retry_after_seconds: int = 0,
    max_attempts: int = 3,
    error_kind: str | None = None,
    provenance_updates: dict[str, Any] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    stage_config = _resolve_inbox_stage(stage)
    now_dt = datetime.now().astimezone() if not now else datetime.fromisoformat(str(now))
    now_value = now_dt.isoformat()
    normalized_inbox_id = str(inbox_id or "").strip()
    row = conn.execute(
        "SELECT attempt_count FROM knowledge_inbox WHERE id = ?",
        (normalized_inbox_id,),
    ).fetchone()
    current_attempts = int((row["attempt_count"] if row and not isinstance(row, tuple) else (row[0] if row else 0)) or 0)
    next_attempts = current_attempts + 1
    terminal = next_attempts >= max(1, int(max_attempts))
    next_status = "dead_letter" if terminal else "failed"
    next_retry_at = ""
    if not terminal and int(retry_after_seconds) > 0:
        retry_at_ts = now_dt.timestamp() + int(retry_after_seconds)
        next_retry_at = datetime.fromtimestamp(retry_at_ts, tz=now_dt.tzinfo).isoformat()
    normalized_error_kind = str(error_kind or "").strip()
    merged_updates = dict(provenance_updates or {})
    if normalized_error_kind:
        normalized_stage = str(stage or "").strip().lower()
        merged_updates.setdefault("last_error_kind", normalized_error_kind)
        if normalized_stage:
            merged_updates.setdefault(f"{normalized_stage}_error_kind", normalized_error_kind)
            merged_updates.setdefault(f"{normalized_stage}_retry_after_seconds", max(int(retry_after_seconds or 0), 0))
            merged_updates.setdefault(f"{normalized_stage}_max_attempts", max(int(max_attempts or 1), 1))
    merged_provenance = _merge_knowledge_inbox_provenance(
        conn,
        inbox_id=normalized_inbox_id,
        updates=merged_updates or None,
    )
    conn.execute(
        f"""
        UPDATE knowledge_inbox
        SET {stage_config["column"]} = ?,
            attempt_count = ?,
            next_retry_at = ?,
            claimed_by = '',
            claimed_at = '',
            provenance_json = CASE WHEN ? IS NULL THEN provenance_json ELSE ? END,
            last_error = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (
            next_status,
            next_attempts,
            next_retry_at,
            merged_provenance,
            str(merged_provenance or ""),
            str(error_message or "").strip(),
            now_value,
            normalized_inbox_id,
        ),
    )
    conn.commit()
    return {
        "status": next_status,
        "attempt_count": next_attempts,
        "next_retry_at": next_retry_at,
    }

def list_knowledge_inbox_backlog(
    conn: sqlite3.Connection,
    *,
    stage: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM knowledge_inbox"
    params: list[Any] = []
    if stage:
        stage_config = _resolve_inbox_stage(stage)
        query += f" WHERE {stage_config['column']} IN ('pending', 'failed', 'processing', 'dead_letter')"
    query += f" ORDER BY {_knowledge_inbox_order_sql()} LIMIT ?"
    params.append(max(1, int(limit)))
    rows = conn.execute(query, params).fetchall()
    return [_row_to_dict(row) for row in rows]

def list_knowledge_inbox_dead_letters(
    conn: sqlite3.Connection,
    *,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    effective_lane_sql = _knowledge_inbox_effective_lane_sql()
    lane_clause = ""
    lane_params: list[Any] = []
    if lane_filter and lane_filter != "all":
        lane_clause = f"AND {effective_lane_sql} = ?"
        lane_params.append(str(lane_filter).strip())
    failure_clause = ""
    failure_params: list[Any] = []
    normalized_failure_stage = str(failure_stage_filter or "").strip().lower()
    if normalized_failure_stage in {"extract", "triage", "write"}:
        failure_clause = f"AND {normalized_failure_stage}_status = 'dead_letter'"
    else:
        failure_clause = (
            "AND (extract_status = 'dead_letter'"
            " OR triage_status = 'dead_letter'"
            " OR write_status = 'dead_letter')"
        )
    params: list[Any] = [*lane_params, *failure_params, max(1, int(limit)), max(0, int(offset))]
    rows = conn.execute(
        f"""
        SELECT *
        FROM knowledge_inbox
        WHERE 1=1
          {lane_clause}
          {failure_clause}
        ORDER BY updated_at DESC, created_at DESC
        LIMIT ? OFFSET ?
        """,
        params,
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def count_knowledge_inbox_dead_letters(
    conn: sqlite3.Connection,
    *,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
) -> int:
    effective_lane_sql = _knowledge_inbox_effective_lane_sql()
    lane_clause = ""
    lane_params: list[Any] = []
    if lane_filter and lane_filter != "all":
        lane_clause = f"AND {effective_lane_sql} = ?"
        lane_params.append(str(lane_filter).strip())
    failure_clause = ""
    normalized_failure_stage = str(failure_stage_filter or "").strip().lower()
    if normalized_failure_stage in {"extract", "triage", "write"}:
        failure_clause = f"AND {normalized_failure_stage}_status = 'dead_letter'"
    else:
        failure_clause = (
            "AND (extract_status = 'dead_letter'"
            " OR triage_status = 'dead_letter'"
            " OR write_status = 'dead_letter')"
        )
    params: list[Any] = [*lane_params]
    row = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM knowledge_inbox
        WHERE 1=1
          {lane_clause}
          {failure_clause}
        """,
        params,
    ).fetchone()
    return int((row[0] if row else 0) or 0)


def get_knowledge_inbox_item(conn: sqlite3.Connection, inbox_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM knowledge_inbox WHERE id = ?",
        (str(inbox_id or "").strip(),),
    ).fetchone()
    return _row_to_dict(row) if row is not None else None

def _merge_knowledge_inbox_provenance(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    updates: dict[str, Any] | None,
) -> str | None:
    if not updates:
        return None
    current = get_knowledge_inbox_item(conn, inbox_id) or {}
    provenance = dict(current.get("provenance") or {})
    for key, value in dict(updates).items():
        normalized_key = str(key or "").strip()
        if not normalized_key:
            continue
        if value is None:
            provenance.pop(normalized_key, None)
            continue
        provenance[normalized_key] = value
    return _json_to_string(provenance, default={})

def patch_knowledge_inbox_provenance(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    provenance_updates: dict[str, Any],
    now: str | None = None,
) -> bool:
    """Merge provenance_updates into the existing provenance_json for a given inbox row.

    Only writes; does not change any status column. Safe to call at enqueue time
    before the worker claims the item.

    Returns True if the row was found and updated, False otherwise.
    """
    if not provenance_updates:
        return False
    normalized_id = str(inbox_id or "").strip()
    if not normalized_id:
        return False
    merged_provenance = _merge_knowledge_inbox_provenance(
        conn, inbox_id=normalized_id, updates=provenance_updates
    )
    if merged_provenance is None:
        return False
    now_value = str(now or datetime.now().astimezone().isoformat())
    cursor = conn.execute(
        """
        UPDATE knowledge_inbox
        SET provenance_json = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (str(merged_provenance), now_value, normalized_id),
    )
    conn.commit()
    return bool(cursor.rowcount)


def rescue_knowledge_inbox_dead_letter(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    stage: str,
    request_id: str,
    dry_run: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """将 knowledge_inbox dead letter item 的指定 stage 重置回 pending，触发重试。

    成功后：
      - {stage}_status 重置为 'pending'
      - attempt_count 重置为 0
      - last_error / claimed_by / claimed_at / next_retry_at 清空
      - provenance["rescue_receipts"][request_id] 写入 rescue 记录

    非可重试检查：
      - 若 provenance["last_error_kind"] 属于 _STRUCTURAL_NON_RETRYABLE_ERROR_KINDS，
        或 provenance["ignored"] 为 True，则返回 rescue_result="non_retryable"。

    dry_run=True：完整检查可重试性但不写 DB。

    幂等：同一 request_id 重复调用，直接返回 idempotent_replay=True + 首次结果。
    若 item 不存在或 stage 不是 dead_letter → rescue_result="no_op"。

    Returns dict：
    {
        "status": "ok" | "error",
        "inbox_id": "...",
        "request_id": "...",
        "idempotent_replay": bool,
        "dry_run": bool,
        "rescue_result": "success" | "no_op" | "non_retryable",
        "non_retryable_reason": "...",   # 仅 non_retryable 时非空
        "stage": "...",
        "error": "...",
    }
    """
    normalized_id = str(inbox_id or "").strip()
    normalized_stage = str(stage or "").strip().lower()

    if not normalized_id:
        return {
            "status": "error",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "error",
            "non_retryable_reason": "",
            "stage": normalized_stage,
            "error": "inbox_id is required",
        }
    if normalized_stage not in {"extract", "triage", "write"}:
        return {
            "status": "error",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "error",
            "non_retryable_reason": "",
            "stage": normalized_stage,
            "error": f"invalid stage '{normalized_stage}', must be extract|triage|write",
        }

    now_value = str(now or datetime.now().astimezone().isoformat())
    stage_column = f"{normalized_stage}_status"

    item = get_knowledge_inbox_item(conn, normalized_id)
    if item is None:
        return {
            "status": "ok",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "no_op",
            "non_retryable_reason": "",
            "stage": normalized_stage,
            "error": "item not found",
        }

    # 幂等检查
    provenance = dict(item.get("provenance") or {})
    rescue_receipts = dict(provenance.get("rescue_receipts") or {})
    if str(request_id or "") in rescue_receipts:
        stored = dict(rescue_receipts[str(request_id or "")])
        return {
            "status": "ok",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": True,
            "dry_run": dry_run,
            "rescue_result": str(stored.get("rescue_result") or "success"),
            "non_retryable_reason": str(stored.get("non_retryable_reason") or ""),
            "stage": normalized_stage,
            "error": "",
        }

    # 结构性不可重试检查：拦截无效 rescue
    last_error_kind = str(provenance.get("last_error_kind") or "")
    is_ignored = bool(provenance.get("ignored"))
    if last_error_kind in _STRUCTURAL_NON_RETRYABLE_ERROR_KINDS or is_ignored:
        non_retryable_reason = (
            f"last_error_kind={last_error_kind}"
            if last_error_kind in _STRUCTURAL_NON_RETRYABLE_ERROR_KINDS
            else "ignored=True"
        )
        rescue_receipts[str(request_id or "")] = {
            "rescue_result": "non_retryable",
            "stage": normalized_stage,
            "rescued_at": now_value,
            "non_retryable_reason": non_retryable_reason,
        }
        provenance["rescue_receipts"] = rescue_receipts
        if not dry_run:
            conn.execute(
                "UPDATE knowledge_inbox SET provenance_json = ?, updated_at = ? WHERE id = ?",
                (_json_to_string(provenance, default={}), now_value, normalized_id),
            )
            conn.commit()
        return {
            "status": "ok",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "non_retryable",
            "non_retryable_reason": non_retryable_reason,
            "stage": normalized_stage,
            "error": "",
        }

    # 只 rescue 真正是 dead_letter 的 stage（no_op 若 stage 状态不是 dead_letter）
    current_stage_status = str(item.get(stage_column) or "")
    rescue_result = "success" if current_stage_status == "dead_letter" else "no_op"

    if rescue_result == "success" and not dry_run:
        conn.execute(
            f"""
            UPDATE knowledge_inbox
            SET {stage_column} = 'pending',
                attempt_count = 0,
                last_error = '',
                claimed_by = '',
                claimed_at = '',
                next_retry_at = '',
                updated_at = ?
            WHERE id = ?
            """,
            (now_value, normalized_id),
        )

    # 写 receipt 到 provenance
    rescue_receipts[str(request_id or "")] = {
        "rescue_result": rescue_result,
        "stage": normalized_stage,
        "rescued_at": now_value,
        "previous_status": current_stage_status,
    }
    provenance["rescue_receipts"] = rescue_receipts
    if not dry_run:
        conn.execute(
            "UPDATE knowledge_inbox SET provenance_json = ?, updated_at = ? WHERE id = ?",
            (_json_to_string(provenance, default={}), now_value, normalized_id),
        )
        conn.commit()

    return {
        "status": "ok",
        "inbox_id": normalized_id,
        "request_id": request_id,
        "idempotent_replay": False,
        "dry_run": dry_run,
        "rescue_result": rescue_result,
        "non_retryable_reason": "",
        "stage": normalized_stage,
        "error": "",
    }


def ignore_knowledge_inbox_dead_letter(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    reason: str,
    request_id: str,
    now: str | None = None,
) -> dict[str, Any]:
    """将 knowledge_inbox dead letter item 标记为"人工忽略"，不再自动 retry。

    仅写 provenance（不改 status），让上层管理工具知道这条 dead letter 已经过人工决策。
      provenance["ignored"] = True
      provenance["ignore_reason"] = reason
      provenance["ignore_at"] = now
      provenance["ignore_request_id"] = request_id

    幂等：同一 request_id 重复调用，返回 idempotent_replay=True。
    若 item 不存在 → status="ok", ignore_result="no_op"。

    Returns dict：
    {
        "status": "ok" | "error",
        "inbox_id": "...",
        "request_id": "...",
        "idempotent_replay": bool,
        "ignore_result": "success" | "no_op",
        "error": "...",
    }
    """
    normalized_id = str(inbox_id or "").strip()
    if not normalized_id:
        return {
            "status": "error",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "ignore_result": "error",
            "error": "inbox_id is required",
        }

    now_value = str(now or datetime.now().astimezone().isoformat())

    item = get_knowledge_inbox_item(conn, normalized_id)
    if item is None:
        return {
            "status": "ok",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": False,
            "ignore_result": "no_op",
            "error": "item not found",
        }

    provenance = dict(item.get("provenance") or {})

    # 幂等检查
    if str(provenance.get("ignore_request_id") or "") == str(request_id or ""):
        return {
            "status": "ok",
            "inbox_id": normalized_id,
            "request_id": request_id,
            "idempotent_replay": True,
            "ignore_result": "success",
            "error": "",
        }

    provenance["ignored"] = True
    provenance["ignore_reason"] = str(reason or "").strip()
    provenance["ignore_at"] = now_value
    provenance["ignore_request_id"] = str(request_id or "")

    conn.execute(
        "UPDATE knowledge_inbox SET provenance_json = ?, updated_at = ? WHERE id = ?",
        (_json_to_string(provenance, default={}), now_value, normalized_id),
    )
    conn.commit()

    return {
        "status": "ok",
        "inbox_id": normalized_id,
        "request_id": request_id,
        "idempotent_replay": False,
        "ignore_result": "success",
        "error": "",
    }


__all__ = ['DEFAULT_KNOWLEDGE_STALE_CLAIM_MINUTES', '_STRUCTURAL_NON_RETRYABLE_ERROR_KINDS', '_normalize_inbox_item', '_normalize_cleanup_provenance', '_find_existing_inbox_item', '_resolve_inbox_stage', '_default_knowledge_inbox_lane', '_default_knowledge_inbox_priority', '_knowledge_inbox_youtube_url_sql', '_knowledge_inbox_effective_lane_sql', '_knowledge_inbox_order_sql', 'enqueue_knowledge_inbox_item', 'claim_knowledge_inbox_items', 'requeue_stale_knowledge_inbox_claims', 'mark_knowledge_inbox_extract_done', 'mark_knowledge_inbox_triage_done', 'mark_knowledge_inbox_write_done', 'mark_knowledge_inbox_failed', 'list_knowledge_inbox_backlog', 'list_knowledge_inbox_dead_letters', 'count_knowledge_inbox_dead_letters', 'get_knowledge_inbox_item', '_merge_knowledge_inbox_provenance', 'patch_knowledge_inbox_provenance', 'rescue_knowledge_inbox_dead_letter', 'ignore_knowledge_inbox_dead_letter']
