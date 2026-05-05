"""Tests for the TaskForge inbox batch bounded write lane."""

from pathlib import Path

from solo_agent.control_plane.execution import (
    execute_approved_taskforge_inbox_batch_apply,
    preview_taskforge_inbox_batch_apply,
)
from solo_agent.control_plane.read_models import (
    execute_approved_taskforge_inbox_batch_apply_data,
    preview_taskforge_inbox_batch_apply_data,
)
from solo_agent.core.fact_store import (
    init_fact_tables,
    list_control_plane_execution_receipts,
    list_control_plane_write_lane_statuses,
)


def test_preview_taskforge_inbox_batch_apply_is_stateless_no_db_write(monkeypatch, tmp_path):
    """preview 不应写库，前后 approval ledger 计数不变。"""
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)
    monkeypatch.setattr(
        "solo_agent.control_plane.execution.execute_taskforge_inbox_batch",
        lambda db_path, limit=20, accept_threshold=85, apply_changes=False: {
            "run_id": "20260404-090000-inbox-batch-preview",
            "summary": {
                "total_count": 2,
                "candidate_accept_count": 1,
                "candidate_reject_count": 1,
                "candidate_hold_count": 0,
                "accepted_count": 0,
                "rejected_count": 0,
                "held_count": 2,
                "apply_changes": apply_changes,
                "accept_threshold": accept_threshold,
            },
            "decisions": [],
        },
    )

    before_statuses = list_control_plane_write_lane_statuses(fact_db_path, lane="taskforge_inbox_batch", limit=5)

    result = preview_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=12,
        accept_threshold=90,
        principal_id="claude",
        capability_profile="workflow_operator",
        cockpit_name="claude_code",
        session_id="claude_code:claude",
    )

    assert result["status"] == "ok"
    assert result["lane"] == "taskforge_inbox_batch"
    assert result["preview"]["selection_window"] == {"limit": 12, "accept_threshold": 90}
    assert result["approval_verdict"]["verdict"] == "approved"
    after_statuses = list_control_plane_write_lane_statuses(fact_db_path, lane="taskforge_inbox_batch", limit=5)
    assert len(after_statuses) == len(before_statuses)


def test_preview_taskforge_inbox_batch_apply_is_stateless_for_hermes_scope(monkeypatch, tmp_path):
    """hermes scope 的 preview 应返回 preview_only 且不落库。"""
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)
    monkeypatch.setattr(
        "solo_agent.control_plane.execution.execute_taskforge_inbox_batch",
        lambda db_path, limit=20, accept_threshold=85, apply_changes=False: {
            "run_id": "20260404-090000-inbox-batch-preview",
            "summary": {
                "total_count": 2,
                "candidate_accept_count": 1,
                "candidate_reject_count": 1,
                "candidate_hold_count": 0,
                "accepted_count": 0,
                "rejected_count": 0,
                "held_count": 2,
                "apply_changes": apply_changes,
                "accept_threshold": accept_threshold,
            },
            "decisions": [],
        },
    )

    result = preview_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=12,
        accept_threshold=90,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="hermes:main",
    )

    assert result["status"] == "ok"
    assert result["approval_verdict"]["verdict"] == "preview_only"
    assert result["execution_lease"]["lease_status"] == "not_issued"
    statuses = list_control_plane_write_lane_statuses(fact_db_path, lane="taskforge_inbox_batch", limit=5)
    assert statuses == []


def test_execute_approved_taskforge_inbox_batch_apply_records_receipt(monkeypatch, tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    monkeypatch.setattr(
        "solo_agent.control_plane.execution.execute_taskforge_inbox_batch",
        lambda db_path, limit=20, accept_threshold=85, apply_changes=False: {
            "run_id": "20260404-090000-inbox-batch-preview",
            "summary": {
                "total_count": 2,
                "candidate_accept_count": 1,
                "candidate_reject_count": 1,
                "candidate_hold_count": 0,
                "accepted_count": 1 if apply_changes else 0,
                "rejected_count": 1 if apply_changes else 0,
                "held_count": 0 if apply_changes else 2,
                "apply_changes": apply_changes,
                "accept_threshold": accept_threshold,
            },
            "decisions": [],
            **({"run_record": {"run_type": "inbox_batch_apply"}} if apply_changes else {}),
        },
    )

    preview = preview_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=10,
        accept_threshold=85,
    )
    result = execute_approved_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        parent_run_id=preview["parent_run_id"],
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
    )

    assert result["status"] == "ok"
    assert result["applied_operations"] == ["apply_inbox_batch"]
    receipts = list_control_plane_execution_receipts(fact_db_path, lane="taskforge_inbox_batch", limit=5)
    assert receipts[0]["payload"]["execution_tool"] == "execute_approved_taskforge_inbox_batch_apply"
    statuses = list_control_plane_write_lane_statuses(fact_db_path, lane="taskforge_inbox_batch", limit=5)
    assert statuses[0]["request_status"] == "executed"
    assert statuses[0]["lease_status"] == "consumed"


