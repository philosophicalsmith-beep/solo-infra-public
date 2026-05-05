"""控制平面共享元数据与轻量 payload builder。"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from typing import Any, Sequence, cast

from solo_agent.control_plane.actuation_registry import build_actuation_registry_payload
from services.spine.control_plane_contract import (
    CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS,
    CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE,
    CONTROL_PLANE_DEFAULT_COCKPIT_NAME,
    CONTROL_PLANE_FORBIDDEN_CAPABILITIES,
    CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
    CONTROL_PLANE_ACTION_CATALOG_CONTRACT_NAME,
    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME,
    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME,
    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME,
    CONTROL_PLANE_SESSION_START_BUNDLE_CONTRACT_NAME,
    CONTROL_PLANE_SUBSYSTEM_REGISTRY_CONTRACT_NAME,
    CONTROL_PLANE_WRITE_LANE_INVENTORY_CONTRACT_NAME,
    CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
    build_control_plane_action_catalog_contract,
    build_control_plane_capability_policy,
    build_control_plane_capability_profile_registry,
    build_control_plane_cockpit_registry,
    build_control_plane_subsystem_registry,
    build_control_plane_write_lane_inventory,
    build_control_plane_quota_registry,
    build_control_plane_session_bootstrap,
    build_control_plane_write_lifecycle_policy,
)


from solo_agent.control_plane.catalog_knowledge import (
    APPLY_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME as APPLY_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    CKR_MERGE_HEALTH_CHECK_CONTRACT_NAME as CKR_MERGE_HEALTH_CHECK_CONTRACT_NAME,
    EXECUTE_APPROVED_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME as EXECUTE_APPROVED_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    KNOWLEDGE_APPEND_ONLY_WRITE_CONTRACTS as KNOWLEDGE_APPEND_ONLY_WRITE_CONTRACTS,
    KNOWLEDGE_CONTROLLED_EXECUTION_CONTRACTS as KNOWLEDGE_CONTROLLED_EXECUTION_CONTRACTS,
    KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME as KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME,
    KNOWLEDGE_FEEDBACK_CONTRACT_NAME as KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
    KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME as KNOWLEDGE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME as KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME,
    KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME as KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME as KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME,
    KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME as KNOWLEDGE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME as KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME,
    KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME as KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME,
    KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME as KNOWLEDGE_REVIEW_QUEUE_LIST_CONTRACT_NAME,
    KNOWLEDGE_SHARED_READ_MODEL_CONTRACTS as KNOWLEDGE_SHARED_READ_MODEL_CONTRACTS,
    KNOWLEDGE_TOOL_SPECS as KNOWLEDGE_TOOL_SPECS,
    KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME as KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME,
    PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME as PREVIEW_KNOWLEDGE_GOVERNANCE_DECISIONS_CONTRACT_NAME,
    PREVIEW_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME as PREVIEW_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME as EXECUTE_APPROVED_KNOWLEDGE_MERGE_ACTIONS_CONTRACT_NAME,
    INSPECT_KNOWLEDGE_MERGE_ACTION_RECEIPTS_CONTRACT_NAME as INSPECT_KNOWLEDGE_MERGE_ACTION_RECEIPTS_CONTRACT_NAME,
    INSPECT_KNOWLEDGE_FEEDBACK_RECEIPTS_CONTRACT_NAME as INSPECT_KNOWLEDGE_FEEDBACK_RECEIPTS_CONTRACT_NAME,
    KNOWLEDGE_OBJECT_LIST_CONTRACT_NAME as KNOWLEDGE_OBJECT_LIST_CONTRACT_NAME,
    PREVIEW_KNOWLEDGE_DEAD_LETTER_ACTIONS_CONTRACT_NAME as PREVIEW_KNOWLEDGE_DEAD_LETTER_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_KNOWLEDGE_DEAD_LETTER_ACTIONS_CONTRACT_NAME as EXECUTE_APPROVED_KNOWLEDGE_DEAD_LETTER_ACTIONS_CONTRACT_NAME,
    INSPECT_KNOWLEDGE_DEAD_LETTER_ACTION_RECEIPTS_CONTRACT_NAME as INSPECT_KNOWLEDGE_DEAD_LETTER_ACTION_RECEIPTS_CONTRACT_NAME,
    PRIVATE_KNOWLEDGE_BASE_SEARCH_CONTRACT_NAME as PRIVATE_KNOWLEDGE_BASE_SEARCH_CONTRACT_NAME,
    KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME as KNOWLEDGE_RETRIEVAL_HEALTH_CONTRACT_NAME,
)
from solo_agent.control_plane.catalog_content_workspace import (
    CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME as CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME as CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
    CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME as CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
    CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME as CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
    CONTENT_WORKSPACE_APPEND_ONLY_WRITE_CONTRACTS as CONTENT_WORKSPACE_APPEND_ONLY_WRITE_CONTRACTS,
    CONTENT_WORKSPACE_SHARED_READ_MODEL_CONTRACTS as CONTENT_WORKSPACE_SHARED_READ_MODEL_CONTRACTS,
    CONTENT_WORKSPACE_TOOL_SPECS as CONTENT_WORKSPACE_TOOL_SPECS,
)
from solo_agent.control_plane.catalog_operator_workflow import (
    CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE as CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE,
    CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS as CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS,
)
from solo_agent.control_plane.catalog_world_intelligence import (
    EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME as EXECUTE_APPROVED_HOTLIST_INTAKE_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME as EXECUTE_APPROVED_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME as EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME as HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
    HOTLIST_RADAR_PACK_CONTRACT_NAME as HOTLIST_RADAR_PACK_CONTRACT_NAME,
    HOTLIST_STATUS_BUNDLE_CONTRACT_NAME as HOTLIST_STATUS_BUNDLE_CONTRACT_NAME,
    PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME as PREVIEW_HOTLIST_INTAKE_CONTRACT_NAME,
    RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME as RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME as PREVIEW_WORLD_INTELLIGENCE_BATCH_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME as WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME as WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME,
    PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME as PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_ARCHIVE_EXPORT_CONTRACT_NAME as WORLD_INTELLIGENCE_ARCHIVE_EXPORT_CONTRACT_NAME,
    WORLD_INTELLIGENCE_APPEND_ONLY_WRITE_CONTRACTS as WORLD_INTELLIGENCE_APPEND_ONLY_WRITE_CONTRACTS,
    WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME as WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME as WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_CONTROLLED_EXECUTION_CONTRACTS as WORLD_INTELLIGENCE_CONTROLLED_EXECUTION_CONTRACTS,
    WORLD_INTELLIGENCE_ENTITY_SEARCH_CONTRACT_NAME as WORLD_INTELLIGENCE_ENTITY_SEARCH_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME as WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME as WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME,
    WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME as WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_ID_LIST_CONTRACT_NAME as WORLD_INTELLIGENCE_EVENT_ID_LIST_CONTRACT_NAME,
    WORLD_INTELLIGENCE_EVENT_TITLE_LIST_CONTRACT_NAME as WORLD_INTELLIGENCE_EVENT_TITLE_LIST_CONTRACT_NAME,
    WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME as WORLD_INTELLIGENCE_FRONTDOOR_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME as WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
    WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME as WORLD_INTELLIGENCE_MAINTENANCE_CANDIDATES_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME as WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
    WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME as WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
    WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME as WORLD_INTELLIGENCE_PERIOD_VIEWS_BUNDLE_CONTRACT_NAME,
    WORLD_INTELLIGENCE_SHARED_READ_MODEL_CONTRACTS as WORLD_INTELLIGENCE_SHARED_READ_MODEL_CONTRACTS,
    WORLD_INTELLIGENCE_TOOL_SPECS as WORLD_INTELLIGENCE_TOOL_SPECS,
    WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME as WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME,
)

CONTROL_PLANE_SERVER_NAME = "solo-infra-control-plane"
CONTROL_PLANE_STAGE = "p1-read-mostly"
CONTROL_PLANE_ENTRYPOINT = "solo-agent-control-plane"
CONTROL_PLANE_PRIMARY_CONSUMPTION_SURFACE = "control_plane"
CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS = (
    "control_plane_about",
    "list_control_plane_tools",
    "subsystem_inventory",
    "action_catalog",
    "operator_today_bundle",
    "session_start_bundle",
    "agent_cockpit_operator_brief",
    "agent_cockpit_action_plan_preview",
    "agent_cockpit_permission_explain",
    "command_center_bundle",
    "control_plane_operator_gate",
)
CONTROL_PLANE_EXTERNAL_CLIENT_CONTRACT_NAME = "control_plane_external_client_v2"
CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS = (
    "session_start_bundle",
    "agent_cockpit_operator_brief",
    "agent_cockpit_action_plan_preview",
    "agent_cockpit_permission_explain",
    "subsystem_inventory",
    "action_catalog",
    "command_center_bundle",
    "actuation_status_bundle",
    "hotlist_status_bundle",
    "hotlist_radar_pack",
    "world_intelligence_frontdoor_bundle",
    "world_intelligence_attention_pack",
    "world_intelligence_event_detail",
    "world_intelligence_event_decision_card",
    "list_intelligence_event_ids",
    "list_intelligence_event_titles",
    "world_intelligence_unified_search",
    "world_intelligence_period_views_bundle",
    "world_intelligence_maintenance_candidates_bundle",
    "knowledge_frontdoor_bundle",
    "knowledge_views_bundle",
    "knowledge_context_pack",
    "knowledge_object_decision_card",
    "knowledge_learning_pack",
    "knowledge_governance_attention_pack",
    "knowledge_review_queue_list",
    "knowledge_material_pool_dead_letters",
    "knowledge_maintenance_candidates_bundle",
    "survival_pack_status_bundle",
    "mail_triage_status_bundle",
    "calendar_time_status_bundle",
    "lifelog_skill_status_bundle",
    "control_plane_operator_gate",
    "operator_today_bundle",
    "taskforge_dashboard",
    "taskforge_project_review",
    "taskforge_inbox",
    "private_knowledge_base_search",
    "content_headline_candidates",
    "content_headline_draft_context",
)
CONTROL_PLANE_TOPIC_RESEARCH_READ_SURFACE_TOOLS = (
    "topic_research_history",
    "topic_research_run_detail",
    "topic_research_findings",
    "topic_watchlist_registry",
    "topic_research_kb_candidates",
    "monthly_topic_landscape_status",
    "preview_topic_research_execution_request",
)
CONTROL_PLANE_HERMES_SCOPED_READ_TOOLS = (
    "recent_traces",
    "operator_today_bundle",
    "control_plane_receipt_lookup_by_request_id",
    "profile_tool_coverage_diff",
    "control_plane_tool_health_matrix",
    "session_start_bundle",
    "agent_cockpit_operator_brief",
    "agent_cockpit_action_plan_preview",
    "agent_cockpit_permission_explain",
    "subsystem_inventory",
    "action_catalog",
    "command_center_bundle",
    "actuation_status_bundle",
    "hotlist_status_bundle",
    "hotlist_radar_pack",
    "world_intelligence_frontdoor_bundle",
    "world_intelligence_attention_pack",
    "world_intelligence_attention_policy",
    "world_intelligence_entity_search",
    "world_intelligence_event_detail",
    "world_intelligence_event_decision_card",
    "list_intelligence_event_ids",
    "list_intelligence_event_titles",
    "world_intelligence_mark_read",
    "world_intelligence_batch_mark_read",
    "world_intelligence_unified_search",
    "world_intelligence_period_views_bundle",
    "knowledge_frontdoor_bundle",
    "knowledge_views_bundle",
    "knowledge_context_pack",
    "knowledge_object_decision_card",
    "knowledge_learning_pack",
    "knowledge_governance_attention_pack",
    "knowledge_review_queue_list",
    "knowledge_material_pool_dead_letters",
    "list_knowledge_objects",
    "mail_triage_status_bundle",
    "calendar_time_status_bundle",
    "lifelog_skill_status_bundle",
    "control_plane_operator_gate",
    "operator_kpi_cockpit",
    "taskforge_dashboard",
    "taskforge_project_review",
    "taskforge_inbox",
    "private_knowledge_base_search",
    "content_headline_candidates",
    "content_headline_draft_context",
    "preview_knowledge_merge_actions",
    "inspect_knowledge_merge_action_receipts",
    "preview_taskforge_inbox_batch_apply",
    "ckr_merge_health_check",
    "inspect_control_plane_recent_receipts",
    *CONTROL_PLANE_TOPIC_RESEARCH_READ_SURFACE_TOOLS,
)
CONTROL_PLANE_HERMES_RESERVED_PLACEHOLDER_TOOLS = frozenset(
    {
        "taskforge_inbox_batch_preview",
        "execute_approved_taskforge_inbox_batch_apply",
        "taskforge_today_plan",
        "taskforge_reminders",
        "survival_pack_status_bundle",
        "mail_triage_status_bundle",
        "calendar_time_status_bundle",
        "lifelog_skill_status_bundle",
        "lifelog_review_hub_bundle",
        "netweave_operator_review_bundle",
        "wealthpulse_review",
        "youtube_intake_review",
        "youtube_receipts",
    }
)
CONTROL_PLANE_SECONDARY_COCKPIT_TOOLS = (
    "taskforge_daily_review",
    "taskforge_project_controls",
    "taskforge_control_history",
    "topic_research_history",
    "monthly_topic_landscape_status",
    "topic_watchlist_registry",
    "topic_research_kb_candidates",
    "topic_research_run_detail",
    "topic_research_findings",
    "control_plane_batch_governance",
    "control_plane_operator_actions",
    "control_plane_guided_workflow",
    "inspect_parent_approval_ledger",
    "inspect_parent_execution_receipts",
    "taskforge_task_memory",
    "taskforge_task_execution_brief",
    "operator_kpi_cockpit",
    "youtube_intake_review",
    "youtube_receipts",
    "wealthpulse_review",
    "lifelog_review_hub_bundle",
    "netweave_operator_review_bundle",
)
CONTROL_PLANE_PARAMETERIZED_READ_TOOLS = (
    "session_start_bundle",
    "agent_cockpit_operator_brief",
    "agent_cockpit_action_plan_preview",
    "agent_cockpit_permission_explain",
    "action_catalog",
    "command_center_bundle",
    "taskforge_project_review",
    "taskforge_task_memory",
    "taskforge_task_execution_brief",
    "private_knowledge_base_search",
    "knowledge_context_pack",
    "knowledge_object_decision_card",
    "knowledge_learning_pack",
    "knowledge_review_queue_list",
    "knowledge_material_pool_dead_letters",
    "world_intelligence_event_detail",
    "world_intelligence_event_decision_card",
    "list_intelligence_event_ids",
    "list_intelligence_event_titles",
    "world_intelligence_unified_search",
    "world_intelligence_period_views_bundle",
    "hotlist_radar_pack",
    "preview_world_intelligence_feedback",
    "inspect_world_intelligence_feedback_receipts",
    "knowledge_views_bundle",
    "inspect_hotlist_intake_receipts",
    "topic_research_run_detail",
    "topic_research_findings",
    "topic_watchlist_registry",
    "topic_research_kb_candidates",
    "inspect_parent_approval_ledger",
    "inspect_parent_execution_receipts",
    "inspect_control_plane_recent_receipts",
    "control_plane_receipt_lookup_by_request_id",
    "operator_today_bundle",
    "profile_tool_coverage_diff",
    "control_plane_tool_health_matrix",
    "list_knowledge_objects",
    "content_headline_candidates",
    "content_headline_draft_context",
)
CONTROL_PLANE_SURFACE_MANIFEST_CONTRACT_NAME = "control_plane_surface_manifest_v1"
CONTROL_PLANE_SURFACE_COMPATIBILITY_SUMMARY_CONTRACT_NAME = "control_plane_surface_compatibility_summary_v1"
CONTROL_PLANE_COCKPIT_INVENTORY_CONTRACT_NAME = "control_plane_cockpit_inventory_v1"
CONTROL_PLANE_SHADOW_RUN_AUDIT_CONTRACT_NAME = "shadow_run_audit_v1"
CONTROL_PLANE_SURFACE_CONTRACT_FAMILY = "control_plane_external_client"
CONTROL_PLANE_SURFACE_CONTRACT_VERSION = "v2"
CONTROL_PLANE_SURFACE_COMPATIBILITY_MODE = "additive_only"
CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE = "primary_operator"
CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME = CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE
CONTROL_PLANE_COCKPIT_PROFILE_SPECS = (
    {
        "profile_name": "primary_operator",
        "label": "primary cockpit",
        "purpose": "high-signal daily operator cockpit",
        "tool_names": CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS,
    },
    {
        "profile_name": "secondary_operator",
        "label": "secondary cockpit",
        "purpose": "deeper diagnostic read layer",
        "tool_names": CONTROL_PLANE_SECONDARY_COCKPIT_TOOLS,
    },
    {
        "profile_name": "operator_workflow",
        "label": "workflow lane",
        "purpose": "guided operator workflow sequence",
        "tool_names": CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS,
    },
    {
        "profile_name": "parameterized_reads",
        "label": "parameterized reads",
        "purpose": "explicit-input diagnostic reads",
        "tool_names": CONTROL_PLANE_PARAMETERIZED_READ_TOOLS,
    },
)
CONTROL_PLANE_SURFACE_CHANGE_SUMMARY = (
    "about_and_catalog_define_surface_contract",
    "shared_contracts_define_read_payloads",
    "controlled_execution_uses_explicit_execution_contract",
    "operator_workflow_contract_is_catalog_discoverable",
    "cockpit_inventory_tiers_define_stable_operator_profiles",
    "spine_owns_capability_policy_and_quota_registry",
    "bounded_write_lanes_ship_with_ledger_and_receipt_contracts",
    "spine_owns_write_lifecycle_policy_and_session_bootstrap",
    "capability_profiles_and_cockpit_registry_define_scoped_surface",
    "taskforge_inbox_batch_apply_extends_bounded_write_lane_inventory",
    "batch_governance_contract_surfaces_lane_level_triage",
)
CONTROL_PLANE_SURFACE_DRIFT_CHECK_FIELDS = (
    "contract_name",
    "primary_cockpit_tools",
    "default_cockpit_profile",
    "cockpit_inventory",
    "parameterized_read_tools",
    "operator_workflow_tools",
    "operator_workflow_sequence",
    "write_governance_tools",
    "write_lane_inventory",
    "capability_policy",
    "quota_registry",
    "write_lifecycle_policy",
    "capability_profiles",
    "cockpit_registry",
    "required_about_fields",
    "required_catalog_fields",
    "shared_contracts",
    "execution_contracts",
)
CONTROL_PLANE_SURFACE_ABOUT_DIFF_FIELDS = (
    "surface_manifest",
    "compatibility_summary",
    "contract_name",
    "primary_cockpit_tools",
    "default_cockpit_profile",
    "cockpit_inventory",
    "parameterized_read_tools",
    "operator_workflow_tools",
    "operator_workflow_sequence",
    "write_governance_tools",
    "write_lane_inventory",
    "capability_policy",
    "quota_registry",
    "write_lifecycle_policy",
    "capability_profiles",
    "cockpit_registry",
    "required_about_fields",
)
CONTROL_PLANE_SURFACE_CATALOG_DIFF_FIELDS = (
    "surface_manifest",
    "compatibility_summary",
    "contract_name",
    "primary_cockpit_tools",
    "default_cockpit_profile",
    "cockpit_inventory",
    "parameterized_read_tools",
    "operator_workflow_tools",
    "operator_workflow_sequence",
    "write_governance_tools",
    "write_lane_inventory",
    "capability_policy",
    "quota_registry",
    "write_lifecycle_policy",
    "capability_profiles",
    "cockpit_registry",
    "required_catalog_fields",
    "shared_contracts",
    "execution_contracts",
)
CONTROL_PLANE_SURFACE_DIFF_POLICIES = (
    {"field": "surface_manifest", "field_category": "surface_metadata", "compatibility_level": "review_required"},
    {"field": "compatibility_summary", "field_category": "compatibility_rules", "compatibility_level": "review_required"},
    {"field": "contract_name", "field_category": "surface_identity", "compatibility_level": "breaking"},
    {"field": "primary_cockpit_tools", "field_category": "tool_inventory", "compatibility_level": "review_required"},
    {"field": "default_cockpit_profile", "field_category": "cockpit_profile", "compatibility_level": "review_required"},
    {"field": "cockpit_inventory", "field_category": "cockpit_profile", "compatibility_level": "review_required"},
    {"field": "parameterized_read_tools", "field_category": "tool_inventory", "compatibility_level": "review_required"},
    {"field": "operator_workflow_tools", "field_category": "workflow_contract", "compatibility_level": "review_required"},
    {"field": "operator_workflow_sequence", "field_category": "workflow_contract", "compatibility_level": "breaking"},
    {"field": "write_governance_tools", "field_category": "write_governance", "compatibility_level": "review_required"},
    {"field": "write_lane_inventory", "field_category": "write_governance", "compatibility_level": "breaking"},
    {"field": "capability_policy", "field_category": "spine_policy", "compatibility_level": "review_required"},
    {"field": "quota_registry", "field_category": "spine_policy", "compatibility_level": "review_required"},
    {"field": "write_lifecycle_policy", "field_category": "spine_policy", "compatibility_level": "review_required"},
    {"field": "capability_profiles", "field_category": "session_scope", "compatibility_level": "review_required"},
    {"field": "cockpit_registry", "field_category": "session_scope", "compatibility_level": "review_required"},
    {"field": "required_about_fields", "field_category": "payload_requirements", "compatibility_level": "breaking"},
    {"field": "required_catalog_fields", "field_category": "payload_requirements", "compatibility_level": "breaking"},
    {"field": "shared_contracts", "field_category": "shared_contract_surface", "compatibility_level": "breaking"},
    {"field": "execution_contracts", "field_category": "execution_contract_surface", "compatibility_level": "breaking"},
)
CONTROL_PLANE_EXTERNAL_CLIENT_REQUIRED_ABOUT_FIELDS = (
    "status",
    "server_name",
    "stage",
    "entrypoint",
    "tool_count",
    "tool_names",
    "operator_surface",
    "client_contract",
)
CONTROL_PLANE_EXTERNAL_CLIENT_REQUIRED_CATALOG_FIELDS = (
    "status",
    "server_name",
    "tool_count",
    "categories",
    "category_counts",
    "risk_levels",
    "risk_tiers",
    "operator_surface",
    "shared_contracts",
    "write_contracts",
    "tools",
    "client_contract",
)
SNAPSHOT_BACKLOG_CONTRACT_NAME = "snapshot_backlog_v1"
INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME = "incomplete_trace_audit_v1"
DAILY_BRIEFING_HEALTH_CONTRACT_NAME = "daily_briefing_health_v1"
CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME = "control_plane_operator_gate_v1"
OPERATOR_KPI_COCKPIT_CONTRACT_NAME = "operator_kpi_cockpit_v1"
TASKFORGE_DASHBOARD_CONTRACT_NAME = "taskforge_dashboard_v1"
TASKFORGE_DAILY_REVIEW_CONTRACT_NAME = "taskforge_daily_review_v1"
TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME = "taskforge_project_controls_v1"
TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME = "taskforge_control_history_v1"
TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME = "taskforge_governance_snapshot_v1"
TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME = "taskforge_autopilot_history_v1"
TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME = "taskforge_project_review_v1"
TASKFORGE_TODAY_PLAN_CONTRACT_NAME = "taskforge_today_plan_v1"
TASKFORGE_REMINDERS_CONTRACT_NAME = "taskforge_reminders_v1"
TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME = "taskforge_control_actions_v1"
TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME = "taskforge_control_remediation_v1"
CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME = "control_plane_batch_governance_v1"
CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME = "control_plane_operator_actions_v1"
CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME = "control_plane_guided_workflow_v1"
CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME = "control_plane_write_request_cancellation_v1"
TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME = "taskforge_project_feedback_preview_v1"
TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME = "taskforge_inbox_batch_preview_v1"
TASKFORGE_TASK_MEMORY_CONTRACT_NAME = "taskforge_task_memory_v1"
TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME = "taskforge_task_execution_brief_v1"
TASKFORGE_INBOX_CONTRACT_NAME = "taskforge_inbox_v1"
INFOSTREAM_WEEKLY_STATS_CONTRACT_NAME = "infostream_weekly_stats_v1"
YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME = "youtube_intake_review_v1"
YOUTUBE_RECEIPTS_CONTRACT_NAME = "youtube_receipts_v1"
WEALTHPULSE_REVIEW_CONTRACT_NAME = "wealthpulse_review_v1"
COMMAND_CENTER_BUNDLE_CONTRACT_NAME = "command_center_bundle_v1"
SUBSYSTEM_INVENTORY_CONTRACT_NAME = CONTROL_PLANE_SUBSYSTEM_REGISTRY_CONTRACT_NAME
ACTION_CATALOG_CONTRACT_NAME = CONTROL_PLANE_ACTION_CATALOG_CONTRACT_NAME
SESSION_START_BUNDLE_CONTRACT_NAME = CONTROL_PLANE_SESSION_START_BUNDLE_CONTRACT_NAME
AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME = "agent_cockpit_operator_brief_v1"
AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME = "agent_cockpit_action_plan_preview_v1"
AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME = "agent_cockpit_permission_explain_v1"
ACTUATION_STATUS_BUNDLE_CONTRACT_NAME = "actuation_status_bundle_v1"
SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME = "survival_pack_status_bundle_v1"
MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME = "mail_triage_status_bundle_v1"
CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME = "calendar_time_status_bundle_v1"
LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME = "lifelog_skill_status_bundle_v1"
LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME = "lifelog_review_hub_bundle_v1"
NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME = "netweave_operator_review_bundle_v1"
EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME = "execute_actuation_adapter_v1"
TOPIC_RESEARCH_HISTORY_CONTRACT_NAME = "topic_research_history_v1"
TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME = "topic_research_closeout_bundle_v1"
TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME = "topic_research_run_detail_v1"
TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME = "topic_research_findings_v1"
TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME = "topic_watchlist_registry_v1"
UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME = "upsert_topic_watchlist_v1"
TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME = "topic_research_kb_candidates_v1"
MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME = "monthly_topic_landscape_status_v1"
DAILY_BRIEFING_DRY_RUN_CONTRACT_NAME = "daily_briefing_dry_run_v1"
TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME = "preview_topic_research_v1"
TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME = "preview_topic_research_execution_request_v1"
EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME = "execute_topic_research_v1"
MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME = "preview_monthly_topic_landscape_v1"
EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME = "execute_monthly_topic_landscape_v1"
PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME = "publish_topic_research_report_v1"
PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME = "parent_side_effect_approval_bundle_v1"
APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME = "approved_parent_side_effect_execution_v1"
PARENT_APPROVAL_LEDGER_CONTRACT_NAME = "parent_approval_ledger_v1"
PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME = "parent_execution_receipts_v1"
PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME = "parent_kb_reconcile_approval_bundle_v1"
APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME = "approved_parent_kb_reconcile_execution_v1"
TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME = "taskforge_inbox_batch_apply_approval_bundle_v1"
APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME = "approved_taskforge_inbox_batch_apply_execution_v1"
INSPECT_CONTROL_PLANE_RECENT_RECEIPTS_CONTRACT_NAME = "inspect_control_plane_recent_receipts_v1"
CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME = "control_plane_receipt_lookup_by_request_id_v1"
OPERATOR_TODAY_BUNDLE_CONTRACT_NAME = "operator_today_bundle_v1"
PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME = "profile_tool_coverage_diff_v1"
CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME = "control_plane_tool_health_matrix_v1"
MARK_TEST_ARTIFACT_CONTRACT_NAME = "mark_test_artifact_v1"
SHARED_READ_MODEL_CONTRACTS = {
    SNAPSHOT_BACKLOG_CONTRACT_NAME: {
        "contract_name": SNAPSHOT_BACKLOG_CONTRACT_NAME,
        "payload_modes": ["backlog_window"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    },
    TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME,
        "payload_modes": ["topic_research_execution_request_preview"],
        "risk_level": "L0",
        "tool_access": "preview_only",
        "required_fields": [
            "status",
            "mode",
            "topic",
            "execution_request",
            "expected_writes",
            "risk_summary",
            "operator_confirmation_required",
            "db_write_count",
        ],
        "required_inputs": ["topic"],
        "optional_inputs": ["preview_payload", "watchlist_set", "locale", "window_days", "depth", "delivery_mode"],
        "persistence": {"write_count": 0, "receipt_count": 0},
        "non_goals": ["execute_topic_research", "topic_research_history_write", "artifact_stage", "publish"],
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME: {
        "contract_name": INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME,
        "payload_modes": ["single_run", "recent_runs", "summary"],
        "shared_consumers": ["cli", "control_plane", "smoke_client"],
    },
    CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME,
        "payload_modes": ["gate_summary"],
        "required_fields": ["status", "summary", "operator_summary"],
        "operator_summary_fields": ["status", "summary", "operator_summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    OPERATOR_KPI_COCKPIT_CONTRACT_NAME: {
        "contract_name": OPERATOR_KPI_COCKPIT_CONTRACT_NAME,
        "payload_modes": ["operator_kpi_cockpit"],
        "required_fields": ["status", "generated_at", "summary", "health", "quality", "cost", "backlog", "retry_pressure"],
        "operator_summary_fields": ["status", "generated_at", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_DASHBOARD_CONTRACT_NAME: {
        "contract_name": TASKFORGE_DASHBOARD_CONTRACT_NAME,
        "payload_modes": ["dashboard_snapshot"],
        "required_fields": ["status", "generated_at", "drift_alerts"],
        "operator_summary_fields": ["status", "generated_at", "drift_alerts"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_DAILY_REVIEW_CONTRACT_NAME: {
        "contract_name": TASKFORGE_DAILY_REVIEW_CONTRACT_NAME,
        "payload_modes": ["daily_review"],
        "required_fields": ["status", "generated_at", "summary", "daily_loop"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME: {
        "contract_name": TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME,
        "payload_modes": ["project_controls"],
        "required_fields": ["status", "items", "count"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME: {
        "contract_name": TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME,
        "payload_modes": ["control_history"],
        "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        "operator_summary_fields": ["status", "generated_at", "scope", "summary", "runs"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME: {
        "contract_name": TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME,
        "payload_modes": ["governance_snapshot"],
        "required_fields": ["status", "governance_score", "project_controls", "run_count"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME: {
        "contract_name": TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME,
        "payload_modes": ["autopilot_history"],
        "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME: {
        "contract_name": TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME,
        "payload_modes": ["project_review"],
        "required_fields": ["status", "project", "control"],
        "required_inputs": ["project_id"],
        "input_examples": [{"project_id": "proj-123"}],
        "missing_input_failure": {"status": "missing_input", "reason": "project_id_required"},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_TASK_MEMORY_CONTRACT_NAME: {
        "contract_name": TASKFORGE_TASK_MEMORY_CONTRACT_NAME,
        "payload_modes": ["task_memory"],
        "required_fields": ["status", "task", "summary", "events"],
        "required_inputs": ["task_id"],
        "input_examples": [{"task_id": "task-123"}],
        "missing_input_failure": {"status": "missing_input", "reason": "task_id_required"},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME: {
        "contract_name": TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME,
        "payload_modes": ["task_execution_brief"],
        "required_fields": ["status", "task", "next_action", "suggested_actions"],
        "required_inputs": ["task_id"],
        "input_examples": [{"task_id": "task-123"}],
        "missing_input_failure": {"status": "missing_input", "reason": "task_id_required"},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_INBOX_CONTRACT_NAME: {
        "contract_name": TASKFORGE_INBOX_CONTRACT_NAME,
        "payload_modes": ["inbox_snapshot"],
        "required_fields": ["status", "summary", "items"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_TODAY_PLAN_CONTRACT_NAME: {
        "contract_name": TASKFORGE_TODAY_PLAN_CONTRACT_NAME,
        "payload_modes": ["today_plan"],
        "required_fields": ["status", "generated_at", "execution_queue", "focus_budget", "commitment_summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_REMINDERS_CONTRACT_NAME: {
        "contract_name": TASKFORGE_REMINDERS_CONTRACT_NAME,
        "payload_modes": ["reminders"],
        "required_fields": ["status", "generated_at", "summary", "reminders", "escalations"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME: {
        "contract_name": TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME,
        "payload_modes": ["control_actions"],
        "required_fields": ["status", "generated_at", "actions", "summary"],
        "operator_summary_fields": ["status", "generated_at", "actions", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME: {
        "contract_name": TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME,
        "payload_modes": ["control_remediation"],
        "required_fields": ["status", "generated_at", "hooks", "summary"],
        "operator_summary_fields": ["status", "generated_at", "hooks", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME,
        "payload_modes": ["batch_governance"],
        "required_fields": ["status", "generated_at", "lease_warning_minutes", "summary", "recommended_focus_lane", "lane_summaries", "expiring_leases", "playbooks", "recommended_tools"],
        "operator_summary_fields": ["status", "summary", "recommended_focus_lane", "lane_summaries"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME,
        "payload_modes": ["operator_actions"],
        "required_fields": ["status", "generated_at", "summary", "pending_approvals", "active_leases", "recovery_queue", "pending_kb_reconciliations", "staged_workflow_governance", "recommended_tools"],
        "operator_summary_fields": ["status", "generated_at", "summary", "recommended_tools"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME,
        "payload_modes": ["guided_workflow"],
        "required_fields": ["status", "generated_at", "summary", "workflow_contract", "workflow_steps", "next_step", "recommended_sequence"],
        "operator_summary_fields": ["status", "summary", "next_step", "recommended_sequence"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME: {
        "contract_name": TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME,
        "payload_modes": ["project_feedback_preview"],
        "required_fields": ["status", "generated_at", "governance_score", "items", "apply_updates"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME: {
        "contract_name": TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME,
        "payload_modes": ["inbox_batch_preview"],
        "required_fields": ["status", "generated_at", "summary", "decisions"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME: {
        "contract_name": YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME,
        "payload_modes": ["youtube_intake_review"],
        "required_fields": ["status", "generated_at", "summary", "latest_runs", "recent_video_outcomes"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    YOUTUBE_RECEIPTS_CONTRACT_NAME: {
        "contract_name": YOUTUBE_RECEIPTS_CONTRACT_NAME,
        "payload_modes": ["youtube_receipts"],
        "required_fields": ["status", "receipt_count", "receipts", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    WEALTHPULSE_REVIEW_CONTRACT_NAME: {
        "contract_name": WEALTHPULSE_REVIEW_CONTRACT_NAME,
        "payload_modes": ["wealthpulse_review"],
        "required_fields": ["status", "generated_at", "since_days", "portfolio", "summary", "activity"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TOPIC_RESEARCH_HISTORY_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_HISTORY_CONTRACT_NAME,
        "payload_modes": ["research_history"],
        "required_fields": ["status", "count", "items"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    COMMAND_CENTER_BUNDLE_CONTRACT_NAME: {
        "contract_name": COMMAND_CENTER_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["command_center_bundle"],
        "required_fields": [
            "status",
            "session_bootstrap",
            "capability_profiles",
            "cockpit_registry",
            "subsystem_inventory",
            "action_catalog_summary",
            "profile_permission_summary",
            "next_safe_actions",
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
        "shared_consumers": ["control_plane", "external_client"],
    },
    SUBSYSTEM_INVENTORY_CONTRACT_NAME: {
        "contract_name": SUBSYSTEM_INVENTORY_CONTRACT_NAME,
        "payload_modes": ["subsystem_inventory"],
        "required_fields": ["status", "contract_name", "subsystems", "summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    ACTION_CATALOG_CONTRACT_NAME: {
        "contract_name": ACTION_CATALOG_CONTRACT_NAME,
        "payload_modes": ["action_catalog"],
        "required_fields": ["status", "contract_name", "capabilities", "summary", "next_safe_actions"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    SESSION_START_BUNDLE_CONTRACT_NAME: {
        "contract_name": SESSION_START_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["session_start_bundle"],
        "required_fields": [
            "status",
            "contract_name",
            "session_bootstrap",
            "subsystem_inventory",
            "action_catalog_summary",
            "profile_permission_summary",
            "operator_gate_summary",
            "next_safe_actions",
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME: {
        "contract_name": AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME,
        "payload_modes": ["operator_brief"],
        "required_fields": [
            "status",
            "contract_name",
            "generated_at",
            "session_context",
            "headline",
            "system_posture",
            "attention_sections",
            "recommended_next_steps",
            "blocked_or_needs_confirmation",
            "recent_receipts_and_recovery",
            "permission_summary",
            "safe_response_guidance",
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME: {
        "contract_name": AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME,
        "payload_modes": ["action_plan_preview"],
        "required_fields": [
            "status",
            "contract_name",
            "user_intent",
            "interpreted_scope",
            "proposed_read_steps",
            "proposed_preview_steps",
            "proposed_write_steps",
            "proposed_receipt_steps",
            "required_confirmations",
            "risk_summary",
            "stop_conditions",
            "response_guidance",
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME: {
        "contract_name": AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME,
        "payload_modes": ["permission_explain"],
        "required_fields": [
            "status",
            "contract_name",
            "session_context",
            "allowed_now",
            "needs_input",
            "needs_confirmation",
            "hidden_or_unavailable",
            "dangerous_or_forbidden",
            "switching_profile_guidance",
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    ACTUATION_STATUS_BUNDLE_CONTRACT_NAME: {
        "contract_name": ACTUATION_STATUS_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["actuation_status_bundle"],
        "required_fields": [
            "status",
            "registry",
            "recent_receipts",
            "recovery_queue",
            "recommended_tools",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME: {
        "contract_name": SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["survival_pack_bundle"],
        "required_fields": [
            "status",
            "surface",
            "recovery_readiness",
            "blocking_missing_keys",
            "advisory_missing_keys",
            "restore_manifest",
            "recovery_entrypoints",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME: {
        "contract_name": LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["lifelog_review_hub_bundle"],
        "required_fields": [
            "status",
            "surface",
            "write_mode",
            "generated_at",
            "summary",
            "weekly",
            "monthly",
            "calendar",
            "skill_log",
            "time_allocation",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME: {
        "contract_name": NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["netweave_operator_review_bundle"],
        "required_fields": [
            "status",
            "surface",
            "write_mode",
            "generated_at",
            "summary",
            "operator_review",
            "decision_queue",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME: {
        "contract_name": MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["mail_triage_bundle"],
        "required_fields": [
            "status",
            "surface",
            "write_mode",
            "summary",
            "triage_results",
            "action_candidates",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME: {
        "contract_name": CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["calendar_time_bundle"],
        "required_fields": [
            "status",
            "surface",
            "write_mode",
            "summary",
            "free_busy",
            "calendar",
            "time_allocation",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME: {
        "contract_name": LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["lifelog_skill_bundle"],
        "required_fields": [
            "status",
            "surface",
            "write_mode",
            "generated_at",
            "target_date",
            "summary",
            "items",
            "top_topics",
            "recommended_next_steps",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    },
    TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["research_closeout_bundle"],
        "required_fields": ["status", "selected_run", "taskforge_preview", "monthly_replay"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME,
        "payload_modes": ["research_run_detail"],
        "required_fields": ["status", "run"],
        "required_inputs": ["run_id"],
        "input_examples": [{"run_id": "20260406-120000-manual-topic-research"}],
        "missing_input_failure": {"status": "missing_input", "reason": "run_id_required"},
        "shared_consumers": ["control_plane", "external_client"],
    },
    TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME,
        "payload_modes": ["research_findings"],
        "required_fields": ["status", "count", "items"],
        "item_metadata_fields": ["source_type", "authority_level", "promotion_status"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME: {
        "contract_name": TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME,
        "payload_modes": ["watchlist_registry"],
        "required_fields": ["status", "watchlist_set", "count", "items"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME,
        "payload_modes": ["kb_candidates"],
        "required_fields": ["status", "count", "items"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME: {
        "contract_name": MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME,
        "payload_modes": ["monthly_topic_landscape_status"],
        "required_fields": ["status", "count", "items"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME: {
        "contract_name": PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["approval_bundle"],
        "required_fields": ["status", "parent_run_id", "requested_side_effects", "readiness", "commit_snapshot", "approval_request", "approval_verdict", "execution_lease"],
        "required_inputs": ["parent_run_id", "requested_side_effects"],
        "input_examples": [{"parent_run_id": "run-parent-1", "requested_side_effects": ["publish", "readback"]}],
        "missing_input_failure": {"status": "missing_input", "reason": "parent_run_id_required"},
        "approval_contracts": [
            CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
            CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
            CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    PARENT_APPROVAL_LEDGER_CONTRACT_NAME: {
        "contract_name": PARENT_APPROVAL_LEDGER_CONTRACT_NAME,
        "payload_modes": ["approval_ledger"],
        "required_fields": ["status", "lane", "parent_run_id", "count", "items", "request_statuses"],
        "required_inputs": ["lane", "parent_run_id", "limit"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME: {
        "contract_name": PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME,
        "payload_modes": ["execution_receipts"],
        "required_fields": ["status", "lane", "parent_run_id", "count", "items"],
        "required_inputs": ["lane", "parent_run_id", "limit"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME: {
        "contract_name": PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["approval_bundle"],
        "required_fields": ["status", "parent_run_id", "preview", "approval_request", "approval_verdict", "execution_lease"],
        "required_inputs": ["parent_run_id"],
        "input_examples": [{"parent_run_id": "run-parent-1"}],
        "missing_input_failure": {"status": "missing_input", "reason": "parent_run_id_required"},
        "approval_contracts": [
            CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME,
            CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME,
            CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME,
            CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME,
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME: {
        "contract_name": TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["approval_bundle"],
        "risk_level": "L0",
        "tool_access": "preview_only",
        "execution_mode": "controlled_dry_run",
        "db_write_count": 0,
        "approval_required": False,
        "required_fields": ["status", "lane", "parent_run_id", "preview", "approval_request", "approval_verdict", "execution_lease"],
        "required_inputs": ["limit", "accept_threshold"],
        "input_examples": [{"limit": 10, "accept_threshold": 85}],
        "approval_contracts": [
            TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME,
            CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME,
            CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME,
            CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME,
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    INSPECT_CONTROL_PLANE_RECENT_RECEIPTS_CONTRACT_NAME: {
        "contract_name": INSPECT_CONTROL_PLANE_RECENT_RECEIPTS_CONTRACT_NAME,
        "payload_modes": ["receipt_search"],
        "required_fields": ["status", "count", "items"],
        "item_required_fields": ["lane", "tool_name", "request_id", "created_at", "status", "summary"],
        "required_inputs": [],
        "optional_inputs": ["request_id", "lane", "query", "limit"],
        "input_examples": [{"lane": "world_intelligence_batch_actions", "limit": 20}],
        "shared_consumers": ["control_plane", "external_client"],
    },
    CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME,
        "payload_modes": ["request_id_receipt_lookup"],
        "risk_level": "L0",
        "tool_access": "read_only",
        "approval_required": False,
        "required_fields": ["status", "request_id", "match_count", "matches"],
        "item_required_fields": ["lane", "receipt_id", "request_id", "status", "created_at", "summary"],
        "required_inputs": ["request_id"],
        "non_goals": ["write_receipt", "mutate_business_object", "return_large_payload"],
        "failure_surface": {"missing_request_id": {"status": "invalid_input", "reason": "request_id_required"}},
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    OPERATOR_TODAY_BUNDLE_CONTRACT_NAME: {
        "contract_name": OPERATOR_TODAY_BUNDLE_CONTRACT_NAME,
        "payload_modes": ["daily_operator_cockpit_bundle"],
        "risk_level": "L0",
        "tool_access": "read_only",
        "approval_required": False,
        "required_fields": [
            "status",
            "generated_at",
            "summary",
            "sections",
            "recommended_next_reads",
            "recommended_next_confirmations",
            "blocked_attention_items",
        ],
        "optional_inputs": ["limit"],
        "non_goals": ["execute_action", "issue_approval", "write_receipt", "generate_article_body"],
        "failure_surface": ["subsystem_degraded", "source_unavailable", "partial_data"],
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME: {
        "contract_name": PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME,
        "payload_modes": ["profile_tool_visibility_diff"],
        "risk_level": "L0",
        "tool_access": "read_only",
        "approval_required": False,
        "required_fields": [
            "status",
            "profile",
            "visible_tool_count",
            "backend_tool_count",
            "hidden_tool_count",
            "hidden_tools",
            "risky_if_exposed",
        ],
        "optional_inputs": ["profile", "include_backend"],
        "non_goals": ["change_profile_scope", "grant_permission", "recommend_opening_l2_by_default"],
        "failure_surface": ["unknown_profile", "catalog_metadata_incomplete"],
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME,
        "payload_modes": ["tool_contract_health_matrix"],
        "risk_level": "L0",
        "tool_access": "read_only",
        "approval_required": False,
        "required_fields": ["status", "profile", "count", "items"],
        "optional_inputs": ["limit", "subsystem"],
        "non_goals": ["execute_tool", "repair_metadata", "write_receipt"],
        "failure_surface": ["metadata_missing", "receipt_source_unavailable", "partial_data"],
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
}
SHARED_READ_MODEL_CONTRACTS.update(WORLD_INTELLIGENCE_SHARED_READ_MODEL_CONTRACTS)
SHARED_READ_MODEL_CONTRACTS.update(KNOWLEDGE_SHARED_READ_MODEL_CONTRACTS)
SHARED_READ_MODEL_CONTRACTS.update(CONTENT_WORKSPACE_SHARED_READ_MODEL_CONTRACTS)
APPEND_ONLY_WRITE_CONTRACTS = {
    **{
        key: dict(cast(dict[str, Any], value))
        for key, value in WORLD_INTELLIGENCE_APPEND_ONLY_WRITE_CONTRACTS.items()
    },
    **{
        key: dict(cast(dict[str, Any], value))
        for key, value in KNOWLEDGE_APPEND_ONLY_WRITE_CONTRACTS.items()
    },
    **{
        key: dict(cast(dict[str, Any], value))
        for key, value in CONTENT_WORKSPACE_APPEND_ONLY_WRITE_CONTRACTS.items()
    },
    MARK_TEST_ARTIFACT_CONTRACT_NAME: {
        "contract_name": MARK_TEST_ARTIFACT_CONTRACT_NAME,
        "execution_mode": "append_only_audit_marker",
        "risk_level": "L1",
        "operator_tool_access": "append_only_write",
        "tool_access": "append_only_write",
        "approval_required": False,
        "required_confirmation": True,
        "request_id_required": True,
        "actor_required": True,
        "reason_required": True,
        "idempotency_key": "request_id",
        "receipt_contract": CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME,
        "required_inputs": ["request_id", "actor", "reason", "target_type", "marker"],
        "optional_inputs": ["target_id", "selector"],
        "target_type_allowlist": [
            "hotlist_candidate",
            "hotlist_intake_receipt",
            "world_intelligence_receipt",
            "knowledge_receipt",
            "content_workspace_receipt",
            "topic_research_run",
            "approval_ledger_entry",
        ],
        "marker_allowlist": ["test_artifact", "ignored_test_data", "superseded_test_run"],
        "non_goals": ["delete_data", "rollback_state", "mutate_business_object", "hide_audit_log", "arbitrary_sql"],
        "failure_surface": {
            "missing_reason": {"status": "invalid_input", "reason": "reason_required"},
            "target_not_found": {"status": "not_found", "reason": "target_not_found"},
            "target_not_allowed": {"status": "invalid_input", "reason": "target_type_not_allowed"},
        },
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
}

CONTROLLED_EXECUTION_CONTRACTS = {
    EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME: {
        "contract_name": EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME,
        "execution_mode": "approval_gated_apply",
        "operator_tool_access": "approval_gated_write",
        "approved_scope": "local_cli_probe_only",
        "required_inputs": ["adapter_name", "operation", "approval_token"],
        "input_examples": [
            {
                "adapter_name": "local_cli_probe",
                "operation": "emit_probe_marker",
                "approval_token": {"approved": True, "reason": "test"},
            }
        ],
        "summary_fields": ["status", "adapter_name", "operation", "execution_receipt", "recovery"],
        "failure_surface": {
            "missing_approval": {
                "status": "blocked",
                "reason": "approval_required",
            },
            "unknown_adapter": {
                "status": "invalid_input",
                "reason": "adapter_not_registered",
            },
            "operation_not_allowed": {
                "status": "invalid_input",
                "reason": "operation_not_allowed",
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        "receipt_contract": "control_plane_write_execution_receipt_v1",
    },
    TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME: {
        "contract_name": TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME,
        "execution_mode": "controlled_preview",
        "operator_tool_access": "controlled_dry_run",
        "approved_scope": "topic_research_preview_only",
        "required_inputs": ["topic", "locale", "window_days", "depth", "delivery_mode"],
        "input_examples": [{"topic": "AI infra", "locale": "dual", "window_days": 30, "depth": "standard", "delivery_mode": "kb_only"}],
        "summary_fields": ["status", "mode", "run", "kb_candidates"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME: {
        "contract_name": UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME,
        "execution_mode": "controlled_execute",
        "operator_tool_access": "controlled_execute",
        "approved_scope": "topic_watchlist_upsert_only",
        "risk_level": "L1",
        "risk_semantics": "write_like_controlled_execution",
        "writes_fact_store": True,
        "requires_reason": True,
        "required_inputs": ["topic", "watchlist_set", "locales", "notes", "enabled"],
        "input_examples": [
            {
                "topic": "AI coding agents",
                "watchlist_set": "default",
                "locales": ["en"],
                "notes": "monthly tracking",
                "enabled": True,
            }
        ],
        "summary_fields": ["status", "watchlist_set", "item"],
        "failure_surface": {
            "missing_topic": {
                "status": "invalid_input",
                "reason": "topic_required",
            }
        },
        "shared_consumers": ["control_plane", "external_client"],
    },
    EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME: {
        "contract_name": EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME,
        "execution_mode": "controlled_execute",
        "operator_tool_access": "controlled_execute",
        "approved_scope": "topic_research_execute_only",
        "risk_level": "L1",
        "risk_semantics": "writes_fact_store_and_stages_kb_candidates",
        "writes_fact_store": True,
        "stages_kb_candidates": True,
        "requires_preview": True,
        "requires_reason": True,
        "required_inputs": ["topic", "locale", "window_days", "depth", "delivery_mode"],
        "input_examples": [{"topic": "AI infra", "locale": "dual", "window_days": 30, "depth": "deep", "delivery_mode": "kb_only"}],
        "summary_fields": ["status", "mode", "run", "publish_result"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME: {
        "contract_name": MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME,
        "execution_mode": "controlled_preview",
        "operator_tool_access": "controlled_dry_run",
        "approved_scope": "monthly_topic_landscape_preview_only",
        "required_inputs": ["watchlist_set", "locale", "window_days", "depth"],
        "input_examples": [{"watchlist_set": "default", "locale": "dual", "window_days": 30, "depth": "standard"}],
        "summary_fields": ["status", "mode", "run", "child_runs"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME: {
        "contract_name": EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME,
        "execution_mode": "controlled_execute",
        "operator_tool_access": "controlled_execute",
        "approved_scope": "monthly_topic_landscape_execute_only",
        "risk_level": "L1",
        "risk_semantics": "writes_fact_store_and_stages_kb_candidates",
        "writes_fact_store": True,
        "stages_kb_candidates": True,
        "requires_preview": True,
        "requires_reason": True,
        "required_inputs": ["watchlist_set", "locale", "window_days", "depth"],
        "input_examples": [{"watchlist_set": "default", "locale": "dual", "window_days": 30, "depth": "standard"}],
        "summary_fields": ["status", "mode", "run", "child_runs"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME: {
        "contract_name": PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME,
        "execution_mode": "controlled_publish",
        "operator_tool_access": "controlled_execute",
        "approved_scope": "topic_research_report_publish_only",
        "risk_level": "L2",
        "risk_semantics": "external_telegram_publish",
        "requires_explicit_approval": True,
        "requires_reason": True,
        "telegram_required": True,
        "required_inputs": ["run_id"],
        "input_examples": [{"run_id": "20260406-120000-manual-topic-research"}],
        "summary_fields": ["status", "message_count", "chat_id"],
        "shared_consumers": ["control_plane", "external_client"],
    },
    APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME: {
        "contract_name": APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME,
        "execution_mode": "bounded_write",
        "operator_tool_access": "approval_gated_write",
        "approved_scope": "approved_parent_side_effects_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
        "input_examples": [
            {
                "parent_run_id": "run-parent-1",
                "approval_verdict": {
                    "contract_name": CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
                    "parent_run_id": "run-parent-1",
                    "approved_side_effects": ["publish", "readback"],
                    "verdict": "approved",
                },
                "execution_lease": {
                    "contract_name": CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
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
    },
    APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME: {
        "contract_name": APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME,
        "execution_mode": "bounded_write",
        "operator_tool_access": "approval_gated_write",
        "approved_scope": "approved_parent_kb_reconcile_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
        "input_examples": [
            {
                "parent_run_id": "run-parent-1",
                "approval_verdict": {
                    "contract_name": CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME,
                    "parent_run_id": "run-parent-1",
                    "approved_operations": ["kb_reconcile"],
                    "verdict": "approved",
                },
                "execution_lease": {
                    "contract_name": CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME,
                    "parent_run_id": "run-parent-1",
                    "approved_operations": ["kb_reconcile"],
                    "lease_status": "active",
                },
            }
        ],
        "summary_fields": ["status", "parent_run_id", "approved_operations", "applied_operations", "blocked_operations", "result", "execution_receipt"],
        "failure_surface": {
            "missing_approval": {
                "status": "invalid_input",
                "reason": "approved_operations_required",
            },
            "blocked_receipt": {
                "status": "blocked",
                "reason": "parent_kb_receipt_incomplete",
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME: {
        "contract_name": APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME,
        "execution_mode": "bounded_write",
        "operator_tool_access": "approval_gated_write",
        "approved_scope": "approved_taskforge_inbox_batch_apply_only",
        "required_inputs": ["parent_run_id", "approval_verdict", "execution_lease"],
        "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
        "input_examples": [
            {
                "parent_run_id": "20260404-090000-inbox-batch-preview",
                "approval_verdict": {
                    "contract_name": CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME,
                    "parent_run_id": "20260404-090000-inbox-batch-preview",
                    "approved_operations": ["apply_inbox_batch"],
                    "verdict": "approved",
                },
                "execution_lease": {
                    "contract_name": CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME,
                    "parent_run_id": "20260404-090000-inbox-batch-preview",
                    "approved_operations": ["apply_inbox_batch"],
                    "lease_status": "active",
                },
            }
        ],
        "summary_fields": ["status", "parent_run_id", "approved_operations", "applied_operations", "blocked_operations", "result", "execution_receipt"],
        "failure_surface": {
            "missing_approval": {
                "status": "invalid_input",
                "reason": "approved_operations_required",
            },
            "no_changes_applied": {
                "status": "blocked",
                "reason": "taskforge_inbox_batch_no_changes_applied",
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
    CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME: {
        "contract_name": CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME,
        "execution_mode": "governance_write",
        "operator_tool_access": "governance_write",
        "approved_scope": "cancel_pending_parent_write_request_only",
        "risk_level": "inherits_lane_risk",
        "requires_pending_request_context": True,
        "requires_reason": True,
        "required_inputs": ["request_id", "lane", "reason"],
        "input_examples": [
            {
                "request_id": "req-123",
                "lane": "parent_side_effects",
                "reason": "operator_cancelled",
            }
        ],
        "summary_fields": ["status", "request_id", "lane", "parent_run_id", "cancellation_status", "lease_status", "reason"],
        "failure_surface": {
            "missing_request_id": {
                "status": "invalid_input",
                "reason": "request_id_required",
            },
            "already_executed": {
                "status": "blocked",
                "reason": "request_already_executed",
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    },
}

CONTROLLED_EXECUTION_CONTRACTS.update(WORLD_INTELLIGENCE_CONTROLLED_EXECUTION_CONTRACTS)
CONTROLLED_EXECUTION_CONTRACTS.update(KNOWLEDGE_CONTROLLED_EXECUTION_CONTRACTS)

CONTROL_PLANE_TOOL_SPECS = (
    {"name": "recent_traces", "category": "trace", "risk": "low", "description": "返回最近 runtime traces 的结构化摘要。"},
    {"name": "snapshot_backlog", "category": "snapshot", "risk": "low", "description": "返回最近预警但尚未结算的 backlog 文章摘要。", "contract": SNAPSHOT_BACKLOG_CONTRACT_NAME},
    {"name": "incomplete_trace_audit", "category": "trace", "risk": "low", "description": "返回 incomplete traces 的恢复审计视图。", "contract": INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME},
    {"name": "incomplete_trace_summary", "category": "trace", "risk": "low", "description": "返回 incomplete traces 的 operator 简明摘要。", "contract": INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME},
    {"name": "taskforge_dashboard", "category": "taskforge", "risk": "low", "description": "返回 TaskForge 控制面 dashboard 的结构化只读摘要。", "contract": TASKFORGE_DASHBOARD_CONTRACT_NAME},
    {"name": "taskforge_daily_review", "category": "taskforge", "risk": "low", "description": "返回 TaskForge 日常 review 的结构化只读摘要。", "contract": TASKFORGE_DAILY_REVIEW_CONTRACT_NAME},
    {"name": "taskforge_project_controls", "category": "taskforge", "risk": "low", "description": "返回 TaskForge 项目控制视图列表。", "contract": TASKFORGE_PROJECT_CONTROLS_CONTRACT_NAME},
    {"name": "taskforge_control_history", "category": "taskforge", "risk": "low", "description": "返回 TaskForge 控制面历史摘要。", "contract": TASKFORGE_CONTROL_HISTORY_CONTRACT_NAME},
    {"name": "taskforge_governance_snapshot", "category": "taskforge", "risk": "low", "description": "返回 TaskForge governance scorecard 与项目风险快照。", "contract": TASKFORGE_GOVERNANCE_SNAPSHOT_CONTRACT_NAME},
    {"name": "taskforge_autopilot_history", "category": "taskforge", "risk": "low", "description": "返回 TaskForge daily/weekly autopilot 运行历史摘要。", "contract": TASKFORGE_AUTOPILOT_HISTORY_CONTRACT_NAME},
    {"name": "taskforge_project_review", "category": "taskforge", "risk": "low", "description": "返回单个 TaskForge 项目的控制视图与诊断摘要。", "contract": TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME},
    {"name": "taskforge_today_plan", "category": "taskforge", "risk": "low", "description": "返回 TaskForge today plan 的结构化只读视图。", "contract": TASKFORGE_TODAY_PLAN_CONTRACT_NAME},
    {"name": "taskforge_reminders", "category": "taskforge", "risk": "low", "description": "返回 TaskForge reminders 与 escalation 摘要。", "contract": TASKFORGE_REMINDERS_CONTRACT_NAME},
    {"name": "taskforge_control_actions", "category": "taskforge", "risk": "low", "description": "返回 TaskForge 控制面 action board 的结构化只读摘要。", "contract": TASKFORGE_CONTROL_ACTIONS_CONTRACT_NAME},
    {"name": "taskforge_control_remediation", "category": "taskforge", "risk": "low", "description": "返回 TaskForge remediation hooks 的结构化只读摘要。", "contract": TASKFORGE_CONTROL_REMEDIATION_CONTRACT_NAME},
    {"name": "control_plane_batch_governance", "category": "control_plane", "risk": "low", "description": "按 lane 聚合 bounded write queue、即将过期 lease 与推荐焦点。", "contract": CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME},
    {"name": "control_plane_operator_actions", "category": "control_plane", "risk": "low", "description": "汇总当前 approval/lease/KB reconcile 队列与推荐动作。", "contract": CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME},
    {"name": "control_plane_guided_workflow", "category": "control_plane", "risk": "low", "description": "返回 bounded write operator 的 guided workflow。", "contract": CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME},
    {"name": "taskforge_project_feedback_preview", "category": "taskforge", "risk": "low", "description": "返回 TaskForge project feedback preview 的结构化只读摘要。", "contract": TASKFORGE_PROJECT_FEEDBACK_PREVIEW_CONTRACT_NAME},
    {"name": "taskforge_inbox_batch_preview", "category": "taskforge", "risk": "low", "description": "返回 TaskForge inbox batch preview 的结构化只读摘要。", "contract": TASKFORGE_INBOX_BATCH_PREVIEW_CONTRACT_NAME},
    {"name": "taskforge_inbox", "category": "taskforge", "risk": "low", "description": "返回 TaskForge inbox 的结构化只读摘要。", "contract": TASKFORGE_INBOX_CONTRACT_NAME},
    {"name": "taskforge_task_memory", "category": "taskforge", "risk": "low", "description": "返回单个 TaskForge 任务的记忆摘要。", "contract": TASKFORGE_TASK_MEMORY_CONTRACT_NAME},
    {"name": "taskforge_task_execution_brief", "category": "taskforge", "risk": "low", "description": "返回单个 TaskForge 任务的执行简报。", "contract": TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME},
    {"name": "subsystem_inventory", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "返回 Agent 驾驶舱已注册 subsystem inventory 与可发现入口。", "contract": SUBSYSTEM_INVENTORY_CONTRACT_NAME},
    {"name": "action_catalog", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "返回 profile-aware action catalog、风险语义与 next safe actions。", "contract": ACTION_CATALOG_CONTRACT_NAME},
    {"name": "session_start_bundle", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "返回 Agent 驾驶舱会话启动 bundle。", "contract": SESSION_START_BUNDLE_CONTRACT_NAME},
    {"name": "agent_cockpit_operator_brief", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "返回面向人类操作的 Agent 驾驶舱摘要材料包。", "contract": AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME},
    {"name": "agent_cockpit_action_plan_preview", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "根据用户意图生成只读行动计划 preview，不执行写操作。", "contract": AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME},
    {"name": "agent_cockpit_permission_explain", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "解释当前 profile/session 的能力、缺口和确认边界。", "contract": AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME},
    {"name": "command_center_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 4 Command Center 前台聚合面。", "contract": COMMAND_CENTER_BUNDLE_CONTRACT_NAME},
    {"name": "actuation_status_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 6 actuation adapter readiness / receipt / recovery 摘要。", "contract": ACTUATION_STATUS_BUNDLE_CONTRACT_NAME},
    {"name": "survival_pack_status_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 5A 生存包 / 异地逃生舱状态摘要。", "contract": SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME},
    {"name": "mail_triage_status_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 5B 邮件分诊 preview surface。", "contract": MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME, "tool_access": "preview_only"},
    {"name": "calendar_time_status_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 5C 日历 / free-busy / time-blocking 状态摘要。", "contract": CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME},
    {"name": "lifelog_skill_status_bundle", "category": "control_plane", "risk": "low", "description": "返回 Wave 5D LifeLog skill / blocker 状态摘要。", "contract": LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME},
    {"name": "lifelog_review_hub_bundle", "category": "lifelog", "risk": "low", "description": "返回 Wave 7 LifeLog review hub 只读聚合面。", "contract": LIFELOG_REVIEW_HUB_BUNDLE_CONTRACT_NAME},
    {"name": "netweave_operator_review_bundle", "category": "netweave", "risk": "low", "description": "返回 Wave 7 NetWeave operator review / decision queue 聚合面。", "contract": NETWEAVE_OPERATOR_REVIEW_BUNDLE_CONTRACT_NAME},
    {"name": "topic_research_history", "category": "topic_research", "risk": "low", "description": "返回 topic research 历史运行摘要。", "contract": TOPIC_RESEARCH_HISTORY_CONTRACT_NAME},
    {"name": "topic_research_closeout_bundle", "category": "topic_research", "risk": "low", "description": "返回 Wave 3 Second Brain closeout 聚合面。", "contract": TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME},
    {"name": "topic_research_run_detail", "category": "topic_research", "risk": "low", "description": "返回单次 topic research run 的详情。", "contract": TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME},
    {"name": "topic_research_findings", "category": "topic_research", "risk": "low", "description": "返回 topic research findings 列表。", "contract": TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME},
    {"name": "topic_watchlist_registry", "category": "topic_research", "risk": "low", "description": "返回 topic research watchlist registry。", "contract": TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME},
    {"name": "upsert_topic_watchlist", "category": "topic_research", "risk": "low", "description": "新增或更新 topic research watchlist 条目。", "execution_contract": UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME},
    {"name": "topic_research_kb_candidates", "category": "topic_research", "risk": "low", "description": "返回 topic research KB candidates。", "contract": TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME},
    {"name": "monthly_topic_landscape_status", "category": "topic_research", "risk": "low", "description": "返回月度 topic landscape 历史状态。", "contract": MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME},
    {"name": "execute_actuation_adapter", "category": "control_plane", "risk": "low", "description": "在本地 allowlist 边界内执行一条 approval-gated actuation adapter PoC。", "execution_contract": EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME},
    {"name": "preview_topic_research", "category": "topic_research", "risk": "low", "description": "受控预演一次 topic research。", "execution_contract": TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME},
    {"name": "preview_topic_research_execution_request", "category": "topic_research", "risk": "low", "risk_level": "L0", "description": "从 topic research preview 生成 execute_topic_research 参数草案，不执行、不写 history。", "contract": TOPIC_RESEARCH_EXECUTION_REQUEST_CONTRACT_NAME, "tool_access": "preview_only"},
    {"name": "execute_topic_research", "category": "topic_research", "risk": "low", "description": "执行一次 topic research 并落库。", "execution_contract": EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME},
    {"name": "preview_monthly_topic_landscape", "category": "topic_research", "risk": "low", "description": "受控预演一次 monthly topic landscape。", "execution_contract": MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME},
    {"name": "execute_monthly_topic_landscape", "category": "topic_research", "risk": "low", "description": "执行一次 monthly topic landscape 并落库。", "execution_contract": EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME},
    {"name": "publish_topic_research_report", "category": "topic_research", "risk": "low", "description": "把已落库的 topic research report 发送到 Telegram。", "execution_contract": PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME},
    {"name": "request_parent_side_effect_approval", "category": "control_plane", "risk": "low", "description": "基于既有 parent run 构造 parent side effects 的审批请求、结论与租约。", "contract": PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME, "tool_access": "approval_request"},
    {"name": "execute_approved_parent_side_effects", "category": "control_plane", "risk": "low", "description": "对既有 parent run 执行显式批准过的 bounded parent side effects。", "execution_contract": APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME},
    {"name": "preview_parent_kb_reconcile", "category": "control_plane", "risk": "low", "description": "基于既有 parent run 构造 parent KB reconcile preview 与审批 bundle。", "contract": PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME, "tool_access": "approval_request"},
    {"name": "execute_approved_parent_kb_reconcile", "category": "control_plane", "risk": "low", "description": "对既有 parent run 执行显式批准过的 KB reconcile。", "execution_contract": APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME},
    {"name": "preview_taskforge_inbox_batch_apply", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "基于 TaskForge inbox batch preview 构造 dry-run approval bundle；不应用、不写 receipt。", "contract": TASKFORGE_INBOX_BATCH_APPLY_APPROVAL_BUNDLE_CONTRACT_NAME, "tool_access": "preview_only"},
    {"name": "execute_approved_taskforge_inbox_batch_apply", "category": "control_plane", "risk": "low", "description": "执行显式批准过的 TaskForge inbox batch apply。", "execution_contract": APPROVED_TASKFORGE_INBOX_BATCH_APPLY_EXECUTION_CONTRACT_NAME},
    {"name": "inspect_parent_approval_ledger", "category": "control_plane", "risk": "low", "description": "读取 bounded write approval ledger 审计记录。", "contract": PARENT_APPROVAL_LEDGER_CONTRACT_NAME},
    {"name": "inspect_parent_execution_receipts", "category": "control_plane", "risk": "low", "description": "读取 bounded write execution receipts 审计记录。", "contract": PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME},
    {"name": "cancel_parent_write_request", "category": "control_plane", "risk": "low", "description": "取消尚未完成的 bounded write request，并显式回收 active lease。", "execution_contract": CONTROL_PLANE_WRITE_REQUEST_CANCELLATION_CONTRACT_NAME},
    {"name": "control_plane_operator_gate", "category": "control_plane", "risk": "low", "description": "联动主线三层 frontdoor 健康信号与 control-plane smoke，返回 operator 级 gate 摘要。", "contract": CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME},
    {"name": "operator_kpi_cockpit", "category": "control_plane", "risk": "low", "description": "汇总 health/cost/backlog/retry pressure 的统一 operator KPI cockpit。", "contract": OPERATOR_KPI_COCKPIT_CONTRACT_NAME},
    {"name": "youtube_intake_review", "category": "youtube", "risk": "low", "description": "返回 YouTube intake 最近运行与视频结果摘要。", "contract": YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME},
    {"name": "youtube_receipts", "category": "youtube", "risk": "low", "description": "返回 YouTube staging import receipts 摘要。", "contract": YOUTUBE_RECEIPTS_CONTRACT_NAME},
    {"name": "wealthpulse_review", "category": "wealthpulse", "risk": "low", "description": "返回 WealthPulse 近期组合与决策回顾摘要。", "contract": WEALTHPULSE_REVIEW_CONTRACT_NAME},
    {"name": "list_control_plane_tools", "category": "control_plane", "risk": "low", "description": "返回控制平面工具目录与分类元数据。"},
    {"name": "control_plane_about", "category": "control_plane", "risk": "low", "description": "返回控制平面的基础状态与配置摘要。"},
    {"name": "inspect_control_plane_recent_receipts", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "汇总查询所有 receipt lane 的最近 receipt 行，只读不写。", "contract": INSPECT_CONTROL_PLANE_RECENT_RECEIPTS_CONTRACT_NAME},
    {"name": "control_plane_receipt_lookup_by_request_id", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "按 request_id 跨 receipt lane 查询审计收据，只读不写。", "contract": CONTROL_PLANE_RECEIPT_LOOKUP_BY_REQUEST_ID_CONTRACT_NAME},
    {"name": "operator_today_bundle", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "聚合 Hermes 日常第一屏摘要；只读、可 partial degraded。", "contract": OPERATOR_TODAY_BUNDLE_CONTRACT_NAME},
    {"name": "profile_tool_coverage_diff", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "解释当前 profile 与后端全量工具之间的可见性差异。", "contract": PROFILE_TOOL_COVERAGE_DIFF_CONTRACT_NAME},
    {"name": "control_plane_tool_health_matrix", "category": "control_plane", "risk": "low", "risk_level": "L0", "description": "列出工具合同健康、风险边界和建议测试类型。", "contract": CONTROL_PLANE_TOOL_HEALTH_MATRIX_CONTRACT_NAME},
    {"name": "mark_test_artifact", "category": "control_plane", "risk": "medium", "risk_level": "L1", "description": "以 append-only 审计标记测试产物，不删除、不回滚、不改业务对象。", "write_contract": MARK_TEST_ARTIFACT_CONTRACT_NAME, "tool_access": "append_only_write"},
)
CONTROL_PLANE_TOOL_SPECS = (
    *CONTROL_PLANE_TOOL_SPECS,
    *WORLD_INTELLIGENCE_TOOL_SPECS,
    *KNOWLEDGE_TOOL_SPECS,
    *CONTENT_WORKSPACE_TOOL_SPECS,
)


def _legacy_risk_to_tier(risk: str) -> str:
    return {
        "low": "L0",
        "medium": "L1",
        "high": "L2",
    }.get(str(risk or "").strip(), "")


def _collect_risk_tiers(specs: Sequence[dict[str, Any]]) -> list[str]:
    tiers = {
        str(spec.get("risk_level") or _legacy_risk_to_tier(str(spec.get("risk") or ""))).strip()
        for spec in list(specs or [])
        if isinstance(spec, dict)
    }
    return sorted(tier for tier in tiers if tier)


def build_tool_catalog(
    *,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
) -> dict:
    """返回控制平面工具目录的稳定 payload。"""
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    scoped_specs = _resolve_scoped_tool_specs(capability_profile=resolved_capability_profile)
    tools = [_build_catalog_tool_entry(item) for item in scoped_specs]
    session_bootstrap = None
    if any(str(value or "").strip() for value in (capability_profile, cockpit_name, principal_id, session_id)):
        session_bootstrap = _build_active_session_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
            tool_names=[tool["name"] for tool in tools],
        )
    return {
        "status": "ok",
        "server_name": CONTROL_PLANE_SERVER_NAME,
        "tool_count": len(tools),
        "categories": sorted({tool["category"] for tool in tools}),
        "category_counts": _build_category_counts(tools),
        "risk_levels": sorted({tool["risk"] for tool in tools}),
        "risk_tiers": _collect_risk_tiers(tools),
        "operator_surface": build_operator_surface_metadata(active_session=session_bootstrap),
        "shared_contracts": build_shared_contract_inventory_payload(),
        "write_contracts": build_write_contract_inventory_payload(),
        "client_contract": build_external_client_contract_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=cockpit_name,
        ),
        **({"active_session": session_bootstrap} if session_bootstrap else {}),
        "tools": tools,
    }


def build_shared_contract_payload(contract_name: str) -> dict:
    """返回共享 contract 的稳定副本。"""
    contract = SHARED_READ_MODEL_CONTRACTS.get(contract_name)
    if contract is None:
        raise KeyError(f"unknown shared contract: {contract_name}")
    return dict(cast(dict[str, Any], contract))


def build_execution_contract_payload(contract_name: str) -> dict:
    """返回 controlled execution contract 的稳定副本。"""
    contract = CONTROLLED_EXECUTION_CONTRACTS.get(contract_name)
    if contract is None:
        raise KeyError(f"unknown execution contract: {contract_name}")
    return dict(cast(dict[str, Any], contract))


def build_write_contract_payload(contract_name: str) -> dict:
    """返回 append-only/write contract 的稳定副本。"""
    contract = APPEND_ONLY_WRITE_CONTRACTS.get(contract_name)
    if contract is None:
        raise KeyError(f"unknown write contract: {contract_name}")
    return dict(cast(dict[str, Any], contract))


def build_about_payload(
    *,
    fact_db_path: str,
    artifact_root: str,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
) -> dict:
    """返回控制平面 about 的稳定 payload。"""
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    scoped_specs = _resolve_scoped_tool_specs(capability_profile=resolved_capability_profile)
    tool_names = [item["name"] for item in scoped_specs]
    session_bootstrap = None
    if any(str(value or "").strip() for value in (capability_profile, cockpit_name, principal_id, session_id)):
        session_bootstrap = _build_active_session_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=cockpit_name,
            principal_id=principal_id,
            session_id=session_id,
            tool_names=tool_names,
            fact_db_path=fact_db_path,
            artifact_root=artifact_root,
        )
    operator_surface = build_operator_surface_metadata(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
        active_session=session_bootstrap,
    )
    return {
        "status": "ok",
        "server_name": CONTROL_PLANE_SERVER_NAME,
        "stage": CONTROL_PLANE_STAGE,
        "entrypoint": CONTROL_PLANE_ENTRYPOINT,
        "package_version": _detect_package_version(),
        "fact_db_configured": bool(str(fact_db_path).strip()),
        "fact_db_path": fact_db_path,
        "artifact_root": artifact_root,
        "tool_count": len(tool_names),
        "tool_names": tool_names,
        "operator_surface": operator_surface,
        **({"active_session": session_bootstrap} if session_bootstrap else {}),
        "client_contract": build_external_client_contract_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=cockpit_name,
        ),
    }


def build_external_client_contract_payload(*, capability_profile: str = "", cockpit_name: str = "") -> dict:
    """返回外部客户端稳定接入 contract 摘要。"""
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    resolved_cockpit_name = _resolve_effective_cockpit_name(
        capability_profile=resolved_capability_profile,
        cockpit_name=cockpit_name,
    )
    visible_tool_names = {
        item["name"]
        for item in _resolve_scoped_tool_specs(capability_profile=resolved_capability_profile)
    }
    risk_levels = sorted({tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS})
    risk_tiers = _collect_risk_tiers(CONTROL_PLANE_TOOL_SPECS)
    scoped_primary_cockpit_tools = _filter_visible_tool_names(
        CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS,
        visible_tool_names,
    )
    is_scoped_contract = _is_scoped_external_client_contract(resolved_capability_profile)
    return {
        "contract_name": CONTROL_PLANE_EXTERNAL_CLIENT_CONTRACT_NAME,
        "about_tool": "control_plane_about",
        "catalog_tool": "list_control_plane_tools",
        "gate_tool": "control_plane_operator_gate",
        "primary_cockpit_tools": (
            scoped_primary_cockpit_tools if is_scoped_contract else list(CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS)
        ),
        "default_cockpit_profile": (
            resolved_capability_profile if is_scoped_contract else CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE
        ),
        "cockpit_inventory": build_cockpit_inventory_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=resolved_cockpit_name,
        ),
        "parameterized_read_tools": _filter_visible_tool_names(CONTROL_PLANE_PARAMETERIZED_READ_TOOLS, visible_tool_names),
        "operator_workflow_tools": _filter_visible_tool_names(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS, visible_tool_names),
        "operator_workflow_sequence": _filter_visible_tool_names(CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE, visible_tool_names),
        "write_governance_tools": _filter_visible_tool_names(_build_write_governance_tools(), visible_tool_names),
        "write_lane_inventory": build_write_lane_inventory_payload(),
        "write_contracts": build_write_contract_inventory_payload(),
        "capability_policy": build_control_plane_capability_policy(
            primary_consumption_surface=CONTROL_PLANE_PRIMARY_CONSUMPTION_SURFACE,
            risk_levels=risk_levels,
            risk_tiers=risk_tiers,
            tool_count=len(CONTROL_PLANE_TOOL_SPECS),
        ),
        "quota_registry": build_control_plane_quota_registry(),
        "write_lifecycle_policy": build_control_plane_write_lifecycle_policy(),
        "actuation_registry": build_actuation_registry_payload(),
        "capability_profiles": build_capability_profile_registry_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=resolved_cockpit_name,
        ),
        "cockpit_registry": build_cockpit_registry_payload(
            capability_profile=resolved_capability_profile,
            cockpit_name=resolved_cockpit_name,
        ),
        "surface_manifest": build_surface_manifest_payload(),
        "compatibility_summary": build_surface_compatibility_summary_payload(),
        "required_about_fields": list(CONTROL_PLANE_EXTERNAL_CLIENT_REQUIRED_ABOUT_FIELDS),
        "required_catalog_fields": list(CONTROL_PLANE_EXTERNAL_CLIENT_REQUIRED_CATALOG_FIELDS),
    }


def build_subsystem_inventory_payload(*, registry_payload: dict | None = None) -> dict:
    """Build the Agent cockpit subsystem inventory from the Spine registry."""
    registry = dict(registry_payload or build_control_plane_subsystem_registry())
    known_tool_names = {str(item.get("name", "") or "") for item in CONTROL_PLANE_TOOL_SPECS}
    subsystems = []
    for subsystem in list(registry.get("subsystems", []) or []):
        status_tools = _build_tool_discovery(subsystem.get("status_entry_tools", []) or [], known_tool_names)
        capability_tools = _build_tool_discovery(subsystem.get("capability_entry_tools", []) or [], known_tool_names)
        status_available = [item["tool_name"] for item in status_tools if item["discovery_state"] == "available"]
        capability_available = [item["tool_name"] for item in capability_tools if item["discovery_state"] == "available"]
        if status_available or capability_available:
            discovery_state = "available"
        elif str(subsystem.get("lifecycle_state", "") or "") == "planned":
            discovery_state = "planned"
        else:
            discovery_state = "unavailable"
        subsystems.append(
            {
                **dict(subsystem),
                "discovery_state": discovery_state,
                "status_tool_discovery": status_tools,
                "capability_tool_discovery": capability_tools,
                "available_status_entry_tools": status_available,
                "available_capability_entry_tools": capability_available,
            }
        )
    return {
        "status": "ok",
        "contract_name": str(registry.get("contract_name", SUBSYSTEM_INVENTORY_CONTRACT_NAME) or ""),
        "subsystems": subsystems,
        "summary": {
            "subsystem_count": len(subsystems),
            "available_count": sum(1 for item in subsystems if item["discovery_state"] == "available"),
            "degraded_count": sum(1 for item in subsystems if item["discovery_state"] not in {"available", "planned"}),
        },
        "shared_consumers": list(registry.get("shared_consumers", []) or ["control_plane", "smoke_client", "external_client"]),
    }


def build_action_catalog_payload(
    *,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
    registry_payload: dict | None = None,
) -> dict:
    """Build a profile-aware action catalog for Agent cockpit discovery."""
    profile = _resolve_action_catalog_profile(capability_profile=capability_profile, cockpit_name=cockpit_name)
    resolved_cockpit = _resolve_effective_cockpit_name(capability_profile=profile, cockpit_name=cockpit_name)
    normalized_principal_id = str(principal_id or "").strip()
    normalized_session_id = str(session_id or "").strip()
    visible_tool_names = {item["name"] for item in _resolve_scoped_tool_specs(capability_profile=profile)}
    default_tool_names = {item["name"] for item in _resolve_scoped_tool_specs(capability_profile=CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE)}
    workflow_tool_names = {item["name"] for item in _resolve_scoped_tool_specs(capability_profile="workflow_operator")}
    subsystem_by_tool = _build_subsystem_tool_index(registry_payload=registry_payload)
    lane_by_execute_tool, lane_by_inspect_tool, lane_by_approval_tool = _build_lane_indexes()
    quota_registry = build_control_plane_quota_registry()
    bounded_execution = dict(quota_registry.get("bounded_execution", {}) or {})

    capabilities = [
        _build_action_capability(
            spec,
            profile=profile,
            visible_tool_names=visible_tool_names,
            default_tool_names=default_tool_names,
            workflow_tool_names=workflow_tool_names,
            subsystem_by_tool=subsystem_by_tool,
            lane_by_execute_tool=lane_by_execute_tool,
            lane_by_inspect_tool=lane_by_inspect_tool,
            lane_by_approval_tool=lane_by_approval_tool,
            bounded_execution=bounded_execution,
            principal_id=normalized_principal_id,
            cockpit_name=resolved_cockpit,
            session_id=normalized_session_id,
        )
        for spec in CONTROL_PLANE_TOOL_SPECS
    ]
    next_safe_actions = [
        _build_next_safe_action(item)
        for item in capabilities
        if item["session_bundle_recommendable"] is True
    ]
    capability_gate_summary = _build_capability_gate_summary(capabilities)
    gate_summary_by_state = _build_gate_summary_by_state(capability_gate_summary)
    blocked_write_capabilities = _build_blocked_write_capabilities(capability_gate_summary)
    next_required_approvals = _build_next_required_approvals(capability_gate_summary)
    identity_required_capabilities = _build_identity_required_capabilities(capability_gate_summary)
    safe_preview_capabilities = _build_safe_preview_capabilities(capability_gate_summary)
    contract = build_control_plane_action_catalog_contract()
    return {
        "status": "ok",
        "contract_name": ACTION_CATALOG_CONTRACT_NAME,
        "schema_contract": contract,
        "capability_profile": profile,
        "cockpit_name": resolved_cockpit,
        "session_context": {
            "principal_id": normalized_principal_id,
            "cockpit_name": resolved_cockpit,
            "session_id": normalized_session_id,
            "identity_present": bool(normalized_principal_id),
        },
        "capabilities": capabilities,
        "capability_gate_summary": capability_gate_summary,
        "gate_summary_by_state": gate_summary_by_state,
        "blocked_write_capabilities": blocked_write_capabilities,
        "next_required_approvals": next_required_approvals,
        "identity_required_capabilities": identity_required_capabilities,
        "safe_preview_capabilities": safe_preview_capabilities,
        "next_safe_actions": next_safe_actions,
        "summary": _build_action_catalog_summary(capabilities=capabilities, next_safe_actions=next_safe_actions),
        "profile_permission_summary": _build_profile_permission_summary(
            capability_profile=profile,
            cockpit_name=resolved_cockpit,
            capabilities=capabilities,
            principal_id=normalized_principal_id,
        ),
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_session_action_summary_payload(
    *,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
) -> dict:
    """Build the compact action summary used by session start and command center bundles."""
    action_catalog = build_action_catalog_payload(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        principal_id=principal_id,
        session_id=session_id,
    )
    return {
        "status": "ok",
        "contract_name": ACTION_CATALOG_CONTRACT_NAME,
        "capability_profile": action_catalog["capability_profile"],
        "cockpit_name": action_catalog["cockpit_name"],
        "summary": dict(action_catalog.get("summary", {}) or {}),
        "profile_permission_summary": dict(action_catalog.get("profile_permission_summary", {}) or {}),
        "capability_gate_summary": list(action_catalog.get("capability_gate_summary", []) or []),
        "gate_summary_by_state": dict(action_catalog.get("gate_summary_by_state", {}) or {}),
        "blocked_write_capabilities": list(action_catalog.get("blocked_write_capabilities", []) or []),
        "next_required_approvals": list(action_catalog.get("next_required_approvals", []) or []),
        "identity_required_capabilities": list(action_catalog.get("identity_required_capabilities", []) or []),
        "safe_preview_capabilities": list(action_catalog.get("safe_preview_capabilities", []) or []),
        "next_safe_actions": list(action_catalog.get("next_safe_actions", []) or []),
    }


def build_cockpit_human_guidance_summary_payload(
    *,
    action_summary: dict,
    session_context: dict | None = None,
    limit: int = 5,
) -> dict:
    """Build compact human-facing cockpit guidance from gate/action summaries."""
    normalized_limit = max(1, int(limit or 5))
    context = dict(session_context or {})
    gate_summary = dict(action_summary.get("gate_summary_by_state", {}) or {})
    next_safe_actions = [
        dict(item)
        for item in list(action_summary.get("next_safe_actions", []) or [])
        if not _is_direct_write_tool_name(str(item.get("tool_name", "") or ""))
    ]
    safe_preview_capabilities = [
        dict(item)
        for item in list(action_summary.get("safe_preview_capabilities", []) or [])
        if not _is_direct_write_tool_name(str(item.get("tool_name", "") or ""))
    ]
    blocked = [dict(item) for item in list(action_summary.get("blocked_write_capabilities", []) or [])]
    confirmation_needed = [
        dict(item)
        for item in blocked
        if str(item.get("gate_state", "") or "") in {"requires_preview", "requires_approval"}
        or str(item.get("risk_level", "") or "") in {"L1", "L2"}
    ]
    safe_to_run_count = len(next_safe_actions) + len(safe_preview_capabilities)
    confirmation_needed_count = len(confirmation_needed)
    identity_missing = not bool(str(context.get("principal_id", "") or "").strip())
    headline = (
        "当前可安全读取和预览；写操作需要身份、输入和确认"
        if identity_missing or confirmation_needed_count
        else "当前可安全读取和预览，暂无可直接执行写操作"
    )
    human_guidance = {
        "headline": headline,
        "identity_missing": identity_missing,
        "safe_to_run_count": safe_to_run_count,
        "confirmation_needed_count": confirmation_needed_count,
        "guidance": (
            "先查看或预览，再向用户请求确认；不要声称已经执行写入。"
            if confirmation_needed_count or identity_missing
            else "可以先展示只读结果或预览结果；写入仍需确认。"
        ),
    }
    return {
        "operator_brief_summary": {
            "headline": headline,
            "gate_summary_by_state": gate_summary,
            "safe_preview_count": len(safe_preview_capabilities),
            "next_safe_action_count": len(next_safe_actions),
            "blocked_write_count": len(blocked),
            "identity_missing": identity_missing,
        },
        "human_guidance": human_guidance,
        "suggested_prompts": _build_cockpit_suggested_prompts(
            next_safe_actions=next_safe_actions,
            safe_preview_capabilities=safe_preview_capabilities,
            blocked_write_capabilities=blocked,
            limit=normalized_limit,
        ),
        "confirmation_needed_count": confirmation_needed_count,
        "safe_to_run_count": safe_to_run_count,
    }


def _build_cockpit_suggested_prompts(
    *,
    next_safe_actions: list[dict],
    safe_preview_capabilities: list[dict],
    blocked_write_capabilities: list[dict],
    limit: int,
) -> list[str]:
    prompts: list[str] = []
    safe_tools = {str(item.get("tool_name", "") or "") for item in next_safe_actions}
    preview_tools = {str(item.get("tool_name", "") or "") for item in safe_preview_capabilities}
    blocked_tools = {str(item.get("tool_name", "") or "") for item in blocked_write_capabilities}
    if {"hotlist_status_bundle", "hotlist_radar_pack"} & safe_tools:
        prompts.append("要不要先查看今天的热点雷达？")
    if "preview_hotlist_intake" in preview_tools:
        prompts.append("要不要预览可保存的热点？")
    if {"world_intelligence_frontdoor_bundle", "world_intelligence_attention_pack"} & safe_tools:
        prompts.append("要不要查看需要治理的情报事件？")
    if "list_intelligence_event_ids" in safe_tools:
        prompts.append("要不要按时间或未读状态筛选情报事件？")
    if "preview_world_intelligence_batch_actions" in preview_tools:
        prompts.append("我想批量标已读，可以先生成筛选和预览 payload。")
    if "knowledge_governance_attention_pack" in safe_tools:
        prompts.append("要不要查看需要治理的知识项？")
    if any("receipt" in tool or "recovery" in tool for tool in safe_tools | blocked_tools):
        prompts.append("要不要查看最近失败或可恢复操作？")
    if not prompts:
        prompts.append("要不要先查看当前驾驶舱可安全读取的事项？")
    return prompts[: max(1, int(limit or 5))]


def _is_direct_write_tool_name(tool_name: str) -> bool:
    return str(tool_name or "").strip().startswith(("execute", "publish", "upsert", "record"))


def _filter_visible_tool_names(tool_names: Sequence[str], visible_tool_names: set[str]) -> list[str]:
    return [
        str(tool_name or "")
        for tool_name in list(tool_names or [])
        if str(tool_name or "") in visible_tool_names
    ]


def _build_tool_discovery(tool_names: Sequence[str], known_tool_names: set[str]) -> list[dict]:
    return [
        {
            "tool_name": str(tool_name or "").strip(),
            "discovery_state": "available" if str(tool_name or "").strip() in known_tool_names else "unavailable",
        }
        for tool_name in list(tool_names or [])
        if str(tool_name or "").strip()
    ]


def _resolve_action_catalog_profile(*, capability_profile: str = "", cockpit_name: str = "") -> str:
    resolved = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    return str(resolved or CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE).strip()


def _build_subsystem_tool_index(*, registry_payload: dict | None = None) -> dict[str, str]:
    registry = dict(registry_payload or build_control_plane_subsystem_registry())
    result: dict[str, str] = {}
    for subsystem in list(registry.get("subsystems", []) or []):
        subsystem_id = str(subsystem.get("subsystem_id", "") or "").strip()
        for field in ("status_entry_tools", "capability_entry_tools"):
            for tool_name in list(subsystem.get(field, []) or []):
                normalized_tool_name = str(tool_name or "").strip()
                if normalized_tool_name and subsystem_id:
                    result.setdefault(normalized_tool_name, subsystem_id)
    return result


def _build_lane_indexes() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict]]:
    by_execute: dict[str, dict] = {}
    by_inspect: dict[str, dict] = {}
    by_approval: dict[str, dict] = {}
    for lane in list(build_control_plane_write_lane_inventory().get("lanes", []) or []):
        lane_spec = dict(lane)
        execute_tool = str(lane_spec.get("execute_tool", "") or "").strip()
        approval_tool = str(lane_spec.get("approval_tool", "") or "").strip()
        if execute_tool:
            by_execute[execute_tool] = lane_spec
        if approval_tool:
            by_approval[approval_tool] = lane_spec
        for inspect_tool in list(lane_spec.get("inspect_tools", []) or []):
            normalized_inspect_tool = str(inspect_tool or "").strip()
            if normalized_inspect_tool:
                by_inspect[normalized_inspect_tool] = lane_spec
    return by_execute, by_inspect, by_approval


def _build_action_capability(
    spec: dict,
    *,
    profile: str,
    visible_tool_names: set[str],
    default_tool_names: set[str],
    workflow_tool_names: set[str],
    subsystem_by_tool: dict[str, str],
    lane_by_execute_tool: dict[str, dict],
    lane_by_inspect_tool: dict[str, dict],
    lane_by_approval_tool: dict[str, dict],
    bounded_execution: dict,
    principal_id: str,
    cockpit_name: str,
    session_id: str,
) -> dict:
    tool_name = str(spec.get("name", "") or "").strip()
    lane_spec = {}
    if not _is_shared_read_tool_spec(spec):
        lane_spec = lane_by_execute_tool.get(tool_name) or lane_by_approval_tool.get(tool_name) or {}
    if not lane_spec and tool_name == "cancel_parent_write_request":
        lane_spec = lane_by_inspect_tool.get(tool_name) or {}
    contract_name = _resolve_capability_contract_name(spec)
    contract_metadata = _lookup_contract_metadata(contract_name)
    contract_type = _resolve_capability_contract_type(
        spec,
        tool_name=tool_name,
        lane_spec=lane_spec,
        bounded_execution=bounded_execution,
    )
    risk_level = _resolve_capability_risk_level(
        spec,
        tool_name=tool_name,
        lane_spec=lane_spec,
        bounded_execution=bounded_execution,
    )
    requires_preview = _capability_requires_preview(
        tool_name=tool_name,
        contract_type=contract_type,
        lane_spec=lane_spec,
        bounded_execution=bounded_execution,
    )
    requires_approval = _capability_requires_approval(
        tool_name=tool_name,
        risk_level=risk_level,
        lane_spec=lane_spec,
        bounded_execution=bounded_execution,
    )
    produces_receipt = _capability_produces_receipt(
        tool_name=tool_name,
        contract_type=contract_type,
        lane_spec=lane_spec,
        bounded_execution=bounded_execution,
    )
    discovery_state = _resolve_capability_discovery_state(
        tool_name=tool_name,
        visible_tool_names=visible_tool_names,
        workflow_tool_names=workflow_tool_names,
        risk_level=risk_level,
        contract_type=contract_type,
        requires_preview=requires_preview,
        requires_approval=requires_approval,
    )
    default_allowed = tool_name in default_tool_names
    workflow_allowed = tool_name in workflow_tool_names
    recommendable = _is_session_bundle_recommendable(
        tool_name=tool_name,
        risk_level=risk_level,
        contract_type=contract_type,
        discovery_state=discovery_state,
    )
    capability = {
        "capability_id": tool_name,
        "subsystem_id": subsystem_by_tool.get(tool_name, _infer_subsystem_id(spec)),
        "domain": str(spec.get("category", "") or "").strip(),
        "tool_name": tool_name,
        "contract_name": contract_name,
        "contract_type": contract_type,
        "risk_level": risk_level,
        "requires_actor": _capability_requires_actor(
            tool_name=tool_name,
            risk_level=risk_level,
            contract_type=contract_type,
            bounded_execution=bounded_execution,
        ),
        "requires_reviewer": bool(
            requires_approval
            or (lane_spec.get("reviewed_by_required") is True)
            or (bounded_execution.get(tool_name, {}) or {}).get("reviewed_by_required") is True
        ),
        "requires_request_id": _capability_requires_request_id(
            tool_name=tool_name,
            risk_level=risk_level,
            contract_type=contract_type,
            lane_spec=lane_spec,
            bounded_execution=bounded_execution,
        ),
        "requires_reason": _capability_requires_reason(
            tool_name=tool_name,
            risk_level=risk_level,
            contract_type=contract_type,
            lane_spec=lane_spec,
            bounded_execution=bounded_execution,
        ),
        "requires_preview": requires_preview,
        "requires_approval": requires_approval,
        "produces_receipt": produces_receipt,
        "receipt_tool": _resolve_receipt_tool(tool_name=tool_name, lane_spec=lane_spec),
        "recovery_tool": _resolve_recovery_tool(tool_name=tool_name, risk_level=risk_level, lane_spec=lane_spec),
        "default_catalog_allowed": default_allowed,
        "workflow_catalog_allowed": workflow_allowed,
        "current_profile_allowed": tool_name in visible_tool_names,
        "hidden_by_profile": tool_name not in visible_tool_names,
        "requires_workflow_profile": False,
        "inspect_only": contract_type in {"receipt_read", "recovery_inspect"},
        "unavailable": discovery_state == "unavailable",
        "session_bundle_recommendable": recommendable,
        "discovery_state": discovery_state,
        "capability_profile": profile,
        "description": str(spec.get("description") or contract_metadata.get("description") or "").strip(),
        **_capability_risk_annotations(tool_name=tool_name, bounded_execution=bounded_execution),
    }
    capability.update(_capability_discovery_annotations(spec=spec, contract=contract_metadata))
    capability.update(
        _build_capability_gate(
            capability=capability,
            spec=spec,
            lane_spec=lane_spec,
            bounded_execution=bounded_execution,
            principal_id=principal_id,
            cockpit_name=cockpit_name,
            session_id=session_id,
        )
    )
    return capability


def _is_shared_read_tool_spec(spec: dict) -> bool:
    if not spec.get("contract"):
        return False
    return str(spec.get("tool_access", "") or "").strip() != "approval_request"


def _resolve_capability_contract_name(spec: dict) -> str:
    return str(
        spec.get("contract")
        or spec.get("write_contract")
        or spec.get("execution_contract")
        or ""
    ).strip()


def _resolve_capability_contract_type(
    spec: dict,
    *,
    tool_name: str,
    lane_spec: dict,
    bounded_execution: dict,
) -> str:
    if tool_name == str(lane_spec.get("execute_tool", "") or "").strip():
        if tool_name in {"upsert_topic_watchlist", "execute_topic_research", "execute_monthly_topic_landscape"}:
            return "controlled_write_like"
        if tool_name == "publish_topic_research_report":
            return "external_publish"
        if lane_spec.get("approval_mode") == "explicit_confirmation":
            return "controlled_write_like"
        if lane_spec.get("approval_mode") == "append_only":
            return "append_only_write"
        return "approved_execute"
    if tool_name.startswith("inspect_") and "receipt" in tool_name:
        return "receipt_read"
    if tool_name == "cancel_parent_write_request":
        return "recovery_governance"
    tool_access = str(spec.get("tool_access", "") or "").strip()
    if tool_access == "append_only_write":
        return "append_only_write"
    if tool_access == "state_write":
        return "controlled_write_like"
    if tool_access in {"preview_only", "approval_request"}:
        return "preview" if tool_access == "preview_only" else "request_approval"
    if spec.get("write_contract"):
        return "append_only_write"
    if spec.get("execution_contract"):
        execution = dict(bounded_execution.get(tool_name, {}) or {})
        mode = str(execution.get("execution_mode", "") or "").strip()
        if "preview" in mode or tool_name.startswith("preview_"):
            return "preview"
        if tool_name in {"upsert_topic_watchlist", "execute_topic_research", "execute_monthly_topic_landscape"}:
            return "controlled_write_like"
        if tool_name == "publish_topic_research_report":
            return "external_publish"
        return "controlled_execute"
    return "read"


def _resolve_capability_risk_level(
    spec: dict,
    *,
    tool_name: str,
    lane_spec: dict,
    bounded_execution: dict,
) -> str:
    tool_access = str(spec.get("tool_access", "") or "").strip()
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    if tool_access == "preview_only" or tool_name.startswith("preview_") or "preview" in str(
        execution.get("execution_mode", "") or ""
    ):
        return "L0"
    if tool_name == "publish_topic_research_report":
        return "L2"
    if tool_name in {"upsert_topic_watchlist", "execute_topic_research", "execute_monthly_topic_landscape"}:
        return "L1"
    if lane_spec.get("risk_level"):
        return str(lane_spec.get("risk_level") or "").strip()
    if execution.get("risk_level"):
        return str(execution.get("risk_level") or "").strip()
    return str(spec.get("risk_level") or _legacy_risk_to_tier(str(spec.get("risk") or ""))).strip() or "L0"


def _capability_requires_preview(*, tool_name: str, contract_type: str, lane_spec: dict, bounded_execution: dict) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    if contract_type == "preview":
        return False
    if execution.get("preview_required") is True:
        return True
    if lane_spec.get("approval_mode") in {"preview_then_execute", "explicit_approval"}:
        return bool(lane_spec.get("approval_tool"))
    return tool_name in {"execute_topic_research", "execute_monthly_topic_landscape", "publish_topic_research_report"}


def _capability_requires_approval(*, tool_name: str, risk_level: str, lane_spec: dict, bounded_execution: dict) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    if execution.get("approval_required") is True:
        return True
    if execution.get("approval_required") is False:
        return False
    if lane_spec.get("approval_mode") == "explicit_approval":
        return True
    if tool_name.startswith("execute_approved_"):
        return True
    if tool_name == "publish_topic_research_report":
        return True
    return risk_level == "L2"


def _capability_produces_receipt(*, tool_name: str, contract_type: str, lane_spec: dict, bounded_execution: dict) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    if contract_type == "preview":
        return False
    return bool(
        lane_spec.get("receipt_contract")
        or execution.get("receipt_required") is True
        or contract_type == "append_only_write"
        or contract_type == "controlled_write_like"
        or tool_name in {"execute_topic_research", "execute_monthly_topic_landscape", "publish_topic_research_report"}
    )


def _resolve_capability_discovery_state(
    *,
    tool_name: str,
    visible_tool_names: set[str],
    workflow_tool_names: set[str],
    risk_level: str,
    contract_type: str,
    requires_preview: bool,
    requires_approval: bool,
) -> str:
    if not tool_name:
        return "unavailable"
    if tool_name not in visible_tool_names:
        return "hidden_by_profile"
    if contract_type in {"receipt_read", "recovery_inspect"}:
        return "inspect_only"
    if requires_approval or risk_level == "L2":
        return "requires_approval"
    if requires_preview:
        return "requires_preview"
    return "allowed"


def _is_session_bundle_recommendable(*, tool_name: str, risk_level: str, contract_type: str, discovery_state: str) -> bool:
    if discovery_state not in {"allowed", "inspect_only"}:
        return False
    if risk_level != "L0":
        return False
    if tool_name.startswith(("execute_", "execute_approved_", "publish_", "upsert_", "record_")):
        return False
    return contract_type in {"read", "preview", "receipt_read", "recovery_inspect", "request_approval"}


def _build_next_safe_action(capability: dict) -> dict:
    return {
        "tool_name": capability["tool_name"],
        "subsystem_id": capability["subsystem_id"],
        "action_kind": _safe_action_kind(capability),
        "risk_level": capability["risk_level"],
        "reason": "L0 action discoverable for the current profile",
    }


def _safe_action_kind(capability: dict) -> str:
    contract_type = str(capability.get("contract_type", "") or "")
    tool_name = str(capability.get("tool_name", "") or "")
    if contract_type == "preview":
        return "preview"
    if contract_type == "request_approval":
        return "request_approval"
    if contract_type == "receipt_read":
        return "inspect_receipt"
    if contract_type == "recovery_inspect":
        return "recovery_inspect"
    if tool_name.startswith("inspect_"):
        return "inspect_receipt"
    return "read"


def _build_capability_gate(
    *,
    capability: dict,
    spec: dict,
    lane_spec: dict,
    bounded_execution: dict,
    principal_id: str,
    cockpit_name: str,
    session_id: str,
) -> dict:
    tool_name = str(capability.get("tool_name", "") or "").strip()
    contract_type = str(capability.get("contract_type", "") or "").strip()
    risk_level = str(capability.get("risk_level", "") or "").strip()
    required_inputs = _resolve_capability_required_inputs(
        capability=capability,
        spec=spec,
        bounded_execution=bounded_execution,
    )
    required_identity_fields = _resolve_required_identity_fields(capability=capability)
    approval_tool = _resolve_approval_tool(tool_name=tool_name, lane_spec=lane_spec)
    execute_tool = _resolve_execute_tool(tool_name=tool_name, lane_spec=lane_spec, contract_type=contract_type)
    receipt_tool = str(capability.get("receipt_tool", "") or "").strip()
    recovery_tool = str(capability.get("recovery_tool", "") or "").strip()
    session_identity_present = bool(str(principal_id or "").strip())
    current_profile_allowed = capability.get("current_profile_allowed") is True

    if capability.get("unavailable") is True:
        gate_state = "unavailable"
        gate_reason = "capability is registered but no callable control-plane tool is available"
        next_allowed_step = "register_or_enable_tool"
    elif not current_profile_allowed:
        gate_state = "hidden_by_profile"
        gate_reason = "current capability profile does not expose this action"
        next_allowed_step = "use_profile_that_exposes_capability"
    elif contract_type in {"receipt_read", "recovery_inspect"}:
        gate_state = "inspect_only"
        gate_reason = "read-only audit or recovery inspection capability"
        next_allowed_step = "inspect_receipt_or_recovery_state"
    elif contract_type == "preview":
        if required_inputs:
            gate_state = "input_required"
            gate_reason = "preview is L0 but requires explicit input before it can run"
            next_allowed_step = "provide_inputs_and_preview"
        else:
            gate_state = "allowed"
            gate_reason = "L0 preview is available for the current profile"
            next_allowed_step = "preview"
    elif contract_type == "request_approval":
        gate_state = "input_required" if required_inputs else "allowed"
        gate_reason = "approval request entrypoint is available but needs explicit request context"
        next_allowed_step = "request_approval"
    elif contract_type == "append_only_write":
        if not session_identity_present:
            gate_state = "identity_required"
            gate_reason = "append-only write requires actor identity; no session principal_id is present"
            next_allowed_step = "provide_actor_or_session_principal"
        else:
            gate_state = "input_required"
            gate_reason = "append-only write requires request_id and reason; it is not a natural-language implicit write"
            next_allowed_step = "provide_request_id_reason_and_execute_append_only"
    elif contract_type in {"approved_execute", "external_publish"} or capability.get("requires_approval") is True:
        gate_state = "requires_approval"
        gate_reason = "execution is approval-gated; provide preview/verdict/lease and reviewer context before execute"
        next_allowed_step = "request_approval" if approval_tool else "provide_approval_context"
    elif capability.get("requires_preview") is True:
        gate_state = "requires_preview"
        gate_reason = "write-like execution requires preview or explicit approval before execute"
        next_allowed_step = "preview" if approval_tool else "request_approval"
    elif contract_type == "controlled_write_like" or risk_level in {"L1", "L2"}:
        if not session_identity_present:
            gate_state = "identity_required"
            gate_reason = "write-like capability requires session actor identity and explicit intent"
            next_allowed_step = "provide_actor_or_session_principal"
        else:
            gate_state = "input_required"
            gate_reason = "write-like capability requires explicit inputs and reason before execution"
            next_allowed_step = "provide_inputs_and_reason"
    elif required_inputs:
        gate_state = "input_required"
        gate_reason = "read action is available but requires explicit input"
        next_allowed_step = "provide_inputs"
    else:
        gate_state = "allowed"
        gate_reason = "L0 read action is available for the current profile"
        next_allowed_step = "read"

    actor_source = "session" if session_identity_present and capability.get("requires_actor") is True else ""
    return {
        "gate_state": gate_state,
        "gate_reason": gate_reason,
        "required_inputs": required_inputs,
        "required_identity_fields": required_identity_fields,
        "approval_tool": approval_tool,
        "execute_tool": execute_tool,
        "receipt_tool": receipt_tool,
        "recovery_tool": recovery_tool,
        "next_allowed_step": next_allowed_step,
        "actor_source": actor_source,
        "session_identity_present": session_identity_present,
        "session_context_required": bool(required_identity_fields),
        "session_context": {
            "principal_id": str(principal_id or "").strip(),
            "cockpit_name": str(cockpit_name or "").strip(),
            "session_id": str(session_id or "").strip(),
        },
    }


def _resolve_capability_required_inputs(*, capability: dict, spec: dict, bounded_execution: dict) -> list[str]:
    tool_name = str(capability.get("tool_name", "") or "").strip()
    contract_name = str(capability.get("contract_name", "") or "").strip()
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    inputs: list[str] = []
    for source in (
        execution.get("required_inputs", []),
        spec.get("required_inputs", []),
        _lookup_contract_required_inputs(contract_name),
    ):
        for item in list(source or []):
            normalized = str(item or "").strip()
            if normalized and normalized not in inputs:
                inputs.append(normalized)
    if capability.get("requires_request_id") is True and "request_id" not in inputs:
        inputs.append("request_id")
    if capability.get("requires_reason") is True and "reason" not in inputs:
        inputs.append("reason")
    if capability.get("requires_reviewer") is True:
        for field in ("reviewed_by", "approval_verdict", "execution_lease"):
            if field not in inputs:
                inputs.append(field)
    if capability.get("requires_approval") is not True and str(capability.get("approval_mode", "") or "") == "explicit_confirmation":
        inputs = [item for item in inputs if item not in {"approval_verdict", "execution_lease"}]
    return inputs


def _lookup_contract_required_inputs(contract_name: str) -> list[str]:
    contract = _lookup_contract_metadata(contract_name)
    return [str(item or "").strip() for item in list(contract.get("required_inputs", []) or []) if str(item or "").strip()]


def _lookup_contract_metadata(contract_name: str) -> dict[str, Any]:
    if not contract_name:
        return {}
    for inventory in (SHARED_READ_MODEL_CONTRACTS, APPEND_ONLY_WRITE_CONTRACTS, CONTROLLED_EXECUTION_CONTRACTS):
        contract = inventory.get(contract_name)
        if isinstance(contract, dict):
            return dict(cast(dict[str, Any], contract))
    return {}


def _capability_discovery_annotations(*, spec: dict, contract: dict[str, Any]) -> dict[str, Any]:
    annotations: dict[str, Any] = {}
    for field in (
        "optional_inputs",
        "input_examples",
        "action_types",
        "l1_action_types",
        "governance_action_types",
        "per_action_type_inputs",
        "action_schema",
        "field_projection_hints",
        "supported_fields",
        "common_fields",
        "operator_hints",
        "intent_keywords",
        "approval_required",
        "required_confirmation",
        "timezone_default",
        "default_state_filter",
        "default_limit",
        "default_offset",
        "timezone_policy",
        "max_limit",
        "state_filters",
        "detail_mode_values",
        "default_detail_mode",
        "default_sample_limit",
    ):
        value = spec.get(field, contract.get(field))
        copied = _copy_discovery_value(value)
        if copied not in (None, "", [], {}):
            annotations[field] = copied
    if "action_types" not in annotations:
        action_types = annotations.get("l1_action_types") or annotations.get("supported_action_types")
        copied_action_types = _copy_discovery_value(action_types)
        if copied_action_types not in (None, "", [], {}):
            annotations["action_types"] = copied_action_types
    return annotations


def _copy_discovery_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _copy_discovery_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_copy_discovery_value(item) for item in value]
    return value


def _resolve_required_identity_fields(*, capability: dict) -> list[str]:
    fields: list[str] = []
    if capability.get("requires_actor") is True:
        fields.append("actor")
    if capability.get("requires_reviewer") is True:
        fields.append("reviewed_by")
    return fields


def _resolve_approval_tool(*, tool_name: str, lane_spec: dict) -> str:
    lane_approval_tool = str(lane_spec.get("approval_tool", "") or "").strip()
    if lane_approval_tool:
        return lane_approval_tool
    return {
        "execute_topic_research": "preview_topic_research",
        "execute_monthly_topic_landscape": "preview_monthly_topic_landscape",
        "publish_topic_research_report": "topic_research_run_detail",
        "upsert_topic_watchlist": "request_explicit_intent",
    }.get(tool_name, "")


def _resolve_execute_tool(*, tool_name: str, lane_spec: dict, contract_type: str) -> str:
    lane_execute_tool = str(lane_spec.get("execute_tool", "") or "").strip()
    if lane_execute_tool:
        return lane_execute_tool
    if contract_type in {"append_only_write", "approved_execute", "controlled_write_like", "external_publish"}:
        return tool_name
    if contract_type == "preview":
        return {
            "preview_topic_research": "execute_topic_research",
            "preview_monthly_topic_landscape": "execute_monthly_topic_landscape",
        }.get(tool_name, "")
    return ""


def _build_capability_gate_summary(capabilities: list[dict]) -> list[dict]:
    return [
        {
            "tool_name": str(item.get("tool_name", "") or "").strip(),
            "subsystem_id": str(item.get("subsystem_id", "") or "").strip(),
            "contract_type": str(item.get("contract_type", "") or "").strip(),
            "risk_level": str(item.get("risk_level", "") or "").strip(),
            "current_profile_allowed": item.get("current_profile_allowed") is True,
            "gate_state": str(item.get("gate_state", "") or "").strip(),
            "gate_reason": str(item.get("gate_reason", "") or "").strip(),
            "required_inputs": list(item.get("required_inputs", []) or []),
            "required_identity_fields": list(item.get("required_identity_fields", []) or []),
            "approval_tool": str(item.get("approval_tool", "") or "").strip(),
            "execute_tool": str(item.get("execute_tool", "") or "").strip(),
            "receipt_tool": str(item.get("receipt_tool", "") or "").strip(),
            "recovery_tool": str(item.get("recovery_tool", "") or "").strip(),
            "next_allowed_step": str(item.get("next_allowed_step", "") or "").strip(),
            **({"action_schema": dict(item.get("action_schema") or {})} if isinstance(item.get("action_schema"), dict) else {}),
        }
        for item in capabilities
    ]


def _build_gate_summary_by_state(capability_gate_summary: list[dict]) -> dict:
    result: dict[str, int] = {}
    for item in capability_gate_summary:
        state = str(item.get("gate_state", "") or "unknown")
        result[state] = result.get(state, 0) + 1
    return result


def _is_write_or_execute_gate(item: dict) -> bool:
    return str(item.get("risk_level", "") or "") in {"L1", "L2", "inherits_lane_risk"} or str(
        item.get("contract_type", "") or ""
    ) in {"append_only_write", "approved_execute", "controlled_write_like", "external_publish", "recovery_governance"}


def _build_blocked_write_capabilities(capability_gate_summary: list[dict]) -> list[dict]:
    return [
        _compact_gate_entry(item)
        for item in capability_gate_summary
        if _is_write_or_execute_gate(item) and str(item.get("gate_state", "") or "") != "allowed"
    ]


def _build_next_required_approvals(capability_gate_summary: list[dict]) -> list[dict]:
    return [
        _compact_gate_entry(item)
        for item in capability_gate_summary
        if str(item.get("gate_state", "") or "") in {"requires_approval", "requires_preview"}
    ]


def _build_identity_required_capabilities(capability_gate_summary: list[dict]) -> list[dict]:
    return [
        _compact_gate_entry(item)
        for item in capability_gate_summary
        if str(item.get("gate_state", "") or "") == "identity_required"
    ]


def _build_safe_preview_capabilities(capability_gate_summary: list[dict]) -> list[dict]:
    return [
        _compact_gate_entry(item)
        for item in capability_gate_summary
        if str(item.get("contract_type", "") or "") == "preview"
        and str(item.get("risk_level", "") or "") == "L0"
        and str(item.get("gate_state", "") or "") in {"allowed", "input_required"}
    ]


def _compact_gate_entry(item: dict) -> dict:
    return {
        "tool_name": str(item.get("tool_name", "") or "").strip(),
        "subsystem_id": str(item.get("subsystem_id", "") or "").strip(),
        "risk_level": str(item.get("risk_level", "") or "").strip(),
        "gate_state": str(item.get("gate_state", "") or "").strip(),
        "gate_reason": str(item.get("gate_reason", "") or "").strip(),
        "next_allowed_step": str(item.get("next_allowed_step", "") or "").strip(),
        "approval_tool": str(item.get("approval_tool", "") or "").strip(),
        "execute_tool": str(item.get("execute_tool", "") or "").strip(),
    }


def _build_action_catalog_summary(*, capabilities: list[dict], next_safe_actions: list[dict]) -> dict:
    by_state: dict[str, int] = {}
    by_gate_state: dict[str, int] = {}
    by_risk: dict[str, int] = {}
    for capability in capabilities:
        state = str(capability.get("discovery_state", "") or "unknown")
        gate_state = str(capability.get("gate_state", "") or "unknown")
        risk = str(capability.get("risk_level", "") or "unknown")
        by_state[state] = by_state.get(state, 0) + 1
        by_gate_state[gate_state] = by_gate_state.get(gate_state, 0) + 1
        by_risk[risk] = by_risk.get(risk, 0) + 1
    return {
        "capability_count": len(capabilities),
        "next_safe_action_count": len(next_safe_actions),
        "discovery_state_counts": by_state,
        "gate_state_counts": by_gate_state,
        "risk_level_counts": by_risk,
        "approval_gated_count": sum(1 for item in capabilities if item.get("requires_approval") is True),
        "preview_required_count": sum(1 for item in capabilities if item.get("requires_preview") is True),
        "receipt_producing_count": sum(1 for item in capabilities if item.get("produces_receipt") is True),
    }


def _build_profile_permission_summary(
    *,
    capability_profile: str,
    cockpit_name: str,
    capabilities: list[dict],
    principal_id: str = "",
) -> dict:
    current_allowed = [item for item in capabilities if item.get("current_profile_allowed") is True]
    hidden = [item for item in capabilities if item.get("hidden_by_profile") is True]
    identity_missing = not bool(str(principal_id or "").strip())
    return {
        "capability_profile": capability_profile,
        "cockpit_name": cockpit_name,
        "identity_required_for_writes": True,
        "identity_missing": identity_missing,
        **({"identity_reason": "identity_missing"} if identity_missing else {}),
        "visible_capability_count": len(current_allowed),
        "hidden_capability_count": len(hidden),
        "write_capabilities_visible": sum(1 for item in current_allowed if item.get("risk_level") in {"L1", "L2"}),
        "execute_not_auto_recommended": True,
        "gate_summary_by_state": _build_gate_summary_by_state(_build_capability_gate_summary(capabilities)),
    }


def _capability_requires_actor(*, tool_name: str, risk_level: str, contract_type: str, bounded_execution: dict) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    if contract_type == "preview":
        return False
    return bool(
        risk_level in {"L1", "L2"}
        or contract_type in {"append_only_write", "approved_execute", "controlled_write_like", "external_publish"}
        or execution.get("actor_required") is True
    )


def _capability_requires_request_id(
    *,
    tool_name: str,
    risk_level: str,
    contract_type: str,
    lane_spec: dict,
    bounded_execution: dict,
) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    return bool(
        execution.get("request_id_required") is True
        or lane_spec.get("approval_mode") in {"append_only", "preview_then_execute", "explicit_approval"}
        or contract_type in {"approved_execute", "append_only_write", "recovery_governance"}
        or risk_level == "L2"
    )


def _capability_requires_reason(
    *,
    tool_name: str,
    risk_level: str,
    contract_type: str,
    lane_spec: dict,
    bounded_execution: dict,
) -> bool:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    return bool(
        execution.get("reason_required") is True
        or lane_spec.get("approval_mode") in {"append_only", "preview_then_execute", "explicit_approval"}
        or contract_type in {"append_only_write", "recovery_governance", "external_publish"}
        or risk_level == "L2"
    )


def _resolve_receipt_tool(*, tool_name: str, lane_spec: dict) -> str:
    inspect_tools = [str(item or "").strip() for item in list(lane_spec.get("inspect_tools", []) or []) if str(item or "").strip()]
    if inspect_tools:
        return inspect_tools[0]
    if tool_name in {"world_intelligence_mark_read", "world_intelligence_batch_mark_read"}:
        return "inspect_world_intelligence_batch_action_receipts"
    if tool_name == "record_hotlist_candidate":
        return "inspect_hotlist_intake_receipts"
    if tool_name == "publish_topic_research_report":
        return "topic_research_run_detail"
    if tool_name in {"execute_topic_research", "execute_monthly_topic_landscape", "upsert_topic_watchlist"}:
        return "topic_research_history"
    return ""


def _resolve_recovery_tool(*, tool_name: str, risk_level: str, lane_spec: dict) -> str:
    if tool_name == "cancel_parent_write_request":
        return "inspect_parent_approval_ledger"
    if lane_spec and risk_level in {"L1", "L2"}:
        return "cancel_parent_write_request"
    return ""


def _capability_risk_annotations(*, tool_name: str, bounded_execution: dict) -> dict:
    execution = dict(bounded_execution.get(tool_name, {}) or {})
    result = {
        key: execution[key]
        for key in (
            "approval_mode",
            "writes_fact_store",
            "stages_kb_candidates",
            "external_publish",
            "telegram_required",
            "requires_run_id",
            "actor_required",
            "reviewed_by_required",
            "request_id_required",
            "reason_required",
        )
        if key in execution
    }
    if tool_name == "cancel_parent_write_request":
        result["requires_pending_request_context"] = True
    return result


def _infer_subsystem_id(spec: dict) -> str:
    category = str(spec.get("category", "") or "").strip()
    if category == "world_intelligence":
        return "cognition.intelligence"
    if category == "knowledge_base":
        return "cognition.knowledge"
    if category == "content_creation":
        return "cognition.creation"
    if category == "taskforge":
        return "taskforge"
    if category in {"trace", "snapshot", "cluster", "daily", "soft_merge", "relation", "evaluation"}:
        return "spine"
    return "spine" if category == "control_plane" else category or "spine"


def build_cockpit_inventory_payload(*, capability_profile: str = "", cockpit_name: str = "") -> dict:
    """返回稳定的 cockpit tier/profile contract。"""
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    if _is_scoped_external_client_contract(resolved_capability_profile):
        visible_tool_names = {
            item["name"]
            for item in _resolve_scoped_tool_specs(capability_profile=resolved_capability_profile)
        }
        primary_tool_names = _filter_visible_tool_names(
            CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS,
            visible_tool_names,
        )
        scoped_profile_spec = _build_scoped_cockpit_inventory_profile(
            capability_profile=resolved_capability_profile,
            tool_names=primary_tool_names,
        )
        return {
            "contract_name": CONTROL_PLANE_COCKPIT_INVENTORY_CONTRACT_NAME,
            "default_profile": resolved_capability_profile,
            "profiles": [scoped_profile_spec],
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        }
    return {
        "contract_name": CONTROL_PLANE_COCKPIT_INVENTORY_CONTRACT_NAME,
        "default_profile": CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE,
        "profiles": [
            {
                "profile_name": str(spec["profile_name"]),
                "label": str(spec["label"]),
                "purpose": str(spec["purpose"]),
                "tool_names": list(spec["tool_names"]),
                "tool_count": len(spec["tool_names"]),
                "tool_access": _resolve_cockpit_profile_access(list(spec["tool_names"])),
            }
            for spec in CONTROL_PLANE_COCKPIT_PROFILE_SPECS
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_write_lane_inventory_payload() -> dict:
    """返回 bounded write lane inventory。"""
    return build_control_plane_write_lane_inventory()


def build_surface_manifest_payload() -> dict:
    """返回 external client surface 的稳定 manifest。"""
    return {
        "manifest_contract_name": CONTROL_PLANE_SURFACE_MANIFEST_CONTRACT_NAME,
        "surface_contract_family": CONTROL_PLANE_SURFACE_CONTRACT_FAMILY,
        "surface_contract_version": CONTROL_PLANE_SURFACE_CONTRACT_VERSION,
        "compatibility_mode": CONTROL_PLANE_SURFACE_COMPATIBILITY_MODE,
        "change_summary": list(CONTROL_PLANE_SURFACE_CHANGE_SUMMARY),
        "drift_check_fields": list(CONTROL_PLANE_SURFACE_DRIFT_CHECK_FIELDS),
    }


def build_surface_compatibility_summary_payload() -> dict:
    """返回 external client surface 的漂移分类规则。"""
    return {
        "summary_contract_name": CONTROL_PLANE_SURFACE_COMPATIBILITY_SUMMARY_CONTRACT_NAME,
        "surface_contract_family": CONTROL_PLANE_SURFACE_CONTRACT_FAMILY,
        "compatibility_mode": CONTROL_PLANE_SURFACE_COMPATIBILITY_MODE,
        "about_diff_fields": list(CONTROL_PLANE_SURFACE_ABOUT_DIFF_FIELDS),
        "catalog_diff_fields": list(CONTROL_PLANE_SURFACE_CATALOG_DIFF_FIELDS),
        "diff_policies": [dict(item) for item in CONTROL_PLANE_SURFACE_DIFF_POLICIES],
    }


def build_shared_contract_inventory_payload() -> dict:
    """返回稳定的 shared contract inventory。"""
    return {key: dict(cast(dict[str, Any], value)) for key, value in SHARED_READ_MODEL_CONTRACTS.items()}


def build_write_contract_inventory_payload() -> dict:
    """返回 append-only/write contract inventory。"""
    return {key: dict(cast(dict[str, Any], value)) for key, value in APPEND_ONLY_WRITE_CONTRACTS.items()}


def build_execution_contract_inventory_payload() -> dict:
    """返回稳定的 execution contract inventory。"""
    return {key: dict(cast(dict[str, Any], value)) for key, value in CONTROLLED_EXECUTION_CONTRACTS.items()}


def build_operator_surface_metadata(
    *,
    fact_db_path: str | None = None,
    artifact_root: str | None = None,
    active_session: dict | None = None,
) -> dict:
    """返回共享的 operator surface contract。"""
    capability_policy = build_control_plane_capability_policy(
        primary_consumption_surface=CONTROL_PLANE_PRIMARY_CONSUMPTION_SURFACE,
        risk_levels=sorted({tool["risk"] for tool in CONTROL_PLANE_TOOL_SPECS}),
        risk_tiers=_collect_risk_tiers(CONTROL_PLANE_TOOL_SPECS),
        tool_count=len(CONTROL_PLANE_TOOL_SPECS),
    )
    payload = {
        "server_name": CONTROL_PLANE_SERVER_NAME,
        "stage": CONTROL_PLANE_STAGE,
        "entrypoint": CONTROL_PLANE_ENTRYPOINT,
        "primary_consumption_surface": capability_policy["primary_consumption_surface"],
        "default_access": capability_policy["default_access"],
        "boundary_mode": capability_policy["boundary_mode"],
        "primary_operator_tools": list(CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
        "controlled_execution_tools": list(capability_policy["controlled_execution_tools"]),
        "forbidden_capabilities": list(capability_policy["forbidden_capabilities"]),
        "tool_count": capability_policy["tool_count"],
        "risk_levels": list(capability_policy["risk_levels"]),
        "risk_tiers": list(capability_policy["risk_tiers"]),
    }
    if fact_db_path is not None:
        payload["fact_db_configured"] = bool(str(fact_db_path).strip())
        payload["fact_db_path"] = fact_db_path
    if artifact_root is not None:
        payload["artifact_root"] = artifact_root
    if active_session:
        payload["active_session"] = dict(active_session or {})
    return payload


def build_capability_profile_registry_payload(*, capability_profile: str = "", cockpit_name: str = "") -> dict:
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    profile_specs = _build_capability_profile_specs()
    default_profile = CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME
    if _is_scoped_external_client_contract(resolved_capability_profile, cockpit_name=cockpit_name):
        profile_specs = [
            dict(spec)
            for spec in profile_specs
            if str(spec.get("profile_name", "") or "") == resolved_capability_profile
        ]
        default_profile = resolved_capability_profile
    return build_control_plane_capability_profile_registry(
        profile_specs=profile_specs,
        default_profile=default_profile,
    )


def build_cockpit_registry_payload(*, capability_profile: str = "", cockpit_name: str = "") -> dict:
    resolved_capability_profile = resolve_effective_capability_profile(
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
    )
    resolved_cockpit_name = _resolve_effective_cockpit_name(
        capability_profile=resolved_capability_profile,
        cockpit_name=cockpit_name,
    )
    cockpit_specs = _build_cockpit_specs()
    default_cockpit = CONTROL_PLANE_DEFAULT_COCKPIT_NAME
    if _is_scoped_external_client_contract(
        resolved_capability_profile,
        cockpit_name=resolved_cockpit_name,
    ):
        visible_tool_names = {
            item["name"]
            for item in _resolve_scoped_tool_specs(capability_profile=resolved_capability_profile)
        }
        cockpit_specs = [
            _build_scoped_cockpit_spec(spec, visible_tool_names=visible_tool_names)
            for spec in cockpit_specs
            if str(spec.get("cockpit_name", "") or "") == resolved_cockpit_name
        ]
        default_cockpit = resolved_cockpit_name
    return build_control_plane_cockpit_registry(
        cockpit_specs=cockpit_specs,
        default_cockpit=default_cockpit,
    )


def _build_capability_profile_specs() -> list[dict]:
    base_tools = ("control_plane_about", "list_control_plane_tools")
    primary_tools = tuple(dict.fromkeys(base_tools + CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS))
    hermes_tools = tuple(
        tool_name
        for tool_name in dict.fromkeys(
            primary_tools
            + CONTROL_PLANE_HERMES_SCOPED_READ_TOOLS
            + CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE
            + CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS
            + (
                "request_parent_side_effect_approval",
                "execute_approved_parent_side_effects",
                "preview_parent_kb_reconcile",
                "execute_approved_parent_kb_reconcile",
                "record_knowledge_feedback",
                "record_hotlist_candidate",
                "mark_test_artifact",
                "content_headline_project_create",
                "content_headline_draft_record",
            )
        )
        if tool_name not in CONTROL_PLANE_HERMES_RESERVED_PLACEHOLDER_TOOLS
    )
    workflow_tools = tuple(
        dict.fromkeys(
            primary_tools
            + CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS
            + ("request_parent_side_effect_approval", "preview_parent_kb_reconcile")
            + ("record_knowledge_feedback", "content_headline_project_create", "content_headline_draft_record")
        )
    )
    approval_inbox_tools = tuple(
        dict.fromkeys(
            base_tools
            + (
                "control_plane_batch_governance",
                "control_plane_operator_actions",
                "control_plane_guided_workflow",
                "inspect_parent_approval_ledger",
                "inspect_parent_execution_receipts",
                "cancel_parent_write_request",
                "control_plane_operator_gate",
            )
        )
    )
    diagnostic_tools = tuple(item["name"] for item in CONTROL_PLANE_TOOL_SPECS)
    profile_specs = (
        {
            "profile_name": "primary_operator",
            "label": "primary operator",
            "purpose": "high-signal daily cockpit",
            "tool_names": primary_tools,
            "access_mode": "read_only",
        },
        {
            "profile_name": "hermes_operator",
            "label": "hermes operator",
            "purpose": "full business cockpit for Hermes with approval-gated execution boundaries",
            "tool_names": hermes_tools,
            "access_mode": "mixed",
        },
        {
            "profile_name": "workflow_operator",
            "label": "workflow operator",
            "purpose": "bounded write workflow cockpit",
            "tool_names": workflow_tools,
            "access_mode": "mixed",
        },
        {
            "profile_name": "approval_inbox",
            "label": "approval inbox",
            "purpose": "approval triage and cancellation cockpit",
            "tool_names": approval_inbox_tools,
            "access_mode": "mixed",
        },
        {
            "profile_name": CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME,
            "label": "diagnostic operator",
            "purpose": "full diagnostic control-plane surface",
            "tool_names": diagnostic_tools,
            "access_mode": "mixed",
        },
    )
    return [
        {
            **dict(spec),
            "tool_names": list(spec["tool_names"]),
            "tool_count": len(spec["tool_names"]),
        }
        for spec in profile_specs
    ]


def _build_cockpit_specs() -> list[dict]:
    return [
        {
            "cockpit_name": "local_operator",
            "label": "local shell",
            "transport": "cli",
            "default_capability_profile": CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME,
            "recommended_gate_profile": "metadata-only",
            "entry_tools": ["command_center_bundle", "control_plane_about", "list_control_plane_tools", "control_plane_operator_gate"],
            "workflow_tools": list(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS),
            "purpose": "本地全量 operator 驾驶舱",
        },
        {
            "cockpit_name": "hermes_operator",
            "label": "hermes operator",
            "transport": "stdio",
            "default_capability_profile": "hermes_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": ["command_center_bundle", "control_plane_about", "list_control_plane_tools", "control_plane_operator_gate"],
            "workflow_tools": list(
                dict.fromkeys(
                    CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE
                    + CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS
                    + CONTROL_PLANE_HERMES_SCOPED_READ_TOOLS
                    + (
                        "content_headline_project_create",
                        "content_headline_draft_record",
                    )
                )
            ),
            "purpose": "Hermes full business cockpit with L2/external/system side effects kept behind approval gates",
        },
        {
            "cockpit_name": "claude_code",
            "label": "claude code",
            "transport": "stdio",
            "default_capability_profile": "primary_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": [
                "control_plane_about",
                "list_control_plane_tools",
                "hotlist_status_bundle",
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_event_detail",
                "world_intelligence_period_views_bundle",
                "world_intelligence_unified_search",
                "knowledge_frontdoor_bundle",
                "knowledge_views_bundle",
                "control_plane_operator_gate",
                "command_center_bundle",
            ],
            "workflow_tools": list(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS),
            "purpose": "Claude Code 本地 stdio 驾驶舱；默认只读 frontdoor，可显式切到 bounded workflow",
        },
        {
            "cockpit_name": "claude_code_sse",
            "label": "claude code sse",
            "transport": "sse",
            "default_capability_profile": "primary_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": [
                "control_plane_about",
                "list_control_plane_tools",
                "hotlist_status_bundle",
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_event_detail",
                "world_intelligence_period_views_bundle",
                "world_intelligence_unified_search",
                "knowledge_frontdoor_bundle",
                "knowledge_views_bundle",
                "control_plane_operator_gate",
                "command_center_bundle",
            ],
            "workflow_tools": list(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS),
            "purpose": "Claude Code 通过 SSE 远程接入时的只读 frontdoor 驾驶舱",
        },
        {
            "cockpit_name": "codex_cli",
            "label": "codex cli",
            "transport": "stdio",
            "default_capability_profile": "primary_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": [
                "control_plane_about",
                "list_control_plane_tools",
                "hotlist_status_bundle",
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_event_detail",
                "world_intelligence_period_views_bundle",
                "world_intelligence_unified_search",
                "knowledge_frontdoor_bundle",
                "knowledge_views_bundle",
                "control_plane_operator_gate",
                "command_center_bundle",
            ],
            "workflow_tools": list(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS),
            "purpose": "Codex CLI 外部 agent 驾驶舱；默认读主线三层 frontdoor",
        },
        {
            "cockpit_name": "copilot_cli",
            "label": "copilot cli",
            "transport": "stdio",
            "default_capability_profile": "primary_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": [
                "control_plane_about",
                "list_control_plane_tools",
                "hotlist_status_bundle",
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_event_detail",
                "world_intelligence_period_views_bundle",
                "world_intelligence_unified_search",
                "knowledge_frontdoor_bundle",
                "knowledge_views_bundle",
                "control_plane_operator_gate",
                "command_center_bundle",
            ],
            "workflow_tools": list(CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS),
            "purpose": "Copilot CLI 外部 agent 驾驶舱；默认读主线三层 frontdoor",
        },
        {
            "cockpit_name": "web_operator",
            "label": "web operator",
            "transport": "sse",
            "default_capability_profile": "primary_operator",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": ["command_center_bundle", "control_plane_about", "control_plane_operator_gate", "taskforge_dashboard"],
            "workflow_tools": list(CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS),
            "purpose": "日常观察与只读控制驾驶舱",
        },
        {
            "cockpit_name": "telegram_operator",
            "label": "telegram operator",
            "transport": "bot",
            "default_capability_profile": "approval_inbox",
            "recommended_gate_profile": "metadata-only",
            "entry_tools": ["command_center_bundle", "control_plane_batch_governance", "control_plane_operator_actions", "control_plane_operator_gate"],
            "workflow_tools": ["control_plane_guided_workflow", "inspect_parent_approval_ledger", "cancel_parent_write_request", "inspect_parent_execution_receipts"],
            "purpose": "轻量审批队列与异常收口驾驶舱",
        },
    ]


def _resolve_scoped_tool_specs(*, capability_profile: str = "") -> list[dict]:
    normalized_profile = str(capability_profile or "").strip()
    if not normalized_profile:
        return list(CONTROL_PLANE_TOOL_SPECS)
    profile = next(
        (
            item
            for item in _build_capability_profile_specs()
            if str(item.get("profile_name", "") or "") == normalized_profile
        ),
        None,
    )
    if profile is None:
        return list(CONTROL_PLANE_TOOL_SPECS)
    allowed_tool_names = set(profile.get("tool_names", []) or [])
    return [item for item in CONTROL_PLANE_TOOL_SPECS if item["name"] in allowed_tool_names]


def resolve_effective_capability_profile(*, capability_profile: str = "", cockpit_name: str = "") -> str:
    normalized_profile = str(capability_profile or "").strip()
    if normalized_profile:
        return normalized_profile
    normalized_cockpit_name = str(cockpit_name or "").strip()
    if not normalized_cockpit_name:
        return normalized_profile
    cockpit_spec = next(
        (item for item in _build_cockpit_specs() if str(item.get("cockpit_name", "") or "") == normalized_cockpit_name),
        None,
    )
    return str((cockpit_spec or {}).get("default_capability_profile", "") or "").strip()


def _resolve_effective_cockpit_name(*, capability_profile: str = "", cockpit_name: str = "") -> str:
    normalized_cockpit_name = str(cockpit_name or "").strip()
    if normalized_cockpit_name:
        return normalized_cockpit_name
    normalized_profile = str(capability_profile or "").strip()
    if normalized_profile:
        cockpit_spec = next(
            (
                item
                for item in _build_cockpit_specs()
                if str(item.get("default_capability_profile", "") or "") == normalized_profile
            ),
            None,
        )
        if cockpit_spec is not None:
            return str(cockpit_spec.get("cockpit_name", "") or "").strip()
    return CONTROL_PLANE_DEFAULT_COCKPIT_NAME


def _build_active_session_payload(
    *,
    capability_profile: str = "",
    cockpit_name: str = "",
    principal_id: str = "",
    session_id: str = "",
    tool_names: list[str],
    fact_db_path: str | None = None,
    artifact_root: str | None = None,
) -> dict:
    normalized_cockpit_name = str(cockpit_name or CONTROL_PLANE_DEFAULT_COCKPIT_NAME).strip()
    cockpit_spec = next(
        (item for item in _build_cockpit_specs() if str(item.get("cockpit_name", "") or "") == normalized_cockpit_name),
        _build_cockpit_specs()[0],
    )
    normalized_capability_profile = (
        str(capability_profile or cockpit_spec.get("default_capability_profile", CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME) or "")
        .strip()
        or CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE_NAME
    )
    operator_surface = build_operator_surface_metadata(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
    )
    return build_control_plane_session_bootstrap(
        principal_id=str(principal_id or "").strip() or "local-operator",
        cockpit_name=normalized_cockpit_name,
        capability_profile=normalized_capability_profile,
        session_id=str(session_id or "").strip(),
        tool_names=list(tool_names or []),
        transport=str(cockpit_spec.get("transport", "") or ""),
        operator_surface=operator_surface,
    )


def _build_write_governance_tools() -> list[str]:
    return [
        "request_parent_side_effect_approval",
        "execute_approved_parent_side_effects",
        "preview_parent_kb_reconcile",
        "execute_approved_parent_kb_reconcile",
        "preview_taskforge_inbox_batch_apply",
        "execute_approved_taskforge_inbox_batch_apply",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "record_world_intelligence_feedback",
        "world_intelligence_mark_read",
        "world_intelligence_batch_mark_read",
        "record_hotlist_candidate",
        "mark_test_artifact",
        "record_knowledge_feedback",
        "content_headline_project_create",
        "content_headline_draft_record",
        "inspect_parent_approval_ledger",
        "inspect_parent_execution_receipts",
        "cancel_parent_write_request",
        "control_plane_operator_actions",
        "control_plane_guided_workflow",
    ]


def _resolve_cockpit_profile_access(tool_names: Sequence[str]) -> str:
    tools = {str(name or "") for name in list(tool_names or [])}
    if any(tool_name in set(_build_write_governance_tools()) for tool_name in tools):
        return "mixed"
    return "read_only"


def _is_scoped_external_client_contract(capability_profile: str, *, cockpit_name: str = "") -> bool:
    normalized_cockpit_name = str(cockpit_name or "").strip()
    if normalized_cockpit_name in {
        "hermes_operator",
        "claude_code",
        "claude_code_sse",
        "codex_cli",
        "copilot_cli",
        "web_operator",
        "telegram_operator",
    }:
        return True
    return str(capability_profile or "").strip() == "hermes_operator"


def _build_scoped_cockpit_inventory_profile(*, capability_profile: str, tool_names: Sequence[str]) -> dict:
    profile_spec = next(
        (
            spec
            for spec in _build_capability_profile_specs()
            if str(spec.get("profile_name", "") or "") == str(capability_profile or "").strip()
        ),
        {},
    )
    scoped_tool_names = list(tool_names or [])
    return {
        "profile_name": str(profile_spec.get("profile_name", capability_profile) or capability_profile),
        "label": str(profile_spec.get("label", capability_profile.replace("_", " ")) or capability_profile.replace("_", " ")),
        "purpose": str(profile_spec.get("purpose", "scoped cockpit profile") or "scoped cockpit profile"),
        "tool_names": scoped_tool_names,
        "tool_count": len(scoped_tool_names),
        "tool_access": _resolve_cockpit_profile_access(scoped_tool_names),
    }


def _build_scoped_cockpit_spec(spec: dict, *, visible_tool_names: set[str]) -> dict:
    return {
        **dict(spec),
        "entry_tools": _filter_visible_tool_names(spec.get("entry_tools", []) or [], visible_tool_names),
        "workflow_tools": _filter_visible_tool_names(spec.get("workflow_tools", []) or [], visible_tool_names),
    }


def _build_category_counts(tools: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for tool in tools:
        category = str(tool.get("category", "") or "")
        if not category:
            continue
        counts[category] = counts.get(category, 0) + 1
    return counts


def _build_catalog_tool_entry(spec: dict) -> dict:
    entry = dict(spec)
    contract_name = str(entry.get("contract", "") or "").strip()
    write_contract_name = str(entry.get("write_contract", "") or "").strip()
    execution_contract_name = str(entry.get("execution_contract", "") or "").strip()
    if contract_name:
        entry["shared_contract"] = build_shared_contract_payload(contract_name)
        entry["operator_surface"] = {
            "tool_name": entry["name"],
            "tool_access": str(entry.get("tool_access", "read_only") or "read_only"),
            "contract_name": contract_name,
        }
    if write_contract_name:
        entry["write_contract"] = build_write_contract_payload(write_contract_name)
        entry["operator_surface"] = {
            "tool_name": entry["name"],
            "tool_access": str(entry.get("tool_access", "append_only_write") or "append_only_write"),
            "contract_name": write_contract_name,
        }
    if execution_contract_name:
        entry["execution_contract"] = build_execution_contract_payload(execution_contract_name)
        entry["operator_surface"] = {
            "tool_name": entry["name"],
            "tool_access": str(entry["execution_contract"].get("operator_tool_access", "controlled_dry_run") or "controlled_dry_run"),
            "contract_name": execution_contract_name,
        }
    cockpit_profiles = [
        str(profile_spec["profile_name"])
        for profile_spec in CONTROL_PLANE_COCKPIT_PROFILE_SPECS
        if entry["name"] in set(profile_spec["tool_names"])
    ]
    if cockpit_profiles:
        entry["cockpit_profiles"] = cockpit_profiles
    return entry


def _detect_package_version() -> str:
    try:
        return version("solo-agent")
    except PackageNotFoundError:
        return "0.1.0-dev"


__all__ = [
    "APPROVED_PARENT_KB_RECONCILE_EXECUTION_CONTRACT_NAME",
    "APPROVED_PARENT_SIDE_EFFECT_EXECUTION_CONTRACT_NAME",
    "AGENT_COCKPIT_ACTION_PLAN_PREVIEW_CONTRACT_NAME",
    "AGENT_COCKPIT_OPERATOR_BRIEF_CONTRACT_NAME",
    "AGENT_COCKPIT_PERMISSION_EXPLAIN_CONTRACT_NAME",
    "CONTROL_PLANE_BATCH_GOVERNANCE_CONTRACT_NAME",
    "CONTROL_PLANE_EXTERNAL_CLIENT_CONTRACT_NAME",
    "CONTROL_PLANE_GUIDED_WORKFLOW_CONTRACT_NAME",
    "CONTROL_PLANE_OPERATOR_ACTIONS_CONTRACT_NAME",
    "CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS",
    "CONTROL_PLANE_OPERATOR_GATE_CONTRACT_NAME",
    "CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE",
    "CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS",
    "CONTROL_PLANE_PARAMETERIZED_READ_TOOLS",
    "CONTROL_PLANE_SURFACE_COMPATIBILITY_SUMMARY_CONTRACT_NAME",
    "CONTROL_PLANE_SURFACE_MANIFEST_CONTRACT_NAME",
    "CONTROLLED_EXECUTION_CONTRACTS",
    "CONTROL_PLANE_WRITE_LANE_INVENTORY_CONTRACT_NAME",
    "EXECUTE_MONTHLY_TOPIC_LANDSCAPE_CONTRACT_NAME",
    "EXECUTE_TOPIC_RESEARCH_CONTRACT_NAME",
    "YOUTUBE_INTAKE_REVIEW_CONTRACT_NAME",
    "YOUTUBE_RECEIPTS_CONTRACT_NAME",
    "INCOMPLETE_TRACE_AUDIT_CONTRACT_NAME",
    "MONTHLY_TOPIC_LANDSCAPE_PREVIEW_CONTRACT_NAME",
    "MONTHLY_TOPIC_LANDSCAPE_STATUS_CONTRACT_NAME",
    "OPERATOR_KPI_COCKPIT_CONTRACT_NAME",
    "PARENT_APPROVAL_LEDGER_CONTRACT_NAME",
    "PARENT_EXECUTION_RECEIPTS_CONTRACT_NAME",
    "PARENT_KB_RECONCILE_APPROVAL_BUNDLE_CONTRACT_NAME",
    "PARENT_SIDE_EFFECT_APPROVAL_BUNDLE_CONTRACT_NAME",
    "PUBLISH_TOPIC_RESEARCH_REPORT_CONTRACT_NAME",
    "PRIVATE_KNOWLEDGE_BASE_SEARCH_CONTRACT_NAME",
    "COMMAND_CENTER_BUNDLE_CONTRACT_NAME",
    "ACTUATION_STATUS_BUNDLE_CONTRACT_NAME",
    "SURVIVAL_PACK_STATUS_BUNDLE_CONTRACT_NAME",
    "MAIL_TRIAGE_STATUS_BUNDLE_CONTRACT_NAME",
    "CALENDAR_TIME_STATUS_BUNDLE_CONTRACT_NAME",
    "LIFELOG_SKILL_STATUS_BUNDLE_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_ARCHIVE_EXPORT_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_ENTITY_SEARCH_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_EVENT_DETAIL_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_UNIFIED_SEARCH_CONTRACT_NAME",
    "PREVIEW_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME",
    "EXECUTE_APPROVED_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_CONTRACT_NAME",
    "WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME",
    "KNOWLEDGE_VIEWS_BUNDLE_CONTRACT_NAME",
    "KNOWLEDGE_CONTEXT_PACK_CONTRACT_NAME",
    "KNOWLEDGE_OBJECT_DECISION_CARD_CONTRACT_NAME",
    "KNOWLEDGE_LEARNING_PACK_CONTRACT_NAME",
    "KNOWLEDGE_GOVERNANCE_ATTENTION_PACK_CONTRACT_NAME",
    "KNOWLEDGE_FEEDBACK_CONTRACT_NAME",
    "SNAPSHOT_BACKLOG_CONTRACT_NAME",
    "CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS",
    "CONTROL_PLANE_COCKPIT_INVENTORY_CONTRACT_NAME",
    "CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE",
    "CONTROL_PLANE_ENTRYPOINT",
    "CONTROL_PLANE_FORBIDDEN_CAPABILITIES",
    "CONTROL_PLANE_PRIMARY_CONSUMPTION_SURFACE",
    "CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS",
    "CONTROL_PLANE_SERVER_NAME",
    "CONTROL_PLANE_SECONDARY_COCKPIT_TOOLS",
    "CONTROL_PLANE_STAGE",
    "CONTROL_PLANE_TOOL_SPECS",
    "EXECUTE_ACTUATION_ADAPTER_CONTRACT_NAME",
    "TASKFORGE_DASHBOARD_CONTRACT_NAME",
    "TASKFORGE_INBOX_CONTRACT_NAME",
    "TASKFORGE_TASK_EXECUTION_BRIEF_CONTRACT_NAME",
    "TASKFORGE_TASK_MEMORY_CONTRACT_NAME",
    "TASKFORGE_PROJECT_REVIEW_CONTRACT_NAME",
    "TOPIC_RESEARCH_CLOSEOUT_BUNDLE_CONTRACT_NAME",
    "TOPIC_RESEARCH_FINDINGS_CONTRACT_NAME",
    "TOPIC_RESEARCH_HISTORY_CONTRACT_NAME",
    "TOPIC_RESEARCH_KB_CANDIDATES_CONTRACT_NAME",
    "TOPIC_RESEARCH_PREVIEW_CONTRACT_NAME",
    "TOPIC_RESEARCH_RUN_DETAIL_CONTRACT_NAME",
    "TOPIC_WATCHLIST_REGISTRY_CONTRACT_NAME",
    "UPSERT_TOPIC_WATCHLIST_CONTRACT_NAME",
    "build_about_payload",
    "build_actuation_registry_payload",
    "build_action_catalog_payload",
    "build_cockpit_inventory_payload",
    "build_cockpit_human_guidance_summary_payload",
    "build_execution_contract_payload",
    "build_execution_contract_inventory_payload",
    "build_external_client_contract_payload",
    "build_operator_surface_metadata",
    "build_session_action_summary_payload",
    "build_shared_contract_payload",
    "build_shared_contract_inventory_payload",
    "build_subsystem_inventory_payload",
    "build_write_contract_payload",
    "build_write_contract_inventory_payload",
    "build_surface_compatibility_summary_payload",
    "build_surface_manifest_payload",
    "build_tool_catalog",
    "build_write_lane_inventory_payload",
    "resolve_effective_capability_profile",
]
