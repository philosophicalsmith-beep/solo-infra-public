"""Tests for control-plane formal tool-surface client smoke."""

from datetime import datetime
import json
from pathlib import Path

import pytest

import solo_agent.control_plane.client_smoke as client_smoke_module
import solo_agent.control_plane.server as server_module


class _FakeServer:
    def __init__(self, tools: dict[str, dict]):
        self.tools = tools


def _build_smoke_ready_server(
    *,
    fact_db_path: str,
    fastmcp_cls=None,
    runtime_config=None,
    gate_status: str = "passed",
    health_status: str = "healthy",
    recommended_action: str = "metadata_gate_passed",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
):
    return server_module.create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=fastmcp_cls,
        runtime_config=runtime_config,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {
            "status": "ok",
            "mode": "backlog_window",
            "articles": [],
            "limit": limit,
            "since_hours": since_hours,
            "count": 0,
        },
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "recent_runs",
            "limit": limit,
            "restart_ready_count": 0,
            "operator_restart_ready_count": 0,
            "operator_resume_blocked_count": 0,
            "continuation_ready_count": 0,
            "snapshot_ready_count": 0,
            "snapshot_blocked_count": 0,
            "replay_safe_pending_run_count": 0,
            "snapshot_required_run_count": 0,
            "missing_snapshot_run_count": 0,
            "run_count": 0,
            "runs": [],
        },
        control_plane_operator_gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "profile": profile,
            "summary": {
                "overall_status": gate_status,
                "health_status": health_status,
                "failed_tools": [],
            },
            "operator_summary": {
                "recommended_action": recommended_action,
                "health_status": health_status,
                "failed_tools": [],
                "run_id": None,
                "trace_status": None,
                "stop_reason": None,
            },
        },
        taskforge_dashboard_handler=lambda fact_db_path, limit=5, since_days=7: {
            "generated_at": "2026-04-03T10:00:00+08:00",
            "drift_alerts": [],
        },
        taskforge_project_controls_handler=lambda fact_db_path, limit=5: [
            {"project": {"id": "proj-smoke"}, "control": {"health": "on_track"}}
        ],
        taskforge_project_review_handler=lambda fact_db_path, project_id, limit=5: {
            "project": {"id": project_id},
            "control": {"health": "on_track"},
        },
        taskforge_inbox_handler=lambda fact_db_path, limit=10: {
            "summary": {"new_count": 2},
            "items": [],
        },
        private_knowledge_base_search_handler=lambda query, **kwargs: {
            "query": query,
            "result_count": 1,
            "results": [{"title": "doc"}],
        },
        world_intelligence_event_detail_handler=lambda db_path, event_id: {
            "status": "not_found",
            "event_id": event_id,
            "event": {},
            "ai_suggestions_state": "empty",
        },
        world_intelligence_unified_search_handler=lambda fact_db_path, runtime_config, query, limit=20: {
            "status": "ok",
            "query": query,
            "events": [],
            "knowledge_objects": [],
            "documents": [],
        },
        knowledge_views_bundle_handler=lambda runtime_config, view_id="", limit=20, **kwargs: {
            "status": "ok",
            "registered_views": [],
            "view": {},
        },
        topic_research_history_handler=lambda fact_db_path, limit=10, run_type="", locale="": {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        topic_research_run_detail_handler=lambda fact_db_path, run_id: {
            "status": "ok",
            "run": {"run_id": run_id},
        },
        topic_research_findings_handler=lambda fact_db_path, run_id="", topic="", locale="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        topic_watchlist_registry_handler=lambda fact_db_path, watchlist_set="default", enabled_only=True, limit=20: {
            "status": "ok",
            "watchlist_set": watchlist_set,
            "count": 0,
            "items": [],
        },
        topic_research_kb_candidates_handler=lambda fact_db_path, run_id="", status="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        monthly_topic_landscape_status_handler=lambda fact_db_path, run_type="", locale="", limit=10: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        preview_taskforge_inbox_batch_apply_handler=lambda runtime_config, limit=20, accept_threshold=85, **kwargs: {
            "status": "ok",
            "lane": "taskforge_inbox_batch",
            "parent_run_id": "run-preview",
            "preview": {"summary": {"candidate_accept_count": 1}},
            "approval_request": {"request_id": "req-1"},
            "approval_verdict": {"verdict": "approved"},
            "execution_lease": {"lease_id": "lease-1"},
        },
        world_intelligence_maintenance_candidates_bundle_handler=lambda fact_db_path, limit=5, **kwargs: {
            "status": "ok",
            "surface": "world_intelligence_maintenance_candidates",
            "write_mode": "read_only",
            "summary": {"duplicate_candidate_count": 1},
            "duplicate_candidates_open": [],
            "governance_suggestions_suggested": [],
            "low_signal_unread_candidates": [],
            "followup_worthy_candidates": [],
            "worker_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "recommended_actions": [],
        },
        knowledge_maintenance_candidates_bundle_handler=lambda runtime_config, limit=5, **kwargs: {
            "status": "ok",
            "surface": "knowledge_maintenance_candidates",
            "write_mode": "read_only",
            "generated_at": "2026-04-28T10:00:00Z",
            "summary": {"candidate_count": 1},
            "candidate_knowledge_objects": [],
            "promotable_candidates": [],
            "hold_candidates": [],
            "reject_candidates": [],
            "processing_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "search_health": {"status": "ok"},
            "wiki_health": {"status": "ok"},
            "index_health": {"status": "ok"},
            "recommended_actions": [],
        },
        preview_world_intelligence_governance_actions_handler=lambda **kwargs: {
            "status": "ok",
            "lane": "world_intelligence_governance",
            "request_id": "gov-smoke-req-1",
            "preview": {"status": "ok", "mode": "preview", "action_count": 1, "summary": {"ready_count": 1}, "items": [{"status": "ready"}]},
            "approval_request": {"request_id": "gov-smoke-req-1", "lane": "world_intelligence_governance"},
            "approval_verdict": {"request_id": "gov-smoke-req-1", "verdict": "approved"},
            "execution_lease": {"request_id": "gov-smoke-req-1", "lease_id": "lease-smoke-1", "lease_status": "active"},
        },
        preview_hotlist_intake_handler=lambda fact_db_path, items: {
            "status": "ok",
            "mode": "preview",
            "summary": {"item_count": len(items), "ready_count": len(items), "blocked_count": 0, "db_write_count": 0},
            "items": [{"status": "ready", "subject": dict(item)} for item in items],
        },
        inspect_hotlist_intake_receipts_handler=lambda fact_db_path, request_id="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        preview_world_intelligence_batch_actions_handler=lambda fact_db_path, actions, actor="", reason="": {
            "status": "ok",
            "mode": "preview",
            "summary": {"action_count": len(actions), "ready_count": len(actions), "blocked_count": 0, "db_write_count": 0},
            "items": [{"status": "ready"} for _ in actions],
        },
        inspect_world_intelligence_batch_action_receipts_handler=lambda fact_db_path, request_id="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        preview_knowledge_governance_decisions_handler=lambda db_path, decisions: {
            "status": "ok",
            "mode": "preview",
            "summary": {"decision_count": len(decisions), "ready_count": len(decisions), "blocked_count": 0},
            "items": [{"status": "ready"} for _ in decisions],
        },
        inspect_knowledge_governance_receipts_handler=lambda db_path, request_id="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
        },
        mail_triage_bundle_handler=lambda runtime_config, source="fixture", fixture_dir="", limit=20, unread_only=True, **kwargs: {
            "status": "ok",
            "surface": "mail_triage",
            "write_mode": "preview_only",
            "summary": {"reply_needed_count": 1},
            "triage_results": [],
            "action_candidates": [],
            "recommended_next_steps": [{"tool_name": "mail_triage_status_bundle"}],
        },
        calendar_time_bundle_handler=lambda runtime_config, target_date="", **kwargs: {
            "status": "ok",
            "surface": "calendar_time",
            "write_mode": "read_only",
            "summary": {"event_count": 2},
            "free_busy": {"busy_count": 1},
            "calendar": {"events": []},
            "time_allocation": {"summary": {"focus_minutes": 25}, "items": []},
            "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle"}],
        },
        lifelog_skill_bundle_handler=lambda runtime_config, target_date="", **kwargs: {
            "status": "ok",
            "surface": "lifelog_skill",
            "write_mode": "read_only",
            "generated_at": "2026-04-10T23:30:00+08:00",
            "target_date": "2026-04-10",
            "summary": {"entry_count": 3},
            "items": [],
            "top_topics": [],
            "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle"}],
        },
    )


