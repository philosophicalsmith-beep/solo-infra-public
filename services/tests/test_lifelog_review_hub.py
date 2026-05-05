"""LifeLog unified review hub tests."""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_review_hub import execute
from services.lifelog.habits import check_in_habit, create_habit
from services.lifelog.skill_log import create_skill_entry
from services.lifelog.time_allocation import record_time_block
from services.taskforge.store import create_task, init_task_tables
from solo_agent.tracing.tracer import init_trace_db, save_trace


SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:hub-event-1
DTSTART;TZID=Asia/Hong_Kong:20260409T140000
DTEND;TZID=Asia/Hong_Kong:20260409T153000
SUMMARY:深度工作
END:VEVENT
END:VCALENDAR
"""


def test_lifelog_review_hub_aggregates_weekly_monthly_calendar_and_new_layers(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    ics_path = tmp_path / "calendar.ics"
    ics_path.write_text(SAMPLE_ICS, encoding="utf-8")

    init_trace_db(db_path)
    init_task_tables(db_path)
    save_trace(
        db_path,
        {
            "run_id": "run-hub-1",
            "triggered_at": "2026-04-09T06:45:00+08:00",
            "skill": "daily-briefing",
            "trigger_source": "cli",
            "model": "qwen-test",
            "tool_calls_json": "[]",
            "token_input": 100,
            "token_output": 40,
            "duration_ms": 800,
            "result_summary": "ok",
            "error": None,
        },
    )
    create_task(
        db_path,
        title="推进 LL-01",
        priority="P1",
        due_date="2026-04-10",
        now=datetime(2026, 4, 9, 9, 0, 0),
    )
    habit = create_habit(
        db_path,
        name="每日复盘",
        now=datetime(2026, 4, 7, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        checkin_date="2026-04-09",
        now=datetime(2026, 4, 9, 21, 0, 0),
    )
    create_skill_entry(
        db_path,
        topic="Autonomy",
        activity_type="learning",
        note="复盘夜跑计划",
        project="solo-infra",
        recorded_at=datetime(2026, 4, 9, 10, 0, 0),
        now=datetime(2026, 4, 9, 10, 0, 0),
    )
    record_time_block(
        db_path,
        category="focus",
        label="做 LL-01",
        duration_minutes=120,
        recorded_at=datetime(2026, 4, 9, 10, 30, 0),
        now=datetime(2026, 4, 9, 10, 30, 0),
    )

    review = execute(
        db_path,
        human_notes_path=human_notes,
        calendar_sources=[str(ics_path)],
        since_days=7,
        now=datetime(2026, 4, 9, 22, 0, 0),
    )

    assert review["summary"]["weekly_available"] is True
    assert review["summary"]["monthly_available"] is True
    assert review["summary"]["calendar_event_count"] == 1
    assert review["summary"]["skill_entry_count"] == 1
    assert review["summary"]["time_block_count"] == 1
    assert review["weekly"]["lifelog"]["summary"]["active_habit_count"] == 1
    assert review["skill_log"]["summary"]["entry_count"] == 1
    assert review["time_allocation"]["summary"]["focus_minutes"] == 120
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "# LifeLog Review Hub" in markdown
    assert "## Weekly Review" in markdown
    assert "## Skill Log" in markdown
    assert "## Time Allocation" in markdown


def test_lifelog_review_hub_can_skip_artifact_write(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")

    review = execute(
        db_path,
        human_notes_path=human_notes,
        since_days=7,
        now=datetime(2026, 4, 9, 22, 0, 0),
        write_artifact=False,
    )

    assert "output_path" not in review
