"""Weekly review lite across InfoStream and TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.app.task_commitments import summarize_weekly_commitments
from services.app.project_review import list_project_controls
from services.app.task_publish import write_taskforge_artifact
from services.app.task_artifacts import publish_task_review
from services.taskforge.store import (
    DEFAULT_FOCUS_BUDGET,
    summarize_infostream_window,
    summarize_taskforge_weekly,
)


def execute(
    db_path: str,
    *,
    human_notes_path: str,
    since_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Build and persist a weekly review markdown artifact."""
    current_time = (now or datetime.now().astimezone()).replace(microsecond=0)
    infostream = summarize_infostream_window(db_path, since_days=since_days, reference_now=current_time)
    taskforge = summarize_taskforge_weekly(
        db_path,
        since_days=since_days,
        reference_now=current_time,
    )
    # Consumer-side derived fields (not store responsibility)
    completed_count = taskforge["completed_count"]
    commitment_open_count = taskforge["open_count"]
    taskforge["commitment_open_count"] = commitment_open_count
    taskforge["commitment_completion_rate"] = (
        0.0 if commitment_open_count == 0 else round(completed_count / commitment_open_count, 3)
    )
    taskforge["backlog_pressure"] = _build_backlog_pressure(open_count=taskforge["open_count"])
    taskforge["commitment_ledger"] = summarize_weekly_commitments(db_path, now=current_time)
    project_controls = list_project_controls(db_path, limit=5)
    taskforge["next_week_commitments"] = _build_next_week_commitments(
        taskforge=taskforge,
        project_controls=project_controls,
    )
    period_label = f"{current_time.isocalendar().year}-W{current_time.isocalendar().week:02d}"
    markdown = render_weekly_review(
        period_label=period_label,
        generated_at=current_time.isoformat(),
        infostream=infostream,
        taskforge=taskforge,
        project_controls=project_controls,
    )
    output_path = _write_weekly_review(
        human_notes_path=human_notes_path,
        period_label=period_label,
        markdown=markdown,
    )
    return {
        "period_label": period_label,
        "generated_at": current_time.isoformat(),
        "infostream": infostream,
        "taskforge": taskforge,
        "project_controls": project_controls,
        "markdown": markdown,
        "output_path": str(output_path),
    }


def notify_weekly_review(
    *,
    bot_token: str,
    chat_id: str,
    review: dict,
) -> dict:
    """Send the weekly review summary to Telegram."""
    return publish_task_review(
        bot_token=bot_token,
        chat_id=chat_id,
        review=review,
    )


def render_weekly_review(
    *,
    period_label: str,
    generated_at: str,
    infostream: dict,
    taskforge: dict,
    project_controls: list[dict],
) -> str:
    """Render a human-readable weekly review."""
    lines = [
        f"# Weekly Review · {period_label}",
        "",
        f"- 生成时间：{generated_at}",
        "",
        "## InfoStream",
        "",
        f"- 成功晨报：{infostream['daily_success_count']} 次",
        f"- 紧急扫描：{infostream['urgent_success_count']} 次",
        f"- 失败运行：{infostream['failed_run_count']} 次",
        f"- 归档决策：{infostream['archive_decision_count']} 条",
        f"- Token 输入：{infostream['token_input_total']}",
        f"- Token 输出：{infostream['token_output_total']}",
        "",
        "## TaskForge",
        "",
        f"- 新增任务：{taskforge['created_count']} 个",
        f"- 完成任务：{taskforge['completed_count']} 个",
        (
            f"- 承诺 / 完成：{taskforge['commitment_open_count']} / {taskforge['completed_count']}"
            f" | 达成率: {taskforge['commitment_completion_rate']}"
        ),
        (
            f"- Ledger：承诺 {taskforge['commitment_ledger']['total_count']}"
            f" | 已完成 {taskforge['commitment_ledger']['completed_count']}"
            f" | 滚入下周 {taskforge['commitment_ledger']['rolled_over_count']}"
            f" | 放弃 {taskforge['commitment_ledger']['dropped_count']}"
        ),
        f"- 取消 / 放弃：{taskforge['cancelled_count']} 个",
        f"- 当前未完成：{taskforge['open_count']} 个",
        f"- 高优先级未完成：{taskforge['high_priority_open_count']} 个",
        f"- 逾期未完成：{taskforge['overdue_open_count']} 个",
        (
            f"- Backlog Pressure：{taskforge['backlog_pressure']['level']}"
            f" | 打开 {taskforge['backlog_pressure']['open_count']}"
            f" / 周容量 {taskforge['backlog_pressure']['weekly_capacity']}"
            f" | 溢出 {taskforge['backlog_pressure']['overflow_count']}"
        ),
        f"- 晨报任务完成率：{taskforge['briefing_completion_rate']}",
        "",
        "## Focus",
        "",
    ]
    if taskforge["focus_tasks"]:
        for item in taskforge["focus_tasks"]:
            line = f"- [{item['priority']}] {item['title']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    else:
        lines.append("- 本周没有未完成焦点任务。")

    lines.extend(["", "## Completed", ""])
    if taskforge["recent_done"]:
        for item in taskforge["recent_done"]:
            line = f"- {item['title']}"
            if item.get("completed_at"):
                line += f" | 完成于: {item['completed_at']}"
            lines.append(line)
    else:
        lines.append("- 本周没有记录到已完成任务。")

    lines.extend(["", "## Project Control", ""])
    if project_controls:
        for item in project_controls:
            project = item["project"]
            control = item["control"]
            lines.append(
                f"- [{project['priority']}] {project['name']} | 健康度: {control['health']} | 逾期: {control['overdue_count']} | 陈旧: {control['stale_open_count']}"
            )
    else:
        lines.append("- 当前没有活跃项目。")

    lines.extend(["", "## Next Week", ""])
    if taskforge["next_week_commitments"]:
        for item in taskforge["next_week_commitments"]:
            line = f"- [{item['priority']}] {item['title']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    else:
        lines.append("- 下周承诺尚未形成，优先从高优先级任务中收敛 1-3 项。")

    lines.extend(["", "## Next Week Suggestions", ""])
    for suggestion in _build_next_week_suggestions(taskforge=taskforge, project_controls=project_controls):
        lines.append(f"- {suggestion}")

    return "\n".join(lines).strip() + "\n"


