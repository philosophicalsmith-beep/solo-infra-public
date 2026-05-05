"""Tests for CLI execution dispatch helpers."""

from argparse import Namespace
from datetime import datetime

import pytest

import solo_agent.interfaces.cli_execution as cli_execution


def _execution_args(**overrides):
    payload = {
        "prompt": None,
        "skill": None,
        "dry_run": False,
        "daily_batch_index": None,
        "daily_shadow_serial_run": False,
        "full_window": False,
        "apply_parent_publish": False,
        "apply_parent_readback": False,
        "apply_parent_settlement": False,
        "apply_parent_archive": False,
        "max_batches": 2,
        "max_cumulative_tokens": None,
        "resume_mode": None,
        "resume_transcript": None,
        "resume_recovery_point": None,
        "resume_continuation_entrypoint": None,
        "resume_tool_state_snapshot": None,
    }
    payload.update(overrides)
    return Namespace(**payload)


def test_resolve_skill_prefers_explicit_skill():
    args = _execution_args(skill="urgent-scan", prompt="请生成新闻简报")

    resolved = cli_execution.resolve_skill(args, matcher=lambda prompt: "daily-briefing")

    assert resolved == "urgent-scan"


def test_execute_skill_command_rejects_retired_urgent_scan(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_execution._operations,
        "build_removed_entrypoint_failure_contract",
        lambda *, skill, error: captured.update({"skill": skill, "error": error}) or {"failure_type": "removed_entrypoint"},
    )

    with pytest.raises(cli_execution._operations.FailureContractError) as exc_info:
        cli_execution.execute_skill_command(
            _execution_args(prompt="执行 urgent"),
            skill="urgent-scan",
            run_id="run-retired",
            config={"state": {}},
            handlers={
                "run_shadow_serial_daily": lambda **kwargs: None,
                "run_agent_flow": lambda *args, **kwargs: None,
            },
        )

    assert exc_info.value.failure_contract == {"failure_type": "removed_entrypoint"}
    assert captured == {
        "skill": "urgent-scan",
        "error": "urgent-scan 已退役：不再作为常驻资讯 surface 运行，请改用 world-intelligence-v1 情报层主线。",
    }


def test_resolve_skill_matches_prompt_when_flag_missing():
    args = _execution_args(prompt="请生成今天的新闻简报")

    resolved = cli_execution.resolve_skill(args, matcher=lambda prompt: "daily-briefing")

    assert resolved == "daily-briefing"


def test_resolve_skill_accepts_event_followup_explicit_flag():
    args = _execution_args(skill="event-followup", prompt="跟进 MCP 协议事件")

    resolved = cli_execution.resolve_skill(args, matcher=lambda prompt: "daily-briefing")

    assert resolved == "event-followup"


def test_resolve_skill_accepts_knowledge_wiki_compile_explicit_flag():
    args = _execution_args(skill="knowledge-wiki-compile", prompt="编译知识维基")

    resolved = cli_execution.resolve_skill(args, matcher=lambda prompt: "daily-briefing")

    assert resolved == "knowledge-wiki-compile"


def test_resolve_skill_delegates_unsupported_skill_to_failure_contract(monkeypatch):
    captured = {}

    def fake_build_runtime_failure_contract(**kwargs):
        captured["contract_kwargs"] = kwargs
        return {"operator_message": "unsupported skill"}

    monkeypatch.setattr(
        cli_execution._operations,
        "build_runtime_failure_contract",
        fake_build_runtime_failure_contract,
    )
    monkeypatch.setattr(
        cli_execution._operations,
        "raise_failure_contract",
        lambda failure_contract: (_ for _ in ()).throw(SystemExit(failure_contract["operator_message"])),
    )

    with pytest.raises(SystemExit, match="unsupported skill"):
        cli_execution.resolve_skill(
            _execution_args(skill="unknown-skill", prompt="随便跑"),
            matcher=lambda prompt: "daily-briefing",
        )

    assert captured["contract_kwargs"] == {
        "failure_type": "unsupported_skill",
        "error_detail": (
            "当前正式 skill 入口聚焦 event-followup / ai-butaidong-headline / topic-research / "
            "monthly-topic-landscape / knowledge-wiki-compile；"
            "daily-briefing 仅保留 legacy compatibility 执行路径"
        ),
    }


def test_build_run_id_ignores_retired_shadow_serial_suffix():
    run_id = cli_execution.build_run_id(
        "daily-briefing",
        daily_shadow_serial_run=True,
        now=datetime(2026, 3, 30, 12, 34, 56),
    )

    assert run_id == "20260330-123456-daily-briefing"


def test_execute_skill_command_ignores_retired_shadow_serial_fields():
    captured = {}

    result = cli_execution.execute_skill_command(
        _execution_args(
            prompt="执行 serial",
            daily_shadow_serial_run=True,
            apply_parent_publish=True,
            apply_parent_readback=True,
            max_batches=4,
            max_cumulative_tokens=9000,
        ),
        skill="daily-briefing",
        run_id="run-serial",
        config={"state": {}},
        handlers={
            "run_shadow_serial_daily": lambda **kwargs: (_ for _ in ()).throw(AssertionError("retired shadow serial route should not run")),
            "run_agent_flow": lambda *args, **kwargs: captured.update({"args": args, "kwargs": kwargs}) or {"final_text": "ok", "tool_calls": [], "token_input": 1, "token_output": 2},
        },
    )

    assert result["final_text"] == "ok"
    assert captured["args"] == ("daily-briefing", "执行 serial", "run-serial", {"state": {}})
    assert captured["kwargs"] == {
        "dry_run": False,
        "daily_batch_index": None,
    }


