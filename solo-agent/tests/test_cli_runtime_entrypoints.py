"""Thin-wrapper checks for direct runtime entrypoints."""

from solo_agent.interfaces import cli_runtime_entrypoints


def test_parent_side_effect_forwarders_delegate_without_local_decision(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_shadow_parent,
        "maybe_apply_parent_publish",
        lambda **kwargs: captured.update({"publish": kwargs}) or {"status": "publish-ok"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_shadow_parent,
        "maybe_apply_parent_readback",
        lambda **kwargs: captured.update({"readback": kwargs}) or {"status": "readback-ok"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_shadow_parent,
        "maybe_apply_parent_settlement",
        lambda **kwargs: captured.update({"settlement": kwargs}) or {"status": "settlement-ok"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_shadow_parent,
        "maybe_apply_parent_archive",
        lambda **kwargs: captured.update({"archive": kwargs}) or {"status": "archive-ok"},
    )

    publish_result = cli_runtime_entrypoints._maybe_apply_parent_publish(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run",
        commit_plan={"id": 1},
        config={"x": 1},
        apply_parent_publish=True,
    )
    readback_result = cli_runtime_entrypoints._maybe_apply_parent_readback(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run",
        commit_plan={"id": 1},
        config={"x": 1},
        apply_parent_readback=True,
        parent_publish_result={"status": "publish-ok"},
    )
    settlement_result = cli_runtime_entrypoints._maybe_apply_parent_settlement(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run",
        commit_plan={"id": 1},
        child_batches=[{"batch": 1}],
        apply_parent_settlement=True,
        parent_publish_result={"status": "publish-ok"},
        parent_readback_result={"status": "readback-ok"},
    )
    archive_result = cli_runtime_entrypoints._maybe_apply_parent_archive(
        fact_db_path="/tmp/fact.db",
        parent_run_id="parent-run",
        commit_plan={"id": 1},
        config={"x": 1},
        apply_parent_archive=True,
        parent_publish_result={"status": "publish-ok"},
        parent_readback_result={"status": "readback-ok"},
        parent_settlement_result={"status": "settlement-ok"},
    )

    assert publish_result == {"status": "publish-ok"}
    assert readback_result == {"status": "readback-ok"}
    assert settlement_result == {"status": "settlement-ok"}
    assert archive_result == {"status": "archive-ok"}
    assert captured["publish"]["apply_parent_publish"] is True
    assert captured["readback"]["parent_publish_result"] == {"status": "publish-ok"}
    assert captured["settlement"]["child_batches"] == [{"batch": 1}]
    assert captured["archive"]["parent_settlement_result"] == {"status": "settlement-ok"}


def test_runtime_entrypoint_run_flows_delegate_to_cli_agent_runtime(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_agent_runtime,
        "run_agent_flow",
        lambda *args, **kwargs: captured.update({"agent": {"args": args, "kwargs": kwargs}}) or {"status": "agent-ok"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_agent_runtime,
        "run_continuation_flow",
        lambda *args, **kwargs: captured.update({"continuation": {"args": args, "kwargs": kwargs}}) or {"status": "continuation-ok"},
    )

    agent_result = cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        "执行简报",
        "run-1",
        {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"api_key": "key"}, "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"}, "agent": {"max_rounds": 5}},
        dry_run=True,
    )
    continuation_result = cli_runtime_entrypoints.run_continuation_flow(
        "daily-briefing",
        "继续执行",
        "run-2",
        {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"api_key": "key"}, "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"}, "agent": {"max_rounds": 5}},
        dry_run=True,
        resume_transcript=[{"role": "system", "content": "system"}],
        resume_recovery_point={"current_phase": "default"},
        resume_continuation_entrypoint={"resume_from_message_index": 1},
        resume_tool_state_snapshot={},
    )

    assert agent_result == {"status": "agent-ok"}
    assert continuation_result == {"status": "continuation-ok"}
    assert captured["agent"]["args"][:4] == (
        "daily-briefing",
        "执行简报",
        "run-1",
        {"state": {"fact_db": "/tmp/fact.db"}, "llm": {"api_key": "key"}, "paths": {"skills": "/tmp/skills", "profiles": "/tmp/profiles"}, "agent": {"max_rounds": 5}},
    )
    assert captured["continuation"]["kwargs"]["resume_continuation_entrypoint"] == {"resume_from_message_index": 1}


def test_runtime_entrypoint_run_flows_build_handlers_via_builder_module(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_runtime_handler_builders,
        "build_agent_runtime_entrypoint_handlers",
        lambda **kwargs: captured.update({"builder_kwargs": dict(kwargs)}) or {"built": "agent-handlers"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_agent_runtime,
        "run_agent_flow",
        lambda *args, **kwargs: captured.update({"run_kwargs": dict(kwargs)}) or {"status": "agent-ok"},
    )

    result = cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        "执行简报",
        "run-1",
        {"state": {"fact_db": "/tmp/fact.db"}},
    )

    assert result == {"status": "agent-ok"}
    assert captured["run_kwargs"]["handlers"] == {"built": "agent-handlers"}
    assert callable(captured["builder_kwargs"]["load_skill"])
    assert callable(captured["builder_kwargs"]["build_agent_user_input"])


def test_runtime_entrypoint_shadow_serial_builds_handlers_via_builder_module(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_runtime_handler_builders,
        "build_shadow_serial_runtime_entrypoint_handlers",
        lambda **kwargs: captured.update({"builder_kwargs": dict(kwargs)}) or {"built": "shadow-handlers"},
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints.cli_shadow_serial_runtime,
        "run_shadow_serial_daily",
        lambda **kwargs: captured.update({"shadow_kwargs": dict(kwargs)}) or {"status": "shadow-ok"},
    )

    result = cli_runtime_entrypoints.run_shadow_serial_daily(
        "执行简报",
        "parent-run-1",
        {"state": {"fact_db": "/tmp/fact.db"}},
        requested_batch_count=2,
    )

    assert result == {"status": "shadow-ok"}
    assert captured["shadow_kwargs"]["handlers"] == {"built": "shadow-handlers"}
    assert callable(captured["builder_kwargs"]["prepare_shadow_daily_plan"])
    assert callable(captured["builder_kwargs"]["publish_parent_side_effect"])
