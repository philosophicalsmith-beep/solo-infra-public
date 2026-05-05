"""Spine S2 通用审批协议。

本模块提供跨 domain 复用的 approval/verdict/lease/receipt/lifecycle 结构，
控制平面等领域模块只负责把自己的字段名映射到这里，不再自持审批流程骨架。
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


DEFAULT_SHARED_CONSUMERS = ("control_plane", "smoke_client", "external_client")
LIFECYCLE_EVENT_TYPES = (
    "approval_request",
    "approval_verdict",
    "approval_cancellation",
    "execution_lease",
    "lease_transition",
    "execution_receipt",
    "recovery_action",
)
TERMINAL_REQUEST_STATUSES = (
    "executed",
    "cancelled",
    "rejected",
)
TERMINAL_LEASE_STATUSES = (
    "consumed",
    "expired",
    "revoked",
)
RECOVERY_STATUSES = (
    "recovery_not_needed",
    "recovery_pending",
    "recovery_resolved",
)


class ApprovalRequest(TypedDict):
    contract_name: str
    lane: str
    request_id: str
    parent_run_id: str
    requested_items: list[str]
    requested_budget: dict[str, Any]
    observed_budget: dict[str, Any]
    state_snapshot: dict[str, Any]
    commit_state: dict[str, Any]
    shared_consumers: list[str]
    operator_context: NotRequired[dict[str, Any]]
    extensions: NotRequired[dict[str, Any]]


class ApprovalVerdict(TypedDict):
    contract_name: str
    lane: str
    request_id: str
    parent_run_id: str
    requested_items: list[str]
    approved_items: list[str]
    verdict: str
    reason_codes: list[str]
    reviewed_at: str
    shared_consumers: list[str]
    controller_verdict: NotRequired[str]
    operator_context: NotRequired[dict[str, Any]]
    extensions: NotRequired[dict[str, Any]]


class ExecutionLease(TypedDict):
    contract_name: str
    lane: str
    request_id: str
    lease_id: str
    lease_status: str
    parent_run_id: str
    requested_items: list[str]
    approved_items: list[str]
    issued_at: str
    expires_at: str
    remaining_budget: dict[str, Any]
    shared_consumers: list[str]
    operator_context: NotRequired[dict[str, Any]]
    extensions: NotRequired[dict[str, Any]]


class ExecutionReceipt(TypedDict):
    contract_name: str
    lane: str
    parent_run_id: str
    execution_tool: str
    request_id: str
    lease_id: str
    execution_id: str
    execution_status: str
    applied_operations: list[str]
    blocked_operations: list[str]
    result_summary: dict[str, Any]
    shared_consumers: list[str]
    operator_context: NotRequired[dict[str, Any]]
    extensions: NotRequired[dict[str, Any]]


class LifecycleEvent(TypedDict):
    event_type: str
    lane: str
    parent_run_id: str
    recorded_at: str
    payload: dict[str, Any]
    request_id: NotRequired[str]
    lease_id: NotRequired[str]
    status: NotRequired[str]


def build_approval_request(
    *,
    contract_name: str,
    lane: str,
    parent_run_id: str,
    requested_items: list[str],
    requested_budget: dict[str, Any] | None = None,
    observed_budget: dict[str, Any] | None = None,
    state_snapshot: dict[str, Any] | None = None,
    commit_state: dict[str, Any] | None = None,
    request_id: str = "",
    operator_context: dict[str, Any] | None = None,
    extensions: dict[str, Any] | None = None,
    shared_consumers: tuple[str, ...] | list[str] = DEFAULT_SHARED_CONSUMERS,
) -> ApprovalRequest:
    payload: ApprovalRequest = {
        "contract_name": str(contract_name or "").strip(),
        "lane": str(lane or "").strip(),
        "request_id": str(request_id or "").strip(),
        "parent_run_id": str(parent_run_id or "").strip(),
        "requested_items": list(requested_items or []),
        "requested_budget": dict(requested_budget or {}),
        "observed_budget": dict(observed_budget or {}),
        "state_snapshot": dict(state_snapshot or {}),
        "commit_state": dict(commit_state or {}),
        "shared_consumers": list(shared_consumers or DEFAULT_SHARED_CONSUMERS),
    }
    if operator_context:
        payload["operator_context"] = dict(operator_context or {})
    if extensions:
        payload["extensions"] = dict(extensions or {})
    return payload


def record_verdict(
    *,
    contract_name: str,
    request: ApprovalRequest | dict[str, Any],
    verdict: str,
    reason_codes: list[str],
    approved_items: list[str],
    reviewed_at: str,
    request_id: str = "",
    controller_verdict: str = "",
    operator_context: dict[str, Any] | None = None,
    extensions: dict[str, Any] | None = None,
) -> ApprovalVerdict:
    payload: ApprovalVerdict = {
        "contract_name": str(contract_name or "").strip(),
        "lane": str(request.get("lane", "") or "").strip(),
        "request_id": str(request_id or request.get("request_id", "") or "").strip(),
        "parent_run_id": str(request.get("parent_run_id", "") or "").strip(),
        "requested_items": list(request.get("requested_items", []) or []),
        "approved_items": list(approved_items or []),
        "verdict": str(verdict or "").strip(),
        "reason_codes": list(reason_codes or []),
        "reviewed_at": str(reviewed_at or "").strip(),
        "shared_consumers": list(request.get("shared_consumers", DEFAULT_SHARED_CONSUMERS) or DEFAULT_SHARED_CONSUMERS),
    }
    normalized_controller_verdict = str(controller_verdict or "").strip()
    if normalized_controller_verdict:
        payload["controller_verdict"] = normalized_controller_verdict
    merged_operator_context = dict(operator_context or request.get("operator_context", {}) or {})
    if merged_operator_context:
        payload["operator_context"] = merged_operator_context
    if extensions:
        payload["extensions"] = dict(extensions or {})
    return payload


def acquire_lease(
    *,
    contract_name: str,
    request: ApprovalRequest | dict[str, Any],
    verdict: ApprovalVerdict | dict[str, Any],
    lease_id: str,
    lease_status: str,
    issued_at: str,
    expires_at: str,
    remaining_budget: dict[str, Any],
    request_id: str = "",
    operator_context: dict[str, Any] | None = None,
    extensions: dict[str, Any] | None = None,
) -> ExecutionLease:
    payload: ExecutionLease = {
        "contract_name": str(contract_name or "").strip(),
        "lane": str(request.get("lane", "") or "").strip(),
        "request_id": str(request_id or request.get("request_id", "") or "").strip(),
        "lease_id": str(lease_id or "").strip(),
        "lease_status": str(lease_status or "").strip(),
        "parent_run_id": str(request.get("parent_run_id", "") or "").strip(),
        "requested_items": list(request.get("requested_items", []) or []),
        "approved_items": list(verdict.get("approved_items", []) or []),
        "issued_at": str(issued_at or "").strip(),
        "expires_at": str(expires_at or "").strip(),
        "remaining_budget": dict(remaining_budget or {}),
        "shared_consumers": list(request.get("shared_consumers", DEFAULT_SHARED_CONSUMERS) or DEFAULT_SHARED_CONSUMERS),
    }
    merged_operator_context = dict(operator_context or verdict.get("operator_context", {}) or {})
    if merged_operator_context:
        payload["operator_context"] = merged_operator_context
    if extensions:
        payload["extensions"] = dict(extensions or {})
    return payload


def release_lease(
    lease: ExecutionLease | dict[str, Any],
    *,
    lease_status: str,
    released_at: str,
    reason_codes: list[str] | None = None,
    operator_context: dict[str, Any] | None = None,
) -> ExecutionLease:
    payload: ExecutionLease = {
        "contract_name": str(lease.get("contract_name", "") or "").strip(),
        "lane": str(lease.get("lane", "") or "").strip(),
        "request_id": str(lease.get("request_id", "") or "").strip(),
        "lease_id": str(lease.get("lease_id", "") or "").strip(),
        "lease_status": str(lease_status or "").strip(),
        "parent_run_id": str(lease.get("parent_run_id", "") or "").strip(),
        "requested_items": list(lease.get("requested_items", []) or []),
        "approved_items": list(lease.get("approved_items", []) or []),
        "issued_at": str(lease.get("issued_at", "") or "").strip(),
        "expires_at": str(lease.get("expires_at", "") or "").strip(),
        "remaining_budget": dict(lease.get("remaining_budget", {}) or {}),
        "shared_consumers": list(lease.get("shared_consumers", DEFAULT_SHARED_CONSUMERS) or DEFAULT_SHARED_CONSUMERS),
    }
    merged_operator_context = dict(operator_context or lease.get("operator_context", {}) or {})
    if merged_operator_context:
        payload["operator_context"] = merged_operator_context
    payload["extensions"] = dict(lease.get("extensions", {}) or {})
    payload["extensions"].update(
        {
            "released_at": str(released_at or "").strip(),
            "reason_codes": list(reason_codes or []),
        }
    )
    return payload


def record_receipt(
    *,
    contract_name: str,
    lane: str,
    parent_run_id: str,
    execution_tool: str,
    request_id: str,
    lease_id: str,
    execution_id: str,
    execution_status: str,
    applied_operations: list[str],
    blocked_operations: list[str],
    result_summary: dict[str, Any],
    operator_context: dict[str, Any] | None = None,
    extensions: dict[str, Any] | None = None,
    shared_consumers: tuple[str, ...] | list[str] = DEFAULT_SHARED_CONSUMERS,
) -> ExecutionReceipt:
    payload: ExecutionReceipt = {
        "contract_name": str(contract_name or "").strip(),
        "lane": str(lane or "").strip(),
        "parent_run_id": str(parent_run_id or "").strip(),
        "execution_tool": str(execution_tool or "").strip(),
        "request_id": str(request_id or "").strip(),
        "lease_id": str(lease_id or "").strip(),
        "execution_id": str(execution_id or "").strip(),
        "execution_status": str(execution_status or "").strip(),
        "applied_operations": list(applied_operations or []),
        "blocked_operations": list(blocked_operations or []),
        "result_summary": dict(result_summary or {}),
        "shared_consumers": list(shared_consumers or DEFAULT_SHARED_CONSUMERS),
    }
    if operator_context:
        payload["operator_context"] = dict(operator_context or {})
    if extensions:
        payload["extensions"] = dict(extensions or {})
    return payload


def build_lifecycle_event(
    *,
    event_type: str,
    lane: str,
    parent_run_id: str,
    recorded_at: str,
    payload: dict[str, Any],
    request_id: str = "",
    lease_id: str = "",
    status: str = "",
) -> LifecycleEvent:
    event: LifecycleEvent = {
        "event_type": str(event_type or "").strip(),
        "lane": str(lane or "").strip(),
        "parent_run_id": str(parent_run_id or "").strip(),
        "recorded_at": str(recorded_at or "").strip(),
        "payload": dict(payload or {}),
    }
    if request_id:
        event["request_id"] = str(request_id or "").strip()
    if lease_id:
        event["lease_id"] = str(lease_id or "").strip()
    if status:
        event["status"] = str(status or "").strip()
    return event


__all__ = [
    "ApprovalRequest",
    "ApprovalVerdict",
    "DEFAULT_SHARED_CONSUMERS",
    "ExecutionLease",
    "ExecutionReceipt",
    "LIFECYCLE_EVENT_TYPES",
    "LifecycleEvent",
    "RECOVERY_STATUSES",
    "TERMINAL_LEASE_STATUSES",
    "TERMINAL_REQUEST_STATUSES",
    "acquire_lease",
    "build_approval_request",
    "build_lifecycle_event",
    "record_receipt",
    "record_verdict",
    "release_lease",
]
