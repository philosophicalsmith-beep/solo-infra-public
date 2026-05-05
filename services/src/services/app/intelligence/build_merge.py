"""World intelligence merge-stage helpers grouped by stage."""

from __future__ import annotations

from datetime import timedelta
import json
import logging
import sqlite3
from typing import Any

from services.app.intelligence.config import (
    ATTENTION_STATE_FRESH,
    ATTENTION_STATE_SETTLED,
    ATTENTION_STATE_UPDATED,
    DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
    IMPORTANCE_ORDER,
    READ_STATE_READ,
    READ_STATE_UNREAD,
)
from services.app.intelligence.inference import (
    default_world_intelligence_merge_decision,
    resolve_world_intel_retry_after_seconds,
)
from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
    release_world_intel_story_claim,
)
from services.app.world_intelligence_models import (
    assess_title_signal,
    canonical_url,
    day_bucket,
    dumps_json,
    extract_keywords,
    format_dt,
    iso_week_bucket,
    month_bucket,
    normalize_title,
    parse_dt,
    stable_source_item_id,
)

from services.app.intelligence.build_events import (
    _count_independent_sources,
    _project_frontdoor_state,
    _sort_sources_by_priority,
    rank_world_intel_event,
)

# 同义锚点归一化 map（与 duplicate_candidates 中定义保持一致）
_ANCHOR_SYNONYM_MAP: dict[str, str] = {
    "伊朗战争": "伊朗冲突",
    "伊朗核问题": "伊朗冲突",
    "伊朗核协议": "伊朗冲突",
    "伊朗制裁": "伊朗冲突",
    "霍尔木兹": "霍尔木兹海峡",
    "海峡封锁": "霍尔木兹海峡",
    "波斯湾": "波斯湾地区",
    "阿联酋": "阿联酋/OPEC",
    "OPEC": "阿联酋/OPEC",
    "欧佩克": "阿联酋/OPEC",
    "原油": "原油/能源",
    "能源出口": "原油/能源",
    "原油出口": "原油/能源",
    "物流走廊": "物流走廊/供应链",
    "供应链": "物流走廊/供应链",
    "访华": "访华行程",
    "访华行程": "访华行程",
    "推迟访华": "访华行程",
    "取消访华": "访华行程",
    "确认访问": "访华行程",
}

logger = logging.getLogger('services.app.intelligence.build')

MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS = {"merge_timeout", "rate_limit", "timeout"}
RECALL_KEYWORD_LIMIT = 8
MERGE_TITLE_KEYWORD_LIMIT = 10

