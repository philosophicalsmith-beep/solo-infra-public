"""走正式工具面的 control-plane client smoke。"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

from solo_agent.control_plane.catalog import CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE, CONTROL_PLANE_STAGE, CONTROL_PLANE_TOOL_SPECS, build_capability_profile_registry_payload, build_cockpit_inventory_payload, build_cockpit_registry_payload, build_execution_contract_inventory_payload, build_external_client_contract_payload, build_shared_contract_inventory_payload, build_surface_compatibility_summary_payload, build_surface_manifest_payload, build_tool_catalog, build_write_lane_inventory_payload
from solo_agent.control_plane.session_scope import add_session_scope_arguments, resolve_session_scope_args
from solo_agent.control_plane.server import create_control_plane_server
from solo_agent.control_plane.smoke import SMOKE_PROFILES
from solo_agent.control_plane.execute_retry_policy import build_execute_retry_safety_policy_payload
from solo_agent.core.config import load_runtime_config
from services.spine.control_plane_contract import build_control_plane_capability_policy, build_control_plane_quota_registry, build_control_plane_write_lifecycle_policy


class _CollectingFastMCP:
    """仅用于本地 client smoke 的最小 server 收集器。"""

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

    def run(self) -> None:
        raise RuntimeError("_CollectingFastMCP 不支持 run()")


EXPECTED_TOOL_COUNT = len(CONTROL_PLANE_TOOL_SPECS)
EXPECTED_RISK_LEVELS = sorted({tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS})
EXPECTED_RISK_TIERS = sorted(
    {
        str(tool.get("risk_level") or "")
        for tool in CONTROL_PLANE_TOOL_SPECS
        if str(tool.get("risk_level") or "")
    }
)
EXTERNAL_CLIENT_CONTRACT_NAME = "control_plane_external_client_v2"
LOCAL_CLIENT_SMOKE_REPORT_CONTRACT_NAME = "control_plane_local_client_smoke_report_v1"
EXPECTED_SURFACE_MANIFEST = build_surface_manifest_payload()
EXPECTED_SURFACE_COMPATIBILITY_SUMMARY = build_surface_compatibility_summary_payload()
EXPECTED_SHARED_CONTRACTS = build_shared_contract_inventory_payload()
EXPECTED_EXECUTION_CONTRACTS = build_execution_contract_inventory_payload()
EXPECTED_COCKPIT_INVENTORY = build_cockpit_inventory_payload()
EXPECTED_WRITE_LANE_INVENTORY = build_write_lane_inventory_payload()
EXPECTED_CAPABILITY_POLICY = build_control_plane_capability_policy(
    primary_consumption_surface="control_plane",
    risk_levels=EXPECTED_RISK_LEVELS,
    risk_tiers=EXPECTED_RISK_TIERS,
    tool_count=EXPECTED_TOOL_COUNT,
)
EXPECTED_QUOTA_REGISTRY = build_control_plane_quota_registry()
HELPER_CONTRACT_EXPECTATIONS = {
    "snapshot_backlog": {
        "contract_name": "snapshot_backlog_v1",
        "requires_export_boundary": False,
    },
    "incomplete_trace_summary": {
        "contract_name": "incomplete_trace_audit_v1",
        "requires_export_boundary": False,
    },
}
PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS = {
    "calendar_time_status_bundle": {
        "contract_name": "calendar_time_status_bundle_v1",
        "required_fields": ["status", "surface", "write_mode", "summary", "free_busy", "calendar", "time_allocation", "recommended_next_steps"],
    },
    "lifelog_skill_status_bundle": {
        "contract_name": "lifelog_skill_status_bundle_v1",
        "required_fields": ["status", "surface", "write_mode", "generated_at", "target_date", "summary", "items", "top_topics", "recommended_next_steps"],
    },
    "mail_triage_status_bundle": {
        "contract_name": "mail_triage_status_bundle_v1",
        "required_fields": ["status", "surface", "write_mode", "summary", "triage_results", "action_candidates", "recommended_next_steps"],
    },
    "control_plane_operator_gate": {
        "contract_name": "control_plane_operator_gate_v1",
        "required_fields": ["status", "summary", "operator_summary"],
    },
    "taskforge_dashboard": {
        "contract_name": "taskforge_dashboard_v1",
        "required_fields": ["status", "generated_at", "drift_alerts"],
    },
    "taskforge_project_review": {
        "contract_name": "taskforge_project_review_v1",
        "required_fields": ["status", "project", "control"],
    },
    "taskforge_inbox": {
        "contract_name": "taskforge_inbox_v1",
        "required_fields": ["status", "summary", "items"],
    },
    "private_knowledge_base_search": {
        "contract_name": "private_knowledge_base_search_v1",
        "required_fields": ["status", "query", "result_count", "results"],
    },
    "agent_cockpit_operator_brief": {
        "contract_name": "agent_cockpit_operator_brief_v1",
        "required_fields": ["status", "contract_name", "generated_at", "session_context", "headline", "system_posture", "attention_sections", "recommended_next_steps", "blocked_or_needs_confirmation", "recent_receipts_and_recovery", "permission_summary", "safe_response_guidance"],
    },
    "agent_cockpit_action_plan_preview": {
        "contract_name": "agent_cockpit_action_plan_preview_v1",
        "required_fields": ["status", "contract_name", "user_intent", "interpreted_scope", "proposed_read_steps", "proposed_preview_steps", "proposed_write_steps", "proposed_receipt_steps", "required_confirmations", "risk_summary", "stop_conditions", "response_guidance"],
    },
    "agent_cockpit_permission_explain": {
        "contract_name": "agent_cockpit_permission_explain_v1",
        "required_fields": ["status", "contract_name", "session_context", "allowed_now", "needs_input", "needs_confirmation", "hidden_or_unavailable", "dangerous_or_forbidden", "switching_profile_guidance"],
    },
}
REMAINING_READ_CONTRACT_EXPECTATIONS = {
    "taskforge_daily_review": {
        "contract_name": "taskforge_daily_review_v1",
        "required_fields": ["status", "generated_at", "summary", "daily_loop"],
    },
    "taskforge_project_controls": {
        "contract_name": "taskforge_project_controls_v1",
        "required_fields": ["status", "items", "count"],
    },
    "taskforge_control_history": {
        "contract_name": "taskforge_control_history_v1",
        "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
    },
    "taskforge_governance_snapshot": {
        "contract_name": "taskforge_governance_snapshot_v1",
        "required_fields": ["status", "governance_score", "project_controls", "run_count"],
    },
    "taskforge_autopilot_history": {
        "contract_name": "taskforge_autopilot_history_v1",
        "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
    },
    "taskforge_today_plan": {
        "contract_name": "taskforge_today_plan_v1",
        "required_fields": ["status", "generated_at", "execution_queue", "focus_budget", "commitment_summary"],
    },
    "taskforge_reminders": {
        "contract_name": "taskforge_reminders_v1",
        "required_fields": ["status", "generated_at", "summary", "reminders", "escalations"],
    },
    "taskforge_control_actions": {
        "contract_name": "taskforge_control_actions_v1",
        "required_fields": ["status", "generated_at", "actions", "summary"],
    },
    "taskforge_control_remediation": {
        "contract_name": "taskforge_control_remediation_v1",
        "required_fields": ["status", "generated_at", "hooks", "summary"],
    },
    "control_plane_batch_governance": {
        "contract_name": "control_plane_batch_governance_v1",
        "required_fields": ["status", "generated_at", "lease_warning_minutes", "summary", "recommended_focus_lane", "lane_summaries", "expiring_leases", "playbooks", "recommended_tools"],
    },
    "taskforge_project_feedback_preview": {
        "contract_name": "taskforge_project_feedback_preview_v1",
        "required_fields": ["status", "generated_at", "governance_score", "items", "apply_updates"],
    },
    "taskforge_inbox_batch_preview": {
        "contract_name": "taskforge_inbox_batch_preview_v1",
        "required_fields": ["status", "generated_at", "summary", "decisions"],
    },
    "wealthpulse_review": {
        "contract_name": "wealthpulse_review_v1",
        "required_fields": ["status", "generated_at", "since_days", "portfolio", "summary", "activity"],
    },
    "control_plane_operator_actions": {
        "contract_name": "control_plane_operator_actions_v1",
        "required_fields": ["status", "generated_at", "summary", "pending_approvals", "active_leases", "recovery_queue", "pending_kb_reconciliations", "staged_workflow_governance", "recommended_tools"],
    },
    "control_plane_guided_workflow": {
        "contract_name": "control_plane_guided_workflow_v1",
        "required_fields": ["status", "generated_at", "summary", "workflow_contract", "workflow_steps", "next_step", "recommended_sequence"],
    },
    "inspect_parent_approval_ledger": {
        "contract_name": "parent_approval_ledger_v1",
        "required_fields": ["status", "lane", "parent_run_id", "count", "items", "request_statuses"],
    },
    "inspect_parent_execution_receipts": {
        "contract_name": "parent_execution_receipts_v1",
        "required_fields": ["status", "lane", "parent_run_id", "count", "items"],
    },
}
CONTROLLED_EXECUTION_CONTRACT_EXPECTATIONS = {
    "execute_approved_parent_side_effects": {
        "contract_name": "approved_parent_side_effect_execution_v1",
        "execution_mode": "bounded_write",
        "approved_scope": "approved_parent_side_effects_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "summary_fields": ["status", "parent_run_id", "approved_side_effects", "applied_side_effects", "blocked_side_effects", "tool_calls", "execution_receipt"],
        "operator_tool_access": "approval_gated_write",
    },
    "execute_approved_parent_kb_reconcile": {
        "contract_name": "approved_parent_kb_reconcile_execution_v1",
        "execution_mode": "bounded_write",
        "approved_scope": "approved_parent_kb_reconcile_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "summary_fields": ["status", "parent_run_id", "approved_operations", "applied_operations", "blocked_operations", "result", "execution_receipt"],
        "operator_tool_access": "approval_gated_write",
    },
    "execute_approved_taskforge_inbox_batch_apply": {
        "contract_name": "approved_taskforge_inbox_batch_apply_execution_v1",
        "execution_mode": "bounded_write",
        "approved_scope": "approved_taskforge_inbox_batch_apply_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "summary_fields": ["status", "parent_run_id", "approved_operations", "applied_operations", "blocked_operations", "result", "execution_receipt"],
        "operator_tool_access": "approval_gated_write",
    },
    "cancel_parent_write_request": {
        "contract_name": "control_plane_write_request_cancellation_v1",
        "execution_mode": "governance_write",
        "approved_scope": "cancel_pending_parent_write_request_only",
        "required_inputs": ["request_id", "lane", "reason"],
        "summary_fields": ["status", "request_id", "lane", "parent_run_id", "cancellation_status", "lease_status", "reason"],
        "operator_tool_access": "governance_write",
    },
}
OPERATOR_WORKFLOW_SUMMARY_FIELD_EXPECTATIONS = {
    "control_plane_batch_governance": ["status", "summary", "recommended_focus_lane", "lane_summaries"],
    "control_plane_operator_actions": ["status", "generated_at", "summary", "recommended_tools"],
    "control_plane_guided_workflow": ["status", "summary", "next_step", "recommended_sequence"],
    "inspect_parent_approval_ledger": [],
    "inspect_parent_execution_receipts": [],
    "control_plane_operator_gate": ["status", "summary", "operator_summary"],
}
PARAMETERIZED_READ_CONTRACT_EXPECTATIONS = {
    "taskforge_project_review": {
        "contract_name": "taskforge_project_review_v1",
        "required_fields": ["status", "project", "control"],
        "required_inputs": ["project_id"],
        "missing_input_failure": {"status": "missing_input", "reason": "project_id_required"},
    },
    "taskforge_task_memory": {
        "contract_name": "taskforge_task_memory_v1",
        "required_fields": ["status", "task", "summary", "events"],
        "required_inputs": ["task_id"],
        "missing_input_failure": {"status": "missing_input", "reason": "task_id_required"},
    },
    "taskforge_task_execution_brief": {
        "contract_name": "taskforge_task_execution_brief_v1",
        "required_fields": ["status", "task", "next_action", "suggested_actions"],
        "required_inputs": ["task_id"],
        "missing_input_failure": {"status": "missing_input", "reason": "task_id_required"},
    },
}
SURFACE_COMPATIBILITY_LEVEL_ORDER = {
    "none": 0,
    "review_required": 1,
    "breaking": 2,
}


def _append_changed_field(changed_fields: list[str], field_name: str) -> None:
    if field_name not in changed_fields:
        changed_fields.append(field_name)


def _build_expected_client_contract(
    *,
    scoped_capability_profile: str = "",
    cockpit_name: str = "",
) -> dict:
    if scoped_capability_profile:
        return build_external_client_contract_payload(
            capability_profile=scoped_capability_profile,
            cockpit_name=str(cockpit_name or "").strip(),
        )
    return build_external_client_contract_payload()


def _build_expected_scoped_catalog(*, scoped_capability_profile: str = "", cockpit_name: str = "") -> dict:
    if not scoped_capability_profile:
        return {}
    return build_tool_catalog(
        capability_profile=scoped_capability_profile,
        cockpit_name=str(cockpit_name or "").strip(),
    )


def _build_scoped_tool_contract_expectations(
    *,
    scoped_capability_profile: str = "",
    cockpit_name: str = "",
) -> dict:
    if not scoped_capability_profile:
        return {
            "tool_names": set(),
            "forbidden_tool_names": set(),
            "contract_expectations": {},
        }
    expected_scoped_catalog = _build_expected_scoped_catalog(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=cockpit_name,
    )
    expected_tools = list(expected_scoped_catalog.get("tools", []) or [])
    tool_names = {
        str(tool.get("name", "") or "")
        for tool in expected_tools
        if str(tool.get("name", "") or "")
    }
    all_tool_names = {str(tool_spec.get("name", "") or "") for tool_spec in CONTROL_PLANE_TOOL_SPECS}
    contract_expectations = {}
    for tool in expected_tools:
        tool_name = str(tool.get("name", "") or "")
        if not tool_name:
            continue
        operator_surface = dict(tool.get("operator_surface") or {})
        expectation = {
            "contract_kind": "none",
            "contract_name": None,
            "required_fields": [],
            "tool_access": operator_surface.get("tool_access"),
        }
        shared_contract = dict(tool.get("shared_contract") or {})
        execution_contract = dict(tool.get("execution_contract") or {})
        if shared_contract:
            expectation.update(
                {
                    "contract_kind": "shared",
                    "contract_name": shared_contract.get("contract_name"),
                    "required_fields": list(shared_contract.get("required_fields") or []),
                }
            )
        elif execution_contract:
            expectation.update(
                {
                    "contract_kind": "execution",
                    "contract_name": execution_contract.get("contract_name"),
                    "execution_mode": execution_contract.get("execution_mode"),
                    "approved_scope": execution_contract.get("approved_scope"),
                    "required_inputs": list(execution_contract.get("required_inputs") or []),
                    "summary_fields": list(execution_contract.get("summary_fields") or []),
                }
            )
        contract_expectations[tool_name] = expectation
    return {
        "tool_names": tool_names,
        "forbidden_tool_names": all_tool_names - tool_names,
        "contract_expectations": contract_expectations,
    }


def _surface_diff_policy_map() -> dict[str, dict]:
    return {
        str(item.get("field") or ""): dict(item)
        for item in EXPECTED_SURFACE_COMPATIBILITY_SUMMARY.get("diff_policies", [])
    }


def _build_surface_diff_report(*, check_scope: str, client_contract: dict, changed_fields: list[str]) -> dict:
    policy_map = _surface_diff_policy_map()
    compatibility_level = "none"
    classified_changes = []
    for field_name in changed_fields:
        policy = policy_map.get(field_name) or {
            "field": field_name,
            "field_category": "unknown",
            "compatibility_level": "review_required",
        }
        classified_change = {
            "field": str(policy.get("field") or field_name),
            "field_category": str(policy.get("field_category") or "unknown"),
            "compatibility_level": str(policy.get("compatibility_level") or "review_required"),
        }
        classified_changes.append(classified_change)
        if SURFACE_COMPATIBILITY_LEVEL_ORDER[classified_change["compatibility_level"]] > SURFACE_COMPATIBILITY_LEVEL_ORDER[compatibility_level]:
            compatibility_level = classified_change["compatibility_level"]

    actual_manifest = dict(client_contract.get("surface_manifest") or {})
    return {
        "check_scope": check_scope,
        "status": "clean" if not classified_changes else "drifted",
        "surface_contract_family": str(EXPECTED_SURFACE_COMPATIBILITY_SUMMARY.get("surface_contract_family") or ""),
        "expected_version": str(EXPECTED_SURFACE_MANIFEST.get("surface_contract_version") or ""),
        "actual_version": str(actual_manifest.get("surface_contract_version") or ""),
        "compatibility_mode": str(EXPECTED_SURFACE_COMPATIBILITY_SUMMARY.get("compatibility_mode") or ""),
        "compatibility_level": compatibility_level,
        "changed_field_count": len(classified_changes),
        "changed_fields": classified_changes,
    }


def run_local_client_smoke(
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
    server_builder=None,
    emit=None,
    now=None,
) -> dict:
    """通过正式工具面执行一轮最小 client smoke。"""
    log = emit or (lambda _message: None)
    config = runtime_config or load_runtime_config()
    fact_db_path = str(((config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法执行 control-plane client smoke")

    normalized_profile = _normalize_profile(profile)
    normalized_max_gap_hours = _normalize_positive_int(max_gap_hours, default=28)
    now_fn = now or datetime.now

    build_server = server_builder or create_control_plane_server
    log("[control-plane-client-smoke] 构造本地控制平面镜像")
    server_kwargs = {
        "fact_db_path": fact_db_path,
        "fastmcp_cls": _CollectingFastMCP,
        "runtime_config": config,
    }
    if any(str(value or "").strip() for value in (principal_id, capability_profile, cockpit_name, session_id)):
        server_kwargs.update(
            {
                "principal_id": principal_id,
                "capability_profile": capability_profile,
                "cockpit_name": cockpit_name,
                "session_id": session_id,
            }
        )
    server = build_server(**server_kwargs)

    log("[control-plane-client-smoke] 调用 control_plane_about")
    about_payload, about_check = _run_check(
        server,
        tool_name="control_plane_about",
        invoker=lambda tool: tool(),
        evaluator=_evaluate_about_check,
    )

    log("[control-plane-client-smoke] 调用 list_control_plane_tools")
    catalog_payload, catalog_check = _run_check(
        server,
        tool_name="list_control_plane_tools",
        invoker=lambda tool: tool(),
        evaluator=_evaluate_catalog_check,
    )
    active_session = dict((catalog_payload or {}).get("active_session") or (about_payload or {}).get("active_session") or {})
    scoped_capability_profile = str(((active_session.get("principal") or {}).get("capability_profile", "") or capability_profile or "")).strip()
    is_hermes_scoped = scoped_capability_profile == "hermes_operator"
    is_workflow_scoped = scoped_capability_profile == "workflow_operator"

    snapshot_backlog_payload = None
    incomplete_trace_summary_payload = None
    taskforge_project_review_payload, taskforge_project_review_check = (None, None)
    taskforge_task_memory_payload = None
    taskforge_task_execution_brief_payload = None
    taskforge_inbox_payload, taskforge_inbox_check = (None, None)
    taskforge_dashboard_payload, taskforge_dashboard_check = (None, None)
    private_knowledge_base_search_payload, private_knowledge_base_search_check = (None, None)
    preview_taskforge_inbox_batch_apply_payload = None
    topic_research_history_payload, topic_research_history_check = (None, None)
    topic_research_run_detail_payload, topic_research_run_detail_check = (None, None)
    topic_research_findings_payload, topic_research_findings_check = (None, None)
    topic_watchlist_registry_payload, topic_watchlist_registry_check = (None, None)
    topic_research_kb_candidates_payload, topic_research_kb_candidates_check = (None, None)
    monthly_topic_landscape_status_payload, monthly_topic_landscape_status_check = (None, None)
    subsystem_inventory_payload, subsystem_inventory_check = (None, None)
    action_catalog_payload, action_catalog_check = (None, None)
    session_start_bundle_payload, session_start_bundle_check = (None, None)
    agent_cockpit_operator_brief_payload, agent_cockpit_operator_brief_check = (None, None)
    agent_cockpit_action_plan_preview_payload, agent_cockpit_action_plan_preview_check = (None, None)
    agent_cockpit_permission_explain_payload, agent_cockpit_permission_explain_check = (None, None)
    command_center_bundle_payload, command_center_bundle_check = (None, None)
    actuation_status_bundle_payload, actuation_status_bundle_check = (None, None)
    hotlist_status_bundle_payload, hotlist_status_bundle_check = (None, None)
    world_intelligence_frontdoor_bundle_payload, world_intelligence_frontdoor_bundle_check = (None, None)
    world_intelligence_event_detail_payload, world_intelligence_event_detail_check = (None, None)
    world_intelligence_unified_search_payload, world_intelligence_unified_search_check = (None, None)
    knowledge_frontdoor_bundle_payload, knowledge_frontdoor_bundle_check = (None, None)
    knowledge_views_bundle_payload, knowledge_views_bundle_check = (None, None)
    survival_pack_status_bundle_payload, survival_pack_status_bundle_check = (None, None)
    mail_triage_status_bundle_payload, mail_triage_status_bundle_check = (None, None)
    calendar_time_status_bundle_payload, calendar_time_status_bundle_check = (None, None)
    lifelog_skill_status_bundle_payload, lifelog_skill_status_bundle_check = (None, None)
    world_intelligence_maintenance_candidates_bundle_payload, world_intelligence_maintenance_candidates_bundle_check = (None, None)
    knowledge_maintenance_candidates_bundle_payload, knowledge_maintenance_candidates_bundle_check = (None, None)
    preview_hotlist_intake_payload, preview_hotlist_intake_check = (None, None)
    inspect_hotlist_intake_receipts_payload, inspect_hotlist_intake_receipts_check = (None, None)
    preview_world_intelligence_governance_actions_payload, preview_world_intelligence_governance_actions_check = (None, None)
    inspect_world_intelligence_governance_action_receipts_payload, inspect_world_intelligence_governance_action_receipts_check = (None, None)
    preview_world_intelligence_batch_actions_payload, preview_world_intelligence_batch_actions_check = (None, None)
    inspect_world_intelligence_batch_action_receipts_payload, inspect_world_intelligence_batch_action_receipts_check = (None, None)
    preview_knowledge_governance_decisions_payload, preview_knowledge_governance_decisions_check = (None, None)
    inspect_knowledge_governance_receipts_payload, inspect_knowledge_governance_receipts_check = (None, None)

    log("[control-plane-client-smoke] 调用 subsystem_inventory")
    subsystem_inventory_payload, subsystem_inventory_check = _run_check(
        server,
        tool_name="subsystem_inventory",
        invoker=lambda tool: tool(),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="subsystem_inventory",
            contract_name="control_plane_subsystem_registry_v1",
            required_fields=["status", "contract_name", "subsystems", "summary"],
        ),
    )
    log("[control-plane-client-smoke] 调用 action_catalog")
    action_catalog_payload, action_catalog_check = _run_check(
        server,
        tool_name="action_catalog",
        invoker=lambda tool: tool(),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="action_catalog",
            contract_name="control_plane_action_catalog_v1",
            required_fields=["status", "contract_name", "capabilities", "summary", "next_safe_actions"],
        ),
    )
    log("[control-plane-client-smoke] 调用 session_start_bundle")
    session_start_bundle_payload, session_start_bundle_check = _run_check(
        server,
        tool_name="session_start_bundle",
        invoker=lambda tool: tool(limit=1, max_gap_hours=normalized_max_gap_hours),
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
    )
    log("[control-plane-client-smoke] 调用 agent_cockpit_operator_brief")
    agent_cockpit_operator_brief_payload, agent_cockpit_operator_brief_check = _run_check(
        server,
        tool_name="agent_cockpit_operator_brief",
        invoker=lambda tool: tool(limit=3, focus="all"),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_operator_brief",
            contract_name="agent_cockpit_operator_brief_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_operator_brief"]["required_fields"],
        ),
    )
    log("[control-plane-client-smoke] 调用 agent_cockpit_action_plan_preview")
    agent_cockpit_action_plan_preview_payload, agent_cockpit_action_plan_preview_check = _run_check(
        server,
        tool_name="agent_cockpit_action_plan_preview",
        invoker=lambda tool: tool(user_intent="帮我处理今天的热点", max_steps=3),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_action_plan_preview",
            contract_name="agent_cockpit_action_plan_preview_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_action_plan_preview"]["required_fields"],
        ),
    )
    log("[control-plane-client-smoke] 调用 agent_cockpit_permission_explain")
    agent_cockpit_permission_explain_payload, agent_cockpit_permission_explain_check = _run_check(
        server,
        tool_name="agent_cockpit_permission_explain",
        invoker=lambda tool: tool(include_hidden=False, focus="all"),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="agent_cockpit_permission_explain",
            contract_name="agent_cockpit_permission_explain_v1",
            required_fields=PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["agent_cockpit_permission_explain"]["required_fields"],
        ),
    )

    if is_hermes_scoped:
        log("[control-plane-client-smoke] 调用 command_center_bundle")
        command_center_bundle_payload, command_center_bundle_check = _run_check(
            server,
            tool_name="command_center_bundle",
            invoker=lambda tool: tool(limit=1, max_gap_hours=normalized_max_gap_hours),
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
        )
        log("[control-plane-client-smoke] 调用 actuation_status_bundle")
        actuation_status_bundle_payload, actuation_status_bundle_check = _run_check(
            server,
            tool_name="actuation_status_bundle",
            invoker=lambda tool: tool(limit=5),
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
        )
        log("[control-plane-client-smoke] 调用 private_knowledge_base_search")
        private_knowledge_base_search_payload, private_knowledge_base_search_check = _run_check(
            server,
            tool_name="private_knowledge_base_search",
            invoker=lambda tool: tool("control plane cockpit", top_k=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="private_knowledge_base_search",
                contract_name="private_knowledge_base_search_v1",
                required_fields=["status", "query", "result_count", "results"],
            ),
        )
        log("[control-plane-client-smoke] 调用 world_intelligence_event_detail")
        world_intelligence_event_detail_payload, world_intelligence_event_detail_check = _run_check(
            server,
            tool_name="world_intelligence_event_detail",
            invoker=lambda tool: tool(event_id="wi-smoke"),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_event_detail",
                contract_name="world_intelligence_event_detail_v1",
                required_fields=["status", "event_id", "event", "ai_suggestions_state"],
            ),
        )
        log("[control-plane-client-smoke] 调用 world_intelligence_unified_search")
        world_intelligence_unified_search_payload, world_intelligence_unified_search_check = _run_check(
            server,
            tool_name="world_intelligence_unified_search",
            invoker=lambda tool: tool(query="smoke", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_unified_search",
                contract_name="world_intelligence_unified_search_v1",
                required_fields=["status", "query", "events", "knowledge_objects", "documents"],
            ),
        )
        log("[control-plane-client-smoke] 调用 knowledge_views_bundle")
        knowledge_views_bundle_payload, knowledge_views_bundle_check = _run_check(
            server,
            tool_name="knowledge_views_bundle",
            invoker=lambda tool: tool(view_id="", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_views_bundle",
                contract_name="knowledge_views_bundle_v1",
                required_fields=["status", "registered_views"],
            ),
        )
        log("[control-plane-client-smoke] 调用 topic_research_history")
        topic_research_history_payload, topic_research_history_check = _run_check(
            server,
            tool_name="topic_research_history",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_research_history",
                contract_name="topic_research_history_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 topic_research_run_detail")
        topic_research_run_detail_payload, topic_research_run_detail_check = _run_check(
            server,
            tool_name="topic_research_run_detail",
            invoker=lambda tool: tool(),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_research_run_detail",
                contract_name="topic_research_run_detail_v1",
                required_fields=["status", "run"],
                required_inputs=["run_id"],
                missing_input_failure={"status": "missing_input", "reason": "run_id_required"},
                allow_missing_input=True,
            ),
        )
        log("[control-plane-client-smoke] 调用 topic_research_findings")
        topic_research_findings_payload, topic_research_findings_check = _run_check(
            server,
            tool_name="topic_research_findings",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_research_findings",
                contract_name="topic_research_findings_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 topic_watchlist_registry")
        topic_watchlist_registry_payload, topic_watchlist_registry_check = _run_check(
            server,
            tool_name="topic_watchlist_registry",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_watchlist_registry",
                contract_name="topic_watchlist_registry_v1",
                required_fields=["status", "watchlist_set", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 topic_research_kb_candidates")
        topic_research_kb_candidates_payload, topic_research_kb_candidates_check = _run_check(
            server,
            tool_name="topic_research_kb_candidates",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="topic_research_kb_candidates",
                contract_name="topic_research_kb_candidates_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 monthly_topic_landscape_status")
        monthly_topic_landscape_status_payload, monthly_topic_landscape_status_check = _run_check(
            server,
            tool_name="monthly_topic_landscape_status",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="monthly_topic_landscape_status",
                contract_name="monthly_topic_landscape_status_v1",
                required_fields=["status", "count", "items"],
            ),
        )
    elif is_workflow_scoped:
        log("[control-plane-client-smoke] 调用 world_intelligence_maintenance_candidates_bundle")
        world_intelligence_maintenance_candidates_bundle_payload, world_intelligence_maintenance_candidates_bundle_check = _run_check(
            server,
            tool_name="world_intelligence_maintenance_candidates_bundle",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_maintenance_candidates_bundle",
                contract_name="world_intelligence_maintenance_candidates_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "summary",
                    "duplicate_candidates_open",
                    "governance_suggestions_suggested",
                    "low_signal_unread_candidates",
                    "followup_worthy_candidates",
                    "worker_backlog",
                    "recommended_actions",
                ],
            ),
        )
        log("[control-plane-client-smoke] 调用 knowledge_maintenance_candidates_bundle")
        knowledge_maintenance_candidates_bundle_payload, knowledge_maintenance_candidates_bundle_check = _run_check(
            server,
            tool_name="knowledge_maintenance_candidates_bundle",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_maintenance_candidates_bundle",
                contract_name="knowledge_maintenance_candidates_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "generated_at",
                    "summary",
                    "candidate_knowledge_objects",
                    "promotable_candidates",
                    "hold_candidates",
                    "reject_candidates",
                    "processing_backlog",
                    "search_health",
                    "wiki_health",
                    "index_health",
                    "recommended_actions",
                ],
            ),
        )
        log("[control-plane-client-smoke] 调用 preview_hotlist_intake")
        preview_hotlist_intake_payload, preview_hotlist_intake_check = _run_check(
            server,
            tool_name="preview_hotlist_intake",
            invoker=lambda tool: tool(items=[{"source_platform": "weibo", "source_item_id": "smoke-1", "title_original": "smoke"}]),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_hotlist_intake",
                contract_name="preview_hotlist_intake_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
        )
        log("[control-plane-client-smoke] 调用 inspect_hotlist_intake_receipts")
        inspect_hotlist_intake_receipts_payload, inspect_hotlist_intake_receipts_check = _run_check(
            server,
            tool_name="inspect_hotlist_intake_receipts",
            invoker=lambda tool: tool(request_id="smoke-hotlist-001", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_hotlist_intake_receipts",
                contract_name="inspect_hotlist_intake_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 preview_world_intelligence_governance_actions")
        preview_world_intelligence_governance_actions_payload, preview_world_intelligence_governance_actions_check = _run_check(
            server,
            tool_name="preview_world_intelligence_governance_actions",
            invoker=lambda tool: tool(actions=[{"action_type": "reclassify", "event_id": "wi-smoke", "expected_event_version": 1, "new_category": "smoke", "reason": "smoke", "operator_note": "smoke"}]),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_world_intelligence_governance_actions",
                contract_name="preview_world_intelligence_governance_actions_v1",
                required_fields=["status", "lane", "request_id", "preview", "approval_request", "approval_verdict", "execution_lease"],
                expected_tool_access="approval_request",
            ),
        )
        log("[control-plane-client-smoke] 调用 inspect_world_intelligence_governance_action_receipts")
        inspect_world_intelligence_governance_action_receipts_payload, inspect_world_intelligence_governance_action_receipts_check = _run_check(
            server,
            tool_name="inspect_world_intelligence_governance_action_receipts",
            invoker=lambda tool: tool(request_id="smoke-wi-governance-001", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_world_intelligence_governance_action_receipts",
                contract_name="inspect_world_intelligence_governance_action_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 preview_world_intelligence_batch_actions")
        preview_world_intelligence_batch_actions_payload, preview_world_intelligence_batch_actions_check = _run_check(
            server,
            tool_name="preview_world_intelligence_batch_actions",
            invoker=lambda tool: tool(actions=[{"action_type": "mark_read", "event_id": "wi-1"}]),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_world_intelligence_batch_actions",
                contract_name="preview_world_intelligence_batch_actions_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
        )
        log("[control-plane-client-smoke] 调用 inspect_world_intelligence_batch_action_receipts")
        inspect_world_intelligence_batch_action_receipts_payload, inspect_world_intelligence_batch_action_receipts_check = _run_check(
            server,
            tool_name="inspect_world_intelligence_batch_action_receipts",
            invoker=lambda tool: tool(request_id="smoke-wi-batch-001", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_world_intelligence_batch_action_receipts",
                contract_name="inspect_world_intelligence_batch_action_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 preview_knowledge_governance_decisions")
        preview_knowledge_governance_decisions_payload, preview_knowledge_governance_decisions_check = _run_check(
            server,
            tool_name="preview_knowledge_governance_decisions",
            invoker=lambda tool: tool(decisions=[{"knowledge_id": "claim-1", "decision": "promote"}]),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="preview_knowledge_governance_decisions",
                contract_name="preview_knowledge_governance_decisions_v1",
                required_fields=["status", "mode", "summary", "items"],
                expected_tool_access="preview_only",
            ),
        )
        log("[control-plane-client-smoke] 调用 inspect_knowledge_governance_receipts")
        inspect_knowledge_governance_receipts_payload, inspect_knowledge_governance_receipts_check = _run_check(
            server,
            tool_name="inspect_knowledge_governance_receipts",
            invoker=lambda tool: tool(request_id="smoke-kgov-001", limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="inspect_knowledge_governance_receipts",
                contract_name="inspect_knowledge_governance_receipts_v1",
                required_fields=["status", "count", "items"],
            ),
        )
    else:
        log("[control-plane-client-smoke] 调用 command_center_bundle")
        command_center_bundle_payload, command_center_bundle_check = _run_check(
            server,
            tool_name="command_center_bundle",
            invoker=lambda tool: tool(limit=1, max_gap_hours=normalized_max_gap_hours),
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
        )
        log("[control-plane-client-smoke] 调用 actuation_status_bundle")
        actuation_status_bundle_payload, actuation_status_bundle_check = _run_check(
            server,
            tool_name="actuation_status_bundle",
            invoker=lambda tool: tool(limit=5),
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
        )
        log("[control-plane-client-smoke] 调用 hotlist_status_bundle")
        hotlist_status_bundle_payload, hotlist_status_bundle_check = _run_check(
            server,
            tool_name="hotlist_status_bundle",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="hotlist_status_bundle",
                contract_name="hotlist_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "source_sites", "anomalies", "recent_samples"],
            ),
        )
        log("[control-plane-client-smoke] 调用 world_intelligence_frontdoor_bundle")
        world_intelligence_frontdoor_bundle_payload, world_intelligence_frontdoor_bundle_check = _run_check(
            server,
            tool_name="world_intelligence_frontdoor_bundle",
            invoker=lambda tool: tool(limit=1),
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
        )
        log("[control-plane-client-smoke] 调用 world_intelligence_maintenance_candidates_bundle")
        world_intelligence_maintenance_candidates_bundle_payload, world_intelligence_maintenance_candidates_bundle_check = _run_check(
            server,
            tool_name="world_intelligence_maintenance_candidates_bundle",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="world_intelligence_maintenance_candidates_bundle",
                contract_name="world_intelligence_maintenance_candidates_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "summary",
                    "duplicate_candidates_open",
                    "governance_suggestions_suggested",
                    "low_signal_unread_candidates",
                    "followup_worthy_candidates",
                    "worker_backlog",
                    "recommended_actions",
                ],
            ),
        )
        log("[control-plane-client-smoke] 调用 knowledge_frontdoor_bundle")
        knowledge_frontdoor_bundle_payload, knowledge_frontdoor_bundle_check = _run_check(
            server,
            tool_name="knowledge_frontdoor_bundle",
            invoker=lambda tool: tool(limit=1),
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
        )
        log("[control-plane-client-smoke] 调用 knowledge_maintenance_candidates_bundle")
        knowledge_maintenance_candidates_bundle_payload, knowledge_maintenance_candidates_bundle_check = _run_check(
            server,
            tool_name="knowledge_maintenance_candidates_bundle",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="knowledge_maintenance_candidates_bundle",
                contract_name="knowledge_maintenance_candidates_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "write_mode",
                    "generated_at",
                    "summary",
                    "candidate_knowledge_objects",
                    "promotable_candidates",
                    "hold_candidates",
                    "reject_candidates",
                    "processing_backlog",
                    "search_health",
                    "wiki_health",
                    "index_health",
                    "recommended_actions",
                ],
            ),
        )
        log("[control-plane-client-smoke] 调用 survival_pack_status_bundle")
        survival_pack_status_bundle_payload, survival_pack_status_bundle_check = _run_check(
            server,
            tool_name="survival_pack_status_bundle",
            invoker=lambda tool: tool(),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="survival_pack_status_bundle",
                contract_name="survival_pack_status_bundle_v1",
                required_fields=[
                    "status",
                    "surface",
                    "generated_at",
                    "recovery_readiness",
                    "blocking_missing_keys",
                    "advisory_missing_keys",
                    "restore_manifest",
                    "recovery_entrypoints",
                    "recommended_next_steps",
                ],
            ),
        )
        log("[control-plane-client-smoke] 调用 mail_triage_status_bundle")
        mail_triage_status_bundle_payload, mail_triage_status_bundle_check = _run_check(
            server,
            tool_name="mail_triage_status_bundle",
            invoker=lambda tool: tool(limit=1, unread_only=True),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="mail_triage_status_bundle",
                contract_name="mail_triage_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "triage_results", "action_candidates", "recommended_next_steps"],
                expected_tool_access="preview_only",
            ),
        )
        log("[control-plane-client-smoke] 调用 calendar_time_status_bundle")
        calendar_time_status_bundle_payload, calendar_time_status_bundle_check = _run_check(
            server,
            tool_name="calendar_time_status_bundle",
            invoker=lambda tool: tool(),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="calendar_time_status_bundle",
                contract_name="calendar_time_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "summary", "free_busy", "calendar", "time_allocation", "recommended_next_steps"],
            ),
        )
        log("[control-plane-client-smoke] 调用 lifelog_skill_status_bundle")
        lifelog_skill_status_bundle_payload, lifelog_skill_status_bundle_check = _run_check(
            server,
            tool_name="lifelog_skill_status_bundle",
            invoker=lambda tool: tool(),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="lifelog_skill_status_bundle",
                contract_name="lifelog_skill_status_bundle_v1",
                required_fields=["status", "surface", "write_mode", "generated_at", "target_date", "summary", "items", "top_topics", "recommended_next_steps"],
            ),
        )
        log("[control-plane-client-smoke] 调用 taskforge_dashboard")
        taskforge_dashboard_payload, taskforge_dashboard_check = _run_check(
            server,
            tool_name="taskforge_dashboard",
            invoker=lambda tool: tool(limit=1, since_days=7),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="taskforge_dashboard",
                contract_name="taskforge_dashboard_v1",
                required_fields=["status", "generated_at", "drift_alerts"],
            ),
        )

        log("[control-plane-client-smoke] 调用 taskforge_project_review")
        taskforge_project_review_payload, taskforge_project_review_check = _run_project_review_check(
            server,
            project_review_probe_id=project_review_probe_id,
        )

        log("[control-plane-client-smoke] 调用 taskforge_inbox")
        taskforge_inbox_payload, taskforge_inbox_check = _run_check(
            server,
            tool_name="taskforge_inbox",
            invoker=lambda tool: tool(limit=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="taskforge_inbox",
                contract_name="taskforge_inbox_v1",
                required_fields=["status", "summary", "items"],
            ),
        )
        log("[control-plane-client-smoke] 调用 private_knowledge_base_search")
        private_knowledge_base_search_payload, private_knowledge_base_search_check = _run_check(
            server,
            tool_name="private_knowledge_base_search",
            invoker=lambda tool: tool("control plane cockpit", top_k=1),
            evaluator=lambda payload: _evaluate_primary_contract_check(
                payload,
                tool_name="private_knowledge_base_search",
                contract_name="private_knowledge_base_search_v1",
                required_fields=["status", "query", "result_count", "results"],
            ),
        )

    log(f"[control-plane-client-smoke] 调用 control_plane_operator_gate (profile={normalized_profile})")
    gate_payload, gate_check = _run_check(
        server,
        tool_name="control_plane_operator_gate",
        invoker=lambda tool: tool(profile=normalized_profile, max_gap_hours=normalized_max_gap_hours),
        evaluator=_evaluate_gate_check,
    )

    checks = [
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
                private_knowledge_base_search_check,
                world_intelligence_event_detail_check,
                world_intelligence_unified_search_check,
                knowledge_views_bundle_check,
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
    summary = _build_summary(checks=checks, gate_payload=gate_payload)
    log(
        "[control-plane-client-smoke] 总结: "
        f"{summary['overall_status']} "
        f"(checks={summary['check_status']}, gate={summary['gate_status']})"
    )
    result = {
        "status": "ok",
        "contract_name": LOCAL_CLIENT_SMOKE_REPORT_CONTRACT_NAME,
        "fact_db_path": fact_db_path,
        "profile": normalized_profile,
        "max_gap_hours": normalized_max_gap_hours,
        "summary": summary,
        "checks": checks,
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
            "world_intelligence_event_detail": world_intelligence_event_detail_payload,
            "world_intelligence_unified_search": world_intelligence_unified_search_payload,
            "knowledge_views_bundle": knowledge_views_bundle_payload,
        },
        "topic_research_contracts": {
            "topic_research_history": topic_research_history_payload,
            "topic_research_run_detail": topic_research_run_detail_payload,
            "topic_research_findings": topic_research_findings_payload,
            "topic_watchlist_registry": topic_watchlist_registry_payload,
            "topic_research_kb_candidates": topic_research_kb_candidates_payload,
            "monthly_topic_landscape_status": monthly_topic_landscape_status_payload,
        },
        "action_contracts": {
            "preview_taskforge_inbox_batch_apply": preview_taskforge_inbox_batch_apply_payload,
            "preview_hotlist_intake": preview_hotlist_intake_payload,
            "inspect_hotlist_intake_receipts": inspect_hotlist_intake_receipts_payload,
            "preview_world_intelligence_governance_actions": preview_world_intelligence_governance_actions_payload,
            "inspect_world_intelligence_governance_action_receipts": inspect_world_intelligence_governance_action_receipts_payload,
            "preview_world_intelligence_batch_actions": preview_world_intelligence_batch_actions_payload,
            "inspect_world_intelligence_batch_action_receipts": inspect_world_intelligence_batch_action_receipts_payload,
            "preview_knowledge_governance_decisions": preview_knowledge_governance_decisions_payload,
            "inspect_knowledge_governance_receipts": inspect_knowledge_governance_receipts_payload,
        },
        "gate": gate_payload,
        "contract_freeze": build_external_client_contract_freeze_payload(transport="local"),
        "execute_retry_safety_policy": build_execute_retry_safety_policy_payload(),
    }
    if write_report:
        report_path = _write_client_smoke_report(
            result,
            fact_db_path=fact_db_path,
            profile=normalized_profile,
            now=now_fn(),
        )
        result["report_path"] = str(report_path)
        log(f"[control-plane-client-smoke] 已写入报告: {report_path}")
    if write_freeze_report:
        freeze_report_path = _write_external_client_contract_freeze_report(
            payload=result["contract_freeze"],
            fact_db_path=fact_db_path,
            transport="local",
            profile=normalized_profile,
            now=now_fn(),
        )
        result["contract_freeze_report_path"] = str(freeze_report_path)
        log(f"[control-plane-client-smoke] 已写入 contract freeze: {freeze_report_path}")
    result["operator_summary"] = _build_operator_summary(
        summary=summary,
        gate_payload=gate_payload,
        report_path=result.get("report_path"),
    )
    return result


def main() -> None:
    """执行 control-plane 正式工具面 client smoke。"""
    parser = argparse.ArgumentParser(description="solo-agent control-plane client smoke")
    parser.add_argument("--profile", choices=sorted(SMOKE_PROFILES), default="metadata-only", help="使用固定 gate profile")
    parser.add_argument("--max-gap-hours", type=int, default=28, help="允许最近一次成功 legacy daily-briefing 距今的最大小时数")
    parser.add_argument("--project-review-probe-id", default="", help="显式指定 taskforge_project_review 的 probe project_id，避免依赖 project_controls 自动发现")
    parser.add_argument("--write-report", action="store_true", help="把 client smoke 结果写入默认 artifact 目录")
    parser.add_argument("--write-freeze-report", action="store_true", help="额外写出 external cockpit contract freeze 报告")
    parser.add_argument("--no-strict", action="store_true", help="即使 client smoke 结果不是 passed 也返回 0，仅输出结果")
    add_session_scope_arguments(parser)
    args = parser.parse_args()
    session_scope = resolve_session_scope_args(args)

    result = run_local_client_smoke(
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


def _run_check(server, *, tool_name: str, invoker, evaluator):
    tool_entry = server.tools.get(tool_name)
    if tool_entry is None:
        return None, {
            "tool": tool_name,
            "status": "missing_tool",
            "ok": False,
            "summary": {},
            "issues": ["tool_not_registered"],
        }
    try:
        payload = invoker(tool_entry["func"])
    except Exception as exc:
        return None, {
            "tool": tool_name,
            "status": "error",
            "ok": False,
            "summary": {},
            "issues": [f"tool_execution_failed:{type(exc).__name__}", str(exc)],
        }
    return payload, evaluator(payload)


def _evaluate_about_check(payload: dict) -> dict:
    active_session = dict(payload.get("active_session") or {})
    scoped_capability_profile = str(((active_session.get("principal") or {}).get("capability_profile", "") or ""))
    scoped_cockpit_name = str(((active_session.get("session") or {}).get("cockpit_name", "") or ""))
    scoped_expectations = _build_scoped_tool_contract_expectations(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=scoped_cockpit_name,
    )
    expected_scoped_tools = set(scoped_expectations["tool_names"])
    tool_names = {str(item or "") for item in list(payload.get("tool_names") or [])}
    missing_scoped_tools = sorted(expected_scoped_tools - tool_names)
    forbidden_scoped_tools = (
        sorted(scoped_expectations["forbidden_tool_names"] & tool_names)
        if expected_scoped_tools
        else []
    )
    expected_client_contract = _build_expected_client_contract(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=scoped_cockpit_name,
    )
    summary = {
        "stage": payload.get("stage"),
        "tool_count": payload.get("tool_count"),
        "fact_db_configured": payload.get("fact_db_configured"),
        "client_contract_name": str(((payload.get("client_contract") or {}).get("contract_name", "") or "")),
        "default_cockpit_profile": str(((payload.get("client_contract") or {}).get("default_cockpit_profile", "") or "")),
        "surface_manifest_contract": str((((payload.get("client_contract") or {}).get("surface_manifest") or {}).get("manifest_contract_name", "") or "")),
        "surface_manifest_version": str((((payload.get("client_contract") or {}).get("surface_manifest") or {}).get("surface_contract_version", "") or "")),
        "compatibility_summary_contract": str((((payload.get("client_contract") or {}).get("compatibility_summary") or {}).get("summary_contract_name", "") or "")),
        "operator_workflow_tools": list(((payload.get("client_contract") or {}).get("operator_workflow_tools") or [])),
        "operator_workflow_sequence": list(((payload.get("client_contract") or {}).get("operator_workflow_sequence") or [])),
        "write_governance_tools": list(((payload.get("client_contract") or {}).get("write_governance_tools") or [])),
        "scoped_capability_profile": scoped_capability_profile,
        "required_scoped_tools_present": not missing_scoped_tools,
        "missing_scoped_tools": missing_scoped_tools,
        "forbidden_scoped_tools_present": bool(forbidden_scoped_tools),
        "forbidden_scoped_tools": forbidden_scoped_tools,
    }
    issues = []
    changed_fields: list[str] = []
    if str(payload.get("status", "")) != "ok":
        issues.append("about_status_not_ok")
    if payload.get("stage") != CONTROL_PLANE_STAGE:
        issues.append(f"stage_mismatch:{payload.get('stage')}")
    if expected_scoped_tools:
        if payload.get("tool_count") != len(expected_scoped_tools):
            issues.append(f"scoped_tool_count_mismatch:{payload.get('tool_count')}")
        if missing_scoped_tools:
            issues.append(f"hermes_scoped_tools_missing:{','.join(missing_scoped_tools)}")
        if forbidden_scoped_tools:
            issues.append(f"hermes_forbidden_tools_present:{','.join(forbidden_scoped_tools)}")
    elif payload.get("tool_count") != EXPECTED_TOOL_COUNT:
        issues.append(f"tool_count_mismatch:{payload.get('tool_count')}")
    if payload.get("fact_db_configured") is not True:
        issues.append("fact_db_not_configured")
    client_contract = dict(payload.get("client_contract") or {})
    if client_contract.get("contract_name") != EXTERNAL_CLIENT_CONTRACT_NAME:
        issues.append(f"about_client_contract_mismatch:{client_contract.get('contract_name')}")
        _append_changed_field(changed_fields, "contract_name")
    if list(client_contract.get("primary_cockpit_tools") or []) != list(expected_client_contract.get("primary_cockpit_tools") or []):
        issues.append("about_primary_cockpit_tools_mismatch")
        _append_changed_field(changed_fields, "primary_cockpit_tools")
    if str(client_contract.get("default_cockpit_profile", "") or "") != str(expected_client_contract.get("default_cockpit_profile", "") or ""):
        issues.append("about_default_cockpit_profile_mismatch")
        _append_changed_field(changed_fields, "default_cockpit_profile")
    if dict(client_contract.get("cockpit_inventory") or {}) != dict(expected_client_contract.get("cockpit_inventory") or {}):
        issues.append("about_cockpit_inventory_mismatch")
        _append_changed_field(changed_fields, "cockpit_inventory")
    if list(client_contract.get("parameterized_read_tools") or []) != list(expected_client_contract.get("parameterized_read_tools") or []):
        issues.append("about_parameterized_read_tools_mismatch")
        _append_changed_field(changed_fields, "parameterized_read_tools")
    if list(client_contract.get("operator_workflow_tools") or []) != list(expected_client_contract.get("operator_workflow_tools") or []):
        issues.append("about_operator_workflow_tools_mismatch")
        _append_changed_field(changed_fields, "operator_workflow_tools")
    if list(client_contract.get("operator_workflow_sequence") or []) != list(expected_client_contract.get("operator_workflow_sequence") or []):
        issues.append("about_operator_workflow_sequence_mismatch")
        _append_changed_field(changed_fields, "operator_workflow_sequence")
    if list(client_contract.get("write_governance_tools") or []) != list(expected_client_contract.get("write_governance_tools") or []):
        issues.append("about_write_governance_tools_mismatch")
        _append_changed_field(changed_fields, "write_governance_tools")
    if dict(client_contract.get("write_lane_inventory") or {}) != EXPECTED_WRITE_LANE_INVENTORY:
        issues.append("about_write_lane_inventory_mismatch")
        _append_changed_field(changed_fields, "write_lane_inventory")
    if dict(client_contract.get("surface_manifest") or {}) != EXPECTED_SURFACE_MANIFEST:
        issues.append("about_surface_manifest_mismatch")
        _append_changed_field(changed_fields, "surface_manifest")
    if dict(client_contract.get("compatibility_summary") or {}) != EXPECTED_SURFACE_COMPATIBILITY_SUMMARY:
        issues.append("about_compatibility_summary_mismatch")
        _append_changed_field(changed_fields, "compatibility_summary")
    if dict(client_contract.get("capability_policy") or {}) != EXPECTED_CAPABILITY_POLICY:
        issues.append("about_capability_policy_mismatch")
        _append_changed_field(changed_fields, "capability_policy")
    if dict(client_contract.get("quota_registry") or {}) != EXPECTED_QUOTA_REGISTRY:
        issues.append("about_quota_registry_mismatch")
        _append_changed_field(changed_fields, "quota_registry")
    if dict(client_contract.get("write_lifecycle_policy") or {}) != build_control_plane_write_lifecycle_policy():
        issues.append("about_write_lifecycle_policy_mismatch")
        _append_changed_field(changed_fields, "write_lifecycle_policy")
    if dict(client_contract.get("capability_profiles") or {}) != dict(expected_client_contract.get("capability_profiles") or {}):
        issues.append("about_capability_profiles_mismatch")
        _append_changed_field(changed_fields, "capability_profiles")
    if dict(client_contract.get("cockpit_registry") or {}) != dict(expected_client_contract.get("cockpit_registry") or {}):
        issues.append("about_cockpit_registry_mismatch")
        _append_changed_field(changed_fields, "cockpit_registry")
    required_about_fields = list(client_contract.get("required_about_fields") or [])
    if "operator_surface" not in required_about_fields:
        issues.append("about_required_fields_missing_operator_surface")
        _append_changed_field(changed_fields, "required_about_fields")
    if "client_contract" not in required_about_fields:
        issues.append("about_required_fields_missing_client_contract")
        _append_changed_field(changed_fields, "required_about_fields")
    return {
        "tool": "control_plane_about",
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "diff_report": _build_surface_diff_report(
            check_scope="about",
            client_contract=client_contract,
            changed_fields=changed_fields,
        ),
        "issues": issues,
    }


def _evaluate_catalog_check(payload: dict) -> dict:
    tool_names = {tool.get("name") for tool in payload.get("tools", [])}
    helper_tools = {tool.get("name"): dict(tool) for tool in payload.get("tools", [])}
    active_session = dict(payload.get("active_session") or {})
    scoped_capability_profile = str(((active_session.get("principal") or {}).get("capability_profile", "") or ""))
    scoped_cockpit_name = str(((active_session.get("session") or {}).get("cockpit_name", "") or ""))
    expected_scoped_catalog = _build_expected_scoped_catalog(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=scoped_cockpit_name,
    )
    scoped_expectations = _build_scoped_tool_contract_expectations(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=scoped_cockpit_name,
    )
    expected_scoped_tools = set(scoped_expectations["tool_names"])
    normalized_tool_names = {str(name or "") for name in tool_names}
    missing_scoped_tools = sorted(expected_scoped_tools - normalized_tool_names)
    forbidden_scoped_tools = (
        sorted(scoped_expectations["forbidden_tool_names"] & normalized_tool_names)
        if expected_scoped_tools
        else []
    )
    expected_client_contract = _build_expected_client_contract(
        scoped_capability_profile=scoped_capability_profile,
        cockpit_name=scoped_cockpit_name,
    )
    expected_tool_entries = {
        str(tool.get("name", "") or ""): dict(tool)
        for tool in list(expected_scoped_catalog.get("tools", []) or [])
    }
    summary = {
        "tool_count": payload.get("tool_count"),
        "risk_levels": payload.get("risk_levels", []),
        "risk_tiers": payload.get("risk_tiers", []),
        "has_preview_taskforge_inbox_batch_apply": "preview_taskforge_inbox_batch_apply" in tool_names,
        "has_control_plane_operator_gate": "control_plane_operator_gate" in tool_names,
        "client_contract_name": str(((payload.get("client_contract") or {}).get("contract_name", "") or "")),
        "default_cockpit_profile": str(((payload.get("client_contract") or {}).get("default_cockpit_profile", "") or "")),
        "surface_manifest_contract": str((((payload.get("client_contract") or {}).get("surface_manifest") or {}).get("manifest_contract_name", "") or "")),
        "surface_manifest_version": str((((payload.get("client_contract") or {}).get("surface_manifest") or {}).get("surface_contract_version", "") or "")),
        "compatibility_summary_contract": str((((payload.get("client_contract") or {}).get("compatibility_summary") or {}).get("summary_contract_name", "") or "")),
        "operator_workflow_tools": list(((payload.get("client_contract") or {}).get("operator_workflow_tools") or [])),
        "operator_workflow_sequence": list(((payload.get("client_contract") or {}).get("operator_workflow_sequence") or [])),
        "write_governance_tools": list(((payload.get("client_contract") or {}).get("write_governance_tools") or [])),
        "scoped_capability_profile": scoped_capability_profile,
        "required_scoped_tools_present": not missing_scoped_tools,
        "missing_scoped_tools": missing_scoped_tools,
        "forbidden_scoped_tools_present": bool(forbidden_scoped_tools),
        "forbidden_scoped_tools": forbidden_scoped_tools,
    }
    issues = []
    changed_fields: list[str] = []
    if str(payload.get("status", "")) != "ok":
        issues.append("catalog_status_not_ok")
    if expected_scoped_tools:
        if payload.get("tool_count") != len(expected_scoped_tools):
            issues.append(f"catalog_scoped_tool_count_mismatch:{payload.get('tool_count')}")
        scoped_risk_levels = sorted({
            tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS
            if tool["name"] in expected_scoped_tools
        })
        scoped_risk_tiers = sorted(
            {
                str(tool.get("risk_level") or "")
                for tool in CONTROL_PLANE_TOOL_SPECS
                if tool["name"] in expected_scoped_tools and str(tool.get("risk_level") or "")
            }
        )
    elif payload.get("tool_count") != EXPECTED_TOOL_COUNT:
        issues.append(f"catalog_tool_count_mismatch:{payload.get('tool_count')}")
        scoped_risk_levels = EXPECTED_RISK_LEVELS
        scoped_risk_tiers = EXPECTED_RISK_TIERS
    else:
        scoped_risk_levels = EXPECTED_RISK_LEVELS
        scoped_risk_tiers = EXPECTED_RISK_TIERS
    if list(payload.get("risk_levels", [])) != scoped_risk_levels:
        issues.append(f"catalog_risk_levels_mismatch:{payload.get('risk_levels', [])}")
    if list(payload.get("risk_tiers", [])) != scoped_risk_tiers:
        issues.append(f"catalog_risk_tiers_mismatch:{payload.get('risk_tiers', [])}")
    if "control_plane_operator_gate" not in tool_names:
        issues.append("control_plane_operator_gate_missing")
    if missing_scoped_tools:
        issues.append(f"hermes_scoped_tools_missing:{','.join(missing_scoped_tools)}")
    if forbidden_scoped_tools:
        issues.append(f"hermes_forbidden_tools_present:{','.join(forbidden_scoped_tools)}")
    client_contract = dict(payload.get("client_contract") or {})
    if client_contract.get("contract_name") != EXTERNAL_CLIENT_CONTRACT_NAME:
        issues.append(f"catalog_client_contract_mismatch:{client_contract.get('contract_name')}")
        _append_changed_field(changed_fields, "contract_name")
    if list(client_contract.get("primary_cockpit_tools") or []) != list(expected_client_contract.get("primary_cockpit_tools") or []):
        issues.append("catalog_primary_cockpit_tools_mismatch")
        _append_changed_field(changed_fields, "primary_cockpit_tools")
    if str(client_contract.get("default_cockpit_profile", "") or "") != str(expected_client_contract.get("default_cockpit_profile", "") or ""):
        issues.append("catalog_default_cockpit_profile_mismatch")
        _append_changed_field(changed_fields, "default_cockpit_profile")
    if dict(client_contract.get("cockpit_inventory") or {}) != dict(expected_client_contract.get("cockpit_inventory") or {}):
        issues.append("catalog_cockpit_inventory_mismatch")
        _append_changed_field(changed_fields, "cockpit_inventory")
    if list(client_contract.get("parameterized_read_tools") or []) != list(expected_client_contract.get("parameterized_read_tools") or []):
        issues.append("catalog_parameterized_read_tools_mismatch")
        _append_changed_field(changed_fields, "parameterized_read_tools")
    if list(client_contract.get("operator_workflow_tools") or []) != list(expected_client_contract.get("operator_workflow_tools") or []):
        issues.append("catalog_operator_workflow_tools_mismatch")
        _append_changed_field(changed_fields, "operator_workflow_tools")
    if list(client_contract.get("operator_workflow_sequence") or []) != list(expected_client_contract.get("operator_workflow_sequence") or []):
        issues.append("catalog_operator_workflow_sequence_mismatch")
        _append_changed_field(changed_fields, "operator_workflow_sequence")
    if list(client_contract.get("write_governance_tools") or []) != list(expected_client_contract.get("write_governance_tools") or []):
        issues.append("catalog_write_governance_tools_mismatch")
        _append_changed_field(changed_fields, "write_governance_tools")
    if dict(client_contract.get("write_lane_inventory") or {}) != EXPECTED_WRITE_LANE_INVENTORY:
        issues.append("catalog_write_lane_inventory_mismatch")
        _append_changed_field(changed_fields, "write_lane_inventory")
    if dict(client_contract.get("surface_manifest") or {}) != EXPECTED_SURFACE_MANIFEST:
        issues.append("catalog_surface_manifest_mismatch")
        _append_changed_field(changed_fields, "surface_manifest")
    if dict(client_contract.get("compatibility_summary") or {}) != EXPECTED_SURFACE_COMPATIBILITY_SUMMARY:
        issues.append("catalog_compatibility_summary_mismatch")
        _append_changed_field(changed_fields, "compatibility_summary")
    if dict(client_contract.get("capability_policy") or {}) != EXPECTED_CAPABILITY_POLICY:
        issues.append("catalog_capability_policy_mismatch")
        _append_changed_field(changed_fields, "capability_policy")
    if dict(client_contract.get("quota_registry") or {}) != EXPECTED_QUOTA_REGISTRY:
        issues.append("catalog_quota_registry_mismatch")
        _append_changed_field(changed_fields, "quota_registry")
    if dict(client_contract.get("write_lifecycle_policy") or {}) != build_control_plane_write_lifecycle_policy():
        issues.append("catalog_write_lifecycle_policy_mismatch")
        _append_changed_field(changed_fields, "write_lifecycle_policy")
    if dict(client_contract.get("capability_profiles") or {}) != dict(expected_client_contract.get("capability_profiles") or {}):
        issues.append("catalog_capability_profiles_mismatch")
        _append_changed_field(changed_fields, "capability_profiles")
    if dict(client_contract.get("cockpit_registry") or {}) != dict(expected_client_contract.get("cockpit_registry") or {}):
        issues.append("catalog_cockpit_registry_mismatch")
        _append_changed_field(changed_fields, "cockpit_registry")
    required_catalog_fields = list(client_contract.get("required_catalog_fields") or [])
    if "shared_contracts" not in required_catalog_fields:
        issues.append("catalog_required_fields_missing_shared_contracts")
        _append_changed_field(changed_fields, "required_catalog_fields")
    if "tools" not in required_catalog_fields:
        issues.append("catalog_required_fields_missing_tools")
        _append_changed_field(changed_fields, "required_catalog_fields")
    if "risk_tiers" not in required_catalog_fields:
        issues.append("catalog_required_fields_missing_risk_tiers")
        _append_changed_field(changed_fields, "required_catalog_fields")
    for helper_tool_name, expectation in HELPER_CONTRACT_EXPECTATIONS.items():
        if expected_scoped_tools:
            continue
        helper_entry = helper_tools.get(helper_tool_name) or {}
        shared_contract = dict(helper_entry.get("shared_contract") or {})
        operator_surface = dict(helper_entry.get("operator_surface") or {})
        if shared_contract.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{helper_tool_name}_catalog_shared_contract_mismatch:{shared_contract.get('contract_name')}")
            _append_changed_field(changed_fields, "shared_contracts")
        if operator_surface.get("tool_name") != helper_tool_name:
            issues.append(f"{helper_tool_name}_catalog_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
        if operator_surface.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{helper_tool_name}_catalog_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
        if expectation["requires_export_boundary"] and not isinstance(helper_entry.get("export_boundary"), dict):
            issues.append(f"{helper_tool_name}_catalog_export_boundary_missing")
    for primary_tool_name, expectation in PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS.items():
        if expected_scoped_tools and primary_tool_name not in expected_scoped_tools:
            continue
        primary_entry = helper_tools.get(primary_tool_name) or {}
        shared_contract = dict(primary_entry.get("shared_contract") or {})
        operator_surface = dict(primary_entry.get("operator_surface") or {})
        if shared_contract.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{primary_tool_name}_catalog_shared_contract_mismatch:{shared_contract.get('contract_name')}")
            _append_changed_field(changed_fields, "shared_contracts")
        elif list(shared_contract.get("required_fields") or []) != list(expectation["required_fields"]):
            issues.append(f"{primary_tool_name}_catalog_required_fields_mismatch:{shared_contract.get('required_fields')}")
            _append_changed_field(changed_fields, "shared_contracts")
        if operator_surface.get("tool_name") != primary_tool_name:
            issues.append(f"{primary_tool_name}_catalog_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
        if operator_surface.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{primary_tool_name}_catalog_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    for tool_name, expectation in REMAINING_READ_CONTRACT_EXPECTATIONS.items():
        if expected_scoped_tools:
            continue
        remaining_entry = helper_tools.get(tool_name) or {}
        shared_contract = dict(remaining_entry.get("shared_contract") or {})
        operator_surface = dict(remaining_entry.get("operator_surface") or {})
        contract_name = shared_contract.get("contract_name")
        if contract_name != expectation["contract_name"]:
            issues.append(f"{tool_name}_catalog_shared_contract_mismatch:{shared_contract.get('contract_name')}")
            _append_changed_field(changed_fields, "shared_contracts")
        elif list(shared_contract.get("required_fields") or []) != list(expectation["required_fields"]):
            issues.append(f"{tool_name}_catalog_required_fields_mismatch:{shared_contract.get('required_fields')}")
            _append_changed_field(changed_fields, "shared_contracts")
        if operator_surface.get("tool_name") != tool_name:
            issues.append(f"{tool_name}_catalog_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
        if operator_surface.get("tool_access") != "read_only":
            issues.append(f"{tool_name}_catalog_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
        if operator_surface.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{tool_name}_catalog_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    for tool_name, expectation in CONTROLLED_EXECUTION_CONTRACT_EXPECTATIONS.items():
        if expected_scoped_tools:
            continue
        execution_entry = helper_tools.get(tool_name) or {}
        execution_contract = dict(execution_entry.get("execution_contract") or {})
        operator_surface = dict(execution_entry.get("operator_surface") or {})
        if execution_contract.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{tool_name}_execution_contract_mismatch:{execution_contract.get('contract_name')}")
            _append_changed_field(changed_fields, "execution_contracts")
        if execution_contract.get("execution_mode") != expectation["execution_mode"]:
            issues.append(f"{tool_name}_execution_mode_mismatch:{execution_contract.get('execution_mode')}")
            _append_changed_field(changed_fields, "execution_contracts")
        if execution_contract.get("approved_scope") != expectation["approved_scope"]:
            issues.append(f"{tool_name}_approved_scope_mismatch:{execution_contract.get('approved_scope')}")
            _append_changed_field(changed_fields, "execution_contracts")
        if list(execution_contract.get("required_inputs") or []) != list(expectation["required_inputs"]):
            issues.append(f"{tool_name}_required_inputs_mismatch:{execution_contract.get('required_inputs')}")
            _append_changed_field(changed_fields, "execution_contracts")
        if list(execution_contract.get("summary_fields") or []) != list(expectation["summary_fields"]):
            issues.append(f"{tool_name}_summary_fields_mismatch:{execution_contract.get('summary_fields')}")
            _append_changed_field(changed_fields, "execution_contracts")
        if operator_surface.get("tool_name") != tool_name:
            issues.append(f"{tool_name}_catalog_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
        if operator_surface.get("tool_access") != expectation["operator_tool_access"]:
            issues.append(f"{tool_name}_catalog_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
        if operator_surface.get("contract_name") != expectation["contract_name"]:
            issues.append(f"{tool_name}_catalog_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    for tool_name, expected_summary_fields in OPERATOR_WORKFLOW_SUMMARY_FIELD_EXPECTATIONS.items():
        if expected_scoped_tools:
            continue
        workflow_entry = helper_tools.get(tool_name) or {}
        shared_contract = dict(workflow_entry.get("shared_contract") or {})
        if list(shared_contract.get("operator_summary_fields") or []) != list(expected_summary_fields):
            issues.append(f"{tool_name}_catalog_operator_summary_fields_mismatch:{shared_contract.get('operator_summary_fields')}")
            _append_changed_field(changed_fields, "shared_contracts")
    if expected_scoped_tools:
        for tool_name in sorted(expected_scoped_tools):
            expected_entry = expected_tool_entries.get(tool_name) or {}
            if not expected_entry:
                continue
            tool_entry = helper_tools.get(tool_name) or {}
            operator_surface = dict(tool_entry.get("operator_surface") or {})
            expected_operator_surface = dict(expected_entry.get("operator_surface") or {})
            if expected_entry.get("shared_contract"):
                shared_contract = dict(tool_entry.get("shared_contract") or {})
                expected_shared_contract = dict(expected_entry.get("shared_contract") or {})
                if shared_contract.get("contract_name") != expected_shared_contract.get("contract_name"):
                    issues.append(f"{tool_name}_catalog_shared_contract_mismatch:{shared_contract.get('contract_name')}")
                    _append_changed_field(changed_fields, "shared_contracts")
                    continue
                if list(shared_contract.get("required_fields") or []) != list(expected_shared_contract.get("required_fields") or []):
                    issues.append(f"{tool_name}_catalog_required_fields_mismatch:{shared_contract.get('required_fields')}")
                    _append_changed_field(changed_fields, "shared_contracts")
            elif expected_entry.get("execution_contract"):
                execution_contract = dict(tool_entry.get("execution_contract") or {})
                expected_execution_contract = dict(expected_entry.get("execution_contract") or {})
                if execution_contract.get("contract_name") != expected_execution_contract.get("contract_name"):
                    issues.append(f"{tool_name}_execution_contract_mismatch:{execution_contract.get('contract_name')}")
                    _append_changed_field(changed_fields, "execution_contracts")
                if execution_contract.get("execution_mode") != expected_execution_contract.get("execution_mode"):
                    issues.append(f"{tool_name}_execution_mode_mismatch:{execution_contract.get('execution_mode')}")
                    _append_changed_field(changed_fields, "execution_contracts")
                if execution_contract.get("approved_scope") != expected_execution_contract.get("approved_scope"):
                    issues.append(f"{tool_name}_approved_scope_mismatch:{execution_contract.get('approved_scope')}")
                    _append_changed_field(changed_fields, "execution_contracts")
                if list(execution_contract.get("required_inputs") or []) != list(expected_execution_contract.get("required_inputs") or []):
                    issues.append(f"{tool_name}_required_inputs_mismatch:{execution_contract.get('required_inputs')}")
                    _append_changed_field(changed_fields, "execution_contracts")
                if list(execution_contract.get("summary_fields") or []) != list(expected_execution_contract.get("summary_fields") or []):
                    issues.append(f"{tool_name}_summary_fields_mismatch:{execution_contract.get('summary_fields')}")
                    _append_changed_field(changed_fields, "execution_contracts")
            if expected_operator_surface:
                if operator_surface.get("tool_name") != tool_name:
                    issues.append(f"{tool_name}_catalog_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
                if operator_surface.get("tool_access") != expected_operator_surface.get("tool_access"):
                    issues.append(f"{tool_name}_catalog_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
                if operator_surface.get("contract_name") != expected_operator_surface.get("contract_name"):
                    issues.append(f"{tool_name}_catalog_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    return {
        "tool": "list_control_plane_tools",
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "diff_report": _build_surface_diff_report(
            check_scope="catalog",
            client_contract=client_contract,
            changed_fields=changed_fields,
        ),
        "issues": issues,
    }


def _evaluate_gate_check(payload: dict) -> dict:
    gate_summary = dict(payload.get("summary") or {})
    operator_summary = dict(payload.get("operator_summary") or {})
    shared_contract = dict(payload.get("shared_contract") or {})
    operator_surface = dict(payload.get("operator_surface") or {})
    missing_fields = [
        field
        for field in PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["control_plane_operator_gate"]["required_fields"]
        if field not in payload
    ]
    summary = {
        "profile": payload.get("profile"),
        "overall_status": gate_summary.get("overall_status"),
        "recommended_action": operator_summary.get("recommended_action"),
        "health_status": operator_summary.get("health_status"),
        "failed_tools": operator_summary.get("failed_tools", []),
        "contract_name": shared_contract.get("contract_name"),
        "operator_contract_name": operator_surface.get("contract_name"),
        "required_fields_present": not missing_fields,
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append("gate_status_not_ok")
    if not str(summary.get("overall_status", "") or "").strip():
        issues.append("gate_overall_status_missing")
    if not str(summary.get("recommended_action", "") or "").strip():
        issues.append("gate_recommended_action_missing")
    if shared_contract.get("contract_name") != "control_plane_operator_gate_v1":
        issues.append(f"gate_shared_contract_mismatch:{shared_contract.get('contract_name')}")
    elif list(shared_contract.get("required_fields") or []) != list(
        PRIMARY_COCKPIT_CONTRACT_EXPECTATIONS["control_plane_operator_gate"]["required_fields"]
    ):
        issues.append(f"gate_required_fields_mismatch:{shared_contract.get('required_fields')}")
    if operator_surface.get("contract_name") != "control_plane_operator_gate_v1":
        issues.append(f"gate_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    if operator_surface.get("tool_name") != "control_plane_operator_gate":
        issues.append(f"gate_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
    if operator_surface.get("tool_access") != "read_only":
        issues.append(f"gate_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
    if missing_fields:
        issues.append(f"gate_required_fields_missing:{','.join(missing_fields)}")
    return {
        "tool": "control_plane_operator_gate",
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_helper_contract_check(
    payload: dict,
    *,
    tool_name: str,
    contract_name: str,
    require_export_boundary: bool,
) -> dict:
    shared_contract = dict(payload.get("shared_contract") or {})
    operator_surface = dict(payload.get("operator_surface") or {})
    export_boundary = payload.get("export_boundary")
    summary = {
        "contract_name": shared_contract.get("contract_name"),
        "operator_tool_name": operator_surface.get("tool_name"),
        "operator_contract_name": operator_surface.get("contract_name"),
        "has_export_boundary": isinstance(export_boundary, dict),
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append(f"{tool_name}_status_not_ok")
    if shared_contract.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_shared_contract_mismatch:{shared_contract.get('contract_name')}")
    if operator_surface.get("tool_name") != tool_name:
        issues.append(f"{tool_name}_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
    if operator_surface.get("tool_access") != "read_only":
        issues.append(f"{tool_name}_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
    if operator_surface.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    if require_export_boundary and not isinstance(export_boundary, dict):
        issues.append(f"{tool_name}_export_boundary_missing")
    return {
        "tool": tool_name,
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_primary_contract_check(
    payload: dict,
    *,
    tool_name: str,
    contract_name: str,
    required_fields: list[str],
    expected_tool_access: str = "read_only",
    required_inputs: list[str] | None = None,
    missing_input_failure: dict | None = None,
    allow_missing_input: bool = False,
) -> dict:
    shared_contract = dict(payload.get("shared_contract") or {})
    operator_surface = dict(payload.get("operator_surface") or {})
    payload_status = str(payload.get("status", "unknown") or "unknown")
    shared_required_inputs = list(shared_contract.get("required_inputs") or [])
    missing_fields = [field for field in required_fields if field not in payload]
    summary = {
        "contract_name": shared_contract.get("contract_name"),
        "operator_tool_name": operator_surface.get("tool_name"),
        "operator_contract_name": operator_surface.get("contract_name"),
        "required_fields_present": not missing_fields,
        "required_inputs": shared_required_inputs,
    }
    issues = []
    if shared_contract.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_shared_contract_mismatch:{shared_contract.get('contract_name')}")
    if operator_surface.get("tool_name") != tool_name:
        issues.append(f"{tool_name}_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
    if operator_surface.get("tool_access") != expected_tool_access:
        issues.append(f"{tool_name}_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
    if operator_surface.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    if required_inputs is not None and shared_required_inputs != list(required_inputs):
        issues.append(f"{tool_name}_required_inputs_mismatch:{shared_required_inputs}")
    if payload_status == "missing_input":
        summary["missing_input_contract"] = dict(payload.get("missing_input_failure") or {})
        expected_missing_input = dict(missing_input_failure or {})
        if not allow_missing_input:
            issues.append(f"{tool_name}_unexpected_missing_input")
        if expected_missing_input and dict(payload.get("missing_input_failure") or {}) != expected_missing_input:
            issues.append(f"{tool_name}_missing_input_failure_mismatch:{payload.get('missing_input_failure')}")
    elif missing_fields:
        issues.append(f"{tool_name}_required_fields_missing:{','.join(missing_fields)}")
    return {
        "tool": tool_name,
        "status": "missing_input_contract" if payload_status == "missing_input" and not issues else payload_status,
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _evaluate_execution_contract_check(
    payload: dict,
    *,
    tool_name: str,
    contract_name: str,
    execution_mode: str,
    approved_scope: str,
    required_inputs: list[str],
    summary_fields: list[str],
    expected_tool_access: str,
) -> dict:
    execution_contract = dict(payload.get("execution_contract") or {})
    operator_surface = dict(payload.get("operator_surface") or {})
    missing_fields = [field for field in summary_fields if field not in payload]
    summary = {
        "contract_name": execution_contract.get("contract_name"),
        "execution_mode": execution_contract.get("execution_mode"),
        "approved_scope": execution_contract.get("approved_scope"),
        "required_inputs": list(execution_contract.get("required_inputs") or []),
        "summary_fields_present": not missing_fields,
        "operator_tool_name": operator_surface.get("tool_name"),
        "operator_contract_name": operator_surface.get("contract_name"),
    }
    issues = []
    if str(payload.get("status", "")) != "ok":
        issues.append(f"{tool_name}_status_not_ok")
    if execution_contract.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_execution_contract_mismatch:{execution_contract.get('contract_name')}")
    if execution_contract.get("execution_mode") != execution_mode:
        issues.append(f"{tool_name}_execution_mode_mismatch:{execution_contract.get('execution_mode')}")
    if execution_contract.get("approved_scope") != approved_scope:
        issues.append(f"{tool_name}_approved_scope_mismatch:{execution_contract.get('approved_scope')}")
    if list(execution_contract.get("required_inputs") or []) != list(required_inputs):
        issues.append(f"{tool_name}_required_inputs_mismatch:{execution_contract.get('required_inputs')}")
    if list(execution_contract.get("summary_fields") or []) != list(summary_fields):
        issues.append(f"{tool_name}_summary_fields_mismatch:{execution_contract.get('summary_fields')}")
    if operator_surface.get("tool_name") != tool_name:
        issues.append(f"{tool_name}_operator_surface_tool_name_mismatch:{operator_surface.get('tool_name')}")
    if operator_surface.get("tool_access") != expected_tool_access:
        issues.append(f"{tool_name}_operator_surface_access_mismatch:{operator_surface.get('tool_access')}")
    if operator_surface.get("contract_name") != contract_name:
        issues.append(f"{tool_name}_operator_surface_contract_mismatch:{operator_surface.get('contract_name')}")
    if missing_fields:
        issues.append(f"{tool_name}_required_fields_missing:{','.join(missing_fields)}")
    return {
        "tool": tool_name,
        "status": str(payload.get("status", "unknown") or "unknown"),
        "ok": not issues,
        "summary": summary,
        "issues": issues,
    }


def _run_project_review_check(server, *, project_review_probe_id: str | None = None):
    project_id = str(project_review_probe_id or "").strip()
    return _run_check(
        server,
        tool_name="taskforge_project_review",
        invoker=(lambda tool: tool(project_id=project_id, limit=1)) if project_id else (lambda tool: tool(limit=1)),
        evaluator=lambda payload: _evaluate_primary_contract_check(
            payload,
            tool_name="taskforge_project_review",
            contract_name="taskforge_project_review_v1",
            required_fields=["status", "project", "control"],
            required_inputs=["project_id"],
            missing_input_failure={"status": "missing_input", "reason": "project_id_required"},
            allow_missing_input=True,
        ),
    )


def _extract_project_review_probe_id(payload: dict | None) -> str:
    items = list((payload or {}).get("items") or [])
    if not items:
        return ""
    project = dict((items[0] or {}).get("project") or {})
    return str(project.get("id", "") or "").strip()


def _build_summary(*, checks: list[dict], gate_payload: dict | None) -> dict:
    failed_checks = [check for check in checks if check.get("ok") is not True]
    if failed_checks:
        return {
            "overall_status": "failed",
            "check_status": "failed",
            "gate_status": str(((gate_payload or {}).get("summary") or {}).get("overall_status", "unknown") or "unknown"),
            "failed_tools": [check.get("tool") for check in failed_checks],
        }
    gate_status = str(((gate_payload or {}).get("summary") or {}).get("overall_status", "unknown") or "unknown")
    return {
        "overall_status": gate_status if gate_status in {"passed", "attention", "failed"} else "failed",
        "check_status": "passed",
        "gate_status": gate_status,
        "failed_tools": list((((gate_payload or {}).get("summary") or {}).get("failed_tools") or [])),
    }


def _build_operator_summary(*, summary: dict, gate_payload: dict | None, report_path: str | None) -> dict:
    gate_operator_summary = dict((gate_payload or {}).get("operator_summary") or {})
    if summary["check_status"] != "passed":
        recommended_action = "inspect_failed_checks"
    else:
        recommended_action = str(gate_operator_summary.get("recommended_action", "") or "inspect_failed_checks")
    return {
        "profile": (gate_payload or {}).get("profile"),
        "overall_status": summary["overall_status"],
        "recommended_action": recommended_action,
        "gate_status": summary["gate_status"],
        "health_status": gate_operator_summary.get("health_status"),
        "failed_tools": summary["failed_tools"],
        "run_id": gate_operator_summary.get("run_id"),
        "trace_status": gate_operator_summary.get("trace_status"),
        "stop_reason": gate_operator_summary.get("stop_reason"),
        "report_path": report_path,
    }


def build_external_client_contract_freeze_payload(*, transport: str) -> dict:
    """Build the explicit external cockpit contract baseline used for drift freeze."""
    cockpit_registry = build_cockpit_registry_payload()
    cockpits = list(cockpit_registry.get("cockpits", []) or [])
    return {
        "contract_name": "control_plane_external_client_freeze_v1",
        "surface_manifest": EXPECTED_SURFACE_MANIFEST,
        "compatibility_summary": EXPECTED_SURFACE_COMPATIBILITY_SUMMARY,
        "capability_policy": EXPECTED_CAPABILITY_POLICY,
        "quota_registry": EXPECTED_QUOTA_REGISTRY,
        "write_lifecycle_policy": build_control_plane_write_lifecycle_policy(),
        "cockpit_inventory": EXPECTED_COCKPIT_INVENTORY,
        "write_lane_inventory": EXPECTED_WRITE_LANE_INVENTORY,
        "capability_profiles": build_capability_profile_registry_payload(),
        "cockpit_registry": cockpit_registry,
        "cockpit_names": [str(item.get("cockpit_name", "") or "") for item in cockpits],
        "default_cockpit": str(cockpit_registry.get("default_cockpit", "") or ""),
        "default_profile": CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE,
        "transport": str(transport or "").strip(),
    }


def _write_client_smoke_report(payload: dict, *, fact_db_path: str, profile: str, now: datetime) -> Path:
    report_dir = Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts" / "client-smoke"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    profile_slug = str(profile or "metadata-only").replace("_", "-")
    report_path = report_dir / f"control-plane-client-smoke-{profile_slug}-{timestamp}.json"
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def _write_external_client_contract_freeze_report(
    *,
    payload: dict,
    fact_db_path: str,
    transport: str,
    profile: str,
    now: datetime,
) -> Path:
    report_dir = Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts" / "contract-freeze"
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    transport_slug = str(transport or "local").replace("_", "-")
    profile_slug = str(profile or "metadata-only").replace("_", "-")
    report_path = report_dir / f"control-plane-contract-freeze-{transport_slug}-{profile_slug}-{timestamp}.json"
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path = report_dir / f"latest-{transport_slug}.json"
    latest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return report_path


def _normalize_profile(profile: str | None) -> str:
    normalized = str(profile or "metadata-only").strip() or "metadata-only"
    if normalized not in SMOKE_PROFILES:
        raise ValueError(f"未知的 control-plane client smoke profile: {normalized}")
    return normalized


def _normalize_positive_int(value: int, *, default: int) -> int:
    normalized = int(value or default)
    if normalized <= 0:
        raise ValueError("max_gap_hours 必须是正整数")
    return normalized


if __name__ == "__main__":
    main()
