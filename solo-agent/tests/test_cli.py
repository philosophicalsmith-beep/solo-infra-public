"""CLI integration tests."""

import inspect

import pytest

import solo_agent.interfaces.cli as cli
import solo_agent.interfaces.cli_runtime_entrypoints as cli_runtime_entrypoints


def _config(tmp_path):
    return {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "llm": {"model": "qwen-test", "api_key": "key", "base_url": "http://llm.local"},
        "paths": {"legacy_runtime": "/tmp/legacy", "skills": "/tmp", "profiles": "/tmp"},
        "agent": {"max_rounds": 10},
        "prefilter": {"fetch_limit": 1000, "skip_already_pushed": True, "max_articles": 50, "dedup_title_threshold": 0.8},
        "daily_commit": {
            "max_publish_events": 10,
            "max_readback_articles": 15,
            "max_archive_exports": 10,
            "parent_archive_staging_dir": str(tmp_path / "parent-staging"),
            "parent_archive_receipts_dir": str(tmp_path / "parent-staging" / "receipts"),
        },
        "freshrss": {"url": "", "user": "", "api_password": ""},
        "telegram": {"bot_token": "", "chat_id": ""},
    }


def test_cli_surfaces_removed_legacy_fallback_and_records_trace(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli_runtime_entrypoints, "run_agent_flow", lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("boom")))
    monkeypatch.setattr(cli_runtime_entrypoints, "save_trace", lambda db_path, payload: saved.__setitem__("trace", payload))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--skill", "daily-briefing"])

    with pytest.raises(SystemExit, match="1"):
        cli.main()

    assert saved["trace"]["skill"] == "daily-briefing"
    assert saved["trace"]["error"] == "boom"
    assert saved["trace"]["result_summary"] == "agent flow failed; unified failure contract invoked"


def test_handle_removed_briefing_entrypoint_delegates_to_shared_presentation_formatter(monkeypatch, capsys):
    captured = {}

    monkeypatch.setattr(
        cli._operations,
        "format_removed_entrypoint_presentation",
        lambda payload: captured.__setitem__("payload", payload) or "shared removed-entrypoint presentation",
    )

    with pytest.raises(SystemExit, match="1"):
        cli._handle_removed_briefing_entrypoint(
            "urgent-scan",
            presentation_payload={
                "entrypoint_removed_message": "[solo-agent] removed",
                "replacement_command": "scripts/run_solo_agent_skill.sh urgent-scan",
                "operator_dry_run_command": "scripts/run_control_plane_smoke.sh --profile daily-serial-dry-run --no-strict",
            },
        )

    captured_output = capsys.readouterr()
    assert captured["payload"] == {
        "entrypoint_removed_message": "[solo-agent] removed",
        "replacement_command": "scripts/run_solo_agent_skill.sh urgent-scan",
        "operator_dry_run_command": "scripts/run_control_plane_smoke.sh --profile daily-serial-dry-run --no-strict",
    }
    assert "shared removed-entrypoint presentation" in captured_output.out


def test_match_skill_from_prompt_no_longer_routes_to_retired_urgent_scan():
    assert cli._match_skill_from_prompt("有什么紧急情况") is None


def test_run_legacy_briefing_symbol_is_removed_after_control_plane_detachment():
    assert hasattr(cli, "_run_legacy_briefing") is False


def test_runtime_compat_symbol_retirement_map_classifies_surviving_cli_shims():
    retirement = cli._RUNTIME_COMPAT_SYMBOL_RETIREMENT

    assert set(retirement["stable_shims"]) == {"_maybe_handle_cli_command"}
    assert set(retirement["test_seams"]) == {"_handle_removed_briefing_entrypoint"}
    assert retirement["stable_shims"]["_maybe_handle_cli_command"]["consumers"] == (
        "cli_agent_runtime.run_cli_main",
        "focused_cli_dispatch_tests",
    )
    assert retirement["test_seams"]["_handle_removed_briefing_entrypoint"]["consumers"] == (
        "focused_cli_tests",
    )
    assert "_run_legacy_briefing" in retirement["retired_residues"]
    assert "_run_agent_flow" in retirement["retired_residues"]
    assert "_run_continuation_flow" in retirement["retired_residues"]
    assert "_run_shadow_serial_daily" in retirement["retired_residues"]


def test_cli_wrapper_symbols_are_removed_after_final_freeze_closeout():
    assert hasattr(cli, "_run_agent_flow") is False
    assert hasattr(cli, "_run_continuation_flow") is False
    assert hasattr(cli, "_run_shadow_serial_daily") is False