def _dedupe_non_empty_text(values: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for value in list(values or []):
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered

def _normalize_thread_alias_value(*, alias_kind: str, value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if alias_kind == "title":
        return normalize_title(raw)
    return raw

def _record_thread_alias(
    conn: sqlite3.Connection,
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

def _list_thread_alias_values(conn: sqlite3.Connection, *, event_id: str, alias_kind: str) -> list[str]:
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

def _load_thread_alias_hit_event_ids(
    conn: sqlite3.Connection,
    *,
    alias_kind: str,
    normalized_values: set[str],
) -> set[str]:
    cleaned_values = [str(value or "").strip() for value in set(normalized_values or set()) if str(value or "").strip()]
    if not cleaned_values:
        return set()
    placeholders = ",".join("?" for _ in cleaned_values)
    rows = conn.execute(
        f"""
        SELECT DISTINCT event_id
        FROM world_intel_thread_aliases
        WHERE alias_kind = ? AND normalized_value IN ({placeholders})
        """,
        (alias_kind, *cleaned_values),
    ).fetchall()
    return {str(row[0] or "") for row in rows if str(row[0] or "")}

def _collect_recent_update_titles(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    limit: int = 6,
) -> list[str]:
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

def _build_thread_recall_text(
    *,
    event: dict[str, Any],
    alias_titles: list[str],
    recent_titles: list[str],
) -> str:
    topic_tags = [str(tag or "").strip() for tag in list(event.get("topic_tags") or []) if str(tag or "").strip()]
    parts = _dedupe_non_empty_text(
        [
            str(event.get("title_cn") or ""),
            str(event.get("title_original") or ""),
            str(event.get("summary_cn") or ""),
            str(event.get("main_category") or ""),
            " ".join(topic_tags),
            *list(alias_titles or [])[:8],
            *list(recent_titles or [])[:8],
        ]
    )
    return " | ".join(parts[:16])

def _sync_world_intel_thread_memory(
    conn: sqlite3.Connection,
    *,
    event: dict[str, Any],
    event_update: dict[str, Any] | None,
    now: str,
) -> None:
    event_id = str(event.get("event_id") or "")
    if not event_id:
        return
    now_value = str(now or format_dt())
    for story_key in _dedupe_non_empty_text(
        [
            str(event.get("story_key") or ""),
            str((event_update or {}).get("story_key") or ""),
        ]
    ):
        _record_thread_alias(
            conn,
            event_id=event_id,
            alias_kind="story_key",
            alias_value=story_key,
            now=now_value,
        )
    for title in _dedupe_non_empty_text(
        [
            str(event.get("title_cn") or ""),
            str(event.get("title_original") or ""),
            str((event_update or {}).get("title_cn") or ""),
            str((event_update or {}).get("title_original") or ""),
        ]
    ):
        _record_thread_alias(
            conn,
            event_id=event_id,
            alias_kind="title",
            alias_value=title,
            now=now_value,
        )
    alias_story_keys = _list_thread_alias_values(conn, event_id=event_id, alias_kind="story_key")
    alias_titles = _list_thread_alias_values(conn, event_id=event_id, alias_kind="title")
    recent_titles = _collect_recent_update_titles(conn, event_id=event_id)
    normalized_title = normalize_title(str(event.get("title_original") or event.get("title_cn") or ""))
    recall_text = _build_thread_recall_text(
        event=event,
        alias_titles=alias_titles,
        recent_titles=recent_titles,
    )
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
            normalized_title,
            str(event.get("main_category") or ""),
            dumps_json(event.get("topic_tags") or []),
            dumps_json(alias_story_keys),
            dumps_json(alias_titles),
            dumps_json(recent_titles),
            recall_text,
            str(event.get("continuity_state") or ""),
            str(event.get("importance_judgement") or "low"),
            str(event.get("first_seen_at") or ""),
            str(event.get("last_seen_at") or ""),
            str(event.get("last_material_update_at") or ""),
            int(event.get("active_in_window") or 0),
            now_value,
        ),
    )

def _candidate_sort_key(item: dict[str, Any]) -> tuple[int, int, int, float, str]:
    return (
        int(bool(item.get("alias_story_hit"))),
        int(bool(item.get("alias_title_hit"))),
        int(bool(item.get("is_near_field"))),
        float(item.get("merge_score") or 0),
        str(item.get("last_seen_at") or item.get("window_end") or ""),
    )

def _event_recall_keywords(event: dict[str, Any]) -> set[str]:
    values = _dedupe_non_empty_text(
        [
            str(event.get("title_original") or ""),
            str(event.get("title_cn") or ""),
            str(event.get("summary_cn") or ""),
        ]
    )
    keywords: set[str] = set()
    for value in values:
        keywords |= set(extract_keywords(value, limit=RECALL_KEYWORD_LIMIT))
    return keywords

def _candidate_recall_keywords(candidate: dict[str, Any]) -> set[str]:
    values = _dedupe_non_empty_text(
        [
            str(candidate.get("title_original") or ""),
            str(candidate.get("title_cn") or ""),
            str(candidate.get("summary_cn") or ""),
            str(candidate.get("recall_text") or ""),
            *list(candidate.get("alias_titles") or [])[:8],
            *list(candidate.get("recent_titles") or [])[:8],
        ]
    )
    keywords: set[str] = set()
    for value in values:
        keywords |= set(extract_keywords(value, limit=RECALL_KEYWORD_LIMIT))
    return keywords

def _score_thread_memory_candidate(event: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str]]:
    score = _score_merge_candidate(event, candidate)
    reasons: list[str] = []
    incoming_story_key = str(event.get("story_key") or "").strip()
    incoming_title_normalized = _normalize_thread_alias_value(
        alias_kind="title",
        value=str(event.get("title_original") or event.get("title_cn") or ""),
    )
    if incoming_story_key and incoming_story_key == str(candidate.get("story_key") or ""):
        score += 5.0
        reasons.append("canonical_story_key")
    if bool(candidate.get("alias_story_hit")):
        score += 7.0
        reasons.append("alias_story")
    if bool(candidate.get("alias_title_hit")):
        score += 4.0
        reasons.append("alias_title")
    shared_keywords = _event_recall_keywords(event) & _candidate_recall_keywords(candidate)
    if shared_keywords:
        score += min(3.0, _keyword_overlap_score(shared_keywords) / 2.0)
        reasons.append("recall_keywords")
    if incoming_title_normalized and incoming_title_normalized == str(candidate.get("normalized_title") or ""):
        score += 3.0
        reasons.append("canonical_title")
    if str(event.get("main_category") or "") == str(candidate.get("main_category") or "") and (
        set(event.get("topic_tags") or []) & set(candidate.get("topic_tags") or [])
    ):
        score += 1.5
        reasons.append("category_topic_alignment")
    return score, reasons

