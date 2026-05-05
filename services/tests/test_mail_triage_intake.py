"""Mail intake adapter tests."""

from datetime import datetime
from pathlib import Path

from services.app.mail_triage_intake import execute


def test_mail_triage_intake_normalizes_fixture_messages():
    fixture_dir = Path(__file__).parent / "fixtures" / "mail"

    payload = execute(
        source="fixture",
        fixture_dir=str(fixture_dir),
        now=datetime(2026, 4, 9, 8, 30, 0),
    )

    assert payload["source"] == "fixture"
    assert payload["summary"]["total_messages"] == 3
    assert payload["summary"]["unread_messages"] == 2
    assert payload["summary"]["thread_count"] == 2
    assert payload["generated_at"] == "2026-04-09T08:30:00"
    assert payload["items"][0] == {
        "sender": "alerts@example.com",
        "subject": "Quarterly tax reminder",
        "summary": "Need to prepare tax worksheet before Friday.",
        "received_at": "2026-04-08T21:30:00",
        "is_unread": True,
        "thread_id": "thread-tax-001",
    }
    assert "Mail intake" in payload["message"]


def test_mail_triage_intake_can_filter_unread_and_limit_results():
    fixture_dir = Path(__file__).parent / "fixtures" / "mail"

    payload = execute(
        source="fixture",
        fixture_dir=str(fixture_dir),
        unread_only=True,
        limit=1,
        now=datetime(2026, 4, 9, 8, 45, 0),
    )

    assert payload["summary"]["total_messages"] == 1
    assert payload["summary"]["unread_messages"] == 1
    assert payload["summary"]["thread_count"] == 1
    assert [item["sender"] for item in payload["items"]] == ["alerts@example.com"]
