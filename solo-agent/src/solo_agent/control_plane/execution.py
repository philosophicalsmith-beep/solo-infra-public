"""受控执行 helper。

当前只开放极小范围的控制平面执行：
1. 仅限 legacy compatibility `daily-briefing`
2. 仅限 `dry-run`
3. 强制 `no_fallback=True`
4. 禁止 parent publish/readback/settlement/archive
"""

from __future__ import annotations

import argparse
from datetime import timedelta
import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path
from datetime import datetime

from services.app.task_inbox_batch import execute as execute_taskforge_inbox_batch
from services.app.world_intelligence_governance_actions import (
    execute_approved_world_intelligence_governance_actions as _services_execute_governance,
    preview_world_intelligence_governance_actions as _services_preview_governance,
)
from services.spine.approval_protocol import acquire_lease, build_approval_request, record_verdict
from solo_agent.control_plane.actuation_registry import build_actuation_registry_payload
from solo_agent.control_plane.catalog import resolve_effective_capability_profile
from solo_agent.control_plane import _execution_adapters
from solo_agent.core.legacy_registry import LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE, LEGACY_DAILY_BRIEFING_SKILL
from solo_agent.core.fact_store import (
    get_event_settlement_run_audit,
    get_ingested_article,
    get_shadow_daily_commit_run_audit,
    list_control_plane_write_audit_events,
    list_control_plane_write_lane_statuses,
    record_control_plane_write_audit_event,
    get_shadow_daily_serial_run_audit,
)
from solo_agent.core.fact_store_schema import init_fact_tables
from solo_agent.tracing.tracer import init_trace_db
from services.spine.control_plane_contract import (
    CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE,
    CONTROL_PLANE_DEFAULT_COCKPIT_NAME,
    CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES,
    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS,
    build_control_plane_governance_playbooks,
    build_control_plane_parent_kb_reconcile_approval_request,
    build_control_plane_parent_kb_reconcile_approval_verdict,
    build_control_plane_parent_kb_reconcile_execution_lease,
    build_control_plane_parent_kb_reconcile_preview,
    build_control_plane_parent_side_effect_approval_request,
    build_control_plane_parent_side_effect_approval_verdict,
    build_control_plane_parent_side_effect_execution_lease,
    build_control_plane_taskforge_inbox_batch_approval_request,
    build_control_plane_taskforge_inbox_batch_approval_verdict,
    build_control_plane_taskforge_inbox_batch_execution_lease,
    build_control_plane_write_execution_receipt,
    build_control_plane_write_lifecycle_policy,
    resolve_control_plane_lane_execute_tool,
)

_operator_workflow_owner = None


def _validate_args(contract: dict) -> None:
    _execution_adapters.validate_execution_args(contract)


def _build_runtime_handlers() -> dict[str, object]:
    return _execution_adapters.build_runtime_handlers()


def _invoke_skill_execution(contract: dict) -> dict:
    return _execution_adapters.invoke_skill_execution(
        {
            **contract,
            "handlers": contract.get("handlers") or _build_runtime_handlers(),
        }
    )


def _check_readiness(contract: dict) -> dict:
    return _execution_adapters.check_readiness(contract)


def _invoke_parent_side_effect(contract: dict):
    return _execution_adapters.invoke_parent_side_effect(contract)


def _build_parent_dispatch_handlers() -> dict[str, object]:
    return _execution_adapters.build_parent_dispatch_handlers()


def _invoke_parent_dispatch(contract: dict) -> dict:
    return _execution_adapters.invoke_parent_dispatch(contract)


