"""Manual event operations for World Intelligence.

Provides human-driven corrections to LLM-produced event clustering:
- merge: combine two events (source absorbed into target)
- split: create a new event from an existing one
- relink: reassign an event as an incremental update of another

All mutations are recorded as event_updates for full audit trail.
Manual corrections are also logged to world_intel_manual_corrections for
few-shot learning feedback.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from services.app.world_intelligence_config import IMPORTANCE_ORDER
from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_duplicate_candidates import (
    resolve_world_intel_duplicate_candidates_after_merge_conn,
)
from services.app.world_intelligence_models import canonical_domain, extract_keywords, normalize_title


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gen_id() -> str:
    return "wi_" + uuid.uuid4().hex[:12]


def _normalize_thread_alias_value(*, alias_kind: str, value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if alias_kind == "title":
        return normalize_title(raw)
    return raw


def _dedupe_non_empty_text(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def _source_identity(*, publisher: str | None = None, url: str | None = None) -> str:
    publisher_identity = normalize_title(str(publisher or ""))
    if publisher_identity:
        return publisher_identity
    return canonical_domain(str(url or ""), publisher=publisher)


def _count_independent_event_sources(conn, event_ids: list[str]) -> tuple[int, set[str]]:
    normalized_ids = [str(event_id or "").strip() for event_id in event_ids if str(event_id or "").strip()]
    if not normalized_ids:
        return 0, set()
    placeholders = ",".join("?" for _ in normalized_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, publisher, url
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        """,
        tuple(normalized_ids),
    ).fetchall()
    identities: set[str] = set()
    covered_event_ids: set[str] = set()
    for row in rows:
        identity = _source_identity(publisher=str(row[1] or ""), url=str(row[2] or ""))
        if identity:
            identities.add(identity)
        covered_event_ids.add(str(row[0] or ""))
    return len(identities), covered_event_ids


def _merged_source_count_from_sources_or_legacy(conn, *, source: dict[str, Any], target: dict[str, Any]) -> int:
    independent_count, covered_event_ids = _count_independent_event_sources(
        conn,
        [str(source.get("event_id") or ""), str(target.get("event_id") or "")],
    )
    expected_event_ids = {
        str(source.get("event_id") or "").strip(),
        str(target.get("event_id") or "").strip(),
    }
    expected_event_ids.discard("")
    if independent_count > 0 and expected_event_ids.issubset(covered_event_ids):
        return independent_count
    return int(target.get("source_count") or 0) + int(source.get("source_count") or 0)


def _record_thread_alias(
    conn,
    *,
    event_id: str,
    alias_kind: str,
    alias_value: str,
    now: str,
) -> None:
    normalized_value = _normalize_thread_alias_value(alias_kind=alias_kind, value=alias_value)
    raw_value = str(alias_value or "").strip()
    if not event_id or not normalized_value or not raw_value:
        return
    conn.execute(
        """
        INSERT INTO world_intel_thread_aliases (
            event_id, alias_kind, alias_value, normalized_value, first_seen_at, last_seen_at, hit_count
        ) VALUES (?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT(event_id, alias_kind, normalized_value) DO UPDATE SET
            alias_value = excluded.alias_value,
            last_seen_at = excluded.last_seen_at,
            hit_count = world_intel_thread_aliases.hit_count + 1
        """,
        (event_id, alias_kind, raw_value, normalized_value, now, now),
    )


def _list_thread_alias_values(conn, *, event_id: str, alias_kind: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT alias_value
        FROM world_intel_thread_aliases
        WHERE event_id = ? AND alias_kind = ?
        ORDER BY last_seen_at DESC, first_seen_at ASC
        """,
        (event_id, alias_kind),
    ).fetchall()
    return _dedupe_non_empty_text([str(row[0] or "") for row in rows])


def _collect_recent_update_titles(conn, *, event_id: str, limit: int = 6) -> list[str]:
    rows = conn.execute(
        """
        SELECT title_cn, title_original
        FROM world_intel_event_updates
        WHERE event_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (event_id, max(int(limit or 0), 1)),
    ).fetchall()
    values: list[str] = []
    for row in rows:
        values.extend([str(row[0] or ""), str(row[1] or "")])
    return _dedupe_non_empty_text(values)