def _load_thread_memory_candidate_summaries(
    conn: sqlite3.Connection,
    *,
    event: dict[str, Any],
    window_end: str,
    near_days: int,
    long_days: int,
) -> list[dict[str, Any]]:
    anchor = parse_dt(window_end)
    near_cutoff = format_dt(anchor - timedelta(days=max(1, int(near_days))))
    long_cutoff = format_dt(anchor - timedelta(days=max(near_days, int(long_days))))
    exact_story_hits = _load_thread_alias_hit_event_ids(
        conn,
        alias_kind="story_key",
        normalized_values={str(event.get("story_key") or "").strip()},
    )
    exact_title_hits = _load_thread_alias_hit_event_ids(
        conn,
        alias_kind="title",
        normalized_values={
            _normalize_thread_alias_value(
                alias_kind="title",
                value=str(event.get("title_original") or event.get("title_cn") or ""),
            )
        },
    )
    rows = conn.execute(
        """
        SELECT
            event_id,
            canonical_story_key,
            title_cn,
            title_original,
            summary_cn,
            normalized_title,
            main_category,
            topic_tags_json,
            alias_story_keys_json,
            alias_titles_json,
            recent_titles_json,
            recall_text,
            first_seen_at,
            last_seen_at,
            last_material_update_at,
            continuity_state,
            importance_judgement,
            active_in_window,
            updated_at
        FROM world_intel_thread_memory
        WHERE COALESCE(NULLIF(last_seen_at, ''), updated_at) >= ?
        ORDER BY COALESCE(NULLIF(last_seen_at, ''), updated_at) DESC, updated_at DESC
        """,
        (long_cutoff,),
    ).fetchall()
    current_event_id = str(event.get("event_id") or "")
    current_last_seen = str(event.get("last_seen_at") or event.get("window_end") or "")
    current_window_end = str(event.get("window_end") or "")
    candidates: list[dict[str, Any]] = []
    for row in rows:
        candidate_event_id = str(row[0] or "")
        candidate_last_seen = str(row[13] or "")
        candidate_window_end = str(row[18] or "")
        if (
            current_event_id
            and candidate_event_id == current_event_id
            and (
                (current_last_seen and candidate_last_seen == current_last_seen)
                or (current_window_end and candidate_window_end == current_window_end)
            )
        ):
            continue
        candidate = {
            "event_id": candidate_event_id,
            "story_key": str(row[1] or ""),
            "title_cn": str(row[2] or ""),
            "title_original": str(row[3] or ""),
            "summary_cn": str(row[4] or ""),
            "normalized_title": str(row[5] or ""),
            "main_category": str(row[6] or ""),
            "topic_tags": json.loads(row[7] or "[]"),
            "alias_story_keys": json.loads(row[8] or "[]"),
            "alias_titles": json.loads(row[9] or "[]"),
            "recent_titles": json.loads(row[10] or "[]"),
            "recall_text": str(row[11] or ""),
            "first_seen_at": str(row[12] or ""),
            "last_seen_at": candidate_last_seen,
            "last_material_update_at": str(row[14] or ""),
            "continuity_state": str(row[15] or ""),
            "importance_judgement": str(row[16] or "low"),
            "active_in_window": int(row[17] or 0),
            "window_end": candidate_window_end,
            "created_at": str(row[18] or ""),
            "alias_story_hit": candidate_event_id in exact_story_hits,
            "alias_title_hit": candidate_event_id in exact_title_hits,
        }
        score, reasons = _score_thread_memory_candidate(event, candidate)
        if score <= 0:
            continue
        candidate["merge_score"] = score
        candidate["candidate_recall_reason"] = ",".join(reasons)
        candidate["is_near_field"] = bool(candidate.get("alias_story_hit")) or bool(candidate.get("alias_title_hit")) or (
            parse_dt(str(candidate.get("last_seen_at") or candidate.get("window_end") or window_end)) >= parse_dt(near_cutoff)
        )
        candidates.append(candidate)

    # 加载实体重叠数据并重新评分
    if candidates:
        all_candidate_event_ids = [str(c["event_id"]) for c in candidates]
        entity_sets = _load_event_entity_sets(conn, [current_event_id, *all_candidate_event_ids])
        event_entities = entity_sets.get(current_event_id, set())
        for candidate in candidates:
            cand_entities = entity_sets.get(str(candidate["event_id"]), set())
            entity_overlap_count = len(event_entities & cand_entities)
            if entity_overlap_count > 0:
                candidate["entity_overlap_count"] = entity_overlap_count
                candidate["merge_score"] = float(candidate.get("merge_score") or 0) + float(min(2.0, entity_overlap_count))
    return candidates


