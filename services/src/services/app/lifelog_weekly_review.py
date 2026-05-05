"""LifeLog 跨模块周回顾。

所有 InfoStream 和 TaskForge 聚合逻辑都通过 taskforge.store public contract 调用，
consumer 层不再手写 traces/archive_decisions/tasks 原始 SQL。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.lifelog.habits import init_lifelog_tables, summarize_weekly_habits
from services.taskforge.store import (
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
    """构建并落盘一份跨模块周回顾。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_since_days = max(int(since_days or 7), 1)
    init_lifelog_tables(db_path)

    infostream = _safe_infostream(db_path, since_days=normalized_since_days, now=current)
    taskforge = _safe_taskforge(db_path, since_days=normalized_since_days, reference_now=current)
    lifelog = summarize_weekly_habits(
        db_path,
        since_days=normalized_since_days,
        now=current,
        limit=10,
    )

    period_label = f"{current.isocalendar().year}-W{current.isocalendar().week:02d}"
    module_states = {
        "InfoStream": infostream["available"],
        "TaskForge": taskforge["available"],
        "LifeLog": lifelog["available"],
    }
    markdown = render_weekly_review(
        period_label=period_label,
        generated_at=current.isoformat(),
        since_days=normalized_since_days,
        infostream=infostream,
        taskforge=taskforge,
        lifelog=lifelog,
        module_states=module_states,
    )
    output_path = _write_weekly_review(
        human_notes_path=human_notes_path,
        period_label=period_label,
        markdown=markdown,
    )
    return {
        "period_label": period_label,
        "generated_at": current.isoformat(),
        "since_days": normalized_since_days,
        "module_states": module_states,
        "infostream": infostream,
        "taskforge": taskforge,
        "lifelog": lifelog,
        "markdown": markdown,
        "output_path": str(output_path),
    }


def render_weekly_review(
    *,
    period_label: str,
    generated_at: str,
    since_days: int,
    infostream: dict,
    taskforge: dict,
    lifelog: dict,
    module_states: dict[str, bool],
) -> str:
    """渲染跨模块周回顾 Markdown。"""
    included = [name for name, available in module_states.items() if available]
    skipped = [name for name, available in module_states.items() if not available]
    lines = [
        f"# LifeLog Weekly Review · {period_label}",
        "",
        f"- 生成时间：{generated_at}",
        f"- 回顾窗口：最近 {since_days} 天",
        f"- 已纳入模块：{'、'.join(included) if included else '无'}",
        f"- 已跳过模块：{'、'.join(skipped) if skipped else '无'}",
        "",
        "## Highlights",
        "",
    ]

    if infostream["available"]:
        lines.append(
            f"- 信息输入：晨报 {infostream['daily_success_count']} 次 | 紧急扫描 {infostream['urgent_success_count']} 次 | 失败 {infostream['failed_run_count']} 次"
        )
    if taskforge["available"]:
        lines.append(
            f"- 执行推进：新增 {taskforge['created_count']} | 完成 {taskforge['completed_count']} | 未完成 {taskforge['open_count']} | 逾期 {taskforge['overdue_open_count']}"
        )
    if lifelog["available"]:
        summary = lifelog["summary"]
        lines.append(
            f"- 自我管理：活跃习惯 {summary['active_habit_count']} 个 | 打卡总量 {summary['total_checkins']} | 完成率 {summary['completion_rate']}"
        )
    if not included:
        lines.append("- 当前没有可汇总模块，先保留周回顾骨架。")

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
                f"- 归档决策：{infostream['archive_decision_count']}",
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
                f"- 未完成任务：{taskforge['open_count']}",
                f"- 高优先级未完成：{taskforge['high_priority_open_count']}",
                f"- 逾期任务：{taskforge['overdue_open_count']}",
            ]
        )
        if taskforge["focus_items"]:
            lines.extend(["", "### Focus Items", ""])
            for item in taskforge["focus_items"]:
                line = f"- [{item['priority']}] {item['title']}"
                if item.get("due_date"):
                    line += f" | 截止: {item['due_date']}"
                lines.append(line)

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
                f"- 本周完成率：{summary['completion_rate']}",
            ]
        )
        if lifelog["items"]:
            lines.extend(["", "### Habit Snapshot", ""])
            for item in lifelog["items"]:
                lines.append(
                    f"- {item['name']} | 频率: {item['frequency']} | 完成 {item['actual_quantity']}/{item['expected_quantity']} | 连续 {item['current_streak']} | 比例 {item['completion_ratio']}"
                )

    return "\n".join(lines).strip() + "\n"


def _write_weekly_review(
    *,
    human_notes_path: str,
    period_label: str,
    markdown: str,
) -> Path:
    """Persist the weekly review markdown to the human notes directory."""
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "weekly"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{period_label}.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def _safe_infostream(db_path: str, *, since_days: int, now: datetime) -> dict:
    """Call summarize_infostream_window with graceful fallback."""
    try:
        data = summarize_infostream_window(db_path, since_days=since_days, reference_now=now)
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
            "archive_decision_count": 0,
        }


def _safe_taskforge(db_path: str, *, since_days: int, reference_now: datetime) -> dict:
    """Call TaskForge store contract with graceful fallback."""
    try:
        weekly = summarize_taskforge_weekly(
            db_path,
            since_days=since_days,
            reference_now=reference_now,
        )
        # All-zero task counts means the tasks table doesn't exist yet
        available = weekly["open_count"] > 0 or weekly["created_count"] > 0 or weekly["completed_count"] > 0
        return {
            "available": available,
            "created_count": weekly["created_count"],
            "completed_count": weekly["completed_count"],
            "open_count": weekly["open_count"],
            "high_priority_open_count": weekly["high_priority_open_count"],
            "overdue_open_count": weekly["overdue_open_count"],
            "focus_items": [
                {
                    "title": str(t.get("title", "") or ""),
                    "priority": str(t.get("priority", "P2") or "P2"),
                    "due_date": str(t.get("due_date", "") or ""),
                }
                for t in weekly["focus_tasks"]
            ],
        }
    except Exception:
        return {
            "available": False,
            "created_count": 0,
            "completed_count": 0,
            "open_count": 0,
            "high_priority_open_count": 0,
            "overdue_open_count": 0,
            "focus_items": [],
        }
