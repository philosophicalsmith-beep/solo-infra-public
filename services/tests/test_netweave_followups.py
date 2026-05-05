"""NetWeave follow-up queue 读模型测试。"""

from datetime import datetime

from services.app.netweave_followups import execute
from services.netweave.store import create_contact, record_interaction


def test_netweave_followups_execute_builds_overdue_digest(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="吴总",
        relationship_type="partner",
        importance="high",
        primary_channel="wechat",
        now=datetime(2026, 4, 1, 8, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="说好周内给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 4, 1, 20, 0, 0),
    )

    result = execute(
        db_path,
        due_within_days=3,
        limit=5,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert result["summary"]["queue_count"] == 1
    assert result["summary"]["overdue_count"] == 1
    assert result["items"][0]["contact_id"] == contact["id"]
    assert result["items"][0]["follow_up_status"] == "overdue"
    assert result["items"][0]["suggested_action"] != ""
    assert "吴总" in result["message"]