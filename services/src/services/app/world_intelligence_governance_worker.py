"""Async worker for world intelligence governance jobs."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
from typing import Any

from services.app.llm_runtime_config import resolve_llm_runtime
from services.app.intelligence.inference import (
    _call_ollama_chat_json,
    _call_openai_json,
    _load_world_intelligence_inference_config,
    _looks_like_local_openai_base,
)
from services.app.world_intelligence_governance_queue import (
    claim_world_intel_governance_jobs,
    complete_world_intel_governance_job,
    fail_world_intel_governance_job,
)
from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_governance_memory import (
    distill_world_intel_governance_memory,
    load_world_intel_governance_memory_context,
)
from services.app.world_intelligence_governance_suggestions import (
    LLM_ADVISOR_FROZEN_STATUSES,
    LLM_GENERATOR_DEFAULT,
    build_llm_advisor_input_payload,
    compute_llm_advisor_input_hash,
    find_existing_advisor_suggestion,
    generate_baseline_duplicate_suggestions,
    generate_llm_duplicate_suggestion,
)
from services.app.world_intelligence_duplicate_candidates import (
    list_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_ingest import connect_world_intelligence_db
from services.app.world_intelligence_ingest import (
    WORLD_INTEL_SCHEMA_NAME,
    WORLD_INTEL_SCHEMA_VERSION,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_models import format_dt
from services.sqlite_runtime import observe_sqlite_operation

logger = logging.getLogger(__name__)

PHASE1_ALLOWED_ACTION_TYPES = {
    "merge",
    "relink_as_increment",
    "reclassify",
    "canonical_title_fix",
    "noop",
}

ActionApplier = Callable[..., dict[str, Any]]
LLMRunner = Callable[[dict[str, Any]], dict[str, Any]]

_GOVERNANCE_SCHEMA_REQUIRED_TABLES = (
    "world_intel_events",
    "world_intel_governance_jobs",
    "world_intel_duplicate_candidates",
    "world_intel_governance_suggestions",
)


def _trunc_reason(raw: str, max_len: int = 80) -> str:
    """截断并规范化 dead_letter 原因以便归类统计。"""
    text = str(raw or "").strip()
    if not text:
        return "unknown"
    # 去掉具体 event_id / job_id 等变化部分，只保留错误类型
    for prefix in ("llm_runner_error:", "action_applier_error:", "contract_error:"):
        if text.startswith(prefix):
            return text[:max_len]
    return text[:max_len]


def _ensure_world_intelligence_governance_schema_initialized(db_path: str) -> None:
    if _world_intelligence_governance_schema_ready(db_path):
        return
    init_world_intelligence_tables(db_path)


def _world_intelligence_governance_schema_ready(db_path: str) -> bool:
    path = Path(db_path).expanduser()
    if not path.exists():
        return False
    placeholders = ",".join("?" for _ in _GOVERNANCE_SCHEMA_REQUIRED_TABLES)
    try:
        with connect_world_intelligence_db(path, read_only=True) as conn:
            version_row = conn.execute(
                "SELECT version FROM schema_versions WHERE schema_name = ?",
                (WORLD_INTEL_SCHEMA_NAME,),
            ).fetchone()
            if version_row is None:
                return False
            if int(version_row[0] or 0) != int(WORLD_INTEL_SCHEMA_VERSION):
                return False
            rows = conn.execute(
                f"""
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name IN ({placeholders})
                """,
                tuple(_GOVERNANCE_SCHEMA_REQUIRED_TABLES),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "unable to open database file" in message or "no such table" in message:
            return False
        raise
    return {str(row[0]) for row in rows} >= set(_GOVERNANCE_SCHEMA_REQUIRED_TABLES)


def run_world_intel_governance_worker(
    db_path: str,
    *,
    limit: int = 10,
    llm_runner: LLMRunner | None = None,
    action_applier: ActionApplier | None = None,
    worker_name: str = "world-intel-governance-worker",
    retry_after_seconds: int = 180,
    max_attempts: int = 5,
    now: str | None = None,
    duplicate_advisor_enabled: bool | None = None,
    duplicate_advisor_callable: DuplicateAdvisorCallable | None = None,
    duplicate_advisor_limit: int | None = None,
    duplicate_advisor_baseline_enabled: bool = True,
) -> dict[str, Any]:
    """Consume event-governance jobs and apply allowed phase-1 actions.

    After job processing this also runs the suggestion-only duplicate advisor
    stage (deterministic baseline always; LLM advisor only when enabled). The
    advisor never executes any action — it only writes
    `world_intel_governance_suggestions` rows for human review."""
    _ensure_world_intelligence_governance_schema_initialized(db_path)
    timestamp = format_dt(now)
    selected_runner = llm_runner or (lambda payload: default_world_intel_governance_llm_runner(db_path, payload))
    selected_applier = action_applier or default_world_intel_governance_action_applier
    report = {
        "claimed_count": 0,
        "applied_count": 0,
        "settled_not_applied_count": 0,
        "noop_count": 0,
        "failed_count": 0,
        "unsupported_count": 0,
        "retry_scheduled_count": 0,
        "dead_letter_count": 0,
        "memory_written": 0,
        "dead_letter_reason_topk": {},
        "relink_as_increment_count": 0,
    }
    dead_letter_reasons: dict[str, int] = {}
    jobs = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name=worker_name,
        limit=max(int(limit or 0), 1),
        now=timestamp,
    )
    report["claimed_count"] = len(jobs)
    for job in jobs:
        job_id = str(job.get("job_id") or "")
        try:
            suggestion = dict(selected_runner(build_world_intel_governance_payload(db_path, job=job)) or {})
        except Exception as exc:
            failure = fail_world_intel_governance_job(
                db_path,
                job_id=job_id,
                last_error=f"llm_runner_error:{exc}",
                retry_after_seconds=retry_after_seconds,
                max_attempts=max_attempts,
                now=timestamp,
            )
            report["failed_count"] += 1
            if str(failure.get("status") or "") == "dead_letter":
                report["dead_letter_count"] += 1
                reason = f"llm_runner_error:{_trunc_reason(str(exc))}"
                dead_letter_reasons[reason] = dead_letter_reasons.get(reason, 0) + 1
            else:
                report["retry_scheduled_count"] += 1
            continue

        action_type = normalize_governance_action_type(suggestion.get("action_type"))
        if action_type not in PHASE1_ALLOWED_ACTION_TYPES:
            report["failed_count"] += 1
            report["unsupported_count"] += 1
            complete_world_intel_governance_job(
                db_path,
                job_id=job_id,
                status="failed",
                last_error=f"unsupported_action_type:{action_type or 'unknown'}",
                now=timestamp,
            )
            continue

        try:
            apply_result = dict(
                selected_applier(
                    db_path,
                    suggestion=suggestion,
                    job=job,
                    now=timestamp,
                )
                or {}
            )
        except Exception as exc:
            apply_result = {"ok": False, "error": f"action_applier_error:{exc}"}

        if bool(apply_result.get("ok")):
            applied = bool(apply_result.get("applied", True))
            if not applied:
                report["settled_not_applied_count"] += 1
            elif action_type == "noop":
                report["noop_count"] += 1
            else:
                report["applied_count"] += 1
                if action_type == "relink_as_increment":
                    report["relink_as_increment_count"] += 1
            complete_world_intel_governance_job(
                db_path,
                job_id=job_id,
                status="done",
                last_error="" if applied else f"{action_type}_{apply_result.get('status') or 'not_applied'}",
                now=timestamp,
            )
            continue

        report["failed_count"] += 1
        failure = fail_world_intel_governance_job(
            db_path,
            job_id=job_id,
            last_error=str(apply_result.get("error") or f"{action_type}_failed"),
            retry_after_seconds=retry_after_seconds,
            max_attempts=max_attempts,
            now=timestamp,
        )
        if str(failure.get("status") or "") == "dead_letter":
            report["dead_letter_count"] += 1
            reason = str(apply_result.get("error") or f"{action_type}_failed")
            dead_letter_reasons[_trunc_reason(reason)] = dead_letter_reasons.get(_trunc_reason(reason), 0) + 1
        else:
            report["retry_scheduled_count"] += 1
    if int(report["applied_count"] or 0) > 0 or int(report["noop_count"] or 0) > 0:
        try:
            distill_report = distill_world_intel_governance_memory(db_path, now=timestamp)
            report["memory_written"] = int(distill_report.get("memory_written") or 0)
        except Exception:
            logger.warning("world_intel_governance_memory_distill_failed", exc_info=True)

    try:
        advisor_report = run_world_intel_duplicate_advisor_stage(
            db_path,
            llm_callable=duplicate_advisor_callable,
            advisor_enabled=duplicate_advisor_enabled,
            baseline_enabled=duplicate_advisor_baseline_enabled,
            advisor_limit=duplicate_advisor_limit,
            now=timestamp,
        )
    except Exception:
        logger.warning("world_intel_duplicate_advisor_stage_failed", exc_info=True)
        advisor_report = {"advisor_errors": 1}
    report["duplicate_advisor"] = advisor_report
    # 计算 dead_letter reason top-k（最多 10 条）
    if dead_letter_reasons:
        report["dead_letter_reason_topk"] = dict(
            sorted(dead_letter_reasons.items(), key=lambda x: (-x[1], x[0]))[:10]
        )
    return report


def build_world_intel_governance_payload(db_path: str, *, job: dict[str, Any]) -> dict[str, Any]:
    """Build structured payload for governance judgement."""
    payload = dict(job.get("payload") or {})
    candidate_event_ids = _extract_candidate_event_ids(payload)
    incoming_event_id = str(job.get("event_id") or payload.get("event_id") or "").strip()
    snapshots = _load_event_snapshots(
        db_path,
        event_ids=[incoming_event_id, *candidate_event_ids],
    )
    return {
        "job_id": str(job.get("job_id") or ""),
        "job_type": str(job.get("job_type") or ""),
        "story_key": str(job.get("story_key") or ""),
        "reason": str(payload.get("reason") or ""),
        "attempt_count": int(job.get("attempt_count") or 0),
        "incoming_event_id": incoming_event_id,
        "incoming_event": snapshots.get(incoming_event_id, {}) if incoming_event_id else {},
        "candidate_event_ids": candidate_event_ids,
        "candidate_events": [snapshots[event_id] for event_id in candidate_event_ids if event_id in snapshots],
        "job_payload": payload,
    }


def normalize_governance_action_type(value: Any) -> str:
    return str(value or "").strip().lower()


def default_world_intel_governance_llm_runner(db_path: str, payload: dict[str, Any]) -> dict[str, Any]:
    config = _load_world_intel_governance_llm_config()
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("cloud_model") or "").strip()
    if not base_url or not model or (not api_key and not _looks_like_local_openai_base(base_url)):
        raise RuntimeError("governance_llm_unconfigured")

    incoming_event = dict(payload.get("incoming_event") or {})
    incoming_event_id = str(payload.get("incoming_event_id") or incoming_event.get("event_id") or "").strip()
    candidate_events = [dict(item) for item in list(payload.get("candidate_events") or []) if dict(item or {})]
    if not incoming_event_id or not incoming_event or not candidate_events:
        return {
            "action_type": "noop",
            "source_event_id": incoming_event_id,
            "reason": str(payload.get("reason") or "governance_no_candidate"),
        }

    governance_memory = load_world_intel_governance_memory_context(db_path, limit=6)
    prompt = (
        "你是世界情报层的异步治理裁决器。"
        "在线主链已经先产出了 provisional event，现在你只做后验修正。"
        "你的目标是保守而准确：宁可返回 noop，也不要误 merge。"
        "只返回 JSON。字段必须包含 action_type。"
        "action_type 只能是 merge, relink_as_increment, reclassify, canonical_title_fix, noop。"
        "规则："
        "1) merge = incoming_event 与某个 candidate 是同一核心事件，应并案；"
        "2) relink_as_increment = incoming_event 是某个 candidate 的后续增量，不是并列新事件；"
        "3) reclassify = 事件没必要并案，但分类/地域/重要性明显错误；"
        "4) canonical_title_fix = 事件不并案，但标题需要规范重写；"
        "5) 证据不足时返回 noop。"
        "若 action_type 为 merge 或 relink_as_increment，必须同时返回 source_event_id、target_event_id、"
        "expected_source_version、expected_target_version。"
        "若 target_event_id 已重定向到活跃 canonical，可额外返回 expected_canonical_target_version。"
        "若 action_type 为 canonical_title_fix，可返回 canonical_title_cn 和可选 new_summary_cn。"
        "若 action_type 为 reclassify，可返回 new_category、new_importance、new_geo。"
        "输出必须忠于当前事件，不要虚构字段。"
    )
    compact_candidates = [
        {
            "event_id": str(item.get("event_id") or ""),
            "event_version": int(item.get("event_version") or 0),
            "title_cn": str(item.get("title_cn") or ""),
            "title_original": str(item.get("title_original") or ""),
            "summary_cn": str(item.get("summary_cn") or ""),
            "main_category": str(item.get("main_category") or ""),
            "topic_tags": list(item.get("topic_tags") or []),
            "importance_judgement": str(item.get("importance_judgement") or ""),
            "continuity_state": str(item.get("continuity_state") or ""),
            "governance_state": str(item.get("governance_state") or ""),
        }
        for item in candidate_events[:8]
    ]
    request_payload = {
        "reason": str(payload.get("reason") or ""),
        "incoming_event": {
            "event_id": incoming_event_id,
            "event_version": int(incoming_event.get("event_version") or 0),
            "title_cn": str(incoming_event.get("title_cn") or ""),
            "title_original": str(incoming_event.get("title_original") or ""),
            "summary_cn": str(incoming_event.get("summary_cn") or ""),
            "main_category": str(incoming_event.get("main_category") or ""),
            "topic_tags": list(incoming_event.get("topic_tags") or []),
            "importance_judgement": str(incoming_event.get("importance_judgement") or ""),
            "continuity_state": str(incoming_event.get("continuity_state") or ""),
        },
        "candidate_events": compact_candidates,
        "governance_memory": [
            {
                "memory_kind": str(item.get("memory_kind") or ""),
                "scope_key": str(item.get("scope_key") or ""),
                "summary_text": str(item.get("summary_text") or ""),
            }
            for item in governance_memory[:5]
        ],
    }
    timeout_seconds = float(config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 90)
    if _looks_like_local_openai_base(base_url):
        raw_result = _call_ollama_chat_json(
            base_url=base_url,
            model=model,
            system_prompt=prompt,
            user_payload=request_payload,
            timeout_seconds=timeout_seconds,
        )
    else:
        raw_result = _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=request_payload,
            timeout_seconds=timeout_seconds,
            enable_thinking=config.get("cloud_enable_thinking"),
            hard_timeout=True,
        )
    return _normalize_governance_llm_result(
        payload=payload,
        incoming_event=incoming_event,
        candidate_events=candidate_events,
        result=dict(raw_result or {}),
    )


def default_world_intel_governance_action_applier(
    db_path: str,
    *,
    suggestion: dict[str, Any],
    job: dict[str, Any],
    now: str | None = None,
) -> dict[str, Any]:
    """Default phase-1 action applier via the shared governance contract."""
    action_type = normalize_governance_action_type(suggestion.get("action_type"))
    if action_type not in {"merge", "relink_as_increment", "reclassify", "canonical_title_fix", "noop"}:
        return {"ok": False, "error": f"unsupported_action_type:{action_type or 'unknown'}"}

    source_event_id = str(suggestion.get("source_event_id") or suggestion.get("event_id") or job.get("event_id") or "").strip()
    target_event_id = str(suggestion.get("target_event_id") or "").strip()
    if action_type in {"merge", "relink_as_increment"} and (not source_event_id or not target_event_id):
        return {"ok": False, "error": f"{action_type}_requires_source_and_target_event_id"}
    if action_type == "reclassify" and not source_event_id:
        return {"ok": False, "error": "reclassify_requires_event_id"}
    if action_type == "noop" and not source_event_id:
        return {"ok": False, "error": "noop_requires_event_id"}
    if action_type == "canonical_title_fix" and not source_event_id:
        return {"ok": False, "error": "canonical_title_fix_requires_event_id"}

    result = dict(
        apply_world_intel_governance_action(
            db_path,
            action_type=action_type,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            expected_source_version=suggestion.get("expected_source_version"),
            expected_target_version=suggestion.get("expected_target_version"),
            expected_canonical_target_version=suggestion.get("expected_canonical_target_version"),
            actor=str(suggestion.get("actor") or "governance-worker").strip(),
            idempotency_key=str(suggestion.get("idempotency_key") or job.get("job_id") or "").strip(),
            reason=str(suggestion.get("reason") or job.get("payload", {}).get("reason") or action_type),
            operator_note=str(suggestion.get("operator_note") or ""),
            candidate_snapshot={
                "job_id": str(job.get("job_id") or ""),
                "reason": str(job.get("payload", {}).get("reason") or ""),
                "candidate_event_ids": list(job.get("payload", {}).get("candidate_event_ids") or []),
            },
            now=now,
            new_geo=_optional_text(suggestion.get("new_geo"), fallback_key=suggestion.get("geo")),
            new_category=_optional_text(suggestion.get("new_category"), fallback_key=suggestion.get("category")),
            new_importance=_optional_text(suggestion.get("new_importance"), fallback_key=suggestion.get("importance")),
            new_title_cn=str(
                suggestion.get("canonical_title_cn")
                or suggestion.get("new_title_cn")
                or suggestion.get("title_cn")
                or ""
            ).strip(),
            new_summary_cn=str(suggestion.get("new_summary_cn") or suggestion.get("summary_cn") or "").strip(),
        )
    )
    status = str(result.get("status") or "")
    if status in {"ok", "idempotent_replay"}:
        return {
            "ok": True,
            "applied": True,
            "status": status,
            "correction_id": str(result.get("correction_id") or ""),
        }
    if status in {"conflict", "cooldown", "not_found"}:
        return {
            "ok": True,
            "applied": False,
            "status": status,
            "correction_id": str(result.get("correction_id") or ""),
            "reason": str(result.get("reason") or status),
        }
    return {"ok": False, "error": str(result.get("reason") or result.get("error") or f"{action_type}_failed")}


def _extract_candidate_event_ids(payload: dict[str, Any]) -> list[str]:
    raw_candidates = payload.get("candidate_event_ids") or payload.get("candidate_ids") or []
    if not raw_candidates:
        raw_candidates = [
            str(item.get("event_id") or "").strip()
            for item in list(payload.get("candidates") or [])
            if isinstance(item, dict)
        ]
    values: list[str] = []
    seen: set[str] = set()
    for item in list(raw_candidates or []):
        event_id = str(item or "").strip()
        if not event_id or event_id in seen:
            continue
        seen.add(event_id)
        values.append(event_id)
    return values


def _load_event_snapshots(db_path: str, *, event_ids: list[str]) -> dict[str, dict[str, Any]]:
    target_ids = [str(item or "").strip() for item in event_ids if str(item or "").strip()]
    if not target_ids:
        return {}
    placeholders = ",".join("?" for _ in target_ids)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            f"""
            SELECT event_id, story_key, title_cn, title_original, summary_cn,
                   main_category, topic_tags_json, importance_judgement,
                   continuity_state, active_in_window, governance_state,
                   event_version, merged_into_event_id,
                   primary_geo, first_seen_at, last_seen_at,
                   last_material_update_at, window_start, window_end
            FROM world_intel_events
            WHERE event_id IN ({placeholders})
            """,
            tuple(target_ids),
        ).fetchall()
    snapshots: dict[str, dict[str, Any]] = {}
    for row in rows:
        try:
            topic_tags = json.loads(row[6] or "[]")
        except (TypeError, json.JSONDecodeError):
            topic_tags = []
        snapshots[str(row[0] or "")] = {
            "event_id": str(row[0] or ""),
            "story_key": str(row[1] or ""),
            "title_cn": str(row[2] or ""),
            "title_original": str(row[3] or ""),
            "summary_cn": str(row[4] or ""),
            "main_category": str(row[5] or ""),
            "topic_tags": list(topic_tags or []),
            "importance_judgement": str(row[7] or ""),
            "continuity_state": str(row[8] or ""),
            "active_in_window": int(row[9] or 0),
            "governance_state": str(row[10] or ""),
            "event_version": int(row[11] or 0),
            "merged_into_event_id": str(row[12] or ""),
            "primary_geo": str(row[13] or ""),
            "first_seen_at": str(row[14] or ""),
            "last_seen_at": str(row[15] or ""),
            "last_material_update_at": str(row[16] or ""),
            "window_start": str(row[17] or ""),
            "window_end": str(row[18] or ""),
        }
    return snapshots


def _optional_text(primary: Any, *, fallback_key: Any) -> str | None:
    primary_text = str(primary or "").strip()
    if primary_text:
        return primary_text
    fallback_text = str(fallback_key or "").strip()
    return fallback_text or None


def _load_world_intel_governance_llm_config() -> dict[str, Any]:
    selected_env = dict(os.environ)
    runtime = resolve_llm_runtime("world_intel_governance", env=selected_env)
    config = _load_world_intelligence_inference_config(env=selected_env)
    config["cloud_base_url"] = str(runtime.get("base_url") or "")
    config["cloud_api_key"] = str(runtime.get("api_key") or "")
    config["cloud_model"] = str(runtime.get("model") or "kimi-k2.5")
    config["cloud_timeout_seconds"] = float(runtime.get("timeout_seconds") or config.get("cloud_timeout_seconds") or 45)
    config["timeout_seconds"] = float(runtime.get("timeout_seconds") or config.get("timeout_seconds") or 45)
    config["cloud_enable_thinking"] = runtime.get("enable_thinking")
    config["disable_cloud"] = bool(runtime.get("disabled"))
    return config


def _normalize_governance_llm_result(
    *,
    payload: dict[str, Any],
    incoming_event: dict[str, Any],
    candidate_events: list[dict[str, Any]],
    result: dict[str, Any],
) -> dict[str, Any]:
    action_type = normalize_governance_action_type(result.get("action_type") or "noop")
    incoming_event_id = str(payload.get("incoming_event_id") or incoming_event.get("event_id") or "").strip()
    candidates_by_id = {
        str(item.get("event_id") or "").strip(): dict(item)
        for item in list(candidate_events or [])
        if str(item.get("event_id") or "").strip()
    }
    target_event_id = str(result.get("target_event_id") or "").strip()
    target_event = dict(candidates_by_id.get(target_event_id) or {})
    normalized = {
        "action_type": action_type,
        "source_event_id": incoming_event_id,
        "target_event_id": target_event_id,
        "expected_source_version": int(
            result.get("expected_source_version")
            or incoming_event.get("event_version")
            or 0
        ),
        "expected_target_version": int(
            result.get("expected_target_version")
            or target_event.get("event_version")
            or 0
        ),
        "expected_canonical_target_version": (
            int(result.get("expected_canonical_target_version"))
            if result.get("expected_canonical_target_version") is not None
            else None
        ),
        "reason": str(result.get("reason") or payload.get("reason") or action_type or "noop"),
        "operator_note": str(result.get("operator_note") or ""),
        "canonical_title_cn": str(result.get("canonical_title_cn") or "").strip(),
        "new_summary_cn": str(result.get("new_summary_cn") or "").strip(),
        "new_category": _optional_text(result.get("new_category"), fallback_key=""),
        "new_importance": _optional_text(result.get("new_importance"), fallback_key=""),
        "new_geo": _optional_text(result.get("new_geo"), fallback_key=""),
    }
    if action_type in {"merge", "relink_as_increment"} and (not incoming_event_id or not target_event_id):
        normalized["action_type"] = "noop"
        normalized["reason"] = str(payload.get("reason") or "invalid_governance_target")
    return normalized


DuplicateAdvisorCallable = Callable[[dict[str, Any]], dict[str, Any]]


def _advisor_env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _advisor_env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return max(minimum, int(default))
    try:
        return max(minimum, int(str(raw).strip()))
    except (TypeError, ValueError):
        return max(minimum, int(default))


def run_world_intel_duplicate_advisor_stage(
    db_path: str,
    *,
    llm_callable: DuplicateAdvisorCallable | None = None,
    advisor_enabled: bool | None = None,
    baseline_enabled: bool = True,
    advisor_limit: int | None = None,
    baseline_limit: int = 100,
    generator: str = LLM_GENERATOR_DEFAULT,
    model_version: str = "v1",
    now: str | None = None,
) -> dict[str, Any]:
    """Suggestion-only advisory stage. Runs *after* normal job processing.

    - Always runs the deterministic baseline if `baseline_enabled` (default True);
      baseline never depends on LLM.
    - LLM advisor only runs when `advisor_enabled` is True (or env flag
      `WORLD_INTEL_LLM_ADVISOR_ENABLED=1`) AND a callable is available.
    - Iterates top-N open duplicate candidates by score desc / updated_at desc.
    - Pre-skips candidates whose existing suggestion is `accepted` / `rejected`
      (frozen — never re-ask) or shares the same input_hash (no-op LLM call).
    - Any LLM failure (timeout, exception, invalid action, non-dict result) is
      counted as `dropped`/`errors` and the worker continues. The advisor never
      blocks the main job loop.
    - This stage NEVER executes recommended_action; it only writes suggestions.
    """
    timestamp = format_dt(now)
    report = {
        "baseline_written": 0,
        "baseline_skipped": 0,
        "baseline_considered": 0,
        "advisor_enabled": False,
        "advisor_considered": 0,
        "advisor_written": 0,
        "advisor_skipped_existing": 0,
        "advisor_skipped_frozen": 0,
        "advisor_dropped": 0,
        "advisor_errors": 0,
    }

    if baseline_enabled:
        try:
            baseline = generate_baseline_duplicate_suggestions(
                db_path, limit=int(baseline_limit), now=None
            )
            report["baseline_written"] = int(baseline.get("written") or 0)
            report["baseline_skipped"] = int(baseline.get("skipped") or 0)
            report["baseline_considered"] = int(baseline.get("considered") or 0)
        except Exception:
            logger.warning("world_intel_duplicate_advisor_baseline_failed", exc_info=True)

    if advisor_enabled is None:
        advisor_enabled = _advisor_env_flag("WORLD_INTEL_LLM_ADVISOR_ENABLED", default=False)

    if not advisor_enabled:
        return report

    selected_callable: DuplicateAdvisorCallable | None = llm_callable
    if selected_callable is None:
        def _default_duplicate_advisor(candidate: dict[str, Any]) -> dict[str, Any]:
            return default_world_intel_duplicate_advisor_runner(db_path, candidate)

        selected_callable = _default_duplicate_advisor

    if advisor_limit is None:
        advisor_limit = _advisor_env_int("WORLD_INTEL_LLM_ADVISOR_LIMIT", default=5)

    candidates = list_world_intel_duplicate_candidates(
        db_path, status="open", limit=max(1, int(advisor_limit))
    )
    report["advisor_enabled"] = True
    report["advisor_considered"] = len(candidates)

    for candidate in candidates:
        candidate_id = str(candidate.get("candidate_id") or "")
        if not candidate_id:
            report["advisor_dropped"] += 1
            continue
        try:
            evidence_bundle = _build_advisor_evidence_bundle(db_path, candidate)
            evidence_digest = evidence_bundle["evidence_digest"]
            input_hash = compute_llm_advisor_input_hash(
                candidate, evidence_digest=evidence_digest
            )
            existing = find_existing_advisor_suggestion(
                db_path, candidate_id=candidate_id, generator=generator
            )
            if existing and existing.get("status") in LLM_ADVISOR_FROZEN_STATUSES:
                report["advisor_skipped_frozen"] += 1
                continue
            if existing and str(existing.get("input_hash") or "") == input_hash:
                report["advisor_skipped_existing"] += 1
                continue
            try:
                stored = generate_llm_duplicate_suggestion(
                    db_path,
                    candidate,
                    llm_callable=selected_callable,
                    generator=generator,
                    model_version=model_version,
                    evidence_digest=evidence_digest,
                    allowed_source_refs=evidence_bundle["allowlist"],
                    now=None,
                )
            except Exception:
                logger.warning(
                    "world_intel_duplicate_advisor_unexpected_error",
                    exc_info=True,
                )
                report["advisor_errors"] += 1
                report["advisor_dropped"] += 1
                continue
            if stored is None:
                report["advisor_dropped"] += 1
                continue
            report["advisor_written"] += 1
        except Exception:
            logger.warning(
                "world_intel_duplicate_advisor_candidate_failed",
                exc_info=True,
                extra={"candidate_id": candidate_id},
            )
            report["advisor_errors"] += 1
            report["advisor_dropped"] += 1

    _ = build_llm_advisor_input_payload  # re-export marker; keeps import alive
    _ = timestamp
    return report


def _build_advisor_evidence_bundle(
    db_path: str,
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Build a deterministic advisor evidence bundle from the database state.

    Returned dict contains:
      - source_evidence / target_evidence: payloads handed to the LLM prompt.
      - evidence_digest: stable SHA256 hex of the (source_evidence, target_evidence)
        pair, used as the input_hash extension for both pre-LLM dedup and
        record_governance_suggestion. MUST NOT depend on any LLM output.
      - allowlist: {"event_ids": {...}, "urls": {...}} fed into
        generate_llm_duplicate_suggestion to filter out fabricated source_refs.
    """
    source_event_id = str(candidate.get("source_event_id") or "")
    target_event_id = str(candidate.get("target_event_id") or "")
    snapshots = _load_event_snapshots(
        db_path, event_ids=[source_event_id, target_event_id]
    )
    source_evidence = _build_advisor_event_evidence(
        db_path, snapshots.get(source_event_id) or {}, event_id=source_event_id
    )
    target_evidence = _build_advisor_event_evidence(
        db_path, snapshots.get(target_event_id) or {}, event_id=target_event_id
    )
    payload = {"source_event": source_evidence, "target_event": target_evidence}
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    allowed_event_ids = {eid for eid in (source_event_id, target_event_id) if eid}
    allowed_urls: set[str] = set()
    for evidence in (source_evidence, target_evidence):
        for src in evidence.get("sources") or ():
            url = str(src.get("url") or "").strip()
            if url:
                allowed_urls.add(url)
    return {
        "source_evidence": source_evidence,
        "target_evidence": target_evidence,
        "evidence_digest": digest,
        "allowlist": {"event_ids": allowed_event_ids, "urls": allowed_urls},
    }


