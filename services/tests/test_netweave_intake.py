"""NetWeave intake surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, list_contacts, list_interactions


def test_netweave_intake_upserts_existing_unique_name_contact_and_records_interaction(tmp_path):
    from services.app.netweave_intake import execute

    db_path = str(tmp_path / "fact.db")
    existing = create_contact(
        db_path,
        full_name="魏总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    result = execute(
        db_path,
        full_name="魏总",
        channel="wechat",
        summary="约好周内补发合作排期",
        follow_up_date="2026-04-05",
        occurred_at=datetime(2026, 4, 3, 10, 0, 0),
        importance="high",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    contacts = list_contacts(db_path, status="all", limit=10)
    interactions = list_interactions(db_path, contact_id=existing["id"], limit=10)

    assert len(contacts) == 1
    assert result["identity_preview"]["resolution"] in {"matched_name_unique", "matched_existing"}
    assert result["contact"]["id"] == existing["id"]
    assert result["interaction"]["contact_id"] == existing["id"]
    assert interactions[0]["follow_up_date"] == "2026-04-05"
    assert "NetWeave Intake Result" in result["markdown"]
