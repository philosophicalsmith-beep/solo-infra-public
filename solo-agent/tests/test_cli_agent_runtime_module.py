"""Compatibility checks for extracted CLI agent runtime wiring."""

from pathlib import Path

import pytest

from solo_agent.interfaces import cli_agent_runtime, cli
import solo_agent.interfaces.cli_runtime_entrypoints as cli_runtime_entrypoints
import solo_agent.interfaces.cli_operations as cli_operations


def test_cli_agent_runtime_source_marks_remaining_migrate_points():
    source_text = Path(cli_agent_runtime.__file__).read_text(encoding="utf-8")

    assert "# V4.5-DONE: consuming spine.quota_registry for shadow serial max_rounds defaults" in source_text
    assert "normalized skill contract" in source_text
    assert "target=skill.declaration" not in source_text


def test_cli_agent_runtime_module_wires_runtime_dependencies(tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test", "max_tokens": 4096, "temperature": 0.2},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "shadow_serial_max_rounds": 14, "token_budget": 9999},
    }

    result = cli_agent_runtime.run_agent_flow(
        "daily-briefing",
        None,
        "run-1",
        config,
        dry_run=True,
        daily_batch_index=2,
        precomputed_daily_plan={"batches": []},
        serial_handoff_history=[{"items": [{"title": "苹果英国年龄验证"}]}],
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["interests"],
                "tools_required": ["get_articles", "get_article_detail"],
                "tool_phases": [
                    {"name": "public_research", "tools": ["get_articles"]},
                    {"name": "private_synthesis", "tools": ["get_article_detail"]},
                ],
            },
            "load_profile": lambda *args, **kwargs: {"name": "interests"},
            "render_profile_for_prompt": lambda profile: "profile",
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
            "build_agent_user_input": lambda **kwargs: "prompt-text",
        },
    )

    assert result["final_text"] == "ok"
    assert captured["runtime"]["dry_run"] is True
    assert captured["runtime"]["daily_batch_index"] == 2
    assert captured["client"]["max_tokens"] == 4096
    assert captured["orchestrator"]["max_rounds"] == 14
    assert captured["orchestrator"]["token_budget"] == 9999
    assert captured["orchestrator"]["skill"]["tools_required"] == ["get_articles", "get_article_detail"]
    assert captured["orchestrator"]["skill"]["tool_phases"] == [
        {"name": "public_research", "tools": ["get_articles"]},
        {"name": "private_synthesis", "tools": ["get_article_detail"]},
    ]
    assert captured["user_input"] == "prompt-text"


def test_cli_agent_runtime_module_uses_profile_from_loaded_skill_contract(tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "token_budget": 9999},
    }

    result = cli_agent_runtime.run_agent_flow(
        "custom-skill",
        None,
        "run-custom-profile",
        config,
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["operator"],
                "tools_required": ["get_articles"],
            },
            "load_profile": lambda profile_name, profiles_dir: captured.update(
                {"load_profile_name": profile_name, "load_profile_dir": profiles_dir}
            ) or {"name": profile_name},
            "render_profile_for_prompt": lambda profile: f"profile:{profile['name']}",
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
            "build_agent_user_input": lambda **kwargs: "prompt-text",
        },
    )

    assert result["final_text"] == "ok"
    assert captured["load_profile_name"] == "operator"
    assert captured["load_profile_dir"] == "/tmp/profiles"
    assert captured["orchestrator"]["profile_text"] == "profile:operator"


def test_cli_agent_runtime_module_skips_profile_prompt_injection_for_subscription_scoped_skill(tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "token_budget": 9999},
    }

    result = cli_agent_runtime.run_agent_flow(
        "daily-briefing",
        None,
        "run-subscription-scope",
        config,
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["interests"],
                "prompt_profile_mode": "subscription_scope",
                "tools_required": ["get_articles"],
            },
            "load_profile": lambda *args, **kwargs: pytest.fail("subscription_scope skill should not load prompt profile"),
            "render_profile_for_prompt": lambda profile: pytest.fail("subscription_scope skill should not render prompt profile"),
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
            "build_agent_user_input": lambda **kwargs: "prompt-text",
        },
    )

    assert result["final_text"] == "ok"
    assert captured["orchestrator"]["profile_text"] == ""


