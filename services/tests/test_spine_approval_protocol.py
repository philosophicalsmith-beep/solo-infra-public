"""Tests for Spine approval protocol."""

from __future__ import annotations

from services.spine.approval_protocol import (
    acquire_lease,
    build_approval_request,
    build_lifecycle_event,
    record_receipt,
    record_verdict,
    release_lease,
)


def test_build_approval_request_returns_generic_authoritative_shape():
    request = build_approval_request(
        contract_name="approval_request_v1",
        lane="parent_side_effects",
        parent_run_id="run-parent-1",
        requested_items=["publish", "readback"],
        requested_budget={"publish_count": 3},
        observed_budget={"publish_count": 2},
        state_snapshot={"status": "ready"},
        commit_state={"publish_ready": True},
        request_id="request-1",
        operator_context={"operator": "local"},
        extensions={"receipt_summary": {"count": 1}},
    )

    assert request == {
        "contract_name": "approval_request_v1",
        "lane": "parent_side_effects",
        "request_id": "request-1",
        "parent_run_id": "run-parent-1",
        "requested_items": ["publish", "readback"],
        "requested_budget": {"publish_count": 3},
        "observed_budget": {"publish_count": 2},
        "state_snapshot": {"status": "ready"},
        "commit_state": {"publish_ready": True},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        "operator_context": {"operator": "local"},
        "extensions": {"receipt_summary": {"count": 1}},
    }


def test_release_lease_preserves_payload_and_records_release_metadata():
    request = build_approval_request(
        contract_name="approval_request_v1",
        lane="parent_side_effects",
        parent_run_id="run-parent-1",
        requested_items=["publish"],
    )
    verdict = record_verdict(
        contract_name="approval_verdict_v1",
        request=request,
        verdict="approved",
        reason_codes=[],
        approved_items=["publish"],
        reviewed_at="2026-04-05T01:00:00+08:00",
    )
    lease = acquire_lease(
        contract_name="execution_lease_v1",
        request=request,
        verdict=verdict,
        lease_id="lease-1",
        lease_status="active",
        issued_at="2026-04-05T01:00:00+08:00",
        expires_at="2026-04-05T01:20:00+08:00",
        remaining_budget={"publish_count": 1},
    )

    released = release_lease(
        lease,
        lease_status="consumed",
        released_at="2026-04-05T01:05:00+08:00",
        reason_codes=["execution_complete"],
    )

    assert released["lease_status"] == "consumed"
    assert released["extensions"]["released_at"] == "2026-04-05T01:05:00+08:00"
    assert released["extensions"]["reason_codes"] == ["execution_complete"]


def test_record_receipt_and_build_lifecycle_event_return_structured_payloads():
    receipt = record_receipt(
        contract_name="execution_receipt_v1",
        lane="taskforge_inbox_batch",
        parent_run_id="run-parent-1",
        execution_tool="execute_approved_taskforge_inbox_batch_apply",
        request_id="request-1",
        lease_id="lease-1",
        execution_id="execution-1",
        execution_status="applied",
        applied_operations=["apply_inbox_batch"],
        blocked_operations=[],
        result_summary={"applied_count": 3},
    )
    event = build_lifecycle_event(
        event_type="execution_receipt",
        lane="taskforge_inbox_batch",
        parent_run_id="run-parent-1",
        recorded_at="2026-04-05T01:06:00+08:00",
        payload=receipt,
        request_id="request-1",
        lease_id="lease-1",
        status="applied",
    )

    assert receipt["execution_tool"] == "execute_approved_taskforge_inbox_batch_apply"
    assert receipt["result_summary"]["applied_count"] == 3
    assert event["event_type"] == "execution_receipt"
    assert event["payload"] == receipt
    assert event["status"] == "applied"