def test_cli_no_fallback_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli_runtime_entrypoints, "run_agent_flow", lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("boom")))
    monkeypatch.setattr(cli_runtime_entrypoints, "save_trace", lambda db_path, payload: None)
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--skill", "daily-briefing", "--no-fallback"])

    try:
        cli.main()
    except ValueError as exc:
        assert str(exc) == "boom"
    else:
        raise AssertionError("expected ValueError")


def test_cli_can_replay_archive_failures(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path) | {"archival": {"staging_dir": "/tmp/staging"}})
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli,
        "_replay_archive_failures",
        lambda fact_db_path, staging_dir, run_id=None: {
            "status": "replayed",
            "run_id": run_id or "",
            "failed_count": 1,
            "replayed_count": 1,
            "exported_count": 1,
            "skipped_count": 0,
        },
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--replay-archive-failures", "--run-id", "run-9"])

    cli.main()

    captured = capsys.readouterr()
    assert '"status": "replayed"' in captured.out
    assert '"run_id": "run-9"' in captured.out


def test_cli_can_show_incomplete_trace_audit(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli,
        "_incomplete_trace_audit",
        lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "single_run" if run_id else "recent_runs",
            "run_id": run_id or "",
            "run": {"run_id": run_id, "status": "incomplete"} if run_id else None,
            "runs": [] if run_id else [{"run_id": "run-incomplete-1", "status": "incomplete"}],
        },
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--incomplete-trace-audit", "--run-id", "run-incomplete-1"])

    cli.main()

    captured = capsys.readouterr()
    assert '"status": "ok"' in captured.out
    assert '"run_id": "run-incomplete-1"' in captured.out


def test_cli_help_hides_removed_v3_diagnostic_flags():
    help_text = cli._build_parser().format_help()

    assert "--legacy-cluster-v3-shadow" not in help_text
    assert "--legacy-cluster-v3-prelabel" not in help_text
    assert "--legacy-cluster-v3-prelabel-sync" not in help_text
    assert "--cluster-v3-shadow" not in help_text
    assert "--cluster-v3-prelabel" not in help_text
    assert "--cluster-v3-prelabel-sync" not in help_text
    assert "仅 legacy daily-briefing" in help_text
    assert "urgent-scan" not in help_text
    assert "info-hub" not in help_text


def test_cli_module_does_not_import_removed_v3_surface():
    source = inspect.getsource(cli)

    assert "cli_event_clustering_v3" not in source


