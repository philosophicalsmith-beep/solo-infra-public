"""Tests for CLI operations routing helpers."""

import argparse
from argparse import Namespace
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import solo_agent.interfaces.cli_briefing as cli_briefing
import solo_agent.interfaces.cli_operations as cli_operations


def _operation_args(**overrides):
    payload = {
        "resume_run": False,
        "run_id": None,
        "prompt": None,
        "skill": None,
        "dry_run": False,
        "daily_batch_index": None,
        "daily_shadow_serial_run": False,
        "max_batches": 2,
        "max_cumulative_tokens": None,
        "apply_parent_publish": False,
        "apply_parent_readback": False,
        "apply_parent_settlement": False,
        "apply_parent_archive": False,
        "no_fallback": False,
        "replay_archive_failures": False,
        "limit": 10,
        "resume_transcript": None,
        "resume_recovery_point": None,
        "resume_continuation_entrypoint": None,
        "resume_tool_state_snapshot": None,
    }
    payload.update(overrides)
    return Namespace(**payload)


def _eligible_resume_policy_candidate(
    *,
    run_id: str,
    skill: str = "daily-briefing",
    status: str = "incomplete",
    updated_at: str = "2026-04-11T10:00:00+08:00",
    retry_count: int = 0,
) -> dict:
    return {
        "run_id": run_id,
        "resume_key": skill,
        "status": status,
        "updated_at": updated_at,
        "retry_count": retry_count,
        "resume_context": {"skill": skill},
    }


def test_register_arguments_exposes_operation_flags():
    parser = argparse.ArgumentParser()

    cli_operations.register_arguments(parser)

    args = parser.parse_args(
        [
            "--resume-run",
            "--replay-archive-failures",
        ]
    )

    assert args.resume_run is True
    assert args.replay_archive_failures is True


def test_build_cli_command_contracts_omits_removed_v3_surface():
    contracts = cli_operations.build_cli_command_contracts(
        _operation_args(),
        fact_db_path="/tmp/fact.db",
        runtime_config={"telegram": {}, "state": {}},
        handlers=defaultdict(lambda: lambda *args, **kwargs: None),
    )

    handler_names = [contract["handler_name"] for contract in contracts]
    assert "event_clustering_v3" not in handler_names
    assert "legacy_event_clustering_v3_diagnostic" not in handler_names


def test_maybe_build_resume_execution_args_ignores_retired_shadow_serial_context():
    captured = {"validated": None, "emitted": []}

    args = cli_operations.maybe_build_resume_execution_args(
        _operation_args(resume_run=True, run_id="run-incomplete", no_fallback=True),
        fact_db_path="/tmp/fact.db",
        handlers={
            "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                {
                    "run_id": "run-incomplete",
                    "status": "incomplete",
                    "stop_reason": "max_rounds_exhausted",
                    "current_phase": "public_research",
                    "restart_ready": True,
                    "restart_blockers": [],
                    "continuation_ready": False,
                    "continuation_blockers": [],
                    "recovery_point": {"current_phase": "public_research", "next_round": 3},
                    "resume_context": {
                        "skill": "daily-briefing",
                        "prompt": "继续跑简报",
                        "dry_run": True,
                        "daily_batch_index": None,
                        "daily_shadow_serial_run": True,
                        "max_batches": 4,
                        "max_cumulative_tokens": 8000,
                        "apply_parent_publish": True,
                        "apply_parent_readback": True,
                        "apply_parent_settlement": False,
                        "apply_parent_archive": False,
                    },
                    "transcript": [
                        {"role": "system", "content": "system prompt"},
                        {"role": "user", "content": "继续跑简报"},
                        {"role": "assistant", "content": "准备继续"},
                    ],
                    "continuation_entrypoint": {
                        "run_id": "run-incomplete",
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
                    "pending_snapshot_required_tools": [],
                    "missing_snapshot_tools": [],
                    "incomplete_snapshot_tools": [],
                    "recovery_point_recorded": True,
                    "resume_context_recorded": True,
                }
            ],
            "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                _eligible_resume_policy_candidate(run_id="run-incomplete")
            ],
            "validate_execution_args": lambda resume_args, skill=None: captured.__setitem__(
                "validated",
                {
                    "skill": skill,
                    "daily_batch_index": resume_args.daily_batch_index,
                    "resume_mode": resume_args.resume_mode,
                },
            ),
            "inspect_execution_args": cli_briefing.inspect_execution_args,
            "emit": lambda message: captured["emitted"].append(message),
        },
    )

    assert args.skill == "daily-briefing"
    assert args.prompt == "继续跑简报"
    assert args.dry_run is True
    assert args.daily_shadow_serial_run is False
    assert args.max_batches == 2
    assert args.max_cumulative_tokens is None
    assert args.apply_parent_publish is False
    assert args.apply_parent_readback is False
    assert args.apply_parent_settlement is False
    assert args.resume_run is False
    assert args.resume_source_run_id == "run-incomplete"
    assert args.resume_mode == "restart_from_entrypoint"
    assert args.resume_stop_reason == "max_rounds_exhausted"
    assert args.resume_current_phase == "public_research"
    assert args.no_fallback is True
    assert captured["validated"] == {
        "skill": "daily-briefing",
        "daily_batch_index": None,
        "resume_mode": "restart_from_entrypoint",
    }
    assert captured["emitted"]
    assert "solo-agent --skill daily-briefing" in captured["emitted"][0]
    assert "restart_from_entrypoint" in captured["emitted"][0]
    assert "preferred_mode=restart_from_entrypoint" in captured["emitted"][0]
    assert "operator_mode=restart_from_entrypoint" in captured["emitted"][0]
    assert "operator_fallback=no" in captured["emitted"][0]


