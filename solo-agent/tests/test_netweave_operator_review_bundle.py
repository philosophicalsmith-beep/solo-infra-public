from __future__ import annotations

from datetime import datetime

from services.app.netweave_review_session import execute as create_review_session
from services.netweave.store import create_contact, record_interaction
from services.netweave.store import record_relationship_decision as persist_relationship_decision
from solo_agent.control_plane.netweave_operator_review_bundle import build_netweave_operator_review_bundle


def test_build_netweave_operator_review_bundle_returns_operator_review_and_decision_state(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    mentor = create_contact(
        fact_db_path,
        full_name="韩老师",
        relationship_type="mentor",
        importance="high",
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        maintenance_interval_days=14,
        now=datetime(2026, 2, 20, 9, 0, 0),
    )
    partner = create_contact(
        fact_db_path,
        full_name="魏总",
        relationship_type="partner",
        importance="high",
        primary_channel="email",
        relationship_goal="推进合作排期",
        maintenance_interval_days=21,
        now=datetime(2026, 3, 10, 9, 0, 0),
    )
    record_interaction(
        fact_db_path,
        contact_id=mentor["id"],
        channel="wechat",
        summary="上次同步了季度进展",
        occurred_at=datetime(2026, 3, 1, 20, 0, 0),
    )
    record_interaction(
        fact_db_path,
        contact_id=partner["id"],
        channel="email",
        summary="确认本周给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 3, 28, 11, 0, 0),
    )
    session_payload = create_review_session(
        fact_db_path,
        limit=5,
        due_within_days=7,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    persist_relationship_decision(
        fact_db_path,
        session_id=session_payload["session"]["id"],
        contact_id=partner["id"],
        decision="now",
        note="今天补发合作排期跟进",
        now=datetime(2026, 4, 3, 9, 10, 0),
    )

    bundle = build_netweave_operator_review_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}},
        session_id=session_payload["session"]["id"],
        limit=5,
        due_within_days=7,
    )

    assert bundle["status"] == "ok"
    assert bundle["surface"] == "netweave_operator_review"
    assert bundle["write_mode"] == "read_only"
    assert bundle["summary"]["total_contacts"] == 2
    assert bundle["summary"]["decision_count"] == 1
    assert bundle["operator_review"]["summary"]["critical_contacts"] >= 1
    assert bundle["decision_queue"]["summary"]["total_decisions"] == 1
    assert bundle["recommended_next_steps"][0]["tool_name"] == "netweave_operator_review_bundle"


def test_build_netweave_operator_review_bundle_degrades_without_session_id(tmp_path):
    bundle = build_netweave_operator_review_bundle(
        runtime_config={"state": {"fact_db": str(tmp_path / "fact.db")}},
        session_id="",
    )

    assert bundle["status"] == "ok"
    assert bundle["decision_queue"]["status"] == "unavailable"
    assert bundle["decision_queue"]["reason"] == "session_id_not_provided"
