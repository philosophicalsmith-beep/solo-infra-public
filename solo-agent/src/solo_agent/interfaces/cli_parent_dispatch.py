"""Parent side-effect dispatch helpers for shadow serial daily runs."""

from __future__ import annotations

from datetime import datetime

_ADMISSION_BLOCKERS = {
    "readback": {"governance", "readback"},
    "settlement": {"governance", "readback", "settlement"},
    "archive": {"governance", "readback", "settlement", "archive"},
}

_STAGE_LABELS = {
    "readback": "parent readback",
    "settlement": "parent settlement",
    "archive": "parent archive",
}

_BLOCK_REASON_CODES = {
    "governance": "trial_governance_not_clear",
    "readback": "readback_not_ready",
    "settlement": "settlement_not_ready",
    "archive": "archive_not_ready",
}


def apply_parent_side_effects(
    *,
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    child_batches: list[dict],
    apply_parent_publish: bool = False,
    apply_parent_readback: bool = False,
    apply_parent_settlement: bool = False,
    apply_parent_archive: bool = False,
    approval_verdict: dict | None = None,
    execution_lease: dict | None = None,
    require_explicit_approval: bool = False,
    handlers: dict[str, object],
) -> dict:
    """Run enabled parent side-effects in fixed order and build tool-call summary."""
    requested_side_effects = _requested_parent_side_effects(
        apply_parent_publish=apply_parent_publish,
        apply_parent_readback=apply_parent_readback,
        apply_parent_settlement=apply_parent_settlement,
        apply_parent_archive=apply_parent_archive,
    )
    commit_summary = dict(commit_plan.get("summary", {}) or {})

    publish_result = None
    if apply_parent_publish:
        publish_result = _guard_parent_side_effect_already_applied(stage="publish", commit_summary=commit_summary)
        if publish_result is None:
            publish_result = _guard_parent_side_effect_approval(
                stage="publish",
                parent_run_id=parent_run_id,
                requested_side_effects=requested_side_effects,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                require_explicit_approval=require_explicit_approval,
            )
        if publish_result is None:
            publish_result = handlers["publish"](
                fact_db_path=fact_db_path,
                parent_run_id=parent_run_id,
                commit_plan=commit_plan,
                config=config,
                apply_parent_publish=apply_parent_publish,
            )

    readiness = _resolve_parent_side_effect_readiness(
        fact_db_path=fact_db_path,
        parent_run_id=parent_run_id,
        handlers=handlers,
        requested_downstream=any((apply_parent_readback, apply_parent_settlement, apply_parent_archive)),
    )

    readback_result = None
    if apply_parent_readback:
        readback_result = _guard_parent_side_effect_already_applied(stage="readback", commit_summary=commit_summary)
        if readback_result is None:
            readback_result = _guard_parent_side_effect_approval(
                stage="readback",
                parent_run_id=parent_run_id,
                requested_side_effects=requested_side_effects,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                require_explicit_approval=require_explicit_approval,
            )
        if readback_result is None:
            readback_result = _guard_parent_side_effect(stage="readback", readiness=readiness)
        if readback_result is None:
            readback_result = handlers["readback"](
                fact_db_path=fact_db_path,
                parent_run_id=parent_run_id,
                commit_plan=commit_plan,
                config=config,
                apply_parent_readback=apply_parent_readback,
                parent_publish_result=publish_result,
            )

    settlement_result = None
    if apply_parent_settlement:
        settlement_result = _guard_parent_side_effect_already_applied(stage="settlement", commit_summary=commit_summary)
        if settlement_result is None:
            settlement_result = _guard_parent_side_effect_approval(
                stage="settlement",
                parent_run_id=parent_run_id,
                requested_side_effects=requested_side_effects,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                require_explicit_approval=require_explicit_approval,
            )
        if settlement_result is None:
            settlement_result = _guard_parent_side_effect(stage="settlement", readiness=readiness)
        if settlement_result is None:
            settlement_result = handlers["settlement"](
                fact_db_path=fact_db_path,
                parent_run_id=parent_run_id,
                commit_plan=commit_plan,
                child_batches=child_batches,
                apply_parent_settlement=apply_parent_settlement,
                parent_publish_result=publish_result,
                parent_readback_result=readback_result,
            )

    archive_result = None
    if apply_parent_archive:
        archive_result = _guard_parent_side_effect_already_applied(stage="archive", commit_summary=commit_summary)
        if archive_result is None:
            archive_result = _guard_parent_side_effect_approval(
                stage="archive",
                parent_run_id=parent_run_id,
                requested_side_effects=requested_side_effects,
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                require_explicit_approval=require_explicit_approval,
            )
        if archive_result is None:
            archive_result = _guard_parent_side_effect(stage="archive", readiness=readiness)
        if archive_result is None:
            archive_result = handlers["archive"](
                fact_db_path=fact_db_path,
                parent_run_id=parent_run_id,
                commit_plan=commit_plan,
                config=config,
                apply_parent_archive=apply_parent_archive,
                parent_publish_result=publish_result,
                parent_readback_result=readback_result,
                parent_settlement_result=settlement_result,
            )

    tool_calls = []
    if publish_result:
        tool_calls.append({"tool": "parent_publish", **publish_result})
    if readback_result:
        tool_calls.append({"tool": "parent_readback", **readback_result})
    if settlement_result:
        tool_calls.append({"tool": "parent_settlement", **settlement_result})
    if archive_result:
        tool_calls.append({"tool": "parent_archive", **archive_result})

    return {
        "publish_result": publish_result,
        "readback_result": readback_result,
        "settlement_result": settlement_result,
        "archive_result": archive_result,
        "tool_calls": tool_calls,
    }


