"""走真实 MCP stdio 会话的 control-plane client smoke。"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys

from solo_agent.control_plane.client_smoke import (
    EXPECTED_TOOL_COUNT,
    LOCAL_CLIENT_SMOKE_REPORT_CONTRACT_NAME,
    PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS,
    _build_scoped_tool_contract_expectations,
    _build_operator_summary,
    _write_external_client_contract_freeze_report,
    build_external_client_contract_freeze_payload,
    _evaluate_about_check,
    _evaluate_catalog_check,
    _evaluate_gate_check,
    _evaluate_primary_contract_check,
)
from solo_agent.control_plane.session_scope import (
    add_session_scope_arguments,
    build_server_cli_args,
    resolve_session_scope_args,
)
from solo_agent.control_plane.execute_retry_policy import build_execute_retry_safety_policy_payload
from solo_agent.core.config import load_runtime_config


def run_stdio_client_smoke(
    *,
    runtime_config: dict | None = None,
    profile: str | None = None,
    max_gap_hours: int = 28,
    project_review_probe_id: str | None = None,
    write_report: bool = False,
    write_freeze_report: bool = False,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    server_command: str | None = None,
    client_runner=None,
    emit=None,
    now=None,
) -> dict:
    """通过真实 MCP stdio 会话执行一轮 client smoke。"""
    log = emit or (lambda _message: None)
    config = runtime_config or load_runtime_config()
    fact_db_path = str(((config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法执行 control-plane stdio client smoke")

    normalized_profile = _normalize_profile(profile)
    normalized_max_gap_hours = _normalize_positive_int(max_gap_hours, default=28)
    resolved_server_command = str(server_command or _detect_server_command())
    working_directory = str(Path.cwd())
    now_fn = now or datetime.now
    runner = client_runner or _run_stdio_client_session

    log("[control-plane-stdio-client-smoke] 启动真实 MCP stdio client")
    session_payload = runner(
        server_command=resolved_server_command,
        server_args=build_server_cli_args(
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        ),
        working_directory=working_directory,
        profile=normalized_profile,
        max_gap_hours=normalized_max_gap_hours,
        project_review_probe_id=str(project_review_probe_id or "").strip() or None,
    )

    initialize_payload = dict(session_payload.get("initialize") or {})
    tool_names = list(session_payload.get("tool_names") or [])
    about_payload = dict(session_payload.get("about") or {}) if session_payload.get("about") is not None else None
    catalog_payload = dict(session_payload.get("catalog") or {}) if session_payload.get("catalog") is not None else None
    snapshot_backlog_payload = dict(session_payload.get("snapshot_backlog") or {}) if session_payload.get("snapshot_backlog") is not None else None
    incomplete_trace_summary_payload = dict(session_payload.get("incomplete_trace_summary") or {}) if session_payload.get("incomplete_trace_summary") is not None else None
    taskforge_dashboard_payload = dict(session_payload.get("taskforge_dashboard") or {}) if session_payload.get("taskforge_dashboard") is not None else None
    taskforge_project_review_payload = dict(session_payload.get("taskforge_project_review") or {}) if session_payload.get("taskforge_project_review") is not None else None
    taskforge_task_memory_payload = dict(session_payload.get("taskforge_task_memory") or {}) if session_payload.get("taskforge_task_memory") is not None else None
    taskforge_task_execution_brief_payload = dict(session_payload.get("taskforge_task_execution_brief") or {}) if session_payload.get("taskforge_task_execution_brief") is not None else None
    taskforge_inbox_payload = dict(session_payload.get("taskforge_inbox") or {}) if session_payload.get("taskforge_inbox") is not None else None
    private_knowledge_base_search_payload = dict(session_payload.get("private_knowledge_base_search") or {}) if session_payload.get("private_knowledge_base_search") is not None else None
    command_center_bundle_payload = dict(session_payload.get("command_center_bundle") or {}) if session_payload.get("command_center_bundle") is not None else None
    actuation_status_bundle_payload = dict(session_payload.get("actuation_status_bundle") or {}) if session_payload.get("actuation_status_bundle") is not None else None
    hotlist_status_bundle_payload = dict(session_payload.get("hotlist_status_bundle") or {}) if session_payload.get("hotlist_status_bundle") is not None else None
    world_intelligence_frontdoor_bundle_payload = dict(session_payload.get("world_intelligence_frontdoor_bundle") or {}) if session_payload.get("world_intelligence_frontdoor_bundle") is not None else None
    world_intelligence_event_detail_payload = dict(session_payload.get("world_intelligence_event_detail") or {}) if session_payload.get("world_intelligence_event_detail") is not None else None
    world_intelligence_unified_search_payload = dict(session_payload.get("world_intelligence_unified_search") or {}) if session_payload.get("world_intelligence_unified_search") is not None else None
    knowledge_frontdoor_bundle_payload = dict(session_payload.get("knowledge_frontdoor_bundle") or {}) if session_payload.get("knowledge_frontdoor_bundle") is not None else None
    knowledge_views_bundle_payload = dict(session_payload.get("knowledge_views_bundle") or {}) if session_payload.get("knowledge_views_bundle") is not None else None
    survival_pack_status_bundle_payload = dict(session_payload.get("survival_pack_status_bundle") or {}) if session_payload.get("survival_pack_status_bundle") is not None else None
    mail_triage_status_bundle_payload = dict(session_payload.get("mail_triage_status_bundle") or {}) if session_payload.get("mail_triage_status_bundle") is not None else None
    calendar_time_status_bundle_payload = dict(session_payload.get("calendar_time_status_bundle") or {}) if session_payload.get("calendar_time_status_bundle") is not None else None
    lifelog_skill_status_bundle_payload = dict(session_payload.get("lifelog_skill_status_bundle") or {}) if session_payload.get("lifelog_skill_status_bundle") is not None else None
    preview_taskforge_inbox_batch_apply_payload = dict(session_payload.get("preview_taskforge_inbox_batch_apply") or {}) if session_payload.get("preview_taskforge_inbox_batch_apply") is not None else None
    world_intelligence_maintenance_candidates_bundle_payload = dict(session_payload.get("world_intelligence_maintenance_candidates_bundle") or {}) if session_payload.get("world_intelligence_maintenance_candidates_bundle") is not None else None
    knowledge_maintenance_candidates_bundle_payload = dict(session_payload.get("knowledge_maintenance_candidates_bundle") or {}) if session_payload.get("knowledge_maintenance_candidates_bundle") is not None else None
    preview_hotlist_intake_payload = dict(session_payload.get("preview_hotlist_intake") or {}) if session_payload.get("preview_hotlist_intake") is not None else None
    inspect_hotlist_intake_receipts_payload = dict(session_payload.get("inspect_hotlist_intake_receipts") or {}) if session_payload.get("inspect_hotlist_intake_receipts") is not None else None
    preview_world_intelligence_governance_actions_payload = dict(session_payload.get("preview_world_intelligence_governance_actions") or {}) if session_payload.get("preview_world_intelligence_governance_actions") is not None else None
    inspect_world_intelligence_governance_action_receipts_payload = dict(session_payload.get("inspect_world_intelligence_governance_action_receipts") or {}) if session_payload.get("inspect_world_intelligence_governance_action_receipts") is not None else None
    preview_world_intelligence_batch_actions_payload = dict(session_payload.get("preview_world_intelligence_batch_actions") or {}) if session_payload.get("preview_world_intelligence_batch_actions") is not None else None
    inspect_world_intelligence_batch_action_receipts_payload = dict(session_payload.get("inspect_world_intelligence_batch_action_receipts") or {}) if session_payload.get("inspect_world_intelligence_batch_action_receipts") is not None else None
    preview_knowledge_governance_decisions_payload = dict(session_payload.get("preview_knowledge_governance_decisions") or {}) if session_payload.get("preview_knowledge_governance_decisions") is not None else None
    inspect_knowledge_governance_receipts_payload = dict(session_payload.get("inspect_knowledge_governance_receipts") or {}) if session_payload.get("inspect_knowledge_governance_receipts") is not None else None
    topic_research_history_payload = dict(session_payload.get("topic_research_history") or {}) if session_payload.get("topic_research_history") is not None else None
    topic_research_run_detail_payload = dict(session_payload.get("topic_research_run_detail") or {}) if session_payload.get("topic_research_run_detail") is not None else None
    topic_research_findings_payload = dict(session_payload.get("topic_research_findings") or {}) if session_payload.get("topic_research_findings") is not None else None
    topic_watchlist_registry_payload = dict(session_payload.get("topic_watchlist_registry") or {}) if session_payload.get("topic_watchlist_registry") is not None else None
    topic_research_kb_candidates_payload = dict(session_payload.get("topic_research_kb_candidates") or {}) if session_payload.get("topic_research_kb_candidates") is not None else None
    monthly_topic_landscape_status_payload = dict(session_payload.get("monthly_topic_landscape_status") or {}) if session_payload.get("monthly_topic_landscape_status") is not None else None
    subsystem_inventory_payload = dict(session_payload.get("subsystem_inventory") or {}) if session_payload.get("subsystem_inventory") is not None else None
    action_catalog_payload = dict(session_payload.get("action_catalog") or {}) if session_payload.get("action_catalog") is not None else None
    session_start_bundle_payload = dict(session_payload.get("session_start_bundle") or {}) if session_payload.get("session_start_bundle") is not None else None
    agent_cockpit_operator_brief_payload = dict(session_payload.get("agent_cockpit_operator_brief") or {}) if session_payload.get("agent_cockpit_operator_brief") is not None else None
    agent_cockpit_action_plan_preview_payload = dict(session_payload.get("agent_cockpit_action_plan_preview") or {}) if session_payload.get("agent_cockpit_action_plan_preview") is not None else None
    agent_cockpit_permission_explain_payload = dict(session_payload.get("agent_cockpit_permission_explain") or {}) if session_payload.get("agent_cockpit_permission_explain") is not None else None
    gate_payload = dict(session_payload.get("gate") or {}) if session_payload.get("gate") is not None else None

    log("[control-plane-stdio-client-smoke] 调用 control_plane_about")
    about_check = _evaluate_tool_payload_check(about_payload, missing_issue="tool_not_returned", evaluator=_evaluate_about_check, tool_name="control_plane_about")
    log("[control-plane-stdio-client-smoke] 调用 list_control_plane_tools")
    catalog_check = _evaluate_tool_payload_check(catalog_payload, missing_issue="tool_not_returned", evaluator=_evaluate_catalog_check, tool_name="list_control_plane_tools")
    active_session = dict((catalog_payload or {}).get("active_session") or (about_payload or {}).get("active_session") or {})
    scoped_capability_profile = str(((active_session.get("principal") or {}).get("capability_profile", "") or "")).strip()
    is_hermes_scoped = scoped_capability_profile == "hermes_operator"
    is_workflow_scoped = scoped_capability_profile == "workflow_operator"

    log("[control-plane-stdio-client-smoke] 完成 initialize 握手")
    initialize_check = _evaluate_initialize_check(initialize_payload)
    log("[control-plane-stdio-client-smoke] 完成 list_tools 注册表读取")
    registry_check = _evaluate_tool_registry_check(tool_names, scoped_capability_profile=scoped_capability_profile)

    log("[control-plane-stdio-client-smoke] 调用 subsystem_inventory")
    subsystem_inventory_check = _evaluate_tool_payload_check(
        subsystem_inventory_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="subsystem_inventory",
            contract_name="control_plane_subsystem_registry_v1",
            required_fields=["status", "contract_name", "subsystems", "summary"],
        ),
        tool_name="subsystem_inventory",
    )
    log("[control-plane-stdio-client-smoke] 调用 action_catalog")
    action_catalog_check = _evaluate_tool_payload_check(
        action_catalog_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="action_catalog",
            contract_name="control_plane_action_catalog_v1",
            required_fields=["status", "contract_name", "capabilities", "summary", "next_safe_actions"],
        ),
        tool_name="action_catalog",
    )
    log("[control-plane-stdio-client-smoke] 调用 session_start_bundle")
    session_start_bundle_check = _evaluate_tool_payload_check(
        session_start_bundle_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="session_start_bundle",
            contract_name="control_plane_session_start_bundle_v1",
            required_fields=[
                "status",
                "contract_name",
                "session_bootstrap",
                "subsystem_inventory",
                "action_catalog_summary",
                "profile_permission_summary",
                "next_safe_actions",
            ],
        ),
        tool_name="session_start_bundle",
    )
    log("[control-plane-stdio-client-smoke] 调用 agent_cockpit_operator_brief")
    agent_cockpit_operator_brief_check = _evaluate_tool_payload_check(
        agent_cockpit_operator_brief_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_operator_brief",
            contract_name="agent_cockpit_operator_brief_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_operator_brief"]["required_fields"],
        ),
        tool_name="agent_cockpit_operator_brief",
    )
    log("[control-plane-stdio-client-smoke] 调用 agent_cockpit_action_plan_preview")
    agent_cockpit_action_plan_preview_check = _evaluate_tool_payload_check(
        agent_cockpit_action_plan_preview_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_action_plan_preview",
            contract_name="agent_cockpit_action_plan_preview_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_action_plan_preview"]["required_fields"],
        ),
        tool_name="agent_cockpit_action_plan_preview",
    )
    log("[control-plane-stdio-client-smoke] 调用 agent_cockpit_permission_explain")
    agent_cockpit_permission_explain_check = _evaluate_tool_payload_check(
        agent_cockpit_permission_explain_payload,
        missing_issue="tool_not_returned",
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_permission_explain",
            contract_name="agent_cockpit_permission_explain_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_permission_explain"]["required_fields"],
        ),
        tool_name="agent_cockpit_permission_explain",
    )

    taskforge_project_review_check = None
    taskforge_inbox_check = None
    topic_research_history_check = None
    topic_research_run_detail_check = None
    topic_research_findings_check = None
    topic_watchlist_registry_check = None
    topic_research_kb_candidates_check = None
    monthly_topic_landscape_status_check = None
    command_center_bundle_check = None
    actuation_status_bundle_check = None
    hotlist_status_bundle_check = None
    world_intelligence_frontdoor_bundle_check = None
    world_intelligence_event_detail_check = None
    world_intelligence_unified_search_check = None
    knowledge_frontdoor_bundle_check = None
    knowledge_views_bundle_check = None
    survival_pack_status_bundle_check = None
    mail_triage_status_bundle_check = None
    calendar_time_status_bundle_check = None
    lifelog_skill_status_bundle_check = None
    world_intelligence_maintenance_candidates_bundle_check = None
    knowledge_maintenance_candidates_bundle_check = None
    preview_hotlist_intake_check = None
    inspect_hotlist_intake_receipts_check = None
    preview_world_intelligence_governance_actions_check = None
    inspect_world_intelligence_governance_action_receipts_check = None
    preview_world_intelligence_batch_actions_check = None
    inspect_world_intelligence_batch_action_receipts_check = None
    preview_knowledge_governance_decisions_check = None
    inspect_knowledge_governance_receipts_check = None

    if is_hermes_scoped:
        log("[control-plane-stdio-client-smoke] 调用 command_center_bundle")
        command_center_bundle_check = _evaluate_tool_payload_check(
            command_center_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="command_center_bundle",
                contract_name="command_center_bundle_v1",
                required_fields=[
                    "status",
                    "session_bootstrap",
                    "capability_profiles",
                    "cockpit_registry",
                    "operator_gate",
                    "operator_actions",
                    "batch_governance",
                    "transcript_resume",
                    "operator_resume",
                    "cockpit_artifacts",
                    "actuation_summary",
                    "high_frequency_surfaces",
                    "module_completion_surfaces",
                ],
            ),
            tool_name="command_center_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 actuation_status_bundle")
        actuation_status_bundle_check = _evaluate_tool_payload_check(
            actuation_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="actuation_status_bundle",
                contract_name="actuation_status_bundle_v1",
                required_fields=[
                    "status",
                    "registry",
                    "recent_receipts",
                    "recovery_queue",
                    "recommended_tools",
                ],
            ),
            tool_name="actuation_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 hotlist_status_bundle")
        hotlist_status_bundle_check = _evaluate_tool_payload_check(
            hotlist_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="hotlist_status_bundle",
                contract_name="hotlist_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "source_sites", "anomalies", "recent_samples"],
            ),
            tool_name="hotlist_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_frontdoor_bundle")
        world_intelligence_frontdoor_bundle_check = _evaluate_tool_payload_check(
            world_intelligence_frontdoor_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_frontdoor_bundle",
                contract_name="world_intelligence_frontdoor_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "summary",
                    "duplicate_candidates",
                    "suggestions",
                    "worker_backlog",
                    "latest_high_value_events",
                    "merge_health",
                ],
            ),
            tool_name="world_intelligence_frontdoor_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 knowledge_frontdoor_bundle")
        knowledge_frontdoor_bundle_check = _evaluate_tool_payload_check(
            knowledge_frontdoor_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_frontdoor_bundle",
                contract_name="knowledge_frontdoor_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "generated_at",
                    "pipeline_status",
                    "governance_distribution",
                    "processing_backlog",
                    "latest_knowledge_objects",
                    "search_availability",
                ],
            ),
            tool_name="knowledge_frontdoor_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_event_detail")
        world_intelligence_event_detail_check = _evaluate_tool_payload_check(
            world_intelligence_event_detail_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_event_detail",
                contract_name="world_intelligence_event_detail_v1",
                required_fields=["status", "event_id", "event", "ai_suggestions_state"],
            ),
            tool_name="world_intelligence_event_detail",
        )
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_unified_search")
        world_intelligence_unified_search_check = _evaluate_tool_payload_check(
            world_intelligence_unified_search_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_unified_search",
                contract_name="world_intelligence_unified_search_v1",
                required_fields=["status", "query", "events", "knowledge_objects", "documents"],
            ),
            tool_name="world_intelligence_unified_search",
        )
        log("[control-plane-stdio-client-smoke] 调用 knowledge_views_bundle")
        knowledge_views_bundle_check = _evaluate_tool_payload_check(
            knowledge_views_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_views_bundle",
                contract_name="knowledge_views_bundle_v1",
                required_fields=["status", "registered_views"],
            ),
            tool_name="knowledge_views_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 mail_triage_status_bundle")
        mail_triage_status_bundle_check = _evaluate_tool_payload_check(
            mail_triage_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="mail_triage_status_bundle",
                contract_name="mail_triage_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "triage_results", "action_candidates", "recommended_next_steps"],
                expected_tool_access="preview_only",
            ),
            tool_name="mail_triage_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 calendar_time_status_bundle")
        calendar_time_status_bundle_check = _evaluate_tool_payload_check(
            calendar_time_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="calendar_time_status_bundle",
                contract_name="calendar_time_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "free_busy", "calendar", "time_allocation", "recommended_next_steps"],
            ),
            tool_name="calendar_time_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 lifelog_skill_status_bundle")
        lifelog_skill_status_bundle_check = _evaluate_tool_payload_check(
            lifelog_skill_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="lifelog_skill_status_bundle",
                contract_name="lifelog_skill_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "target_date", "summary", "items", "top_topics", "recommended_next_steps"],
            ),
            tool_name="lifelog_skill_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 preview_taskforge_inbox_batch_apply")
        _evaluate_tool_payload_check(
            preview_taskforge_inbox_batch_apply_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_taskforge_inbox_batch_apply",
                contract_name="taskforge_inbox_batch_apply_approval_bundle_v1",
                required_fields=["status", "lane", "parent_run_id", "preview", "approval_request", "approval_verdict", "execution_lease"],
                expected_tool_access="approval_request",
            ),
            tool_name="preview_taskforge_inbox_batch_apply",
        )
        log("[control-plane-stdio-client-smoke] 调用 topic_research_history")
        topic_research_history_check = _evaluate_tool_payload_check(
            topic_research_history_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="topic_research_history", contract_name="topic_research_history_v1", required_fields=["status", "count", "items"]),
            tool_name="topic_research_history",
        )
        log("[control-plane-stdio-client-smoke] 调用 topic_research_run_detail")
        topic_research_run_detail_check = _evaluate_tool_payload_check(
            topic_research_run_detail_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_research_run_detail",
                contract_name="topic_research_run_detail_v1",
                required_fields=["status", "run"],
                required_inputs=["run_id"],
                missing_input_failure={"status": "missing_input", "reason": "run_id_required"},
                allow_missing_input=True,
            ),
            tool_name="topic_research_run_detail",
        )
        log("[control-plane-stdio-client-smoke] 调用 topic_research_findings")
        topic_research_findings_check = _evaluate_tool_payload_check(
            topic_research_findings_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="topic_research_findings", contract_name="topic_research_findings_v1", required_fields=["status", "count", "items"]),
            tool_name="topic_research_findings",
        )
        log("[control-plane-stdio-client-smoke] 调用 topic_watchlist_registry")
        topic_watchlist_registry_check = _evaluate_tool_payload_check(
            topic_watchlist_registry_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="topic_watchlist_registry", contract_name="topic_watchlist_registry_v1", required_fields=["status", "watchlist_set", "count", "items"]),
            tool_name="topic_watchlist_registry",
        )
        log("[control-plane-stdio-client-smoke] 调用 topic_research_kb_candidates")
        topic_research_kb_candidates_check = _evaluate_tool_payload_check(
            topic_research_kb_candidates_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="topic_research_kb_candidates", contract_name="topic_research_kb_candidates_v1", required_fields=["status", "count", "items"]),
            tool_name="topic_research_kb_candidates",
        )
        log("[control-plane-stdio-client-smoke] 调用 monthly_topic_landscape_status")
        monthly_topic_landscape_status_check = _evaluate_tool_payload_check(
            monthly_topic_landscape_status_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="monthly_topic_landscape_status", contract_name="monthly_topic_landscape_status_v1", required_fields=["status", "count", "items"]),
            tool_name="monthly_topic_landscape_status",
        )
    elif is_workflow_scoped:
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_maintenance_candidates_bundle")
        world_intelligence_maintenance_candidates_bundle_check = _evaluate_tool_payload_check(
            world_intelligence_maintenance_candidates_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_maintenance_candidates_bundle",
                contract_name="world_intelligence_maintenance_candidates_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "duplicate_candidates_open", "governance_suggestions_suggested", "low_signal_unread_candidates", "followup_worthy_candidates", "worker_backlog", "recommended_actions"],
            ),
            tool_name="world_intelligence_maintenance_candidates_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 knowledge_maintenance_candidates_bundle")
        knowledge_maintenance_candidates_bundle_check = _evaluate_tool_payload_check(
            knowledge_maintenance_candidates_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_maintenance_candidates_bundle",
                contract_name="knowledge_maintenance_candidates_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "summary", "candidate_knowledge_objects", "promotable_candidates", "hold_candidates", "reject_candidates", "processing_backlog", "search_health", "wiki_health", "index_health", "recommended_actions"],
            ),
            tool_name="knowledge_maintenance_candidates_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 preview_hotlist_intake")
        preview_hotlist_intake_check = _evaluate_tool_payload_check(
            preview_hotlist_intake_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_hotlist_intake",
                contract_name="preview_hotlist_intake_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
            tool_name="preview_hotlist_intake",
        )
        log("[control-plane-stdio-client-smoke] 调用 inspect_hotlist_intake_receipts")
        inspect_hotlist_intake_receipts_check = _evaluate_tool_payload_check(
            inspect_hotlist_intake_receipts_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_hotlist_intake_receipts",
                contract_name="inspect_hotlist_intake_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
            tool_name="inspect_hotlist_intake_receipts",
        )
        log("[control-plane-stdio-client-smoke] 调用 preview_world_intelligence_governance_actions")
        preview_world_intelligence_governance_actions_check = _evaluate_tool_payload_check(
            preview_world_intelligence_governance_actions_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_world_intelligence_governance_actions",
                contract_name="preview_world_intelligence_governance_actions_v1",
                required_fields=["status", "lane", "request_id", "preview", "approval_request", "approval_verdict", "execution_lease"],
                expected_tool_access="approval_request",
            ),
            tool_name="preview_world_intelligence_governance_actions",
        )
        log("[control-plane-stdio-client-smoke] 调用 inspect_world_intelligence_governance_action_receipts")
        inspect_world_intelligence_governance_action_receipts_check = _evaluate_tool_payload_check(
            inspect_world_intelligence_governance_action_receipts_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_world_intelligence_governance_action_receipts",
                contract_name="inspect_world_intelligence_governance_action_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
            tool_name="inspect_world_intelligence_governance_action_receipts",
        )
        log("[control-plane-stdio-client-smoke] 调用 preview_world_intelligence_batch_actions")
        preview_world_intelligence_batch_actions_check = _evaluate_tool_payload_check(
            preview_world_intelligence_batch_actions_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_world_intelligence_batch_actions",
                contract_name="preview_world_intelligence_batch_actions_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
            tool_name="preview_world_intelligence_batch_actions",
        )
        log("[control-plane-stdio-client-smoke] 调用 inspect_world_intelligence_batch_action_receipts")
        inspect_world_intelligence_batch_action_receipts_check = _evaluate_tool_payload_check(
            inspect_world_intelligence_batch_action_receipts_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_world_intelligence_batch_action_receipts",
                contract_name="inspect_world_intelligence_batch_action_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
            tool_name="inspect_world_intelligence_batch_action_receipts",
        )
        log("[control-plane-stdio-client-smoke] 调用 preview_knowledge_governance_decisions")
        preview_knowledge_governance_decisions_check = _evaluate_tool_payload_check(
            preview_knowledge_governance_decisions_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_knowledge_governance_decisions",
                contract_name="preview_knowledge_governance_decisions_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
            tool_name="preview_knowledge_governance_decisions",
        )
        log("[control-plane-stdio-client-smoke] 调用 inspect_knowledge_governance_receipts")
        inspect_knowledge_governance_receipts_check = _evaluate_tool_payload_check(
            inspect_knowledge_governance_receipts_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_knowledge_governance_receipts",
                contract_name="inspect_knowledge_governance_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
            tool_name="inspect_knowledge_governance_receipts",
        )
    else:
        log("[control-plane-stdio-client-smoke] 调用 command_center_bundle")
        command_center_bundle_check = _evaluate_tool_payload_check(
            command_center_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="command_center_bundle",
                contract_name="command_center_bundle_v1",
                required_fields=[
                    "status",
                    "session_bootstrap",
                    "capability_profiles",
                    "cockpit_registry",
                    "operator_gate",
                    "operator_actions",
                    "operator_workflow_governance",
                    "batch_governance",
                    "transcript_resume",
                    "operator_resume",
                    "cockpit_artifacts",
                    "actuation_summary",
                    "high_frequency_surfaces",
                    "module_completion_surfaces",
                ],
            ),
            tool_name="command_center_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 actuation_status_bundle")
        actuation_status_bundle_check = _evaluate_tool_payload_check(
            actuation_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="actuation_status_bundle",
                contract_name="actuation_status_bundle_v1",
                required_fields=["status", "registry", "recent_receipts", "recovery_queue", "recommended_tools"],
            ),
            tool_name="actuation_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 hotlist_status_bundle")
        hotlist_status_bundle_check = _evaluate_tool_payload_check(
            hotlist_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="hotlist_status_bundle",
                contract_name="hotlist_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "source_sites", "anomalies", "recent_samples"],
            ),
            tool_name="hotlist_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_frontdoor_bundle")
        world_intelligence_frontdoor_bundle_check = _evaluate_tool_payload_check(
            world_intelligence_frontdoor_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_frontdoor_bundle",
                contract_name="world_intelligence_frontdoor_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "duplicate_candidates", "suggestions", "worker_backlog", "latest_high_value_events", "merge_health"],
            ),
            tool_name="world_intelligence_frontdoor_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 world_intelligence_maintenance_candidates_bundle")
        world_intelligence_maintenance_candidates_bundle_check = _evaluate_tool_payload_check(
            world_intelligence_maintenance_candidates_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_maintenance_candidates_bundle",
                contract_name="world_intelligence_maintenance_candidates_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "duplicate_candidates_open", "governance_suggestions_suggested", "low_signal_unread_candidates", "followup_worthy_candidates", "worker_backlog", "recommended_actions"],
            ),
            tool_name="world_intelligence_maintenance_candidates_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 knowledge_frontdoor_bundle")
        knowledge_frontdoor_bundle_check = _evaluate_tool_payload_check(
            knowledge_frontdoor_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_frontdoor_bundle",
                contract_name="knowledge_frontdoor_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "pipeline_status", "governance_distribution", "processing_backlog", "latest_knowledge_objects", "search_availability"],
            ),
            tool_name="knowledge_frontdoor_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 knowledge_maintenance_candidates_bundle")
        knowledge_maintenance_candidates_bundle_check = _evaluate_tool_payload_check(
            knowledge_maintenance_candidates_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_maintenance_candidates_bundle",
                contract_name="knowledge_maintenance_candidates_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "summary", "candidate_knowledge_objects", "promotable_candidates", "hold_candidates", "reject_candidates", "processing_backlog", "search_health", "wiki_health", "index_health", "recommended_actions"],
            ),
            tool_name="knowledge_maintenance_candidates_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 survival_pack_status_bundle")
        survival_pack_status_bundle_check = _evaluate_tool_payload_check(
            survival_pack_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="survival_pack_status_bundle",
                contract_name="survival_pack_status_bundle_v1",
                required_fields=["status", "surface", "generated_at", "recovery_readiness", "blocking_missing_keys", "advisory_missing_keys", "restore_manifest", "recovery_entrypoints", "recommended_next_steps"],
            ),
            tool_name="survival_pack_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 mail_triage_status_bundle")
        mail_triage_status_bundle_check = _evaluate_tool_payload_check(
            mail_triage_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="mail_triage_status_bundle",
                contract_name="mail_triage_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "triage_results", "action_candidates", "recommended_next_steps"],
                expected_tool_access="preview_only",
            ),
            tool_name="mail_triage_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 calendar_time_status_bundle")
        calendar_time_status_bundle_check = _evaluate_tool_payload_check(
            calendar_time_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="calendar_time_status_bundle",
                contract_name="calendar_time_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "free_busy", "calendar", "time_allocation", "recommended_next_steps"],
            ),
            tool_name="calendar_time_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 lifelog_skill_status_bundle")
        lifelog_skill_status_bundle_check = _evaluate_tool_payload_check(
            lifelog_skill_status_bundle_payload,
            missing_issue="tool_not_returned",
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="lifelog_skill_status_bundle",
                contract_name="lifelog_skill_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "target_date", "summary", "items", "top_topics", "recommended_next_steps"],
            ),
            tool_name="lifelog_skill_status_bundle",
        )
        log("[control-plane-stdio-client-smoke] 调用 taskforge_project_review")
        taskforge_project_review_check = _evaluate_project_review_payload_check(taskforge_project_review_payload)
        log("[control-plane-stdio-client-smoke] 调用 taskforge_inbox")
        taskforge_inbox_check = _evaluate_tool_payload_check(taskforge_inbox_payload, missing_issue="tool_not_returned", evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="taskforge_inbox", contract_name="taskforge_inbox_v1", required_fields=["status", "summary", "items"]), tool_name="taskforge_inbox")

    log("[control-plane-stdio-client-smoke] 调用 taskforge_dashboard")
    taskforge_dashboard_check = _evaluate_tool_payload_check(taskforge_dashboard_payload, missing_issue="tool_not_returned", evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="taskforge_dashboard", contract_name="taskforge_dashboard_v1", required_fields=["status", "generated_at", "drift_alerts"]), tool_name="taskforge_dashboard")
    log("[control-plane-stdio-client-smoke] 调用 private_knowledge_base_search")
    private_knowledge_base_search_check = _evaluate_tool_payload_check(private_knowledge_base_search_payload, missing_issue="tool_not_returned", evaluator=lambda payload: _evaluate_primary_contract_check(payload, tool_name="private_knowledge_base_search", contract_name="private_knowledge_base_search_v1", required_fields=["status", "query", "result_count", "results"]), tool_name="private_knowledge_base_search")

    log(f"[control-plane-stdio-client-smoke] 调用 control_plane_operator_gate (profile={normalized_profile})")
    gate_check = _evaluate_tool_payload_check(
        gate_payload,
        missing_issue="tool_not_returned",
        evaluator=_evaluate_gate_check,
        tool_name="control_plane_operator_gate",
    )

    checks = [
        initialize_check,
        registry_check,
        about_check,
        catalog_check,
        subsystem_inventory_check,
        action_catalog_check,
        session_start_bundle_check,
        agent_cockpit_operator_brief_check,
        agent_cockpit_action_plan_preview_check,
        agent_cockpit_permission_explain_check,
    ]
    if is_hermes_scoped:
        checks.extend(
            [
                command_center_bundle_check,
                actuation_status_bundle_check,
                hotlist_status_bundle_check,
                world_intelligence_frontdoor_bundle_check,
                knowledge_frontdoor_bundle_check,
                world_intelligence_event_detail_check,
                world_intelligence_unified_search_check,
                knowledge_views_bundle_check,
                private_knowledge_base_search_check,
                topic_research_history_check,
                topic_research_run_detail_check,
                topic_research_findings_check,
                topic_watchlist_registry_check,
                topic_research_kb_candidates_check,
                monthly_topic_landscape_status_check,
            ]
        )
    elif is_workflow_scoped:
        checks.extend(
            [
                world_intelligence_maintenance_candidates_bundle_check,
                knowledge_maintenance_candidates_bundle_check,
                preview_hotlist_intake_check,
                inspect_hotlist_intake_receipts_check,
                preview_world_intelligence_governance_actions_check,
                inspect_world_intelligence_governance_action_receipts_check,
                preview_world_intelligence_batch_actions_check,
                inspect_world_intelligence_batch_action_receipts_check,
                preview_knowledge_governance_decisions_check,
                inspect_knowledge_governance_receipts_check,
            ]
        )
    else:
        checks.extend(
            [
                command_center_bundle_check,
                actuation_status_bundle_check,
                hotlist_status_bundle_check,
                world_intelligence_frontdoor_bundle_check,
                world_intelligence_maintenance_candidates_bundle_check,
                knowledge_frontdoor_bundle_check,
                knowledge_maintenance_candidates_bundle_check,
                survival_pack_status_bundle_check,
                mail_triage_status_bundle_check,
                calendar_time_status_bundle_check,
                lifelog_skill_status_bundle_check,
                taskforge_dashboard_check,
                taskforge_project_review_check,
                taskforge_inbox_check,
                private_knowledge_base_search_check,
            ]
        )
    checks.append(gate_check)
    summary = _build_stdio_summary(checks=checks, gate_payload=gate_payload)
    log(
        "[control-plane-stdio-client-smoke] 总结: "
        f"{summary['overall_status']} "
        f"(handshake={summary['handshake_status']}, checks={summary['check_status']}, gate={summary['gate_status']})"
    )
    result = {
        "status": "ok",
        "contract_name": LOCAL_CLIENT_SMOKE_REPORT_CONTRACT_NAME.replace("local", "stdio"),
        "transport": "stdio",
        "fact_db_path": fact_db_path,
        "profile": normalized_profile,
        "max_gap_hours": normalized_max_gap_hours,
        "server_command": resolved_server_command,
        "working_directory": working_directory,
        "summary": summary,
        "checks": checks,
        "handshake": initialize_payload,
        "tool_registry": {
            "tool_count": len(tool_names),
            "tool_names": tool_names,
        },
        "about": about_payload,
        "catalog": {
            "tool_count": (catalog_payload or {}).get("tool_count"),
            "risk_levels": (catalog_payload or {}).get("risk_levels", []),
            "risk_tiers": (catalog_payload or {}).get("risk_tiers", []),
            "category_counts": (catalog_payload or {}).get("category_counts", {}),
            "client_contract": (catalog_payload or {}).get("client_contract"),
        },
        "helper_contracts": {
            "snapshot_backlog": snapshot_backlog_payload,
            "incomplete_trace_summary": incomplete_trace_summary_payload,
        },
        "primary_contracts": {
            "subsystem_inventory": subsystem_inventory_payload,
            "action_catalog": action_catalog_payload,
            "session_start_bundle": session_start_bundle_payload,
            "agent_cockpit_operator_brief": agent_cockpit_operator_brief_payload,
            "agent_cockpit_action_plan_preview": agent_cockpit_action_plan_preview_payload,
            "agent_cockpit_permission_explain": agent_cockpit_permission_explain_payload,
            "command_center_bundle": command_center_bundle_payload,
            "actuation_status_bundle": actuation_status_bundle_payload,
            "hotlist_status_bundle": hotlist_status_bundle_payload,
            "world_intelligence_frontdoor_bundle": world_intelligence_frontdoor_bundle_payload,
            "world_intelligence_maintenance_candidates_bundle": world_intelligence_maintenance_candidates_bundle_payload,
            "knowledge_frontdoor_bundle": knowledge_frontdoor_bundle_payload,
            "knowledge_maintenance_candidates_bundle": knowledge_maintenance_candidates_bundle_payload,
            "survival_pack_status_bundle": survival_pack_status_bundle_payload,
            "mail_triage_status_bundle": mail_triage_status_bundle_payload,
            "calendar_time_status_bundle": calendar_time_status_bundle_payload,
            "lifelog_skill_status_bundle": lifelog_skill_status_bundle_payload,
            "control_plane_operator_gate": gate_payload,
            "taskforge_dashboard": taskforge_dashboard_payload,
            "taskforge_project_review": taskforge_project_review_payload,
            "taskforge_task_memory": taskforge_task_memory_payload,
            "taskforge_task_execution_brief": taskforge_task_execution_brief_payload,
            "taskforge_inbox": taskforge_inbox_payload,
            "private_knowledge_base_search": private_knowledge_base_search_payload,
        },
        "action_contracts": {
            "preview_taskforge_inbox_batch_apply": preview_taskforge_inbox_batch_apply_payload,
            "preview_hotlist_intake": preview_hotlist_intake_payload,
            "inspect_hotlist_intake_receipts": inspect_hotlist_intake_receipts_payload,
            "preview_world_intelligence_batch_actions": preview_world_intelligence_batch_actions_payload,
            "inspect_world_intelligence_batch_action_receipts": inspect_world_intelligence_batch_action_receipts_payload,
            "preview_knowledge_governance_decisions": preview_knowledge_governance_decisions_payload,
            "inspect_knowledge_governance_receipts": inspect_knowledge_governance_receipts_payload,
        },
        "topic_research_contracts": {
            "topic_research_history": topic_research_history_payload,
            "topic_research_run_detail": topic_research_run_detail_payload,
            "topic_research_findings": topic_research_findings_payload,
            "topic_watchlist_registry": topic_watchlist_registry_payload,
            "topic_research_kb_candidates": topic_research_kb_candidates_payload,
            "monthly_topic_landscape_status": monthly_topic_landscape_status_payload,
        },
        "gate": gate_payload,
        "contract_freeze": build_external_client_contract_freeze_payload(transport="stdio"),
        "execute_retry_safety_policy": build_execute_retry_safety_policy_payload(),
    }
    if write_report:
        report_path = _write_stdio_client_smoke_report(
            result,
            fact_db_path=fact_db_path,
            profile=normalized_profile,
            now=now_fn(),
        )
        result["report_path"] = str(report_path)
        log(f"[control-plane-stdio-client-smoke] 已写入报告: {report_path}")
    if write_freeze_report:
        freeze_report_path = _write_external_client_contract_freeze_report(
            payload=result["contract_freeze"],
            fact_db_path=fact_db_path,
            transport="stdio",
            profile=normalized_profile,
            now=now_fn(),
        )
        result["contract_freeze_report_path"] = str(freeze_report_path)
        log(f"[control-plane-stdio-client-smoke] 已写入 contract freeze: {freeze_report_path}")
    result["operator_summary"] = _build_operator_summary(
        summary=summary,
        gate_payload=gate_payload,
        report_path=result.get("report_path"),
    )
    result["operator_summary"]["transport"] = "stdio"
    return result


def main() -> None:
    """执行 control-plane 真实 stdio client smoke。"""
    parser = argparse.ArgumentParser(description="solo-agent control-plane stdio client smoke")
    parser.add_argument("--profile", choices=sorted(_supported_profiles()), default="metadata-only", help="使用固定 gate profile")
    parser.add_argument("--max-gap-hours", type=int, default=28, help="允许最近一次成功 legacy daily-briefing 距今的最大小时数")
    parser.add_argument("--project-review-probe-id", default="", help="显式指定 taskforge_project_review 的 probe project_id，避免依赖 project_controls 自动发现")
    parser.add_argument("--write-report", action="store_true", help="把 stdio client smoke 结果写入默认 artifact 目录")
    parser.add_argument("--write-freeze-report", action="store_true", help="额外写出 external cockpit contract freeze 报告")
    parser.add_argument("--no-strict", action="store_true", help="即使 stdio client smoke 结果不是 passed 也返回 0，仅输出结果")
    add_session_scope_arguments(parser)
    args = parser.parse_args()
    session_scope = resolve_session_scope_args(args)

    result = run_stdio_client_smoke(
        profile=args.profile,
        max_gap_hours=args.max_gap_hours,
        project_review_probe_id=str(args.project_review_probe_id or "").strip() or None,
        write_report=args.write_report,
        write_freeze_report=args.write_freeze_report,
        **session_scope,
        emit=lambda message: print(message, file=sys.stderr),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["summary"]["overall_status"] != "passed" and not args.no_strict:
        raise SystemExit(1)


def _supported_profiles() -> set[str]:
    return {"metadata-only"}


def _evaluate_initialize_check(payload: dict) -> dict:
    summary = {
        "server_name": str(payload.get("server_name", "") or ""),
        "server_version": str(payload.get("server_version", "") or ""),
        "protocol_version": str(payload.get("protocol_version", "") or ""),
    }
    issues = []
    if not summary["server_name"]:
        issues.append("server_name_missing")
    if not summary["server_version"]:
        issues.append("server_version_missing")
    if not summary["protocol_version"]:
        issues.append("protocol_version_missing")
    return {
        "tool": "initialize",
        "status": "ok" if not issues else "failed",
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_tool_registry_check(tool_names: list[str], *, scoped_capability_profile: str = "") -> dict:
    normalized_tool_names = {str(item or "") for item in tool_names}
    scoped_expectations = _build_scoped_tool_contract_expectations(
        scoped_capability_profile=scoped_capability_profile,
    )
    expected_scoped_tools = set(scoped_expectations["tool_names"])
    missing_scoped_tools = sorted(expected_scoped_tools - normalized_tool_names)
    forbidden_scoped_tools = (
        sorted(scoped_expectations["forbidden_tool_names"] & normalized_tool_names)
        if expected_scoped_tools
        else []
    )
    summary = {
        "tool_count": len(tool_names),
        "has_control_plane_about": "control_plane_about" in normalized_tool_names,
        "has_list_control_plane_tools": "list_control_plane_tools" in normalized_tool_names,
        "has_control_plane_operator_gate": "control_plane_operator_gate" in normalized_tool_names,
        "has_preview_taskforge_inbox_batch_apply": "preview_taskforge_inbox_batch_apply" in normalized_tool_names,
        "has_primary_cockpit_tools": all(tool_name in normalized_tool_names for tool_name in PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS),
        "scoped_capability_profile": scoped_capability_profile,
        "required_scoped_tools_present": not missing_scoped_tools,
        "missing_scoped_tools": missing_scoped_tools,
        "forbidden_scoped_tools_present": bool(forbidden_scoped_tools),
        "forbidden_scoped_tools": forbidden_scoped_tools,
    }
    issues = []
    expected_tool_count = len(expected_scoped_tools) if expected_scoped_tools else EXPECTED_TOOL_COUNT
    if len(tool_names) != expected_tool_count:
        issues.append(f"tool_registry_count_mismatch:{len(tool_names)}")
    if "list_control_plane_tools" not in normalized_tool_names:
        issues.append("list_control_plane_tools_missing_from_registry")
    if "control_plane_operator_gate" not in normalized_tool_names:
        issues.append("control_plane_operator_gate_missing_from_registry")
    if expected_scoped_tools:
        if missing_scoped_tools:
            issues.append(f"hermes_scoped_tools_missing:{','.join(missing_scoped_tools)}")
        if forbidden_scoped_tools:
            issues.append(f"hermes_forbidden_tools_present:{','.join(forbidden_scoped_tools)}")
    else:
        for tool_name in PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS:
            if tool_name == "control_plane_operator_gate":
                continue
            if tool_name not in normalized_tool_names:
                issues.append(f"{tool_name}_missing_from_registry")
    return {
        "tool": "list_tools_registry",
        "status": "ok" if not issues else "failed",
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_tool_payload_check(payload: dict | None, *, missing_issue: str, evaluator, tool_name: str) -> dict:
    if payload is None:
        return {
            "tool": tool_name,
            "status": "missing_tool",
            "ok": False,
            "summary": {},
            "issues": [missing_issue],
        }
    return evaluator(payload)


def _build_stdio_summary(*, checks: list[dict], gate_payload: dict | None) -> dict:
    handshake_checks = {"initialize", "list_tools_registry"}
    failed_checks = [check for check in checks if check.get("ok") is not True]
    failed_tools = [check.get("tool") for check in failed_checks]
    handshake_status = "failed" if any(check.get("tool") in handshake_checks for check in failed_checks) else "passed"
    check_status = "failed" if any(check.get("tool") not in handshake_checks for check in failed_checks) else "passed"
    if failed_checks:
        return {
            "overall_status": "failed",
            "handshake_status": handshake_status,
            "check_status": check_status,
            "gate_status": str(((gate_payload or {}).get("summary") or {}).get("overall_status", "unknown") or "unknown"),
            "failed_tools": failed_tools,
        }
    gate_status = str(((gate_payload or {}).get("summary") or {}).get("overall_status", "unknown") or "unknown")
    return {
        "overall_status": gate_status if gate_status in {"passed", "attention", "failed"} else "failed",
        "handshake_status": handshake_status,
        "check_status": check_status,
        "gate_status": gate_status,
        "failed_tools": failed_tools,
    }


def _write_stdio_client_smoke_report(payload: dict, *, fact_db_path: str, profile: str, now: datetime) -> Path:
    report_dir = Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts" / "stdio-client-smoke"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    profile_slug = str(profile or "metadata-only").replace("_", "-")
    report_path = report_dir / f"control-plane-stdio-client-smoke-{profile_slug}-{timestamp}.json"
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def _detect_server_command() -> str:
    scripts_dir = Path(sys.executable).parent
    server_command = scripts_dir / "solo-agent-control-plane"
    if not server_command.exists():
        raise RuntimeError("缺少 control-plane server entrypoint，无法执行 stdio client smoke")
    return str(server_command)


def _run_stdio_client_session(
    *,
    server_command: str,
    server_args: list[str] | None = None,
    working_directory: str,
    profile: str,
    max_gap_hours: int,
    project_review_probe_id: str | None = None,
) -> dict:
    anyio, client_session_cls, stdio_server_parameters_cls, stdio_client_cm = _load_mcp_client_runtime()
    return anyio.run(
        _run_stdio_client_session_async,
        client_session_cls,
        stdio_server_parameters_cls,
        stdio_client_cm,
        server_command,
        list(server_args or []),
        working_directory,
        profile,
        max_gap_hours,
        str(project_review_probe_id or "").strip() or None,
        dict(os.environ),
    )


async def _run_stdio_client_session_async(
    client_session_cls,
    stdio_server_parameters_cls,
    stdio_client_cm,
    server_command: str,
    server_args: list[str],
    working_directory: str,
    profile: str,
    max_gap_hours: int,
    project_review_probe_id: str | None,
    server_env: dict[str, str],
) -> dict:
    server_params = stdio_server_parameters_cls(
        command=server_command,
        args=list(server_args or []),
        cwd=working_directory,
        env=server_env,
    )
    async with stdio_client_cm(server_params) as (read_stream, write_stream):
        async with client_session_cls(read_stream, write_stream) as session:
            initialize_result = await session.initialize()
            tool_registry = await session.list_tools()
            tool_names = [str(tool.name) for tool in list(getattr(tool_registry, "tools", []) or [])]
            about_result = await session.call_tool("control_plane_about")
            catalog_result = await session.call_tool("list_control_plane_tools")

            about_payload = _extract_tool_payload(about_result)
            catalog_payload = _extract_tool_payload(catalog_result)
            active_session = dict((catalog_payload or {}).get("active_session") or (about_payload or {}).get("active_session") or {})
            scoped_capability_profile = str(((active_session.get("principal") or {}).get("capability_profile", "") or "")).strip()
            is_hermes_scoped = scoped_capability_profile == "hermes_operator"
            is_workflow_scoped = scoped_capability_profile == "workflow_operator"

            async def _call_if_available(tool_name: str, arguments: dict | None = None):
                if tool_name not in set(tool_names):
                    return None
                return await session.call_tool(tool_name, arguments=arguments or {})

            snapshot_backlog_result = None
            incomplete_trace_summary_result = None
            taskforge_project_review_result = None
            taskforge_task_memory_result = None
            taskforge_task_execution_brief_result = None
            taskforge_inbox_result = None
            subsystem_inventory_result = None
            action_catalog_result = None
            session_start_bundle_result = None
            agent_cockpit_operator_brief_result = None
            agent_cockpit_action_plan_preview_result = None
            agent_cockpit_permission_explain_result = None
            command_center_bundle_result = None
            actuation_status_bundle_result = None
            hotlist_status_bundle_result = None
            world_intelligence_frontdoor_bundle_result = None
            world_intelligence_event_detail_result = None
            world_intelligence_unified_search_result = None
            knowledge_frontdoor_bundle_result = None
            knowledge_views_bundle_result = None
            survival_pack_status_bundle_result = None
            mail_triage_status_bundle_result = None
            calendar_time_status_bundle_result = None
            lifelog_skill_status_bundle_result = None
            preview_taskforge_inbox_batch_apply_result = None
            topic_research_history_result = None
            topic_research_run_detail_result = None
            topic_research_findings_result = None
            topic_watchlist_registry_result = None
            topic_research_kb_candidates_result = None
            monthly_topic_landscape_status_result = None
            world_intelligence_maintenance_candidates_bundle_result = None
            knowledge_maintenance_candidates_bundle_result = None
            preview_hotlist_intake_result = None
            inspect_hotlist_intake_receipts_result = None
            preview_world_intelligence_governance_actions_result = None
            inspect_world_intelligence_governance_action_receipts_result = None
            preview_world_intelligence_batch_actions_result = None
            inspect_world_intelligence_batch_action_receipts_result = None
            preview_knowledge_governance_decisions_result = None
            inspect_knowledge_governance_receipts_result = None

            subsystem_inventory_result = await _call_if_available("subsystem_inventory")
            action_catalog_result = await _call_if_available("action_catalog")
            session_start_bundle_result = await _call_if_available(
                "session_start_bundle",
                {"limit": 1, "max_gap_hours": max_gap_hours},
            )
            agent_cockpit_operator_brief_result = await _call_if_available(
                "agent_cockpit_operator_brief",
                {"limit": 3, "focus": "all"},
            )
            agent_cockpit_action_plan_preview_result = await _call_if_available(
                "agent_cockpit_action_plan_preview",
                {"user_intent": "帮我处理今天的热点", "max_steps": 3},
            )
            agent_cockpit_permission_explain_result = await _call_if_available(
                "agent_cockpit_permission_explain",
                {"include_hidden": False, "focus": "all"},
            )

            if is_hermes_scoped:
                command_center_bundle_result = await _call_if_available(
                    "command_center_bundle",
                    {"limit": 1, "max_gap_hours": max_gap_hours},
                )
                actuation_status_bundle_result = await _call_if_available(
                    "actuation_status_bundle",
                    {"limit": 5},
                )
                hotlist_status_bundle_result = await _call_if_available(
                    "hotlist_status_bundle",
                    {"limit": 1},
                )
                world_intelligence_frontdoor_bundle_result = await _call_if_available(
                    "world_intelligence_frontdoor_bundle",
                    {"limit": 1},
                )
                knowledge_frontdoor_bundle_result = await _call_if_available(
                    "knowledge_frontdoor_bundle",
                    {"limit": 1},
                )
                world_intelligence_event_detail_result = await _call_if_available(
                    "world_intelligence_event_detail",
                    {"event_id": "wi-smoke"},
                )
                world_intelligence_unified_search_result = await _call_if_available(
                    "world_intelligence_unified_search",
                    {"query": "smoke", "limit": 1},
                )
                knowledge_views_bundle_result = await _call_if_available(
                    "knowledge_views_bundle",
                    {"view_id": "", "limit": 1},
                )
                mail_triage_status_bundle_result = await _call_if_available(
                    "mail_triage_status_bundle",
                    {"limit": 1, "unread_only": True},
                )
                calendar_time_status_bundle_result = await _call_if_available(
                    "calendar_time_status_bundle",
                    {},
                )
                lifelog_skill_status_bundle_result = await _call_if_available(
                    "lifelog_skill_status_bundle",
                    {},
                )
                preview_taskforge_inbox_batch_apply_result = await _call_if_available(
                    "preview_taskforge_inbox_batch_apply",
                    {"limit": 1, "accept_threshold": 85},
                )
                topic_research_history_result = await _call_if_available("topic_research_history", {"limit": 1})
                topic_research_run_detail_result = await _call_if_available("topic_research_run_detail", {})
                topic_research_findings_result = await _call_if_available("topic_research_findings", {"limit": 1})
                topic_watchlist_registry_result = await _call_if_available("topic_watchlist_registry", {"limit": 1})
                topic_research_kb_candidates_result = await _call_if_available("topic_research_kb_candidates", {"limit": 1})
                monthly_topic_landscape_status_result = await _call_if_available("monthly_topic_landscape_status", {"limit": 1})
            elif is_workflow_scoped:
                world_intelligence_maintenance_candidates_bundle_result = await _call_if_available(
                    "world_intelligence_maintenance_candidates_bundle",
                    {"limit": 1},
                )
                knowledge_maintenance_candidates_bundle_result = await _call_if_available(
                    "knowledge_maintenance_candidates_bundle",
                    {"limit": 1},
                )
                preview_hotlist_intake_result = await _call_if_available(
                    "preview_hotlist_intake",
                    {"items": [{"source_platform": "weibo", "source_item_id": "smoke-1", "title_original": "smoke"}]},
                )
                inspect_hotlist_intake_receipts_result = await _call_if_available(
                    "inspect_hotlist_intake_receipts",
                    {"request_id": "smoke-hotlist-001", "limit": 1},
                )
                preview_world_intelligence_governance_actions_result = await _call_if_available(
                    "preview_world_intelligence_governance_actions",
                    {
                        "actions": [
                            {
                                "action_type": "reclassify",
                                "event_id": "wi-smoke",
                                "expected_event_version": 1,
                                "new_category": "smoke",
                                "reason": "smoke",
                                "operator_note": "smoke",
                            }
                        ]
                    },
                )
                inspect_world_intelligence_governance_action_receipts_result = await _call_if_available(
                    "inspect_world_intelligence_governance_action_receipts",
                    {"request_id": "smoke-wi-governance-001", "limit": 1},
                )
                preview_world_intelligence_batch_actions_result = await _call_if_available(
                    "preview_world_intelligence_batch_actions",
                    {"actions": [{"action_type": "mark_read", "event_id": "wi-1"}]},
                )
                inspect_world_intelligence_batch_action_receipts_result = await _call_if_available(
                    "inspect_world_intelligence_batch_action_receipts",
                    {"request_id": "smoke-wi-batch-001", "limit": 1},
                )
                preview_knowledge_governance_decisions_result = await _call_if_available(
                    "preview_knowledge_governance_decisions",
                    {"decisions": [{"knowledge_id": "claim-1", "decision": "promote"}]},
                )
                inspect_knowledge_governance_receipts_result = await _call_if_available(
                    "inspect_knowledge_governance_receipts",
                    {"request_id": "smoke-kgov-001", "limit": 1},
                )
            else:
                command_center_bundle_result = await _call_if_available(
                    "command_center_bundle",
                    {"limit": 1, "max_gap_hours": max_gap_hours},
                )
                actuation_status_bundle_result = await _call_if_available("actuation_status_bundle", {"limit": 5})
                hotlist_status_bundle_result = await _call_if_available("hotlist_status_bundle", {"limit": 1})
                world_intelligence_frontdoor_bundle_result = await _call_if_available("world_intelligence_frontdoor_bundle", {"limit": 1})
                world_intelligence_maintenance_candidates_bundle_result = await _call_if_available("world_intelligence_maintenance_candidates_bundle", {"limit": 1})
                knowledge_frontdoor_bundle_result = await _call_if_available("knowledge_frontdoor_bundle", {"limit": 1})
                knowledge_maintenance_candidates_bundle_result = await _call_if_available("knowledge_maintenance_candidates_bundle", {"limit": 1})
                survival_pack_status_bundle_result = await _call_if_available("survival_pack_status_bundle", {})
                mail_triage_status_bundle_result = await _call_if_available("mail_triage_status_bundle", {"limit": 1, "unread_only": True})
                calendar_time_status_bundle_result = await _call_if_available("calendar_time_status_bundle", {})
                lifelog_skill_status_bundle_result = await _call_if_available("lifelog_skill_status_bundle", {})
                resolved_project_review_probe_id = str(project_review_probe_id or "").strip()
                if resolved_project_review_probe_id:
                    taskforge_project_review_result = await _call_if_available("taskforge_project_review", {"project_id": resolved_project_review_probe_id, "limit": 1})
                else:
                    taskforge_project_review_result = await _call_if_available("taskforge_project_review", {"limit": 1})
                taskforge_inbox_result = await _call_if_available("taskforge_inbox", {"limit": 1})

            taskforge_dashboard_result = await _call_if_available("taskforge_dashboard", {"limit": 1, "since_days": 7})
            private_knowledge_base_search_result = await _call_if_available("private_knowledge_base_search", {"query": "control plane cockpit", "top_k": 1})
            gate_result = await session.call_tool(
                "control_plane_operator_gate",
                arguments={"profile": profile, "max_gap_hours": max_gap_hours},
            )
    return {
        "initialize": {
            "server_name": str(getattr(getattr(initialize_result, "serverInfo", None), "name", "") or ""),
            "server_version": str(getattr(getattr(initialize_result, "serverInfo", None), "version", "") or ""),
            "protocol_version": str(getattr(initialize_result, "protocolVersion", "") or ""),
        },
        "tool_names": tool_names,
        "about": _extract_tool_payload(about_result),
        "catalog": _extract_tool_payload(catalog_result),
        "snapshot_backlog": _extract_tool_payload(snapshot_backlog_result) if snapshot_backlog_result is not None else None,
        "incomplete_trace_summary": _extract_tool_payload(incomplete_trace_summary_result) if incomplete_trace_summary_result is not None else None,
        "taskforge_dashboard": _extract_tool_payload(taskforge_dashboard_result) if taskforge_dashboard_result is not None else None,
        "taskforge_project_review": _extract_tool_payload(taskforge_project_review_result) if taskforge_project_review_result is not None else None,
        "taskforge_task_memory": _extract_tool_payload(taskforge_task_memory_result) if taskforge_task_memory_result is not None else None,
        "taskforge_task_execution_brief": _extract_tool_payload(taskforge_task_execution_brief_result) if taskforge_task_execution_brief_result is not None else None,
        "taskforge_inbox": _extract_tool_payload(taskforge_inbox_result) if taskforge_inbox_result is not None else None,
        "private_knowledge_base_search": _extract_tool_payload(private_knowledge_base_search_result) if private_knowledge_base_search_result is not None else None,
        "subsystem_inventory": _extract_tool_payload(subsystem_inventory_result) if subsystem_inventory_result is not None else None,
        "action_catalog": _extract_tool_payload(action_catalog_result) if action_catalog_result is not None else None,
        "session_start_bundle": _extract_tool_payload(session_start_bundle_result) if session_start_bundle_result is not None else None,
        "agent_cockpit_operator_brief": _extract_tool_payload(agent_cockpit_operator_brief_result) if agent_cockpit_operator_brief_result is not None else None,
        "agent_cockpit_action_plan_preview": _extract_tool_payload(agent_cockpit_action_plan_preview_result) if agent_cockpit_action_plan_preview_result is not None else None,
        "agent_cockpit_permission_explain": _extract_tool_payload(agent_cockpit_permission_explain_result) if agent_cockpit_permission_explain_result is not None else None,
        "command_center_bundle": _extract_tool_payload(command_center_bundle_result) if command_center_bundle_result is not None else None,
        "actuation_status_bundle": _extract_tool_payload(actuation_status_bundle_result) if actuation_status_bundle_result is not None else None,
        "hotlist_status_bundle": _extract_tool_payload(hotlist_status_bundle_result) if hotlist_status_bundle_result is not None else None,
        "world_intelligence_frontdoor_bundle": _extract_tool_payload(world_intelligence_frontdoor_bundle_result) if world_intelligence_frontdoor_bundle_result is not None else None,
        "world_intelligence_event_detail": _extract_tool_payload(world_intelligence_event_detail_result) if world_intelligence_event_detail_result is not None else None,
        "world_intelligence_unified_search": _extract_tool_payload(world_intelligence_unified_search_result) if world_intelligence_unified_search_result is not None else None,
        "knowledge_frontdoor_bundle": _extract_tool_payload(knowledge_frontdoor_bundle_result) if knowledge_frontdoor_bundle_result is not None else None,
        "knowledge_views_bundle": _extract_tool_payload(knowledge_views_bundle_result) if knowledge_views_bundle_result is not None else None,
        "survival_pack_status_bundle": _extract_tool_payload(survival_pack_status_bundle_result) if survival_pack_status_bundle_result is not None else None,
        "mail_triage_status_bundle": _extract_tool_payload(mail_triage_status_bundle_result) if mail_triage_status_bundle_result is not None else None,
        "calendar_time_status_bundle": _extract_tool_payload(calendar_time_status_bundle_result) if calendar_time_status_bundle_result is not None else None,
        "lifelog_skill_status_bundle": _extract_tool_payload(lifelog_skill_status_bundle_result) if lifelog_skill_status_bundle_result is not None else None,
        "preview_taskforge_inbox_batch_apply": _extract_tool_payload(preview_taskforge_inbox_batch_apply_result) if preview_taskforge_inbox_batch_apply_result is not None else None,
        "topic_research_history": _extract_tool_payload(topic_research_history_result) if topic_research_history_result is not None else None,
        "topic_research_run_detail": _extract_tool_payload(topic_research_run_detail_result) if topic_research_run_detail_result is not None else None,
        "topic_research_findings": _extract_tool_payload(topic_research_findings_result) if topic_research_findings_result is not None else None,
        "topic_watchlist_registry": _extract_tool_payload(topic_watchlist_registry_result) if topic_watchlist_registry_result is not None else None,
        "topic_research_kb_candidates": _extract_tool_payload(topic_research_kb_candidates_result) if topic_research_kb_candidates_result is not None else None,
        "monthly_topic_landscape_status": _extract_tool_payload(monthly_topic_landscape_status_result) if monthly_topic_landscape_status_result is not None else None,
        "world_intelligence_maintenance_candidates_bundle": _extract_tool_payload(world_intelligence_maintenance_candidates_bundle_result) if world_intelligence_maintenance_candidates_bundle_result is not None else None,
        "knowledge_maintenance_candidates_bundle": _extract_tool_payload(knowledge_maintenance_candidates_bundle_result) if knowledge_maintenance_candidates_bundle_result is not None else None,
        "preview_hotlist_intake": _extract_tool_payload(preview_hotlist_intake_result) if preview_hotlist_intake_result is not None else None,
        "inspect_hotlist_intake_receipts": _extract_tool_payload(inspect_hotlist_intake_receipts_result) if inspect_hotlist_intake_receipts_result is not None else None,
        "preview_world_intelligence_governance_actions": _extract_tool_payload(preview_world_intelligence_governance_actions_result) if preview_world_intelligence_governance_actions_result is not None else None,
        "inspect_world_intelligence_governance_action_receipts": _extract_tool_payload(inspect_world_intelligence_governance_action_receipts_result) if inspect_world_intelligence_governance_action_receipts_result is not None else None,
        "preview_world_intelligence_batch_actions": _extract_tool_payload(preview_world_intelligence_batch_actions_result) if preview_world_intelligence_batch_actions_result is not None else None,
        "inspect_world_intelligence_batch_action_receipts": _extract_tool_payload(inspect_world_intelligence_batch_action_receipts_result) if inspect_world_intelligence_batch_action_receipts_result is not None else None,
        "preview_knowledge_governance_decisions": _extract_tool_payload(preview_knowledge_governance_decisions_result) if preview_knowledge_governance_decisions_result is not None else None,
        "inspect_knowledge_governance_receipts": _extract_tool_payload(inspect_knowledge_governance_receipts_result) if inspect_knowledge_governance_receipts_result is not None else None,
        "gate": _extract_tool_payload(gate_result),
    }


def _evaluate_project_review_payload_check(payload: dict | None) -> dict:
    if payload is None:
        return {
            "tool": "taskforge_project_review",
            "status": "missing_tool",
            "ok": False,
            "summary": {},
            "issues": ["tool_not_returned"],
        }
    return _evaluate_primary_contract_check(
        payload,
        tool_name="taskforge_project_review",
        contract_name="taskforge_project_review_v1",
        required_fields=["status", "project", "control"],
        required_inputs=["project_id"],
        missing_input_failure={"status": "missing_input", "reason": "project_id_required"},
        allow_missing_input=True,
    )


def _extract_tool_payload(result) -> dict:
    structured_content = getattr(result, "structuredContent", None)
    if isinstance(structured_content, dict):
        return dict(structured_content)
    for content_block in list(getattr(result, "content", []) or []):
        text = getattr(content_block, "text", None)
        if not isinstance(text, str):
            continue
        candidate = text.strip()
        if not candidate:
            continue
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def _load_mcp_client_runtime():
    try:
        import anyio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:  # pragma: no cover - 通过 root runtime 实际验证
        raise RuntimeError(
            "未安装 MCP 客户端运行时，请先使用 uv sync --extra mcp 或安装 solo-agent[mcp]。"
        ) from exc
    return anyio, ClientSession, StdioServerParameters, stdio_client


def _normalize_profile(profile: str | None) -> str:
    normalized = str(profile or "metadata-only").strip() or "metadata-only"
    if normalized not in _supported_profiles():
        raise ValueError(f"未知的 control-plane stdio client smoke profile: {normalized}")
    return normalized


def _normalize_positive_int(value: int, *, default: int) -> int:
    normalized = int(value or default)
    if normalized <= 0:
        raise ValueError("max_gap_hours 必须是正整数")
    return normalized


if __name__ == "__main__":
    main()
