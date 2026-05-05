"""Tests for traced CLI runtime helpers."""

from argparse import Namespace
from datetime import datetime

import pytest

import solo_agent.interfaces.cli_runtime as cli_runtime


def _runtime_args(**overrides):
    payload = {
        "prompt": None,
        "daily_shadow_serial_run": False,
        "no_fallback": False,
        "resume_source_run_id": None,
        "resume_mode": None,
    }
    payload.update(overrides)
    return Namespace(**payload)


def test_run_skill_with_trace_records_successful_execution():
    captured = {}

    result = cli_runtime.run_skill_with_trace(
        _runtime_args(prompt="执行 daily briefing"),
        skill="daily-briefing",
        config={"llm": {"model": "qwen-test"}},
        trace_db="/tmp/fact.db",
        handlers={
            "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-123",
            "execute_skill_command": lambda args, skill, run_id, config: {
                "final_text": "ok",
                "tool_calls": [{"tool": "x"}],
                "token_input": 10,
                "token_output": 5,
                "status": "completed",
                "stop_reason": "completed",
                "recovery_point": {},
                "transcript": [
                    {"role": "system", "content": "system prompt"},
                    {"role": "user", "content": "执行 daily briefing"},
                    {"role": "assistant", "content": "ok"},
                ],
                "round_count": 1,
                "current_phase": "default",
            },
            "handle_removed_entrypoint": lambda skill: None,
            "save_trace": lambda trace_db, payload: captured.update({"trace_db": trace_db, "payload": payload}),
            "now": lambda: datetime(2026, 3, 30, 23, 0, 0),
            "time": lambda: 100.0 if "start" not in captured else 101.2,
        },
    )

    assert result["run_id"] == "run-123"
    assert result["result"]["final_text"] == "ok"
    assert captured["trace_db"] == "/tmp/fact.db"
    assert captured["payload"]["run_id"] == "run-123"
    assert captured["payload"]["skill"] == "daily-briefing"
    assert captured["payload"]["result_summary"] == "ok"
    assert captured["payload"]["error"] is None
    assert captured["payload"]["status"] == "completed"
    assert captured["payload"]["stop_reason"] == "completed"
    assert captured["payload"]["recovery_point_json"] == "{}"
    assert captured["payload"]["transcript_json"] == '[{"role": "system", "content": "system prompt"}, {"role": "user", "content": "执行 daily briefing"}, {"role": "assistant", "content": "ok"}]'
    assert captured["payload"]["resume_context_json"] == '{"skill": "daily-briefing", "prompt": "执行 daily briefing", "dry_run": false, "daily_batch_index": null}'
    assert captured["payload"]["round_count"] == 1
    assert captured["payload"]["tool_call_count"] == 1
    assert captured["payload"]["current_phase"] == "default"


def test_run_skill_with_trace_records_incomplete_recovery_point():
    captured = {}

    cli_runtime.run_skill_with_trace(
        _runtime_args(prompt="执行 daily briefing"),
        skill="daily-briefing",
        config={"llm": {"model": "qwen-test"}},
        trace_db="/tmp/fact.db",
        handlers={
            "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-incomplete",
            "execute_skill_command": lambda args, skill, run_id, config: {
                "final_text": "达到最大工具调用轮数，已终止。",
                "tool_calls": [{"tool": "get_articles"}],
                "token_input": 12,
                "token_output": 6,
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "recovery_point": {
                    "run_id": run_id,
                    "current_phase": "public_research",
                    "next_round": 3,
                    "tool_call_count": 1,
                    "phase_success_counts": {"public_research": 1},
                    "stop_reason": "max_rounds_exhausted",
                },
                "continuation_entrypoint": {
                    "run_id": run_id,
                    "current_phase": "public_research",
                    "resume_from_message_index": 3,
                    "pending_tool_call_ids": [],
                    "pending_tool_contracts": {},
                    "stop_reason": "max_rounds_exhausted",
                },
                "tool_state_snapshot": {},
                "transcript": [
                    {"role": "system", "content": "system prompt"},
                    {"role": "user", "content": "执行 daily briefing"},
                    {"role": "assistant", "content": "达到最大工具调用轮数，已终止。"},
                ],
                "round_count": 2,
                "current_phase": "public_research",
            },
            "handle_removed_entrypoint": lambda skill: None,
            "save_trace": lambda trace_db, payload: captured.update({"trace_db": trace_db, "payload": payload}),
            "now": lambda: datetime(2026, 3, 30, 23, 1, 0),
            "time": lambda: 100.0,
        },
    )

    assert captured["payload"]["status"] == "incomplete"
    assert captured["payload"]["stop_reason"] == "max_rounds_exhausted"
    assert captured["payload"]["recovery_point_json"] == '{"run_id": "run-incomplete", "current_phase": "public_research", "next_round": 3, "tool_call_count": 1, "phase_success_counts": {"public_research": 1}, "stop_reason": "max_rounds_exhausted"}'
    assert captured["payload"]["continuation_entrypoint_json"] == '{"run_id": "run-incomplete", "current_phase": "public_research", "resume_from_message_index": 3, "pending_tool_call_ids": [], "pending_tool_contracts": {}, "stop_reason": "max_rounds_exhausted"}'
    assert captured["payload"]["tool_state_snapshot_json"] == '{}'
    assert captured["payload"]["transcript_json"] == '[{"role": "system", "content": "system prompt"}, {"role": "user", "content": "执行 daily briefing"}, {"role": "assistant", "content": "达到最大工具调用轮数，已终止。"}]'
    assert captured["payload"]["resume_context_json"] == '{"skill": "daily-briefing", "prompt": "执行 daily briefing", "dry_run": false, "daily_batch_index": null}'
    assert captured["payload"]["round_count"] == 2
    assert captured["payload"]["tool_call_count"] == 1
    assert captured["payload"]["current_phase"] == "public_research"


