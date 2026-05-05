"""Read-only calendar/free-busy/time-allocation status bundle."""

from __future__ import annotations

from datetime import UTC, datetime

from services.app.lifelog_calendar_pulse import execute as build_calendar_pulse
from services.lifelog.time_allocation import summarize_time_allocation


def build_calendar_time_status_bundle(
    *,
    db_path: str,
    target_date: str = "",
    calendar_sources: list[str] | None = None,
    caldav_payload: list[dict] | None = None,
    mcp_payload: dict | list[dict] | None = None,
    now: datetime | None = None,
    calendar_handler=None,
    time_allocation_handler=None,
) -> dict:
    """Build a read-only calendar/free-busy/time-allocation surface."""
    current = (now or datetime.now(UTC)).replace(microsecond=0)
    resolved_target_date = str(target_date or "").strip() or current.date().isoformat()
    if not str(db_path or "").strip():
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            target_date=resolved_target_date,
            reason="fact_db_not_configured",
        )

    calendar = (calendar_handler or build_calendar_pulse)(
        sources=list(calendar_sources or []),
        target_date=resolved_target_date,
        write_artifact=False,
        caldav_payload=caldav_payload,
        mcp_payload=mcp_payload,
        now=current,
    )
    time_allocation = (time_allocation_handler or summarize_time_allocation)(
        db_path,
        start_date=resolved_target_date,
        end_date=resolved_target_date,
    )
    calendar_summary = dict(calendar.get("summary", {}) or {})
    allocation_summary = dict(time_allocation.get("summary", {}) or {})
    time_allocation_degraded = time_allocation.get("status") == "unavailable"
    free_busy = _build_free_busy_summary(calendar)
    summary = {
        "event_count": int(calendar_summary.get("event_count", 0) or 0),
        "conflict_count": int(calendar_summary.get("conflict_count", 0) or 0),
        "free_slot_count": int(calendar_summary.get("free_slot_count", 0) or 0),
        "focus_window_count": int(calendar_summary.get("focus_window_count", 0) or 0),
        "block_count": int(allocation_summary.get("block_count", 0) or 0),
        "focus_minutes": int(allocation_summary.get("focus_minutes", 0) or 0),
        "consumption_minutes": int(allocation_summary.get("consumption_minutes", 0) or 0),
        "interruption_minutes": int(allocation_summary.get("interruption_minutes", 0) or 0),
    }
    overall_status = "degraded" if time_allocation_degraded else "ok"
    return {
        "status": overall_status,
        "surface": "calendar_time",
        "write_mode": "read_only",
        "generated_at": str(calendar.get("generated_at", current.isoformat()) or current.isoformat()),
        "target_date": str(calendar.get("target_date", resolved_target_date) or resolved_target_date),
        "summary": summary,
        "free_busy": free_busy,
        "calendar": calendar,
        "time_allocation": time_allocation,
        "recommended_next_steps": _build_calendar_time_recommendations(summary=summary, free_busy=free_busy),
    }


def _build_unavailable_payload(*, generated_at: str, target_date: str, reason: str) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "surface": "calendar_time",
        "write_mode": "read_only",
        "generated_at": generated_at,
        "target_date": target_date,
        "summary": {
            "event_count": 0,
            "conflict_count": 0,
            "free_slot_count": 0,
            "focus_window_count": 0,
            "block_count": 0,
            "focus_minutes": 0,
            "consumption_minutes": 0,
            "interruption_minutes": 0,
        },
        "free_busy": {
            "busy_count": 0,
            "all_day_count": 0,
            "free_window_count": 0,
            "focus_window_count": 0,
        },
        "calendar": {},
        "time_allocation": {"summary": {"block_count": 0, "focus_minutes": 0, "consumption_minutes": 0, "interruption_minutes": 0}, "items": []},
        "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle", "reason": reason}],
    }


def _build_free_busy_summary(calendar: dict) -> dict:
    events = list(calendar.get("events", []) or [])
    free_windows = list(calendar.get("free_windows", []) or [])
    focus_windows = list(calendar.get("focus_windows", []) or [])
    return {
        "busy_count": len([item for item in events if not bool(item.get("all_day", False))]),
        "all_day_count": len([item for item in events if bool(item.get("all_day", False))]),
        "free_window_count": len(free_windows),
        "focus_window_count": len(focus_windows),
    }


def _build_calendar_time_recommendations(*, summary: dict, free_busy: dict) -> list[dict]:
    if int(summary.get("conflict_count", 0) or 0) > 0:
        return [{"tool_name": "calendar_time_status_bundle", "reason": "calendar_conflict_detected", "recommended_action": "review_conflicts"}]
    if int(free_busy.get("focus_window_count", 0) or 0) > 0:
        return [{"tool_name": "calendar_time_status_bundle", "reason": "focus_window_available", "recommended_action": "protect_focus_block"}]
    if int(summary.get("interruption_minutes", 0) or 0) > int(summary.get("focus_minutes", 0) or 0):
        return [{"tool_name": "calendar_time_status_bundle", "reason": "interruption_pressure_high", "recommended_action": "rebalance_schedule"}]
    return [{"tool_name": "calendar_time_status_bundle", "reason": "calendar_surface_nominal", "recommended_action": "keep_monitoring"}]
