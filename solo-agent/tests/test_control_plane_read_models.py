"""控制平面只读适配层测试。"""

import sqlite3
from datetime import datetime, timedelta

import pytest

from solo_agent.control_plane import catalog as catalog_module
from solo_agent.control_plane import read_models
from solo_agent.core.fact_store import record_control_plane_write_audit_event
from solo_agent.core.fact_store_schema import init_fact_tables


def _approved_gate(request_id: str = "req-1", operations: list[str] | None = None) -> tuple[dict, dict]:
    approved_operations = list(operations or ["apply"])
    issued_at = datetime.now().astimezone()
    expires_at = issued_at + timedelta(minutes=20)
    return (
        {
            "verdict": "approved",
            "request_id": request_id,
            "reviewed_by": "workflow-operator",
            "approved_operations": approved_operations,
        },
        {
            "lease_status": "active",
            "request_id": request_id,
            "lease_id": f"lease-{request_id}",
            "approved_operations": approved_operations,
            "issued_at": issued_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "ttl_seconds": 20 * 60,
        },
    )


def _rejected_gate(request_id: str = "req-1") -> tuple[dict, dict]:
    return (
        {"verdict": "rejected", "request_id": request_id, "reviewed_by": "workflow-operator"},
        {"lease_status": "not_issued", "request_id": request_id},
    )


def _record_approved_ledger_lease(
    fact_db_path: str,
    *,
    request_id: str,
    lease_id: str,
    lane: str,
    parent_run_id: str = "",
    issued_at: datetime | None = None,
    expires_at: datetime | None = None,
    lease_status: str = "active",
) -> None:
    payload_base = {
        "request_id": request_id,
        "parent_run_id": parent_run_id,
        "approved_operations": ["apply"],
        "verdict": "approved",
    }
    record_control_plane_write_audit_event(
        fact_db_path,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="approval_verdict",
        request_id=request_id,
        record_status="approved",
        payload=payload_base,
    )
    lease_payload = {
        "request_id": request_id,
        "parent_run_id": parent_run_id,
        "lease_id": lease_id,
        "lease_status": lease_status,
        "approved_operations": ["apply"],
    }
    if issued_at is not None:
        lease_payload["issued_at"] = issued_at.isoformat()
    if expires_at is not None:
        lease_payload["expires_at"] = expires_at.isoformat()
    record_control_plane_write_audit_event(
        fact_db_path,
        lane=lane,
        parent_run_id=parent_run_id,
        event_type="execution_lease",
        request_id=request_id,
        lease_id=lease_id,
        record_status=lease_status,
        payload=lease_payload,
    )


def _hotlist_intake_receipt_count(fact_db_path: str) -> int:
    conn = sqlite3.connect(fact_db_path)
    try:
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'world_intel_hotlist_intake_receipts'"
        ).fetchone()
        if table_exists is None:
            return 0
        return int(conn.execute("SELECT COUNT(*) FROM world_intel_hotlist_intake_receipts").fetchone()[0])
    finally:
        conn.close()


def test_recent_traces_returns_structured_payload():
    result = read_models.recent_traces(
        "/tmp/fact.db",
        limit=5,
        trace_lister=lambda fact_db_path, limit=10: [
            {"run_id": "run-1", "status": "completed", "fact_db_path": fact_db_path, "limit": limit}
        ],
    )

    assert result == {
        "status": "ok",
        "mode": "recent_runs",
        "limit": 5,
        "runs": [
            {
                "run_id": "run-1",
                "status": "completed",
                "fact_db_path": "/tmp/fact.db",
                "limit": 5,
            }
        ],
    }


def test_snapshot_backlog_articles_delegates_to_backlog_handler():
    captured = {}

    result = read_models.snapshot_backlog_articles(
        "/tmp/fact.db",
        since_hours=12,
        limit=9,
        backlog_handler=lambda fact_db_path, since_hours=48, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_hours": since_hours,
                "limit": limit,
            }
        )
        or {"status": "ok", "since_hours": since_hours, "count": 1, "articles": []},
    )

    assert result == {"status": "ok", "since_hours": 12, "count": 1, "articles": []}
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_hours": 12,
        "limit": 9,
    }


def test_snapshot_backlog_articles_uses_fact_store_loader_by_default(monkeypatch):
    monkeypatch.setattr(
        read_models,
        "list_alerted_unsettled_articles",
        lambda fact_db_path, since_hours=48, limit=10: [
            {"fact_db_path": fact_db_path, "since_hours": since_hours, "limit": limit, "article_id": "a1"}
        ],
    )

    result = read_models.snapshot_backlog_articles(
        "/tmp/fact.db",
        since_hours=0,
        limit=0,
    )

    assert result == {
        "status": "ok",
        "mode": "backlog_window",
        "since_hours": 48,
        "limit": 10,
        "count": 1,
        "articles": [
            {"fact_db_path": "/tmp/fact.db", "since_hours": 48, "limit": 10, "article_id": "a1"}
        ],
    }


def test_incomplete_trace_runs_builds_shared_payload_by_default(monkeypatch):
    monkeypatch.setattr(
        read_models,
        "list_incomplete_runs",
        lambda fact_db_path, run_id=None, limit=10: [
            {
                "run_id": "run-1",
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "restart_ready": True,
                "restart_blockers": [],
                "continuation_ready": True,
                "continuation_blockers": [],
                "resume_context": {
                    "skill": "daily-briefing",
                    "prompt": "继续跑简报",
                    "dry_run": True,
                    "daily_shadow_serial_run": True,
                    "max_batches": 4,
                    "max_cumulative_tokens": 8000,
                    "apply_parent_publish": True,
                    "apply_parent_readback": False,
                    "apply_parent_settlement": False,
                    "apply_parent_archive": False,
                },
                "recovery_point": {"current_phase": "public_research", "next_round": 3},
                "transcript": [{"role": "user", "content": "继续跑简报"}],
                "continuation_entrypoint": {
                    "pending_tool_call_ids": ["tool-1"],
                    "pending_tool_contracts": {
                        "tool-1": {
                            "tool_name": "get_articles",
                            "continuation_mode": "replay_safe",
                        }
                    },
                },
                "snapshot_ready": False,
                "pending_snapshot_required_tools": ["publish_briefing"],
                "missing_snapshot_tools": ["publish_briefing"],
                "incomplete_snapshot_tools": [],
            }
        ],
    )
    monkeypatch.setattr(
        read_models,
        "list_resume_runs",
        lambda fact_db_path, source_run_id=None, limit=10: [{"run_id": "resume-1"}],
    )
    monkeypatch.setattr(
        read_models,
        "build_resume_strategy",
        lambda run, inspect_execution_args=None: {
            "resume_strategy_status": "ready",
            "preferred_resume_mode": "continue_from_transcript",
            "available_resume_modes": ["restart_from_entrypoint", "continue_from_transcript"],
            "restart_plan": {"skill": "daily-briefing"},
            "restart_preflight_ready": True,
            "restart_validation_blockers": [],
            "restart_validation_errors": [],
            "restart_command_preview": "solo-agent --skill daily-briefing",
            "continuation_plan": {
                "pending_tool_call_ids": ["tool-1"],
                "pending_tool_contracts": {
                    "tool-1": {
                        "tool_name": "get_articles",
                        "continuation_mode": "replay_safe",
                    }
                },
                "pending_snapshot_required_tools": ["publish_briefing"],
                "missing_snapshot_tools": ["publish_briefing"],
                "incomplete_snapshot_tools": [],
            },
            "continuation_blockers": [],
            "operator_resume_status": "ready",
            "operator_resume_mode": "restart_from_entrypoint",
            "operator_resume_reason": "continuation_preferred_restart_only_supported",
            "operator_resume_scope": "restart_only_daily_shadow_serial",
            "operator_resume_is_fallback": True,
            "operator_resume_blockers": [],
            "operator_resume_command_preview": "solo-agent --resume-run --run-id run-1",
        },
    )

    result = read_models.incomplete_trace_runs("/tmp/fact.db", limit=4)

    assert result["status"] == "ok"
    assert result["mode"] == "recent_runs"
    assert result["restart_ready_count"] == 1
    assert result["operator_restart_ready_count"] == 1
    assert result["replay_safe_pending_run_count"] == 1
    assert result["runs"][0]["operator_resume_mode"] == "restart_from_entrypoint"
    assert result["runs"][0]["continuation_preview"]["replay_safe_tool_names"] == ["get_articles"]


def test_resume_recovery_queue_data_summarizes_resume_and_manual_review_lanes(monkeypatch):
    plan_payload = {
        "status": "ok",
        "limit": 4,
        "summary": {
            "candidate_count": 2,
            "continue_ready_count": 1,
            "restart_ready_count": 0,
            "restart_fallback_count": 0,
            "cooldown_count": 0,
            "manual_review_count": 1,
            "blocked_count": 0,
        },
        "items": [
            {
                "run_id": "run-1",
                "lane": "continue_from_transcript",
                "skill": "daily-briefing",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "operator_resume_status": "ready",
                "operator_resume_mode": "continue_from_transcript",
                "operator_resume_reason": "continuation_ready",
                "resume_policy_decision": "resume_now",
                "resume_policy_reason_codes": ["eligible_resume"],
                "operator_resume_command_preview": "solo-agent --resume-run run-1",
            },
            {
                "run_id": "run-2",
                "lane": "manual_review",
                "skill": "daily-briefing",
                "stop_reason": "failed",
                "current_phase": "publish",
                "operator_resume_status": "blocked",
                "operator_resume_mode": "",
                "operator_resume_reason": "policy_manual_review",
                "resume_policy_decision": "manual_review",
                "resume_policy_reason_codes": ["retry_limit_reached"],
                "operator_resume_command_preview": "",
            },
        ],
    }
    monkeypatch.setattr(
        read_models,
        "resume_recovery_engine_data",
        lambda *args, **kwargs: plan_payload,
    )
    monkeypatch.setattr(
        read_models,
        "incomplete_trace_runs",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("resume_recovery_queue_data should not call incomplete_trace_runs")),
    )
    monkeypatch.setattr(
        read_models,
        "list_resume_recovery_candidates",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("resume_recovery_queue_data should not call list_resume_recovery_candidates")),
    )
    monkeypatch.setattr(
        read_models,
        "_enrich_incomplete_trace_run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("resume_recovery_queue_data should not call _enrich_incomplete_trace_run")),
    )

    result = read_models.resume_recovery_queue_data("/tmp/fact.db", limit=4)

    assert result["status"] == "ok"
    assert result["summary"] == {
        "item_count": 2,
        "continue_ready_count": 1,
        "restart_ready_count": 0,
        "restart_fallback_count": 0,
        "cooldown_count": 0,
        "manual_review_count": 1,
        "blocked_count": 0,
    }
    assert result["items"][0]["lane"] == "continue_from_transcript"
    assert result["items"][1]["lane"] == "manual_review"
    assert result["items"][1]["run_id"] == "run-2"


def test_resume_recovery_engine_data_exposes_dispatch_contract_and_wake_requests(monkeypatch):
    plan_payload = {
        "status": "ok",
        "limit": 3,
        "summary": {
            "candidate_count": 1,
            "dispatchable_count": 1,
            "continue_ready_count": 1,
            "restart_ready_count": 0,
            "restart_fallback_count": 0,
            "cooldown_count": 0,
            "manual_review_count": 0,
            "blocked_count": 0,
            "wake_request_count": 1,
        },
        "items": [
            {
                "run_id": "run-1",
                "lane": "continue_from_transcript",
                "skill": "daily-briefing",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "operator_resume_status": "ready",
                "operator_resume_command_preview": "solo-agent --resume-run run-1",
                "resume_policy_decision": "resume_now",
                "resume_policy_reason_codes": ["eligible_resume"],
                "dispatch_contract": {
                    "resume_mode": "continue_from_transcript",
                    "command_preview": "solo-agent --resume-run run-1",
                },
            }
        ],
        "wake_requests": [
            {"event_source": "resume_recovery", "event_name": "wake-run-1"},
        ],
    }
    monkeypatch.setattr(
        read_models,
        "plan_resume_recovery",
        lambda fact_db_path, limit: plan_payload,
    )

    result = read_models.resume_recovery_engine_data("/tmp/fact.db", limit=3)

    assert result["status"] == "ok"
    assert result["limit"] == 3
    assert result["summary"]["candidate_count"] == 1
    assert result["summary"]["dispatchable_count"] == 1
    assert result["items"][0]["dispatch_contract"]["resume_mode"] == "continue_from_transcript"
    assert result["wake_requests"] == plan_payload["wake_requests"]


def test_resume_recovery_queue_data_handles_engine_unavailable(monkeypatch):
    monkeypatch.setattr(
        read_models,
        "resume_recovery_engine_data",
        lambda *args, **kwargs: {"status": "unavailable", "reason": "trace_schema_not_ready"},
    )

    result = read_models.resume_recovery_queue_data("/tmp/fact.db", limit=5)

    assert result["status"] == "unavailable"
    assert result["reason"] == "trace_schema_not_ready"
    assert result["limit"] == 5
    assert result["summary"]["item_count"] == 0
    assert result["items"] == []


def test_taskforge_dashboard_data_delegates_to_dashboard_handler_and_adds_status():
    captured = {}

    result = read_models.taskforge_dashboard_data(
        "/tmp/fact.db",
        limit=0,
        since_days=0,
        dashboard_handler=lambda fact_db_path, limit=5, since_days=7: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
            }
        )
        or {"generated_at": "2026-04-02T10:00:00+08:00", "drift_alerts": []},
    )

    assert result == {
        "status": "ok",
        "generated_at": "2026-04-02T10:00:00+08:00",
        "drift_alerts": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "since_days": 7,
    }


def test_taskforge_daily_review_data_delegates_to_review_handler_and_adds_status():
    captured = {}

    result = read_models.taskforge_daily_review_data(
        "/tmp/fact.db",
        limit=0,
        include_done=True,
        due_soon_days=0,
        review_handler=lambda fact_db_path, limit=5, include_done=False, due_soon_days=3: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "include_done": include_done,
                "due_soon_days": due_soon_days,
            }
        )
        or {"summary": {"open_count": 2}, "focus_tasks": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"open_count": 2},
        "focus_tasks": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "include_done": True,
        "due_soon_days": 3,
    }


