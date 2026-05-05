from __future__ import annotations

import sqlite3

from services.app.world_intelligence_bundle import build_world_intelligence_event_decision_card_from_db
from services.app.world_intelligence_ingest import init_world_intelligence_tables
from test_world_intelligence_attention_pack import _seed_attention_events


def test_event_decision_card_exposes_required_fields_for_normal_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)

    card = build_world_intelligence_event_decision_card_from_db(
        db_path,
        event_id="wi-priority",
        now="2026-04-30T08:00:00Z",
    )

    assert card["status"] == "ok"
    assert card["contract_name"] == "world_intelligence_event_decision_card_v1"
    assert card["event_id"] == "wi-priority"
    assert card["title"]
    assert card["summary"]
    assert card["current_state"]["frontdoor_state"] == "未读"
    assert card["why_this_matters"]["reason_code"] == "multi_source_authority"
    assert card["what_changed"]["status"] == "baseline"
    assert card["trust"]["level"] == "high"
    assert card["source_basis"]
    assert card["suggested_actions"]
    assert card["knowledge_candidate"]["suggested_lane"] in {"event_dossier", "topic_chronicle"}
    assert card["writing_signal"]["eligible"] is True


def test_event_decision_card_explains_incremental_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE world_intel_events SET attention_state = 'updated' WHERE event_id = 'wi-follow'")
        conn.commit()

    card = build_world_intelligence_event_decision_card_from_db(
        db_path,
        event_id="wi-follow",
        now="2026-04-30T08:00:00Z",
    )

    assert card["current_state"]["frontdoor_state"] == "增量"
    assert card["why_this_matters"]["reason_code"] == "breaking_increment"
    assert card["what_changed"]["status"] == "updated"
    assert card["timeline_digest"][0]["update_id"] == "upd-follow-1"
    assert card["writing_signal"]["freshness"]["is_incremental"] is True


def test_event_decision_card_keeps_low_signal_as_watch_candidate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)

    card = build_world_intelligence_event_decision_card_from_db(
        db_path,
        event_id="wi-watch",
        now="2026-04-30T08:00:00Z",
    )

    assert card["status"] == "ok"
    assert card["why_this_matters"]["reason_code"] == "watch_low_signal"
    assert card["trust"]["level"] == "low"
    assert any(item["action_type"] == "mute_event" for item in card["suggested_actions"])
    assert card["knowledge_candidate"]["eligible"] is False


def test_event_decision_card_routes_governance_issue_to_preview_action(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE world_intel_events SET governance_state = 'dead_letter' WHERE event_id = 'wi-watch'")
        conn.commit()

    card = build_world_intelligence_event_decision_card_from_db(
        db_path,
        event_id="wi-watch",
        now="2026-04-30T08:00:00Z",
    )

    assert card["current_state"]["governance_state"] == "dead_letter"
    assert card["why_this_matters"]["reason_code"] == "needs_governance"
    l2_actions = [item for item in card["suggested_actions"] if item["risk_tier"] == "L2"]
    assert l2_actions
    assert l2_actions[0]["contract_name"] == "preview_world_intelligence_governance_actions_v1"
    assert l2_actions[0]["requires_approval"] is True


def test_event_decision_card_returns_stable_not_found(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    card = build_world_intelligence_event_decision_card_from_db(
        db_path,
        event_id="missing",
        now="2026-04-30T08:00:00Z",
    )

    assert card["status"] == "not_found"
    assert card["event_id"] == "missing"
    assert card["reason"] == "event_not_found"
    assert card["trust"]["risk_flags"] == ["event_not_found"]
    assert card["knowledge_candidate"]["eligible"] is False
