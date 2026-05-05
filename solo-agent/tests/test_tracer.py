"""Tracer schema lifecycle tests."""

import json
from pathlib import Path
import sqlite3

import pytest

from solo_agent.tracing import tracer as tracer_module
from solo_agent.tracing.tracer import (
    build_resume_candidate_from_trace_row,
    init_trace_db,
    list_incomplete_runs,
    list_resume_recovery_candidates,
    list_resume_runs,
    list_runs,
    save_trace,
)


def test_tracer_source_declares_spine_s1_runtime_ledger_owner():
    source_text = Path(tracer_module.__file__).read_text(encoding="utf-8")

    assert "Spine S1" in source_text
    assert "Runtime Ledger" in source_text


def test_init_trace_db_records_schema_version(tmp_path):
    db_path = str(tmp_path / "trace.db")

    init_trace_db(db_path)

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("solo_agent.traces",),
        ).fetchone()

    assert row is not None
    assert row[0] == 6


def test_init_trace_db_applies_runtime_sqlite_pragmas(tmp_path):
    db_path = str(tmp_path / "trace-pragmas.db")

    init_trace_db(db_path)

    with sqlite3.connect(db_path) as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal_mode == "wal"
    assert busy_timeout == 5000


def test_init_trace_db_adds_resumable_runtime_columns(tmp_path):
    db_path = str(tmp_path / "trace-columns.db")

    init_trace_db(db_path)

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("PRAGMA table_info(traces)").fetchall()

    column_names = {row[1] for row in rows}
    assert {"status", "stop_reason", "recovery_point_json", "resume_context_json", "transcript_json", "continuation_entrypoint_json", "tool_state_snapshot_json", "round_count", "tool_call_count", "current_phase"} <= column_names


def test_init_trace_db_rejects_future_schema_version(tmp_path):
    db_path = str(tmp_path / "trace-future.db")

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE schema_versions (
                schema_name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO schema_versions (schema_name, version) VALUES (?, ?)",
            ("solo_agent.traces", 99),
        )
        conn.commit()

    with pytest.raises(RuntimeError, match="schema version"):
        init_trace_db(db_path)


def test_save_trace_persists_resumable_runtime_fields(tmp_path):
    db_path = str(tmp_path / "trace-save.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-1",
            "triggered_at": "2026-04-02T09:00:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 10,
            "token_output": 5,
            "duration_ms": 100,
            "result_summary": "达到最大工具调用轮数，已终止。",
            "error": None,
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": [], "pending_tool_contracts": {}}',
            "tool_state_snapshot_json": '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "args": {"payload": "hello"}, "result": "published:hello", "error": null, "round": 1, "phase": "default"}}}',
            "round_count": 2,
            "tool_call_count": 1,
            "current_phase": "public_research",
        },
    )

    rows = list_runs(db_path)

    assert rows[0]["run_id"] == "run-1"
    assert rows[0]["status"] == "incomplete"
    assert rows[0]["stop_reason"] == "max_rounds_exhausted"
    assert rows[0]["recovery_point_json"] == '{"next_round": 3}'
    assert rows[0]["resume_context_json"] == '{"skill": "daily-briefing", "prompt": "执行简报"}'
    assert rows[0]["transcript_json"] == '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]'
    assert rows[0]["continuation_entrypoint_json"] == '{"resume_from_message_index": 2, "pending_tool_call_ids": [], "pending_tool_contracts": {}}'
    assert rows[0]["tool_state_snapshot_json"] == '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "args": {"payload": "hello"}, "result": "published:hello", "error": null, "round": 1, "phase": "default"}}}'
    assert rows[0]["transcript"] == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "执行简报"},
    ]
    assert rows[0]["transcript_recorded"] is True
    assert rows[0]["continuation_entrypoint"] == {
        "resume_from_message_index": 2,
        "pending_tool_call_ids": [],
        "pending_tool_contracts": {},
    }
    assert rows[0]["continuation_entrypoint_recorded"] is True
    assert rows[0]["tool_state_snapshot"] == {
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
    }
    assert rows[0]["tool_state_snapshot_recorded"] is True
    assert rows[0]["round_count"] == 2
    assert rows[0]["tool_call_count"] == 1
    assert rows[0]["current_phase"] == "public_research"


