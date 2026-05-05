"""Task review and reminder helpers for TaskForge (pure read model).

[V4.5 Preserve / Limbs]
- This file is a TaskForge App Service read model.
- It belongs to the stable Limbs consumption boundary, not to runtime/control-plane shell logic.

This module returns a structured dict only.
- To write a human-readable artifact: call ``services.app.task_artifacts.write_review_artifact``
- To send to Telegram: call ``services.app.task_artifacts.publish_task_review``
"""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import list_projects, list_tasks, summarize_tasks
from services.taskforge.store import list_inbox_items, summarize_inbox
from services.taskforge.store import summarize_execution_classification


def execute(
    db_path: str,
    *,
    limit: int = 5,
    include_done: bool = False,
    due_soon_days: int = 3,
    now: datetime | None = None,
) -> dict:
    """Return a structured daily task review payload (read-only)."""
    current_time = (now or datetime.now().astimezone()).replace(microsecond=0)
    summary = summarize_tasks(db_path, due_soon_days=due_soon_days)
    focus_tasks = list_tasks(
        db_path,
        limit=limit,
        include_done=False,
    )
    overdue_tasks = list_tasks(
        db_path,
        limit=limit,
        overdue_only=True,
    )
    recent_done = list_tasks(
        db_path,
        status="done",
        limit=limit,
        include_done=True,
    ) if include_done else []
    inbox_summary = summarize_inbox(db_path)
    inbox_items = list_inbox_items(db_path, status="new", limit=min(limit, 5))
    daily_loop = build_daily_execution_loop(
        db_path,
        limit=limit,
        due_soon_days=due_soon_days,
        reference_now=current_time,
    )
    project_focus = list_projects(db_path, limit=3)
    return {
        "generated_at": current_time.isoformat(),
        "summary": summary,
        "focus_tasks": focus_tasks,
        "overdue_tasks": overdue_tasks,
        "recent_done": recent_done,
        "daily_loop": daily_loop,
        "project_focus": project_focus,
        "inbox_summary": inbox_summary,
        "inbox_items": inbox_items,
    }


def render_task_review(
    *,
    summary: dict,
    focus_tasks: list[dict],
    overdue_tasks: list[dict],
    recent_done: list[dict],
    daily_loop: dict,
    project_focus: list[dict],
    inbox_summary: dict,
    inbox_items: list[dict],
) -> str:
    """Render a Telegram-friendly task review."""
    lines = [
        "TaskForge 日报",
        "",
        (
            f"打开任务 {summary['open_count']} 个"
            f" | 进行中 {summary['in_progress_count']} 个"
            f" | 待办 {summary['pending_count']} 个"
        ),
        (
            f"逾期 {summary['overdue_count']} 个"
            f" | 今日到期 {summary['due_today_count']} 个"
            f" | {summary['due_soon_days']} 天内到期 {summary['due_soon_count']} 个"
        ),
        f"高优先级未完成 {summary['high_priority_open_count']} 个 | 去重任务 {summary['deduped_task_count']} 个",
        f"收件箱待分流 {inbox_summary['new_count']} 个 | 高优先级待分流 {inbox_summary['high_priority_new_count']} 个",
    ]

    if inbox_items:
        lines.extend(["", "收件箱待分流："])
        for item in inbox_items:
            lines.append(f"- [{item['priority']}] {item['title']}")

    if daily_loop["must_do_today"]:
        lines.extend(["", "今天必须处理："])
        lines.extend(_render_task_lines(daily_loop["must_do_today"]))

    if overdue_tasks:
        lines.extend(["", "逾期任务："])
        lines.extend(_render_task_lines(overdue_tasks))

    if daily_loop["should_progress_this_week"]:
        lines.extend(["", "本周应推进："])
        lines.extend(_render_task_lines(daily_loop["should_progress_this_week"]))

    if daily_loop["can_defer"]:
        lines.extend(["", "可暂缓："])
        lines.extend(_render_task_lines(daily_loop["can_defer"]))

    if project_focus:
        lines.extend(["", "项目焦点："])
        for project in project_focus:
            lines.append(
                f"- [{project['priority']}] {project['name']} | 状态: {project['status']} | 打开任务: {project.get('open_task_count', 0)}"
            )

    if recent_done:
        lines.extend(["", "最近完成："])
        lines.extend(_render_task_lines(recent_done))

    return "\n".join(lines).strip()


def build_daily_execution_loop(
    db_path: str,
    *,
    limit: int = 5,
    due_soon_days: int = 3,
    reference_now: datetime,
) -> dict:
    """Classify today's execution plan into must-do / should-progress / can-defer.

    Delegates entirely to ``summarize_execution_classification`` in store.py.
    The sole date comparison inside the classification uses ``reference_now``
    so callers can test with a fixed clock.
    """
    return summarize_execution_classification(
        db_path,
        limit=limit,
        reference_now=reference_now,
        due_soon_days=due_soon_days,
    )


def _render_task_lines(tasks: list[dict]) -> list[str]:
    rendered: list[str] = []
    for task in tasks:
        parts = [f"- [{task['priority']}] {task['title']}"]
        if task.get("status") and task["status"] != "pending":
            parts.append(f"状态: {task['status']}")
        if task.get("due_date"):
            parts.append(f"截止: {task['due_date']}")
        rendered.append(" | ".join(parts))
    return rendered
