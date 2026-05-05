"""Build world intelligence events from raw items."""

from __future__ import annotations

import logging
import time
from typing import Any

from services.app.world_intelligence_classify import (
    classify_world_intel_event,
    classify_world_intel_event_rules_only,
)
from services.app.intelligence.config import (
    DEFAULT_MAX_PROCESS_ATTEMPTS,
    DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
    DEFAULT_SINCE_HOURS,
    DEFAULT_UNLIMITED_BUDGET_STORY_LIMIT,
)
from services.app.world_intelligence_freshrss_readback import (
    mark_consumed_freshrss_items_read,
)
from services.app.world_intelligence_entities import extract_and_link_entities
from services.app.world_intelligence_governance_memory import (
    load_world_intel_governance_memory_context,
)
from services.app.intelligence.inference import (
    assess_world_intelligence_localization,
    batch_world_intelligence_classification,
    batch_world_intelligence_importance,
    classify_world_intel_error_kind,
    default_world_intelligence_importance,
    default_world_intelligence_merge_decision,
    limit_merge_candidates_for_llm,
    pack_world_intel_story_contexts_by_budget,
    repair_world_intelligence_localization,
    resolve_world_intel_retry_after_seconds,
)
from services.app.intelligence.ingest import (
    claim_specific_world_intel_story_keys,
    count_world_intel_pending_raw_items,
    compute_window,
    init_world_intelligence_tables,
    list_claimable_world_intel_story_keys,
    list_world_intel_raw_items,
    list_world_intel_story_raw_items,
    mark_world_intel_story_failed,
    mark_world_intel_story_processed,
    prune_world_intelligence_hot_storage,
    requeue_stale_world_intel_claims,
)
from services.app.world_intelligence_models import (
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
    normalize_importance_label,
    normalize_title,
    parse_dt,
    stable_event_id,
    stable_source_item_id,
)

from services.app.intelligence.build_classification import (
    _build_importance_rule_result,
    _build_llm_health_summary,
    _classification_ready_for_frontdoor,
    _judge_importance,
    _prepare_default_classification_map as _prepare_default_classification_map_impl,
    _prepare_default_importance_map as _prepare_default_importance_map_impl,
    _resolve_importance_cloud_min_sources,
    _should_attempt_cloud_importance,
    _should_promote_low_confidence_rule_event,
)
from services.app.intelligence.build_deadline import (
    WorldIntelSoftDeadlineReached,
    _processing_soft_deadline_guard,
    _resolve_cloud_timeout_cap_seconds,
    _remaining_soft_deadline_seconds,
    _release_deferred_story_claims,
    _resolve_merge_cloud_timeout_seconds,
    _resolve_processing_soft_deadline_seconds,
    _resolve_recent_merge_cloud_circuit,
    _soft_deadline_reached,
)
from services.app.intelligence.build_events import (
    _elapsed_ms,
    build_candidate_items,
    build_world_intel_events,
    detect_continuity_state,
    merge_candidate_items,
    rank_world_intel_event,
)
from services.app.intelligence.build_localization import (
    _load_event_sources_for_repair,
    _resolve_localization_retry_backoff_seconds,
    persist_world_intel_localization_tasks,
    process_due_world_intel_localization_tasks as _process_due_world_intel_localization_tasks_impl,
    repair_existing_world_intel_localization_gaps as _repair_existing_world_intel_localization_gaps_impl,
)
from services.app.intelligence.build_merge import (
    MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS,
    _apply_merge_decision,
    _build_candidate_recall_sample,
    _build_governance_fallback_merge_decision,
    _enqueue_governance_job_best_effort,
    _needs_thread_link_review,
    _resolve_online_merge_decision as _resolve_online_merge_decision_impl,
    _resolve_post_merge_governance_reason,
    _select_deterministic_merge_fast_path,
    decide_world_intel_merge,
    retrieve_merge_candidates as _retrieve_merge_candidates_impl,
)
from services.app.intelligence.build_runtime import (
    _is_remote_cloud_processing_enabled,
    _requeue_story_for_merge_cloud_retry,
    _resolve_backlog_pending_raw_threshold,
    _resolve_backlog_story_limit,
    _resolve_context_budget,
    _resolve_model_inference_budget,
    _resolve_processing_stage_budgets,
    _resolve_story_limit,
)
from services.app.intelligence.build_storage import (
    load_current_world_intel_event_by_story_key,
    load_previous_world_intel_events,
    load_world_intel_event_by_id,
    mark_latest_world_intel_processing_run_status,
    mark_world_intel_events_outside_window_inactive,
    persist_world_intel_build,
    persist_world_intel_processing_run,
    persist_world_intel_review_samples,
    upsert_world_intel_event,
)

logger = logging.getLogger(__name__)

