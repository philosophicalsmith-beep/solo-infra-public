"""NetWeave review closeout surface tests."""

from datetime import datetime

from services.netweave.store import create_contact, record_interaction


def test_netweave_review_closeout_summarizes_decisions_and_closes_session(tmp_path):
    from services.app.netweave_review_closeout import execute as close_review_session
    from services.app.netweave_review_session import execute as start_review_session
    from services.netweave.store import record_relationship_decision

    db_path = str(tmp_path / "fact.db")
    contact = create_contact(
        db_path,
        full_name="魏总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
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
    session = start_review_session(
        db_path,
        limit=5,
        due_within_days=7,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )["session"]
    record_relationship_decision(
        db_path,
        session_id=session["id"],
        contact_id=contact["id"],
        decision="this_week",
        note="本周完成合作排期补跟进",
        now=datetime(2026, 4, 3, 9, 5, 0),
    )

    result = close_review_session(
        db_path,
        session_id=session["id"],
        now=datetime(2026, 4, 3, 9, 30, 0),
    )

    assert result["session"]["status"] == "closed"
    assert result["summary"]["total_decisions"] == 1
    assert result["summary"]["undecided_contacts"] == 0
    assert result["decision_queue"]["buckets"]["this_week"][0]["contact"]["id"] == contact["id"]
    assert "NetWeave Review Closeout" in result["markdown"]
