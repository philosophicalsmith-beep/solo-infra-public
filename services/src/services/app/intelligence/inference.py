"""Optional local/cloud inference helpers for world intelligence."""

from __future__ import annotations

import json
import logging
import multiprocessing
import os
from pathlib import Path
import queue
import re
import time
from typing import Any, Callable

import httpx
from openai import OpenAI

from services.app.error_classification import classify_llm_error_kind
from services.app.llm_runtime_config import resolve_world_intel_runtime
from services.app.openai_compat import build_openai_chat_kwargs, normalize_optional_bool
from services.app.intelligence.config import (
    CATEGORY_KEYWORDS,
    DEFAULT_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS,
    DEFAULT_CONTEXT_BUDGET,
    DEFAULT_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS,
    DEFAULT_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS,
    DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
    DEFAULT_MERGE_TIMEOUT_RETRY_AFTER_SECONDS,
    DEFAULT_REMOTE_CLOUD_BATCH_SIZE,
    DEFAULT_REMOTE_IMPORTANCE_CLOUD_BATCH_SIZE,
    DEFAULT_RATE_LIMIT_RETRY_AFTER_SECONDS,
    DEFAULT_RETRY_AFTER_SECONDS,
    DEFAULT_TIMEOUT_RETRY_AFTER_SECONDS,
)
from services.app.world_intelligence_models import assess_title_signal, clean_display_title, extract_keywords, is_rough_authority_source, normalize_text

_WORLD_INTEL_CONFIG_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
logger = logging.getLogger(__name__)
_INFERENCE_SUBPROCESS_TERMINATE_GRACE_SECONDS = 0.5
MERGE_TITLE_KEYWORD_LIMIT = 10


def classify_world_intel_error_kind(exc: Exception, *, stage: str = "other") -> str:
    return classify_llm_error_kind(exc, stage=stage)


def resolve_world_intel_retry_after_seconds(
    *,
    error_kind: str,
    stage: str = "other",
    config: dict[str, Any] | None = None,
) -> int:
    selected_config = {
        "retry_after_seconds": DEFAULT_RETRY_AFTER_SECONDS,
        "timeout_retry_after_seconds": DEFAULT_TIMEOUT_RETRY_AFTER_SECONDS,
        "rate_limit_retry_after_seconds": DEFAULT_RATE_LIMIT_RETRY_AFTER_SECONDS,
        "merge_timeout_retry_after_seconds": DEFAULT_MERGE_TIMEOUT_RETRY_AFTER_SECONDS,
        "classification_timeout_retry_after_seconds": DEFAULT_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS,
        "importance_timeout_retry_after_seconds": DEFAULT_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS,
        "localization_timeout_retry_after_seconds": DEFAULT_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS,
    }
    if config:
        selected_config.update(dict(config))

    normalized_error_kind = str(error_kind or "other").strip().lower()
    if normalized_error_kind == "rate_limit":
        return max(int(selected_config["rate_limit_retry_after_seconds"] or 0), 1)
    if normalized_error_kind == "merge_timeout":
        return max(int(selected_config["merge_timeout_retry_after_seconds"] or 0), 1)
    if normalized_error_kind == "classification_timeout":
        return max(int(selected_config["classification_timeout_retry_after_seconds"] or 0), 1)
    if normalized_error_kind == "importance_timeout":
        return max(int(selected_config["importance_timeout_retry_after_seconds"] or 0), 1)
    if normalized_error_kind == "localization_timeout":
        return max(int(selected_config["localization_timeout_retry_after_seconds"] or 0), 1)
    if normalized_error_kind.endswith("_timeout") or normalized_error_kind == "timeout":
        return max(int(selected_config["timeout_retry_after_seconds"] or 0), 1)
    del stage
    return max(int(selected_config["retry_after_seconds"] or 0), 1)


def _apply_config_overrides(
    base_config: dict[str, Any],
    overrides: dict[str, Any] | None,
) -> dict[str, Any]:
    merged = dict(base_config)
    if not overrides:
        return merged
    merged.update(dict(overrides))
    if "disable_cloud" not in overrides:
        explicit_cloud = any(
            str(dict(overrides).get(key) or "").strip()
            for key in ("cloud_base_url", "cloud_api_key", "cloud_model")
        )
        if explicit_cloud:
            merged["disable_cloud"] = False
    return merged


def limit_merge_candidates_for_llm(
    candidates: list[dict[str, Any]],
    *,
    max_candidates: int = DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
) -> list[dict[str, Any]]:
    normalized_limit = max(1, int(max_candidates or 1))
    return sorted(
        [dict(item) for item in list(candidates or [])],
        key=lambda item: float(item.get("merge_score") or 0),
        reverse=True,
    )[:normalized_limit]


def pack_world_intel_story_contexts_by_budget(
    story_contexts: list[dict[str, Any]],
    *,
    max_story_budget: int,
    max_context_budget: int = DEFAULT_CONTEXT_BUDGET,
) -> list[dict[str, Any]]:
    normalized_story_budget = max(1, int(max_story_budget or 1))
    normalized_context_budget = max(1, int(max_context_budget or 1))
    packed: list[dict[str, Any]] = []
    context_spend = 0
    for story_context in list(story_contexts or []):
        if len(packed) >= normalized_story_budget:
            break
        group = dict(story_context.get("group") or {})
        estimated_cost = _estimate_world_intel_payload_context_cost({"group": group})
        if packed and context_spend + estimated_cost > normalized_context_budget:
            continue
        packed.append(dict(story_context))
        context_spend += estimated_cost
    return packed


def _estimate_world_intel_payload_context_cost(payload: dict[str, Any]) -> int:
    container = dict(payload.get("group") or payload.get("event") or {})
    source_count = max(1, int(container.get("source_count") or 0))
    sources = len(list(container.get("sources") or []))
    title_text = str(container.get("title_original") or "")
    snippet_text = str(container.get("snippet_original") or "")
    text_cost = max(0, (len(title_text) + len(snippet_text)) // 180)
    structural_cost = max(source_count, sources, 1)
    return max(1, structural_cost + text_cost)


def _chunk_payloads_by_budget(
    payloads: list[dict[str, Any]],
    *,
    max_items: int,
    max_context_budget: int,
) -> list[list[dict[str, Any]]]:
    normalized_item_budget = max(1, int(max_items or 1))
    normalized_context_budget = max(1, int(max_context_budget or 1))
    chunks: list[list[dict[str, Any]]] = []
    current_chunk: list[dict[str, Any]] = []
    current_cost = 0
    for payload in list(payloads or []):
        payload_copy = dict(payload)
        estimated_cost = _estimate_world_intel_payload_context_cost(payload_copy)
        if current_chunk and (
            len(current_chunk) >= normalized_item_budget
            or current_cost + estimated_cost > normalized_context_budget
        ):
            chunks.append(current_chunk)
            current_chunk = []
            current_cost = 0
        current_chunk.append(payload_copy)
        current_cost += estimated_cost
    if current_chunk:
        chunks.append(current_chunk)
    return chunks


def default_world_intelligence_classification(
    *,
    event: dict[str, Any],
    rule_result: dict[str, Any],
    config: dict[str, Any] | None = None,
    local_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    cloud_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    embedding_vote_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    localization_repair_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    cloud_force_disabled = bool(dict(config or {}).get("disable_cloud"))

    candidate = _apply_localization_penalty(dict(rule_result))
    candidate.setdefault("classification_source", "rules")

    if float(candidate.get("classification_confidence") or 0) >= float(selected_config["cloud_escalation_threshold"]):
        return repair_world_intelligence_localization(
            event=event,
            candidate=candidate,
            config=selected_config,
            repair_fn=localization_repair_fn,
        )

    local_runner = local_model_fn or _build_default_local_classifier(selected_config)
    if local_runner is not None:
        local_result = _safe_call_classifier(local_runner, event, candidate)
        if local_result:
            candidate = _merge_classification_result(candidate, local_result, source="local_model")
            if float(candidate.get("classification_confidence") or 0) >= float(selected_config["cloud_escalation_threshold"]):
                return repair_world_intelligence_localization(
                    event=event,
                    candidate=candidate,
                    config=selected_config,
                    repair_fn=localization_repair_fn,
                )

    embedding_vote = embedding_vote_fn or _build_default_embedding_vote_fn(selected_config)
    if embedding_vote is not None and _should_enable_embedding_vote(selected_config):
        embedding_result = _safe_call_embedding_vote(embedding_vote, event)
        embedding_confidence = float((embedding_result or {}).get("classification_confidence") or 0)
        if embedding_result and embedding_confidence >= float(selected_config["embedding_min_confidence"]):
            if embedding_confidence > float(candidate.get("classification_confidence") or 0):
                candidate = _merge_classification_result(candidate, embedding_result, source="embedding_vote")

    cloud_runner = None if cloud_force_disabled else (
        cloud_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_classifier(selected_config)
        )
    )
    if cloud_runner is not None and float(candidate.get("classification_confidence") or 0) < float(
        selected_config["cloud_escalation_threshold"]
    ):
        cloud_result = _safe_call_classifier(cloud_runner, event, candidate)
        if cloud_result:
            candidate = _merge_classification_result(candidate, cloud_result, source="cloud_model")
    return repair_world_intelligence_localization(
        event=event,
        candidate=candidate,
        config=selected_config,
        repair_fn=localization_repair_fn,
    )


def batch_world_intelligence_classification(
    *,
    items: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
    local_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    cloud_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    cloud_batch_model_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
    embedding_vote_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    localization_repair_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    cloud_force_disabled = bool(dict(config or {}).get("disable_cloud"))

    threshold = float(selected_config["cloud_escalation_threshold"])
    local_runner = local_model_fn or _build_default_local_classifier(selected_config)
    embedding_vote = embedding_vote_fn or _build_default_embedding_vote_fn(selected_config)
    cloud_runner = None if cloud_force_disabled else (
        cloud_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_classifier(selected_config)
        )
    )
    cloud_batch_runner = None if cloud_force_disabled else (
        cloud_batch_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_classifier_batch(selected_config)
        )
    )

    results: list[dict[str, Any]] = []
    unresolved_payloads: list[dict[str, Any]] = []
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]] = {}

    for index, item in enumerate(list(items or [])):
        event = dict(item.get("event") or {})
        candidate = _apply_localization_penalty(dict(item.get("rule_result") or {}))
        candidate.setdefault("classification_source", "rules")
        item_id = str(item.get("item_id") or event.get("story_key") or f"item-{index}")

        if float(candidate.get("classification_confidence") or 0) < threshold and local_runner is not None:
            local_result = _safe_call_classifier(local_runner, event, candidate)
            if local_result:
                candidate = _merge_classification_result(candidate, local_result, source="local_model")

        if (
            float(candidate.get("classification_confidence") or 0) < threshold
            and embedding_vote is not None
            and _should_enable_embedding_vote(selected_config)
        ):
            embedding_result = _safe_call_embedding_vote(embedding_vote, event)
            embedding_confidence = float((embedding_result or {}).get("classification_confidence") or 0)
            if embedding_result and embedding_confidence >= float(selected_config["embedding_min_confidence"]):
                if embedding_confidence > float(candidate.get("classification_confidence") or 0):
                    candidate = _merge_classification_result(candidate, embedding_result, source="embedding_vote")

        results.append(candidate)
        if cloud_runner is not None and float(candidate.get("classification_confidence") or 0) < threshold:
            unresolved_candidates[item_id] = (index, dict(candidate))
            unresolved_payloads.append(
                {
                    "item_id": item_id,
                    "event": {
                        "title_original": event.get("title_original", ""),
                        "snippet_original": event.get("snippet_original", ""),
                        "source_count": event.get("source_count", 0),
                        "sources": event.get("sources", []),
                        "story_key": event.get("story_key", ""),
                    },
                    "candidate": dict(candidate),
                }
            )

    _apply_batch_classification_updates(
        results=results,
        unresolved_payloads=unresolved_payloads,
        unresolved_candidates=unresolved_candidates,
        selected_config=selected_config,
        cloud_batch_runner=cloud_batch_runner,
        cloud_runner=cloud_runner,
    )
    for index, item in enumerate(list(items or [])):
        event = dict(item.get("event") or {})
        results[index] = repair_world_intelligence_localization(
            event=event,
            candidate=dict(results[index] or {}),
            config=selected_config,
            repair_fn=localization_repair_fn,
        )
    return results