def test_taskforge_project_controls_data_delegates_to_handler_and_adds_status():
    captured = {}

    result = read_models.taskforge_project_controls_data(
        "/tmp/fact.db",
        limit=4,
        controls_handler=lambda fact_db_path, limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
            }
        )
        or [{"project": {"id": "proj-1"}, "control": {"health": "on_track"}}],
    )

    assert result == {
        "status": "ok",
        "items": [{"project": {"id": "proj-1"}, "control": {"health": "on_track"}}],
        "count": 1,
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 4,
    }


def test_taskforge_control_history_data_normalizes_scope_and_adds_status():
    captured = {}

    result = read_models.taskforge_control_history_data(
        "/tmp/fact.db",
        scope=" Dashboard ",
        limit=6,
        history_handler=lambda fact_db_path, scope="all", limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "scope": scope,
                "limit": limit,
            }
        )
        or {"summary": {"run_count": 2}, "runs": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"run_count": 2},
        "runs": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "scope": "dashboard",
        "limit": 6,
    }


def test_taskforge_governance_snapshot_data_delegates_to_handler_and_adds_status():
    captured = {}

    result = read_models.taskforge_governance_snapshot_data(
        "/tmp/fact.db",
        since_days=0,
        project_limit=4,
        governance_handler=lambda fact_db_path, since_days=7, project_limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "project_limit": project_limit,
            }
        )
        or {"governance_score": 82, "project_controls": []},
    )

    assert result == {
        "status": "ok",
        "governance_score": 82,
        "project_controls": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 7,
        "project_limit": 4,
    }


def test_taskforge_autopilot_history_data_normalizes_scope_and_adds_status():
    captured = {}

    result = read_models.taskforge_autopilot_history_data(
        "/tmp/fact.db",
        scope=" Weekly ",
        limit=0,
        history_handler=lambda fact_db_path, scope="all", limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "scope": scope,
                "limit": limit,
            }
        )
        or {"summary": {"run_count": 2}, "runs": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"run_count": 2},
        "runs": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "scope": "weekly",
        "limit": 10,
    }


def test_taskforge_project_review_data_requires_project_id_and_adds_status():
    captured = {}

    result = read_models.taskforge_project_review_data(
        "/tmp/fact.db",
        project_id=" proj-1 ",
        limit=0,
        review_handler=lambda fact_db_path, project_id, limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "project_id": project_id,
                "limit": limit,
            }
        )
        or {"project": {"id": project_id}, "control": {"health": "blocked"}},
    )

    assert result == {
        "status": "ok",
        "project": {"id": "proj-1"},
        "control": {"health": "blocked"},
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "project_id": "proj-1",
        "limit": 10,
    }


def test_taskforge_project_review_data_rejects_blank_project_id():
    with pytest.raises(ValueError, match="project_id 不能为空"):
        read_models.taskforge_project_review_data(
            "/tmp/fact.db",
            project_id="   ",
            review_handler=lambda fact_db_path, project_id, limit=5: {"project": {"id": project_id}},
        )


def test_taskforge_today_plan_data_normalizes_limits_and_budget_and_adds_status():
    captured = {}

    result = read_models.taskforge_today_plan_data(
        "/tmp/fact.db",
        limit=0,
        max_commitments=0,
        max_in_progress=0,
        max_new_starts=0,
        plan_handler=lambda fact_db_path, limit=5, focus_budget=None, write_artifact=False, record_commitments=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "focus_budget": dict(focus_budget or {}),
                "write_artifact": write_artifact,
                "record_commitments": record_commitments,
            }
        )
        or {"execution_queue": [], "focus_budget": dict(focus_budget or {})},
    )

    assert result == {
        "status": "ok",
        "execution_queue": [],
        "focus_budget": {
            "max_commitments": 5,
            "max_in_progress": 2,
            "max_new_starts": 2,
        },
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "focus_budget": {
            "max_commitments": 5,
            "max_in_progress": 2,
            "max_new_starts": 2,
        },
        "write_artifact": False,
        "record_commitments": False,
    }


def test_taskforge_reminders_data_normalizes_days_and_adds_status():
    captured = {}

    result = read_models.taskforge_reminders_data(
        "/tmp/fact.db",
        due_soon_days=0,
        stale_days=0,
        limit=0,
        reminders_handler=lambda fact_db_path, due_soon_days=3, stale_days=5, limit=10, write_artifact=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "due_soon_days": due_soon_days,
                "stale_days": stale_days,
                "limit": limit,
                "write_artifact": write_artifact,
            }
        )
        or {"reminders": [], "escalations": []},
    )

    assert result == {
        "status": "ok",
        "reminders": [],
        "escalations": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "due_soon_days": 3,
        "stale_days": 5,
        "limit": 10,
        "write_artifact": False,
    }


def test_taskforge_control_actions_data_normalizes_since_days_and_adds_status():
    captured = {}

    result = read_models.taskforge_control_actions_data(
        "/tmp/fact.db",
        limit=0,
        since_days=0,
        actions_handler=lambda fact_db_path, limit=5, since_days=7, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
                "now": now,
            }
        )
        or {"summary": {"total_count": 2}, "actions": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"total_count": 2},
        "actions": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "since_days": 7,
        "now": None,
    }


def test_taskforge_control_remediation_data_normalizes_since_days_and_adds_status():
    captured = {}

    result = read_models.taskforge_control_remediation_data(
        "/tmp/fact.db",
        limit=0,
        since_days=0,
        remediation_handler=lambda fact_db_path, limit=5, since_days=7, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
                "now": now,
            }
        )
        or {"summary": {"high_severity_count": 1}, "hooks": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"high_severity_count": 1},
        "hooks": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "since_days": 7,
        "now": None,
    }


def test_taskforge_project_feedback_preview_data_forces_preview_mode_and_adds_status():
    captured = {}

    result = read_models.taskforge_project_feedback_preview_data(
        "/tmp/fact.db",
        since_days=0,
        limit=0,
        feedback_handler=lambda fact_db_path, since_days=7, limit=5, apply_updates=False, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "limit": limit,
                "apply_updates": apply_updates,
                "now": now,
            }
        )
        or {"updated_count": 0, "items": []},
    )

    assert result == {
        "status": "ok",
        "updated_count": 0,
        "items": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 7,
        "limit": 10,
        "apply_updates": False,
        "now": None,
    }


def test_taskforge_inbox_batch_preview_data_forces_preview_mode_and_adds_status():
    captured = {}

    result = read_models.taskforge_inbox_batch_preview_data(
        "/tmp/fact.db",
        limit=0,
        accept_threshold=0,
        batch_handler=lambda fact_db_path, limit=20, accept_threshold=85, apply_changes=False, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "accept_threshold": accept_threshold,
                "apply_changes": apply_changes,
                "now": now,
            }
        )
        or {"summary": {"candidate_accept_count": 1}, "decisions": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"candidate_accept_count": 1},
        "decisions": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
        "accept_threshold": 85,
        "apply_changes": False,
        "now": None,
    }


def test_taskforge_inbox_data_delegates_to_handler_and_adds_status():
    captured = {}

    result = read_models.taskforge_inbox_data(
        "/tmp/fact.db",
        limit=0,
        inbox_handler=lambda fact_db_path, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
            }
        )
        or {"summary": {"new_count": 2}, "items": []},
    )

    assert result == {
        "status": "ok",
        "summary": {"new_count": 2},
        "items": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 10,
    }


def test_taskforge_task_memory_data_requires_task_id_and_adds_status():
    captured = {}

    result = read_models.taskforge_task_memory_data(
        "/tmp/fact.db",
        task_id=" task-1 ",
        limit=0,
        memory_handler=lambda fact_db_path, task_id, limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "task_id": task_id,
                "limit": limit,
            }
        )
        or {"task": {"id": task_id}, "summary": {"event_count": 3}, "events": []},
    )

    assert result == {
        "status": "ok",
        "task": {"id": "task-1"},
        "summary": {"event_count": 3},
        "events": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "task_id": "task-1",
        "limit": 10,
    }


def test_taskforge_task_execution_brief_data_requires_task_id_and_adds_status():
    captured = {}

    result = read_models.taskforge_task_execution_brief_data(
        "/tmp/fact.db",
        task_id=" task-2 ",
        event_limit=0,
        child_limit=0,
        brief_handler=lambda fact_db_path, task_id, event_limit=8, child_limit=8: captured.update(
            {
                "fact_db_path": fact_db_path,
                "task_id": task_id,
                "event_limit": event_limit,
                "child_limit": child_limit,
            }
        )
        or {"task": {"id": task_id}, "next_action": "先推进依赖", "suggested_actions": []},
    )

    assert result == {
        "status": "ok",
        "task": {"id": "task-2"},
        "next_action": "先推进依赖",
        "suggested_actions": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "task_id": "task-2",
        "event_limit": 8,
        "child_limit": 8,
    }


def test_wealthpulse_review_data_normalizes_inputs_and_adds_status():
    captured = {}

    result = read_models.wealthpulse_review_data(
        "/tmp/fact.db",
        since_days=0,
        account=" ibkr ",
        review_handler=lambda fact_db_path, since_days=30, account="", write_artifact=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "account": account,
                "write_artifact": write_artifact,
            }
        )
        or {"summary": {"position_count": 1}, "activity": [], "markdown": "# WealthPulse Review\n"},
    )

    assert result == {
        "status": "ok",
        "summary": {"position_count": 1},
        "activity": [],
        "markdown": "# WealthPulse Review\n",
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 30,
        "account": "ibkr",
        "write_artifact": False,
    }


def test_private_knowledge_base_search_data_uses_runtime_config_and_adds_status():
    captured = {}

    result = read_models.private_knowledge_base_search_data(
        query=" MCP protocol ",
        top_k=0,
        filters={"source_type": "daily_briefing_archive"},
        runtime_config={
            "embedding": {
                "api_key": "embed-key",
                "model": "bge-m3",
                "base_url": "https://embed.example.com",
            },
            "knowledge_base": {
                "db_path": "~/.solo-infra/knowledge_base.db",
                "vector_store_path": "~/.solo-infra/knowledge/vectors",
            },
        },
        kb_search_handler=lambda query, **kwargs: captured.update(
            {
                "query": query,
                **kwargs,
            }
        )
        or {
            "query": query,
            "result_count": 1,
            "results": [
                {
                    "title": "doc",
                    "source_type": "daily_briefing_archive",
                    "authority_level": "raw",
                    "promotion_status": "unreviewed",
                }
            ],
        },
    )

    assert result == {
        "status": "ok",
        "query": "MCP protocol",
        "result_count": 1,
        "results": [
            {
                "title": "doc",
                "source_type": "daily_briefing_archive",
                "authority_level": "raw",
                "promotion_status": "unreviewed",
            }
        ],
    }
    assert captured == {
        "query": "MCP protocol",
        "db_path": "~/.solo-infra/knowledge_base.db",
        "vector_store_path": "~/.solo-infra/knowledge/vectors",
        "embedding_api_key": "embed-key",
        "embedding_model": "bge-m3",
        "embedding_base_url": "https://embed.example.com",
        "top_k": 5,
        "filters": {"source_type": "daily_briefing_archive"},
    }


def test_private_knowledge_base_search_data_rejects_blank_query():
    with pytest.raises(ValueError):
        read_models.private_knowledge_base_search_data(
            query="   ",
            runtime_config={
                "embedding": {"api_key": "embed-key"},
                "knowledge_base": {},
            },
            kb_search_handler=lambda query, **kwargs: {"status": "ok"},
        )


def test_private_knowledge_base_search_data_defaults_to_unfiltered_ckr_search():
    captured = {}

    read_models.private_knowledge_base_search_data(
        query="CKR topic wiki",
        runtime_config={
            "embedding": {
                "api_key": "embed-key",
                "model": "bge-m3",
                "base_url": "https://embed.example.com",
            },
            "knowledge_base": {
                "db_path": "~/.solo-infra/knowledge_base.db",
                "vector_store_path": "~/.solo-infra/knowledge/vectors",
            },
        },
        kb_search_handler=lambda query, **kwargs: captured.update({"query": query, **kwargs}) or {
            "status": "ok",
            "query": query,
            "result_count": 0,
            "results": [],
        },
    )

    assert captured["query"] == "CKR topic wiki"
    assert captured["filters"] is None


def test_topic_research_findings_data_normalizes_source_authority_and_promotion():
    result = read_models.topic_research_findings_data(
        "/tmp/fact.db",
        findings_handler=lambda fact_db_path, run_id="", topic="", locale="", limit=20: [
            {"finding_id": "finding-1", "title": "Signal"}
        ],
    )

    assert result == {
        "status": "ok",
        "count": 1,
        "items": [
            {
                "finding_id": "finding-1",
                "title": "Signal",
                "source_type": "research_finding",
                "authority_level": "raw",
                "promotion_status": "unreviewed",
            }
        ],
    }


def test_topic_research_findings_data_accepts_enveloped_handler_items():
    result = read_models.topic_research_findings_data(
        "/tmp/fact.db",
        findings_handler=lambda fact_db_path, run_id="", topic="", locale="", limit=20: {
            "status": "ok",
            "count": 1,
            "items": [{"finding_id": "finding-2", "title": "Enveloped"}],
        },
    )

    assert result == {
        "status": "ok",
        "count": 1,
        "items": [
            {
                "finding_id": "finding-2",
                "title": "Enveloped",
                "source_type": "research_finding",
                "authority_level": "raw",
                "promotion_status": "unreviewed",
            }
        ],
    }


def test_topic_research_run_detail_data_normalizes_findings_metadata():
    result = read_models.topic_research_run_detail_data(
        "/tmp/fact.db",
        run_id="run-1",
        detail_handler=lambda fact_db_path, run_id: {"run_id": run_id, "topic": "MCP"},
        findings_handler=lambda fact_db_path, run_id="", limit=100: {
            "status": "ok",
            "items": [{"finding_id": "finding-3", "title": "Run detail finding"}],
        },
        kb_candidates_handler=lambda fact_db_path, run_id="", limit=100: [],
    )

    assert result == {
        "status": "ok",
        "run": {
            "run_id": "run-1",
            "topic": "MCP",
            "findings": [
                {
                    "finding_id": "finding-3",
                    "title": "Run detail finding",
                    "source_type": "research_finding",
                    "authority_level": "raw",
                    "promotion_status": "unreviewed",
                }
            ],
            "kb_candidates": [],
        },
    }