def test_run_local_client_smoke_reports_formal_tool_chain(monkeypatch):
    messages = []

    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        client_smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        ),
    )

    result = client_smoke_module.run_local_client_smoke(
        profile="metadata-only",
        emit=messages.append,
    )

    assert result["status"] == "ok"
    assert result["profile"] == "metadata-only"
    assert result["summary"] == {
        "overall_status": "passed",
        "check_status": "passed",
        "gate_status": "passed",
        "failed_tools": [],
    }
    assert result["checks"][0]["summary"]["surface_manifest_contract"] == "control_plane_surface_manifest_v1"
    assert result["checks"][1]["summary"]["surface_manifest_version"] == "v2"
    assert result["checks"][0]["summary"]["compatibility_summary_contract"] == "control_plane_surface_compatibility_summary_v1"
    assert result["checks"][0]["diff_report"] == {
        "check_scope": "about",
        "status": "clean",
        "surface_contract_family": "control_plane_external_client",
        "expected_version": "v2",
        "actual_version": "v2",
        "compatibility_mode": "additive_only",
        "compatibility_level": "none",
        "changed_field_count": 0,
        "changed_fields": [],
    }
    assert result["checks"][1]["diff_report"]["status"] == "clean"
    assert result["operator_summary"] == {
        "profile": "metadata-only",
        "overall_status": "passed",
        "recommended_action": "metadata_gate_passed",
        "gate_status": "passed",
        "health_status": "healthy",
        "failed_tools": [],
        "run_id": None,
        "trace_status": None,
        "stop_reason": None,
        "report_path": None,
    }
    assert [check["tool"] for check in result["checks"]] == [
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
        "hotlist_status_bundle",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_maintenance_candidates_bundle",
        "survival_pack_status_bundle",
        "mail_triage_status_bundle",
        "calendar_time_status_bundle",
        "lifelog_skill_status_bundle",
        "taskforge_dashboard",
        "taskforge_project_review",
        "taskforge_inbox",
        "private_knowledge_base_search",
        "control_plane_operator_gate",
    ]
    assert all(check["ok"] is True for check in result["checks"])
    assert result["checks"][1]["summary"]["has_control_plane_operator_gate"] is True
    primary_checks = {
        check["tool"]: check
        for check in result["checks"]
        if check["tool"] in {
            "command_center_bundle",
            "subsystem_inventory",
            "action_catalog",
            "session_start_bundle",
            "agent_cockpit_operator_brief",
            "agent_cockpit_action_plan_preview",
            "agent_cockpit_permission_explain",
            "hotlist_status_bundle",
            "world_intelligence_frontdoor_bundle",
            "world_intelligence_maintenance_candidates_bundle",
            "knowledge_frontdoor_bundle",
            "knowledge_maintenance_candidates_bundle",
            "control_plane_operator_gate",
            "taskforge_dashboard",
            "taskforge_project_review",
            "taskforge_inbox",
            "private_knowledge_base_search",
        }
    }
    assert primary_checks["command_center_bundle"]["summary"]["contract_name"] == "command_center_bundle_v1"
    assert primary_checks["subsystem_inventory"]["summary"]["contract_name"] == "control_plane_subsystem_registry_v1"
    assert primary_checks["action_catalog"]["summary"]["contract_name"] == "control_plane_action_catalog_v1"
    assert primary_checks["session_start_bundle"]["summary"]["contract_name"] == "control_plane_session_start_bundle_v1"
    assert primary_checks["agent_cockpit_operator_brief"]["summary"]["contract_name"] == "agent_cockpit_operator_brief_v1"
    assert primary_checks["agent_cockpit_action_plan_preview"]["summary"]["contract_name"] == "agent_cockpit_action_plan_preview_v1"
    assert primary_checks["agent_cockpit_permission_explain"]["summary"]["contract_name"] == "agent_cockpit_permission_explain_v1"
    assert primary_checks["hotlist_status_bundle"]["summary"]["contract_name"] == "hotlist_status_bundle_v1"
    assert primary_checks["world_intelligence_frontdoor_bundle"]["summary"]["contract_name"] == "world_intelligence_frontdoor_bundle_v1"
    assert primary_checks["world_intelligence_maintenance_candidates_bundle"]["summary"]["contract_name"] == "world_intelligence_maintenance_candidates_bundle_v1"
    assert primary_checks["knowledge_frontdoor_bundle"]["summary"]["contract_name"] == "knowledge_frontdoor_bundle_v1"
    assert primary_checks["knowledge_maintenance_candidates_bundle"]["summary"]["contract_name"] == "knowledge_maintenance_candidates_bundle_v1"
    assert primary_checks["control_plane_operator_gate"]["summary"]["contract_name"] == "control_plane_operator_gate_v1"
    assert primary_checks["control_plane_operator_gate"]["summary"]["required_fields_present"] is True
    assert primary_checks["taskforge_dashboard"]["summary"]["required_fields_present"] is True
    assert primary_checks["taskforge_project_review"]["summary"]["contract_name"] == "taskforge_project_review_v1"
    assert primary_checks["taskforge_inbox"]["summary"]["contract_name"] == "taskforge_inbox_v1"
    assert primary_checks["private_knowledge_base_search"]["summary"]["contract_name"] == "private_knowledge_base_search_v1"
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert result["primary_contracts"]["session_start_bundle"]["subsystem_inventory"]
    assert "execute_approved_hotlist_intake" not in {
        action.get("tool_name")
        for action in result["primary_contracts"]["session_start_bundle"].get("next_safe_actions", [])
    }
    action_capabilities = {
        capability.get("tool_name"): capability
        for capability in result["primary_contracts"]["action_catalog"].get("capabilities", [])
    }
    assert action_capabilities["execute_approved_hotlist_intake"]["requires_approval"] is True
    assert action_capabilities["execute_approved_hotlist_intake"]["session_bundle_recommendable"] is False
    assert "snapshot_backlog" not in checks_by_tool
    assert "event_cluster_eval_sample" not in checks_by_tool
    assert "incomplete_trace_summary" not in checks_by_tool
    assert "taskforge_task_memory" not in checks_by_tool
    assert "taskforge_task_execution_brief" not in checks_by_tool
    assert messages == [
        "[control-plane-client-smoke] 构造本地控制平面镜像",
        "[control-plane-client-smoke] 调用 control_plane_about",
        "[control-plane-client-smoke] 调用 list_control_plane_tools",
        "[control-plane-client-smoke] 调用 subsystem_inventory",
        "[control-plane-client-smoke] 调用 action_catalog",
        "[control-plane-client-smoke] 调用 session_start_bundle",
        "[control-plane-client-smoke] 调用 agent_cockpit_operator_brief",
        "[control-plane-client-smoke] 调用 agent_cockpit_action_plan_preview",
        "[control-plane-client-smoke] 调用 agent_cockpit_permission_explain",
        "[control-plane-client-smoke] 调用 command_center_bundle",
        "[control-plane-client-smoke] 调用 actuation_status_bundle",
        "[control-plane-client-smoke] 调用 hotlist_status_bundle",
        "[control-plane-client-smoke] 调用 world_intelligence_frontdoor_bundle",
        "[control-plane-client-smoke] 调用 world_intelligence_maintenance_candidates_bundle",
        "[control-plane-client-smoke] 调用 knowledge_frontdoor_bundle",
        "[control-plane-client-smoke] 调用 knowledge_maintenance_candidates_bundle",
        "[control-plane-client-smoke] 调用 survival_pack_status_bundle",
        "[control-plane-client-smoke] 调用 mail_triage_status_bundle",
        "[control-plane-client-smoke] 调用 calendar_time_status_bundle",
        "[control-plane-client-smoke] 调用 lifelog_skill_status_bundle",
        "[control-plane-client-smoke] 调用 taskforge_dashboard",
        "[control-plane-client-smoke] 调用 taskforge_project_review",
        "[control-plane-client-smoke] 调用 taskforge_inbox",
        "[control-plane-client-smoke] 调用 private_knowledge_base_search",
        "[control-plane-client-smoke] 调用 control_plane_operator_gate (profile=metadata-only)",
        "[control-plane-client-smoke] 总结: passed (checks=passed, gate=passed)",
    ]


