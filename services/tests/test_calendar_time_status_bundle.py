"""Calendar time status bundle tests."""

from __future__ import annotations

from datetime import UTC, datetime

import services.app.calendar_time_status_bundle as bundle_module
from services.app.calendar_time_status_bundle import build_calendar_time_status_bundle
from services.lifelog.time_allocation import record_time_block


def test_build_calendar_time_status_bundle_summarizes_free_busy_and_time_allocation(tmp_path):
    db_path = str(tmp_path / "fact.db")
    record_time_block(
        db_path,
        category="focus",
        label="实现 Wave 5C",
        duration_minutes=90,
        energy="high",
        recorded_at=datetime(2026, 4, 7, 8, 0, 0),
        now=datetime(2026, 4, 7, 8, 0, 0),
    )

    bundle = build_calendar_time_status_bundle(
        db_path=db_path,
        target_date="2026-04-07",
        caldav_payload=[
            {
                "title": "CalDAV 深度工作",
                "start_at": "2026-04-07T13:00:00+08:00",
                "end_at": "2026-04-07T15:00:00+08:00",
                "source": "caldav",
                "uid": "caldav-1",
            }
        ],
        mcp_payload={
            "events": [
                {
                    "title": "MCP 复盘",
                    "start_at": "2026-04-07T16:30:00+08:00",
                    "end_at": "2026-04-07T17:00:00+08:00",
                    "source": "mcp",
                    "uid": "mcp-1",
                }
            ]
        },
        now=datetime(2026, 4, 7, 9, 0, 0),
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "calendar_time"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["event_count"] == 2
    assert bundle["summary"]["focus_minutes"] == 90
    assert bundle["free_busy"]["busy_count"] == 2
    assert bundle["time_allocation"]["summary"]["focus_minutes"] == 90
    assert bundle["recommended_next_steps"][0]["tool_name"] == "calendar_time_status_bundle"


def test_build_calendar_time_status_bundle_degrades_without_fact_db():
    bundle = build_calendar_time_status_bundle(
        db_path="",
        target_date="2026-04-07",
    )

    assert bundle["status"] == "unavailable"
    assert bundle["reason"] == "fact_db_not_configured"
    assert bundle["surface"] == "calendar_time"


def test_build_calendar_time_status_bundle_uses_utc_now_when_target_date_missing(monkeypatch):
    captured = {}

    class FakeDateTime:
        UTC = UTC

        @classmethod
        def now(cls, tz=None):
            captured["tz"] = tz
            return datetime(2026, 4, 7, 1, 30, 0, tzinfo=tz)

    monkeypatch.setattr(bundle_module, "datetime", FakeDateTime)

    bundle = build_calendar_time_status_bundle(
        db_path="/tmp/fact.db",
        calendar_handler=lambda **kwargs: captured.update(calendar_now=kwargs["now"])
        or {
            "generated_at": "2026-04-07T01:30:00",
            "target_date": kwargs["target_date"],
            "summary": {"event_count": 0, "conflict_count": 0, "free_slot_count": 1, "focus_window_count": 1},
            "events": [],
            "free_windows": [{"start_at": "2026-04-07T08:00:00+08:00", "end_at": "2026-04-07T22:00:00+08:00", "duration_minutes": 840}],
            "focus_windows": [{"start_at": "2026-04-07T08:00:00+08:00", "end_at": "2026-04-07T22:00:00+08:00", "duration_minutes": 840}],
            "conflicts": [],
            "message": "ok",
        },
        time_allocation_handler=lambda db_path, start_date, end_date: {
            "summary": {"block_count": 0, "focus_minutes": 0, "consumption_minutes": 0, "interruption_minutes": 0},
            "items": [],
        },
    )

    assert bundle["target_date"] == "2026-04-07"
    assert bundle["generated_at"] == "2026-04-07T01:30:00"
    assert captured["tz"] is UTC
    assert captured["calendar_now"].tzinfo is UTC


def test_calendar_bundle_propagates_degraded_when_time_allocation_returns_unavailable():
    """time_allocation 层返回 status=unavailable → bundle 顶层必须是 status=degraded。
    回归点：之前缺表时 summarize_time_allocation 返回 status=ok，bundle 层完全不可见异常。"""
    bundle = build_calendar_time_status_bundle(
        db_path="/tmp/fact.db",
        target_date="2026-04-07",
        calendar_handler=lambda **kwargs: {
            "generated_at": "2026-04-07T09:00:00",
            "target_date": kwargs["target_date"],
            "summary": {"event_count": 1, "conflict_count": 0, "free_slot_count": 1, "focus_window_count": 1},
            "events": [],
            "free_windows": [],
            "focus_windows": [],
            "conflicts": [],
            "message": "ok",
        },
        time_allocation_handler=lambda db_path, start_date, end_date: {
            "status": "unavailable",
            "reason": "time_allocation_schema_not_ready",
            "window": {"start_date": start_date, "end_date": end_date},
            "summary": {"block_count": 0, "focus_minutes": 0, "consumption_minutes": 0, "interruption_minutes": 0},
            "items": [],
        },
    )

    assert bundle["status"] == "degraded"
    assert bundle["summary"]["focus_minutes"] == 0