def test_list_incomplete_runs_returns_only_incomplete_rows_with_parsed_json(tmp_path):
    db_path = str(tmp_path / "trace-incomplete.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-complete",
            "triggered_at": "2026-04-02T09:00:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "completed",
            "stop_reason": "completed",
            "recovery_point_json": "{}",
            "resume_context_json": '{"skill": "daily-briefing"}',
            "transcript_json": "[]",
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-incomplete",
            "triggered_at": "2026-04-02T09:05:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报", "dry_run": true}',
            "transcript_json": '[{"role": "system", "content": "system"}]',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert [row["run_id"] for row in rows] == ["run-incomplete"]
    assert rows[0]["recovery_point"] == {"next_round": 3}
    assert rows[0]["resume_context"] == {
        "skill": "daily-briefing",
        "prompt": "执行简报",
        "dry_run": True,
    }
    assert rows[0]["transcript"] == [{"role": "system", "content": "system"}]
    assert rows[0]["transcript_recorded"] is True
    assert json.loads(rows[0]["resume_context_json"])["skill"] == "daily-briefing"


def test_list_incomplete_runs_marks_restart_ready_and_continuation_blockers(tmp_path):
    db_path = str(tmp_path / "trace-readiness.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-ready",
            "triggered_at": "2026-04-02T09:05:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["restart_ready"] is True
    assert rows[0]["restart_blockers"] == []
    assert rows[0]["continuation_ready"] is False
    assert rows[0]["continuation_blockers"] == ["continuation_entrypoint_missing"]


def test_list_incomplete_runs_marks_continuation_ready_when_entrypoint_recorded(tmp_path):
    db_path = str(tmp_path / "trace-continuation-ready.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-continuation-ready",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1"], "pending_tool_contracts": {"tool-1": {"tool_name": "get_articles", "kind": "read", "continuation_mode": "replay_safe"}}}',
            "tool_state_snapshot_json": '{}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["continuation_entrypoint"] == {
        "resume_from_message_index": 2,
        "pending_tool_call_ids": ["tool-1"],
        "pending_tool_contracts": {
            "tool-1": {
                "tool_name": "get_articles",
                "kind": "read",
                "continuation_mode": "replay_safe",
                "snapshot_fields_required": [],
            }
        },
    }
    assert rows[0]["continuation_entrypoint_recorded"] is True


def test_build_resume_candidate_from_trace_row_preserves_skill_and_retry_count():
    candidate = build_resume_candidate_from_trace_row(
        {
            "run_id": "run-1",
            "status": "incomplete",
            "triggered_at": "2026-04-11T18:30:00+08:00",
            "resume_context": {"skill": "daily-briefing", "prompt": "继续跑"},
            "recovery_point": {"current_phase": "public_research"},
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "public_research",
        },
        retry_count=2,
    )

    assert candidate == {
        "run_id": "run-1",
        "resume_key": "daily-briefing",
        "status": "incomplete",
        "updated_at": "2026-04-11T18:30:00+08:00",
        "retry_count": 2,
        "recovery_point": '{"current_phase": "public_research"}',
        "resume_context": {"skill": "daily-briefing", "prompt": "继续跑"},
        "stop_reason": "max_rounds_exhausted",
        "current_phase": "public_research",
    }


def test_list_resume_recovery_candidates_uses_resume_run_count_as_retry_count(tmp_path):
    db_path = str(tmp_path / "trace-recovery-candidates.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-source",
            "triggered_at": "2026-04-11T18:30:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"current_phase": "public_research"}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "继续跑"}',
            "transcript_json": "[]",
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-resume-1",
            "triggered_at": "2026-04-11T18:35:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli-resume",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "completed",
            "stop_reason": "completed",
            "recovery_point_json": "{}",
            "resume_context_json": '{"resume_source_run_id": "run-source"}',
            "transcript_json": "[]",
        },
    )

    candidates = list_resume_recovery_candidates(db_path, run_id="run-source", limit=1)

    assert candidates == [
        {
            "run_id": "run-source",
            "resume_key": "daily-briefing",
            "status": "incomplete",
            "updated_at": "2026-04-11T18:35:00+08:00",
            "retry_count": 1,
            "recovery_point": '{"current_phase": "public_research"}',
            "resume_context": {"skill": "daily-briefing", "prompt": "继续跑"},
            "stop_reason": "max_rounds_exhausted",
            "current_phase": "",
        }
    ]