def test_daily_briefing_health_data_delegates_to_handler():
    captured = {}

    result = read_models.daily_briefing_health_data(
        "/tmp/fact.db",
        max_gap_hours=0,
        health_handler=lambda fact_db_path, max_gap_hours=28: captured.update(
            {
                "fact_db_path": fact_db_path,
                "max_gap_hours": max_gap_hours,
            }
        )
        or {"status": "healthy", "alerts": [], "gap_hours": 4.0},
    )

    assert result == {
        "status": "healthy",
        "alerts": [],
        "gap_hours": 4.0,
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "max_gap_hours": 28,
    }


def test_daily_briefing_health_data_uses_cadence_config_for_default_handler(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        read_models,
        "check_heartbeat",
        lambda fact_db_path, cadence_config=None, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "cadence_config": dict(cadence_config or {}),
            }
        )
        or {"status": "healthy", "alerts": [], "gap_hours": 2.0},
    )

    result = read_models.daily_briefing_health_data("/tmp/fact.db", max_gap_hours=12)

    assert result == {
        "status": "healthy",
        "alerts": [],
        "gap_hours": 2.0,
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "cadence_config": {
            "max_gap_hours": 12,
            "retry_interval_min": 5,
            "retry_interval_max": 60,
        },
    }


def test_control_plane_operator_gate_data_normalizes_inputs_and_adds_status():
    captured = {}

    result = read_models.control_plane_operator_gate_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        profile="  metadata-only  ",
        max_gap_hours=0,
        gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28: captured.update(
            {
                "runtime_config": runtime_config,
                "profile": profile,
                "max_gap_hours": max_gap_hours,
            }
        )
        or {"summary": {"overall_status": "passed"}, "operator_summary": {"recommended_action": "operator_gate_passed"}},
    )

    assert result == {
        "status": "ok",
        "summary": {"overall_status": "passed"},
        "operator_summary": {"recommended_action": "operator_gate_passed"},
        "operator_surface": {
            "server_name": "solo-infra-control-plane",
            "stage": "p1-read-mostly",
            "entrypoint": "solo-agent-control-plane",
            "primary_consumption_surface": "control_plane",
            "default_access": "read_only",
            "boundary_mode": "read_mostly",
            "primary_operator_tools": list(catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
            "controlled_execution_tools": catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"],
            "forbidden_capabilities": [
                "arbitrary_shell",
                "arbitrary_sql",
                "implicit_write_operations",
            ],
            "tool_count": len(catalog_module.CONTROL_PLANE_TOOL_SPECS),
            "risk_levels": sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS}),
            "risk_tiers": sorted(
                {
                    str(t.get("risk_level") or "")
                    for t in catalog_module.CONTROL_PLANE_TOOL_SPECS
                    if str(t.get("risk_level") or "")
                }
            ),
            "fact_db_configured": True,
            "fact_db_path": "/tmp/fact.db",
            "tool_name": "control_plane_operator_gate",
            "tool_access": "read_only",
        },
    }
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "profile": "metadata-only",
        "max_gap_hours": 28,
    }


def test_control_plane_operator_gate_data_rejects_unknown_profile():
    with pytest.raises(ValueError, match="未知的 control-plane gate profile"):
        read_models.control_plane_operator_gate_data(
            runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
            profile="daily-serial-dry-run",
            gate_handler=lambda **kwargs: {"status": "ok"},
        )


def test_infostream_weekly_stats_data_normalizes_days_and_adds_status():
    captured = {}

    result = read_models.infostream_weekly_stats_data(
        "/tmp/fact.db",
        days=0,
        stats_handler=lambda fact_db_path, days=7: captured.update(
            {
                "fact_db_path": fact_db_path,
                "days": days,
            }
        )
        or {"days": days, "briefing_runs": [], "total_articles_pushed": 2, "total_events": 1, "top_events": []},
    )

    assert result == {
        "status": "ok",
        "days": 7,
        "briefing_runs": [],
        "total_articles_pushed": 2,
        "total_events": 1,
        "top_events": [],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "days": 7,
    }


def test_incomplete_trace_summary_returns_condensed_payload():
    result = read_models.incomplete_trace_summary(
        "/tmp/fact.db",
        limit=4,
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "recent_runs",
            "limit": limit,
            "restart_ready_count": 1,
            "operator_restart_ready_count": 1,
            "operator_resume_blocked_count": 0,
            "continuation_ready_count": 1,
            "snapshot_ready_count": 1,
            "snapshot_blocked_count": 0,
            "replay_safe_pending_run_count": 1,
            "snapshot_required_run_count": 1,
            "missing_snapshot_run_count": 0,
            "runs": [
                {
                    "run_id": "run-1",
                    "stop_reason": "budget_exhausted",
                    "preferred_resume_mode": "continue_from_transcript",
                    "operator_resume_mode": "restart_from_entrypoint",
                    "operator_resume_status": "ready",
                    "operator_resume_scope": "restart_only_daily_shadow_serial",
                    "operator_resume_command_preview": "solo-agent --resume-run --run-id run-1",
                    "snapshot_ready": True,
                    "resume_run_count": 2,
                    "continuation_preview": {
                        "replay_safe_tool_names": ["get_articles"],
                        "snapshot_required_tool_names": ["publish_briefing"],
                        "missing_snapshot_tool_names": [],
                        "safe_operator_action": "restart_from_entrypoint",
                        "safe_resume_scope": "restart_only_daily_shadow_serial",
                    },
                }
            ],
        },
    )

    assert result == {
        "status": "ok",
        "mode": "summary",
        "limit": 4,
        "run_count": 1,
        "restart_ready_count": 1,
        "operator_restart_ready_count": 1,
        "operator_resume_blocked_count": 0,
        "continuation_ready_count": 1,
        "snapshot_ready_count": 1,
        "snapshot_blocked_count": 0,
        "replay_safe_pending_run_count": 1,
        "snapshot_required_run_count": 1,
        "missing_snapshot_run_count": 0,
        "runs": [
            {
                "run_id": "run-1",
                "stop_reason": "budget_exhausted",
                "preferred_resume_mode": "continue_from_transcript",
                "operator_resume_mode": "restart_from_entrypoint",
                "operator_resume_status": "ready",
                "operator_resume_scope": "restart_only_daily_shadow_serial",
                "operator_resume_command_preview": "solo-agent --resume-run --run-id run-1",
                "snapshot_ready": True,
                "resume_run_count": 2,
                "safe_operator_action": "restart_from_entrypoint",
                "safe_resume_scope": "restart_only_daily_shadow_serial",
                "replay_safe_tool_names": ["get_articles"],
                "snapshot_required_tool_names": ["publish_briefing"],
                "missing_snapshot_tool_names": [],
            }
        ],
    }


def test_daily_briefing_dry_run_data_normalizes_inputs_and_adds_status():
    captured = {}

    result = read_models.daily_briefing_dry_run_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        prompt="  继续跑一次 dry-run  ",
        serial_mode=True,
        full_window=True,
        max_batches=0,
        max_cumulative_tokens=0,
        execution_handler=lambda runtime_config, prompt=None, serial_mode=False, full_window=False, max_batches=2, max_cumulative_tokens=None: captured.update(
            {
                "runtime_config": runtime_config,
                "prompt": prompt,
                "serial_mode": serial_mode,
                "full_window": full_window,
                "max_batches": max_batches,
                "max_cumulative_tokens": max_cumulative_tokens,
            }
        )
        or {"run_id": "run-dry", "trace_status": "completed", "result_summary": "ok"},
    )

    assert result == {
        "status": "ok",
        "run_id": "run-dry",
        "trace_status": "completed",
        "result_summary": "ok",
        "execution_contract": {
            "contract_name": "daily_briefing_dry_run_v1",
            "execution_mode": "dry_run",
            "operator_tool_access": "controlled_dry_run",
            "approved_scope": "daily_briefing_dry_run_only",
            "required_inputs": ["prompt", "serial_mode", "full_window", "max_batches", "max_cumulative_tokens"],
            "input_examples": [
                {
                    "prompt": "继续跑一次 dry-run",
                    "serial_mode": True,
                    "full_window": True,
                    "max_batches": 5,
                    "max_cumulative_tokens": 1200,
                }
            ],
            "summary_fields": ["status", "run_id", "trace_status", "stop_reason", "result_summary", "final_text"],
            "failure_surface": {
                "invalid_full_window": {
                    "status": "invalid_input",
                    "reason": "full_window_requires_serial_mode",
                }
            },
            "shared_consumers": ["control_plane", "smoke_client", "internal_compatibility"],
        },
        "operator_surface": {
            "server_name": "solo-infra-control-plane",
            "stage": "p1-read-mostly",
            "entrypoint": "solo-agent-control-plane",
            "primary_consumption_surface": "control_plane",
            "default_access": "read_only",
            "boundary_mode": "read_mostly",
            "primary_operator_tools": list(catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
            "controlled_execution_tools": catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"],
            "forbidden_capabilities": [
                "arbitrary_shell",
                "arbitrary_sql",
                "implicit_write_operations",
            ],
            "tool_count": len(catalog_module.CONTROL_PLANE_TOOL_SPECS),
            "risk_levels": sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS}),
            "risk_tiers": sorted(
                {
                    str(t.get("risk_level") or "")
                    for t in catalog_module.CONTROL_PLANE_TOOL_SPECS
                    if str(t.get("risk_level") or "")
                }
            ),
            "fact_db_configured": True,
            "fact_db_path": "/tmp/fact.db",
            "tool_name": "daily_briefing_dry_run",
            "tool_access": "controlled_dry_run",
            "contract_name": "daily_briefing_dry_run_v1",
        },
    }
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "prompt": "继续跑一次 dry-run",
        "serial_mode": True,
        "full_window": True,
        "max_batches": 2,
        "max_cumulative_tokens": None,
    }


def test_request_parent_side_effect_approval_data_adds_contract_metadata():
    result = read_models.request_parent_side_effect_approval_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-run-1",
        requested_side_effects=["publish", "readback"],
        approval_handler=lambda runtime_config, parent_run_id, requested_side_effects: {
            "status": "ok",
            "parent_run_id": parent_run_id,
            "requested_side_effects": list(requested_side_effects),
            "readiness": {"status": "ok"},
            "commit_snapshot": {"publish_ready": True},
            "approval_request": {"contract_name": "control_plane_parent_side_effect_approval_request_v1"},
            "approval_verdict": {"contract_name": "control_plane_parent_side_effect_approval_verdict_v1", "verdict": "approved"},
            "execution_lease": {"contract_name": "control_plane_parent_side_effect_execution_lease_v1", "lease_status": "active"},
        },
    )

    assert result["shared_contract"]["contract_name"] == "parent_side_effect_approval_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "request_parent_side_effect_approval"
    assert result["operator_surface"]["tool_access"] == "approval_request"
    assert result["operator_surface"]["contract_name"] == "parent_side_effect_approval_bundle_v1"
    assert result["approval_verdict"]["verdict"] == "approved"


def test_execute_approved_parent_side_effects_data_adds_execution_contract_metadata():
    result = read_models.execute_approved_parent_side_effects_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        parent_run_id="parent-run-2",
        approval_verdict={
            "verdict": "approved",
            "reviewed_by": "workflow-operator",
            "approved_side_effects": ["publish"],
        },
        execution_lease={"lease_status": "active"},
        execution_handler=lambda runtime_config, parent_run_id, approval_verdict, execution_lease: {
            "status": "ok",
            "parent_run_id": parent_run_id,
            "execution_mode": "bounded_write",
            "approved_scope": "approved_parent_side_effects_only",
            "approved_side_effects": approval_verdict["approved_side_effects"],
            "applied_side_effects": ["publish"],
            "blocked_side_effects": [],
            "tool_calls": [{"tool": "parent_publish", "status": "applied"}],
        },
    )

    assert result["execution_contract"]["contract_name"] == "approved_parent_side_effect_execution_v1"
    assert result["execution_contract"]["execution_mode"] == "bounded_write"
    assert result["operator_surface"]["tool_name"] == "execute_approved_parent_side_effects"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"
    assert result["operator_surface"]["contract_name"] == "approved_parent_side_effect_execution_v1"


def test_incomplete_trace_runs_delegates_to_audit_handler():
    captured = {}

    result = read_models.incomplete_trace_runs(
        "/tmp/fact.db",
        run_id="run-1",
        limit=3,
        audit_handler=lambda fact_db_path, run_id=None, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "run_id": run_id,
                "limit": limit,
            }
        )
        or {"status": "ok", "mode": "single_run", "run_id": run_id},
    )

    assert result == {"status": "ok", "mode": "single_run", "run_id": "run-1"}
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "run_id": "run-1",
        "limit": 3,
    }


def test_incomplete_trace_runs_normalizes_blank_run_id_to_none():
    captured = {}

    read_models.incomplete_trace_runs(
        "/tmp/fact.db",
        run_id="   ",
        limit=2,
        audit_handler=lambda fact_db_path, run_id=None, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "run_id": run_id,
                "limit": limit,
            }
        )
        or {"status": "ok", "mode": "recent_runs", "runs": []},
    )

    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "run_id": None,
        "limit": 2,
    }


