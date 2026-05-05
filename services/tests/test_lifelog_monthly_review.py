"""LifeLog 月回顾测试。"""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_monthly_review import execute
from services.lifelog.habits import check_in_habit, create_habit, summarize_habits_window
from services.taskforge.store import create_task, init_task_tables
from solo_agent.tracing.tracer import init_trace_db, save_trace


def test_summarize_habits_window_supports_calendar_month(tmp_path):
    db_path = str(tmp_path / "fact.db")
    habit = create_habit(
        db_path,
        name="每日拉伸",
        frequency="daily",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    for log_date in ("2026-04-01", "2026-04-02", "2026-04-03"):
        check_in_habit(
            db_path,
            habit_id=habit["id"],
            checkin_date=log_date,
            now=datetime(2026, 4, 3, 21, 0, 0),
        )

    summary = summarize_habits_window(
        db_path,
        start_date="2026-04-01",
        end_date="2026-04-30",
        now=datetime(2026, 4, 30, 21, 0, 0),
    )

    assert summary["window"] == {"start_date": "2026-04-01", "end_date": "2026-04-30"}
    assert summary["summary"]["active_habit_count"] == 1
    assert summary["summary"]["total_checkins"] == 3


def test_lifelog_monthly_review_writes_markdown_and_aggregates_modules(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    init_trace_db(db_path)
    init_task_tables(db_path)
    save_trace(
        db_path,
        {
            "run_id": "run-monthly-1",
            "triggered_at": "2026-04-02T06:45:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 300,
            "token_output": 120,
            "duration_ms": 1200,
            "result_summary": "ok",
            "error": None,
        },
    )
    create_task(
        db_path,
        title="推进月回顾",
        priority="P1",
        due_date="2026-04-10",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    create_task(
        db_path,
        title="完成历史清单",
        status="done",
        now=datetime(2026, 4, 15, 10, 0, 0),
    )
    habit = create_habit(
        db_path,
        name="每日复盘",
        target_count=1,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    for log_date in ("2026-04-01", "2026-04-02", "2026-04-03", "2026-04-04"):
        check_in_habit(
            db_path,
            habit_id=habit["id"],
            checkin_date=log_date,
            now=datetime(2026, 4, 4, 21, 0, 0),
        )

    review = execute(
        db_path,
        human_notes_path=human_notes,
        now=datetime(2026, 4, 30, 22, 0, 0),
    )

    assert review["period_label"] == "2026-04"
    assert review["module_states"] == {
        "InfoStream": True,
        "TaskForge": True,
        "LifeLog": True,
    }
    assert review["infostream"]["daily_success_count"] == 1
    assert review["taskforge"]["created_count"] == 2
    assert review["lifelog"]["summary"]["active_habit_count"] == 1
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "# LifeLog Monthly Review · 2026-04" in markdown
    assert "## Monthly Signals" in markdown
    assert "## LifeLog" in markdown


def test_lifelog_monthly_review_skips_missing_upstream_modules(tmp_path):
    db_path = str(tmp_path / "empty.db")
    human_notes = str(tmp_path / "human" / "notes")

    review = execute(
        db_path,
        human_notes_path=human_notes,
        now=datetime(2026, 4, 30, 22, 0, 0),
    )

    assert review["module_states"]["InfoStream"] is False
    assert review["module_states"]["TaskForge"] is False
    assert review["module_states"]["LifeLog"] is True
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "已跳过模块：InfoStream、TaskForge" in markdown
    assert "## InfoStream" not in markdown
