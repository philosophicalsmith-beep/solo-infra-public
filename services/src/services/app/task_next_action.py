"""Next-action and lifecycle compilers for TaskForge."""

from __future__ import annotations


def derive_project_lifecycle(*, project: dict, summary: dict, focus_tasks: list[dict]) -> str:
    """Map project state into a lightweight lifecycle stage."""
    status = str(project.get("status", "") or "")
    if status == "done":
        return "completed"
    if project.get("blocked_reason"):
        return "blocked"
    if int(summary.get("blocked_task_count", 0) or 0) > 0:
        return "blocked"
    if int(summary.get("in_progress_count", 0) or 0) > 0:
        return "executing"
    if int(summary.get("open_task_count", 0) or 0) == 0:
        return "dormant"
    if int(summary.get("stale_open_count", 0) or 0) > 0:
        return "stalled"
    if focus_tasks:
        return "queued"
    return "shaping"


def compile_project_next_action(*, project: dict, summary: dict, focus_tasks: list[dict], overdue_tasks: list[dict]) -> str:
    """Generate one next action when the project itself lacks one."""
    explicit = str(project.get("next_action", "") or "").strip()
    if explicit:
        return explicit
    if project.get("blocked_reason"):
        return f"先解除阻塞：{project['blocked_reason']}"
    if int(summary.get("blocked_task_count", 0) or 0) > 0 and focus_tasks:
        return f"先解除任务阻塞：{focus_tasks[0]['title']}"
    if overdue_tasks:
        return f"先收口逾期任务：{overdue_tasks[0]['title']}"
    if focus_tasks:
        return f"推进焦点任务：{focus_tasks[0]['title']}"
    if int(summary.get("open_task_count", 0) or 0) == 0:
        return "补一个可执行的下一步任务，避免项目空转。"
    return "把当前项目压缩成一个明确的下一步动作。"


def compile_task_next_action(*, task: dict, project: dict | None, child_tasks: list[dict], blockers: dict | None = None) -> str:
    """Generate one next action for a task execution brief."""
    if project and project.get("blocked_reason"):
        return f"先解除项目阻塞：{project['blocked_reason']}"
    blocker_summary = dict(blockers or {})
    if str(task.get("blocked_reason", "") or "").strip():
        return f"先解除任务阻塞：{task['blocked_reason']}"
    if blocker_summary.get("dependency_titles"):
        return f"先推动依赖任务：{blocker_summary['dependency_titles'][0]}"
    if task.get("status") == "pending":
        return "先开始任务，再进入执行。"
    pending_children = [item for item in child_tasks if item.get("status") not in {"done", "cancelled"}]
    if pending_children:
        return f"先推进子任务：{pending_children[0]['title']}"
    if task.get("due_date"):
        return f"围绕截止日期 {task['due_date']} 收口当前任务。"
    return "补一条新的进展备注，明确当前卡点或产出。"
