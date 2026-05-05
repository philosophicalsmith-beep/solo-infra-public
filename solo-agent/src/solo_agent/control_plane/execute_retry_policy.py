"""Retry safety policy for bounded control-plane execute lanes."""

from __future__ import annotations


EXECUTE_RETRY_SAFETY_POLICY_CONTRACT_NAME = "control_plane_execute_retry_safety_policy_v1"

EXECUTE_RECEIPT_INSPECTION_LANES = [
    {
        "lane": "hotlist_intake",
        "execute_tool": "execute_approved_hotlist_intake",
        "inspect_tool": "inspect_hotlist_intake_receipts",
    },
    {
        "lane": "world_intelligence_governance_actions",
        "execute_tool": "execute_approved_world_intelligence_governance_actions",
        "inspect_tool": "inspect_world_intelligence_governance_action_receipts",
    },
    {
        "lane": "world_intelligence_batch_actions",
        "execute_tool": "execute_approved_world_intelligence_batch_actions",
        "inspect_tool": "inspect_world_intelligence_batch_action_receipts",
    },
    {
        "lane": "knowledge_governance",
        "execute_tool": "execute_approved_knowledge_governance_decisions",
        "inspect_tool": "inspect_knowledge_governance_receipts",
    },
    {
        "lane": "knowledge_merge",
        "execute_tool": "execute_approved_knowledge_merge_actions",
        "inspect_tool": "inspect_knowledge_merge_action_receipts",
    },
]

_INSPECT_TOOL_BY_EXECUTE_TOOL = {
    lane["execute_tool"]: lane["inspect_tool"]
    for lane in EXECUTE_RECEIPT_INSPECTION_LANES
}
_SUCCESS_STATUSES = {
    "ok",
    "success",
    "succeeded",
    "executed",
    "completed",
    "applied",
    "saved",
    "duplicate",
    "no_op",
    "noop",
    "already_applied",
}
_FAILURE_STATUSES = {
    "failed",
    "error",
    "blocked",
    "partial",
    "dead_letter",
}
_PENDING_STATUSES = {
    "pending",
    "in_progress",
    "processing",
}


def build_execute_retry_safety_policy_payload() -> dict:
    """Return the stable policy external clients should follow after unknown execute results."""

    return {
        "contract_name": EXECUTE_RETRY_SAFETY_POLICY_CONTRACT_NAME,
        "status": "ok",
        "lanes": [dict(lane) for lane in EXECUTE_RECEIPT_INSPECTION_LANES],
        "rules": [
            "execute_exception_or_unknown_return_requires_receipt_inspection_first",
            "successful_receipt_or_observed_target_state_change_forbids_retry",
            "retry_must_reuse_original_request_id",
            "retry_requires_explicit_reason",
            "new_request_id_after_unknown_execute_is_forbidden",
        ],
        "client_sequence": [
            "preview",
            "execute_with_request_id",
            "on_exception_or_unknown_return_call_matching_inspect_tool",
            "if_receipt_success_or_target_state_changed_stop",
            "if_retry_is_still_needed_reuse_same_request_id_with_reason",
        ],
    }


def decide_execute_retry_after_unknown(
    *,
    execute_tool: str,
    original_request_id: str,
    attempted_retry_request_id: str = "",
    receipt_payload: dict | None = None,
    target_state_changed: bool = False,
    retry_reason: str = "",
) -> dict:
    """Decide whether a client may retry after an execute exception or unknown return."""

    normalized_execute_tool = str(execute_tool or "").strip()
    normalized_original_request_id = str(original_request_id or "").strip()
    normalized_attempted_request_id = str(attempted_retry_request_id or "").strip()
    normalized_retry_reason = str(retry_reason or "").strip()
    inspect_tool = _INSPECT_TOOL_BY_EXECUTE_TOOL.get(normalized_execute_tool, "")

    if not inspect_tool:
        return {
            "status": "invalid_input",
            "retry_allowed": False,
            "reason": "unknown_execute_tool",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": "",
            "request_id": normalized_original_request_id,
        }
    if not normalized_original_request_id:
        return {
            "status": "invalid_input",
            "retry_allowed": False,
            "reason": "request_id_required",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
        }
    if normalized_attempted_request_id and normalized_attempted_request_id != normalized_original_request_id:
        return {
            "status": "blocked",
            "retry_allowed": False,
            "reason": "new_request_id_forbidden_after_unknown_execute",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "attempted_retry_request_id": normalized_attempted_request_id,
            "next_step": "inspect_original_request_receipt",
        }
    if receipt_payload is None:
        return {
            "status": "inspect_required",
            "retry_allowed": False,
            "reason": "receipt_inspection_required_before_retry",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "next_step": "inspect_original_request_receipt",
        }

    receipt_result = _classify_receipt_payload(
        receipt_payload,
        request_id=normalized_original_request_id,
    )
    if receipt_result["success"] or bool(target_state_changed):
        return {
            "status": "retry_forbidden",
            "retry_allowed": False,
            "reason": "receipt_success_or_target_state_changed",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "receipt": receipt_result,
            "target_state_changed": bool(target_state_changed),
        }
    if receipt_result["pending"]:
        return {
            "status": "receipt_pending",
            "retry_allowed": False,
            "reason": "receipt_pending_inspection_required",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "receipt": receipt_result,
            "next_step": "inspect_original_request_receipt",
        }
    if normalized_attempted_request_id != normalized_original_request_id:
        return {
            "status": "retry_requires_same_request_id",
            "retry_allowed": False,
            "reason": "retry_must_reuse_original_request_id",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "receipt": receipt_result,
        }
    if not normalized_retry_reason:
        return {
            "status": "retry_reason_required",
            "retry_allowed": False,
            "reason": "retry_requires_explicit_reason",
            "execute_tool": normalized_execute_tool,
            "inspect_tool": inspect_tool,
            "request_id": normalized_original_request_id,
            "receipt": receipt_result,
        }
    return {
        "status": "retry_allowed",
        "retry_allowed": True,
        "reason": "same_request_id_after_receipt_inspection",
        "execute_tool": normalized_execute_tool,
        "inspect_tool": inspect_tool,
        "request_id": normalized_original_request_id,
        "retry_reason": normalized_retry_reason,
        "receipt": receipt_result,
    }


def _classify_receipt_payload(receipt_payload: dict, *, request_id: str) -> dict:
    payload = dict(receipt_payload or {})
    items = [
        dict(item)
        for item in list(payload.get("items") or payload.get("receipts") or [])
        if isinstance(item, dict)
    ]
    matching_items = [
        item
        for item in items
        if not str(item.get("request_id", "") or "").strip()
        or str(item.get("request_id", "") or "").strip() == request_id
    ]
    statuses = [
        str(item.get("status") or item.get("result") or item.get("receipt_status") or "").strip().lower()
        for item in matching_items
    ]
    top_status = str(payload.get("status", "") or "").strip().lower()
    has_receipt = bool(matching_items) or int(payload.get("count") or 0) > 0
    has_failure = top_status in _FAILURE_STATUSES or any(status in _FAILURE_STATUSES for status in statuses)
    has_pending = top_status in _PENDING_STATUSES or any(status in _PENDING_STATUSES for status in statuses)
    has_success = (
        has_receipt
        and not has_failure
        and not has_pending
        and (top_status in _SUCCESS_STATUSES or any(status in _SUCCESS_STATUSES for status in statuses))
    )
    return {
        "inspected": True,
        "has_receipt": has_receipt,
        "success": has_success,
        "pending": has_pending,
        "top_status": top_status,
        "matching_item_count": len(matching_items),
        "statuses": statuses,
    }
