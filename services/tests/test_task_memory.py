"""Task memory tests."""

from services.app.task_memory import execute, summarize_task_memory
from services.taskforge.store import create_task, set_task_progress_note, start_task


def test_task_memory_execute_builds_summary(tmp_path):
    db_path = str(tmp_path / "fact.db")
    task = create_task(db_path, title="推进记忆系统", priority="P1")
    start_task(db_path, task["id"])
    set_task_progress_note(db_path, task["id"], note="已经补完 memory digest")

    memory = execute(db_path, task_id=task["id"], limit=10)

    assert memory["summary"]["event_count"] >= 3
    assert memory["summary"]["note_count"] == 1
    assert memory["summary"]["recent_note"] == "已经补完 memory digest"


def test_summarize_task_memory_handles_empty_events():
    summary = summarize_task_memory([])

    assert summary["event_count"] == 0
    assert summary["latest_status"] == ""