def test_build_restart_plan_omits_retired_shadow_serial_command_preview():
    plan = cli_operations.build_restart_plan(
        {
            "run_id": "run-incomplete",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "restart_ready": True,
            "restart_blockers": [],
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
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert plan["restart_ready"] is True
    assert plan["restart_preflight_ready"] is True
    assert plan["restart_args"] == {
        "skill": "daily-briefing",
        "prompt": "继续跑简报",
        "dry_run": True,
        "daily_batch_index": None,
        "resume_source_run_id": "run-incomplete",
        "resume_mode": "restart_from_entrypoint",
        "resume_stop_reason": "max_rounds_exhausted",
        "resume_current_phase": "public_research",
    }
    assert plan["restart_validation_blockers"] == []
    assert plan["restart_validation_errors"] == []
    assert plan["restart_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run"
    )
    assert plan["restart_preview_payload"] == {
        "preview_type": "restart_from_entrypoint",
        "headline": "[solo-agent] resume-run 将按原入口重跑，不会从中间轮次继续：",
        "command": {
            "argv": [
                "solo-agent",
                "--skill",
                "daily-briefing",
                "--prompt",
                "继续跑简报",
                "--dry-run",
            ],
            "text": (
                "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run"
            ),
        },
    }


def test_build_execution_route_contract_for_continuation():
    contract = cli_operations.build_execution_route_contract(
        _operation_args(
            prompt="继续跑简报",
            dry_run=True,
            daily_batch_index=2,
            resume_mode="continue_from_transcript",
            resume_transcript=[{"role": "system", "content": "system prompt"}],
            resume_recovery_point={"current_phase": "default"},
            resume_continuation_entrypoint={"resume_from_message_index": 2},
            resume_tool_state_snapshot={},
        ),
        skill="daily-briefing",
        run_id="run-continue",
        config={"state": {}},
    )

    assert contract == {
        "mode": "continuation",
        "handler_name": "run_continuation_flow",
        "handler_args": ("daily-briefing", "继续跑简报", "run-continue", {"state": {}}),
        "handler_kwargs": {
            "dry_run": True,
            "daily_batch_index": 2,
            "resume_transcript": [{"role": "system", "content": "system prompt"}],
            "resume_recovery_point": {"current_phase": "default"},
            "resume_continuation_entrypoint": {"resume_from_message_index": 2},
            "resume_tool_state_snapshot": {},
        },
    }


def test_build_removed_entrypoint_failure_contract_removes_legacy_fallback_language():
    contract = cli_operations.build_removed_entrypoint_failure_contract(
        skill="daily-briefing",
        error="boom",
    )

    assert contract["failure_type"] == "removed_entrypoint"
    assert contract["result_summary"] == "agent flow failed; unified failure contract invoked"
    assert contract["operator_message"] == "[solo-agent] 新链路失败；legacy fallback 已移除：boom"
    assert "回退旧流程" not in contract["operator_message"]


def test_maybe_build_resume_execution_args_delegates_missing_run_id_to_failure_contract(monkeypatch):
    captured = {}

    def fake_build_runtime_failure_contract(**kwargs):
        captured["contract_kwargs"] = kwargs
        return {"operator_message": "resume failure"}

    monkeypatch.setattr(
        cli_operations,
        "build_runtime_failure_contract",
        fake_build_runtime_failure_contract,
    )
    monkeypatch.setattr(
        cli_operations,
        "raise_failure_contract",
        lambda failure_contract: (_ for _ in ()).throw(SystemExit(failure_contract["operator_message"])),
    )

    with pytest.raises(SystemExit, match="resume failure"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id=None),
            fact_db_path="/tmp/fact.db",
            handlers={"list_incomplete_runs": lambda *args, **kwargs: []},
        )

    assert captured["contract_kwargs"] == {
        "failure_type": "resume_preflight",
        "error_detail": "--resume-run 当前必须与 --run-id 一起使用",
    }


def test_maybe_build_resume_execution_args_delegates_blocked_resume_to_failure_contract(monkeypatch):
    captured = {}

    def fake_build_runtime_failure_contract(**kwargs):
        captured["contract_kwargs"] = kwargs
        return {"operator_message": "blocked resume"}

    monkeypatch.setattr(
        cli_operations,
        "build_runtime_failure_contract",
        fake_build_runtime_failure_contract,
    )
    monkeypatch.setattr(
        cli_operations,
        "raise_failure_contract",
        lambda failure_contract: (_ for _ in ()).throw(SystemExit(failure_contract["operator_message"])),
    )

    with pytest.raises(SystemExit, match="blocked resume"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-blocked"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-blocked",
                        "status": "incomplete",
                        "stop_reason": "max_rounds_exhausted",
                        "current_phase": "public_research",
                        "restart_ready": False,
                        "restart_blockers": ["resume_context_missing"],
                        "continuation_ready": False,
                        "continuation_blockers": ["transcript_missing"],
                        "recovery_point": {"current_phase": "public_research"},
                        "resume_context": {"skill": "daily-briefing"},
                        "recovery_point_recorded": True,
                        "resume_context_recorded": True,
                    }
                ],
                "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                    _eligible_resume_policy_candidate(run_id="run-blocked")
                ],
                "inspect_execution_args": cli_briefing.inspect_execution_args,
            },
        )

    assert captured["contract_kwargs"] == {
        "failure_type": "resume_preflight",
        "error_detail": "--resume-run 对应 trace 当前不可安全恢复，restart blockers: resume_context_missing; continuation blockers: transcript_missing; operator blockers: resume_context_missing,transcript_missing",
    }