def test_hotlist_status_bundle_data_attaches_shared_contract_metadata():
    result = read_models.hotlist_status_bundle_data(
        fact_db_path="/tmp/fact.db",
        limit=3,
        bundle_handler=lambda db_path, limit=10, now=None, platform_filter="": {
            "status": "ok",
            "surface": "hotlist_status",
            "write_mode": "read_only",
            "summary": {"item_count": 2},
            "source_sites": [{"site_name": "澎湃"}],
            "anomalies": [],
            "recent_samples": [{"title_original": "热点样本"}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "hotlist_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "hotlist_status_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_hotlist_radar_pack_data_attaches_read_only_consumption_contract():
    result = read_models.hotlist_radar_pack_data(
        fact_db_path="/tmp/fact.db",
        limit=3,
        platform_filter="weibo",
        bundle_handler=lambda db_path, limit=20, now=None, platform_filter="": {
            "status": "ok",
            "contract_name": "hotlist_radar_pack_v1",
            "generated_at": "2026-04-30T10:00:00Z",
            "freshness": {"state": "fresh"},
            "platform_coverage": {"platform_filter": platform_filter},
            "radar_items": [
                {
                    "title": "热点样本",
                    "platform": "weibo",
                    "safe_actions": ["read", "preview_hotlist_intake"],
                }
            ],
            "repeated_topics": [],
            "rising_or_cross_platform_items": [],
            "weak_or_single_platform_items": [],
            "suggested_actions": ["read", "preview_hotlist_intake"],
        },
    )

    assert result["shared_contract"]["contract_name"] == "hotlist_radar_pack_v1"
    assert result["shared_contract"]["safe_actions"] == ["read", "preview_hotlist_intake"]
    assert "execute_approved_hotlist_intake" in result["shared_contract"]["forbidden_actions"]
    assert result["operator_surface"]["tool_name"] == "hotlist_radar_pack"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["platform_coverage"]["platform_filter"] == "weibo"
    assert result["suggested_actions"] == ["read", "preview_hotlist_intake"]


def test_preview_hotlist_intake_data_attaches_shared_contract_metadata():
    result = read_models.preview_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        preview_handler=lambda db_path, items: {
            "status": "ok",
            "mode": "preview",
            "summary": {"item_count": len(items), "ready_count": 1, "blocked_count": 0, "db_write_count": 0},
            "items": [{"status": "ready"}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "preview_hotlist_intake_v1"
    assert result["operator_surface"]["tool_name"] == "preview_hotlist_intake"
    assert result["operator_surface"]["tool_access"] == "preview_only"


def test_execute_approved_hotlist_intake_data_attaches_execution_metadata():
    approval_verdict, execution_lease = _approved_gate(
        "hotlist-001", ["execute_approved_hotlist_intake"]
    )
    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        request_id="hotlist-001",
        reviewed_by="workflow-operator",
        reason="nightly intake",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda db_path, request_id, reviewed_by, reason, items: {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"saved_count": 1, "duplicate_count": 0, "failed_count": 0},
            "items": [{"status": "saved"}],
        },
    )

    assert result["execution_contract"]["contract_name"] == "execute_approved_hotlist_intake_v1"
    assert result["operator_surface"]["tool_name"] == "execute_approved_hotlist_intake"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_execute_approved_hotlist_intake_data_does_not_default_missing_reviewer():
    captured: dict[str, str] = {}

    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        request_id="hotlist-001",
        reviewed_by="",
        reason="nightly intake",
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda db_path, request_id, reviewed_by, reason, items: captured.update(
            {"reviewed_by": reviewed_by}
        )
        or {
            "status": "invalid_input",
            "mode": "execute",
            "reason": "reviewed_by_required",
            "summary": {"saved_count": 0, "duplicate_count": 0, "failed_count": 0},
            "receipt": {},
            "items": [],
        },
    )

    assert captured == {}
    assert result["status"] == "invalid_input"
    assert result["reason"] == "reviewed_by_required"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_execute_approved_hotlist_intake_data_requires_explicit_reviewer_even_with_session_identity():
    captured: dict[str, str] = {}

    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        request_id="hotlist-001",
        reviewed_by="",
        principal_id="copilot-bot",
        cockpit_name="copilot_cli",
        reason="nightly intake",
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda db_path, request_id, reviewed_by, reason, items: captured.update(
            {"reviewed_by": reviewed_by}
        )
        or {
            "status": "ok",
            "mode": "execute",
            "summary": {"saved_count": 1, "duplicate_count": 0, "failed_count": 0},
            "receipt": {"request_id": request_id, "reviewed_by": reviewed_by},
            "items": [{"status": "saved"}],
        },
    )

    assert captured == {}
    assert result["status"] == "invalid_input"
    assert result["reason"] == "reviewed_by_required"


@pytest.mark.parametrize(
    ("tool_name", "call_tool"),
    [
        (
            "execute_approved_hotlist_intake",
            lambda fail_handler, verdict, lease: read_models.execute_approved_hotlist_intake_data(
                fact_db_path="/tmp/fact.db",
                request_id="gate-test-001",
                reviewed_by="workflow-operator",
                reason="rejected approval must block",
                approval_verdict=verdict,
                execution_lease=lease,
                items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
                execution_handler=fail_handler,
            ),
        ),
        (
            "execute_approved_knowledge_governance_decisions",
            lambda fail_handler, verdict, lease: read_models.execute_approved_knowledge_governance_decisions_data(
                runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
                request_id="gate-test-001",
                reviewed_by="workflow-operator",
                reason="rejected approval must block",
                approval_verdict=verdict,
                execution_lease=lease,
                decisions=[{"knowledge_id": "claim-1", "decision": "promote"}],
                execution_handler=fail_handler,
            ),
        ),
        (
            "execute_approved_knowledge_merge_actions",
            lambda fail_handler, verdict, lease: read_models.execute_approved_knowledge_merge_actions_data(
                runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
                request_id="gate-test-001",
                reviewed_by="workflow-operator",
                reason="rejected approval must block",
                approval_verdict=verdict,
                execution_lease=lease,
                actions=[{"action_type": "merge", "source_id": "claim-a", "target_id": "claim-b"}],
                execution_handler=fail_handler,
            ),
        ),
        (
            "execute_approved_knowledge_dead_letter_actions",
            lambda fail_handler, verdict, lease: read_models.execute_approved_knowledge_dead_letter_actions_data(
                runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
                request_id="gate-test-001",
                reviewed_by="workflow-operator",
                reason="rejected approval must block",
                approval_verdict=verdict,
                execution_lease=lease,
                actions=[{"action_type": "archive", "document_id": "doc-1"}],
                execution_handler=fail_handler,
            ),
        ),
    ],
)
def test_execute_approved_tools_block_rejected_verdict_before_domain_execution(tool_name, call_tool):
    approval_verdict, execution_lease = _rejected_gate("gate-test-001")

    def fail_handler(*args, **kwargs):
        raise AssertionError(f"{tool_name} reached domain execution before approval gate")

    result = call_tool(fail_handler, approval_verdict, execution_lease)

    assert result["status"] == "blocked"
    assert result["reason"] == "approval_verdict_not_approved"
    assert result["approval_gate"]["status"] == "blocked"
    assert result["approval_gate"]["required"] == ["approval_verdict", "execution_lease"]
    assert result["approval_verdict"]["verdict"] == "rejected"
    assert result["execution_lease"]["lease_status"] == "not_issued"
    assert result["operator_surface"]["tool_name"] == tool_name
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"
    assert "receipt" not in result


@pytest.mark.parametrize(
    ("lease_status", "expected_reason"),
    [
        ("not_issued", "execution_lease_not_issued"),
        ("inactive", "execution_lease_not_active"),
        ("expired", "execution_lease_expired"),
        ("consumed", "execution_lease_consumed"),
        ("revoked", "execution_lease_revoked"),
    ],
)
def test_execute_approved_hotlist_intake_blocks_inactive_leases(lease_status, expected_reason):
    approval_verdict, execution_lease = _approved_gate(
        "gate-test-lease", ["execute_approved_hotlist_intake"]
    )
    execution_lease["lease_status"] = lease_status

    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        request_id="gate-test-lease",
        reviewed_by="workflow-operator",
        reason="lease must be active",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("inactive lease reached execution"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == expected_reason
    assert result["execution_lease"]["lease_status"] == lease_status


def test_execute_approved_hotlist_intake_blocks_stored_active_but_expired_lease():
    approval_verdict, execution_lease = _approved_gate(
        "gate-test-expired-lease", ["execute_approved_hotlist_intake"]
    )
    execution_lease["expires_at"] = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat()

    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path="/tmp/fact.db",
        request_id="gate-test-expired-lease",
        reviewed_by="workflow-operator",
        reason="lease expiry must block even if stored status is active",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("expired lease reached execution"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_expired"
    assert result["execution_lease"]["lease_status"] == "active"


def test_execute_approved_hotlist_intake_blocks_unverifiable_active_lease_before_handler():
    approval_verdict, execution_lease = _approved_gate(
        "gate-test-unverifiable-lease", ["execute_approved_hotlist_intake"]
    )
    for field_name in ("issued_at", "expires_at", "ttl_seconds"):
        execution_lease.pop(field_name, None)

    result = read_models.execute_approved_hotlist_intake_data(
        request_id="gate-test-unverifiable-lease",
        reviewed_by="workflow-operator",
        reason="active lease without expiry evidence must fail closed",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("unverifiable lease reached execution"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_not_verifiable"
    assert result["approval_gate"]["status"] == "blocked"


def test_execute_approved_hotlist_intake_blocks_when_configured_ledger_db_missing(tmp_path):
    missing_fact_db_path = str(tmp_path / "missing-fact.db")
    approval_verdict, execution_lease = _approved_gate(
        "gate-test-missing-ledger", ["execute_approved_hotlist_intake"]
    )

    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path=missing_fact_db_path,
        request_id="gate-test-missing-ledger",
        reviewed_by="workflow-operator",
        reason="missing authoritative ledger must fail closed",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("missing ledger reached execution"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_not_verifiable"
    assert result["approval_gate"]["status"] == "blocked"


def test_execute_approved_hotlist_intake_uses_ledger_expiry_before_writing_receipt(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)
    request_id = "hotlist-expired-ledger"
    lease_id = "lease-hotlist-expired-ledger"
    approval_verdict, execution_lease = _approved_gate(request_id, ["execute_approved_hotlist_intake"])
    execution_lease["lease_id"] = lease_id
    _record_approved_ledger_lease(
        fact_db_path,
        request_id=request_id,
        lease_id=lease_id,
        lane="hotlist_intake",
        issued_at=datetime.now().astimezone() - timedelta(hours=2),
    )

    before_count = _hotlist_intake_receipt_count(fact_db_path)
    result = read_models.execute_approved_hotlist_intake_data(
        fact_db_path=fact_db_path,
        request_id=request_id,
        reviewed_by="workflow-operator",
        reason="old ledger lease must not be executable",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        items=[{"source_platform": "test", "source_item_id": "expired-lease-001", "title_original": "测试"}],
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_expired"
    assert result["approval_gate"]["status"] == "blocked"
    assert result["execution_lease"]["ledger_source"] == "control_plane_write_audit_events"
    assert _hotlist_intake_receipt_count(fact_db_path) == before_count


@pytest.mark.parametrize(
    ("tool_name", "lane", "call_tool"),
    [
        (
            "execute_approved_knowledge_governance_decisions",
            "knowledge_governance",
            lambda fact_db_path, request_id, approval_verdict, execution_lease: read_models.execute_approved_knowledge_governance_decisions_data(
                runtime_config={"state": {"fact_db": fact_db_path}, "knowledge_base": {"db_path": fact_db_path}},
                request_id=request_id,
                reviewed_by="workflow-operator",
                reason="expired lease must block",
                decisions=[{"object_id": "ko-1", "decision": "promote"}],
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                execution_handler=lambda *args, **kwargs: pytest.fail("knowledge governance handler reached execution"),
            ),
        ),
        (
            "execute_approved_knowledge_merge_actions",
            "knowledge_merge",
            lambda fact_db_path, request_id, approval_verdict, execution_lease: read_models.execute_approved_knowledge_merge_actions_data(
                runtime_config={"state": {"fact_db": fact_db_path}, "knowledge_base": {"db_path": fact_db_path}},
                request_id=request_id,
                reviewed_by="workflow-operator",
                reason="expired lease must block",
                actions=[{"action_type": "merge", "source_object_id": "ko-a", "target_object_id": "ko-b"}],
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                execution_handler=lambda *args, **kwargs: pytest.fail("knowledge merge handler reached execution"),
            ),
        ),
        (
            "execute_approved_knowledge_dead_letter_actions",
            "knowledge_dead_letter",
            lambda fact_db_path, request_id, approval_verdict, execution_lease: read_models.execute_approved_knowledge_dead_letter_actions_data(
                runtime_config={"state": {"fact_db": fact_db_path}, "knowledge_base": {"db_path": fact_db_path}},
                request_id=request_id,
                reviewed_by="workflow-operator",
                reason="expired lease must block",
                actions=[{"action_type": "mark_reviewed", "dead_letter_id": "dl-1"}],
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                execution_handler=lambda *args, **kwargs: pytest.fail("dead-letter handler reached execution"),
            ),
        ),
        (
            "execute_approved_parent_side_effects",
            "parent_side_effects",
            lambda fact_db_path, request_id, approval_verdict, execution_lease: read_models.execute_approved_parent_side_effects_data(
                runtime_config={"state": {"fact_db": fact_db_path}},
                parent_run_id="parent-expired-execute",
                approval_verdict=approval_verdict,
                execution_lease=execution_lease,
                execution_handler=lambda *args, **kwargs: pytest.fail("parent side-effect handler reached execution"),
            ),
        ),
    ],
)
def test_execute_approved_tools_share_authoritative_expired_lease_block(
    tmp_path, tool_name, lane, call_tool
):
    fact_db_path = str(tmp_path / f"{tool_name}.db")
    init_fact_tables(fact_db_path)
    request_id = f"{tool_name}-expired"
    lease_id = f"lease-{tool_name}-expired"
    approval_verdict, execution_lease = _approved_gate(request_id, [tool_name])
    execution_lease["lease_id"] = lease_id
    parent_run_id = "parent-expired-execute" if lane == "parent_side_effects" else ""
    execution_lease["parent_run_id"] = parent_run_id
    _record_approved_ledger_lease(
        fact_db_path,
        request_id=request_id,
        lease_id=lease_id,
        lane=lane,
        parent_run_id=parent_run_id,
        issued_at=datetime.now().astimezone() - timedelta(hours=2),
    )

    result = call_tool(fact_db_path, request_id, approval_verdict, execution_lease)

    assert result["status"] == "blocked"
    assert result["reason"] == "execution_lease_expired"
    assert result["approval_gate"]["status"] == "blocked"


def test_parent_approval_ledger_derives_effective_expired_lease_and_operator_actions_excludes_it(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)
    request_id = "parent-expired-lease-req"
    parent_run_id = "parent-run-expired-lease"
    issued_at = datetime.now().astimezone() - timedelta(minutes=30)
    expires_at = datetime.now().astimezone() - timedelta(minutes=10)
    record_control_plane_write_audit_event(
        fact_db_path,
        lane="parent_side_effects",
        parent_run_id=parent_run_id,
        event_type="approval_verdict",
        request_id=request_id,
        record_status="approved",
        payload={
            "request_id": request_id,
            "parent_run_id": parent_run_id,
            "verdict": "approved",
            "approved_side_effects": ["publish"],
        },
    )
    record_control_plane_write_audit_event(
        fact_db_path,
        lane="parent_side_effects",
        parent_run_id=parent_run_id,
        event_type="execution_lease",
        request_id=request_id,
        lease_id="lease-expired",
        record_status="active",
        payload={
            "request_id": request_id,
            "parent_run_id": parent_run_id,
            "lease_id": "lease-expired",
            "lease_status": "active",
            "approved_side_effects": ["publish"],
            "issued_at": issued_at.isoformat(),
            "expires_at": expires_at.isoformat(),
        },
    )

    ledger = read_models.inspect_parent_approval_ledger_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        lane="parent_side_effects",
        parent_run_id=parent_run_id,
    )
    status = ledger["request_statuses"][0]
    lease_event = next(item for item in ledger["items"] if item["event_type"] == "execution_lease")
    operator_actions = read_models.control_plane_operator_actions_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=10,
    )
    batch_governance = read_models.control_plane_batch_governance_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        limit=10,
    )

    assert status["stored_lease_status"] == "active"
    assert status["effective_lease_status"] == "expired"
    assert status["lease_status"] == "expired"
    assert status["is_actionable"] is False
    assert status["reason"] == "lease_expired"
    assert lease_event["stored_lease_status"] == "active"
    assert lease_event["effective_lease_status"] == "expired"
    assert lease_event["is_actionable"] is False
    assert lease_event["reason"] == "lease_expired"
    assert operator_actions["summary"]["active_lease_count"] == 0
    assert operator_actions["active_leases"] == []
    assert batch_governance["summary"]["active_lease_count"] == 0
    assert batch_governance["active_leases"] == []


def test_inspect_hotlist_intake_receipts_data_attaches_shared_contract_metadata():
    result = read_models.inspect_hotlist_intake_receipts_data(
        fact_db_path="/tmp/fact.db",
        request_id="hotlist-001",
        receipts_handler=lambda db_path, request_id="", limit=20: {
            "status": "ok",
            "count": 1,
            "items": [{"request_id": request_id or "hotlist-001"}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "inspect_hotlist_intake_receipts_v1"
    assert result["operator_surface"]["tool_name"] == "inspect_hotlist_intake_receipts"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_world_intelligence_frontdoor_bundle_data_attaches_shared_contract_metadata():
    calls: list[dict] = []
    result = read_models.world_intelligence_frontdoor_bundle_data(
        fact_db_path="/tmp/fact.db",
        limit=4,
        zombie_filter="only",
        bundle_handler=lambda db_path, since_hours=24, now=None, limit=5, geo_filter="", category_filter="", zombie_filter="exclude": calls.append(
            {"db_path": db_path, "limit": limit, "zombie_filter": zombie_filter}
        ) or {
            "status": "ok",
            "surface": "world_intelligence_frontdoor",
            "write_mode": "read_only",
            "summary": {"event_count": 3, "followup_count": 1, "watch_count": 2},
            "duplicate_candidates": [],
            "suggestions": [],
            "worker_backlog": {"pending_count": 0},
            "latest_high_value_events": [],
            "followup_queue": [{"event_id": "wi-follow"}],
            "watch_queue": [{"event_id": "wi-watch-1"}, {"event_id": "wi-watch-2"}],
            "category_views_compact": [],
            "merge_health": {"recent_manual_merge_count": 0},
        },
    )

    assert result["shared_contract"]["contract_name"] == "world_intelligence_frontdoor_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_frontdoor_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["summary"]["followup_count"] == 1
    assert result["summary"]["watch_count"] == 2
    assert calls == [{"db_path": "/tmp/fact.db", "limit": 4, "zombie_filter": "only"}]


def test_world_intelligence_event_detail_data_attaches_shared_contract_metadata():
    result = read_models.world_intelligence_event_detail_data(
        fact_db_path="/tmp/fact.db",
        event_id="wi-1",
        detail_handler=lambda db_path, event_id: {
            "event_id": event_id,
            "title_cn": "事件",
            "governance_suggestions": [{"suggestion_id": "sg-1"}],
            "ai_suggestions_state": "present",
        },
    )

    assert result["shared_contract"]["contract_name"] == "world_intelligence_event_detail_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_event_detail"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["event"]["event_id"] == "wi-1"
    assert result["ai_suggestions_state"] == "present"


def test_world_intelligence_unified_search_data_attaches_shared_contract_metadata():
    result = read_models.world_intelligence_unified_search_data(
        fact_db_path="/tmp/fact.db",
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        query="AI",
        limit=3,
        search_handler=lambda fact_db_path, runtime_config, query, limit: {
            "status": "ok",
            "query": query,
            "events": [{"event_id": "wi-1"}],
            "knowledge_objects": [{"knowledge_id": "ko-1"}],
            "documents": [{"document_id": "doc-1"}],
            "limit": limit,
        },
    )

    assert result["shared_contract"]["contract_name"] == "world_intelligence_unified_search_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_unified_search"
    assert result["events"][0]["event_id"] == "wi-1"
    assert result["knowledge_objects"][0]["knowledge_id"] == "ko-1"
    assert result["documents"][0]["document_id"] == "doc-1"


def test_knowledge_views_bundle_data_attaches_shared_contract_metadata():
    result = read_models.knowledge_views_bundle_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        view_id="view-1",
        views_handler=lambda runtime_config, view_id="", limit=20: {
            "status": "ok",
            "surface": "knowledge_views",
            "write_mode": "read_only",
            "registered_views": [],
            "view": {"view_id": view_id, "title": "View"},
        },
    )

    assert result["shared_contract"]["contract_name"] == "knowledge_views_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "knowledge_views_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["view"]["view_id"] == "view-1"


def test_world_intelligence_period_views_bundle_data_attaches_shared_contract_metadata():
    result = read_models.world_intelligence_period_views_bundle_data(
        fact_db_path="/tmp/fact.db",
        period="weekly",
        date_key="2026-W16",
        limit=3,
        views_handler=lambda fact_db_path, **kwargs: {
            "status": "ok",
            "surface": "world_intelligence_period_views",
            "write_mode": "read_only",
            "generated_at": "2026-05-04T00:00:00+00:00",
            "period": kwargs["period"],
            "period_key": kwargs["date_key"],
            "event_count": 1,
            "importance_distribution": {"high": 1},
            "category_distribution": {"科技": 1},
            "top_events": [{"event_id": "wi-1"}],
            "markdown_summary": "# weekly",
        },
    )

    assert result["shared_contract"]["contract_name"] == "world_intelligence_period_views_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_period_views_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["surface"] == "world_intelligence_period_views"
    assert result["period_key"] == "2026-W16"


def test_world_intelligence_maintenance_candidates_bundle_data_attaches_shared_contract_metadata():
    calls: list[dict] = []
    result = read_models.world_intelligence_maintenance_candidates_bundle_data(
        fact_db_path="/tmp/fact.db",
        limit=4,
        zombie_filter="only",
        bundle_handler=lambda db_path, limit=5, since_hours=24, now=None, zombie_filter="include": calls.append(
            {"db_path": db_path, "limit": limit, "zombie_filter": zombie_filter}
        ) or {
            "status": "ok",
            "surface": "world_intelligence_maintenance_candidates",
            "write_mode": "read_only",
            "summary": {"duplicate_candidate_count": 1},
            "duplicate_candidates_open": [],
            "governance_suggestions_suggested": [],
            "low_signal_unread_candidates": [],
            "followup_worthy_candidates": [],
            "worker_backlog": {"pending_count": 0},
            "recommended_actions": [],
        },
    )

    assert result["shared_contract"]["contract_name"] == "world_intelligence_maintenance_candidates_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_maintenance_candidates_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert calls == [{"db_path": "/tmp/fact.db", "limit": 4, "zombie_filter": "only"}]


def test_knowledge_maintenance_candidates_bundle_data_attaches_shared_contract_metadata():
    result = read_models.knowledge_maintenance_candidates_bundle_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        limit=4,
        bundle_handler=lambda runtime_config, limit=5, now=None: {
            "status": "ok",
            "surface": "knowledge_maintenance_candidates",
            "write_mode": "read_only",
            "generated_at": "2026-04-28T10:00:00+08:00",
            "summary": {"candidate_count": 1},
            "candidate_knowledge_objects": [],
            "promotable_candidates": [],
            "hold_candidates": [],
            "reject_candidates": [],
            "processing_backlog": {"pending_count": 0},
            "search_health": {"status": "available"},
            "wiki_health": {"status": "healthy"},
            "index_health": {"status": "healthy"},
            "recommended_actions": [],
        },
    )

    assert result["shared_contract"]["contract_name"] == "knowledge_maintenance_candidates_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "knowledge_maintenance_candidates_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_knowledge_consumption_read_models_attach_contract_metadata():
    context = read_models.knowledge_context_pack_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        query="agent",
        topic="agent-os",
        use_case="writing",
        pack_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_context_pack_v1",
            "query": kwargs["query"],
            "topic": kwargs["topic"],
            "use_case": kwargs["use_case"],
            "generated_at": "2026-04-29T00:00:00+00:00",
            "context_items": [],
            "evidence_items": [],
            "background_items": [],
            "counterpoints": [],
            "open_questions": [],
            "source_basis": {},
            "trust_summary": {},
            "wiki_refs": [],
            "vector_status": {"status": "disabled"},
            "suggested_next_actions": [],
        },
    )
    decision = read_models.knowledge_object_decision_card_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        knowledge_id="ko-1",
        card_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_object_decision_card_v1",
            "knowledge_id": kwargs["knowledge_id"],
            "title": "KO",
            "object_type": "claim",
            "canonical_text": "text",
            "authority_level": "compiled",
            "governance_status": "candidate",
            "confidence": "mid",
            "source_refs": [],
            "relations": [],
            "feedback_summary": {},
            "index_status": {},
            "wiki_status": {},
            "trust_explanation": {},
            "usage_recommendation": {},
            "safe_actions": [],
        },
    )
    learning = read_models.knowledge_learning_pack_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        topic="agent-os",
        learning_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_learning_pack_v1",
            "topic": kwargs["topic"],
            "core_claims": [],
            "procedures": [],
            "events": [],
            "related_topics": [],
            "contradictions": [],
            "outdated_or_weak_items": [],
            "recommended_views": [],
            "wiki_targets": [],
            "study_order": [],
            "open_questions": [],
        },
    )
    governance = read_models.knowledge_governance_attention_pack_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        attention_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_governance_attention_pack_v1",
            "surface": "knowledge_governance_attention",
            "write_mode": "read_only",
            "generated_at": "2026-04-29T00:00:00+00:00",
            "promote_candidates": [],
            "review_queue_summary": {
                "under_review_total": 0,
                "candidate_total": 0,
                "visible_promote_candidate_count": 0,
                "promote_candidates_are_recommendations_only": True,
                "suggested_tool": "knowledge_review_queue_list",
            },
            "hold_candidates": [],
            "merge_candidates_hint": [],
            "source_repair_items": [],
            "index_repair_items": [],
            "wiki_refresh_items": [],
            "backlog_health": {},
            "recommended_actions": [],
        },
    )

    assert context["shared_contract"]["contract_name"] == "knowledge_context_pack_v1"
    assert context["operator_surface"]["tool_name"] == "knowledge_context_pack"
    assert context["operator_surface"]["tool_access"] == "read_only"
    assert context["operator_surface"]["contract_name"] == "knowledge_context_pack_v1"
    assert decision["shared_contract"]["contract_name"] == "knowledge_object_decision_card_v1"
    assert decision["operator_surface"]["tool_access"] == "read_only"
    assert learning["shared_contract"]["contract_name"] == "knowledge_learning_pack_v1"
    assert learning["operator_surface"]["tool_access"] == "read_only"
    assert governance["shared_contract"]["contract_name"] == "knowledge_governance_attention_pack_v1"
    assert governance["operator_surface"]["tool_access"] == "read_only"


