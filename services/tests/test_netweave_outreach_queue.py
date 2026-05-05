"""NetWeave outreach queue surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_outreach_queue_builds_explainable_drafts_for_due_contacts(tmp_path):
    from services.app.netweave_outreach_queue import execute

    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="沈总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="email",
        summary="确认会在本周给合作排期反馈",
        sentiment="neutral",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 28, 11, 0, 0),
    )

    result = execute(
        db_path,
        due_within_days=7,
        limit=5,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert result["summary"]["queue_count"] == 1
    assert result["items"][0]["contact_id"] == contact["id"]
    assert result["items"][0]["why_now"] != ""
    assert result["items"][0]["suggested_channel"] == "email"
    assert result["items"][0]["draft_message"] != ""
    assert result["items"][0]["safety_note"] != ""
    assert "沈总" in result["markdown"]
    assert result["items"][0]["draft_message"] in result["markdown"]
