"""最小只读控制平面 server 测试。"""

import builtins
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tomllib
from types import ModuleType

import pytest

import solo_agent.control_plane.catalog as catalog_module
import solo_agent.control_plane.server as server_module
from solo_agent.control_plane.server import CONTROL_PLANE_SERVER_NAME, create_control_plane_server

LEGACY_AUDIT_TOOL_NAMES = {
    "event_cluster_eval_sample",
    "snapshot_audit",
    "cluster_audit",
    "event_settlement_audit",
    "daily_window_audit",
    "daily_batch_audit",
    "daily_commit_audit",
    "daily_serial_audit",
    "soft_merge_audit",
    "soft_merge_judgement_audit",
    "soft_merge_near_miss_audit",
    "relation_shadow_audit",
    "relation_llm_shadow_audit",
}


def _approved_gate(request_id: str, operations: list[str] | None = None) -> tuple[dict, dict]:
    approved_operations = list(operations or ["apply"])
    issued_at = datetime.now().astimezone()
    expires_at = issued_at + timedelta(minutes=20)
    return (
        {
            "request_id": request_id,
            "verdict": "approved",
            "reviewed_by": "workflow-operator",
            "approved_operations": approved_operations,
        },
        {
            "request_id": request_id,
            "lease_status": "active",
            "approved_operations": approved_operations,
            "issued_at": issued_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "ttl_seconds": 20 * 60,
        },
    )


class FakeFastMCP:
    """测试用的最小 FastMCP 替身。"""

    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}
        self.custom_routes: list[dict] = []
        self.ran = False

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator

    def custom_route(self, path: str, methods: list[str], name: str | None = None, include_in_schema: bool = True):
        def decorator(func):
            self.custom_routes.append(
                {
                    "path": path,
                    "methods": list(methods),
                    "name": name,
                    "include_in_schema": include_in_schema,
                    "func": func,
                }
            )
            return func

        return decorator

    def run(self) -> None:
        self.ran = True


class RecordingSSEFastMCP(FakeFastMCP):
    """记录 SSE 绑定参数与 run 调用的 FastMCP 替身。"""

    def __init__(
        self,
        name: str,
        instructions: str = "",
        *,
        host: str = "127.0.0.1",
        port: int = 8000,
        mount_path: str = "/",
        **kwargs,
    ):
        super().__init__(name, instructions=instructions)
        self.host = host
        self.port = port
        self.mount_path = mount_path
        self.extra_kwargs = dict(kwargs)
        self.run_calls: list[dict] = []

    def run(self, transport: str = "stdio", mount_path: str | None = None) -> None:
        self.ran = True
        self.run_calls.append(
            {
                "transport": transport,
                "mount_path": mount_path,
            }
        )

def _assert_read_only_contract(result: dict, *, tool_name: str, contract_name: str, required_fields: list[str]) -> None:
    assert result["shared_contract"]["contract_name"] == contract_name
    assert result["shared_contract"]["required_fields"] == required_fields
    assert result["operator_surface"]["tool_name"] == tool_name
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == contract_name


def test_create_control_plane_server_registers_minimal_read_only_tools():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        world_intelligence_entity_search_handler=lambda db_path, entity_name, limit=20: {"status": "ok", "events": []},
    )

    assert server.name == CONTROL_PLANE_SERVER_NAME
    assert set(server.tools) == {tool["name"] for tool in catalog_module.CONTROL_PLANE_TOOL_SPECS}
    assert "world_intelligence_manual_merge" not in server.tools
    assert "world_intelligence_manual_split" not in server.tools
    assert "world_intelligence_manual_relink" not in server.tools
    assert LEGACY_AUDIT_TOOL_NAMES.isdisjoint(server.tools)
    assert {
        "subsystem_inventory",
        "action_catalog",
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
    } <= set(server.tools)
    assert "最小控制平面" in server.instructions
    assert "bounded workflow" in server.instructions
    assert "daily-briefing" not in server.instructions


def test_world_intelligence_tool_descriptions_expose_discovery_hints():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
    )

    preview_desc = server.tools["preview_world_intelligence_batch_actions"]["description"]
    assert "mark_read_by_event_ids" in preview_desc
    assert "event_ids" in preview_desc
    assert "before/after/timezone" in preview_desc
    assert "state_filter" in preview_desc
    assert "detail_mode=compact/sample/full" in preview_desc

    execute_desc = server.tools["execute_approved_world_intelligence_batch_actions"]["description"]
    assert "request_id/reviewed_by/reason/actions" in execute_desc
    assert "不需要 L2 approval_verdict/execution_lease" in execute_desc
    assert "preview_world_intelligence_governance_actions" in execute_desc

    detail_desc = server.tools["world_intelligence_event_detail"]["description"]
    assert "fields" in detail_desc
    assert "title_cn" in detail_desc
    assert "merged_into_event_id" in detail_desc
    assert "recent_updates" in detail_desc

    list_desc = server.tools["list_intelligence_event_ids"]["description"]
    assert "批量操作前" in list_desc
    assert "Asia/Shanghai" in list_desc
    assert "state_filter=unread/read/all" in list_desc
    assert "limit 最大 500" in list_desc


def test_server_execute_approved_hotlist_intake_blocks_fake_approval_before_handler():
    def fail_handler(*args, **kwargs):
        raise AssertionError("hotlist intake handler should not run for rejected approval")

    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        execute_approved_hotlist_intake_handler=fail_handler,
    )

    result = server.tools["execute_approved_hotlist_intake"]["func"](
        request_id="hotlist-gate-001",
        reviewed_by="workflow-operator",
        reason="rejected approval must block",
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        approval_verdict={"request_id": "hotlist-gate-001", "verdict": "rejected"},
        execution_lease={"request_id": "hotlist-gate-001", "lease_status": "not_issued"},
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "approval_verdict_not_approved"
    assert result["execution_contract"]["contract_name"] == "execute_approved_hotlist_intake_v1"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_server_execute_approved_world_intelligence_batch_blocks_governance_before_handler():
    def fail_handler(*args, **kwargs):
        raise AssertionError("world intelligence batch handler should not run for rejected approval")

    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        execute_approved_world_intelligence_batch_actions_handler=fail_handler,
    )

    result = server.tools["execute_approved_world_intelligence_batch_actions"]["func"](
        request_id="wi-batch-gate-001",
        reviewed_by="workflow-operator",
        reason="rejected approval must block",
        actions=[{"action_type": "merge", "source_event_id": "wi-a", "target_event_id": "wi-b"}],
        approval_verdict={"request_id": "wi-batch-gate-001", "verdict": "rejected"},
        execution_lease={"request_id": "wi-batch-gate-001", "lease_status": "not_issued"},
    )

    assert result["status"] == "blocked"
    assert result["reason"] == "governance_action_requires_governance_lane"
    assert result["governance_action_types"] == ["merge"]
    assert result["execution_contract"]["contract_name"] == "execute_approved_world_intelligence_batch_actions_v1"
    assert result["operator_surface"]["tool_access"] == "state_write"


def test_server_preview_world_intelligence_batch_actions_passes_detail_mode_and_sample_limit():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        preview_world_intelligence_batch_actions_handler=lambda db_path, actions, actor="", detail_mode="compact", sample_limit=10: captured.update(
            {
                "db_path": db_path,
                "actions": actions,
                "actor": actor,
                "detail_mode": detail_mode,
                "sample_limit": sample_limit,
            }
        )
        or {
            "status": "ok",
            "mode": "preview",
            "detail_mode": detail_mode,
            "summary": {
                "action_count": 1,
                "ready_count": 1,
                "blocked_count": 0,
                "affected_event_count": 332,
                "db_write_count": 0,
            },
            "items": [
                {
                    "index": 0,
                    "action_type": "mark_read_by_event_ids",
                    "status": "ready",
                    "affected_count": 332,
                    "subject": {"event_id_count": 332, "sample_count": sample_limit, "truncated": True},
                }
            ],
        },
    )

    result = server.tools["preview_world_intelligence_batch_actions"]["func"](
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": ["wi-1"]}],
        detail_mode="sample",
        sample_limit=3,
    )

    assert result["status"] == "ok"
    assert result["detail_mode"] == "sample"
    assert result["summary"]["affected_event_count"] == 332
    assert result["items"][0]["subject"]["sample_count"] == 3
    assert captured["detail_mode"] == "sample"
    assert captured["sample_limit"] == 3


def test_cockpit_read_tools_are_registered_as_l0_read_only():
    server = create_control_plane_server(
        fact_db_path="",
        fastmcp_cls=FakeFastMCP,
        runtime_config={},
        principal_id="agent-1",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="session-agent-1",
        command_center_bundle_handler=lambda **kwargs: {
            "status": "ok",
            "session_bootstrap": {
                "contract_name": "control_plane_session_bootstrap_v1",
                "principal": {"principal_id": kwargs["principal_id"], "capability_profile": kwargs["capability_profile"]},
                "session": {"cockpit_name": kwargs["cockpit_name"], "session_id": kwargs["session_id"]},
            },
            "operator_gate": {"status": "unavailable", "summary": {"overall_status": "unavailable"}},
            "operator_actions": {"status": "unavailable", "summary": {}, "recommended_tools": []},
            "batch_governance": {"status": "unavailable", "summary": {}},
            "frontdoor": {"status": "degraded"},
            "hotlist_status_bundle": {"status": "unavailable"},
            "world_intelligence_frontdoor_bundle": {"status": "unavailable"},
            "knowledge_frontdoor_bundle": {"status": "unavailable"},
            "resume_recovery_engine": {"status": "unavailable", "summary": {}},
        },
    )

    catalog_payload = server.tools["list_control_plane_tools"]["func"]()
    catalog_entries = {tool["name"]: tool for tool in catalog_payload["tools"]}
    for tool_name in (
        "subsystem_inventory",
        "action_catalog",
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
    ):
        if tool_name == "agent_cockpit_action_plan_preview":
            result = server.tools[tool_name]["func"](user_intent="帮我处理今天的热点")
        else:
            result = server.tools[tool_name]["func"]()
        assert result["operator_surface"]["tool_name"] == tool_name
        assert result["operator_surface"]["tool_access"] == "read_only"
        assert catalog_entries[tool_name]["risk_level"] == "L0"
        assert catalog_entries[tool_name]["operator_surface"]["tool_access"] == "read_only"

    session_start = server.tools["session_start_bundle"]["func"]()
    assert "subsystem_inventory" in session_start
    assert "action_catalog_summary" in session_start
    assert "profile_permission_summary" in session_start
    assert "next_safe_actions" in session_start
    assert not {
        item["tool_name"]
        for item in session_start["next_safe_actions"]
        if item["tool_name"].startswith("execute_approved_")
    }
    assert session_start["session_context"]["principal_id"] == "agent-1"
    assert session_start["session_context"]["cockpit_name"] == "local_operator"
    operator_brief = server.tools["agent_cockpit_operator_brief"]["func"](focus="permissions")
    assert operator_brief["contract_name"] == "agent_cockpit_operator_brief_v1"
    assert "recommended_next_steps" in operator_brief
    action_plan = server.tools["agent_cockpit_action_plan_preview"]["func"](user_intent="直接发布研究报告")
    assert action_plan["contract_name"] == "agent_cockpit_action_plan_preview_v1"
    assert all(item["required_confirmation"] is True for item in action_plan["proposed_write_steps"])
    permission_explain = server.tools["agent_cockpit_permission_explain"]["func"](include_hidden=True)
    assert permission_explain["contract_name"] == "agent_cockpit_permission_explain_v1"
    assert permission_explain["session_context"]["principal_id"] == "agent-1"


def test_world_intelligence_mark_read_tool_is_registered_and_uses_session_identity():
    calls: list[dict] = []
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="workflow_operator",
        cockpit_name="hermes_operator",
        world_intelligence_mark_read_handler=lambda fact_db_path, event_id, reason, request_id, actor="": calls.append(
            {
                "fact_db_path": fact_db_path,
                "event_id": event_id,
                "reason": reason,
                "request_id": request_id,
                "actor": actor,
            }
        )
        or {
            "status": "ok",
            "contract_name": "world_intelligence_mark_read_v1",
            "event_id": event_id,
            "reason": reason,
            "request_id": request_id,
            "actor": actor,
            "frontdoor_state": "已读",
            "receipt": {"receipt_id": "r1", "action_type": "mark_read"},
        },
    )

    payload = server.tools["world_intelligence_mark_read"]["func"](
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
    )

    assert payload["operator_surface"]["tool_name"] == "world_intelligence_mark_read"
    assert payload["operator_surface"]["tool_access"] == "state_write"
    assert payload["frontdoor_state"] == "已读"
    assert calls == [
        {
            "fact_db_path": "/tmp/fact.db",
            "event_id": "wi-1",
            "reason": "read from attention pack",
            "request_id": "wi-mark-read-20260502-120000",
            "actor": "hermes_operator:hermes",
        }
    ]


