"""Compatibility checks for extracted CLI shadow serial orchestration helpers."""

from solo_agent.interfaces import cli, cli_shadow_serial_runtime
import solo_agent.interfaces.cli_runtime_entrypoints as cli_runtime_entrypoints


def test_cli_shadow_serial_runtime_module_orchestrates_parent_flow(tmp_path):
    captured = {}
    config = {
        "state": {"fact_db": str(tmp_path / "fact.db")},
        "archival": {"enabled": True},
        "daily_commit": {"publish_limit": 8},
    }

    def fake_prepare_shadow_daily_plan(**kwargs):
        captured["daily_plan"] = kwargs
        return {"plan": "shared"}

    def fake_execute_shadow_serial_batches(**kwargs):
        captured["serial_batches"] = kwargs
        return {
            "summary": {"cumulative_token_input": 100, "cumulative_token_output": 20},
            "child_batches": [{"batch_index": 1, "child_run_id": "parent-run-1-batch-01", "health_state": "stable", "preview_item_count": 1, "error": ""}],
            "batch_outputs": [{"batch_index": 1, "child_run_id": "parent-run-1-batch-01", "scored_articles": [{"id": "a1"}]}],
        }

    def fake_build_shadow_parent_commit_plan(**kwargs):
        captured["commit_plan_args"] = kwargs
        return {
            "summary": {"commit_ready": True},
            "items": [{"event_id": "event-001"}],
        }

    def fake_apply_parent_side_effects(**kwargs):
        captured["parent_effects"] = kwargs
        return {
            "publish_result": {"status": "applied"},
            "readback_result": {"status": "applied"},
            "settlement_result": None,
            "archive_result": None,
            "tool_calls": [{"tool": "parent_publish"}],
        }

    def fake_render_shadow_serial_summary(*args, **kwargs):
        captured["render_summary"] = {"args": args, "kwargs": kwargs}
        return "serial summary"

    result = cli_shadow_serial_runtime.run_shadow_serial_daily(
        prompt="serial prompt",
        parent_run_id="parent-run-1",
        config=config,
        requested_batch_count=2,
        max_cumulative_tokens=5000,
        apply_parent_publish=True,
        apply_parent_readback=True,
        apply_parent_settlement=False,
        apply_parent_archive=False,
        handlers={
            "prepare_shadow_daily_plan": fake_prepare_shadow_daily_plan,
            "execute_shadow_serial_batches": fake_execute_shadow_serial_batches,
            "record_shadow_daily_serial_run": lambda fact_db_path, parent_run_id, skill, summary, batches: captured.update(
                {
                    "serial_record": {
                        "fact_db_path": fact_db_path,
                        "parent_run_id": parent_run_id,
                        "skill": skill,
                        "summary": summary,
                        "batches": batches,
                    }
                }
            ),
            "build_shadow_parent_commit_plan": fake_build_shadow_parent_commit_plan,
            "record_shadow_daily_commit_run": lambda fact_db_path, parent_run_id, skill, summary, items: captured.update(
                {
                    "commit_record": {
                        "fact_db_path": fact_db_path,
                        "parent_run_id": parent_run_id,
                        "skill": skill,
                        "summary": summary,
                        "items": items,
                    }
                }
            ),
            "apply_parent_side_effects": fake_apply_parent_side_effects,
            "render_shadow_serial_summary": fake_render_shadow_serial_summary,
        },
    )

    assert captured["daily_plan"]["run_id"] == "parent-run-1"
    assert captured["serial_batches"]["requested_batch_count"] == 2
    assert captured["commit_plan_args"]["publish_config"] == {"publish_limit": 8}
    assert captured["commit_plan_args"]["requested_batch_count"] == 2
    assert captured["parent_effects"]["apply_parent_publish"] is True
    assert captured["commit_record"]["items"] == [{"event_id": "event-001"}]
    assert result["tool_calls"][0]["child_run_id"] == "parent-run-1-batch-01"
    assert result["tool_calls"][-1] == {"tool": "parent_publish"}
    assert result["token_input"] == 100
    assert result["token_output"] == 20


def test_cli_run_shadow_serial_daily_delegates_to_runtime_module(monkeypatch, tmp_path):
    captured = {}

    def fake_run_shadow_serial_daily(**kwargs):
        captured.update(kwargs)
        return {"final_text": "ok", "tool_calls": [], "token_input": 1, "token_output": 2}

    monkeypatch.setattr(cli_runtime_entrypoints.cli_shadow_serial_runtime, "run_shadow_serial_daily", fake_run_shadow_serial_daily)

    result = cli_runtime_entrypoints.run_shadow_serial_daily(
        prompt="hello",
        parent_run_id="parent-run-2",
        config={"state": {"fact_db": str(tmp_path / "fact.db")}, "archival": {}, "daily_commit": {}},
        requested_batch_count=3,
        max_cumulative_tokens=900,
        apply_parent_publish=True,
        apply_parent_readback=False,
        apply_parent_settlement=True,
        apply_parent_archive=False,
    )

    assert result == {"final_text": "ok", "tool_calls": [], "token_input": 1, "token_output": 2}
    assert captured["parent_run_id"] == "parent-run-2"
    assert captured["requested_batch_count"] == 3
    assert captured["apply_parent_publish"] is True
    assert captured["apply_parent_settlement"] is True
    assert "prepare_shadow_daily_plan" in captured["handlers"]
    assert "apply_parent_side_effects" in captured["handlers"]
    assert "readiness" in captured["handlers"]["parent_side_effect_handlers"]
    assert (
        captured["handlers"]["serial_batch_handlers"]["compose_shadow_serial_prompt"]
        is cli_runtime_entrypoints.cli_shadow_runtime_helpers.compose_shadow_serial_prompt
    )
    assert (
        captured["handlers"]["serial_batch_handlers"]["extract_scored_articles"]
        is cli_runtime_entrypoints.cli_shadow_runtime_helpers.extract_scored_articles
    )
    assert (
        captured["handlers"]["serial_batch_handlers"]["extract_handoff_summary"]
        is cli_runtime_entrypoints.cli_shadow_runtime_helpers.extract_handoff_summary
    )
    assert (
        captured["handlers"]["serial_batch_handlers"]["extract_preview_item_count"]
        is cli_runtime_entrypoints.cli_shadow_runtime_helpers.extract_preview_item_count
    )