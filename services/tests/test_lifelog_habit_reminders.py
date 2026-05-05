"""LifeLog habit reminder 测试。"""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_habit_reminders import execute
from services.lifelog.habits import check_in_habit, create_habit


def test_habit_reminders_surface_daily_and_weekly_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    daily = create_habit(
        db_path,
        name="每日阅读",
        frequency="daily",
        now=datetime(2026, 4, 3, 8, 0, 0),
    )
    weekly = create_habit(
        db_path,
        name="每周运动",
        frequency="weekly",
        target_count=3,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=daily["id"],
        checkin_date="2026-04-02",
        now=datetime(2026, 4, 2, 21, 0, 0),
    )

    reminders = execute(
        db_path,
        limit=10,
        daily_nudge_hour=20,
        weekly_nudge_weekday=5,
        write_artifact=True,
        human_notes_path=human_notes,
        now=datetime(2026, 4, 5, 21, 0, 0),
    )

    reminder_types = {item["reminder_type"] for item in reminders["reminders"]}
    assert reminder_types == {"daily_missing", "weekly_missing"}
    assert reminders["summary"]["active_habit_count"] == 2
    assert reminders["summary"]["escalation_count"] == 2
    assert Path(reminders["output_path"]).exists()
    assert "LifeLog Habit Reminders" in Path(reminders["output_path"]).read_text(encoding="utf-8")


def test_habit_reminders_skip_completed_current_period(tmp_path):
    db_path = str(tmp_path / "fact.db")
    daily = create_habit(
        db_path,
        name="每日复盘",
        frequency="daily",
        now=datetime(2026, 4, 3, 8, 0, 0),
    )
    weekly = create_habit(
        db_path,
        name="每周总结",
        frequency="weekly",
        target_count=1,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=daily["id"],
        checkin_date="2026-04-05",
        now=datetime(2026, 4, 5, 9, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=weekly["id"],
        checkin_date="2026-04-03",
        now=datetime(2026, 4, 3, 21, 0, 0),
    )

    reminders = execute(
        db_path,
        limit=10,
        now=datetime(2026, 4, 5, 21, 0, 0),
    )

    assert reminders["reminders"] == []
    assert reminders["escalations"] == []
    assert "当前没有需要提醒的习惯" in reminders["message"]