def test_list_intelligence_event_ids_tool_is_registered_and_passes_filters():
    calls: list[dict] = []
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        list_intelligence_event_ids_handler=lambda fact_db_path, **kwargs: calls.append(
            {
                "fact_db_path": fact_db_path,
                "before": kwargs.get("before", ""),
                "after": kwargs.get("after", ""),
                "timezone": kwargs.get("timezone", ""),
                "state_filter": kwargs.get("state_filter", "unread"),
                "limit": kwargs.get("limit", 100),
                "offset": kwargs.get("offset", 0),
            }
        )
        or {
            "status": "ok",
            "count": 1,
            "event_ids": ["wi-1"],
            "items": [
                {
                    "event_id": "wi-1",
                    "title_cn": "事件",
                    "sort_time": kwargs.get("before", ""),
                    "frontdoor_state": "未读",
                }
            ],
        },
    )

    payload = server.tools["list_intelligence_event_ids"]["func"](
        before="2026-05-01T16:00:00Z",
        after="2026-04-01T00:00:00Z",
        state_filter="unread",
        limit=500,
        offset=10,
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_event_id_list_v1"
    assert payload["operator_surface"]["tool_name"] == "list_intelligence_event_ids"
    assert payload["operator_surface"]["tool_access"] == "read_only"
    assert payload["event_ids"] == ["wi-1"]
    assert calls == [
        {
            "fact_db_path": "/tmp/fact.db",
            "before": "2026-05-01T16:00:00Z",
            "after": "2026-04-01T00:00:00Z",
            "timezone": "Asia/Shanghai",
            "state_filter": "unread",
            "limit": 500,
            "offset": 10,
        }
    ]


def test_list_intelligence_event_titles_tool_is_registered_and_passes_filters():
    calls: list[dict] = []
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        list_intelligence_event_titles_handler=lambda fact_db_path, **kwargs: calls.append(
            {
                "fact_db_path": fact_db_path,
                "state_filter": kwargs.get("state_filter", "unread"),
                "sort_by": kwargs.get("sort_by", "sort_time"),
                "limit": kwargs.get("limit", 100),
                "offset": kwargs.get("offset", 0),
            }
        )
        or {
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
        },
    )

    payload = server.tools["list_intelligence_event_titles"]["func"](
        state_filter="unread",
        sort_by="importance",
        limit=100,
        offset=10,
    )

    assert payload["shared_contract"]["contract_name"] == "world_intelligence_event_title_list_v1"
    assert payload["operator_surface"]["tool_name"] == "list_intelligence_event_titles"
    assert payload["operator_surface"]["tool_access"] == "read_only"
    assert payload["items"][0]["title_cn"] == "特朗普宣布对欧盟汽车加征25%关税"
    assert calls == [
        {
            "fact_db_path": "/tmp/fact.db",
            "state_filter": "unread",
            "sort_by": "importance",
            "limit": 100,
            "offset": 10,
        }
    ]


def test_hermes_operator_server_exposes_world_intelligence_mark_read_tool():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        world_intelligence_mark_read_handler=lambda fact_db_path, event_id, reason, request_id, actor="": {
            "status": "ok",
            "contract_name": "world_intelligence_mark_read_v1",
            "event_id": event_id,
            "reason": reason,
            "request_id": request_id,
            "actor": actor,
            "frontdoor_state": "已读",
            "receipt": {"receipt_id": "r1", "action_type": "mark_read"},
        },
    )

    payload = server.tools["world_intelligence_mark_read"]["func"](
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
    )

    assert payload["frontdoor_state"] == "已读"
    assert payload["operator_surface"]["tool_name"] == "world_intelligence_mark_read"


def test_create_control_plane_server_applies_explicit_sse_bindings():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=RecordingSSEFastMCP,
        server_host="0.0.0.0",
        server_port=8765,
    )

    assert server.host == "0.0.0.0"
    assert server.port == 8765


def test_create_control_plane_server_registers_healthz_route():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
    )

    assert any(
        route["path"] == "/healthz" and route["methods"] == ["GET"] and route["include_in_schema"] is False
        for route in server.custom_routes
    )


def test_control_plane_about_can_surface_active_session_for_scoped_cockpit():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        principal_id="telegram-bot",
        capability_profile="approval_inbox",
        cockpit_name="telegram_operator",
        session_id="session-telegram-1",
    )

    about_payload = server.tools["control_plane_about"]["func"]()
    catalog_payload = server.tools["list_control_plane_tools"]["func"]()

    assert about_payload["active_session"]["session"]["cockpit_name"] == "telegram_operator"
    assert about_payload["active_session"]["principal"]["capability_profile"] == "approval_inbox"
    assert catalog_payload["active_session"]["principal"]["principal_id"] == "telegram-bot"
    assert "cancel_parent_write_request" in {tool["name"] for tool in catalog_payload["tools"]}


def test_control_plane_about_and_catalog_freeze_hermes_full_business_cockpit():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="session-hermes-1",
    )

    about_payload = server.tools["control_plane_about"]["func"]()
    catalog_payload = server.tools["list_control_plane_tools"]["func"]()
    tool_names = {tool["name"] for tool in catalog_payload["tools"]}
    expected_topic_research_read_tools = {
        "topic_research_history",
        "topic_research_run_detail",
        "topic_research_findings",
        "topic_watchlist_registry",
        "topic_research_kb_candidates",
        "monthly_topic_landscape_status",
    }
    expected_hermes_core_tools = {
        "control_plane_about",
        "list_control_plane_tools",
        "subsystem_inventory",
        "action_catalog",
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
        "command_center_bundle",
        "actuation_status_bundle",
        "operator_kpi_cockpit",
        "recent_traces",
        "hotlist_status_bundle",
        "hotlist_radar_pack",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_attention_pack",
        "world_intelligence_attention_policy",
        "world_intelligence_entity_search",
        "world_intelligence_event_detail",
        "world_intelligence_event_decision_card",
        "world_intelligence_mark_read",
        "world_intelligence_unified_search",
        "knowledge_frontdoor_bundle",
        "knowledge_views_bundle",
        "knowledge_context_pack",
        "knowledge_object_decision_card",
        "knowledge_learning_pack",
        "knowledge_material_pool_dead_letters",
        "knowledge_governance_attention_pack",
        "knowledge_review_queue_list",
        "control_plane_operator_gate",
        "private_knowledge_base_search",
        "preview_knowledge_merge_actions",
        "inspect_knowledge_merge_action_receipts",
        "execute_approved_knowledge_merge_actions",
        "world_intelligence_maintenance_candidates_bundle",
        "preview_world_intelligence_feedback",
        "record_world_intelligence_feedback",
        "inspect_world_intelligence_feedback_receipts",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "preview_hotlist_intake",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
        "knowledge_maintenance_candidates_bundle",
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
        "record_knowledge_feedback",
        "control_plane_batch_governance",
        "control_plane_operator_actions",
        "control_plane_guided_workflow",
        "inspect_parent_approval_ledger",
        "inspect_parent_execution_receipts",
        "request_parent_side_effect_approval",
        "execute_approved_parent_side_effects",
        "preview_parent_kb_reconcile",
        "execute_approved_parent_kb_reconcile",
        "cancel_parent_write_request",
        "preview_topic_research",
        "execute_topic_research",
        "preview_monthly_topic_landscape",
        "execute_monthly_topic_landscape",
        "upsert_topic_watchlist",
        "publish_topic_research_report",
        "ckr_merge_health_check",
        *expected_topic_research_read_tools,
    }

    assert about_payload["active_session"]["principal"]["capability_profile"] == "hermes_operator"
    assert about_payload["active_session"]["session"]["cockpit_name"] == "hermes_operator"
    assert catalog_payload["active_session"]["principal"]["principal_id"] == "hermes-bot"
    assert expected_hermes_core_tools <= set(server.tools)
    assert expected_hermes_core_tools <= tool_names
    assert {
        "taskforge_dashboard",
        "taskforge_project_review",
        "taskforge_inbox",
        "preview_taskforge_inbox_batch_apply",
    } <= tool_names
    assert "execute_approved_taskforge_inbox_batch_apply" not in tool_names
    assert "cancel_parent_write_request" in tool_names
    assert "execute_approved_parent_side_effects" in tool_names
    assert "execute_approved_parent_kb_reconcile" in tool_names
    assert "execute_actuation_adapter" not in tool_names
    assert "recent_traces" in server.tools
    assert "cancel_parent_write_request" in server.tools


def test_control_plane_server_prunes_codex_scope_to_frontdoor_bundle_pack():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="codex-bot",
        cockpit_name="codex_cli",
        session_id="session-codex-1",
    )

    tool_names = set(server.tools)

    assert {
        "control_plane_about",
        "list_control_plane_tools",
        "command_center_bundle",
        "hotlist_status_bundle",
        "hotlist_radar_pack",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_maintenance_candidates_bundle",
        "knowledge_context_pack",
        "knowledge_governance_attention_pack",
        "control_plane_operator_gate",
    } <= tool_names
    assert "world_intelligence_manual_merge" not in tool_names
    assert "preview_hotlist_intake" not in tool_names
    assert "execute_approved_hotlist_intake" not in tool_names
    assert "inspect_hotlist_intake_receipts" not in tool_names
    assert "execute_approved_world_intelligence_governance_actions" not in tool_names
    assert "execute_approved_world_intelligence_batch_actions" not in tool_names
    assert "execute_approved_knowledge_governance_decisions" not in tool_names


def test_control_plane_server_workflow_scope_exposes_wi_batch_lane_without_manual_ops():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="copilot-bot",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        session_id="session-copilot-1",
    )

    tool_names = set(server.tools)

    assert {
        "hotlist_status_bundle",
        "hotlist_radar_pack",
        "world_intelligence_frontdoor_bundle",
        "knowledge_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_maintenance_candidates_bundle",
        "knowledge_context_pack",
        "knowledge_object_decision_card",
        "knowledge_learning_pack",
        "knowledge_governance_attention_pack",
        "record_knowledge_feedback",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "preview_hotlist_intake",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
    } <= tool_names
    assert "world_intelligence_manual_merge" not in tool_names
    assert "apply_knowledge_governance_decisions" not in tool_names
    assert "apply_ckr_merge" not in tool_names


def test_control_plane_server_does_not_register_legacy_direct_knowledge_apply_tool():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        principal_id="tester",
        capability_profile="diagnostic_operator",
    )

    tool_names = set(server.tools)

    assert "preview_knowledge_governance_decisions" in tool_names
    assert "execute_approved_knowledge_governance_decisions" in tool_names
    assert "inspect_knowledge_governance_receipts" in tool_names
    assert "apply_knowledge_governance_decisions" not in tool_names
    assert "apply_ckr_merge" not in tool_names


def test_control_plane_server_prunes_real_fastmcp_tool_manager_for_workflow_scope():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = set(server._tool_manager._tools)

    assert "hotlist_status_bundle" in tool_names
    assert "hotlist_radar_pack" in tool_names
    assert "execute_approved_hotlist_intake" in tool_names
    assert "preview_world_intelligence_governance_actions" in tool_names
    assert "execute_approved_world_intelligence_governance_actions" in tool_names
    assert "inspect_world_intelligence_governance_action_receipts" in tool_names
    assert "world_intelligence_manual_merge" not in tool_names
    assert "apply_knowledge_governance_decisions" not in tool_names


def test_control_plane_server_execute_lanes_return_execution_contract_metadata():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        principal_id="copilot-bot",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        session_id="session-copilot-1",
        execute_approved_hotlist_intake_handler=lambda db_path, request_id, reviewed_by, reason, items: {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"saved_count": len(items), "duplicate_count": 0, "failed_count": 0},
            "items": [{"status": "saved"} for _ in items],
        },
        execute_approved_world_intelligence_governance_actions_handler=lambda **kwargs: {
            "status": "ok",
            "mode": "execute",
            "request_id": kwargs.get("request_id", ""),
            "receipt": {"request_id": kwargs.get("request_id", "")},
            "summary": {"success_count": len(kwargs.get("actions", [])), "failed_count": 0},
            "action_results": [{"status": "applied"} for _ in kwargs.get("actions", [])],
            "affected_event_ids": ["wi-1"],
            "domain_result": {
                "status": "ok",
                "request_id": kwargs.get("request_id", ""),
                "receipt": {},
            },
            "execution_mode": "bounded_write",
            "execution_receipt": {"execution_status": "applied"},
            "lane": "world_intelligence_governance",
            "applied_operations": ["apply_governance_actions"],
            "blocked_operations": [],
        },
        execute_approved_world_intelligence_batch_actions_handler=lambda db_path, request_id, reviewed_by, reason, actions: {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"success_count": len(actions), "failed_count": 0},
            "items": [{"status": "applied"} for _ in actions],
        },
        execute_approved_knowledge_governance_decisions_handler=lambda db_path, request_id, reviewed_by, reason, decisions: {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"success_count": len(decisions), "failed_count": 0},
            "items": [{"status": "applied"} for _ in decisions],
        },
    )

    hotlist_verdict, hotlist_lease = _approved_gate("hotlist-001", ["execute_approved_hotlist_intake"])
    world_verdict, world_lease = _approved_gate("wi-001", ["execute_approved_world_intelligence_batch_actions"])
    world_governance_verdict, world_governance_lease = _approved_gate(
        "wi-gov-001", ["apply_governance_actions"]
    )
    knowledge_verdict, knowledge_lease = _approved_gate("kgov-001", ["execute_approved_knowledge_governance_decisions"])
    hotlist = server.tools["execute_approved_hotlist_intake"]["func"](
        request_id="hotlist-001",
        reviewed_by="copilot",
        reason="controlled smoke",
        items=[{"source_platform": "weibo", "source_item_id": "wb-1", "title_original": "热点"}],
        approval_verdict=hotlist_verdict,
        execution_lease=hotlist_lease,
    )
    world = server.tools["execute_approved_world_intelligence_batch_actions"]["func"](
        request_id="wi-001",
        reviewed_by="copilot",
        reason="controlled smoke",
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": ["wi-1"]}],
        approval_verdict=world_verdict,
        execution_lease=world_lease,
    )
    world_governance = server.tools["execute_approved_world_intelligence_governance_actions"]["func"](
        request_id="wi-gov-001",
        reviewed_by="copilot",
        reason="controlled smoke",
        actions=[{"action_type": "reclassify", "event_id": "wi-1", "expected_event_version": 1}],
        approval_verdict=world_governance_verdict,
        execution_lease=world_governance_lease,
    )
    knowledge = server.tools["execute_approved_knowledge_governance_decisions"]["func"](
        request_id="kgov-001",
        reviewed_by="copilot",
        reason="controlled smoke",
        decisions=[{"knowledge_id": "ko-1", "decision": "review"}],
        approval_verdict=knowledge_verdict,
        execution_lease=knowledge_lease,
    )

    assert hotlist["execution_contract"]["contract_name"] == "execute_approved_hotlist_intake_v1"
    assert hotlist["receipt"]["request_id"] == "hotlist-001"
    assert "shared_contract" not in hotlist
    assert world["execution_contract"]["contract_name"] == "execute_approved_world_intelligence_batch_actions_v1"
    assert world["receipt"]["request_id"] == "wi-001"
    assert "shared_contract" not in world
    assert world_governance["execution_contract"]["contract_name"] == "execute_approved_world_intelligence_governance_actions_v1"
    assert world_governance["receipt"]["request_id"] == "wi-gov-001"
    assert "shared_contract" not in world_governance
    assert knowledge["execution_contract"]["contract_name"] == "execute_approved_knowledge_governance_decisions_v1"
    assert knowledge["receipt"]["request_id"] == "kgov-001"


