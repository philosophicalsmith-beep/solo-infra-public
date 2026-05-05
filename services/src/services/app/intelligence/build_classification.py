"""World intelligence classification and importance helpers grouped by stage."""

from __future__ import annotations

import os
from typing import Any

from services.app.intelligence.config import CLASSIFICATION_CONFIDENCE_THRESHOLD
from services.app.intelligence.inference import (
    batch_world_intelligence_classification,
    batch_world_intelligence_importance,
    default_world_intelligence_importance,
)
from services.app.world_intelligence_classify import classify_world_intel_event_rules_only
from services.app.world_intelligence_models import (
    assess_title_signal,
    is_rough_authority_source,
    normalize_importance_label,
)

def _build_llm_health_summary(
    *,
    classification_stats: dict[str, int],
    importance_stats: dict[str, int],
) -> dict[str, Any]:
    classification_attempted = int(classification_stats.get("attempted_count", 0) or 0)
    classification_succeeded = int(classification_stats.get("succeeded_count", 0) or 0)
    classification_failed = int(classification_stats.get("failed_count", 0) or 0)
    importance_attempted = int(importance_stats.get("attempted_count", 0) or 0)
    importance_succeeded = int(importance_stats.get("succeeded_count", 0) or 0)
    importance_failed = int(importance_stats.get("failed_count", 0) or 0)

    attempted_total = classification_attempted + importance_attempted
    succeeded_total = classification_succeeded + importance_succeeded
    warnings: list[str] = []

    if classification_failed > 0:
        warnings.append(
            "classification_llm_failed_all"
            if classification_succeeded == 0 and classification_attempted > 0
            else "classification_llm_partial_failures"
        )
    if importance_failed > 0:
        warnings.append(
            "importance_llm_failed_all"
            if importance_succeeded == 0 and importance_attempted > 0
            else "importance_llm_partial_failures"
        )

    if attempted_total == 0:
        llm_health_state = "idle"
    elif succeeded_total == 0:
        llm_health_state = "blocked"
    elif not warnings:
        llm_health_state = "healthy"
    else:
        llm_health_state = "degraded"

    return {
        "llm_health_state": llm_health_state,
        "warnings": warnings,
    }

def _classification_ready_for_frontdoor(result: dict[str, Any]) -> bool:
    source = str(result.get("classification_source") or "").strip()
    return bool(result) and source not in {"", "rules"}

def _find_rescue_precomputed_classification(story_context: dict[str, Any]) -> dict[str, Any] | None:
    """从 story_context 的 raw_items 里查找 rescue 预计算分类结果。

    若 raw_items 中任一 item 的 raw_payload["_rescue"]["precomputed_classification"]
    通过了 _classification_ready_for_frontdoor，则返回该结果；否则返回 None。
    用于避免 rescue 成功后主链再次用 45s timeout 重新分类导致二次 dead letter。
    """
    for item in list(story_context.get("raw_items") or []):
        raw_payload = dict(item.get("raw_payload") or {})
        rescue = dict(raw_payload.get("_rescue") or {})
        precomputed = dict(rescue.get("precomputed_classification") or {})
        if precomputed and _classification_ready_for_frontdoor(precomputed):
            return precomputed
    return None

def _should_promote_low_confidence_rule_event(
    *,
    group: dict[str, Any],
    classification: dict[str, Any],
    importance: dict[str, Any],
) -> bool:
    if str(classification.get("classification_source") or "") != "rules":
        return False
    if str(importance.get("importance_judgement") or "low") == "low":
        return False
    if int(group.get("source_count") or 0) >= 2:
        return True
    if any(
        is_rough_authority_source(
            publisher=str(source.get("publisher") or ""),
            url=str(source.get("url") or ""),
        )
        for source in list(group.get("source_mix") or [])
        if isinstance(source, dict)
    ):
        return True
    title_signal = assess_title_signal(
        str(group.get("title_original") or classification.get("title_cn") or ""),
    )
    return str(title_signal.get("level") or "") == "strong"

