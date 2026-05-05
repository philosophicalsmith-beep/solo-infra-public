"""Enhanced TaskForge reminder tests."""

from datetime import datetime

from services.app.task_reminders import format_overdue_telegram, get_overdue_summary
from services.taskforge.store import create_task


def test_critical_overdue_classified_correctly(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_task(db_path, title="严重逾期任务", priority="P1", due_date="2026-03-23")
    create_task(db_path, title="普通逾期任务", priority="P2", due_date="2026-03-30")

    summary = get_overdue_summary(db_path, now=datetime(2026, 4, 1, 9, 0, 0))

    assert [item["title"] for item in summary["critical"]] == ["严重逾期任务"]
    assert [item["title"] for item in summary["warning"]] == ["普通逾期任务"]
    assert summary["total_count"] == 2


def test_approaching_deadline_detected(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_task(db_path, title="今天必须完成", priority="P0", due_date="2026-04-01")
    create_task(db_path, title="明天再做", priority="P2", due_date="2026-04-02")

    summary = get_overdue_summary(db_path, now=datetime(2026, 4, 1, 9, 0, 0))

    assert [item["title"] for item in summary["approaching"]] == ["今天必须完成"]
    assert summary["total_count"] == 1


def test_no_overdue_returns_empty(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_task(db_path, title="下周处理", priority="P2", due_date="2026-04-08")
    create_task(db_path, title="已经完成", status="done", due_date="2026-03-20")

    summary = get_overdue_summary(db_path, now=datetime(2026, 4, 1, 9, 0, 0))

    assert summary == {
        "critical": [],
        "warning": [],
        "approaching": [],
        "total_count": 0,
    }


def test_telegram_format_readable(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_task(db_path, title="旧债", priority="P1", due_date="2026-03-20")
    create_task(db_path, title="今天收口", priority="P0", due_date="2026-04-01")

    summary = get_overdue_summary(db_path, now=datetime(2026, 4, 1, 9, 0, 0))
    message = format_overdue_telegram(summary)

    assert "TaskForge 逾期提醒" in message
    assert "Critical" in message
    assert "Approaching" in message
    assert "旧债" in message
    assert "今天收口" in message