def test_control_plane_server_prunes_hermes_scope_when_only_cockpit_is_provided():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        cockpit_name="hermes_operator",
        session_id="session-hermes-cockpit-only",
    )

    about_payload = server.tools["control_plane_about"]["func"]()
    catalog_payload = server.tools["list_control_plane_tools"]["func"]()
    tool_names = {tool["name"] for tool in catalog_payload["tools"]}

    assert about_payload["active_session"]["principal"]["capability_profile"] == "hermes_operator"
    assert set(server.tools) == tool_names
    assert {
        "taskforge_dashboard",
        "taskforge_project_review",
        "taskforge_inbox",
        "preview_taskforge_inbox_batch_apply",
    } <= tool_names
    assert "execute_approved_taskforge_inbox_batch_apply" not in tool_names
    assert "execute_approved_parent_side_effects" in tool_names
    action_catalog = server.tools["action_catalog"]["func"]()
    capabilities = {item["tool_name"]: item for item in action_catalog["capabilities"]}
    assert capabilities["execute_approved_parent_side_effects"]["gate_state"] == "requires_approval"
    assert "cancel_parent_write_request" in tool_names


def test_control_plane_batch_governance_tool_executes_via_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        control_plane_batch_governance_handler=lambda runtime_config, limit=10, lease_warning_minutes=30: captured.update(
            {
                "runtime_config": runtime_config,
                "limit": limit,
                "lease_warning_minutes": lease_warning_minutes,
            }
        )
        or {
            "status": "ok",
            "generated_at": "2026-04-04T12:00:00+08:00",
            "lease_warning_minutes": lease_warning_minutes,
            "summary": {"lane_count": 1},
            "recommended_focus_lane": {"lane": "taskforge_inbox_batch", "tool_name": "inspect_parent_approval_ledger"},
            "lane_summaries": [],
            "expiring_leases": [],
            "playbooks": [],
            "recommended_tools": [],
        },
    )

    result = server.tools["control_plane_batch_governance"]["func"](limit=6, lease_warning_minutes=15)

    assert result["shared_contract"]["contract_name"] == "control_plane_batch_governance_v1"
    assert result["operator_surface"]["tool_name"] == "control_plane_batch_governance"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "limit": 6,
        "lease_warning_minutes": 15,
    }


def test_request_parent_side_effect_approval_tool_executes_via_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        request_parent_side_effect_approval_handler=lambda runtime_config, parent_run_id, requested_side_effects: captured.update(
            {
                "runtime_config": runtime_config,
                "parent_run_id": parent_run_id,
                "requested_side_effects": list(requested_side_effects),
            }
        )
        or {
            "status": "ok",
            "parent_run_id": parent_run_id,
            "requested_side_effects": list(requested_side_effects),
            "readiness": {"status": "ok"},
            "commit_snapshot": {"publish_ready": True},
            "approval_request": {"contract_name": "control_plane_parent_side_effect_approval_request_v1"},
            "approval_verdict": {"contract_name": "control_plane_parent_side_effect_approval_verdict_v1", "verdict": "approved"},
            "execution_lease": {"contract_name": "control_plane_parent_side_effect_execution_lease_v1", "lease_status": "active"},
        },
    )

    result = server.tools["request_parent_side_effect_approval"]["func"](
        parent_run_id="parent-run-1",
        requested_side_effects=["publish", "readback"],
    )

    assert result["shared_contract"]["contract_name"] == "parent_side_effect_approval_bundle_v1"
    assert result["operator_surface"]["tool_access"] == "approval_request"
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "parent_run_id": "parent-run-1",
        "requested_side_effects": ["publish", "readback"],
    }


def test_execute_approved_parent_side_effects_tool_executes_via_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        execute_approved_parent_side_effects_handler=lambda runtime_config, parent_run_id, approval_verdict, execution_lease: captured.update(
            {
                "runtime_config": runtime_config,
                "parent_run_id": parent_run_id,
                "approval_verdict": approval_verdict,
                "execution_lease": execution_lease,
            }
        )
        or {
            "status": "ok",
            "parent_run_id": parent_run_id,
            "execution_mode": "bounded_write",
            "approved_scope": "approved_parent_side_effects_only",
            "approved_side_effects": ["publish"],
            "applied_side_effects": ["publish"],
            "blocked_side_effects": [],
            "tool_calls": [{"tool": "parent_publish", "status": "applied"}],
        },
    )

    issued_at = datetime.now().astimezone()
    execution_lease = {
        "lease_status": "active",
        "issued_at": issued_at.isoformat(),
        "expires_at": (issued_at + timedelta(minutes=20)).isoformat(),
        "ttl_seconds": 20 * 60,
    }
    result = server.tools["execute_approved_parent_side_effects"]["func"](
        parent_run_id="parent-run-2",
        approval_verdict={
            "verdict": "approved",
            "approved_side_effects": ["publish"],
            "reviewed_by": "workflow-operator",
        },
        execution_lease=execution_lease,
    )

    assert result["execution_contract"]["contract_name"] == "approved_parent_side_effect_execution_v1"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "parent_run_id": "parent-run-2",
        "approval_verdict": {
            "verdict": "approved",
            "approved_side_effects": ["publish"],
            "reviewed_by": "workflow-operator",
        },
        "execution_lease": execution_lease,
    }


