"""Tests for Spine governance gate."""

from __future__ import annotations

from datetime import datetime, timezone

from services.spine.governance_gate import GatePolicy, evaluate_gate, get_registered_gate, register_gate


UTC = timezone.utc


def test_evaluate_gate_passes_when_all_required_conditions_match():
    policy = GatePolicy(
        gate_name="health_gate",
        required_conditions={"health_status": "healthy", "smoke_status": "passed"},
        block_action="stop_execution",
        pass_action="continue_execution",
    )

    verdict = evaluate_gate(
        policy,
        {"health_status": "healthy", "smoke_status": "passed"},
        checked_at=datetime(2026, 4, 6, 9, 0, tzinfo=UTC),
    )

    assert verdict.passed is True
    assert verdict.blocked is False
    assert verdict.reason == "all_required_conditions_satisfied"
    assert verdict.checked_at == "2026-04-06T09:00:00+00:00"


def test_evaluate_gate_blocks_when_context_is_missing_or_mismatched():
    policy = GatePolicy(
        gate_name="quota_gate",
        required_conditions={"quota_ok": True, "lease_status": {"active", "consumed"}},
        block_action="block_write",
        pass_action="allow_write",
    )

    verdict = evaluate_gate(
        policy,
        {"quota_ok": False},
        checked_at=datetime(2026, 4, 6, 9, 0, tzinfo=UTC),
    )

    assert verdict.passed is False
    assert verdict.blocked is True
    assert "missing=lease_status" in verdict.reason
    assert "mismatch=quota_ok" in verdict.reason


def test_register_gate_stores_policy_by_domain():
    policy = GatePolicy(
        gate_name="operator_gate",
        required_conditions={"operator_present": True},
        block_action="wait_for_operator",
        pass_action="start_review",
    )

    registered = register_gate("heart", policy)
    resolved = get_registered_gate("heart", "operator_gate")

    assert registered is policy
    assert resolved == policy
