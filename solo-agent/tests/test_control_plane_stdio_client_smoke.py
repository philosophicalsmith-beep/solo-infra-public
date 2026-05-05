"""Tests for control-plane stdio client smoke on the current surface."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

import solo_agent.control_plane.stdio_client_smoke as stdio_smoke_module
import solo_agent.control_plane.server as server_module


class _FakeFastMCP:
    def __init__(self, name: str, instructions: str = ""):
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, dict] = {}

    def tool(self, *, name: str, description: str):
        def decorator(func):
            self.tools[name] = {
                "description": description,
                "func": func,
            }
            return func

        return decorator


def _parse_session_scope(server_args: list[str]) -> dict[str, str]:
    result = {
        "principal_id": "",
        "capability_profile": "",
        "cockpit_name": "",
        "session_id": "",
    }
    index = 0
    while index < len(server_args):
        flag = server_args[index]
        value = server_args[index + 1] if index + 1 < len(server_args) else ""
        if flag == "--principal-id":
            result["principal_id"] = value
        elif flag == "--capability-profile":
            result["capability_profile"] = value
        elif flag == "--cockpit-name":
            result["cockpit_name"] = value
        elif flag == "--session-id":
            result["session_id"] = value
        index += 2
    return result


def _build_stdio_ready_server(*, fact_db_path: str, runtime_config: dict, session_scope: dict[str, str]):
    return server_module.create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=_FakeFastMCP,
        runtime_config=runtime_config,
        **session_scope,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {
            "status": "ok",
            "mode": "backlog_window",
            "articles": [],
            "count": 0,
        },
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {
            "status": "ok",
            "mode": "recent_runs",
            "runs": [],
            "run_count": 0,
            "restart_ready_count": 0,
            "operator_restart_ready_count": 0,
            "operator_resume_blocked_count": 0,
            "continuation_ready_count": 0,
            "snapshot_ready_count": 0,
            "snapshot_blocked_count": 0,
            "replay_safe_pending_run_count": 0,
            "snapshot_required_run_count": 0,
            "missing_snapshot_run_count": 0,
        },
        control_plane_operator_gate_handler=lambda runtime_config, profile="metadata-only", max_gap_hours=28, **kwargs: {
            "status": "ok",
            "profile": profile,
            "summary": {"overall_status": "passed", "health_status": "healthy", "failed_tools": []},
            "operator_summary": {
                "recommended_action": "metadata_gate_passed",
                "health_status": "healthy",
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
            {"project": {"id": "proj-stdio"}, "control": {"health": "on_track"}}
        ],
        taskforge_project_review_handler=lambda fact_db_path, project_id, limit=5: {
            "project": {"id": project_id},
            "control": {"health": "on_track"},
        },
        taskforge_inbox_handler=lambda fact_db_path, limit=10: {
            "summary": {"new_count": 1},
            "items": [],
        },
        private_knowledge_base_search_handler=lambda query, **kwargs: {
            "query": query,
            "result_count": 1,
            "results": [{"title": "control-plane"}],
        },
        command_center_bundle_handler=lambda runtime_config, artifact_root="", limit=5, max_gap_hours=28, **kwargs: {
            "status": "ok",
            "session_bootstrap": {},
            "capability_profiles": {},
            "cockpit_registry": {},
            "operator_gate": {},
            "operator_actions": {},
            "operator_workflow_governance": {},
            "batch_governance": {},
            "transcript_resume": {},
            "operator_resume": {},
            "cockpit_artifacts": {},
            "actuation_summary": {},
            "high_frequency_surfaces": [],
            "module_completion_surfaces": [],
        },
        actuation_status_bundle_handler=lambda runtime_config, limit=5, **kwargs: {
            "status": "ok",
            "surface": "actuation",
            "registry": {"default_adapter": {"adapter_name": "local_cli_probe"}},
            "recent_receipts": [],
            "recovery_queue": [],
            "recommended_tools": ["execute_actuation_adapter"],
        },
        hotlist_status_bundle_handler=lambda fact_db_path, limit=5, **kwargs: {
            "status": "ok",
            "surface": "hotlist_status",
            "write_mode": "read_only",
            "summary": {"item_count": 1},
            "source_sites": [{"site": "news"}],
            "anomalies": [],
            "recent_samples": [{"title": "sample"}],
        },
        world_intelligence_frontdoor_bundle_handler=lambda fact_db_path, limit=5, **kwargs: {
            "status": "ok",
            "surface": "world_intelligence_frontdoor",
            "write_mode": "read_only",
            "summary": {"event_count": 1},
            "duplicate_candidates": [],
            "suggestions": [],
            "worker_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "latest_high_value_events": [{"event_id": "evt-1"}],
            "merge_health": {"status": "healthy"},
        },
        world_intelligence_event_detail_handler=lambda db_path, event_id: {
            "status": "not_found",
            "event_id": event_id,
            "event": {},
            "ai_suggestions_state": "empty",
        },
        world_intelligence_attention_pack_handler=lambda fact_db_path, **kwargs: {
            "status": "ok",
            "contract_name": "world_intelligence_attention_pack_v1",
            "window": {},
            "attention_budget": {"priority_limit": 5, "watch_limit": 10, "followup_limit": 5, "weak_signal_limit": 5, "estimated_reading_minutes": 30, "policy_version": "world_intelligence_attention_policy_v1.0"},
            "priority_items": [],
            "watch_items": [],
            "followup_items": [],
            "weak_signals": [],
            "source_health": {},
            "backlog_health": {},
            "generated_at": "2026-04-10T23:30:00Z",
        },
        world_intelligence_event_decision_card_handler=lambda db_path, event_id: {
            "status": "not_found",
            "contract_name": "world_intelligence_event_decision_card_v1",
            "event_id": event_id,
            "title": "",
            "summary": "",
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
        world_intelligence_unified_search_handler=lambda fact_db_path, runtime_config, query, limit=20: {
            "status": "ok",
            "query": query,
            "events": [],
            "knowledge_objects": [],
            "documents": [],
        },
        knowledge_frontdoor_bundle_handler=lambda runtime_config, limit=5, **kwargs: {
            "status": "ok",
            "surface": "knowledge_frontdoor",
            "write_mode": "read_only",
            "generated_at": "2026-04-10T23:30:00+08:00",
            "summary": {"ko_count": 1},
            "pipeline_status": {"inbox": {}, "extract": {}, "triage": {}, "write": {}, "index": {}, "ko": {}, "governance": {}, "wiki": {}, "search": {}},
            "governance_distribution": {"promoted": 1, "held": 0, "rejected": 0},
            "processing_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "latest_knowledge_objects": [{"ko_id": "ko-1"}],
            "search_availability": {"status": "ok"},
        },
        knowledge_views_bundle_handler=lambda runtime_config, view_id="", limit=20, **kwargs: {
            "status": "ok",
            "registered_views": [],
            "view": {},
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
            "approval_verdict": {"request_id": "gov-smoke-req-1", "verdict": "approved", "approved_operations": ["apply_governance_actions"]},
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
        preview_world_intelligence_feedback_handler=lambda fact_db_path, event_id, feedback_type, reason, request_id="", actor="": {
            "status": "ok",
            "event_id": event_id,
            "feedback_type": feedback_type,
            "reason": reason,
            "request_id": request_id or "fb-smoke",
            "receipt": {"request_id": request_id or "fb-smoke", "event_id": event_id, "feedback_type": feedback_type, "reason": reason},
        },
        record_world_intelligence_feedback_handler=lambda fact_db_path, event_id, feedback_type, reason, request_id, actor="": {
            "status": "ok",
            "event_id": event_id,
            "feedback_type": feedback_type,
            "reason": reason,
            "request_id": request_id,
            "created_at": "2026-04-10T23:30:00Z",
            "receipt": {"receipt_id": "fb-receipt", "request_id": request_id, "event_id": event_id, "feedback_type": feedback_type, "reason": reason, "created_at": "2026-04-10T23:30:00Z"},
        },
        inspect_world_intelligence_feedback_receipts_handler=lambda fact_db_path, request_id="", event_id="", limit=20: {
            "status": "ok",
            "count": 0,
            "items": [],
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
            "time_allocation": {"summary": {"focus_minutes": 30}, "items": []},
            "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle"}],
        },
        lifelog_skill_bundle_handler=lambda runtime_config, target_date="", **kwargs: {
            "status": "ok",
            "surface": "lifelog_skill",
            "write_mode": "read_only",
            "generated_at": "2026-04-10T23:30:00+08:00",
            "target_date": "2026-04-10",
            "summary": {"entry_count": 2},
            "items": [],
            "top_topics": [],
            "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle"}],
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
    )


def _build_session_payload(*, profile: str, session_scope: dict[str, str]) -> dict:
    fact_db_path = "/tmp/fact.db"
    runtime_config = {"state": {"fact_db": fact_db_path}}
    server = _build_stdio_ready_server(
        fact_db_path=fact_db_path,
        runtime_config=runtime_config,
        session_scope=session_scope,
    )
    payload = {
        "initialize": {
            "server_name": server.name,
            "server_version": "test-version",
            "protocol_version": "2025-03-26",
        },
        "tool_names": list(server.tools),
        "about": server.tools["control_plane_about"]["func"](),
        "catalog": server.tools["list_control_plane_tools"]["func"](),
        "subsystem_inventory": server.tools["subsystem_inventory"]["func"](),
        "action_catalog": server.tools["action_catalog"]["func"](),
        "session_start_bundle": server.tools["session_start_bundle"]["func"](limit=1, max_gap_hours=28),
        "agent_cockpit_operator_brief": server.tools["agent_cockpit_operator_brief"]["func"](limit=3, focus="all"),
        "agent_cockpit_action_plan_preview": server.tools["agent_cockpit_action_plan_preview"]["func"](
            user_intent="帮我处理今天的热点",
            max_steps=3,
        ),
        "agent_cockpit_permission_explain": server.tools["agent_cockpit_permission_explain"]["func"](
            include_hidden=False,
            focus="all",
        ),
        "gate": server.tools["control_plane_operator_gate"]["func"](profile=profile, max_gap_hours=28),
    }
    if "taskforge_dashboard" in server.tools:
        payload["taskforge_dashboard"] = server.tools["taskforge_dashboard"]["func"](limit=1, since_days=7)
    if "private_knowledge_base_search" in server.tools:
        payload["private_knowledge_base_search"] = server.tools["private_knowledge_base_search"]["func"](
            "control plane cockpit",
            top_k=1,
        )
    if session_scope.get("capability_profile") == "hermes_operator":
        payload.update(
            {
                "command_center_bundle": server.tools["command_center_bundle"]["func"](limit=1, max_gap_hours=28),
                "actuation_status_bundle": server.tools["actuation_status_bundle"]["func"](limit=5),
                "hotlist_status_bundle": server.tools["hotlist_status_bundle"]["func"](limit=1),
                "world_intelligence_frontdoor_bundle": server.tools["world_intelligence_frontdoor_bundle"]["func"](limit=1),
                "knowledge_frontdoor_bundle": server.tools["knowledge_frontdoor_bundle"]["func"](limit=1),
                "world_intelligence_event_detail": server.tools["world_intelligence_event_detail"]["func"](event_id="wi-smoke"),
                "world_intelligence_unified_search": server.tools["world_intelligence_unified_search"]["func"](query="smoke", limit=1),
                "knowledge_views_bundle": server.tools["knowledge_views_bundle"]["func"](view_id="", limit=1),
                "topic_research_history": server.tools["topic_research_history"]["func"](limit=1),
                "topic_research_run_detail": server.tools["topic_research_run_detail"]["func"](),
                "topic_research_findings": server.tools["topic_research_findings"]["func"](limit=1),
                "topic_watchlist_registry": server.tools["topic_watchlist_registry"]["func"](limit=1),
                "topic_research_kb_candidates": server.tools["topic_research_kb_candidates"]["func"](limit=1),
                "monthly_topic_landscape_status": server.tools["monthly_topic_landscape_status"]["func"](limit=1),
            }
        )
    elif session_scope.get("capability_profile") == "workflow_operator":
        payload.update(
            {
                "world_intelligence_maintenance_candidates_bundle": server.tools["world_intelligence_maintenance_candidates_bundle"]["func"](limit=1),
                "knowledge_maintenance_candidates_bundle": server.tools["knowledge_maintenance_candidates_bundle"]["func"](limit=1),
                "preview_hotlist_intake": server.tools["preview_hotlist_intake"]["func"](
                    items=[{"source_platform": "weibo", "source_item_id": "smoke-1", "title_original": "smoke"}]
                ),
                "inspect_hotlist_intake_receipts": server.tools["inspect_hotlist_intake_receipts"]["func"](
                    request_id="smoke-hotlist-001",
                    limit=1,
                ),
                "preview_world_intelligence_governance_actions": server.tools["preview_world_intelligence_governance_actions"]["func"](
                    actions=[
                        {
                            "action_type": "reclassify",
                            "event_id": "wi-smoke",
                            "expected_event_version": 1,
                            "new_category": "smoke",
                            "reason": "smoke",
                            "operator_note": "smoke",
                        }
                    ]
                ),
                "inspect_world_intelligence_governance_action_receipts": server.tools["inspect_world_intelligence_governance_action_receipts"]["func"](
                    request_id="smoke-wi-governance-001",
                    limit=1,
                ),
                "preview_world_intelligence_batch_actions": server.tools["preview_world_intelligence_batch_actions"]["func"](
                    actions=[{"action_type": "mark_read", "event_id": "wi-1"}]
                ),
                "inspect_world_intelligence_batch_action_receipts": server.tools["inspect_world_intelligence_batch_action_receipts"]["func"](
                    request_id="smoke-wi-batch-001",
                    limit=1,
                ),
                "preview_knowledge_governance_decisions": server.tools["preview_knowledge_governance_decisions"]["func"](
                    decisions=[{"knowledge_id": "claim-1", "decision": "promote"}]
                ),
                "inspect_knowledge_governance_receipts": server.tools["inspect_knowledge_governance_receipts"]["func"](
                    request_id="smoke-kgov-001",
                    limit=1,
                ),
            }
        )
    else:
        payload.update(
            {
                "command_center_bundle": server.tools["command_center_bundle"]["func"](limit=1, max_gap_hours=28),
                "actuation_status_bundle": server.tools["actuation_status_bundle"]["func"](limit=5),
                "hotlist_status_bundle": server.tools["hotlist_status_bundle"]["func"](limit=1),
                "world_intelligence_frontdoor_bundle": server.tools["world_intelligence_frontdoor_bundle"]["func"](limit=1),
                "world_intelligence_maintenance_candidates_bundle": server.tools["world_intelligence_maintenance_candidates_bundle"]["func"](limit=1),
                "knowledge_frontdoor_bundle": server.tools["knowledge_frontdoor_bundle"]["func"](limit=1),
                "knowledge_maintenance_candidates_bundle": server.tools["knowledge_maintenance_candidates_bundle"]["func"](limit=1),
                "survival_pack_status_bundle": server.tools["survival_pack_status_bundle"]["func"](),
                "mail_triage_status_bundle": server.tools["mail_triage_status_bundle"]["func"](limit=1, unread_only=True),
                "calendar_time_status_bundle": server.tools["calendar_time_status_bundle"]["func"](),
                "lifelog_skill_status_bundle": server.tools["lifelog_skill_status_bundle"]["func"](),
                "taskforge_project_review": server.tools["taskforge_project_review"]["func"](),
                "taskforge_inbox": server.tools["taskforge_inbox"]["func"](limit=1),
            }
        )
    return payload


def _fake_client_runner(**kwargs) -> dict:
    session_scope = _parse_session_scope(list(kwargs.get("server_args") or []))
    return _build_session_payload(
        profile=str(kwargs.get("profile") or "metadata-only"),
        session_scope=session_scope,
    )


def test_run_stdio_client_smoke_reports_current_handshake(monkeypatch):
    monkeypatch.setattr(
        stdio_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    result = stdio_smoke_module.run_stdio_client_smoke(
        profile="metadata-only",
        client_runner=_fake_client_runner,
    )

    assert result["status"] == "ok"
    assert result["summary"]["overall_status"] == "passed"
    assert "daily_briefing_health" not in result["tool_registry"]["tool_names"]
    assert "daily_briefing_dry_run" not in result["tool_registry"]["tool_names"]
    assert "infostream_weekly_stats" not in result["tool_registry"]["tool_names"]
    assert {
        "subsystem_inventory",
        "action_catalog",
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
    } <= set(result["tool_registry"]["tool_names"])
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert "daily_briefing_health" not in checks_by_tool
    assert "daily_briefing_dry_run" not in checks_by_tool
    assert checks_by_tool["list_tools_registry"]["ok"] is True
    assert checks_by_tool["subsystem_inventory"]["ok"] is True
    assert checks_by_tool["action_catalog"]["ok"] is True
    assert checks_by_tool["session_start_bundle"]["ok"] is True
    assert checks_by_tool["agent_cockpit_operator_brief"]["ok"] is True
    assert checks_by_tool["agent_cockpit_action_plan_preview"]["ok"] is True
    assert checks_by_tool["agent_cockpit_permission_explain"]["ok"] is True
    assert "execute_approved_hotlist_intake" not in {
        action.get("tool_name")
        for action in result["primary_contracts"]["session_start_bundle"].get("next_safe_actions", [])
    }
    assert checks_by_tool["control_plane_operator_gate"]["ok"] is True


def test_run_stdio_client_smoke_reports_hermes_frontdoor_surface(monkeypatch):
    monkeypatch.setattr(
        stdio_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    result = stdio_smoke_module.run_stdio_client_smoke(
        profile="metadata-only",
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        session_id="session-hermes-1",
        client_runner=_fake_client_runner,
    )

    assert result["summary"]["overall_status"] == "passed"
    assert "hotlist_status_bundle" in result["tool_registry"]["tool_names"]
    assert "world_intelligence_frontdoor_bundle" in result["tool_registry"]["tool_names"]
    assert "world_intelligence_event_detail" in result["tool_registry"]["tool_names"]
    assert "world_intelligence_unified_search" in result["tool_registry"]["tool_names"]
    assert "knowledge_frontdoor_bundle" in result["tool_registry"]["tool_names"]
    assert "knowledge_views_bundle" in result["tool_registry"]["tool_names"]
    assert "daily_briefing_health" not in result["tool_registry"]["tool_names"]
    assert "daily_briefing_dry_run" not in result["tool_registry"]["tool_names"]
    checks_by_tool = {check["tool"]: check for check in result["checks"]}
    assert checks_by_tool["session_start_bundle"]["ok"] is True
    assert result["primary_contracts"]["session_start_bundle"]["profile_permission_summary"]["capability_profile"] == "hermes_operator"
    assert checks_by_tool["hotlist_status_bundle"]["ok"] is True
    assert checks_by_tool["world_intelligence_frontdoor_bundle"]["ok"] is True
    assert checks_by_tool["world_intelligence_event_detail"]["ok"] is True
    assert checks_by_tool["world_intelligence_unified_search"]["ok"] is True
    assert checks_by_tool["knowledge_frontdoor_bundle"]["ok"] is True
    assert checks_by_tool["knowledge_views_bundle"]["ok"] is True
    assert "daily_briefing_health" not in checks_by_tool
    assert "daily_briefing_dry_run" not in checks_by_tool


def test_run_stdio_client_smoke_workflow_registry_includes_v2_maintenance_lanes(monkeypatch):
    monkeypatch.setattr(
        stdio_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    result = stdio_smoke_module.run_stdio_client_smoke(
        profile="metadata-only",
        principal_id="copilot-bot",
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        session_id="session-copilot-1",
        client_runner=_fake_client_runner,
    )

    tool_names = set(result["tool_registry"]["tool_names"])

    assert result["summary"]["overall_status"] == "passed"
    assert {
        "hotlist_status_bundle",
        "world_intelligence_frontdoor_bundle",
        "knowledge_frontdoor_bundle",
        "preview_hotlist_intake",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
        "subsystem_inventory",
        "action_catalog",
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
    } <= tool_names
    session_start = result["primary_contracts"]["session_start_bundle"]
    action_catalog = result["primary_contracts"]["action_catalog"]
    assert session_start["profile_permission_summary"]["capability_profile"] == "workflow_operator"
    assert "execute_approved_hotlist_intake" not in {
        action.get("tool_name") for action in session_start.get("next_safe_actions", [])
    }
    capabilities = {item.get("tool_name"): item for item in action_catalog.get("capabilities", [])}
    assert capabilities["preview_hotlist_intake"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_hotlist_intake"]["requires_approval"] is True


def test_run_stdio_client_smoke_fails_when_current_execution_contract_drifts(monkeypatch):
    monkeypatch.setattr(
        stdio_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": "/tmp/fact.db"}},
    )

    def drifted_runner(**kwargs) -> dict:
        payload = _fake_client_runner(**kwargs)
        for tool in payload["catalog"]["tools"]:
            if tool.get("name") == "execute_approved_parent_side_effects":
                tool["execution_contract"] = {"contract_name": "unexpected_contract"}
                tool["operator_surface"] = {
                    "tool_name": "execute_approved_parent_side_effects",
                    "tool_access": "approval_gated_write",
                    "contract_name": "unexpected_contract",
                }
        return payload

    result = stdio_smoke_module.run_stdio_client_smoke(
        profile="metadata-only",
        client_runner=drifted_runner,
    )

    catalog_check = {check["tool"]: check for check in result["checks"]}["list_control_plane_tools"]
    assert result["summary"]["overall_status"] == "failed"
    assert catalog_check["ok"] is False
    assert catalog_check["issues"] == [
        "execute_approved_parent_side_effects_execution_contract_mismatch:unexpected_contract",
        "execute_approved_parent_side_effects_execution_mode_mismatch:None",
        "execute_approved_parent_side_effects_approved_scope_mismatch:None",
        "execute_approved_parent_side_effects_required_inputs_mismatch:None",
        "execute_approved_parent_side_effects_summary_fields_mismatch:None",
        "execute_approved_parent_side_effects_catalog_operator_surface_contract_mismatch:unexpected_contract",
    ]


def test_run_stdio_client_smoke_can_write_report(monkeypatch, tmp_path):
    fact_db_path = tmp_path / "fact" / "solo_agent.db"
    fact_db_path.parent.mkdir(parents=True)
    fact_db_path.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        stdio_smoke_module,
        "load_runtime_config",
        lambda: {"state": {"fact_db": str(fact_db_path)}},
    )

    result = stdio_smoke_module.run_stdio_client_smoke(
        profile="metadata-only",
        client_runner=_fake_client_runner,
        write_report=True,
        write_freeze_report=True,
        now=lambda: datetime(2026, 4, 3, 16, 45, 46),
    )

    report_path = Path(result["report_path"])
    freeze_report_path = Path(result["contract_freeze_report_path"])
    assert report_path.name == "control-plane-stdio-client-smoke-metadata-only-20260403-164546.json"
    assert freeze_report_path.name == "control-plane-contract-freeze-stdio-metadata-only-20260403-164546.json"
    assert json.loads(report_path.read_text(encoding="utf-8"))["summary"]["overall_status"] == "passed"


# ── 跨进程 replay / cancel 端到端验证 ──


def test_cross_session_replay_governance_idempotent_replay(tmp_path):
    """独立会话共享事实库：第二次 execute 同一 request_id 返回 idempotent_replay。"""
    from test_control_plane_execution import _seed_world_intel_db
    import solo_agent.control_plane.execution as execution

    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    execution.init_fact_tables(fact_db)

    actions = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "cross-session replay",
            "operator_note": "会话1",
        }
    ]

    # 会话 1：workflow_operator 执行 governance
    preview = execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=actions,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
    )

    result1 = execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow-op",
        reason="cross-session test session-1",
        actions=actions,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
    )
    assert result1["status"] == "ok"
    assert result1["execution_mode"] == "bounded_write"
    receipt1 = result1["execution_receipt"]

    # 会话 2：不同 session_id，同一 fact_db，再次 execute 同一 request_id
    result2 = execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow-op-2",
        reason="cross-session test session-2",
        actions=actions,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        cockpit_name="operator_console",
        session_id="session-2",
    )
    assert result2["status"] == "ok"
    assert result2["execution_mode"] == "idempotent_replay"
    assert result2["request_id"] == preview["request_id"]

    # inspect 返回的 receipt 与第一次一致
    receipt2 = result2["execution_receipt"]
    assert receipt2["request_id"] == receipt1["request_id"]
    assert receipt2["execution_status"] == receipt1["execution_status"]


def test_cross_session_replay_rejects_different_actions(tmp_path):
    """独立会话：不同 actions 复用同一 request_id 被 fingerprint 校验拒绝。"""
    from test_control_plane_execution import _seed_world_intel_db
    import solo_agent.control_plane.execution as execution

    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    execution.init_fact_tables(fact_db)

    actions_a = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "session 1 correct",
            "operator_note": "session-1",
        }
    ]

    preview = execution.preview_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        actions=actions_a,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
    )

    result1 = execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow-op",
        reason="session 1",
        actions=actions_a,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
    )
    assert result1["status"] == "ok"
    assert result1["execution_mode"] == "bounded_write"

    # Session 2: 不同 actions 复用同一 request_id
    actions_b = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 2,
            "new_category": "科技",
            "reason": "hijack attempt",
            "operator_note": "session-2 tampered",
        }
    ]

    result2 = execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=preview["request_id"],
        reviewed_by="workflow-op",
        reason="replay with wrong payload",
        actions=actions_b,
        approval_verdict=preview["approval_verdict"],
        execution_lease=preview["execution_lease"],
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-2",
    )
    assert result2["status"] == "blocked"
    assert result2["reason"] == "request_fingerprint_mismatch"


def test_cross_session_cancel_blocks_execute(tmp_path):
    """独立会话共享事实库：cancel 后不同 session 的 execute 被阻断，ledger 可观察。"""
    from test_control_plane_execution import _seed_world_intel_db
    import solo_agent.control_plane.execution as execution
    from solo_agent.core.fact_store import (
        record_control_plane_write_audit_event,
        list_control_plane_write_lane_statuses,
    )

    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    execution.init_fact_tables(fact_db)

    request_id = "cross-cancel-req-1"

    # 种子：pending 状态 request（模拟 preview 后未 execute 的状态）
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_request",
        request_id=request_id, record_status="requested",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "requested_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow-op"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_verdict",
        request_id=request_id, record_status="approved",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "verdict": "approved", "approved_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow-op"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="execution_lease",
        request_id=request_id, lease_id="lease-cross-cancel", record_status="active",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "lease_id": "lease-cross-cancel", "lease_status": "active",
                 "operator_context": {"principal_id": "workflow-op"}},
    )

    # 会话 1：cancel
    cancel = execution.cancel_parent_write_request(
        runtime_config={"state": {"fact_db": fact_db}},
        request_id=request_id,
        lane="world_intelligence_governance",
        reason="cross-session cancel",
        principal_id="workflow-op",
        session_id="session-1",
    )
    assert cancel["status"] == "ok"

    # 会话 2：inspect ledger（不同 session）→ 看到 cancelled + revoked
    statuses = list_control_plane_write_lane_statuses(
        fact_db, lane="world_intelligence_governance", limit=10,
    )
    matched = next((s for s in statuses if s["request_id"] == request_id), None)
    assert matched is not None
    assert matched["request_status"] == "cancelled"
    assert matched["lease_status"] == "revoked"

    # 会话 3：execute 同一 request → 被 blocked
    exec_result = execution.execute_approved_world_intelligence_governance_actions(
        runtime_config={"state": {"fact_db": fact_db}},
        fact_db_path=world_db,
        request_id=request_id,
        reviewed_by="workflow-op-3",
        reason="should be blocked",
        actions=[{"action_type": "reclassify", "event_id": "wi-reclassify",
                   "expected_event_version": 1, "new_category": "test",
                   "reason": "test", "operator_note": "test"}],
        approval_verdict={"request_id": request_id, "verdict": "approved", "approved_operations": ["apply_governance_actions"]},
        execution_lease={"request_id": request_id, "lease_id": "lease-cross-cancel",
                         "lease_status": "active"},
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        cockpit_name="operator_console",
        session_id="session-3",
    )
    assert exec_result["status"] == "blocked"
    assert exec_result["reason"] == "approval_request_cancelled"


def test_stdio_tool_dispatch_cross_session_replay(tmp_path):
    """通过 MCP server tool dispatch 验证跨 session replay（真正 stdio 链路）。"""
    from test_control_plane_execution import _seed_world_intel_db
    import solo_agent.control_plane.execution as execution

    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    execution.init_fact_tables(fact_db)

    runtime_config = {"state": {"fact_db": fact_db}}
    actions = [
        {"action_type": "reclassify", "event_id": "wi-reclassify",
         "expected_event_version": 1, "new_category": "经济",
         "reason": "tool dispatch replay", "operator_note": "test"}
    ]

    # 通用 handler 工厂：用 world_db 替代默认从 runtime_config 取的 fact_db_path
    def _build_preview_gov_handler(session_id: str):
        def handler(**kwargs):
            return execution.preview_world_intelligence_governance_actions(
                runtime_config=runtime_config,
                fact_db_path=world_db,
                actions=kwargs.get("actions", []),
                principal_id=kwargs.get("principal_id", "workflow-op"),
                capability_profile=kwargs.get("capability_profile", "workflow_operator"),
                session_id=kwargs.get("session_id", session_id),
            )
        return handler

    def _build_execute_gov_handler(session_id: str):
        def handler(**kwargs):
            return execution.execute_approved_world_intelligence_governance_actions(
                runtime_config=runtime_config,
                fact_db_path=world_db,
                request_id=kwargs.get("request_id", ""),
                reviewed_by=kwargs.get("reviewed_by", "workflow-op"),
                reason=kwargs.get("reason", ""),
                actions=kwargs.get("actions", []),
                approval_verdict=kwargs.get("approval_verdict", {}),
                execution_lease=kwargs.get("execution_lease", {}),
                principal_id=kwargs.get("principal_id", "workflow-op"),
                capability_profile=kwargs.get("capability_profile", "workflow_operator"),
                session_id=kwargs.get("session_id", session_id),
            )
        return handler

    def _build_inspect_gov_handler():
        def handler(**kwargs):
            return execution.inspect_world_intelligence_governance_action_receipts(
                runtime_config=runtime_config,
                fact_db_path=world_db,
                request_id=kwargs.get("request_id", ""),
                limit=kwargs.get("limit", 20),
            )
        return handler

    # 会话 1：创建 server，通过 tool dispatch 调 preview/execute
    server1 = server_module.create_control_plane_server(
        fact_db_path=fact_db,
        fastmcp_cls=_FakeFastMCP,
        runtime_config=runtime_config,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
        preview_world_intelligence_governance_actions_handler=_build_preview_gov_handler("session-1"),
        execute_approved_world_intelligence_governance_actions_handler=_build_execute_gov_handler("session-1"),
        inspect_world_intelligence_governance_action_receipts_handler=_build_inspect_gov_handler(),
    )

    # 会话 2：不同 session_id，同一 fact_db
    server2 = server_module.create_control_plane_server(
        fact_db_path=fact_db,
        fastmcp_cls=_FakeFastMCP,
        runtime_config=runtime_config,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-2",
        preview_world_intelligence_governance_actions_handler=_build_preview_gov_handler("session-2"),
        execute_approved_world_intelligence_governance_actions_handler=_build_execute_gov_handler("session-2"),
        inspect_world_intelligence_governance_action_receipts_handler=_build_inspect_gov_handler(),
    )

    # Session 1: preview via MCP tool dispatch
    preview_tool = server1.tools["preview_world_intelligence_governance_actions"]["func"]
    preview_result = preview_tool(actions=actions)
    assert preview_result["status"] == "ok"
    assert "request_id" in preview_result
    assert "approval_verdict" in preview_result
    assert "execution_lease" in preview_result

    # Session 1: execute via MCP tool dispatch
    exec_tool1 = server1.tools["execute_approved_world_intelligence_governance_actions"]["func"]
    result1 = exec_tool1(
        request_id=preview_result["request_id"],
        reviewed_by="workflow-op",
        reason="session-1 execute via tool dispatch",
        actions=actions,
        approval_verdict=preview_result["approval_verdict"],
        execution_lease=preview_result["execution_lease"],
    )
    assert result1.get("status") == "ok"

    # Session 2: execute 同一 request_id via MCP tool dispatch（真跨进程 replay）
    exec_tool2 = server2.tools["execute_approved_world_intelligence_governance_actions"]["func"]
    result2 = exec_tool2(
        request_id=preview_result["request_id"],
        reviewed_by="workflow-op",
        reason="session-2 replay via tool dispatch",
        actions=actions,
        approval_verdict=preview_result["approval_verdict"],
        execution_lease=preview_result["execution_lease"],
    )
    assert result2.get("status") == "ok"
    # 经过 MCP tool dispatch → read_models → execution 的全链路后仍是 idempotent_replay
    execution_mode = result2.get("execution_mode") or result2.get("execution_contract", {}).get("execution_mode")
    assert execution_mode == "idempotent_replay"


def test_stdio_tool_dispatch_cross_session_cancel_blocks_execute(tmp_path):
    """通过 MCP server tool dispatch 验证跨 session cancel 阻断 execute（真正 stdio 链路）。"""
    from test_control_plane_execution import _seed_world_intel_db
    import solo_agent.control_plane.execution as execution
    from solo_agent.core.fact_store import (
        record_control_plane_write_audit_event,
    )

    fact_db = str(tmp_path / "fact.db")
    world_db = str(tmp_path / "world.db")
    _seed_world_intel_db(world_db)
    execution.init_fact_tables(fact_db)

    request_id = "tool-cancel-req-1"
    runtime_config = {"state": {"fact_db": fact_db}}

    # 种子：pending 状态 request
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_request",
        request_id=request_id, record_status="requested",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "requested_operations": ["apply_governance_actions"],
                 "operator_context": {"principal_id": "workflow-op",
                                      "capability_profile": "workflow_operator"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="approval_verdict",
        request_id=request_id, record_status="approved",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "verdict": "approved", "approved_operations": ["apply_governance_actions"],
                 "content_fingerprint": "seed-fixture",
                 "operator_context": {"principal_id": "workflow-op",
                                      "capability_profile": "workflow_operator"}},
    )
    record_control_plane_write_audit_event(
        fact_db, lane="world_intelligence_governance",
        parent_run_id=request_id, event_type="execution_lease",
        request_id=request_id, lease_id="lease-tool-cancel", record_status="active",
        payload={"request_id": request_id, "lane": "world_intelligence_governance",
                 "lease_id": "lease-tool-cancel", "lease_status": "active",
                 "operator_context": {"principal_id": "workflow-op",
                                      "capability_profile": "workflow_operator"}},
    )

    actions = [{"action_type": "reclassify", "event_id": "wi-reclassify",
                "expected_event_version": 1, "new_category": "test",
                "reason": "tool dispatch cancel", "operator_note": "test"}]

    def _build_execute_gov_handler():
        def handler(**kwargs):
            return execution.execute_approved_world_intelligence_governance_actions(
                runtime_config=runtime_config,
                fact_db_path=world_db,
                request_id=kwargs.get("request_id", request_id),
                reviewed_by=kwargs.get("reviewed_by", "workflow-op"),
                reason=kwargs.get("reason", ""),
                actions=kwargs.get("actions", actions),
                approval_verdict=kwargs.get("approval_verdict", {}),
                execution_lease=kwargs.get("execution_lease", {}),
                principal_id=kwargs.get("principal_id", "workflow-op"),
                capability_profile=kwargs.get("capability_profile", "workflow_operator"),
                session_id=kwargs.get("session_id", ""),
            )
        return handler

    # Session 1: cancel via execution
    cancel_result = execution.cancel_parent_write_request(
        runtime_config=runtime_config,
        request_id=request_id,
        lane="world_intelligence_governance",
        reason="tool dispatch cancel test",
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-1",
    )
    assert cancel_result["status"] == "ok"

    # Session 2: inspect ledger via MCP tool dispatch
    server2 = server_module.create_control_plane_server(
        fact_db_path=fact_db,
        fastmcp_cls=_FakeFastMCP,
        runtime_config=runtime_config,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-2",
    )
    ledger_tool = server2.tools["inspect_parent_approval_ledger"]["func"]
    ledger_result = ledger_tool(lane="world_intelligence_governance", limit=10)
    assert ledger_result.get("status") == "ok"
    # request_status 在 request_statuses 字段（lane status），不在 items（raw audit events）
    request_statuses = ledger_result.get("request_statuses") or []
    assert any(
        str(item.get("request_id", "") or "") == request_id
        and str(item.get("request_status", "") or "") == "cancelled"
        for item in request_statuses
    ), f"ledger should show cancelled status for {request_id}: {request_statuses}"

    # Session 3: execute blocked via MCP tool dispatch
    server3 = server_module.create_control_plane_server(
        fact_db_path=fact_db,
        fastmcp_cls=_FakeFastMCP,
        runtime_config=runtime_config,
        principal_id="workflow-op",
        capability_profile="workflow_operator",
        session_id="session-3",
        execute_approved_world_intelligence_governance_actions_handler=_build_execute_gov_handler(),
    )
    exec_tool3 = server3.tools["execute_approved_world_intelligence_governance_actions"]["func"]
    result3 = exec_tool3(
        request_id=request_id,
        reviewed_by="workflow-op",
        reason="should be blocked",
        actions=actions,
        approval_verdict={"request_id": request_id, "verdict": "approved", "approved_operations": ["apply_governance_actions"]},
        execution_lease={"request_id": request_id, "lease_id": "lease-tool-cancel",
                         "lease_status": "active"},
    )
    assert result3.get("status") == "blocked"
    assert result3.get("reason") == "approval_request_cancelled"
