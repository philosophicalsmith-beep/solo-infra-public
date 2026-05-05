"""LifeLog 习惯追踪测试。"""

from datetime import datetime

from services.lifelog.habits import (
    check_in_habit,
    create_habit,
    list_habit_logs,
    list_habits,
    summarize_weekly_habits,
    update_habit,
)


def test_create_habit_is_idempotent_by_name(tmp_path):
    db_path = str(tmp_path / "fact.db")

    first = create_habit(
        db_path,
        name="每日阅读",
        frequency="daily",
        target_count=1,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    second = create_habit(
        db_path,
        name="每日阅读",
        frequency="daily",
        target_count=3,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    habits = list_habits(db_path, limit=10, now=datetime(2026, 4, 1, 10, 0, 0))
    assert first["id"] == second["id"]
    assert len(habits) == 1
    assert habits[0]["name"] == "每日阅读"
    assert habits[0]["target_count"] == 1


def test_check_in_habit_accumulates_quantity_and_updates_streak(tmp_path):
    db_path = str(tmp_path / "fact.db")
    habit = create_habit(
        db_path,
        name="深度工作",
        target_count=2,
        now=datetime(2026, 4, 1, 8, 0, 0),
    )

    check_in_habit(
        db_path,
        habit_id=habit["id"],
        quantity=1,
        checkin_date="2026-04-01",
        now=datetime(2026, 4, 1, 20, 0, 0),
    )
    result = check_in_habit(
        db_path,
        habit_name="深度工作",
        quantity=1,
        checkin_date="2026-04-01",
        note="补足两段番茄钟",
        now=datetime(2026, 4, 1, 21, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        quantity=2,
        checkin_date="2026-04-02",
        now=datetime(2026, 4, 2, 21, 0, 0),
    )
    refreshed = list_habits(db_path, limit=10, now=datetime(2026, 4, 2, 22, 0, 0))[0]

    assert result["log"]["quantity"] == 2
    assert result["log"]["note"] == "补足两段番茄钟"
    assert result["completed_for_period"] is True
    assert refreshed["checked_today"] is True
    assert refreshed["current_streak"] == 2
    assert refreshed["weekly_checkins"] == 4


def test_summarize_weekly_habits_handles_daily_and_weekly_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    daily = create_habit(
        db_path,
        name="每日复盘",
        frequency="daily",
        target_count=1,
        now=datetime(2026, 3, 29, 8, 0, 0),
    )
    weekly = create_habit(
        db_path,
        name="每周运动三次",
        frequency="weekly",
        target_count=3,
        now=datetime(2026, 3, 29, 9, 0, 0),
    )

    for log_date in ("2026-03-29", "2026-03-30", "2026-03-31", "2026-04-01", "2026-04-02", "2026-04-03"):
        check_in_habit(
            db_path,
            habit_id=daily["id"],
            quantity=1,
            checkin_date=log_date,
            now=datetime(2026, 4, 3, 22, 0, 0),
        )
    for log_date in ("2026-03-31", "2026-04-02", "2026-04-03"):
        check_in_habit(
            db_path,
            habit_id=weekly["id"],
            quantity=1,
            checkin_date=log_date,
            now=datetime(2026, 4, 3, 22, 0, 0),
        )

    summary = summarize_weekly_habits(
        db_path,
        since_days=7,
        now=datetime(2026, 4, 3, 22, 0, 0),
    )

    assert summary["summary"]["active_habit_count"] == 2
    assert summary["summary"]["checked_habit_count"] == 2
    assert summary["summary"]["total_checkins"] == 9
    assert summary["summary"]["best_streak_days"] == 6
    assert summary["summary"]["completion_rate"] == 1.0
    assert [item["name"] for item in summary["items"]] == ["每日复盘", "每周运动三次"]
    assert summary["items"][1]["completion_ratio"] == 1.0


def test_update_habit_can_rename_pause_and_archive(tmp_path):
    db_path = str(tmp_path / "fact.db")
    habit = create_habit(
        db_path,
        name="旧名称",
        frequency="daily",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )

    paused = update_habit(
        db_path,
        habit_id=habit["id"],
        name="新名称",
        frequency="weekly",
        target_count=3,
        status="paused",
        notes="改成每周型",
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    archived = update_habit(
        db_path,
        habit_name="新名称",
        status="archived",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    all_habits = list_habits(db_path, status="all", limit=10, now=datetime(2026, 4, 3, 10, 0, 0))

    assert paused["name"] == "新名称"
    assert paused["frequency"] == "weekly"
    assert paused["target_count"] == 3
    assert paused["status"] == "paused"
    assert paused["notes"] == "改成每周型"
    assert archived["status"] == "archived"
    assert archived["archived_at"] != ""
    assert all_habits[0]["name"] == "新名称"


def test_list_habit_logs_returns_recent_logs_desc(tmp_path):
    db_path = str(tmp_path / "fact.db")
    habit = create_habit(
        db_path,
        name="冥想",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_id=habit["id"],
        checkin_date="2026-04-01",
        note="早晨完成",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    check_in_habit(
        db_path,
        habit_name="冥想",
        checkin_date="2026-04-03",
        note="晚上完成",
        now=datetime(2026, 4, 3, 21, 0, 0),
    )

    logs = list_habit_logs(db_path, habit_id=habit["id"], limit=10)
    habits = list_habits(db_path, limit=10, now=datetime(2026, 4, 3, 22, 0, 0))

    assert [item["log_date"] for item in logs] == ["2026-04-03", "2026-04-01"]
    assert logs[0]["note"] == "晚上完成"
    assert habits[0]["last_checkin_at"] == "2026-04-03"