def test_build_restart_plan_surfaces_daily_batch_validation_blockers():
    plan = cli_operations.build_restart_plan(
        {
            "run_id": "run-invalid-preflight",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "restart_ready": True,
            "restart_blockers": [],
            "resume_context": {
                "skill": "daily-briefing",
                "prompt": "继续跑简报",
                "dry_run": True,
                "daily_batch_index": 0,
            },
            "recovery_point": {"current_phase": "public_research", "next_round": 3},
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert plan["restart_ready"] is True
    assert plan["restart_preflight_ready"] is False
    assert plan["restart_validation_blockers"] == ["daily_batch_index_must_start_at_one"]
    assert plan["restart_validation_errors"] == [
        {
            "code": "daily_batch_index_must_start_at_one",
            "message": "--daily-batch-index 必须从 1 开始",
        }
    ]
    assert plan["restart_command_preview"] == (
        "solo-agent --skill daily-briefing --prompt '继续跑简报' --dry-run --daily-batch-index 0"
    )


def test_build_resume_strategy_prefers_continuation_when_available():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-continuation-ready",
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
                "run_id": "run-continuation-ready",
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
            "pending_snapshot_required_tools": [],
            "missing_snapshot_tools": [],
            "incomplete_snapshot_tools": [],
            "resume_policy_candidate": _eligible_resume_policy_candidate(run_id="run-continuation-ready"),
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert strategy["resume_strategy_status"] == "ready"
    assert strategy["preferred_resume_mode"] == "continue_from_transcript"
    assert strategy["available_resume_modes"] == ["continue_from_transcript", "restart_from_entrypoint"]
    assert strategy["operator_resume_status"] == "ready"
    assert strategy["operator_resume_mode"] == "continue_from_transcript"
    assert strategy["operator_resume_reason"] == "continuation_executor_ready"
    assert strategy["operator_resume_scope"] == "replay_safe_transcript_continuation"
    assert strategy["operator_resume_is_fallback"] is False
    assert strategy["operator_resume_blockers"] == []
    assert strategy["operator_resume_command_preview"] == "solo-agent --resume-run --run-id run-continuation-ready"
    assert strategy["restart_plan"]["resume_mode"] == "restart_from_entrypoint"
    assert strategy["continuation_plan"] == {
        "resume_mode": "continue_from_transcript",
        "resume_source_run_id": "run-continuation-ready",
        "resume_stop_reason": "max_rounds_exhausted",
        "resume_current_phase": "public_research",
        "resume_from_message_index": 3,
        "transcript_message_count": 3,
        "pending_tool_call_ids": ["tool-1"],
        "pending_tool_contracts": {
            "tool-1": {
                "tool_name": "get_articles",
                "kind": "read",
                "continuation_mode": "replay_safe",
                "snapshot_fields_required": [],
            }
        },
        "pending_snapshot_required_tools": [],
        "missing_snapshot_tools": [],
        "incomplete_snapshot_tools": [],
    }
    assert strategy["continuation_blockers"] == []
    assert strategy["restart_validation_blockers"] == []


def test_build_resume_strategy_operator_can_execute_standard_continuation():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-continuation-executable",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "default",
            "restart_ready": True,
            "restart_blockers": [],
            "continuation_ready": True,
            "continuation_blockers": [],
            "resume_context": {
                "skill": "daily-briefing",
                "prompt": "继续跑简报",
                "dry_run": True,
                "daily_batch_index": 2,
                "daily_shadow_serial_run": False,
            },
            "recovery_point": {"current_phase": "default", "next_round": 3},
            "transcript": [
                {"role": "system", "content": "system prompt"},
                {"role": "user", "content": "继续跑简报"},
                {"role": "assistant", "content": "准备继续"},
            ],
            "continuation_entrypoint": {
                "run_id": "run-continuation-executable",
                "current_phase": "default",
                "resume_from_message_index": 3,
                "pending_tool_call_ids": [],
                "pending_tool_contracts": {},
                "stop_reason": "max_rounds_exhausted",
            },
            "pending_snapshot_required_tools": [],
            "missing_snapshot_tools": [],
            "incomplete_snapshot_tools": [],
            "resume_policy_candidate": _eligible_resume_policy_candidate(run_id="run-continuation-executable"),
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert strategy["preferred_resume_mode"] == "continue_from_transcript"
    assert strategy["operator_resume_status"] == "ready"
    assert strategy["operator_resume_mode"] == "continue_from_transcript"
    assert strategy["operator_resume_reason"] == "continuation_executor_ready"
    assert strategy["operator_resume_scope"] == "replay_safe_transcript_continuation"
    assert strategy["operator_resume_is_fallback"] is False
    assert strategy["operator_resume_command_preview"] == "solo-agent --resume-run --run-id run-continuation-executable"
    assert strategy["operator_resume_preview_payload"] == {
        "preview_type": "continue_from_transcript",
        "headline": "[solo-agent] resume-run 将从 transcript continuation 继续执行：",
        "command": {
            "argv": ["solo-agent", "--resume-run", "--run-id", "run-continuation-executable"],
            "text": "solo-agent --resume-run --run-id run-continuation-executable",
        },
    }


def test_build_resume_strategy_falls_back_to_restart_when_continuation_blocked():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-restart-only",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "restart_ready": True,
            "restart_blockers": [],
            "continuation_ready": False,
            "continuation_blockers": ["tool_state_snapshot_missing:publish_briefing"],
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
                "run_id": "run-restart-only",
                "current_phase": "public_research",
                "resume_from_message_index": 3,
                "pending_tool_call_ids": ["tool-9"],
                "pending_tool_contracts": {
                    "tool-9": {
                        "tool_name": "publish_briefing",
                        "kind": "write",
                        "continuation_mode": "snapshot_required",
                        "snapshot_fields_required": ["args", "result", "round", "phase"],
                    }
                },
                "stop_reason": "max_rounds_exhausted",
            },
            "pending_snapshot_required_tools": ["publish_briefing"],
            "missing_snapshot_tools": ["publish_briefing"],
            "incomplete_snapshot_tools": [],
            "resume_policy_candidate": _eligible_resume_policy_candidate(run_id="run-restart-only"),
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert strategy["resume_strategy_status"] == "ready"
    assert strategy["preferred_resume_mode"] == "restart_from_entrypoint"
    assert strategy["available_resume_modes"] == ["restart_from_entrypoint"]
    assert strategy["operator_resume_status"] == "ready"
    assert strategy["operator_resume_mode"] == "restart_from_entrypoint"
    assert strategy["operator_resume_reason"] == "restart_preflight_ready"
    assert strategy["operator_resume_scope"] == "entrypoint_restart"
    assert strategy["operator_resume_is_fallback"] is False
    assert strategy["operator_resume_blockers"] == []
    assert strategy["continuation_blockers"] == ["tool_state_snapshot_missing:publish_briefing"]
    assert strategy["continuation_plan"]["pending_snapshot_required_tools"] == ["publish_briefing"]


def test_build_resume_strategy_surfaces_operator_blockers_when_no_actionable_mode():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-blocked",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "restart_ready": False,
            "restart_blockers": ["resume_context_missing"],
            "continuation_ready": True,
            "continuation_blockers": [],
            "resume_context": {
                "skill": "daily-briefing",
                "prompt": "继续跑简报",
                "dry_run": True,
                "daily_batch_index": None,
                "daily_shadow_serial_run": True,
            },
            "recovery_point": {"current_phase": "public_research", "next_round": 3},
            "transcript": [
                {"role": "system", "content": "system prompt"},
                {"role": "user", "content": "继续跑简报"},
            ],
            "continuation_entrypoint": {
                "run_id": "run-blocked",
                "current_phase": "public_research",
                "resume_from_message_index": 2,
                "pending_tool_call_ids": [],
                "pending_tool_contracts": {},
                "stop_reason": "max_rounds_exhausted",
            },
            "pending_snapshot_required_tools": [],
            "missing_snapshot_tools": [],
            "incomplete_snapshot_tools": [],
            "resume_policy_candidate": _eligible_resume_policy_candidate(run_id="run-blocked"),
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert strategy["resume_strategy_status"] == "ready"
    assert strategy["preferred_resume_mode"] == "continue_from_transcript"
    assert strategy["available_resume_modes"] == ["continue_from_transcript"]
    assert strategy["operator_resume_status"] == "ready"
    assert strategy["operator_resume_mode"] == "continue_from_transcript"
    assert strategy["operator_resume_reason"] == "continuation_executor_ready"
    assert strategy["operator_resume_scope"] == "replay_safe_transcript_continuation"
    assert strategy["operator_resume_is_fallback"] is False
    assert strategy["operator_resume_blockers"] == []
    assert strategy["operator_resume_command_preview"] == "solo-agent --resume-run --run-id run-blocked"


def test_maybe_build_resume_execution_args_reconstructs_continuation_context():
    captured = {"validated": None, "emitted": []}

    args = cli_operations.maybe_build_resume_execution_args(
        _operation_args(resume_run=True, run_id="run-continue", no_fallback=True),
        fact_db_path="/tmp/fact.db",
        handlers={
            "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                {
                    "run_id": "run-continue",
                    "status": "incomplete",
                    "stop_reason": "max_rounds_exhausted",
                    "current_phase": "default",
                    "restart_ready": True,
                    "restart_blockers": [],
                    "continuation_ready": True,
                    "continuation_blockers": [],
                    "recovery_point": {"current_phase": "default", "next_round": 3},
                    "resume_context": {
                        "skill": "daily-briefing",
                        "prompt": "继续跑简报",
                        "dry_run": True,
                        "daily_batch_index": 2,
                        "daily_shadow_serial_run": False,
                    },
                    "transcript": [
                        {"role": "system", "content": "system prompt"},
                        {"role": "user", "content": "继续跑简报"},
                    ],
                    "continuation_entrypoint": {
                        "run_id": "run-continue",
                        "current_phase": "default",
                        "resume_from_message_index": 2,
                        "pending_tool_call_ids": [],
                        "pending_tool_contracts": {},
                        "stop_reason": "max_rounds_exhausted",
                    },
                    "tool_state_snapshot": {},
                    "pending_snapshot_required_tools": [],
                    "missing_snapshot_tools": [],
                    "incomplete_snapshot_tools": [],
                    "recovery_point_recorded": True,
                    "resume_context_recorded": True,
                }
            ],
            "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                _eligible_resume_policy_candidate(run_id="run-continue")
            ],
            "validate_execution_args": lambda resume_args, skill=None: captured.__setitem__(
                "validated",
                {
                    "skill": skill,
                    "daily_batch_index": resume_args.daily_batch_index,
                    "resume_mode": resume_args.resume_mode,
                },
            ),
            "inspect_execution_args": cli_briefing.inspect_execution_args,
            "emit": lambda message: captured["emitted"].append(message),
        },
    )

    assert args.skill == "daily-briefing"
    assert args.prompt == "继续跑简报"
    assert args.dry_run is True
    assert args.daily_batch_index == 2
    assert args.daily_shadow_serial_run is False
    assert args.resume_source_run_id == "run-continue"
    assert args.resume_mode == "continue_from_transcript"
    assert args.resume_stop_reason == "max_rounds_exhausted"
    assert args.resume_current_phase == "default"
    assert args.resume_transcript == [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "继续跑简报"},
    ]
    assert args.resume_recovery_point == {"current_phase": "default", "next_round": 3}
    assert args.resume_continuation_entrypoint == {
        "run_id": "run-continue",
        "current_phase": "default",
        "resume_from_message_index": 2,
        "pending_tool_call_ids": [],
        "pending_tool_contracts": {},
        "stop_reason": "max_rounds_exhausted",
    }
    assert args.resume_tool_state_snapshot == {}
    assert captured["validated"] == {
        "skill": "daily-briefing",
        "daily_batch_index": 2,
        "resume_mode": "continue_from_transcript",
    }
    assert captured["emitted"] == [
        "[solo-agent] resume-run 将从 transcript continuation 继续执行："
        "source_run=run-continue, mode=continue_from_transcript, "
        "scope=replay_safe_transcript_continuation, stop_reason=max_rounds_exhausted, "
        "current_phase=default, preferred_mode=continue_from_transcript, "
        "operator_mode=continue_from_transcript, operator_reason=continuation_executor_ready, "
        "operator_fallback=no, available_modes=continue_from_transcript,restart_from_entrypoint, "
        "command=solo-agent --resume-run --run-id run-continue"
    ]


