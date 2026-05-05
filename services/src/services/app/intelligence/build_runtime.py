"""World intelligence runtime and budget helpers."""

from __future__ import annotations

import os
from typing import Any

from services.app.intelligence.config import (
    DEFAULT_BACKLOG_PENDING_RAW_THRESHOLD,
    DEFAULT_BACKLOG_STORY_LIMIT,
    DEFAULT_CONTEXT_BUDGET,
    DEFAULT_MODEL_INFERENCE_EVENT_BUDGET,
    DEFAULT_REMOTE_BACKLOG_STORY_LIMIT,
    DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET,
    DEFAULT_REMOTE_STORY_LIMIT,
)
from services.app.intelligence.inference import (
    _looks_like_local_openai_base,
    resolve_world_intel_retry_after_seconds,
)
from services.app.intelligence.ingest import release_world_intel_story_claim


def _resolve_backlog_pending_raw_threshold() -> int:
    raw = str(os.getenv("WORLD_INTEL_BACKLOG_PENDING_RAW_THRESHOLD", "") or "").strip()
    if not raw:
        return DEFAULT_BACKLOG_PENDING_RAW_THRESHOLD
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_BACKLOG_PENDING_RAW_THRESHOLD
    return max(1, value)


def _resolve_backlog_story_limit() -> int:
    raw = str(os.getenv("WORLD_INTEL_BACKLOG_STORY_LIMIT", "") or "").strip()
    if not raw:
        value = DEFAULT_BACKLOG_STORY_LIMIT
    else:
        try:
            value = int(raw)
        except ValueError:
            value = DEFAULT_BACKLOG_STORY_LIMIT
    resolved = max(1, value)
    if _is_remote_cloud_processing_enabled():
        return min(resolved, DEFAULT_REMOTE_BACKLOG_STORY_LIMIT)
    return resolved


def _resolve_model_inference_budget() -> int | None:
    """Return LLM event budget per round.  ``-1`` or ``unlimited`` → ``None`` (no cap)."""
    raw = str(os.getenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "") or "").strip()
    if not raw:
        value: int | None = DEFAULT_MODEL_INFERENCE_EVENT_BUDGET
    elif raw.lower() in ("-1", "unlimited"):
        value = None
    else:
        try:
            value = int(raw)
        except ValueError:
            value = DEFAULT_MODEL_INFERENCE_EVENT_BUDGET
        else:
            value = max(0, value)
    if _is_remote_cloud_processing_enabled():
        if value is None:
            return DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET
        return min(max(0, value), DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET)
    return value


def _resolve_story_stage_budget(env_name: str, *, default_value: int | None) -> int | None:
    raw = str(os.getenv(env_name, "") or "").strip()
    if not raw:
        return default_value
    if raw.lower() in ("-1", "unlimited"):
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        return default_value


def _resolve_processing_stage_budgets(
    *,
    classify_fn,
    importance_fn,
) -> dict[str, int | None]:
    base_budget = None if (classify_fn is not None or importance_fn is not None) else _resolve_model_inference_budget()
    classification_budget = None if classify_fn is not None else _resolve_story_stage_budget(
        "WORLD_INTEL_CLASSIFICATION_STORY_BUDGET",
        default_value=base_budget,
    )
    importance_budget = None if importance_fn is not None else _resolve_story_stage_budget(
        "WORLD_INTEL_IMPORTANCE_STORY_BUDGET",
        default_value=base_budget,
    )
    merge_budget = _resolve_story_stage_budget(
        "WORLD_INTEL_MERGE_STORY_BUDGET",
        default_value=base_budget,
    )
    return {
        "classification_story_budget": classification_budget,
        "importance_story_budget": importance_budget,
        "merge_story_budget": merge_budget,
    }


def _resolve_context_budget() -> int:
    raw = str(os.getenv("WORLD_INTEL_CONTEXT_BUDGET", "") or "").strip()
    if not raw:
        return DEFAULT_CONTEXT_BUDGET
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_CONTEXT_BUDGET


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


def _resolve_story_limit() -> int | None:
    """Return per-round story claim limit from ``WORLD_INTEL_STORY_LIMIT`` env var."""
    raw = str(os.getenv("WORLD_INTEL_STORY_LIMIT", "") or "").strip()
    if not raw:
        value: int | None = None
    else:
        try:
            value = int(raw)
        except ValueError:
            return None
        value = max(1, value)
    if _is_remote_cloud_processing_enabled():
        if value is None:
            return DEFAULT_REMOTE_STORY_LIMIT
        return min(value, DEFAULT_REMOTE_STORY_LIMIT)
    return value


def _is_remote_cloud_processing_enabled() -> bool:
    disable_cloud = str(os.getenv("WORLD_INTEL_DISABLE_CLOUD", "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if disable_cloud:
        return False
    base_url = (
        str(os.getenv("WORLD_INTEL_CLOUD_BASE_URL", "") or "").strip()
        or str(os.getenv("QWEN_BASE_URL", "") or "").strip()
    )
    if not base_url:
        return False
    return not _looks_like_local_openai_base(base_url)
