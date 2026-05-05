"""Tests for parent side-effect dispatch helpers."""

import solo_agent.interfaces.cli_parent_dispatch as cli_parent_dispatch


def test_apply_parent_side_effects_runs_enabled_chain_in_order():
    order = []

    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-1",
        commit_plan={"summary": {}},
        config={"state": {}},
        child_batches=[{"batch_index": 1, "child_run_id": "child-1"}],
        apply_parent_publish=True,
        apply_parent_readback=True,
        apply_parent_settlement=True,
        apply_parent_archive=True,
        handlers={
            "publish": lambda **kwargs: order.append(("publish", kwargs["parent_run_id"])) or {"status": "applied", "delivery_mode": "telegram_only"},
            "readback": lambda **kwargs: order.append(("readback", kwargs["parent_publish_result"]["status"])) or {"status": "applied", "delivery_mode": "published_events_only"},
            "settlement": lambda **kwargs: order.append(("settlement", kwargs["parent_readback_result"]["status"])) or {"status": "applied", "delivery_mode": "published_events_only"},
            "archive": lambda **kwargs: order.append(("archive", kwargs["parent_settlement_result"]["status"])) or {"status": "applied", "delivery_mode": "published_events_only_parent_staging"},
        },
    )

    assert order == [
        ("publish", "parent-run-1"),
        ("readback", "applied"),
        ("settlement", "applied"),
        ("archive", "applied"),
    ]
    assert result["publish_result"]["delivery_mode"] == "telegram_only"
    assert result["readback_result"]["delivery_mode"] == "published_events_only"
    assert result["settlement_result"]["delivery_mode"] == "published_events_only"
    assert result["archive_result"]["delivery_mode"] == "published_events_only_parent_staging"
    assert result["tool_calls"] == [
        {"tool": "parent_publish", "status": "applied", "delivery_mode": "telegram_only"},
        {"tool": "parent_readback", "status": "applied", "delivery_mode": "published_events_only"},
        {"tool": "parent_settlement", "status": "applied", "delivery_mode": "published_events_only"},
        {"tool": "parent_archive", "status": "applied", "delivery_mode": "published_events_only_parent_staging"},
    ]


def test_apply_parent_side_effects_skips_disabled_chain():
    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-1",
        commit_plan={"summary": {}},
        config={"state": {}},
        child_batches=[],
        apply_parent_publish=False,
        apply_parent_readback=False,
        apply_parent_settlement=False,
        apply_parent_archive=False,
        handlers={
            "publish": lambda **kwargs: {"status": "applied"},
            "readback": lambda **kwargs: {"status": "applied"},
            "settlement": lambda **kwargs: {"status": "applied"},
            "archive": lambda **kwargs: {"status": "applied"},
        },
    )

    assert result == {
        "publish_result": None,
        "readback_result": None,
        "settlement_result": None,
        "archive_result": None,
        "tool_calls": [],
    }


def test_apply_parent_side_effects_blocks_downstream_chain_when_governance_not_clear():
    order = []

    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-2",
        commit_plan={"summary": {}},
        config={"state": {}},
        child_batches=[{"batch_index": 1, "child_run_id": "child-1"}],
        apply_parent_publish=True,
        apply_parent_readback=True,
        apply_parent_settlement=True,
        apply_parent_archive=True,
        handlers={
            "publish": lambda **kwargs: order.append("publish") or {"status": "applied", "delivery_mode": "telegram_only"},
            "readback": lambda **kwargs: order.append("readback") or {"status": "applied"},
            "settlement": lambda **kwargs: order.append("settlement") or {"status": "applied"},
            "archive": lambda **kwargs: order.append("archive") or {"status": "applied"},
            "readiness": lambda *args, **kwargs: {
                "status": "ok",
                "stage_blocked_by": "governance",
                "next_action": "clear_trial_governance_blockers",
                "blockers": ["trial_governance_not_clear", "readback_not_ready"],
                "governance": {"controller_verdict": "do_not_continue_trial"},
                "stages": {
                    "readback": {"health_state": "attention_required"},
                    "settlement": {"health_state": "attention_required"},
                    "archive": {"health_state": "attention_required"},
                },
            },
        },
    )

    assert order == ["publish"]
    assert result["publish_result"]["status"] == "applied"
    assert result["readback_result"]["status"] == "blocked"
    assert result["readback_result"]["reason"] == "trial_governance_not_clear"
    assert result["settlement_result"]["reason"] == "trial_governance_not_clear"
    assert result["archive_result"]["reason"] == "trial_governance_not_clear"
    assert result["tool_calls"][-1]["tool"] == "parent_archive"
    assert result["tool_calls"][-1]["status"] == "blocked"


