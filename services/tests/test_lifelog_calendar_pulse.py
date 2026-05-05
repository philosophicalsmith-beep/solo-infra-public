"""Calendar Pulse tests."""

from datetime import datetime
from pathlib import Path

from services.app.lifelog_calendar_pulse import execute


SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Solo Infra Tests//EN
BEGIN:VEVENT
UID:event-1
DTSTART;TZID=Asia/Hong_Kong:20260407T090000
DTEND;TZID=Asia/Hong_Kong:20260407T100000
SUMMARY:产品例会
LOCATION:Zoom
DESCRIPTION:同步本周进度
END:VEVENT
BEGIN:VEVENT
UID:event-2
DTSTART;TZID=Asia/Hong_Kong:20260407T094500
DTEND;TZID=Asia/Hong_Kong:20260407T103000
SUMMARY:投资人电话
DESCRIPTION:讨论月度里程碑
END:VEVENT
BEGIN:VEVENT
UID:event-3
DTSTART;TZID=Asia/Hong_Kong:20260407T140000
DTEND;TZID=Asia/Hong_Kong:20260407T153000
SUMMARY:深度工作块
DESCRIPTION:写方案
END:VEVENT
BEGIN:VEVENT
UID:event-4
DTSTART;VALUE=DATE:20260407
DTEND;VALUE=DATE:20260408
SUMMARY:全天提醒
DESCRIPTION:注意缴费
END:VEVENT
END:VCALENDAR
"""


def test_calendar_pulse_builds_timeline_free_busy_and_conflicts(tmp_path):
    ics_path = tmp_path / "calendar.ics"
    ics_path.write_text(SAMPLE_ICS, encoding="utf-8")

    result = execute(
        sources=[str(ics_path)],
        target_date="2026-04-07",
        human_notes_path=str(tmp_path / "human" / "notes"),
        write_artifact=True,
        day_start_hour=8,
        day_end_hour=22,
        now=datetime(2026, 4, 7, 8, 30, 0),
    )

    assert result["summary"]["event_count"] == 4
    assert result["summary"]["conflict_count"] == 1
    assert result["summary"]["free_slot_count"] >= 2
    assert result["summary"]["focus_window_count"] >= 2
    assert result["conflicts"][0]["left_title"] == "产品例会"
    assert result["conflicts"][0]["right_title"] == "投资人电话"
    assert result["events"][0]["all_day"] is True
    assert Path(result["output_path"]).exists()
    markdown = Path(result["output_path"]).read_text(encoding="utf-8")
    assert "# Calendar Pulse · 2026-04-07" in markdown
    assert "## Free Windows" in markdown
    assert "## Conflicts" in markdown


def test_calendar_pulse_gracefully_handles_empty_sources(tmp_path):
    result = execute(
        sources=[],
        target_date="2026-04-07",
        human_notes_path=str(tmp_path / "human" / "notes"),
        write_artifact=False,
        now=datetime(2026, 4, 7, 8, 30, 0),
    )

    assert result["summary"]["event_count"] == 0
    assert result["summary"]["free_slot_count"] >= 1
    assert result["conflicts"] == []
    assert "当前没有日历事件" in result["message"]


def test_calendar_pulse_clips_events_to_target_day(tmp_path):
    overnight_ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:event-overnight
DTSTART;TZID=Asia/Hong_Kong:20260406T233000
DTEND;TZID=Asia/Hong_Kong:20260407T003000
SUMMARY:跨天维护窗口
END:VEVENT
END:VCALENDAR
"""
    ics_path = tmp_path / "overnight.ics"
    ics_path.write_text(overnight_ics, encoding="utf-8")

    result = execute(
        sources=[str(ics_path)],
        target_date="2026-04-07",
        write_artifact=False,
        now=datetime(2026, 4, 7, 9, 0, 0),
    )

    assert result["summary"]["event_count"] == 1
    assert result["events"][0]["start_at"].endswith("00:00:00+08:00")
    assert result["events"][0]["end_at"].endswith("00:30:00+08:00")


def test_calendar_pulse_can_consume_connector_payloads_without_local_ics(tmp_path):
    result = execute(
        sources=[],
        target_date="2026-04-07",
        write_artifact=False,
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

    assert result["summary"]["event_count"] == 2
    assert result["events"][0]["title"] == "CalDAV 深度工作"
    assert result["events"][1]["title"] == "MCP 复盘"
    assert result["summary"]["free_slot_count"] >= 1