def repair_world_intelligence_localization(
    *,
    event: dict[str, Any],
    candidate: dict[str, Any],
    config: dict[str, Any] | None = None,
    repair_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    return _repair_classification_localization(
        event=event,
        candidate=candidate,
        config=selected_config,
        repair_fn=repair_fn,
    )


def default_world_intelligence_importance(
    *,
    group: dict[str, Any],
    rule_result: dict[str, Any],
    config: dict[str, Any] | None = None,
    cloud_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    cloud_force_disabled = bool(dict(config or {}).get("disable_cloud"))
    candidate = dict(rule_result)
    candidate.setdefault("importance_source", "rules")
    if int(group.get("source_count") or 0) < int(selected_config["importance_cloud_min_sources"]) and not _should_escalate_single_source_importance(
        group=group,
        candidate=candidate,
    ):
        return candidate
    if cloud_force_disabled or (bool(selected_config.get("disable_cloud")) and cloud_model_fn is None):
        return candidate
    cloud_runner = cloud_model_fn or _build_default_cloud_importance(selected_config)
    if cloud_runner is None:
        return candidate
    cloud_result = _safe_call_importance(cloud_runner, group, candidate)
    if not cloud_result:
        return candidate
    merged = dict(candidate)
    merged["importance_judgement"] = str(cloud_result.get("importance_judgement") or candidate.get("importance_judgement") or "medium")
    merged["why_included"] = str(cloud_result.get("why_included") or candidate.get("why_included") or "")
    merged["summary_cn"] = str(cloud_result.get("summary_cn") or candidate.get("summary_cn") or "")
    merged["importance_source"] = str(cloud_result.get("importance_source") or "cloud_model")
    return merged


def batch_world_intelligence_importance(
    *,
    items: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
    cloud_model_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    cloud_batch_model_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    cloud_force_disabled = bool(dict(config or {}).get("disable_cloud"))

    cloud_runner = None if cloud_force_disabled else (
        cloud_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_importance(selected_config)
        )
    )
    cloud_batch_runner = None if cloud_force_disabled else (
        cloud_batch_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_importance_batch(selected_config)
        )
    )

    results: list[dict[str, Any]] = []
    unresolved_payloads: list[dict[str, Any]] = []
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]] = {}

    for index, item in enumerate(list(items or [])):
        group = dict(item.get("group") or {})
        candidate = dict(item.get("rule_result") or {})
        candidate.setdefault("importance_source", "rules")
        item_id = str(item.get("item_id") or group.get("story_key") or f"item-{index}")
        results.append(candidate)
        if cloud_runner is None:
            continue
        if int(group.get("source_count") or 0) < int(selected_config["importance_cloud_min_sources"]) and not _should_escalate_single_source_importance(
            group=group,
            candidate=candidate,
        ):
            continue
        unresolved_candidates[item_id] = (index, dict(candidate))
        unresolved_payloads.append(
            {
                "item_id": item_id,
                "group": {
                    "title_original": group.get("title_original", ""),
                    "snippet_original": group.get("snippet_original", ""),
                    "source_count": group.get("source_count", 0),
                    "sources": group.get("sources", []),
                    "story_key": group.get("story_key", ""),
                },
                "candidate": dict(candidate),
            }
        )

    _apply_batch_importance_updates(
        results=results,
        unresolved_payloads=unresolved_payloads,
        unresolved_candidates=unresolved_candidates,
        selected_config=selected_config,
        cloud_batch_runner=cloud_batch_runner,
        cloud_runner=cloud_runner,
    )
    return results


def _should_escalate_single_source_importance(*, group: dict[str, Any], candidate: dict[str, Any]) -> bool:
    if str(candidate.get("importance_judgement") or "low") == "low":
        return False
    title_signal = assess_title_signal(str(group.get("title_original") or group.get("title_cn") or ""))
    if str(title_signal.get("level") or "") != "strong":
        return False
    return any(
        is_rough_authority_source(
            publisher=str(source.get("publisher") or ""),
            url=str(source.get("url") or ""),
        )
        for source in list(group.get("sources") or [])
    )


def default_world_intelligence_merge_decision(
    *,
    event: dict[str, Any],
    candidates: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
    cloud_model_fn: Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]] | None = None,
    include_meta: bool = False,
) -> dict[str, Any]:
    selected_config = _apply_config_overrides(_load_world_intelligence_inference_config(), config)
    cloud_force_disabled = bool(dict(config or {}).get("disable_cloud"))
    fail_closed_on_cloud_required = bool(selected_config.get("fail_closed_on_cloud_required"))
    if not candidates:
        result = {"decision": "new_thread", "target_event_id": ""}
        if include_meta:
            result["used_cloud"] = False
        return result
    limited_candidates = limit_merge_candidates_for_llm(
        candidates,
        max_candidates=int(selected_config.get("merge_llm_candidate_limit") or DEFAULT_MERGE_LLM_CANDIDATE_LIMIT),
    )
    # Detect cloud availability early — adaptive thresholds when no cloud fallback
    cloud_runner = None if cloud_force_disabled else (
        cloud_model_fn or (
            None if bool(selected_config.get("disable_cloud")) else _build_default_cloud_merge_classifier(selected_config)
        )
    )
    cloud_available = cloud_runner is not None
    merge_threshold = 5.0 if not cloud_available else 7.0
    best = dict(limited_candidates[0])
    best_score = float(best.get("merge_score") or 0)
    same_category = str(event.get("main_category") or "") == str(best.get("main_category") or "")
    exact_story = bool(best.get("alias_story_hit")) or str(best.get("story_key") or "") == str(event.get("story_key") or "")
    event_title_signal = assess_title_signal(str(event.get("title_original") or event.get("title_cn") or ""))
    best_title_signal = assess_title_signal(str(best.get("title_original") or best.get("title_cn") or ""))
    shared_keywords = _shared_merge_title_keywords(event, best)
    shared_topic_tags = {
        str(tag).strip()
        for tag in list(event.get("topic_tags") or [])
        if str(tag).strip()
    } & {
        str(tag).strip()
        for tag in list(best.get("topic_tags") or [])
        if str(tag).strip()
    }
    title_overlap = len(shared_keywords)
    if bool(best.get("alias_title_hit")) and title_overlap < 2:
        title_overlap = 2
    topic_overlap = len(shared_topic_tags)
    cjk_overlap = sum(1 for token in shared_keywords if _looks_like_cjk_token(token))
    conflict_progression = _detect_conflict_progression(event=event, candidate=best, best_score=best_score)
    should_escalate = _should_escalate_merge_review(
        exact_story=exact_story,
        best_score=best_score,
        title_overlap=title_overlap,
        cjk_overlap=cjk_overlap,
    )
    if conflict_progression["matched"]:
        should_escalate = False
    reject_title = "reject" in {str(event_title_signal.get("level") or ""), str(best_title_signal.get("level") or "")}
    if reject_title and not exact_story:
        should_escalate = True
    if "weak" in {str(event_title_signal.get("level") or ""), str(best_title_signal.get("level") or "")} and best_score < 8:
        should_escalate = True
    local_alias_story_continuation = (
        bool(best.get("alias_story_hit"))
        and same_category
        and not reject_title
        and topic_overlap >= 1
        and best_score >= max(6.0, merge_threshold - 1.0)
    )
    if local_alias_story_continuation:
        should_escalate = False
    # When cloud unavailable, only block merge for clearly bad titles
    if not cloud_available and not reject_title and not fail_closed_on_cloud_required:
        should_escalate = False
    hard_new_thread = _is_hard_new_thread_merge_case(
        event=event,
        candidate=best,
        exact_story=exact_story,
        best_score=best_score,
        title_overlap=title_overlap,
        topic_overlap=topic_overlap,
        cjk_overlap=cjk_overlap,
        reject_title=reject_title,
        conflict_progression=conflict_progression,
    )
    local_semantic_continuation = (
        not cloud_available
        and not exact_story
        and not reject_title
        and best_score >= (merge_threshold + 2.0)
        and topic_overlap >= 2
        and bool(best.get("is_near_field", True))
        and str(event.get("main_category") or "") == str(best.get("main_category") or "")
    )
    if exact_story and title_overlap >= 3 and best_score >= merge_threshold:
        decision = "duplicate_update"
    elif conflict_progression["turning"]:
        decision = "turning_update"
    elif conflict_progression["matched"]:
        decision = "incremental_update"
    elif str(event.get("main_category") or "") == "军事冲突" and best_score >= merge_threshold and not should_escalate:
        decision = "turning_update"
    elif local_alias_story_continuation and not should_escalate:
        decision = "incremental_update"
    elif best_score >= merge_threshold and ((exact_story and title_overlap >= 2) or title_overlap >= 2) and not should_escalate:
        decision = "incremental_update"
    elif local_semantic_continuation and not should_escalate:
        decision = "incremental_update"
    else:
        decision = "new_thread"
    # 强制云端复核: exact_story 但 category 不同 → 大概率是人名/地名碰撞
    # 线上样本: "特朗普政府游说盟友(国际)" ← "特朗普称美伊和平(政治)"
    if exact_story and decision != "new_thread":
        event_cat = str(event.get("main_category") or "")
        best_cat = str(best.get("main_category") or "")
        if event_cat and best_cat and event_cat != best_cat:
            should_escalate = True
            decision = "new_thread"
    require_cloud_new_thread_review = decision == "new_thread" and _should_consult_cloud_for_new_thread(
        event=event,
        candidate=best,
        exact_story=exact_story,
        best_score=best_score,
        title_overlap=title_overlap,
        topic_overlap=topic_overlap,
        cjk_overlap=cjk_overlap,
    )
    if not hard_new_thread and (require_cloud_new_thread_review or should_escalate) and cloud_available:
        try:
            cloud_result = _safe_call_merge_classifier(cloud_runner, event, limited_candidates)
        except Exception as exc:  # noqa: BLE001
            result = {"decision": "new_thread", "target_event_id": ""}
            if include_meta:
                result["attempted_cloud"] = True
                result["used_cloud"] = False
                result["cloud_error_kind"] = classify_world_intel_error_kind(exc, stage="merge")
                result["queue_for_cloud_retry"] = True
            return result
        if cloud_result:
            cloud_decision = str(cloud_result.get("decision") or "new_thread")
            cloud_target = str(cloud_result.get("target_event_id") or "")
            # P0 安全网: 云端 LLM 可能基于宽泛语义（例如"都与特朗普相关"）把 story_key 完全
            # 不同且标题零重叠的事件误判为 merge。同样 exact_story 也可能因人名/地名碰撞
            # 导致 story_key 相同但实为不同事件。在此情况下强制降级为 new_thread。
            if cloud_decision != "new_thread":
                target_candidate = next(
                    (c for c in limited_candidates if str(c.get("event_id") or "") == cloud_target),
                    best,
                )
                target_shared = _compute_title_overlap(event, target_candidate)
                target_score = float(target_candidate.get("merge_score") or 0)
                # 拦截条件:
                # 1) 标题完全零重叠 → 绝对跨主题
                # 2) 标题低重叠 (≤2) + retrieval 低分 (<6) → 通常是 LLM 基于宽泛语义
                #    (例如"都与特朗普相关"、"都发生在亚洲") 的过度合并。
                #    score 阈值从 5.0 上调至 6.0，覆盖共享人名/地名但子话题不同的情况
                #    (线上样本: "特朗普称以黎将对话" 把以黎停火+伊朗浓缩铀+共和党战争费用合并)。
                cross_topic = (
                    target_shared == 0
                    or (target_shared <= 2 and target_score < 6.0)
                )
                if cross_topic:
                    logger.warning(
                        "world_intel_merge_guard_rejected_cross_topic_merge event_story=%s target=%s cloud_decision=%s shared=%s score=%s",
                        event.get("story_key"),
                        cloud_target,
                        cloud_decision,
                        target_shared,
                        target_score,
                    )
                    result = {"decision": "new_thread", "target_event_id": ""}
                    if include_meta:
                        result["used_cloud"] = True
                    return result
            result = {
                "decision": cloud_decision,
                "target_event_id": cloud_target,
            }
            if include_meta:
                result["attempted_cloud"] = True
                result["used_cloud"] = True
            return result
    if (
        not cloud_available
        and fail_closed_on_cloud_required
        and not hard_new_thread
        and (require_cloud_new_thread_review or should_escalate)
    ):
        result = {"decision": "new_thread", "target_event_id": ""}
        if include_meta:
            result["attempted_cloud"] = False
            result["used_cloud"] = False
            result["cloud_error_kind"] = str(selected_config.get("cloud_unavailable_error_kind") or "merge_timeout")
            result["queue_for_cloud_retry"] = True
        return result
    if decision == "new_thread":
        result = {"decision": "new_thread", "target_event_id": ""}
    else:
        result = {"decision": decision, "target_event_id": str(best.get("event_id") or "")}
    if include_meta:
        result["attempted_cloud"] = False
        result["used_cloud"] = False
    return result