def test_run_skill_with_trace_records_tool_state_snapshot_json():
    captured = {}

    cli_runtime.run_skill_with_trace(
        _runtime_args(prompt="执行 daily briefing"),
        skill="daily-briefing",
        config={"llm": {"model": "qwen-test"}},
        trace_db="/tmp/fact.db",
        handlers={
            "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-snapshot",
            "execute_skill_command": lambda args, skill, run_id, config: {
                "final_text": "达到最大工具调用轮数，已终止。",
                "tool_calls": [{"tool_call_id": "tool-1", "tool": "publish_briefing"}],
                "token_input": 12,
                "token_output": 6,
                "status": "incomplete",
                "stop_reason": "max_rounds_exhausted",
                "recovery_point": {"run_id": run_id},
                "continuation_entrypoint": {
                    "run_id": run_id,
                    "current_phase": "default",
                    "resume_from_message_index": 3,
                    "pending_tool_call_ids": ["tool-2"],
                    "pending_tool_contracts": {
                        "tool-2": {
                            "tool_name": "publish_briefing",
                            "kind": "write",
                            "continuation_mode": "snapshot_required",
                        }
                    },
                    "stop_reason": "max_rounds_exhausted",
                },
                "tool_state_snapshot": {
                    "version": 1,
                    "tool_calls": {
                        "tool-1": {
                            "tool_name": "publish_briefing",
                            "kind": "write",
                            "continuation_mode": "snapshot_required",
                            "args": {"payload": "hello"},
                            "result": "published:hello",
                            "error": None,
                            "round": 1,
                            "phase": "default",
                        }
                    },
                },
                "transcript": [],
                "round_count": 2,
                "current_phase": "default",
            },
            "handle_removed_entrypoint": lambda skill: None,
            "save_trace": lambda trace_db, payload: captured.update({"trace_db": trace_db, "payload": payload}),
            "now": lambda: datetime(2026, 3, 30, 23, 1, 0),
            "time": lambda: 100.0,
        },
    )

    assert captured["payload"]["tool_state_snapshot_json"] == '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "args": {"payload": "hello"}, "result": "published:hello", "error": null, "round": 1, "phase": "default"}}}'


def test_run_skill_with_trace_surfaces_removed_fallback_and_records_error():
    captured = {"trace": None}

    with pytest.raises(SystemExit, match="1"):
        cli_runtime.run_skill_with_trace(
            _runtime_args(),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-456",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(ValueError("boom")),
                "handle_removed_entrypoint": lambda skill: (_ for _ in ()).throw(SystemExit(1)),
                "save_trace": lambda trace_db, payload: captured.__setitem__("trace", payload),
                "now": lambda: datetime(2026, 3, 30, 23, 5, 0),
                "time": lambda: 200.0,
            },
        )

    assert captured["trace"]["error"] == "boom"
    assert captured["trace"]["result_summary"] == "agent flow failed; unified failure contract invoked"
    assert captured["trace"]["transcript_json"] == "[]"


