"""Connector layer for Calendar Pulse inputs."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from icalendar import Calendar


def load_calendar_events(
    *,
    ics_paths: list[str] | None = None,
    caldav_payload: list[dict] | None = None,
    mcp_payload: dict | list[dict] | None = None,
    fallback_timezone: str = "Asia/Hong_Kong",
) -> list[dict]:
    """Normalize ICS, CalDAV, and MCP calendar inputs into one event list."""
    fallback_tz = ZoneInfo(str(fallback_timezone or "Asia/Hong_Kong"))
    events: list[dict] = []
    events.extend(_load_ics_events(ics_paths=ics_paths or [], fallback_tz=fallback_tz))
    events.extend(_normalize_external_payload(caldav_payload or [], source="caldav", fallback_tz=fallback_tz))
    events.extend(_normalize_external_payload(_extract_mcp_events(mcp_payload), source="mcp", fallback_tz=fallback_tz))
    events.sort(
        key=lambda item: (
            0 if item["all_day"] else 1,
            item["start_at"],
            item["end_at"],
            item["title"],
        )
    )
    return events


def _load_ics_events(*, ics_paths: list[str], fallback_tz: ZoneInfo) -> list[dict]:
    events: list[dict] = []
    for raw_path in ics_paths:
        path = Path(str(raw_path or "")).expanduser()
        if not path.exists():
            continue
        calendar = Calendar.from_ical(path.read_bytes())
        for component in calendar.walk("VEVENT"):
            normalized = _normalize_ics_component(component=component, source=str(path), fallback_tz=fallback_tz)
            if normalized is not None:
                events.append(normalized)
    return events


def _normalize_ics_component(*, component, source: str, fallback_tz: ZoneInfo) -> dict | None:
    start_value = component.decoded("DTSTART", None)
    if start_value is None:
        return None
    end_value = component.decoded("DTEND", None)
    payload: dict[str, object] = {
        "title": str(component.get("SUMMARY", "") or "Untitled"),
        "location": str(component.get("LOCATION", "") or ""),
        "description": str(component.get("DESCRIPTION", "") or ""),
        "source": source,
        "uid": str(component.get("UID", "") or ""),
    }
    if isinstance(start_value, date) and not isinstance(start_value, datetime):
        end_date = end_value if isinstance(end_value, date) and not isinstance(end_value, datetime) else start_value + timedelta(days=1)
        payload.update(
            {
                "start_at": datetime.combine(start_value, time.min, tzinfo=fallback_tz),
                "end_at": datetime.combine(end_date, time.min, tzinfo=fallback_tz),
                "all_day": True,
            }
        )
        return payload
    if not isinstance(start_value, datetime):
        return None
    start_at = _ensure_timezone(start_value, fallback_tz)
    end_at = _ensure_timezone(end_value, fallback_tz) if isinstance(end_value, datetime) else start_at + timedelta(hours=1)
    if end_at <= start_at:
        end_at = start_at + timedelta(minutes=1)
    payload.update(
        {
            "start_at": start_at,
            "end_at": end_at,
            "all_day": False,
        }
    )
    return payload


def _normalize_external_payload(payload: list[dict], *, source: str, fallback_tz: ZoneInfo) -> list[dict]:
    events: list[dict] = []
    for item in payload:
        start_at = _parse_datetime(item.get("start_at"), fallback_tz=fallback_tz)
        end_at = _parse_datetime(item.get("end_at"), fallback_tz=fallback_tz)
        if start_at is None:
            continue
        if end_at is None or end_at <= start_at:
            end_at = start_at + timedelta(hours=1)
        events.append(
            {
                "title": str(item.get("title", "") or "Untitled"),
                "start_at": start_at,
                "end_at": end_at,
                "all_day": bool(item.get("all_day", False)),
                "location": str(item.get("location", "") or ""),
                "description": str(item.get("description", "") or ""),
                "source": str(item.get("source", "") or source),
                "uid": str(item.get("uid", "") or ""),
            }
        )
    return events


def _extract_mcp_events(payload: dict | list[dict] | None) -> list[dict]:
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    events = payload.get("events")
    if not isinstance(events, list):
        return []
    return [item for item in events if isinstance(item, dict)]


def _parse_datetime(value: object, *, fallback_tz: ZoneInfo) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return _ensure_timezone(parsed, fallback_tz)


def _ensure_timezone(value: datetime, fallback_tz: ZoneInfo) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=fallback_tz)
    return value