def test_cli_can_resume_incomplete_trace_from_entrypoint(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli._operations,
        "maybe_build_resume_execution_args",
        lambda args, fact_db_path, handlers=None: type(args)(
            **(
                vars(args)
                | {
                    "resume_run": False,
                    "skill": "daily-briefing",
                    "prompt": "继续跑简报",
                    "dry_run": True,
                    "daily_shadow_serial_run": True,
                    "max_batches": 3,
                    "apply_parent_publish": True,
                    "resume_source_run_id": "run-incomplete-1",
                    "resume_mode": "restart_from_entrypoint",
                }
            )
        ),
    )
    monkeypatch.setattr(
        cli._runtime,
        "run_skill_with_trace",
        lambda args, skill, config, trace_db, handlers: captured.update(
            {
                "skill": skill,
                "prompt": args.prompt,
                "daily_shadow_serial_run": args.daily_shadow_serial_run,
                "resume_source_run_id": args.resume_source_run_id,
            }
        )
        or {"run_id": "run-resumed", "result": {"final_text": "ok"}, "error": None, "result_summary": "ok"},
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--resume-run", "--run-id", "run-incomplete-1"])

    cli.main()

    assert captured == {
        "skill": "daily-briefing",
        "prompt": "继续跑简报",
        "daily_shadow_serial_run": True,
        "resume_source_run_id": "run-incomplete-1",
    }


def test_cli_can_resume_incomplete_trace_from_transcript(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli._operations,
        "maybe_build_resume_execution_args",
        lambda args, fact_db_path, handlers=None: type(args)(
            **(
                vars(args)
                | {
                    "resume_run": False,
                    "skill": "daily-briefing",
                    "prompt": "继续跑简报",
                    "dry_run": True,
                    "daily_shadow_serial_run": False,
                    "resume_source_run_id": "run-incomplete-2",
                    "resume_mode": "continue_from_transcript",
                    "resume_transcript": [{"role": "system", "content": "system prompt"}],
                    "resume_recovery_point": {"current_phase": "default"},
                    "resume_continuation_entrypoint": {"resume_from_message_index": 1},
                    "resume_tool_state_snapshot": {},
                }
            )
        ),
    )
    monkeypatch.setattr(
        cli._runtime,
        "run_skill_with_trace",
        lambda args, skill, config, trace_db, handlers: captured.update(
            {
                "skill": skill,
                "prompt": args.prompt,
                "resume_mode": args.resume_mode,
                "resume_source_run_id": args.resume_source_run_id,
                "resume_transcript": args.resume_transcript,
            }
        )
        or {"run_id": "run-resumed", "result": {"final_text": "ok"}, "error": None, "result_summary": "ok"},
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--resume-run", "--run-id", "run-incomplete-2"])

    cli.main()

    assert captured == {
        "skill": "daily-briefing",
        "prompt": "继续跑简报",
        "resume_mode": "continue_from_transcript",
        "resume_source_run_id": "run-incomplete-2",
        "resume_transcript": [{"role": "system", "content": "system prompt"}],
    }


def test_cli_rejects_removed_parent_flags_at_parse_time(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--skill", "daily-briefing", "--dry-run", "--daily-shadow-serial-run", "--apply-parent-publish", "--apply-parent-settlement"],
    )

    try:
        cli.main()
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected SystemExit")


def test_cli_can_show_snapshot_backlog(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli,
        "_snapshot_backlog",
        lambda fact_db_path, since_hours=48, limit=10: {
            "status": "ok",
            "since_hours": since_hours,
            "limit": limit,
            "count": 1,
            "articles": [{"article_id": "a1"}],
        },
    )
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--snapshot-backlog", "--since-hours", "24", "--limit", "5"])

    cli.main()

    captured = capsys.readouterr()
    assert '"since_hours": 24' in captured.out
    assert '"count": 1' in captured.out


def test_cli_rejects_daily_batch_index_without_dry_run(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--skill", "daily-briefing", "--daily-batch-index", "2"])

    try:
        cli.main()
    except SystemExit as exc:
        assert "--daily-batch-index 仅允许配合 --dry-run 使用" in str(exc)
    else:
        raise AssertionError("expected SystemExit")


def test_cli_rejects_removed_daily_shadow_serial_flag_at_parse_time(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(cli.sys, "argv", ["solo-agent", "--skill", "daily-briefing", "--daily-shadow-serial-run"])

    try:
        cli.main()
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected SystemExit")


def test_cli_rejects_removed_parent_publish_flag_at_parse_time(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        ["solo-agent", "--skill", "daily-briefing", "--dry-run", "--apply-parent-publish"],
    )

    try:
        cli.main()
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected SystemExit")


def test_cli_rejects_removed_parent_readback_flag_at_parse_time(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_runtime_config", lambda: _config(tmp_path))
    monkeypatch.setattr(cli, "init_fact_tables", lambda db_path: None)
    monkeypatch.setattr(cli, "init_trace_db", lambda db_path: None)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "solo-agent",
            "--skill",
            "daily-briefing",
            "--dry-run",
            "--daily-shadow-serial-run",
            "--apply-parent-readback",
        ],
    )

    try:
        cli.main()
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected SystemExit")


def test_run_agent_flow_wires_llm_limits(monkeypatch, tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            class FakeRegistry:
                def list_for_llm(self):
                    return []

            return FakeRegistry()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(cli_runtime_entrypoints, "BriefingRuntime", FakeRuntime)
    monkeypatch.setattr(cli_runtime_entrypoints, "LlmClient", FakeClient)
    monkeypatch.setattr(cli_runtime_entrypoints, "Orchestrator", FakeOrchestrator)
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "load_skill",
        lambda *args, **kwargs: {"body": "skill", "profiles_required": ["interests"]},
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "load_profile", lambda *args, **kwargs: {"name": "interests"})
    monkeypatch.setattr(cli_runtime_entrypoints, "render_profile_for_prompt", lambda *args, **kwargs: "profile")

    config = _config(tmp_path)
    config["llm"]["max_tokens"] = 16384
    config["llm"]["temperature"] = 0.25
    config["agent"]["token_budget"] = 400000

    result = cli_runtime_entrypoints.run_agent_flow("daily-briefing", None, "run-1", config, dry_run=False, daily_batch_index=2)

    assert result["final_text"] == "ok"
    assert captured["runtime"]["daily_batch_index"] == 2
    assert captured["client"]["max_tokens"] == 16384
    assert captured["client"]["temperature"] == 0.25
    assert captured["orchestrator"]["token_budget"] == 400000


def test_run_agent_flow_adds_dry_run_guardrail_to_user_input(monkeypatch, tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            class FakeRegistry:
                def list_for_llm(self):
                    return []

            return FakeRegistry()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(cli_runtime_entrypoints, "BriefingRuntime", FakeRuntime)
    monkeypatch.setattr(cli_runtime_entrypoints, "LlmClient", FakeClient)
    monkeypatch.setattr(cli_runtime_entrypoints, "Orchestrator", FakeOrchestrator)
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "load_skill",
        lambda *args, **kwargs: {"body": "skill", "profiles_required": ["interests"]},
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "load_profile", lambda *args, **kwargs: {"name": "interests"})
    monkeypatch.setattr(cli_runtime_entrypoints, "render_profile_for_prompt", lambda *args, **kwargs: "profile")

    result = cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        None,
        "run-dry",
        _config(tmp_path),
        dry_run=True,
        daily_batch_index=2,
    )

    assert result["final_text"] == "ok"
    assert captured["runtime"]["dry_run"] is True
    assert "当前运行模式为 dry-run" in captured["user_input"]
    assert "shadow batch 2" in captured["user_input"]
    assert "严禁声称已发送 Telegram" in captured["user_input"]


def test_run_agent_flow_adds_serial_batch_hint_to_user_input(monkeypatch, tmp_path):
    captured = {}

    class FakeRuntime:
        def __init__(self, **kwargs):
            captured["runtime"] = kwargs

        def build_registry(self):
            class FakeRegistry:
                def list_for_llm(self):
                    return []

            return FakeRegistry()

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            captured["orchestrator"] = kwargs

        def run(self, user_input):
            captured["user_input"] = user_input
            return {"final_text": "ok", "tool_calls": [], "token_input": 0, "token_output": 0}

    monkeypatch.setattr(cli_runtime_entrypoints, "BriefingRuntime", FakeRuntime)
    monkeypatch.setattr(cli_runtime_entrypoints, "LlmClient", FakeClient)
    monkeypatch.setattr(cli_runtime_entrypoints, "Orchestrator", FakeOrchestrator)
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "load_skill",
        lambda *args, **kwargs: {"body": "skill", "profiles_required": ["interests"]},
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "load_profile", lambda *args, **kwargs: {"name": "interests"})
    monkeypatch.setattr(cli_runtime_entrypoints, "render_profile_for_prompt", lambda *args, **kwargs: "profile")

    result = cli_runtime_entrypoints.run_agent_flow(
        "daily-briefing",
        None,
        "run-serial-hint",
        _config(tmp_path),
        dry_run=True,
        daily_batch_index=2,
        precomputed_daily_plan={"batches": []},
        serial_handoff_history=[{"item_count": 1, "items": [{"title": "苹果英国年龄验证"}]}],
    )

    assert result["final_text"] == "ok"
    assert captured["runtime"]["serial_handoff_history"][0]["items"][0]["title"] == "苹果英国年龄验证"
    assert "通常无需再调用 get_event_clusters" in captured["user_input"]
    assert "按需调用 get_event_cluster_detail" in captured["user_input"]
    assert "严禁为遍历候选而批量展开事件成员" in captured["user_input"]
    assert "正文详情查看预算同样有限" in captured["user_input"]
    assert "你当前处理的是后续批次" in captured["user_input"]
    assert "默认不要调用 detail 工具" in captured["user_input"]


def test_run_shadow_serial_daily_records_child_batches(monkeypatch, tmp_path):
    saved_traces = []
    recorded = {}
    recorded_commit = {}
    seen_prompts = []

    plan_marker = {"plan": "shared"}

    def fake_run_agent_flow(
        skill_name,
        prompt,
        run_id,
        config,
        dry_run=False,
        daily_batch_index=None,
        precomputed_daily_plan=None,
        serial_handoff_history=None,
    ):
        assert skill_name == "daily-briefing"
        assert dry_run is True
        assert precomputed_daily_plan is plan_marker
        if daily_batch_index == 1:
            assert serial_handoff_history == []
        elif daily_batch_index == 2:
            assert serial_handoff_history and serial_handoff_history[0]["items"][0]["title"] == "苹果英国年龄验证"
        seen_prompts.append(prompt)
        return {
            "final_text": f"batch {daily_batch_index} done",
            "tool_calls": [
                {
                    "tool": "publish_briefing",
                    "args": {
                        "scored_articles_json": '{"articles":[{"title":"苹果英国年龄验证","summary":"iOS 新规落地","ai_category":"科技","folded_count":1}]}',
                    },
                    "result": '{"status":"dry_run","article_count":7}',
                }
            ],
            "token_input": 1000 * int(daily_batch_index or 0),
            "token_output": 100 * int(daily_batch_index or 0),
        }

    monkeypatch.setattr(cli_runtime_entrypoints, "run_agent_flow", fake_run_agent_flow)
    monkeypatch.setattr(cli_runtime_entrypoints, "prepare_shadow_daily_plan", lambda **kwargs: plan_marker)
    monkeypatch.setattr(cli_runtime_entrypoints, "save_trace", lambda db_path, payload: saved_traces.append(payload))
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "get_daily_batch_run_audit",
        lambda db_path, run_id: {
            "planned_batch_count": 4,
            "selected_batch_index": int(run_id.rsplit("-", 1)[-1]),
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "get_daily_window_run_audit",
        lambda db_path, run_id: {
            "window_event_count": 120,
            "candidate_event_count": 50,
            "selected_batch_index": int(run_id.rsplit("-", 1)[-1]),
            "alerted_outside_candidate_event_count": 0,
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "get_cluster_run_audit",
        lambda db_path, run_id: {
            "run_id": run_id,
            "skill": "daily-briefing",
            "latest_at": "2026-03-26 16:00:00",
            "cluster_count": 50,
            "member_count": 55,
            "duplicate_count": 2,
            "incremental_count": 3,
            "clusters": [{"event_id": "e1", "cluster_size": 1}],
        },
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "get_soft_merge_run_audit", lambda db_path, run_id: None)
    monkeypatch.setattr(cli_runtime_entrypoints, "get_soft_merge_judgement_run_audit", lambda db_path, run_id: None)
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "record_shadow_daily_serial_run",
        lambda db_path, parent_run_id, skill, summary, batches: recorded.update(
            {
                "parent_run_id": parent_run_id,
                "skill": skill,
                "summary": summary,
                "batches": batches,
            }
        ),
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "build_shadow_parent_commit_plan",
        lambda precomputed_daily_plan, batch_outputs, archival_config, child_batches=None, publish_config=None: {
            "summary": {
                "publish_limit": 10,
                "planned_batch_count": 3,
                "selected_batch_count": len(batch_outputs),
                "unprocessed_batch_count": 1,
                "processed_event_count": 100,
                "final_candidate_count": 3,
                "final_event_count": 2,
                "would_publish_count": 1,
                "publish_deferred_count": 1,
                "readback_ready": True,
                "readback_health_state": "watch",
                "archive_ready": True,
                "archive_health_state": "watch",
                "published_readback_article_count": 1,
                "deferred_readback_article_count": 1,
                "would_settle_event_count": 2,
                "would_readback_article_count": 2,
                "would_archive_count": 1,
                "published_archive_count": 1,
                "deferred_archive_count": 0,
                "batch_watch_count": 1,
                "batch_attention_count": 0,
                "batch_error_count": 0,
                "commit_ready": False,
                "health_state": "attention_required",
                "health_signals": ["incomplete_batch_coverage"],
                "readback_warnings": ["deferred_events_not_readback"],
                "archive_warnings": [],
                "failure_stage": "batch_coverage_gate",
                "commit_status": "planned",
            },
            "items": [
                {
                    "event_id": "event-apple",
                    "selected_rank": 1,
                    "source_batch_index": 1,
                    "representative_article_id": "a1",
                    "event_title": "苹果英国年龄验证",
                    "score": 90,
                    "ai_category": "科技",
                    "archive_decision": "archived",
                }
            ],
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "record_shadow_daily_commit_run",
        lambda db_path, parent_run_id, skill, summary, items: recorded_commit.update(
            {
                "parent_run_id": parent_run_id,
                "skill": skill,
                "summary": summary,
                "items": items,
            }
        ),
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "_maybe_apply_parent_publish",
        lambda **kwargs: {
            "status": "applied",
            "reason": "",
            "message": "已真实发送父级单条 Telegram；readback/archive 继续保持 shadow。",
            "delivery_mode": "telegram_only",
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "_maybe_apply_parent_readback",
        lambda **kwargs: {
            "status": "applied",
            "reason": "",
            "message": "已对 parent publish-selected 事件执行真实 readback；deferred 事件继续保持 shadow。",
            "delivery_mode": "published_events_only",
            "read_count": 1,
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "_parent_side_effect_readiness",
        lambda *args, **kwargs: {
            "status": "ok",
            "stage_blocked_by": "none",
            "blockers": [],
            "governance": {"controller_verdict": "continue_trial"},
            "stages": {
                "readback": {"health_state": "stable"},
                "settlement": {"health_state": "stable"},
                "archive": {"health_state": "stable"},
            },
        },
    )

    result = cli_runtime_entrypoints.run_shadow_serial_daily(
        prompt=None,
        parent_run_id="parent-run-serial",
        config=_config(tmp_path),
        requested_batch_count=2,
        max_cumulative_tokens=None,
        apply_parent_publish=True,
        apply_parent_readback=True,
    )

    assert "shadow 串行预演" in result["final_text"]
    assert "父级真实发布" in result["final_text"]
    assert "telegram_only" in result["final_text"]
    assert "父级真实 readback" in result["final_text"]
    assert "published_events_only" in result["final_text"]
    assert "archive_ready" in result["final_text"]
    assert len(saved_traces) == 2
    assert recorded["parent_run_id"] == "parent-run-serial"
    assert recorded["summary"]["executed_batch_count"] == 2
    assert recorded["summary"]["cumulative_token_input"] == 3000
    assert recorded["batches"][0]["preview_item_count"] == 7
    assert recorded["batches"][0]["handoff_item_count"] == 1
    assert recorded["batches"][1]["batch_index"] == 2
    assert recorded_commit["parent_run_id"] == "parent-run-serial"
    assert recorded_commit["summary"]["final_event_count"] == 2
    assert recorded_commit["summary"]["would_publish_count"] == 1
    assert recorded_commit["summary"]["readback_ready"] is True
    assert recorded_commit["summary"]["health_state"] == "attention_required"
    assert recorded_commit["summary"]["failure_stage"] == "batch_coverage_gate"
    assert recorded_commit["items"][0]["event_id"] == "event-apple"
    assert result["tool_calls"][-2]["tool"] == "parent_publish"
    assert result["tool_calls"][-2]["status"] == "applied"
    assert result["tool_calls"][-1]["tool"] == "parent_readback"
    assert result["tool_calls"][-1]["status"] == "applied"
    assert seen_prompts[1] is not None
    assert "前序批次交接摘要" in seen_prompts[1]
    assert "苹果英国年龄验证" in seen_prompts[1]


def test_maybe_apply_parent_publish_sends_telegram_only(monkeypatch, tmp_path):
    sent = {}
    recorded = {}
    monkeypatch.setattr(
        cli,
        "send_message",
        lambda bot_token, chat_id, message: sent.update(
            {"bot_token": bot_token, "chat_id": chat_id, "message": message}
        ),
    )
    monkeypatch.setattr(
        cli,
        "mark_shadow_daily_commit_publish_result",
        lambda db_path, parent_run_id, **kwargs: recorded.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli._maybe_apply_parent_publish(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {
                "publish_ready": True,
                "publish_preview_text": "高关注（1）\n- [90] 苹果英国年龄验证",
            },
            "published_articles": [{"id": "a1", "title": "苹果英国年龄验证"}],
        },
        config=_config(tmp_path) | {"telegram": {"bot_token": "bot", "chat_id": "chat"}},
        apply_parent_publish=True,
    )

    assert result is not None
    assert result["status"] == "applied"
    assert sent["bot_token"] == "bot"
    assert sent["chat_id"] == "chat"
    assert "苹果英国年龄验证" in sent["message"]
    assert recorded["parent_run_id"] == "parent-run-serial"
    assert recorded["applied"] is True
    assert recorded["delivery_mode"] == "telegram_only"
    assert recorded["commit_status"] == "published_telegram_only"


def test_maybe_apply_parent_readback_marks_published_selection_only(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(cli, "get_auth_token", lambda base_url, user, api_password: "token")
    def fake_mark_articles_as_read(base_url, token, article_ids):
        captured["read"] = list(article_ids)
        return len(article_ids)
    monkeypatch.setattr(
        cli,
        "mark_articles_as_read",
        fake_mark_articles_as_read,
    )
    monkeypatch.setattr(
        cli,
        "mark_shadow_daily_commit_readback_result",
        lambda db_path, parent_run_id, **kwargs: captured.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli._maybe_apply_parent_readback(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {
                "readback_ready": True,
            },
            "items": [
                {
                    "publish_selected": True,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a1", "a2"],
                },
                {
                    "publish_selected": False,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a3"],
                },
            ],
        },
        config=_config(tmp_path) | {"freshrss": {"url": "http://rss.local", "user": "u", "api_password": "p"}},
        apply_parent_readback=True,
        parent_publish_result={"status": "applied"},
    )

    assert result is not None
    assert result["status"] == "applied"
    assert captured["read"] == ["a1", "a2"]


def test_maybe_apply_parent_archive_exports_to_parent_staging(monkeypatch, tmp_path):
    exported = {}
    recorded = {}
    monkeypatch.setattr(
        cli,
        "export_archives",
        lambda run_id, records, staging_dir: [
            {
                "article_id": record["article_id"],
                "staging_path": f"{staging_dir}/inbox/{run_id}__{record['article_id']}.md",
                "status": "exported",
                "error_message": "",
            }
            for record in records
        ],
    )
    monkeypatch.setattr(
        cli,
        "record_archive_exports",
        lambda db_path, run_id, exports: exported.update(
            {"db_path": db_path, "run_id": run_id, "exports": exports}
        ),
    )
    monkeypatch.setattr(
        cli,
        "mark_shadow_daily_commit_archive_result",
        lambda db_path, parent_run_id, **kwargs: recorded.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli._maybe_apply_parent_archive(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {
                "archive_ready": True,
            },
            "published_archive_records": [
                {
                    "article_id": "a1",
                    "title": "苹果英国年龄验证",
                    "summary": "苹果开始校验年龄。",
                }
            ],
        },
        config=_config(tmp_path),
        apply_parent_archive=True,
        parent_publish_result={"status": "applied"},
        parent_readback_result={"status": "applied"},
        parent_settlement_result={"status": "applied"},
    )

    assert result is not None
    assert result["status"] == "applied"
    assert result["delivery_mode"] == "published_events_only_parent_staging"
    assert result["exported_count"] == 1
    assert result["staging_dir"] == str(tmp_path / "parent-staging")
    assert exported["run_id"] == "parent-run-serial"
    assert exported["exports"][0]["payload"]["article_id"] == "a1"
    assert recorded["applied"] is True
    assert recorded["delivery_mode"] == "published_events_only_parent_staging"
    assert recorded["commit_status"] == "archive_applied_shadow_kb_pending"


def test_run_shadow_serial_daily_applies_parent_archive(monkeypatch, tmp_path):
    seen_prompts = []
    saved_traces = []
    recorded = {}
    recorded_commit = {}
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "run_agent_flow",
        lambda skill_name, prompt, run_id, config, **kwargs: (
            seen_prompts.append(prompt),
            {
                "final_text": "batch complete",
                "tool_calls": [
                    {"tool": "publish_briefing", "args": {"scored_articles_json": '[{\"id\":\"a1\",\"title\":\"苹果英国年龄验证\"}]'}},
                ],
                "token_input": 1000,
                "token_output": 500,
            },
        )[1],
    )
    plan_marker = {"articles_by_id": {}, "batches": [{"batch_index": 1, "event_count": 50}]}
    monkeypatch.setattr(cli_runtime_entrypoints, "prepare_shadow_daily_plan", lambda **kwargs: plan_marker)
    monkeypatch.setattr(cli_runtime_entrypoints, "save_trace", lambda db_path, payload: saved_traces.append(payload))
    monkeypatch.setattr(cli_runtime_entrypoints, "get_daily_batch_run_audit", lambda db_path, run_id: {"planned_batch_count": 1})
    monkeypatch.setattr(cli_runtime_entrypoints, "get_daily_window_run_audit", lambda db_path, run_id: {"window_event_count": 50})
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "get_cluster_run_audit",
        lambda db_path, run_id: {
            "run_id": run_id,
            "cluster_count": 50,
            "member_count": 50,
            "duplicate_count": 0,
            "incremental_count": 0,
            "clusters": [],
        },
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "get_soft_merge_run_audit", lambda db_path, run_id: None)
    monkeypatch.setattr(cli_runtime_entrypoints, "get_soft_merge_judgement_run_audit", lambda db_path, run_id: None)
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "record_shadow_daily_serial_run",
        lambda db_path, parent_run_id, skill, summary, batches: recorded.update(
            {"parent_run_id": parent_run_id, "summary": summary, "batches": batches}
        ),
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "build_shadow_parent_commit_plan",
        lambda **kwargs: {
            "summary": {
                "publish_limit": 10,
                "planned_batch_count": 1,
                "selected_batch_count": 1,
                "unprocessed_batch_count": 0,
                "processed_event_count": 50,
                "final_candidate_count": 1,
                "final_event_count": 1,
                "would_publish_count": 1,
                "publish_deferred_count": 0,
                "publish_ready": True,
                "publish_health_state": "stable",
                "publish_blockers": [],
                "publish_warnings": [],
                "readback_ready": True,
                "readback_health_state": "stable",
                "readback_blockers": [],
                "readback_warnings": [],
                "settlement_ready": True,
                "settlement_health_state": "stable",
                "settlement_blockers": [],
                "settlement_warnings": [],
                "archive_ready": True,
                "archive_health_state": "stable",
                "archive_blockers": [],
                "archive_warnings": [],
                "published_settle_event_count": 1,
                "deferred_settle_event_count": 0,
                "published_readback_article_count": 1,
                "deferred_readback_article_count": 0,
                "published_archive_count": 1,
                "deferred_archive_count": 0,
                "batch_watch_count": 0,
                "batch_attention_count": 0,
                "batch_error_count": 0,
                "commit_ready": True,
                "health_state": "stable",
                "health_signals": [],
                "failure_stage": "",
                "commit_status": "planned",
            },
            "items": [],
            "published_articles": [{"id": "a1"}],
            "published_archive_records": [{"article_id": "a1", "title": "苹果英国年龄验证"}],
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "record_shadow_daily_commit_run",
        lambda db_path, parent_run_id, skill, summary, items: recorded_commit.update(
            {"parent_run_id": parent_run_id, "summary": summary, "items": items}
        ),
    )
    monkeypatch.setattr(cli_runtime_entrypoints, "_maybe_apply_parent_publish", lambda **kwargs: {"status": "applied", "delivery_mode": "telegram_only"})
    monkeypatch.setattr(cli_runtime_entrypoints, "_maybe_apply_parent_readback", lambda **kwargs: {"status": "applied", "delivery_mode": "published_events_only"})
    monkeypatch.setattr(cli_runtime_entrypoints, "_maybe_apply_parent_settlement", lambda **kwargs: {"status": "applied", "delivery_mode": "published_events_only"})
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "_parent_side_effect_readiness",
        lambda *args, **kwargs: {
            "status": "ok",
            "stage_blocked_by": "none",
            "blockers": [],
            "governance": {"controller_verdict": "continue_trial"},
            "stages": {
                "readback": {"health_state": "stable"},
                "settlement": {"health_state": "stable"},
                "archive": {"health_state": "stable"},
            },
        },
    )
    monkeypatch.setattr(
        cli_runtime_entrypoints,
        "_maybe_apply_parent_archive",
        lambda **kwargs: {
            "status": "applied",
            "delivery_mode": "published_events_only_parent_staging",
            "exported_count": 1,
            "staging_dir": str(tmp_path / "parent-staging"),
        },
    )

    result = cli_runtime_entrypoints.run_shadow_serial_daily(
        prompt=None,
        parent_run_id="parent-run-serial",
        config=_config(tmp_path),
        requested_batch_count=1,
        apply_parent_publish=True,
        apply_parent_readback=True,
        apply_parent_settlement=True,
        apply_parent_archive=True,
    )

    assert "父级真实 archive" in result["final_text"]
    assert "published_events_only_parent_staging" in result["final_text"]
    assert result["tool_calls"][-1]["tool"] == "parent_archive"
    assert result["tool_calls"][-1]["status"] == "applied"


def test_maybe_apply_parent_settlement_marks_published_selection_only(monkeypatch, tmp_path):
    captured = {"settled_articles": [], "settled_clusters": []}
    monkeypatch.setattr(
        cli,
        "mark_articles_settled",
        lambda db_path, run_id, skill, article_ids: captured["settled_articles"].append(
            {"db_path": db_path, "run_id": run_id, "skill": skill, "article_ids": list(article_ids)}
        ),
    )
    monkeypatch.setattr(
        cli,
        "mark_event_clusters_settled_for_articles",
        lambda db_path, run_id, article_ids: captured["settled_clusters"].append(
            {"db_path": db_path, "run_id": run_id, "article_ids": list(article_ids)}
        ),
    )
    monkeypatch.setattr(
        cli,
        "mark_shadow_daily_commit_settlement_result",
        lambda db_path, parent_run_id, **kwargs: captured.update(
            {"db_path": db_path, "parent_run_id": parent_run_id, **kwargs}
        ),
    )

    result = cli._maybe_apply_parent_settlement(
        fact_db_path=str(tmp_path / "fact.db"),
        parent_run_id="parent-run-serial",
        commit_plan={
            "summary": {
                "settlement_ready": True,
            },
            "items": [
                {
                    "source_batch_index": 1,
                    "publish_selected": True,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a1", "a2"],
                },
                {
                    "source_batch_index": 2,
                    "publish_selected": False,
                    "settlement_decision": "would_settle",
                    "planned_readback_article_ids": ["a3"],
                },
            ],
        },
        child_batches=[
            {"batch_index": 1, "child_run_id": "child-01"},
            {"batch_index": 2, "child_run_id": "child-02"},
        ],
        apply_parent_settlement=True,
        parent_publish_result={"status": "applied"},
        parent_readback_result={"status": "applied"},
    )

    assert result is not None
    assert result["status"] == "applied"
    assert result["settled_event_count"] == 1
    assert result["settled_article_count"] == 2
    assert captured["settled_articles"][0]["run_id"] == "parent-run-serial"
    assert captured["settled_articles"][0]["article_ids"] == ["a1", "a2"]
    assert captured["settled_clusters"][0]["run_id"] == "child-01"
    assert captured["settled_clusters"][0]["article_ids"] == ["a1", "a2"]
    assert captured["parent_run_id"] == "parent-run-serial"
    assert captured["applied"] is True
    assert captured["delivery_mode"] == "published_events_only"
    assert captured["commit_status"] == "published_readback_and_settlement_applied"