def test_run_skill_with_trace_removed_fallback_no_longer_requires_legacy_runtime_path():
    captured = {"trace": None}

    with pytest.raises(SystemExit, match="1"):
        cli_runtime.run_skill_with_trace(
            _runtime_args(),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-removed-entrypoint",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(ValueError("boom")),
                "handle_removed_entrypoint": lambda skill: (_ for _ in ()).throw(SystemExit(1)),
                "save_trace": lambda trace_db, payload: captured.__setitem__("trace", payload),
                "now": lambda: datetime(2026, 3, 30, 23, 6, 0),
                "time": lambda: 210.0,
            },
        )

    assert captured["trace"]["error"] == "boom"
    assert captured["trace"]["result_summary"] == "agent flow failed; unified failure contract invoked"


def test_run_skill_with_trace_delegates_removed_entrypoint_failure_contract(monkeypatch):
    captured = {"trace": None, "failure_contract": None}

    monkeypatch.setattr(
        cli_runtime._operations,
        "build_removed_entrypoint_failure_contract",
        lambda skill, error: {
            "result_summary": "agent flow failed; route-only shell",
            "operator_message": f"[solo-agent] 路由壳失败，已转交唯一入口 contract: {error}",
            "handler_name": "handle_removed_entrypoint",
            "handler_args": (skill,),
        },
    )
    monkeypatch.setattr(
        cli_runtime._operations,
        "invoke_failure_contract",
        lambda handlers, failure_contract: captured.__setitem__("failure_contract", failure_contract) or (_ for _ in ()).throw(SystemExit(1)),
    )

    with pytest.raises(SystemExit, match="1"):
        cli_runtime.run_skill_with_trace(
            _runtime_args(),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-route-only-shell",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(ValueError("boom")),
                "save_trace": lambda trace_db, payload: captured.__setitem__("trace", payload),
                "now": lambda: datetime(2026, 3, 30, 23, 6, 30),
                "time": lambda: 215.0,
            },
        )

    assert captured["failure_contract"] == {
        "result_summary": "agent flow failed; route-only shell",
        "operator_message": "[solo-agent] 路由壳失败，已转交唯一入口 contract: boom",
        "handler_name": "handle_removed_entrypoint",
        "handler_args": ("daily-briefing",),
    }
    assert captured["trace"]["error"] == "boom"
    assert captured["trace"]["result_summary"] == "agent flow failed; route-only shell"


def test_run_skill_with_trace_delegates_runtime_failure_dispatch_contract(monkeypatch):
    captured = {"trace": None, "dispatch": None, "emitted": []}

    monkeypatch.setattr(
        cli_runtime._operations,
        "build_removed_entrypoint_failure_contract",
        lambda skill, error: {
            "result_summary": "agent flow failed; route-only shell",
            "operator_message": f"[solo-agent] 路由壳失败，已转交唯一入口 contract: {error}",
            "handler_name": "handle_removed_entrypoint",
            "handler_args": (skill,),
            "error_detail": error,
        },
    )
    monkeypatch.setattr(
        cli_runtime._operations,
        "dispatch_runtime_failure_contract",
        lambda *, handlers, failure_contract, emit: captured.__setitem__(
            "dispatch",
            {
                "handlers": handlers,
                "failure_contract": failure_contract,
                "emit": emit,
            },
        )
        or (_ for _ in ()).throw(SystemExit(1)),
    )

    with pytest.raises(SystemExit, match="1"):
        cli_runtime.run_skill_with_trace(
            _runtime_args(),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-dispatch-contract",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(ValueError("boom")),
                "save_trace": lambda trace_db, payload: captured.__setitem__("trace", payload),
                "emit": lambda message: captured["emitted"].append(message),
                "now": lambda: datetime(2026, 3, 30, 23, 6, 45),
                "time": lambda: 216.0,
            },
        )

    assert captured["dispatch"] is not None
    assert captured["dispatch"]["failure_contract"] == {
        "result_summary": "agent flow failed; route-only shell",
        "operator_message": "[solo-agent] 路由壳失败，已转交唯一入口 contract: boom",
        "handler_name": "handle_removed_entrypoint",
        "handler_args": ("daily-briefing",),
        "error_detail": "boom",
    }
    assert captured["dispatch"]["emit"] is not None
    assert captured["emitted"] == []
    assert captured["trace"]["error"] == "boom"
    assert captured["trace"]["result_summary"] == "agent flow failed; route-only shell"


