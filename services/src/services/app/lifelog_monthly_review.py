"""LifeLog 跨模块月回顾。

所有 InfoStream 和 TaskForge 聚合逻辑都通过 taskforge.store public contract 调用，
consumer 层不再手写 traces/archive_decisions/tasks 原始 SQL。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from services.app.lifelog_publish import write_lifelog_artifact
from services.lifelog.habits import init_lifelog_tables, summarize_habits_window
from services.taskforge.store import (
    summarize_infostream_window,
    summarize_task_window_bounded,
)


def execute(
    db_path: str,
    *,
    human_notes_path: str,
    month_offset: int = 0,
    now: datetime | None = None,
) -> dict:
    """构建并落盘一份跨模块月回顾。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    month_start, month_end = _resolve_month_window(current.date(), month_offset=int(month_offset or 0))
    init_lifelog_tables(db_path)

    infostream = _safe_infostream(db_path, start_date=month_start, end_date=month_end)
    taskforge = _safe_taskforge(db_path, start_date=month_start, end_date=month_end)
    lifelog = summarize_habits_window(
        db_path,
        start_date=month_start,
        end_date=month_end,
        now=current,
        limit=10,
    )
    module_states = {
        "InfoStream": infostream["available"],
        "TaskForge": taskforge["available"],
        "LifeLog": lifelog["available"],
    }
    period_label = month_start.strftime("%Y-%m")
    markdown = render_monthly_review(
        period_label=period_label,
        generated_at=current.isoformat(),
        start_date=month_start.isoformat(),
        end_date=month_end.isoformat(),
        infostream=infostream,
        taskforge=taskforge,
        lifelog=lifelog,
        module_states=module_states,
    )
    output_path = write_lifelog_artifact(
        human_notes_path=human_notes_path,
        artifact_type="monthly",
        stem=period_label,
        content=markdown,
    )
    return {
        "period_label": period_label,
        "generated_at": current.isoformat(),
        "window": {"start_date": month_start.isoformat(), "end_date": month_end.isoformat()},
        "module_states": module_states,
        "infostream": infostream,
        "taskforge": taskforge,
        "lifelog": lifelog,
        "markdown": markdown,
        "output_path": str(output_path),
    }


def render_monthly_review(
    *,
    period_label: str,
    generated_at: str,
    start_date: str,
    end_date: str,
    infostream: dict,
    taskforge: dict,
    lifelog: dict,
    module_states: dict[str, bool],
) -> str:
    """渲染月回顾 Markdown。"""
    included = [name for name, available in module_states.items() if available]
    skipped = [name for name, available in module_states.items() if not available]
    lines = [
        f"# LifeLog Monthly Review · {period_label}",
        "",
        f"- 生成时间：{generated_at}",
        f"- 时间窗口：{start_date} ~ {end_date}",
        f"- 已纳入模块：{'、'.join(included) if included else '无'}",
        f"- 已跳过模块：{'、'.join(skipped) if skipped else '无'}",
        "",
        "## Monthly Signals",
        "",
    ]
    for insight in _build_monthly_insights(infostream=infostream, taskforge=taskforge, lifelog=lifelog):
        lines.append(f"- {insight}")

    if infostream["available"]:
        lines.extend(
            [
                "",
                "## InfoStream",
                "",
                f"- 晨报成功：{infostream['daily_success_count']}",
                f"- 紧急扫描成功：{infostream['urgent_success_count']}",
                f"- 失败运行：{infostream['failed_run_count']}",
                f"- Token 输入：{infostream['token_input_total']}",
                f"- Token 输出：{infostream['token_output_total']}",
            ]
        )

    if taskforge["available"]:
        lines.extend(
            [
                "",
                "## TaskForge",
                "",
                f"- 新增任务：{taskforge['created_count']}",
                f"- 完成任务：{taskforge['completed_count']}",
                f"- 月末未完成：{taskforge['open_count']}",
                f"- 月末高优先级未完成：{taskforge['high_priority_open_count']}",
                f"- 月内逾期任务：{taskforge['overdue_count']}",
            ]
        )

    if lifelog["available"]:
        summary = lifelog["summary"]
        lines.extend(
            [
                "",
                "## LifeLog",
                "",
                f"- 活跃习惯：{summary['active_habit_count']}",
                f"- 有打卡的习惯：{summary['checked_habit_count']}",
                f"- 打卡总量：{summary['total_checkins']}",
                f"- 最长连续天数：{summary['best_streak_days']}",
                f"- 月度完成率：{summary['completion_rate']}",
            ]
        )
        if lifelog["items"]:
            lines.extend(["", "### Habit Snapshot", ""])
            for item in lifelog["items"]:
                lines.append(
                    f"- {item['name']} | 完成 {item['actual_quantity']}/{item['expected_quantity']} | 连续 {item['current_streak']} | 比例 {item['completion_ratio']}"
                )

    return "\n".join(lines).strip() + "\n"


