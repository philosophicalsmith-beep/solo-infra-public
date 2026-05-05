"""Reminder and escalation helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime, timedelta

from services.app.task_publish import write_taskforge_artifact
from services.taskforge.store import list_tasks, summarize_task_blockers, summarize_tasks, update_task_priority


def execute(
    db_path: str,
    *,
    due_soon_days: int = 3,
    stale_days: int = 5,
    limit: int = 10,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """Build TaskForge reminders and escalation signals."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    summary = summarize_tasks(db_path, due_soon_days=due_soon_days)
    overdue_summary = get_overdue_summary(db_path, now=current)
    tasks = list_tasks(db_path, include_done=False, limit=max(limit * 4, 20))
    # 排除已暂缓(snooze)的任务——暂缓期内不产生提醒
    today_iso = current.date().isoformat()
    tasks = [t for t in tasks if not (t.get("snooze_until") and t["snooze_until"] > today_iso)]
    reminders: list[dict] = []
    escalations: list[dict] = []
    for task in tasks:
        blocker = summarize_task_blockers(db_path, task["id"])
        reminder = _build_primary_reminder(
            task=task,
            blocker=blocker,
            due_soon_days=due_soon_days,
            stale_days=stale_days,
            now=current,
        )
        if reminder is None:
            continue
        reminders.append(reminder)
        if reminder["severity"] == "high":
            escalations.append(reminder)
    reminders = sorted(reminders, key=_reminder_sort_key)[: max(int(limit), 1)]
    escalations = sorted(escalations, key=_reminder_sort_key)[: max(int(limit), 1)]
    message = render_task_reminders(
        generated_at=current.isoformat(),
        summary=summary,
        reminders=reminders,
        escalations=escalations,
    )
    result = {
        "generated_at": current.isoformat(),
        "summary": summary,
        "overdue_summary": overdue_summary,
        "reminders": reminders,
        "escalations": escalations,
        "message": message,
        "telegram_message": format_overdue_telegram(overdue_summary),
    }
    if write_artifact:
        stem = current.strftime("%Y%m%d")
        output_path = write_taskforge_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="reminders",
            stem=stem,
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    return result


def render_task_reminders(*, generated_at: str, summary: dict, reminders: list[dict], escalations: list[dict]) -> str:
    """Render one reminder digest."""
    lines = [
        "# TaskForge Reminders",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 打开任务 {summary['open_count']} | 逾期 {summary['overdue_count']}"
            f" | 今日到期 {summary['due_today_count']} | 即将到期 {summary['due_soon_count']}"
        ),
        (
            f"- 高优先级未完成 {summary['high_priority_open_count']}"
            f" | 阻塞任务 {summary.get('blocked_count', 0)}"
            f" | 重复任务 {summary.get('recurring_open_count', 0)}"
        ),
    ]
    if escalations:
        lines.extend(["", "## Escalations", ""])
        for item in escalations:
            lines.append(f"- [{item['severity']}] {item['title']} | {item['reason']}")
    if reminders:
        lines.extend(["", "## Reminders", ""])
        for item in reminders:
            line = f"- [{item['severity']}] [{item['priority']}] {item['title']} | {item['reason']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    else:
        lines.extend(["", "## Reminders", "", "- 当前没有需要提醒的任务。"])
    return "\n".join(lines).strip()