def test_run_skill_with_trace_prefers_prebuilt_failure_contract_from_runtime_exception(monkeypatch):
    captured = {"trace": None, "failure_contract": None}

    monkeypatch.setattr(
        cli_runtime._operations,
        "invoke_failure_contract",
        lambda handlers, failure_contract: captured.__setitem__("failure_contract", failure_contract) or (_ for _ in ()).throw(SystemExit(1)),
    )

    with pytest.raises(SystemExit, match="1"):
        cli_runtime.run_skill_with_trace(
            _runtime_args(),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-failure-contract",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(
                    cli_runtime._operations.FailureContractError(
                        {
                            "failure_type": "agent_runtime_preflight",
                            "result_summary": "agent flow failed; unified failure contract invoked",
                            "operator_message": "[solo-agent] 新链路缺少运行前提：QWEN_API_KEY 未设置",
                            "handler_name": "handle_removed_entrypoint",
                            "handler_args": (skill,),
                            "error_detail": "QWEN_API_KEY 未设置",
                        }
                    )
                ),
                "save_trace": lambda trace_db, payload: captured.__setitem__("trace", payload),
                "now": lambda: datetime(2026, 3, 30, 23, 7, 0),
                "time": lambda: 220.0,
            },
        )

    assert captured["failure_contract"] == {
        "failure_type": "agent_runtime_preflight",
        "result_summary": "agent flow failed; unified failure contract invoked",
        "operator_message": "[solo-agent] 新链路缺少运行前提：QWEN_API_KEY 未设置",
        "handler_name": "handle_removed_entrypoint",
        "handler_args": ("daily-briefing",),
        "error_detail": "QWEN_API_KEY 未设置",
    }
    assert captured["trace"]["error"] == "QWEN_API_KEY 未设置"
    assert captured["trace"]["result_summary"] == "agent flow failed; unified failure contract invoked"



def test_run_skill_with_trace_reraises_when_no_fallback_enabled():
    captured = {}

    try:
        cli_runtime.run_skill_with_trace(
            _runtime_args(no_fallback=True),
            skill="daily-briefing",
            config={"llm": {"model": "qwen-test"}},
            trace_db="/tmp/fact.db",
            handlers={
                "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-789",
                "execute_skill_command": lambda args, skill, run_id, config: (_ for _ in ()).throw(ValueError("boom")),
                "handle_removed_entrypoint": lambda skill: None,
                "save_trace": lambda trace_db, payload: captured.update({"trace": payload}),
                "now": lambda: datetime(2026, 3, 30, 23, 10, 0),
                "time": lambda: 300.0,
            },
        )
    except ValueError as exc:
        assert str(exc) == "boom"
    else:
        raise AssertionError("expected ValueError")

    assert captured["trace"]["run_id"] == "run-789"
    assert captured["trace"]["error"] == "boom"
    assert captured["trace"]["status"] == "failed"
    assert captured["trace"]["stop_reason"] == "exception"
    assert captured["trace"]["continuation_entrypoint_json"] == "{}"
    assert captured["trace"]["tool_state_snapshot_json"] == "{}"
    assert captured["trace"]["transcript_json"] == "[]"
    assert captured["trace"]["resume_context_json"] == '{"skill": "daily-briefing", "prompt": null, "dry_run": false, "daily_batch_index": null}'


def test_run_skill_with_trace_marks_resume_restart_trigger_source():
    captured = {}

    cli_runtime.run_skill_with_trace(
        _runtime_args(
            prompt="继续跑简报",
            resume_source_run_id="run-incomplete",
            resume_mode="restart_from_entrypoint",
        ),
        skill="daily-briefing",
        config={"llm": {"model": "qwen-test"}},
        trace_db="/tmp/fact.db",
        handlers={
            "build_run_id": lambda skill, daily_shadow_serial_run, now: "run-resumed",
            "execute_skill_command": lambda args, skill, run_id, config: {
                "final_text": "ok",
                "tool_calls": [],
                "token_input": 2,
                "token_output": 1,
                "status": "completed",
                "stop_reason": "completed",
                "recovery_point": {},
                "round_count": 1,
                "current_phase": "default",
            },
            "handle_removed_entrypoint": lambda skill: None,
            "save_trace": lambda trace_db, payload: captured.update({"trace": payload}),
            "now": lambda: datetime(2026, 3, 30, 23, 15, 0),
            "time": lambda: 400.0,
        },
    )

    assert captured["trace"]["trigger_source"] == "cli-resume"
    assert captured["trace"]["continuation_entrypoint_json"] == "{}"
    assert captured["trace"]["tool_state_snapshot_json"] == "{}"
    assert captured["trace"]["transcript_json"] == "[]"
    assert captured["trace"]["resume_context_json"] == '{"skill": "daily-briefing", "prompt": "继续跑简报", "dry_run": false, "daily_batch_index": null, "resume_source_run_id": "run-incomplete", "resume_mode": "restart_from_entrypoint"}'