def test_list_resume_recovery_candidates_uses_latest_resume_attempt_as_cooldown_anchor(tmp_path):
    db_path = str(tmp_path / "trace-recovery-cooldown-anchor.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-source",
            "triggered_at": "2026-04-11T10:00:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "failed",
            "stop_reason": "tool_error",
            "recovery_point_json": '{"current_phase": "publish"}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "继续跑"}',
            "transcript_json": "[]",
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-resume-1",
            "triggered_at": "2026-04-11T10:30:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli-resume",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "failed",
            "stop_reason": "tool_error",
            "recovery_point_json": "{}",
            "resume_context_json": '{"resume_source_run_id": "run-source"}',
            "transcript_json": "[]",
        },
    )

    candidates = list_resume_recovery_candidates(db_path, run_id="run-source", limit=1)

    assert candidates[0]["updated_at"] == "2026-04-11T10:30:00+08:00"
    assert candidates[0]["retry_count"] == 1


def test_list_incomplete_runs_blocks_continuation_when_pending_tools_need_snapshot(tmp_path):
    db_path = str(tmp_path / "trace-continuation-blocked-by-contract.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-continuation-blocked",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1"], "pending_tool_contracts": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required"}}}',
            "tool_state_snapshot_json": '{}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["continuation_ready"] is False
    assert rows[0]["continuation_blockers"] == ["tool_state_snapshot_missing:publish_briefing"]


def test_list_incomplete_runs_allows_continuation_when_snapshot_required_tool_snapshot_exists(tmp_path):
    db_path = str(tmp_path / "trace-continuation-ready-with-snapshot.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-continuation-ready-snapshot",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1"], "pending_tool_contracts": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required"}}}',
            "tool_state_snapshot_json": '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "args": {"payload": "hello"}, "result": "published:hello", "error": null, "round": 1, "phase": "default"}}}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["continuation_ready"] is True
    assert rows[0]["continuation_blockers"] == []


def test_list_incomplete_runs_exposes_snapshot_coverage_summary(tmp_path):
    db_path = str(tmp_path / "trace-snapshot-coverage.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-snapshot-coverage",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1", "tool-2"], "pending_tool_contracts": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required"}, "tool-2": {"tool_name": "get_articles", "kind": "read", "continuation_mode": "replay_safe"}}}',
            "tool_state_snapshot_json": '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "args": {"payload": "hello"}, "result": "published:hello", "error": null, "round": 1, "phase": "default"}}}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["pending_snapshot_required_tools"] == ["publish_briefing"]
    assert rows[0]["missing_snapshot_tools"] == []
    assert rows[0]["snapshot_ready"] is True


def test_list_incomplete_runs_marks_invalid_snapshot_version(tmp_path):
    db_path = str(tmp_path / "trace-invalid-snapshot-version.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-invalid-snapshot",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1"], "pending_tool_contracts": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required"}}}',
            "tool_state_snapshot_json": '{"version": 99, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required"}}}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["snapshot_ready"] is False
    assert rows[0]["missing_snapshot_tools"] == ["publish_briefing"]
    assert rows[0]["continuation_blockers"] == ["tool_state_snapshot_invalid", "tool_state_snapshot_missing:publish_briefing"]


