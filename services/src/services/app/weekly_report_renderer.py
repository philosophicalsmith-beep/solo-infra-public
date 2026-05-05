"""Render aggregated weekly data into a human-readable markdown report."""

from __future__ import annotations

from datetime import date, datetime

from services.app.weekly_data_aggregator import aggregate_weekly_data


def build_weekly_review_report(
    db_path: str,
    *,
    week_start: str,
    week_end: str,
    now: datetime | None = None,
) -> dict:
    """Build one weekly review payload from the WR-01 aggregation contract."""
    weekly_data = aggregate_weekly_data(db_path, week_start, week_end)
    generated_at = _normalize_now(now).isoformat()
    period_label = _build_period_label(weekly_data.get("period") or {}, fallback=week_start)
    markdown = render_weekly_report(
        weekly_data=weekly_data,
        period_label=period_label,
        generated_at=generated_at,
    )
    return {
        "period_label": period_label,
        "generated_at": generated_at,
        "weekly_data": weekly_data,
        "markdown": markdown,
    }


def render_weekly_report(*, weekly_data: dict, period_label: str, generated_at: str) -> str:
    """Render weekly aggregate data into markdown."""
    infostream = dict(weekly_data.get("infostream") or {})
    taskforge = dict(weekly_data.get("taskforge") or {})
    triage = dict(weekly_data.get("triage") or {})
    lifelog = dict(weekly_data.get("lifelog") or {})
    period = dict(weekly_data.get("period") or {})

    lines = [
        f"# Weekly Review · {period_label}",
        "",
        f"- 生成时间：{generated_at}",
        f"- 周期：{period.get('start', '')} → {period.get('end', '')}",
        "",
        "## 本周概览",
        "",
        f"- InfoStream：处理 {int(infostream.get('articles_processed') or 0)} 条，重点信号 {int(infostream.get('high_score_count') or 0)} 条",
        (
            f"- TaskForge：新增 {int(taskforge.get('tasks_created') or 0)}，完成 {int(taskforge.get('tasks_completed') or 0)}，逾期 {int(taskforge.get('overdue_count') or 0)}"
        ),
        (
            f"- Attention Triage：已决策 {int(triage.get('items_triaged') or 0)} 条，promote rate {_format_percent(triage.get('promote_rate', 0.0))}"
        ),
        (
            f"- LifeLog：活跃习惯 {int(lifelog.get('active_habit_count') or 0)}，打卡 {int(lifelog.get('total_checkins') or 0)} 次，完成率 {_format_percent(lifelog.get('completion_rate', 0.0))}"
        ),
        "",
        "## InfoStream",
        "",
    ]

    top_topics = list(infostream.get("top_topics") or [])
    if int(infostream.get("articles_processed") or 0) <= 0:
        lines.append("- 本周没有进入归档统计的信息条目。")
    else:
        lines.append(f"- 处理条目：{int(infostream.get('articles_processed') or 0)}")
        lines.append(f"- 高分条目：{int(infostream.get('high_score_count') or 0)}")
        if top_topics:
            lines.append(
                "- Top Topics："
                + "、".join(f"{str(item.get('topic') or 'uncategorized')}({int(item.get('count') or 0)})" for item in top_topics)
            )
        else:
            lines.append("- Top Topics：本周没有稳定主题聚类。")

    lines.extend(["", "## TaskForge", ""])
    lines.append(f"- 新增任务：{int(taskforge.get('tasks_created') or 0)}")
    lines.append(f"- 完成任务：{int(taskforge.get('tasks_completed') or 0)}")
    lines.append(f"- 逾期任务：{int(taskforge.get('overdue_count') or 0)}")

    blockers = list(taskforge.get("blockers") or [])
    if blockers:
        lines.extend(["", "### Blockers", ""])
        for item in blockers:
            line = f"- [{str(item.get('priority') or 'P2')}] {str(item.get('title') or '').strip()}"
            due_date = str(item.get("due_date") or "").strip()
            if due_date:
                line += f" | 截止: {due_date}"
            blocked_reason = str(item.get("blocked_reason") or "").strip()
            if blocked_reason:
                line += f" | 阻塞: {blocked_reason}"
            lines.append(line)
    else:
        lines.append("- 本周没有新增阻塞项。")

    lines.extend(["", "## Attention Triage", ""])
    items_triaged = int(triage.get("items_triaged") or 0)
    if items_triaged <= 0:
        lines.append("- 本周还没有完成 triage 决策。")
    else:
        lines.append(f"- 已决策条目：{items_triaged}")
        lines.append(f"- Promote Rate：{_format_percent(triage.get('promote_rate', 0.0))}")

    lines.extend(["", "## LifeLog", ""])
    if int(lifelog.get("total_checkins") or 0) <= 0:
        lines.append("- 本周还没有习惯打卡记录。")
    else:
        lines.append(f"- 活跃习惯：{int(lifelog.get('active_habit_count') or 0)}")
        lines.append(f"- 有打卡的习惯：{int(lifelog.get('checked_habit_count') or 0)}")
        lines.append(f"- 总打卡数：{int(lifelog.get('total_checkins') or 0)}")
        lines.append(f"- 最长连续天数：{int(lifelog.get('best_streak_days') or 0)}")
        lines.append(f"- 完成率：{_format_percent(lifelog.get('completion_rate', 0.0))}")

    lines.extend(["", "## 下周建议", ""])
    for suggestion in _build_next_week_suggestions(
        infostream=infostream,
        taskforge=taskforge,
        triage=triage,
        lifelog=lifelog,
    ):
        lines.append(f"- {suggestion}")

    return "\n".join(lines).strip() + "\n"


def _build_next_week_suggestions(*, infostream: dict, taskforge: dict, triage: dict, lifelog: dict) -> list[str]:
    suggestions: list[str] = []
    if int(taskforge.get("overdue_count") or 0) > 0:
        suggestions.append("先清理逾期任务，再接新的推进项。")
    if list(taskforge.get("blockers") or []):
        suggestions.append("优先解除阻塞任务，避免关键项目继续停滞。")
    if int(triage.get("items_triaged") or 0) > 0 and float(triage.get("promote_rate") or 0.0) >= 0.5:
        suggestions.append("把高信号 triage 条目转成 1-3 个明确执行项。")
    if int(infostream.get("articles_processed") or 0) <= 0 and int(lifelog.get("total_checkins") or 0) <= 0:
        suggestions.append("先恢复输入节奏，再决定是否需要新增任务。")
    if not suggestions:
        suggestions.append("保持当前节奏，继续把已打开的事项收口到完成态。")
    return suggestions[:3]


def _build_period_label(period: dict, *, fallback: str) -> str:
    candidate = str(period.get("start") or fallback or "").strip()
    normalized = date.fromisoformat(candidate)
    iso_year, iso_week, _ = normalized.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def _format_percent(value: float | int | str | None) -> str:
    return f"{float(value or 0.0) * 100:.1f}%"


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now().astimezone().replace(microsecond=0)
    return now.replace(microsecond=0)


__all__ = ["build_weekly_review_report", "render_weekly_report"]