def test_maybe_build_resume_execution_args_delegates_args_rebuild_to_shared_contract(monkeypatch):
    captured = {"contract": None, "validated": None, "emitted": []}

    trace_row = {
        "run_id": "run-contract",
        "status": "incomplete",
        "stop_reason": "max_rounds_exhausted",
        "current_phase": "default",
        "restart_ready": True,
        "restart_blockers": [],
        "continuation_ready": True,
        "continuation_blockers": [],
        "recovery_point": {"current_phase": "default", "next_round": 3},
        "resume_context": {
            "skill": "daily-briefing",
            "prompt": "继续跑简报",
            "dry_run": True,
            "daily_batch_index": 2,
            "daily_shadow_serial_run": False,
        },
        "transcript": [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "继续跑简报"},
        ],
        "continuation_entrypoint": {
            "run_id": "run-contract",
            "current_phase": "default",
            "resume_from_message_index": 2,
            "pending_tool_call_ids": [],
            "pending_tool_contracts": {},
            "stop_reason": "max_rounds_exhausted",
        },
        "tool_state_snapshot": {},
        "pending_snapshot_required_tools": [],
        "missing_snapshot_tools": [],
        "incomplete_snapshot_tools": [],
        "recovery_point_recorded": True,
        "resume_context_recorded": True,
    }

    monkeypatch.setattr(
        cli_operations,
        "build_resume_execution_args_contract",
        lambda *, base_args, trace_row, resume_strategy: captured.__setitem__(
            "contract",
            {
                "base_args": base_args,
                "trace_row": trace_row,
                "resume_strategy": resume_strategy,
            },
        )
        or Namespace(
            resume_run=False,
            no_fallback=True,
            skill="daily-briefing",
            prompt="继续跑简报",
            dry_run=True,
            daily_batch_index=2,
            daily_shadow_serial_run=False,
            full_window=False,
            max_batches=2,
            max_cumulative_tokens=None,
            apply_parent_publish=False,
            apply_parent_readback=False,
            apply_parent_settlement=False,
            apply_parent_archive=False,
            resume_source_run_id="run-contract",
            resume_mode="continue_from_transcript",
            resume_stop_reason="max_rounds_exhausted",
            resume_current_phase="default",
            resume_transcript=[{"role": "system", "content": "system prompt"}, {"role": "user", "content": "继续跑简报"}],
            resume_recovery_point={"current_phase": "default", "next_round": 3},
            resume_continuation_entrypoint={
                "run_id": "run-contract",
                "current_phase": "default",
                "resume_from_message_index": 2,
                "pending_tool_call_ids": [],
                "pending_tool_contracts": {},
                "stop_reason": "max_rounds_exhausted",
            },
            resume_tool_state_snapshot={},
        ),
    )

    args = cli_operations.maybe_build_resume_execution_args(
        _operation_args(resume_run=True, run_id="run-contract", no_fallback=True),
        fact_db_path="/tmp/fact.db",
        handlers={
            "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [trace_row],
            "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                _eligible_resume_policy_candidate(run_id="run-contract")
            ],
            "validate_execution_args": lambda resume_args, skill=None: captured.__setitem__(
                "validated",
                {
                    "skill": skill,
                    "resume_mode": resume_args.resume_mode,
                    "daily_batch_index": resume_args.daily_batch_index,
                },
            ),
            "inspect_execution_args": cli_briefing.inspect_execution_args,
            "emit": lambda message: captured["emitted"].append(message),
        },
    )

    assert args.resume_mode == "continue_from_transcript"
    assert args.daily_batch_index == 2
    assert captured["contract"] is not None
    assert captured["contract"]["base_args"].run_id == "run-contract"
    assert captured["contract"]["trace_row"]["run_id"] == "run-contract"
    assert captured["contract"]["resume_strategy"]["operator_resume_mode"] == "continue_from_transcript"
    assert captured["validated"] == {
        "skill": "daily-briefing",
        "resume_mode": "continue_from_transcript",
        "daily_batch_index": 2,
    }
    assert captured["emitted"] == [
        "[solo-agent] resume-run 将从 transcript continuation 继续执行："
        "source_run=run-contract, mode=continue_from_transcript, "
        "scope=replay_safe_transcript_continuation, stop_reason=max_rounds_exhausted, "
        "current_phase=default, preferred_mode=continue_from_transcript, "
        "operator_mode=continue_from_transcript, operator_reason=continuation_executor_ready, "
        "operator_fallback=no, available_modes=continue_from_transcript,restart_from_entrypoint, "
        "command=solo-agent --resume-run --run-id run-contract"
    ]


