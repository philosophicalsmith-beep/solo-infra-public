"""Tests for the deterministic local recovery engine."""

from datetime import datetime

from solo_agent.recovery.engine import dispatch_resume_recovery_plan, plan_resume_recovery


def test_plan_resume_recovery_builds_dispatchable_ready_item():
    plan = plan_resume_recovery(
        "/tmp/fact.db",
        limit=3,
        now=datetime(2026, 4, 11, 20, 30, 0),
        candidate_loader=lambda fact_db_path, limit=10: [
            {
                "run_id": "run-1",
                "status": "incomplete",
                "recovery_point": "phase:public_research",
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
        recovery_run_loader=lambda fact_db_path, run_ids=None, limit=10: [
            {
                "run_id": "run-1",
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
        resume_run_loader=lambda fact_db_path, source_run_id=None, limit=10: [],
        strategy_builder=lambda trace_row: {
            "resume_policy_status": "ready",
            "resume_policy_decision": "resume_now",
            "resume_policy_reason_codes": ["eligible_resume"],
            "resume_policy_retry_count": 0,
            "resume_policy_cooldown_remaining_minutes": 0,
            "operator_resume_status": "ready",
            "operator_resume_mode": "continue_from_transcript",
            "operator_resume_reason": "continuation_ready",
            "operator_resume_scope": "transcript_only",
            "operator_resume_is_fallback": False,
            "operator_resume_command_preview": f"solo-agent --resume-run {trace_row['run_id']}",
        },
        wake_request_builder=lambda candidate, now=None: {
            "event_source": "resume_recovery",
            "event_name": "resume_candidate",
            "event_ref": candidate["run_id"],
            "wake_at": now.isoformat(),
        },
        wake_gate_builder=lambda wake_request, now: {
            "should_wake": True,
            "wake_at": wake_request["wake_at"],
            "checked_at": now.isoformat(),
        },
    )

    assert plan["status"] == "ok"
    assert plan["summary"] == {
        "candidate_count": 1,
        "dispatchable_count": 1,
        "continue_ready_count": 1,
        "restart_ready_count": 0,
        "restart_fallback_count": 0,
        "cooldown_count": 0,
        "manual_review_count": 0,
        "blocked_count": 0,
        "wake_request_count": 1,
    }
    assert plan["items"][0]["lane"] == "continue_from_transcript"
    assert plan["items"][0]["dispatch_contract"] == {
        "dispatch_type": "local_resume_dispatch",
        "run_id": "run-1",
        "resume_mode": "continue_from_transcript",
        "command_preview": "solo-agent --resume-run run-1",
        "wake_request": plan["wake_requests"][0],
    }


def test_plan_resume_recovery_fail_closed_when_policy_is_not_ready():
    plan = plan_resume_recovery(
        "/tmp/fact.db",
        limit=2,
        now=datetime(2026, 4, 11, 20, 31, 0),
        candidate_loader=lambda fact_db_path, limit=10: [
            {
                "run_id": "run-2",
                "status": "failed",
                "recovery_point": "phase:publish",
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
        recovery_run_loader=lambda fact_db_path, run_ids=None, limit=10: [
            {
                "run_id": "run-2",
                "status": "failed",
                "stop_reason": "failed",
                "current_phase": "publish",
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
        resume_run_loader=lambda fact_db_path, source_run_id=None, limit=10: [{"run_id": "resume-1"}],
        strategy_builder=lambda trace_row: {
            "resume_policy_status": "blocked",
            "resume_policy_decision": "manual_review",
            "resume_policy_reason_codes": ["retry_limit_reached"],
            "resume_policy_retry_count": 3,
            "resume_policy_cooldown_remaining_minutes": 0,
            "operator_resume_status": "ready",
            "operator_resume_mode": "restart_from_entrypoint",
            "operator_resume_reason": "restart_ready_but_policy_blocked",
            "operator_resume_scope": "restart_only",
            "operator_resume_is_fallback": False,
            "operator_resume_command_preview": f"solo-agent --resume-run {trace_row['run_id']}",
        },
    )

    assert plan["summary"]["candidate_count"] == 1
    assert plan["summary"]["dispatchable_count"] == 0
    assert plan["summary"]["manual_review_count"] == 1
    assert plan["summary"]["wake_request_count"] == 0
    assert plan["items"][0]["lane"] == "manual_review"
    assert plan["items"][0]["dispatch_contract"] == {}
    assert plan["wake_requests"] == []


def test_dispatch_resume_recovery_plan_returns_accepted_and_skipped_receipts():
    receipts = dispatch_resume_recovery_plan(
        {
            "items": [
                {
                    "run_id": "run-1",
                    "operator_resume_mode": "continue_from_transcript",
                    "operator_resume_command_preview": "solo-agent --resume-run run-1",
                    "dispatch_contract": {
                        "resume_mode": "continue_from_transcript",
                        "command_preview": "solo-agent --resume-run run-1",
                    },
                },
                {
                    "run_id": "run-2",
                    "operator_resume_mode": "",
                    "operator_resume_command_preview": "",
                    "dispatch_contract": {},
                },
            ]
        },
        now=datetime(2026, 4, 11, 20, 32, 0),
        dispatcher=lambda item, dispatch_contract, dispatched_at: {
            "dispatch_status": "accepted",
            "reason": "local_dispatch_receipt_recorded",
            "dispatcher_label": "test-dispatcher",
            "dispatched_at": dispatched_at,
            "command_preview": dispatch_contract["command_preview"],
        },
    )

    assert receipts["status"] == "ok"
    assert receipts["summary"] == {
        "receipt_count": 2,
        "dispatched_count": 1,
        "skipped_count": 1,
    }
    assert receipts["receipts"] == [
        {
            "run_id": "run-1",
            "dispatch_status": "accepted",
            "reason": "local_dispatch_receipt_recorded",
            "resume_mode": "continue_from_transcript",
            "command_preview": "solo-agent --resume-run run-1",
            "dispatcher_label": "test-dispatcher",
        },
        {
            "run_id": "run-2",
            "dispatch_status": "skipped",
            "reason": "not_dispatchable",
            "resume_mode": "",
            "command_preview": "",
            "dispatcher_label": "",
        },
    ]