def _write_weekly_review(
    *,
    human_notes_path: str,
    period_label: str,
    markdown: str,
):
    return write_taskforge_artifact(
        human_notes_path=human_notes_path,
        artifact_type="weekly",
        stem=period_label,
        content=markdown,
    )


def _build_next_week_suggestions(*, taskforge: dict, project_controls: list[dict]) -> list[str]:
    suggestions: list[str] = []
    if taskforge.get("overdue_open_count", 0):
        suggestions.append("先清理逾期任务，避免本周继续滚雪球。")
    if taskforge.get("high_priority_open_count", 0):
        suggestions.append("把高优先级任务压缩成 1-3 个明确推进项。")
    risky_projects = [
        item["project"]["name"]
        for item in project_controls
        if item["control"]["health"] in {"at_risk", "stalled"}
    ]
    if risky_projects:
        suggestions.append(f"优先处理这些项目的阻塞或停滞：{', '.join(risky_projects[:3])}。")
    if not suggestions:
        suggestions.append("维持当前节奏，把进行中的项目收尾到可交付状态。")
    return suggestions[:3]


def _build_backlog_pressure(*, open_count: int) -> dict:
    weekly_capacity = int(DEFAULT_FOCUS_BUDGET["max_commitments"])
    pressure_ratio = 0.0 if weekly_capacity <= 0 else round(open_count / weekly_capacity, 2)
    overflow_count = max(open_count - weekly_capacity, 0)
    level = "low"
    if pressure_ratio >= 2:
        level = "high"
    elif pressure_ratio > 1:
        level = "medium"
    return {
        "open_count": open_count,
        "weekly_capacity": weekly_capacity,
        "overflow_count": overflow_count,
        "pressure_ratio": pressure_ratio,
        "level": level,
    }


def _build_next_week_commitments(*, taskforge: dict, project_controls: list[dict]) -> list[dict]:
    commitments: list[dict] = []
    seen_titles: set[str] = set()
    for task in taskforge.get("focus_tasks", []):
        title = str(task.get("title", "") or "").strip()
        if not title or title in seen_titles:
            continue
        commitments.append(
            {
                "type": "task",
                "priority": task.get("priority", "P2"),
                "title": title,
                "due_date": task.get("due_date", ""),
            }
        )
        seen_titles.add(title)
        if len(commitments) >= 3:
            return commitments
    for item in project_controls:
        project = item.get("project", {}) or {}
        control = item.get("control", {}) or {}
        next_action = str(control.get("next_action", "") or "").strip()
        if not next_action:
            continue
        title = f"{project.get('name', '未命名项目')}: {next_action}"
        if title in seen_titles:
            continue
        commitments.append(
            {
                "type": "project",
                "priority": project.get("priority", "P2"),
                "title": title,
                "due_date": project.get("target_date", ""),
            }
        )
        seen_titles.add(title)
        if len(commitments) >= 3:
            break
    return commitments