def test_remaining_read_tools_attach_formal_shared_contracts():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_daily_review_handler=lambda fact_db_path, limit=5, include_done=False, due_soon_days=3: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "summary": {},
            "daily_loop": {},
        },
        taskforge_project_controls_handler=lambda fact_db_path, limit=5: [{"project": {"id": "proj-1"}, "control": {"health": "on_track"}}],
        taskforge_control_history_handler=lambda fact_db_path, scope="all", limit=20: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "scope": scope,
            "summary": {},
            "runs": [],
        },
        taskforge_governance_snapshot_handler=lambda fact_db_path, since_days=7, project_limit=5: {
            "governance_score": 92,
            "project_controls": [],
            "run_count": 3,
        },
        taskforge_autopilot_history_handler=lambda fact_db_path, scope="all", limit=20: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "scope": scope,
            "summary": {},
            "runs": [],
        },
        taskforge_today_plan_handler=lambda fact_db_path, limit=5, focus_budget=None, write_artifact=False, record_commitments=False: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "execution_queue": [],
            "focus_budget": dict(focus_budget or {}),
            "commitment_summary": {},
        },
        taskforge_reminders_handler=lambda fact_db_path, due_soon_days=3, stale_days=5, limit=10, write_artifact=False: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "summary": {},
            "reminders": [],
            "escalations": [],
        },
        taskforge_control_actions_handler=lambda fact_db_path, limit=5, since_days=7: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "actions": [],
            "summary": {},
        },
        taskforge_control_remediation_handler=lambda fact_db_path, limit=5, since_days=7: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "hooks": [],
            "summary": {},
        },
        taskforge_project_feedback_preview_handler=lambda fact_db_path, since_days=7, limit=5, apply_updates=False: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "governance_score": 90,
            "items": [],
            "apply_updates": apply_updates,
        },
        taskforge_inbox_batch_preview_handler=lambda fact_db_path, limit=10, accept_threshold=85, apply_changes=False: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "summary": {},
            "decisions": [],
        },
        wealthpulse_review_handler=lambda fact_db_path, since_days=30, account="", write_artifact=False: {
            "generated_at": "2026-04-04T10:00:00+08:00",
            "since_days": since_days,
            "portfolio": {},
            "summary": {},
            "activity": [],
        },
    )

    expectations = {
        "taskforge_daily_review": {
            "call": lambda tool: tool(limit=1, include_done=False, due_soon_days=3),
            "contract_name": "taskforge_daily_review_v1",
            "required_fields": ["status", "generated_at", "summary", "daily_loop"],
        },
        "taskforge_project_controls": {
            "call": lambda tool: tool(limit=1),
            "contract_name": "taskforge_project_controls_v1",
            "required_fields": ["status", "items", "count"],
        },
        "taskforge_control_history": {
            "call": lambda tool: tool(scope="all", limit=1),
            "contract_name": "taskforge_control_history_v1",
            "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        },
        "taskforge_governance_snapshot": {
            "call": lambda tool: tool(since_days=7, project_limit=1),
            "contract_name": "taskforge_governance_snapshot_v1",
            "required_fields": ["status", "governance_score", "project_controls", "run_count"],
        },
        "taskforge_autopilot_history": {
            "call": lambda tool: tool(scope="all", limit=1),
            "contract_name": "taskforge_autopilot_history_v1",
            "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        },
        "taskforge_today_plan": {
            "call": lambda tool: tool(limit=1, max_commitments=5, max_in_progress=2, max_new_starts=2),
            "contract_name": "taskforge_today_plan_v1",
            "required_fields": ["status", "generated_at", "execution_queue", "focus_budget", "commitment_summary"],
        },
        "taskforge_reminders": {
            "call": lambda tool: tool(due_soon_days=3, stale_days=5, limit=1),
            "contract_name": "taskforge_reminders_v1",
            "required_fields": ["status", "generated_at", "summary", "reminders", "escalations"],
        },
        "taskforge_control_actions": {
            "call": lambda tool: tool(limit=1, since_days=7),
            "contract_name": "taskforge_control_actions_v1",
            "required_fields": ["status", "generated_at", "actions", "summary"],
        },
        "taskforge_control_remediation": {
            "call": lambda tool: tool(limit=1, since_days=7),
            "contract_name": "taskforge_control_remediation_v1",
            "required_fields": ["status", "generated_at", "hooks", "summary"],
        },
        "taskforge_project_feedback_preview": {
            "call": lambda tool: tool(since_days=7, limit=1),
            "contract_name": "taskforge_project_feedback_preview_v1",
            "required_fields": ["status", "generated_at", "governance_score", "items", "apply_updates"],
        },
        "taskforge_inbox_batch_preview": {
            "call": lambda tool: tool(limit=1, accept_threshold=85),
            "contract_name": "taskforge_inbox_batch_preview_v1",
            "required_fields": ["status", "generated_at", "summary", "decisions"],
        },
        "wealthpulse_review": {
            "call": lambda tool: tool(since_days=30, account=""),
            "contract_name": "wealthpulse_review_v1",
            "required_fields": ["status", "generated_at", "since_days", "portfolio", "summary", "activity"],
        },
    }

    for tool_name, expectation in expectations.items():
        payload = expectation["call"](server.tools[tool_name]["func"])
        for field in expectation["required_fields"]:
            assert field in payload
        assert payload["shared_contract"] == {
            "contract_name": expectation["contract_name"],
            "payload_modes": payload["shared_contract"]["payload_modes"],
            "required_fields": expectation["required_fields"],
            **(
                {"operator_summary_fields": expectation["required_fields"]}
                if tool_name in {"taskforge_control_history", "taskforge_control_actions", "taskforge_control_remediation"}
                else {}
            ),
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        }
        assert payload["operator_surface"]["tool_name"] == tool_name
        assert payload["operator_surface"]["tool_access"] == "read_only"
        assert payload["operator_surface"]["contract_name"] == expectation["contract_name"]


def test_control_plane_client_smoke_walks_about_catalog_and_current_surface():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        control_plane_operator_gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28: {
            "status": "ok",
            "profile": profile,
            "summary": {"overall_status": "passed"},
            "operator_summary": {"recommended_action": "metadata_gate_passed"},
        },
    )

    about_payload = server.tools["control_plane_about"]["func"]()
    catalog_payload = server.tools["list_control_plane_tools"]["func"]()
    gate_payload = server.tools["control_plane_operator_gate"]["func"](profile="metadata-only", max_gap_hours=12)

    assert about_payload["status"] == "ok"
    assert about_payload["stage"] == "p1-read-mostly"
    assert about_payload["tool_count"] == len(about_payload["tool_names"])
    assert "daily_briefing_dry_run" not in about_payload["tool_names"]
    assert "daily_briefing_health" not in about_payload["tool_names"]
    assert "infostream_weekly_stats" not in about_payload["tool_names"]
    assert about_payload["operator_surface"]["primary_operator_tools"] == list(
        catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS
    )
    client_contract = about_payload["client_contract"]
    assert client_contract["contract_name"] == "control_plane_external_client_v2"
    assert client_contract["primary_cockpit_tools"] == list(catalog_module.CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS)
    assert client_contract["default_cockpit_profile"] == "primary_operator"
    assert client_contract["cockpit_inventory"]["contract_name"] == "control_plane_cockpit_inventory_v1"
    assert client_contract["parameterized_read_tools"] == list(catalog_module.CONTROL_PLANE_PARAMETERIZED_READ_TOOLS)
    assert client_contract["operator_workflow_tools"] == list(catalog_module.CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS)
    assert client_contract["write_lane_inventory"] == catalog_module.build_write_lane_inventory_payload()
    assert client_contract["surface_manifest"]["manifest_contract_name"] == "control_plane_surface_manifest_v1"
    assert client_contract["compatibility_summary"]["summary_contract_name"] == "control_plane_surface_compatibility_summary_v1"
    assert client_contract["capability_policy"]["contract_name"] == "control_plane_capability_policy_v1"
    assert client_contract["quota_registry"]["contract_name"] == "control_plane_quota_registry_v1"
    assert client_contract["write_lifecycle_policy"]["contract_name"] == "control_plane_write_lifecycle_policy_v1"
    assert client_contract["capability_profiles"] == catalog_module.build_capability_profile_registry_payload()
    assert client_contract["cockpit_registry"] == catalog_module.build_cockpit_registry_payload()
    assert catalog_payload["status"] == "ok"
    assert catalog_payload["tool_count"] == len(catalog_payload["tools"])
    assert catalog_payload["category_counts"]["control_plane"] == len(
        [tool for tool in catalog_payload["tools"] if tool["category"] == "control_plane"]
    )
    assert "control_plane_about" in {tool["name"] for tool in catalog_payload["tools"]}
    assert "daily_briefing_dry_run" not in {tool["name"] for tool in catalog_payload["tools"]}
    assert "daily_briefing_health" not in {tool["name"] for tool in catalog_payload["tools"]}
    assert "infostream_weekly_stats" not in {tool["name"] for tool in catalog_payload["tools"]}
    assert "control_plane_operator_gate" in {tool["name"] for tool in catalog_payload["tools"]}
    assert catalog_payload["operator_surface"]["boundary_mode"] == "read_mostly"
    helper_entries = {tool["name"]: tool for tool in catalog_payload["tools"]}
    assert helper_entries["snapshot_backlog"]["shared_contract"]["contract_name"] == "snapshot_backlog_v1"
    assert helper_entries["incomplete_trace_summary"]["shared_contract"]["contract_name"] == "incomplete_trace_audit_v1"
    assert helper_entries["taskforge_dashboard"]["shared_contract"]["operator_summary_fields"] == ["status", "generated_at", "drift_alerts"]
    assert helper_entries["taskforge_control_actions"]["shared_contract"]["operator_summary_fields"] == ["status", "generated_at", "actions", "summary"]
    assert helper_entries["taskforge_control_remediation"]["shared_contract"]["operator_summary_fields"] == ["status", "generated_at", "hooks", "summary"]
    assert helper_entries["taskforge_control_history"]["shared_contract"]["operator_summary_fields"] == ["status", "generated_at", "scope", "summary", "runs"]
    assert helper_entries["request_parent_side_effect_approval"]["shared_contract"]["contract_name"] == "parent_side_effect_approval_bundle_v1"
    assert helper_entries["request_parent_side_effect_approval"]["operator_surface"] == {
        "tool_name": "request_parent_side_effect_approval",
        "tool_access": "approval_request",
        "contract_name": "parent_side_effect_approval_bundle_v1",
    }
    assert helper_entries["execute_approved_parent_side_effects"]["execution_contract"] == {
        "contract_name": "approved_parent_side_effect_execution_v1",
        "execution_mode": "bounded_write",
        "operator_tool_access": "approval_gated_write",
        "approved_scope": "approved_parent_side_effects_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "input_examples": [
            {
                "parent_run_id": "run-parent-1",
                "approval_verdict": {
                    "contract_name": "control_plane_parent_side_effect_approval_verdict_v1",
                    "parent_run_id": "run-parent-1",
                    "approved_side_effects": ["publish", "readback"],
                    "verdict": "approved",
                },
                "execution_lease": {
                    "contract_name": "control_plane_parent_side_effect_execution_lease_v1",
                    "parent_run_id": "run-parent-1",
                    "approved_side_effects": ["publish", "readback"],
                    "lease_status": "active",
                },
            }
        ],
        "summary_fields": ["status", "parent_run_id", "approved_side_effects", "applied_side_effects", "blocked_side_effects", "tool_calls", "execution_receipt"],
        "failure_surface": {
            "missing_approval": {
                "status": "blocked",
                "reason": "approval_verdict_required",
            },
            "lease_expired": {
                "status": "blocked",
                "reason": "execution_lease_expired",
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        "receipt_contract": "control_plane_write_execution_receipt_v1",
    }
    assert helper_entries["execute_approved_parent_side_effects"]["operator_surface"] == {
        "tool_name": "execute_approved_parent_side_effects",
        "tool_access": "approval_gated_write",
        "contract_name": "approved_parent_side_effect_execution_v1",
    }

    assert gate_payload["status"] == "ok"
    assert gate_payload["profile"] == "metadata-only"
    assert gate_payload["summary"] == {"overall_status": "passed"}
    assert gate_payload["operator_summary"] == {"recommended_action": "metadata_gate_passed"}
    assert gate_payload["shared_contract"]["operator_summary_fields"] == ["status", "summary", "operator_summary"]
    assert gate_payload["operator_surface"]["tool_name"] == "control_plane_operator_gate"
    assert gate_payload["operator_surface"]["tool_access"] == "read_only"


def test_command_center_bundle_tool_honors_server_artifact_root_override(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    artifact_root = tmp_path / "custom-artifacts"
    (artifact_root / "resume").mkdir(parents=True, exist_ok=True)
    (artifact_root / "resume" / "latest.json").write_text(
        json.dumps(
            {
                "contract_name": "control_plane_operator_resume_pack_v1",
                "generated_at": "2026-04-10T20:13:00+0800",
                "artifact_path": str(artifact_root / "resume" / "latest.json"),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        control_plane_artifact_root=str(artifact_root),
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    result = server.tools["command_center_bundle"]["func"](limit=1)

    assert result["cockpit_artifacts"]["summary"]["available_count"] == 1
    resume_entry = next(item for item in result["cockpit_artifacts"]["items"] if item["surface"] == "resume_pack")
    assert resume_entry["available"] is True
    assert resume_entry["latest_path"].startswith(str(artifact_root))


def test_survival_pack_status_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        survival_pack_bundle_handler=lambda runtime_config, repo_root="", **kwargs: {
            "status": "attention",
            "surface": "survival_pack",
            "restore_manifest": {"status": "attention"},
            "recovery_entrypoints": [{"key": "current_state"}],
            "recommended_next_steps": ["check current-state"],
        },
    )

    result = server.tools["survival_pack_status_bundle"]["func"]()

    assert result["status"] == "attention"
    assert result["shared_contract"]["contract_name"] == "survival_pack_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "survival_pack_status_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_world_intelligence_period_views_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        capability_profile="hermes_operator",
        world_intelligence_period_views_bundle_handler=lambda fact_db_path, **kwargs: {
            "status": "ok",
            "surface": "world_intelligence_period_views",
            "write_mode": "read_only",
            "generated_at": "2026-05-04T00:00:00+00:00",
            "period": kwargs["period"],
            "period_key": kwargs["date_key"],
            "event_count": 1,
            "importance_distribution": {"high": 1},
            "category_distribution": {"科技": 1},
            "top_events": [{"event_id": "wi-1"}],
            "markdown_summary": "# weekly",
        },
    )

    result = server.tools["world_intelligence_period_views_bundle"]["func"](period="weekly", date_key="2026-W16")

    assert result["status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "world_intelligence_period_views_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "world_intelligence_period_views_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["period_key"] == "2026-W16"


def test_actuation_status_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        actuation_status_bundle_handler=lambda runtime_config, limit=5, **kwargs: {
            "status": "ok",
            "surface": "actuation",
            "registry": {"default_adapter": {"adapter_name": "local_cli_probe"}},
            "recent_receipts": [],
            "recovery_queue": [],
            "recommended_tools": ["execute_actuation_adapter"],
        },
    )

    result = server.tools["actuation_status_bundle"]["func"]()

    assert result["status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "actuation_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "actuation_status_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_execute_actuation_adapter_tool_attaches_execution_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        actuation_execution_handler=lambda runtime_config, adapter_name, operation, approval_token, **kwargs: {
            "status": "ok",
            "adapter_name": adapter_name,
            "operation": operation,
            "execution_receipt": {"execution_status": "applied"},
            "recovery": {"recovery_status": "recovery_not_needed"},
        },
    )

    result = server.tools["execute_actuation_adapter"]["func"](
        adapter_name="local_cli_probe",
        operation="emit_probe_marker",
        approval_token={"approved": True},
    )

    assert result["status"] == "ok"
    assert result["execution_contract"]["contract_name"] == "execute_actuation_adapter_v1"
    assert result["operator_surface"]["tool_name"] == "execute_actuation_adapter"
    assert result["operator_surface"]["tool_access"] == "approval_gated_write"


def test_mail_triage_status_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        mail_triage_bundle_handler=lambda runtime_config, source="fixture", fixture_dir="", limit=20, unread_only=True, **kwargs: {
            "status": "ok",
            "surface": "mail_triage",
            "write_mode": "preview_only",
            "summary": {"message_count": 2, "reply_needed_count": 1},
            "recommended_next_steps": [{"tool_name": "mail_triage_status_bundle"}],
        },
    )

    result = server.tools["mail_triage_status_bundle"]["func"]()

    assert result["status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "mail_triage_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "mail_triage_status_bundle"
    assert result["operator_surface"]["tool_access"] == "preview_only"


def test_calendar_time_status_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        calendar_time_bundle_handler=lambda runtime_config, target_date="", **kwargs: {
            "status": "ok",
            "surface": "calendar_time",
            "write_mode": "read_only",
            "summary": {"event_count": 2, "focus_minutes": 90},
            "free_busy": {"busy_count": 2},
            "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle"}],
        },
    )

    result = server.tools["calendar_time_status_bundle"]["func"]()

    assert result["status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "calendar_time_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "calendar_time_status_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_lifelog_skill_status_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        lifelog_skill_bundle_handler=lambda runtime_config, target_date="", **kwargs: {
            "status": "ok",
            "surface": "lifelog_skill",
            "write_mode": "read_only",
            "summary": {"entry_count": 3, "blocker_count": 1},
            "items": [{"topic": "Autonomy", "activity_type": "blocker"}],
            "top_topics": [{"topic": "Autonomy", "count": 1}],
            "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle"}],
        },
    )

    result = server.tools["lifelog_skill_status_bundle"]["func"]()

    assert result["status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "lifelog_skill_status_bundle_v1"
    assert result["operator_surface"]["tool_name"] == "lifelog_skill_status_bundle"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_lifelog_review_hub_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path, "human_notes": str(tmp_path / "human" / "notes")}},
        lifelog_review_hub_bundle_handler=lambda runtime_config, **kwargs: {
            "status": "ok",
            "surface": "lifelog_review_hub",
            "write_mode": "read_only",
            "generated_at": "2026-04-11T13:00:00+08:00",
            "summary": {"skill_entry_count": 1},
            "weekly": {"summary": {"active_habit_count": 1}},
            "monthly": {"summary": {"completion_rate": 1.0}},
            "calendar": {"summary": {"event_count": 0}},
            "skill_log": {"summary": {"entry_count": 1}},
            "time_allocation": {"summary": {"focus_minutes": 90}},
            "recommended_next_steps": [{"tool_name": "lifelog_review_hub_bundle"}],
        },
    )

    result = server.tools["lifelog_review_hub_bundle"]["func"]()

    _assert_read_only_contract(
        result,
        tool_name="lifelog_review_hub_bundle",
        contract_name="lifelog_review_hub_bundle_v1",
        required_fields=["status", "surface", "write_mode", "generated_at", "summary", "weekly", "monthly", "calendar", "skill_log", "time_allocation", "recommended_next_steps"],
    )


def test_netweave_operator_review_bundle_tool_attaches_shared_contract(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        netweave_operator_review_bundle_handler=lambda runtime_config, session_id="", limit=10, due_within_days=7, **kwargs: {
            "status": "ok",
            "surface": "netweave_operator_review",
            "write_mode": "read_only",
            "generated_at": "2026-04-11T13:01:00+08:00",
            "summary": {"total_contacts": 2, "decision_count": 1},
            "operator_review": {"summary": {"critical_contacts": 1}},
            "decision_queue": {"status": "ok", "summary": {"total_decisions": 1}},
            "recommended_next_steps": [{"tool_name": "netweave_operator_review_bundle"}],
        },
    )

    result = server.tools["netweave_operator_review_bundle"]["func"](session_id="session-1", limit=5, due_within_days=7)

    _assert_read_only_contract(
        result,
        tool_name="netweave_operator_review_bundle",
        contract_name="netweave_operator_review_bundle_v1",
        required_fields=["status", "surface", "write_mode", "generated_at", "summary", "operator_review", "decision_queue", "recommended_next_steps"],
    )


def test_retired_content_creation_tools_are_not_registered(tmp_path):
    fact_db_path = str(tmp_path / "fact" / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
    )

    retired_tools = {"contentmill_session_bundle", "content_headline_topic_candidates", "content_headline_draft_pack"}
    assert retired_tools.isdisjoint(server.tools)


def test_content_workspace_write_tools_return_write_contract_metadata(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")

    def create_handler(fact_db_path, request_id, candidate, created_by, reason):
        return {
            "status": "ok",
            "contract_name": "content_headline_project_create_v1",
            "project_id": "chp-1",
            "project_status": "ready_to_draft",
            "quality_state": "ready_to_draft",
            "receipt": {"request_id": request_id, "project_id": "chp-1", "created_by": created_by, "reason": reason},
        }

    def record_handler(
        fact_db_path,
        request_id,
        project_id,
        title,
        body,
        self_review,
        revision_notes,
        created_by,
        reason,
    ):
        return {
            "status": "ok",
            "contract_name": "content_headline_draft_record_v1",
            "project_id": project_id,
            "draft_id": "chd-1",
            "version": 1,
            "receipt": {"request_id": request_id, "draft_id": "chd-1", "created_by": created_by, "reason": reason},
        }

    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        content_headline_project_create_handler=create_handler,
        content_headline_draft_record_handler=record_handler,
    )

    project = server.tools["content_headline_project_create"]["func"](
        request_id="content-headline-create-20260504-161300",
        candidate={"candidate_id": "c1", "title": "选题"},
        created_by="hermes",
        reason="用户确认创建项目",
    )
    draft = server.tools["content_headline_draft_record"]["func"](
        request_id="content-headline-draft-20260504-161400",
        project_id="chp-1",
        title="母稿",
        body="正文",
        self_review={"has_core_question": True},
        revision_notes="第一版",
        created_by="hermes",
        reason="用户确认保存母稿",
    )

    assert project["status"] == "ok"
    assert project["project_id"] == "chp-1"
    assert project["write_contract"]["contract_name"] == "content_headline_project_create_v1"
    assert project["operator_surface"]["tool_access"] == "append_only_write"
    assert "execution_contract" not in project
    assert draft["status"] == "ok"
    assert draft["draft_id"] == "chd-1"
    assert draft["write_contract"]["contract_name"] == "content_headline_draft_record_v1"
    assert draft["operator_surface"]["tool_access"] == "append_only_write"
    assert "execution_contract" not in draft