def _load_memory_event(conn, *, event_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT event_id, story_key, title_cn, title_original, summary_cn,
               main_category, topic_tags_json, importance_judgement,
               continuity_state, first_seen_at, last_seen_at,
               last_material_update_at, active_in_window
        FROM world_intel_events
        WHERE event_id = ?
        """,
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        topic_tags = json.loads(row[6] or "[]")
    except (TypeError, json.JSONDecodeError):
        topic_tags = []
    return {
        "event_id": str(row[0] or ""),
        "story_key": str(row[1] or ""),
        "title_cn": str(row[2] or ""),
        "title_original": str(row[3] or ""),
        "summary_cn": str(row[4] or ""),
        "main_category": str(row[5] or ""),
        "topic_tags": list(topic_tags or []),
        "importance_judgement": str(row[7] or "medium"),
        "continuity_state": str(row[8] or ""),
        "first_seen_at": str(row[9] or ""),
        "last_seen_at": str(row[10] or ""),
        "last_material_update_at": str(row[11] or ""),
        "active_in_window": int(row[12] or 0),
    }


def _build_thread_recall_text(*, event: dict[str, Any], alias_titles: list[str], recent_titles: list[str]) -> str:
    topic_tags = [str(tag or "").strip() for tag in list(event.get("topic_tags") or []) if str(tag or "").strip()]
    return " | ".join(
        _dedupe_non_empty_text(
            [
                str(event.get("title_cn") or ""),
                str(event.get("title_original") or ""),
                str(event.get("summary_cn") or ""),
                str(event.get("main_category") or ""),
                " ".join(topic_tags),
                *list(alias_titles or [])[:8],
                *list(recent_titles or [])[:8],
            ]
        )[:16]
    )


def _sync_event_thread_memory(
    conn,
    *,
    event_id: str,
    now: str,
    extra_story_aliases: list[str] | None = None,
    extra_title_aliases: list[str] | None = None,
) -> None:
    event = _load_memory_event(conn, event_id=event_id)
    if event is None:
        return
    now_value = str(now or _now_iso())
    for story_key in _dedupe_non_empty_text(
        [
            str(event.get("story_key") or ""),
            *list(extra_story_aliases or []),
        ]
    ):
        _record_thread_alias(conn, event_id=event_id, alias_kind="story_key", alias_value=story_key, now=now_value)
    for title in _dedupe_non_empty_text(
        [
            str(event.get("title_cn") or ""),
            str(event.get("title_original") or ""),
            *list(extra_title_aliases or []),
        ]
    ):
        _record_thread_alias(conn, event_id=event_id, alias_kind="title", alias_value=title, now=now_value)

    alias_story_keys = _list_thread_alias_values(conn, event_id=event_id, alias_kind="story_key")
    alias_titles = _list_thread_alias_values(conn, event_id=event_id, alias_kind="title")
    recent_titles = _collect_recent_update_titles(conn, event_id=event_id)
    conn.execute(
        """
        INSERT INTO world_intel_thread_memory (
            event_id, canonical_story_key, title_cn, title_original, summary_cn, normalized_title,
            main_category, topic_tags_json, alias_story_keys_json, alias_titles_json, recent_titles_json,
            recall_text, continuity_state, importance_judgement, first_seen_at, last_seen_at,
            last_material_update_at, active_in_window, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id) DO UPDATE SET
            canonical_story_key = excluded.canonical_story_key,
            title_cn = excluded.title_cn,
            title_original = excluded.title_original,
            summary_cn = excluded.summary_cn,
            normalized_title = excluded.normalized_title,
            main_category = excluded.main_category,
            topic_tags_json = excluded.topic_tags_json,
            alias_story_keys_json = excluded.alias_story_keys_json,
            alias_titles_json = excluded.alias_titles_json,
            recent_titles_json = excluded.recent_titles_json,
            recall_text = excluded.recall_text,
            continuity_state = excluded.continuity_state,
            importance_judgement = excluded.importance_judgement,
            first_seen_at = excluded.first_seen_at,
            last_seen_at = excluded.last_seen_at,
            last_material_update_at = excluded.last_material_update_at,
            active_in_window = excluded.active_in_window,
            updated_at = excluded.updated_at
        """,
        (
            event_id,
            str(event.get("story_key") or ""),
            str(event.get("title_cn") or ""),
            str(event.get("title_original") or ""),
            str(event.get("summary_cn") or ""),
            normalize_title(str(event.get("title_original") or event.get("title_cn") or "")),
            str(event.get("main_category") or ""),
            json.dumps(list(event.get("topic_tags") or []), ensure_ascii=False),
            json.dumps(alias_story_keys, ensure_ascii=False),
            json.dumps(alias_titles, ensure_ascii=False),
            json.dumps(recent_titles, ensure_ascii=False),
            _build_thread_recall_text(event=event, alias_titles=alias_titles, recent_titles=recent_titles),
            str(event.get("continuity_state") or ""),
            str(event.get("importance_judgement") or "medium"),
            str(event.get("first_seen_at") or now_value),
            str(event.get("last_seen_at") or now_value),
            str(event.get("last_material_update_at") or now_value),
            int(event.get("active_in_window") or 0),
            now_value,
        ),
    )


def _mark_thread_memory_inactive(conn, *, event_id: str, now: str) -> None:
    conn.execute(
        """
        UPDATE world_intel_thread_memory
        SET active_in_window = 0, updated_at = ?
        WHERE event_id = ?
        """,
        (str(now or _now_iso()), event_id),
    )


def _load_event_from_conn(conn, event_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT event_id, story_key, title_cn, title_original, summary_cn,
               main_category, topic_tags_json, importance_judgement,
               continuity_state, source_mix_json, source_count,
               first_seen_at, last_seen_at, primary_geo,
               window_bucket_week, window_bucket_month,
               active_in_window, read_state,
               event_version, merged_into_event_id, governance_state
        FROM world_intel_events
        WHERE event_id = ?
        """,
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "event_id": row[0],
        "story_key": row[1],
        "title_cn": row[2],
        "title_original": row[3],
        "summary_cn": row[4],
        "main_category": row[5],
        "topic_tags_json": row[6],
        "importance_judgement": row[7],
        "continuity_state": row[8],
        "source_mix_json": row[9],
        "source_count": row[10],
        "first_seen_at": row[11],
        "last_seen_at": row[12],
        "primary_geo": row[13],
        "window_bucket_week": row[14],
        "window_bucket_month": row[15],
        "active_in_window": row[16],
        "read_state": row[17],
        "event_version": row[18],
        "merged_into_event_id": row[19],
        "governance_state": row[20],
    }