def test_cli_delegates_run_agent_flow_to_module(monkeypatch, tmp_path):
    captured = {}

    def fake_run_agent_flow(skill_name, prompt, run_id, config, **kwargs):
        captured["skill_name"] = skill_name
        captured["prompt"] = prompt
        captured["run_id"] = run_id
        captured["config"] = config
        captured["kwargs"] = dict(kwargs)
        return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(cli_runtime_entrypoints.cli_agent_runtime, "run_agent_flow", fake_run_agent_flow)

    result = cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        "执行简报",
        "run-2",
        {
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
            "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
            "agent": {"max_rounds": 6},
        },
        dry_run=True,
        daily_batch_index=3,
    )

    assert result["final_text"] == "ok"
    assert captured["skill_name"] == "daily-briefing"
    assert captured["prompt"] == "执行简报"
    assert captured["run_id"] == "run-2"
    assert captured["kwargs"]["dry_run"] is True
    assert captured["kwargs"]["daily_batch_index"] == 3
    assert callable(captured["kwargs"]["handlers"]["load_skill"])
    assert callable(captured["kwargs"]["handlers"]["build_agent_user_input"])


def test_cli_builds_agent_runtime_handlers_via_module(monkeypatch, tmp_path):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_agent_runtime,
        "build_agent_runtime_handlers",
        lambda **kwargs: captured.update({"handler_builder_kwargs": dict(kwargs)}) or {"built": "agent-handlers"},
        raising=False,
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_agent_runtime,
        "run_agent_flow",
        lambda skill_name, prompt, run_id, config, **kwargs: captured.update({
            "skill_name": skill_name,
            "prompt": prompt,
            "run_id": run_id,
            "config": config,
            "run_kwargs": dict(kwargs),
        }) or {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0},
    )

    cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        "执行简报",
        "run-2",
        {
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
            "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
            "agent": {"max_rounds": 6},
        },
        dry_run=True,
        daily_batch_index=3,
    )

    assert captured["run_kwargs"]["handlers"] == {"built": "agent-handlers"}
    assert callable(captured["handler_builder_kwargs"]["load_skill"])
    assert callable(captured["handler_builder_kwargs"]["build_agent_user_input"])


def test_cli_agent_runtime_module_wires_continuation_dependencies(tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def resume(self, *, transcript, recovery_point, continuation_entrypoint):
            captured["resume"] = {
                "transcript": transcript,
                "recovery_point": recovery_point,
                "continuation_entrypoint": continuation_entrypoint,
            }
            return {"final_text": "continued", "tool_calls": [], "token_input": 0, "token_output": 0}

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test", "max_tokens": 4096, "temperature": 0.2},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "token_budget": 9999},
    }

    result = cli_agent_runtime.run_continuation_flow(
        "daily-briefing",
        "继续跑简报",
        "run-continued",
        config,
        resume_transcript=[{"role": "system", "content": "system prompt"}],
        resume_recovery_point={"current_phase": "default"},
        resume_continuation_entrypoint={"resume_from_message_index": 1},
        resume_tool_state_snapshot={},
        dry_run=True,
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["interests"],
                "tools_required": ["get_articles"],
            },
            "load_profile": lambda *args, **kwargs: {"name": "interests"},
            "render_profile_for_prompt": lambda profile: "profile",
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
        },
    )

    assert result["final_text"] == "continued"
    assert captured["runtime"]["dry_run"] is True
    assert captured["client"]["max_tokens"] == 4096
    assert captured["orchestrator"]["token_budget"] == 9999
    assert captured["resume"] == {
        "transcript": [{"role": "system", "content": "system prompt"}],
        "recovery_point": {"current_phase": "default"},
        "continuation_entrypoint": {"resume_from_message_index": 1},
    }


def test_cli_agent_runtime_module_raises_failure_contract_when_api_key_missing(tmp_path):
    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "", "base_url": "http://llm.local", "model": "qwen-test"},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "token_budget": 9999},
    }

    with pytest.raises(cli_operations.FailureContractError) as exc_info:
        cli_agent_runtime.run_agent_flow(
            "daily-briefing",
            None,
            "run-missing-key",
            config,
            handlers={},
        )

    assert exc_info.value.failure_contract == {
        "failure_type": "agent_runtime_preflight",
        "result_summary": "agent flow failed; unified failure contract invoked",
        "operator_message": "[solo-agent] 新链路缺少运行前提：QWEN_API_KEY 未设置，无法运行新 agent 链路",
        "error_detail": "QWEN_API_KEY 未设置，无法运行新 agent 链路",
    }


