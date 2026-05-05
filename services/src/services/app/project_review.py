"""Project control review helpers for TaskForge."""

from __future__ import annotations

from services.taskforge.store import (
    list_project_controls as _store_list_project_controls,
    summarize_project,
    summarize_project_control,
)


def execute(
    db_path: str,
    *,
    project_id: str,
    limit: int = 5,
) -> dict:
    """Return one project control view with lightweight diagnostics."""
    review = summarize_project(db_path, project_id, limit=limit)
    review["control"] = summarize_project_control(db_path, project_id=project_id, limit=limit)
    return review


def list_project_controls(
    db_path: str,
    *,
    limit: int = 5,
) -> list[dict]:
    """Return lightweight control summaries for multiple projects."""
    return _store_list_project_controls(db_path, limit=limit)


def build_project_control(review: dict) -> dict:
    """Derive project-level control signals (backward-compatible wrapper).

    Delegates to the store-level ``summarize_project_control`` contract so that
    the derivation logic lives in a single canonical place.
    """
    project = dict(review.get("project", {}) or {})
    project_id = project.get("id", "")
    if not project_id:
        # Fallback for unit tests that construct synthetic review dicts
        return _build_control_from_review_dict(review)
    return summarize_project_control(db_path="", project_id=project_id, limit=0)


def _build_control_from_review_dict(review: dict) -> dict:
    """Derive control signals from a raw review dict (test-only path)."""
    from services.app.task_next_action import compile_project_next_action, derive_project_lifecycle

    summary = dict(review.get("summary", {}) or {})
    focus_tasks = list(review.get("focus_tasks", []) or [])
    overdue_tasks = list(review.get("overdue_tasks", []) or [])
    project = dict(review.get("project", {}) or {})
    has_next_action = bool(focus_tasks)
    health = "on_track"
    if overdue_tasks:
        health = "at_risk"
    elif project.get("blocked_reason"):
        health = "blocked"
    elif int(summary.get("blocked_task_count", 0) or 0) > 0:
        health = "blocked"
    elif summary.get("stale_open_count", 0):
        health = "stalled"
    elif not has_next_action and summary.get("open_task_count", 0) == 0 and project.get("status") == "active":
        health = "idle"
    return {
        "health": health,
        "lifecycle_stage": derive_project_lifecycle(project=project, summary=summary, focus_tasks=focus_tasks),
        "has_next_action": has_next_action,
        "overdue_count": len(overdue_tasks),
        "stale_open_count": int(summary.get("stale_open_count", 0) or 0),
        "focus_count": len(focus_tasks),
        "blocked_task_count": int(summary.get("blocked_task_count", 0) or 0),
        "blocked_reason": str(project.get("blocked_reason", "") or ""),
        "next_action": compile_project_next_action(
            project=project,
            summary=summary,
            focus_tasks=focus_tasks,
            overdue_tasks=overdue_tasks,
        ),
    }


def render_project_review(review: dict) -> str:
    """Render one project control summary."""
    project = review["project"]
    summary = review["summary"]
    control = review["control"]
    lines = [
        f"Project Review · {project['name']}",
        "",
        (
            f"状态: {project['status']} | 优先级: {project.get('priority', 'P2')}"
            f" | 健康度: {control['health']} | 生命周期: {control['lifecycle_stage']}"
            f" | Owner: {project.get('owner', '') or '未设置'}"
        ),
        f"总任务 {summary['task_count']} | 打开 {summary['open_task_count']} | 进行中 {summary['in_progress_count']} | 完成 {summary['done_task_count']}",
        f"逾期 {control['overdue_count']} | 阻塞任务 {control['blocked_task_count']} | 陈旧未完成 {control['stale_open_count']}",
    ]
    if project.get("milestone") or project.get("weekly_goal") or project.get("next_action"):
        lines.extend(["", "项目操作系统："])
        if project.get("milestone"):
            lines.append(f"- 里程碑: {project['milestone']}")
        if project.get("weekly_goal"):
            lines.append(f"- 本周目标: {project['weekly_goal']}")
        if project.get("next_action"):
            lines.append(f"- 下一步: {project['next_action']}")
    if project.get("blocked_reason"):
        lines.extend(["", "阻塞原因：", f"- {project['blocked_reason']}"])
    if review["focus_tasks"]:
        lines.extend(["", "下一步动作："])
        for task in review["focus_tasks"]:
            line = f"- [{task['priority']}] {task['title']}"
            if task.get("due_date"):
                line += f" | 截止: {task['due_date']}"
            lines.append(line)
    if review["overdue_tasks"]:
        lines.extend(["", "阻塞项："])
        for task in review["overdue_tasks"]:
            lines.append(f"- {task['title']} | 截止: {task.get('due_date', '')}")
    return "\n".join(lines).strip()
