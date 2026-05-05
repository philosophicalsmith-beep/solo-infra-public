"""LifeLog habit 健康盘点读模型。"""

from __future__ import annotations

from datetime import datetime

from services.app.lifelog_publish import write_lifelog_artifact
from services.lifelog.habits import list_habits


def execute(
    db_path: str,
    *,
    limit: int = 10,
    stale_daily_days: int = 2,
    stale_weekly_weeks: int = 2,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """输出一份面向人类的 habit 健康盘点。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_limit = max(int(limit or 10), 1)
    daily_stale_days = max(int(stale_daily_days or 2), 1)
    weekly_stale_weeks = max(int(stale_weekly_weeks or 2), 1)

    all_habits = list_habits(db_path, status="all", limit=max(normalized_limit * 10, 50), now=current)
    stale_items: list[dict] = []

    for habit in all_habits:
        stale_reason = _build_stale_reason(
            habit=habit,
            now=current,
            stale_daily_days=daily_stale_days,
            stale_weekly_weeks=weekly_stale_weeks,
        )
        if not stale_reason:
            continue
        item = dict(habit)
        item["stale_reason"] = stale_reason
        item["suggested_action"] = _build_suggested_action(habit=item)
        stale_items.append(item)

    stale_items.sort(
        key=lambda item: (
            0 if item["status"] == "active" else 1,
            0 if item["frequency"] == "daily" else 1,
            item["last_checkin_at"] == "",
            item["last_checkin_at"],
            item["name"],
        )
    )
    stale_items = stale_items[:normalized_limit]

    summary = {
        "total_habit_count": len(all_habits),
        "active_count": sum(1 for item in all_habits if item["status"] == "active"),
        "paused_count": sum(1 for item in all_habits if item["status"] == "paused"),
        "archived_count": sum(1 for item in all_habits if item["status"] == "archived"),
        "stale_count": len(stale_items),
        "checked_today_count": sum(1 for item in all_habits if item["checked_today"]),
    }
    message = render_habit_review(
        generated_at=current.isoformat(),
        summary=summary,
        items=stale_items,
    )
    result = {
        "generated_at": current.isoformat(),
        "summary": summary,
        "items": stale_items,
        "message": message,
    }
    if write_artifact:
        output_path = write_lifelog_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="habit-review",
            stem=current.strftime("%Y%m%d"),
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    return result


def render_habit_review(*, generated_at: str, summary: dict, items: list[dict]) -> str:
    """渲染 habit 健康盘点。"""
    lines = [
        "# LifeLog Habit Review",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 习惯总数 {summary['total_habit_count']}"
            f" | 活跃 {summary['active_count']}"
            f" | 暂停 {summary['paused_count']}"
            f" | 归档 {summary['archived_count']}"
        ),
        f"- 今日已打卡 {summary['checked_today_count']} | 需要处理的陈旧项 {summary['stale_count']}",
    ]
    if not items:
        lines.extend(["", "- 当前没有需要处理的陈旧 habit。"])
        return "\n".join(lines).strip()

    lines.extend(["", "## Needs Attention", ""])
    for item in items:
        lines.append(
            f"- [{item['status']}] {item['name']} | 频率: {item['frequency']} | 最近打卡: {item['last_checkin_at'] or '从未'} | 原因: {item['stale_reason']} | 建议: {item['suggested_action']}"
        )
    return "\n".join(lines).strip()


def _build_stale_reason(*, habit: dict, now: datetime, stale_daily_days: int, stale_weekly_weeks: int) -> str:
    if habit["status"] != "active":
        return ""
    last_checkin_at = str(habit.get("last_checkin_at", "") or "")
    if habit["frequency"] == "daily":
        if not last_checkin_at:
            return "创建后还没有任何打卡"
        last_date = datetime.fromisoformat(f"{last_checkin_at}T00:00:00").date()
        gap_days = (now.date() - last_date).days
        if gap_days >= stale_daily_days:
            return f"已经连续 {gap_days} 天没有打卡"
        return ""

    if habit["frequency"] == "weekly":
        if not last_checkin_at:
            return "创建后还没有任何周内打卡"
        last_date = datetime.fromisoformat(f"{last_checkin_at}T00:00:00").date()
        gap_days = (now.date() - last_date).days
        if gap_days >= stale_weekly_weeks * 7:
            return f"已经超过 {stale_weekly_weeks} 周没有完成"
    return ""


def _build_suggested_action(*, habit: dict) -> str:
    last_checkin_at = str(habit.get("last_checkin_at", "") or "")
    if not last_checkin_at:
        return "如果这不是当前阶段重点，考虑先暂停；否则先做一次最小打卡重启节奏"
    if int(habit.get("current_streak", 0) or 0) == 0:
        return "先把目标降到最小可执行版本，再连续完成 3 个周期"
    return "重新安排触发时机；如果连续两周仍无恢复，考虑暂停或归档"
