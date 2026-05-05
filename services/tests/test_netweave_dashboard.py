"""NetWeave dashboard read surface tests."""

from datetime import datetime

from services.app.netweave_dashboard import execute
from services.netweave.store import create_contact, record_interaction


def test_netweave_dashboard_aggregates_review_followups_contacts_and_timeline(tmp_path):
    db_path = str(tmp_path / "fact.db")
    mentor = create_contact(
        db_path,
        full_name="陈老师",
        relationship_type="mentor",
        importance="high",
        maintenance_interval_days=10,
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        now=datetime(2026, 3, 1, 8, 0, 0),
    )
    partner = create_contact(
        db_path,
        full_name="吴总",
        relationship_type="partner",
        importance="high",
        maintenance_interval_days=30,
        primary_channel="email",
        relationship_goal="推进合作落地",
        now=datetime(2026, 3, 15, 8, 0, 0),
    )

    record_interaction(
        db_path,
        contact_id=mentor["id"],
        channel="wechat",
        summary="汇报了当前项目进展",
        occurred_at=datetime(2026, 3, 20, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=partner["id"],
        channel="email",
        summary="说好周内给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 4, 1, 20, 0, 0),
    )

    dashboard = execute(
        db_path,
        limit=5,
        due_within_days=7,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert "generated_at" in dashboard
    assert dashboard["summary"]["total_contacts"] == 2
    assert dashboard["summary"]["due_count"] == 1
    assert dashboard["summary"]["overdue_follow_up_count"] == 1
    assert dashboard["summary"]["high_importance_count"] == 2
    assert dashboard["maintenance_review"]["items"][0]["contact_id"] == mentor["id"]
    assert dashboard["follow_up_queue"]["items"][0]["contact_id"] == partner["id"]
    assert {item["id"] for item in dashboard["high_importance_contacts"]} == {mentor["id"], partner["id"]}
    assert dashboard["recent_interactions"][0]["contact_id"] == partner["id"]
    assert dashboard["recent_interactions"][1]["contact_id"] == mentor["id"]
    assert "# NetWeave Dashboard" in dashboard["message"]
    assert "陈老师" in dashboard["message"]
    assert "吴总" in dashboard["message"]
