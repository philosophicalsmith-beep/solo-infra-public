from __future__ import annotations

from solo_agent.control_plane.catalog import build_shared_contract_payload, build_tool_catalog
from solo_agent.control_plane.read_models import (
    world_intelligence_mark_read_data,
    list_intelligence_event_ids_data,
    list_intelligence_event_titles_data,
    preview_world_intelligence_feedback_data,
    record_world_intelligence_feedback_data,
    world_intelligence_attention_pack_data,
    world_intelligence_attention_policy_data,
    world_intelligence_event_decision_card_data,
)
from solo_agent.control_plane.world_intelligence_bundle import world_intelligence_bundle_data


def test_world_intelligence_bundle_data_wraps_shared_contract(tmp_path):
    payload = world_intelligence_bundle_data(
        str(tmp_path / "fact.db"),
        bundle_builder=lambda db_path: {
            "status": "ok",
            "headline": "过去24小时世界态势图",
            "categories": [],
            "quality_report": {},
            "classification_review_queue": [],
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_bundle_v1"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_bundle"


def test_world_intelligence_consumption_contracts_are_cataloged():
    attention_pack = build_shared_contract_payload("world_intelligence_attention_pack_v1")
    decision_card = build_shared_contract_payload("world_intelligence_event_decision_card_v1")
    attention_policy = build_shared_contract_payload("world_intelligence_attention_policy_v1")
    feedback = build_shared_contract_payload("world_intelligence_feedback_v1")
    mark_read = build_shared_contract_payload("world_intelligence_mark_read_v1")
    event_ids = build_shared_contract_payload("world_intelligence_event_id_list_v1")
    event_titles = build_shared_contract_payload("world_intelligence_event_title_list_v1")

    assert {
        "status",
        "contract_name",
        "window",
        "attention_budget",
        "priority_items",
        "watch_items",
        "followup_items",
        "weak_signals",
        "source_health",
        "backlog_health",
        "generated_at",
    } <= set(attention_pack["required_fields"])
    assert {
        "event_id",
        "title",
        "summary",
        "main_category",
        "primary_geo",
        "attention_tier",
        "why_this_matters",
        "trust",
        "suggested_actions",
        "freshness",
        "source_basis",
    } <= set(attention_pack["item_required_fields"])
    assert {"daily_brief", "brief_text", "narrative"} <= set(attention_pack["forbidden_fields"])
    assert "why_this_matters" in decision_card["required_fields"]
    assert "suggested_actions" in decision_card["required_fields"]
    assert "priority_rules" in attention_policy["required_fields"]
    assert feedback["side_effect_scope"] == "append_only_feedback_receipt"
    assert {"ranking_update", "knowledge_layer_write", "writing_system_call"} <= set(feedback["non_goals"])
    assert mark_read["side_effect_scope"] == "event_read_state_update_with_receipt"
    assert mark_read["required_inputs"] == ["event_id", "reason", "request_id"]
    assert event_ids["payload_modes"] == ["world_intelligence_event_id_list"]
    assert event_ids["required_inputs"] == ["before", "after", "state_filter", "limit", "offset"]
    assert event_ids["max_limit"] == 500
    assert event_titles["payload_modes"] == ["world_intelligence_event_title_list"]
    assert event_titles["item_required_fields"] == [
        "event_id",
        "title_cn",
        "title_original",
        "sort_time",
        "frontdoor_state",
    ]
    assert event_titles["sort_by"] == ["sort_time", "importance"]


def test_world_intelligence_consumption_tools_have_risk_tiers():
    catalog = build_tool_catalog()
    tools = {tool["name"]: tool for tool in catalog["tools"]}

    assert tools["world_intelligence_attention_pack"]["risk_level"] == "L0"
    assert tools["world_intelligence_event_decision_card"]["risk_level"] == "L0"
    assert tools["world_intelligence_attention_policy"]["risk_level"] == "L0"
    assert tools["list_intelligence_event_ids"]["risk_level"] == "L0"
    assert tools["list_intelligence_event_titles"]["risk_level"] == "L0"
    assert tools["preview_world_intelligence_feedback"]["risk_level"] == "L0"
    assert tools["record_world_intelligence_feedback"]["risk_level"] == "L1"
    assert tools["world_intelligence_mark_read"]["risk_level"] == "L1"
    assert tools["inspect_world_intelligence_feedback_receipts"]["risk_level"] == "L0"
    assert tools["record_world_intelligence_feedback"]["operator_surface"]["tool_access"] == "append_only_write"
    assert tools["world_intelligence_mark_read"]["operator_surface"]["tool_access"] == "state_write"
    assert tools["list_intelligence_event_ids"]["operator_surface"]["tool_access"] == "read_only"
    assert tools["list_intelligence_event_titles"]["operator_surface"]["tool_access"] == "read_only"
    assert "record_world_intelligence_feedback" not in catalog["client_contract"]["parameterized_read_tools"]
    assert "list_intelligence_event_ids" in catalog["client_contract"]["parameterized_read_tools"]
    assert "list_intelligence_event_titles" in catalog["client_contract"]["parameterized_read_tools"]
    assert "record_world_intelligence_feedback" in catalog["client_contract"]["write_governance_tools"]
    assert "world_intelligence_mark_read" in catalog["client_contract"]["write_governance_tools"]


def test_world_intelligence_attention_pack_data_wraps_contract():
    payload = world_intelligence_attention_pack_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        pack_handler=lambda fact_db_path, **kwargs: {
            "status": "ok",
            "contract_name": "world_intelligence_attention_pack_v1",
            "window": {},
            "attention_budget": {},
            "priority_items": [],
            "watch_items": [],
            "followup_items": [],
            "weak_signals": [],
            "source_health": {},
            "backlog_health": {},
            "generated_at": "2026-04-30T08:00:00Z",
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_attention_pack_v1"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_attention_pack"


def test_world_intelligence_decision_card_data_wraps_contract():
    payload = world_intelligence_event_decision_card_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_id="wi-1",
        card_handler=lambda db_path, event_id: {
            "status": "ok",
            "contract_name": "world_intelligence_event_decision_card_v1",
            "event_id": event_id,
            "title": "事件",
            "summary": "摘要",
            "current_state": {},
            "why_this_matters": {},
            "what_changed": {},
            "trust": {},
            "timeline_digest": [],
            "source_basis": [],
            "suggested_actions": [],
            "governance_state": {},
            "knowledge_candidate": {},
            "writing_signal": {},
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_event_decision_card_v1"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_event_decision_card"
    assert payload["event_id"] == "wi-1"


def test_world_intelligence_attention_policy_data_wraps_contract():
    payload = world_intelligence_attention_policy_data(runtime_config={"state": {"fact_db": "/tmp/fact.db"}})

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_attention_policy_v1"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_attention_policy"
    assert payload["priority_limit"] == 5


def test_world_intelligence_feedback_data_wraps_contract():
    preview = preview_world_intelligence_feedback_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_id="wi-1",
        feedback_type="follow_event",
        reason="track",
        request_id="fb-1",
        preview_handler=lambda fact_db_path, event_id, feedback_type, reason, request_id="", actor="": {
            "status": "ok",
            "event_id": event_id,
            "feedback_type": feedback_type,
            "reason": reason,
            "request_id": request_id,
            "receipt": {"request_id": request_id, "event_id": event_id, "feedback_type": feedback_type, "reason": reason},
        },
    )
    recorded = record_world_intelligence_feedback_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_id="wi-1",
        feedback_type="follow_event",
        reason="track",
        request_id="fb-1",
        principal_id="operator",
        cockpit_name="copilot_cli",
        record_handler=lambda fact_db_path, event_id, feedback_type, reason, request_id, actor="": {
            "status": "ok",
            "event_id": event_id,
            "feedback_type": feedback_type,
            "reason": reason,
            "request_id": request_id,
            "created_at": "2026-04-30T08:00:00Z",
            "receipt": {"receipt_id": "r1", "request_id": request_id, "event_id": event_id, "feedback_type": feedback_type, "reason": reason, "created_at": "2026-04-30T08:00:00Z"},
        },
    )

    assert preview["shared_contract"]["contract_name"] == "world_intelligence_feedback_v1"
    assert preview["operator_surface"]["tool_access"] == "preview_only"
    assert recorded["shared_contract"]["contract_name"] == "world_intelligence_feedback_v1"
    assert recorded["operator_surface"]["tool_access"] == "append_only_write"
    assert recorded["receipt"]["created_at"] == "2026-04-30T08:00:00Z"


def test_world_intelligence_mark_read_data_wraps_contract():
    payload = world_intelligence_mark_read_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
        principal_id="hermes",
        cockpit_name="hermes_operator",
        mark_read_handler=lambda fact_db_path, event_id, reason, request_id, actor="": {
            "status": "ok",
            "contract_name": "world_intelligence_mark_read_v1",
            "event_id": event_id,
            "reason": reason,
            "request_id": request_id,
            "actor": actor,
            "frontdoor_state": "已读",
            "previous_frontdoor_state": "未读",
            "receipt": {
                "receipt_id": "r1",
                "request_id": request_id,
                "event_id": event_id,
                "action_type": "mark_read",
                "reason": reason,
                "actor": actor,
                "created_at": "2026-05-02T12:00:00Z",
            },
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_mark_read_v1"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_mark_read"
    assert payload["operator_surface"]["tool_access"] == "state_write"
    assert payload["frontdoor_state"] == "已读"


def test_list_intelligence_event_ids_data_wraps_contract():
    payload = list_intelligence_event_ids_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        before="2026-05-01T16:00:00Z",
        after="2026-04-01T00:00:00Z",
        state_filter="unread",
        limit=500,
        offset=20,
        list_handler=lambda fact_db_path, before="", after="", state_filter="unread", limit=100, offset=0, **kwargs: {
            "status": "ok",
            "count": 1,
            "event_ids": ["wi-1"],
            "items": [
                {
                    "event_id": "wi-1",
                    "title_cn": "事件",
                    "sort_time": before,
                    "frontdoor_state": "未读",
                }
            ],
            "filters": {
                "before": before,
                "after": after,
                "state_filter": state_filter,
                "limit": limit,
                "offset": offset,
            },
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_event_id_list_v1"
    assert payload["operator_surface"]["tool_name"] == "list_intelligence_event_ids"
    assert payload["operator_surface"]["tool_access"] == "read_only"
    assert payload["event_ids"] == ["wi-1"]
    assert payload["filters"]["limit"] == 500


def test_list_intelligence_event_titles_data_wraps_contract():
    payload = list_intelligence_event_titles_data(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        state_filter="unread",
        sort_by="importance",
        limit=100,
        offset=20,
        list_handler=lambda fact_db_path, state_filter="unread", sort_by="sort_time", limit=100, offset=0, **kwargs: {
            "status": "ok",
            "count": 1,
            "items": [
                {
                    "event_id": "wi-1",
                    "title_cn": "特朗普宣布对欧盟汽车加征25%关税",
                    "title_original": "Trump announces 25 percent tariff on EU cars",
                    "sort_time": "2026-05-01T16:00:00Z",
                    "frontdoor_state": "未读",
                }
            ],
            "filters": {
                "state_filter": state_filter,
                "sort_by": sort_by,
                "limit": limit,
                "offset": offset,
            },
        },
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_event_title_list_v1"
    assert payload["operator_surface"]["tool_name"] == "list_intelligence_event_titles"
    assert payload["operator_surface"]["tool_access"] == "read_only"
    assert payload["items"][0]["title_original"] == "Trump announces 25 percent tariff on EU cars"
    assert payload["filters"]["sort_by"] == "importance"
