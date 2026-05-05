"""Task reminder tests."""

from datetime import datetime

from services.app.task_reminders import execute
from services.taskforge.store import add_task_dependency, create_task


def test_task_reminders_surface_overdue_and_blocked_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    prerequisite = create_task(db_path, title="前置任务", priority="P2")
    blocked = create_task(db_path, title="被阻塞的高优先级任务", priority="P1")
    overdue = create_task(db_path, title="逾期任务", priority="P1", due_date="2026-03-30")
    add_task_dependency(db_path, blocked["id"], prerequisite["id"])

    reminders = execute(
        db_path,
        due_soon_days=2,
        stale_days=3,
        limit=10,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    reminder_types = {item["reminder_type"] for item in reminders["reminders"]}
    assert "blocked" in reminder_types
    assert "overdue" in reminder_types
    assert reminders["escalations"]
    assert "TaskForge Reminders" in reminders["message"]
