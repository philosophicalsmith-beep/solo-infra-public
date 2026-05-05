"""Weekly review lite tests."""

from datetime import datetime
from pathlib import Path

from services.app.task_commitments import record_weekly_commitments
from services.app.task_weekly_review import execute, render_weekly_review
from services.taskforge.store import create_project, create_task, update_task_status
from solo_agent.tracing.tracer import init_trace_db, save_trace


def test_weekly_review_execute_writes_markdown(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    init_trace_db(db_path)
    save_trace(
        db_path,
        {
            "run_id": "run-1",
            "triggered_at": "2026-03-31T06:45:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 100,
            "token_output": 50,
            "duration_ms": 1000,
            "result_summary": "ok",
            "error": None,
        },
    )
    project = create_project(
        db_path,
        name="TaskForge 主线",
        priority="P1",
        target_date="2026-04-10",
    )
    create_task(
        db_path,
        title="接入 weekly review",
        priority="P1",
        due_date="2099-01-01",
        project_id=project["id"],
        now=datetime(2026, 3, 31, 9, 0, 0),
    )
    create_task(
        db_path,
        title="完成旧任务",
        status="done",
        now=datetime(2026, 3, 31, 10, 0, 0),
    )
    cancelled = create_task(
        db_path,
        title="取消的旧任务",
        priority="P2",
        now=datetime(2026, 3, 31, 10, 30, 0),
    )
    update_task_status(db_path, cancelled["id"], status="cancelled", now=datetime(2026, 3, 31, 11, 0, 0))
    record_weekly_commitments(
        db_path,
        task_ids=[cancelled["id"]],
        source_run_id="run-weekly",
        now=datetime(2026, 3, 31, 11, 30, 0),
    )

    review = execute(
        db_path,
        human_notes_path=human_notes,
        since_days=7,
        now=datetime(2026, 3, 31, 12, 0, 0),
    )

    assert review["infostream"]["daily_success_count"] == 1
    assert review["taskforge"]["created_count"] == 3
    assert review["taskforge"]["cancelled_count"] == 1
    assert review["taskforge"]["commitment_open_count"] == 1
    assert review["taskforge"]["commitment_ledger"]["total_count"] == 1
    assert review["taskforge"]["backlog_pressure"]["level"] in {"low", "medium", "high"}
    assert review["taskforge"]["next_week_commitments"]
    assert review["project_controls"][0]["project"]["id"] == project["id"]
    assert "/taskforge/weekly/" in review["output_path"]
    assert review["output_path"].endswith("2026-W14.md")
    assert Path(review["output_path"]).exists()
    assert "## InfoStream" in Path(review["output_path"]).read_text(encoding="utf-8")


def test_render_weekly_review_contains_both_sections():
    markdown = render_weekly_review(
        period_label="2026-W14",
        generated_at="2026-03-31T12:00:00+08:00",
        infostream={
            "daily_success_count": 2,
            "urgent_success_count": 5,
            "failed_run_count": 1,
            "archive_decision_count": 3,
            "token_input_total": 1000,
            "token_output_total": 200,
        },
        taskforge={
            "created_count": 4,
            "completed_count": 2,
            "commitment_open_count": 3,
            "commitment_completion_rate": 0.667,
            "cancelled_count": 1,
            "open_count": 3,
            "high_priority_open_count": 1,
            "overdue_open_count": 1,
            "backlog_pressure": {"level": "medium", "open_count": 3, "weekly_capacity": 2, "overflow_count": 1},
            "commitment_ledger": {"total_count": 2, "completed_count": 1, "rolled_over_count": 1, "dropped_count": 0},
            "briefing_completion_rate": 0.5,
            "focus_tasks": [{"priority": "P1", "title": "推进 TaskForge", "due_date": "2026-04-02"}],
            "recent_done": [{"title": "接入项目层", "completed_at": "2026-03-30T10:00:00+08:00"}],
            "next_week_commitments": [{"priority": "P1", "title": "推进 TaskForge", "due_date": "2026-04-02"}],
        },
        project_controls=[
            {
                "project": {"priority": "P1", "name": "TaskForge 主线"},
                "control": {"health": "at_risk", "overdue_count": 1, "stale_open_count": 0, "next_action": "先收口 inbox"},
            }
        ],
    )

    assert "# Weekly Review · 2026-W14" in markdown
    assert "## InfoStream" in markdown
    assert "## TaskForge" in markdown
    assert "## Focus" in markdown
    assert "## Project Control" in markdown
    assert "## Next Week Suggestions" in markdown
    assert "承诺 / 完成" in markdown