def test_execute_skill_command_routes_standard_agent_flow():
    captured = {}

    result = cli_execution.execute_skill_command(
        _execution_args(
            prompt="执行 briefing",
            dry_run=True,
            daily_batch_index=2,
        ),
        skill="daily-briefing",
        run_id="run-normal",
        config={"state": {}},
        handlers={
            "run_shadow_serial_daily": lambda **kwargs: None,
            "run_agent_flow": lambda *args, **kwargs: captured.update({"args": args, "kwargs": kwargs}) or {"final_text": "ok", "tool_calls": [], "token_input": 3, "token_output": 4},
        },
    )

    assert result["final_text"] == "ok"
    assert captured["args"] == ("daily-briefing", "执行 briefing", "run-normal", {"state": {}})
    assert captured["kwargs"] == {
        "dry_run": True,
        "daily_batch_index": 2,
    }


def test_execute_skill_command_routes_continuation_flow():
    captured = {}

    result = cli_execution.execute_skill_command(
        _execution_args(
            prompt="继续跑 briefing",
            dry_run=True,
            resume_mode="continue_from_transcript",
            resume_transcript=[{"role": "system", "content": "system"}],
            resume_recovery_point={"current_phase": "default"},
            resume_continuation_entrypoint={"resume_from_message_index": 1},
            resume_tool_state_snapshot={},
        ),
        skill="daily-briefing",
        run_id="run-continued",
        config={"state": {}},
        handlers={
            "run_shadow_serial_daily": lambda **kwargs: None,
            "run_agent_flow": lambda *args, **kwargs: None,
            "run_continuation_flow": lambda *args, **kwargs: captured.update({"args": args, "kwargs": kwargs}) or {"final_text": "ok", "tool_calls": [], "token_input": 5, "token_output": 6},
        },
    )

    assert result["final_text"] == "ok"
    assert captured["args"] == ("daily-briefing", "继续跑 briefing", "run-continued", {"state": {}})
    assert captured["kwargs"] == {
        "dry_run": True,
        "daily_batch_index": None,
        "resume_transcript": [{"role": "system", "content": "system"}],
        "resume_recovery_point": {"current_phase": "default"},
        "resume_continuation_entrypoint": {"resume_from_message_index": 1},
        "resume_tool_state_snapshot": {},
    }


def test_execute_skill_command_delegates_to_shared_route_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_execution._operations,
        "build_execution_route_contract",
        lambda args, skill, run_id, config: {
            "mode": "continuation",
            "handler_name": "run_continuation_flow",
            "handler_args": ("daily-briefing", "继续跑 briefing", "run-contract", {"state": {}}),
            "handler_kwargs": {
                "dry_run": True,
                "daily_batch_index": 2,
                "resume_transcript": [{"role": "system", "content": "system"}],
                "resume_recovery_point": {"current_phase": "default"},
                "resume_continuation_entrypoint": {"resume_from_message_index": 1},
                "resume_tool_state_snapshot": {},
            },
        },
    )

    result = cli_execution.execute_skill_command(
        _execution_args(
            prompt="继续跑 briefing",
            dry_run=True,
            daily_batch_index=2,
            resume_mode="continue_from_transcript",
            resume_transcript=[{"role": "system", "content": "system"}],
            resume_recovery_point={"current_phase": "default"},
            resume_continuation_entrypoint={"resume_from_message_index": 1},
            resume_tool_state_snapshot={},
        ),
        skill="daily-briefing",
        run_id="run-contract",
        config={"state": {}},
        handlers={
            "run_shadow_serial_daily": lambda **kwargs: None,
            "run_agent_flow": lambda *args, **kwargs: None,
            "run_continuation_flow": lambda *args, **kwargs: captured.update({"args": args, "kwargs": kwargs}) or {"final_text": "ok", "tool_calls": [], "token_input": 1, "token_output": 1},
        },
    )

    assert result["final_text"] == "ok"
    assert captured["args"] == ("daily-briefing", "继续跑 briefing", "run-contract", {"state": {}})
    assert captured["kwargs"] == {
        "dry_run": True,
        "daily_batch_index": 2,
        "resume_transcript": [{"role": "system", "content": "system"}],
        "resume_recovery_point": {"current_phase": "default"},
        "resume_continuation_entrypoint": {"resume_from_message_index": 1},
        "resume_tool_state_snapshot": {},
    }


def test_execute_skill_command_delegates_route_invocation_to_shared_contract(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_execution._operations,
        "build_execution_route_contract",
        lambda args, skill, run_id, config: {
            "mode": "agent_flow",
            "handler_name": "run_agent_flow",
            "handler_args": (skill, args.prompt, run_id, config),
            "handler_kwargs": {"dry_run": args.dry_run, "daily_batch_index": args.daily_batch_index},
        },
    )
    monkeypatch.setattr(
        cli_execution._operations,
        "invoke_execution_route_contract",
        lambda route_contract, handlers: captured.update(
            {"route_contract": dict(route_contract), "handlers": dict(handlers)}
        )
        or {"final_text": "ok", "tool_calls": [], "token_input": 7, "token_output": 8},
        raising=False,
    )

    result = cli_execution.execute_skill_command(
        _execution_args(prompt="执行 briefing", dry_run=True, daily_batch_index=2),
        skill="daily-briefing",
        run_id="run-invoke",
        config={"state": {}},
        handlers={"run_agent_flow": lambda *args, **kwargs: None},
    )

    assert result["final_text"] == "ok"
    assert captured["route_contract"] == {
        "mode": "agent_flow",
        "handler_name": "run_agent_flow",
        "handler_args": ("daily-briefing", "执行 briefing", "run-invoke", {"state": {}}),
        "handler_kwargs": {"dry_run": True, "daily_batch_index": 2},
    }
    assert callable(captured["handlers"]["run_agent_flow"])