def test_cli_agent_runtime_module_raises_failure_contract_for_non_replay_safe_continuation(tmp_path):
    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "token_budget": 9999},
    }

    with pytest.raises(cli_operations.FailureContractError) as exc_info:
        cli_agent_runtime.run_continuation_flow(
            "daily-briefing",
            "继续跑简报",
            "run-blocked-continuation",
            config,
            resume_transcript=[{"role": "system", "content": "system prompt"}],
            resume_recovery_point={"current_phase": "default"},
            resume_continuation_entrypoint={
                "resume_from_message_index": 1,
                "pending_tool_contracts": {
                    "tool-1": {
                        "tool_name": "publish_briefing",
                        "continuation_mode": "snapshot_required",
                    }
                },
            },
            resume_tool_state_snapshot={},
            handlers={},
        )

    assert exc_info.value.failure_contract == {
        "failure_type": "continuation_blocked",
        "result_summary": "agent flow failed; unified failure contract invoked",
        "operator_message": "[solo-agent] transcript continuation 当前不可执行：当前 continuation executor 仅支持 replay_safe tools，阻塞工具：publish_briefing",
        "error_detail": "当前 continuation executor 仅支持 replay_safe tools，阻塞工具：publish_briefing",
    }


def test_cli_agent_runtime_module_keeps_default_max_rounds_for_non_shadow_runs(tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test", "max_tokens": 4096, "temperature": 0.2},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "shadow_serial_max_rounds": 14, "token_budget": 9999},
    }

    cli_agent_runtime.run_agent_flow(
        "daily-briefing",
        None,
        "run-default",
        config,
        dry_run=True,
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["interests"],
                "tools_required": ["get_articles"],
            },
            "load_profile": lambda *args, **kwargs: {"name": "interests"},
            "render_profile_for_prompt": lambda profile: "profile",
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
            "build_agent_user_input": lambda **kwargs: "prompt-text",
        },
    )

    assert captured["runtime"]["precomputed_daily_plan"] is None
    assert captured["orchestrator"]["max_rounds"] == 6


def test_cli_agent_runtime_module_consumes_spine_quota_for_shadow_serial_rounds(monkeypatch, tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(
        cli_agent_runtime,
        "resolve_runtime_quota",
        lambda domain, **kwargs: captured.update({"quota_domain": domain, "quota_kwargs": dict(kwargs)}) or {
            "max_tool_calls": 12,
        },
    )

    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test", "max_tokens": 4096, "temperature": 0.2},
        "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
        "agent": {"max_rounds": 6, "shadow_serial_max_rounds": 14, "token_budget": 9999},
    }

    cli_agent_runtime.run_agent_flow(
        "daily-briefing",
        None,
        "run-shadow-quota",
        config,
        dry_run=True,
        precomputed_daily_plan={"batches": []},
        handlers={
            "load_skill": lambda *args, **kwargs: {
                "profiles_required": ["interests"],
                "tools_required": ["get_articles"],
            },
            "load_profile": lambda *args, **kwargs: {"name": "interests"},
            "render_profile_for_prompt": lambda profile: "profile",
            "BriefingRuntime": FakeRuntime,
            "LlmClient": FakeClient,
            "Orchestrator": FakeOrchestrator,
            "build_agent_user_input": lambda **kwargs: "prompt-text",
        },
    )

    assert captured["orchestrator"]["max_rounds"] == 12
    assert captured["quota_domain"] == "daily_briefing_dry_run"
    assert captured["quota_kwargs"] == {
        "runtime_config": config,
        "aliases": ("cli_shadow_serial",),
        "required_keys": ("max_tool_calls",),
    }