def test_build_removed_entrypoint_failure_contract_omits_legacy_alias():
    contract = cli_operations.build_removed_entrypoint_failure_contract(
        skill="daily-briefing",
        error="boom",
    )

    assert contract == {
        "failure_type": "removed_entrypoint",
        "result_summary": "agent flow failed; unified failure contract invoked",
        "operator_message": "[solo-agent] 新链路失败；legacy fallback 已移除：boom",
        "handler_name": "handle_removed_entrypoint",
        "handler_args": ("daily-briefing",),
        "handler_kwargs": {
            "presentation_payload": {
                "entrypoint_removed_message": "[solo-agent] legacy briefing 入口已退出当前正式主线：当前不会再尝试任何 legacy fallback。",
                "replacement_command": "bash scripts/run_world_intelligence_loop.sh",
                "operator_dry_run_command": "bash scripts/check_world_intelligence_local_surface.sh",
            }
        },
        "error_detail": "boom",
    }


def test_build_removed_entrypoint_failure_contract_uses_daily_briefing_replacement_for_retired_urgent_scan():
    contract = cli_operations.build_removed_entrypoint_failure_contract(
        skill="urgent-scan",
        error="retired",
    )

    assert contract["handler_kwargs"]["presentation_payload"] == {
        "entrypoint_removed_message": "[solo-agent] urgent-scan 已退役：它不再作为常驻资讯 surface 运行；当前正式情报主线已切到 world-intelligence-v1。",
        "replacement_command": "bash scripts/run_world_intelligence_loop.sh",
        "operator_dry_run_command": "bash scripts/check_world_intelligence_local_surface.sh",
    }


