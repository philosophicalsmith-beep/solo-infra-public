"""LifeLog Calendar Pulse 日历脉冲。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from services.app.calendar_connector import load_calendar_events
from services.app.lifelog_publish import write_lifelog_artifact


DEFAULT_HUMAN_NOTES_PATH = "~/.solo-infra/human/notes"
DEFAULT_TIMEZONE = "Asia/Hong_Kong"
FOCUS_WINDOW_MINUTES = 90


@dataclass(slots=True)
class CalendarEvent:
    """归一化后的单个日历事件。"""

    title: str
    start_at: datetime
    end_at: datetime
    all_day: bool
    location: str = ""
    description: str = ""
    source: str = ""
    uid: str = ""


def execute(
    sources: list[str],
    target_date: str,
    human_notes_path: str = "",
    write_artifact: bool = True,
    day_start_hour: int = 8,
    day_end_hour: int = 22,
    caldav_payload: list[dict] | None = None,
    mcp_payload: dict | list[dict] | None = None,
    now: datetime | None = None,
) -> dict:
    """读取 ICS 源并生成目标日的 Calendar Pulse。"""
    current = _resolve_now(now)
    target_day = date.fromisoformat(str(target_date))
    fallback_tz = _resolve_fallback_timezone(current)
    parsed_events = [
        CalendarEvent(
            title=str(item.get("title", "") or "Untitled"),
            start_at=item["start_at"],
            end_at=item["end_at"],
            all_day=bool(item.get("all_day", False)),
            location=str(item.get("location", "") or ""),
            description=str(item.get("description", "") or ""),
            source=str(item.get("source", "") or ""),
            uid=str(item.get("uid", "") or ""),
        )
        for item in load_calendar_events(
            ics_paths=sources,
            caldav_payload=caldav_payload,
            mcp_payload=mcp_payload,
            fallback_timezone=getattr(fallback_tz, "key", DEFAULT_TIMEZONE),
        )
    ]
    report_tz = _detect_report_timezone(parsed_events=parsed_events, fallback_tz=fallback_tz)
    current_in_report_tz = current.astimezone(report_tz)

    day_start = datetime.combine(
        target_day,
        time(hour=max(min(int(day_start_hour), 23), 0)),
        tzinfo=report_tz,
    )
    day_end = datetime.combine(
        target_day,
        time(hour=max(min(int(day_end_hour), 23), 0)),
        tzinfo=report_tz,
    )
    if day_end <= day_start:
        day_end = day_start + timedelta(hours=1)

    target_day_start = datetime.combine(target_day, time.min, tzinfo=report_tz)
    target_day_end = target_day_start + timedelta(days=1)

    events = _clip_events_to_target_day(
        events=parsed_events,
        target_day_start=target_day_start,
        target_day_end=target_day_end,
        report_tz=report_tz,
    )
    conflicts = _detect_conflicts(events)
    free_windows = _build_free_windows(
        events=events,
        day_start=day_start,
        day_end=day_end,
        current=current_in_report_tz,
        target_day=target_day,
    )
    focus_windows = [item for item in free_windows if item["duration_minutes"] >= FOCUS_WINDOW_MINUTES]
    message = _build_message(events=events, conflicts=conflicts, free_windows=free_windows, target_day=target_day)
    markdown = render_calendar_pulse(
        target_date=target_day.isoformat(),
        generated_at=current_in_report_tz.replace(microsecond=0).isoformat(),
        events=events,
        conflicts=conflicts,
        free_windows=free_windows,
        focus_windows=focus_windows,
        message=message,
    )

    result = {
        "generated_at": current_in_report_tz.replace(microsecond=0).isoformat(),
        "target_date": target_day.isoformat(),
        "summary": {
            "event_count": len(events),
            "conflict_count": len(conflicts),
            "free_slot_count": len(free_windows),
            "focus_window_count": len(focus_windows),
        },
        "events": [_serialize_event(event) for event in events],
        "conflicts": conflicts,
        "free_windows": free_windows,
        "focus_windows": focus_windows,
        "message": message,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = write_lifelog_artifact(
            human_notes_path=human_notes_path or DEFAULT_HUMAN_NOTES_PATH,
            artifact_type="calendar-pulse",
            stem=target_day.isoformat(),
            content=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_calendar_pulse(
    *,
    target_date: str,
    generated_at: str,
    events: list[CalendarEvent],
    conflicts: list[dict],
    free_windows: list[dict],
    focus_windows: list[dict],
    message: str,
) -> str:
    """渲染 Calendar Pulse Markdown。"""
    lines = [
        f"# Calendar Pulse · {target_date}",
        "",
        f"- 生成时间：{generated_at}",
        f"- 事件数：{len(events)} | 冲突：{len(conflicts)} | 空闲窗口：{len(free_windows)} | 专注窗口：{len(focus_windows)}",
        f"- 提示：{message}",
        "",
        "## Timeline",
        "",
    ]

    if events:
        for event in events:
            lines.append(f"- {_render_event_line(event)}")
    else:
        lines.append("- 当前没有日历事件。")

    lines.extend(["", "## Conflicts", ""])
    if conflicts:
        for conflict in conflicts:
            lines.append(
                f"- {conflict['left_title']} ↔ {conflict['right_title']} | 重叠 {conflict['overlap_start_at']} ~ {conflict['overlap_end_at']}"
            )
    else:
        lines.append("- 当前没有检测到时间冲突。")

    lines.extend(["", "## Free Windows", ""])
    if free_windows:
        for window in free_windows:
            lines.append(f"- {_render_window_line(window)}")
    else:
        lines.append("- 当前工作时段内没有空闲窗口。")

    lines.extend(["", "## Focus Windows", ""])
    if focus_windows:
        for window in focus_windows:
            lines.append(f"- {_render_window_line(window)}")
    else:
        lines.append(f"- 当前没有长度至少 {FOCUS_WINDOW_MINUTES} 分钟的专注窗口。")

    return "\n".join(lines).strip() + "\n"

def _clip_events_to_target_day(
    *,
    events: list[CalendarEvent],
    target_day_start: datetime,
    target_day_end: datetime,
    report_tz: ZoneInfo,
) -> list[CalendarEvent]:
    clipped: list[CalendarEvent] = []
    for event in events:
        start_at = event.start_at.astimezone(report_tz)
        end_at = event.end_at.astimezone(report_tz)
        clipped_start = max(start_at, target_day_start)
        clipped_end = min(end_at, target_day_end)
        if clipped_end <= clipped_start:
            continue
        clipped.append(
            CalendarEvent(
                title=event.title,
                start_at=clipped_start,
                end_at=clipped_end,
                all_day=event.all_day,
                location=event.location,
                description=event.description,
                source=event.source,
                uid=event.uid,
            )
        )
    clipped.sort(key=lambda item: (0 if item.all_day else 1, item.start_at, item.end_at, item.title))
    return clipped


def _detect_conflicts(events: list[CalendarEvent]) -> list[dict]:
    timed_events = [event for event in events if not event.all_day]
    active: list[CalendarEvent] = []
    conflicts: list[dict] = []
    for event in timed_events:
        active = [item for item in active if item.end_at > event.start_at]
        for other in active:
            overlap_start = max(other.start_at, event.start_at)
            overlap_end = min(other.end_at, event.end_at)
            if overlap_end <= overlap_start:
                continue
            conflicts.append(
                {
                    "left_title": other.title,
                    "right_title": event.title,
                    "overlap_start_at": overlap_start.isoformat(),
                    "overlap_end_at": overlap_end.isoformat(),
                }
            )
        active.append(event)
        active.sort(key=lambda item: item.end_at)
    return conflicts


def _build_free_windows(
    *,
    events: list[CalendarEvent],
    day_start: datetime,
    day_end: datetime,
    current: datetime,
    target_day: date,
) -> list[dict]:
    available_start = day_start
    if current.date() == target_day:
        available_start = max(day_start, current.replace(microsecond=0))
    if available_start >= day_end:
        return []

    busy_ranges = _merge_busy_ranges(
        events=[
            event
            for event in events
            if not event.all_day and event.end_at > available_start and event.start_at < day_end
        ],
        window_start=available_start,
        window_end=day_end,
    )

    free_windows: list[dict] = []
    cursor = available_start
    for busy_start, busy_end in busy_ranges:
        if busy_start > cursor:
            free_windows.append(_build_window(cursor, busy_start))
        cursor = max(cursor, busy_end)
    if cursor < day_end:
        free_windows.append(_build_window(cursor, day_end))
    return free_windows


def _merge_busy_ranges(
    *,
    events: list[CalendarEvent],
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime]]:
    busy_ranges: list[tuple[datetime, datetime]] = []
    for event in sorted(events, key=lambda item: (item.start_at, item.end_at)):
        clipped_start = max(event.start_at, window_start)
        clipped_end = min(event.end_at, window_end)
        if clipped_end <= clipped_start:
            continue
        if not busy_ranges or clipped_start > busy_ranges[-1][1]:
            busy_ranges.append((clipped_start, clipped_end))
            continue
        last_start, last_end = busy_ranges[-1]
        busy_ranges[-1] = (last_start, max(last_end, clipped_end))
    return busy_ranges


def _build_window(start_at: datetime, end_at: datetime) -> dict:
    duration_minutes = int((end_at - start_at).total_seconds() // 60)
    return {
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "duration_minutes": duration_minutes,
        "label": f"{start_at.strftime('%H:%M')} - {end_at.strftime('%H:%M')}",
    }


def _build_message(*, events: list[CalendarEvent], conflicts: list[dict], free_windows: list[dict], target_day: date) -> str:
    if not events:
        return f"当前没有日历事件，{target_day.isoformat()} 可以主动安排深度工作和补位任务。"
    if conflicts:
        return f"检测到 {len(conflicts)} 个时间冲突，建议先处理重叠安排。"
    if not free_windows:
        return "工作时段已基本排满，建议只保留最关键任务。"
    return f"当天共有 {len(free_windows)} 个空闲窗口，可用于补位和专注工作。"


def _serialize_event(event: CalendarEvent) -> dict:
    return {
        "title": event.title,
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(),
        "all_day": event.all_day,
        "location": event.location,
        "description": event.description,
        "source": event.source,
        "uid": event.uid,
    }


def _render_event_line(event: CalendarEvent) -> str:
    if event.all_day:
        detail = "全天"
    else:
        detail = f"{event.start_at.strftime('%H:%M')} - {event.end_at.strftime('%H:%M')}"
    suffix_parts = [part for part in (event.location, event.description) if part]
    suffix = f" | {' | '.join(suffix_parts)}" if suffix_parts else ""
    return f"{event.title} | {detail}{suffix}"


def _render_window_line(window: dict) -> str:
    return f"{window['label']} | {window['duration_minutes']} min"


def _detect_report_timezone(*, parsed_events: list[CalendarEvent], fallback_tz: ZoneInfo) -> ZoneInfo:
    for event in parsed_events:
        tzinfo = event.start_at.tzinfo
        if tzinfo is None:
            continue
        key = getattr(tzinfo, "key", "")
        if key:
            return ZoneInfo(key)
        return fallback_tz
    return fallback_tz


def _resolve_now(now: datetime | None) -> datetime:
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.replace(tzinfo=ZoneInfo(DEFAULT_TIMEZONE))
    return current.replace(microsecond=0)


def _resolve_fallback_timezone(current: datetime) -> ZoneInfo:
    tzinfo = current.tzinfo
    if tzinfo is not None:
        key = getattr(tzinfo, "key", "")
        if key:
            return ZoneInfo(key)
    return ZoneInfo(DEFAULT_TIMEZONE)


def _ensure_timezone(value: datetime, fallback_tz: ZoneInfo) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=fallback_tz)
    return value