def test_cli_delegates_run_continuation_flow_to_module(monkeypatch, tmp_path):
    captured = {}

    def fake_run_continuation_flow(skill_name, prompt, run_id, config, **kwargs):
        captured["skill_name"] = skill_name
        captured["prompt"] = prompt
        captured["run_id"] = run_id
        captured["config"] = config
        captured["kwargs"] = dict(kwargs)
        return {"final_text": "continued", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(cli_runtime_entrypoints.cli_agent_runtime, "run_continuation_flow", fake_run_continuation_flow)

    result = cli_runtime_entrypoints.run_continuation_flow(
        "daily-briefing",
        "继续跑简报",
        "run-3",
        {
            "state": {"fact_db": str(tmp_path / "fact.db")},
            "llm": {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"},
            "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"},
            "agent": {"max_rounds": 6},
        },
        dry_run=True,
        resume_transcript=[{"role": "system", "content": "system prompt"}],
        resume_recovery_point={"current_phase": "default"},
        resume_continuation_entrypoint={"resume_from_message_index": 1},
        resume_tool_state_snapshot={},
    )

    assert result["final_text"] == "continued"
    assert captured["skill_name"] == "daily-briefing"
    assert captured["prompt"] == "继续跑简报"
    assert captured["run_id"] == "run-3"
    assert captured["kwargs"]["dry_run"] is True
    assert captured["kwargs"]["resume_transcript"] == [{"role": "system", "content": "system prompt"}]


def test_cli_builds_shadow_serial_runtime_handlers_via_module(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli._agent_runtime,
        "build_shadow_serial_runtime_handlers",
        lambda **kwargs: captured.update({"handler_builder_kwargs": dict(kwargs)}) or {"built": "shadow-handlers"},
        raising=False,
    )
    monkeypatch.setattr(
        cli.cli_shadow_serial_runtime,
        "run_shadow_serial_daily",
        lambda **kwargs: captured.update({"shadow_kwargs": dict(kwargs)}) or {"status": "ok"},
    )

    result = cli_runtime_entrypoints.run_shadow_serial_daily(
        "执行简报",
        "parent-run-1",
        {"state": {"fact_db": "/tmp/fact.db"}},
        requested_batch_count=3,
        max_cumulative_tokens=123,
        apply_parent_publish=True,
    )

    assert result == {"status": "ok"}
    assert captured["shadow_kwargs"]["handlers"] == {"built": "shadow-handlers"}
    assert callable(captured["handler_builder_kwargs"]["prepare_shadow_daily_plan"])
    assert callable(captured["handler_builder_kwargs"]["render_shadow_serial_summary"])


def test_cli_main_delegates_bootstrap_to_module(monkeypatch):
    captured = {}

    monkeypatch.setattr(cli, "_build_parser", lambda: type("FakeParser", (), {"parse_args": lambda self: "parsed-args"})())
    monkeypatch.setattr(
        cli._agent_runtime,
        "run_cli_main",
        lambda args, handlers: captured.update({"args": args, "handlers": dict(handlers)}),
        raising=False,
    )

    cli.main()

    assert captured["args"] == "parsed-args"
    assert callable(captured["handlers"]["load_runtime_config"])
    assert callable(captured["handlers"]["build_trace_runtime_handlers"])
    assert callable(captured["handlers"]["maybe_handle_cli_command"])


def test_cli_main_trace_builder_omits_legacy_removed_entrypoint_alias(monkeypatch):
    captured = {}

    monkeypatch.setattr(cli, "_build_parser", lambda: type("FakeParser", (), {"parse_args": lambda self: "parsed-args"})())
    monkeypatch.setattr(
        cli._agent_runtime,
        "run_cli_main",
        lambda args, handlers: captured.update({"trace_builder": handlers["build_trace_runtime_handlers"]}),
        raising=False,
    )
    monkeypatch.setattr(
        cli._agent_runtime,
        "build_trace_runtime_handlers",
        lambda **kwargs: captured.update({"trace_builder_kwargs": dict(kwargs)}) or {"trace": "handlers"},
        raising=False,
    )

    cli.main()
    captured["trace_builder"]()

    assert callable(captured["trace_builder_kwargs"]["handle_removed_entrypoint"])
    assert "run_legacy_briefing" not in captured["trace_builder_kwargs"]


def test_cli_agent_runtime_module_runs_main_bootstrap_flow():
    captured = {"order": []}

    result = cli_agent_runtime.run_cli_main(
        "parsed-args",
        handlers={
            "load_runtime_config": lambda: {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"model": "qwen-test"}},
            "apply_runtime_cli_overrides": lambda config, args: captured["order"].append("apply_runtime_cli_overrides") or (config | {"override_applied": True}),
            "init_fact_tables": lambda trace_db: captured["order"].append(("init_fact_tables", trace_db)),
            "init_trace_db": lambda trace_db: captured["order"].append(("init_trace_db", trace_db)),
            "maybe_build_resume_execution_args": lambda args, fact_db_path, handlers: captured["order"].append(("maybe_build_resume_execution_args", fact_db_path)) or args,
            "list_incomplete_runs": lambda fact_db_path, limit=10: [],
            "validate_execution_args": lambda args, skill=None: captured["order"].append(("validate_execution_args", skill)),
            "emit": lambda message: captured.setdefault("emitted", []).append(message),
            "json_dumps": lambda payload: f"json:{payload}",
            "maybe_handle_cli_command": lambda args, fact_db_path, runtime_config: captured["order"].append(("maybe_handle_cli_command", fact_db_path, runtime_config["override_applied"])) or None,
            "resolve_skill": lambda args, matcher: captured["order"].append("resolve_skill") or "daily-briefing",
            "match_skill_from_prompt": lambda prompt: "daily-briefing",
            "build_trace_runtime_handlers": lambda: captured["order"].append("build_trace_runtime_handlers") or {"trace": "handlers"},
            "run_skill_with_trace": lambda args, skill, config, trace_db, handlers: captured.update({
                "run_skill_with_trace": {
                    "args": args,
                    "skill": skill,
                    "config": config,
                    "trace_db": trace_db,
                    "handlers": handlers,
                }
            }) or {"run_id": "run-1"},
        },
    )

    assert result == {"run_id": "run-1"}
    assert captured["run_skill_with_trace"]["skill"] == "daily-briefing"
    assert captured["run_skill_with_trace"]["trace_db"] == "/tmp/fact.db"
    assert captured["run_skill_with_trace"]["handlers"] == {"trace": "handlers"}
    assert captured["order"] == [
        "apply_runtime_cli_overrides",
        ("init_fact_tables", "/tmp/fact.db"),
        ("init_trace_db", "/tmp/fact.db"),
        ("maybe_build_resume_execution_args", "/tmp/fact.db"),
        ("maybe_handle_cli_command", "/tmp/fact.db", True),
        "resolve_skill",
        ("validate_execution_args", "daily-briefing"),
        "build_trace_runtime_handlers",
    ]