def _requested_parent_side_effects(
    *,
    apply_parent_publish: bool,
    apply_parent_readback: bool,
    apply_parent_settlement: bool,
    apply_parent_archive: bool,
) -> list[str]:
    requested: list[str] = []
    if apply_parent_publish:
        requested.append("publish")
    if apply_parent_readback:
        requested.append("readback")
    if apply_parent_settlement:
        requested.append("settlement")
    if apply_parent_archive:
        requested.append("archive")
    return requested


def _guard_parent_side_effect_already_applied(*, stage: str, commit_summary: dict) -> dict | None:
    applied_field = f"{stage}_applied"
    if not bool(commit_summary.get(applied_field, False)):
        return None
    return {
        "status": "blocked",
        "reason": f"{stage}_already_applied",
        "message": f"parent {stage} 已执行过，当前拒绝重复执行。",
        "stage_blocked_by": "already_applied",
        "next_action": "inspect_parent_commit_audit",
        "controller_verdict": "already_applied",
    }


def _guard_parent_side_effect_approval(
    *,
    stage: str,
    parent_run_id: str,
    requested_side_effects: list[str],
    approval_verdict: dict | None,
    execution_lease: dict | None,
    require_explicit_approval: bool,
) -> dict | None:
    if not require_explicit_approval:
        return None

    normalized_stage = str(stage or "").strip()
    normalized_parent_run_id = str(parent_run_id or "").strip()
    normalized_approval = dict(approval_verdict or {})
    normalized_lease = dict(execution_lease or {})
    if not normalized_approval:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="approval_verdict_required",
            message=f"parent {normalized_stage} 需要显式 approval verdict，当前未提供。",
        )
    if str(normalized_approval.get("parent_run_id", "") or "").strip() != normalized_parent_run_id:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="approval_parent_run_mismatch",
            message=f"approval verdict 对应的 parent_run_id 与当前执行目标不一致: {normalized_parent_run_id}",
        )
    if str(normalized_approval.get("verdict", "") or "").strip() != "approved":
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="approval_denied",
            message=f"approval verdict 未批准 parent {normalized_stage}。",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approval_denied") or "approval_denied"),
        )
    approved_side_effects = [str(item or "").strip() for item in list(normalized_approval.get("approved_side_effects", []) or []) if str(item or "").strip()]
    if normalized_stage not in approved_side_effects or normalized_stage not in requested_side_effects:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="side_effect_not_approved",
            message=f"approval verdict 未覆盖 parent {normalized_stage}。",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approval_denied") or "approval_denied"),
        )
    if not normalized_lease:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="execution_lease_required",
            message=f"parent {normalized_stage} 需要显式 execution lease，当前未提供。",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
        )
    if str(normalized_lease.get("parent_run_id", "") or "").strip() != normalized_parent_run_id:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="execution_lease_parent_run_mismatch",
            message=f"execution lease 对应的 parent_run_id 与当前执行目标不一致: {normalized_parent_run_id}",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
        )
    if str(normalized_lease.get("lease_status", "") or "").strip() != "active":
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="execution_lease_inactive",
            message=f"execution lease 当前不是 active，拒绝执行 parent {normalized_stage}。",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
        )
    lease_side_effects = [str(item or "").strip() for item in list(normalized_lease.get("approved_side_effects", []) or []) if str(item or "").strip()]
    if normalized_stage not in lease_side_effects:
        return _build_approval_blocked_result(
            stage=normalized_stage,
            reason="execution_lease_scope_mismatch",
            message=f"execution lease 未覆盖 parent {normalized_stage}。",
            controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
        )
    expires_at = str(normalized_lease.get("expires_at", "") or "").strip()
    if expires_at:
        try:
            if datetime.now().astimezone() >= datetime.fromisoformat(expires_at):
                return _build_approval_blocked_result(
                    stage=normalized_stage,
                    reason="execution_lease_expired",
                    message=f"execution lease 已过期，拒绝执行 parent {normalized_stage}。",
                    controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
                )
        except ValueError:
            return _build_approval_blocked_result(
                stage=normalized_stage,
                reason="execution_lease_invalid_expiry",
                message=f"execution lease 的 expires_at 无法解析，拒绝执行 parent {normalized_stage}。",
                controller_verdict=str(normalized_approval.get("controller_verdict", "approved") or "approved"),
            )
    return None