def test_record_knowledge_feedback_data_is_append_only_write_contract():
    result = read_models.record_knowledge_feedback_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        reason="operator feedback",
        request_id="req-1",
        principal_id="operator",
        cockpit_name="copilot_cli",
        record_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_feedback_v1",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "knowledge_id": kwargs["knowledge_id"],
            "feedback_type": kwargs["feedback_type"],
            "request_id": kwargs["request_id"],
            "actor": kwargs["actor"],
            "receipt": {"receipt_id": "fb-1"},
        },
    )

    assert result["write_contract"]["contract_name"] == "knowledge_feedback_v1"
    assert result["write_contract"]["required_inputs"] == [
        "knowledge_id",
        "feedback_type",
        "feedback_text",
        "request_id",
    ]
    assert result["operator_surface"]["tool_name"] == "record_knowledge_feedback"
    assert result["operator_surface"]["tool_access"] == "append_only_write"
    assert result["operator_surface"]["contract_name"] == "knowledge_feedback_v1"
    assert result["risk_tier"] == "L1"
    assert result["tool_access"] == "append_only_write"
    assert result["actor"] == "copilot_cli:operator"


def test_record_knowledge_feedback_data_requires_explicit_or_session_actor():
    result = read_models.record_knowledge_feedback_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        reason="operator feedback",
        request_id="req-1",
        record_handler=lambda **kwargs: {
            "status": "invalid_input",
            "contract_name": "knowledge_feedback_v1",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "knowledge_id": kwargs["knowledge_id"],
            "feedback_type": kwargs["feedback_type"],
            "request_id": kwargs["request_id"],
            "actor": kwargs["actor"],
            "reason": "actor_required" if not kwargs["actor"] else "",
            "receipt": {},
        },
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "actor_required"
    assert result["actor"] == ""
    assert result["write_contract"]["contract_name"] == "knowledge_feedback_v1"