def _load_event(db_path: str, event_id: str) -> dict[str, Any] | None:
    with connect_world_intelligence_db(db_path) as conn:
        return _load_event_from_conn(conn, event_id)


def _record_audit_update(
    conn,
    *,
    event_id: str,
    story_key: str,
    update_kind: str,
    title_cn: str,
    title_original: str,
    summary_cn: str,
    importance: str,
    now: str,
) -> str:
    update_id = _gen_id()
    conn.execute(
        """
        INSERT INTO world_intel_event_updates (
            update_id, event_id, story_key, update_kind,
            title_cn, title_original, summary_cn,
            source_count, sources_json, published_at,
            continuity_state, material_update_reason,
            importance_judgement, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, '[]', ?, '', ?, ?, ?)
        """,
        (
            update_id,
            event_id,
            story_key,
            update_kind,
            title_cn,
            title_original,
            summary_cn,
            now,
            update_kind,
            importance,
            now,
        ),
    )
    return update_id


# ---------------------------------------------------------------------------
# Manual corrections logging table
# ---------------------------------------------------------------------------


def init_manual_corrections_table(db_path: str) -> None:
    """Ensure the manual corrections table exists.

    The DDL lives in ``init_world_intelligence_tables`` (the declared
    schema root).  This thin wrapper guarantees the table is present
    regardless of call order.
    """
    init_world_intelligence_tables(db_path)