def _raise_merge_cloud_unavailable(error_kind: str) -> None:
    normalized = str(error_kind or "merge_timeout").strip().lower()
    if normalized == "rate_limit":
        raise RuntimeError("rate_limit: merge cloud review unavailable")
    if normalized.endswith("_timeout") or normalized == "timeout":
        raise TimeoutError(f"{normalized}: merge cloud review unavailable")
    raise RuntimeError(f"{normalized}: merge cloud review unavailable")


def _load_world_intelligence_inference_config(
    *,
    project_root: str | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    selected_env = dict(os.environ if env is None else env)
    project_roots = _candidate_project_roots(project_root)
    cache_key = _build_inference_config_cache_key(project_roots, selected_env)
    cached = _WORLD_INTEL_CONFIG_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)
    for root in project_roots:
        _merge_env_file(selected_env, root / "knowledge-base" / ".env")
    unified_runtime = resolve_world_intel_runtime(
        env=selected_env,
        project_root=project_root,
    )
    llm_runtime = dict(unified_runtime.get("llm") or {})
    embedding_runtime = dict(unified_runtime.get("embedding") or {})
    local_base_url = _env_text_from_map(
        selected_env,
        "WORLD_INTEL_LOCAL_BASE_URL",
        default="",
    )
    disable_cloud = _env_text_from_map(selected_env, "WORLD_INTEL_DISABLE_CLOUD", default="").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    config_payload = {
        "local_base_url": local_base_url,
        "local_api_key": _env_text_from_map(
            selected_env,
            "WORLD_INTEL_LOCAL_API_KEY",
            default="ollama" if _looks_like_local_openai_base(local_base_url) else "",
        ),
        "local_model": _env_text_from_map(
            selected_env,
            "WORLD_INTEL_LOCAL_MODEL",
            default="",
        ),
        "cloud_base_url": "" if disable_cloud else str(llm_runtime.get("base_url") or ""),
        "cloud_api_key": "" if disable_cloud else str(llm_runtime.get("api_key") or ""),
        "cloud_model": "" if disable_cloud else str(llm_runtime.get("model") or ""),
        "classification_cloud_model": ""
        if disable_cloud
        else _env_text_from_map(
            selected_env,
            "WORLD_INTEL_CLASSIFICATION_CLOUD_MODEL",
            default="kimi-k2.5",
        ),
        "embedding_base_url": str(embedding_runtime.get("base_url") or ""),
        "embedding_api_key": str(embedding_runtime.get("api_key") or ""),
        "embedding_model": str(embedding_runtime.get("model") or ""),
        "embedding_vote_mode": _env_text_from_map(
            selected_env,
            "WORLD_INTEL_EMBEDDING_VOTE_MODE",
            default="auto",
        ).lower(),
        "cloud_escalation_threshold": float(
            _env_text_from_map(selected_env, "WORLD_INTEL_CLOUD_ESCALATION_THRESHOLD", default="0.82") or 0.82
        ),
        "embedding_min_confidence": float(
            _env_text_from_map(selected_env, "WORLD_INTEL_EMBEDDING_MIN_CONFIDENCE", default="0.70") or 0.70
        ),
        "importance_cloud_min_sources": int(
            _env_text_from_map(selected_env, "WORLD_INTEL_IMPORTANCE_CLOUD_MIN_SOURCES", default="2") or 2
        ),
        "retry_after_seconds": int(
            _env_text_from_map(selected_env, "WORLD_INTEL_RETRY_AFTER_SECONDS", default=str(DEFAULT_RETRY_AFTER_SECONDS))
            or str(DEFAULT_RETRY_AFTER_SECONDS)
        ),
        "timeout_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_TIMEOUT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_TIMEOUT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_TIMEOUT_RETRY_AFTER_SECONDS)
        ),
        "rate_limit_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_RATE_LIMIT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_RATE_LIMIT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_RATE_LIMIT_RETRY_AFTER_SECONDS)
        ),
        "merge_timeout_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_MERGE_TIMEOUT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_MERGE_TIMEOUT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_MERGE_TIMEOUT_RETRY_AFTER_SECONDS)
        ),
        "classification_timeout_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS)
        ),
        "importance_timeout_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS)
        ),
        "localization_timeout_retry_after_seconds": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS",
                default=str(DEFAULT_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS),
            )
            or str(DEFAULT_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS)
        ),
        "local_timeout_seconds": float(
            _env_text_from_map(selected_env, "WORLD_INTEL_LOCAL_TIMEOUT_SECONDS", default="45") or 45
        ),
        "embedding_timeout_seconds": float(
            _env_text_from_map(selected_env, "WORLD_INTEL_EMBEDDING_TIMEOUT_SECONDS", default="6") or 6
        ),
        "cloud_timeout_seconds": float(llm_runtime.get("timeout_seconds") or 45),
        "local_enable_thinking": normalize_optional_bool(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_LOCAL_ENABLE_THINKING",
                "WORLD_INTEL_ENABLE_THINKING",
                "QWEN_ENABLE_THINKING",
                default="",
            )
        ),
        "cloud_enable_thinking": llm_runtime.get("enable_thinking"),
        "cloud_batch_size": int(_env_text_from_map(selected_env, "WORLD_INTEL_CLOUD_BATCH_SIZE", default="8") or 8),
        "importance_cloud_batch_size": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_IMPORTANCE_CLOUD_BATCH_SIZE",
                default=_env_text_from_map(selected_env, "WORLD_INTEL_CLOUD_BATCH_SIZE", default="4") or 4,
            )
            or 4
        ),
        "merge_llm_candidate_limit": int(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_MERGE_LLM_CANDIDATE_LIMIT",
                default=str(DEFAULT_MERGE_LLM_CANDIDATE_LIMIT),
            )
            or str(DEFAULT_MERGE_LLM_CANDIDATE_LIMIT)
        ),
        "context_budget": int(
            _env_text_from_map(selected_env, "WORLD_INTEL_CONTEXT_BUDGET", default=str(DEFAULT_CONTEXT_BUDGET))
            or str(DEFAULT_CONTEXT_BUDGET)
        ),
        "timeout_seconds": float(
            _env_text_from_map(
                selected_env,
                "WORLD_INTEL_LLM_TIMEOUT_SECONDS",
                default=str(llm_runtime.get("timeout_seconds") or 45),
            )
            or str(llm_runtime.get("timeout_seconds") or 45)
        ),
        "disable_cloud": disable_cloud or bool(llm_runtime.get("disabled")),
    }
    cloud_base_url = str(config_payload.get("cloud_base_url") or "").strip()
    if cloud_base_url and not _looks_like_local_openai_base(cloud_base_url):
        config_payload["cloud_batch_size"] = min(
            max(1, int(config_payload.get("cloud_batch_size") or DEFAULT_REMOTE_CLOUD_BATCH_SIZE)),
            DEFAULT_REMOTE_CLOUD_BATCH_SIZE,
        )
        config_payload["importance_cloud_batch_size"] = min(
            max(
                1,
                int(
                    config_payload.get("importance_cloud_batch_size")
                    or config_payload.get("cloud_batch_size")
                    or DEFAULT_REMOTE_IMPORTANCE_CLOUD_BATCH_SIZE
                ),
            ),
            DEFAULT_REMOTE_IMPORTANCE_CLOUD_BATCH_SIZE,
        )
    _WORLD_INTEL_CONFIG_CACHE[cache_key] = dict(config_payload)
    return dict(config_payload)