def _build_approval_blocked_result(
    *,
    stage: str,
    reason: str,
    message: str,
    controller_verdict: str = "approval_required",
) -> dict:
    return {
        "status": "blocked",
        "reason": str(reason or "approval_required"),
        "message": str(message or ""),
        "stage_blocked_by": "approval_protocol",
        "next_action": "request_parent_side_effect_approval",
        "controller_verdict": str(controller_verdict or "approval_required"),
        "health_state": "approval_required",
        "approval_protocol_stage": str(stage or ""),
    }


def _resolve_parent_side_effect_readiness(
    *,
    fact_db_path: str,
    parent_run_id: str,
    handlers: dict[str, object],
    requested_downstream: bool,
) -> dict | None:
    readiness_handler = handlers.get("readiness")
    if not requested_downstream or readiness_handler is None:
        return None
    try:
        return readiness_handler(
            fact_db_path,
            run_id=parent_run_id,
            limit=5,
            output_path=None,
        )
    except Exception as exc:
        return {
            "status": "error",
            "reason": "side_effect_readiness_unavailable",
            "message": str(exc),
        }


def _guard_parent_side_effect(*, stage: str, readiness: dict | None) -> dict | None:
    if readiness is None:
        return None

    if str(readiness.get("status", "ok") or "ok") != "ok":
        return {
            "status": "blocked",
            "reason": str(readiness.get("reason", "side_effect_readiness_unavailable") or "side_effect_readiness_unavailable"),
            "message": str(readiness.get("message", "parent side-effect readiness 不可用，当前拒绝执行真实副作用。") or "parent side-effect readiness 不可用，当前拒绝执行真实副作用。"),
            "stage_blocked_by": "readiness_unavailable",
            "next_action": "inspect_parent_side_effect_readiness",
            "controller_verdict": "unknown",
        }

    blocked_by = str(readiness.get("stage_blocked_by", "none") or "none")
    if blocked_by not in _ADMISSION_BLOCKERS.get(stage, set()):
        return None

    readiness_blockers = [str(item) for item in list(readiness.get("blockers", []))]
    governance = dict(readiness.get("governance", {}) or {})
    stage_payload = dict(((readiness.get("stages", {}) or {}).get(stage, {}) or {}))
    next_action = str(readiness.get("next_action", "") or "")
    stage_label = _STAGE_LABELS.get(stage, stage)
    blocked_reason = _BLOCK_REASON_CODES.get(blocked_by, f"{blocked_by}_not_ready")
    message = f"最新 side-effect readiness 判定阻止执行 {stage_label}。"
    if blocked_by == "governance":
        message = f"最新 trial governance verdict 未清，当前不允许执行 {stage_label}。"
    elif blocked_by == "readback":
        message = f"parent readback admission 未清，当前不允许执行 {stage_label}。"
    elif blocked_by == "settlement":
        message = f"parent settlement admission 未清，当前不允许执行 {stage_label}。"
    elif blocked_by == "archive":
        message = f"parent archive admission 未清，当前不允许执行 {stage_label}。"
    if readiness_blockers:
        message = f"{message} blockers={','.join(readiness_blockers)}"
    if next_action:
        message = f"{message} next_action={next_action}"

    return {
        "status": "blocked",
        "reason": blocked_reason,
        "message": message,
        "stage_blocked_by": blocked_by,
        "next_action": next_action,
        "controller_verdict": str(governance.get("controller_verdict", "unknown") or "unknown"),
        "health_state": str(stage_payload.get("health_state", "unknown") or "unknown"),
    }