def test_execute_approved_taskforge_inbox_batch_apply_blocks_mismatched_operator_context(monkeypatch, tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    monkeypatch.setattr(
        "solo_agent.control_plane.execution.execute_taskforge_inbox_batch",
        lambda db_path, limit=20, accept_threshold=85, apply_changes=False: {
            "run_id": "20260404-090000-inbox-batch-preview",
            "summary": {
                "total_count": 2,
                "candidate_accept_count": 1,
                "candidate_reject_count": 1,
                "candidate_hold_count": 0,
                "accepted_count": 1 if apply_changes else 0,
                "rejected_count": 1 if apply_changes else 0,
                "held_count": 0 if apply_changes else 2,
                "apply_changes": apply_changes,
                "accept_threshold": accept_threshold,
            },
            "decisions": [],
            **({"run_record": {"run_type": "inbox_batch_apply"}} if apply_changes else {}),
        },
    )

    preview = preview_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=10,
        accept_threshold=85,
        principal_id="worker-a",
        capability_profile="workflow_operator",
        cockpit_name="claude_code",
        session_id="claude_code:worker-a",
    )
    result = execute_approved_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        parent_run_id=preview["parent_run_id"],
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="worker-b",
        capability_profile="workflow_operator",
        cockpit_name="claude_code",
        session_id="claude_code:worker-b",
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "operator_context_mismatch"

    retry_result = execute_approved_taskforge_inbox_batch_apply(
        runtime_config={"state": {"fact_db": fact_db_path}},
        parent_run_id=preview["parent_run_id"],
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="worker-b",
        capability_profile="workflow_operator",
        cockpit_name="claude_code",
        session_id="claude_code:worker-b",
    )

    assert retry_result["status"] == "blocked"
    assert retry_result["reason"] == "operator_context_mismatch"


def test_taskforge_inbox_batch_lane_read_models_attach_contract_metadata():
    preview_payload = preview_taskforge_inbox_batch_apply_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        limit=8,
        accept_threshold=88,
        preview_handler=lambda runtime_config, limit=20, accept_threshold=85: {
            "status": "ok",
            "lane": "taskforge_inbox_batch",
            "parent_run_id": "run-preview",
            "preview": {"summary": {"candidate_accept_count": 1}},
            "approval_request": {"request_id": "req-1"},
            "approval_verdict": {"approved_operations": ["apply_inbox_batch"]},
            "execution_lease": {"lease_status": "active"},
        },
    )
    execution_payload = execute_approved_taskforge_inbox_batch_apply_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="run-preview",
        approval_verdict={"approved_operations": ["apply_inbox_batch"]},
        execution_lease={"lease_status": "active"},
        execution_handler=lambda runtime_config, parent_run_id, approval_verdict, execution_lease: {
            "status": "ok",
            "parent_run_id": parent_run_id,
            "approved_operations": approval_verdict["approved_operations"],
            "applied_operations": ["apply_inbox_batch"],
            "blocked_operations": [],
            "result": {"summary": {"accepted_count": 1}},
            "execution_receipt": {"execution_id": "exec-1"},
        },
    )

    assert preview_payload["shared_contract"]["contract_name"] == "taskforge_inbox_batch_apply_approval_bundle_v1"
    assert preview_payload["operator_surface"]["tool_access"] == "approval_request"
    assert execution_payload["execution_contract"]["contract_name"] == "approved_taskforge_inbox_batch_apply_execution_v1"
    assert execution_payload["operator_surface"]["tool_access"] == "approval_gated_write"
