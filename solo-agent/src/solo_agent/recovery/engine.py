"""Deterministic local resume recovery engine."""

from __future__ import annotations

from datetime import datetime

from services.heart.facade import HeartFacade
from services.spine.resume_policy import build_resume_wake_request
from solo_agent.interfaces.cli_operations import build_resume_strategy
from solo_agent.tracing.tracer import list_resume_recovery_candidates, list_resume_recovery_runs, list_resume_runs


def plan_resume_recovery(
    fact_db_path: str,
    *,
    limit: int = 10,
    now: datetime | None = None,
    candidate_loader=None,
    recovery_run_loader=None,
    resume_run_loader=None,
    strategy_builder=None,
    wake_request_builder=None,
    wake_gate_builder=None,
) -> dict:
    """Build one deterministic local recovery plan from trace and policy state."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_limit = max(int(limit or 10), 1)
    load_candidates = candidate_loader or list_resume_recovery_candidates
    load_recovery_runs = recovery_run_loader or list_resume_recovery_runs
    load_resume_runs = resume_run_loader or list_resume_runs
    build_strategy = strategy_builder or build_resume_strategy
    build_wake_request = wake_request_builder or build_resume_wake_request
    build_wake_gate = wake_gate_builder or _default_wake_gate_builder

    candidates = list(load_candidates(fact_db_path, limit=normalized_limit) or [])
    recovery_runs = list(
        load_recovery_runs(
            fact_db_path,
            run_ids=[
                str(candidate.get("run_id", "") or "")
                for candidate in candidates
                if str(candidate.get("run_id", "") or "").strip()
            ],
            limit=normalized_limit,
        )
        or []
    )
    runs_by_id = {
        str(run.get("run_id", "") or ""): dict(run)
        for run in recovery_runs
        if str(run.get("run_id", "") or "").strip()
    }

    items: list[dict] = []
    wake_requests: list[dict] = []
    for candidate in candidates:
        run_id = str(candidate.get("run_id", "") or "").strip()
        if not run_id:
            continue
        run = dict(runs_by_id.get(run_id) or {})
        resume_runs = list(load_resume_runs(fact_db_path, source_run_id=run_id, limit=normalized_limit) or [])
        trace_row = {
            **run,
            "resume_policy_candidate": dict(candidate),
            "resume_policy_now": current,
        }
        strategy = build_strategy(trace_row)
        lane = _derive_resume_recovery_lane(strategy)

        wake_request = None
        wake_gate = None
        if strategy.get("resume_policy_status") == "ready" and strategy.get("operator_resume_status") == "ready":
            wake_request = build_wake_request(
                {
                    **dict(candidate),
                    "decision": "resume_now",
                    "reason_codes": list(strategy.get("resume_policy_reason_codes", []) or []),
                    "recovery_point": str(candidate.get("recovery_point", "") or ""),
                    "resume_context": dict(candidate.get("resume_context", {}) or {}),
                },
                now=current,
            )
            wake_gate = build_wake_gate(wake_request=wake_request, now=current)
            wake_requests.append(wake_request)

        dispatch_contract = _build_dispatch_contract(
            run_id=run_id,
            lane=lane,
            strategy=strategy,
            wake_request=wake_request,
            wake_gate=wake_gate,
        )
        items.append(
            {
                "run_id": run_id,
                "skill": str(dict(run.get("resume_context", {}) or {}).get("skill", "") or dict(candidate.get("resume_context", {}) or {}).get("skill", "") or ""),
                "lane": lane,
                "status": str(candidate.get("status", "") or run.get("status", "") or ""),
                "stop_reason": str(run.get("stop_reason", "") or ""),
                "current_phase": str(run.get("current_phase", "") or ""),
                "resume_policy_status": str(strategy.get("resume_policy_status", "") or ""),
                "resume_policy_decision": str(strategy.get("resume_policy_decision", "") or ""),
                "resume_policy_reason_codes": list(strategy.get("resume_policy_reason_codes", []) or []),
                "resume_policy_retry_count": int(strategy.get("resume_policy_retry_count", 0) or 0),
                "resume_policy_cooldown_remaining_minutes": int(strategy.get("resume_policy_cooldown_remaining_minutes", 0) or 0),
                "operator_resume_status": str(strategy.get("operator_resume_status", "") or ""),
                "operator_resume_mode": str(strategy.get("operator_resume_mode", "") or ""),
                "operator_resume_reason": str(strategy.get("operator_resume_reason", "") or ""),
                "operator_resume_scope": str(strategy.get("operator_resume_scope", "") or ""),
                "operator_resume_is_fallback": bool(strategy.get("operator_resume_is_fallback", False)),
                "operator_resume_command_preview": str(strategy.get("operator_resume_command_preview", "") or ""),
                "resume_run_count": len(resume_runs),
                "latest_resume_run_id": str(resume_runs[0].get("run_id", "") or "") if resume_runs else "",
                "wake_request": dict(wake_request or {}),
                "wake_gate": dict(wake_gate or {}),
                "dispatch_contract": dispatch_contract,
            }
        )

    summary = {
        "candidate_count": len(items),
        "dispatchable_count": sum(1 for item in items if item.get("dispatch_contract")),
        "continue_ready_count": sum(1 for item in items if item.get("lane") == "continue_from_transcript"),
        "restart_ready_count": sum(1 for item in items if item.get("lane") == "restart_from_entrypoint"),
        "restart_fallback_count": sum(1 for item in items if item.get("lane") == "restart_fallback"),
        "cooldown_count": sum(1 for item in items if item.get("lane") == "cooldown"),
        "manual_review_count": sum(1 for item in items if item.get("lane") == "manual_review"),
        "blocked_count": sum(1 for item in items if item.get("lane") == "blocked"),
        "wake_request_count": len(wake_requests),
    }
    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "limit": normalized_limit,
        "summary": summary,
        "items": items,
        "wake_requests": wake_requests,
    }


def dispatch_resume_recovery_plan(
    plan: dict,
    *,
    dispatcher=None,
    now: datetime | None = None,
) -> dict:
    """Dispatch one local recovery plan into deterministic receipts."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    handler = dispatcher or _default_dispatcher
    receipts: list[dict] = []
    for item in list(plan.get("items", []) or []):
        contract = dict(item.get("dispatch_contract", {}) or {})
        if not contract:
            receipts.append(
                {
                    "run_id": str(item.get("run_id", "") or ""),
                    "dispatch_status": "skipped",
                    "reason": "not_dispatchable",
                    "resume_mode": str(item.get("operator_resume_mode", "") or ""),
                    "command_preview": str(item.get("operator_resume_command_preview", "") or ""),
                    "dispatcher_label": "",
                }
            )
            continue
        receipt = handler(item=item, dispatch_contract=contract, dispatched_at=current.isoformat())
        receipts.append(
            {
                "run_id": str(item.get("run_id", "") or ""),
                "dispatch_status": str(receipt.get("dispatch_status", "") or ""),
                "reason": str(receipt.get("reason", "") or ""),
                "resume_mode": str(contract.get("resume_mode", "") or ""),
                "command_preview": str(contract.get("command_preview", "") or ""),
                "dispatcher_label": str(receipt.get("dispatcher_label", "") or ""),
            }
        )
    return {
        "status": "ok",
        "dispatched_at": current.isoformat(),
        "summary": {
            "receipt_count": len(receipts),
            "dispatched_count": sum(1 for item in receipts if item.get("dispatch_status") == "accepted"),
            "skipped_count": sum(1 for item in receipts if item.get("dispatch_status") == "skipped"),
        },
        "receipts": receipts,
    }