def _build_corrections_prompt_suffix(config: dict[str, Any]) -> str:
    """Build a prompt suffix from distilled governance memory, with raw corrections as fallback."""
    governance_memory = config.get("governance_memory") or []
    if governance_memory:
        lines = ["\n\n以下是稳定治理经验（作为参考，优先遵循这些判断）："]
        for memory in governance_memory[:5]:
            summary_text = str(memory.get("summary_text") or "").strip()
            if summary_text:
                lines.append(f"- {summary_text}")
        return "".join(lines) if len(lines) > 1 else ""

    corrections = config.get("corrections") or []
    if not corrections:
        return ""
    lines = ["\n\n以下是人工纠错历史（作为参考，优先遵循这些判断）："]
    for c in corrections[:5]:
        op = c.get("operation_type", "")
        src = c.get("source_title", "")
        tgt = c.get("target_title", "")
        if op == "merge" and src and tgt:
            lines.append(f"- 人工判定「{src}」与「{tgt}」为同一事件，应合并")
        elif op == "split" and src:
            lines.append(f"- 人工判定「{src}」中包含不同主题，应拆分")
        elif op == "relink" and src and tgt:
            lines.append(f"- 人工判定「{src}」是「{tgt}」的增量进展")
        elif op == "reclassify" and src and tgt:
            lines.append(f"- 人工重分类「{src}」: {tgt}")
    return "".join(lines) if len(lines) > 1 else ""


def _build_default_local_classifier(config: dict[str, Any]):
    base_url = str(config.get("local_base_url") or "").strip()
    api_key = str(config.get("local_api_key") or "").strip()
    model = str(config.get("local_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(event: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        corrections_suffix = _build_corrections_prompt_suffix(config)
        prompt = (
            "你是世界情报层的轻量分类器。返回 JSON，字段必须包含 "
            "main_category, topic_tags, classification_confidence, title_cn, summary_cn。"
            "main_category 只能是以下之一：政治、国际、军事、经济、科技、社会、文化、娱乐、体育。"
            "分类指引：政治=国内政治/选举/立法；国际=外交/国际关系/跨国谈判；军事=战争/冲突/军演/武器；"
            "经济=市场/货币/企业/贸易；科技=技术/AI/芯片/互联网；社会=灾害/治安/公共卫生/教育/天气；"
            "文化=艺术/宗教/学术；娱乐=影视/音乐/明星/综艺(含BTS等偶像)；体育=赛事/球队/运动。"
            "title_cn 必须是自然、完整、像新闻标题的中文短标题（长度 8-40 字），适合直接展示在手机前门。"
            "标题必须忠实反映新闻核心主体和事件，不得模糊化，如涉及具体人物或国家，标题中必须出现具体名称。"
            "如果原文是英文，title_cn 必须翻译成中文，绝对不能保留英文原标题。"
            "不能照抄英文原题、URL slug、截断短语或 article/archives/live updates 这类残片。"
            "如果原题不完整，要结合 snippet_original 与 candidate 信息补成一个可读的中文事件标题。"
            "summary_cn 必须是 1-2 句自然中文摘要，不得与标题矛盾，不要输出字段名、事件代码或 actor1= 这类机器残句。"
        ) + corrections_suffix
        payload = {
            "event": {
                "title_original": event.get("title_original", ""),
                "snippet_original": event.get("snippet_original", ""),
            },
            "candidate": candidate,
        }
        if _looks_like_local_openai_base(base_url):
            return _call_ollama_chat_json(
                base_url=base_url,
                model=model,
                system_prompt=prompt,
                user_payload=payload,
                timeout_seconds=float(config.get("local_timeout_seconds") or config.get("timeout_seconds") or 25),
            )
        return _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=payload,
            timeout_seconds=float(config.get("local_timeout_seconds") or config.get("timeout_seconds") or 25),
            enable_thinking=config.get("local_enable_thinking"),
        )

    return _runner


def _build_default_cloud_classifier(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("classification_cloud_model") or config.get("cloud_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(event: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        corrections_suffix = _build_corrections_prompt_suffix(config)
        prompt = (
            "你是世界情报层的高精度分类裁决器。返回 JSON，字段必须包含 "
            "main_category, topic_tags, classification_confidence, title_cn, summary_cn。"
            "main_category 只能是以下之一：政治、国际、军事、经济、科技、社会、文化、娱乐、体育。"
            "分类指引：政治=国内政治/选举/立法；国际=外交/国际关系/跨国谈判；军事=战争/冲突/军演/武器；"
            "经济=市场/货币/企业/贸易；科技=技术/AI/芯片/互联网；社会=灾害/治安/公共卫生/教育/天气；"
            "文化=艺术/宗教/学术；娱乐=影视/音乐/明星/综艺(含BTS等偶像)；体育=赛事/球队/运动。"
            "优先把 title_cn 写成可直接展示的人类可读中文标题（长度 8-40 字），要完整、克制、信息明确。"
            "标题必须忠实反映新闻核心主体和事件，不得模糊化，如涉及具体人物或国家，标题中必须出现具体名称。"
             "如果原文是英文，title_cn 必须翻译成中文，绝对不能保留英文原标题。"
             "不要输出 article、archives、live updates、watch、details、breaking 之类残缺尾巴，也不要保留英文碎片。"
             "如果 title_original 不完整或像 URL 残句，必须根据 snippet_original 与 candidate 重写成正常中文新闻标题。"
             "summary_cn 必须是自然中文摘要，不得与标题矛盾，不要出现 actor1=、event_code=、location=、tone=、source= 等机器字段。"
             "JSON 字符串内部如果需要表示引号，必须使用中文引号“”或已转义的 \\\"，绝对不要输出未转义的裸双引号。"
         ) + corrections_suffix
        return _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload={
                "event": {
                    "title_original": event.get("title_original", ""),
                    "snippet_original": event.get("snippet_original", ""),
                },
                "candidate": candidate,
            },
            timeout_seconds=float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 25),
            enable_thinking=config.get("cloud_enable_thinking"),
        )

    return _runner


def _build_default_cloud_classifier_batch(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("classification_cloud_model") or config.get("cloud_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prompt = (
            "你是世界情报层的高精度批量分类裁决器。"
            "返回 JSON 对象，格式必须是 {\"results\": [...]}。"
            "results 里的每个元素必须包含 item_id, main_category, topic_tags, classification_confidence, title_cn, summary_cn。"
            "main_category 只能是以下之一：政治、国际、军事、经济、科技、社会、文化、娱乐、体育。"
            "分类指引：政治=国内政治/选举/立法；国际=外交/国际关系/跨国谈判；军事=战争/冲突/军演/武器；"
            "经济=市场/货币/企业/贸易；科技=技术/AI/芯片/互联网；社会=灾害/治安/公共卫生/教育/天气；"
            "文化=艺术/宗教/学术；娱乐=影视/音乐/明星/综艺(含BTS等偶像)；体育=赛事/球队/运动。"
             "title_cn 必须是可直接展示的人类可读中文标题（长度 8-40 字），如果原文是英文必须翻译成中文。"
             "不要保留 article、archives、live updates、watch、details、breaking 等残片。"
             "summary_cn 必须是自然中文摘要，不要出现 actor1=、event_code=、location=、tone=、source= 等机器字段。"
             "JSON 字符串内部如果需要表示引号，必须使用中文引号“”或已转义的 \\\"，绝对不要输出未转义的裸双引号。"
             "请只为输入里的 item_id 生成结果，不要新增或遗漏。"
         )
        payload = {
            "items": [
                {
                    "item_id": item.get("item_id", ""),
                    "event": dict(item.get("event") or {}),
                    "candidate": dict(item.get("candidate") or {}),
                }
                for item in list(items or [])
            ]
        }
        response = _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=payload,
            timeout_seconds=float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 25),
            enable_thinking=config.get("cloud_enable_thinking"),
        )
        return list(response.get("results") or [])

    return _runner


def _build_default_cloud_importance(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("cloud_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(group: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        prompt = (
            "你是世界情报层的重要性裁决器。返回 JSON，字段必须包含 "
            "importance_judgement, why_included, summary_cn。"
             "importance_judgement 只能是 critical, high, medium, low 之一。"
             "判断标准：critical=全球重大突发(战争/政变/重大灾难)；"
             "high=多国关注的重要事件/权威媒体重点报道/直接影响国际格局；"
             "medium=有一定新闻价值/涉及知名人物或机构/区域性重要事件；"
             "low=琐碎本地新闻/无实质信息量/纯标题党。"
             "summary_cn 必须是自然中文，不要输出模板腔或机器字段。"
             "JSON 字符串内部如果需要表示引号，必须使用中文引号“”或已转义的 \\\"，绝对不要输出未转义的裸双引号。"
        )
        return _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload={
                "group": _compact_importance_group_payload(group),
                "candidate": candidate,
            },
            timeout_seconds=float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 25),
        )

    return _runner


