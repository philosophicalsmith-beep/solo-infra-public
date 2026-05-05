"""LifeLog unified review hub."""

from __future__ import annotations

from datetime import datetime

from services.app.lifelog_calendar_pulse import execute as build_calendar_pulse
from services.app.lifelog_monthly_review import execute as build_monthly_review
from services.app.lifelog_publish import write_lifelog_artifact
from services.app.lifelog_weekly_review import execute as build_weekly_review
from services.lifelog.skill_log import summarize_skill_window
from services.lifelog.time_allocation import summarize_time_allocation


def execute(
    db_path: str,
    *,
    human_notes_path: str,
    calendar_sources: list[str] | None = None,
    since_days: int = 7,
    month_offset: int = 0,
    write_artifact: bool = True,
    now: datetime | None = None,
) -> dict:
    """Aggregate weekly/monthly/calendar/new lifelog layers into one hub."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    weekly = build_weekly_review(
        db_path,
        human_notes_path=human_notes_path,
        since_days=since_days,
        now=current,
    )
    monthly = build_monthly_review(
        db_path,
        human_notes_path=human_notes_path,
        month_offset=month_offset,
        now=current,
    )
    calendar = build_calendar_pulse(
        sources=list(calendar_sources or []),
        target_date=current.date().isoformat(),
        human_notes_path=human_notes_path,
        write_artifact=False,
        now=current,
    )
    skill_log = summarize_skill_window(
        db_path,
        start_date=(current.date()).isoformat(),
        end_date=(current.date()).isoformat(),
    )
    time_allocation = summarize_time_allocation(
        db_path,
        start_date=(current.date()).isoformat(),
        end_date=(current.date()).isoformat(),
    )
    summary = {
        "weekly_available": any(weekly.get("module_states", {}).values()),
        "monthly_available": any(monthly.get("module_states", {}).values()),
        "calendar_event_count": int(calendar.get("summary", {}).get("event_count", 0) or 0),
        "skill_entry_count": int(skill_log.get("summary", {}).get("entry_count", 0) or 0),
        "time_block_count": int(time_allocation.get("summary", {}).get("block_count", 0) or 0),
    }
    payload = {
        "generated_at": current.isoformat(),
        "summary": summary,
        "weekly": weekly,
        "monthly": monthly,
        "calendar": calendar,
        "skill_log": skill_log,
        "time_allocation": time_allocation,
    }
    markdown = render_lifelog_review_hub(payload)
    payload["markdown"] = markdown
    if write_artifact:
        output_path = write_lifelog_artifact(
            human_notes_path=human_notes_path,
            artifact_type="hub",
            stem=current.date().isoformat(),
            content=markdown,
        )
        payload["output_path"] = str(output_path)
    return payload


def render_lifelog_review_hub(payload: dict) -> str:
    """Render one readable hub summary."""
    summary = dict(payload.get("summary", {}) or {})
    weekly = dict(payload.get("weekly", {}) or {})
    monthly = dict(payload.get("monthly", {}) or {})
    calendar = dict(payload.get("calendar", {}) or {})
    skill_log = dict(payload.get("skill_log", {}) or {})
    time_allocation = dict(payload.get("time_allocation", {}) or {})
    lines = [
        "# LifeLog Review Hub",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        (
            f"- Weekly 可用：{summary.get('weekly_available', False)}"
            f" | Monthly 可用：{summary.get('monthly_available', False)}"
        ),
        (
            f"- Calendar 事件：{summary.get('calendar_event_count', 0)}"
            f" | Skill entries：{summary.get('skill_entry_count', 0)}"
            f" | Time blocks：{summary.get('time_block_count', 0)}"
        ),
        "",
        "## Weekly Review",
        "",
        f"- period: {weekly.get('period_label', '')}",
        f"- modules: {', '.join(name for name, ok in dict(weekly.get('module_states', {}) or {}).items() if ok) or 'none'}",
        "",
        "## Monthly Review",
        "",
        f"- period: {monthly.get('period_label', '')}",
        f"- modules: {', '.join(name for name, ok in dict(monthly.get('module_states', {}) or {}).items() if ok) or 'none'}",
        "",
        "## Calendar Pulse",
        "",
        f"- target_date: {calendar.get('target_date', '')}",
        f"- event_count: {calendar.get('summary', {}).get('event_count', 0)}",
        "",
        "## Skill Log",
        "",
        f"- entry_count: {skill_log.get('summary', {}).get('entry_count', 0)}",
    ]
    for item in list(skill_log.get("items", []) or [])[:5]:
        lines.append(f"- {item['activity_type']} | {item['topic']} | {item['note']}")
    lines.extend(
        [
            "",
            "## Time Allocation",
            "",
            f"- focus_minutes: {time_allocation.get('summary', {}).get('focus_minutes', 0)}",
            f"- consumption_minutes: {time_allocation.get('summary', {}).get('consumption_minutes', 0)}",
            f"- interruption_minutes: {time_allocation.get('summary', {}).get('interruption_minutes', 0)}",
        ]
    )
    return "\n".join(lines).strip() + "\n"