__all__ = [
    "WorldIntelSoftDeadlineReached",
    "_build_importance_rule_result",
    "_build_llm_health_summary",
    "_classification_ready_for_frontdoor",
    "_elapsed_ms",
    "_is_remote_cloud_processing_enabled",
    "_judge_importance",
    "_load_event_sources_for_repair",
    "_prepare_default_classification_map",
    "_prepare_default_importance_map",
    "_processing_soft_deadline_guard",
    "_requeue_story_for_merge_cloud_retry",
    "_release_deferred_story_claims",
    "_remaining_soft_deadline_seconds",
    "_resolve_backlog_pending_raw_threshold",
    "_resolve_backlog_story_limit",
    "_resolve_cloud_timeout_cap_seconds",
    "_resolve_context_budget",
    "_resolve_importance_cloud_min_sources",
    "_resolve_localization_retry_backoff_seconds",
    "_resolve_merge_cloud_timeout_seconds",
    "_resolve_model_inference_budget",
    "_resolve_processing_soft_deadline_seconds",
    "_resolve_processing_stage_budgets",
    "_resolve_story_limit",
    "_select_deterministic_merge_fast_path",
    "_should_attempt_cloud_importance",
    "_should_promote_low_confidence_rule_event",
    "assess_world_intelligence_localization",
    "batch_world_intelligence_classification",
    "batch_world_intelligence_importance",
    "build_candidate_items",
    "build_story_key",
    "build_world_intel_events",
    "canonical_domain",
    "canonical_url",
    "classify_world_intel_error_kind",
    "classify_world_intel_event",
    "classify_world_intel_event_rules_only",
    "day_bucket",
    "decide_world_intel_merge",
    "default_world_intelligence_importance",
    "default_world_intelligence_merge_decision",
    "detect_continuity_state",
    "dumps_json",
    "execute_world_intelligence_build",
    "execute_world_intelligence_processing_pass",
    "extract_and_link_entities",
    "extract_keywords",
    "format_dt",
    "is_rough_authority_source",
    "iso_week_bucket",
    "limit_merge_candidates_for_llm",
    "load_current_world_intel_event_by_story_key",
    "load_previous_world_intel_events",
    "load_world_intel_event_by_id",
    "mark_latest_world_intel_processing_run_status",
    "mark_world_intel_events_outside_window_inactive",
    "merge_candidate_items",
    "month_bucket",
    "normalize_importance_label",
    "normalize_title",
    "pack_world_intel_story_contexts_by_budget",
    "parse_dt",
    "persist_world_intel_build",
    "persist_world_intel_localization_tasks",
    "persist_world_intel_processing_run",
    "persist_world_intel_review_samples",
    "process_due_world_intel_localization_tasks",
    "rank_world_intel_event",
    "repair_existing_world_intel_localization_gaps",
    "repair_world_intelligence_localization",
    "retrieve_merge_candidates",
    "stable_event_id",
    "stable_source_item_id",
    "upsert_world_intel_event",
]


def retrieve_merge_candidates(
    db_path: str,
    *,
    event: dict[str, Any],
    window_end: str,
    limit: int = DEFAULT_MERGE_LLM_CANDIDATE_LIMIT,
    near_days: int = 14,
    long_days: int = 180,
) -> list[dict[str, Any]]:
    return _retrieve_merge_candidates_impl(
        db_path,
        event=event,
        window_end=window_end,
        limit=limit,
        near_days=near_days,
        long_days=long_days,
        load_event_by_id_fn=load_world_intel_event_by_id,
    )


