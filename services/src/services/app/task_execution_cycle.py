"""Deterministic task execution cycle helpers for agent use."""

from __future__ import annotations

from services.app.task_delegation import execute as build_task_execution_brief
from services.taskforge.store import append_task_event, complete_task, get_task, list_tasks, set_task_progress_note, start_task


def plan_cycle(
    db_path: str,
    *,
    task_id: str,
) -> dict:
    """Plan the next deterministic execution action for one task."""
    brief = build_task_execution_brief(db_path, task_id=task_id)
    task = brief["task"]
    child_tasks = brief["child_tasks"]
    pending_children = [item for item in child_tasks if item["status"] not in {"done", "cancelled"}]
    action = "hold"
    reason = "维持当前状态"
    if task["status"] == "pending":
        action = "start"
        reason = "任务还未开始"
    elif not task.get("progress_note"):
        action = "note"
        reason = "缺少最新进展备注"
    elif task["status"] == "in_progress" and not pending_children:
        action = "complete"
        reason = "主任务进行中且没有未完成子任务"
    elif pending_children:
        action = "delegate_followup"
        reason = f"仍有 {len(pending_children)} 个未完成子任务"
    return {
        "task_id": task_id,
        "recommended_action": action,
        "reason": reason,
        "brief": brief,
    }


def execute_cycle(
    db_path: str,
    *,
    task_id: str,
    note: str = "",
    complete_when_ready: bool = False,
) -> dict:
    """Execute one guarded task cycle with at most one state transition and one note."""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    actions: list[str] = []
    task = current
    if task["status"] == "pending":
        task = start_task(db_path, task_id)
        actions.append("started")
    if note.strip():
        task = set_task_progress_note(db_path, task_id, note=note.strip())
        actions.append("noted")
    pending_children = [
        item for item in list_tasks(db_path, parent_task_id=task_id, limit=50, include_done=True)
        if item["status"] not in {"done", "cancelled"}
    ]
    if complete_when_ready and task["status"] == "in_progress" and not pending_children:
        task = complete_task(db_path, task_id)
        append_task_event(
            db_path,
            task_id=task_id,
            event_type="task_completed_by_cycle",
            payload={"reason": "complete_when_ready"},
        )
        actions.append("completed")
    return {
        "task": task,
        "actions": actions,
        "open_child_count": len(pending_children),
        "cycle_plan": plan_cycle(db_path, task_id=task_id),
    }