def _log_correction(
    conn,
    *,
    operation_type: str,
    source_event_id: str,
    target_event_id: str = "",
    source_title: str = "",
    target_title: str = "",
    source_story_key: str = "",
    target_story_key: str = "",
    operator: str = "manual",
    reason: str = "",
    candidate_snapshot: dict[str, Any] | None = None,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
    superseded_by_correction_id: str = "",
    idempotency_key: str = "",
    now: str,
) -> str:
    correction_id = _gen_id()
    conn.execute(
        """
        INSERT INTO world_intel_manual_corrections (
            correction_id, operation_type,
            source_event_id, target_event_id,
            source_title, target_title,
            source_story_key, target_story_key,
            operator, reason, candidate_snapshot_json,
            before_state_json, after_state_json,
            superseded_by_correction_id, idempotency_key,
            created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            correction_id,
            operation_type,
            source_event_id,
            target_event_id,
            source_title,
            target_title,
            source_story_key,
            target_story_key,
            operator,
            str(reason or "").strip(),
            json.dumps(dict(candidate_snapshot or {}), ensure_ascii=False, sort_keys=True),
            json.dumps(dict(before_state or {}), ensure_ascii=False, sort_keys=True),
            json.dumps(dict(after_state or {}), ensure_ascii=False, sort_keys=True),
            str(superseded_by_correction_id or "").strip(),
            str(idempotency_key or "").strip(),
            now,
        ),
    )
    return correction_id


# ---------------------------------------------------------------------------
# Search events for manual ops
# ---------------------------------------------------------------------------


def search_events_for_manual_ops(
    db_path: str, *, keyword: str, limit: int = 10
) -> list[dict[str, Any]]:
    """Search active events by keyword for manual ops UI.

    Matches against title_cn, title_original, and summary_cn.
    Returns a list of dicts with event metadata.
    """
    init_world_intelligence_tables(db_path)
    query = str(keyword or "").strip()
    if not query:
        return []
    pattern = f"%{query}%"
    query_keywords = {token for token in extract_keywords(query, limit=6) if token != "misc"}
    candidate_limit = max(int(limit or 10) * 6, int(limit or 10), 10)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT event_id, title_cn, title_original,
                   substr(summary_cn, 1, 60) AS summary_cn,
                   main_category, importance_judgement,
                   source_count, continuity_state,
                   COALESCE(event_version, 1) AS event_version,
                   COALESCE(NULLIF(last_material_update_at, ''), NULLIF(last_seen_at, ''), created_at, '') AS sort_time
            FROM world_intel_events
            WHERE active_in_window = 1
              AND (title_cn LIKE ? OR title_original LIKE ? OR summary_cn LIKE ?)
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (pattern, pattern, pattern, candidate_limit),
        ).fetchall()
    ranked_candidates = sorted(
        (
            {
                "event_id": row[0],
                "title_cn": row[1],
                "title_original": row[2],
                "summary_cn": row[3],
                "main_category": row[4],
                "importance_judgement": row[5],
                "source_count": int(row[6] or 0),
                "continuity_state": row[7],
                "event_version": int(row[8] or 1),
                "sort_time": str(row[9] or ""),
            }
            for row in rows
        ),
        key=lambda item: _manual_ops_search_rank(
            item,
            query=query,
            query_keywords=query_keywords,
        ),
        reverse=True,
    )
    collapsed = _collapse_manual_ops_near_duplicates(ranked_candidates)
    return collapsed[: max(1, int(limit or 10))]


def _manual_ops_search_rank(
    item: dict[str, Any],
    *,
    query: str,
    query_keywords: set[str],
) -> tuple[int, int, int, int, str, str]:
    title = str(item.get("title_cn") or item.get("title_original") or "")
    title_normalized = normalize_title(title)
    summary_normalized = normalize_title(str(item.get("summary_cn") or ""))
    query_normalized = normalize_title(query)
    title_contains = 1 if query_normalized and query_normalized in title_normalized else 0
    summary_contains = 1 if query_normalized and query_normalized in summary_normalized else 0
    title_keyword_overlap = len(set(extract_keywords(title, limit=6)) & set(query_keywords))
    importance_score = int(IMPORTANCE_ORDER.get(str(item.get("importance_judgement") or "low"), 0))
    return (
        title_contains,
        title_keyword_overlap,
        summary_contains,
        importance_score * 100 + int(item.get("source_count") or 0),
        str(item.get("sort_time") or ""),
        str(item.get("event_id") or ""),
    )


def _collapse_manual_ops_near_duplicates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    seen_per_theme: dict[str, int] = {}
    for item in list(candidates or []):
        theme_key = _manual_ops_theme_key(item)
        seen = seen_per_theme.get(theme_key, 0)
        if seen >= 2:
            continue
        seen_per_theme[theme_key] = seen + 1
        kept.append(item)
    return kept


def _manual_ops_theme_key(item: dict[str, Any]) -> str:
    title = normalize_title(str(item.get("title_cn") or item.get("title_original") or ""))
    cjk_chars = "".join(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]", title))
    if len(cjk_chars) >= 6:
        return f"cjk:{cjk_chars[:6]}"
    tokens = re.findall(r"[a-z0-9]+", title)
    if tokens:
        return f"latin:{'|'.join(tokens[:3])}"
    return f"event:{str(item.get('event_id') or '')}"


# ---------------------------------------------------------------------------
# Few-shot corrections retrieval
# ---------------------------------------------------------------------------


def get_recent_corrections(db_path: str, *, limit: int = 10) -> list[dict]:
    """Return recent manual corrections for few-shot learning."""
    init_manual_corrections_table(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT correction_id, operation_type, source_event_id, target_event_id,
                   source_title, target_title, created_at
            FROM world_intel_manual_corrections
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            "correction_id": r[0],
            "operation_type": r[1],
            "source_event_id": r[2],
            "target_event_id": r[3],
            "source_title": r[4],
            "target_title": r[5],
            "created_at": r[6],
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Transactional mutation helpers
# ---------------------------------------------------------------------------


def _manual_merge_events_tx(
    conn,
    *,
    source_event_id: str,
    target_event_id: str,
    operator: str = "manual",
    now: str | None = None,
    source_event: dict[str, Any] | None = None,
    target_event: dict[str, Any] | None = None,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    source = dict(source_event or _load_event_from_conn(conn, source_event_id) or {})
    target = dict(target_event or _load_event_from_conn(conn, target_event_id) or {})
    if not source:
        return {"ok": False, "error": f"source event {source_event_id} not found"}
    if not target:
        return {"ok": False, "error": f"target event {target_event_id} not found"}
    if source_event_id == target_event_id:
        return {"ok": False, "error": "source and target must be different events"}
    if int(source.get("active_in_window") or 0) != 1:
        return {"ok": False, "error": f"source event {source_event_id} is inactive"}
    if int(target.get("active_in_window") or 0) != 1:
        return {"ok": False, "error": f"target event {target_event_id} is inactive"}
    now_value = str(now or _now_iso())
    context = dict(correction_context or {})
    first_seen = min(source.get("first_seen_at") or now_value, target.get("first_seen_at") or now_value)
    last_seen = max(source.get("last_seen_at") or now_value, target.get("last_seen_at") or now_value)

    try:
        target_mix = set(json.loads(target.get("source_mix_json") or "[]"))
    except (json.JSONDecodeError, TypeError):
        target_mix = set()
    try:
        source_mix = set(json.loads(source.get("source_mix_json") or "[]"))
    except (json.JSONDecodeError, TypeError):
        source_mix = set()
    merged_mix = sorted(target_mix | source_mix)
    new_source_count = _merged_source_count_from_sources_or_legacy(conn, source=source, target=target)

    conn.execute(
        """
        UPDATE world_intel_events
        SET first_seen_at = ?,
            last_seen_at = ?,
            source_mix_json = ?,
            source_count = ?,
            continuity_state = 'continuing',
            last_material_update_at = ?,
            material_update_reason = 'manual_merge',
            event_version = COALESCE(event_version, 1) + 1,
            governance_state = 'stable'
        WHERE event_id = ?
        """,
        (first_seen, last_seen, json.dumps(merged_mix), new_source_count, now_value, target_event_id),
    )
    conn.execute(
        """
        UPDATE world_intel_event_updates
        SET event_id = ?
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    conn.execute(
        """
        UPDATE OR IGNORE world_intel_event_sources
        SET event_id = ?
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    conn.execute("DELETE FROM world_intel_event_sources WHERE event_id = ?", (source_event_id,))
    conn.execute(
        """
        UPDATE world_intel_events
        SET active_in_window = 0,
            merged_into_event_id = ?,
            governance_state = 'merged',
            event_version = COALESCE(event_version, 1) + 1
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    try:
        conn.execute(
            """
            UPDATE OR IGNORE world_intel_entity_links
            SET event_id = ?
            WHERE event_id = ?
            """,
            (target_event_id, source_event_id),
        )
        conn.execute("DELETE FROM world_intel_entity_links WHERE event_id = ?", (source_event_id,))
    except Exception:
        pass

    _record_audit_update(
        conn,
        event_id=target_event_id,
        story_key=str(target.get("story_key") or ""),
        update_kind="manual_merge",
        title_cn=str(target.get("title_cn") or ""),
        title_original=str(target.get("title_original") or ""),
        summary_cn=f"手动合并: {source_event_id} → {target_event_id} (operator={operator})",
        importance=str(target.get("importance_judgement") or "medium"),
        now=now_value,
    )
    try:
        resolved_duplicates = resolve_world_intel_duplicate_candidates_after_merge_conn(
            conn,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            actor=operator,
            now_text=now_value,
        )
    except sqlite3.OperationalError:
        # 表尚未创建（旧 schema 升级前）。忽略。
        resolved_duplicates = {
            "resolved_duplicate_candidate_count": 0,
            "resolved_duplicate_candidate_ids": [],
        }
    target_after = _load_event_from_conn(conn, target_event_id) or {}
    source_after = _load_event_from_conn(conn, source_event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="merge",
        source_event_id=source_event_id,
        target_event_id=target_event_id,
        source_title=str(source.get("title_cn") or ""),
        target_title=str(target.get("title_cn") or ""),
        source_story_key=str(source.get("story_key") or ""),
        target_story_key=str(target.get("story_key") or ""),
        operator=operator,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(context.get("before_state") or {}),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": source_event_id,
                "target_event_id": target_event_id,
                "source_version": int(source_after.get("event_version") or 0),
                "target_version": int(target_after.get("event_version") or 0),
                "source_governance_state": str(source_after.get("governance_state") or ""),
                "target_governance_state": str(target_after.get("governance_state") or ""),
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now_value,
    )
    _sync_event_thread_memory(
        conn,
        event_id=target_event_id,
        now=now_value,
        extra_story_aliases=[str(source.get("story_key") or "")],
        extra_title_aliases=[str(source.get("title_cn") or ""), str(source.get("title_original") or "")],
    )
    _mark_thread_memory_inactive(conn, event_id=source_event_id, now=now_value)
    return {
        "ok": True,
        "target_event_id": target_event_id,
        "source_deactivated": True,
        "merged_source_count": new_source_count,
        "correction_id": correction_id,
        "resolved_duplicate_candidate_count": int(
            resolved_duplicates.get("resolved_duplicate_candidate_count") or 0
        ),
        "resolved_duplicate_candidate_ids": list(
            resolved_duplicates.get("resolved_duplicate_candidate_ids") or []
        ),
        "memory_rebuild": {"status": "synced", "target_event_id": target_event_id, "source_event_id": source_event_id},
    }


def _manual_relink_as_increment_tx(
    conn,
    *,
    source_event_id: str,
    target_event_id: str,
    operator: str = "manual",
    now: str | None = None,
    source_event: dict[str, Any] | None = None,
    target_event: dict[str, Any] | None = None,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    source = dict(source_event or _load_event_from_conn(conn, source_event_id) or {})
    target = dict(target_event or _load_event_from_conn(conn, target_event_id) or {})
    if not source:
        return {"ok": False, "error": f"source event {source_event_id} not found"}
    if not target:
        return {"ok": False, "error": f"target event {target_event_id} not found"}
    if source_event_id == target_event_id:
        return {"ok": False, "error": "source and target must be different events"}
    if int(source.get("active_in_window") or 0) != 1:
        return {"ok": False, "error": f"source event {source_event_id} is inactive"}

    now_value = str(now or _now_iso())
    context = dict(correction_context or {})
    first_seen = min(source.get("first_seen_at") or now_value, target.get("first_seen_at") or now_value)
    last_seen = max(source.get("last_seen_at") or now_value, target.get("last_seen_at") or now_value)
    try:
        target_mix = set(json.loads(target.get("source_mix_json") or "[]"))
    except (json.JSONDecodeError, TypeError):
        target_mix = set()
    try:
        source_mix = set(json.loads(source.get("source_mix_json") or "[]"))
    except (json.JSONDecodeError, TypeError):
        source_mix = set()
    merged_mix = sorted(target_mix | source_mix)
    new_source_count = _merged_source_count_from_sources_or_legacy(conn, source=source, target=target)

    conn.execute(
        """
        UPDATE world_intel_events
        SET first_seen_at = ?,
            last_seen_at = ?,
            source_mix_json = ?,
            source_count = ?,
            continuity_state = 'continuing',
            last_material_update_at = ?,
            material_update_reason = 'manual_relink',
            event_version = COALESCE(event_version, 1) + 1,
            governance_state = 'stable'
        WHERE event_id = ?
        """,
        (first_seen, last_seen, json.dumps(merged_mix), new_source_count, now_value, target_event_id),
    )
    conn.execute(
        """
        UPDATE world_intel_event_updates
        SET event_id = ?
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    conn.execute(
        """
        UPDATE OR IGNORE world_intel_event_sources
        SET event_id = ?
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    conn.execute("DELETE FROM world_intel_event_sources WHERE event_id = ?", (source_event_id,))
    conn.execute(
        """
        UPDATE world_intel_events
        SET active_in_window = 0,
            merged_into_event_id = ?,
            governance_state = 'merged',
            event_version = COALESCE(event_version, 1) + 1
        WHERE event_id = ?
        """,
        (target_event_id, source_event_id),
    )
    try:
        conn.execute(
            """
            UPDATE OR IGNORE world_intel_entity_links
            SET event_id = ?
            WHERE event_id = ?
            """,
            (target_event_id, source_event_id),
        )
        conn.execute("DELETE FROM world_intel_entity_links WHERE event_id = ?", (source_event_id,))
    except Exception:
        pass

    _record_audit_update(
        conn,
        event_id=target_event_id,
        story_key=str(target.get("story_key") or ""),
        update_kind="manual_relink",
        title_cn=str(source.get("title_cn") or ""),
        title_original=str(source.get("title_original") or ""),
        summary_cn=str(source.get("summary_cn") or ""),
        importance=str(source.get("importance_judgement") or "medium"),
        now=now_value,
    )
    try:
        resolved_duplicates = resolve_world_intel_duplicate_candidates_after_merge_conn(
            conn,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            actor=operator,
            now_text=now_value,
        )
    except sqlite3.OperationalError:
        resolved_duplicates = {
            "resolved_duplicate_candidate_count": 0,
            "resolved_duplicate_candidate_ids": [],
        }
    target_after = _load_event_from_conn(conn, target_event_id) or {}
    source_after = _load_event_from_conn(conn, source_event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="relink",
        source_event_id=source_event_id,
        target_event_id=target_event_id,
        source_title=str(source.get("title_cn") or ""),
        target_title=str(target.get("title_cn") or ""),
        source_story_key=str(source.get("story_key") or ""),
        target_story_key=str(target.get("story_key") or ""),
        operator=operator,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(context.get("before_state") or {}),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": source_event_id,
                "target_event_id": target_event_id,
                "source_version": int(source_after.get("event_version") or 0),
                "target_version": int(target_after.get("event_version") or 0),
                "source_governance_state": str(source_after.get("governance_state") or ""),
                "target_governance_state": str(target_after.get("governance_state") or ""),
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now_value,
    )
    _sync_event_thread_memory(
        conn,
        event_id=target_event_id,
        now=now_value,
        extra_story_aliases=[str(source.get("story_key") or "")],
        extra_title_aliases=[str(source.get("title_cn") or ""), str(source.get("title_original") or "")],
    )
    _mark_thread_memory_inactive(conn, event_id=source_event_id, now=now_value)
    return {
        "ok": True,
        "target_event_id": target_event_id,
        "source_deactivated": True,
        "merged_source_count": new_source_count,
        "relinked_title": str(source.get("title_cn") or ""),
        "correction_id": correction_id,
        "resolved_duplicate_candidate_count": int(
            resolved_duplicates.get("resolved_duplicate_candidate_count") or 0
        ),
        "resolved_duplicate_candidate_ids": list(
            resolved_duplicates.get("resolved_duplicate_candidate_ids") or []
        ),
        "memory_rebuild": {"status": "synced", "target_event_id": target_event_id, "source_event_id": source_event_id},
    }


def _manual_reclassify_event_tx(
    conn,
    *,
    event_id: str,
    new_geo: str | None = None,
    new_category: str | None = None,
    new_importance: str | None = None,
    operator: str = "manual",
    now: str | None = None,
    event: dict[str, Any] | None = None,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if new_geo is None and new_category is None and new_importance is None:
        return {"ok": False, "error": "at least one of new_geo, new_category, new_importance must be set"}
    loaded_event = dict(event or _load_event_from_conn(conn, event_id) or {})
    if not loaded_event:
        return {"ok": False, "error": f"event {event_id} not found"}

    now_value = str(now or _now_iso())
    context = dict(correction_context or {})
    changes: dict[str, Any] = {}
    if new_geo is not None:
        old_geo = loaded_event.get("primary_geo") or ""
        conn.execute("UPDATE world_intel_events SET primary_geo = ? WHERE event_id = ?", (new_geo, event_id))
        conn.execute("DELETE FROM world_intel_event_geo WHERE event_id = ?", (event_id,))
        if new_geo:
            conn.execute(
                "INSERT OR IGNORE INTO world_intel_event_geo (event_id, geo_tag) VALUES (?, ?)",
                (event_id, new_geo),
            )
            if new_geo == "wuxi":
                conn.execute(
                    "INSERT OR IGNORE INTO world_intel_event_geo (event_id, geo_tag) VALUES (?, ?)",
                    (event_id, "china"),
                )
        changes["geo"] = {"old": old_geo, "new": new_geo}
    if new_category is not None:
        old_cat = loaded_event.get("main_category") or ""
        conn.execute("UPDATE world_intel_events SET main_category = ? WHERE event_id = ?", (new_category, event_id))
        changes["category"] = {"old": old_cat, "new": new_category}
    if new_importance is not None:
        old_imp = loaded_event.get("importance_judgement") or ""
        conn.execute(
            "UPDATE world_intel_events SET importance_judgement = ? WHERE event_id = ?",
            (new_importance, event_id),
        )
        changes["importance"] = {"old": old_imp, "new": new_importance}
    if changes:
        conn.execute(
            """
            UPDATE world_intel_events
            SET event_version = COALESCE(event_version, 1) + 1,
                governance_state = 'stable',
                last_material_update_at = ?,
                material_update_reason = 'manual_reclassify'
            WHERE event_id = ?
            """,
            (now_value, event_id),
        )

    change_desc = "; ".join(f"{k}: {v['old']}→{v['new']}" for k, v in changes.items())
    _record_audit_update(
        conn,
        event_id=event_id,
        story_key=str(loaded_event.get("story_key") or ""),
        update_kind="manual_reclassify",
        title_cn=f"[重分类] {change_desc}",
        title_original=str(loaded_event.get("title_original") or ""),
        summary_cn=str(loaded_event.get("summary_cn") or ""),
        importance=str(new_importance or loaded_event.get("importance_judgement") or "medium"),
        now=now_value,
    )
    event_after = _load_event_from_conn(conn, event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="reclassify",
        source_event_id=event_id,
        target_event_id="",
        source_title=str(loaded_event.get("title_cn") or ""),
        target_title=str(loaded_event.get("title_cn") or ""),
        source_story_key=str(loaded_event.get("story_key") or ""),
        target_story_key=str(loaded_event.get("story_key") or ""),
        operator=operator,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(context.get("before_state") or {}),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": event_id,
                "target_event_id": "",
                "source_version": int(event_after.get("event_version") or 0),
                "target_version": 0,
                "source_governance_state": str(event_after.get("governance_state") or ""),
                "target_governance_state": "",
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now_value,
    )
    _sync_event_thread_memory(conn, event_id=event_id, now=now_value)
    return {"ok": True, "event_id": event_id, "changes": changes, "correction_id": correction_id}


# ---------------------------------------------------------------------------
# Manual split
# ---------------------------------------------------------------------------


def _manual_split_event_tx(
    conn,
    *,
    event_id: str,
    new_title_cn: str,
    new_summary_cn: str = "",
    update_id: str = "",
    operator: str = "manual",
    now: str | None = None,
    event: dict[str, Any] | None = None,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    loaded_event = dict(event or _load_event_from_conn(conn, event_id) or {})
    if not loaded_event:
        return {"ok": False, "error": f"event {event_id} not found"}
    if not new_title_cn.strip():
        return {"ok": False, "error": "new_title_cn must not be empty"}

    update_row: dict[str, Any] | None = None
    if update_id:
        row = conn.execute(
            """
            SELECT update_id, title_cn, summary_cn
            FROM world_intel_event_updates
            WHERE update_id = ? AND event_id = ?
            """,
            (update_id, event_id),
        ).fetchone()
        if row is None:
            return {"ok": False, "error": f"update {update_id} not found on event {event_id}"}
        update_row = {"update_id": row[0], "title_cn": row[1], "summary_cn": row[2]}

    now_value = str(now or _now_iso())
    context = dict(correction_context or {})
    new_event_id = _gen_id()
    effective_title = new_title_cn
    effective_summary = new_summary_cn or (
        str(update_row["summary_cn"]) if update_row else str(loaded_event.get("summary_cn") or "")
    )

    conn.execute(
        """
        UPDATE world_intel_events
        SET event_version = COALESCE(event_version, 1) + 1,
            governance_state = 'stable',
            last_material_update_at = ?,
            material_update_reason = 'manual_split'
        WHERE event_id = ?
        """,
        (now_value, event_id),
    )
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end,
            title_cn, title_original, summary_cn,
            main_category, topic_tags_json,
            source_count, rough_authority_count,
            importance_judgement, continuity_state,
            why_included, classification_confidence, merge_confidence,
            source_mix_json, rank_bucket, rank_tuple_json,
            read_state, attention_state,
            first_seen_at, last_seen_at,
            last_material_update_at, material_update_reason,
            last_read_at, read_version,
            active_in_window, window_bucket_day,
            window_bucket_week, window_bucket_month,
            created_at, primary_geo,
            event_version, merged_into_event_id, governance_state
        ) VALUES (
            ?, 'manual-split', ?, ?, ?,
            ?, ?, ?,
            ?, ?,
            0, 0,
            ?, 'new',
            '', 1.0, 1.0,
            '[]', '', '[]',
            'unread', 'fresh',
            ?, ?,
            ?, 'manual_split',
            '', 0,
            1, '',
            ?, ?,
            ?, ?,
            1, '', 'stable'
        )
        """,
        (
            new_event_id,
            f"manual_split_{event_id}",
            loaded_event.get("first_seen_at") or now_value,
            loaded_event.get("last_seen_at") or now_value,
            effective_title,
            effective_title,
            effective_summary,
            str(loaded_event.get("main_category") or "国际"),
            str(loaded_event.get("topic_tags_json") or "[]"),
            str(loaded_event.get("importance_judgement") or "medium"),
            loaded_event.get("first_seen_at") or now_value,
            loaded_event.get("last_seen_at") or now_value,
            now_value,
            loaded_event.get("window_bucket_week") or "",
            loaded_event.get("window_bucket_month") or "",
            now_value,
            str(loaded_event.get("primary_geo") or ""),
        ),
    )

    if update_id and update_row:
        conn.execute(
            """
            UPDATE world_intel_event_updates
            SET event_id = ?
            WHERE update_id = ?
            """,
            (new_event_id, update_id),
        )
    _record_audit_update(
        conn,
        event_id=event_id,
        story_key=str(loaded_event.get("story_key") or ""),
        update_kind="manual_split",
        title_cn=str(loaded_event.get("title_cn") or ""),
        title_original=str(loaded_event.get("title_original") or ""),
        summary_cn=f"手动拆分: 新事件 {new_event_id} 从 {event_id} 拆出 (operator={operator})",
        importance=str(loaded_event.get("importance_judgement") or "medium"),
        now=now_value,
    )
    _record_audit_update(
        conn,
        event_id=new_event_id,
        story_key=f"manual_split_{event_id}",
        update_kind="manual_split",
        title_cn=effective_title,
        title_original=effective_title,
        summary_cn=f"从 {event_id} 手动拆分而来 (operator={operator})",
        importance=str(loaded_event.get("importance_judgement") or "medium"),
        now=now_value,
    )

    source_after = _load_event_from_conn(conn, event_id) or {}
    new_event_after = _load_event_from_conn(conn, new_event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="split",
        source_event_id=event_id,
        target_event_id=new_event_id,
        source_title=str(loaded_event.get("title_cn") or ""),
        target_title=effective_title,
        source_story_key=str(loaded_event.get("story_key") or ""),
        operator=operator,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(
            context.get("before_state")
            or {
                "source_event_id": event_id,
                "target_event_id": "",
                "source_version": int(loaded_event.get("event_version") or 0),
                "target_version": 0,
                "update_id": str(update_id or ""),
            }
        ),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": event_id,
                "target_event_id": new_event_id,
                "source_version": int(source_after.get("event_version") or 0),
                "target_version": int(new_event_after.get("event_version") or 0),
                "source_governance_state": str(source_after.get("governance_state") or ""),
                "target_governance_state": str(new_event_after.get("governance_state") or ""),
                "update_id": str(update_id or ""),
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now_value,
    )
    _sync_event_thread_memory(conn, event_id=event_id, now=now_value)
    _sync_event_thread_memory(
        conn,
        event_id=new_event_id,
        now=now_value,
        extra_story_aliases=[str(loaded_event.get("story_key") or "")],
        extra_title_aliases=[effective_title],
    )
    return {
        "ok": True,
        "new_event_id": new_event_id,
        "original_event_id": event_id,
        "new_title_cn": effective_title,
        "correction_id": correction_id,
        "memory_rebuild": {"status": "synced", "original_event_id": event_id, "new_event_id": new_event_id},
    }


# ---------------------------------------------------------------------------
# Manual merge
# ---------------------------------------------------------------------------


def manual_merge_events(
    db_path: str,
    *,
    source_event_id: str,
    target_event_id: str,
    operator: str = "manual",
) -> dict[str, Any]:
    """Merge source event into target. Source becomes inactive.

    - Target absorbs source's time range, source_mix, and source_count.
    - Source's event_updates are reassigned to target.
    - Source is marked active_in_window=0.
    - An audit event_update is recorded on target.

    Returns: {"ok": True, "target_event_id": ..., "source_deactivated": True}
    """
    init_world_intelligence_tables(db_path)
    init_manual_corrections_table(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        return _manual_merge_events_tx(
            conn,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            operator=operator,
        )


# ---------------------------------------------------------------------------
# Manual split
# ---------------------------------------------------------------------------


def manual_split_event(
    db_path: str,
    *,
    event_id: str,
    new_title_cn: str,
    new_summary_cn: str = "",
    update_id: str = "",
    operator: str = "manual",
) -> dict[str, Any]:
    """Split: create a new event cloned from an existing one with a new title.

    The original event is unchanged (it keeps all its updates).
    A new event is created with a fresh event_id and the provided title/summary.
    Metadata (category, importance, geo, time buckets) is copied from original.

    If ``update_id`` is provided, the referenced event_update is looked up and
    its title/summary used for the new event.  The update row is then moved to
    the new event so it appears in the new event's timeline.

    Returns: {"ok": True, "new_event_id": ..., "original_event_id": ...}
    """
    init_world_intelligence_tables(db_path)
    init_manual_corrections_table(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        return _manual_split_event_tx(
            conn,
            event_id=event_id,
            new_title_cn=new_title_cn,
            new_summary_cn=new_summary_cn,
            update_id=update_id,
            operator=operator,
        )


# ---------------------------------------------------------------------------
# Manual relink (mark as increment)
# ---------------------------------------------------------------------------


def manual_relink_as_increment(
    db_path: str,
    *,
    source_event_id: str,
    target_event_id: str,
    operator: str = "manual",
) -> dict[str, Any]:
    """Relink source event as an incremental update of target.

    Semantically similar to merge but preserves source's identity as an update:
    - Source is deactivated (active_in_window=0).
    - An event_update of kind 'manual_relink' is recorded on target,
      capturing source's title/summary as the update content.
    - Target's time range and continuity are updated.

    Returns: {"ok": True, "target_event_id": ..., "source_deactivated": True}
    """
    init_world_intelligence_tables(db_path)
    init_manual_corrections_table(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        return _manual_relink_as_increment_tx(
            conn,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            operator=operator,
        )


# ---------------------------------------------------------------------------
# Manual reclassify (geo / category / importance)
# ---------------------------------------------------------------------------


def manual_reclassify_event(
    db_path: str,
    *,
    event_id: str,
    new_geo: str | None = None,
    new_category: str | None = None,
    new_importance: str | None = None,
    operator: str = "manual",
) -> dict[str, Any]:
    """Reclassify an event's geo, category, or importance.

    At least one of new_geo, new_category, new_importance must be provided.
    Records an audit trail and logs a correction for few-shot learning.

    Returns: {"ok": True, "event_id": ..., "changes": {...}}
    """
    init_world_intelligence_tables(db_path)
    init_manual_corrections_table(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        result = _manual_reclassify_event_tx(
            conn,
            event_id=event_id,
            new_geo=new_geo,
            new_category=new_category,
            new_importance=new_importance,
            operator=operator,
        )
    if not bool(result.get("ok")):
        return result
    return {
        **dict(result),
        "memory_rebuild": {"status": "synced", "event_id": event_id},
    }