def _prepare_default_classification_map(
    *,
    story_contexts: list[dict[str, Any]],
    classification_story_budget: int | None,
    governance_memory: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    return _prepare_default_classification_map_impl(
        story_contexts=story_contexts,
        classification_story_budget=classification_story_budget,
        governance_memory=governance_memory,
        batch_classification_fn=batch_world_intelligence_classification,
    )


def _prepare_default_importance_map(
    *,
    story_contexts: list[dict[str, Any]],
    classifications_by_story: dict[str, dict[str, Any]],
    importance_story_budget: int | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    return _prepare_default_importance_map_impl(
        story_contexts=story_contexts,
        classifications_by_story=classifications_by_story,
        importance_story_budget=importance_story_budget,
        batch_importance_fn=batch_world_intelligence_importance,
    )


def process_due_world_intel_localization_tasks(
    db_path: str,
    *,
    run_id: str,
    now: str,
    limit: int = 12,
) -> dict[str, Any]:
    return _process_due_world_intel_localization_tasks_impl(
        db_path,
        run_id=run_id,
        now=now,
        limit=limit,
        assess_localization_fn=assess_world_intelligence_localization,
        repair_localization_fn=repair_world_intelligence_localization,
        persist_review_samples_fn=persist_world_intel_review_samples,
        upsert_event_fn=upsert_world_intel_event,
        retrieve_merge_candidates_fn=retrieve_merge_candidates,
        load_event_by_id_fn=load_world_intel_event_by_id,
        resolve_online_merge_decision_fn=_resolve_online_merge_decision,
    )


def repair_existing_world_intel_localization_gaps(
    db_path: str,
    *,
    run_id: str,
    now: str,
    limit_per_kind: int = 12,
) -> dict[str, Any]:
    return _repair_existing_world_intel_localization_gaps_impl(
        db_path,
        run_id=run_id,
        now=now,
        limit_per_kind=limit_per_kind,
        assess_localization_fn=assess_world_intelligence_localization,
        repair_localization_fn=repair_world_intelligence_localization,
        persist_localization_tasks_fn=persist_world_intel_localization_tasks,
        upsert_event_fn=upsert_world_intel_event,
        load_event_sources_fn=_load_event_sources_for_repair,
    )


def _merge_story_step_timings(
    aggregate: dict[str, dict[str, int]],
    stage_name: str,
    timings: dict[str, Any] | None,
) -> None:
    if not timings:
        return
    bucket = aggregate.setdefault(str(stage_name or "unknown"), {})
    for key, value in dict(timings or {}).items():
        timing_key = str(key or "").strip()
        if timing_key:
            bucket[timing_key] = int(bucket.get(timing_key, 0) or 0) + max(0, int(value or 0))


def _resolve_online_merge_decision(
    event: dict[str, Any],
    *,
    candidates: list[dict[str, Any]],
    merge_decision_fn=None,
    merge_decision_config: dict[str, Any] | None = None,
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
    return _resolve_online_merge_decision_impl(
        event,
        candidates=candidates,
        merge_decision_fn=merge_decision_fn,
        merge_decision_config=merge_decision_config,
        decide_merge_fn=decide_world_intel_merge,
    )


def execute_world_intelligence_build(
    db_path: str,
    *,
    since_hours: int = DEFAULT_SINCE_HOURS,
    now=None,
    raw_items: list[dict[str, Any]] | None = None,
    classify_fn=None,
    importance_fn=None,
    merge_decision_fn=None,
) -> dict[str, Any]:
    if raw_items:
        from services.app.world_intelligence_ingest import record_world_intel_raw_items

        record_world_intel_raw_items(
            db_path,
            run_id=f"wi-inline-raw:{format_dt(now)}",
            source_name="inline",
            items=list(raw_items or []),
            batch_id="inline",
            query_text="inline",
            status="ok",
        )
    processor_report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=since_hours,
        now=now,
        classify_fn=classify_fn,
        importance_fn=importance_fn,
        merge_decision_fn=merge_decision_fn,
    )
    from services.app.world_intelligence_bundle import build_world_intelligence_bundle_from_db

    bundle = build_world_intelligence_bundle_from_db(db_path, since_hours=since_hours, now=now)
    bundle["status"] = "ok"
    bundle["run_id"] = processor_report["run_id"]
    bundle["raw_item_count"] = processor_report["window_raw_item_count"]
    bundle["processor_report"] = processor_report
    return bundle


def execute_world_intelligence_processing_pass(
    db_path: str,
    *,
    since_hours: int = DEFAULT_SINCE_HOURS,
    now=None,
    classify_fn=None,
    importance_fn=None,
    merge_decision_fn=None,
    story_limit: int | None = None,
) -> dict[str, Any]:
    total_started_at = time.perf_counter()
    timings_ms: dict[str, int] = {}
    init_world_intelligence_tables(db_path)
    window_start, window_end = compute_window(since_hours=since_hours, now=now)
    run_id = f"wi-process:{window_end}"
    processor_mode = "queue_first"
    selected_raw_items: list[dict[str, Any]] = []
    source_health = "unknown"
    processed_story_count = 0
    review_queue: list[dict[str, Any]] = []
    processed_events: list[dict[str, Any]] = []
    claimed_story_keys: list[str] = []
    candidate_recall_samples: list[dict[str, Any]] = []
    link_stats = {
        "candidate_recall_count": 0,
        "alias_story_hit_count": 0,
        "alias_title_hit_count": 0,
        "new_thread_count": 0,
        "linked_update_count": 0,
        "link_review_count": 0,
        "merge_fast_path_new_thread_count": 0,
        "merge_fast_path_link_count": 0,
    }
    frontdoor_event_count = 0
    phase = "startup"
    soft_deadline_hit = False
    deferred_story_count = 0
    soft_deadline_seconds = _resolve_processing_soft_deadline_seconds()
    soft_deadline_phase = ""
    story_step_timings_ms: dict[str, dict[str, int]] = {}

    def _persist_processing_checkpoint(
        *,
        phase_name: str,
        current_story_key: str = "",
        current_story_index: int = 0,
    ) -> None:
        checkpoint_summary = {
            "phase": phase_name,
            "processor_mode": processor_mode,
            "claimed_story_count": len(claimed_story_keys),
            "processed_story_count": int(processed_story_count),
            "processed_event_count": len(processed_events),
            "review_count": len(review_queue),
            "pending_raw_count": int(count_world_intel_pending_raw_items(db_path)),
            "window_raw_item_count": len(selected_raw_items),
            "frontdoor_event_count": int(frontdoor_event_count),
            "candidate_recall_count": int(link_stats["candidate_recall_count"]),
            "alias_story_hit_count": int(link_stats["alias_story_hit_count"]),
            "alias_title_hit_count": int(link_stats["alias_title_hit_count"]),
            "new_thread_count": int(link_stats["new_thread_count"]),
            "linked_update_count": int(link_stats["linked_update_count"]),
            "link_review_count": int(link_stats["link_review_count"]),
            "merge_fast_path_new_thread_count": int(link_stats["merge_fast_path_new_thread_count"]),
            "merge_fast_path_link_count": int(link_stats["merge_fast_path_link_count"]),
            "candidate_recall_samples": list(candidate_recall_samples[:8]),
            "timings_ms": dict(timings_ms),
            "soft_deadline_hit": bool(soft_deadline_hit),
            "deferred_story_count": int(deferred_story_count),
        }
        if story_step_timings_ms:
            checkpoint_summary["story_step_timings_ms"] = {
                stage_name: dict(stage_timings)
                for stage_name, stage_timings in story_step_timings_ms.items()
            }
        if soft_deadline_seconds is not None:
            checkpoint_summary["soft_deadline_seconds"] = int(soft_deadline_seconds)
        if soft_deadline_phase:
            checkpoint_summary["soft_deadline_phase"] = soft_deadline_phase
        if current_story_key:
            checkpoint_summary["current_story_key"] = current_story_key
            checkpoint_summary["current_story_index"] = int(current_story_index)
        persist_world_intel_processing_run(
            db_path,
            run_id=run_id,
            window_start=window_start,
            window_end=window_end,
            raw_item_count=len(selected_raw_items),
            event_count=int(frontdoor_event_count),
            review_count=len(review_queue),
            source_health=source_health,
            status="running",
            summary=checkpoint_summary,
        )

    _persist_processing_checkpoint(phase_name=phase)
    stage_started_at = time.perf_counter()
    repair_report = repair_existing_world_intel_localization_gaps(
        db_path,
        run_id=f"wi-localization-repair:{window_end}",
        now=window_end,
    )
    timings_ms["localization_repair"] = _elapsed_ms(stage_started_at)
    phase = "localization_repair"
    _persist_processing_checkpoint(phase_name=phase)

    stage_started_at = time.perf_counter()
    localization_retry_report = process_due_world_intel_localization_tasks(
        db_path,
        run_id=f"wi-localization-retry:{window_end}",
        now=window_end,
    )
    timings_ms["localization_retry"] = _elapsed_ms(stage_started_at)
    phase = "localization_retry"
    _persist_processing_checkpoint(phase_name=phase)

    stage_started_at = time.perf_counter()
    reclaimed_claims = requeue_stale_world_intel_claims(db_path, now=now)
    selected_raw_items = list_world_intel_raw_items(db_path, window_start=window_start, window_end=window_end)
    from services.app.intelligence.build_events import _detect_source_health

    source_health = _detect_source_health(selected_raw_items)
    timings_ms["requeue_and_scan"] = _elapsed_ms(stage_started_at)
    phase = "requeue_and_scan"
    _persist_processing_checkpoint(phase_name=phase)

    retry_scheduled_count = 0
    retry_exhausted_count = 0
    llm_stage_timeout_count = 0
    merge_cloud_retry_scheduled_count = 0
    merge_cloud_timeout_count = 0
    stage_budgets = _resolve_processing_stage_budgets(
        classify_fn=classify_fn,
        importance_fn=importance_fn,
    )
    classification_story_budget = stage_budgets["classification_story_budget"]
    importance_story_budget = stage_budgets["importance_story_budget"]
    merge_story_budget = stage_budgets["merge_story_budget"]
    inference_event_budget = classification_story_budget

    if story_limit:
        selected_story_limit = max(1, int(story_limit))
    else:
        env_story_limit = _resolve_story_limit()
        if env_story_limit is not None:
            selected_story_limit = env_story_limit
        elif inference_event_budget is not None:
            selected_story_limit = max(32, inference_event_budget * 8)
        else:
            selected_story_limit = DEFAULT_UNLIMITED_BUDGET_STORY_LIMIT
    if classification_story_budget is not None and int(classification_story_budget) <= 0:
        selected_story_limit = 0

    claimable_story_keys: list[str] = []
    if selected_story_limit > 0:
        claimable_story_keys = list_claimable_world_intel_story_keys(
            db_path,
            limit=selected_story_limit,
            processor_run_id=run_id,
            window_start=window_start,
            window_end=window_end,
            now=window_end,
            max_process_attempts=DEFAULT_MAX_PROCESS_ATTEMPTS,
        )
    effective_merge_decision_fn = merge_decision_fn
    queued_localization_count = 0
    preview_story_contexts: list[dict[str, Any]] = []

    stage_started_at = time.perf_counter()
    for story_key in claimable_story_keys:
        story_raw_items = list_world_intel_story_raw_items(
            db_path,
            story_key=story_key,
            window_start=window_start,
            window_end=window_end,
        )
        candidate_groups = merge_candidate_items(build_candidate_items(story_raw_items))
        merged_groups = [
            group
            for group in candidate_groups
            if str(group.get("story_key") or "") == story_key
        ]
        if not merged_groups and candidate_groups:
            merged_groups = [dict(group) for group in candidate_groups]
        if not merged_groups:
            continue
        for group in merged_groups:
            effective_story_key = str(group.get("story_key") or story_key)
            group_sources = {
                canonical_url(source.get("url"))
                for source in list(group.get("sources") or [])
                if canonical_url(source.get("url"))
            }
            group_raw_items = [
                dict(item)
                for item in story_raw_items
                if canonical_url(item.get("url")) in group_sources
            ]
            if not group_raw_items:
                group_raw_items = [dict(item) for item in story_raw_items]
            preview_story_contexts.append(
                {
                    "story_key": effective_story_key,
                    "group": dict(group),
                    "claimed_story_key": story_key,
                    "raw_items": group_raw_items,
                }
            )

    if classification_story_budget is not None:
        if int(classification_story_budget) <= 0:
            story_contexts: list[dict[str, Any]] = []
        else:
            story_contexts = pack_world_intel_story_contexts_by_budget(
                preview_story_contexts,
                max_story_budget=max(1, int(classification_story_budget)),
                max_context_budget=_resolve_context_budget(),
            )
    else:
        story_contexts = list(preview_story_contexts)

    selected_claim_story_keys: list[str] = []
    for story_context in story_contexts:
        claimed_story_key = str(story_context.get("claimed_story_key") or "")
        if claimed_story_key and claimed_story_key not in selected_claim_story_keys:
            selected_claim_story_keys.append(claimed_story_key)
    claimed_story_keys = claim_specific_world_intel_story_keys(
        db_path,
        story_keys=selected_claim_story_keys,
        processor_run_id=run_id,
        now=window_end,
        max_process_attempts=DEFAULT_MAX_PROCESS_ATTEMPTS,
    )
    claimed_story_key_set = set(claimed_story_keys)
    story_contexts = [
        dict(story_context)
        for story_context in story_contexts
        if str(story_context.get("claimed_story_key") or "") in claimed_story_key_set
    ]
    claimed_story_keys_with_context = {
        str(story_context.get("claimed_story_key") or "")
        for story_context in story_contexts
        if str(story_context.get("claimed_story_key") or "")
    }
    for story_key in claimed_story_key_set - claimed_story_keys_with_context:
        mark_world_intel_story_processed(db_path, story_key=story_key, processor_run_id=run_id)
    timings_ms["claim_and_pack"] = _elapsed_ms(stage_started_at)
    phase = "claim_and_pack"
    _persist_processing_checkpoint(phase_name=phase)

    precomputed_classifications: dict[str, dict[str, Any]] = {}
    precomputed_importance: dict[str, dict[str, Any]] = {}
    classification_stats = {"attempted_count": 0, "succeeded_count": 0, "failed_count": 0}
    importance_stats = {"attempted_count": 0, "succeeded_count": 0, "failed_count": 0}
    governance_memory: list[dict[str, Any]] = []
    try:
        governance_memory = load_world_intel_governance_memory_context(db_path, limit=8)
    except Exception:
        logger.debug("Failed to load governance memory for feedback loop, skipping")

    stage_started_at = time.perf_counter()
    if classify_fn is None:
        precomputed_classifications, classification_stats = _prepare_default_classification_map(
            story_contexts=story_contexts,
            classification_story_budget=classification_story_budget,
            governance_memory=governance_memory,
        )
    timings_ms["classification_prep"] = _elapsed_ms(stage_started_at)
    phase = "classification_prep"
    _persist_processing_checkpoint(phase_name=phase)

    stage_started_at = time.perf_counter()
    if classify_fn is None and importance_fn is None:
        precomputed_importance, importance_stats = _prepare_default_importance_map(
            story_contexts=story_contexts,
            classifications_by_story=precomputed_classifications,
            importance_story_budget=importance_story_budget,
        )
    timings_ms["importance_prep"] = _elapsed_ms(stage_started_at)
    phase = "importance_prep"
    _persist_processing_checkpoint(phase_name=phase)

    merge_budget_remaining = None if merge_story_budget is None else max(0, int(merge_story_budget))
    merge_cloud_used_count = 0
    merge_cloud_circuit_open_error_kind: str | None = _resolve_recent_merge_cloud_circuit(
        db_path,
        now=window_end,
    )
    if merge_cloud_circuit_open_error_kind:
        logger.warning(
            "world_intel_merge_cloud_circuit_restored error_kind=%s run_id=%s",
            merge_cloud_circuit_open_error_kind,
            run_id,
        )

    stage_started_at = time.perf_counter()
    for story_index, story_context in enumerate(story_contexts, start=1):
        story_key = str(story_context.get("story_key") or "")
        claimed_story_key = str(story_context.get("claimed_story_key") or story_key)
        if _soft_deadline_reached(
            total_started_at=total_started_at,
            soft_deadline_seconds=soft_deadline_seconds,
        ):
            deferred_story_count = _release_deferred_story_claims(
                db_path,
                story_contexts=story_contexts[story_index - 1 :],
                processor_run_id=run_id,
                now=window_end,
            )
            soft_deadline_hit = True
            phase = "soft_deadline"
            _persist_processing_checkpoint(
                phase_name=phase,
                current_story_key=claimed_story_key,
                current_story_index=story_index,
            )
            break

        story_raw_items = [dict(item) for item in list(story_context.get("raw_items") or [])]
        phase = "story_process"
        _persist_processing_checkpoint(
            phase_name=phase,
            current_story_key=claimed_story_key,
            current_story_index=story_index,
        )
        events: list[dict[str, Any]] = []
        story_review_queue: list[dict[str, Any]] = []
        story_localization_queue: list[dict[str, Any]] = []
        final_event_id = ""
        current_merge_event: dict[str, Any] | None = None
        current_merge_candidates: list[dict[str, Any]] = []

        try:
            merged_groups = [dict(story_context.get("group") or {})]
            precomputed_classification = dict(precomputed_classifications.get(story_key) or {})
            if classify_fn is None and not _classification_ready_for_frontdoor(precomputed_classification):
                failure = mark_world_intel_story_failed(
                    db_path,
                    story_key=claimed_story_key,
                    processor_run_id=run_id,
                    error_message="classification_not_ready",
                    error_kind="classification_timeout",
                    retry_after_seconds=resolve_world_intel_retry_after_seconds(
                        error_kind="classification_timeout",
                        stage="classification",
                    ),
                    max_process_attempts=DEFAULT_MAX_PROCESS_ATTEMPTS,
                    now=window_end,
                )
                retry_scheduled_count += int(failure.get("status") == "failed")
                retry_exhausted_count += int(failure.get("status") == "dead_letter")
                llm_stage_timeout_count += 1
                continue

            story_classify_fn = classify_fn
            if story_key in precomputed_classifications:
                story_classification = dict(precomputed_classifications[story_key])

                def story_classify_fn(_item, payload=story_classification):
                    return dict(payload)

            story_importance_fn = importance_fn
            if story_key in precomputed_importance:
                story_importance = dict(precomputed_importance[story_key])

                def story_importance_fn(_item, payload=story_importance):
                    return dict(payload)

            story_inference_budget = inference_event_budget
            if story_key in precomputed_classifications and (importance_fn is not None or story_key in precomputed_importance):
                story_inference_budget = 0
            elif inference_event_budget is not None:
                story_inference_budget = 1 if processed_story_count < inference_event_budget else 0

            story_build_diagnostics: dict[str, Any] = {}
            with _processing_soft_deadline_guard(
                total_started_at=total_started_at,
                soft_deadline_seconds=soft_deadline_seconds,
                phase_name="build_world_intel_events",
            ):
                events, story_review_queue, story_localization_queue = build_world_intel_events(
                    merged_groups[:1],
                    classify_fn=story_classify_fn,
                    importance_fn=story_importance_fn,
                    previous_events=[],
                    window_start=window_start,
                    window_end=window_end,
                    inference_event_budget=story_inference_budget,
                    diagnostics=story_build_diagnostics,
                    deadline_guard_factory=lambda stage_name: _processing_soft_deadline_guard(
                        total_started_at=total_started_at,
                        soft_deadline_seconds=soft_deadline_seconds,
                        phase_name=f"build_world_intel_events:{stage_name}",
                    ),
                )
            _merge_story_step_timings(
                story_step_timings_ms,
                "build_world_intel_events",
                story_build_diagnostics.get("timings_ms"),
            )
            persist_world_intel_localization_tasks(
                db_path,
                run_id=run_id,
                localization_queue=story_localization_queue,
            )
            queued_localization_count += len(story_localization_queue)

            for event in events:
                current_merge_event = event
                current_merge_candidates = []
                candidates = limit_merge_candidates_for_llm(
                    retrieve_merge_candidates(
                        db_path,
                        event=event,
                        window_end=window_end,
                    )
                )
                current_merge_candidates = candidates
                if candidates:
                    link_stats["candidate_recall_count"] += 1
                if any(bool(item.get("alias_story_hit")) for item in candidates):
                    link_stats["alias_story_hit_count"] += 1
                if any(bool(item.get("alias_title_hit")) for item in candidates):
                    link_stats["alias_title_hit_count"] += 1
                if _needs_thread_link_review(candidates):
                    link_stats["link_review_count"] += 1

                merge_decision = None
                merge_decision_config = None
                if effective_merge_decision_fn is not None:
                    if merge_budget_remaining is not None and merge_budget_remaining <= 0:
                        merge_decision_config = {"disable_cloud": True}
                    if merge_cloud_circuit_open_error_kind:
                        merge_decision_config = dict(merge_decision_config or {})
                        merge_decision_config["disable_cloud"] = True
                        merge_decision_config["fail_closed_on_cloud_required"] = True
                        merge_decision_config["cloud_unavailable_error_kind"] = str(merge_cloud_circuit_open_error_kind)
                    merge_cloud_timeout_seconds = _resolve_merge_cloud_timeout_seconds(
                        total_started_at=total_started_at,
                        soft_deadline_seconds=soft_deadline_seconds,
                    )
                    if merge_cloud_timeout_seconds is not None:
                        merge_decision_config = dict(merge_decision_config or {})
                        merge_decision_config["cloud_timeout_seconds"] = float(merge_cloud_timeout_seconds)

                try:
                    with _processing_soft_deadline_guard(
                        total_started_at=total_started_at,
                        soft_deadline_seconds=soft_deadline_seconds,
                        phase_name="decide_world_intel_merge",
                    ):
                        merge_decision = _resolve_online_merge_decision(
                            event,
                            candidates=candidates,
                            merge_decision_fn=effective_merge_decision_fn,
                            merge_decision_config=merge_decision_config,
                        )
                except Exception as merge_exc:  # noqa: BLE001
                    merge_error_kind = classify_world_intel_error_kind(merge_exc, stage="merge")
                    if merge_error_kind in MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS:
                        merge_decision = _build_governance_fallback_merge_decision(
                            {},
                            reason="cloud_merge_fallback",
                            cloud_error_kind=merge_error_kind,
                            attempted_cloud=True,
                        )
                    else:
                        raise

                if str(merge_decision.get("decision") or "new_thread") == "new_thread":
                    link_stats["merge_fast_path_new_thread_count"] += 1
                else:
                    link_stats["merge_fast_path_link_count"] += 1
                merge_cloud_error_kind = str(merge_decision.get("cloud_error_kind") or "")
                attempted_cloud = bool(merge_decision.get("attempted_cloud"))
                if merge_cloud_error_kind:
                    if attempted_cloud:
                        llm_stage_timeout_count += int(
                            merge_cloud_error_kind.endswith("_timeout") or merge_cloud_error_kind == "timeout"
                        )
                        merge_cloud_timeout_count += int(
                            merge_cloud_error_kind in {"merge_timeout", "timeout"}
                        )
                    if (
                        merge_cloud_error_kind in {"merge_timeout", "rate_limit", "timeout"}
                        and merge_cloud_circuit_open_error_kind is None
                    ):
                        merge_cloud_circuit_open_error_kind = merge_cloud_error_kind
                        logger.warning(
                            "world_intel_merge_cloud_circuit_opened error_kind=%s run_id=%s",
                            merge_cloud_error_kind,
                            run_id,
                        )
                if bool(merge_decision.get("queue_for_cloud_retry")) or (
                    bool(merge_cloud_error_kind)
                    and merge_cloud_error_kind not in MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS
                ):
                    payload = _requeue_story_for_merge_cloud_retry(
                        db_path,
                        story_key=claimed_story_key,
                        processor_run_id=run_id,
                        error_kind=merge_cloud_error_kind or "merge_timeout",
                        now=window_end,
                    )
                    retry_scheduled_count += int(bool(payload.get("released")))
                    merge_cloud_retry_scheduled_count += int(bool(payload.get("released")))
                    logger.warning(
                        "world_intel_story_requeued_for_merge_cloud story_key=%s error_kind=%s next_retry_at=%s",
                        claimed_story_key,
                        merge_cloud_error_kind or "merge_timeout",
                        str(payload.get("next_retry_at") or ""),
                    )
                    continue
                if bool(merge_decision.get("used_cloud")):
                    merge_cloud_used_count += 1
                    if merge_budget_remaining is not None and merge_budget_remaining > 0:
                        merge_budget_remaining -= 1

                if str(merge_decision.get("decision") or "new_thread") == "new_thread":
                    link_stats["new_thread_count"] += 1
                else:
                    link_stats["linked_update_count"] += 1
                if candidates and len(candidate_recall_samples) < 8:
                    candidate_recall_samples.append(
                        _build_candidate_recall_sample(
                            event=event,
                            merge_decision=merge_decision,
                            candidates=candidates,
                        )
                    )

                target_event_id = str(merge_decision.get("target_event_id") or "")
                existing_event = load_world_intel_event_by_id(db_path, event_id=target_event_id) if target_event_id else None
                projection_event, event_update = _apply_merge_decision(
                    event,
                    existing_event=existing_event,
                    decision=merge_decision,
                    window_end=window_end,
                )
                projection_event["governance_state"] = "provisional"
                projection_event["merged_into_event_id"] = str(projection_event.get("merged_into_event_id") or "")
                upsert_world_intel_event(
                    db_path,
                    run_id=run_id,
                    window_start=window_start,
                    window_end=window_end,
                    event=projection_event,
                    event_update=event_update,
                )
                _enqueue_governance_job_best_effort(
                    db_path,
                    story_key=claimed_story_key,
                    event_id=str(projection_event.get("event_id") or ""),
                    event=event,
                    candidates=candidates,
                    reason=_resolve_post_merge_governance_reason(merge_decision),
                    now=window_end,
                )
                final_event_id = str(projection_event.get("event_id") or final_event_id)
                processed_events.append(projection_event)
                try:
                    extract_and_link_entities(
                        db_path,
                        event_id=str(projection_event.get("event_id") or ""),
                        title_cn=str(projection_event.get("title_cn") or ""),
                        summary_cn=str(projection_event.get("summary_cn") or ""),
                    )
                except Exception:
                    logger.debug("entity extraction failed for %s", projection_event.get("event_id"), exc_info=True)

            review_queue.extend(story_review_queue)
            persist_world_intel_review_samples(db_path, run_id=run_id, review_queue=story_review_queue)
            mark_world_intel_story_processed(db_path, story_key=claimed_story_key, processor_run_id=run_id)
            if events:
                try:
                    mark_consumed_freshrss_items_read(
                        db_path,
                        raw_items=story_raw_items,
                        event_id=final_event_id or str(events[0].get("event_id") or ""),
                        processor_run_id=run_id,
                        now=window_end,
                    )
                except Exception:
                    logger.warning(
                        "world_intel_freshrss_readback_unexpected_failure story_key=%s",
                        story_key,
                        exc_info=True,
                    )
            processed_story_count += 1

        except WorldIntelSoftDeadlineReached as exc:
            _merge_story_step_timings(
                story_step_timings_ms,
                "build_world_intel_events",
                story_build_diagnostics.get("timings_ms") if "story_build_diagnostics" in locals() else None,
            )
            soft_deadline_hit = True
            soft_deadline_phase = str(exc.phase_name or "story_process")
            deferred_story_count = _release_deferred_story_claims(
                db_path,
                story_contexts=story_contexts[story_index - 1 :],
                processor_run_id=run_id,
                now=window_end,
            )
            phase = "soft_deadline"
            _persist_processing_checkpoint(
                phase_name=phase,
                current_story_key=claimed_story_key,
                current_story_index=story_index,
            )
            break

        except Exception as exc:  # noqa: BLE001
            error_kind = classify_world_intel_error_kind(exc, stage="merge")
            if error_kind in MERGE_GOVERNANCE_FALLBACK_ERROR_KINDS and current_merge_event:
                llm_stage_timeout_count += int(str(error_kind).endswith("_timeout") or error_kind == "timeout")
                merge_cloud_timeout_count += int(error_kind in {"merge_timeout", "timeout"})
                if merge_cloud_circuit_open_error_kind is None:
                    merge_cloud_circuit_open_error_kind = str(error_kind)
                    logger.warning(
                        "world_intel_merge_cloud_circuit_opened error_kind=%s run_id=%s",
                        error_kind,
                        run_id,
                    )
                merge_decision = _build_governance_fallback_merge_decision(
                    {},
                    reason="cloud_merge_fallback",
                    cloud_error_kind=error_kind,
                    attempted_cloud=True,
                )
                link_stats["merge_fast_path_new_thread_count"] += 1
                link_stats["new_thread_count"] += 1
                projection_event, event_update = _apply_merge_decision(
                    current_merge_event,
                    existing_event=None,
                    decision=merge_decision,
                    window_end=window_end,
                )
                projection_event["governance_state"] = "provisional"
                projection_event["merged_into_event_id"] = str(projection_event.get("merged_into_event_id") or "")
                upsert_world_intel_event(
                    db_path,
                    run_id=run_id,
                    window_start=window_start,
                    window_end=window_end,
                    event=projection_event,
                    event_update=event_update,
                )
                _enqueue_governance_job_best_effort(
                    db_path,
                    story_key=claimed_story_key,
                    event_id=str(projection_event.get("event_id") or ""),
                    event=current_merge_event,
                    candidates=current_merge_candidates,
                    reason=_resolve_post_merge_governance_reason(merge_decision),
                    now=window_end,
                )
                final_event_id = str(projection_event.get("event_id") or final_event_id)
                processed_events.append(projection_event)
                try:
                    extract_and_link_entities(
                        db_path,
                        event_id=str(projection_event.get("event_id") or ""),
                        title_cn=str(projection_event.get("title_cn") or ""),
                        summary_cn=str(projection_event.get("summary_cn") or ""),
                    )
                except Exception:
                    logger.debug("entity extraction failed for %s", projection_event.get("event_id"), exc_info=True)
                review_queue.extend(story_review_queue)
                persist_world_intel_review_samples(db_path, run_id=run_id, review_queue=story_review_queue)
                mark_world_intel_story_processed(db_path, story_key=claimed_story_key, processor_run_id=run_id)
                if events:
                    try:
                        mark_consumed_freshrss_items_read(
                            db_path,
                            raw_items=story_raw_items,
                            event_id=final_event_id or str(events[0].get("event_id") or ""),
                            processor_run_id=run_id,
                            now=window_end,
                        )
                    except Exception:
                        logger.warning(
                            "world_intel_freshrss_readback_unexpected_failure story_key=%s",
                            story_key,
                            exc_info=True,
                        )
                processed_story_count += 1
                continue

            failure = mark_world_intel_story_failed(
                db_path,
                story_key=claimed_story_key,
                processor_run_id=run_id,
                error_message=str(exc),
                error_kind=error_kind,
                retry_after_seconds=resolve_world_intel_retry_after_seconds(
                    error_kind=error_kind,
                    stage="merge",
                ),
                max_process_attempts=DEFAULT_MAX_PROCESS_ATTEMPTS,
                now=window_end,
            )
            retry_scheduled_count += int(failure.get("status") == "failed")
            retry_exhausted_count += int(failure.get("status") == "dead_letter")
            llm_stage_timeout_count += int(str(error_kind).endswith("_timeout") or error_kind == "timeout")
            if error_kind in {"merge_timeout", "rate_limit", "timeout"} and merge_cloud_circuit_open_error_kind is None:
                merge_cloud_circuit_open_error_kind = str(error_kind)
                logger.warning(
                    "world_intel_merge_cloud_circuit_opened error_kind=%s run_id=%s",
                    error_kind,
                    run_id,
                )
            logger.warning("world_intel_story_failed story_key=%s error=%s", story_key, exc)
            continue

    timings_ms["story_process"] = _elapsed_ms(stage_started_at)
    phase = "soft_deadline" if soft_deadline_hit else "story_process_complete"
    _persist_processing_checkpoint(phase_name=phase)
    mark_world_intel_events_outside_window_inactive(db_path, window_start=window_start)
    prune_report = prune_world_intelligence_hot_storage(db_path, now=now)
    duplicate_refresh_report: dict[str, Any] = {}
    try:
        from services.app.world_intelligence_duplicate_candidates import (
            refresh_world_intel_duplicate_candidates,
        )

        stage_started_at = time.perf_counter()
        duplicate_refresh_report = refresh_world_intel_duplicate_candidates(
            db_path,
            lookback_hours=max(int(since_hours or 0) * 2, 48),
            now=now,
        )
        timings_ms["duplicate_refresh"] = _elapsed_ms(stage_started_at)
    except Exception as exc:
        duplicate_refresh_report = {"error": str(exc)}
    from services.app.world_intelligence_bundle import build_world_intelligence_bundle_from_db

    stage_started_at = time.perf_counter()
    frontdoor = build_world_intelligence_bundle_from_db(db_path, since_hours=since_hours, now=now)
    timings_ms["frontdoor_refresh"] = _elapsed_ms(stage_started_at)
    frontdoor_summary = dict(frontdoor.get("summary") or {})
    frontdoor_event_count = int(frontdoor_summary.get("event_count") or 0)
    timings_ms["total"] = _elapsed_ms(total_started_at)
    final_status = "partial" if soft_deadline_hit else "ok"
    summary = {
        "phase": "soft_deadline" if soft_deadline_hit else "complete",
        "claimed_story_count": len(claimed_story_keys),
        "processed_story_count": processed_story_count,
        "processed_event_count": len(processed_events),
        "review_count": len(review_queue),
        "pending_raw_count": count_world_intel_pending_raw_items(db_path),
        "processor_mode": processor_mode,
        "reclaimed_claim_count": reclaimed_claims,
        "prune_report": prune_report,
        "duplicate_refresh_report": duplicate_refresh_report,
        "window_raw_item_count": len(selected_raw_items),
        "llm_story_budget": -1 if inference_event_budget is None else int(inference_event_budget),
        "llm_classification_story_budget": -1 if classification_story_budget is None else int(classification_story_budget),
        "llm_importance_story_budget": -1 if importance_story_budget is None else int(importance_story_budget),
        "llm_merge_story_budget": -1 if merge_story_budget is None else int(merge_story_budget),
        "llm_classification_attempted_count": int(classification_stats["attempted_count"]),
        "llm_classification_succeeded_count": int(classification_stats["succeeded_count"]),
        "llm_classification_failed_count": int(classification_stats["failed_count"]),
        "llm_importance_attempted_count": int(importance_stats["attempted_count"]),
        "llm_importance_succeeded_count": int(importance_stats["succeeded_count"]),
        "llm_importance_failed_count": int(importance_stats["failed_count"]),
        "llm_merge_cloud_used_count": int(merge_cloud_used_count),
        "merge_cloud_circuit_open": bool(merge_cloud_circuit_open_error_kind),
        "merge_cloud_error_kind": str(merge_cloud_circuit_open_error_kind or ""),
        "merge_cloud_timeout_count": int(merge_cloud_timeout_count),
        "merge_cloud_retry_scheduled_count": int(merge_cloud_retry_scheduled_count),
        "retry_scheduled_count": int(retry_scheduled_count),
        "retry_exhausted_count": int(retry_exhausted_count),
        "llm_stage_timeout_count": int(llm_stage_timeout_count),
        "frontdoor_event_count": int(frontdoor_event_count),
        "frontdoor_unread_count": int(frontdoor_summary.get("unread_count") or 0),
        "active_unread_count": int(frontdoor_summary.get("active_unread_count") or 0),
        "frontdoor_incremental_count": int(frontdoor_summary.get("incremental_count") or 0),
        "frontdoor_continuing_count": int(frontdoor_summary.get("continuing_count") or 0),
        "localization_tasks_queued_count": int(queued_localization_count),
        "localization_retry_resolved_count": int(localization_retry_report.get("resolved") or 0),
        "localization_retry_failed_count": int(localization_retry_report.get("failed") or 0),
        "localization_retry_dead_letter_count": int(localization_retry_report.get("dead_letter") or 0),
        "localization_backfill_repaired_count": int(repair_report.get("repaired") or 0),
        "localization_backfill_queued_count": int(repair_report.get("queued") or 0),
        "candidate_recall_count": int(link_stats["candidate_recall_count"]),
        "alias_story_hit_count": int(link_stats["alias_story_hit_count"]),
        "alias_title_hit_count": int(link_stats["alias_title_hit_count"]),
        "new_thread_count": int(link_stats["new_thread_count"]),
        "linked_update_count": int(link_stats["linked_update_count"]),
        "link_review_count": int(link_stats["link_review_count"]),
        "merge_fast_path_new_thread_count": int(link_stats["merge_fast_path_new_thread_count"]),
        "merge_fast_path_link_count": int(link_stats["merge_fast_path_link_count"]),
        "candidate_recall_samples": list(candidate_recall_samples[:8]),
        "soft_deadline_hit": bool(soft_deadline_hit),
        "deferred_story_count": int(deferred_story_count),
        "timings_ms": timings_ms,
        "events": processed_events,
    }
    if story_step_timings_ms:
        summary["story_step_timings_ms"] = {
            stage_name: dict(stage_timings)
            for stage_name, stage_timings in story_step_timings_ms.items()
        }
    if soft_deadline_seconds is not None:
        summary["soft_deadline_seconds"] = int(soft_deadline_seconds)
    if soft_deadline_phase:
        summary["soft_deadline_phase"] = soft_deadline_phase
    summary.update(
        _build_llm_health_summary(
            classification_stats=classification_stats,
            importance_stats=importance_stats,
        )
    )
    persist_world_intel_processing_run(
        db_path,
        run_id=run_id,
        window_start=window_start,
        window_end=window_end,
        raw_item_count=len(selected_raw_items),
        event_count=int(frontdoor_event_count),
        review_count=len(review_queue),
        source_health=source_health,
        status=final_status,
        summary=summary,
    )
    summary["status"] = final_status
    summary["run_id"] = run_id
    return summary
