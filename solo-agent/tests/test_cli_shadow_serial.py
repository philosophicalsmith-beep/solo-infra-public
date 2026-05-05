"""Tests for shadow serial batch execution helpers."""

from datetime import datetime

import solo_agent.interfaces.cli_shadow_serial as cli_shadow_serial


def _base_handlers(**overrides):
    state = {"time": 0.0}

    def tick():
        state["time"] += 1.0
        return state["time"]

    handlers = {
        "run_agent_flow": lambda *args, **kwargs: {
            "final_text": "ok",
            "tool_calls": [{"preview_count": 1, "handoff": {"item_count": 0, "items": []}, "scored_articles": []}],
            "token_input": 100,
            "token_output": 20,
        },
        "compose_shadow_serial_prompt": lambda prompt, handoff_history: prompt,
        "save_trace": lambda fact_db_path, payload: None,
        "get_daily_batch_run_audit": lambda fact_db_path, run_id: {"planned_batch_count": 3},
        "get_daily_window_run_audit": lambda fact_db_path, run_id: {"window_event_count": 120},
        "get_cluster_run_audit": lambda fact_db_path, run_id: {"cluster_count": 50},
        "get_soft_merge_run_audit": lambda fact_db_path, run_id: None,
        "get_soft_merge_judgement_run_audit": lambda fact_db_path, run_id: None,
        "build_daily_health_summary": lambda **kwargs: {"health_state": "stable"},
        "extract_scored_articles": lambda tool_calls: tool_calls[-1].get("scored_articles", []),
        "extract_handoff_summary": lambda tool_calls: tool_calls[-1].get("handoff", {"item_count": 0, "items": []}),
        "extract_preview_item_count": lambda tool_calls: int(tool_calls[-1].get("preview_count", 0) or 0),
        "now": lambda: datetime(2026, 3, 30, 23, 30, 0),
        "time": tick,
    }
    handlers.update(overrides)
    return handlers


def test_execute_shadow_serial_batches_propagates_handoff_history():
    seen = []

    def run_agent_flow(skill_name, prompt, run_id, config, **kwargs):
        seen.append(
            {
                "prompt": prompt,
                "batch_index": kwargs["daily_batch_index"],
                "handoff_history": [dict(item) for item in kwargs["serial_handoff_history"]],
            }
        )
        if kwargs["daily_batch_index"] == 1:
            return {
                "final_text": "batch 1 done",
                "tool_calls": [
                    {
                        "preview_count": 7,
                        "handoff": {"item_count": 1, "items": [{"title": "苹果英国年龄验证"}]},
                        "scored_articles": [{"title": "苹果英国年龄验证"}],
                    }
                ],
                "token_input": 1000,
                "token_output": 100,
            }
        return {
            "final_text": "batch 2 done",
            "tool_calls": [
                {
                    "preview_count": 6,
                    "handoff": {"item_count": 0, "items": []},
                    "scored_articles": [{"title": "第二批事件"}],
                }
            ],
            "token_input": 2000,
            "token_output": 200,
        }

    def compose_shadow_serial_prompt(prompt, handoff_history):
        if not handoff_history:
            return prompt
        return f"{prompt}\n前序批次交接摘要：{handoff_history[0]['items'][0]['title']}"

    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt="执行 shadow serial",
        parent_run_id="parent-run-1",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=2,
        precomputed_daily_plan={"plan": "shared"},
        handlers=_base_handlers(
            run_agent_flow=run_agent_flow,
            compose_shadow_serial_prompt=compose_shadow_serial_prompt,
        ),
    )

    assert result["summary"]["executed_batch_count"] == 2
    assert result["summary"]["completed_batch_count"] == 2
    assert result["summary"]["cumulative_token_input"] == 3000
    assert result["child_batches"][0]["preview_item_count"] == 7
    assert result["child_batches"][0]["handoff_item_count"] == 1
    assert result["batch_outputs"][1]["scored_articles"][0]["title"] == "第二批事件"
    assert seen[0]["handoff_history"] == []
    assert seen[1]["handoff_history"][0]["items"][0]["title"] == "苹果英国年龄验证"
    assert "前序批次交接摘要" in seen[1]["prompt"]


