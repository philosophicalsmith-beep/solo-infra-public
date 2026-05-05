"""Calendar connector tests."""

from datetime import datetime

from services.app.calendar_connector import load_calendar_events


SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:ics-event-1
DTSTART;TZID=Asia/Hong_Kong:20260407T090000
DTEND;TZID=Asia/Hong_Kong:20260407T100000
SUMMARY:ICS 例会
END:VEVENT
BEGIN:VEVENT
UID:ics-event-2
DTSTART;VALUE=DATE:20260407
DTEND;VALUE=DATE:20260408
SUMMARY:ICS 全天提醒
END:VEVENT
END:VCALENDAR
"""


def test_calendar_connector_unifies_ics_caldav_and_mcp_payloads(tmp_path):
    ics_path = tmp_path / "calendar.ics"
    ics_path.write_text(SAMPLE_ICS, encoding="utf-8")

    events = load_calendar_events(
        ics_paths=[str(ics_path)],
        caldav_payload=[
            {
                "title": "CalDAV 专注块",
                "start_at": "2026-04-07T14:00:00+08:00",
                "end_at": "2026-04-07T15:30:00+08:00",
                "source": "caldav",
                "uid": "caldav-event-1",
            }
        ],
        mcp_payload={
            "events": [
                {
                    "title": "MCP 外部会议",
                    "start_at": "2026-04-07T16:00:00+08:00",
                    "end_at": "2026-04-07T17:00:00+08:00",
                    "source": "mcp",
                    "uid": "mcp-event-1",
                }
            ]
        },
        fallback_timezone="Asia/Hong_Kong",
    )

    titles = [event["title"] for event in events]

    assert titles == ["ICS 全天提醒", "ICS 例会", "CalDAV 专注块", "MCP 外部会议"]
    assert events[0]["all_day"] is True
    assert events[1]["start_at"] == datetime.fromisoformat("2026-04-07T09:00:00+08:00")
    assert events[2]["source"] == "caldav"
    assert events[3]["source"] == "mcp"