def test_maybe_build_resume_execution_args_rejects_missing_recorded_context():
    with pytest.raises(SystemExit, match="缺少 resume_context 或 recovery_point"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-incomplete"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "resume_context": {},
                        "recovery_point": {},
                        "resume_context_recorded": False,
                        "recovery_point_recorded": True,
                    }
                ]
            },
        )


def test_maybe_build_resume_execution_args_rejects_restart_blockers():
    with pytest.raises(SystemExit, match="restart blockers: resume_skill_missing,recovery_point_missing"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-incomplete"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "resume_context": {},
                        "recovery_point": {},
                        "resume_context_recorded": True,
                        "recovery_point_recorded": True,
                        "restart_ready": False,
                        "restart_blockers": ["resume_skill_missing", "recovery_point_missing"],
                    }
                ],
                "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                    _eligible_resume_policy_candidate(run_id="run-incomplete")
                ],
            },
        )


def test_maybe_build_resume_execution_args_rejects_restart_validation_blockers():
    with pytest.raises(SystemExit, match="restart validation blockers: daily_batch_index_must_start_at_one"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-incomplete"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "status": "incomplete",
                        "stop_reason": "max_rounds_exhausted",
                        "current_phase": "public_research",
                        "resume_context": {
                            "skill": "daily-briefing",
                            "prompt": "继续跑简报",
                            "dry_run": True,
                            "daily_batch_index": 0,
                        },
                        "recovery_point": {"current_phase": "public_research", "next_round": 3},
                        "resume_context_recorded": True,
                        "recovery_point_recorded": True,
                        "restart_ready": True,
                        "restart_blockers": [],
                    }
                ],
                "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                    _eligible_resume_policy_candidate(run_id="run-incomplete")
                ],
                "inspect_execution_args": cli_briefing.inspect_execution_args,
            },
        )


