"""LifeLog habit 健康盘点测试。"""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_habit_review import execute
from services.lifelog.habits import check_in_habit, create_habit, update_habit


def test_habit_review_surfaces_stale_active_habits(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    stale_daily = create_habit(
        db_path,
        name="每日写作",
        frequency="daily",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    stale_weekly = create_habit(
        db_path,
        name="每周复盘",
        frequency="weekly",
        target_count=1,
        now=datetime(2026, 3, 1, 8, 0, 0),
    )
    paused = create_habit(
        db_path,
        name="暂停项",
        frequency="daily",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=stale_weekly["id"],
        checkin_date="2026-03-10",
        now=datetime(2026, 3, 10, 20, 0, 0),
    )
    update_habit(
        db_path,
        habit_id=paused["id"],
        status="paused",
        now=datetime(2026, 4, 2, 8, 0, 0),
    )

    review = execute(
        db_path,
        limit=10,
        stale_daily_days=2,
        stale_weekly_weeks=2,
        write_artifact=True,
        human_notes_path=human_notes,
        now=datetime(2026, 4, 5, 21, 0, 0),
    )

    assert review["summary"]["total_habit_count"] == 3
    assert review["summary"]["paused_count"] == 1
    assert review["summary"]["stale_count"] == 2
    assert [item["name"] for item in review["items"]] == ["每日写作", "每周复盘"]
    assert Path(review["output_path"]).exists()
    assert "LifeLog Habit Review" in Path(review["output_path"]).read_text(encoding="utf-8")


def test_habit_review_is_empty_when_active_habits_are_recent(tmp_path):
    db_path = str(tmp_path / "fact.db")
    habit = create_habit(
        db_path,
        name="每日散步",
        frequency="daily",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        checkin_date="2026-04-05",
        now=datetime(2026, 4, 5, 20, 0, 0),
    )

    review = execute(
        db_path,
        limit=10,
        now=datetime(2026, 4, 5, 21, 0, 0),
    )

    assert review["summary"]["stale_count"] == 0
    assert review["items"] == []
    assert "当前没有需要处理的陈旧 habit" in review["message"]
