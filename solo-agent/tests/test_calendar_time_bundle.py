"""Tests for the Wave 5C calendar time bundle."""

from __future__ import annotations

from solo_agent.control_plane.calendar_time_bundle import build_calendar_time_bundle


def test_build_calendar_time_bundle_summarizes_calendar_time_status():
    bundle = build_calendar_time_bundle(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        status_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "calendar_time",
            "write_mode": "read_only",
            "generated_at": "2026-04-07T09:00:00",
            "target_date": "2026-04-07",
            "summary": {
                "event_count": 2,
                "conflict_count": 0,
                "free_slot_count": 3,
                "focus_window_count": 2,
                "block_count": 1,
                "focus_minutes": 90,
                "consumption_minutes": 0,
                "interruption_minutes": 0,
            },
            "free_busy": {"busy_count": 2, "all_day_count": 0, "free_window_count": 3, "focus_window_count": 2},
            "calendar": {"events": []},
            "time_allocation": {"summary": {"focus_minutes": 90}},
            "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle", "reason": "focus_window_available"}],
        },
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "calendar_time"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["focus_minutes"] == 90
    assert bundle["free_busy"]["busy_count"] == 2
    assert bundle["recommended_next_steps"][0]["tool_name"] == "calendar_time_status_bundle"