def test_preview_world_intelligence_governance_actions_data_attaches_shared_contract_metadata():
    result = read_models.preview_world_intelligence_governance_actions_data(
        fact_db_path="/tmp/fact.db",
        principal_id="workflow",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-a",
                "target_event_id": "wi-b",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "duplicate",
                "operator_note": "checked",
            }
        ],
        preview_handler=lambda **kwargs: {
            "status": "ok",
            "mode": "preview",
            "action_count": len(kwargs.get("actions", [])),
            "summary": {"ready_count": 1},
            "items": [{"status": "ready"}],
            "actor": kwargs.get("principal_id", ""),
        },
    )

    assert result["shared_contract"]["contract_name"] == "preview_world_intelligence_governance_actions_v1"
    assert result["operator_surface"]["tool_name"] == "preview_world_intelligence_governance_actions"
    assert result["operator_surface"]["tool_access"] == "approval_request"
    assert result.get("actor") == "workflow"
    assert result["shared_contract"]["action_schema"]["allowed_action_types"] == [
        "merge",
        "relink_as_increment",
        "split",
        "reclassify",
    ]
    assert result["shared_contract"]["action_schema"]["invalid_aliases"]["follow_event"]["suggested_action_type"] == "relink_as_increment"


def test_execute_world_intelligence_governance_actions_data_attaches_execution_metadata():
    approval_verdict, execution_lease = _approved_gate(
        "gov-1", ["execute_approved_world_intelligence_governance_actions"]
    )
    result = read_models.execute_approved_world_intelligence_governance_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="gov-1",
        reviewed_by="workflow",
        reason="approved",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        actions=[{"action_type": "reclassify", "event_id": "wi-1"}],
        execution_handler=lambda **kwargs: {
            "status": "ok",
            "mode": "execute",
            "request_id": kwargs.get("request_id", ""),
            "receipt": {"request_id": kwargs.get("request_id", "")},
            "summary": {"success_count": 1, "failed_count": 0},
            "action_results": [{"status": "applied"}],
            "affected_event_ids": ["wi-1"],
        },
    )

    assert result["execution_contract"]["contract_name"] == "execute_approved_world_intelligence_governance_actions_v1"
    assert result["operator_surface"]["tool_name"] == "execute_approved_world_intelligence_governance_actions"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_inspect_world_intelligence_governance_action_receipts_data_attaches_shared_contract_metadata():
    result = read_models.inspect_world_intelligence_governance_action_receipts_data(
        fact_db_path="/tmp/fact.db",
        request_id="gov-1",
        receipts_handler=lambda db_path, request_id="", limit=10: {
            "status": "ok",
            "count": 1,
            "items": [{"request_id": request_id}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "inspect_world_intelligence_governance_action_receipts_v1"
    assert result["operator_surface"]["tool_name"] == "inspect_world_intelligence_governance_action_receipts"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_execute_world_intelligence_batch_actions_data_attaches_execution_metadata():
    captured = {}
    result = read_models.execute_approved_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="wi-batch-1",
        reviewed_by="codex-cli",
        reason="nightly closeout",
        actions=[{"action_type": "mark_read", "event_id": "wi-1"}],
        execution_handler=lambda db_path, request_id, reviewed_by, reason, actions: captured.update(
            {
                "db_path": db_path,
                "request_id": request_id,
                "reviewed_by": reviewed_by,
                "reason": reason,
                "actions": actions,
            }
        )
        or {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"success_count": 1, "failed_count": 0},
            "items": [{"status": "applied"}],
        },
    )

    assert result["execution_contract"]["contract_name"] == "execute_approved_world_intelligence_batch_actions_v1"
    assert result["operator_surface"]["tool_name"] == "execute_approved_world_intelligence_batch_actions"
    assert result["operator_surface"]["tool_access"] == "state_write"
    assert result["execution_contract"]["approval_required"] is False
    assert result["execution_contract"]["required_confirmation"] is True
    assert captured["actions"] == [{"action_type": "mark_read", "event_id": "wi-1"}]


def test_execute_world_intelligence_batch_actions_data_requires_l1_inputs_without_approval_gate():
    missing_request = read_models.execute_approved_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="",
        reviewed_by="codex-cli",
        reason="missing request",
        actions=[{"action_type": "mark_read", "event_id": "wi-1"}],
    )
    missing_reason = read_models.execute_approved_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="wi-batch-missing-reason",
        reviewed_by="codex-cli",
        reason="",
        actions=[{"action_type": "mark_read", "event_id": "wi-1"}],
    )

    assert missing_request["status"] == "invalid_input"
    assert missing_request["reason"] == "request_id_required"
    assert missing_reason["status"] == "invalid_input"
    assert missing_reason["reason"] == "reason_required"


def test_execute_world_intelligence_batch_actions_data_blocks_governance_actions_without_approval():
    result = read_models.execute_approved_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="wi-batch-gov-missing-approval",
        reviewed_by="codex-cli",
        reason="governance action must not use l1 lane",
        actions=[{"action_type": "merge", "source_event_id": "wi-a", "target_event_id": "wi-b"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("governance action reached L1 batch handler"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "governance_action_requires_governance_lane"
    assert result["governance_action_types"] == ["merge"]
    assert result["operator_surface"]["tool_access"] == "state_write"


def test_execute_world_intelligence_batch_actions_data_blocks_governance_even_with_approved_gate():
    approval_verdict, execution_lease = _approved_gate(
        "wi-batch-gov-approved", ["execute_approved_world_intelligence_batch_actions"]
    )

    result = read_models.execute_approved_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        request_id="wi-batch-gov-approved",
        reviewed_by="codex-cli",
        reason="approved gate must not route governance through L1 batch",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        actions=[{"action_type": "accept_suggestion", "suggestion_id": "sg-1"}],
        execution_handler=lambda *args, **kwargs: pytest.fail("approved governance action reached L1 handler"),
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "governance_action_requires_governance_lane"
    assert result["governance_action_types"] == ["accept_suggestion"]
    assert result["suggested_tools"] == [
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
    ]
    assert "approval_gate" not in result


def test_preview_world_intelligence_batch_actions_data_passes_compact_options():
    captured = {}

    result = read_models.preview_world_intelligence_batch_actions_data(
        fact_db_path="/tmp/fact.db",
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": ["wi-1"]}],
        detail_mode="sample",
        sample_limit=3,
        principal_id="hermes",
        preview_handler=lambda db_path, actions, actor="", detail_mode="compact", sample_limit=10: captured.update(
            {
                "db_path": db_path,
                "actions": actions,
                "actor": actor,
                "detail_mode": detail_mode,
                "sample_limit": sample_limit,
            }
        )
        or {
            "status": "ok",
            "mode": "preview",
            "detail_mode": detail_mode,
            "summary": {"action_count": 1, "ready_count": 1, "blocked_count": 0, "affected_event_count": 1, "db_write_count": 0},
            "items": [{"index": 0, "action_type": "mark_read_by_event_ids", "status": "ready", "affected_count": 1}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "preview_world_intelligence_batch_actions_v1"
    assert result["shared_contract"]["default_detail_mode"] == "compact"
    assert result["detail_mode"] == "sample"
    assert captured["detail_mode"] == "sample"
    assert captured["sample_limit"] == 3


def test_preview_knowledge_governance_decisions_data_attaches_shared_contract_metadata():
    result = read_models.preview_knowledge_governance_decisions_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        decisions=[{"knowledge_id": "claim-1", "decision": "promote"}],
        preview_handler=lambda db_path, decisions: {
            "status": "ok",
            "mode": "preview",
            "summary": {"decision_count": len(decisions), "ready_count": 1, "blocked_count": 0},
            "items": [{"status": "ready"}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "preview_knowledge_governance_decisions_v1"
    assert result["operator_surface"]["tool_name"] == "preview_knowledge_governance_decisions"
    assert result["operator_surface"]["tool_access"] == "preview_only"


def test_execute_approved_knowledge_governance_decisions_data_attaches_execution_metadata():
    approval_verdict, execution_lease = _approved_gate(
        "kgov-001", ["execute_approved_knowledge_governance_decisions"]
    )
    result = read_models.execute_approved_knowledge_governance_decisions_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        request_id="kgov-001",
        reviewed_by="workflow-operator",
        reason="nightly governance",
        approval_verdict=approval_verdict,
        execution_lease=execution_lease,
        decisions=[{"knowledge_id": "claim-1", "decision": "promote"}],
        execution_handler=lambda db_path, request_id, reviewed_by, reason, decisions: {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"success_count": 1, "failed_count": 0},
            "items": [{"status": "applied"}],
        },
    )

    assert result["execution_contract"]["contract_name"] == "execute_approved_knowledge_governance_decisions_v1"
    assert result["operator_surface"]["tool_name"] == "execute_approved_knowledge_governance_decisions"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_inspect_knowledge_governance_receipts_data_attaches_shared_contract_metadata():
    result = read_models.inspect_knowledge_governance_receipts_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        request_id="kgov-001",
        receipts_handler=lambda db_path, request_id="", limit=20: {
            "status": "ok",
            "count": 1,
            "items": [{"request_id": request_id or "kgov-001"}],
        },
    )

    assert result["shared_contract"]["contract_name"] == "inspect_knowledge_governance_receipts_v1"
    assert result["operator_surface"]["tool_name"] == "inspect_knowledge_governance_receipts"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_cockpit_read_models_surface_inventory_action_catalog_and_session_start():
    inventory = read_models.subsystem_inventory_data(runtime_config={})
    action_catalog = read_models.action_catalog_data(
        runtime_config={},
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
    )
    session_start = read_models.session_start_bundle_data(
        runtime_config={},
        principal_id="",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="session-1",
        bundle_handler=lambda **kwargs: {
            "status": "ok",
            "session_bootstrap": {
                "contract_name": "control_plane_session_bootstrap_v1",
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"cockpit_name": kwargs["cockpit_name"], "session_id": kwargs["session_id"]},
            },
            "operator_gate": {"status": "unavailable", "summary": {"overall_status": "unavailable"}},
            "operator_actions": {"status": "unavailable", "summary": {}, "recommended_tools": []},
            "batch_governance": {"status": "unavailable", "summary": {}},
            "frontdoor": {"status": "degraded"},
            "hotlist_status_bundle": {"status": "unavailable"},
            "world_intelligence_frontdoor_bundle": {"status": "unavailable"},
            "knowledge_frontdoor_bundle": {"status": "unavailable"},
            "resume_recovery_engine": {"status": "unavailable", "summary": {}},
        },
    )

    assert inventory["operator_surface"]["tool_name"] == "subsystem_inventory"
    assert inventory["operator_surface"]["tool_access"] == "read_only"
    assert {item["subsystem_id"] for item in inventory["subsystems"]} >= {
        "cognition.hotlist",
        "cognition.intelligence",
        "cognition.knowledge",
    }
    assert action_catalog["operator_surface"]["tool_name"] == "action_catalog"
    assert action_catalog["operator_surface"]["tool_access"] == "read_only"
    gate_by_tool = {item["tool_name"]: item for item in action_catalog["capability_gate_summary"]}
    assert gate_by_tool["execute_approved_hotlist_intake"]["gate_state"] == "requires_approval"
    assert gate_by_tool["record_knowledge_feedback"]["gate_state"] == "identity_required"
    assert gate_by_tool["preview_hotlist_intake"]["gate_state"] in {"allowed", "input_required"}
    assert "execute_approved_hotlist_intake" not in {
        item["tool_name"] for item in action_catalog["next_safe_actions"]
    }
    assert session_start["operator_surface"]["tool_name"] == "session_start_bundle"
    assert session_start["operator_surface"]["tool_access"] == "read_only"
    assert session_start["subsystem_inventory"]["summary"]["subsystem_count"] >= 6
    assert "action_catalog_summary" in session_start
    assert "capability_gate_summary" in session_start
    assert "gate_summary_by_state" in session_start
    assert "blocked_write_capabilities" in session_start
    assert "next_required_approvals" in session_start
    assert "identity_required_capabilities" in session_start
    assert "safe_preview_capabilities" in session_start
    assert "profile_permission_summary" in session_start
    assert session_start["profile_permission_summary"]["identity_missing"] is True
    assert session_start["profile_permission_summary"]["identity_reason"] == "identity_missing"
    assert "next_safe_actions" in session_start
    assert not {
        item["tool_name"]
        for item in session_start["next_safe_actions"]
        if item["tool_name"].startswith("execute_approved_")
    }
    assert "operator_brief_summary" in session_start
    assert "human_guidance" in session_start
    assert "suggested_prompts" in session_start
    assert session_start["confirmation_needed_count"] > 0
    assert session_start["safe_to_run_count"] > 0


def test_agent_cockpit_operator_brief_is_human_safe_and_focusable():
    result = read_models.agent_cockpit_operator_brief_data(
        runtime_config={},
        principal_id="",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="session-1",
        focus="cognition",
        limit=5,
        session_bundle_builder=lambda **kwargs: read_models.session_start_bundle_data(
            **kwargs,
            bundle_handler=lambda **bundle_kwargs: {
                "status": "ok",
                "session_bootstrap": {},
                "operator_gate": {"status": "unavailable", "summary": {"overall_status": "unavailable"}},
                "operator_actions": {"status": "unavailable", "summary": {}, "recommended_tools": []},
                "batch_governance": {"status": "unavailable", "summary": {}},
                "frontdoor": {"status": "degraded"},
                "hotlist_status_bundle": {"status": "unavailable"},
                "world_intelligence_frontdoor_bundle": {"status": "unavailable"},
                "knowledge_frontdoor_bundle": {"status": "unavailable"},
                "resume_recovery_engine": {"status": "unavailable", "summary": {}},
            },
        ),
    )

    assert result["contract_name"] == "agent_cockpit_operator_brief_v1"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["permission_summary"]["identity_missing"] is True
    assert "身份" in result["headline"]
    assert result["system_posture"]["status"] in {"needs_attention", "degraded"}
    assert result["attention_sections"]["safe_reads"]
    assert {
        item["subsystem_id"]
        for item in result["attention_sections"]["safe_reads"] + result["attention_sections"]["safe_previews"]
        if item["subsystem_id"]
    } <= {"cognition.hotlist", "cognition.intelligence", "cognition.knowledge"}
    assert not {
        item["tool_name"]
        for item in result["recommended_next_steps"]
        if item["tool_name"].startswith(("execute", "publish", "upsert", "record"))
    }
    assert any("不要" in item for item in result["safe_response_guidance"])


def test_agent_cockpit_operator_brief_surfaces_batch_mark_read_without_safe_recommending_it():
    result = read_models.agent_cockpit_operator_brief_data(
        runtime_config={},
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    sections = result["attention_sections"]
    safe_reads = {item["tool_name"] for item in sections["safe_reads"]}
    safe_previews = {item["tool_name"] for item in sections["safe_previews"]}
    needs_confirmation = {item["tool_name"] for item in sections["needs_confirmation"]}
    needs_identity_or_input = {item["tool_name"] for item in sections["needs_identity_or_input"]}
    exposed_item = next(
        item for item in sections["needs_identity_or_input"] if item["tool_name"] == "world_intelligence_batch_mark_read"
    )

    assert sections["needs_identity_or_input"][0]["tool_name"] == "world_intelligence_batch_mark_read"
    assert "world_intelligence_batch_mark_read" in needs_confirmation | needs_identity_or_input
    assert "world_intelligence_batch_mark_read" not in safe_reads
    assert "world_intelligence_batch_mark_read" not in safe_previews
    assert not any(name.startswith("execute_approved_") for name in safe_reads | safe_previews)
    assert exposed_item["risk_level"] == "L1"
    assert exposed_item["contract_type"] == "controlled_write_like"
    assert exposed_item["required_inputs"] == ["event_ids", "reason", "request_id"]
    assert exposed_item["required_identity_fields"] == ["actor"]


def test_agent_cockpit_action_plan_preview_routes_intent_without_writes():
    called = {"catalog": 0}

    def catalog_builder(**kwargs):
        called["catalog"] += 1
        return catalog_module.build_action_catalog_payload(**kwargs)

    hotlist = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理今天的热点",
        principal_id="operator",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="session-1",
        action_catalog_builder=catalog_builder,
    )
    assert hotlist["contract_name"] == "agent_cockpit_action_plan_preview_v1"
    assert hotlist["interpreted_scope"]["scope"] == "cognition.hotlist"
    assert any(item["tool_name"] == "hotlist_radar_pack" for item in hotlist["proposed_read_steps"])
    assert any(item["tool_name"] == "preview_hotlist_intake" for item in hotlist["proposed_preview_steps"])
    assert any(item["tool_name"] == "execute_approved_hotlist_intake" for item in hotlist["proposed_write_steps"])
    assert any(item["tool_name"] == "inspect_hotlist_intake_receipts" for item in hotlist["proposed_receipt_steps"])
    assert all(item["required_confirmation"] is True for item in hotlist["proposed_write_steps"])
    assert "approval_required" in hotlist["stop_conditions"]

    publish = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="直接发布研究报告",
        principal_id="operator",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="session-1",
        action_catalog_builder=catalog_builder,
    )
    publish_step = next(item for item in publish["proposed_write_steps"] if item["tool_name"] == "publish_topic_research_report")
    assert publish_step["risk_level"] == "L2"
    assert publish_step["required_confirmation"] is True
    assert not {
        item["tool_name"]
        for item in publish["proposed_read_steps"] + publish["proposed_preview_steps"]
        if item["tool_name"].startswith(("execute", "publish", "upsert", "record"))
    }

    ambiguous = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="",
        max_steps=3,
        action_catalog_builder=catalog_builder,
    )
    assert ambiguous["interpreted_scope"]["ambiguous"] is True
    assert "ambiguous_scope" in ambiguous["stop_conditions"]
    assert len(ambiguous["proposed_read_steps"]) <= 3
    assert called["catalog"] == 3


def test_agent_cockpit_action_plan_preview_routes_system_status_to_status_cockpit_tools():
    result = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我看看系统状态",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    assert result["interpreted_scope"] == {
        "scope": "system.status",
        "source": "intent_keyword",
        "ambiguous": False,
    }
    assert [item["tool_name"] for item in result["proposed_read_steps"][:4]] == [
        "operator_kpi_cockpit",
        "command_center_bundle",
        "control_plane_operator_gate",
        "session_start_bundle",
    ]
    assert result["proposed_write_steps"] == []
    assert result["stop_conditions"] == []


def test_agent_cockpit_action_plan_preview_covers_hotlist_intelligence_and_knowledge_paths():
    hotlist = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理一个热点",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    assert [item["tool_name"] for item in hotlist["proposed_read_steps"][:2]] == [
        "hotlist_status_bundle",
        "hotlist_radar_pack",
    ]
    assert hotlist["proposed_preview_steps"][0]["tool_name"] == "preview_hotlist_intake"
    hotlist_writes = {item["tool_name"]: item for item in hotlist["proposed_write_steps"]}
    assert "record_hotlist_candidate" in hotlist_writes
    assert "execute_approved_hotlist_intake" in hotlist_writes
    assert hotlist_writes["record_hotlist_candidate"]["required_confirmation"] is True
    assert hotlist_writes["execute_approved_hotlist_intake"]["required_confirmation"] is True
    assert hotlist["proposed_write_steps"][0]["requires_workflow_profile"] is False
    assert hotlist["proposed_write_steps"][0]["needs_confirmation"] is True
    assert hotlist["proposed_receipt_steps"][0]["tool_name"] == "inspect_hotlist_intake_receipts"

    intelligence = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理一个情报事件",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    intelligence_reads = {item["tool_name"] for item in intelligence["proposed_read_steps"]}
    intelligence_previews = {item["tool_name"] for item in intelligence["proposed_preview_steps"]}
    intelligence_writes = {item["tool_name"] for item in intelligence["proposed_write_steps"]}
    intelligence_receipts = {item["tool_name"] for item in intelligence["proposed_receipt_steps"]}
    assert {
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_attention_pack",
        "world_intelligence_event_decision_card",
    } <= intelligence_reads
    assert {
        "preview_world_intelligence_governance_actions",
        "preview_world_intelligence_batch_actions",
        "preview_world_intelligence_feedback",
    } <= intelligence_previews
    assert {
        "record_world_intelligence_feedback",
        "world_intelligence_mark_read",
        "world_intelligence_batch_mark_read",
        "execute_approved_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_batch_actions",
    } <= intelligence_writes
    assert {
        "inspect_world_intelligence_feedback_receipts",
        "inspect_world_intelligence_governance_action_receipts",
        "inspect_world_intelligence_batch_action_receipts",
    } <= intelligence_receipts
    governance_preview = next(
        item for item in intelligence["proposed_preview_steps"] if item["tool_name"] == "preview_world_intelligence_governance_actions"
    )
    assert governance_preview["action_schema"]["allowed_action_types"] == [
        "merge",
        "relink_as_increment",
        "split",
        "reclassify",
    ]
    assert {"relink", "follow_event", "merge_into"} <= set(intelligence["governance_action_schema"]["invalid_aliases"])
    assert any("relink_as_increment" in item for item in intelligence["response_guidance"])
    assert any("非法别名" in item for item in intelligence["response_guidance"])
    assert all(item["required_confirmation"] is True for item in intelligence["proposed_write_steps"])

    knowledge = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理一个知识对象",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    knowledge_reads = {item["tool_name"] for item in knowledge["proposed_read_steps"]}
    knowledge_previews = {item["tool_name"] for item in knowledge["proposed_preview_steps"]}
    knowledge_writes = {item["tool_name"] for item in knowledge["proposed_write_steps"]}
    knowledge_receipts = {item["tool_name"] for item in knowledge["proposed_receipt_steps"]}
    assert {
        "knowledge_frontdoor_bundle",
        "knowledge_governance_attention_pack",
        "knowledge_context_pack",
        "knowledge_learning_pack",
    } <= knowledge_reads
    assert {"knowledge_object_decision_card", "preview_knowledge_governance_decisions"} <= knowledge_previews
    assert {"record_knowledge_feedback", "execute_approved_knowledge_governance_decisions"} <= knowledge_writes
    assert "inspect_knowledge_governance_receipts" in knowledge_receipts

    creation = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="最近有什么值得创作，帮我准备长文渠道头条母稿",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    assert creation["interpreted_scope"]["scope"] == "cognition.creation"
    creation_reads = {item["tool_name"] for item in creation["proposed_read_steps"]}
    creation_writes = {item["tool_name"] for item in creation["proposed_write_steps"]}
    assert {"content_headline_candidates", "content_headline_draft_context"} <= creation_reads
    assert creation["proposed_preview_steps"] == []
    assert {"content_headline_project_create", "content_headline_draft_record"} <= creation_writes
    assert all(item["requires_workflow_profile"] is False for item in creation["proposed_write_steps"])
    assert all(item["required_confirmation"] is True for item in creation["proposed_write_steps"])
    assert creation["proposed_receipt_steps"] == []
    assert "requires_workflow_profile" not in creation["stop_conditions"]


