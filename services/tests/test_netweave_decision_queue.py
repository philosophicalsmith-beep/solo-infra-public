"""NetWeave decision queue surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_decision_queue_groups_latest_decisions_by_bucket(tmp_path):
    from services.app.netweave_decision_queue import execute as build_decision_queue
    from services.app.netweave_review_session import execute as start_review_session
    from services.netweave.store import record_relationship_decision

    db_path = str(tmp_path / "fact.db")
    now_contact = create_contact(
        db_path,
        full_name="韩老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    watch_contact = create_contact(
        db_path,
        full_name="许总",
        relationship_type="partner",
        importance="medium",
        primary_channel="email",
        maintenance_interval_days=21,
        now=datetime(2026, 3, 20, 9, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=now_contact["id"],
        channel="wechat",
        summary="上次同步了季度进展",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=watch_contact["id"],
        channel="email",
        summary="保持季度互通",
        occurred_at=datetime(2026, 3, 28, 10, 0, 0),
    )
    session = start_review_session(
        db_path,
        limit=5,
        due_within_days=7,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )["session"]
    record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=now_contact["id"],
        decision="now",
        note="今天补发一条消息",
        now=datetime(2026, 4, 3, 9, 5, 0),
    )
    record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=watch_contact["id"],
        decision="watch",
        note="先观察两周",
        now=datetime(2026, 4, 3, 9, 10, 0),
    )

    result = build_decision_queue(
        db_path,
        session_id=session["id"],
        now=datetime(2026, 4, 3, 9, 30, 0),
    )

    assert result["summary"]["total_decisions"] == 2
    assert result["buckets"]["now"][0]["contact"]["id"] == now_contact["id"]
    assert result["buckets"]["watch"][0]["contact"]["id"] == watch_contact["id"]
    assert result["buckets"]["now"][0]["brief"]["recommended_next_step"] != ""
    assert "NetWeave Decision Queue" in result["markdown"]