def test_maybe_handle_pre_audit_command_dispatches_archive_replay():
    captured = {}

    result = cli_operations.maybe_handle_pre_audit_command(
        _operation_args(replay_archive_failures=True, run_id="run-9"),
        fact_db_path="/tmp/fact.db",
        runtime_config={"archival": {"staging_dir": "/tmp/staging"}},
        handlers={
            "replay_archive_failures": lambda fact_db_path, staging_dir, run_id=None: captured.update(
                {
                    "fact_db_path": fact_db_path,
                    "staging_dir": staging_dir,
                    "run_id": run_id,
                }
            )
            or {"status": "replayed"}
        },
    )

    assert result == {"status": "replayed"}
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "staging_dir": "/tmp/staging",
        "run_id": "run-9",
    }


def test_build_resume_strategy_blocks_when_resume_policy_is_in_cooldown():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-cooldown",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "resume_context": {
                "skill": "daily-briefing",
                "prompt": "继续跑简报",
                "dry_run": True,
                "daily_shadow_serial_run": False,
            },
            "recovery_point": {"current_phase": "public_research"},
            "resume_context_recorded": True,
            "recovery_point_recorded": True,
            "continuation_ready": False,
            "continuation_blockers": [],
                "resume_policy_candidate": {
                    "run_id": "run-cooldown",
                    "resume_key": "daily-briefing",
                    "status": "incomplete",
                    "updated_at": "2026-04-11T18:39:00+08:00",
                    "retry_count": 0,
                    "resume_context": {"skill": "daily-briefing"},
                },
                "resume_policy_now": datetime(2026, 4, 11, 18, 40, 0, tzinfo=ZoneInfo("Asia/Hong_Kong")),
            },
            inspect_execution_args=cli_briefing.inspect_execution_args,
        )

    assert strategy["resume_strategy_status"] == "blocked"
    assert strategy["available_resume_modes"] == []
    assert strategy["resume_policy_decision"] == "cooldown"
    assert strategy["operator_resume_status"] == "blocked"
    assert strategy["operator_resume_reason"] == "resume_policy_cooldown"
    assert "cooldown_active" in strategy["operator_resume_blockers"]