def _build_default_localization_repair_runner(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or config.get("local_base_url") or "").strip()
    api_key = str(
        config.get("cloud_api_key")
        or config.get("local_api_key")
        or ("ollama" if _looks_like_local_openai_base(base_url) else "")
    ).strip()
    model = str(config.get("cloud_model") or config.get("local_model") or "").strip()
    if not base_url or not model:
        return None

    def _runner(event: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
        prompt = (
            "你是世界情报层的中文标题与摘要修复器。"
            "返回 JSON，字段必须包含 title_cn, summary_cn。"
            "任务：把英文或半成品标题/摘要修成自然、完整、可直接展示的人类中文。"
            "title_cn 必须是 8-40 字中文新闻标题，不得保留 [待翻译]、英文碎片、watch/details/breaking 之类尾巴。"
            "summary_cn 必须是 1-2 句自然中文，只能基于已给信息翻译或轻度整理，不得编造新事实。"
            "如果原题涉及具体人物、国家或机构，中文标题里必须保留这些主体。"
        )
        payload = {
            "event": {
                "title_original": event.get("title_original", ""),
                "snippet_original": event.get("snippet_original", ""),
            },
            "candidate": {
                "main_category": candidate.get("main_category", ""),
                "topic_tags": candidate.get("topic_tags", []),
                "title_cn": candidate.get("title_cn", ""),
                "summary_cn": candidate.get("summary_cn", ""),
            },
        }
        timeout_seconds = float(
            config.get("cloud_timeout_seconds")
            or config.get("local_timeout_seconds")
            or config.get("timeout_seconds")
            or 25
        )
        enable_thinking = config.get("cloud_enable_thinking")
        if enable_thinking is None:
            enable_thinking = config.get("local_enable_thinking")
        if _looks_like_local_openai_base(base_url):
            return _call_ollama_chat_json(
                base_url=base_url,
                model=model,
                system_prompt=prompt,
                user_payload=payload,
                timeout_seconds=timeout_seconds,
            )
        return _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=payload,
            timeout_seconds=timeout_seconds,
            enable_thinking=enable_thinking,
        )

    return _runner


def _build_default_cloud_importance_batch(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("cloud_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prompt = (
            "你是世界情报层的重要性批量裁决器。"
            "返回 JSON 对象，格式必须是 {\"results\": [...]}。"
             "results 里的每个元素必须包含 item_id, importance_judgement, why_included, summary_cn。"
             "importance_judgement 只能是 critical, high, medium, low 之一。"
             "判断标准：critical=全球重大突发；high=多国关注/权威媒体重点报道；"
             "medium=有新闻价值/区域性重要事件；low=琐碎/无实质信息量。"
             "why_included 与 summary_cn 必须是自然中文，不要输出模板腔或机器字段。"
             "JSON 字符串内部如果需要表示引号，必须使用中文引号“”或已转义的 \\\"，绝对不要输出未转义的裸双引号。"
             "请只为输入里的 item_id 生成结果，不要新增或遗漏。"
        )
        payload = {
            "items": [
                {
                    "item_id": item.get("item_id", ""),
                    "group": _compact_importance_group_payload(dict(item.get("group") or {})),
                    "candidate": dict(item.get("candidate") or {}),
                }
                for item in list(items or [])
            ]
        }
        response = _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=payload,
            timeout_seconds=float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 25),
            enable_thinking=config.get("cloud_enable_thinking"),
        )
        return list(response.get("results") or [])

    return _runner


def _build_default_cloud_merge_classifier(config: dict[str, Any]):
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("cloud_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    def _runner(event: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any]:
        prompt = (
            "你是世界情报层的事件归并裁决器。"
            "判断新事件是否应该归并到已有事件线程中。"
            "只返回 JSON，字段必须包含 decision 和 target_event_id。"
            "decision 只能是 new_thread, duplicate_update, incremental_update, turning_update 之一。"
            "判断逻辑：如果新事件与某个已有事件讲的是同一件现实事件（哪怕措辞不同、语言不同），应归并。"
            "duplicate_update=完全相同的报道；incremental_update=同一事件的新进展/后续报道；"
            "turning_update=同一事件出现重大转折（如从谈判转为冲突）。"
            "特别注意：同一地缘冲突的不同报道角度（如'以黎停火'和'伊朗回应以黎局势'）通常是 incremental_update。"
            "跨语言匹配：中文和英文描述同一事件时也应归并。"
            "candidates 中若出现 alias_story_hit/alias_title_hit/recent_titles，代表这是系统从历史线程记忆中召回的证据，应优先考虑同线程延续。"
            "如果都不匹配，返回 new_thread 且 target_event_id 为空。"
        )
        slim_candidates = [
            {
                "event_id": item.get("event_id", ""),
                "title_cn": item.get("title_cn", ""),
                "title_original": item.get("title_original", ""),
                "main_category": item.get("main_category", ""),
                "topic_tags": item.get("topic_tags", []),
                "story_key": item.get("story_key", ""),
                "merge_score": item.get("merge_score", 0),
                "last_seen_at": item.get("last_seen_at", ""),
                "recent_titles": item.get("recent_titles", []),
                "candidate_recall_reason": item.get("candidate_recall_reason", ""),
                "alias_story_hit": bool(item.get("alias_story_hit")),
                "alias_title_hit": bool(item.get("alias_title_hit")),
            }
            for item in list(candidates or [])[:5]
        ]
        return _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload={"event": event, "candidates": slim_candidates},
            timeout_seconds=float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 25),
            hard_timeout=True,
        )

    return _runner


def _build_default_embedding_vote_fn(config: dict[str, Any]):
    base_url = str(config.get("embedding_base_url") or "").strip()
    api_key = str(config.get("embedding_api_key") or "").strip()
    model = str(config.get("embedding_model") or "").strip()
    if not base_url or not api_key or not model:
        return None

    anchor_texts = {
        category: f"{category} {' '.join(keywords[:4])}"
        for category, keywords in CATEGORY_KEYWORDS.items()
    }

    def _runner(event: dict[str, Any]) -> dict[str, Any]:
        event_text = normalize_text(" ".join([str(event.get("title_original") or ""), str(event.get("snippet_original") or "")]))
        if not event_text:
            return {}
        inputs = [event_text] + list(anchor_texts.values())
        vectors = _embed_with_openai(
            base_url=base_url,
            api_key=api_key,
            model=model,
            texts=inputs,
            timeout_seconds=float(config.get("embedding_timeout_seconds") or 10),
        )
        if len(vectors) != len(inputs):
            return {}
        event_vector = vectors[0]
        best_category = ""
        best_score = 0.0
        for category, vector in zip(anchor_texts.keys(), vectors[1:]):
            score = _cosine_similarity(event_vector, vector)
            if score > best_score:
                best_category = category
                best_score = score
        if not best_category:
            return {}
        return {
            "main_category": best_category,
            "topic_tags": [best_category],
            "classification_confidence": min(0.95, round(best_score, 2)),
        }

    return _runner


def _should_enable_embedding_vote(config: dict[str, Any]) -> bool:
    mode = str(config.get("embedding_vote_mode") or "auto").strip().lower()
    if mode == "never":
        return False
    if mode == "always":
        return True
    local_base_url = str(config.get("local_base_url") or "").strip()
    local_model = str(config.get("local_model") or "").strip()
    embedding_base_url = str(config.get("embedding_base_url") or "").strip()
    if local_model and _same_ollama_root(local_base_url, embedding_base_url):
        return False
    return True


def _call_openai_json(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout_seconds: float,
    enable_thinking: bool | None = None,
    hard_timeout: bool = False,
) -> dict[str, Any]:
    if hard_timeout:
        return dict(
            _run_inference_callable_with_hard_timeout(
                _call_openai_json_direct,
                kwargs={
                    "base_url": base_url,
                    "api_key": api_key,
                    "model": model,
                    "system_prompt": system_prompt,
                    "user_payload": dict(user_payload or {}),
                    "timeout_seconds": float(timeout_seconds),
                    "enable_thinking": enable_thinking,
                },
                timeout_seconds=float(timeout_seconds),
            )
        )
    return _call_openai_json_direct(
        base_url=base_url,
        api_key=api_key,
        model=model,
        system_prompt=system_prompt,
        user_payload=user_payload,
        timeout_seconds=timeout_seconds,
        enable_thinking=enable_thinking,
    )


def _call_openai_json_direct(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout_seconds: float,
    enable_thinking: bool | None = None,
) -> dict[str, Any]:
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_seconds)
    response = client.chat.completions.create(**build_openai_chat_kwargs(
        base_url=base_url,
        model=model,
        temperature=0.2,
        enable_thinking=enable_thinking,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    ))
    content = str(response.choices[0].message.content or "")
    return _parse_json_safe(_extract_json_object(content))


def _run_inference_callable_with_hard_timeout(
    runner: Callable[..., Any],
    *,
    kwargs: dict[str, Any],
    timeout_seconds: float,
    start_method: str = "spawn",
) -> Any:
    selected_timeout = max(0.1, float(timeout_seconds or 0))
    context = multiprocessing.get_context(str(start_method or "spawn"))
    result_queue = context.Queue(maxsize=1)
    process = context.Process(
        target=_subprocess_inference_worker,
        args=(runner, dict(kwargs or {}), result_queue),
        daemon=True,
    )
    process.start()
    process.join(selected_timeout)
    if process.is_alive():
        _terminate_inference_subprocess(process)
        raise TimeoutError(f"Request timed out after {selected_timeout:.1f}s")
    try:
        envelope = result_queue.get(timeout=_INFERENCE_SUBPROCESS_TERMINATE_GRACE_SECONDS)
    except queue.Empty as exc:
        raise RuntimeError(
            f"inference subprocess exited without a result (exitcode={process.exitcode})"
        ) from exc
    finally:
        result_queue.close()
        result_queue.join_thread()
    if bool(envelope.get("ok")):
        return envelope.get("result")
    raise _restore_subprocess_inference_exception(dict(envelope.get("error") or {}))


def _subprocess_inference_worker(
    runner: Callable[..., Any],
    kwargs: dict[str, Any],
    result_queue,
) -> None:
    try:
        result_queue.put({"ok": True, "result": runner(**dict(kwargs or {}))})
    except Exception as exc:  # noqa: BLE001
        result_queue.put({"ok": False, "error": _serialize_subprocess_inference_exception(exc)})


def _terminate_inference_subprocess(process: multiprocessing.Process) -> None:
    process.terminate()
    process.join(_INFERENCE_SUBPROCESS_TERMINATE_GRACE_SECONDS)
    if process.is_alive():
        process.kill()
        process.join(_INFERENCE_SUBPROCESS_TERMINATE_GRACE_SECONDS)


def _serialize_subprocess_inference_exception(exc: Exception) -> dict[str, str]:
    return {
        "type": exc.__class__.__name__,
        "message": str(exc or ""),
    }