def test_content_workspace_append_only_write_contracts_do_not_use_execution_lookup(monkeypatch, tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        content_headline_project_create_handler=lambda fact_db_path, request_id, candidate, created_by, reason: {
            "status": "ok",
            "contract_name": "content_headline_project_create_v1",
            "project_id": "chp-1",
            "receipt": {"request_id": request_id},
        },
        content_headline_draft_record_handler=lambda fact_db_path, request_id, project_id, title, body, self_review, revision_notes, created_by, reason: {
            "status": "ok",
            "contract_name": "content_headline_draft_record_v1",
            "project_id": project_id,
            "draft_id": "chd-1",
            "receipt": {"request_id": request_id},
        },
    )

    def fail_execution_lookup(contract_name):
        raise AssertionError(f"append-only write contract used execution lookup: {contract_name}")

    monkeypatch.setattr(server_module, "build_execution_contract_payload", fail_execution_lookup)

    project = server.tools["content_headline_project_create"]["func"](
        request_id="content-headline-create-20260504-161500",
        candidate={"candidate_id": "c1", "title": "选题"},
        created_by="hermes",
        reason="用户确认创建项目",
    )
    draft = server.tools["content_headline_draft_record"]["func"](
        request_id="content-headline-draft-20260504-161600",
        project_id="chp-1",
        title="母稿",
        body="正文",
        self_review={"has_core_question": True},
        revision_notes="第一版",
        created_by="hermes",
        reason="用户确认保存母稿",
    )

    assert project["write_contract"]["contract_name"] == "content_headline_project_create_v1"
    assert draft["write_contract"]["contract_name"] == "content_headline_draft_record_v1"


def test_convenience_tools_are_registered_and_wrap_contract_metadata(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
        record_hotlist_candidate_handler=lambda fact_db_path, request_id, actor, reason, item: {
            "status": "ok",
            "contract_name": "record_hotlist_candidate_v1",
            "request_id": request_id,
            "actor": actor,
            "reason": reason,
            "candidate_id": "candidate-1",
            "receipt": {"receipt_id": "receipt-1", "request_id": request_id},
        },
        world_intelligence_batch_mark_read_handler=lambda fact_db_path, event_ids, reason, request_id, actor: {
            "status": "ok",
            "contract_name": "world_intelligence_batch_mark_read_v1",
            "event_ids": event_ids,
            "applied_count": 2,
            "noop_count": 0,
            "not_found_count": 0,
            "receipt": {"receipt_id": "receipt-2", "request_id": request_id},
        },
    )

    bridge = server.tools["preview_topic_research_execution_request"]["func"](
        topic="AI infra",
        preview_payload={"status": "ok", "findings": [{}]},
    )
    hotlist = server.tools["record_hotlist_candidate"]["func"](
        request_id="hotlist-candidate-20260504-190000",
        actor="hermes",
        reason="保存候选",
        item={"source_platform": "test", "source_item_id": "hot-1", "title_original": "热点"},
    )
    mark_read = server.tools["world_intelligence_batch_mark_read"]["func"](
        event_ids=["wi-1", "wi-2"],
        reason="批量标记已读",
        request_id="wi-batch-mark-read-20260504-190000",
        actor="hermes",
    )

    assert bridge["status"] == "ok"
    assert bridge["shared_contract"]["contract_name"] == "preview_topic_research_execution_request_v1"
    assert bridge["db_write_count"] == 0
    assert hotlist["status"] == "ok"
    assert hotlist["write_contract"]["approval_required"] is False
    assert hotlist["write_contract"]["required_confirmation"] is True
    assert hotlist["operator_surface"]["tool_name"] == "record_hotlist_candidate"
    assert mark_read["status"] == "ok"
    assert mark_read["write_contract"]["contract_name"] == "world_intelligence_batch_mark_read_v1"
    assert mark_read["write_contract"]["non_goals"] == ["governance_action", "merge", "relink", "suppress", "tag_mutation"]


def test_recent_traces_tool_reads_from_trace_lister():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
            }
        )
        or [{"run_id": "run-1"}],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["recent_traces"]["func"](limit=4)

    assert result == {
        "status": "ok",
        "mode": "recent_runs",
        "limit": 4,
        "runs": [{"run_id": "run-1"}],
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 4,
    }


def test_incomplete_trace_audit_tool_reads_from_audit_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "run_id": run_id,
                "limit": limit,
            }
        )
        or {"status": "ok", "mode": "single_run", "run_id": run_id},
    )

    result = server.tools["incomplete_trace_audit"]["func"](run_id="run-2", limit=6)

    assert result["status"] == "ok"
    assert result["mode"] == "single_run"
    assert result["run_id"] == "run-2"
    assert result["shared_contract"] == {
        "contract_name": "incomplete_trace_audit_v1",
        "payload_modes": ["single_run", "recent_runs", "summary"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    }
    assert result["operator_surface"]["tool_name"] == "incomplete_trace_audit"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == "incomplete_trace_audit_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "run_id": "run-2",
        "limit": 6,
    }


def test_snapshot_backlog_tool_reads_from_backlog_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_hours": since_hours,
                "limit": limit,
            }
        )
        or {"status": "ok", "since_hours": since_hours, "count": 2, "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["snapshot_backlog"]["func"](since_hours=6, limit=5)

    assert result["status"] == "ok"
    assert result["mode"] == "backlog_window"
    assert result["since_hours"] == 6
    assert result["count"] == 2
    assert result["articles"] == []
    assert result["shared_contract"] == {
        "contract_name": "snapshot_backlog_v1",
        "payload_modes": ["backlog_window"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    }
    assert result["operator_surface"]["tool_name"] == "snapshot_backlog"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == "snapshot_backlog_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_hours": 6,
        "limit": 5,
    }


def test_incomplete_trace_summary_tool_reads_from_audit_handler():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "recent_runs",
            "limit": limit,
            "restart_ready_count": 2,
            "operator_restart_ready_count": 1,
            "operator_resume_blocked_count": 1,
            "continuation_ready_count": 1,
            "snapshot_ready_count": 2,
            "snapshot_blocked_count": 0,
            "replay_safe_pending_run_count": 1,
            "snapshot_required_run_count": 1,
            "missing_snapshot_run_count": 0,
            "runs": [
                {
                    "run_id": "run-2",
                    "stop_reason": "operator_stop",
                    "preferred_resume_mode": "restart_from_entrypoint",
                    "operator_resume_mode": "restart_from_entrypoint",
                    "operator_resume_status": "ready",
                    "operator_resume_command_preview": "solo-agent --resume-run --run-id run-2",
                    "snapshot_ready": True,
                    "resume_run_count": 1,
                    "continuation_preview": {
                        "replay_safe_tool_names": ["get_articles"],
                        "snapshot_required_tool_names": ["publish_briefing"],
                        "missing_snapshot_tool_names": [],
                    },
                }
            ],
        },
    )

    result = server.tools["incomplete_trace_summary"]["func"](limit=4)

    assert result["status"] == "ok"
    assert result["mode"] == "summary"
    assert result["limit"] == 4
    assert result["run_count"] == 1
    assert result["restart_ready_count"] == 2
    assert result["operator_restart_ready_count"] == 1
    assert result["operator_resume_blocked_count"] == 1
    assert result["continuation_ready_count"] == 1
    assert result["snapshot_ready_count"] == 2
    assert result["snapshot_blocked_count"] == 0
    assert result["replay_safe_pending_run_count"] == 1
    assert result["snapshot_required_run_count"] == 1
    assert result["missing_snapshot_run_count"] == 0
    assert result["runs"] == [
        {
            "run_id": "run-2",
            "stop_reason": "operator_stop",
            "preferred_resume_mode": "restart_from_entrypoint",
            "operator_resume_mode": "restart_from_entrypoint",
            "operator_resume_status": "ready",
            "operator_resume_scope": "",
            "operator_resume_command_preview": "solo-agent --resume-run --run-id run-2",
            "snapshot_ready": True,
            "resume_run_count": 1,
            "safe_operator_action": "",
            "safe_resume_scope": "",
            "replay_safe_tool_names": ["get_articles"],
            "snapshot_required_tool_names": ["publish_briefing"],
            "missing_snapshot_tool_names": [],
        }
    ]
    assert result["shared_contract"] == {
        "contract_name": "incomplete_trace_audit_v1",
        "payload_modes": ["single_run", "recent_runs", "summary"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    }
    assert result["operator_surface"]["tool_name"] == "incomplete_trace_summary"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == "incomplete_trace_audit_v1"


def test_incomplete_trace_audit_tool_seals_shared_contract_metadata():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "single_run",
            "run_id": run_id,
            "run": {"status": "incomplete"},
        },
    )

    result = server.tools["incomplete_trace_audit"]["func"](run_id="run-2", limit=6)

    assert result["shared_contract"] == {
        "contract_name": "incomplete_trace_audit_v1",
        "payload_modes": ["single_run", "recent_runs", "summary"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    }
    assert result["operator_surface"]["tool_name"] == "incomplete_trace_audit"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == "incomplete_trace_audit_v1"


def test_taskforge_dashboard_tool_reads_from_dashboard_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_dashboard_handler=lambda fact_db_path, limit=5, since_days=7: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
            }
        )
        or {"generated_at": "2026-04-02T10:00:00+08:00", "drift_alerts": []},
    )

    result = server.tools["taskforge_dashboard"]["func"](limit=6, since_days=9)

    assert result == {
        "status": "ok",
        "generated_at": "2026-04-02T10:00:00+08:00",
        "drift_alerts": [],
        "shared_contract": {
            "contract_name": "taskforge_dashboard_v1",
            "payload_modes": ["dashboard_snapshot"],
            "required_fields": ["status", "generated_at", "drift_alerts"],
            "operator_summary_fields": ["status", "generated_at", "drift_alerts"],
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        },
        "operator_surface": {
            "server_name": "solo-infra-control-plane",
            "stage": "p1-read-mostly",
            "entrypoint": "solo-agent-control-plane",
            "primary_consumption_surface": "control_plane",
            "default_access": "read_only",
            "boundary_mode": "read_mostly",
            "primary_operator_tools": list(catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
            "controlled_execution_tools": catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"],
            "forbidden_capabilities": [
                "arbitrary_shell",
                "arbitrary_sql",
                "implicit_write_operations",
            ],
            "tool_count": len(catalog_module.CONTROL_PLANE_TOOL_SPECS),
            "risk_levels": sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS}),
            "risk_tiers": sorted(
                {
                    str(t.get("risk_level") or "")
                    for t in catalog_module.CONTROL_PLANE_TOOL_SPECS
                    if str(t.get("risk_level") or "")
                }
            ),
            "fact_db_configured": True,
            "fact_db_path": "/tmp/fact.db",
            "tool_name": "taskforge_dashboard",
            "tool_access": "read_only",
            "contract_name": "taskforge_dashboard_v1",
        },
    }
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 6,
        "since_days": 9,
    }


def test_taskforge_daily_review_tool_reads_from_review_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_daily_review_handler=lambda fact_db_path, limit=5, include_done=False, due_soon_days=3: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "include_done": include_done,
                "due_soon_days": due_soon_days,
            }
        )
        or {"summary": {"open_count": 3}, "focus_tasks": []},
    )

    result = server.tools["taskforge_daily_review"]["func"](limit=4, include_done=True, due_soon_days=5)

    assert result["status"] == "ok"
    assert result["summary"] == {"open_count": 3}
    assert result["focus_tasks"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_daily_review",
        contract_name="taskforge_daily_review_v1",
        required_fields=["status", "generated_at", "summary", "daily_loop"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 4,
        "include_done": True,
        "due_soon_days": 5,
    }


def test_taskforge_project_controls_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_project_controls_handler=lambda fact_db_path, limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
            }
        )
        or [{"project": {"id": "proj-1"}, "control": {"health": "on_track"}}],
    )

    result = server.tools["taskforge_project_controls"]["func"](limit=8)

    assert result["status"] == "ok"
    assert result["items"] == [{"project": {"id": "proj-1"}, "control": {"health": "on_track"}}]
    assert result["count"] == 1
    _assert_read_only_contract(
        result,
        tool_name="taskforge_project_controls",
        contract_name="taskforge_project_controls_v1",
        required_fields=["status", "items", "count"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 8,
    }


def test_taskforge_control_history_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_control_history_handler=lambda fact_db_path, scope="all", limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "scope": scope,
                "limit": limit,
            }
        )
        or {"summary": {"run_count": 2}, "runs": []},
    )

    result = server.tools["taskforge_control_history"]["func"](scope="autopilot", limit=7)

    assert result["status"] == "ok"
    assert result["summary"] == {"run_count": 2}
    assert result["runs"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_control_history",
        contract_name="taskforge_control_history_v1",
        required_fields=["status", "generated_at", "scope", "summary", "runs"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "scope": "autopilot",
        "limit": 7,
    }


def test_taskforge_governance_snapshot_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_governance_snapshot_handler=lambda fact_db_path, since_days=7, project_limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "project_limit": project_limit,
            }
        )
        or {"governance_score": 82, "project_controls": []},
    )

    result = server.tools["taskforge_governance_snapshot"]["func"](since_days=9, project_limit=6)

    assert result["status"] == "ok"
    assert result["governance_score"] == 82
    assert result["project_controls"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_governance_snapshot",
        contract_name="taskforge_governance_snapshot_v1",
        required_fields=["status", "governance_score", "project_controls", "run_count"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 9,
        "project_limit": 6,
    }


def test_taskforge_autopilot_history_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_autopilot_history_handler=lambda fact_db_path, scope="all", limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "scope": scope,
                "limit": limit,
            }
        )
        or {"summary": {"run_count": 2}, "runs": []},
    )

    result = server.tools["taskforge_autopilot_history"]["func"](scope="daily", limit=8)

    assert result["status"] == "ok"
    assert result["summary"] == {"run_count": 2}
    assert result["runs"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_autopilot_history",
        contract_name="taskforge_autopilot_history_v1",
        required_fields=["status", "generated_at", "scope", "summary", "runs"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "scope": "daily",
        "limit": 8,
    }


def test_taskforge_project_review_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_project_review_handler=lambda fact_db_path, project_id, limit=5: captured.update(
            {
                "fact_db_path": fact_db_path,
                "project_id": project_id,
                "limit": limit,
            }
        )
        or {"project": {"id": project_id}, "control": {"health": "on_track"}},
    )

    result = server.tools["taskforge_project_review"]["func"](project_id="proj-9", limit=7)

    assert result["status"] == "ok"
    assert result["project"] == {"id": "proj-9"}
    assert result["control"] == {"health": "on_track"}
    assert result["shared_contract"]["contract_name"] == "taskforge_project_review_v1"
    assert result["shared_contract"]["required_fields"] == ["status", "project", "control"]
    assert result["operator_surface"]["tool_name"] == "taskforge_project_review"
    assert result["operator_surface"]["contract_name"] == "taskforge_project_review_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "project_id": "proj-9",
        "limit": 7,
    }


