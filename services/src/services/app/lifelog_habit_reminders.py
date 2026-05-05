"""LifeLog habit reminder 读模型。"""

from __future__ import annotations

from datetime import datetime

from services.app.lifelog_publish import write_lifelog_artifact
from services.lifelog.habits import list_habits


def execute(
    db_path: str,
    *,
    limit: int = 10,
    daily_nudge_hour: int = 20,
    weekly_nudge_weekday: int = 5,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """构建 habit reminder 摘要。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_limit = max(int(limit or 10), 1)
    habits = list_habits(db_path, status="active", limit=max(normalized_limit * 5, 20), now=current)
    reminders: list[dict] = []
    escalations: list[dict] = []

    for habit in habits:
        reminder = _build_habit_reminder(
            habit=habit,
            now=current,
            daily_nudge_hour=max(int(daily_nudge_hour or 20), 0),
            weekly_nudge_weekday=min(max(int(weekly_nudge_weekday or 5), 1), 7),
        )
        if reminder is None:
            continue
        reminders.append(reminder)
        if reminder["severity"] == "high":
            escalations.append(reminder)

    reminders = sorted(reminders, key=_reminder_sort_key)[:normalized_limit]
    escalations = sorted(escalations, key=_reminder_sort_key)[:normalized_limit]
    summary = {
        "active_habit_count": len(habits),
        "checked_current_period_count": sum(1 for item in habits if item["checked_current_period"]),
        "reminder_count": len(reminders),
        "escalation_count": len(escalations),
    }
    message = render_habit_reminders(
        generated_at=current.isoformat(),
        summary=summary,
        reminders=reminders,
        escalations=escalations,
    )
    result = {
        "generated_at": current.isoformat(),
        "summary": summary,
        "reminders": reminders,
        "escalations": escalations,
        "message": message,
    }
    if write_artifact:
        output_path = write_lifelog_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="reminders",
            stem=current.strftime("%Y%m%d"),
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    return result


def render_habit_reminders(*, generated_at: str, summary: dict, reminders: list[dict], escalations: list[dict]) -> str:
    """渲染 habit reminder Markdown。"""
    lines = [
        "# LifeLog Habit Reminders",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 活跃习惯 {summary['active_habit_count']}"
            f" | 当前周期已完成 {summary['checked_current_period_count']}"
            f" | 待提醒 {summary['reminder_count']}"
            f" | 升级提醒 {summary['escalation_count']}"
        ),
    ]
    if escalations:
        lines.extend(["", "## Escalations", ""])
        for item in escalations:
            lines.append(f"- [{item['severity']}] {item['name']} | {item['reason']}")
    if reminders:
        lines.extend(["", "## Reminders", ""])
        for item in reminders:
            lines.append(
                f"- [{item['severity']}] {item['name']} | 频率: {item['frequency']} | 连续 {item['current_streak']} | {item['reason']}"
            )
    else:
        lines.extend(["", "## Reminders", "", "- 当前没有需要提醒的习惯。"])
    return "\n".join(lines).strip()


def _build_habit_reminder(*, habit: dict, now: datetime, daily_nudge_hour: int, weekly_nudge_weekday: int) -> dict | None:
    if habit["frequency"] == "daily":
        if habit["checked_today"]:
            return None
        severity = "high" if now.hour >= daily_nudge_hour else "medium"
        reason = "今天还没打卡"
        if int(habit.get("current_streak", 0) or 0) > 0:
            reason += f"，别断掉连续 {habit['current_streak']} 天"
        return _build_reminder_item(habit=habit, reminder_type="daily_missing", severity=severity, reason=reason)

    if habit["frequency"] == "weekly":
        if habit["checked_current_period"]:
            return None
        if now.isoweekday() < weekly_nudge_weekday:
            return None
        days_until_week_end = 7 - now.isoweekday()
        severity = "high" if days_until_week_end == 0 else "medium"
        reason = "本周还没完成"
        if days_until_week_end == 0:
            reason += "，今天是本周最后一天"
        elif days_until_week_end <= 2:
            reason += f"，距离周结束只剩 {days_until_week_end} 天"
        return _build_reminder_item(habit=habit, reminder_type="weekly_missing", severity=severity, reason=reason)

    return None


def _build_reminder_item(*, habit: dict, reminder_type: str, severity: str, reason: str) -> dict:
    return {
        "habit_id": habit["id"],
        "name": habit["name"],
        "frequency": habit["frequency"],
        "target_count": habit["target_count"],
        "current_streak": habit["current_streak"],
        "reminder_type": reminder_type,
        "severity": severity,
        "reason": reason,
    }


def _reminder_sort_key(item: dict) -> tuple[object, ...]:
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    frequency_rank = {"daily": 0, "weekly": 1}
    return (
        severity_rank.get(str(item.get("severity", "") or ""), 9),
        frequency_rank.get(str(item.get("frequency", "") or ""), 9),
        -int(item.get("current_streak", 0) or 0),
        str(item.get("name", "") or ""),
    )
