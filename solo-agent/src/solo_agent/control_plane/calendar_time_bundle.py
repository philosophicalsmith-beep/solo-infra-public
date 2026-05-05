"""Wave 5C read-only calendar time bundle."""

from __future__ import annotations

from services.app.calendar_time_status_bundle import build_calendar_time_status_bundle


def build_calendar_time_bundle(
    *,
    runtime_config: dict | None = None,
    target_date: str = "",
    status_builder=None,
) -> dict:
    """Build a read-only calendar/free-busy/time-allocation frontdoor bundle."""
    config = dict(runtime_config or {})
    state = dict(config.get("state", {}) or {})
    calendar_time_config = dict(config.get("calendar_time", {}) or {})
    return (status_builder or build_calendar_time_status_bundle)(
        db_path=str(state.get("fact_db", "") or ""),
        target_date=str(target_date or "").strip() or str(calendar_time_config.get("target_date", "") or ""),
        calendar_sources=list(calendar_time_config.get("sources", []) or []),
        caldav_payload=list(calendar_time_config.get("caldav_payload", []) or []),
        mcp_payload=(calendar_time_config.get("mcp_payload") or {}),
    )