def test_agent_cockpit_action_plan_preview_suggests_batch_mark_read_flow():
    result = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="我想批量标已读",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    assert result["interpreted_scope"]["scope"] == "cognition.intelligence"
    assert result["proposed_read_steps"][0]["tool_name"] == "list_intelligence_event_ids"
    assert result["proposed_preview_steps"][0]["tool_name"] == "preview_world_intelligence_batch_actions"
    assert result["proposed_write_steps"][0]["tool_name"] == "execute_approved_world_intelligence_batch_actions"
    assert result["proposed_write_steps"][0]["required_confirmation"] is True
    preview_payload = result["proposed_preview_steps"][0]["suggested_payload"]
    assert preview_payload["detail_mode"] == "compact"
    assert preview_payload["actions"][0]["action_type"] == "mark_read_by_event_ids"
    assert preview_payload["actions"][0]["event_ids"] == ["<from list_intelligence_event_ids.event_ids>"]
    write_payload = result["proposed_write_steps"][0]["suggested_payload"]
    assert set(write_payload) == {"request_id", "reviewed_by", "reason", "actions"}


def test_agent_cockpit_action_plan_preview_suggests_before_filter_for_batch_mark_read():
    result = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="把昨天以前的情报都标已读",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    payload = result["proposed_preview_steps"][0]["suggested_payload"]
    action = payload["actions"][0]
    assert action["action_type"] == "mark_read_by_event_ids"
    assert "before" in action
    assert action["timezone"] == "Asia/Shanghai"
    assert action["state_filter"] == "unread"
    assert action["limit"] == 500


def test_agent_cockpit_action_plan_preview_suggests_mark_unread_flow_without_mark_read_payload():
    for user_intent in ("mark unread intelligence events", "把这些情报设为未读", "批量标未读"):
        result = read_models.agent_cockpit_action_plan_preview_data(
            runtime_config={},
            user_intent=user_intent,
            principal_id="operator",
            capability_profile="hermes_operator",
            cockpit_name="hermes_operator",
        )

        read_step = next(item for item in result["proposed_read_steps"] if item["tool_name"] == "list_intelligence_event_ids")
        assert read_step["suggested_payload"]["state_filter"] == "read"
        preview_payload = result["proposed_preview_steps"][0]["suggested_payload"]
        action = preview_payload["actions"][0]
        assert action["action_type"] == "mark_unread_by_event_ids"
        assert action["action_type"] != "mark_read_by_event_ids"
        assert action["state_filter"] == "read"
        assert preview_payload["detail_mode"] == "compact"


def test_agent_cockpit_action_plan_preview_does_not_turn_read_intents_into_batch_mark_read():
    for user_intent, expected_state_filter in (
        ("查看未读情报", "unread"),
        ("查看已读情报列表", "read"),
        ("read intelligence events", "unread"),
    ):
        result = read_models.agent_cockpit_action_plan_preview_data(
            runtime_config={},
            user_intent=user_intent,
            principal_id="operator",
            capability_profile="hermes_operator",
            cockpit_name="hermes_operator",
        )

        assert result["interpreted_scope"]["scope"] == "cognition.intelligence"
        event_list_step = next(
            item for item in result["proposed_read_steps"] if item["tool_name"] == "list_intelligence_event_ids"
        )
        assert event_list_step["suggested_payload"]["state_filter"] == expected_state_filter
        batch_preview = next(
            item
            for item in result["proposed_preview_steps"]
            if item["tool_name"] == "preview_world_intelligence_batch_actions"
        )
        batch_execute = next(
            item
            for item in result["proposed_write_steps"]
            if item["tool_name"] == "execute_approved_world_intelligence_batch_actions"
        )
        assert "suggested_payload" not in batch_preview
        assert "suggested_payload" not in batch_execute


def test_agent_cockpit_action_plan_preview_suggests_event_detail_fields_projection():
    result = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="查看事件详情只要标题和合并状态",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    assert result["interpreted_scope"]["scope"] == "cognition.intelligence"
    detail_step = next(item for item in result["proposed_read_steps"] if item["tool_name"] == "world_intelligence_event_detail")
    assert detail_step["suggested_payload"] == {
        "event_id": "<required>",
        "fields": ["title_cn", "governance_state", "merged_into_event_id", "event_version"],
        "metadata_level": "none",
    }


def test_agent_cockpit_action_plan_preview_marks_profile_and_approval_boundaries():
    hermes = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理一个情报事件",
        principal_id="operator",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    hermes_writes = {item["tool_name"]: item for item in hermes["proposed_write_steps"]}
    assert hermes_writes["record_world_intelligence_feedback"]["requires_workflow_profile"] is False
    assert hermes_writes["record_world_intelligence_feedback"]["blocked_by_missing_input"] is True
    assert hermes_writes["world_intelligence_mark_read"]["requires_workflow_profile"] is False
    assert hermes_writes["world_intelligence_mark_read"]["blocked_by_missing_input"] is True
    assert "requires_workflow_profile" not in hermes["stop_conditions"]

    workflow = read_models.agent_cockpit_action_plan_preview_data(
        runtime_config={},
        user_intent="帮我处理一个情报事件",
        principal_id="operator",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
    )
    workflow_writes = {item["tool_name"]: item for item in workflow["proposed_write_steps"]}
    assert workflow_writes["execute_approved_world_intelligence_governance_actions"]["needs_confirmation"] is True
    assert workflow_writes["execute_approved_world_intelligence_governance_actions"]["required_confirmation"] is True
    assert "execute_approved_world_intelligence_governance_actions" not in {
        item["tool_name"] for item in workflow.get("next_safe_actions", [])
    }
    assert workflow["governance_action_schema"]["per_action_type"]["relink_as_increment"]["required_fields"]
    assert any("不要把 proposed_write_steps 当成已执行" in item for item in workflow["response_guidance"])


