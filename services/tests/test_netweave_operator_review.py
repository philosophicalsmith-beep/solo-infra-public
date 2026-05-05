"""NetWeave operator review surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_operator_review_aggregates_dashboard_health_briefs_and_drafts(tmp_path):
    from services.app.netweave_operator_review import execute

    db_path = str(tmp_path / "fact.db")
    mentor = create_contact(
        db_path,
        full_name="韩老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    partner = create_contact(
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
        contact_id=mentor["id"],
        channel="wechat",
        summary="上次同步了季度进展",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=partner["id"],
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

    assert result["summary"]["total_contacts"] == 2
    assert result["dashboard"]["summary"]["total_contacts"] == 2
    assert result["health_queue"][0]["contact_id"] == partner["id"]
    assert result["top_contact_briefs"][0]["contact"]["id"] == partner["id"]
    assert result["outreach_queue"]["items"][0]["contact_id"] == partner["id"]
    assert result["markdown"] != ""
    assert "NetWeave Operator Review" in result["markdown"]
    assert "魏总" in result["markdown"]
