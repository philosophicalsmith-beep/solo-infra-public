"""Task delegation and execution brief helpers."""

from __future__ import annotations

from services.app.task_memory import summarize_task_memory
from services.app.task_next_action import compile_task_next_action
from services.taskforge.store import (
    create_subtask,
    get_project,
    get_task,
    list_task_dependencies,
    list_task_events,
    list_tasks,
    summarize_task_blockers,
)


def execute(
    db_path: str,
    *,
    task_id: str,
    event_limit: int = 8,
    child_limit: int = 8,
) -> dict:
    """Build one execution brief for a task."""
    task = get_task(db_path, task_id)
    if task is None:
        raise KeyError(f"任务不存在: {task_id}")
    project = get_project(db_path, task["project_id"]) if task.get("project_id") else None
    child_tasks = list_tasks(
        db_path,
        parent_task_id=task_id,
        limit=child_limit,
        include_done=True,
    )
    recent_events = list_task_events(db_path, task_id, limit=event_limit)
    blocker_summary = summarize_task_blockers(db_path, task_id)
    memory_summary = summarize_task_memory(recent_events)
    child_summary = summarize_child_tasks(child_tasks)
    dependencies = list_task_dependencies(db_path, task_id, include_resolved=True, limit=child_limit)
    next_action = compile_task_next_action(task=task, project=project, child_tasks=child_tasks, blockers=blocker_summary)
    suggested_actions = build_suggested_actions(
        task=task,
        project=project,
        child_tasks=child_tasks,
        next_action=next_action,
        blocker_summary=blocker_summary,
    )
    message = render_execution_brief(
        task=task,
        project=project,
        child_tasks=child_tasks,
        dependencies=dependencies,
        recent_events=recent_events,
        memory_summary=memory_summary,
        child_summary=child_summary,
        blocker_summary=blocker_summary,
        next_action=next_action,
        suggested_actions=suggested_actions,
    )
    return {
        "task": task,
        "project": project,
        "child_tasks": child_tasks,
        "dependencies": dependencies,
        "child_summary": child_summary,
        "recent_events": recent_events,
        "memory_summary": memory_summary,
        "blocker_summary": blocker_summary,
        "next_action": next_action,
        "suggested_actions": suggested_actions,
        "message": message,
    }


def delegate_task(
    db_path: str,
    *,
    task_id: str,
    title: str,
    description: str = "",
    priority: str = "",
    due_date: str = "",
) -> dict:
    """Create a child task under one parent task."""
    subtask = create_subtask(
        db_path,
        task_id,
        title=title,
        description=description,
        priority=priority or None,
        due_date=due_date or None,
    )
    return {
        "task_id": task_id,
        "subtask": subtask,
    }


def build_suggested_actions(
    *,
    task: dict,
    project: dict | None,
    child_tasks: list[dict],
    next_action: str,
    blocker_summary: dict | None = None,
) -> list[str]:
    """Derive a small set of execution suggestions."""
    suggestions: list[str] = [next_action]
    blockers = dict(blocker_summary or {})
    if project and project.get("blocked_reason"):
        suggestions.append(f"先处理项目阻塞：{project['blocked_reason']}")
    if blockers.get("dependency_titles"):
        suggestions.append(f"先推动依赖：{blockers['dependency_titles'][0]}")
    if task.get("status") == "pending":
        suggestions.append("先把主任务切到 in_progress，再开始执行。")
    if not child_tasks and task.get("priority") in {"P0", "P1"}:
        suggestions.append("把高优先级任务拆成 1-3 个子任务，降低执行阻力。")
    if not task.get("progress_note"):
        suggestions.append("补一条进展备注，避免下次进入任务时失忆。")
    if task.get("due_date"):
        suggestions.append(f"围绕截止日期 {task['due_date']} 倒排今天的动作。")
    if not suggestions:
        suggestions.append("延续当前节奏，优先把已有子任务收口。")
    return suggestions[:4]


def summarize_child_tasks(child_tasks: list[dict]) -> dict:
    """Build a lightweight child-task progress summary."""
    total = len(child_tasks)
    done_count = len([item for item in child_tasks if item["status"] == "done"])
    open_count = len([item for item in child_tasks if item["status"] not in {"done", "cancelled"}])
    return {
        "total_count": total,
        "done_count": done_count,
        "open_count": open_count,
        "completion_rate": 0.0 if total == 0 else round(done_count / total, 3),
    }


def render_execution_brief(
    *,
    task: dict,
    project: dict | None,
    child_tasks: list[dict],
    dependencies: list[dict],
    recent_events: list[dict],
    memory_summary: dict,
    child_summary: dict,
    blocker_summary: dict,
    next_action: str,
    suggested_actions: list[str],
) -> str:
    """Render a concise execution brief."""
    lines = [
        f"Task Execution Brief · {task['title']}",
        "",
        f"状态: {task['status']} | 优先级: {task['priority']}",
    ]
    if task.get("due_date"):
        lines.append(f"截止: {task['due_date']}")
    if project:
        lines.append(
            f"项目: {project['name']} | 里程碑: {project.get('milestone', '') or '未设置'} | 下一步: {project.get('next_action', '') or '未设置'}"
        )
    lines.extend(
        [
            f"建议下一步: {next_action}",
            (
                f"记忆摘要: 事件 {memory_summary['event_count']} 条"
                f" | 备注 {memory_summary['note_count']} 条"
                f" | 最近状态 {memory_summary['latest_status'] or task['status']}"
            ),
            (
                f"子任务进度: 总计 {child_summary['total_count']}"
                f" | 已完成 {child_summary['done_count']}"
                f" | 未完成 {child_summary['open_count']}"
                f" | 完成率 {child_summary['completion_rate']}"
            ),
            (
                f"阻塞摘要: 外部阻塞 {'有' if blocker_summary['blocked_reason'] else '无'}"
                f" | 未完成依赖 {blocker_summary['dependency_count']}"
            ),
        ]
    )
    if dependencies:
        lines.extend(["", "依赖："])
        for item in dependencies:
            lines.append(f"- {item['task']['title']} | 状态: {item['task']['status']}")
    if child_tasks:
        lines.extend(["", "子任务："])
        for item in child_tasks:
            lines.append(f"- [{item['priority']}] {item['title']} | 状态: {item['status']}")
    if recent_events:
        lines.extend(["", "最近记忆："])
        for event in recent_events:
            lines.append(f"- {event['event_type']} | {event['created_at']}")
    if suggested_actions:
        lines.extend(["", "建议动作："])
        for item in suggested_actions:
            lines.append(f"- {item}")
    return "\n".join(lines).strip()