def test_cli_agent_runtime_module_short_circuits_on_cli_command_result():
    captured = {"order": []}

    result = cli_agent_runtime.run_cli_main(
        "parsed-args",
        handlers={
            "load_runtime_config": lambda: {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"model": "qwen-test"}},
            "apply_runtime_cli_overrides": lambda config, args: captured["order"].append("apply_runtime_cli_overrides") or config,
            "init_fact_tables": lambda trace_db: captured["order"].append(("init_fact_tables", trace_db)),
            "init_trace_db": lambda trace_db: captured["order"].append(("init_trace_db", trace_db)),
            "maybe_build_resume_execution_args": lambda args, fact_db_path, handlers: captured["order"].append(("maybe_build_resume_execution_args", fact_db_path)) or args,
            "list_incomplete_runs": lambda fact_db_path, limit=10: [],
            "validate_execution_args": lambda args, skill=None: captured["order"].append(("validate_execution_args", skill)),
            "emit": lambda message: captured.setdefault("emitted", []).append(message),
            "json_dumps": lambda payload: "json:{\"status\": \"handled\"}",
            "maybe_handle_cli_command": lambda args, fact_db_path, runtime_config: captured["order"].append(("maybe_handle_cli_command", fact_db_path)) or {"status": "handled"},
            "resolve_skill": lambda args, matcher: captured["order"].append("resolve_skill") or "daily-briefing",
            "match_skill_from_prompt": lambda prompt: "daily-briefing",
            "build_trace_runtime_handlers": lambda: captured["order"].append("build_trace_runtime_handlers") or {"trace": "handlers"},
            "run_skill_with_trace": lambda args, skill, config, trace_db, handlers: captured.update({"run_called": True}) or {"run_id": "run-1"},
        },
    )

    assert result == {"status": "handled"}
    assert captured.get("run_called") is None
    assert captured["emitted"] == ['json:{"status": "handled"}']
    assert captured["order"] == [
        "apply_runtime_cli_overrides",
        ("init_fact_tables", "/tmp/fact.db"),
        ("init_trace_db", "/tmp/fact.db"),
        ("maybe_build_resume_execution_args", "/tmp/fact.db"),
        ("maybe_handle_cli_command", "/tmp/fact.db"),
    ]
