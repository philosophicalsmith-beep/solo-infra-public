"""Task memory summarization helpers.

[V4.5 Preserve / Limbs]
- This file is a stable TaskForge task-memory read model.
- Keep memory summarization here; do not re-implement it in CLI/runtime/control-plane shells.
"""

from __future__ import annotations

from services.taskforge.store import get_task, list_task_events


def execute(
    db_path: str,
    *,
    task_id: str,
    limit: int = 20,
) -> dict:
    """Build a structured task memory digest."""
    task = get_task(db_path, task_id)
    if task is None:
        raise KeyError(f"任务不存在: {task_id}")
    events = list_task_events(db_path, task_id, limit=limit)
    summary = summarize_task_memory(events)
    return {
        "task": task,
        "events": events,
        "summary": summary,
    }


def summarize_task_memory(events: list[dict]) -> dict:
    """Summarize timeline events into stable memory buckets."""
    status_changes = [item for item in events if item["event_type"] == "task_status_changed"]
    notes = [item for item in events if item["event_type"] == "task_noted"]
    decisions = [item for item in events if item["event_type"] in {"task_completed_by_cycle", "task_delegated"}]
    recent_note = notes[0]["payload"].get("note", "") if notes else ""
    latest_status = ""
    if status_changes:
        latest_status = str(status_changes[0]["payload"].get("to_status", "") or "")
    return {
        "event_count": len(events),
        "status_change_count": len(status_changes),
        "note_count": len(notes),
        "decision_count": len(decisions),
        "latest_status": latest_status,
        "recent_note": recent_note,
    }