def _build_dispatch_contract(*, run_id: str, lane: str, strategy: dict, wake_request: dict | None, wake_gate: dict | None) -> dict:
    if lane not in {"continue_from_transcript", "restart_from_entrypoint", "restart_fallback"}:
        return {}
    if wake_request and wake_gate is not None and not bool(wake_gate.get("should_wake", False)):
        return {}
    command_preview = str(strategy.get("operator_resume_command_preview", "") or "")
    if not command_preview:
        return {}
    return {
        "dispatch_type": "local_resume_dispatch",
        "run_id": run_id,
        "resume_mode": str(strategy.get("operator_resume_mode", "") or ""),
        "command_preview": command_preview,
        "wake_request": dict(wake_request or {}),
    }


def _derive_resume_recovery_lane(strategy: dict) -> str:
    decision = str(strategy.get("resume_policy_decision", "") or "resume_now")
    if decision == "cooldown":
        return "cooldown"
    if decision == "manual_review":
        return "manual_review"
    if str(strategy.get("operator_resume_status", "") or "") != "ready":
        return "blocked"
    if bool(strategy.get("operator_resume_is_fallback", False)):
        return "restart_fallback"
    mode = str(strategy.get("operator_resume_mode", "") or "")
    if mode == "continue_from_transcript":
        return "continue_from_transcript"
    if mode == "restart_from_entrypoint":
        return "restart_from_entrypoint"
    return "blocked"


def _default_dispatcher(*, item: dict, dispatch_contract: dict, dispatched_at: str) -> dict:
    _ = item
    return {
        "dispatch_status": "accepted",
        "reason": "local_dispatch_receipt_recorded",
        "dispatcher_label": "local_preview_dispatcher",
        "dispatched_at": dispatched_at,
        "command_preview": str(dispatch_contract.get("command_preview", "") or ""),
    }


def _default_wake_gate_builder(*, wake_request: dict, now: datetime) -> dict:
    return HeartFacade.build_event_wake(wake_request=wake_request, now=now)