def test_execute_shadow_serial_batches_stops_on_attention_required():
    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-2",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=3,
        precomputed_daily_plan={"plan": "shared"},
        handlers=_base_handlers(
            build_daily_health_summary=lambda **kwargs: {"health_state": "attention_required"},
        ),
    )

    assert result["summary"]["executed_batch_count"] == 1
    assert result["summary"]["stopped_reason"] == "health_attention_required"


def test_execute_shadow_serial_batches_stops_on_max_cumulative_tokens():
    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-3",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=3,
        precomputed_daily_plan={"plan": "shared"},
        max_cumulative_tokens=120,
        handlers=_base_handlers(),
    )

    assert result["summary"]["executed_batch_count"] == 1
    assert result["summary"]["stopped_reason"] == "max_cumulative_tokens"


def test_execute_shadow_serial_batches_consumes_spine_quota_when_arg_missing(monkeypatch):
    monkeypatch.setattr(
        cli_shadow_serial,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_cumulative_tokens": 120},
    )

    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-3b",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=3,
        precomputed_daily_plan={"plan": "shared"},
        handlers=_base_handlers(),
    )

    assert result["summary"]["executed_batch_count"] == 1
    assert result["summary"]["stopped_reason"] == "max_cumulative_tokens"


def test_execute_shadow_serial_batches_prefers_explicit_max_cumulative_tokens_over_spine_quota(monkeypatch):
    monkeypatch.setattr(
        cli_shadow_serial,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_cumulative_tokens": 120},
    )

    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-3c",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=2,
        precomputed_daily_plan={"plan": "shared"},
        max_cumulative_tokens=500,
        handlers=_base_handlers(
            get_daily_batch_run_audit=lambda fact_db_path, run_id: {"planned_batch_count": 2},
        ),
    )

    assert result["summary"]["executed_batch_count"] == 2
    assert result["summary"]["stopped_reason"] == "planned_batches_exhausted"


def test_execute_shadow_serial_batches_stops_when_planned_batches_exhausted():
    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-4",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=4,
        precomputed_daily_plan={"plan": "shared"},
        handlers=_base_handlers(
            get_daily_batch_run_audit=lambda fact_db_path, run_id: {"planned_batch_count": 1},
        ),
    )

    assert result["summary"]["executed_batch_count"] == 1
    assert result["summary"]["planned_batch_count"] == 1
    assert result["summary"]["stopped_reason"] == "planned_batches_exhausted"


def test_execute_shadow_serial_batches_runs_full_window_when_requested_batch_count_is_none():
    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-5",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=None,
        precomputed_daily_plan={
            "batches": [
                {"batch_index": 1, "event_count": 50},
                {"batch_index": 2, "event_count": 50},
                {"batch_index": 3, "event_count": 20},
            ]
        },
        handlers=_base_handlers(
            get_daily_batch_run_audit=lambda fact_db_path, run_id: {"planned_batch_count": 3},
        ),
    )

    assert result["summary"]["requested_batch_count"] == 3
    assert result["summary"]["executed_batch_count"] == 3
    assert result["summary"]["completed_batch_count"] == 3
    assert result["summary"]["planned_batch_count"] == 3
    assert result["summary"]["stopped_reason"] == "planned_batches_exhausted"


def test_execute_shadow_serial_batches_ignores_default_cumulative_quota_for_full_window(monkeypatch):
    monkeypatch.setattr(
        cli_shadow_serial,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_cumulative_tokens": 120},
    )

    result = cli_shadow_serial.execute_shadow_serial_batches(
        prompt=None,
        parent_run_id="parent-run-6",
        config={"llm": {"model": "qwen-test"}},
        fact_db_path="/tmp/fact.db",
        requested_batch_count=None,
        precomputed_daily_plan={
            "batches": [
                {"batch_index": 1, "event_count": 50},
                {"batch_index": 2, "event_count": 50},
                {"batch_index": 3, "event_count": 20},
            ]
        },
        handlers=_base_handlers(
            get_daily_batch_run_audit=lambda fact_db_path, run_id: {"planned_batch_count": 3},
        ),
    )

    assert result["summary"]["executed_batch_count"] == 3
    assert result["summary"]["stopped_reason"] == "planned_batches_exhausted"