def test_agent_cockpit_permission_explain_groups_gate_states_and_identity():
    default_result = read_models.agent_cockpit_permission_explain_data(
        runtime_config={},
        include_hidden=False,
        capability_profile="primary_operator",
        cockpit_name="local_operator",
        principal_id="",
    )
    allowed_tool_names = {
        item["tool_name"]
        for group in default_result["allowed_now"].values()
        for item in group
    }
    assert "execute_approved_hotlist_intake" not in allowed_tool_names
    assert default_result["hidden_or_unavailable"]["count"] > 0
    assert default_result["hidden_or_unavailable"]["items"] == []
    assert default_result["identity_guidance"]["identity_missing"] is True

    workflow_result = read_models.agent_cockpit_permission_explain_data(
        runtime_config={},
        include_hidden=True,
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        principal_id="",
    )
    assert any(item["tool_name"] == "record_world_intelligence_feedback" for item in workflow_result["needs_input"])
    assert workflow_result["identity_guidance"]["identity_missing"] is True

    workflow_with_identity = read_models.agent_cockpit_permission_explain_data(
        runtime_config={},
        include_hidden=True,
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        principal_id="operator",
    )
    workflow_allowed = {
        item["tool_name"]
        for group in workflow_with_identity["allowed_now"].values()
        for item in group
    }
    assert "preview_hotlist_intake" in workflow_allowed or any(
        item["tool_name"] == "preview_hotlist_intake" for item in workflow_with_identity["needs_input"]
    )
    assert any(item["tool_name"] == "execute_approved_hotlist_intake" for item in workflow_with_identity["needs_confirmation"])
    assert any(item["tool_name"] == "publish_topic_research_report" for item in workflow_with_identity["dangerous_or_forbidden"])
    assert workflow_with_identity["governance_action_schema"]["invalid_aliases"]["relink"]["suggested_action_type"] == "relink_as_increment"
    assert any("L2 governance preview-only" in item for item in workflow_with_identity["response_guidance"])
    assert any("relink_as_increment" in item for item in workflow_with_identity["response_guidance"])


def test_append_only_feedback_requires_actor_request_and_reason_before_writing():
    captured: dict[str, object] = {}

    missing_identity = read_models.record_world_intelligence_feedback_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_id="wi-1",
        feedback_type="useful",
        reason="good signal",
        request_id="req-1",
        record_handler=lambda *args, **kwargs: captured.update({"called": True}) or {"status": "ok"},
    )
    assert missing_identity["status"] == "invalid_input"
    assert missing_identity["reason"] == "actor_required"
    assert captured == {}

    missing_request = read_models.record_knowledge_feedback_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        reason="good signal",
        principal_id="operator",
        cockpit_name="copilot_cli",
        record_handler=lambda **kwargs: captured.update({"called": True}) or {"status": "ok"},
    )
    assert missing_request["status"] == "invalid_input"
    assert missing_request["reason"] == "request_id_required"
    assert captured == {}

    ok = read_models.record_knowledge_feedback_data(
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        reason="good signal",
        request_id="req-1",
        principal_id="operator",
        cockpit_name="copilot_cli",
        record_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_feedback_v1",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "actor": kwargs["actor"],
            "receipt": {"receipt_id": "fb-1"},
        },
    )
    assert ok["status"] == "ok"
    assert ok["actor"] == "copilot_cli:operator"
    assert ok["actor_source"] == "session"


def test_topic_research_write_lifecycle_requires_identity_and_audit_inputs():
    captured: dict[str, object] = {}

    missing_identity = read_models.execute_topic_research_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic="AI infra",
        reason="research follow-up",
        request_id="req-1",
        execution_handler=lambda **kwargs: captured.update({"called": True}) or {"status": "ok"},
    )
    assert missing_identity["status"] == "invalid_input"
    assert missing_identity["reason"] == "actor_required"
    assert captured == {}

    missing_reviewer = read_models.publish_topic_research_report_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        run_id="run-1",
        reason="send approved report",
        request_id="req-2",
        principal_id="operator",
        cockpit_name="copilot_cli",
        detail_handler=lambda fact_db_path, run_id: {"run_id": run_id},
        findings_handler=lambda fact_db_path, run_id, limit=100: [],
        publish_handler=lambda **kwargs: captured.update({"called": True}) or {"status": "ok"},
    )
    assert missing_reviewer["status"] == "invalid_input"
    assert missing_reviewer["reason"] == "reviewed_by_required"
    assert captured == {}


def test_preview_topic_research_data_empty_topic_returns_structured_invalid_input():
    called = False

    def preview_handler(**kwargs):
        nonlocal called
        called = True
        return {"status": "ok"}

    result = read_models.preview_topic_research_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic="  ",
        preview_handler=preview_handler,
    )

    assert called is False
    assert result["status"] == "invalid_input"
    assert result["reason"] == "topic_required"
    assert result["db_write_count"] == 0
    assert result["persistence"]["write_count"] == 0
    assert result["persistence"]["db_write_count"] == 0
    assert result["execution_contract"]["contract_name"] == "preview_topic_research_v1"


def test_preview_topic_research_execution_request_is_dry_run_and_validates_topic():
    invalid = read_models.preview_topic_research_execution_request_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic=" ",
    )
    result = read_models.preview_topic_research_execution_request_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        topic="AI infra",
        preview_payload={"status": "ok", "findings": [{"title": "gap"}], "kb_candidates": [{"id": "ko-1"}]},
        watchlist_set="ai",
        locale="zh",
        window_days=14,
        depth="deep",
        delivery_mode="report",
    )

    assert invalid["status"] == "invalid_input"
    assert invalid["reason"] == "topic_required"
    assert invalid["db_write_count"] == 0
    assert invalid["persistence"]["write_count"] == 0
    assert invalid["shared_contract"]["contract_name"] == "preview_topic_research_execution_request_v1"
    assert result["status"] == "ok"
    assert result["execution_request"]["tool_name"] == "execute_topic_research"
    assert result["execution_request"]["topic"] == "AI infra"
    assert result["execution_request"]["watchlist_set"] == "ai"
    assert result["preview_summary"]["finding_count"] == 1
    assert result["operator_confirmation_required"] is True
    assert result["db_write_count"] == 0
    assert result["risk_summary"]["this_tool_writes"] is False


def test_low_risk_convenience_write_read_models_return_structured_invalid_input_without_handler_call():
    called = {}

    hotlist = read_models.record_hotlist_candidate_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        request_id="hotlist-candidate-20260504-190000",
        actor="",
        reason="保存候选",
        item={"source_platform": "test", "source_item_id": "hot-1", "title_original": "热点"},
        record_handler=lambda *args, **kwargs: called.update({"hotlist": True}) or {"status": "ok"},
    )
    batch_mark_read = read_models.world_intelligence_batch_mark_read_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_ids=["wi-1"],
        reason="清理",
        request_id="",
        actor="hermes",
        mark_read_handler=lambda *args, **kwargs: called.update({"batch": True}) or {"status": "ok"},
    )

    assert hotlist["status"] == "invalid_input"
    assert hotlist["reason"] == "actor_required"
    assert hotlist["write_contract"]["contract_name"] == "record_hotlist_candidate_v1"
    assert hotlist["write_contract"]["approval_required"] is False
    assert hotlist["write_contract"]["required_confirmation"] is True
    assert batch_mark_read["status"] == "invalid_input"
    assert batch_mark_read["reason"] == "request_id_required"
    assert batch_mark_read["write_contract"]["contract_name"] == "world_intelligence_batch_mark_read_v1"
    assert batch_mark_read["write_contract"]["max_event_ids"] == 20
    assert called == {}


def test_receipt_lookup_by_request_id_finds_known_lane_and_handles_not_found(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    conn = sqlite3.connect(fact_db_path)
    conn.execute(
        """
        CREATE TABLE world_intel_hotlist_intake_receipts (
            receipt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            reviewed_by TEXT NOT NULL,
            reason TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'ok',
            item_count INTEGER NOT NULL DEFAULT 0,
            saved_count INTEGER NOT NULL DEFAULT 0,
            duplicate_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO world_intel_hotlist_intake_receipts (
            receipt_id, request_id, reviewed_by, reason, status, item_count,
            saved_count, duplicate_count, failed_count, created_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "hotlist-receipt-1",
            "hotlist-request-1",
            "hermes",
            "fixture",
            "ok",
            1,
            1,
            0,
            0,
            "2026-05-04T20:00:00+08:00",
            "{}",
        ),
    )
    conn.commit()
    conn.close()

    found = read_models.control_plane_receipt_lookup_by_request_id_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="hotlist-request-1",
    )
    missing = read_models.control_plane_receipt_lookup_by_request_id_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="missing-request",
    )
    invalid = read_models.control_plane_receipt_lookup_by_request_id_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="",
    )

    assert found["status"] == "ok"
    assert found["match_count"] == 1
    assert found["matches"][0]["lane"] == "hotlist_intake"
    assert found["matches"][0]["receipt_id"] == "hotlist-receipt-1"
    assert found["shared_contract"]["contract_name"] == "control_plane_receipt_lookup_by_request_id_v1"
    assert missing["status"] == "not_found"
    assert missing["match_count"] == 0
    assert invalid["status"] == "invalid_input"
    assert invalid["reason"] == "request_id_required"


def test_mark_test_artifact_is_append_only_idempotent_and_lookup_visible(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    conn = sqlite3.connect(fact_db_path)
    conn.execute(
        """
        CREATE TABLE world_intel_hotlist_intake_receipts (
            receipt_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            reviewed_by TEXT NOT NULL,
            reason TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'ok',
            item_count INTEGER NOT NULL DEFAULT 0,
            saved_count INTEGER NOT NULL DEFAULT 0,
            duplicate_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO world_intel_hotlist_intake_receipts (
            receipt_id, request_id, reviewed_by, reason, status, item_count,
            saved_count, duplicate_count, failed_count, created_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "78cece50ac78d67e",
            "batch7-retest-001",
            "hermes",
            "fixture",
            "ok",
            1,
            1,
            0,
            0,
            "2026-05-04T20:00:00+08:00",
            "{}",
        ),
    )
    conn.commit()
    conn.close()

    first = read_models.mark_test_artifact_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="mark-test-20260504-203000",
        actor="hermes",
        reason="验收测试产物，不参与业务判断",
        target_type="hotlist_intake_receipt",
        target_id="78cece50ac78d67e",
        marker="ignored_test_data",
    )
    replay = read_models.mark_test_artifact_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="mark-test-20260504-203000",
        actor="hermes",
        reason="验收测试产物，不参与业务判断",
        target_type="hotlist_intake_receipt",
        target_id="78cece50ac78d67e",
        marker="ignored_test_data",
    )
    lookup = read_models.control_plane_receipt_lookup_by_request_id_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="mark-test-20260504-203000",
    )

    conn = sqlite3.connect(fact_db_path)
    original_count = conn.execute(
        "SELECT COUNT(*) FROM world_intel_hotlist_intake_receipts WHERE receipt_id = '78cece50ac78d67e'"
    ).fetchone()[0]
    marker_count = conn.execute(
        "SELECT COUNT(*) FROM control_plane_write_audit_events WHERE request_id = 'mark-test-20260504-203000'"
    ).fetchone()[0]
    conn.close()

    assert first["status"] == "ok"
    assert first["write_contract"]["contract_name"] == "mark_test_artifact_v1"
    assert first["write_contract"]["required_confirmation"] is True
    assert first["receipt"]["append_only"] is True
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert lookup["status"] == "ok"
    assert lookup["matches"][0]["lane"] == "test_artifact_marker"
    assert original_count == 1
    assert marker_count == 1


def test_mark_test_artifact_invalid_and_not_found_do_not_write(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)

    missing_reason = read_models.mark_test_artifact_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="mark-invalid-1",
        actor="hermes",
        reason="",
        target_type="hotlist_intake_receipt",
        target_id="missing",
        marker="test_artifact",
    )
    not_found = read_models.mark_test_artifact_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        request_id="mark-not-found-1",
        actor="hermes",
        reason="fixture",
        target_type="hotlist_intake_receipt",
        target_id="missing",
        marker="test_artifact",
    )
    conn = sqlite3.connect(fact_db_path)
    marker_count = conn.execute("SELECT COUNT(*) FROM control_plane_write_audit_events").fetchone()[0]
    conn.close()

    assert missing_reason["status"] == "invalid_input"
    assert missing_reason["reason"] == "reason_required"
    assert not_found["status"] == "not_found"
    assert not_found["reason"] == "target_not_found"
    assert marker_count == 0


def test_operator_today_bundle_profile_diff_and_tool_health_are_read_only(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    init_fact_tables(fact_db_path)
    conn = sqlite3.connect(fact_db_path)
    before_count = conn.execute("SELECT COUNT(*) FROM control_plane_write_audit_events").fetchone()[0]
    conn.close()

    today = read_models.operator_today_bundle_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        fact_db_path=fact_db_path,
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes",
        session_id="session-hermes",
    )
    coverage = read_models.profile_tool_coverage_diff_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        profile="hermes_operator",
    )
    health = read_models.control_plane_tool_health_matrix_data(
        runtime_config={"state": {"fact_db": fact_db_path}},
        fact_db_path=fact_db_path,
        capability_profile="hermes_operator",
        limit=100,
    )
    conn = sqlite3.connect(fact_db_path)
    after_count = conn.execute("SELECT COUNT(*) FROM control_plane_write_audit_events").fetchone()[0]
    conn.close()

    hidden_by_name = {item["tool_name"]: item for item in coverage["hidden_tools"]}
    health_by_name = {item["tool_name"]: item for item in health["items"]}

    assert today["status"] in {"ok", "partial"}
    assert today["shared_contract"]["contract_name"] == "operator_today_bundle_v1"
    assert all(
        not str(item.get("tool_name", "")).startswith("execute_approved_")
        for item in today["recommended_next_reads"]
    )
    assert all(str(item.get("risk_level", "")) != "L2" for item in today["recommended_next_confirmations"])
    assert coverage["status"] == "ok"
    assert coverage["visible_tool_count"] > 0
    assert coverage["backend_tool_count"] >= coverage["visible_tool_count"]
    assert "execute_approved_taskforge_inbox_batch_apply" in hidden_by_name
    assert hidden_by_name["execute_approved_taskforge_inbox_batch_apply"]["suggested_action"] == "keep_hidden"
    assert health["status"] == "ok"
    assert "control_plane_about" in health_by_name
    assert "contract_metadata_missing" in health_by_name["control_plane_about"]["metadata_warnings"]
    assert not [
        warning
        for item in health["items"]
        for warning in item["boundary_warnings"]
        if warning == "execute_approved_without_approval_required"
    ]
    assert after_count == before_count