def _build_monthly_insights(*, infostream: dict, taskforge: dict, lifelog: dict) -> list[str]:
    insights: list[str] = []
    if infostream["available"]:
        if infostream["failed_run_count"] > 0:
            insights.append(f"信息流本月有 {infostream['failed_run_count']} 次失败运行，稳定性仍需观察。")
        else:
            insights.append("信息流本月运行稳定，没有记录到失败。")
    if taskforge["available"]:
        if taskforge["completed_count"] >= taskforge["created_count"] and taskforge["created_count"] > 0:
            insights.append("任务层本月收口速度不低于新增速度，执行面在改善。")
        elif taskforge["created_count"] > 0:
            insights.append("任务新增快于完成，月末需要进一步压缩未完成项。")
    if lifelog["available"]:
        completion_rate = float(lifelog["summary"]["completion_rate"] or 0.0)
        if completion_rate >= 0.75:
            insights.append("习惯执行整体稳定，已经形成可见节奏。")
        elif lifelog["summary"]["active_habit_count"] > 0:
            insights.append("习惯执行还不稳定，下月应减少项目数或降低目标密度。")
    if not insights:
        insights.append("当前可用数据还不够，先保留月回顾骨架。")
    return insights


def _safe_infostream(db_path: str, *, start_date: date, end_date: date) -> dict:
    """Call summarize_infostream_window with graceful fallback."""
    try:
        data = summarize_infostream_window(db_path, start_date=start_date, end_date=end_date)
        # All-zero trace counters means the traces table doesn't exist yet
        available = (
            data["daily_success_count"] > 0
            or data["urgent_success_count"] > 0
            or data["failed_run_count"] > 0
            or data["token_input_total"] > 0
        )
        return {"available": available, **data}
    except Exception:
        return {
            "available": False,
            "daily_success_count": 0,
            "urgent_success_count": 0,
            "failed_run_count": 0,
            "token_input_total": 0,
            "token_output_total": 0,
        }


def _safe_taskforge(db_path: str, *, start_date: date, end_date: date) -> dict:
    """Call TaskForge store contracts with graceful fallback."""
    try:
        data = summarize_task_window_bounded(db_path, start_date=start_date, end_date=end_date)
        # All-zero task counts means the tasks table doesn't exist yet
        available = data["created_count"] > 0 or data["completed_count"] > 0 or data["open_count"] > 0
        return {"available": available, **data}
    except Exception:
        return {
            "available": False,
            "created_count": 0,
            "completed_count": 0,
            "open_count": 0,
            "high_priority_open_count": 0,
            "overdue_count": 0,
        }


def _resolve_month_window(reference_day: date, month_offset: int) -> tuple[date, date]:
    """计算目标月份的起止日期（含整月）。"""
    month_index = (reference_day.year * 12 + reference_day.month - 1) + month_offset
    year = month_index // 12
    month = month_index % 12 + 1
    start = date(year, month, 1)
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    end = next_month - timedelta(days=1)
    return start, end