def test_taskforge_project_review_tool_surfaces_missing_input_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["taskforge_project_review"]["func"]()

    assert result["status"] == "missing_input"
    assert result["shared_contract"]["required_inputs"] == ["project_id"]
    assert result["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "project_id_required",
    }


def test_taskforge_today_plan_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_today_plan_handler=lambda fact_db_path, limit=5, focus_budget=None, write_artifact=False, record_commitments=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "focus_budget": dict(focus_budget or {}),
                "write_artifact": write_artifact,
                "record_commitments": record_commitments,
            }
        )
        or {"execution_queue": [], "focus_budget": dict(focus_budget or {})},
    )

    result = server.tools["taskforge_today_plan"]["func"](
        limit=6,
        max_commitments=4,
        max_in_progress=1,
        max_new_starts=2,
    )

    assert result["status"] == "ok"
    assert result["execution_queue"] == []
    assert result["focus_budget"] == {
        "max_commitments": 4,
        "max_in_progress": 1,
        "max_new_starts": 2,
    }
    _assert_read_only_contract(
        result,
        tool_name="taskforge_today_plan",
        contract_name="taskforge_today_plan_v1",
        required_fields=["status", "generated_at", "execution_queue", "focus_budget", "commitment_summary"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 6,
        "focus_budget": {
            "max_commitments": 4,
            "max_in_progress": 1,
            "max_new_starts": 2,
        },
        "write_artifact": False,
        "record_commitments": False,
    }


def test_taskforge_reminders_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_reminders_handler=lambda fact_db_path, due_soon_days=3, stale_days=5, limit=10, write_artifact=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "due_soon_days": due_soon_days,
                "stale_days": stale_days,
                "limit": limit,
                "write_artifact": write_artifact,
            }
        )
        or {"reminders": [], "escalations": []},
    )

    result = server.tools["taskforge_reminders"]["func"](due_soon_days=4, stale_days=6, limit=7)

    assert result["status"] == "ok"
    assert result["reminders"] == []
    assert result["escalations"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_reminders",
        contract_name="taskforge_reminders_v1",
        required_fields=["status", "generated_at", "summary", "reminders", "escalations"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "due_soon_days": 4,
        "stale_days": 6,
        "limit": 7,
        "write_artifact": False,
    }


def test_taskforge_control_actions_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_control_actions_handler=lambda fact_db_path, limit=5, since_days=7, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
                "now": now,
            }
        )
        or {"summary": {"total_count": 2}, "actions": []},
    )

    result = server.tools["taskforge_control_actions"]["func"](limit=6, since_days=9)

    assert result["status"] == "ok"
    assert result["summary"] == {"total_count": 2}
    assert result["actions"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_control_actions",
        contract_name="taskforge_control_actions_v1",
        required_fields=["status", "generated_at", "actions", "summary"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 6,
        "since_days": 9,
        "now": None,
    }


def test_taskforge_control_remediation_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_control_remediation_handler=lambda fact_db_path, limit=5, since_days=7, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "since_days": since_days,
                "now": now,
            }
        )
        or {"summary": {"high_severity_count": 1}, "hooks": []},
    )

    result = server.tools["taskforge_control_remediation"]["func"](limit=4, since_days=8)

    assert result["status"] == "ok"
    assert result["summary"] == {"high_severity_count": 1}
    assert result["hooks"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_control_remediation",
        contract_name="taskforge_control_remediation_v1",
        required_fields=["status", "generated_at", "hooks", "summary"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 4,
        "since_days": 8,
        "now": None,
    }


def test_taskforge_project_feedback_preview_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_project_feedback_preview_handler=lambda fact_db_path, since_days=7, limit=5, apply_updates=False, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "limit": limit,
                "apply_updates": apply_updates,
                "now": now,
            }
        )
        or {"updated_count": 0, "items": []},
    )

    result = server.tools["taskforge_project_feedback_preview"]["func"](since_days=6, limit=4)

    assert result["status"] == "ok"
    assert result["updated_count"] == 0
    assert result["items"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_project_feedback_preview",
        contract_name="taskforge_project_feedback_preview_v1",
        required_fields=["status", "generated_at", "governance_score", "items", "apply_updates"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 6,
        "limit": 4,
        "apply_updates": False,
        "now": None,
    }


def test_taskforge_inbox_batch_preview_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_inbox_batch_preview_handler=lambda fact_db_path, limit=20, accept_threshold=85, apply_changes=False, now=None: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
                "accept_threshold": accept_threshold,
                "apply_changes": apply_changes,
                "now": now,
            }
        )
        or {"summary": {"candidate_accept_count": 1}, "decisions": []},
    )

    result = server.tools["taskforge_inbox_batch_preview"]["func"](limit=12, accept_threshold=90)

    assert result["status"] == "ok"
    assert result["summary"] == {"candidate_accept_count": 1}
    assert result["decisions"] == []
    _assert_read_only_contract(
        result,
        tool_name="taskforge_inbox_batch_preview",
        contract_name="taskforge_inbox_batch_preview_v1",
        required_fields=["status", "generated_at", "summary", "decisions"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 12,
        "accept_threshold": 90,
        "apply_changes": False,
        "now": None,
    }


def test_taskforge_inbox_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_inbox_handler=lambda fact_db_path, limit=10: captured.update(
            {
                "fact_db_path": fact_db_path,
                "limit": limit,
            }
        )
        or {"summary": {"new_count": 2}, "items": []},
    )

    result = server.tools["taskforge_inbox"]["func"](limit=4)

    assert result["status"] == "ok"
    assert result["summary"] == {"new_count": 2}
    assert result["items"] == []
    assert result["shared_contract"]["contract_name"] == "taskforge_inbox_v1"
    assert result["shared_contract"]["required_fields"] == ["status", "summary", "items"]
    assert result["operator_surface"]["tool_name"] == "taskforge_inbox"
    assert result["operator_surface"]["contract_name"] == "taskforge_inbox_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "limit": 4,
    }


def test_taskforge_task_memory_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_task_memory_handler=lambda fact_db_path, task_id, limit=20: captured.update(
            {
                "fact_db_path": fact_db_path,
                "task_id": task_id,
                "limit": limit,
            }
        )
        or {"task": {"id": task_id}, "summary": {"event_count": 3}, "events": []},
    )

    result = server.tools["taskforge_task_memory"]["func"](task_id="task-1", limit=7)

    assert result["status"] == "ok"
    assert result["task"] == {"id": "task-1"}
    assert result["summary"] == {"event_count": 3}
    assert result["events"] == []
    assert result["shared_contract"]["contract_name"] == "taskforge_task_memory_v1"
    assert result["shared_contract"]["required_inputs"] == ["task_id"]
    assert result["operator_surface"]["contract_name"] == "taskforge_task_memory_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "task_id": "task-1",
        "limit": 7,
    }


def test_taskforge_task_memory_tool_surfaces_missing_input_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["taskforge_task_memory"]["func"]()

    assert result["status"] == "missing_input"
    assert result["shared_contract"]["required_inputs"] == ["task_id"]
    assert result["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "task_id_required",
    }


def test_taskforge_task_execution_brief_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        taskforge_task_execution_brief_handler=lambda fact_db_path, task_id, event_limit=8, child_limit=8: captured.update(
            {
                "fact_db_path": fact_db_path,
                "task_id": task_id,
                "event_limit": event_limit,
                "child_limit": child_limit,
            }
        )
        or {"task": {"id": task_id}, "next_action": "先推进依赖", "suggested_actions": []},
    )

    result = server.tools["taskforge_task_execution_brief"]["func"](task_id="task-2", event_limit=5, child_limit=3)

    assert result["status"] == "ok"
    assert result["task"] == {"id": "task-2"}
    assert result["next_action"] == "先推进依赖"
    assert result["suggested_actions"] == []
    assert result["shared_contract"]["contract_name"] == "taskforge_task_execution_brief_v1"
    assert result["shared_contract"]["required_inputs"] == ["task_id"]
    assert result["operator_surface"]["contract_name"] == "taskforge_task_execution_brief_v1"
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "task_id": "task-2",
        "event_limit": 5,
        "child_limit": 3,
    }


def test_taskforge_task_execution_brief_tool_surfaces_missing_input_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["taskforge_task_execution_brief"]["func"]()

    assert result["status"] == "missing_input"
    assert result["shared_contract"]["required_inputs"] == ["task_id"]
    assert result["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "task_id_required",
    }


def test_control_plane_operator_gate_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        control_plane_operator_gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28: captured.update(
            {
                "runtime_config": runtime_config,
                "profile": profile,
                "max_gap_hours": max_gap_hours,
            }
        )
        or {"status": "ok", "summary": {"overall_status": "passed"}, "operator_summary": {"recommended_action": "metadata_gate_passed"}},
    )

    result = server.tools["control_plane_operator_gate"]["func"](profile="metadata-only", max_gap_hours=12)

    assert result["status"] == "ok"
    assert result["summary"] == {"overall_status": "passed"}
    assert result["operator_summary"] == {"recommended_action": "metadata_gate_passed"}
    assert result["operator_surface"]["tool_name"] == "control_plane_operator_gate"
    assert result["operator_surface"]["tool_access"] == "read_only"
    assert result["operator_surface"]["contract_name"] == "control_plane_operator_gate_v1"
    assert result["shared_contract"] == {
        "contract_name": "control_plane_operator_gate_v1",
        "payload_modes": ["gate_summary"],
        "required_fields": ["status", "summary", "operator_summary"],
        "operator_summary_fields": ["status", "summary", "operator_summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "profile": "metadata-only",
        "max_gap_hours": 12,
    }


def test_control_plane_operator_gate_tool_forwards_scoped_session_metadata():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="session-hermes-1",
        control_plane_operator_gate_handler=lambda **kwargs: captured.update(kwargs)
        or {"status": "ok", "summary": {"overall_status": "passed"}, "operator_summary": {"recommended_action": "metadata_gate_passed"}},
    )

    server.tools["control_plane_operator_gate"]["func"](profile="metadata-only", max_gap_hours=28)

    assert captured == {
        "runtime_config": {"state": {"fact_db": "/tmp/fact.db"}},
        "profile": "metadata-only",
        "max_gap_hours": 28,
        "principal_id": "hermes-bot",
        "capability_profile": "hermes_operator",
        "cockpit_name": "hermes_operator",
        "session_id": "session-hermes-1",
    }


def test_wealthpulse_review_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        wealthpulse_review_handler=lambda fact_db_path, since_days=30, account="", write_artifact=False: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "account": account,
                "write_artifact": write_artifact,
            }
        )
        or {"summary": {"position_count": 2}, "activity": [], "markdown": "# WealthPulse Review\n"},
    )

    result = server.tools["wealthpulse_review"]["func"](since_days=14, account="ibkr")

    assert result["status"] == "ok"
    assert result["summary"] == {"position_count": 2}
    assert result["activity"] == []
    assert result["markdown"] == "# WealthPulse Review\n"
    _assert_read_only_contract(
        result,
        tool_name="wealthpulse_review",
        contract_name="wealthpulse_review_v1",
        required_fields=["status", "generated_at", "since_days", "portfolio", "summary", "activity"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 14,
        "account": "ibkr",
        "write_artifact": False,
    }


def test_operator_kpi_cockpit_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        operator_kpi_summary_handler=lambda fact_db_path, since_days=7, limit=5, account="", max_gap_hours=28: captured.update(
            {
                "fact_db_path": fact_db_path,
                "since_days": since_days,
                "limit": limit,
                "account": account,
                "max_gap_hours": max_gap_hours,
            }
        )
        or {
            "status": "ok",
            "generated_at": "2026-04-10T12:00:00+08:00",
            "summary": {"overall_status": "watch"},
            "health": {"status": "healthy"},
            "quality": {"summary": {"governance_score": 78}},
            "cost": {"summary": {"run_count": 3}},
            "backlog": {"summary": {"open_count": 2}},
            "retry_pressure": {"summary": {"level": "watch"}},
            "operator_cues": [],
        },
    )

    result = server.tools["operator_kpi_cockpit"]["func"](since_days=14, limit=8, account="ibkr", max_gap_hours=12)

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "watch"
    assert result["quality"]["summary"]["governance_score"] == 78
    _assert_read_only_contract(
        result,
        tool_name="operator_kpi_cockpit",
        contract_name="operator_kpi_cockpit_v1",
        required_fields=["status", "generated_at", "summary", "health", "quality", "cost", "backlog", "retry_pressure"],
    )
    assert captured == {
        "fact_db_path": "/tmp/fact.db",
        "since_days": 14,
        "limit": 8,
        "account": "ibkr",
        "max_gap_hours": 12,
    }


def test_private_knowledge_base_search_tool_reads_from_handler():
    captured = {}
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={
            "embedding": {
                "api_key": "embed-key",
                "model": "bge-m3",
                "base_url": "https://embed.example.com",
            },
            "knowledge_base": {
                "db_path": "kb.db",
                "vector_store_path": "vectors",
                "filters": {"source_type": "daily_briefing_archive"},
            },
        },
        private_knowledge_base_search_handler=lambda query, **kwargs: captured.update(
            {
                "query": query,
                **kwargs,
            }
        )
        or {
            "query": query,
            "result_count": 1,
            "results": [
                {
                    "title": "doc",
                    "source_type": "daily_briefing_archive",
                    "authority_level": "raw",
                    "promotion_status": "unreviewed",
                }
            ],
        },
    )

    result = server.tools["private_knowledge_base_search"]["func"]("MCP protocol", top_k=4)

    assert result["status"] == "ok"
    assert result["query"] == "MCP protocol"
    assert result["result_count"] == 1
    assert result["results"] == [
        {
            "title": "doc",
            "source_type": "daily_briefing_archive",
            "authority_level": "raw",
            "promotion_status": "unreviewed",
        }
    ]
    assert result["shared_contract"]["contract_name"] == "private_knowledge_base_search_v1"
    assert result["shared_contract"]["required_fields"] == ["status", "query", "result_count", "results"]
    assert result["operator_surface"]["tool_name"] == "private_knowledge_base_search"
    assert result["operator_surface"]["contract_name"] == "private_knowledge_base_search_v1"
    assert captured == {
        "query": "MCP protocol",
        "db_path": "kb.db",
        "vector_store_path": "vectors",
        "embedding_api_key": "embed-key",
        "embedding_model": "bge-m3",
        "embedding_base_url": "https://embed.example.com",
        "top_k": 4,
        "filters": {"source_type": "daily_briefing_archive"},
    }