def get_overdue_summary(db_path: str, now: datetime | None = None) -> dict:
    """Return overdue tasks grouped by severity tiers for push channels."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    active_tasks = list_tasks(db_path, include_done=False, limit=200)
    today_iso = current.date().isoformat()
    active_tasks = [task for task in active_tasks if not (task.get("snooze_until") and task["snooze_until"] > today_iso)]

    summary = {
        "critical": [],
        "warning": [],
        "approaching": [],
        "total_count": 0,
    }
    for task in active_tasks:
        due_text = str(task.get("due_date", "") or "")
        if not due_text:
            continue
        try:
            due_date = datetime.fromisoformat(f"{due_text}T00:00:00").date()
        except ValueError:
            continue

        overdue_days = (current.date() - due_date).days
        if overdue_days > 7:
            summary["critical"].append(_build_overdue_summary_item(task=task, tier="critical", overdue_days=overdue_days))
            continue
        if 1 <= overdue_days <= 7:
            summary["warning"].append(_build_overdue_summary_item(task=task, tier="warning", overdue_days=overdue_days))
            continue

        hours_until_due = _hours_until_due_end(current=current, due_date=due_date)
        if 0 <= hours_until_due <= 24:
            summary["approaching"].append(
                _build_overdue_summary_item(task=task, tier="approaching", hours_until_due=hours_until_due)
            )

    for key in ("critical", "warning", "approaching"):
        summary[key] = sorted(summary[key], key=_overdue_bucket_sort_key)
    summary["total_count"] = sum(len(summary[key]) for key in ("critical", "warning", "approaching"))
    return summary


def format_overdue_telegram(summary: dict) -> str:
    """Format overdue summary into a Telegram-friendly plain text digest."""
    if int(summary.get("total_count", 0) or 0) == 0:
        return "TaskForge 逾期提醒\n\n当前没有逾期或 24 小时内到期的任务。"

    lines = ["TaskForge 逾期提醒", ""]
    sections = (
        ("Critical", "严重逾期（>7 天）", summary.get("critical", []), "已逾期"),
        ("Warning", "一般逾期（1-7 天）", summary.get("warning", []), "已逾期"),
        ("Approaching", "24 小时内到期", summary.get("approaching", []), "剩余"),
    )
    for label, description, items, metric_prefix in sections:
        if not items:
            continue
        lines.append(f"{label} | {description}")
        for item in items:
            metric = (
                f"{metric_prefix} {item['overdue_days']} 天"
                if label != "Approaching"
                else f"{metric_prefix} {item['hours_until_due']} 小时"
            )
            lines.append(f"- [{item['priority']}] {item['title']} | {metric} | 截止 {item['due_date']}")
        lines.append("")
    return "\n".join(lines).strip()


def _build_primary_reminder(*, task: dict, blocker: dict, due_soon_days: int, stale_days: int, now: datetime) -> dict | None:
    today = now.date()
    due_text = str(task.get("due_date", "") or "")
    due_date = datetime.fromisoformat(f"{due_text}T00:00:00").date() if due_text else None
    updated_text = str(task.get("updated_at", "") or "")
    updated_at = _normalize_comparable_datetime(datetime.fromisoformat(updated_text)) if updated_text else _normalize_comparable_datetime(now)
    stale_cutoff = _normalize_comparable_datetime(now) - timedelta(days=max(int(stale_days), 1))
    if blocker["is_blocked"]:
        reason = blocker["blocked_reason"] or f"仍被 {', '.join(blocker['dependency_titles'][:2])} 阻塞"
        severity = "high" if task.get("priority") in {"P0", "P1"} else "medium"
        return _build_reminder_item(task=task, reminder_type="blocked", severity=severity, reason=reason)
    if due_date and due_date < today:
        return _build_reminder_item(task=task, reminder_type="overdue", severity="high", reason="已经逾期，需要立即处理")
    if due_date and due_date == today:
        return _build_reminder_item(task=task, reminder_type="due_today", severity="high", reason="今天到期，必须收口")
    if due_date and due_date <= (today + timedelta(days=max(int(due_soon_days), 0))):
        return _build_reminder_item(task=task, reminder_type="due_soon", severity="medium", reason="即将到期，应尽快推进")
    if task.get("status") == "in_progress" and updated_at <= stale_cutoff:
        return _build_reminder_item(task=task, reminder_type="stale_progress", severity="medium", reason="进行中但长时间无进展更新")
    if task.get("priority") in {"P0", "P1"} and updated_at <= stale_cutoff:
        return _build_reminder_item(task=task, reminder_type="high_priority_stale", severity="medium", reason="高优先级任务最近没有推进")
    return None


def _build_reminder_item(*, task: dict, reminder_type: str, severity: str, reason: str) -> dict:
    return {
        "task_id": task["id"],
        "title": task["title"],
        "priority": task["priority"],
        "status": task["status"],
        "due_date": task.get("due_date", ""),
        "reminder_type": reminder_type,
        "severity": severity,
        "reason": reason,
    }


def _build_overdue_summary_item(
    *,
    task: dict,
    tier: str,
    overdue_days: int | None = None,
    hours_until_due: int | None = None,
) -> dict:
    item = {
        "task_id": task["id"],
        "title": task["title"],
        "priority": task["priority"],
        "status": task["status"],
        "due_date": task.get("due_date", ""),
        "tier": tier,
    }
    if overdue_days is not None:
        item["overdue_days"] = overdue_days
    if hours_until_due is not None:
        item["hours_until_due"] = hours_until_due
    return item


def _hours_until_due_end(*, current: datetime, due_date) -> int:
    due_end = datetime.combine(due_date, datetime.max.time()).replace(microsecond=0)
    return max(int((due_end - _normalize_comparable_datetime(current)).total_seconds() // 3600), 0)


def _overdue_bucket_sort_key(item: dict) -> tuple[object, ...]:
    return (
        str(item.get("due_date", "") or ""),
        str(item.get("priority", "") or ""),
        str(item.get("title", "") or ""),
    )


def _reminder_sort_key(item: dict) -> tuple[object, ...]:
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    return (
        severity_rank.get(str(item.get("severity", "") or ""), 9),
        0 if item.get("due_date") else 1,
        str(item.get("due_date", "") or ""),
        str(item.get("priority", "") or ""),
    )


def _normalize_comparable_datetime(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def apply_priority_escalation(
    db_path: str,
    *,
    now: datetime | None = None,
) -> dict:
    """自动优先级升级 + 停滞任务建议。

    规则:
    - 距截止 ≤2 天且优先级低于 P1 → 自动提升到 P1
    - ≥7 天无更新的 pending 任务 → 生成"还需要吗"建议
    """
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    today = current.date()
    tasks = list_tasks(db_path, include_done=False, limit=100)
    # 排除已暂缓(snooze)的任务——暂缓期内不自动升级
    today_iso = today.isoformat()
    tasks = [t for t in tasks if not (t.get("snooze_until") and t["snooze_until"] > today_iso)]
    auto_escalated: list[dict] = []
    stale_recommendations: list[dict] = []

    for task in tasks:
        due_text = str(task.get("due_date", "") or "")
        if due_text:
            try:
                due_date = datetime.fromisoformat(f"{due_text}T00:00:00").date()
                days_until_due = (due_date - today).days
                if days_until_due <= 2 and task["priority"] not in ("P0", "P1"):
                    old_priority = task["priority"]
                    update_task_priority(db_path, task["id"], priority="P1", now=now)
                    auto_escalated.append({
                        "task_id": task["id"],
                        "title": task["title"],
                        "old_priority": old_priority,
                        "new_priority": "P1",
                        "reason": f"距截止日仅剩 {days_until_due} 天",
                    })
            except ValueError:
                pass

        # 超过 7 天无更新的 pending 任务生成建议
        updated_text = str(task.get("updated_at", "") or "")
        if updated_text and task.get("status") == "pending":
            try:
                updated_at = _normalize_comparable_datetime(datetime.fromisoformat(updated_text))
                days_stale = (_normalize_comparable_datetime(current) - updated_at).days
                if days_stale >= 7:
                    stale_recommendations.append({
                        "task_id": task["id"],
                        "title": task["title"],
                        "days_stale": days_stale,
                        "recommendation": "还需要这个任务吗？考虑取消或推迟。",
                    })
            except ValueError:
                pass

    return {
        "generated_at": current.isoformat(),
        "auto_escalated": auto_escalated,
        "stale_recommendations": stale_recommendations,
    }