def test_run_local_client_smoke_asserts_hermes_scoped_bounded_dry_run_pack(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        client_smoke_module,
        "create_control_plane_server",
        lambda *,
        fact_db_path,
        fastmcp_cls=None,
        runtime_config=None,
        principal_id="",
        capability_profile="",
        cockpit_name="",
        session_id="": _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        ),
    )

    result = client_smoke_module.run_local_client_smoke(
        profile="metadata-only",
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="session-hermes-1",
    )

    about_check = {check["tool"]: check for check in result["checks"]}["control_plane_about"]
    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]
    assert about_check["summary"]["default_cockpit_profile"] == "hermes_operator"
    assert about_check["diff_report"]["status"] == "clean"
    assert catalog_check["ok"] is True
    assert catalog_check["summary"]["default_cockpit_profile"] == "hermes_operator"
    assert catalog_check["summary"]["scoped_capability_profile"] == "hermes_operator"
    assert catalog_check["summary"]["required_scoped_tools_present"] is True
    assert set(catalog_check["summary"]["missing_scoped_tools"]) == set()
    assert catalog_check["summary"]["has_preview_taskforge_inbox_batch_apply"] is False
    assert catalog_check["summary"]["forbidden_scoped_tools_present"] is False
    assert [check["tool"] for check in result["checks"]] == [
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
            "private_knowledge_base_search",
            "world_intelligence_event_detail",
            "world_intelligence_unified_search",
            "knowledge_views_bundle",
        "topic_research_history",
        "topic_research_run_detail",
        "topic_research_findings",
        "topic_watchlist_registry",
        "topic_research_kb_candidates",
        "monthly_topic_landscape_status",
        "control_plane_operator_gate",
    ]
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert checks_by_tool["session_start_bundle"]["ok"] is True
    assert result["primary_contracts"]["session_start_bundle"]["profile_permission_summary"]["capability_profile"] == "hermes_operator"
    assert "execute_approved_taskforge_inbox_batch_apply" not in {
        action.get("tool_name")
        for action in result["primary_contracts"]["session_start_bundle"].get("next_safe_actions", [])
    }
    assert checks_by_tool["topic_research_run_detail"]["status"] == "missing_input_contract"
    assert checks_by_tool["topic_research_run_detail"]["ok"] is True
    assert "snapshot_backlog" not in checks_by_tool
    assert "taskforge_task_memory" not in checks_by_tool
    assert "taskforge_inbox" not in checks_by_tool
    assert "preview_taskforge_inbox_batch_apply" not in checks_by_tool
    assert "mail_triage_status_bundle" not in checks_by_tool
    assert "calendar_time_status_bundle" not in checks_by_tool
    assert "lifelog_skill_status_bundle" not in checks_by_tool
    assert "execute_approved_parent_side_effects" not in checks_by_tool
    assert "execute_approved_parent_kb_reconcile" not in checks_by_tool
    assert "execute_approved_taskforge_inbox_batch_apply" not in checks_by_tool
    assert "cancel_parent_write_request" not in checks_by_tool
    assert result["summary"]["overall_status"] == "passed"