def test_list_incomplete_runs_marks_incomplete_snapshot_fields(tmp_path):
    db_path = str(tmp_path / "trace-incomplete-snapshot-fields.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-incomplete-snapshot-fields",
            "triggered_at": "2026-04-02T09:06:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "user", "content": "执行简报"}]',
            "continuation_entrypoint_json": '{"resume_from_message_index": 2, "pending_tool_call_ids": ["tool-1"], "pending_tool_contracts": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "snapshot_fields_required": ["args", "result", "round", "phase"]}}}',
            "tool_state_snapshot_json": '{"version": 1, "tool_calls": {"tool-1": {"tool_name": "publish_briefing", "kind": "write", "continuation_mode": "snapshot_required", "snapshot_fields_required": ["args", "result", "round", "phase"], "args": {"payload": "hello"}, "round": 1, "phase": "default"}}}',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["snapshot_ready"] is False
    assert rows[0]["missing_snapshot_tools"] == []
    assert rows[0]["incomplete_snapshot_tools"] == ["publish_briefing"]
    assert rows[0]["missing_snapshot_fields_by_tool"] == {"publish_briefing": ["result"]}
    assert rows[0]["continuation_blockers"] == ["tool_state_snapshot_incomplete:publish_briefing:result"]


def test_list_incomplete_runs_marks_restart_and_continuation_blockers_when_metadata_missing(tmp_path):
    db_path = str(tmp_path / "trace-blockers.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-blocked",
            "triggered_at": "2026-04-02T09:05:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{}',
            "resume_context_json": '{}',
            "transcript_json": '[]',
        },
    )

    rows = list_incomplete_runs(db_path)

    assert rows[0]["restart_ready"] is False
    assert rows[0]["restart_blockers"] == ["resume_context_missing", "recovery_point_missing"]
    assert rows[0]["continuation_ready"] is False
    assert rows[0]["continuation_blockers"] == ["transcript_missing", "continuation_entrypoint_missing"]


def test_list_runs_and_list_resume_runs_decorate_resume_provenance(tmp_path):
    db_path = str(tmp_path / "trace-resume-lineage.db")
    init_trace_db(db_path)

    save_trace(
        db_path,
        {
            "run_id": "run-incomplete",
            "triggered_at": "2026-04-02T09:00:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "incomplete",
            "stop_reason": "max_rounds_exhausted",
            "recovery_point_json": '{"next_round": 3}',
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报"}',
            "transcript_json": '[{"role": "system", "content": "system"}]',
        },
    )
    save_trace(
        db_path,
        {
            "run_id": "run-resumed-1",
            "triggered_at": "2026-04-02T09:10:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli-resume",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "status": "completed",
            "stop_reason": "completed",
            "recovery_point_json": "{}",
            "resume_context_json": '{"skill": "daily-briefing", "prompt": "执行简报", "resume_source_run_id": "run-incomplete", "resume_mode": "restart_from_entrypoint"}',
            "transcript_json": '[{"role": "system", "content": "system"}, {"role": "assistant", "content": "done"}]',
        },
    )

    rows = list_runs(db_path)
    resume_rows = list_resume_runs(db_path, source_run_id="run-incomplete")

    assert rows[0]["run_id"] == "run-resumed-1"
    assert rows[0]["is_resume_run"] is True
    assert rows[0]["resume_source_run_id"] == "run-incomplete"
    assert rows[0]["resume_mode"] == "restart_from_entrypoint"
    assert rows[0]["transcript_recorded"] is True
    assert rows[1]["is_resume_run"] is False
    assert rows[1]["resume_source_run_id"] == ""
    assert [row["run_id"] for row in resume_rows] == ["run-resumed-1"]
