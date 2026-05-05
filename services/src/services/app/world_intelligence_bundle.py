"""Read-only world intelligence bundle builder."""

from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from services.app.intelligence.inference import assess_world_intelligence_localization
from services.app.world_intelligence_geo import normalize_primary_geo
from services.app.world_intelligence_classify import normalize_world_intel_main_category
from services.app.world_intelligence_config import (
    DEFAULT_CATEGORY_EVENT_LIMIT,
    DEFAULT_FOLLOWUP_QUEUE_LIMIT,
    DEFAULT_PRIORITY_QUEUE_LIMIT,
    DEFAULT_READ_ARCHIVE_LIMIT,
    DEFAULT_SINCE_HOURS,
    DEFAULT_TOP_EVENT_LIMIT,
    FOLLOWUP_SOURCE_COUNT_THRESHOLD,
    FOLLOWUP_TIMELINE_UPDATES_THRESHOLD,
    MAIN_CATEGORIES,
    ROUGH_AUTHORITY_PUBLISHERS,
    WORLD_INTELLIGENCE_HEADLINE,
)
from services.app.world_intelligence_ingest import compute_window, connect_world_intelligence_db
from services.app.world_intelligence_models import (
    assess_title_signal,
    canonical_domain,
    clean_display_title,
    extract_keywords,
    normalize_text,
    normalize_title,
)
from services.app.world_intelligence_quality import evaluate_world_intelligence_frontdoor
from services.app.world_intelligence_read_state import project_frontdoor_state
from services.app.world_intelligence_governance_repairs import list_world_intel_dead_letter_candidates
from services.app.world_intelligence_summary_citations import build_event_summary_claims
from services.app.world_intelligence_trust_read_model import (
    build_world_intel_event_trust_snapshot,
    compute_world_intel_event_trust_snapshot_inline,
)
from services.app.world_intelligence_duplicate_candidates import (
    count_open_duplicate_candidates_by_event,
    list_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_consumption import (
    DEFAULT_FOLLOWUP_LIMIT,
    DEFAULT_PRIORITY_LIMIT,
    DEFAULT_WATCH_LIMIT,
    DEFAULT_WEAK_SIGNAL_LIMIT,
    WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
    build_world_intel_attention_item,
    build_world_intel_compact_attention_item,
    build_world_intel_event_current_state,
    build_world_intel_event_freshness,
    build_world_intel_event_knowledge_candidate,
    build_world_intel_event_attention_reason,
    build_world_intel_event_source_basis,
    build_world_intel_event_suggested_actions,
    build_world_intel_event_trust_summary,
    build_world_intel_event_writing_signal,
    build_world_intelligence_attention_policy,
    generated_at_text,
)

_FRONTDOOR_BLOCKED_CATEGORIES = {"娱乐", "体育"}
_HOTLIST_ONLY_HINTS = (
    "球迷",
    "夺冠",
    "联赛",
    "杯赛",
    "总决赛",
    "半决赛",
    "淘汰赛",
    "进球",
    "绝杀",
    "点球",
    "主帅",
    "教练",
    "曼联",
    "曼城",
    "英超",
    "欧冠",
    "nba",
    "cba",
    "f1",
    "网球",
    "足球",
    "篮球",
    "歌手",
    "演员",
    "影星",
    "明星",
    "偶像",
    "剧集",
    "综艺",
    "票房",
    "演唱会",
    "专辑",
    "粉丝",
    "嘉宾阵容",
    "reality show",
    "variety show",
    "concert",
    "album",
    "box office",
    "premiere",
    "finals",
    "semi final",
    "champion",
    "goal",
    "fans",
    "coach",
    "manager",
    "guardiola",
)
_HARD_NEWS_OVERRIDE_HINTS = (
    "政府",
    "国务院",
    "白宫",
    "国会",
    "外交",
    "制裁",
    "军方",
    "海军",
    "空军",
    "战争",
    "冲突",
    "停火",
    "袭击",
    "地震",
    "暴雨",
    "洪水",
    "火灾",
    "事故",
    "警方",
    "法院",
    "监管",
    "央行",
    "利率",
    "通胀",
    "股市",
    "财报",
    "外交部",
    "election",
    "government",
    "policy",
    "sanction",
    "military",
    "ceasefire",
    "attack",
    "regulator",
    "federal reserve",
    "central bank",
    "inflation",
    "tariff",
    "earnings",
)


def build_world_intelligence_bundle(
    *,
    events: list[dict[str, Any]],
    window_start: str,
    window_end: str,
    source_health: str = "healthy",
    classification_review_queue: list[dict[str, Any]] | None = None,
    active_unread_count: int | None = None,
    watch_queue_limit: int | None = None,
    weak_signal_limit: int | None = None,
) -> dict[str, Any]:
    priority_events: list[dict[str, Any]] = []
    watch_events: list[dict[str, Any]] = []
    suppressed_events: list[dict[str, Any]] = []
    for event in list(events or []):
        annotated = _annotate_frontdoor_signal(event)
        visibility_tier = str(annotated.get("frontdoor_visibility_tier") or "priority")
        if visibility_tier == "hidden":
            suppressed_events.append(annotated)
        elif visibility_tier == "watch":
            watch_events.append(annotated)
        else:
            priority_events.append(annotated)
    visible_events, duplicate_events = _dedupe_frontdoor_visible_events(priority_events + watch_events)
    visible_priority_events = [event for event in visible_events if str(event.get("frontdoor_visibility_tier") or "") == "priority"]
    visible_watch_events = [event for event in visible_events if str(event.get("frontdoor_visibility_tier") or "") == "watch"]
    visible_watch_events.extend(duplicate_events)
    visible_events = sorted(visible_priority_events + visible_watch_events, key=_event_rank_sort_key, reverse=True)
    geo_distribution = _summarize_geo_distribution(visible_events)
    events_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in visible_events:
        events_by_category[str(event.get("main_category") or "国际")].append(dict(event))
    categories: list[dict[str, Any]] = []
    quiet_categories: list[dict[str, Any]] = []
    coverage_status_by_category: dict[str, str] = {}
    for category in MAIN_CATEGORIES:
        category_events = sorted(
            events_by_category.get(category, []),
            key=_event_rank_sort_key,
            reverse=True,
        )
        if category_events:
            coverage_status_by_category[category] = "covered"
            categories.append(
                {
                    "name": category,
                    "status": "covered",
                    "event_count": len(category_events),
                    "unread_count": sum(1 for e in category_events if str(e.get("frontdoor_state") or "") == "未读"),
                    "incremental_count": sum(1 for e in category_events if str(e.get("frontdoor_state") or "") == "增量"),
                    "events": category_events[:DEFAULT_CATEGORY_EVENT_LIMIT],
                }
            )
        else:
            status = "quiet" if source_health == "healthy" else "possibly_coverage_gap"
            coverage_status_by_category[category] = status
            quiet_categories.append({"name": category, "status": status, "event_count": 0})
    top_events = sorted(
        visible_events,
        key=_event_rank_sort_key,
        reverse=True,
    )[:DEFAULT_TOP_EVENT_LIMIT]
    window_unread_count = sum(1 for event in visible_events if str(event.get("frontdoor_state") or "") == "未读")
    followup_queue = [
        dict(event)
        for event in sorted(
            list(visible_priority_events) + list(visible_watch_events),
            key=_queue_sort_key,
        )
        if event.get("is_followup_worthy")
        and str(event.get("frontdoor_state") or "") == "已读"
    ][:DEFAULT_FOLLOWUP_QUEUE_LIMIT]
    watch_queue = _apply_optional_limit([
        dict(event)
        for event in sorted(
            visible_watch_events,
            key=_queue_sort_key,
        )
        if str(event.get("frontdoor_state") or "") in {"未读", "增量"}
    ], watch_queue_limit)
    category_views = [
        {
            "name": item["name"],
            "status": item["status"],
            "event_count": item["event_count"],
            "unread_count": item.get("unread_count", 0),
            "incremental_count": item.get("incremental_count", 0),
            "events": list(item["events"]),
        }
        for item in categories
    ] + list(quiet_categories)
    bundle = {
        "window": {
            "start": window_start,
            "end": window_end,
        },
        "headline": _build_headline(len(events), len(categories)),
        "top_events": top_events,
        "categories": categories,
        "quiet_categories": quiet_categories,
        "classification_review_queue": list(classification_review_queue or []),
        "quality_report": {
            "source_health": source_health,
            "event_count": len(visible_events),
            "raw_event_count": len(list(events or [])),
            "covered_category_count": len(categories),
            "coverage_status_by_category": coverage_status_by_category,
            "review_queue_count": len(list(classification_review_queue or [])),
            "suppressed_event_count": len(suppressed_events),
            "watch_event_count": len(visible_watch_events),
            "dead_letter_count": sum(1 for event in visible_events if str(event.get("governance_state") or "") == "dead_letter"),
            "geo_distribution": dict(geo_distribution),
            "unknown_primary_geo_count": int(geo_distribution["unknown"]),
        },
        "summary": {
            "event_count": len(visible_events),
            "unread_count": window_unread_count,
            "active_unread_count": int(active_unread_count) if active_unread_count is not None else window_unread_count,
            "incremental_count": sum(1 for event in visible_events if str(event.get("frontdoor_state") or "") == "增量"),
            "continuing_count": sum(1 for event in visible_events if str(event.get("continuity_state") or "") == "continuing"),
            "followup_count": len(followup_queue),
            "watch_count": len(watch_queue),
            "read_count": sum(1 for event in visible_events if str(event.get("frontdoor_state") or "") == "已读"),
            "dead_letter_count": sum(1 for event in visible_events if str(event.get("governance_state") or "") == "dead_letter"),
            "covered_category_count": len(categories),
            "source_health": source_health,
            "geo_distribution": dict(geo_distribution),
        },
        "priority_queue": [
            dict(event)
            for event in sorted(
                visible_priority_events,
                key=_queue_sort_key,
            )
            if str(event.get("frontdoor_state") or "") in {"未读", "增量"}
        ][:DEFAULT_PRIORITY_QUEUE_LIMIT],
        "watch_queue": watch_queue,
        "followup_queue": followup_queue,
        "category_views": category_views,
        "category_views_compact": _build_category_views_compact(category_views),
        "read_archive": [
            dict(event)
            for event in sorted(
                visible_events,
                key=_event_rank_sort_key,
                reverse=True,
            )
            if str(event.get("frontdoor_state") or "") == "已读"
        ][:DEFAULT_READ_ARCHIVE_LIMIT],
        "weak_signals": _apply_optional_limit(
            list(suppressed_events) + list(classification_review_queue or []),
            weak_signal_limit,
        ),
    }
    bundle["frontdoor_quality_gate"] = evaluate_world_intelligence_frontdoor(bundle)
    bundle["quality_report"]["frontdoor_quality_status"] = str(bundle["frontdoor_quality_gate"].get("status") or "unknown")
    bundle["quality_report"]["frontdoor_quality_error_count"] = int(bundle["frontdoor_quality_gate"].get("error_count") or 0)
    return bundle


def _build_category_views_compact(category_views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact: list[dict[str, Any]] = []
    for item in list(category_views or []):
        compact.append(
            {
                "name": str(item.get("name") or ""),
                "status": str(item.get("status") or ""),
                "event_count": int(item.get("event_count") or 0),
                "unread_count": int(item.get("unread_count") or 0),
                "incremental_count": int(item.get("incremental_count") or 0),
                "events": [
                    _compact_frontdoor_event(event)
                    for event in list(item.get("events") or [])[:3]
                ],
            }
        )
    return compact


def _compact_frontdoor_event(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(event.get("event_id") or ""),
        "title_cn": str(event.get("title_cn") or ""),
        "title_original": str(event.get("title_original") or ""),
        "summary_cn": str(event.get("event_overview") or event.get("summary_cn") or "")[:220],
        "main_category": str(event.get("main_category") or ""),
        "importance_judgement": str(event.get("importance_judgement") or ""),
        "frontdoor_state": str(event.get("frontdoor_state") or ""),
        "governance_state": str(event.get("governance_state") or ""),
        "event_version": int(event.get("event_version") or 1),
        "source_count": int(event.get("source_count") or 0),
        "last_material_update_at": str(event.get("last_material_update_at") or ""),
    }


def _annotate_frontdoor_signal(event: dict[str, Any]) -> dict[str, Any]:
    annotated = dict(event)
    annotated["main_category"] = normalize_world_intel_main_category(annotated.get("main_category"))
    annotated["sources"] = _sort_sources_for_display(list(annotated.get("sources") or []))
    rewritten_title = _rewrite_frontdoor_title_from_summary(event)
    if rewritten_title:
        annotated["title_cn"] = rewritten_title
    original_title = str(event.get("title_cn") or event.get("title_original") or "")
    cleaned_title = clean_display_title(original_title)
    if cleaned_title and cleaned_title != original_title:
        if str(event.get("title_cn") or ""):
            annotated["title_cn"] = cleaned_title
        annotated["title_original"] = cleaned_title
    annotated["primary_geo"] = normalize_primary_geo(str(event.get("primary_geo") or ""), event=annotated)
    title_signal = assess_title_signal(str(annotated.get("title_cn") or annotated.get("title_original") or ""))
    original_title_signal = assess_title_signal(str(event.get("title_original") or ""))
    title_signal_level = str(title_signal.get("level") or "")
    original_title_signal_level = str(original_title_signal.get("level") or "")
    importance = str(event.get("importance_judgement") or "low")
    source_count = int(event.get("source_count") or 0)
    authority_count = int(event.get("rough_authority_count") or 0)
    frontdoor_state = str(event.get("frontdoor_state") or "")
    original_title_raw = str(event.get("title_original") or "").strip()
    timeline_updates = _visible_recent_updates(annotated)
    annotated["timeline_updates"] = timeline_updates
    timeline_updates_count = len(timeline_updates)
    annotated["timeline_updates_count"] = timeline_updates_count
    # 「持续关注」入栏标记：来源数高或时间线增量多 = 事态发展复杂，已读后仍值得回看
    annotated["is_followup_worthy"] = (
        source_count >= FOLLOWUP_SOURCE_COUNT_THRESHOLD
        or timeline_updates_count >= FOLLOWUP_TIMELINE_UPDATES_THRESHOLD
    )
    annotated["current_theme_title"] = _current_theme_title(annotated, timeline_updates=timeline_updates)
    annotated["event_overview"] = _current_event_overview(annotated)
    localization_assessment = assess_world_intelligence_localization(
        title_cn=str(annotated.get("title_cn") or ""),
        summary_cn=str(annotated.get("event_overview") or annotated.get("summary_cn") or ""),
    )
    suppression_reason = ""
    visibility_tier = "priority"
    if str(annotated.get("main_category") or "") in _FRONTDOOR_BLOCKED_CATEGORIES:
        visibility_tier = "hidden"
        suppression_reason = "non_frontdoor_category"
    elif _is_hotlist_only_frontdoor_event(annotated):
        visibility_tier = "hidden"
        suppression_reason = "hotlist_only_topic"
    elif _is_half_baked_frontdoor_event(annotated, title_signal=title_signal):
        visibility_tier = "hidden"
        suppression_reason = "low_signal_frontdoor"
    elif title_signal_level == "reject":
        visibility_tier = "hidden"
        suppression_reason = "low_signal_frontdoor"
    elif str(annotated.get("governance_state") or "") == "dead_letter":
        visibility_tier = "watch"
        suppression_reason = "governance_dead_letter"
    elif str(localization_assessment.get("reason") or "") in {"title_pending_translation", "summary_pending_translation"}:
        visibility_tier = "hidden"
        suppression_reason = "low_signal_frontdoor"
    elif not annotated["event_overview"] and title_signal_level != "strong":
        visibility_tier = "hidden"
        suppression_reason = "low_signal_frontdoor"
    elif (
        str(annotated.get("main_category") or "") == "社会"
        and importance == "low"
        and source_count < 2
        and authority_count < 1
    ):
        visibility_tier = "watch"
        suppression_reason = "low_signal_social"
    elif (
        original_title_raw
        and original_title_signal_level in {"reject", "weak"}
        and source_count < 4
        and authority_count < 1
        and frontdoor_state != "增量"
    ):
        visibility_tier = "watch"
        suppression_reason = "low_signal_frontdoor"
    elif title_signal_level == "weak" and frontdoor_state != "增量" and authority_count < 1:
        visibility_tier = "watch"
        suppression_reason = "low_signal_frontdoor"
    elif frontdoor_state == "未读" and importance == "low" and (source_count < 3 or authority_count < 1):
        visibility_tier = "watch"
        suppression_reason = "low_signal_frontdoor"
    annotated["title_signal_level"] = title_signal_level
    annotated["title_signal_reason"] = str(title_signal.get("reason") or "")
    annotated["original_title_signal_level"] = original_title_signal_level
    annotated["original_title_signal_reason"] = str(original_title_signal.get("reason") or "")
    annotated["localization_ready"] = bool(localization_assessment.get("ready"))
    annotated["localization_reason"] = str(localization_assessment.get("reason") or "")
    annotated["frontdoor_visibility_tier"] = visibility_tier
    annotated["suppression_reason"] = suppression_reason
    return annotated


def _dedupe_frontdoor_visible_events(events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ranked_events = sorted(
        [dict(item) for item in list(events or [])],
        key=_event_rank_sort_key,
        reverse=True,
    )
    kept: list[dict[str, Any]] = []
    kept_by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    context_cache: dict[int, dict[str, Any]] = {}
    demoted: list[dict[str, Any]] = []
    for event in ranked_events:
        duplicate_of: dict[str, Any] | None = None
        shared_keywords: list[str] = []
        event_context = _frontdoor_dedupe_context(event, context_cache)
        for existing in kept_by_category.get(str(event_context.get("main_category") or ""), []):
            existing_context = _frontdoor_dedupe_context(existing, context_cache)
            shared_keywords = _frontdoor_shared_keywords_from_context(event_context, existing_context)
            if _is_frontdoor_near_duplicate_from_context(
                event_context,
                existing_context,
                shared_keywords=shared_keywords,
            ):
                duplicate_of = existing
                break
        if duplicate_of is None:
            kept.append(event)
            kept_by_category[str(event_context.get("main_category") or "")].append(event)
            continue
        demoted_event = dict(event)
        demoted_event["frontdoor_visibility_tier"] = "watch"
        demoted_event["suppression_reason"] = "duplicate_frontdoor"
        demoted_event["duplicate_of_event_id"] = str(duplicate_of.get("event_id") or "")
        demoted_event["duplicate_shared_keywords"] = list(shared_keywords)
        demoted.append(demoted_event)
    return kept, demoted


def _apply_optional_limit(items: list[dict[str, Any]], limit: int | None) -> list[dict[str, Any]]:
    if limit is None:
        return list(items)
    try:
        normalized_limit = int(limit)
    except (TypeError, ValueError):
        return list(items)
    if normalized_limit <= 0:
        return []
    return list(items)[:normalized_limit]


def _frontdoor_dedupe_context(
    event: dict[str, Any],
    cache: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cache_key = id(event)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    title = normalize_title(
        _frontdoor_dedupe_title(
            str(event.get("current_theme_title") or event.get("title_cn") or event.get("title_original") or "")
        )
    )
    context = {
        "main_category": str(event.get("main_category") or ""),
        "dedupe_title": title,
        "title_signal_level": str(assess_title_signal(title).get("level") or "") if title else "",
        "keywords": {
            token
            for token in _frontdoor_candidate_keywords(event)
            if token and token != "misc"
        },
        "topics": {
            normalize_title(str(tag or ""))
            for tag in list(event.get("topic_tags") or [])
            if normalize_title(str(tag or ""))
        },
    }
    if cache is not None:
        cache[cache_key] = context
    return context


def _frontdoor_shared_keywords_from_context(
    left: dict[str, Any],
    right: dict[str, Any],
) -> list[str]:
    return sorted(set(left.get("keywords") or set()) & set(right.get("keywords") or set()))


def _is_frontdoor_near_duplicate_from_context(
    left: dict[str, Any],
    right: dict[str, Any],
    *,
    shared_keywords: list[str] | None = None,
) -> bool:
    if str(left.get("main_category") or "") != str(right.get("main_category") or ""):
        return False
    left_title = str(left.get("dedupe_title") or "")
    right_title = str(right.get("dedupe_title") or "")
    if not left_title or not right_title:
        return False
    if left_title == right_title or left_title in right_title or right_title in left_title:
        return True
    if (
        str(left.get("title_signal_level") or "") != "strong"
        and str(right.get("title_signal_level") or "") != "strong"
    ):
        return False
    shared = list(shared_keywords or _frontdoor_shared_keywords_from_context(left, right))
    if len(shared) >= 3:
        return True
    if len(shared) >= 2 and len(set(left.get("topics") or set()) & set(right.get("topics") or set())) >= 1:
        return True
    if len(shared) < 2:
        return False
    return SequenceMatcher(None, left_title, right_title).ratio() >= 0.72


def _is_hotlist_only_frontdoor_event(event: dict[str, Any]) -> bool:
    main_category = str(event.get("main_category") or "")
    if main_category in _FRONTDOOR_BLOCKED_CATEGORIES:
        return True
    text = normalize_title(
        " ".join(
            [
                str(event.get("current_theme_title") or ""),
                str(event.get("title_cn") or ""),
                str(event.get("title_original") or ""),
                str(event.get("event_overview") or event.get("summary_cn") or ""),
                " ".join(str(tag or "") for tag in list(event.get("topic_tags") or []) if str(tag or "").strip()),
            ]
        )
    )
    if not text:
        return False
    if any(marker in text for marker in _HARD_NEWS_OVERRIDE_HINTS):
        return False
    return any(marker in text for marker in _HOTLIST_ONLY_HINTS)


def _event_rank_sort_key(item: dict[str, Any]) -> tuple[int, int, int, int, int, int, str]:
    rank_tuple = tuple(int(part) for part in list(item.get("rank_tuple") or [0, 0, 0, 0]))
    priority_weight = 1 if str(item.get("frontdoor_visibility_tier") or "priority") == "priority" else 0
    padded = rank_tuple + (0,) * max(0, 4 - len(rank_tuple))
    timeline_updates_count = int(item.get("timeline_updates_count") or len(item.get("timeline_updates") or []))
    # 综合排序：优先级 → 重要度 → 来源数 → 时间线增量数 → 权威 → 连续性 → event_id 兜底
    return (
        priority_weight,
        padded[0],
        padded[1],
        timeline_updates_count,
        padded[2],
        padded[3],
        str(item.get("event_id") or ""),
    )


def _queue_sort_key(item: dict[str, Any]) -> tuple[bool, int, int, int, int, int, str]:
    rank_tuple = tuple(int(part) for part in list(item.get("rank_tuple") or [0, 0, 0, 0]))
    padded = rank_tuple + (0,) * max(0, 4 - len(rank_tuple))
    timeline_updates_count = int(item.get("timeline_updates_count") or len(item.get("timeline_updates") or []))
    return (
        str(item.get("frontdoor_state") or "") != "增量",
        -padded[0],                      # importance
        -padded[1],                      # source_count
        -timeline_updates_count,          # 时间线增量越多排越前（事态发展复杂）
        -padded[2],                      # authority_count
        -padded[3],                      # continuity
        str(item.get("event_id") or ""),
    )


def _frontdoor_shared_keywords(left: dict[str, Any], right: dict[str, Any]) -> list[str]:
    left_keywords = set(_frontdoor_candidate_keywords(left))
    right_keywords = set(_frontdoor_candidate_keywords(right))
    return sorted(token for token in (left_keywords & right_keywords) if token and token != "misc")


def _frontdoor_candidate_keywords(event: dict[str, Any]) -> list[str]:
    title = _frontdoor_dedupe_title(
        str(event.get("current_theme_title") or event.get("title_cn") or event.get("title_original") or "")
    )
    topic_tags = " ".join(str(tag or "") for tag in list(event.get("topic_tags") or []) if str(tag or "").strip())
    keywords = extract_keywords(f"{title} {topic_tags}", limit=8)
    if keywords and keywords != ["misc"]:
        return keywords
    fallback_title = normalize_title(title)
    return [fallback_title] if fallback_title else []


def _is_frontdoor_near_duplicate(
    left: dict[str, Any],
    right: dict[str, Any],
    *,
    shared_keywords: list[str] | None = None,
) -> bool:
    left_context = _frontdoor_dedupe_context(left)
    right_context = _frontdoor_dedupe_context(right)
    return _is_frontdoor_near_duplicate_from_context(
        left_context,
        right_context,
        shared_keywords=shared_keywords or _frontdoor_shared_keywords_from_context(left_context, right_context),
    )


def _frontdoor_topic_overlap(left: dict[str, Any], right: dict[str, Any]) -> int:
    left_topics = {
        normalize_title(str(tag or ""))
        for tag in list(left.get("topic_tags") or [])
        if normalize_title(str(tag or ""))
    }
    right_topics = {
        normalize_title(str(tag or ""))
        for tag in list(right.get("topic_tags") or [])
        if normalize_title(str(tag or ""))
    }
    return len(left_topics & right_topics)


def _frontdoor_dedupe_title(title: str) -> str:
    return normalize_text(str(title or "").replace("[待翻译]", ""))


def _is_half_baked_frontdoor_event(event: dict[str, Any], *, title_signal: dict[str, Any]) -> bool:
    if int(event.get("rough_authority_count") or 0) >= 1:
        return False
    if str(event.get("frontdoor_state") or "") == "增量":
        return False
    title_cn = str(event.get("title_cn") or "")
    title_original = str(event.get("title_original") or "")
    if not title_cn or not title_original:
        return False
    if normalize_title(title_cn) != normalize_title(title_original):
        return False
    if int(title_signal.get("cjk_token_count") or 0) > 0:
        return False
    summary = normalize_title(str(event.get("summary_cn") or ""))
    if not summary:
        return False
    return any(marker in summary for marker in ("actor1=", "actor2=", "event_code=", "location=", "tone=", "source="))


def _rewrite_frontdoor_title_from_summary(event: dict[str, Any]) -> str:
    title_cn = str(event.get("title_cn") or "")
    title_original = str(event.get("title_original") or "")
    if not title_cn or not title_original:
        return ""
    if normalize_title(title_cn) != normalize_title(title_original):
        return ""
    if str(assess_title_signal(title_cn).get("level") or "") != "strong":
        return ""
    summary = normalize_text(str(event.get("summary_cn") or ""))
    if not summary or _is_machine_summary(summary) or _is_meta_summary(summary):
        return ""
    if not re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", summary):
        return ""
    candidate = re.sub(r"^据[^，。；:：]{1,40}(报道|消息|称|显示|披露)[，,:：]?", "", summary)
    candidate = re.sub(r"（[^）]*(事件代码|actor|event_code|location|tone|source)[^）]*）", "", candidate, flags=re.IGNORECASE)
    candidate = candidate.split("。", 1)[0].split("；", 1)[0].strip(" ，,:：;")
    if "，" in candidate:
        candidate = candidate.split("，", 1)[0].strip(" ，,:：;")
    if len(candidate) < 6:
        return ""
    return candidate


def _is_machine_summary(summary: str) -> bool:
    normalized = normalize_title(summary)
    return any(marker in normalized for marker in ("actor1=", "actor2=", "event_code=", "location=", "tone=", "source="))


def _is_meta_summary(summary: str) -> bool:
    normalized = normalize_text(summary)
    return any(marker in normalized for marker in ("标题信息密度", "多源重复收录", "候选事件", "信号仍偏弱", "保留为候选"))


def _visible_recent_updates(event: dict[str, Any]) -> list[dict[str, Any]]:
    visible: list[dict[str, Any]] = []
    for update in list(event.get("recent_updates") or []):
        title = str(update.get("title_cn") or update.get("title_original") or update.get("update_id") or "")
        title_level = str(assess_title_signal(title).get("level") or "")
        summary = normalize_text(str(update.get("summary_cn") or ""))
        if title_level == "reject":
            continue
        if _is_machine_summary(summary):
            continue
        visible.append(dict(update))
        if len(visible) >= 3:
            break
    return visible


def _current_theme_title(event: dict[str, Any], *, timeline_updates: list[dict[str, Any]]) -> str:
    for update in list(timeline_updates or []):
        if str(update.get("update_kind") or "") != "turning_update":
            continue
        title = clean_display_title(str(update.get("title_cn") or update.get("title_original") or ""))
        if title:
            return title
    return clean_display_title(str(event.get("title_cn") or event.get("title_original") or event.get("event_id") or ""))


def _current_event_overview(event: dict[str, Any]) -> str:
    for update in list(event.get("timeline_updates") or []):
        if str(update.get("update_kind") or "") == "turning_update":
            summary = _best_display_summary(update)
            if summary:
                return summary
    summary = _best_display_summary(event)
    if summary:
        return summary
    return ""


def _best_display_summary(payload: dict[str, Any]) -> str:
    summary = normalize_text(str(payload.get("summary_cn") or ""))
    if summary and not _is_machine_summary(summary) and not _is_meta_summary(summary):
        return summary
    return ""


def _sort_sources_for_display(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        list(sources or []),
        key=lambda item: (
            str(item.get("publisher") or "") in ROUGH_AUTHORITY_PUBLISHERS,
            assess_title_signal(str(item.get("title_original") or "")).get("level") == "strong",
            str(item.get("published_at") or ""),
            str(item.get("url") or ""),
        ),
        reverse=True,
    )


def build_world_intelligence_bundle_from_db(
    db_path: str,
    *,
    since_hours: int = DEFAULT_SINCE_HOURS,
    now=None,
    geo_filter: str = "",
    category_filter: str = "",
    watch_queue_limit: int | None = None,
    weak_signal_limit: int | None = None,
) -> dict[str, Any]:
    """Build the frontdoor bundle from DB.

    geo_filter: '' = 总览 (all events), 'china' = 中国 board, 'wuxi' = 无锡 board
    category_filter: '' = all categories, or specific category name
    """
    window_start, window_end = compute_window(since_hours=since_hours, now=now)
    if not _world_intelligence_db_exists(db_path):
        return _build_unavailable_world_intelligence_bundle(
            window_start=window_start,
            window_end=window_end,
            geo_filter=geo_filter,
            category_filter=category_filter,
            status="unavailable",
            reason="world_intelligence_db_not_initialized",
        )
    try:
        with connect_world_intelligence_db(db_path, read_only=True) as conn:
            run = conn.execute(
                """
                SELECT run_id, source_health
                FROM world_intel_runs
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
            event_rows = conn.execute(
                """
                SELECT
                    event_id,
                    story_key,
                    window_start,
                    window_end,
                    title_cn,
                    title_original,
                    summary_cn,
                    main_category,
                    topic_tags_json,
                    source_count,
                    rough_authority_count,
                    importance_judgement,
                    continuity_state,
                    why_included,
                    classification_confidence,
                    merge_confidence,
                    source_mix_json,
                    rank_bucket,
                    rank_tuple_json,
                    read_state,
                    attention_state,
                    first_seen_at,
                    last_seen_at,
                    last_material_update_at,
                    material_update_reason,
                    last_read_at,
                    read_version,
                    active_in_window,
                    window_bucket_day,
                    window_bucket_week,
                    window_bucket_month,
                    COALESCE(primary_geo, '') as primary_geo,
                    COALESCE(governance_state, 'stable') as governance_state
                FROM world_intel_events
                WHERE active_in_window = 1
                  AND COALESCE(NULLIF(last_seen_at, ''), window_end) >= ?
                ORDER BY created_at DESC
                """,
                (window_start,),
            ).fetchall()
            review_rows = conn.execute(
                """
                SELECT story_key, title_original, title_cn, summary_cn, proposed_main_category, proposed_topic_tags_json, classification_confidence, reason
                FROM world_intel_review_samples
                WHERE created_at >= ?
                ORDER BY created_at ASC
                """,
                (window_start,),
            ).fetchall()
            active_unread_rows = conn.execute(
                """
                SELECT COALESCE(primary_geo, '') as primary_geo, main_category, title_cn, summary_cn
                FROM world_intel_events
                    WHERE active_in_window = 1
                      AND read_state = 'unread'
                    """
                ).fetchall()
            filtered_rows: list[tuple[Any, str, str]] = []
            event_ids: list[str] = []
            for row in event_rows:
                event_payload = {
                    "event_id": row[0],
                    "title_cn": row[4],
                    "title_original": row[5],
                    "summary_cn": row[6],
                    "source_mix": json.loads(row[16] or "[]"),
                    "sources": [],
                }
                primary_geo = normalize_primary_geo(str(row[31] or ""), event=event_payload)
                main_cat = normalize_world_intel_main_category(row[7])
                if not _localization_ready(title_cn=str(row[4] or ""), summary_cn=str(row[6] or "")):
                    continue
                if not _matches_world_intelligence_filters(
                    primary_geo=primary_geo,
                    main_category=main_cat,
                    geo_filter=geo_filter,
                    category_filter=category_filter,
                ):
                    continue
                filtered_rows.append((row, primary_geo, main_cat))
                event_ids.append(str(row[0] or ""))
            updates_by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
            sources_by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
            governance_job_summary_by_event: dict[str, dict[str, int]] = {}
            if event_ids:
                placeholders = ",".join("?" for _ in event_ids)
                update_rows = conn.execute(
                    f"""
                    SELECT
                        update_id,
                        event_id,
                        story_key,
                        update_kind,
                        title_cn,
                        title_original,
                        summary_cn,
                        source_count,
                        sources_json,
                        published_at,
                        continuity_state,
                        material_update_reason,
                        importance_judgement,
                        created_at
                    FROM world_intel_event_updates
                    WHERE event_id IN ({placeholders})
                    ORDER BY published_at DESC
                    """,
                    tuple(event_ids),
                ).fetchall()
                for row in update_rows:
                    if not _localization_ready(title_cn=str(row[4] or ""), summary_cn=str(row[6] or "")):
                        continue
                    updates = updates_by_event[str(row[1] or "")]
                    if len(updates) >= 3:
                        continue
                    updates.append(
                        {
                            "update_id": row[0],
                            "event_id": row[1],
                            "story_key": row[2],
                            "update_kind": row[3],
                            "title_cn": row[4],
                            "title_original": row[5],
                            "summary_cn": row[6],
                            "source_count": int(row[7] or 0),
                            "sources": json.loads(row[8] or "[]"),
                            "published_at": row[9],
                            "continuity_state": row[10],
                            "material_update_reason": row[11],
                            "importance_judgement": row[12],
                            "created_at": row[13],
                        }
                    )
                source_rows = conn.execute(
                    f"""
                    SELECT event_id, publisher, url, source_type, published_at, title_original
                    FROM world_intel_event_sources
                    WHERE event_id IN ({placeholders})
                    ORDER BY published_at DESC, url ASC
                    """,
                    tuple(event_ids),
                ).fetchall()
                for row in source_rows:
                    sources_by_event[str(row[0] or "")].append(
                        {
                            "publisher": row[1],
                            "url": row[2],
                            "source_type": row[3],
                            "published_at": row[4],
                            "title_original": row[5],
                        }
                    )
                for event_id, source_items in list(sources_by_event.items()):
                    sources_by_event[event_id] = _sort_sources_for_display(source_items)
                governance_job_summary_by_event = _load_governance_job_summary_by_event(conn, event_ids=event_ids)
            events = []
            for row, primary_geo, main_cat in filtered_rows:
                event_id = str(row[0] or "")
                event_sources = list(sources_by_event.get(event_id, []))
                governance_job_summary = dict(
                    governance_job_summary_by_event.get(
                        event_id,
                        {"pending_count": 0, "claimed_count": 0, "dead_letter_count": 0},
                    )
                )
                stored_governance_state = str(row[32] or "stable")
                events.append(
                    {
                        "event_id": row[0],
                        "story_key": row[1],
                        "window_start": row[2],
                        "window_end": row[3],
                        "title_cn": row[4],
                        "title_original": row[5],
                        "summary_cn": row[6],
                        "main_category": main_cat,
                        "topic_tags": json.loads(row[8] or "[]"),
                        "stored_source_count": int(row[9] or 0),
                        "source_count": _count_independent_sources(event_sources) or int(row[9] or 0),
                        "rough_authority_count": row[10],
                        "importance_judgement": row[11],
                        "continuity_state": row[12],
                        "why_included": row[13],
                        "classification_confidence": row[14],
                        "merge_confidence": row[15],
                        "source_mix": json.loads(row[16] or "[]"),
                        "rank_bucket": row[17],
                        "rank_tuple": json.loads(row[18] or "[]"),
                        "read_state": row[19],
                        "attention_state": row[20],
                        "first_seen_at": row[21],
                        "last_seen_at": row[22],
                        "last_material_update_at": row[23],
                        "material_update_reason": row[24],
                        "last_read_at": row[25],
                        "read_version": row[26],
                        "active_in_window": row[27],
                        "window_bucket_day": row[28],
                        "window_bucket_week": row[29],
                        "window_bucket_month": row[30],
                        "primary_geo": primary_geo,
                        "stored_governance_state": stored_governance_state,
                        "governance_state": _effective_governance_state(
                            stored_governance_state,
                            governance_job_summary,
                        ),
                        "governance_job_summary": governance_job_summary,
                        "frontdoor_state": project_frontdoor_state(
                            {
                                "read_state": row[19],
                                "attention_state": row[20],
                            }
                        ),
                        "sources": event_sources,
                        "recent_updates": list(updates_by_event.get(event_id, [])),
                    }
                )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return _build_unavailable_world_intelligence_bundle(
            window_start=window_start,
            window_end=window_end,
            geo_filter=geo_filter,
            category_filter=category_filter,
            status="degraded",
            reason="world_intelligence_schema_not_ready",
        )
    review_queue = [
        {
            "story_key": row[0],
            "title_original": row[1],
            "title_cn": row[2],
            "summary_cn": row[3],
            "proposed_main_category": row[4],
            "proposed_topic_tags": json.loads(row[5] or "[]"),
            "classification_confidence": row[6],
            "reason": row[7],
        }
        for row in review_rows
        if _localization_ready(title_cn=str(row[2] or ""), summary_cn=str(row[3] or ""))
    ]
    if events:
        try:
            duplicate_counts = count_open_duplicate_candidates_by_event(
                db_path,
                [str(e.get("event_id") or "") for e in events],
            )
        except Exception:
            duplicate_counts = {}
        for event in events:
            event_id_key = str(event.get("event_id") or "")
            sources_for_event = list(event.get("sources") or [])
            latest_source = ""
            for src in sources_for_event:
                published = str(src.get("published_at") or "").strip()
                if published and published > latest_source:
                    latest_source = published
            jobs_summary = event.get("governance_job_summary") or {}
            pending_jobs = (
                int(jobs_summary.get("pending_count") or 0)
                + int(jobs_summary.get("claimed_count") or 0)
            )
            try:
                snapshot = compute_world_intel_event_trust_snapshot_inline(
                    event={
                        "event_id": event_id_key,
                        "governance_state": event.get("governance_state"),
                        "last_material_update_at": event.get("last_material_update_at"),
                    },
                    pending_governance_count=pending_jobs,
                    unresolved_duplicate_count=int(duplicate_counts.get(event_id_key, 0)),
                    latest_source_published_at=latest_source or None,
                    source_count=len(sources_for_event),
                    now=now,
                )
            except Exception:
                snapshot = None
            if snapshot:
                event["trust_snapshot"] = snapshot
                event["trust_state"] = snapshot.get("trust_state")
                event["trust_badges"] = list(snapshot.get("badges") or [])
            open_dup = int(duplicate_counts.get(event_id_key, 0))
            if open_dup > 0 and str(event.get("stored_governance_state") or "") == "stable":
                event["governance_state"] = _effective_governance_state(
                    str(event.get("stored_governance_state") or "stable"),
                    event.get("governance_job_summary") or {},
                    open_duplicate_count=open_dup,
                )
    active_unread_count = sum(
        1
        for row in active_unread_rows
        if _localization_ready(title_cn=str(row[2] or ""), summary_cn=str(row[3] or ""))
        if _matches_world_intelligence_filters(
            primary_geo=normalize_primary_geo(
                str(row[0] or ""),
                event={"title_cn": row[2], "summary_cn": row[3]},
            ),
            main_category=normalize_world_intel_main_category(row[1]),
            geo_filter=geo_filter,
            category_filter=category_filter,
        )
    )
    bundle = build_world_intelligence_bundle(
        events=events,
        window_start=window_start,
        window_end=window_end,
        source_health=str(run[1] if run is not None else "degraded_source"),
        classification_review_queue=review_queue,
        active_unread_count=active_unread_count,
        watch_queue_limit=watch_queue_limit,
        weak_signal_limit=weak_signal_limit,
    )
    bundle["status"] = "ok"
    bundle["run_id"] = str(run[0]) if run is not None else ""
    bundle["geo_filter"] = geo_filter
    bundle["category_filter"] = category_filter
    return bundle


def _matches_world_intelligence_filters(
    *,
    primary_geo: str,
    main_category: str,
    geo_filter: str,
    category_filter: str,
) -> bool:
    if geo_filter == "china" and primary_geo not in ("china", "wuxi"):
        return False
    if geo_filter == "wuxi" and primary_geo != "wuxi":
        return False
    if category_filter and main_category != category_filter:
        return False
    return True


def _summarize_geo_distribution(events: list[dict[str, Any]]) -> dict[str, int]:
    distribution = {"wuxi": 0, "china": 0, "world": 0, "unknown": 0}
    for event in list(events or []):
        primary_geo = normalize_primary_geo(str(event.get("primary_geo") or ""), event=event)
        distribution[primary_geo] = distribution.get(primary_geo, 0) + 1
    return distribution


def _source_identity(*, publisher: str | None = None, url: str | None = None) -> str:
    publisher_identity = normalize_title(str(publisher or ""))
    if publisher_identity:
        return publisher_identity
    return canonical_domain(str(url or ""), publisher=publisher)


def _count_independent_sources(sources: list[dict[str, Any]]) -> int:
    identities = {
        _source_identity(publisher=str(source.get("publisher") or ""), url=str(source.get("url") or ""))
        for source in list(sources or [])
    }
    return len({identity for identity in identities if identity})


def build_world_intelligence_attention_pack_from_db(
    db_path: str,
    *,
    since_hours: int = DEFAULT_SINCE_HOURS,
    now=None,
    geo_filter: str = "",
    category_filter: str = "",
    priority_limit: int = DEFAULT_PRIORITY_LIMIT,
    watch_limit: int = DEFAULT_WATCH_LIMIT,
    followup_limit: int = DEFAULT_FOLLOWUP_LIMIT,
    weak_signal_limit: int = DEFAULT_WEAK_SIGNAL_LIMIT,
    detail_level: str = "full",
) -> dict[str, Any]:
    normalized_detail_level = str(detail_level or "full").strip().lower()
    if normalized_detail_level not in {"compact", "full"}:
        normalized_detail_level = "full"
    item_builder = (
        build_world_intel_compact_attention_item
        if normalized_detail_level == "compact"
        else build_world_intel_attention_item
    )
    policy = build_world_intelligence_attention_policy(
        priority_limit=priority_limit,
        watch_limit=watch_limit,
        followup_limit=followup_limit,
        weak_signal_limit=weak_signal_limit,
    )
    bundle = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=since_hours,
        now=now,
        geo_filter=geo_filter,
        category_filter=category_filter,
        watch_queue_limit=int(policy["watch_limit"]),
        weak_signal_limit=int(policy["weak_signal_limit"]),
    )
    status = str(bundle.get("status") or "ok")
    source_health = {
        "status": str((bundle.get("quality_report") or {}).get("source_health") or (bundle.get("summary") or {}).get("source_health") or "unknown"),
        "quality_status": str((bundle.get("quality_report") or {}).get("frontdoor_quality_status") or "unknown"),
        "event_count": int((bundle.get("quality_report") or {}).get("event_count") or 0),
        "raw_event_count": int((bundle.get("quality_report") or {}).get("raw_event_count") or 0),
    }
    return {
        "status": status,
        "contract_name": WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
        "detail_level": normalized_detail_level,
        "window": dict(bundle.get("window") or {}),
        "attention_budget": {
            "priority_limit": int(policy["priority_limit"]),
            "watch_limit": int(policy["watch_limit"]),
            "followup_limit": int(policy["followup_limit"]),
            "weak_signal_limit": int(policy["weak_signal_limit"]),
            "estimated_reading_minutes": int(policy["human_reading_budget_minutes"]),
            "policy_version": str(policy["policy_version"]),
        },
        "attention_policy": policy,
        "priority_items": [
            item_builder(event, attention_tier="priority")
            for event in list(bundle.get("priority_queue") or [])[: int(policy["priority_limit"])]
        ],
        "watch_items": [
            item_builder(event, attention_tier="watch")
            for event in list(bundle.get("watch_queue") or [])[: int(policy["watch_limit"])]
        ],
        "followup_items": [
            item_builder(event, attention_tier="followup")
            for event in list(bundle.get("followup_queue") or [])[: int(policy["followup_limit"])]
        ],
        "weak_signals": [
            item_builder(event, attention_tier="weak_signal")
            for event in list(bundle.get("weak_signals") or [])[: int(policy["weak_signal_limit"])]
        ],
        "source_health": source_health,
        "backlog_health": _safe_world_intelligence_backlog_health(db_path),
        "generated_at": generated_at_text(now),
    }


def build_world_intelligence_event_decision_card_from_db(
    db_path: str,
    *,
    event_id: str,
    since_hours: int = DEFAULT_SINCE_HOURS,
    now=None,
) -> dict[str, Any]:
    target_event_id = str(event_id or "").strip()
    if not target_event_id:
        return _world_intelligence_event_decision_card_not_found(target_event_id, reason="event_id_required", now=now)
    event = load_world_intelligence_event_detail_from_db(db_path, event_id=target_event_id)
    if event is None:
        return _world_intelligence_event_decision_card_not_found(target_event_id, reason="event_not_found", now=now)
    annotated = _annotate_frontdoor_signal(event)
    source_basis = build_world_intel_event_source_basis(annotated)
    return {
        "status": "ok",
        "contract_name": WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
        "event_id": target_event_id,
        "title": str(annotated.get("current_theme_title") or annotated.get("title_cn") or annotated.get("title_original") or target_event_id),
        "summary": str(annotated.get("event_overview") or annotated.get("summary_cn") or ""),
        "current_state": build_world_intel_event_current_state(annotated),
        "why_this_matters": build_world_intel_event_attention_reason(annotated, attention_tier=str(annotated.get("frontdoor_visibility_tier") or "priority")),
        "what_changed": _build_event_what_changed(annotated),
        "trust": build_world_intel_event_trust_summary(annotated),
        "timeline_digest": _build_event_timeline_digest(annotated),
        "source_basis": source_basis,
        "summary_claims": list(annotated.get("summary_claims") or []),
        "suggested_actions": build_world_intel_event_suggested_actions(annotated),
        "governance_state": {
            "state": str(annotated.get("governance_state") or ""),
            "stored_state": str(annotated.get("stored_governance_state") or ""),
            "job_summary": dict(annotated.get("governance_job_summary") or {}),
            "duplicate_candidates": list(annotated.get("duplicate_candidates") or []),
            "suggestions": list(annotated.get("governance_suggestions") or []),
        },
        "knowledge_candidate": build_world_intel_event_knowledge_candidate(annotated),
        "writing_signal": build_world_intel_event_writing_signal(annotated),
        "freshness": build_world_intel_event_freshness(annotated),
        "generated_at": generated_at_text(now),
    }


def _safe_world_intelligence_backlog_health(db_path: str) -> dict[str, Any]:
    if not _world_intelligence_db_exists(db_path):
        return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
    try:
        from services.app.world_intelligence_backlog_health import build_world_intelligence_backlog_health

        return build_world_intelligence_backlog_health(db_path)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {"status": "degraded", "reason": "world_intelligence_schema_not_ready"}


def _world_intelligence_event_decision_card_not_found(event_id: str, *, reason: str, now=None) -> dict[str, Any]:
    return {
        "status": "not_found",
        "contract_name": WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
        "event_id": str(event_id or ""),
        "reason": reason,
        "title": "",
        "summary": "",
        "current_state": {},
        "why_this_matters": {},
        "what_changed": {},
        "trust": {
            "level": "unknown",
            "label": "可信度未知",
            "reason": "事件不存在，无法评估。",
            "badges": [],
            "source_count": 0,
            "authority_count": 0,
            "source_basis": [],
            "risk_flags": ["event_not_found"],
        },
        "timeline_digest": [],
        "source_basis": [],
        "suggested_actions": [],
        "governance_state": {},
        "knowledge_candidate": {"eligible": False, "reason": "事件不存在。", "suggested_lane": "ignore"},
        "writing_signal": {"eligible": False, "angle_hint": "", "freshness": {}, "required_context": []},
        "generated_at": generated_at_text(now),
    }


def _build_event_what_changed(event: dict[str, Any]) -> dict[str, Any]:
    updates = list(event.get("timeline_updates") or event.get("recent_updates") or [])
    latest = dict(updates[0]) if updates else {}
    if latest:
        return {
            "status": "updated",
            "update_id": str(latest.get("update_id") or ""),
            "update_kind": str(latest.get("update_kind") or ""),
            "title": str(latest.get("title_cn") or latest.get("title_original") or ""),
            "summary": str(latest.get("summary_cn") or ""),
            "published_at": str(latest.get("published_at") or ""),
            "material_update_reason": str(latest.get("material_update_reason") or ""),
        }
    return {
        "status": "baseline",
        "material_update_reason": str(event.get("material_update_reason") or ""),
        "last_material_update_at": str(event.get("last_material_update_at") or ""),
    }


def _build_event_timeline_digest(event: dict[str, Any]) -> list[dict[str, Any]]:
    digest: list[dict[str, Any]] = []
    for update in list(event.get("timeline_updates") or event.get("recent_updates") or [])[:5]:
        digest.append(
            {
                "update_id": str(update.get("update_id") or ""),
                "update_kind": str(update.get("update_kind") or ""),
                "title": str(update.get("title_cn") or update.get("title_original") or ""),
                "summary": str(update.get("summary_cn") or ""),
                "published_at": str(update.get("published_at") or ""),
                "source_count": int(update.get("source_count") or 0),
            }
        )
    return digest


def load_world_intelligence_event_detail_from_db(
    db_path: str,
    *,
    event_id: str,
    update_limit: int = 20,
) -> dict[str, Any] | None:
    target_event_id = str(event_id or "")
    if not target_event_id:
        return None
    if not _world_intelligence_db_exists(db_path):
        return None
    try:
        with connect_world_intelligence_db(db_path, read_only=True) as conn:
            row = conn.execute(
            """
            SELECT
                event_id,
                story_key,
                window_start,
                window_end,
                title_cn,
                title_original,
                summary_cn,
                main_category,
                topic_tags_json,
                source_count,
                rough_authority_count,
                importance_judgement,
                continuity_state,
                why_included,
                classification_confidence,
                merge_confidence,
                source_mix_json,
                rank_bucket,
                rank_tuple_json,
                read_state,
                attention_state,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                material_update_reason,
                last_read_at,
                read_version,
                active_in_window,
                window_bucket_day,
                window_bucket_week,
                window_bucket_month,
                COALESCE(primary_geo, '') as primary_geo,
                COALESCE(event_version, 1) as event_version,
                COALESCE(merged_into_event_id, '') as merged_into_event_id,
                COALESCE(governance_state, 'stable') as governance_state
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (target_event_id,),
            ).fetchone()
            if row is None:
                return None
            total_source_count = conn.execute(
                "SELECT count(*) FROM world_intel_event_sources WHERE event_id = ?",
                (target_event_id,),
            ).fetchone()[0]
            all_source_rows = conn.execute(
                """
                SELECT publisher, url
                FROM world_intel_event_sources
                WHERE event_id = ?
                """,
                (target_event_id,),
            ).fetchall()
            sources = _sort_sources_for_display(
                [
                    {
                        "publisher": source[0],
                        "url": source[1],
                        "source_type": source[2],
                        "published_at": source[3],
                        "title_original": source[4],
                    }
                    for source in conn.execute(
                        """
                        SELECT publisher, url, source_type, published_at, title_original
                        FROM world_intel_event_sources
                        WHERE event_id = ?
                        ORDER BY published_at DESC, url ASC
                        LIMIT 15
                        """,
                        (target_event_id,),
                    ).fetchall()
                ]
            )
            governance_job_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
                FROM world_intel_governance_jobs
                WHERE event_id = ?
                """,
                (target_event_id,),
            ).fetchone()
            updates = [
                {
                    "update_id": update[0],
                    "event_id": update[1],
                    "story_key": update[2],
                    "update_kind": update[3],
                    "title_cn": update[4],
                    "title_original": update[5],
                    "summary_cn": update[6],
                    "source_count": int(update[7] or 0),
                    "sources": json.loads(update[8] or "[]"),
                    "published_at": update[9],
                    "continuity_state": update[10],
                    "material_update_reason": update[11],
                    "importance_judgement": update[12],
                    "created_at": update[13],
                }
                for update in conn.execute(
                    """
                    SELECT
                        update_id,
                        event_id,
                        story_key,
                        update_kind,
                        title_cn,
                        title_original,
                        summary_cn,
                        source_count,
                        sources_json,
                        published_at,
                        continuity_state,
                        material_update_reason,
                        importance_judgement,
                        created_at
                    FROM world_intel_event_updates
                    WHERE event_id = ?
                    ORDER BY published_at DESC
                    LIMIT ?
                    """,
                    (target_event_id, max(1, int(update_limit))),
                ).fetchall()
                if _localization_ready(title_cn=str(update[4] or ""), summary_cn=str(update[6] or ""))
            ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None
    pending_governance_count = int((governance_job_row or [0, 0, 0])[0] or 0)
    claimed_governance_count = int((governance_job_row or [0, 0, 0])[1] or 0)
    dead_letter_governance_count = int((governance_job_row or [0, 0, 0])[2] or 0)
    governance_job_summary = {
        "pending_count": pending_governance_count,
        "claimed_count": claimed_governance_count,
        "dead_letter_count": dead_letter_governance_count,
    }
    raw_primary_geo = str(row[31] or "")
    effective_primary_geo = normalize_primary_geo(
        raw_primary_geo,
        event={
            "title_cn": row[4],
            "title_original": row[5],
            "summary_cn": row[6],
            "source_mix": json.loads(row[16] or "[]"),
            "sources": sources,
        },
    )
    stored_governance_state = str(row[34] or "stable")
    geo_mismatch_downgrade = (
        stored_governance_state == "stable"
        and raw_primary_geo.strip().lower() in {"china", "wuxi"}
        and effective_primary_geo != raw_primary_geo.strip().lower()
    )
    try:
        detail_open_duplicate_count = int(
            count_open_duplicate_candidates_by_event(db_path, [target_event_id]).get(
                target_event_id, 0
            )
        )
    except Exception:
        detail_open_duplicate_count = 0
    effective_governance_state = _effective_governance_state(
        stored_governance_state,
        governance_job_summary,
        geo_mismatch_downgrade=geo_mismatch_downgrade,
        open_duplicate_count=detail_open_duplicate_count,
    )
    governance_repair = next(
        iter(
            list_world_intel_dead_letter_candidates(
                db_path,
                event_id=target_event_id,
                limit=1,
            )
        ),
        None,
    )
    full_source_count = _count_independent_sources(
        [{"publisher": source[0], "url": source[1]} for source in all_source_rows]
    )
    event = {
        "event_id": row[0],
        "story_key": row[1],
        "window_start": row[2],
        "window_end": row[3],
        "title_cn": row[4],
        "title_original": row[5],
        "summary_cn": row[6],
        "main_category": normalize_world_intel_main_category(row[7]),
        "topic_tags": json.loads(row[8] or "[]"),
        "stored_source_count": int(row[9] or 0),
        "source_count": full_source_count or int(row[9] or 0),
        "rough_authority_count": row[10],
        "importance_judgement": row[11],
        "continuity_state": row[12],
        "why_included": row[13],
        "classification_confidence": row[14],
        "merge_confidence": row[15],
        "source_mix": json.loads(row[16] or "[]"),
        "rank_bucket": row[17],
        "rank_tuple": json.loads(row[18] or "[]"),
        "read_state": row[19],
        "attention_state": row[20],
        "first_seen_at": row[21],
        "last_seen_at": row[22],
        "last_material_update_at": row[23],
        "material_update_reason": row[24],
        "last_read_at": row[25],
        "read_version": row[26],
        "active_in_window": row[27],
        "window_bucket_day": row[28],
        "window_bucket_week": row[29],
        "window_bucket_month": row[30],
        "primary_geo": effective_primary_geo,
        "event_version": int(row[32] or 1),
        "merged_into_event_id": str(row[33] or ""),
        "stored_governance_state": stored_governance_state,
        "governance_state": effective_governance_state,
        "governance_job_summary": governance_job_summary,
        "governance_repair": dict(governance_repair or {}),
        "frontdoor_state": project_frontdoor_state({"read_state": row[19], "attention_state": row[20]}),
        "sources": sources,
        "total_source_count": total_source_count,
        "recent_updates": updates,
        "related_events": [],
    }
    try:
        trust_snapshot = build_world_intel_event_trust_snapshot(db_path, target_event_id)
    except Exception:
        trust_snapshot = None
    if trust_snapshot:
        event["trust_snapshot"] = trust_snapshot
        event["trust_state"] = trust_snapshot.get("trust_state")
        event["trust_badges"] = list(trust_snapshot.get("badges") or [])
    # 摘要依据来源：第一层级 citation —— 不做句子级映射，仅展示事件级最近最相关来源。
    event["summary_source_basis"] = list(sources)[:8]
    event["summary_source_basis_total"] = int(total_source_count or 0)
    try:
        event["summary_claims"] = build_event_summary_claims(event)
    except Exception:
        event["summary_claims"] = []
    try:
        duplicate_candidates = list_world_intel_duplicate_candidates(
            db_path, status="open", event_id=target_event_id, limit=10
        )
    except Exception:
        duplicate_candidates = []
    event["duplicate_candidates"] = duplicate_candidates
    try:
        from services.app.world_intelligence_governance_suggestions import list_governance_suggestions
        sugg_for_event: list[dict[str, Any]] = []
        for cand in duplicate_candidates:
            cid = str(cand.get("candidate_id") or "")
            if not cid:
                continue
            sugg_for_event.extend(
                list_governance_suggestions(
                    db_path,
                    subject_type="duplicate_candidate",
                    subject_id=cid,
                    status="suggested",
                    limit=5,
                )
            )
        event["governance_suggestions"] = sugg_for_event
    except Exception:
        event["governance_suggestions"] = []
    return _annotate_frontdoor_signal(event)


def _world_intelligence_db_exists(db_path: str) -> bool:
    return bool(str(db_path or "").strip()) and Path(db_path).expanduser().exists()


def _build_unavailable_world_intelligence_bundle(
    *,
    window_start: str,
    window_end: str,
    geo_filter: str,
    category_filter: str,
    status: str,
    reason: str,
) -> dict[str, Any]:
    bundle = build_world_intelligence_bundle(
        events=[],
        window_start=window_start,
        window_end=window_end,
        source_health="unavailable",
        classification_review_queue=[],
        active_unread_count=0,
    )
    bundle["status"] = status
    bundle["reason"] = reason
    bundle["run_id"] = ""
    bundle["geo_filter"] = geo_filter
    bundle["category_filter"] = category_filter
    return bundle


def _effective_governance_state(
    stored_governance_state: str,
    governance_job_summary: dict[str, Any] | None = None,
    *,
    geo_mismatch_downgrade: bool = False,
    open_duplicate_count: int = 0,
) -> str:
    summary = dict(governance_job_summary or {})
    pending_count = int(summary.get("pending_count") or 0)
    claimed_count = int(summary.get("claimed_count") or 0)
    dead_letter_count = int(summary.get("dead_letter_count") or 0)
    normalized_stored_state = str(stored_governance_state or "stable")
    if dead_letter_count > 0:
        return "dead_letter"
    if normalized_stored_state == "stable" and (
        pending_count > 0
        or claimed_count > 0
        or geo_mismatch_downgrade
        or int(open_duplicate_count or 0) > 0
    ):
        return "provisional"
    return normalized_stored_state


def _load_governance_job_summary_by_event(conn, *, event_ids: list[str]) -> dict[str, dict[str, int]]:
    normalized_event_ids = [
        str(event_id or "").strip()
        for event_id in list(event_ids or [])
        if str(event_id or "").strip()
    ]
    if not normalized_event_ids:
        return {}
    placeholders = ",".join("?" for _ in normalized_event_ids)
    rows = conn.execute(
        f"""
        SELECT
            event_id,
            SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
        FROM world_intel_governance_jobs
        WHERE event_id IN ({placeholders})
        GROUP BY event_id
        """,
        tuple(normalized_event_ids),
    ).fetchall()
    return {
        str(row[0] or ""): {
            "pending_count": int(row[1] or 0),
            "claimed_count": int(row[2] or 0),
            "dead_letter_count": int(row[3] or 0),
        }
        for row in rows
        if str(row[0] or "").strip()
    }


def _build_headline(event_count: int, covered_category_count: int) -> str:
    if event_count <= 0:
        return f"{WORLD_INTELLIGENCE_HEADLINE} · 当前窗口未形成正式事件"
    return f"{WORLD_INTELLIGENCE_HEADLINE} · {event_count} 个事件 / {covered_category_count} 个已覆盖栏目"


def _localization_ready(*, title_cn: str, summary_cn: str) -> bool:
    return bool(
        assess_world_intelligence_localization(
            title_cn=title_cn,
            summary_cn=summary_cn,
        ).get("ready")
    )