def default_world_intel_duplicate_advisor_runner(
    db_path: str,
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Default LLM duplicate advisor runner reusing the existing governance
    LLM runtime. Returns a dict that `generate_llm_duplicate_suggestion`
    understands: {recommended_action, reason, source_refs, evidence_digest}.

    Raises on configuration errors / network failures — the stage catches and
    counts these as `dropped`/`errors`. NEVER executes the action. NEVER mutates
    duplicate candidates or events."""
    config = _load_world_intel_governance_llm_config()
    base_url = str(config.get("cloud_base_url") or "").strip()
    api_key = str(config.get("cloud_api_key") or "").strip()
    model = str(config.get("cloud_model") or "").strip()
    if not base_url or not model or (not api_key and not _looks_like_local_openai_base(base_url)):
        raise RuntimeError("duplicate_advisor_llm_unconfigured")

    bundle = _build_advisor_evidence_bundle(db_path, candidate)
    source_evidence = bundle["source_evidence"]
    target_evidence = bundle["target_evidence"]

    prompt = (
        "你是世界情报层 duplicate candidate 顾问（advisor），不是裁决器。"
        "你只能输出 JSON。任何动作都需要人工通过 Agent 驾驶舱确认才会生效，"
        "因此宁可保守。规则："
        "recommended_action 只能是 merge / dismiss / relink / keep_observing / rewrite_summary；"
        "证据不足、模糊或两件事看上去就是不同事件时，请输出 keep_observing；"
        "禁止编造来源：source_refs 中的 event_id 必须是 candidate 的 source_event_id 或 "
        "target_event_id；source_refs 中的 url 必须出现在 source_event.sources / "
        "target_event.sources 列表里；不满足白名单的 ref 会被丢弃。"
        "字段：recommended_action(必填), reason(必填，<=200字), "
        "source_refs(列表，可选，元素含 event_id/url/note)。"
    )
    user_payload = {
        "candidate_id": candidate.get("candidate_id"),
        "score": candidate.get("score"),
        "candidate_reason": candidate.get("reason") or candidate.get("reason_json"),
        "source_event_id": str(candidate.get("source_event_id") or ""),
        "target_event_id": str(candidate.get("target_event_id") or ""),
        "source_event": source_evidence,
        "target_event": target_evidence,
    }
    timeout_seconds = float(
        config.get("cloud_timeout_seconds") or config.get("timeout_seconds") or 60
    )
    if _looks_like_local_openai_base(base_url):
        raw = _call_ollama_chat_json(
            base_url=base_url,
            model=model,
            system_prompt=prompt,
            user_payload=user_payload,
            timeout_seconds=timeout_seconds,
        )
    else:
        raw = _call_openai_json(
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=prompt,
            user_payload=user_payload,
            timeout_seconds=timeout_seconds,
            enable_thinking=config.get("cloud_enable_thinking"),
            hard_timeout=True,
        )
    return dict(raw or {})


def _build_advisor_event_evidence(
    db_path: str,
    snapshot: dict[str, Any],
    *,
    event_id: str,
    max_sources: int = 6,
) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    if event_id:
        try:
            with connect_world_intelligence_db(db_path, read_only=True) as conn:
                rows = conn.execute(
                    """
                    SELECT publisher, title_original, url, published_at
                    FROM world_intel_event_sources
                    WHERE event_id = ?
                    ORDER BY COALESCE(NULLIF(published_at, ''), '') DESC
                    LIMIT ?
                    """,
                    (event_id, int(max_sources)),
                ).fetchall()
        except Exception:
            rows = []
        for row in rows:
            sources.append(
                {
                    "publisher": str(row[0] or ""),
                    "title": str(row[1] or ""),
                    "url": str(row[2] or ""),
                    "published_at": str(row[3] or ""),
                }
            )
    return {
        "event_id": event_id,
        "title_cn": str(snapshot.get("title_cn") or ""),
        "title_original": str(snapshot.get("title_original") or ""),
        "summary_cn": str(snapshot.get("summary_cn") or ""),
        "main_category": str(snapshot.get("main_category") or ""),
        "topic_tags": list(snapshot.get("topic_tags") or []),
        "governance_state": str(snapshot.get("governance_state") or ""),
        "primary_geo": str(snapshot.get("primary_geo") or ""),
        "first_seen_at": str(snapshot.get("first_seen_at") or ""),
        "last_seen_at": str(snapshot.get("last_seen_at") or ""),
        "last_material_update_at": str(snapshot.get("last_material_update_at") or ""),
        "window_start": str(snapshot.get("window_start") or ""),
        "window_end": str(snapshot.get("window_end") or ""),
        "sources": sources,
    }


def _build_governance_worker_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="world intelligence governance worker")
    parser.add_argument("--fact-db", required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--retry-after-seconds", type=int, default=180)
    parser.add_argument("--max-attempts", type=int, default=5)
    parser.add_argument("--worker-name", default="world-intel-governance-worker")
    parser.add_argument("--now", default="")
    parser.add_argument(
        "--llm-advisor",
        dest="llm_advisor",
        action="store_true",
        help=(
            "Force-enable the suggestion-only LLM duplicate advisor stage "
            "(default: WORLD_INTEL_LLM_ADVISOR_ENABLED env, off)."
        ),
    )
    parser.add_argument(
        "--no-llm-advisor",
        dest="llm_advisor",
        action="store_false",
        help="Force-disable the LLM advisor stage even if env enables it.",
    )
    parser.set_defaults(llm_advisor=None)
    parser.add_argument(
        "--advisor-limit",
        type=int,
        default=None,
        help="Max open duplicate candidates the LLM advisor inspects per tick.",
    )
    parser.add_argument(
        "--no-advisor-baseline",
        dest="advisor_baseline",
        action="store_false",
        help="Skip the deterministic baseline pass (kept on by default).",
    )
    parser.set_defaults(advisor_baseline=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_governance_worker_parser().parse_args(argv)
    worker_name = str(args.worker_name or "world-intel-governance-worker")
    with observe_sqlite_operation(
        worker=worker_name,
        stage="governance_tick",
        db_path=str(args.fact_db),
        logger=logger,
    ):
        report = run_world_intel_governance_worker(
            str(args.fact_db),
            limit=max(1, int(args.limit or 0)),
            retry_after_seconds=max(1, int(args.retry_after_seconds or 0)),
            max_attempts=max(1, int(args.max_attempts or 0)),
            worker_name=worker_name,
            now=str(args.now or "") or None,
            duplicate_advisor_enabled=args.llm_advisor,
            duplicate_advisor_limit=args.advisor_limit,
            duplicate_advisor_baseline_enabled=bool(args.advisor_baseline),
        )
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
