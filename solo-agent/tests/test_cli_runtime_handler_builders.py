"""Focused tests for extracted direct runtime handler builders."""

from solo_agent.interfaces import cli_runtime_handler_builders


def test_build_agent_runtime_entrypoint_handlers_delegates_to_cli_agent_runtime(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_handler_builders.cli_agent_runtime,
        "build_agent_runtime_handlers",
        lambda **kwargs: captured.update({"kwargs": dict(kwargs)}) or {"built": "agent-handlers"},
    )

    result = cli_runtime_handler_builders.build_agent_runtime_entrypoint_handlers(
        load_skill="load-skill",
        load_profile="load-profile",
        render_profile_for_prompt="render-profile",
        BriefingRuntime="BriefingRuntime",
        LlmClient="LlmClient",
        Orchestrator="Orchestrator",
        build_agent_user_input="build-agent-user-input",
    )

    assert result == {"built": "agent-handlers"}
    assert captured["kwargs"] == {
        "load_skill": "load-skill",
        "load_profile": "load-profile",
        "render_profile_for_prompt": "render-profile",
        "BriefingRuntime": "BriefingRuntime",
        "LlmClient": "LlmClient",
        "Orchestrator": "Orchestrator",
        "build_agent_user_input": "build-agent-user-input",
    }


def test_build_shadow_serial_runtime_entrypoint_handlers_delegates_to_cli_agent_runtime(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_handler_builders.cli_agent_runtime,
        "build_shadow_serial_runtime_handlers",
        lambda **kwargs: captured.update({"kwargs": dict(kwargs)}) or {"built": "shadow-handlers"},
    )

    result = cli_runtime_handler_builders.build_shadow_serial_runtime_entrypoint_handlers(
        prepare_shadow_daily_plan="prepare-plan",
        execute_shadow_serial_batches="execute-batches",
        run_agent_flow="run-agent-flow",
        compose_shadow_serial_prompt="compose-prompt",
        save_trace="save-trace",
        get_daily_batch_run_audit="daily-batch-audit",
        get_daily_window_run_audit="daily-window-audit",
        get_cluster_run_audit="cluster-audit",
        get_soft_merge_run_audit="soft-merge-audit",
        get_soft_merge_judgement_run_audit="soft-merge-judgement-audit",
        build_daily_health_summary="build-health-summary",
        extract_scored_articles="extract-scored-articles",
        extract_handoff_summary="extract-handoff-summary",
        extract_preview_item_count="extract-preview-item-count",
        record_shadow_daily_serial_run="record-shadow-serial-run",
        build_shadow_parent_commit_plan="build-shadow-parent-commit-plan",
        record_shadow_daily_commit_run="record-shadow-daily-commit-run",
        apply_parent_side_effects="apply-parent-side-effects",
        publish_parent_side_effect="publish-parent-side-effect",
        readback_parent_side_effect="readback-parent-side-effect",
        settlement_parent_side_effect="settlement-parent-side-effect",
        archive_parent_side_effect="archive-parent-side-effect",
        parent_side_effect_readiness="parent-side-effect-readiness",
        render_shadow_serial_summary="render-shadow-serial-summary",
    )

    assert result == {"built": "shadow-handlers"}
    assert captured["kwargs"]["run_agent_flow"] == "run-agent-flow"
    assert captured["kwargs"]["render_shadow_serial_summary"] == "render-shadow-serial-summary"
    assert captured["kwargs"]["parent_side_effect_readiness"] == "parent-side-effect-readiness"


def test_build_trace_runtime_entrypoint_handlers_delegates_to_cli_agent_runtime(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        cli_runtime_handler_builders.cli_agent_runtime,
        "build_trace_runtime_handlers",
        lambda **kwargs: captured.update({"kwargs": dict(kwargs)}) or {"built": "trace-handlers"},
    )

    result = cli_runtime_handler_builders.build_trace_runtime_entrypoint_handlers(
        build_run_id="build-run-id",
        execute_skill_command="execute-skill-command",
        run_shadow_serial_daily="run-shadow-serial-daily",
        run_agent_flow="run-agent-flow",
        run_continuation_flow="run-continuation-flow",
        handle_removed_entrypoint="handle-removed-entrypoint",
        save_trace="save-trace",
        emit="emit",
        json_dumps="json-dumps",
        now="now",
        time="time",
    )

    assert result == {"built": "trace-handlers"}
    assert captured["kwargs"] == {
        "build_run_id": "build-run-id",
        "execute_skill_command": "execute-skill-command",
        "run_shadow_serial_daily": "run-shadow-serial-daily",
        "run_agent_flow": "run-agent-flow",
        "run_continuation_flow": "run-continuation-flow",
        "handle_removed_entrypoint": "handle-removed-entrypoint",
        "save_trace": "save-trace",
        "emit": "emit",
        "json_dumps": "json-dumps",
        "now": "now",
        "time": "time",
    }
