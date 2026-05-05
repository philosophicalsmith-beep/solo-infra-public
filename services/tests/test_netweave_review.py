"""NetWeave 关系维护盘点测试。"""

from datetime import datetime

from services.app.netweave_review import execute
from services.netweave.store import create_contact, record_interaction


def test_netweave_review_builds_due_contact_digest(tmp_path):
    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="陈老师",
        relationship_type="mentor",
        importance="high",
        maintenance_interval_days=10,
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        now=datetime(2026, 3, 1, 8, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=contact["id"],
        channel="wechat",
        summary="汇报了当前项目进展",
        occurred_at=datetime(2026, 3, 20, 20, 0, 0),
    )

    review = execute(
        db_path,
        limit=5,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    assert review["summary"]["total_contacts"] == 1
    assert review["summary"]["due_count"] == 1
    assert review["items"][0]["contact_id"] == contact["id"]
    assert review["items"][0]["maintenance_status"] == "overdue"
    assert review["items"][0]["suggested_action"] != ""
    assert "陈老师" in review["message"]