def test_apply_parent_side_effects_allows_readback_but_blocks_settlement_and_archive():
    order = []

    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-3",
        commit_plan={"summary": {}},
        config={"state": {}},
        child_batches=[{"batch_index": 1, "child_run_id": "child-1"}],
        apply_parent_publish=True,
        apply_parent_readback=True,
        apply_parent_settlement=True,
        apply_parent_archive=True,
        handlers={
            "publish": lambda **kwargs: order.append("publish") or {"status": "applied", "delivery_mode": "telegram_only"},
            "readback": lambda **kwargs: order.append("readback") or {"status": "applied", "delivery_mode": "published_events_only"},
            "settlement": lambda **kwargs: order.append("settlement") or {"status": "applied"},
            "archive": lambda **kwargs: order.append("archive") or {"status": "applied"},
            "readiness": lambda *args, **kwargs: {
                "status": "ok",
                "stage_blocked_by": "settlement",
                "next_action": "stabilize_parent_settlement_admission",
                "blockers": ["settlement_not_ready"],
                "governance": {"controller_verdict": "continue_controlled_trial"},
                "stages": {
                    "readback": {"health_state": "stable"},
                    "settlement": {"health_state": "attention_required"},
                    "archive": {"health_state": "attention_required"},
                },
            },
        },
    )

    assert order == ["publish", "readback"]
    assert result["readback_result"]["status"] == "applied"
    assert result["settlement_result"]["status"] == "blocked"
    assert result["settlement_result"]["reason"] == "settlement_not_ready"
    assert result["archive_result"]["status"] == "blocked"
    assert result["archive_result"]["reason"] == "settlement_not_ready"


def test_apply_parent_side_effects_blocks_when_explicit_approval_missing():
    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-4",
        commit_plan={"summary": {"publish_applied": False}},
        config={"state": {}},
        child_batches=[],
        apply_parent_publish=True,
        handlers={
            "publish": lambda **kwargs: {"status": "applied"},
        },
        require_explicit_approval=True,
    )

    assert result["publish_result"] == {
        "status": "blocked",
        "reason": "approval_verdict_required",
        "message": "parent publish 需要显式 approval verdict，当前未提供。",
        "stage_blocked_by": "approval_protocol",
        "next_action": "request_parent_side_effect_approval",
        "controller_verdict": "approval_required",
        "health_state": "approval_required",
        "approval_protocol_stage": "publish",
    }


def test_apply_parent_side_effects_allows_approved_publish_with_active_lease():
    result = cli_parent_dispatch.apply_parent_side_effects(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run-5",
        commit_plan={"summary": {"publish_applied": False}},
        config={"state": {}},
        child_batches=[],
        apply_parent_publish=True,
        approval_verdict={
            "parent_run_id": "parent-run-5",
            "verdict": "approved",
            "approved_side_effects": ["publish"],
            "controller_verdict": "continue_controlled_trial",
        },
        execution_lease={
            "parent_run_id": "parent-run-5",
            "lease_status": "active",
            "approved_side_effects": ["publish"],
            "expires_at": "2099-01-01T00:00:00+00:00",
        },
        require_explicit_approval=True,
        handlers={
            "publish": lambda **kwargs: {"status": "applied", "delivery_mode": "telegram_only"},
        },
    )

    assert result["publish_result"] == {
        "status": "applied",
        "delivery_mode": "telegram_only",
    }
