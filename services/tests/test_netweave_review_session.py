"""NetWeave review session surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_review_session_creates_persisted_session_from_operator_review(tmp_path):
    from services.app.netweave_review_session import execute

    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="魏总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        maintenance_interval_days=21,
        now=datetime(2026, 3, 10, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="email",
        summary="确认本周给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 28, 11, 0, 0),
    )

    result = execute(
        db_path,
        limit=5,
        due_within_days=7,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert result["session"]["status"] == "open"
    assert result["session"]["summary"]["total_contacts"] == 1
    assert result["session"]["queue_snapshot"][0]["contact_id"] == contact["id"]
    assert result["review"]["health_queue"][0]["contact_id"] == contact["id"]
    assert "NetWeave Review Session" in result["markdown"]