def _load_event_snapshot_candidate_summaries(
    db_path: str,
    *,
    event: dict[str, Any],
    window_end: str,
    near_days: int,
    long_days: int,
) -> list[dict[str, Any]]:
    anchor = parse_dt(window_end)
    current_event_id = str(event.get("event_id") or "")
    current_last_seen = str(event.get("last_seen_at") or event.get("window_end") or "")
    current_window_end = str(event.get("window_end") or "")
    near_cutoff = format_dt(anchor - timedelta(days=max(1, int(near_days))))
    long_cutoff = format_dt(anchor - timedelta(days=max(near_days, int(long_days))))
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                event_id,
                story_key,
                title_original,
                main_category,
                topic_tags_json,
                last_seen_at,
                window_end,
                created_at
            FROM world_intel_events
            WHERE COALESCE(NULLIF(last_seen_at, ''), window_end) >= ?
            ORDER BY COALESCE(NULLIF(last_seen_at, ''), window_end) DESC, created_at DESC
            """,
            (long_cutoff,),
        ).fetchall()
    candidates: list[dict[str, Any]] = []
    for row in rows:
        candidate_event_id = str(row[0] or "")
        candidate_last_seen = str(row[5] or "")
        candidate_window_end = str(row[6] or "")
        if (
            current_event_id
            and candidate_event_id == current_event_id
            and (
                (current_last_seen and candidate_last_seen == current_last_seen)
                or (current_window_end and candidate_window_end == current_window_end)
            )
        ):
            continue
        candidate = {
            "event_id": candidate_event_id,
            "story_key": str(row[1] or ""),
            "title_original": str(row[2] or ""),
            "main_category": str(row[3] or ""),
            "topic_tags": json.loads(row[4] or "[]"),
            "last_seen_at": candidate_last_seen,
            "window_end": candidate_window_end,
            "created_at": str(row[7] or ""),
        }
        score = _score_merge_candidate(event, candidate)
        if score <= 0:
            continue
        candidate["merge_score"] = score
        candidate["is_near_field"] = (
            parse_dt(str(candidate.get("last_seen_at") or candidate.get("window_end") or window_end)) >= parse_dt(near_cutoff)
        )
        candidate["alias_story_hit"] = False
        candidate["alias_title_hit"] = False
        candidate["candidate_recall_reason"] = "event_snapshot"
        candidates.append(candidate)
    if candidates and current_event_id:
        with connect_world_intelligence_db(db_path) as conn:
            all_candidate_event_ids = [str(c["event_id"]) for c in candidates]
            entity_sets = _load_event_entity_sets(conn, [current_event_id, *all_candidate_event_ids])
            event_entities = entity_sets.get(current_event_id, set())
            for candidate in candidates:
                cand_entities = entity_sets.get(str(candidate["event_id"]), set())
                entity_overlap_count = len(event_entities & cand_entities)
                if entity_overlap_count > 0:
                    candidate["entity_overlap_count"] = entity_overlap_count
                    candidate["merge_score"] = float(candidate.get("merge_score") or 0) + float(min(2.0, entity_overlap_count))
    return candidates


def _needs_thread_link_review(candidates: list[dict[str, Any]]) -> bool:
    if len(candidates) < 2:
        return False
    first = dict(candidates[0])
    second = dict(candidates[1])
    score_gap = abs(float(first.get("merge_score") or 0) - float(second.get("merge_score") or 0))
    if score_gap <= 1.0:
        return True
    if bool(first.get("alias_story_hit")) != bool(second.get("alias_story_hit")) and score_gap <= 2.0:
        return True
    if str(first.get("main_category") or "") != str(second.get("main_category") or "") and score_gap <= 1.5:
        return True
    return False

def _compute_merge_title_overlap(event: dict[str, Any], candidate: dict[str, Any]) -> int:
    keywords: set[str] = set()
    event_keywords: set[str] = set()
    for key in ("title_original", "title_cn"):
        value = str(event.get(key) or "")
        if value:
            event_keywords.update(extract_keywords(value, limit=MERGE_TITLE_KEYWORD_LIMIT))
        value = str(candidate.get(key) or "")
        if value:
            keywords.update(extract_keywords(value, limit=MERGE_TITLE_KEYWORD_LIMIT))
    return len(event_keywords & keywords)

def _compute_merge_topic_overlap(event: dict[str, Any], candidate: dict[str, Any]) -> int:
    event_tags = {
        str(tag).strip()
        for tag in list(event.get("topic_tags") or [])
        if str(tag).strip()
    }
    candidate_tags = {
        str(tag).strip()
        for tag in list(candidate.get("topic_tags") or [])
        if str(tag).strip()
    }
    return len(event_tags & candidate_tags)

def _select_deterministic_merge_fast_path(
    event: dict[str, Any],
    *,
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not candidates:
        return {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "fast_path": "no_candidates",
        }

    best = dict(candidates[0])
    best_score = float(best.get("merge_score") or 0)
    second_score = float(candidates[1].get("merge_score") or 0) if len(candidates) > 1 else -1.0
    score_gap = best_score - second_score
    same_category = str(event.get("main_category") or "") == str(best.get("main_category") or "")
    near_field = bool(best.get("is_near_field", True))
    exact_story = bool(best.get("alias_story_hit")) or str(best.get("story_key") or "") == str(event.get("story_key") or "")
    alias_title_hit = bool(best.get("alias_title_hit"))
    title_overlap = _compute_merge_title_overlap(event, best)
    topic_overlap = _compute_merge_topic_overlap(event, best)
    incoming_source_count = int(event.get("source_count") or 0)
    candidate_source_count = int(best.get("source_count") or 0)
    reject_title = "reject" in {
        str(assess_title_signal(str(event.get("title_original") or event.get("title_cn") or "")).get("level") or ""),
        str(assess_title_signal(str(best.get("title_original") or best.get("title_cn") or "")).get("level") or ""),
    }

    obvious_new_thread = (
        not exact_story
        and not alias_title_hit
        and title_overlap == 0
        and topic_overlap == 0
        and best_score < (6.0 if reject_title else 5.0)
        and (len(candidates) == 1 or score_gap >= 1.0)
    )
    if obvious_new_thread:
        return {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "fast_path": "weak_recall_new_thread",
        }

    low_signal_single_source_new_thread = (
        not exact_story
        and not alias_title_hit
        and incoming_source_count <= 1
        and candidate_source_count <= 1
        and title_overlap <= 1
        and topic_overlap == 0
        and best_score <= 5.0
        and (len(candidates) == 1 or score_gap >= 1.0)
    )
    if low_signal_single_source_new_thread:
        return {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "fast_path": "single_source_low_signal_new_thread",
        }

    if _needs_thread_link_review(candidates):
        return None

    strong_single_winner = len(candidates) == 1 or score_gap >= 1.5
    if not exact_story and not alias_title_hit:
        entity_overlap = int(best.get("entity_overlap_count") or 0)
        event_anchors = _extract_normalized_anchors(event)
        best_anchors = _extract_normalized_anchors(best)
        anchor_overlap_count = len(event_anchors & best_anchors)
        event_first_seen = parse_dt(str(event.get("first_seen_at") or event.get("last_seen_at") or ""))
        best_first_seen = parse_dt(str(best.get("first_seen_at") or best.get("last_seen_at") or ""))
        time_ordered = event_first_seen >= best_first_seen
        # 高置信度增量：共享实体 >= 2 且共享锚点 >= 2 且时间有序且得分足够
        if strong_single_winner and same_category and time_ordered and entity_overlap >= 2 and anchor_overlap_count >= 2 and best_score >= 10.0:
            return {
                "decision": "incremental_update",
                "target_event_id": str(best.get("event_id") or ""),
                "used_cloud": False,
                "fast_path": "incremental_update_detected",
            }

    if _needs_thread_link_review(candidates):
        return None

    obvious_link = (
        strong_single_winner
        and same_category
        and near_field
        and (
            (exact_story and best_score >= 7.0 and title_overlap >= 2)
            or (alias_title_hit and best_score >= 8.0 and title_overlap >= 2)
            or (best_score >= 9.0 and title_overlap >= 3 and topic_overlap >= 2)
        )
    )
    if not obvious_link:
        return None

    decision = default_world_intelligence_merge_decision(
        event=event,
        candidates=[best],
        config={"disable_cloud": True},
        include_meta=True,
    )
    if str(decision.get("decision") or "new_thread") == "new_thread":
        return None
    result = dict(decision)
    result["fast_path"] = "obvious_single_candidate_link"
    return result

def decide_world_intel_merge(
    event: dict[str, Any],
    *,
    candidates: list[dict[str, Any]],
    merge_decision_fn=None,
    merge_decision_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if merge_decision_fn is not None:
        result = dict(merge_decision_fn(event, candidates) or {})
        if result:
            payload = {
                "decision": str(result.get("decision") or "new_thread"),
                "target_event_id": str(result.get("target_event_id") or ""),
                "used_cloud": bool(result.get("used_cloud")),
            }
            if "cloud_error_kind" in result:
                payload["cloud_error_kind"] = str(result.get("cloud_error_kind") or "")
            if "queue_for_cloud_retry" in result:
                payload["queue_for_cloud_retry"] = bool(result.get("queue_for_cloud_retry"))
            if "attempted_cloud" in result:
                payload["attempted_cloud"] = bool(result.get("attempted_cloud"))
            if "governance_required" in result:
                payload["governance_required"] = bool(result.get("governance_required"))
            if "governance_reason" in result:
                payload["governance_reason"] = str(result.get("governance_reason") or "")
            return payload
    return default_world_intelligence_merge_decision(
        event=event,
        candidates=candidates,
        config=merge_decision_config,
        include_meta=True,
    )

def _build_governance_fallback_merge_decision(
    merge_decision: dict[str, Any],
    *,
    reason: str,
    cloud_error_kind: str = "",
    attempted_cloud: bool = False,
) -> dict[str, Any]:
    payload = dict(merge_decision or {})
    payload["decision"] = "new_thread"
    payload["target_event_id"] = ""
    payload["used_cloud"] = False
    payload["queue_for_cloud_retry"] = False
    payload["governance_required"] = True
    payload["governance_reason"] = str(reason or "ambiguous_merge")
    payload["attempted_cloud"] = bool(attempted_cloud)
    if cloud_error_kind:
        payload["cloud_error_kind"] = str(cloud_error_kind)
    elif "cloud_error_kind" in payload:
        payload["cloud_error_kind"] = str(payload.get("cloud_error_kind") or "")
    return payload

def _resolve_online_merge_decision(
    event: dict[str, Any],
    *,
    candidates: list[dict[str, Any]],
    merge_decision_fn=None,
    merge_decision_config: dict[str, Any] | None = None,
    decide_merge_fn=None,
) -> dict[str, Any]:
    if merge_decision_fn is None:
        merge_decision = _select_deterministic_merge_fast_path(event, candidates=candidates)
        if merge_decision is not None:
            return merge_decision
        return _build_governance_fallback_merge_decision(
            {
                "decision": "new_thread",
                "target_event_id": "",
                "used_cloud": False,
            },
            reason="ambiguous_merge",
            attempted_cloud=False,
        )

    if decide_merge_fn is None:
        from services.app.intelligence import build as build_facade

        decide_merge_fn = build_facade.decide_world_intel_merge

    merge_decision = decide_merge_fn(
        event,
        candidates=candidates,
        merge_decision_fn=merge_decision_fn,
        merge_decision_config=merge_decision_config,
    )
    merge_cloud_error_kind = str(merge_decision.get("cloud_error_kind") or "")
    attempted_cloud = bool(merge_decision.get("attempted_cloud"))
    if bool(merge_decision.get("queue_for_cloud_retry")) and not merge_cloud_error_kind:
        return _build_governance_fallback_merge_decision(
            merge_decision,
            reason=str(merge_decision.get("governance_reason") or "ambiguous_merge"),
            attempted_cloud=attempted_cloud,
        )
    if merge_cloud_error_kind in MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS:
        return _build_governance_fallback_merge_decision(
            merge_decision,
            reason=str(merge_decision.get("governance_reason") or "cloud_merge_fallback"),
            cloud_error_kind=merge_cloud_error_kind,
            attempted_cloud=attempted_cloud,
        )
    return merge_decision

def _enqueue_governance_job_best_effort(
    db_path: str,
    *,
    story_key: str,
    event_id: str,
    event: dict[str, Any],
    candidates: list[dict[str, Any]],
    reason: str,
    now: str,
) -> None:
    candidate_event_ids = [
        str(item.get("event_id") or "").strip()
        for item in list(candidates or [])[:8]
        if str(item.get("event_id") or "").strip()
    ]
    queue_payload = {
        "incoming_event": dict(event or {}),
        "candidates": [dict(item) for item in list(candidates or [])[:8]],
        "candidate_event_ids": candidate_event_ids,
        "reason": str(reason or ""),
    }
    idempotency_key = stable_source_item_id(
        "world_intel_governance",
        str(story_key or ""),
        str(event_id or ""),
        str(reason or ""),
    )
    try:
        from services.app.world_intelligence_governance_queue import enqueue_world_intel_governance_job
    except Exception:
        logger.debug("world_intel_governance_queue_unavailable story_key=%s", story_key, exc_info=True)
        return
    try:
        enqueue_world_intel_governance_job(
            db_path,
            job_type="event_governance",
            story_key=str(story_key or ""),
            event_id=str(event_id or ""),
            payload=queue_payload,
            idempotency_key=idempotency_key,
            now=now,
        )
    except Exception:
        logger.warning("world_intel_governance_enqueue_failed story_key=%s event_id=%s", story_key, event_id, exc_info=True)

def _resolve_post_merge_governance_reason(merge_decision: dict[str, Any] | None) -> str:
    payload = dict(merge_decision or {})
    explicit_reason = str(payload.get("governance_reason") or "").strip()
    if explicit_reason:
        return explicit_reason
    decision = str(payload.get("decision") or "new_thread").strip() or "new_thread"
    return f"post_merge_governance:{decision}"

def _build_candidate_recall_sample(
    *,
    event: dict[str, Any],
    merge_decision: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    target_event_id = str(merge_decision.get("target_event_id") or "")
    target_title = ""
    for candidate in list(candidates or []):
        if str(candidate.get("event_id") or "") == target_event_id:
            target_title = str(candidate.get("title_cn") or candidate.get("title_original") or "")
            break
    return {
        "story_key": str(event.get("story_key") or ""),
        "incoming_title": str(event.get("title_cn") or event.get("title_original") or ""),
        "decision": str(merge_decision.get("decision") or "new_thread"),
        "target_event_id": target_event_id,
        "target_title": target_title,
        "used_cloud": bool(merge_decision.get("used_cloud")),
        "candidates": [
            {
                "event_id": str(candidate.get("event_id") or ""),
                "title_cn": str(candidate.get("title_cn") or candidate.get("title_original") or ""),
                "merge_score": candidate.get("merge_score"),
                "alias_story_hit": bool(candidate.get("alias_story_hit")),
                "candidate_recall_reason": str(candidate.get("candidate_recall_reason") or ""),
            }
            for candidate in list(candidates or [])[:5]
        ],
    }

def _score_merge_candidate(event: dict[str, Any], candidate: dict[str, Any]) -> float:
    exact_story = str(event.get("story_key") or "") and str(event.get("story_key") or "") == str(candidate.get("story_key") or "")
    event_title_signal = assess_title_signal(str(event.get("title_original") or event.get("title_cn") or ""))
    candidate_title_signal = assess_title_signal(str(candidate.get("title_original") or candidate.get("title_cn") or ""))
    if "reject" in {
        str(event_title_signal.get("level") or ""),
        str(candidate_title_signal.get("level") or ""),
    } and not exact_story:
        return 0.0
    score = 0.0
    if str(event.get("main_category") or "") == str(candidate.get("main_category") or ""):
        score += 3.0
    # Extract keywords from both original and CN titles for cross-language matching
    event_title_orig = str(event.get("title_original") or "")
    event_title_cn = str(event.get("title_cn") or "")
    cand_title_orig = str(candidate.get("title_original") or "")
    cand_title_cn = str(candidate.get("title_cn") or "")
    event_keywords = set(extract_keywords(event_title_orig, limit=MERGE_TITLE_KEYWORD_LIMIT))
    candidate_keywords = set(extract_keywords(cand_title_orig, limit=MERGE_TITLE_KEYWORD_LIMIT))
    # Also extract from CN titles to enable cross-language matching
    if event_title_cn and event_title_cn != event_title_orig:
        event_keywords |= set(extract_keywords(event_title_cn, limit=MERGE_TITLE_KEYWORD_LIMIT))
    if cand_title_cn and cand_title_cn != cand_title_orig:
        candidate_keywords |= set(extract_keywords(cand_title_cn, limit=MERGE_TITLE_KEYWORD_LIMIT))
    score += _keyword_overlap_score(event_keywords & candidate_keywords)
    score += float(min(2, len(set(event.get("topic_tags") or []) & set(candidate.get("topic_tags") or []))))
    if exact_story:
        score += 4.0
    weak_signal_count = sum(
        1
        for signal in (event_title_signal, candidate_title_signal)
        if str(signal.get("level") or "") == "weak"
    )
    if weak_signal_count and not exact_story:
        score -= float(weak_signal_count * 2)
    # 锚点重叠：归一化 topic_tags + 标题中的同义锚点
    event_anchors = _extract_normalized_anchors(event)
    candidate_anchors = _extract_normalized_anchors(candidate)
    anchor_overlap = len(event_anchors & candidate_anchors)
    if anchor_overlap:
        score += float(min(2.0, float(anchor_overlap)))
    # 实体重叠加分（若有预计算数据）
    entity_overlap = int(candidate.get("entity_overlap_count") or 0)
    if entity_overlap > 0:
        score += float(min(2.0, float(entity_overlap)))
    return score

def _extract_normalized_anchors(event: dict[str, Any]) -> set[str]:
    """从标题中提取同义锚点归一化的关键词，不包含 topic_tags（避免与 topic_overlap 双重计数）。"""
    anchors: set[str] = set()
    title = str(event.get("title_cn") or event.get("title_original") or "")
    for src, target in _ANCHOR_SYNONYM_MAP.items():
        if src in title:
            anchors.add(target)
    return anchors

def _load_event_entity_sets(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, set[str]]:
    """加载给定事件 ID 集合的实体 ID 集合。"""
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    try:
        rows = conn.execute(
            f"""
            SELECT event_id, entity_id
            FROM world_intel_entity_links
            WHERE event_id IN ({placeholders})
            """,
            tuple(event_ids),
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    grouped: dict[str, set[str]] = {eid: set() for eid in event_ids}
    for row in rows:
        eid = str(row[0] or "")
        entity_id = str(row[1] or "").strip()
        if eid in grouped and entity_id:
            grouped[eid].add(entity_id)
    return grouped

def _keyword_overlap_score(shared_keywords: set[str]) -> float:
    ascii_overlap = 0
    cjk_overlap = 0
    for token in set(shared_keywords or set()):
        if any("\u3400" <= char <= "\u9fff" for char in str(token or "")):
            cjk_overlap += 1
        else:
            ascii_overlap += 1
    # CJK bigrams are more semantically dense than ASCII words
    return float(min(8, ascii_overlap * 2 + min(8, cjk_overlap * 2)))

def _should_use_long_field_recall(event: dict[str, Any], near_candidates: list[dict[str, Any]]) -> bool:
    category = str(event.get("main_category") or "")
    title = normalize_title(str(event.get("title_original") or ""))
    title_cn = normalize_title(str(event.get("title_cn") or ""))
    combined_title = f"{title} {title_cn}"
    long_lived_hints = (
        "war",
        "conflict",
        "sanction",
        "talk",
        "ceasefire",
        "election",
        "escalation",
        "blockade",
        "summit",
        "nuclear",
        "coup",
        "invasion",
        "战争",
        "冲突",
        "制裁",
        "谈判",
        "升级",
        "封锁",
        "核",
        "峰会",
        "政变",
        "撤军",
        "协议",
        "军事",
        "石油",
        "原油",
        "出口",
        "能源",
        "海峡",
        "访华",
        "访美",
        "OPEC",
        "opec",
        "欧佩克",
        "OPEC+",
        "走廊",
        "供应链",
        "关税",
    )
    if category in {"军事冲突", "国际", "地缘政治"}:
        return True
    if any(hint in combined_title for hint in long_lived_hints):
        return True
    if not near_candidates:
        return True
    return float(near_candidates[0].get("merge_score") or 0) < 5.0

def _merge_event_sources(existing_sources: list[dict[str, Any]], new_sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for source in list(new_sources or []) + list(existing_sources or []):
        url = canonical_url(source.get("url"))
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        merged.append(
            {
                "publisher": str(source.get("publisher") or ""),
                "url": str(source.get("url") or ""),
                "source_type": str(source.get("source_type") or ""),
                "published_at": str(source.get("published_at") or ""),
                "title_original": str(source.get("title_original") or ""),
            }
        )
    return _sort_sources_by_priority(merged)

def _build_event_update_record(
    *,
    projection_event: dict[str, Any],
    source_event: dict[str, Any],
    update_kind: str,
    window_end: str,
) -> dict[str, Any]:
    primary_source: dict[str, Any] = next(iter(list(source_event.get("sources") or [])), {})
    return {
        "update_id": stable_source_item_id(
            f"world-intel:{update_kind}",
            str(primary_source.get("url") or source_event.get("event_id") or ""),
            str(source_event.get("title_original") or source_event.get("title_cn") or ""),
            window_end,
        ),
        "event_id": str(projection_event.get("event_id") or ""),
        "story_key": str(source_event.get("story_key") or projection_event.get("story_key") or ""),
        "update_kind": update_kind,
        "title_cn": str(source_event.get("title_cn") or source_event.get("title_original") or ""),
        "title_original": str(source_event.get("title_original") or ""),
        "summary_cn": str(source_event.get("summary_cn") or ""),
        "source_count": int(source_event.get("source_count") or 0),
        "sources_json": dumps_json(source_event.get("sources") or []),
        "published_at": str(source_event.get("last_seen_at") or window_end),
        "continuity_state": str(projection_event.get("continuity_state") or ""),
        "material_update_reason": update_kind,
        "importance_judgement": str(projection_event.get("importance_judgement") or ""),
        "created_at": window_end,
    }

def _apply_merge_decision(
    event: dict[str, Any],
    *,
    existing_event: dict[str, Any] | None,
    decision: dict[str, Any],
    window_end: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    decision_kind = str(decision.get("decision") or "new_thread")
    if existing_event is None or decision_kind == "new_thread":
        new_event = dict(event)
        new_event["material_update_reason"] = "new_event"
        new_event["last_material_update_at"] = str(event.get("last_material_update_at") or window_end)
        initial_update = _build_event_update_record(
            projection_event=new_event,
            source_event=new_event,
            update_kind="new_thread",
            window_end=window_end,
        )
        return new_event, initial_update

    merged = dict(existing_event)
    if decision_kind == "turning_update":
        for field in (
            "title_cn",
            "title_original",
            "summary_cn",
            "main_category",
            "topic_tags",
            "importance_judgement",
            "why_included",
            "classification_confidence",
            "merge_confidence",
            "source_mix",
        ):
            merged[field] = event.get(field)
    elif decision_kind == "incremental_update":
        merged["classification_confidence"] = max(
            float(existing_event.get("classification_confidence") or 0),
            float(event.get("classification_confidence") or 0),
        )
        merged["merge_confidence"] = max(
            float(existing_event.get("merge_confidence") or 0),
            float(event.get("merge_confidence") or 0),
        )
        merged["source_mix"] = sorted(set(existing_event.get("source_mix") or []) | set(event.get("source_mix") or []))
        if IMPORTANCE_ORDER.get(str(event.get("importance_judgement") or ""), 0) > IMPORTANCE_ORDER.get(
            str(existing_event.get("importance_judgement") or ""),
            0,
        ):
            merged["importance_judgement"] = str(event.get("importance_judgement") or merged.get("importance_judgement") or "low")
        else:
            merged["importance_judgement"] = str(existing_event.get("importance_judgement") or merged.get("importance_judgement") or "low")
        merged["why_included"] = str(existing_event.get("why_included") or event.get("why_included") or "")
    merged["event_id"] = str(existing_event.get("event_id") or event.get("event_id") or "")
    merged["story_key"] = str(existing_event.get("story_key") or event.get("story_key") or "")
    merged["window_start"] = str(event.get("window_start") or existing_event.get("window_start") or "")
    merged["window_end"] = str(event.get("window_end") or existing_event.get("window_end") or "")
    merged["first_seen_at"] = str(existing_event.get("first_seen_at") or window_end)
    merged["last_seen_at"] = window_end
    merged["last_read_at"] = str(existing_event.get("last_read_at") or "")
    merged["read_state"] = str(existing_event.get("read_state") or READ_STATE_UNREAD)
    merged["read_version"] = int(existing_event.get("read_version") or 0)
    merged["active_in_window"] = 1
    merged["sources"] = _merge_event_sources(
        list(existing_event.get("sources") or []),
        list(event.get("sources") or []),
    )
    merged["source_count"] = _count_independent_sources(list(merged.get("sources") or []))
    merged.update(rank_world_intel_event(merged))
    if decision_kind == "turning_update":
        merged["continuity_state"] = "turning"
    else:
        merged["continuity_state"] = "continuing"
    material_update = decision_kind in {"incremental_update", "turning_update"}
    if material_update:
        merged["last_material_update_at"] = window_end
        merged["material_update_reason"] = decision_kind
    else:
        merged["last_material_update_at"] = str(existing_event.get("last_material_update_at") or window_end)
        merged["material_update_reason"] = str(existing_event.get("material_update_reason") or "stable_refresh")
    if merged["read_state"] == READ_STATE_READ:
        merged["attention_state"] = ATTENTION_STATE_UPDATED if material_update else ATTENTION_STATE_SETTLED
    else:
        merged["attention_state"] = ATTENTION_STATE_FRESH
    merged["window_bucket_day"] = day_bucket(window_end)
    merged["window_bucket_week"] = iso_week_bucket(window_end)
    merged["window_bucket_month"] = month_bucket(window_end)
    merged["frontdoor_state"] = _project_frontdoor_state(
        read_state=str(merged.get("read_state") or READ_STATE_UNREAD),
        attention_state=str(merged.get("attention_state") or ATTENTION_STATE_FRESH),
    )
    merged_update: dict[str, Any] | None = None
    if decision_kind != "duplicate_update":
        merged_update = _build_event_update_record(
            projection_event=merged,
            source_event=event,
            update_kind=decision_kind,
            window_end=window_end,
        )
    return merged, merged_update

def _requeue_story_for_merge_cloud_retry(
    db_path: str,
    *,
    story_key: str,
    processor_run_id: str,
    error_kind: str,
    now: str | None = None,
) -> dict[str, Any]:
    return release_world_intel_story_claim(
        db_path,
        story_key=story_key,
        processor_run_id=processor_run_id,
        now=now,
        reason="merge_cloud_retry_queued",
        error_kind=str(error_kind or "merge_timeout"),
        retry_after_seconds=resolve_world_intel_retry_after_seconds(
            error_kind=str(error_kind or "merge_timeout"),
            stage="merge",
        ),
    )

def retrieve_merge_candidates(
    db_path: str,
    *,
    event: dict[str, Any],
    window_end: str,
    limit: int = DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
    near_days: int = 14,
    long_days: int = 180,
    load_event_by_id_fn=None,
) -> list[dict[str, Any]]:
    if load_event_by_id_fn is None:
        from services.app.intelligence import build as build_facade

        load_event_by_id_fn = build_facade.load_world_intel_event_by_id
    init_world_intelligence_tables(db_path)
    selected_limit = max(1, int(limit))
    with connect_world_intelligence_db(db_path) as conn:
        thread_candidates = _load_thread_memory_candidate_summaries(
            conn,
            event=event,
            window_end=window_end,
            near_days=near_days,
            long_days=long_days,
        )
    snapshot_candidates = _load_event_snapshot_candidate_summaries(
        db_path,
        event=event,
        window_end=window_end,
        near_days=near_days,
        long_days=long_days,
    )
    candidates_by_event: dict[str, dict[str, Any]] = {}
    for candidate in list(thread_candidates) + list(snapshot_candidates):
        event_id = str(candidate.get("event_id") or "")
        if not event_id:
            continue
        existing = candidates_by_event.get(event_id)
        if existing is None or _candidate_sort_key(candidate) > _candidate_sort_key(existing):
            candidates_by_event[event_id] = dict(candidate)
    candidates = list(candidates_by_event.values())
    near_candidates = [item for item in candidates if bool(item.get("is_near_field"))]
    near_candidates.sort(key=_candidate_sort_key, reverse=True)
    ordered_candidates = near_candidates
    if _should_use_long_field_recall(event, near_candidates):
        far_candidates = [item for item in candidates if not bool(item.get("is_near_field"))]
        far_candidates.sort(key=_candidate_sort_key, reverse=True)
        ordered_candidates = near_candidates + far_candidates
    ordered: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    for item in ordered_candidates:
        event_id = str(item.get("event_id") or "")
        if not event_id or event_id in seen_event_ids:
            continue
        seen_event_ids.add(event_id)
        ordered.append(item)
        if len(ordered) >= selected_limit:
            break
    hydrated: list[dict[str, Any]] = []
    for item in ordered:
        hydrated_candidate = load_event_by_id_fn(db_path, event_id=str(item.get("event_id") or ""))
        if hydrated_candidate is None:
            continue
        hydrated_candidate["merge_score"] = float(item.get("merge_score") or 0)
        hydrated_candidate["is_near_field"] = bool(item.get("is_near_field"))
        hydrated_candidate["alias_story_hit"] = bool(item.get("alias_story_hit"))
        hydrated_candidate["alias_title_hit"] = bool(item.get("alias_title_hit"))
        hydrated_candidate["candidate_recall_reason"] = str(item.get("candidate_recall_reason") or "")
        hydrated_candidate["thread_alias_story_keys"] = list(item.get("alias_story_keys") or [])
        hydrated_candidate["thread_alias_titles"] = list(item.get("alias_titles") or [])
        hydrated_candidate["recent_titles"] = list(item.get("recent_titles") or [])
        hydrated_candidate["entity_overlap_count"] = int(item.get("entity_overlap_count") or 0)
        hydrated.append(hydrated_candidate)
    return hydrated