def test_build_resume_strategy_fails_closed_when_resume_policy_candidate_is_missing():
    strategy = cli_operations.build_resume_strategy(
        {
            "run_id": "run-missing-policy",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
            "resume_context": {
                "skill": "daily-briefing",
                "prompt": "继续跑简报",
                "dry_run": True,
                "daily_shadow_serial_run": False,
            },
            "recovery_point": {"current_phase": "public_research"},
            "resume_context_recorded": True,
            "recovery_point_recorded": True,
            "continuation_ready": False,
            "continuation_blockers": [],
        },
        inspect_execution_args=cli_briefing.inspect_execution_args,
    )

    assert strategy["resume_strategy_status"] == "blocked"
    assert strategy["available_resume_modes"] == []
    assert strategy["resume_policy_status"] == "blocked"
    assert strategy["resume_policy_decision"] == "unavailable"
    assert strategy["operator_resume_status"] == "blocked"
    assert "resume_policy_candidate_missing" in strategy["operator_resume_blockers"]


def test_maybe_build_resume_execution_args_respects_resume_policy_candidate_loader():
    with pytest.raises(SystemExit, match="resume_policy:manual_review"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-incomplete"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "status": "incomplete",
                        "stop_reason": "max_rounds_exhausted",
                        "current_phase": "public_research",
                        "restart_ready": True,
                        "restart_blockers": [],
                        "continuation_ready": False,
                        "continuation_blockers": [],
                        "recovery_point": {"current_phase": "public_research", "next_round": 3},
                        "resume_context": {
                            "skill": "daily-briefing",
                            "prompt": "继续跑简报",
                            "dry_run": True,
                            "daily_shadow_serial_run": False,
                        },
                        "resume_context_recorded": True,
                        "recovery_point_recorded": True,
                    }
                ],
                "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "resume_key": "daily-briefing",
                        "status": "failed",
                        "updated_at": "2026-04-11T10:00:00+08:00",
                        "retry_count": 3,
                        "resume_context": {"skill": "daily-briefing"},
                    }
                ],
                "inspect_execution_args": cli_briefing.inspect_execution_args,
            },
        )


def test_maybe_build_resume_execution_args_blocks_when_resume_policy_loader_returns_no_candidate():
    with pytest.raises(SystemExit, match="resume_policy:unavailable"):
        cli_operations.maybe_build_resume_execution_args(
            _operation_args(resume_run=True, run_id="run-incomplete"),
            fact_db_path="/tmp/fact.db",
            handlers={
                "list_incomplete_runs": lambda fact_db_path, run_id=None, limit=1: [
                    {
                        "run_id": "run-incomplete",
                        "status": "incomplete",
                        "stop_reason": "max_rounds_exhausted",
                        "current_phase": "public_research",
                        "restart_ready": True,
                        "restart_blockers": [],
                        "continuation_ready": False,
                        "continuation_blockers": [],
                        "recovery_point": {"current_phase": "public_research", "next_round": 3},
                        "resume_context": {
                            "skill": "daily-briefing",
                            "prompt": "继续跑简报",
                            "dry_run": True,
                            "daily_shadow_serial_run": False,
                        },
                        "resume_context_recorded": True,
                        "recovery_point_recorded": True,
                    }
                ],
                "list_resume_recovery_candidates": lambda fact_db_path, run_id=None, limit=1: [],
                "inspect_execution_args": cli_briefing.inspect_execution_args,
            },
        )
