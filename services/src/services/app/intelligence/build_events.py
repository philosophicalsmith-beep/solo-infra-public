"""World intelligence event-building helpers grouped by stage."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
import hashlib
import time
from typing import Any

from services.app.world_intelligence_classify import classify_world_intel_event, classify_world_intel_event_rules_only
from services.app.intelligence.config import (
    ATTENTION_STATE_FRESH,
    ATTENTION_STATE_SETTLED,
    ATTENTION_STATE_UPDATED,
    CLASSIFICATION_CONFIDENCE_THRESHOLD,
    CONTINUITY_ORDER,
    IMPORTANCE_ORDER,
    READ_STATE_READ,
    READ_STATE_UNREAD,
    SOURCE_HEALTH_MIN_EXPECTED_ITEMS,
)
from services.app.intelligence.inference import assess_world_intelligence_localization
from services.app.world_intelligence_models import (
    assess_title_signal,
    build_story_key,
    canonical_domain,
    canonical_url,
    day_bucket,
    dumps_json,
    extract_keywords,
    format_dt,
    is_rough_authority_source,
    iso_week_bucket,
    month_bucket,
    normalize_title,
    stable_event_id,
    stable_source_item_id,
)

from services.app.intelligence.build_classification import (
    _build_importance_rule_result,
    _judge_importance,
    _should_promote_low_confidence_rule_event,
)

def _elapsed_ms(started_at: float) -> int:
    return max(0, int((time.perf_counter() - started_at) * 1000))

def derive_story_key(item: dict[str, Any]) -> str:
    return build_story_key(
        title=str(item.get("title_original") or ""),
        url=str(item.get("url") or ""),
        published_at=str(item.get("published_at") or ""),
        publisher=str(item.get("publisher") or ""),
        raw_payload=dict(item.get("raw_payload") or {}),
    )

def build_candidate_items(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for item in list(raw_items or []):
        candidate = dict(item)
        candidate["normalized_title"] = normalize_title(item.get("title_original"))
        candidate["normalized_url"] = canonical_url(item.get("url"))
        candidate["story_key"] = derive_story_key(item)
        candidates.append(candidate)
    return candidates

def merge_candidate_items(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in list(candidates or []):
        grouped.setdefault(str(item.get("story_key") or "unknown"), []).append(item)
    merged: list[dict[str, Any]] = []
    for story_key, items in grouped.items():
        sorted_items = sorted(
            items,
            key=lambda item: (
                str(item.get("published_at") or ""),
                str(item.get("publisher") or ""),
            ),
            reverse=True,
        )
        split_groups = _split_same_source_roundup_items(sorted_items)
        split_count = len(split_groups)
        for split_items in split_groups:
            effective_story_key = story_key
            merge_strategy = "story_key_exact"
            if split_count > 1:
                effective_story_key = _refine_story_key_for_title_split(story_key, split_items)
                merge_strategy = "story_key_title_split"
            merged.append(_build_merged_candidate_group(effective_story_key, split_items, merge_strategy=merge_strategy))
    return merged

def _build_merged_candidate_group(story_key: str, sorted_items: list[dict[str, Any]], *, merge_strategy: str) -> dict[str, Any]:
        unique_sources: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        source_mix: set[str] = set()
        for item in sorted_items:
            normalized_url = str(item.get("normalized_url") or canonical_url(item.get("url")))
            if normalized_url in seen_urls:
                continue
            seen_urls.add(normalized_url)
            source_mix.add(str(item.get("source_type") or "unknown"))
            unique_sources.append(
                {
                    "publisher": str(item.get("publisher") or ""),
                    "url": str(item.get("url") or ""),
                    "source_type": str(item.get("source_type") or ""),
                    "published_at": str(item.get("published_at") or ""),
                    "title_original": str(item.get("title_original") or ""),
                }
            )
        unique_sources = _sort_sources_by_priority(unique_sources)
        anchor = _select_story_anchor(sorted_items)
        independent_source_count = _count_independent_sources(unique_sources)
        return {
            "story_key": story_key,
            "normalized_title": str(anchor.get("normalized_title") or ""),
            "title_original": str(anchor.get("title_original") or ""),
            "snippet_original": str(anchor.get("snippet_original") or ""),
            "source_count": independent_source_count,
            "sources": unique_sources,
            "merge_strategy": merge_strategy,
            "merge_confidence": 0.85 if independent_source_count > 1 else 0.72,
            "source_mix": sorted(source_mix),
            "published_at": str(anchor.get("published_at") or ""),
        }

def _source_identity(*, publisher: str | None = None, url: str | None = None) -> str:
    publisher_identity = normalize_title(publisher)
    if publisher_identity:
        return publisher_identity
    return canonical_domain(url, publisher=publisher)

def _count_independent_sources(sources: list[dict[str, Any]]) -> int:
    identities = {
        _source_identity(publisher=str(source.get("publisher") or ""), url=str(source.get("url") or ""))
        for source in list(sources or [])
    }
    return len({identity for identity in identities if identity})

def _strip_generic_roundup_prefix(title: str) -> str:
    normalized = str(title or "").strip()
    if normalized.startswith("【") and "】" in normalized:
        prefix, rest = normalized.split("】", 1)
        if any(marker in prefix for marker in ("周刊", "早报", "晚报", "提前读", "快讯")):
            return rest.strip()
    return normalized

def _title_coherence_keywords(title: str) -> set[str]:
    stripped = _strip_generic_roundup_prefix(title)
    return {
        keyword
        for keyword in extract_keywords(stripped, limit=8)
        if keyword not in {"misc", "周刊", "刊提", "提前", "前读"}
    }

def _split_same_source_roundup_items(sorted_items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    items = [dict(item) for item in list(sorted_items or [])]
    if len(items) <= 1:
        return [items] if items else []
    source_identities = {
        _source_identity(publisher=str(item.get("publisher") or ""), url=str(item.get("url") or ""))
        for item in items
    }
    if len({identity for identity in source_identities if identity}) > 1:
        return [items]

    clusters: list[dict[str, Any]] = []
    for item in items:
        title = str(item.get("title_original") or "")
        normalized_title = normalize_title(_strip_generic_roundup_prefix(title))
        keywords = _title_coherence_keywords(title)
        matched_cluster: dict[str, Any] | None = None
        for cluster in clusters:
            cluster_keywords = set(cluster["keywords"])
            if normalized_title and normalized_title in set(cluster["titles"]):
                matched_cluster = cluster
                break
            if keywords and len(keywords & cluster_keywords) >= 2:
                matched_cluster = cluster
                break
        if matched_cluster is None:
            clusters.append({"items": [item], "keywords": set(keywords), "titles": {normalized_title}})
        else:
            matched_cluster["items"].append(item)
            matched_cluster["keywords"].update(keywords)
            matched_cluster["titles"].add(normalized_title)
    return [list(cluster["items"]) for cluster in clusters]

def _refine_story_key_for_title_split(story_key: str, items: list[dict[str, Any]]) -> str:
    anchor = _select_story_anchor(items)
    seed = normalize_title(_strip_generic_roundup_prefix(str(anchor.get("title_original") or ""))) or str(anchor.get("url") or "")
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    return f"{story_key}|title:{digest}"

def _select_story_anchor(items: list[dict[str, Any]]) -> dict[str, Any]:
    def _anchor_key(item: dict[str, Any]) -> tuple[int, int, int, str]:
        title_signal = assess_title_signal(str(item.get("title_original") or ""))
        level = str(title_signal.get("level") or "")
        title_score = 2 if level == "strong" else 1 if level == "weak" else 0
        authority_score = 1 if is_rough_authority_source(
            publisher=str(item.get("publisher") or ""),
            url=str(item.get("url") or ""),
        ) else 0
        snippet_score = 1 if _is_human_summary_text(str(item.get("snippet_original") or "")) else 0
        return (
            authority_score,
            title_score,
            snippet_score,
            str(item.get("published_at") or ""),
        )

    ordered = sorted(list(items or []), key=_anchor_key, reverse=True)
    return dict(ordered[0]) if ordered else {}

def _is_human_summary_text(value: str) -> bool:
    summary = normalize_title(value)
    if not summary:
        return False
    return not any(marker in summary for marker in ("actor1=", "actor2=", "event_code=", "location=", "tone=", "source="))

def detect_continuity_state(*, current_event: dict[str, Any], previous_events: list[dict[str, Any]]) -> dict[str, Any]:
    story_key = str(current_event.get("story_key") or "")
    if not story_key:
        return {"continuity_state": "new", "reason": "story_key_missing"}
    previous = next((item for item in list(previous_events or []) if str(item.get("story_key") or "") == story_key), None)
    if previous is None:
        return {"continuity_state": "new", "reason": "not_seen_in_previous_window"}
    previous_importance = str(previous.get("importance_judgement") or "")
    current_importance = str(current_event.get("importance_judgement") or "")
    title_changed = _keyword_delta(
        str(previous.get("title_original") or ""),
        str(current_event.get("title_original") or ""),
    )
    tags_changed = set(previous.get("topic_tags") or []) != set(current_event.get("topic_tags") or [])
    if previous_importance != current_importance or title_changed or tags_changed:
        return {"continuity_state": "turning", "reason": "headline_or_importance_shift"}
    return {"continuity_state": "continuing", "reason": "same_story_key_stable"}

def rank_world_intel_event(event: dict[str, Any]) -> dict[str, Any]:
    sources = list(event.get("sources") or [])
    authority_source_identities = {
        _source_identity(publisher=str(source.get("publisher") or ""), url=str(source.get("url") or ""))
        for source in sources
        if is_rough_authority_source(publisher=str(source.get("publisher") or ""), url=str(source.get("url") or ""))
    }
    rough_authority_count = len({identity for identity in authority_source_identities if identity})
    importance = str(event.get("importance_judgement") or "low")
    # HC: 权威来源 importance 保底——规则在代码而非 LLM prompt
    if importance == "low" and rough_authority_count >= 1:
        importance = "medium"
    guardrail_reason = ""
    source_count = int(event.get("source_count") or _count_independent_sources(sources) or 0)
    if source_count <= 1 and importance == "critical":
        importance = "high" if rough_authority_count >= 1 else "medium"
        guardrail_reason = "单来源事件不直接进入 critical，先降权等待更多独立信源确认"
    continuity_state = str(event.get("continuity_state") or "new")
    rank_tuple = [
        IMPORTANCE_ORDER.get(importance, 0),
        source_count,
        rough_authority_count,
        CONTINUITY_ORDER.get(continuity_state, 0),
    ]
    rank_bucket = "low"
    if importance in {"critical", "high"}:
        rank_bucket = "high"
    elif importance == "medium":
        rank_bucket = "medium"
    return {
        "rough_authority_count": rough_authority_count,
        "importance_judgement": importance,
        "importance_guardrail_reason": guardrail_reason,
        "rank_tuple": rank_tuple,
        "rank_bucket": rank_bucket,
    }

def build_world_intel_events(
    merged_groups: list[dict[str, Any]],
    *,
    classify_fn=None,
    importance_fn=None,
    previous_events: list[dict[str, Any]] | None = None,
    window_start: str = "",
    window_end: str = "",
    inference_event_budget: int | None = None,
    diagnostics: dict[str, Any] | None = None,
    deadline_guard_factory=None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    review_queue: list[dict[str, Any]] = []
    localization_queue: list[dict[str, Any]] = []
    stage_timings_ms: dict[str, int] = {}
    last_stage = "startup"

    @contextmanager
    def _stage_scope(stage_name: str):
        nonlocal last_stage
        last_stage = str(stage_name or "unknown")
        if diagnostics is not None:
            diagnostics["last_stage"] = last_stage
        deadline_guard = deadline_guard_factory(stage_name) if deadline_guard_factory is not None else nullcontext()
        started_at = time.perf_counter()
        with deadline_guard:
            yield
        stage_timings_ms[last_stage] = stage_timings_ms.get(last_stage, 0) + _elapsed_ms(started_at)

    previous_by_story: dict[str, dict[str, Any]] = {
        str(item.get("story_key") or ""): dict(item)
        for item in list(previous_events or [])
        if str(item.get("story_key") or "")
    }
    ordered_groups = sorted(
        list(merged_groups or []),
        key=lambda item: (
            int(item.get("source_count") or 0),
            str(item.get("published_at") or ""),
        ),
        reverse=True,
    )
    try:
        for index, group in enumerate(ordered_groups):
            allow_model_inference = inference_event_budget is None or index < max(0, int(inference_event_budget))
            with _stage_scope("classification"):
                if classify_fn is not None:
                    classification = classify_world_intel_event(group, classify_fn=classify_fn)
                elif allow_model_inference:
                    classification = classify_world_intel_event(group)
                else:
                    classification = classify_world_intel_event_rules_only(group)
                confidence = float(classification.get("classification_confidence") or 0)
                provisional_importance: dict[str, Any] | None = None
                if confidence < CLASSIFICATION_CONFIDENCE_THRESHOLD:
                    provisional_importance = _build_importance_rule_result(group)
                    promoted_low_confidence = _should_promote_low_confidence_rule_event(
                        group=group,
                        classification=classification,
                        importance=provisional_importance,
                    )
                    review_reason = (
                        "classification_confidence_low_promoted"
                        if promoted_low_confidence
                        else "classification_confidence_low"
                    )
                else:
                    promoted_low_confidence = False
                    review_reason = ""
            with _stage_scope("importance"):
                importance = provisional_importance or _judge_importance(
                    group,
                    importance_fn=importance_fn,
                    allow_model_inference=allow_model_inference,
                )
                selected_summary_cn = _select_event_summary_cn(
                    group=group,
                    classification=classification,
                    importance=importance,
                )
                raw_title_cn = str(classification.get("title_cn") or group.get("title_original") or "")
                review_item = _build_review_queue_item(
                    group=group,
                    classification=classification,
                    summary_cn=selected_summary_cn,
                    confidence=confidence,
                    reason=review_reason or "classification_confidence_low",
                )
            with _stage_scope("review_localization"):
                review_localization = assess_world_intelligence_localization(
                    title_cn=str(review_item.get("title_cn") or ""),
                    summary_cn=str(review_item.get("summary_cn") or ""),
                )
                if confidence < CLASSIFICATION_CONFIDENCE_THRESHOLD and not promoted_low_confidence:
                    if review_localization["ready"]:
                        review_queue.append(review_item)
                    else:
                        localization_queue.append(
                            _build_localization_task(
                                group=group,
                                title_cn=raw_title_cn,
                                summary_cn=selected_summary_cn,
                                target_kind="review_only",
                                reason=str(review_localization["reason"] or ""),
                                review_payload=review_item,
                            )
                        )
                    continue
            with _stage_scope("continuity_rank"):
                base_event = {
                    "story_key": str(group.get("story_key") or ""),
                    "title_original": str(group.get("title_original") or ""),
                    "title_cn": raw_title_cn,
                    "summary_cn": selected_summary_cn,
                    "main_category": str(classification.get("main_category") or ""),
                    "topic_tags": list(classification.get("topic_tags") or []),
                    "source_count": int(group.get("source_count") or 0),
                    "sources": list(group.get("sources") or []),
                    "importance_judgement": str(importance.get("importance_judgement") or "medium"),
                    "why_included": str(importance.get("why_included") or ""),
                    "classification_confidence": confidence,
                    "merge_confidence": float(group.get("merge_confidence") or 0),
                    "source_mix": list(group.get("source_mix") or []),
                    "window_start": window_start,
                    "window_end": window_end,
                }
                existing_event = previous_by_story.get(base_event["story_key"])
                continuity = detect_continuity_state(current_event=base_event, previous_events=list(previous_events or []))
                base_event.update(continuity)
                base_event.update(rank_world_intel_event(base_event))
                base_event["event_id"] = stable_event_id(base_event["story_key"], bucket_hint=base_event["window_end"])
                update_reason = ""
                material_update = False
                if existing_event is None:
                    base_event["read_state"] = READ_STATE_UNREAD
                    base_event["attention_state"] = ATTENTION_STATE_FRESH
                    base_event["first_seen_at"] = window_end
                    base_event["last_material_update_at"] = window_end
                    base_event["material_update_reason"] = "new_event"
                    base_event["last_read_at"] = ""
                    base_event["read_version"] = 0
                else:
                    material_update, update_reason = _detect_material_update(existing_event, base_event)
                    existing_read_state = str(existing_event.get("read_state") or READ_STATE_UNREAD)
                    base_event["read_state"] = existing_read_state
                    base_event["last_read_at"] = str(existing_event.get("last_read_at") or "")
                    base_event["read_version"] = int(existing_event.get("read_version") or 0)
                    base_event["first_seen_at"] = str(existing_event.get("first_seen_at") or window_end)
                    base_event["last_material_update_at"] = (
                        window_end if material_update else str(existing_event.get("last_material_update_at") or window_end)
                    )
                    base_event["material_update_reason"] = update_reason if material_update else str(
                        existing_event.get("material_update_reason") or "stable_refresh"
                    )
                    if existing_read_state == READ_STATE_READ:
                        base_event["attention_state"] = ATTENTION_STATE_UPDATED if material_update else ATTENTION_STATE_SETTLED
                    else:
                        base_event["attention_state"] = ATTENTION_STATE_FRESH
                base_event["last_seen_at"] = window_end
                base_event["active_in_window"] = 1
                base_event["window_bucket_day"] = day_bucket(window_end)
                base_event["window_bucket_week"] = iso_week_bucket(window_end)
                base_event["window_bucket_month"] = month_bucket(window_end)
                base_event["frontdoor_state"] = _project_frontdoor_state(
                    read_state=str(base_event.get("read_state") or READ_STATE_UNREAD),
                    attention_state=str(base_event.get("attention_state") or ATTENTION_STATE_FRESH),
                )
            with _stage_scope("event_localization"):
                event_localization = assess_world_intelligence_localization(
                    title_cn=str(base_event.get("title_cn") or ""),
                    summary_cn=str(base_event.get("summary_cn") or ""),
                )
                if not event_localization["ready"]:
                    localization_queue.append(
                        _build_localization_task(
                            group=group,
                            title_cn=str(base_event.get("title_cn") or ""),
                            summary_cn=str(base_event.get("summary_cn") or ""),
                            target_kind="event_and_review" if promoted_low_confidence else "event_only",
                            reason=str(event_localization["reason"] or ""),
                            event_payload=base_event,
                            review_payload=review_item if promoted_low_confidence else None,
                        )
                    )
                    continue
            events.append(base_event)
            if confidence < CLASSIFICATION_CONFIDENCE_THRESHOLD and promoted_low_confidence:
                review_queue.append(
                    {
                        **review_item,
                        "title_cn": str(base_event.get("title_cn") or ""),
                        "summary_cn": str(base_event.get("summary_cn") or ""),
                    }
                )
    finally:
        if diagnostics is not None:
            diagnostics["timings_ms"] = dict(stage_timings_ms)
            diagnostics["last_stage"] = str(last_stage or "complete")
    if diagnostics is not None:
        diagnostics["last_stage"] = "complete"
    events.sort(
        key=lambda item: tuple(int(part) for part in list(item.get("rank_tuple") or [0, 0, 0, 0])),
        reverse=True,
    )
    return events, review_queue, localization_queue

def _build_review_queue_item(
    *,
    group: dict[str, Any],
    classification: dict[str, Any],
    summary_cn: str,
    confidence: float,
    reason: str,
) -> dict[str, Any]:
    return {
        "story_key": str(group.get("story_key") or ""),
        "title_original": str(group.get("title_original") or ""),
        "title_cn": str(classification.get("title_cn") or group.get("title_original") or ""),
        "summary_cn": str(summary_cn or classification.get("summary_cn") or ""),
        "proposed_main_category": str(classification.get("main_category") or ""),
        "proposed_topic_tags": list(classification.get("topic_tags") or []),
        "classification_confidence": confidence,
        "reason": str(reason or "classification_confidence_low"),
    }

def _build_localization_task(
    *,
    group: dict[str, Any],
    title_cn: str,
    summary_cn: str,
    target_kind: str,
    reason: str,
    event_payload: dict[str, Any] | None = None,
    review_payload: dict[str, Any] | None = None,
    update_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    task_id = stable_source_item_id(
        f"world-intel-localization:{target_kind}",
        str(group.get("story_key") or ""),
        str(group.get("title_original") or title_cn or ""),
        str((event_payload or {}).get("window_end") or group.get("window_end") or format_dt()),
    )
    return {
        "task_id": task_id,
        "story_key": str(group.get("story_key") or ""),
        "title_original": str(group.get("title_original") or ""),
        "title_cn": str(title_cn or ""),
        "summary_cn": str(summary_cn or ""),
        "target_kind": str(target_kind or "event_only"),
        "reason": str(reason or ""),
        "event_payload": dict(event_payload or {}),
        "review_payload": dict(review_payload or {}),
        "update_payload": dict(update_payload or {}),
    }

def _sort_sources_by_priority(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        list(sources or []),
        key=lambda item: (
            is_rough_authority_source(
                publisher=str(item.get("publisher") or ""),
                url=str(item.get("url") or ""),
            ),
            str(item.get("published_at") or ""),
            assess_title_signal(str(item.get("title_original") or "")).get("level") == "strong",
            str(item.get("url") or ""),
        ),
        reverse=True,
    )

def _select_event_summary_cn(
    *,
    group: dict[str, Any],
    classification: dict[str, Any],
    importance: dict[str, Any],
) -> str:
    importance_summary = str(importance.get("summary_cn") or "")
    classification_summary = str(classification.get("summary_cn") or "")
    if not classification_summary:
        return importance_summary
    raw_fallbacks = {
        normalize_title(str(group.get("snippet_original") or "")),
        normalize_title(str(group.get("title_original") or "")),
    }
    normalized_importance = normalize_title(importance_summary)
    normalized_classification = normalize_title(classification_summary)
    if normalized_importance in raw_fallbacks and normalized_classification not in raw_fallbacks:
        return classification_summary
    return importance_summary or classification_summary

def _keyword_delta(previous_title: str, current_title: str) -> bool:
    previous_keywords = set(extract_keywords(previous_title, limit=5))
    current_keywords = set(extract_keywords(current_title, limit=5))
    return previous_keywords != current_keywords

def _detect_source_health(raw_items: list[dict[str, Any]]) -> str:
    count = len(list(raw_items or []))
    healthy_threshold = max(1, int(SOURCE_HEALTH_MIN_EXPECTED_ITEMS))
    partial_threshold = max(1, healthy_threshold // 4)
    if count >= healthy_threshold:
        return "healthy"
    if count >= partial_threshold:
        return "partial_source"
    return "degraded_source"

def _world_intel_event_params(
    *,
    event: dict[str, Any],
    run_id: str,
    window_start: str,
    window_end: str,
    created_at: str,
) -> tuple[Any, ...]:
    return (
        event["event_id"],
        run_id,
        event["story_key"],
        window_start,
        window_end,
        event["title_cn"],
        event["title_original"],
        event["summary_cn"],
        event["main_category"],
        dumps_json(event.get("topic_tags") or []),
        int(event.get("source_count") or 0),
        int(event.get("rough_authority_count") or 0),
        event["importance_judgement"],
        event["continuity_state"],
        event["why_included"],
        float(event.get("classification_confidence") or 0),
        float(event.get("merge_confidence") or 0),
        dumps_json(event.get("source_mix") or []),
        event["rank_bucket"],
        dumps_json(event.get("rank_tuple") or []),
        str(event.get("read_state") or READ_STATE_UNREAD),
        str(event.get("attention_state") or ATTENTION_STATE_FRESH),
        str(event.get("first_seen_at") or ""),
        str(event.get("last_seen_at") or ""),
        str(event.get("last_material_update_at") or ""),
        str(event.get("material_update_reason") or ""),
        str(event.get("last_read_at") or ""),
        int(event.get("read_version") or 0),
        int(event.get("active_in_window") or 1),
        str(event.get("window_bucket_day") or ""),
        str(event.get("window_bucket_week") or ""),
        str(event.get("window_bucket_month") or ""),
        str(event.get("primary_geo") or ""),
        int(event.get("event_version") or 1),
        str(event.get("merged_into_event_id") or ""),
        str(event.get("governance_state") or "stable"),
        created_at,
    )

def _write_world_intel_event(
    conn,
    *,
    event: dict[str, Any],
    run_id: str,
    window_start: str,
    window_end: str,
    created_at: str,
) -> None:
    conn.execute("DELETE FROM world_intel_event_sources WHERE event_id = ?", (event["event_id"],))
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
            summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
            importance_judgement, continuity_state, why_included, classification_confidence,
            merge_confidence, source_mix_json, rank_bucket, rank_tuple_json,
            read_state, attention_state, first_seen_at, last_seen_at, last_material_update_at,
            material_update_reason, last_read_at, read_version, active_in_window,
            window_bucket_day, window_bucket_week, window_bucket_month, primary_geo,
            event_version, merged_into_event_id, governance_state, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id) DO UPDATE SET
            run_id = excluded.run_id,
            story_key = excluded.story_key,
            window_start = excluded.window_start,
            window_end = excluded.window_end,
            title_cn = excluded.title_cn,
            title_original = excluded.title_original,
            summary_cn = excluded.summary_cn,
            main_category = excluded.main_category,
            topic_tags_json = excluded.topic_tags_json,
            source_count = excluded.source_count,
            rough_authority_count = excluded.rough_authority_count,
            importance_judgement = excluded.importance_judgement,
            continuity_state = excluded.continuity_state,
            why_included = excluded.why_included,
            classification_confidence = excluded.classification_confidence,
            merge_confidence = excluded.merge_confidence,
            source_mix_json = excluded.source_mix_json,
            rank_bucket = excluded.rank_bucket,
            rank_tuple_json = excluded.rank_tuple_json,
            read_state = excluded.read_state,
            attention_state = excluded.attention_state,
            first_seen_at = excluded.first_seen_at,
            last_seen_at = excluded.last_seen_at,
            last_material_update_at = excluded.last_material_update_at,
            material_update_reason = excluded.material_update_reason,
            last_read_at = excluded.last_read_at,
            read_version = excluded.read_version,
            active_in_window = excluded.active_in_window,
            window_bucket_day = excluded.window_bucket_day,
            window_bucket_week = excluded.window_bucket_week,
            window_bucket_month = excluded.window_bucket_month,
            primary_geo = excluded.primary_geo,
            event_version = COALESCE(world_intel_events.event_version, 1) + 1,
            merged_into_event_id = excluded.merged_into_event_id,
            governance_state = excluded.governance_state,
            created_at = excluded.created_at
        """,
        _world_intel_event_params(
            event=event,
            run_id=run_id,
            window_start=window_start,
            window_end=window_end,
            created_at=created_at,
        ),
    )
    for source in list(event.get("sources") or []):
        conn.execute(
            """
            INSERT OR REPLACE INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event["event_id"],
                str(source.get("publisher") or ""),
                str(source.get("url") or ""),
                str(source.get("source_type") or ""),
                str(source.get("published_at") or ""),
                str(source.get("title_original") or ""),
            ),
        )
    # Phase 3: Geo tagging (HC-1)
    from services.app.world_intelligence_geo import (
        infer_geo_tags,
        persist_event_geo,
        select_primary_geo,
    )
    geo_tags = infer_geo_tags(event)
    primary_geo = select_primary_geo(geo_tags, event=event)
    persist_event_geo(conn, event["event_id"], geo_tags, primary_geo)

def _detect_material_update(existing_event: dict[str, Any], current_event: dict[str, Any]) -> tuple[bool, str]:
    reasons: list[str] = []
    if int(current_event.get("source_count") or 0) > int(existing_event.get("source_count") or 0):
        reasons.append("source_count_increase")
    if int(current_event.get("rough_authority_count") or 0) > int(existing_event.get("rough_authority_count") or 0):
        reasons.append("authority_source_added")
    if CONTINUITY_ORDER.get(str(current_event.get("continuity_state") or ""), 0) > CONTINUITY_ORDER.get(
        str(existing_event.get("continuity_state") or ""),
        0,
    ):
        reasons.append("continuity_shift")
    if IMPORTANCE_ORDER.get(str(current_event.get("importance_judgement") or ""), 0) > IMPORTANCE_ORDER.get(
        str(existing_event.get("importance_judgement") or ""),
        0,
    ):
        reasons.append("importance_increase")
    if _keyword_delta(str(existing_event.get("title_original") or ""), str(current_event.get("title_original") or "")):
        reasons.append("headline_refocus")
    changed = bool(reasons)
    return changed, ",".join(reasons) if changed else "stable_refresh"

def _project_frontdoor_state(*, read_state: str, attention_state: str) -> str:
    if read_state != READ_STATE_READ:
        return "未读"
    if attention_state == ATTENTION_STATE_UPDATED:
        return "增量"
    return "已读"
