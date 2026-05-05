"""Owner for operator workflow governance read surfaces."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from solo_agent.control_plane import _execution_adapters
from solo_agent.core.skill_loader import load_skill
from services.spine.control_plane_contract import (
    build_control_plane_governance_playbooks,
    resolve_control_plane_lane_execute_tool,
)


def lane_execute_tool_name(lane: str) -> str:
    return str(resolve_control_plane_lane_execute_tool(lane) or "")


def build_staged_workflow_governance_summary(
    *,
    runtime_config: dict,
    skill_name: str = "event-followup",
) -> dict:
    skills_dir = str((((runtime_config or {}).get("paths", {}) or {}).get("skills", "") or "")).strip()
    if not skills_dir:
        return {
            "status": "unavailable",
            "reason": "skills_path_not_configured",
            "skill_name": skill_name,
            "boundary_kind": "",
            "operator_gate": "",
            "handoff_required": False,
            "private_phase_reason": "",
            "phase_boundaries": [],
        }
    try:
        skill = load_skill(skill_name, skills_dir)
    except FileNotFoundError:
        return {
            "status": "unavailable",
            "reason": "skill_not_found",
            "skill_name": skill_name,
            "boundary_kind": "",
            "operator_gate": "",
            "handoff_required": False,
            "private_phase_reason": "",
            "phase_boundaries": [],
        }

    contract = dict(skill.get("staged_operator_contract", {}) or {})
    return {
        "status": "ok",
        "skill_name": skill_name,
        "boundary_kind": str(contract.get("boundary_kind", "") or ""),
        "operator_gate": str(contract.get("operator_gate", "") or ""),
        "handoff_required": bool(contract.get("handoff_required", False)),
        "private_phase_reason": str(contract.get("private_phase_reason", "") or ""),
        "phase_boundaries": [dict(item) for item in list(contract.get("phase_boundaries", []) or [])],
    }


def inspect_parent_approval_ledger(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> dict:
    trace_db = _execution_adapters.require_fact_db(runtime_config)
    resolved_lane = str(lane or "").strip()
    resolved_parent_run_id = str(parent_run_id or "").strip()
    try:
        items = _execution_adapters.list_control_plane_write_audit_events(
            trace_db,
            lane=resolved_lane,
            parent_run_id=resolved_parent_run_id,
            limit=limit,
            event_types=["approval_request", "approval_verdict", "approval_cancellation", "execution_lease", "lease_transition", "recovery_action"],
        )
        request_statuses = _execution_adapters.list_control_plane_write_lane_statuses(
            trace_db,
            lane=resolved_lane,
            parent_run_id=resolved_parent_run_id,
            limit=limit,
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "write_audit_schema_not_ready",
            "lane": resolved_lane,
            "parent_run_id": resolved_parent_run_id,
            "count": 0,
            "items": [],
            "request_statuses": [],
        }
    return {
        "status": "ok",
        "lane": resolved_lane,
        "parent_run_id": resolved_parent_run_id,
        "count": len(items),
        "items": items,
        "request_statuses": request_statuses,
    }


def inspect_parent_execution_receipts(
    *,
    runtime_config: dict,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> dict:
    trace_db = _execution_adapters.require_fact_db(runtime_config)
    resolved_lane = str(lane or "").strip()
    resolved_parent_run_id = str(parent_run_id or "").strip()
    try:
        items = _execution_adapters.list_control_plane_execution_receipts(
            trace_db,
            lane=resolved_lane,
            parent_run_id=resolved_parent_run_id,
            limit=limit,
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "execution_receipts_schema_not_ready",
            "lane": resolved_lane,
            "parent_run_id": resolved_parent_run_id,
            "count": 0,
            "items": [],
        }
    return {
        "status": "ok",
        "lane": resolved_lane,
        "parent_run_id": resolved_parent_run_id,
        "count": len(items),
        "items": items,
    }


def control_plane_operator_actions(
    *,
    runtime_config: dict,
    limit: int = 10,
) -> dict:
    trace_db = _execution_adapters.require_fact_db(runtime_config)
    try:
        pending_approvals = _execution_adapters.list_control_plane_pending_approval_requests(trace_db, limit=limit)
        active_leases = _execution_adapters.list_control_plane_active_execution_leases(trace_db, limit=limit)
        recovery_queue = _execution_adapters.list_control_plane_recovery_required_requests(trace_db, limit=limit)
        pending_kb_reconciliations = _execution_adapters.list_pending_parent_kb_reconciliations(trace_db, limit=limit)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "write_audit_schema_not_ready",
            "generated_at": datetime.now().astimezone().isoformat(),
            "summary": {"pending_approval_count": 0, "active_lease_count": 0, "pending_kb_reconcile_count": 0, "recovery_required_count": 0},
            "pending_approvals": [],
            "active_leases": [],
            "recovery_queue": [],
            "pending_kb_reconciliations": [],
            "staged_workflow_governance": build_staged_workflow_governance_summary(runtime_config=runtime_config),
            "recommended_tools": ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts"],
        }
    recommended_tools = ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts"]
    if pending_approvals:
        for item in pending_approvals[:3]:
            lane_tool = lane_execute_tool_name(str(item.get("lane", "") or ""))
            if lane_tool:
                recommended_tools.append(lane_tool)
    if pending_kb_reconciliations:
        recommended_tools.append("preview_parent_kb_reconcile")
    if recovery_queue:
        recommended_tools.append("cancel_parent_write_request")
    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().isoformat(),
        "summary": {
            "pending_approval_count": len(pending_approvals),
            "active_lease_count": len(active_leases),
            "pending_kb_reconcile_count": len(pending_kb_reconciliations),
            "recovery_required_count": len(recovery_queue),
        },
        "pending_approvals": pending_approvals,
        "active_leases": active_leases,
        "recovery_queue": recovery_queue,
        "pending_kb_reconciliations": pending_kb_reconciliations,
        "staged_workflow_governance": build_staged_workflow_governance_summary(runtime_config=runtime_config),
        "recommended_tools": list(dict.fromkeys(recommended_tools)),
    }


def control_plane_batch_governance(
    *,
    runtime_config: dict,
    limit: int = 10,
    lease_warning_minutes: int = 30,
) -> dict:
    trace_db = _execution_adapters.require_fact_db(runtime_config)
    normalized_limit = max(int(limit or 10), 1)
    normalized_warning_minutes = max(int(lease_warning_minutes or 30), 1)
    try:
        statuses = _execution_adapters.list_control_plane_write_lane_statuses(
            trace_db,
            limit=max(normalized_limit * 12, 120),
        )
        pending_kb_reconciliations = _execution_adapters.list_pending_parent_kb_reconciliations(trace_db, limit=normalized_limit)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "write_audit_schema_not_ready",
            "generated_at": datetime.now().astimezone().isoformat(),
            "lease_warning_minutes": normalized_warning_minutes,
            "summary": {"lane_count": 0, "pending_approval_count": 0, "active_lease_count": 0, "expiring_lease_count": 0, "recovery_required_count": 0, "pending_kb_reconcile_count": 0},
            "recommended_focus_lane": _build_governance_fallback_focus_lane(),
            "lane_summaries": [],
            "expiring_leases": [],
            "recovery_queue": [],
            "pending_approvals": [],
            "active_leases": [],
            "pending_kb_reconciliations": [],
            "playbooks": _build_batch_governance_playbooks(),
            "recommended_tools": ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts"],
        }
    pending_approvals = [
        item
        for item in statuses
        if item.get("request_status") == "approved"
        and item.get("execution_status") == "pending"
        and item.get("is_terminal") is not True
    ]
    active_leases = [
        item
        for item in statuses
        if item.get("effective_lease_status") == "active"
        and item.get("is_actionable") is True
        and item.get("execution_status") == "pending"
    ]
    recovery_queue = [item for item in statuses if item.get("recovery_status") == "recovery_pending"]
    expiring_leases = _collect_expiring_leases(active_leases, warning_minutes=normalized_warning_minutes)
    lane_summaries = _build_lane_summaries(
        statuses=statuses,
        expiring_leases=expiring_leases,
        limit=normalized_limit,
    )
    recommended_focus_lane = _build_recommended_focus_lane(
        lane_summaries=lane_summaries,
        pending_kb_reconciliations=pending_kb_reconciliations,
    )
    recommended_tools = ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts"]
    if recommended_focus_lane.get("tool_name"):
        recommended_tools.append(str(recommended_focus_lane.get("tool_name", "") or ""))
    if recovery_queue:
        recommended_tools.append("cancel_parent_write_request")
    if pending_kb_reconciliations:
        recommended_tools.append("preview_parent_kb_reconcile")
    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().isoformat(),
        "lease_warning_minutes": normalized_warning_minutes,
        "summary": {
            "lane_count": len({str(item.get("lane", "") or "") for item in statuses if str(item.get("lane", "") or "")}),
            "pending_approval_count": len(pending_approvals),
            "active_lease_count": len(active_leases),
            "expiring_lease_count": len(expiring_leases),
            "recovery_required_count": len(recovery_queue),
            "pending_kb_reconcile_count": len(pending_kb_reconciliations),
        },
        "recommended_focus_lane": recommended_focus_lane,
        "lane_summaries": lane_summaries,
        "expiring_leases": expiring_leases[:normalized_limit],
        "recovery_queue": recovery_queue[:normalized_limit],
        "pending_approvals": pending_approvals[:normalized_limit],
        "active_leases": active_leases[:normalized_limit],
        "pending_kb_reconciliations": pending_kb_reconciliations,
        "playbooks": _build_batch_governance_playbooks(),
        "recommended_tools": list(dict.fromkeys(tool_name for tool_name in recommended_tools if str(tool_name or "").strip())),
    }


def control_plane_guided_workflow(
    *,
    runtime_config: dict,
    limit: int = 10,
) -> dict:
    actions = control_plane_operator_actions(runtime_config=runtime_config, limit=limit)
    pending_approvals = list(actions.get("pending_approvals", []) or [])
    active_leases = list(actions.get("active_leases", []) or [])
    recovery_queue = list(actions.get("recovery_queue", []) or [])
    pending_kb_reconciliations = list(actions.get("pending_kb_reconciliations", []) or [])
    workflow_contract = dict(actions.get("staged_workflow_governance", {}) or {})
    if recovery_queue:
        next_step = {
            "tool_name": "cancel_parent_write_request",
            "reason": "存在 blocked/partial 的 bounded write，需要先收口恢复或取消 request",
        }
    elif active_leases:
        next_step = {
            "tool_name": lane_execute_tool_name(str(active_leases[0].get("lane", "") or "")) or "inspect_parent_approval_ledger",
            "reason": "存在已批准且尚未消耗的 active lease",
        }
    elif pending_kb_reconciliations:
        next_step = {
            "tool_name": "preview_parent_kb_reconcile",
            "reason": "存在 archive 已完成但尚未 reconcile 的 parent run",
        }
    elif pending_approvals:
        next_step = {
            "tool_name": lane_execute_tool_name(str(pending_approvals[0].get("lane", "") or "")) or "inspect_parent_approval_ledger",
            "reason": "存在待消费 approval ledger，需要先核查 bundle 与 lease",
        }
    else:
        next_step = {
            "tool_name": "control_plane_operator_gate",
            "reason": "当前 bounded write lane 清空，回到 gate 与日常只读驾驶舱",
        }
    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().isoformat(),
        "summary": {
            "pending_approval_count": len(pending_approvals),
            "active_lease_count": len(active_leases),
            "pending_kb_reconcile_count": len(pending_kb_reconciliations),
            "recovery_required_count": len(recovery_queue),
        },
        "workflow_contract": workflow_contract,
        "workflow_steps": [
            {"tool_name": "control_plane_operator_actions", "purpose": "汇总当前 bounded write queue"},
            {"tool_name": next_step["tool_name"], "purpose": next_step["reason"]},
            {"tool_name": "inspect_parent_execution_receipts", "purpose": "执行后核对 receipt 与审计闭环"},
            {"tool_name": "control_plane_operator_gate", "purpose": "回到全局 gate 观察面"},
        ],
        "next_step": next_step,
        "recommended_sequence": [
            "control_plane_operator_actions",
            next_step["tool_name"],
            "inspect_parent_execution_receipts",
            "control_plane_operator_gate",
        ],
    }


def _collect_expiring_leases(active_leases: list[dict], *, warning_minutes: int) -> list[dict]:
    expiring: list[dict] = []
    for item in active_leases:
        minutes_until_expiry = _execution_adapters.minutes_until_iso_timestamp(str(item.get("expires_at", "") or ""))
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
                "execute_tool": lane_execute_tool_name(lane),
            },
        )
        summary["request_count"] += 1
        if status.get("request_status") == "approved" and status.get("execution_status") == "pending":
            summary["pending_approval_count"] += 1
        if status.get("lease_status") == "active" and status.get("execution_status") == "pending":
            summary["active_lease_count"] += 1
        if status.get("recovery_status") == "recovery_pending":
            summary["recovery_required_count"] += 1
        request_id = str(status.get("request_id", "") or "")
        if request_id in expiring_by_request:
            summary["expiring_lease_count"] += 1
            summary["nearest_expiry_minutes"] = min(
                int(summary.get("nearest_expiry_minutes", expiring_by_request[request_id]) or expiring_by_request[request_id]),
                expiring_by_request[request_id],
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


def _build_governance_fallback_focus_lane() -> dict:
    return {
        "lane": "",
        "reason": "write audit schema 尚未就绪，无法生成 lane 推荐",
        "tool_name": "control_plane_operator_gate",
    }