def test_private_knowledge_base_search_tool_surfaces_missing_input_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={
            "embedding": {"api_key": "embed-key", "model": "bge-m3", "base_url": "https://embed.example.com"},
            "knowledge_base": {"db_path": "kb.db", "vector_store_path": "vectors"},
        },
    )

    result = server.tools["private_knowledge_base_search"]["func"]("")

    assert result["status"] == "missing_input"
    assert result["shared_contract"]["required_inputs"] == ["query"]
    assert result["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "query_required",
    }


def test_knowledge_retrieval_health_tool_reads_from_handler():
    captured = {}

    def health_handler(*, runtime_config):
        captured["runtime_config"] = runtime_config
        return {
            "status": "ok",
            "generated_at": "2026-05-03T00:00:00Z",
            "fts_status": "ok",
            "vector_status": "ok",
            "like_fallback_used": False,
            "like_fallback_blocked": False,
            "like_fallback_slow": False,
            "sample_queries": [],
            "recent_errors": [],
            "warnings": [],
            "suggested_next_actions": ["无需操作"],
        }

    runtime_config = {
        "knowledge_base": {
            "db_path": "/tmp/knowledge.db",
            "vector_store_path": "/tmp/knowledge-vectors",
        }
    }
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config=runtime_config,
        knowledge_retrieval_health_handler=health_handler,
    )

    result = server.tools["knowledge_retrieval_health"]["func"]()

    assert result["status"] == "ok"
    assert result["fts_status"] == "ok"
    assert result["vector_status"] == "ok"
    assert result["shared_contract"]["contract_name"] == "knowledge_retrieval_health_v1"
    assert result["operator_surface"]["tool_name"] == "knowledge_retrieval_health"
    assert result["operator_surface"]["contract_name"] == "knowledge_retrieval_health_v1"
    assert captured == {"runtime_config": runtime_config}


def test_knowledge_consumption_tools_surface_contract_metadata():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        knowledge_context_pack_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_context_pack_v1",
            "query": kwargs["query"],
            "topic": kwargs["topic"],
            "use_case": kwargs["use_case"],
            "generated_at": "2026-04-29T00:00:00+00:00",
            "context_items": [],
            "evidence_items": [],
            "background_items": [],
            "counterpoints": [],
            "open_questions": [],
            "source_basis": {},
            "trust_summary": {},
            "wiki_refs": [],
            "vector_status": {"status": "disabled"},
            "suggested_next_actions": [],
        },
        knowledge_object_decision_card_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_object_decision_card_v1",
            "knowledge_id": kwargs["knowledge_id"],
            "title": "KO",
            "object_type": "claim",
            "canonical_text": "text",
            "authority_level": "compiled",
            "governance_status": "candidate",
            "confidence": "mid",
            "source_refs": [],
            "relations": [],
            "feedback_summary": {},
            "index_status": {},
            "wiki_status": {},
            "trust_explanation": {},
            "usage_recommendation": {},
            "safe_actions": [],
        },
        knowledge_learning_pack_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_learning_pack_v1",
            "topic": kwargs["topic"],
            "core_claims": [],
            "procedures": [],
            "events": [],
            "related_topics": [],
            "contradictions": [],
            "outdated_or_weak_items": [],
            "recommended_views": [],
            "wiki_targets": [],
            "study_order": [],
            "open_questions": [],
        },
        knowledge_governance_attention_pack_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_governance_attention_pack_v1",
            "surface": "knowledge_governance_attention",
            "write_mode": "read_only",
            "generated_at": "2026-04-29T00:00:00+00:00",
            "promote_candidates": [],
            "review_queue_summary": {
                "under_review_total": 0,
                "candidate_total": 0,
                "visible_promote_candidate_count": 0,
                "promote_candidates_are_recommendations_only": True,
                "suggested_tool": "knowledge_review_queue_list",
            },
            "hold_candidates": [],
            "merge_candidates_hint": [],
            "source_repair_items": [],
            "index_repair_items": [],
            "wiki_refresh_items": [],
            "backlog_health": {},
            "recommended_actions": [],
        },
    )

    context = server.tools["knowledge_context_pack"]["func"](query="agent", topic="agent-os", use_case="writing")
    decision = server.tools["knowledge_object_decision_card"]["func"](knowledge_id="ko-1")
    learning = server.tools["knowledge_learning_pack"]["func"](topic="agent-os")
    governance = server.tools["knowledge_governance_attention_pack"]["func"](limit=3)

    assert context["shared_contract"]["contract_name"] == "knowledge_context_pack_v1"
    assert context["operator_surface"]["tool_access"] == "read_only"
    assert decision["shared_contract"]["contract_name"] == "knowledge_object_decision_card_v1"
    assert decision["operator_surface"]["tool_name"] == "knowledge_object_decision_card"
    assert learning["shared_contract"]["contract_name"] == "knowledge_learning_pack_v1"
    assert learning["operator_surface"]["tool_access"] == "read_only"
    assert governance["shared_contract"]["contract_name"] == "knowledge_governance_attention_pack_v1"
    assert governance["operator_surface"]["tool_access"] == "read_only"


def test_record_knowledge_feedback_tool_is_append_only_write_contract():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="operator",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        record_knowledge_feedback_handler=lambda **kwargs: {
            "status": "ok",
            "contract_name": "knowledge_feedback_v1",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "knowledge_id": kwargs["knowledge_id"],
            "feedback_type": kwargs["feedback_type"],
            "request_id": kwargs["request_id"],
            "actor": kwargs["actor"],
            "receipt": {"receipt_id": "fb-1"},
        },
    )

    result = server.tools["record_knowledge_feedback"]["func"](
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        reason="operator feedback",
        request_id="req-1",
        actor="reviewer",
    )

    assert result["status"] == "ok"
    assert result["write_contract"]["contract_name"] == "knowledge_feedback_v1"
    assert result["actor"] == "reviewer"
    assert result["operator_surface"]["tool_name"] == "record_knowledge_feedback"
    assert result["operator_surface"]["tool_access"] == "append_only_write"
    assert result["operator_surface"]["contract_name"] == "knowledge_feedback_v1"
    assert result["risk_tier"] == "L1"
    assert result["tool_access"] == "append_only_write"


def test_record_knowledge_feedback_tool_requires_actor_when_session_empty():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        capability_profile="workflow_operator",
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        record_knowledge_feedback_handler=lambda **kwargs: {
            "status": "invalid_input",
            "contract_name": "knowledge_feedback_v1",
            "risk_tier": "L1",
            "tool_access": "append_only_write",
            "knowledge_id": kwargs["knowledge_id"],
            "feedback_type": kwargs["feedback_type"],
            "request_id": kwargs["request_id"],
            "actor": kwargs["actor"],
            "reason": "actor_required" if not kwargs["actor"] else "",
            "receipt": {},
        },
    )

    result = server.tools["record_knowledge_feedback"]["func"](
        knowledge_id="ko-1",
        feedback_type="useful",
        feedback_text="Useful context",
        request_id="req-1",
    )

    assert result["status"] == "invalid_input"
    assert result["reason"] == "actor_required"
    assert result["actor"] == ""
    assert result["write_contract"]["contract_name"] == "knowledge_feedback_v1"


def test_inspect_knowledge_feedback_receipts_tool_is_read_only_contract():
    """验证 inspect_knowledge_feedback_receipts 工具注册且返回只读 contract。"""
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        inspect_knowledge_feedback_receipts_handler=lambda **kwargs: {
            "status": "ok",
            "count": 2,
            "items": [
                {
                    "receipt_id": "fb-1",
                    "request_id": "req-1",
                    "knowledge_id": "ko-1",
                    "feedback_type": "useful",
                    "feedback_text": "Useful context",
                    "actor": "reviewer",
                    "created_at": "2026-05-01T00:00:00",
                    "effect": {"ranking_changed": False, "governance_status_changed": False, "ckr_content_changed": False, "append_only": True},
                },
            ],
        },
    )

    result = server.tools["inspect_knowledge_feedback_receipts"]["func"](
        request_id="req-1",
        limit=20,
    )

    assert result["status"] == "ok"
    assert result["count"] == 2
    assert len(result["items"]) == 1
    assert result["items"][0]["receipt_id"] == "fb-1"
    assert result["items"][0]["request_id"] == "req-1"
    assert result["shared_contract"]["contract_name"] == "inspect_knowledge_feedback_receipts_v1"
    assert result["operator_surface"]["tool_name"] == "inspect_knowledge_feedback_receipts"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_inspect_knowledge_feedback_receipts_tool_forwards_params():
    """验证 inspect_knowledge_feedback_receipts 正确转发 request_id/knowledge_id/limit。"""
    captured = {}

    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        inspect_knowledge_feedback_receipts_handler=lambda **kwargs: (
            captured.update(
                {
                    "request_id": kwargs.get("request_id"),
                    "knowledge_id": kwargs.get("knowledge_id"),
                    "limit": kwargs.get("limit"),
                }
            )
            or {"status": "ok", "count": 0, "items": []}
        ),
    )

    result = server.tools["inspect_knowledge_feedback_receipts"]["func"](
        knowledge_id="ko-42",
        limit=10,
    )

    assert result["status"] == "ok"
    assert captured["knowledge_id"] == "ko-42"
    assert captured["request_id"] == ""
    assert captured["limit"] == 10


def test_list_knowledge_objects_tool_is_read_only_contract():
    """验证 list_knowledge_objects 工具注册且返回只读 contract。"""
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        list_knowledge_objects_handler=lambda **kwargs: {
            "status": "ok",
            "generated_at": "2026-05-01T00:00:00",
            "total_count": 1,
            "limit": 100,
            "offset": 0,
            "next_offset": None,
            "has_more": False,
            "items": [
                {
                    "knowledge_id": "ko-1",
                    "title": "Test Object",
                    "object_type": "claim",
                    "primary_topic": "ai",
                    "governance_status": "candidate",
                    "authority_level": "compiled",
                    "updated_at": "2026-05-01T00:00:00",
                    "source_ref_count": 3,
                },
            ],
        },
    )

    result = server.tools["list_knowledge_objects"]["func"](
        topic_filter="ai",
        limit=100,
    )

    assert result["status"] == "ok"
    assert len(result["items"]) == 1
    assert result["items"][0]["knowledge_id"] == "ko-1"
    assert result["items"][0]["source_ref_count"] == 3
    assert result["shared_contract"]["contract_name"] == "knowledge_object_list_v1"
    assert result["operator_surface"]["tool_name"] == "list_knowledge_objects"
    assert result["operator_surface"]["tool_access"] == "read_only"


def test_list_control_plane_tools_returns_catalog():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["list_control_plane_tools"]["func"]()

    assert result["status"] == "ok"
    assert result["tool_count"] == len(result["tools"])
    assert result["category_counts"]["control_plane"] == len(
        [tool for tool in result["tools"] if tool["category"] == "control_plane"]
    )
    assert result["category_counts"].get("daily", 0) == 0
    assert result["category_counts"]["taskforge"] == 16
    assert result["category_counts"].get("infostream", 0) == 0
    assert result["category_counts"]["wealthpulse"] == 1
    assert result["category_counts"]["knowledge_base"] == len(
        [tool for tool in result["tools"] if tool["category"] == "knowledge_base"]
    )
    assert result["risk_levels"] == sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS})
    assert "snapshot_backlog" in {tool["name"] for tool in result["tools"]}
    assert "control_plane_about" in {tool["name"] for tool in result["tools"]}
    assert "daily_briefing_dry_run" not in {tool["name"] for tool in result["tools"]}
    assert "daily_briefing_health" not in {tool["name"] for tool in result["tools"]}
    assert "infostream_weekly_stats" not in {tool["name"] for tool in result["tools"]}
    assert "control_plane_operator_gate" in {tool["name"] for tool in result["tools"]}
    assert "wealthpulse_review" in {tool["name"] for tool in result["tools"]}


def test_control_plane_about_reports_server_metadata():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
    )

    result = server.tools["control_plane_about"]["func"]()

    assert result["status"] == "ok"
    assert result["server_name"] == CONTROL_PLANE_SERVER_NAME
    assert result["stage"] == "p1-read-mostly"
    assert result["package_version"]
    assert result["fact_db_configured"] is True
    assert result["fact_db_path"] == "/tmp/fact.db"
    assert result["tool_count"] == len(result["tool_names"])


def test_main_starts_control_plane_server_from_runtime_config(monkeypatch):
    captured = {}
    fake_server = FakeFastMCP(CONTROL_PLANE_SERVER_NAME)

    monkeypatch.setattr(server_module, "load_runtime_config", lambda: {"state": {"fact_db": "/tmp/runtime.db"}})
    monkeypatch.setattr(server_module, "init_trace_db", lambda fact_db_path: captured.update({"init_trace_db": fact_db_path}))
    monkeypatch.setattr(server_module.sys, "argv", ["solo-agent-control-plane"])
    monkeypatch.setattr(
        server_module,
        "create_control_plane_server",
        lambda *, fact_db_path, runtime_config=None, **kwargs: captured.update(
            {
                "fact_db_path": fact_db_path,
                "runtime_config": runtime_config,
            }
        )
        or fake_server,
    )

    server_module.main()

    assert captured == {
        "init_trace_db": "/tmp/runtime.db",
        "fact_db_path": "/tmp/runtime.db",
        "runtime_config": {"state": {"fact_db": "/tmp/runtime.db"}},
    }
    assert fake_server.ran is True


