"""NetWeave contact brief surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_contact_brief_builds_human_readable_contact_brief(tmp_path):
    from services.app.netweave_contact_brief import execute

    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="许老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="汇报了项目阶段进展",
        sentiment="positive",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="约好本周补发合作材料",
        sentiment="neutral",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 27, 12, 0, 0),
    )

    result = execute(
        db_path,
        contact_id=contact["id"],
        now=datetime(2026, 4, 3, 9, 0, 0),
        history_limit=5,
    )

    assert result["contact"]["id"] == contact["id"]
    assert result["health"]["relationship_health_level"] == "critical"
    assert result["latest_follow_up"]["follow_up_status"] == "overdue"
    assert result["recent_interactions"][0]["summary"] == "约好本周补发合作材料"
    assert result["markdown"] != ""
    assert "许老师" in result["markdown"]
    assert result["recommended_next_step"] in result["markdown"]