def _prepare_default_classification_map(
    *,
    story_contexts: list[dict[str, Any]],
    classification_story_budget: int | None,
    governance_memory: list[dict[str, Any]] | None = None,
    batch_classification_fn=batch_world_intelligence_classification,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    prepared: dict[str, dict[str, Any]] = {}
    batch_items: list[dict[str, Any]] = []
    for index, story_context in enumerate(list(story_contexts or [])):
        story_key = str(story_context.get("story_key") or "")
        group = dict(story_context.get("group") or {})
        rule_result = classify_world_intel_event_rules_only(group)
        # 优先使用 rescue 预计算分类结果（跳过 LLM，避免重复触发 45s timeout）
        precomputed = _find_rescue_precomputed_classification(story_context)
        if precomputed:
            prepared[story_key] = precomputed
            continue
        allow_model_inference = classification_story_budget is None or index < max(0, int(classification_story_budget))
        if not allow_model_inference:
            prepared[story_key] = rule_result
            continue
        batch_items.append(
            {
                "item_id": _build_story_inference_item_id(story_key=story_key, index=index),
                "story_key": story_key,
                "event": group,
                "rule_result": rule_result,
            }
        )
    successful_item_ids: set[str] = set()
    inference_config: dict[str, Any] | None = None
    if governance_memory:
        inference_config = {"governance_memory": governance_memory}
    if batch_items:
        batch_results = batch_classification_fn(items=batch_items, config=inference_config)
        for batch_item, result in zip(batch_items, batch_results, strict=False):
            prepared[str(batch_item.get("story_key") or "")] = dict(result)
            if str(result.get("classification_source") or "rules") != "rules":
                successful_item_ids.add(str(batch_item.get("item_id") or ""))
    attempted_count = len(batch_items)
    succeeded_count = len(successful_item_ids)
    stats = {
        "attempted_count": attempted_count,
        "succeeded_count": succeeded_count,
        "failed_count": max(0, attempted_count - succeeded_count),
    }
    return prepared, stats

def _prepare_default_importance_map(
    *,
    story_contexts: list[dict[str, Any]],
    classifications_by_story: dict[str, dict[str, Any]],
    importance_story_budget: int | None,
    batch_importance_fn=batch_world_intelligence_importance,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    prepared: dict[str, dict[str, Any]] = {}
    batch_items: list[dict[str, Any]] = []
    for index, story_context in enumerate(list(story_contexts or [])):
        story_key = str(story_context.get("story_key") or "")
        group = dict(story_context.get("group") or {})
        rule_result = _build_importance_rule_result(group)
        allow_model_inference = importance_story_budget is None or index < max(0, int(importance_story_budget))
        classification = dict(classifications_by_story.get(story_key) or {})
        if (
            (not allow_model_inference)
            or float(classification.get("classification_confidence") or 0) < CLASSIFICATION_CONFIDENCE_THRESHOLD
            or not _should_attempt_cloud_importance(group=group, rule_result=rule_result)
        ):
            prepared[story_key] = rule_result
            continue
        batch_items.append(
            {
                "item_id": _build_story_inference_item_id(story_key=story_key, index=index),
                "story_key": story_key,
                "group": group,
                "rule_result": rule_result,
            }
        )
    successful_item_ids: set[str] = set()
    if batch_items:
        batch_results = batch_importance_fn(items=batch_items)
        for batch_item, result in zip(batch_items, batch_results, strict=False):
            prepared[str(batch_item.get("story_key") or "")] = dict(result)
            if str(result.get("importance_source") or "rules") != "rules":
                successful_item_ids.add(str(batch_item.get("item_id") or ""))
    attempted_count = len(batch_items)
    succeeded_count = len(successful_item_ids)
    stats = {
        "attempted_count": attempted_count,
        "succeeded_count": succeeded_count,
        "failed_count": max(0, attempted_count - succeeded_count),
    }
    return prepared, stats

def _build_story_inference_item_id(*, story_key: str, index: int) -> str:
    normalized_story_key = str(story_key or "").strip() or "story"
    return f"{normalized_story_key}#{int(index)}"

def _should_attempt_cloud_importance(*, group: dict[str, Any], rule_result: dict[str, Any]) -> bool:
    source_count = int(group.get("source_count") or 0)
    if source_count >= _resolve_importance_cloud_min_sources():
        return True
    # Authority source events deserve importance evaluation even with single source
    has_authority = any(
        is_rough_authority_source(
            publisher=str(source.get("publisher") or ""),
            url=str(source.get("url") or ""),
        )
        for source in list(group.get("sources") or [])
    )
    if has_authority:
        return True
    if str(rule_result.get("importance_judgement") or "low") == "low":
        return False
    title_signal = assess_title_signal(str(group.get("title_original") or group.get("title_cn") or ""))
    if str(title_signal.get("level") or "") != "strong":
        return False
    return False

def _resolve_importance_cloud_min_sources() -> int:
    try:
        return max(1, int(os.environ.get("WORLD_INTEL_IMPORTANCE_CLOUD_MIN_SOURCES", "2") or 2))
    except ValueError:
        return 2

def _judge_importance(group: dict[str, Any], *, importance_fn=None, allow_model_inference: bool = True) -> dict[str, Any]:
    if importance_fn is not None:
        payload = dict(importance_fn(group))
        return {
            "importance_judgement": normalize_importance_label(payload.get("importance_judgement") or "medium"),
            "why_included": str(payload.get("why_included") or ""),
            "summary_cn": str(payload.get("summary_cn") or group.get("snippet_original") or group.get("title_original") or ""),
        }
    rule_result = _build_importance_rule_result(group)
    if not allow_model_inference:
        return rule_result
    inferred = default_world_intelligence_importance(
        group=group,
        rule_result=rule_result,
    )
    return {
        "importance_judgement": normalize_importance_label(inferred.get("importance_judgement") or rule_result["importance_judgement"]),
        "why_included": str(inferred.get("why_included") or rule_result["why_included"]),
        "summary_cn": str(inferred.get("summary_cn") or rule_result["summary_cn"]),
    }

def _build_importance_rule_result(group: dict[str, Any]) -> dict[str, Any]:
    source_count = int(group.get("source_count") or 0)
    authority_hits = sum(
        1
        for source in list(group.get("sources") or [])
        if is_rough_authority_source(
            publisher=str(source.get("publisher") or ""),
            url=str(source.get("url") or ""),
        )
    )
    title_signal = assess_title_signal(str(group.get("title_original") or group.get("title_cn") or ""))
    if source_count >= 5 or authority_hits >= 2:
        judgement = "high"
        reason = "过去24小时内被多源同时覆盖或多个权威来源报道，具有跨来源确认度"
    elif source_count >= 4 or (authority_hits >= 1 and source_count >= 2):
        judgement = "high"
        reason = "多源覆盖且有权威来源确认，具备高关注价值"
    elif source_count >= 3:
        judgement = "medium"
        reason = "过去24小时内出现多源重复，具备进入主图价值"
    elif authority_hits >= 1:
        judgement = "medium"
        reason = "权威来源已报道，具备进入主图价值"
    elif str(title_signal.get("level") or "") == "strong" and source_count >= 2:
        judgement = "medium"
        reason = "标题信号明确且有多源，具备进入主图价值"
    else:
        judgement = "low"
        reason = "信号仍偏弱，但保留为候选事件"
    return {
        "importance_judgement": judgement,
        "why_included": reason,
        "summary_cn": str(group.get("snippet_original") or group.get("title_original") or ""),
    }
