"""Tests for read-only CLI audit argument wiring."""

import argparse
from types import SimpleNamespace

import pytest

from solo_agent.control_plane import read_models as control_plane_read_models
import solo_agent.interfaces.cli_audits as cli_audits

LEGACY_AUDIT_FLAGS = (
    "--snapshot-audit",
    "--cluster-audit",
    "--event-settlement-audit",
    "--daily-window-audit",
    "--daily-batch-audit",
    "--daily-commit-audit",
    "--daily-serial-audit",
    "--soft-merge-audit",
    "--soft-merge-judgement-audit",
    "--soft-merge-near-miss-audit",
    "--relation-shadow-audit",
    "--relation-llm-shadow-audit",
    "--event-cluster-eval-sample",
)


def _audit_args(**overrides):
    payload = {
        "snapshot_audit": False,
        "snapshot_backlog": False,
        "cluster_audit": False,
        "event_settlement_audit": False,
        "daily_window_audit": False,
        "daily_batch_audit": False,
        "daily_commit_audit": False,
        "daily_serial_audit": False,
        "soft_merge_audit": False,
        "soft_merge_judgement_audit": False,
        "soft_merge_near_miss_audit": False,
        "relation_shadow_audit": False,
        "relation_llm_shadow_audit": False,
        "incomplete_trace_audit": False,
        "event_cluster_eval_sample": False,
        "run_id": None,
        "limit": 10,
        "since_hours": 48,
        "output_path": None,
    }
    payload.update(overrides)
    return SimpleNamespace(**payload)


def test_register_arguments_exposes_current_read_only_audit_flags():
    parser = argparse.ArgumentParser()

    cli_audits.register_arguments(parser)

    args = parser.parse_args(
        [
            "--incomplete-trace-audit",
            "--snapshot-backlog",
        ]
    )

    assert args.incomplete_trace_audit is True
    assert args.snapshot_backlog is True


@pytest.mark.parametrize("flag", LEGACY_AUDIT_FLAGS)
def test_register_arguments_rejects_legacy_audit_flags(flag):
    parser = argparse.ArgumentParser()
    cli_audits.register_arguments(parser)

    with pytest.raises(SystemExit):
        parser.parse_args([flag])


def test_maybe_handle_read_only_command_dispatches_to_matching_handler():
    captured = {}

    result = cli_audits.maybe_handle_read_only_command(
        _audit_args(snapshot_backlog=True, since_hours=24, limit=5),
        fact_db_path="/tmp/fact.db",
        handlers={
            "snapshot_backlog": lambda fact_db_path, since_hours=48, limit=10: captured.update(
                {
                    "fact_db_path": fact_db_path,
                    "since_hours": since_hours,
                    "limit": limit,
                }
            )
            or {"status": "ok", "count": 1}
        },
    )

    assert result == {"status": "ok", "count": 1}
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_hours": 24,
        "limit": 5,
    }


def test_maybe_handle_read_only_command_returns_none_when_no_flag_selected():
    result = cli_audits.maybe_handle_read_only_command(
        _audit_args(),
        fact_db_path="/tmp/fact.db",
        handlers={},
    )

    assert result is None


def test_snapshot_backlog_proxies_to_shared_read_model(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "snapshot_backlog_articles",
        lambda fact_db_path, since_hours=48, limit=10, backlog_handler=None: {
            "status": "ok",
            "since_hours": since_hours,
            "limit": limit,
            "count": 1,
            "articles": [{"fact_db_path": fact_db_path}],
        },
    )

    result = cli_audits.snapshot_backlog("/tmp/fact.db", since_hours=6, limit=3)

    assert result == {
        "status": "ok",
        "since_hours": 6,
        "limit": 3,
        "count": 1,
        "articles": [{"fact_db_path": "/tmp/fact.db"}],
    }


def test_incomplete_trace_audit_proxies_to_shared_read_model(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "incomplete_trace_runs",
        lambda fact_db_path, run_id=None, limit=10, audit_handler=None: {
            "status": "ok",
            "mode": "single_run",
            "run_id": run_id,
            "run": {"status": "incomplete", "fact_db_path": fact_db_path},
        },
    )

    result = cli_audits.incomplete_trace_audit("/tmp/fact.db", run_id="run-2", limit=5)

    assert result == {
        "status": "ok",
        "mode": "single_run",
        "run_id": "run-2",
        "run": {"status": "incomplete", "fact_db_path": "/tmp/fact.db"},
    }