def test_main_starts_sse_control_plane_server_with_web_operator_defaults(monkeypatch):
    captured = {}
    fake_server = RecordingSSEFastMCP(CONTROL_PLANE_SERVER_NAME)

    monkeypatch.setattr(server_module, "load_runtime_config", lambda: {"state": {"fact_db": "/tmp/runtime.db"}})
    monkeypatch.setattr(server_module, "init_trace_db", lambda fact_db_path: captured.update({"init_trace_db": fact_db_path}))
    monkeypatch.setattr(
        server_module.sys,
        "argv",
        [
            "solo-agent-control-plane",
            "--transport",
            "sse",
            "--host",
            "0.0.0.0",
            "--port",
            "8765",
        ],
    )
    monkeypatch.setattr(
        server_module,
        "create_control_plane_server",
        lambda *, fact_db_path, runtime_config=None, **kwargs: captured.update(
            {
                "fact_db_path": fact_db_path,
                "runtime_config": runtime_config,
                **kwargs,
            }
        )
        or fake_server,
    )

    server_module.main()

    assert captured == {
        "init_trace_db": "/tmp/runtime.db",
        "fact_db_path": "/tmp/runtime.db",
        "runtime_config": {"state": {"fact_db": "/tmp/runtime.db"}},
        "principal_id": "web-operator",
        "capability_profile": "primary_operator",
        "cockpit_name": "web_operator",
        "session_id": "web_operator:web-operator",
        "server_host": "0.0.0.0",
        "server_port": 8765,
    }
    assert fake_server.run_calls == [{"transport": "sse", "mount_path": None}]


def test_run_control_plane_sse_server_delegates_to_base_runner_with_scope_args(tmp_path):
    repo_root = tmp_path
    scripts_dir = repo_root / "scripts"
    scripts_dir.mkdir()
    source_script = Path(__file__).resolve().parents[2] / "scripts" / "run_control_plane_sse_server.sh"
    target_script = scripts_dir / "run_control_plane_sse_server.sh"
    target_script.write_text(source_script.read_text(encoding="utf-8"), encoding="utf-8")
    target_script.chmod(0o755)

    delegated_runner = scripts_dir / "run_control_plane_server.sh"
    delegated_runner.write_text(
        "#!/usr/bin/env bash\n"
        "printf '%s\\n' \"$@\"\n",
        encoding="utf-8",
    )
    delegated_runner.chmod(0o755)

    result = subprocess.run(
        [
            "bash",
            str(target_script),
            "9100",
            "--principal-id",
            "codex-agent",
            "--capability-profile",
            "hermes_operator",
            "--cockpit-name",
            "hermes_operator",
            "--session-id",
            "session-codex-local",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.splitlines() == [
        "--transport",
        "sse",
        "--host",
        "0.0.0.0",
        "--port",
        "9100",
        "--principal-id",
        "codex-agent",
        "--capability-profile",
        "hermes_operator",
        "--cockpit-name",
        "hermes_operator",
        "--session-id",
        "session-codex-local",
    ]


def test_main_swallows_keyboard_interrupt_from_server_run(monkeypatch):
    fake_server = FakeFastMCP(CONTROL_PLANE_SERVER_NAME)

    def raise_keyboard_interrupt():
        raise KeyboardInterrupt()

    fake_server.run = raise_keyboard_interrupt

    monkeypatch.setattr(server_module, "load_runtime_config", lambda: {"state": {"fact_db": "/tmp/runtime.db"}})
    monkeypatch.setattr(server_module, "init_trace_db", lambda fact_db_path: None)
    monkeypatch.setattr(server_module.sys, "argv", ["solo-agent-control-plane"])
    monkeypatch.setattr(
        server_module,
        "create_control_plane_server",
        lambda *, fact_db_path, runtime_config=None, **kwargs: fake_server,
    )

    server_module.main()


def test_main_rejects_missing_fact_db(monkeypatch):
    monkeypatch.setattr(server_module, "load_runtime_config", lambda: {"state": {"fact_db": "   "}})
    monkeypatch.setattr(server_module.sys, "argv", ["solo-agent-control-plane"])

    with pytest.raises(RuntimeError, match=r"state\.fact_db 未配置"):
        server_module.main()


def test_load_fastmcp_class_raises_runtime_error_when_mcp_missing(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "mcp.server.fastmcp":
            raise ImportError("missing fastmcp")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(RuntimeError, match="未安装 MCP 运行时"):
        server_module._load_fastmcp_class()


def test_load_fastmcp_class_returns_imported_fastmcp(monkeypatch):
    fake_package = ModuleType("mcp")
    fake_server_package = ModuleType("mcp.server")
    fake_fastmcp_module = ModuleType("mcp.server.fastmcp")

    class FakeImportedFastMCP:
        pass

    fake_fastmcp_module.FastMCP = FakeImportedFastMCP
    monkeypatch.setitem(sys.modules, "mcp", fake_package)
    monkeypatch.setitem(sys.modules, "mcp.server", fake_server_package)
    monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", fake_fastmcp_module)

    assert server_module._load_fastmcp_class() is FakeImportedFastMCP


def test_pyproject_declares_control_plane_entrypoint():
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert pyproject["project"]["scripts"]["solo-agent-control-plane"] == "solo_agent.control_plane.server:main"
    assert pyproject["project"]["scripts"]["solo-agent-control-plane-client-smoke"] == "solo_agent.control_plane.client_smoke:main"
    assert pyproject["project"]["scripts"]["solo-agent-control-plane-gate"] == "solo_agent.control_plane.gate:main"
    assert pyproject["project"]["scripts"]["solo-agent-control-plane-smoke"] == "solo_agent.control_plane.smoke:main"
    assert pyproject["project"]["scripts"]["solo-agent-control-plane-stdio-client-smoke"] == "solo_agent.control_plane.stdio_client_smoke:main"


def test_repo_root_declares_control_plane_wrapper_scripts():
    root_dir = Path(__file__).resolve().parents[2]
    client_smoke_script = root_dir / "scripts" / "run_control_plane_client_smoke.sh"
    gate_script = root_dir / "scripts" / "run_control_plane_gate.sh"
    smoke_script = root_dir / "scripts" / "run_control_plane_smoke.sh"
    server_script = root_dir / "scripts" / "run_control_plane_server.sh"
    stdio_client_smoke_script = root_dir / "scripts" / "run_control_plane_stdio_client_smoke.sh"

    assert client_smoke_script.exists() is True
    assert gate_script.exists() is True
    assert smoke_script.exists() is True
    assert server_script.exists() is True
    assert stdio_client_smoke_script.exists() is True

    assert 'solo-agent-control-plane-client-smoke' in client_smoke_script.read_text(encoding="utf-8")
    assert 'solo-agent-control-plane-gate' in gate_script.read_text(encoding="utf-8")
    assert 'solo-agent-control-plane-smoke' in smoke_script.read_text(encoding="utf-8")
    assert 'solo-agent-control-plane' in server_script.read_text(encoding="utf-8")
    assert 'solo-agent-control-plane-stdio-client-smoke' in stdio_client_smoke_script.read_text(encoding="utf-8")
    assert 'uv sync --extra mcp' in server_script.read_text(encoding="utf-8")


def test_world_intelligence_event_detail_tool_supports_field_projection_and_metadata_suppression():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        world_intelligence_event_detail_handler=lambda db_path, event_id: {
            "event_id": event_id,
            "title_cn": "事件标题",
            "merged_into_event_id": "wi-root",
            "governance_state": "merged",
            "sources": [{"url": "https://example.com/source"}],
        },
    )

    result = server.tools["world_intelligence_event_detail"]["func"](
        event_id="wi-source",
        fields=["merged_into_event_id", "title_cn"],
        metadata_level="none",
    )

    assert result["status"] == "ok"
    assert result["event"] == {
        "merged_into_event_id": "wi-root",
        "title_cn": "事件标题",
    }
    assert "operator_surface" not in result
    assert "shared_contract" not in result


def test_world_intelligence_attention_pack_tool_passes_compact_detail_level_and_can_omit_metadata():
    captured_kwargs: dict[str, object] = {}

    def pack_handler(fact_db_path: str, **kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "contract_name": "world_intelligence_attention_pack_v1",
            "priority_items": [],
            "watch_items": [],
            "followup_items": [],
            "weak_signals": [],
        }

    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        world_intelligence_attention_pack_handler=pack_handler,
    )

    result = server.tools["world_intelligence_attention_pack"]["func"](
        detail_level="compact",
        metadata_level="none",
    )

    assert result["status"] == "ok"
    assert captured_kwargs["detail_level"] == "compact"
    assert "operator_surface" not in result
    assert "shared_contract" not in result


def test_hermes_profile_exposes_list_knowledge_objects_and_unified_receipt_search():
    """验证 hermes_operator profile 包含 list_knowledge_objects 和
    inspect_control_plane_recent_receipts。"""
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
        # minimal set of handlers required by hermes_operator profile tools
        list_intelligence_event_ids_handler=lambda fact_db_path, **kwargs: {"status": "ok", "event_ids": [], "items": []},
        list_intelligence_event_titles_handler=lambda fact_db_path, **kwargs: {"status": "ok", "items": []},
        list_knowledge_objects_handler=lambda **kwargs: {"status": "ok", "items": []},
        world_intelligence_frontdoor_bundle_handler=lambda runtime_config, fact_db_path="", limit=5: {"status": "ok"},
        world_intelligence_event_detail_handler=lambda runtime_config, fact_db_path="", event_id="": {"status": "ok"},
        world_intelligence_unified_search_handler=lambda runtime_config, fact_db_path="", query="", limit=20: {"status": "ok"},
        world_intelligence_period_views_bundle_handler=lambda fact_db_path, **kwargs: {"status": "ok"},
        knowledge_frontdoor_bundle_handler=lambda runtime_config, limit=5: {"status": "ok"},
        knowledge_context_pack_handler=lambda **kwargs: {"status": "ok"},
        knowledge_object_decision_card_handler=lambda runtime_config, knowledge_id="": {"status": "ok"},
        knowledge_learning_pack_handler=lambda runtime_config, topic="", limit=12, min_authority="": {"status": "ok"},
        knowledge_review_queue_list_handler=lambda runtime_config, limit=20, offset=0: {"status": "ok"},
        knowledge_material_pool_dead_letters_handler=lambda runtime_config, limit=50, offset=0: {"status": "ok"},
        knowledge_views_bundle_handler=lambda runtime_config, view_id="", limit=20: {"status": "ok"},
        taskforge_dashboard_handler=lambda fact_db_path, limit=5, since_days=7: {"status": "ok", "projects": [], "effort_summary": {}},
        taskforge_project_review_handler=lambda fact_db_path, project_id="", limit=5: {"status": "ok"},
        taskforge_inbox_handler=lambda fact_db_path, limit=5: {"status": "ok"},
        private_knowledge_base_search_handler=lambda query="", top_k=5, filters=None, runtime_config=None: {"status": "ok"},
    )

    tool_names = set(server.tools.keys())
    assert "list_knowledge_objects" in tool_names, "list_knowledge_objects should be in hermes_operator profile"
    assert "inspect_control_plane_recent_receipts" in tool_names, "inspect_control_plane_recent_receipts should be in hermes_operator profile"
    assert "world_intelligence_period_views_bundle" in tool_names


def test_hermes_profile_exposes_current_ops_tools_and_hides_future_placeholders():
    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        principal_id="hermes",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        runtime_config={"knowledge_base": {"db_path": "kb.db"}},
    )

    tool_names = set(server.tools.keys())

    assert {
        "operator_kpi_cockpit",
        "world_intelligence_entity_search",
        "world_intelligence_attention_policy",
        "recent_traces",
    } <= tool_names
    assert {"taskforge_dashboard", "taskforge_project_review", "taskforge_inbox", "preview_taskforge_inbox_batch_apply"} <= tool_names
    assert {
        "execute_approved_taskforge_inbox_batch_apply",
        "taskforge_today_plan",
        "taskforge_reminders",
        "survival_pack_status_bundle",
        "mail_triage_status_bundle",
        "calendar_time_status_bundle",
        "lifelog_skill_status_bundle",
    }.isdisjoint(tool_names)


def test_knowledge_dead_letter_tools_use_runtime_knowledge_db_without_handler_injection(tmp_path):
    """验证真实 MCP handler 路径能从 runtime_config 解析 knowledge db。"""
    from knowledge_base.store import init_db

    knowledge_db_path = tmp_path / "knowledge.db"
    conn = init_db(str(knowledge_db_path))
    conn.close()
    server = create_control_plane_server(
        fact_db_path=str(tmp_path / "fact.db"),
        fastmcp_cls=FakeFastMCP,
        runtime_config={"knowledge_base": {"db_path": str(knowledge_db_path)}},
    )

    preview = server.tools["preview_knowledge_dead_letter_actions"]["func"](
        actions=[{"action_type": "dismiss", "inbox_id": "missing-inbox"}],
    )
    issued_at = datetime.now().astimezone()
    execute = server.tools["execute_approved_knowledge_dead_letter_actions"]["func"](
        request_id="kdl-default-handler-001",
        reviewed_by="test-operator",
        reason="default handler smoke",
        actions=[{"action_type": "dismiss", "inbox_id": "missing-inbox"}],
        approval_verdict={
            "request_id": "kdl-default-handler-001",
            "verdict": "approved",
            "reviewed_by": "test-operator",
            "approved_operations": ["execute_approved_knowledge_dead_letter_actions"],
        },
        execution_lease={
            "request_id": "kdl-default-handler-001",
            "lease_status": "active",
            "approved_operations": ["execute_approved_knowledge_dead_letter_actions"],
            "issued_at": issued_at.isoformat(),
            "expires_at": (issued_at + timedelta(minutes=20)).isoformat(),
            "ttl_seconds": 20 * 60,
        },
    )
    receipts = server.tools["inspect_knowledge_dead_letter_action_receipts"]["func"](limit=5)

    assert preview["status"] == "ok"
    assert preview["shared_contract"]["contract_name"] == "preview_knowledge_dead_letter_actions_v1"
    assert execute["status"] == "ok"
    assert execute["execution_contract"]["contract_name"] == "execute_approved_knowledge_dead_letter_actions_v1"
    assert receipts["status"] == "ok"
    assert receipts["count"] == 1
    assert receipts["shared_contract"]["contract_name"] == "inspect_knowledge_dead_letter_action_receipts_v1"
