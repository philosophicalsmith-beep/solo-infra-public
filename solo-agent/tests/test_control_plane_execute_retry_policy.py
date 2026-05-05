from solo_agent.control_plane.execute_retry_policy import (
    EXECUTE_RETRY_SAFETY_POLICY_CONTRACT_NAME,
    build_execute_retry_safety_policy_payload,
    decide_execute_retry_after_unknown,
)


def test_execute_retry_policy_requires_receipt_inspection_before_retry():
    decision = decide_execute_retry_after_unknown(
        execute_tool="execute_approved_hotlist_intake",
        original_request_id="smoke-1",
        attempted_retry_request_id="smoke-1",
        retry_reason="network error after execute",
    )

    assert decision["status"] == "inspect_required"
    assert decision["retry_allowed"] is False
    assert decision["inspect_tool"] == "inspect_hotlist_intake_receipts"


def test_execute_retry_policy_blocks_new_request_id_after_unknown_execute():
    decision = decide_execute_retry_after_unknown(
        execute_tool="execute_approved_world_intelligence_batch_actions",
        original_request_id="smoke-1",
        attempted_retry_request_id="smoke-2",
        receipt_payload={"status": "ok", "count": 0, "items": []},
        retry_reason="try again",
    )

    assert decision["status"] == "blocked"
    assert decision["retry_allowed"] is False
    assert decision["reason"] == "new_request_id_forbidden_after_unknown_execute"


def test_execute_retry_policy_forbids_retry_after_successful_receipt():
    decision = decide_execute_retry_after_unknown(
        execute_tool="execute_approved_knowledge_governance_decisions",
        original_request_id="kgov-1",
        attempted_retry_request_id="kgov-1",
        receipt_payload={
            "status": "ok",
            "count": 1,
            "items": [{"request_id": "kgov-1", "status": "ok"}],
        },
        retry_reason="client lost response",
    )

    assert decision["status"] == "retry_forbidden"
    assert decision["retry_allowed"] is False
    assert decision["receipt"]["success"] is True


def test_execute_retry_policy_allows_only_same_request_id_with_reason_after_empty_receipt():
    decision = decide_execute_retry_after_unknown(
        execute_tool="execute_approved_hotlist_intake",
        original_request_id="hotlist-1",
        attempted_retry_request_id="hotlist-1",
        receipt_payload={"status": "ok", "count": 0, "items": []},
        retry_reason="same request replay after socket close",
    )

    assert decision["status"] == "retry_allowed"
    assert decision["retry_allowed"] is True
    assert decision["request_id"] == "hotlist-1"


def test_execute_retry_policy_blocks_retry_while_receipt_is_pending():
    decision = decide_execute_retry_after_unknown(
        execute_tool="execute_approved_world_intelligence_governance_actions",
        original_request_id="gov-1",
        attempted_retry_request_id="gov-1",
        receipt_payload={
            "status": "ok",
            "count": 1,
            "items": [{"request_id": "gov-1", "status": "pending"}],
        },
        retry_reason="same request replay after timeout",
    )

    assert decision["status"] == "receipt_pending"
    assert decision["retry_allowed"] is False
    assert decision["receipt"]["pending"] is True
    assert decision["receipt"]["success"] is False


def test_execute_retry_policy_payload_lists_all_v2_execute_lanes():
    payload = build_execute_retry_safety_policy_payload()
    lanes = {lane["execute_tool"]: lane["inspect_tool"] for lane in payload["lanes"]}

    assert payload["contract_name"] == EXECUTE_RETRY_SAFETY_POLICY_CONTRACT_NAME
    assert lanes == {
        "execute_approved_hotlist_intake": "inspect_hotlist_intake_receipts",
        "execute_approved_world_intelligence_governance_actions": "inspect_world_intelligence_governance_action_receipts",
        "execute_approved_world_intelligence_batch_actions": "inspect_world_intelligence_batch_action_receipts",
        "execute_approved_knowledge_governance_decisions": "inspect_knowledge_governance_receipts",
        "execute_approved_knowledge_merge_actions": "inspect_knowledge_merge_action_receipts",
    }