def test_maybe_handle_read_only_command_dispatches_incomplete_trace_audit():
    captured = {}

    result = cli_audits.maybe_handle_read_only_command(
        _audit_args(incomplete_trace_audit=True, run_id="run-1", limit=3),
        fact_db_path="/tmp/fact.db",
        handlers={
            "incomplete_trace_audit": lambda fact_db_path, run_id=None, limit=10: captured.update(
                {
                    "fact_db_path": fact_db_path,
                    "run_id": run_id,
                    "limit": limit,
                }
            )
            or {"status": "ok", "mode": "single_run", "run_id": run_id}
        },
    )

    assert result == {"status": "ok", "mode": "single_run", "run_id": "run-1"}
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "run_id": "run-1",
        "limit": 3,
    }


def test_incomplete_trace_audit_includes_resume_runs_for_single_run(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "list_incomplete_runs",
        lambda fact_db_path, run_id=None, limit=1: [
            {
                "run_id": run_id,
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "resume_context_recorded": True,
                "recovery_point_recorded": True,
                "restart_ready": True,
                "restart_blockers": [],
                "continuation_ready": False,
                "continuation_blockers": [],
                "resume_context": {
                    "skill": "daily-briefing",
                    "prompt": "继续跑简报",
                    "dry_run": True,
                    "daily_batch_index": None,
                    "daily_shadow_serial_run": True,
                    "max_batches": 4,
                    "max_cumulative_tokens": 8000,
                    "apply_parent_publish": True,
                    "apply_parent_readback": False,
                    "apply_parent_settlement": False,
                    "apply_parent_archive": False,
                },
                "recovery_point": {"current_phase": "public_research", "next_round": 3},
                "snapshot_ready": False,
                "pending_snapshot_required_tools": ["publish_briefing"],
                "missing_snapshot_tools": ["publish_briefing"],
            }
        ],
    )
    monkeypatch.setattr(
        control_plane_read_models,
        "list_resume_runs",
        lambda fact_db_path, source_run_id=None, limit=10: [
            {
                "run_id": "run-resumed-1",
                "trigger_source": "cli-resume",
                "resume_source_run_id": source_run_id,
            }
        ],
    )
    monkeypatch.setattr(
        control_plane_read_models,
        "list_resume_recovery_candidates",
        lambda fact_db_path, run_id=None, limit=1: [
            {
                "run_id": run_id,
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-11T10:00:00+08:00",
                "retry_count": 0,
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
    )

    result = cli_audits.incomplete_trace_audit("/tmp/fact.db", run_id="run-incomplete", limit=5)

    assert result["mode"] == "single_run"
    assert result["resume_run_count"] == 1
    assert result["run"]["snapshot_ready"] is False
    assert result["run"]["missing_snapshot_tools"] == ["publish_briefing"]
    assert result["run"]["restart_plan"] == {
        "skill": "daily-briefing",
        "prompt": "继续跑简报",
        "dry_run": True,
        "daily_batch_index": None,
        "resume_source_run_id": "run-incomplete",
        "resume_mode": "restart_from_entrypoint",
        "resume_stop_reason": "max_rounds_exhausted",
        "resume_current_phase": "public_research",
    }
    assert result["run"]["restart_preflight_ready"] is True
    assert result["run"]["restart_validation_blockers"] == []
    assert result["run"]["restart_validation_errors"] == []
    assert result["run"]["resume_strategy_status"] == "ready"
    assert result["run"]["preferred_resume_mode"] == "restart_from_entrypoint"
    assert result["run"]["available_resume_modes"] == ["restart_from_entrypoint"]
    assert result["run"]["operator_resume_status"] == "ready"
    assert result["run"]["operator_resume_mode"] == "restart_from_entrypoint"
    assert result["run"]["operator_resume_reason"] == "restart_preflight_ready"
    assert result["run"]["operator_resume_is_fallback"] is False
    assert result["run"]["operator_resume_blockers"] == []
    assert result["run"]["operator_resume_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run"
    )
    assert result["run"]["continuation_plan"] is None
    assert result["run"]["restart_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run"
    )
    assert result["resume_runs"] == [
        {
            "run_id": "run-resumed-1",
            "trigger_source": "cli-resume",
            "resume_source_run_id": "run-incomplete",
        }
    ]


def test_incomplete_trace_audit_enriches_recent_runs_with_resume_summary(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "list_incomplete_runs",
        lambda fact_db_path, run_id=None, limit=10: [
            {
                "run_id": "run-incomplete-1",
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
                    "daily_batch_index": None,
                    "daily_shadow_serial_run": True,
                    "max_batches": 4,
                    "max_cumulative_tokens": 8000,
                    "apply_parent_publish": True,
                    "apply_parent_readback": False,
                    "apply_parent_settlement": False,
                    "apply_parent_archive": False,
                },
                "recovery_point": {"current_phase": "public_research", "next_round": 3},
                "transcript": [
                    {"role": "system", "content": "system prompt"},
                    {"role": "user", "content": "继续跑简报"},
                    {"role": "assistant", "content": "准备继续"},
                ],
                "continuation_entrypoint": {
                    "run_id": "run-incomplete-1",
                    "current_phase": "public_research",
                    "resume_from_message_index": 3,
                    "pending_tool_call_ids": ["tool-1"],
                    "pending_tool_contracts": {
                        "tool-1": {
                            "tool_name": "get_articles",
                            "kind": "read",
                            "continuation_mode": "replay_safe",
                            "snapshot_fields_required": [],
                        }
                    },
                    "stop_reason": "max_rounds_exhausted",
                },
                "snapshot_ready": False,
                "pending_snapshot_required_tools": ["publish_briefing"],
                "missing_snapshot_tools": ["publish_briefing"],
                "incomplete_snapshot_tools": [],
            },
            {
                "run_id": "run-incomplete-2",
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "default",
                "restart_ready": False,
                "restart_blockers": ["resume_skill_missing"],
                "continuation_ready": False,
                "resume_context": {},
                "recovery_point": {},
                "snapshot_ready": False,
                "pending_snapshot_required_tools": ["publish_briefing"],
                "missing_snapshot_tools": [],
                "incomplete_snapshot_tools": ["publish_briefing"],
            },
        ],
    )

    def _list_resume_runs(_fact_db_path, source_run_id=None, limit=10):
        if source_run_id == "run-incomplete-1":
            return [{"run_id": "run-resumed-1"}, {"run_id": "run-resumed-2"}]
        return []

    monkeypatch.setattr(control_plane_read_models, "list_resume_runs", _list_resume_runs)
    monkeypatch.setattr(
        control_plane_read_models,
        "list_resume_recovery_candidates",
        lambda fact_db_path, run_id=None, limit=10: [
            {
                "run_id": "run-incomplete-1",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-11T10:00:00+08:00",
                "retry_count": 0,
                "resume_context": {"skill": "daily-briefing"},
            },
            {
                "run_id": "run-incomplete-2",
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-11T10:05:00+08:00",
                "retry_count": 0,
                "resume_context": {"skill": "daily-briefing"},
            },
        ],
    )

    result = cli_audits.incomplete_trace_audit("/tmp/fact.db", limit=5)

    assert result["mode"] == "recent_runs"
    assert result["restart_ready_count"] == 1
    assert result["restart_preflight_ready_count"] == 1
    assert result["restart_preflight_blocked_count"] == 1
    assert result["preferred_restart_count"] == 0
    assert result["preferred_continuation_count"] == 1
    assert result["resume_strategy_blocked_count"] == 1
    assert result["continuation_ready_count"] == 1
    assert result["operator_restart_ready_count"] == 0
    assert result["operator_restart_fallback_count"] == 0
    assert result["operator_resume_blocked_count"] == 1
    assert result["snapshot_ready_count"] == 0
    assert result["snapshot_blocked_count"] == 2
    assert result["snapshot_incomplete_count"] == 1
    assert result["runs"][0]["resume_run_count"] == 2
    assert result["runs"][0]["latest_resume_run_id"] == "run-resumed-1"
    assert result["runs"][0]["operator_resume_status"] == "ready"
    assert result["runs"][0]["operator_resume_mode"] == "continue_from_transcript"
    assert result["runs"][0]["operator_resume_reason"] == "continuation_executor_ready"
    assert result["runs"][0]["operator_resume_scope"] == "replay_safe_transcript_continuation"
    assert result["runs"][0]["operator_resume_is_fallback"] is False
    assert result["runs"][0]["operator_resume_blockers"] == []
    assert result["runs"][0]["continuation_preview"] == {
        "pending_tool_call_count": 1,
        "replay_safe_tool_call_count": 1,
        "replay_safe_tool_names": ["get_articles"],
        "snapshot_required_tool_count": 1,
        "snapshot_required_tool_names": ["publish_briefing"],
        "missing_snapshot_tool_count": 1,
        "missing_snapshot_tool_names": ["publish_briefing"],
        "incomplete_snapshot_tool_count": 0,
        "incomplete_snapshot_tool_names": [],
        "message_history_ready": True,
        "tool_state_snapshot_ready": False,
        "safe_operator_action": "continue_from_transcript",
        "safe_resume_scope": "replay_safe_transcript_continuation",
    }
    assert result["runs"][0]["restart_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run"
    )
    assert result["runs"][1]["restart_plan"] is None
    assert result["runs"][1]["restart_preflight_ready"] is False
    assert result["runs"][1]["restart_validation_blockers"] == []
    assert result["runs"][1]["restart_validation_errors"] == []
    assert result["runs"][1]["resume_strategy_status"] == "blocked"
    assert result["runs"][1]["preferred_resume_mode"] == ""
    assert result["runs"][1]["available_resume_modes"] == []
    assert result["runs"][1]["operator_resume_status"] == "blocked"
    assert result["runs"][1]["operator_resume_mode"] == ""
    assert result["runs"][1]["operator_resume_reason"] == "no_safe_operator_action"
    assert result["runs"][1]["operator_resume_scope"] == ""
    assert result["runs"][1]["operator_resume_is_fallback"] is False
    assert result["runs"][1]["operator_resume_blockers"] == [
        "resume_skill_missing",
        "resume_context_missing",
        "recovery_point_missing",
    ]
    assert result["runs"][1]["continuation_preview"] == {
        "pending_tool_call_count": 0,
        "replay_safe_tool_call_count": 0,
        "replay_safe_tool_names": [],
        "snapshot_required_tool_count": 1,
        "snapshot_required_tool_names": ["publish_briefing"],
        "missing_snapshot_tool_count": 0,
        "missing_snapshot_tool_names": [],
        "incomplete_snapshot_tool_count": 1,
        "incomplete_snapshot_tool_names": ["publish_briefing"],
        "message_history_ready": False,
        "tool_state_snapshot_ready": False,
        "safe_operator_action": "blocked",
        "safe_resume_scope": "",
    }
    assert result["runs"][1]["restart_command_preview"] == ""
    assert result["runs"][1]["resume_run_count"] == 0
    assert result["runs"][1]["latest_resume_run_id"] == ""


def test_incomplete_trace_audit_surfaces_restart_validation_errors(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "list_incomplete_runs",
        lambda fact_db_path, run_id=None, limit=1: [
            {
                "run_id": "run-invalid-preflight",
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "current_phase": "public_research",
                "resume_context_recorded": True,
                "recovery_point_recorded": True,
                "restart_ready": True,
                "restart_blockers": [],
                "resume_context": {
                    "skill": "daily-briefing",
                    "prompt": "继续跑简报",
                    "dry_run": True,
                    "daily_batch_index": 0,
                },
                "recovery_point": {"current_phase": "public_research", "next_round": 3},
                "snapshot_ready": False,
                "pending_snapshot_required_tools": [],
                "missing_snapshot_tools": [],
            }
        ],
    )
    monkeypatch.setattr(control_plane_read_models, "list_resume_runs", lambda fact_db_path, source_run_id=None, limit=10: [])
    monkeypatch.setattr(
        control_plane_read_models,
        "list_resume_recovery_candidates",
        lambda fact_db_path, run_id=None, limit=1: [
            {
                "run_id": run_id,
                "resume_key": "daily-briefing",
                "status": "incomplete",
                "updated_at": "2026-04-11T10:00:00+08:00",
                "retry_count": 0,
                "resume_context": {"skill": "daily-briefing"},
            }
        ],
    )

    result = cli_audits.incomplete_trace_audit("/tmp/fact.db", run_id="run-invalid-preflight", limit=5)

    assert result["run"]["resume_strategy_status"] == "blocked"
    assert result["run"]["preferred_resume_mode"] == ""
    assert result["run"]["available_resume_modes"] == []
    assert result["run"]["operator_resume_status"] == "blocked"
    assert result["run"]["operator_resume_mode"] == ""
    assert result["run"]["operator_resume_reason"] == "no_safe_operator_action"
    assert result["run"]["operator_resume_is_fallback"] is False
    assert result["run"]["operator_resume_blockers"] == ["daily_batch_index_must_start_at_one"]
    assert result["run"]["restart_preflight_ready"] is False
    assert result["run"]["restart_validation_blockers"] == ["daily_batch_index_must_start_at_one"]
    assert result["run"]["restart_validation_errors"] == [
        {
            "code": "daily_batch_index_must_start_at_one",
            "message": "--daily-batch-index 必须从 1 开始",
        }
    ]
    assert result["run"]["continuation_plan"] is None
    assert result["run"]["operator_resume_command_preview"] == ""
    assert result["run"]["restart_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run --daily-batch-index 0"
    )


def test_run_shared_aux_reader_exposes_resume_recovery_engine_data(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "resume_recovery_engine_data",
        lambda fact_db_path, limit=5: {
            "status": "ok",
            "summary": {"candidate_count": 1},
            "items": [{"run_id": "run-1"}],
            "wake_requests": [],
        },
    )

    result = cli_audits._run_shared_aux_reader("resume_recovery_engine_data", "/tmp/fact.db", limit=5)

    assert result["status"] == "ok"
    assert result["summary"]["candidate_count"] == 1


def test_run_shared_aux_reader_exposes_resume_recovery_queue_data(monkeypatch):
    monkeypatch.setattr(
        control_plane_read_models,
        "resume_recovery_queue_data",
        lambda fact_db_path, limit=3: {
            "status": "ok",
            "summary": {"item_count": 0},
            "items": [],
        },
    )

    result = cli_audits._run_shared_aux_reader("resume_recovery_queue_data", "/tmp/fact.db", limit=3)

    assert result["status"] == "ok"
    assert result["summary"]["item_count"] == 0