def _restore_subprocess_inference_exception(payload: dict[str, Any]) -> Exception:
    error_type = str(payload.get("type") or "")
    message = str(payload.get("message") or "subprocess inference failed")
    if "timeout" in error_type.lower():
        return TimeoutError(message)
    if error_type in {"ConnectError", "ConnectionError"}:
        return ConnectionError(message)
    if error_type in {"ValueError", "JSONDecodeError"}:
        return ValueError(message)
    if error_type == "OSError":
        return OSError(message)
    return RuntimeError(message)


def _call_ollama_chat_json(
    *,
    base_url: str,
    model: str,
    system_prompt: str,
    user_payload: dict[str, Any],
    timeout_seconds: float,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    endpoint = str(base_url or "").strip()
    if endpoint.endswith("/v1/"):
        endpoint = endpoint[:-4]
    elif endpoint.endswith("/v1"):
        endpoint = endpoint[:-3]
    endpoint = endpoint.rstrip("/") + "/api/chat"
    poster = http_post or httpx.post
    response = poster(
        endpoint,
        json={
            "model": model,
            "stream": False,
            "think": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        },
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    content = str(((payload or {}).get("message") or {}).get("content") or "")
    return _parse_json_safe(_extract_json_object(content))


def _embed_with_openai(*, base_url: str, api_key: str, model: str, texts: list[str], timeout_seconds: float) -> list[list[float]]:
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_seconds)
    response = client.embeddings.create(model=model, input=texts)
    return [list(item.embedding) for item in response.data]


def _merge_classification_result(candidate: dict[str, Any], update: dict[str, Any], *, source: str) -> dict[str, Any]:
    from services.app.world_intelligence_classify import normalize_world_intel_main_category

    merged = dict(candidate)
    raw_category = normalize_text(update.get("main_category") or candidate.get("main_category") or "国际")
    main_category = normalize_world_intel_main_category(raw_category)
    topic_tags = [
        normalize_text(item)
        for item in list(update.get("topic_tags") or candidate.get("topic_tags") or [])
        if normalize_text(item)
    ]
    if raw_category != main_category and main_category not in topic_tags:
        topic_tags = [main_category] + topic_tags
    merged["main_category"] = main_category
    merged["topic_tags"] = topic_tags[:3]
    raw_confidence = float(
        update.get("classification_confidence")
        or candidate.get("model_classification_confidence")
        or candidate.get("classification_confidence")
        or 0
    )
    confidence = raw_confidence
    title_cn = normalize_text(update.get("title_cn") or candidate.get("title_cn") or "")
    # If LLM returned title_cn that's still English-only, cap confidence to force escalation
    if title_cn and not _contains_cjk(title_cn):
        confidence = min(confidence, 0.5)
    # Truncated/fragment title — cap confidence
    if title_cn and len(title_cn) < 6:
        confidence = min(confidence, 0.4)
    merged["model_classification_confidence"] = raw_confidence
    merged["classification_confidence"] = confidence
    merged["title_cn"] = title_cn
    merged["summary_cn"] = normalize_text(update.get("summary_cn") or candidate.get("summary_cn") or "")
    merged["classification_source"] = str(update.get("classification_source") or source)
    return merged


def _merge_importance_result(candidate: dict[str, Any], update: dict[str, Any], *, source: str) -> dict[str, Any]:
    merged = dict(candidate)
    merged["importance_judgement"] = str(update.get("importance_judgement") or candidate.get("importance_judgement") or "medium")
    merged["why_included"] = str(update.get("why_included") or candidate.get("why_included") or "")
    merged["summary_cn"] = str(update.get("summary_cn") or candidate.get("summary_cn") or "")
    merged["importance_source"] = str(update.get("importance_source") or source)
    return merged


def _apply_batch_classification_updates(
    *,
    results: list[dict[str, Any]],
    unresolved_payloads: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
    selected_config: dict[str, Any],
    cloud_batch_runner,
    cloud_runner,
) -> None:
    if not unresolved_payloads or cloud_runner is None:
        return

    batch_size = max(1, int(selected_config.get("cloud_batch_size") or 8))
    context_budget = max(
        batch_size,
        int(selected_config.get("context_budget") or DEFAULT_CONTEXT_BUDGET),
    )
    for payload_chunk in _chunk_payloads_by_budget(
        unresolved_payloads,
        max_items=batch_size,
        max_context_budget=context_budget,
    ):
        _resolve_classification_payload_chunk(
            results=results,
            payload_chunk=payload_chunk,
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )


def _resolve_classification_payload_chunk(
    *,
    results: list[dict[str, Any]],
    payload_chunk: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
    cloud_batch_runner,
    cloud_runner,
) -> None:
    if not payload_chunk:
        return

    unresolved = list(payload_chunk)
    if cloud_batch_runner is not None:
        batch_results = _safe_call_classifier_batch(cloud_batch_runner, payload_chunk)
        if batch_results:
            unresolved = _merge_batch_classification_results(
                results=results,
                payload_chunk=payload_chunk,
                batch_results=batch_results,
                unresolved_candidates=unresolved_candidates,
            )
            if not unresolved:
                return
            if len(unresolved) < len(payload_chunk):
                _resolve_classification_payload_chunk(
                    results=results,
                    payload_chunk=unresolved,
                    unresolved_candidates=unresolved_candidates,
                    cloud_batch_runner=cloud_batch_runner,
                    cloud_runner=cloud_runner,
                )
                return

    if len(unresolved) > 1:
        midpoint = max(1, len(unresolved) // 2)
        _resolve_classification_payload_chunk(
            results=results,
            payload_chunk=unresolved[:midpoint],
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )
        _resolve_classification_payload_chunk(
            results=results,
            payload_chunk=unresolved[midpoint:],
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )
        return

    payload = unresolved[0]
    item_id = str(payload.get("item_id") or "")
    index_and_candidate = unresolved_candidates.get(item_id)
    if index_and_candidate is None:
        return
    index, candidate = index_and_candidate
    cloud_result = _safe_call_classifier(cloud_runner, dict(payload.get("event") or {}), candidate)
    if cloud_result:
        results[index] = _merge_classification_result(candidate, cloud_result, source="cloud_model")


def _merge_batch_classification_results(
    *,
    results: list[dict[str, Any]],
    payload_chunk: list[dict[str, Any]],
    batch_results: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
) -> list[dict[str, Any]]:
    resolved_ids: set[str] = set()
    for item in batch_results:
        item_id = str(item.get("item_id") or "")
        index_and_candidate = unresolved_candidates.get(item_id)
        if index_and_candidate is None:
            continue
        resolved_ids.add(item_id)
        index, candidate = index_and_candidate
        results[index] = _merge_classification_result(candidate, item, source="cloud_model")
    return [item for item in payload_chunk if str(item.get("item_id") or "") not in resolved_ids]


def _apply_batch_importance_updates(
    *,
    results: list[dict[str, Any]],
    unresolved_payloads: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
    selected_config: dict[str, Any],
    cloud_batch_runner,
    cloud_runner,
) -> None:
    if not unresolved_payloads or cloud_runner is None:
        return

    batch_size = max(1, int(selected_config.get("importance_cloud_batch_size") or selected_config.get("cloud_batch_size") or 4))
    context_budget = max(
        batch_size,
        int(selected_config.get("context_budget") or DEFAULT_CONTEXT_BUDGET),
    )
    for payload_chunk in _chunk_payloads_by_budget(
        unresolved_payloads,
        max_items=batch_size,
        max_context_budget=context_budget,
    ):
        _resolve_importance_payload_chunk(
            results=results,
            payload_chunk=payload_chunk,
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )


def _resolve_importance_payload_chunk(
    *,
    results: list[dict[str, Any]],
    payload_chunk: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
    cloud_batch_runner,
    cloud_runner,
) -> None:
    if not payload_chunk:
        return

    unresolved = list(payload_chunk)
    if cloud_batch_runner is not None:
        batch_results = _safe_call_importance_batch(cloud_batch_runner, payload_chunk)
        if batch_results:
            unresolved = _merge_batch_importance_results(
                results=results,
                payload_chunk=payload_chunk,
                batch_results=batch_results,
                unresolved_candidates=unresolved_candidates,
            )
            if not unresolved:
                return
            if len(unresolved) < len(payload_chunk):
                _resolve_importance_payload_chunk(
                    results=results,
                    payload_chunk=unresolved,
                    unresolved_candidates=unresolved_candidates,
                    cloud_batch_runner=cloud_batch_runner,
                    cloud_runner=cloud_runner,
                )
                return

    if len(unresolved) > 1:
        midpoint = max(1, len(unresolved) // 2)
        _resolve_importance_payload_chunk(
            results=results,
            payload_chunk=unresolved[:midpoint],
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )
        _resolve_importance_payload_chunk(
            results=results,
            payload_chunk=unresolved[midpoint:],
            unresolved_candidates=unresolved_candidates,
            cloud_batch_runner=cloud_batch_runner,
            cloud_runner=cloud_runner,
        )
        return

    payload = unresolved[0]
    item_id = str(payload.get("item_id") or "")
    index_and_candidate = unresolved_candidates.get(item_id)
    if index_and_candidate is None:
        return
    index, candidate = index_and_candidate
    cloud_result = _safe_call_importance(cloud_runner, dict(payload.get("group") or {}), candidate)
    if cloud_result:
        results[index] = _merge_importance_result(candidate, cloud_result, source="cloud_model")


def _merge_batch_importance_results(
    *,
    results: list[dict[str, Any]],
    payload_chunk: list[dict[str, Any]],
    batch_results: list[dict[str, Any]],
    unresolved_candidates: dict[str, tuple[int, dict[str, Any]]],
) -> list[dict[str, Any]]:
    resolved_ids: set[str] = set()
    for item in batch_results:
        item_id = str(item.get("item_id") or "")
        index_and_candidate = unresolved_candidates.get(item_id)
        if index_and_candidate is None:
            continue
        resolved_ids.add(item_id)
        index, candidate = index_and_candidate
        results[index] = _merge_importance_result(candidate, item, source="cloud_model")
    return [item for item in payload_chunk if str(item.get("item_id") or "") not in resolved_ids]


def _chunk_items(items: list[dict[str, Any]], batch_size: int) -> list[list[dict[str, Any]]]:
    return [list(items[index : index + batch_size]) for index in range(0, len(list(items or [])), batch_size)]


def _compact_importance_group_payload(group: dict[str, Any]) -> dict[str, Any]:
    sources = list(group.get("sources") or [])
    source_publishers: list[str] = []
    sample_titles: list[str] = []
    rough_authority_count = 0
    for source in sources:
        publisher = normalize_text(str(source.get("publisher") or ""))
        title = clean_display_title(str(source.get("title_original") or ""))
        if publisher and publisher not in source_publishers:
            source_publishers.append(publisher)
        if title and title not in sample_titles:
            sample_titles.append(title)
        if is_rough_authority_source(
            publisher=str(source.get("publisher") or ""),
            url=str(source.get("url") or ""),
        ):
            rough_authority_count += 1
    return {
        "title_original": group.get("title_original", ""),
        "snippet_original": group.get("snippet_original", ""),
        "source_count": group.get("source_count", 0),
        "rough_authority_count": rough_authority_count,
        "source_publishers": source_publishers[:4],
        "sample_titles": sample_titles[:3],
        "story_key": group.get("story_key", ""),
    }


_TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, ConnectionError, TimeoutError, OSError)
_RETRIABLE_PARSE_ERRORS = (json.JSONDecodeError, ValueError)
_RETRIABLE_ERRORS = _TRANSIENT_ERRORS + _RETRIABLE_PARSE_ERRORS
_LLM_MAX_RETRIES = 2
_LLM_RETRY_BASE_SECONDS = 1.5
_TEXT_RETRIABLE_HINTS = (
    "429",
    "throttling",
    "rate limit",
    "rate_limit",
    "quota exceeded",
    "allocated quota exceeded",
    "too many requests",
    "timeout",
    "timed out",
    "read timeout",
    "connect timeout",
    "request timeout",
    "service unavailable",
    "temporarily unavailable",
)


def _is_retriable_inference_exception(exc: Exception) -> bool:
    if isinstance(exc, _RETRIABLE_ERRORS):
        return True
    message = str(exc or "").lower()
    return any(token in message for token in _TEXT_RETRIABLE_HINTS)


def _safe_call_classifier(runner, event: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return dict(runner(event, candidate))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=classification error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=classification retries_exhausted error=%s", last_exc)
    return None


def _safe_call_classifier_batch(runner, items: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return list(runner(items))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=classification_batch error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=classification_batch retries_exhausted error=%s", last_exc)
    return None


def _safe_call_importance(runner, group: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return dict(runner(group, candidate))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=importance error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=importance retries_exhausted error=%s", last_exc)
    return None


def _safe_call_importance_batch(runner, items: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return list(runner(items))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=importance_batch error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=importance_batch retries_exhausted error=%s", last_exc)
    return None


def _safe_call_merge_classifier(runner, event: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        return dict(runner(event, candidates))
    except Exception as exc:  # noqa: BLE001
        logger.warning("world_intel_inference_failed stage=merge error=%s", exc)
        raise


def _safe_call_embedding_vote(runner, event: dict[str, Any]) -> dict[str, Any] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return dict(runner(event))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=embedding error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=embedding retries_exhausted error=%s", last_exc)
    return None


def _safe_call_localization_repair(runner, event: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any] | None:
    last_exc: Exception | None = None
    for attempt in range(_LLM_MAX_RETRIES + 1):
        try:
            return dict(runner(event, candidate))
        except Exception as exc:  # noqa: BLE001
            if not _is_retriable_inference_exception(exc):
                logger.warning("world_intel_inference_failed stage=localization_repair error=%s", exc)
                return None
            last_exc = exc
            if attempt < _LLM_MAX_RETRIES:
                time.sleep(_LLM_RETRY_BASE_SECONDS * (2 ** attempt))
    logger.warning("world_intel_inference_failed stage=localization_repair retries_exhausted error=%s", last_exc)
    return None


def _contains_cjk(text: str) -> bool:
    return any("\u3400" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in str(text or ""))


_LOCALIZATION_PENDING_MARKERS = (
    "[待翻译]",
    "待翻译",
    "to be translated",
)


def assess_world_intelligence_localization(
    *,
    title_cn: str,
    summary_cn: str,
) -> dict[str, Any]:
    normalized_title = normalize_text(title_cn or "")
    normalized_summary = normalize_text(summary_cn or "")

    if not normalized_title:
        return {"ready": False, "reason": "title_missing"}
    if _contains_pending_localization_marker(normalized_title):
        return {"ready": False, "reason": "title_pending_translation"}
    if not _contains_cjk(normalized_title):
        return {"ready": False, "reason": "title_not_localized"}
    title_profile = _script_profile(normalized_title)
    if title_profile["cjk_count"] < 4:
        return {"ready": False, "reason": "title_too_short_for_chinese"}
    if title_profile["latin_count"] > 0 and title_profile["cjk_ratio"] < 0.45:
        return {"ready": False, "reason": "title_latin_dominant"}

    if not normalized_summary:
        return {"ready": False, "reason": "summary_missing"}
    if _contains_pending_localization_marker(normalized_summary):
        return {"ready": False, "reason": "summary_pending_translation"}
    if not _contains_cjk(normalized_summary):
        return {"ready": False, "reason": "summary_not_localized"}
    summary_profile = _script_profile(normalized_summary)
    if summary_profile["cjk_count"] < 8:
        return {"ready": False, "reason": "summary_too_short_for_chinese"}
    if summary_profile["latin_count"] > 0 and summary_profile["cjk_ratio"] < 0.55:
        return {"ready": False, "reason": "summary_latin_dominant"}
    return {"ready": True, "reason": ""}


def _contains_pending_localization_marker(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(marker.lower() in lowered for marker in _LOCALIZATION_PENDING_MARKERS)


def _script_profile(text: str) -> dict[str, float]:
    cjk_count = 0
    latin_count = 0
    meaningful_count = 0
    for ch in str(text or ""):
        if ch.isspace():
            continue
        if _contains_cjk(ch):
            cjk_count += 1
            meaningful_count += 1
            continue
        if ch.isascii() and ch.isalpha():
            latin_count += 1
            meaningful_count += 1
            continue
        if ch.isdigit():
            meaningful_count += 1
            continue
        if ch.isascii():
            meaningful_count += 1
    return {
        "cjk_count": float(cjk_count),
        "latin_count": float(latin_count),
        "meaningful_count": float(meaningful_count),
        "cjk_ratio": (float(cjk_count) / float(meaningful_count)) if meaningful_count else 0.0,
    }


def _apply_localization_penalty(candidate: dict[str, Any]) -> dict[str, Any]:
    penalized = dict(candidate)
    raw_confidence = float(
        penalized.get("model_classification_confidence")
        or penalized.get("classification_confidence")
        or 0
    )
    penalized["model_classification_confidence"] = raw_confidence
    assessment = assess_world_intelligence_localization(
        title_cn=str(penalized.get("title_cn") or ""),
        summary_cn=str(penalized.get("summary_cn") or ""),
    )
    if not assessment["ready"]:
        penalized["classification_confidence"] = min(float(penalized.get("classification_confidence") or raw_confidence), 0.5)
        penalized["localization_failure_reason"] = str(assessment["reason"] or "")
    else:
        penalized["localization_failure_reason"] = ""
    return penalized


def _needs_localization_repair(candidate: dict[str, Any]) -> bool:
    assessment = assess_world_intelligence_localization(
        title_cn=str(candidate.get("title_cn") or ""),
        summary_cn=str(candidate.get("summary_cn") or ""),
    )
    return not bool(assessment["ready"])


def _repair_classification_localization(
    *,
    event: dict[str, Any],
    candidate: dict[str, Any],
    config: dict[str, Any],
    repair_fn: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    repaired = dict(candidate)
    if not _needs_localization_repair(repaired):
        return repaired
    runner = repair_fn or _build_default_localization_repair_runner(config)
    if runner is None:
        return repaired
    update = _safe_call_localization_repair(runner, event, repaired)
    if not update:
        assessment = assess_world_intelligence_localization(
            title_cn=str(repaired.get("title_cn") or ""),
            summary_cn=str(repaired.get("summary_cn") or ""),
        )
        repaired["localization_ready"] = bool(assessment["ready"])
        repaired["localization_failure_reason"] = str(assessment["reason"] or "")
        return repaired
    repaired_title = normalize_text(update.get("title_cn") or "")
    repaired_summary = normalize_text(update.get("summary_cn") or "")
    if repaired_title:
        repaired["title_cn"] = repaired_title
    if repaired_summary:
        repaired["summary_cn"] = repaired_summary
    assessment = assess_world_intelligence_localization(
        title_cn=str(repaired.get("title_cn") or ""),
        summary_cn=str(repaired.get("summary_cn") or ""),
    )
    repaired["localization_ready"] = bool(assessment["ready"])
    repaired["localization_failure_reason"] = str(assessment["reason"] or "")
    if not assessment["ready"]:
        return repaired
    repaired["classification_confidence"] = max(
        float(repaired.get("classification_confidence") or 0),
        float(repaired.get("model_classification_confidence") or repaired.get("classification_confidence") or 0),
    )
    repaired["localization_repaired"] = True
    return repaired


def _extract_json_object(text: str) -> str:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        first_nl = raw.find("\n")
        if first_nl > 0:
            raw = raw[first_nl + 1:]
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()
    start = raw.find("{")
    if start < 0:
        raise ValueError("llm_json_not_found")
    depth = 0
    in_string = False
    escape_next = False
    for i in range(start, len(raw)):
        ch = raw[i]
        if escape_next:
            escape_next = False
            continue
        if ch == "\\":
            if in_string:
                escape_next = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return raw[start : i + 1]
    # Auto-close truncated JSON from LLM output
    if depth > 0:
        partial = raw[start:]
        if in_string:
            partial += '"'
        partial = partial.rstrip().rstrip(",") + "}" * depth
        return partial
    raise ValueError("llm_json_not_found")


_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _parse_json_safe(json_str: str) -> dict[str, Any]:
    """Parse JSON with LLM response cleanup — raises ValueError on exhaustion.

    Raising is intentional: the upstream ``_safe_call_classifier`` already handles
    ``_RETRIABLE_PARSE_ERRORS`` (``json.JSONDecodeError`` + ``ValueError``) with a
    2-retry loop. Soft-degrading to ``{}`` here would bypass that retry mechanism
    entirely (runner gets called 1× instead of 3×) and silently hide genuine LLM
    structured-output instability. Upstream ``_safe_call_classifier``'s final
    ``except Exception`` branch still catches this and logs the failure.
    """
    try:
        return dict(json.loads(json_str))
    except json.JSONDecodeError:
        pass
    # Strip control characters that LLMs sometimes emit
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", json_str)
    cleaned = cleaned.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    try:
        return dict(json.loads(cleaned))
    except json.JSONDecodeError:
        pass
    cleaned = _TRAILING_COMMA_RE.sub(r"\1", cleaned)
    try:
        return dict(json.loads(cleaned))
    except json.JSONDecodeError:
        pass
    cleaned = _escape_unescaped_inner_quotes(cleaned)
    try:
        return dict(json.loads(cleaned))
    except json.JSONDecodeError:
        pass
    # Auto-close incomplete braces / arrays
    open_braces = cleaned.count("{") - cleaned.count("}")
    open_brackets = cleaned.count("[") - cleaned.count("]")
    if open_braces > 0 or open_brackets > 0:
        repaired = cleaned.rstrip().rstrip(",") + "]" * max(open_brackets, 0) + "}" * max(open_braces, 0)
        try:
            return dict(json.loads(repaired))
        except json.JSONDecodeError:
            pass
    logger.warning("json_parse_exhausted input=%s", json_str[:200])
    raise ValueError("json_parse_exhausted")


def _escape_unescaped_inner_quotes(json_str: str) -> str:
    chars: list[str] = []
    in_string = False
    escape_next = False
    for index, ch in enumerate(json_str):
        if not in_string:
            chars.append(ch)
            if ch == '"':
                in_string = True
                escape_next = False
            continue
        if escape_next:
            chars.append(ch)
            escape_next = False
            continue
        if ch == "\\":
            chars.append(ch)
            escape_next = True
            continue
        if ch == '"':
            next_non_ws = _next_non_whitespace_char(json_str, index + 1)
            if next_non_ws in {"", ":", ",", "}", "]"}:
                chars.append(ch)
                in_string = False
            else:
                chars.append('\\"')
            continue
        chars.append(ch)
    return "".join(chars)


def _next_non_whitespace_char(text: str, start: int) -> str:
    for ch in text[start:]:
        if not ch.isspace():
            return ch
    return ""


def _append_v1(base_url: str) -> str:
    value = str(base_url or "").strip()
    if not value:
        return ""
    return value if value.rstrip("/").endswith("/v1") else value.rstrip("/") + "/v1"


def _strip_openai_suffix(base_url: str) -> str:
    value = str(base_url or "").strip().rstrip("/")
    if value.lower().endswith("/v1"):
        return value[:-3].rstrip("/")
    return value


def _same_ollama_root(left: str, right: str) -> bool:
    left_root = _strip_openai_suffix(left)
    right_root = _strip_openai_suffix(right)
    if not left_root or not right_root:
        return False
    if not (_looks_like_local_openai_base(left_root) and _looks_like_local_openai_base(right_root)):
        return False
    return left_root.rstrip("/").lower() == right_root.rstrip("/").lower()


def _looks_like_cjk_token(token: str) -> bool:
    return any("\u3400" <= char <= "\u9fff" for char in str(token or ""))


def _merge_title_keywords(item: dict[str, Any]) -> set[str]:
    keywords: set[str] = set()
    for key in ("title_original", "title_cn"):
        value = str(item.get(key) or "")
        if value:
            keywords |= set(extract_keywords(value, limit=MERGE_TITLE_KEYWORD_LIMIT))
    return keywords


def _shared_merge_title_keywords(event: dict[str, Any], candidate: dict[str, Any]) -> set[str]:
    event_original = set(extract_keywords(str(event.get("title_original") or ""), limit=MERGE_TITLE_KEYWORD_LIMIT))
    candidate_original = set(extract_keywords(str(candidate.get("title_original") or ""), limit=MERGE_TITLE_KEYWORD_LIMIT))
    shared_original = event_original & candidate_original
    if shared_original:
        return shared_original
    return _merge_title_keywords(event) & _merge_title_keywords(candidate)


def _compute_title_overlap(event: dict[str, Any], candidate: dict[str, Any]) -> int:
    """计算 event 和 candidate 标题关键词交集（含 title_original + title_cn）。

    用于 LLM merge 安全网: 当 LLM 判 merge 但两者标题真实关键词无重叠时，拦截合并。
    """
    return len(_merge_title_keywords(event) & _merge_title_keywords(candidate))


def _detect_conflict_progression(*, event: dict[str, Any], candidate: dict[str, Any], best_score: float) -> dict[str, bool]:
    if str(event.get("main_category") or "") != "军事冲突":
        return {"matched": False, "turning": False}
    if best_score < 5:
        return {"matched": False, "turning": False}
    event_tags = set(str(item or "") for item in list(event.get("topic_tags") or []) if str(item or ""))
    candidate_tags = set(str(item or "") for item in list(candidate.get("topic_tags") or []) if str(item or ""))
    shared_tags = event_tags & candidate_tags
    event_text = _merge_text_blob(event)
    candidate_text = _merge_text_blob(candidate)
    conflict_hints = ("战争", "冲突", "战事", "空袭", "导弹", "炮击", "停火", "中东", "伊朗", "以色列", "美伊")
    if not shared_tags and not any(hint in (event_text + candidate_text) for hint in conflict_hints):
        return {"matched": False, "turning": False}
    turning = _contains_turning_signal(event_text) and not _contains_turning_signal(candidate_text)
    return {"matched": True, "turning": turning}


def _should_escalate_merge_review(*, exact_story: bool, best_score: float, title_overlap: int, cjk_overlap: int) -> bool:
    if exact_story and title_overlap >= 2:
        return False
    if exact_story:
        # story_key 相同但标题重叠不足 — 常见于共享 actor（如 TRUMP）的不同事件
        return True
    if cjk_overlap >= 2:
        return True
    if best_score < 7:
        return True
    return title_overlap < 3


def _is_hard_new_thread_merge_case(
    *,
    event: dict[str, Any],
    candidate: dict[str, Any],
    exact_story: bool,
    best_score: float,
    title_overlap: int,
    topic_overlap: int,
    cjk_overlap: int,
    reject_title: bool,
    conflict_progression: dict[str, bool],
) -> bool:
    if exact_story or conflict_progression.get("matched"):
        return False
    if bool(candidate.get("alias_story_hit")) or bool(candidate.get("alias_title_hit")):
        return False
    incoming_source_count = int(event.get("source_count") or 0)
    candidate_source_count = int(candidate.get("source_count") or 0)
    incoming_importance = str(event.get("importance_judgement") or "low")
    candidate_importance = str(candidate.get("importance_judgement") or "low")
    if (
        incoming_source_count <= 1
        and candidate_source_count <= 1
        and incoming_importance == "low"
        and candidate_importance == "low"
        and topic_overlap <= 1
        and title_overlap <= 1
        and best_score < 8.0
    ):
        # 单源、低重要度的新闻样本，即使 retrieval 打分不低，也常常只是共享
        # 宽泛人名/地名/母题，或者撞上一个泛 topic tag。此类样本继续上云只会把 processor
        # 拖进 45s merge timeout，而不是改善主线连续性。
        return True
    if topic_overlap == 0 and title_overlap <= 2 and best_score < 7.0:
        # 仅靠 1-2 个宽泛标题词（常见于国家/经济/法院等新闻母题）召回出来的 candidate，
        # 且分类 topic 没有交集时，不值得再烧一次云端 merge 复核。
        # 这类样本更适合作为新线程进入 frontdoor，而不是因为低证据 merge 卡在回流链路里。
        return True
    if title_overlap > 0 or topic_overlap > 0 or cjk_overlap > 0:
        return False
    if str(event.get("main_category") or "") != str(candidate.get("main_category") or ""):
        return best_score < 5.0
    if reject_title:
        return best_score < 6.0
    return best_score < 4.0


def _should_consult_cloud_for_new_thread(
    *,
    event: dict[str, Any],
    candidate: dict[str, Any],
    exact_story: bool,
    best_score: float,
    title_overlap: int,
    topic_overlap: int,
    cjk_overlap: int,
) -> bool:
    if exact_story:
        return True
    if cjk_overlap >= 2:
        return True
    if title_overlap >= 2:
        return True
    if topic_overlap >= 2 and best_score >= 7.0:
        return True
    incoming_source_count = int(event.get("source_count") or 0)
    candidate_source_count = int(candidate.get("source_count") or 0)
    if incoming_source_count >= 2 and candidate_source_count >= 2 and best_score >= 7.5:
        return True
    return False


def _contains_turning_signal(text: str) -> bool:
    turning_signals = (
        "战争爆发",
        "战争开始",
        "正式开战",
        "交火开始",
        "空袭开始",
        "导弹袭击开始",
        "地面进攻开始",
        "停火破裂",
        "实战",
    )
    return any(signal in text for signal in turning_signals)


def _merge_text_blob(payload: dict[str, Any]) -> str:
    return " ".join(
        str(part or "")
        for part in (
            payload.get("title_cn"),
            payload.get("title_original"),
            payload.get("summary_cn"),
        )
        if str(part or "")
    )


def _build_inference_config_cache_key(project_roots: list[Path], env: dict[str, str]) -> tuple[Any, ...]:
    relevant_env = tuple(
        sorted(
            (key, str(value or ""))
            for key, value in env.items()
            if key.startswith(("WORLD_INTEL_", "QWEN_", "EMBEDDING_", "SILICONFLOW_", "OLLAMA_"))
        )
    )
    file_state: list[tuple[str, int]] = []
    for root in project_roots:
        for path in (
            root / "knowledge-base" / ".env",
            root / "solo-agent" / "config.yaml",
        ):
            if path.exists():
                file_state.append((str(path), int(path.stat().st_mtime_ns)))
            else:
                file_state.append((str(path), -1))
    return (
        tuple(str(root) for root in project_roots),
        relevant_env,
        tuple(file_state),
    )


def _env_text(*names: str, default: str = "") -> str:
    for name in names:
        value = str(os.getenv(name, "") or "").strip()
        if value:
            return value
    return default


def _env_text_from_map(env: dict[str, str], *names: str, default: str = "") -> str:
    for name in names:
        value = str(env.get(name, "") or "").strip()
        if value:
            return value
    return default


def _candidate_project_roots(project_root: str | None) -> list[Path]:
    if project_root:
        return [Path(project_root)]
    current_root = Path(__file__).resolve().parents[4]
    roots = [current_root]
    if current_root.parent.name == ".worktrees":
        shared_root = current_root.parent.parent
        if shared_root not in roots:
            roots.append(shared_root)
    return roots


def _merge_env_file(env: dict[str, str], path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        normalized = value.strip().strip("'").strip('"')
        env.setdefault(key, normalized)
def _looks_like_local_openai_base(base_url: str) -> bool:
    normalized = str(base_url or "").strip().lower()
    if not normalized:
        return False
    return any(token in normalized for token in ("127.0.0.1", "localhost", "192.168.", "10.", "172.", "ollama"))


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    numerator = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = sum(float(value) * float(value) for value in left) ** 0.5
    right_norm = sum(float(value) * float(value) for value in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)
