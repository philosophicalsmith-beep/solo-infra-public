"""LifeLog 跨模块周回顾测试。"""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_weekly_review import execute
from services.lifelog.habits import check_in_habit, create_habit
from services.taskforge.store import create_task, init_task_tables
from solo_agent.tracing.tracer import init_trace_db, save_trace


def test_lifelog_weekly_review_writes_markdown_and_aggregates_modules(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    init_trace_db(db_path)
    init_task_tables(db_path)
    save_trace(
        db_path,
        {
            "run_id": "run-weekly-1",
            "triggered_at": "2026-03-31T06:45:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 120,
            "token_output": 48,
            "duration_ms": 900,
            "result_summary": "ok",
            "error": None,
        },
    )
    create_task(
        db_path,
        title="推进 LifeLog 周回顾",
        priority="P1",
        due_date="2026-04-05",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_task(
        db_path,
        title="收口历史任务",
        status="done",
        now=datetime(2026, 4, 1, 10, 0, 0),
    )
    habit = create_habit(
        db_path,
        name="每日复盘",
        target_count=1,
        now=datetime(2026, 3, 29, 8, 0, 0),
    )
    for log_date in ("2026-03-29", "2026-03-30", "2026-03-31", "2026-04-01", "2026-04-02", "2026-04-03"):
        check_in_habit(
            db_path,
            habit_id=habit["id"],
            checkin_date=log_date,
            now=datetime(2026, 4, 3, 21, 0, 0),
        )

    review = execute(
        db_path,
        human_notes_path=human_notes,
        since_days=7,
        now=datetime(2026, 4, 3, 22, 0, 0),
    )

    assert review["module_states"] == {
        "InfoStream": True,
        "TaskForge": True,
        "LifeLog": True,
    }
    assert review["infostream"]["daily_success_count"] == 1
    assert review["taskforge"]["created_count"] == 2
    assert review["taskforge"]["completed_count"] == 1
    assert review["lifelog"]["summary"]["active_habit_count"] == 1
    assert review["output_path"].endswith("2026-W14.md")
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "# LifeLog Weekly Review · 2026-W14" in markdown
    assert "## InfoStream" in markdown
    assert "## TaskForge" in markdown
    assert "## LifeLog" in markdown


def test_lifelog_weekly_review_skips_missing_upstream_modules(tmp_path):
    db_path = str(tmp_path / "empty.db")
    human_notes = str(tmp_path / "human" / "notes")

    review = execute(
        db_path,
        human_notes_path=human_notes,
        since_days=7,
        now=datetime(2026, 4, 3, 22, 0, 0),
    )

    assert review["module_states"]["InfoStream"] is False
    assert review["module_states"]["TaskForge"] is False
    assert review["module_states"]["LifeLog"] is True
    assert review["lifelog"]["summary"]["active_habit_count"] == 0
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "已跳过模块：InfoStream、TaskForge" in markdown
    assert "## InfoStream" not in markdown
    assert "## TaskForge" not in markdown
    assert "## LifeLog" in markdown