def execute_daily_briefing_dry_run(
    *,
    runtime_config: dict,
    prompt: str | None = None,
    serial_mode: bool = False,
    full_window: bool = False,
    max_batches: int = 2,
    max_cumulative_tokens: int | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """通过现有 CLI runtime 受控执行一次 legacy daily-briefing dry-run。"""
    trace_db = str(((runtime_config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not trace_db:
        raise ValueError("state.fact_db 未配置，无法执行控制平面 dry-run")

    init_fact_tables(trace_db)
    init_trace_db(trace_db)

    args = argparse.Namespace(
        skill=LEGACY_DAILY_BRIEFING_SKILL,
        prompt=prompt,
        dry_run=True,
        daily_batch_index=None,
        daily_shadow_serial_run=bool(serial_mode),
        full_window=bool(full_window),
        max_batches=int(max_batches or 2),
        max_cumulative_tokens=max_cumulative_tokens,
        apply_parent_publish=False,
        apply_parent_readback=False,
        apply_parent_settlement=False,
        apply_parent_archive=False,
        no_fallback=True,
        resume_source_run_id=None,
        resume_mode=None,
        resume_transcript=None,
        resume_recovery_point=None,
        resume_continuation_entrypoint=None,
        resume_tool_state_snapshot=None,
    )
    skill_contract = {
        "args": args,
        "skill": LEGACY_DAILY_BRIEFING_SKILL,
        "runtime_config": runtime_config,
        "trace_db": trace_db,
    }
    _validate_args(skill_contract)

    runtime_result = _invoke_skill_execution(
        skill_contract,
    )
    result_payload = dict(runtime_result.get("result") or {})
    trace_status = str(result_payload.get("status", "completed") or "completed")
    stop_reason = str(result_payload.get("stop_reason", trace_status) or trace_status)
    return {
        "status": "ok",
        "skill": LEGACY_DAILY_BRIEFING_SKILL,
        "execution_mode": "dry_run",
        "approved_scope": LEGACY_DAILY_BRIEFING_DRY_RUN_SCOPE,
        "run_id": str(runtime_result.get("run_id", "") or ""),
        "trace_status": trace_status,
        "stop_reason": stop_reason,
        "result_summary": str(runtime_result.get("result_summary", "") or ""),
        "final_text": str(result_payload.get("final_text", "") or ""),
        "dry_run_contract": {
            "telegram_sent": False,
            "readback_applied": False,
            "settlement_applied": False,
            "archive_applied": False,
        },
    }


def execute_actuation_adapter(
    *,
    runtime_config: dict,
    adapter_name: str,
    operation: str,
    approval_token: dict | None = None,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """Execute one allowlisted local actuation adapter PoC."""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)

    normalized_adapter_name = str(adapter_name or "").strip()
    normalized_operation = str(operation or "").strip()
    if not normalized_adapter_name:
        return _build_actuation_error(
            status="invalid_input",
            reason="adapter_name_required",
            adapter_name=normalized_adapter_name,
            operation=normalized_operation,
        )
    if not normalized_operation:
        return _build_actuation_error(
            status="invalid_input",
            reason="operation_required",
            adapter_name=normalized_adapter_name,
            operation=normalized_operation,
        )

    adapter_spec = _resolve_actuation_adapter_spec(normalized_adapter_name)
    if not adapter_spec:
        return _build_actuation_error(
            status="invalid_input",
            reason="adapter_not_registered",
            adapter_name=normalized_adapter_name,
            operation=normalized_operation,
        )
    if normalized_operation not in list(adapter_spec.get("allowed_operations", []) or []):
        return _build_actuation_error(
            status="invalid_input",
            reason="operation_not_allowed",
            adapter_name=normalized_adapter_name,
            operation=normalized_operation,
        )
    if not bool(dict(approval_token or {}).get("approved", False)):
        return _build_actuation_error(
            status="blocked",
            reason="approval_required",
            adapter_name=normalized_adapter_name,
            operation=normalized_operation,
        )

    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    parent_run_id = f"actuation:{normalized_adapter_name}:{normalized_operation}"
    request_id = _build_control_plane_request_id(
        lane="actuation_adapter",
        parent_run_id=parent_run_id,
        operations=[normalized_operation],
    )
    approval_verdict = {
        "request_id": request_id,
        "parent_run_id": parent_run_id,
        "approved_items": [normalized_operation],
        "approved_operations": [normalized_operation],
    }
    execution_lease = {
        "request_id": request_id,
        "lease_id": hashlib.sha1(f"{request_id}:lease".encode("utf-8")).hexdigest()[:16],
        "parent_run_id": parent_run_id,
    }
    _record_actuation_gate_events(
        trace_db=trace_db,
        parent_run_id=parent_run_id,
        request_id=request_id,
        execution_lease=execution_lease,
        adapter_name=normalized_adapter_name,
        operation=normalized_operation,
        approval_token=dict(approval_token or {}),
        operator_context=operator_context,
    )
    command = _resolve_actuation_command(
        adapter_name=normalized_adapter_name,
        operation=normalized_operation,
    )
    failure_reason = ""
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=int(adapter_spec.get("timeout_seconds", 5) or 5),
            check=False,
        )
        execution_status = "applied" if completed.returncode == 0 else "failed"
        if completed.returncode != 0:
            failure_reason = "command_failed"
        result_summary = {
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "returncode": completed.returncode,
            "adapter_name": normalized_adapter_name,
            "operation": normalized_operation,
            "command": command,
        }
    except subprocess.TimeoutExpired as exc:
        execution_status = "failed"
        failure_reason = "command_timeout"
        result_summary = {
            "stdout": exc.stdout or "",
            "stderr": exc.stderr or "",
            "returncode": None,
            "adapter_name": normalized_adapter_name,
            "operation": normalized_operation,
            "command": command,
        }

    execution_receipt = _record_control_plane_execution_receipt(
        trace_db=trace_db,
        lane="actuation_adapter",
        execution_tool="execute_actuation_adapter",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        execution_status=execution_status,
        applied_operations=[normalized_operation] if execution_status == "applied" else [],
        blocked_operations=[] if execution_status == "applied" else [normalized_operation],
        result_summary=result_summary,
        operator_context=operator_context,
    )
    _record_lease_transition(
        trace_db=trace_db,
        lane="actuation_adapter",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        next_status="consumed",
        reason="execution_receipt_recorded",
        operator_context=operator_context,
    )
    _maybe_record_recovery_signal(
        trace_db=trace_db,
        lane="actuation_adapter",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        reason=failure_reason,
        operator_context=operator_context,
    )
    return {
        "status": "ok" if execution_status == "applied" else "execution_failed",
        "adapter_name": normalized_adapter_name,
        "operation": normalized_operation,
        "result": result_summary,
        "execution_receipt": execution_receipt,
        "recovery": {
            "recovery_status": "recovery_not_needed" if not failure_reason else "recovery_pending",
            "reason": failure_reason,
        },
    }


def request_parent_side_effect_approval(
    *,
    runtime_config: dict,
    parent_run_id: str,
    requested_side_effects: list[str] | str,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """为既有 parent run 构造审批请求、结论与短时租约。"""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    init_trace_db(trace_db)

    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return {
            "status": "invalid_input",
            "reason": "parent_run_id_required",
        }

    normalized_side_effects = _normalize_requested_side_effects(requested_side_effects)
    if not normalized_side_effects:
        return {
            "status": "invalid_input",
            "reason": "requested_side_effects_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )

    try:
        commit_plan, child_batches, commit_snapshot = _hydrate_parent_execution_state(
            trace_db=trace_db,
            parent_run_id=normalized_parent_run_id,
        )
    except ValueError:
        return _build_parent_run_not_found_response(
            lane="parent_side_effects",
            parent_run_id=normalized_parent_run_id,
            requested_items=normalized_side_effects,
            status="not_found",
            operator_context=operator_context,
        )
    readiness = _check_readiness(
        {
            "trace_db": trace_db,
            "run_id": normalized_parent_run_id,
            "limit": 5,
            "output_path": None,
        }
    )
    observed_budget = _build_observed_budget(commit_plan=commit_plan)
    requested_budget = _build_requested_budget(
        commit_plan=commit_plan,
        requested_side_effects=normalized_side_effects,
    )
    request_id = _build_control_plane_request_id(
        lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        operations=normalized_side_effects,
    )
    approval_request = build_control_plane_parent_side_effect_approval_request(
        parent_run_id=normalized_parent_run_id,
        requested_side_effects=normalized_side_effects,
        readiness_snapshot=readiness,
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        commit_state=commit_snapshot,
        request_id=request_id,
        operator_context=operator_context,
    )
    reason_codes = _collect_approval_reason_codes(
        parent_run_id=normalized_parent_run_id,
        requested_side_effects=normalized_side_effects,
        readiness=readiness,
        commit_snapshot=commit_snapshot,
    )
    reviewed_at = datetime.now().astimezone().isoformat()
    controller_verdict = str(((readiness.get("governance", {}) or {}).get("controller_verdict", "")) or "")
    verdict = "approved" if not reason_codes else "rejected"
    approval_verdict = build_control_plane_parent_side_effect_approval_verdict(
        approval_request=approval_request,
        verdict=verdict,
        reason_codes=reason_codes,
        approved_side_effects=normalized_side_effects if verdict == "approved" else [],
        controller_verdict=controller_verdict or ("continue_controlled_trial" if verdict == "approved" else "approval_denied"),
        reviewed_at=reviewed_at,
        request_id=request_id,
        operator_context=operator_context,
    )
    lease = _build_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        requested_budget=requested_budget,
        operator_context=operator_context,
    )
    _record_control_plane_approval_bundle(
        trace_db=trace_db,
        lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        execution_lease=lease,
    )
    return {
        "status": "ok",
        "lane": "parent_side_effects",
        "request_id": request_id,
        "parent_run_id": normalized_parent_run_id,
        "requested_side_effects": normalized_side_effects,
        "child_batch_count": len(child_batches),
        "readiness": readiness,
        "commit_snapshot": commit_snapshot,
        "approval_request": approval_request,
        "approval_verdict": approval_verdict,
        "execution_lease": lease,
    }


def execute_approved_parent_side_effects(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """对既有 parent run 执行显式批准过的 bounded write side effects。"""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    init_trace_db(trace_db)
    _ensure_materialized_write_lifecycle(trace_db, lane="parent_side_effects", parent_run_id=parent_run_id)

    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return {
            "status": "invalid_input",
            "reason": "parent_run_id_required",
        }

    try:
        commit_plan, child_batches, commit_snapshot = _hydrate_parent_execution_state(
            trace_db=trace_db,
            parent_run_id=normalized_parent_run_id,
        )
    except ValueError:
        return _build_parent_run_not_found_response(
            lane="parent_side_effects",
            parent_run_id=normalized_parent_run_id,
            requested_items=_normalize_requested_side_effects((approval_verdict or {}).get("approved_side_effects", [])),
            status="blocked",
            operator_context=_build_operator_context(
                principal_id=principal_id,
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
                session_id=session_id,
            ),
        )
    approved_side_effects = _normalize_requested_side_effects(
        (approval_verdict or {}).get("approved_side_effects", [])
    )
    if not approved_side_effects:
        return {
            "status": "invalid_input",
            "reason": "approved_side_effects_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    validation_error = _validate_write_request_execution(
        trace_db=trace_db,
        lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        operator_context=operator_context,
    )
    if validation_error is not None:
        _maybe_record_recovery_signal(
            trace_db=trace_db,
            lane="parent_side_effects",
            parent_run_id=normalized_parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            reason=str(validation_error.get("reason", "") or "execution_blocked"),
            operator_context=operator_context,
        )
        return validation_error

    parent_side_effects = _invoke_parent_dispatch(
        {
            "trace_db": trace_db,
            "parent_run_id": normalized_parent_run_id,
            "commit_plan": commit_plan,
            "runtime_config": runtime_config,
            "child_batches": child_batches,
            "approved_side_effects": approved_side_effects,
            "approval_verdict": approval_verdict,
            "execution_lease": execution_lease,
            "require_explicit_approval": True,
            "handlers": _build_parent_dispatch_handlers(),
        }
    )
    stage_results = {
        "publish": parent_side_effects.get("publish_result"),
        "readback": parent_side_effects.get("readback_result"),
        "settlement": parent_side_effects.get("settlement_result"),
        "archive": parent_side_effects.get("archive_result"),
    }
    applied_side_effects = [
        stage_name
        for stage_name, payload in stage_results.items()
        if stage_name in approved_side_effects and dict(payload or {}).get("status") == "applied"
    ]
    blocked_side_effects = [
        stage_name
        for stage_name, payload in stage_results.items()
        if stage_name in approved_side_effects and dict(payload or {}).get("status") != "applied"
    ]
    execution_receipt = _record_control_plane_execution_receipt(
        trace_db=trace_db,
        lane="parent_side_effects",
        execution_tool="execute_approved_parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        execution_status="applied" if not blocked_side_effects else "partial",
        applied_operations=applied_side_effects,
        blocked_operations=blocked_side_effects,
        result_summary={
            "tool_calls": list(parent_side_effects.get("tool_calls", [])),
            "stage_results": stage_results,
        },
        operator_context=operator_context,
    )
    _record_lease_transition(
        trace_db=trace_db,
        lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        next_status="consumed",
        reason="execution_receipt_recorded",
        operator_context=operator_context,
    )
    _maybe_record_recovery_signal(
        trace_db=trace_db,
        lane="parent_side_effects",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        reason="partial_execution" if blocked_side_effects else "",
        operator_context=operator_context,
    )
    return {
        "status": "ok",
        "lane": "parent_side_effects",
        "parent_run_id": normalized_parent_run_id,
        "execution_mode": "bounded_write",
        "approved_scope": "approved_parent_side_effects_only",
        "approved_side_effects": approved_side_effects,
        "applied_side_effects": applied_side_effects,
        "blocked_side_effects": blocked_side_effects,
        "commit_snapshot": commit_snapshot,
        "stage_results": stage_results,
        "tool_calls": list(parent_side_effects.get("tool_calls", [])),
        "execution_receipt": execution_receipt,
    }


def preview_parent_kb_reconcile(
    *,
    runtime_config: dict,
    parent_run_id: str,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """为既有 parent run 构造 parent KB reconcile preview 与审批 bundle（纯预览，无副作用）。"""
    trace_db = _require_fact_db(runtime_config)

    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return {
            "status": "invalid_input",
            "reason": "parent_run_id_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )

    try:
        preview, reason_codes, observed_budget, requested_budget = _build_parent_kb_reconcile_preview(
            trace_db=trace_db,
            runtime_config=runtime_config,
            parent_run_id=normalized_parent_run_id,
            operator_context=operator_context,
        )
    except sqlite3.OperationalError:
        return {
            "status": "unavailable",
            "reason": "parent_kb_reconcile_preview_unavailable",
            "lane": "parent_kb_reconcile",
            "parent_run_id": normalized_parent_run_id,
        }
    request_id = _build_control_plane_request_id(
        lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        operations=list(CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS),
    )
    approval_request = build_control_plane_parent_kb_reconcile_approval_request(
        preview=preview,
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        request_id=request_id,
        operator_context=operator_context,
    )
    reviewed_at = datetime.now().astimezone().isoformat()
    verdict = "approved" if not reason_codes else "rejected"
    approval_verdict = build_control_plane_parent_kb_reconcile_approval_verdict(
        approval_request=approval_request,
        verdict=verdict,
        reason_codes=reason_codes,
        approved_operations=list(CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS) if verdict == "approved" else [],
        reviewed_at=reviewed_at,
        request_id=request_id,
        operator_context=operator_context,
    )
    execution_lease = _build_parent_kb_reconcile_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        requested_budget=requested_budget,
        operator_context=operator_context,
    )
    return {
        "status": "ok",
        "lane": "parent_kb_reconcile",
        "request_id": request_id,
        "parent_run_id": normalized_parent_run_id,
        "preview": preview,
        "approval_request": approval_request,
        "approval_verdict": approval_verdict,
        "execution_lease": execution_lease,
    }


def execute_approved_parent_kb_reconcile(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """在 approval-gated bounded write lane 上执行 parent KB reconcile。"""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    init_trace_db(trace_db)
    _ensure_materialized_write_lifecycle(trace_db, lane="parent_kb_reconcile", parent_run_id=parent_run_id)

    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return {
            "status": "invalid_input",
            "reason": "parent_run_id_required",
        }

    approved_operations = list(approval_verdict.get("approved_operations", []) or [])
    if "kb_reconcile" not in approved_operations:
        return {
            "status": "invalid_input",
            "reason": "approved_operations_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "").strip()
    if not request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
        }
    _record_control_plane_approval_bundle(
        trace_db=trace_db,
        lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        approval_request=_build_minimal_approval_request(
            request_id=request_id,
            lane="parent_kb_reconcile",
            parent_run_id=normalized_parent_run_id,
            operator_context=operator_context,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
        ),
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
    )
    validation_error = _validate_write_request_execution(
        trace_db=trace_db,
        lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        operator_context=operator_context,
    )
    if validation_error is not None:
        _maybe_record_recovery_signal(
            trace_db=trace_db,
            lane="parent_kb_reconcile",
            parent_run_id=normalized_parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            reason=str(validation_error.get("reason", "") or "execution_blocked"),
            operator_context=operator_context,
        )
        return validation_error

    result = _execution_adapters.invoke_parent_kb_reconcile(
        {
            "trace_db": trace_db,
            "parent_run_id": normalized_parent_run_id,
            "runtime_config": runtime_config,
        }
    )
    execution_status = str(result.get("status", "") or "unknown")
    execution_receipt = _record_control_plane_execution_receipt(
        trace_db=trace_db,
        lane="parent_kb_reconcile",
        execution_tool="execute_approved_parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        execution_status=execution_status,
        applied_operations=["kb_reconcile"] if execution_status == "applied" else [],
        blocked_operations=[] if execution_status == "applied" else ["kb_reconcile"],
        result_summary={
            "reason": str(result.get("reason", "") or ""),
            "delivery_mode": str(result.get("delivery_mode", "") or ""),
            "commit_status": str(result.get("commit_status", "") or ""),
        },
        operator_context=operator_context,
    )
    _record_lease_transition(
        trace_db=trace_db,
        lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        next_status="consumed",
        reason="execution_receipt_recorded",
        operator_context=operator_context,
    )
    _maybe_record_recovery_signal(
        trace_db=trace_db,
        lane="parent_kb_reconcile",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        reason="" if execution_status == "applied" else "kb_reconcile_blocked",
        operator_context=operator_context,
    )
    return {
        "status": "ok" if execution_status == "applied" else execution_status,
        "lane": "parent_kb_reconcile",
        "parent_run_id": normalized_parent_run_id,
        "execution_mode": "bounded_write",
        "approved_scope": "approved_parent_kb_reconcile_only",
        "approved_operations": approved_operations,
        "applied_operations": ["kb_reconcile"] if execution_status == "applied" else [],
        "blocked_operations": [] if execution_status == "applied" else ["kb_reconcile"],
        "result": result,
        "execution_receipt": execution_receipt,
    }


def preview_taskforge_inbox_batch_apply(
    *,
    runtime_config: dict,
    limit: int = 20,
    accept_threshold: int = 85,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """Build preview and approval bundle for TaskForge inbox batch apply（纯预览，无副作用）。"""
    trace_db = _require_fact_db(runtime_config)
    normalized_limit = max(int(limit or 20), 1)
    normalized_accept_threshold = max(int(accept_threshold or 85), 0)
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    preview = execute_taskforge_inbox_batch(
        trace_db,
        limit=normalized_limit,
        accept_threshold=normalized_accept_threshold,
        apply_changes=False,
    )
    preview_payload = {
        "contract_name": "taskforge_inbox_batch_preview_v1",
        "lane": "taskforge_inbox_batch",
        "run_id": str(preview.get("run_id", "") or ""),
        "requested_operations": list(CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS),
        "selection_window": {
            "limit": normalized_limit,
            "accept_threshold": normalized_accept_threshold,
        },
        "summary": dict(preview.get("summary", {}) or {}),
        "decisions": list(preview.get("decisions", []) or []),
        **({"operator_context": operator_context} if operator_context else {}),
    }
    observed_budget = {
        "candidate_accept_count": int(((preview.get("summary", {}) or {}).get("candidate_accept_count", 0) or 0)),
        "candidate_reject_count": int(((preview.get("summary", {}) or {}).get("candidate_reject_count", 0) or 0)),
        "candidate_hold_count": int(((preview.get("summary", {}) or {}).get("candidate_hold_count", 0) or 0)),
        "total_count": int(((preview.get("summary", {}) or {}).get("total_count", 0) or 0)),
    }
    requested_budget = {
        "requested_operation_count": 1,
        "requested_operations": list(CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS),
        "selection_window": {
            "limit": normalized_limit,
            "accept_threshold": normalized_accept_threshold,
        },
    }
    request_id = _build_control_plane_request_id(
        lane="taskforge_inbox_batch",
        parent_run_id=str(preview_payload.get("run_id", "") or ""),
        operations=list(CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS),
    )
    approval_request = build_control_plane_taskforge_inbox_batch_approval_request(
        preview=preview_payload,
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        request_id=request_id,
        operator_context=operator_context,
    )
    reason_codes = _build_taskforge_inbox_batch_reason_codes(preview_payload)
    reviewed_at = datetime.now().astimezone().isoformat()
    approval_verdict = build_control_plane_taskforge_inbox_batch_approval_verdict(
        approval_request=approval_request,
        verdict=(
            "preview_only"
            if _is_hermes_scoped_operator(
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
            )
            else ("approved" if not reason_codes else "rejected")
        ),
        reason_codes=(
            ["hermes_preview_stateless"]
            if _is_hermes_scoped_operator(
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
            )
            else reason_codes
        ),
        approved_operations=(
            []
            if _is_hermes_scoped_operator(
                capability_profile=capability_profile,
                cockpit_name=cockpit_name,
            )
            else (list(CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS) if not reason_codes else [])
        ),
        reviewed_at=reviewed_at,
        request_id=request_id,
        operator_context=operator_context,
    )
    execution_lease = _build_taskforge_inbox_batch_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        requested_budget=requested_budget,
        operator_context=operator_context,
    )
    return {
        "status": "ok",
        "lane": "taskforge_inbox_batch",
        "request_id": request_id,
        "parent_run_id": str(preview_payload.get("run_id", "") or ""),
        "preview": preview_payload,
        "approval_request": approval_request,
        "approval_verdict": approval_verdict,
        "execution_lease": execution_lease,
    }


def execute_approved_taskforge_inbox_batch_apply(
    *,
    runtime_config: dict,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """Execute approval-gated TaskForge inbox batch apply."""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    _ensure_materialized_write_lifecycle(trace_db, lane="taskforge_inbox_batch", parent_run_id=parent_run_id)

    normalized_parent_run_id = str(parent_run_id or "").strip()
    if not normalized_parent_run_id:
        return {
            "status": "invalid_input",
            "reason": "parent_run_id_required",
        }
    approved_operations = list(approval_verdict.get("approved_operations", []) or [])
    if "apply_inbox_batch" not in approved_operations:
        return {
            "status": "invalid_input",
            "reason": "approved_operations_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "").strip()
    if not request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
        }
    _record_control_plane_approval_bundle(
        trace_db=trace_db,
        lane="taskforge_inbox_batch",
        parent_run_id=normalized_parent_run_id,
        approval_request=_build_minimal_approval_request(
            request_id=request_id,
            lane="taskforge_inbox_batch",
            parent_run_id=normalized_parent_run_id,
            operator_context=operator_context,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
        ),
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
    )
    validation_error = _validate_write_request_execution(
        trace_db=trace_db,
        lane="taskforge_inbox_batch",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        operator_context=operator_context,
    )
    if validation_error is not None:
        _maybe_record_recovery_signal(
            trace_db=trace_db,
            lane="taskforge_inbox_batch",
            parent_run_id=normalized_parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            reason=str(validation_error.get("reason", "") or "execution_blocked"),
            operator_context=operator_context,
        )
        return validation_error

    selection_window = dict(
        execution_lease.get("selection_window", {}) or approval_verdict.get("selection_window", {}) or {}
    )
    result = execute_taskforge_inbox_batch(
        trace_db,
        limit=max(int(selection_window.get("limit", 20) or 20), 1),
        accept_threshold=max(int(selection_window.get("accept_threshold", 85) or 85), 0),
        apply_changes=True,
    )
    applied_count = int(((result.get("summary", {}) or {}).get("accepted_count", 0) or 0)) + int(
        ((result.get("summary", {}) or {}).get("rejected_count", 0) or 0)
    )
    execution_status = "applied" if applied_count > 0 else "blocked"
    execution_receipt = _record_control_plane_execution_receipt(
        trace_db=trace_db,
        lane="taskforge_inbox_batch",
        execution_tool="execute_approved_taskforge_inbox_batch_apply",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        execution_status=execution_status,
        applied_operations=["apply_inbox_batch"] if execution_status == "applied" else [],
        blocked_operations=[] if execution_status == "applied" else ["apply_inbox_batch"],
        result_summary={
            "selection_window": selection_window,
            "summary": dict(result.get("summary", {}) or {}),
            "run_record": dict(result.get("run_record", {}) or {}),
        },
        operator_context=operator_context,
    )
    _record_lease_transition(
        trace_db=trace_db,
        lane="taskforge_inbox_batch",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        next_status="consumed",
        reason="execution_receipt_recorded",
        operator_context=operator_context,
    )
    _maybe_record_recovery_signal(
        trace_db=trace_db,
        lane="taskforge_inbox_batch",
        parent_run_id=normalized_parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        reason="" if execution_status == "applied" else "taskforge_inbox_batch_no_changes_applied",
        operator_context=operator_context,
    )
    return {
        "status": "ok" if execution_status == "applied" else execution_status,
        "lane": "taskforge_inbox_batch",
        "parent_run_id": normalized_parent_run_id,
        "execution_mode": "bounded_write",
        "approved_scope": "approved_taskforge_inbox_batch_apply_only",
        "approved_operations": approved_operations,
        "applied_operations": ["apply_inbox_batch"] if execution_status == "applied" else [],
        "blocked_operations": [] if execution_status == "applied" else ["apply_inbox_batch"],
        "result": result,
        "execution_receipt": execution_receipt,
    }


def preview_world_intelligence_governance_actions(
    *,
    runtime_config: dict,
    fact_db_path: str,
    actions: list[dict],
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """为情报治理动作生成 approval bundle（纯预览，不写 control-plane audit）。"""
    _require_fact_db(runtime_config)
    normalized_fact_db_path = str(fact_db_path or "").strip()
    if not normalized_fact_db_path:
        return {
            "status": "invalid_input",
            "reason": "fact_db_path_required",
        }
    normalized_actions = [dict(item) for item in list(actions or [])]
    if not normalized_actions:
        return {
            "status": "invalid_input",
            "reason": "actions_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    domain_preview = _services_preview_governance(
        normalized_fact_db_path,
        actions=normalized_actions,
        actor=str(principal_id or cockpit_name or "").strip(),
    )
    preview_ok = str(domain_preview.get("status") or "") == "ok"
    ready_count = int((domain_preview.get("summary") or {}).get("ready_count", 0) or 0)
    # 统一口径：request_id 与 content_fingerprint 均基于确定性 JSON 序列化，
    # 确保不同客户端对同一语义 action 集合产生一致的 request_id
    canonical_actions_json = json.dumps(normalized_actions, sort_keys=True, ensure_ascii=False, default=str)
    content_fingerprint = hashlib.sha1(canonical_actions_json.encode("utf-8")).hexdigest()
    parent_key = content_fingerprint[:12]
    request_id = _build_control_plane_request_id(
        lane="world_intelligence_governance",
        parent_run_id=f"gov:{parent_key}",
        operations=["apply_governance_actions"],
    )
    approval_request = {
        "contract_name": "control_plane_world_intelligence_governance_approval_request_v1",
        "lane": "world_intelligence_governance",
        "request_id": request_id,
        "requested_operations": ["apply_governance_actions"],
        "requested_budget": {"action_count": len(normalized_actions), "ready_count": ready_count},
        "observed_budget": {"action_count": len(normalized_actions)},
        "content_fingerprint": content_fingerprint,
        "operator_context": operator_context,
    }
    reason_codes: list[str] = []
    if not preview_ok:
        reason_codes.append("domain_preview_unavailable")
    if ready_count <= 0:
        reason_codes.append("no_ready_actions")
    reviewed_at = datetime.now().astimezone().isoformat()
    verdict = "approved" if not reason_codes else "rejected"
    approval_verdict = {
        "contract_name": "control_plane_world_intelligence_governance_approval_verdict_v1",
        "lane": "world_intelligence_governance",
        "request_id": request_id,
        "verdict": verdict,
        "reason_codes": reason_codes,
        "approved_operations": ["apply_governance_actions"] if verdict == "approved" else [],
        "reviewed_at": reviewed_at,
        "content_fingerprint": content_fingerprint,
        "operator_context": operator_context,
    }
    issued_at = datetime.now().astimezone()
    lease_id = hashlib.sha1(
        f"{request_id}:apply_governance_actions".encode("utf-8")
    ).hexdigest()[:16]
    execution_lease = {
        "contract_name": "control_plane_world_intelligence_governance_execution_lease_v1",
        "lane": "world_intelligence_governance",
        "request_id": request_id,
        "lease_id": lease_id,
        "lease_status": "active" if verdict == "approved" else "not_issued",
        "issued_at": issued_at.isoformat() if verdict == "approved" else "",
        "expires_at": (issued_at + timedelta(minutes=20)).isoformat() if verdict == "approved" else "",
        "remaining_budget": {"action_count": len(normalized_actions)} if verdict == "approved" else {},
        "operator_context": operator_context,
    }
    return {
        "status": "ok",
        "lane": "world_intelligence_governance",
        "request_id": request_id,
        "preview": domain_preview,
        "approval_request": approval_request,
        "approval_verdict": approval_verdict,
        "execution_lease": execution_lease,
    }


def execute_approved_world_intelligence_governance_actions(
    *,
    runtime_config: dict,
    fact_db_path: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict],
    approval_verdict: dict,
    execution_lease: dict,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """通过 control-plane bounded write lane 执行已审批的情报治理动作。"""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    normalized_fact_db_path = str(fact_db_path or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_actions = [dict(item) for item in list(actions or [])]
    if not normalized_fact_db_path:
        return {
            "status": "invalid_input",
            "reason": "fact_db_path_required",
        }
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
        }
    if not normalized_reviewed_by:
        return {
            "status": "invalid_input",
            "reason": "reviewed_by_required",
        }
    if not normalized_reason:
        return {
            "status": "invalid_input",
            "reason": "reason_required",
        }
    if not normalized_actions:
        return {
            "status": "invalid_input",
            "reason": "actions_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    # ── 审批/租约有效性校验 ──
    # 空 approval_verdict 不能静默当成已审批；缺 verdict=approved 应返回明确原因
    if not approval_verdict or not isinstance(approval_verdict, dict):
        return {"status": "blocked", "reason": "approval_verdict_not_approved"}
    if str(approval_verdict.get("verdict", "") or "") != "approved":
        return {"status": "blocked", "reason": "approval_verdict_not_approved"}
    # L2 治理是「批准特定操作」的；必须包含 apply_governance_actions
    approved_operations = list(approval_verdict.get("approved_operations", []) or [])
    if "apply_governance_actions" not in approved_operations:
        return {"status": "blocked", "reason": "approved_operations_required"}
    # 空 execution_lease 不能静默当成有效租约；缺 lease_status=active 应返回明确原因
    if not execution_lease or not isinstance(execution_lease, dict):
        return {"status": "blocked", "reason": "execution_lease_not_active"}
    if str(execution_lease.get("lease_status", "") or "") != "active":
        return {"status": "blocked", "reason": "execution_lease_not_active"}

    # ── request_id 一致性校验与回填 ──
    # 顶层 request_id 是 canonical id；
    # nested request_id 非空但与顶层不一致 → 在写 ledger 前拒绝；
    # nested request_id 缺失 → 回填顶层 request_id。
    _nested_av_req = str(approval_verdict.get("request_id", "")).strip()
    _nested_el_req = str(execution_lease.get("request_id", "")).strip()
    if _nested_av_req and _nested_av_req != normalized_request_id:
        return {"status": "blocked", "reason": "request_id_mismatch",
                "request_id": normalized_request_id}
    if _nested_el_req and _nested_el_req != normalized_request_id:
        return {"status": "blocked", "reason": "request_id_mismatch",
                "request_id": normalized_request_id}
    if not _nested_av_req:
        approval_verdict = {**approval_verdict, "request_id": normalized_request_id}
    if not _nested_el_req:
        execution_lease = {**execution_lease, "request_id": normalized_request_id}
    # content_fingerprint 缺失时从 actions 计算补入，保证第一次执行后 replay 不会因
    # 空 fingerprint 被 request_fingerprint_mismatch 误杀
    if not str(approval_verdict.get("content_fingerprint", "")).strip():
        _actions_json = json.dumps(normalized_actions, sort_keys=True, ensure_ascii=False, default=str)
        _content_fingerprint = hashlib.sha1(_actions_json.encode("utf-8")).hexdigest()
        approval_verdict = {**approval_verdict, "content_fingerprint": _content_fingerprint}

    # parent_run_id 使用 canonical request_id（已完成校验/回填）
    parent_run_id = normalized_request_id
    _ensure_materialized_write_lifecycle(
        trace_db, lane="world_intelligence_governance", parent_run_id=parent_run_id
    )
    effective_request_id = normalized_request_id
    pre_statuses = list_control_plane_write_lane_statuses(
        trace_db,
        lane="world_intelligence_governance",
        parent_run_id=parent_run_id,
        limit=100,
    )
    pre_existing = next((item for item in pre_statuses if item.get("request_id") == effective_request_id), None)
    if pre_existing is not None and str(pre_existing.get("execution_status", "") or "") != "pending":
        # 校验重放内容的 fingerprint，防止不同 payload 复用同一 request_id
        incoming_fingerprint = hashlib.sha1(
            json.dumps(normalized_actions, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
        ).hexdigest()
        verdict_events = list_control_plane_write_audit_events(
            trace_db,
            lane="world_intelligence_governance",
            parent_run_id=parent_run_id,
            event_types=["approval_verdict"],
            limit=20,
        )
        stored_verdict = next(
            (dict(item.get("payload") or {}) for item in verdict_events
             if str(item.get("request_id") or "") == effective_request_id),
            {},
        )
        stored_fingerprint = str(stored_verdict.get("content_fingerprint", "") or "")
        if not stored_fingerprint or stored_fingerprint != incoming_fingerprint:
            return {
                "status": "blocked",
                "reason": "request_fingerprint_mismatch",
                "request_id": effective_request_id,
            }
        receipt_events = list_control_plane_write_audit_events(
            trace_db,
            lane="world_intelligence_governance",
            parent_run_id=parent_run_id,
            event_types=["execution_receipt"],
            limit=20,
        )
        matched_receipt = next(
            (dict(item.get("payload") or {}) for item in receipt_events
             if str(item.get("request_id") or "") == effective_request_id),
            {},
        )
        return {
            "status": "ok",
            "lane": "world_intelligence_governance",
            "execution_mode": "idempotent_replay",
            "request_id": effective_request_id,
            "domain_result": {"status": "ok", "message": "idempotent replay — request already executed"},
            "execution_receipt": {
                "request_id": effective_request_id,
                "execution_status": pre_existing.get("execution_status"),
                "applied_operations": matched_receipt.get("applied_operations", []),
                "execution_id": matched_receipt.get("execution_id", pre_existing.get("execution_id", "")),
            },
            "applied_operations": [],
            "blocked_operations": [],
        }
    # ── Terminal 状态守卫 ──
    # 不能通过重新记录 approval bundle 复活已取消/终止的 request
    # 因为 _record_control_plane_approval_bundle 写入的新事件时间戳更晚，
    # 会覆盖已存在的 cancellation/terminal 状态，导致后续校验误判为合法。
    if pre_existing is not None:
        _req_status = str(pre_existing.get("request_status", "") or "")
        _lease_status = str(pre_existing.get("lease_status", "") or "")
        # ── request_status terminal ──
        if _req_status == "cancelled":
            return {
                "status": "blocked",
                "reason": "approval_request_cancelled",
                "request_id": effective_request_id,
            }
        if _req_status in ("executed", "rejected"):
            return {
                "status": "blocked",
                "reason": f"approval_request_{_req_status}",
                "request_id": effective_request_id,
            }
        # ── lease_status terminal ──
        # ledger 也将 expired/revoked/consumed 定义为 terminal，
        # 不能通过写入新 execution_lease(active) 复活终态租约。
        if _lease_status == "expired":
            return {
                "status": "blocked",
                "reason": "execution_lease_expired",
                "request_id": effective_request_id,
            }
        if _lease_status == "revoked":
            return {
                "status": "blocked",
                "reason": "execution_lease_revoked",
                "request_id": effective_request_id,
            }
        if _lease_status == "consumed":
            return {
                "status": "blocked",
                "reason": "execution_lease_consumed",
                "request_id": effective_request_id,
            }
    _record_control_plane_approval_bundle(
        trace_db=trace_db,
        lane="world_intelligence_governance",
        parent_run_id=parent_run_id,
        approval_request=_build_minimal_approval_request(
            request_id=effective_request_id,
            lane="world_intelligence_governance",
            parent_run_id=parent_run_id,
            operator_context=operator_context,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
        ),
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
    )
    validation_error = _validate_write_request_execution(
        trace_db=trace_db,
        lane="world_intelligence_governance",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        operator_context=operator_context,
    )
    if validation_error is not None:
        _maybe_record_recovery_signal(
            trace_db=trace_db,
            lane="world_intelligence_governance",
            parent_run_id=parent_run_id,
            approval_verdict=approval_verdict,
            execution_lease=execution_lease,
            reason=str(validation_error.get("reason", "") or "execution_blocked"),
            operator_context=operator_context,
        )
        return validation_error
    domain_result = _services_execute_governance(
        normalized_fact_db_path,
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        actions=normalized_actions,
    )
    domain_status = str(domain_result.get("status") or "")
    domain_summary = dict(domain_result.get("summary") or {})
    domain_success_count = _safe_int(domain_summary.get("success_count"))
    domain_failed_count = _safe_int(domain_summary.get("failed_count"))
    retry_actions = _collect_governance_retry_actions(domain_result)
    if domain_status == "ok":
        execution_status = "applied"
    elif domain_status == "partial":
        execution_status = "partial"
    else:
        execution_status = "failed"
    applied_operations = (
        ["apply_governance_actions"]
        if execution_status == "applied" or (execution_status == "partial" and domain_success_count > 0)
        else []
    )
    blocked_operations = (
        []
        if execution_status == "applied"
        else ["apply_governance_actions"]
    )
    execution_receipt = _record_control_plane_execution_receipt(
        trace_db=trace_db,
        lane="world_intelligence_governance",
        execution_tool="execute_approved_world_intelligence_governance_actions",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        execution_status=execution_status,
        applied_operations=applied_operations,
        blocked_operations=blocked_operations,
        result_summary={
            "domain_status": domain_status,
            "request_id": normalized_request_id,
            "action_count": len(normalized_actions),
            "success_count": domain_success_count,
            "failed_count": domain_failed_count,
            "version_conflict_count": _safe_int(domain_summary.get("version_conflict_count")),
            "retryable_conflict_count": _safe_int(domain_summary.get("retryable_conflict_count")),
        },
        operator_context=operator_context,
    )
    _record_lease_transition(
        trace_db=trace_db,
        lane="world_intelligence_governance",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        next_status="consumed",
        reason="execution_receipt_recorded",
        operator_context=operator_context,
    )
    _maybe_record_recovery_signal(
        trace_db=trace_db,
        lane="world_intelligence_governance",
        parent_run_id=parent_run_id,
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        reason="" if execution_status == "applied" else f"governance_execution_{execution_status}",
        operator_context=operator_context,
    )
    return {
        "status": "ok" if execution_status == "applied" else domain_status,
        "lane": "world_intelligence_governance",
        "request_id": normalized_request_id,
        "execution_mode": "bounded_write",
        "approved_scope": "world_intelligence_governance_actions_only",
        "applied_operations": applied_operations,
        "blocked_operations": blocked_operations,
        "domain_result": domain_result,
        "retry_actions": retry_actions,
        "retryable_conflict_count": len(retry_actions),
        "execution_receipt": execution_receipt,
    }


def _require_fact_db(runtime_config: dict) -> str:
    trace_db = str(((runtime_config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not trace_db:
        raise ValueError("state.fact_db 未配置，无法执行控制平面 bounded protocol")
    return trace_db


def _normalize_requested_side_effects(requested_side_effects: list[str] | str) -> list[str]:
    if isinstance(requested_side_effects, str):
        raw_items = [
            item.strip()
            for item in str(requested_side_effects or "").replace("|", ",").replace(" ", ",").split(",")
        ]
    else:
        raw_items = [str(item or "").strip() for item in list(requested_side_effects or [])]
    normalized: list[str] = []
    for stage_name in CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES:
        if stage_name in raw_items and stage_name not in normalized:
            normalized.append(stage_name)
    return normalized


def _safe_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _collect_governance_retry_actions(domain_result: dict) -> list[dict]:
    retry_actions: list[dict] = []
    for item in list(domain_result.get("action_results") or domain_result.get("items") or []):
        if not isinstance(item, dict):
            continue
        retry_action = item.get("retry_action")
        if isinstance(retry_action, dict):
            retry_actions.append(
                {
                    "index": item.get("index"),
                    "action_type": str(item.get("action_type") or ""),
                    "reason": str(item.get("reason") or ""),
                    "retry_action": dict(retry_action),
                    "retry_recommendation": str(item.get("retry_recommendation") or ""),
                }
            )
    return retry_actions


def _hydrate_parent_execution_state(*, trace_db: str, parent_run_id: str) -> tuple[dict, list[dict], dict]:
    commit_audit = get_shadow_daily_commit_run_audit(trace_db, parent_run_id)
    if commit_audit is None:
        raise ValueError(f"未找到 parent commit audit: {parent_run_id}")
    serial_audit = get_shadow_daily_serial_run_audit(trace_db, parent_run_id)
    if serial_audit is None:
        raise ValueError(f"未找到 parent serial audit: {parent_run_id}")

    child_batches = list(serial_audit.get("batches", []) or [])
    settlement_by_batch_index: dict[int, dict[str, dict]] = {}
    for batch in child_batches:
        batch_index = int(batch.get("batch_index", 0) or 0)
        child_run_id = str(batch.get("child_run_id", "") or "").strip()
        if batch_index <= 0 or not child_run_id:
            continue
        settlement_audit = get_event_settlement_run_audit(trace_db, child_run_id) or {}
        settlement_by_batch_index[batch_index] = {
            str(event.get("event_id", "") or "").strip(): dict(event)
            for event in list(settlement_audit.get("events", []) or [])
            if str(event.get("event_id", "") or "").strip()
        }

    summary = _normalize_commit_summary(commit_audit)
    items: list[dict] = []
    published_articles: list[dict] = []
    published_archive_records: list[dict] = []
    for raw_item in list(commit_audit.get("items", []) or []):
        item = dict(raw_item)
        batch_index = int(item.get("source_batch_index", 0) or 0)
        event_id = str(item.get("event_id", "") or "").strip()
        settlement_event = dict((settlement_by_batch_index.get(batch_index) or {}).get(event_id, {}) or {})
        item["publish_selected"] = bool(item.get("publish_selected"))
        item["summary"] = str(item.pop("summary_text", "") or "")
        item["planned_readback_article_ids"] = [
            str(member.get("article_id", "") or "").strip()
            for member in list(settlement_event.get("members", []) or [])
            if member.get("would_readback") and str(member.get("article_id", "") or "").strip()
        ]
        items.append(item)
        if item["publish_selected"]:
            published_articles.append(_build_published_article(trace_db=trace_db, item=item))
        if item["publish_selected"] and str(item.get("archive_decision", "") or "") in {"archived", "promote_candidate"}:
            published_archive_records.append(_build_archive_record(trace_db=trace_db, item=item))

    published_articles.sort(key=lambda article: int(article.get("publish_rank", 0) or 0) or 999999)
    published_archive_records.sort(key=lambda record: int(record.get("publish_rank", 0) or 0) or 999999)
    commit_snapshot = _build_commit_snapshot(summary=summary, requested_side_effects=[])
    return (
        {
            "summary": summary,
            "items": items,
            "published_articles": published_articles,
            "published_archive_records": published_archive_records,
        },
        child_batches,
        commit_snapshot,
    )


def _build_parent_run_not_found_response(
    *,
    lane: str,
    parent_run_id: str,
    requested_items: list[str],
    status: str,
    operator_context: dict | None = None,
) -> dict:
    contract_names = _parent_run_not_found_contract_names(lane)
    request_id = _build_control_plane_request_id(
        lane=lane,
        parent_run_id=parent_run_id,
        operations=requested_items or ["parent_run_lookup"],
    )
    approval_request = build_approval_request(
        contract_name=contract_names["approval_request"],
        lane=lane,
        parent_run_id=parent_run_id,
        requested_items=list(requested_items or []),
        request_id=request_id,
        state_snapshot={"parent_run_found": False},
        operator_context=operator_context,
    )
    approval_verdict = record_verdict(
        contract_name=contract_names["approval_verdict"],
        request=approval_request,
        verdict="rejected",
        reason_codes=["parent_run_not_found"],
        approved_items=[],
        reviewed_at=datetime.now().astimezone().isoformat(),
        request_id=request_id,
        operator_context=operator_context,
    )
    execution_lease = acquire_lease(
        contract_name=contract_names["execution_lease"],
        request=approval_request,
        verdict=approval_verdict,
        lease_id="",
        lease_status="not_issued",
        issued_at="",
        expires_at="",
        remaining_budget={},
        request_id=request_id,
        operator_context=operator_context,
    )
    return {
        "status": status,
        "reason": "parent_run_not_found",
        "lane": lane,
        "parent_run_id": parent_run_id,
        "approval_request": approval_request,
        "approval_verdict": approval_verdict,
        "execution_lease": execution_lease,
    }


def _parent_run_not_found_contract_names(lane: str) -> dict[str, str]:
    if lane == "parent_side_effects":
        return {
            "approval_request": CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
            "approval_verdict": CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
            "execution_lease": CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
        }
    return {
        "approval_request": f"{lane}_approval_request_v1",
        "approval_verdict": f"{lane}_approval_verdict_v1",
        "execution_lease": f"{lane}_execution_lease_v1",
    }


def _normalize_commit_summary(commit_audit: dict) -> dict:
    summary = {
        key: value
        for key, value in dict(commit_audit or {}).items()
        if key != "items"
    }
    for field_name in (
        "publish_ready",
        "readback_ready",
        "settlement_ready",
        "archive_ready",
        "commit_ready",
        "publish_applied",
        "readback_applied",
        "settlement_applied",
        "archive_applied",
        "kb_reconciled",
    ):
        summary[field_name] = bool(summary.get(field_name))
    return summary


def _build_published_article(*, trace_db: str, item: dict) -> dict:
    representative_article_id = str(item.get("representative_article_id", "") or "").strip()
    article_row = get_ingested_article(trace_db, representative_article_id) or {}
    payload = dict(article_row.get("payload", {}) or {})
    payload.setdefault("id", representative_article_id)
    payload.setdefault("event_id", str(item.get("event_id", "") or ""))
    payload.setdefault("summary", str(item.get("summary", "") or ""))
    payload["publish_rank"] = int(item.get("publish_rank", 0) or 0)
    return payload


def _build_archive_record(*, trace_db: str, item: dict) -> dict:
    representative_article_id = str(item.get("representative_article_id", "") or "").strip()
    article_row = get_ingested_article(trace_db, representative_article_id) or {}
    payload = dict(article_row.get("payload", {}) or {})
    published_at = payload.get("published_at", payload.get("published", ""))
    record = {
        "article_id": representative_article_id,
        "title": str(payload.get("title", item.get("event_title", "")) or ""),
        "url": str(payload.get("url", "") or ""),
        "source": str(payload.get("source", "") or ""),
        "published_at": str(published_at or ""),
        "score": int(item.get("score", 0) or 0),
        "ai_category": str(item.get("ai_category", "") or ""),
        "tags": list(payload.get("tags", []) or []),
        "merged_ids": list(payload.get("merged_ids", []) or []),
        "archive_reason": str(item.get("archive_reason", "") or ""),
        "promotion_status": str(item.get("archive_decision", "archived") or "archived"),
        "summary": str(item.get("summary", "") or ""),
        "content": str(payload.get("content", "") or ""),
        "publish_rank": int(item.get("publish_rank", 0) or 0),
    }
    return record


def _build_observed_budget(*, commit_plan: dict) -> dict:
    summary = dict(commit_plan.get("summary", {}) or {})
    return {
        "would_publish_count": int(summary.get("would_publish_count", 0) or 0),
        "published_readback_article_count": int(summary.get("published_readback_article_count", 0) or 0),
        "published_settle_event_count": int(summary.get("published_settle_event_count", 0) or 0),
        "published_archive_count": int(summary.get("published_archive_count", 0) or 0),
    }


def _build_requested_budget(*, commit_plan: dict, requested_side_effects: list[str]) -> dict:
    observed = _build_observed_budget(commit_plan=commit_plan)
    requested_budget = {
        "requested_side_effect_count": len(requested_side_effects),
        "requested_side_effects": list(requested_side_effects),
    }
    if "publish" in requested_side_effects:
        requested_budget["publish_count"] = observed["would_publish_count"]
    if "readback" in requested_side_effects:
        requested_budget["readback_article_count"] = observed["published_readback_article_count"]
    if "settlement" in requested_side_effects:
        requested_budget["settlement_event_count"] = observed["published_settle_event_count"]
    if "archive" in requested_side_effects:
        requested_budget["archive_export_count"] = observed["published_archive_count"]
    return requested_budget


def _collect_approval_reason_codes(
    *,
    parent_run_id: str,
    requested_side_effects: list[str],
    readiness: dict,
    commit_snapshot: dict,
) -> list[str]:
    reason_codes: list[str] = []
    if not requested_side_effects:
        reason_codes.append("requested_side_effects_required")
        return reason_codes
    if requested_side_effects != list(CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES[:len(requested_side_effects)]):
        reason_codes.append("requested_side_effect_chain_invalid")
    if str(readiness.get("status", "ok") or "ok") != "ok":
        reason_codes.append(str(readiness.get("reason", "side_effect_readiness_unavailable") or "side_effect_readiness_unavailable"))
    blocked_by = str(readiness.get("stage_blocked_by", "none") or "none")
    for stage_name in requested_side_effects:
        if commit_snapshot.get(f"{stage_name}_applied", False):
            reason_codes.append(f"{stage_name}_already_applied")
        if stage_name == "publish" and not commit_snapshot.get("publish_ready", False):
            reason_codes.append("publish_not_ready")
        if stage_name != "publish" and blocked_by in _execution_adapters.get_parent_dispatch_admission_blockers(stage_name):
            reason_codes.append(f"{stage_name}_blocked_by_{blocked_by}")
    if str((readiness.get("run_id", "") or "")).strip() not in {"", parent_run_id}:
        reason_codes.append("readiness_parent_run_mismatch")
    return list(dict.fromkeys(reason_codes))


def _build_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    requested_budget: dict,
    operator_context: dict | None = None,
) -> dict:
    if str(approval_verdict.get("verdict", "") or "") != "approved":
        return build_control_plane_parent_side_effect_execution_lease(
            approval_request=approval_request,
            approval_verdict=approval_verdict,
            lease_id="",
            lease_status="not_issued",
            issued_at="",
            expires_at="",
            remaining_budget={},
        )
    issued_at = datetime.now().astimezone()
    lease_scope = ",".join(list(approval_verdict.get("approved_side_effects", []) or []))
    lease_id = hashlib.sha1(
        f"{approval_request.get('parent_run_id', '')}:{lease_scope}".encode("utf-8")
    ).hexdigest()[:16]
    return build_control_plane_parent_side_effect_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        lease_id=lease_id,
        lease_status="active",
        issued_at=issued_at.isoformat(),
        expires_at=(issued_at + timedelta(minutes=20)).isoformat(),
        remaining_budget=requested_budget,
        request_id=str(approval_request.get("request_id", "") or ""),
        operator_context=operator_context,
    )


def _build_parent_kb_reconcile_preview(
    *,
    trace_db: str,
    runtime_config: dict,
    parent_run_id: str,
    operator_context: dict | None = None,
) -> tuple[dict, list[str], dict, dict]:
    commit_run = get_shadow_daily_commit_run_audit(trace_db, parent_run_id) or {}
    commit_snapshot = _build_commit_snapshot(summary=_normalize_commit_summary(commit_run), requested_side_effects=[])
    receipts_dir = (
        runtime_config.get("daily_commit", {}).get("parent_archive_receipts_dir")
        or str(Path(runtime_config.get("daily_commit", {}).get("parent_archive_staging_dir", "")).expanduser() / "receipts")
    )
    receipt = _execution_adapters.load_parent_kb_receipt(receipts_dir, parent_run_id) or {}
    expected_count = int(commit_run.get("published_archive_count", 0) or 0)
    imported_count = int(receipt.get("imported", 0) or 0)
    skipped_count = int(receipt.get("skipped", 0) or 0)
    failed_count = int(receipt.get("failed", 0) or 0)
    delivered_count = imported_count + skipped_count
    receipt_summary = {
        "receipts_dir": receipts_dir,
        "receipt_found": bool(receipt),
        "receipt_path": str(receipt.get("receipt_path", "") or ""),
        "receipt_run_id": str(receipt.get("run_id", "") or ""),
        "expected_count": expected_count,
        "imported_count": imported_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "delivered_count": delivered_count,
    }
    readiness = {
        "archive_applied": bool(commit_run.get("archive_applied")),
        "kb_reconciled": bool(commit_run.get("kb_reconciled")),
        "commit_status": str(commit_run.get("commit_status", "") or ""),
        "receipt_found": bool(receipt),
    }
    preview = build_control_plane_parent_kb_reconcile_preview(
        parent_run_id=parent_run_id,
        commit_state=commit_snapshot,
        receipt_summary=receipt_summary,
        readiness=readiness,
        operator_context=operator_context,
    )
    reason_codes: list[str] = []
    if not commit_run:
        reason_codes.append("parent_run_not_found")
    if not bool(commit_run.get("archive_applied")):
        reason_codes.append("parent_archive_not_applied")
    if bool(commit_run.get("kb_reconciled")):
        reason_codes.append("parent_kb_already_reconciled")
    if not receipt:
        reason_codes.append("parent_kb_receipt_missing")
    elif str(receipt.get("run_id", "") or "") != parent_run_id:
        reason_codes.append("receipt_run_id_mismatch")
    elif failed_count > 0:
        reason_codes.append("parent_kb_import_failed")
    elif delivered_count < expected_count:
        reason_codes.append("parent_kb_receipt_incomplete")
    observed_budget = {
        "expected_archive_count": expected_count,
        "delivered_archive_count": delivered_count,
        "failed_archive_count": failed_count,
    }
    requested_budget = {
        "requested_operation_count": 1,
        "requested_operations": list(CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS),
    }
    return preview, list(dict.fromkeys(reason_codes)), observed_budget, requested_budget


def _build_parent_kb_reconcile_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    requested_budget: dict,
    operator_context: dict | None = None,
) -> dict:
    if str(approval_verdict.get("verdict", "") or "") != "approved":
        return build_control_plane_parent_kb_reconcile_execution_lease(
            approval_request=approval_request,
            approval_verdict=approval_verdict,
            lease_id="",
            lease_status="not_issued",
            issued_at="",
            expires_at="",
            remaining_budget={},
            request_id=str(approval_request.get("request_id", "") or ""),
        )
    issued_at = datetime.now().astimezone()
    lease_id = hashlib.sha1(
        f"{approval_request.get('parent_run_id', '')}:parent_kb_reconcile".encode("utf-8")
    ).hexdigest()[:16]
    return build_control_plane_parent_kb_reconcile_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        lease_id=lease_id,
        lease_status="active",
        issued_at=issued_at.isoformat(),
        expires_at=(issued_at + timedelta(minutes=20)).isoformat(),
        remaining_budget=requested_budget,
        request_id=str(approval_request.get("request_id", "") or ""),
        operator_context=operator_context,
    )


def _build_taskforge_inbox_batch_reason_codes(preview: dict) -> list[str]:
    summary = dict(preview.get("summary", {}) or {})
    total_count = int(summary.get("total_count", 0) or 0)
    candidate_accept_count = int(summary.get("candidate_accept_count", 0) or 0)
    candidate_reject_count = int(summary.get("candidate_reject_count", 0) or 0)
    reason_codes: list[str] = []
    if total_count <= 0:
        reason_codes.append("taskforge_inbox_empty")
    if candidate_accept_count + candidate_reject_count <= 0:
        reason_codes.append("taskforge_inbox_no_policy_candidates")
    return list(dict.fromkeys(reason_codes))


def _build_taskforge_inbox_batch_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    requested_budget: dict,
    operator_context: dict | None = None,
) -> dict:
    if str(approval_verdict.get("verdict", "") or "") != "approved":
        return build_control_plane_taskforge_inbox_batch_execution_lease(
            approval_request=approval_request,
            approval_verdict=approval_verdict,
            lease_id="",
            lease_status="not_issued",
            issued_at="",
            expires_at="",
            remaining_budget={},
            request_id=str(approval_request.get("request_id", "") or ""),
        )
    issued_at = datetime.now().astimezone()
    lease_id = hashlib.sha1(
        f"{approval_request.get('parent_run_id', '')}:taskforge_inbox_batch".encode("utf-8")
    ).hexdigest()[:16]
    return build_control_plane_taskforge_inbox_batch_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        lease_id=lease_id,
        lease_status="active",
        issued_at=issued_at.isoformat(),
        expires_at=(issued_at + timedelta(minutes=20)).isoformat(),
        remaining_budget=requested_budget,
        request_id=str(approval_request.get("request_id", "") or ""),
        operator_context=operator_context,
    )


def _build_operator_context(
    *,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    if not any(str(value or "").strip() for value in (principal_id, capability_profile, cockpit_name, session_id)):
        return {}
    normalized_principal_id = str(principal_id or "").strip() or "local-operator"
    normalized_capability_profile = str(capability_profile or CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE).strip()
    normalized_cockpit_name = str(cockpit_name or CONTROL_PLANE_DEFAULT_COCKPIT_NAME).strip()
    normalized_session_id = str(session_id or "").strip() or f"{normalized_cockpit_name}:{normalized_principal_id}"
    return {
        "principal_id": normalized_principal_id,
        "capability_profile": normalized_capability_profile,
        "cockpit_name": normalized_cockpit_name,
        "session_id": normalized_session_id,
    }


def _normalize_operator_context(operator_context: dict | None) -> dict:
    payload = dict(operator_context or {})
    if not payload:
        return {}
    return _build_operator_context(
        principal_id=str(payload.get("principal_id", "") or ""),
        capability_profile=str(payload.get("capability_profile", "") or ""),
        cockpit_name=str(payload.get("cockpit_name", "") or ""),
        session_id=str(payload.get("session_id", "") or ""),
    )


def _load_authoritative_operator_context(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    request_id: str,
) -> dict:
    normalized_request_id = str(request_id or "").strip()
    if not normalized_request_id:
        return {}
    items = list_control_plane_write_audit_events(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=200,
        event_types=["execution_lease", "approval_verdict", "approval_request"],
    )
    for item in items:
        if str(item.get("request_id", "") or "").strip() != normalized_request_id:
            continue
        payload = dict(item.get("payload", {}) or {})
        normalized = _normalize_operator_context(payload.get("operator_context", {}) or {})
        if normalized:
            return normalized
    return {}


def _is_hermes_scoped_operator(*, capability_profile: str = "", cockpit_name: str = "") -> bool:
    return (
        resolve_effective_capability_profile(
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
        )
        == "hermes_operator"
    )


def _ensure_materialized_write_lifecycle(trace_db: str, *, lane: str = "", parent_run_id: str = "") -> None:
    policy = build_control_plane_write_lifecycle_policy()
    if not bool(policy.get("auto_expire_active_leases")):
        return
    try:
        statuses = list_control_plane_write_lane_statuses(
            trace_db,
            lane=str(lane or "").strip(),
            parent_run_id=str(parent_run_id or "").strip(),
            limit=100,
        )
    except Exception:
        return
    for status in statuses:
        request_id = str(status.get("request_id", "") or "")
        if not request_id or status.get("lease_status") != "expired":
            continue
        _record_lifecycle_event(
            trace_db=trace_db,
            lane=str(status.get("lane", "") or ""),
            parent_run_id=str(status.get("parent_run_id", "") or ""),
            event_type="lease_transition",
            request_id=request_id,
            lease_id=str(status.get("lease_id", "") or ""),
            record_status="expired",
            payload={
                "request_id": request_id,
                "lease_id": str(status.get("lease_id", "") or ""),
                "next_status": "expired",
                "reason": "lease_timeout",
                "operator_context": dict(status.get("operator_context", {}) or {}),
                "event_id": f"lease_transition:{request_id}:expired",
            },
        )


def _validate_write_request_execution(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    operator_context: dict | None = None,
) -> dict | None:
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "").strip()
    if not request_id:
        return {
            "status": "blocked",
            "reason": "request_id_required",
        }
    statuses = list_control_plane_write_lane_statuses(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=100,
    )
    matched = next((item for item in statuses if item.get("request_id") == request_id), None)
    if matched is None:
        return {
            "status": "blocked",
            "reason": "approval_request_not_found",
        }
    if matched.get("request_status") == "cancelled":
        return {
            "status": "blocked",
            "reason": "approval_request_cancelled",
        }
    if matched.get("lease_status") in {"expired", "revoked"}:
        return {
            "status": "blocked",
            "reason": f"execution_lease_{matched.get('lease_status', 'invalid')}",
        }
    if str(matched.get("verdict", "") or "") != "approved":
        return {
            "status": "blocked",
            "reason": "approval_verdict_not_approved",
        }
    if str(matched.get("execution_status", "") or "") != "pending":
        return {
            "status": "blocked",
            "reason": "request_already_executed",
        }
    matched_operator_context = _normalize_operator_context(matched.get("operator_context", {}) or {})
    authoritative_operator_context = _load_authoritative_operator_context(
        trace_db=trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        request_id=request_id,
    )
    current_operator_context = _normalize_operator_context(operator_context or {})
    expected_operator_context = authoritative_operator_context or matched_operator_context
    if expected_operator_context and expected_operator_context != current_operator_context:
        return {
            "status": "blocked",
            "reason": "operator_context_mismatch",
        }
    return None


def _record_lifecycle_event(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    event_type: str,
    request_id: str,
    lease_id: str = "",
    execution_id: str = "",
    record_status: str = "",
    payload: dict | None = None,
) -> None:
    record_control_plane_write_audit_event(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type=event_type,
        payload=dict(payload or {}),
        request_id=request_id,
        lease_id=lease_id,
        execution_id=execution_id,
        record_status=record_status,
    )


def _record_lease_transition(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    next_status: str,
    reason: str,
    operator_context: dict | None = None,
) -> None:
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "").strip()
    lease_id = str(execution_lease.get("lease_id", "") or "").strip()
    if not request_id or not lease_id:
        return
    _record_lifecycle_event(
        trace_db=trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="lease_transition",
        request_id=request_id,
        lease_id=lease_id,
        record_status=str(next_status or "").strip(),
        payload={
            "request_id": request_id,
            "lease_id": lease_id,
            "next_status": str(next_status or "").strip(),
            "reason": str(reason or "").strip(),
            "operator_context": dict(operator_context or {}),
            "event_id": f"lease_transition:{request_id}:{str(next_status or '').strip()}",
        },
    )


def _maybe_record_recovery_signal(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    reason: str,
    operator_context: dict | None = None,
) -> None:
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "").strip()
    if not request_id:
        return
    normalized_reason = str(reason or "").strip()
    recovery_status = "recovery_pending" if normalized_reason else "recovery_not_needed"
    _record_lifecycle_event(
        trace_db=trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="recovery_action",
        request_id=request_id,
        lease_id=str(execution_lease.get("lease_id", "") or ""),
        record_status=recovery_status,
        payload={
            "request_id": request_id,
            "recovery_status": recovery_status,
            "reason": normalized_reason,
            "operator_context": dict(operator_context or {}),
            "event_id": f"recovery_action:{request_id}:{recovery_status}",
        },
    )


def inspect_parent_approval_ledger(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> dict:
    """读取 bounded write approval ledger。"""
    owner = _operator_workflow_owner
    if owner is None:
        from solo_agent.control_plane import operator_workflow_owner as owner

    return owner.inspect_parent_approval_ledger(
        runtime_config=runtime_config,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
    )


def inspect_parent_execution_receipts(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> dict:
    """读取 bounded write execution receipts。"""
    owner = _operator_workflow_owner
    if owner is None:
        from solo_agent.control_plane import operator_workflow_owner as owner

    return owner.inspect_parent_execution_receipts(
        runtime_config=runtime_config,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
    )


def control_plane_operator_actions(
    *,
    runtime_config: dict,
    limit: int = 10,
) -> dict:
    """汇总 operator 当前可处理的 bounded write actions。"""
    owner = _operator_workflow_owner
    if owner is None:
        from solo_agent.control_plane import operator_workflow_owner as owner

    return owner.control_plane_operator_actions(
        runtime_config=runtime_config,
        limit=limit,
    )


def control_plane_batch_governance(
    *,
    runtime_config: dict,
    limit: int = 10,
    lease_warning_minutes: int = 30,
) -> dict:
    """返回按 lane 聚合的 bounded write batch governance 摘要。"""
    owner = _operator_workflow_owner
    if owner is None:
        from solo_agent.control_plane import operator_workflow_owner as owner

    return owner.control_plane_batch_governance(
        runtime_config=runtime_config,
        limit=limit,
        lease_warning_minutes=lease_warning_minutes,
    )


def control_plane_guided_workflow(
    *,
    runtime_config: dict,
    limit: int = 10,
) -> dict:
    """返回 operator guided workflow。"""
    owner = _operator_workflow_owner
    if owner is None:
        from solo_agent.control_plane import operator_workflow_owner as owner

    return owner.control_plane_guided_workflow(
        runtime_config=runtime_config,
        limit=limit,
    )


def _collect_expiring_leases(active_leases: list[dict], *, warning_minutes: int) -> list[dict]:
    expiring: list[dict] = []
    for item in active_leases:
        minutes_until_expiry = _minutes_until_iso_timestamp(str(item.get("expires_at", "") or ""))
        if minutes_until_expiry is None or minutes_until_expiry > warning_minutes:
            continue
        expiring.append(
            {
                **dict(item),
                "minutes_until_expiry": minutes_until_expiry,
            }
        )
    expiring.sort(
        key=lambda entry: (
            int(entry.get("minutes_until_expiry", 10**9) or 10**9),
            str(entry.get("lane", "") or ""),
            str(entry.get("request_id", "") or ""),
        )
    )
    return expiring


def _build_lane_summaries(*, statuses: list[dict], expiring_leases: list[dict], limit: int) -> list[dict]:
    expiring_by_request = {str(item.get("request_id", "") or ""): int(item.get("minutes_until_expiry", 0) or 0) for item in expiring_leases}
    lane_index: dict[str, dict] = {}
    for status in statuses:
        lane = str(status.get("lane", "") or "").strip()
        if not lane:
            continue
        summary = lane_index.setdefault(
            lane,
            {
                "lane": lane,
                "request_count": 0,
                "pending_approval_count": 0,
                "active_lease_count": 0,
                "expiring_lease_count": 0,
                "recovery_required_count": 0,
                "latest_event_at": "",
                "execute_tool": _lane_execute_tool(lane),
            },
        )
        summary["request_count"] += 1
        if status.get("request_status") == "approved" and status.get("execution_status") == "pending":
            summary["pending_approval_count"] += 1
        if status.get("lease_status") == "active" and status.get("execution_status") == "pending":
            summary["active_lease_count"] += 1
        if status.get("recovery_status") == "recovery_pending":
            summary["recovery_required_count"] += 1
        if str(status.get("request_id", "") or "") in expiring_by_request:
            summary["expiring_lease_count"] += 1
            summary["nearest_expiry_minutes"] = min(
                int(summary.get("nearest_expiry_minutes", expiring_by_request[str(status.get("request_id", "") or "")]) or expiring_by_request[str(status.get("request_id", "") or "")]),
                expiring_by_request[str(status.get("request_id", "") or "")],
            )
        latest_event_at = str(status.get("latest_event_at", "") or "")
        if latest_event_at >= str(summary.get("latest_event_at", "") or ""):
            summary["latest_event_at"] = latest_event_at
    lane_summaries = []
    for summary in lane_index.values():
        recommended_action = "inspect_parent_execution_receipts"
        recommended_reason = "队列为空，保持 receipt 与 gate 观察"
        tool_name = summary.get("execute_tool") or "inspect_parent_approval_ledger"
        if int(summary.get("recovery_required_count", 0) or 0) > 0:
            recommended_action = "cancel_parent_write_request"
            recommended_reason = "该 lane 存在 recovery_pending request，优先取消或恢复"
            tool_name = "cancel_parent_write_request"
        elif int(summary.get("expiring_lease_count", 0) or 0) > 0:
            recommended_action = str(summary.get("execute_tool", "") or "inspect_parent_approval_ledger")
            recommended_reason = "该 lane 存在即将过期的 active lease，优先消费已批准执行"
            tool_name = recommended_action
        elif int(summary.get("active_lease_count", 0) or 0) > 0:
            recommended_action = str(summary.get("execute_tool", "") or "inspect_parent_approval_ledger")
            recommended_reason = "该 lane 存在 active lease，可直接执行或先核对 bundle"
            tool_name = recommended_action
        elif int(summary.get("pending_approval_count", 0) or 0) > 0:
            recommended_action = "inspect_parent_approval_ledger"
            recommended_reason = "该 lane 存在待消费 approval request，需要先核对 ledger"
            tool_name = "inspect_parent_approval_ledger"
        lane_summaries.append(
            {
                **summary,
                "recommended_action": recommended_action,
                "recommended_reason": recommended_reason,
                "tool_name": tool_name,
            }
        )
    lane_summaries.sort(
        key=lambda item: (
            int(item.get("recovery_required_count", 0) or 0),
            int(item.get("expiring_lease_count", 0) or 0),
            int(item.get("active_lease_count", 0) or 0),
            int(item.get("pending_approval_count", 0) or 0),
            str(item.get("latest_event_at", "") or ""),
        ),
        reverse=True,
    )
    return lane_summaries[:limit]


def _build_recommended_focus_lane(*, lane_summaries: list[dict], pending_kb_reconciliations: list[dict]) -> dict:
    if lane_summaries:
        first = dict(lane_summaries[0] or {})
        return {
            "lane": str(first.get("lane", "") or ""),
            "reason": str(first.get("recommended_reason", "") or ""),
            "tool_name": str(first.get("tool_name", "") or ""),
        }
    if pending_kb_reconciliations:
        return {
            "lane": "parent_kb_reconcile",
            "reason": "存在待处理的 parent KB reconcile 候选，优先生成 preview 与 approval bundle",
            "tool_name": "preview_parent_kb_reconcile",
        }
    return {
        "lane": "",
        "reason": "当前 bounded write queue 为空，回到 operator gate 与主读面观察",
        "tool_name": "control_plane_operator_gate",
    }


def _build_batch_governance_playbooks() -> list[dict]:
    return list(build_control_plane_governance_playbooks().get("playbooks", []) or [])


def _minutes_until_iso_timestamp(value: str) -> int | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    try:
        delta = datetime.fromisoformat(normalized) - datetime.now().astimezone()
    except ValueError:
        return None
    return int(delta.total_seconds() // 60)


def cancel_parent_write_request(
    *,
    runtime_config: dict,
    request_id: str,
    lane: str = "",
    reason: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
) -> dict:
    """取消一个尚未完成的 bounded write request，并回收 lease。"""
    trace_db = _require_fact_db(runtime_config)
    init_fact_tables(trace_db)
    normalized_request_id = str(request_id or "").strip()
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
        }
    operator_context = _build_operator_context(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    statuses = list_control_plane_write_lane_statuses(
        trace_db,
        lane=str(lane or "").strip(),
        limit=100,
    )
    matched = next((item for item in statuses if item.get("request_id") == normalized_request_id), None)
    if matched is None:
        return {
            "status": "not_found",
            "reason": "request_id_not_found",
            "request_id": normalized_request_id,
        }
    if matched.get("execution_status") != "pending":
        return {
            "status": "blocked",
            "reason": "request_already_executed",
            "request_id": normalized_request_id,
        }
    cancellation_reason = str(reason or "").strip() or "operator_cancelled"
    payload = {
        "request_id": normalized_request_id,
        "reason": cancellation_reason,
        "operator_context": operator_context,
        "event_id": f"approval_cancellation:{normalized_request_id}",
    }
    record_control_plane_write_audit_event(
        trace_db,
        lane=str(matched.get("lane", "") or ""),
        parent_run_id=str(matched.get("parent_run_id", "") or ""),
        event_type="approval_cancellation",
        payload=payload,
        request_id=normalized_request_id,
        lease_id=str(matched.get("lease_id", "") or ""),
        record_status="cancelled",
    )
    if str(matched.get("lease_status", "") or "") == "active":
        _record_lifecycle_event(
            trace_db=trace_db,
            lane=str(matched.get("lane", "") or ""),
            parent_run_id=str(matched.get("parent_run_id", "") or ""),
            event_type="lease_transition",
            request_id=normalized_request_id,
            lease_id=str(matched.get("lease_id", "") or ""),
            record_status="revoked",
            payload={
                "request_id": normalized_request_id,
                "lease_id": str(matched.get("lease_id", "") or ""),
                "next_status": "revoked",
                "reason": "request_cancelled",
                "operator_context": operator_context,
                "event_id": f"lease_transition:{normalized_request_id}:revoked",
            },
        )
    return {
        "status": "ok",
        "request_id": normalized_request_id,
        "lane": str(matched.get("lane", "") or ""),
        "parent_run_id": str(matched.get("parent_run_id", "") or ""),
        "cancellation_status": "cancelled",
        "lease_status": "revoked" if str(matched.get("lease_status", "") or "") == "active" else str(matched.get("lease_status", "") or ""),
        "reason": cancellation_reason,
    }


def _lane_execute_tool(lane: str) -> str:
    return str(resolve_control_plane_lane_execute_tool(lane) or "")


def _build_commit_snapshot(*, summary: dict, requested_side_effects: list[str]) -> dict:
    return {
        "publish_ready": bool(summary.get("publish_ready", False)),
        "readback_ready": bool(summary.get("readback_ready", False)),
        "settlement_ready": bool(summary.get("settlement_ready", False)),
        "archive_ready": bool(summary.get("archive_ready", False)),
        "publish_applied": bool(summary.get("publish_applied", False)),
        "readback_applied": bool(summary.get("readback_applied", False)),
        "settlement_applied": bool(summary.get("settlement_applied", False)),
        "archive_applied": bool(summary.get("archive_applied", False)),
        "commit_status": str(summary.get("commit_status", "") or ""),
        "health_state": str(summary.get("health_state", "") or ""),
        "requested_side_effects": list(requested_side_effects),
    }


def _record_control_plane_approval_bundle(
    *,
    trace_db: str,
    lane: str,
    parent_run_id: str,
    approval_request: dict,
    approval_verdict: dict,
    execution_lease: dict,
) -> None:
    request_id = str(approval_request.get("request_id", "") or approval_verdict.get("request_id", "") or "")
    record_control_plane_write_audit_event(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="approval_request",
        payload=approval_request,
        request_id=request_id,
        record_status="requested",
    )
    record_control_plane_write_audit_event(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="approval_verdict",
        payload=approval_verdict,
        request_id=request_id,
        record_status=str(approval_verdict.get("verdict", "") or ""),
    )
    record_control_plane_write_audit_event(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="execution_lease",
        payload=execution_lease,
        request_id=request_id,
        lease_id=str(execution_lease.get("lease_id", "") or ""),
        record_status=str(execution_lease.get("lease_status", "") or ""),
    )


def _record_control_plane_execution_receipt(
    *,
    trace_db: str,
    lane: str,
    execution_tool: str,
    parent_run_id: str,
    approval_verdict: dict,
    execution_lease: dict,
    execution_status: str,
    applied_operations: list[str],
    blocked_operations: list[str],
    result_summary: dict,
    operator_context: dict | None = None,
) -> dict:
    request_id = str(approval_verdict.get("request_id", "") or execution_lease.get("request_id", "") or "")
    lease_id = str(execution_lease.get("lease_id", "") or "")
    execution_id = _build_control_plane_execution_id(
        lane=lane,
        parent_run_id=parent_run_id,
        request_id=request_id,
        execution_tool=execution_tool,
    )
    receipt = build_control_plane_write_execution_receipt(
        lane=lane,
        parent_run_id=parent_run_id,
        execution_tool=execution_tool,
        request_id=request_id,
        lease_id=lease_id,
        execution_id=execution_id,
        execution_status=execution_status,
        applied_operations=applied_operations,
        blocked_operations=blocked_operations,
        result_summary=result_summary,
        operator_context=operator_context,
    )
    record_control_plane_write_audit_event(
        trace_db,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="execution_receipt",
        payload=receipt,
        request_id=request_id,
        lease_id=lease_id,
        execution_id=execution_id,
        record_status=execution_status,
    )
    return receipt


def _build_actuation_error(*, status: str, reason: str, adapter_name: str, operation: str) -> dict:
    return {
        "status": status,
        "reason": reason,
        "adapter_name": adapter_name,
        "operation": operation,
        "recovery": {
            "recovery_status": "recovery_not_needed",
            "reason": reason,
        },
    }


def _resolve_actuation_adapter_spec(adapter_name: str) -> dict:
    registry = build_actuation_registry_payload()
    for item in list(registry.get("adapters", []) or []):
        if str(item.get("adapter_name", "") or "").strip() == str(adapter_name or "").strip():
            return dict(item or {})
    return {}


def _resolve_actuation_command(*, adapter_name: str, operation: str) -> list[str]:
    if adapter_name == "local_cli_probe" and operation == "emit_probe_marker":
        return ["/bin/echo", "solo-infra-actuation-probe"]
    raise ValueError(f"unsupported actuation command: {adapter_name}:{operation}")


def _record_actuation_gate_events(
    *,
    trace_db: str,
    parent_run_id: str,
    request_id: str,
    execution_lease: dict,
    adapter_name: str,
    operation: str,
    approval_token: dict,
    operator_context: dict,
) -> None:
    record_control_plane_write_audit_event(
        trace_db,
        lane="actuation_adapter",
        parent_run_id=parent_run_id,
        event_type="approval_verdict",
        payload={
            "request_id": request_id,
            "parent_run_id": parent_run_id,
            "adapter_name": adapter_name,
            "operation": operation,
            "approved": True,
            "approval_token": approval_token,
            "operator_context": operator_context,
        },
        request_id=request_id,
        record_status="approved",
    )
    record_control_plane_write_audit_event(
        trace_db,
        lane="actuation_adapter",
        parent_run_id=parent_run_id,
        event_type="execution_lease",
        payload={
            "request_id": request_id,
            "lease_id": execution_lease["lease_id"],
            "adapter_name": adapter_name,
            "operation": operation,
            "lease_status": "active",
            "operator_context": operator_context,
        },
        request_id=request_id,
        lease_id=execution_lease["lease_id"],
        record_status="active",
    )


def _build_control_plane_request_id(*, lane: str, parent_run_id: str, operations: list[str]) -> str:
    scope = ",".join(list(operations or []))
    return hashlib.sha1(f"{lane}:{parent_run_id}:{scope}".encode("utf-8")).hexdigest()[:16]


def _build_control_plane_execution_id(*, lane: str, parent_run_id: str, request_id: str, execution_tool: str) -> str:
    return hashlib.sha1(f"{lane}:{parent_run_id}:{request_id}:{execution_tool}".encode("utf-8")).hexdigest()[:16]


def _build_minimal_approval_request(*, request_id: str, lane: str, parent_run_id: str, operator_context: dict, approval_verdict: dict, execution_lease: dict) -> dict:
    return {
        "request_id": str(request_id or "").strip(),
        "lane": lane,
        "parent_run_id": parent_run_id,
        "requested_operations": list(approval_verdict.get("approved_operations", []) or []),
        "selection_window": dict(execution_lease.get("selection_window", {}) or approval_verdict.get("selection_window", {}) or {}),
        "operator_context": dict(operator_context or {}),
    }