def test_run_local_client_smoke_workflow_catalog_includes_v2_maintenance_lanes(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        client_smoke_module,
        "create_control_plane_server",
        lambda *,
        fact_db_path,
        fastmcp_cls=None,
        runtime_config=None,
        principal_id="",
        capability_profile="",
        cockpit_name="",
        session_id="": _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        ),
    )

    result = client_smoke_module.run_local_client_smoke(
        profile="metadata-only",
        principal_id="copilot-bot",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        session_id="session-copilot-1",
    )

    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]

    assert result["summary"]["overall_status"] == "passed"
    assert catalog_check["ok"] is True
    assert catalog_check["summary"]["scoped_capability_profile"] == "workflow_operator"
    assert catalog_check["summary"]["required_scoped_tools_present"] is True
    assert "hotlist_status_bundle" not in set(catalog_check["summary"]["missing_scoped_tools"])
    assert "world_intelligence_frontdoor_bundle" not in set(catalog_check["summary"]["missing_scoped_tools"])
    assert "knowledge_frontdoor_bundle" not in set(catalog_check["summary"]["missing_scoped_tools"])
    assert "preview_hotlist_intake" not in set(catalog_check["summary"]["missing_scoped_tools"])
    assert "inspect_hotlist_intake_receipts" not in set(catalog_check["summary"]["missing_scoped_tools"])
    assert "execute_approved_hotlist_intake" not in set(catalog_check["summary"]["missing_scoped_tools"])
    session_start = result["primary_contracts"]["session_start_bundle"]
    action_catalog = result["primary_contracts"]["action_catalog"]
    assert session_start["profile_permission_summary"]["capability_profile"] == "workflow_operator"
    assert "execute_approved_hotlist_intake" not in {
        action.get("tool_name") for action in session_start.get("next_safe_actions", [])
    }
    capabilities = {item.get("tool_name"): item for item in action_catalog.get("capabilities", [])}
    assert capabilities["preview_hotlist_intake"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_hotlist_intake"]["requires_approval"] is True
    assert capabilities["execute_approved_hotlist_intake"]["session_bundle_recommendable"] is False


def test_run_local_client_smoke_marks_failed_when_remaining_read_contract_drifts(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        original_catalog_tool = server.tools["list_control_plane_tools"]["func"]

        def drifted_tool():
            payload = dict(original_catalog_tool())
            for tool in payload["tools"]:
                if tool.get("name") == "taskforge_daily_review":
                    tool["shared_contract"] = {"contract_name": "unexpected_contract"}
                    tool["operator_surface"] = {
                        "tool_name": "taskforge_daily_review",
                        "tool_access": "read_only",
                        "contract_name": "unexpected_contract",
                    }
            return payload

        server.tools["list_control_plane_tools"]["func"] = drifted_tool
        return server

    monkeypatch.setattr(client_smoke_module, "create_control_plane_server", build_server)

    result = client_smoke_module.run_local_client_smoke(profile="metadata-only")

    assert result["summary"]["overall_status"] == "failed"
    assert "list_control_plane_tools" in result["summary"]["failed_tools"]
    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]
    assert catalog_check["ok"] is False
    assert catalog_check["issues"] == [
        "taskforge_daily_review_catalog_shared_contract_mismatch:unexpected_contract",
        "taskforge_daily_review_catalog_operator_surface_contract_mismatch:unexpected_contract",
    ]


def test_run_local_client_smoke_marks_failed_when_operator_workflow_drifts(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        original_about_tool = server.tools["control_plane_about"]["func"]

        def drifted_about_tool():
            payload = dict(original_about_tool())
            payload["client_contract"] = dict(payload.get("client_contract") or {})
            payload["client_contract"]["operator_workflow_sequence"] = [
                "control_plane_about",
                "list_control_plane_tools",
                "control_plane_operator_gate",
            ]
            return payload

        server.tools["control_plane_about"]["func"] = drifted_about_tool
        return server

    monkeypatch.setattr(client_smoke_module, "create_control_plane_server", build_server)

    result = client_smoke_module.run_local_client_smoke(profile="metadata-only")

    assert result["summary"]["overall_status"] == "failed"
    assert "control_plane_about" in result["summary"]["failed_tools"]
    about_check = {check["tool"]: check for check in result["checks"]}["control_plane_about"]
    assert about_check["issues"] == ["about_operator_workflow_sequence_mismatch"]
    assert about_check["diff_report"] == {
        "check_scope": "about",
        "status": "drifted",
        "surface_contract_family": "control_plane_external_client",
        "expected_version": "v2",
        "actual_version": "v2",
        "compatibility_mode": "additive_only",
        "compatibility_level": "breaking",
        "changed_field_count": 1,
        "changed_fields": [
            {
                "field": "operator_workflow_sequence",
                "field_category": "workflow_contract",
                "compatibility_level": "breaking",
            }
        ],
    }


def test_run_local_client_smoke_marks_failed_when_surface_manifest_drifts(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        original_catalog_tool = server.tools["list_control_plane_tools"]["func"]

        def drifted_tool():
            payload = dict(original_catalog_tool())
            payload["client_contract"] = dict(payload.get("client_contract") or {})
            payload["client_contract"]["surface_manifest"] = {
                "manifest_contract_name": "control_plane_surface_manifest_v0"
            }
            return payload

        server.tools["list_control_plane_tools"]["func"] = drifted_tool
        return server

    monkeypatch.setattr(client_smoke_module, "create_control_plane_server", build_server)

    result = client_smoke_module.run_local_client_smoke(profile="metadata-only")

    assert result["summary"]["overall_status"] == "failed"
    assert "list_control_plane_tools" in result["summary"]["failed_tools"]
    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]
    assert catalog_check["issues"] == ["catalog_surface_manifest_mismatch"]
    assert catalog_check["diff_report"] == {
        "check_scope": "catalog",
        "status": "drifted",
        "surface_contract_family": "control_plane_external_client",
        "expected_version": "v2",
        "actual_version": "",
        "compatibility_mode": "additive_only",
        "compatibility_level": "review_required",
        "changed_field_count": 1,
        "changed_fields": [
            {
                "field": "surface_manifest",
                "field_category": "surface_metadata",
                "compatibility_level": "review_required",
            }
        ],
    }


def test_run_local_client_smoke_surfaces_attention_gate(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )
    monkeypatch.setattr(
        client_smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
            gate_status="attention",
            health_status="alert",
            recommended_action="inspect_daily_health",
        ),
    )

    result = client_smoke_module.run_local_client_smoke(profile="metadata-only")

    assert result["summary"] == {
        "overall_status": "attention",
        "check_status": "passed",
        "gate_status": "attention",
        "failed_tools": [],
    }
    assert result["operator_summary"]["recommended_action"] == "inspect_daily_health"
    assert result["operator_summary"]["health_status"] == "alert"


def test_run_local_client_smoke_accepts_explicit_project_review_probe_id(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        server.tools.pop("taskforge_project_controls", None)
        return server

    monkeypatch.setattr(client_smoke_module, "create_control_plane_server", build_server)

    result = client_smoke_module.run_local_client_smoke(
        profile="metadata-only",
        project_review_probe_id="proj-explicit",
    )

    assert result["summary"]["overall_status"] == "passed"
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert checks_by_tool["taskforge_project_review"]["ok"] is True


def test_run_local_client_smoke_uses_parameterized_missing_input_contracts_without_probe_discovery(monkeypatch):
    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def build_server(*, fact_db_path, fastmcp_cls=None, runtime_config=None):
        server = _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        )
        server.tools.pop("taskforge_project_controls", None)
        return server

    monkeypatch.setattr(client_smoke_module, "create_control_plane_server", build_server)

    result = client_smoke_module.run_local_client_smoke(profile="metadata-only")

    assert result["summary"]["overall_status"] == "passed"
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert checks_by_tool["taskforge_project_review"]["ok"] is True
    assert checks_by_tool["taskforge_project_review"]["status"] == "missing_input_contract"
    assert "taskforge_task_memory" not in checks_by_tool
    assert "taskforge_task_execution_brief" not in checks_by_tool


def test_run_local_client_smoke_marks_failed_when_gate_tool_missing():
    result = client_smoke_module.run_local_client_smoke(
        runtime_config={"state": {"fact_db": "/tmp/fact.db"}},
        server_builder=lambda **kwargs: _FakeServer(
            {
                "control_plane_about": {
                    "func": lambda: {
                        "status": "ok",
                        "stage": "p1-read-mostly",
                        "tool_count": client_smoke_module.EXPECTED_TOOL_COUNT,
                        "fact_db_configured": True,
                    }
                },
                "list_control_plane_tools": {
                    "func": lambda: {
                        "status": "ok",
                        "tool_count": client_smoke_module.EXPECTED_TOOL_COUNT,
                        "risk_levels": client_smoke_module.EXPECTED_RISK_LEVELS,
                        "risk_tiers": client_smoke_module.EXPECTED_RISK_TIERS,
                        "tools": [{"name": "control_plane_operator_gate"}],
                    }
                },
            }
        ),
    )

    assert result["summary"] == {
        "overall_status": "failed",
        "check_status": "failed",
        "gate_status": "unknown",
        "failed_tools": [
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
            "hotlist_status_bundle",
            "world_intelligence_frontdoor_bundle",
            "world_intelligence_maintenance_candidates_bundle",
            "knowledge_frontdoor_bundle",
            "knowledge_maintenance_candidates_bundle",
            "survival_pack_status_bundle",
            "mail_triage_status_bundle",
            "calendar_time_status_bundle",
            "lifelog_skill_status_bundle",
            "taskforge_dashboard",
            "taskforge_project_review",
            "taskforge_inbox",
            "private_knowledge_base_search",
            "control_plane_operator_gate",
        ],
    }
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert checks_by_tool["control_plane_operator_gate"] == {
        "tool": "control_plane_operator_gate",
        "status": "missing_tool",
        "ok": False,
        "summary": {},
        "issues": ["tool_not_registered"],
    }
    assert result["operator_summary"]["recommended_action"] == "inspect_failed_checks"


def test_run_local_client_smoke_can_write_report(monkeypatch, tmp_path):
    fact_db_path = tmp_path / "fact" / "solo_agent.db"
    fact_db_path.parent.mkdir(parents=True)
    fact_db_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        client_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": str(fact_db_path)}},
    )
    monkeypatch.setattr(
        client_smoke_module,
        "create_control_plane_server",
        lambda *, fact_db_path, fastmcp_cls=None, runtime_config=None: _build_smoke_ready_server(
            fact_db_path=fact_db_path,
            fastmcp_cls=fastmcp_cls,
            runtime_config=runtime_config,
        ),
    )

    result = client_smoke_module.run_local_client_smoke(
        profile="metadata-only",
        write_report=True,
        write_freeze_report=True,
        now=lambda: datetime(2026, 4, 3, 16, 45, 46),
    )

    report_path = Path(result["report_path"])
    freeze_report_path = Path(result["contract_freeze_report_path"])
    assert result["contract_name"] == "control_plane_local_client_smoke_report_v1"
    assert report_path.name == "control-plane-client-smoke-metadata-only-20260403-164546.json"
    assert report_path.exists() is True
    report_payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_payload["contract_name"] == "control_plane_local_client_smoke_report_v1"
    assert report_payload["summary"]["overall_status"] == "passed"
    assert freeze_report_path.name == "control-plane-contract-freeze-local-metadata-only-20260403-164546.json"
    assert freeze_report_path.exists() is True
    assert json.loads(freeze_report_path.read_text(encoding="utf-8"))["transport"] == "local"


def test_main_exits_nonzero_when_strict_client_smoke_not_passed(monkeypatch, capsys):
    monkeypatch.setattr(
        client_smoke_module,
        "run_local_client_smoke",
        lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "attention"},
        },
    )
    monkeypatch.setattr(client_smoke_module.sys, "argv", ["solo-agent-control-plane-client-smoke"])

    with pytest.raises(SystemExit, match="1"):
        client_smoke_module.main()

    captured = capsys.readouterr()
    assert json.loads(captured.out)["summary"]["overall_status"] == "attention"


def test_main_allows_attention_when_no_strict(monkeypatch, capsys):
    monkeypatch.setattr(
        client_smoke_module,
        "run_local_client_smoke",
        lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "attention"},
        },
    )
    monkeypatch.setattr(client_smoke_module.sys, "argv", ["solo-agent-control-plane-client-smoke", "--no-strict"])

    client_smoke_module.main()

    captured = capsys.readouterr()
    assert json.loads(captured.out)["summary"]["overall_status"] == "attention"
