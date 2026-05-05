"""Control-plane capability / quota contract owned by Spine.

本模块承载两类稳定 owner：
1. capability policy：控制平面允许暴露什么能力、明确禁止什么能力
2. quota registry：控制平面受控执行的预算边界与默认值

设计纪律：
- 放在 services/ 下，保持 Service 零 Agent 依赖
- 只定义结构化 contract，不持有执行逻辑
- 允许 solo_agent/control_plane 直接消费，但不反向依赖 solo_agent
"""

from __future__ import annotations

from services.spine.approval_protocol import (
    DEFAULT_SHARED_CONSUMERS,
    LIFECYCLE_EVENT_TYPES as SPINE_LIFECYCLE_EVENT_TYPES,
    RECOVERY_STATUSES as SPINE_RECOVERY_STATUSES,
    TERMINAL_LEASE_STATUSES as SPINE_TERMINAL_LEASE_STATUSES,
    TERMINAL_REQUEST_STATUSES as SPINE_TERMINAL_REQUEST_STATUSES,
    ApprovalRequest,
    ApprovalVerdict,
    ExecutionLease,
    ExecutionReceipt,
    LifecycleEvent,
    acquire_lease,
    build_approval_request,
    record_receipt,
    record_verdict,
)


CONTROL_PLANE_CAPABILITY_POLICY_CONTRACT_NAME = "control_plane_capability_policy_v1"
CONTROL_PLANE_QUOTA_REGISTRY_CONTRACT_NAME = "control_plane_quota_registry_v1"
CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME = "control_plane_parent_side_effect_approval_request_v1"
CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME = "control_plane_parent_side_effect_approval_verdict_v1"
CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME = "control_plane_parent_side_effect_execution_lease_v1"
CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME = "control_plane_parent_kb_reconcile_preview_v1"
CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME = "control_plane_parent_kb_reconcile_approval_request_v1"
CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME = "control_plane_parent_kb_reconcile_approval_verdict_v1"
CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME = "control_plane_parent_kb_reconcile_execution_lease_v1"
CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME = "control_plane_taskforge_inbox_batch_approval_request_v1"
CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME = "control_plane_taskforge_inbox_batch_approval_verdict_v1"
CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME = "control_plane_taskforge_inbox_batch_execution_lease_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_BATCH_ACTIONS_PREVIEW_CONTRACT_NAME = "preview_world_intelligence_batch_actions_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_BATCH_ACTIONS_EXECUTION_CONTRACT_NAME = "execute_approved_world_intelligence_batch_actions_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME = "inspect_world_intelligence_batch_action_receipts_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_PREVIEW_CONTRACT_NAME = "preview_world_intelligence_governance_actions_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_EXECUTION_CONTRACT_NAME = "execute_approved_world_intelligence_governance_actions_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME = "inspect_world_intelligence_governance_action_receipts_v1"
CONTROL_PLANE_WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME = "world_intelligence_feedback_v1"
CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_PREVIEW_CONTRACT_NAME = "preview_knowledge_governance_decisions_v1"
CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_EXECUTION_CONTRACT_NAME = "execute_approved_knowledge_governance_decisions_v1"
CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME = "inspect_knowledge_governance_receipts_v1"
CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_PREVIEW_CONTRACT_NAME = "preview_knowledge_dead_letter_actions_v1"
CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_EXECUTION_CONTRACT_NAME = "execute_approved_knowledge_dead_letter_actions_v1"
CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_RECEIPTS_CONTRACT_NAME = "inspect_knowledge_dead_letter_action_receipts_v1"
CONTROL_PLANE_KNOWLEDGE_FEEDBACK_CONTRACT_NAME = "knowledge_feedback_v1"
CONTROL_PLANE_HOTLIST_INTAKE_PREVIEW_CONTRACT_NAME = "preview_hotlist_intake_v1"
CONTROL_PLANE_HOTLIST_INTAKE_EXECUTION_CONTRACT_NAME = "execute_approved_hotlist_intake_v1"
CONTROL_PLANE_HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME = "inspect_hotlist_intake_receipts_v1"
CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME = "control_plane_write_execution_receipt_v1"
CONTROL_PLANE_WRITE_LIFECYCLE_POLICY_CONTRACT_NAME = "control_plane_write_lifecycle_policy_v1"
CONTROL_PLANE_WRITE_LANE_INVENTORY_CONTRACT_NAME = "control_plane_write_lane_inventory_v1"
CONTROL_PLANE_GOVERNANCE_PLAYBOOKS_CONTRACT_NAME = "control_plane_governance_playbooks_v1"
CONTROL_PLANE_CAPABILITY_PROFILE_REGISTRY_CONTRACT_NAME = "control_plane_capability_profile_registry_v1"
CONTROL_PLANE_COCKPIT_REGISTRY_CONTRACT_NAME = "control_plane_cockpit_registry_v1"
CONTROL_PLANE_SESSION_BOOTSTRAP_CONTRACT_NAME = "control_plane_session_bootstrap_v1"
CONTROL_PLANE_SUBSYSTEM_REGISTRY_CONTRACT_NAME = "control_plane_subsystem_registry_v1"
CONTROL_PLANE_ACTION_CATALOG_CONTRACT_NAME = "control_plane_action_catalog_v1"
CONTROL_PLANE_SESSION_START_BUNDLE_CONTRACT_NAME = "control_plane_session_start_bundle_v1"

CONTROL_PLANE_DEFAULT_ACCESS = "read_only"
CONTROL_PLANE_BOUNDARY_MODE = "read_mostly"
CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS = (
    "preview_topic_research",
    "upsert_topic_watchlist",
    "execute_topic_research",
    "preview_monthly_topic_landscape",
    "execute_monthly_topic_landscape",
    "publish_topic_research_report",
    "execute_approved_world_intelligence_governance_actions",
    "execute_approved_world_intelligence_batch_actions",
    "execute_approved_knowledge_governance_decisions",
    "execute_approved_knowledge_merge_actions",
    "execute_approved_knowledge_dead_letter_actions",
    "execute_approved_hotlist_intake",
    "execute_approved_parent_side_effects",
    "execute_approved_parent_kb_reconcile",
    "execute_approved_taskforge_inbox_batch_apply",
)
CONTROL_PLANE_WRITE_LANES = (
    "world_intelligence_governance_actions",
    "world_intelligence_batch_actions",
    "world_intelligence_feedback",
    "knowledge_governance",
    "knowledge_merge",
    "knowledge_dead_letter",
    "knowledge_feedback",
    "hotlist_intake",
    "parent_side_effects",
    "parent_kb_reconcile",
    "taskforge_inbox_batch",
    "audit_test_artifact",
)
CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES = (
    "publish",
    "readback",
    "settlement",
    "archive",
)
CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS = ("kb_reconcile",)
CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS = ("apply_inbox_batch",)
CONTROL_PLANE_FORBIDDEN_CAPABILITIES = (
    "arbitrary_shell",
    "arbitrary_sql",
    "implicit_write_operations",
)
CONTROL_PLANE_WRITE_LIFECYCLE_EVENT_TYPES = SPINE_LIFECYCLE_EVENT_TYPES
CONTROL_PLANE_WRITE_LIFECYCLE_TERMINAL_REQUEST_STATUSES = SPINE_TERMINAL_REQUEST_STATUSES
CONTROL_PLANE_WRITE_LIFECYCLE_TERMINAL_LEASE_STATUSES = SPINE_TERMINAL_LEASE_STATUSES
CONTROL_PLANE_WRITE_LIFECYCLE_RECOVERY_STATUSES = SPINE_RECOVERY_STATUSES
CONTROL_PLANE_DEFAULT_COCKPIT_NAME = "local_operator"
CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE = "diagnostic_operator"


def build_control_plane_write_lifecycle_policy() -> dict:
    """返回 bounded write lifecycle 的 authoritative policy。"""
    return {
        "contract_name": CONTROL_PLANE_WRITE_LIFECYCLE_POLICY_CONTRACT_NAME,
        "event_types": list(CONTROL_PLANE_WRITE_LIFECYCLE_EVENT_TYPES),
        "lane_inventory": list(CONTROL_PLANE_WRITE_LANES),
        "request_status_sequence": [
            "requested",
            "approved",
            "rejected",
            "cancelled",
            "executed",
        ],
        "lease_status_sequence": [
            "not_issued",
            "active",
            "expired",
            "revoked",
            "consumed",
        ],
        "recovery_status_sequence": list(CONTROL_PLANE_WRITE_LIFECYCLE_RECOVERY_STATUSES),
        "terminal_request_statuses": list(CONTROL_PLANE_WRITE_LIFECYCLE_TERMINAL_REQUEST_STATUSES),
        "terminal_lease_statuses": list(CONTROL_PLANE_WRITE_LIFECYCLE_TERMINAL_LEASE_STATUSES),
        "auto_expire_active_leases": True,
        "execution_receipt_consumes_lease": True,
        "partial_or_blocked_execution_requires_recovery": True,
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_write_lane_inventory() -> dict:
    """返回 bounded write lane inventory 的 authoritative contract。"""
    return {
        "contract_name": CONTROL_PLANE_WRITE_LANE_INVENTORY_CONTRACT_NAME,
        "lanes": [
            {
                "lane": "world_intelligence_governance_actions",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_world_intelligence_governance_actions",
                "execute_tool": "execute_approved_world_intelligence_governance_actions",
                "inspect_tools": ["inspect_world_intelligence_governance_action_receipts"],
                "approval_contracts": [CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_PREVIEW_CONTRACT_NAME],
                "execution_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTIONS_EXECUTION_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_GOVERNANCE_ACTION_RECEIPTS_CONTRACT_NAME,
            },
            {
                "lane": "world_intelligence_batch_actions",
                "risk_level": "L1",
                "approval_mode": "explicit_confirmation",
                "approval_tool": "",
                "preview_tool": "preview_world_intelligence_batch_actions",
                "execute_tool": "execute_approved_world_intelligence_batch_actions",
                "inspect_tools": ["inspect_world_intelligence_batch_action_receipts"],
                "approval_contracts": [],
                "execution_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_BATCH_ACTIONS_EXECUTION_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_BATCH_ACTION_RECEIPTS_CONTRACT_NAME,
            },
            {
                "lane": "world_intelligence_feedback",
                "risk_level": "L1",
                "approval_mode": "append_only",
                "approval_tool": "",
                "execute_tool": "record_world_intelligence_feedback",
                "inspect_tools": ["inspect_world_intelligence_feedback_receipts"],
                "approval_contracts": [],
                "execution_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
            },
            {
                "lane": "knowledge_governance",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_knowledge_governance_decisions",
                "execute_tool": "execute_approved_knowledge_governance_decisions",
                "inspect_tools": ["inspect_knowledge_governance_receipts"],
                "approval_contracts": [CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_PREVIEW_CONTRACT_NAME],
                "execution_contract": CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_EXECUTION_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_KNOWLEDGE_GOVERNANCE_RECEIPTS_CONTRACT_NAME,
            },
            {
                "lane": "knowledge_feedback",
                "risk_level": "L1",
                "approval_mode": "append_only",
                "approval_tool": "",
                "execute_tool": "record_knowledge_feedback",
                "inspect_tools": ["knowledge_object_decision_card"],
                "approval_contracts": [],
                "execution_contract": CONTROL_PLANE_KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_KNOWLEDGE_FEEDBACK_CONTRACT_NAME,
            },
            {
                "lane": "knowledge_merge",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_knowledge_merge_actions",
                "execute_tool": "execute_approved_knowledge_merge_actions",
                "inspect_tools": ["inspect_knowledge_merge_action_receipts"],
                "approval_contracts": ["preview_knowledge_merge_actions_v1"],
                "execution_contract": "execute_approved_knowledge_merge_actions_v1",
                "receipt_contract": "inspect_knowledge_merge_action_receipts_v1",
            },
            {
                "lane": "knowledge_dead_letter",
                "risk_level": "L1",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_knowledge_dead_letter_actions",
                "execute_tool": "execute_approved_knowledge_dead_letter_actions",
                "inspect_tools": ["inspect_knowledge_dead_letter_action_receipts"],
                "approval_contracts": [CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_PREVIEW_CONTRACT_NAME],
                "execution_contract": CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_EXECUTION_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_KNOWLEDGE_DEAD_LETTER_RECEIPTS_CONTRACT_NAME,
            },
            {
                "lane": "topic_watchlist_upsert",
                "risk_level": "L1",
                "approval_mode": "explicit_intent_or_preview",
                "approval_tool": "",
                "execute_tool": "upsert_topic_watchlist",
                "inspect_tools": ["topic_watchlist_registry"],
                "approval_contracts": [],
                "execution_contract": "upsert_topic_watchlist_v1",
                "receipt_contract": "topic_watchlist_registry_v1",
                "writes_fact_store": True,
                "stages_kb_candidates": False,
            },
            {
                "lane": "topic_research_execute",
                "risk_level": "L1",
                "approval_mode": "preview_then_execute",
                "approval_tool": "preview_topic_research",
                "execute_tool": "execute_topic_research",
                "inspect_tools": ["topic_research_history", "topic_research_run_detail", "topic_research_kb_candidates"],
                "approval_contracts": ["preview_topic_research_v1"],
                "execution_contract": "execute_topic_research_v1",
                "receipt_contract": "topic_research_history_v1",
                "writes_fact_store": True,
                "stages_kb_candidates": True,
            },
            {
                "lane": "monthly_topic_landscape_execute",
                "risk_level": "L1",
                "approval_mode": "preview_then_execute",
                "approval_tool": "preview_monthly_topic_landscape",
                "execute_tool": "execute_monthly_topic_landscape",
                "inspect_tools": ["monthly_topic_landscape_status", "topic_research_history", "topic_research_run_detail"],
                "approval_contracts": ["preview_monthly_topic_landscape_v1"],
                "execution_contract": "execute_monthly_topic_landscape_v1",
                "receipt_contract": "monthly_topic_landscape_status_v1",
                "writes_fact_store": True,
                "stages_kb_candidates": True,
            },
            {
                "lane": "topic_research_publish",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "topic_research_run_detail",
                "execute_tool": "publish_topic_research_report",
                "inspect_tools": ["topic_research_run_detail", "topic_research_history"],
                "approval_contracts": ["topic_research_run_detail_v1"],
                "execution_contract": "publish_topic_research_report_v1",
                "receipt_contract": "topic_research_run_detail_v1",
                "external_publish": True,
                "telegram_required": True,
            },
            {
                "lane": "hotlist_candidate",
                "risk_level": "L1",
                "approval_mode": "explicit_confirmation",
                "approval_tool": "preview_hotlist_intake",
                "execute_tool": "record_hotlist_candidate",
                "inspect_tools": ["inspect_hotlist_intake_receipts"],
                "approval_contracts": [CONTROL_PLANE_HOTLIST_INTAKE_PREVIEW_CONTRACT_NAME],
                "execution_contract": "record_hotlist_candidate_v1",
                "receipt_contract": CONTROL_PLANE_HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
                "forbidden_actions": ["publish", "persist_ckr", "write_article", "execute_governance"],
            },
            {
                "lane": "hotlist_intake",
                "risk_level": "L1",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_hotlist_intake",
                "execute_tool": "execute_approved_hotlist_intake",
                "inspect_tools": ["inspect_hotlist_intake_receipts"],
                "approval_contracts": [CONTROL_PLANE_HOTLIST_INTAKE_PREVIEW_CONTRACT_NAME],
                "execution_contract": CONTROL_PLANE_HOTLIST_INTAKE_EXECUTION_CONTRACT_NAME,
                "receipt_contract": CONTROL_PLANE_HOTLIST_INTAKE_RECEIPTS_CONTRACT_NAME,
            },
            {
                "lane": "parent_side_effects",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "request_parent_side_effect_approval",
                "execute_tool": "execute_approved_parent_side_effects",
                "inspect_tools": ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts", "cancel_parent_write_request"],
                "approval_contracts": [
                    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
                    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
                    CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
                ],
                "execution_contract": "approved_parent_side_effect_execution_v1",
                "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
            },
            {
                "lane": "parent_kb_reconcile",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_parent_kb_reconcile",
                "execute_tool": "execute_approved_parent_kb_reconcile",
                "inspect_tools": ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts", "cancel_parent_write_request"],
                "approval_contracts": [
                    CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME,
                    CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME,
                    CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME,
                    CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME,
                ],
                "execution_contract": "approved_parent_kb_reconcile_execution_v1",
                "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
            },
            {
                "lane": "taskforge_inbox_batch",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_tool": "preview_taskforge_inbox_batch_apply",
                "execute_tool": "execute_approved_taskforge_inbox_batch_apply",
                "inspect_tools": ["inspect_parent_approval_ledger", "inspect_parent_execution_receipts", "cancel_parent_write_request"],
                "approval_contracts": [
                    "taskforge_inbox_batch_preview_v1",
                    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME,
                    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME,
                    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME,
                ],
                "execution_contract": "approved_taskforge_inbox_batch_apply_execution_v1",
                "receipt_contract": CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
            },
            {
                "lane": "audit_test_artifact",
                "risk_level": "L1",
                "approval_mode": "append_only",
                "approval_tool": "",
                "execute_tool": "mark_test_artifact",
                "inspect_tools": ["control_plane_receipt_lookup_by_request_id"],
                "approval_contracts": [],
                "execution_contract": "mark_test_artifact_v1",
                "receipt_contract": "control_plane_receipt_lookup_by_request_id_v1",
                "forbidden_actions": ["delete_data", "rollback_state", "mutate_business_object", "hide_audit_log"],
            },
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_governance_playbooks() -> dict:
    """返回 lane governance playbooks 的 authoritative contract。"""
    return {
        "contract_name": CONTROL_PLANE_GOVERNANCE_PLAYBOOKS_CONTRACT_NAME,
        "playbooks": [
            {
                "scenario": "recovery_pending",
                "tool_name": "cancel_parent_write_request",
                "purpose": "当 request 已进入 partial/blocked 恢复态时，优先显式取消并回收 lease",
            },
            {
                "scenario": "expiring_active_lease",
                "tool_name": "inspect_parent_approval_ledger",
                "purpose": "当 active lease 即将过期时，先核对 ledger，再尽快消费 execute tool",
            },
            {
                "scenario": "approved_pending_request",
                "tool_name": "inspect_parent_approval_ledger",
                "purpose": "当 request 已批准但尚未执行时，先确认 approval/verdict/lease 三件套",
            },
            {
                "scenario": "post_execution_closeout",
                "tool_name": "inspect_parent_execution_receipts",
                "purpose": "写操作执行后，必须回看 execution receipt 和闭环状态",
            },
        ],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_subsystem_registry() -> dict:
    """Return the stable cockpit subsystem registry contract."""
    subsystems = [
        {
            "subsystem_id": "control_plane.operations",
            "display_name": "Control Plane Operations",
            "lifecycle_state": "active",
            "domain_surfaces": ["status", "audit", "profile_coverage", "tool_health"],
            "status_entry_tools": [
                "operator_today_bundle",
                "control_plane_tool_health_matrix",
                "profile_tool_coverage_diff",
            ],
            "capability_entry_tools": [
                "control_plane_receipt_lookup_by_request_id",
                "inspect_control_plane_recent_receipts",
                "mark_test_artifact",
            ],
            "write_lanes": ["audit_test_artifact"],
            "risk_policy_ref": "control_plane_write_lane_inventory_v1#audit_test_artifact",
            "operator_profiles": ["hermes_operator", "workflow_operator", "diagnostic_operator"],
            "health_signals": ["tool_contract_metadata", "profile_scope", "recent_receipts", "audit_markers"],
            "non_goals": ["arbitrary_sql", "delete_data", "rollback_state", "grant_permission"],
        },
        {
            "subsystem_id": "cognition.hotlist",
            "display_name": "Cognition Hotlist",
            "lifecycle_state": "active",
            "domain_surfaces": ["hotlist", "radar", "explicit_intake"],
            "status_entry_tools": ["hotlist_status_bundle", "hotlist_radar_pack"],
            "capability_entry_tools": [
                "preview_hotlist_intake",
                "record_hotlist_candidate",
                "execute_approved_hotlist_intake",
                "inspect_hotlist_intake_receipts",
            ],
            "write_lanes": ["hotlist_candidate", "hotlist_intake"],
            "risk_policy_ref": "control_plane_write_lane_inventory_v1#hotlist_intake",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator"],
            "health_signals": ["freshness_state", "source_site_count", "anomaly_count"],
            "non_goals": ["writing_draft", "wiki_generation", "implicit_intelligence_promotion"],
        },
        {
            "subsystem_id": "cognition.intelligence",
            "display_name": "Cognition Intelligence",
            "lifecycle_state": "active",
            "domain_surfaces": ["frontdoor", "attention_pack", "event_decision_card", "views", "governance"],
            "status_entry_tools": [
                "world_intelligence_frontdoor_bundle",
                "world_intelligence_attention_pack",
                "world_intelligence_period_views_bundle",
                "world_intelligence_unified_search",
            ],
            "capability_entry_tools": [
                "preview_world_intelligence_feedback",
                "record_world_intelligence_feedback",
                "world_intelligence_batch_mark_read",
                "inspect_world_intelligence_feedback_receipts",
                "preview_world_intelligence_governance_actions",
                "execute_approved_world_intelligence_governance_actions",
                "inspect_world_intelligence_governance_action_receipts",
                "preview_world_intelligence_batch_actions",
                "execute_approved_world_intelligence_batch_actions",
                "inspect_world_intelligence_batch_action_receipts",
            ],
            "write_lanes": [
                "world_intelligence_feedback",
                "world_intelligence_mark_read",
                "world_intelligence_governance_actions",
                "world_intelligence_batch_actions",
            ],
            "risk_policy_ref": "control_plane_write_lane_inventory_v1#world_intelligence",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator"],
            "health_signals": ["event_count", "worker_backlog", "merge_health", "governance_candidate_count"],
            "non_goals": ["daily_brief_body", "writing_draft", "implicit_knowledge_promotion"],
        },
        {
            "subsystem_id": "cognition.knowledge",
            "display_name": "Cognition Knowledge",
            "lifecycle_state": "active",
            "domain_surfaces": ["frontdoor", "views", "context_pack", "governance"],
            "status_entry_tools": ["knowledge_frontdoor_bundle", "knowledge_views_bundle", "knowledge_governance_attention_pack"],
            "capability_entry_tools": [
                "knowledge_context_pack",
                "knowledge_object_decision_card",
                "knowledge_learning_pack",
                "record_knowledge_feedback",
                "preview_knowledge_governance_decisions",
                "execute_approved_knowledge_governance_decisions",
                "inspect_knowledge_governance_receipts",
                "preview_knowledge_merge_actions",
                "execute_approved_knowledge_merge_actions",
                "inspect_knowledge_merge_action_receipts",
                "preview_knowledge_dead_letter_actions",
                "execute_approved_knowledge_dead_letter_actions",
                "inspect_knowledge_dead_letter_action_receipts",
                "ckr_merge_health_check",
            ],
            "write_lanes": ["knowledge_feedback", "knowledge_governance", "knowledge_merge", "knowledge_dead_letter"],
            "risk_policy_ref": "control_plane_write_lane_inventory_v1#knowledge",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator"],
            "health_signals": ["processing_backlog", "search_availability", "wiki_health", "governance_distribution"],
            "non_goals": ["draft_text", "longform_article", "unreviewed_canonical_rewrite"],
        },
        {
            "subsystem_id": "cognition.creation",
            "display_name": "Cognition Creation",
            "lifecycle_state": "active",
            "domain_surfaces": ["content_workspace_v1"],
            "status_entry_tools": ["content_headline_candidates", "content_headline_draft_context"],
            "capability_entry_tools": [
                "content_headline_candidates",
                "content_headline_project_create",
                "content_headline_draft_context",
                "content_headline_draft_record",
            ],
            "write_lanes": ["content_headline_project_create", "content_headline_draft_record"],
            "risk_policy_ref": "control_plane_capability_policy_v1#content_workspace_v1",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator"],
            "health_signals": ["candidate_count", "project_status", "draft_version_count"],
            "non_goals": ["multi_account", "wechat_layout", "xhs_adaptation", "auto_publish"],
        },
        {
            "subsystem_id": "taskforge",
            "display_name": "TaskForge",
            "lifecycle_state": "active",
            "domain_surfaces": ["dashboard", "project_review", "inbox", "batch_apply"],
            "status_entry_tools": ["taskforge_dashboard", "taskforge_project_review", "taskforge_inbox"],
            "capability_entry_tools": ["preview_taskforge_inbox_batch_apply", "execute_approved_taskforge_inbox_batch_apply"],
            "write_lanes": ["taskforge_inbox_batch"],
            "risk_policy_ref": "control_plane_write_lane_inventory_v1#taskforge_inbox_batch",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator", "approval_inbox"],
            "health_signals": ["drift_alerts", "inbox_new_count", "project_control_health"],
            "non_goals": ["autonomous_unbounded_task_mutation"],
        },
        {
            "subsystem_id": "heart",
            "display_name": "Heart",
            "lifecycle_state": "active",
            "domain_surfaces": ["operator_gate", "heartbeat", "cadence"],
            "status_entry_tools": ["control_plane_operator_gate"],
            "capability_entry_tools": ["control_plane_operator_gate"],
            "write_lanes": [],
            "risk_policy_ref": "control_plane_capability_policy_v1#read_mostly",
            "operator_profiles": ["primary_operator", "hermes_operator", "workflow_operator", "approval_inbox"],
            "health_signals": ["overall_status", "health_status", "failed_tools"],
            "non_goals": ["business_state_machine", "direct_write_execution"],
        },
        {
            "subsystem_id": "spine",
            "display_name": "Spine",
            "lifecycle_state": "active",
            "domain_surfaces": ["ledger", "policy", "quota", "receipt", "recovery"],
            "status_entry_tools": ["control_plane_batch_governance", "control_plane_operator_actions", "inspect_parent_approval_ledger", "inspect_parent_execution_receipts"],
            "capability_entry_tools": ["request_parent_side_effect_approval", "cancel_parent_write_request", "control_plane_guided_workflow"],
            "write_lanes": ["parent_side_effects", "parent_kb_reconcile"],
            "risk_policy_ref": "control_plane_write_lifecycle_policy_v1",
            "operator_profiles": ["workflow_operator", "approval_inbox", "diagnostic_operator"],
            "health_signals": ["pending_approval_count", "active_lease_count", "recovery_queue_count"],
            "non_goals": ["arbitrary_sql", "arbitrary_shell", "implicit_write_operations"],
        },
    ]
    return {
        "contract_name": CONTROL_PLANE_SUBSYSTEM_REGISTRY_CONTRACT_NAME,
        "subsystems": subsystems,
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_action_catalog_contract() -> dict:
    """Return the stable action catalog schema contract."""
    capability_fields = [
        "capability_id",
        "subsystem_id",
        "domain",
        "tool_name",
        "contract_name",
        "contract_type",
        "risk_level",
        "requires_actor",
        "requires_reviewer",
        "requires_request_id",
        "requires_reason",
        "requires_preview",
        "produces_receipt",
        "receipt_tool",
        "recovery_tool",
        "default_catalog_allowed",
        "workflow_catalog_allowed",
        "session_bundle_recommendable",
        "discovery_state",
    ]
    return {
        "contract_name": CONTROL_PLANE_ACTION_CATALOG_CONTRACT_NAME,
        "capability_fields": capability_fields,
        "capability_gate_fields": [
            "tool_name",
            "subsystem_id",
            "contract_type",
            "risk_level",
            "current_profile_allowed",
            "gate_state",
            "gate_reason",
            "required_inputs",
            "required_identity_fields",
            "approval_tool",
            "execute_tool",
            "receipt_tool",
            "recovery_tool",
            "next_allowed_step",
        ],
        "safe_action_policy": {
            "allowed_kinds": ["read", "preview", "inspect_receipt", "recovery_inspect", "request_approval"],
            "forbidden_prefixes": ["execute_approved_", "execute_", "publish_", "upsert_", "record_"],
            "l1_l2_execute_recommendable": False,
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_session_start_contract() -> dict:
    """Return the stable session-start bundle schema contract."""
    return {
        "contract_name": CONTROL_PLANE_SESSION_START_BUNDLE_CONTRACT_NAME,
        "required_sections": [
            "session_bootstrap",
            "subsystem_inventory",
            "action_catalog_summary",
            "profile_permission_summary",
            "operator_gate_summary",
            "capability_gate_summary",
            "gate_summary_by_state",
            "blocked_write_capabilities",
            "next_required_approvals",
            "identity_required_capabilities",
            "safe_preview_capabilities",
            "next_safe_actions",
            "pending_approvals_entrypoints",
            "recent_receipts_entrypoints",
            "recovery_candidates_entrypoints",
        ],
        "risk_boundary": {
            "read_tools": "L0/read_only",
            "preview_tools": "L0/preview_only",
            "write_tools": "discoverable_but_not_recommendable",
            "execute_requires": ["profile_allowed", "policy_allowed", "audit_fields", "preview_or_approval", "receipt"],
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def resolve_control_plane_lane_execute_tool(lane: str) -> str:
    """Resolve the execute tool for one bounded write lane."""
    normalized_lane = str(lane or "").strip()
    for spec in list(build_control_plane_write_lane_inventory().get("lanes", []) or []):
        if str(spec.get("lane", "") or "").strip() == normalized_lane:
            return str(spec.get("execute_tool", "") or "").strip()
    return ""


def build_control_plane_capability_profile_registry(
    *,
    profile_specs: list[dict],
    default_profile: str,
) -> dict:
    """返回 capability profile registry 的 authoritative contract。"""
    normalized_specs = []
    for spec in list(profile_specs or []):
        normalized_specs.append(
            {
                "profile_name": str(spec.get("profile_name", "") or "").strip(),
                "label": str(spec.get("label", "") or "").strip(),
                "purpose": str(spec.get("purpose", "") or "").strip(),
                "tool_names": list(spec.get("tool_names", []) or []),
                "tool_count": int(spec.get("tool_count", len(spec.get("tool_names", []) or [])) or 0),
                "access_mode": str(spec.get("access_mode", "") or "").strip(),
            }
        )
    return {
        "contract_name": CONTROL_PLANE_CAPABILITY_PROFILE_REGISTRY_CONTRACT_NAME,
        "default_profile": str(default_profile or "").strip(),
        "profiles": normalized_specs,
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_cockpit_registry(
    *,
    cockpit_specs: list[dict],
    default_cockpit: str,
) -> dict:
    """返回多驾驶舱 registry 的 authoritative contract。"""
    normalized_specs = []
    for spec in list(cockpit_specs or []):
        normalized_specs.append(
            {
                "cockpit_name": str(spec.get("cockpit_name", "") or "").strip(),
                "label": str(spec.get("label", "") or "").strip(),
                "transport": str(spec.get("transport", "") or "").strip(),
                "default_capability_profile": str(spec.get("default_capability_profile", "") or "").strip(),
                "recommended_gate_profile": str(spec.get("recommended_gate_profile", "") or "").strip(),
                "entry_tools": list(spec.get("entry_tools", []) or []),
                "workflow_tools": list(spec.get("workflow_tools", []) or []),
                "purpose": str(spec.get("purpose", "") or "").strip(),
            }
        )
    return {
        "contract_name": CONTROL_PLANE_COCKPIT_REGISTRY_CONTRACT_NAME,
        "default_cockpit": str(default_cockpit or "").strip(),
        "cockpits": normalized_specs,
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_session_bootstrap(
    *,
    principal_id: str,
    cockpit_name: str,
    capability_profile: str,
    session_id: str,
    tool_names: list[str],
    transport: str,
    operator_surface: dict | None = None,
) -> dict:
    """返回当前驾驶舱 session 的 authoritative bootstrap payload。"""
    normalized_principal_id = str(principal_id or "").strip() or "local-operator"
    normalized_cockpit_name = str(cockpit_name or CONTROL_PLANE_DEFAULT_COCKPIT_NAME).strip()
    normalized_capability_profile = str(capability_profile or CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE).strip()
    normalized_session_id = str(session_id or "").strip() or f"{normalized_cockpit_name}:{normalized_principal_id}"
    return {
        "contract_name": CONTROL_PLANE_SESSION_BOOTSTRAP_CONTRACT_NAME,
        "principal": {
            "principal_id": normalized_principal_id,
            "principal_type": "operator",
            "capability_profile": normalized_capability_profile,
        },
        "session": {
            "session_id": normalized_session_id,
            "cockpit_name": normalized_cockpit_name,
            "transport": str(transport or "").strip(),
        },
        "tool_names": list(tool_names or []),
        "tool_count": len(list(tool_names or [])),
        "operator_surface": dict(operator_surface or {}),
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_capability_policy(
    *,
    primary_consumption_surface: str,
    risk_levels: list[str],
    risk_tiers: list[str] | None = None,
    tool_count: int,
) -> dict:
    """返回控制平面 capability policy 的 authoritative contract。"""
    return {
        "contract_name": CONTROL_PLANE_CAPABILITY_POLICY_CONTRACT_NAME,
        "primary_consumption_surface": str(primary_consumption_surface or "").strip(),
        "default_access": CONTROL_PLANE_DEFAULT_ACCESS,
        "boundary_mode": CONTROL_PLANE_BOUNDARY_MODE,
        "controlled_execution_tools": list(CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS),
        "forbidden_capabilities": list(CONTROL_PLANE_FORBIDDEN_CAPABILITIES),
        "risk_levels": list(risk_levels or []),
        "risk_tiers": list(risk_tiers or []),
        "tool_count": int(tool_count or 0),
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def _optional_operator_context(payload: dict) -> dict:
    operator_context = dict(payload.get("operator_context", {}) or {})
    return {"operator_context": operator_context} if operator_context else {}


def _build_generic_request_from_payload(
    payload: dict,
    *,
    lane: str,
    requested_field: str,
    state_snapshot_field: str | None = None,
    commit_state_field: str | None = None,
    extension_fields: tuple[str, ...] = (),
) -> ApprovalRequest:
    extensions = {
        field: payload.get(field)
        for field in extension_fields
        if field in payload and payload.get(field) is not None
    }
    return build_approval_request(
        contract_name=str(payload.get("contract_name", "") or "").strip(),
        lane=str(payload.get("lane", "") or lane).strip(),
        parent_run_id=str(payload.get("parent_run_id", "") or "").strip(),
        requested_items=list(payload.get(requested_field, []) or []),
        requested_budget=dict(payload.get("requested_budget", {}) or {}),
        observed_budget=dict(payload.get("observed_budget", {}) or {}),
        state_snapshot=(
            dict(payload.get(state_snapshot_field, {}) or {})
            if state_snapshot_field is not None
            else {}
        ),
        commit_state=(
            dict(payload.get(commit_state_field, {}) or {})
            if commit_state_field is not None
            else {}
        ),
        request_id=str(payload.get("request_id", "") or "").strip(),
        operator_context=dict(payload.get("operator_context", {}) or {}) or None,
        extensions=extensions or None,
        shared_consumers=list(payload.get("shared_consumers", DEFAULT_SHARED_CONSUMERS) or DEFAULT_SHARED_CONSUMERS),
    )


def _build_generic_verdict_from_payload(
    payload: dict,
    *,
    requested_field: str,
    approved_field: str,
    extension_fields: tuple[str, ...] = (),
) -> ApprovalVerdict:
    generic_verdict: ApprovalVerdict = {
        "contract_name": str(payload.get("contract_name", "") or "").strip(),
        "lane": str(payload.get("lane", "") or "").strip(),
        "request_id": str(payload.get("request_id", "") or "").strip(),
        "parent_run_id": str(payload.get("parent_run_id", "") or "").strip(),
        "requested_items": list(payload.get(requested_field, []) or []),
        "approved_items": list(payload.get(approved_field, []) or []),
        "verdict": str(payload.get("verdict", "") or "").strip(),
        "reason_codes": list(payload.get("reason_codes", []) or []),
        "reviewed_at": str(payload.get("reviewed_at", "") or "").strip(),
        "shared_consumers": list(payload.get("shared_consumers", DEFAULT_SHARED_CONSUMERS) or DEFAULT_SHARED_CONSUMERS),
    }
    controller_verdict = str(payload.get("controller_verdict", "") or "").strip()
    if controller_verdict:
        generic_verdict["controller_verdict"] = controller_verdict
    operator_context = dict(payload.get("operator_context", {}) or {})
    if operator_context:
        generic_verdict["operator_context"] = operator_context
    extensions = {
        field: payload.get(field)
        for field in extension_fields
        if field in payload and payload.get(field) is not None
    }
    if extensions:
        generic_verdict["extensions"] = extensions
    return generic_verdict


def build_control_plane_quota_registry() -> dict:
    """返回控制平面稳定预算边界。

    这里显式落盘当前 control-plane surface 上真实暴露的 bounded execution 工具预算与约束。
    """
    return {
        "contract_name": CONTROL_PLANE_QUOTA_REGISTRY_CONTRACT_NAME,
        "bounded_execution": {
            "preview_topic_research": {
                "execution_mode": "bounded_research_preview",
                "risk_level": "L0",
                "default_window_days": 30,
                "supported_locales": ["cn", "en", "dual"],
                "supported_depths": ["standard", "deep"],
                "writes_fact_store": False,
            },
            "upsert_topic_watchlist": {
                "execution_mode": "bounded_registry_upsert",
                "lane": "topic_watchlist_upsert",
                "risk_level": "L1",
                "approval_mode": "explicit_intent_or_preview",
                "actor_required": True,
                "request_id_required": True,
                "reason_required": True,
                "default_watchlist_set": "default",
                "supported_locales": ["cn", "en", "dual"],
                "requires_topic": True,
                "writes_fact_store": True,
            },
            "execute_topic_research": {
                "execution_mode": "bounded_research_execute",
                "lane": "topic_research_execute",
                "risk_level": "L1",
                "approval_mode": "preview_then_execute",
                "actor_required": True,
                "request_id_required": True,
                "reason_required": True,
                "preview_required": True,
                "default_window_days": 30,
                "supported_locales": ["cn", "en", "dual"],
                "supported_depths": ["standard", "deep"],
                "writes_fact_store": True,
                "stages_kb_candidates": True,
            },
            "preview_monthly_topic_landscape": {
                "execution_mode": "bounded_research_preview",
                "risk_level": "L0",
                "default_window_days": 30,
                "watchlist_required": True,
                "writes_fact_store": False,
            },
            "execute_monthly_topic_landscape": {
                "execution_mode": "bounded_research_execute",
                "lane": "monthly_topic_landscape_execute",
                "risk_level": "L1",
                "approval_mode": "preview_then_execute",
                "actor_required": True,
                "request_id_required": True,
                "reason_required": True,
                "preview_required": True,
                "default_window_days": 30,
                "watchlist_required": True,
                "writes_fact_store": True,
                "stages_kb_candidates": True,
            },
            "publish_topic_research_report": {
                "execution_mode": "bounded_message_publish",
                "lane": "topic_research_publish",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "actor_required": True,
                "reviewed_by_required": True,
                "request_id_required": True,
                "reason_required": True,
                "approval_required": True,
                "requires_run_id": True,
                "external_publish": True,
                "telegram_required": True,
                "writes_fact_store": False,
            },
            "record_world_intelligence_feedback": {
                "execution_mode": "append_only_feedback",
                "lane": "world_intelligence_feedback",
                "risk_level": "L1",
                "approval_mode": "append_only",
                "approval_required": False,
                "preview_required": False,
                "request_id_required": True,
                "reviewed_by_required": False,
                "reason_required": True,
                "receipt_required": True,
            },
            "record_hotlist_candidate": {
                "execution_mode": "append_only_candidate_record",
                "lane": "hotlist_candidate",
                "risk_level": "L1",
                "approval_mode": "explicit_confirmation",
                "approval_required": False,
                "required_confirmation": True,
                "request_id_required": True,
                "actor_required": True,
                "reason_required": True,
                "receipt_required": True,
                "forbidden_actions": ["publish", "persist_ckr", "write_article", "execute_governance"],
            },
            "world_intelligence_batch_mark_read": {
                "execution_mode": "batch_mark_read_only",
                "lane": "world_intelligence_mark_read",
                "risk_level": "L1",
                "approval_mode": "explicit_confirmation",
                "approval_required": False,
                "required_confirmation": True,
                "request_id_required": True,
                "actor_required": True,
                "reason_required": True,
                "receipt_required": True,
                "max_event_ids": 20,
                "non_goals": ["governance_action", "merge", "relink", "suppress"],
            },
            "mark_test_artifact": {
                "execution_mode": "append_only_audit_marker",
                "lane": "audit_test_artifact",
                "risk_level": "L1",
                "approval_mode": "append_only",
                "approval_required": False,
                "required_confirmation": True,
                "request_id_required": True,
                "actor_required": True,
                "reason_required": True,
                "receipt_required": True,
                "target_type_allowlist": [
                    "hotlist_candidate",
                    "hotlist_intake_receipt",
                    "world_intelligence_receipt",
                    "knowledge_receipt",
                    "content_workspace_receipt",
                    "topic_research_run",
                    "approval_ledger_entry",
                ],
                "non_goals": ["delete_data", "rollback_state", "mutate_business_object", "hide_audit_log"],
            },
            "execute_approved_world_intelligence_governance_actions": {
                "execution_mode": "bounded_write",
                "lane": "world_intelligence_governance_actions",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_required": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_world_intelligence_batch_actions": {
                "execution_mode": "bounded_write",
                "lane": "world_intelligence_batch_actions",
                "risk_level": "L1",
                "approval_mode": "explicit_confirmation",
                "approval_required": False,
                "required_confirmation": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_knowledge_governance_decisions": {
                "execution_mode": "bounded_write",
                "lane": "knowledge_governance",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_required": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_knowledge_merge_actions": {
                "execution_mode": "bounded_write",
                "lane": "knowledge_merge",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "approval_required": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_knowledge_dead_letter_actions": {
                "execution_mode": "bounded_write",
                "lane": "knowledge_dead_letter",
                "risk_level": "L1",
                "approval_mode": "explicit_approval",
                "approval_required": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_hotlist_intake": {
                "execution_mode": "bounded_write",
                "lane": "hotlist_intake",
                "risk_level": "L1",
                "approval_mode": "explicit_approval",
                "approval_required": True,
                "preview_required": True,
                "request_id_required": True,
                "reviewed_by_required": True,
                "reason_required": True,
                "receipt_required": True,
            },
            "execute_approved_parent_side_effects": {
                "execution_mode": "bounded_write",
                "lane": "parent_side_effects",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "requires_parent_run_id": True,
                "approval_required": True,
                "lease_required": True,
                "allowed_side_effects": list(CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES),
                "requires_prefix_chain": True,
            },
            "execute_approved_parent_kb_reconcile": {
                "execution_mode": "bounded_write",
                "lane": "parent_kb_reconcile",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "requires_parent_run_id": True,
                "approval_required": True,
                "lease_required": True,
                "allowed_operations": list(CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS),
                "requires_archive_receipt": True,
            },
            "execute_approved_taskforge_inbox_batch_apply": {
                "execution_mode": "bounded_write",
                "lane": "taskforge_inbox_batch",
                "risk_level": "L2",
                "approval_mode": "explicit_approval",
                "requires_parent_run_id": True,
                "approval_required": True,
                "lease_required": True,
                "allowed_operations": list(CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS),
                "requires_preview_summary": True,
            }
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_parent_side_effect_approval_request(
    *,
    parent_run_id: str,
    requested_side_effects: list[str],
    readiness_snapshot: dict,
    requested_budget: dict,
    observed_budget: dict,
    commit_state: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent side-effect 审批请求的 authoritative contract。"""
    request = build_approval_request(
        contract_name=CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
        lane="parent_side_effects",
        parent_run_id=parent_run_id,
        requested_items=requested_side_effects,
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        state_snapshot=readiness_snapshot,
        commit_state=commit_state,
        request_id=request_id,
        operator_context=operator_context,
    )
    return {
        "contract_name": request["contract_name"],
        "lane": request["lane"],
        "request_id": request["request_id"],
        "parent_run_id": request["parent_run_id"],
        "requested_side_effects": list(request["requested_items"]),
        "readiness_snapshot": dict(request["state_snapshot"]),
        "requested_budget": dict(request["requested_budget"]),
        "observed_budget": dict(request["observed_budget"]),
        "commit_state": dict(request["commit_state"]),
        **_optional_operator_context(request),
        "shared_consumers": list(request["shared_consumers"]),
    }


def build_control_plane_parent_side_effect_approval_verdict(
    *,
    approval_request: dict,
    verdict: str,
    reason_codes: list[str],
    approved_side_effects: list[str],
    controller_verdict: str,
    reviewed_at: str,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent side-effect 审批结论的 authoritative contract。"""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="parent_side_effects",
        requested_field="requested_side_effects",
        state_snapshot_field="readiness_snapshot",
        commit_state_field="commit_state",
    )
    approval_verdict = record_verdict(
        contract_name=CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
        request=generic_request,
        verdict=verdict,
        reason_codes=reason_codes,
        approved_items=approved_side_effects,
        reviewed_at=reviewed_at,
        request_id=request_id,
        controller_verdict=controller_verdict,
        operator_context=operator_context,
    )
    return {
        "contract_name": approval_verdict["contract_name"],
        "lane": approval_verdict["lane"],
        "request_id": approval_verdict["request_id"],
        "parent_run_id": approval_verdict["parent_run_id"],
        "requested_side_effects": list(approval_verdict["requested_items"]),
        "approved_side_effects": list(approval_verdict["approved_items"]),
        "verdict": approval_verdict["verdict"],
        "reason_codes": list(approval_verdict["reason_codes"]),
        "controller_verdict": str(approval_verdict.get("controller_verdict", "") or ""),
        "reviewed_at": approval_verdict["reviewed_at"],
        **_optional_operator_context(approval_verdict),
        "shared_consumers": list(approval_verdict["shared_consumers"]),
    }


def build_control_plane_parent_side_effect_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    lease_id: str,
    lease_status: str,
    issued_at: str,
    expires_at: str,
    remaining_budget: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent side-effect 执行租约的 authoritative contract。"""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="parent_side_effects",
        requested_field="requested_side_effects",
        state_snapshot_field="readiness_snapshot",
        commit_state_field="commit_state",
    )
    generic_verdict = _build_generic_verdict_from_payload(
        approval_verdict,
        requested_field="requested_side_effects",
        approved_field="approved_side_effects",
    )
    lease = acquire_lease(
        contract_name=CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
        request=generic_request,
        verdict=generic_verdict,
        lease_id=lease_id,
        lease_status=lease_status,
        issued_at=issued_at,
        expires_at=expires_at,
        remaining_budget=remaining_budget,
        request_id=request_id,
        operator_context=operator_context,
    )
    return {
        "contract_name": lease["contract_name"],
        "lane": lease["lane"],
        "request_id": lease["request_id"],
        "lease_id": lease["lease_id"],
        "lease_status": lease["lease_status"],
        "parent_run_id": lease["parent_run_id"],
        "requested_side_effects": list(lease["requested_items"]),
        "approved_side_effects": list(lease["approved_items"]),
        "issued_at": lease["issued_at"],
        "expires_at": lease["expires_at"],
        "remaining_budget": dict(lease["remaining_budget"]),
        **_optional_operator_context(lease),
        "shared_consumers": list(lease["shared_consumers"]),
    }


def build_control_plane_parent_kb_reconcile_preview(
    *,
    parent_run_id: str,
    commit_state: dict,
    receipt_summary: dict,
    readiness: dict,
    operator_context: dict | None = None,
) -> dict:
    """返回 parent KB reconcile preview 的 authoritative contract。"""
    return {
        "contract_name": CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME,
        "lane": "parent_kb_reconcile",
        "parent_run_id": str(parent_run_id or "").strip(),
        "requested_operations": list(CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS),
        "commit_state": dict(commit_state or {}),
        "receipt_summary": dict(receipt_summary or {}),
        "readiness": dict(readiness or {}),
        **({"operator_context": dict(operator_context or {})} if operator_context else {}),
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def build_control_plane_parent_kb_reconcile_approval_request(
    *,
    preview: dict,
    requested_budget: dict,
    observed_budget: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent KB reconcile 审批请求 contract。"""
    request = build_approval_request(
        contract_name=CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME,
        lane="parent_kb_reconcile",
        parent_run_id=str(preview.get("parent_run_id", "") or "").strip(),
        requested_items=list(preview.get("requested_operations", []) or []),
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        state_snapshot=dict(preview.get("readiness", {}) or {}),
        commit_state=dict(preview.get("commit_state", {}) or {}),
        request_id=request_id,
        operator_context=(operator_context or preview.get("operator_context")),
        extensions={
            "receipt_summary": dict(preview.get("receipt_summary", {}) or {}),
        },
    )
    return {
        "contract_name": request["contract_name"],
        "lane": request["lane"],
        "request_id": request["request_id"],
        "parent_run_id": request["parent_run_id"],
        "requested_operations": list(request["requested_items"]),
        "commit_state": dict(request["commit_state"]),
        "receipt_summary": dict(request.get("extensions", {}).get("receipt_summary", {}) or {}),
        "readiness": dict(request["state_snapshot"]),
        "requested_budget": dict(request["requested_budget"]),
        "observed_budget": dict(request["observed_budget"]),
        **_optional_operator_context(request),
        "shared_consumers": list(request["shared_consumers"]),
    }


def build_control_plane_parent_kb_reconcile_approval_verdict(
    *,
    approval_request: dict,
    verdict: str,
    reason_codes: list[str],
    approved_operations: list[str],
    reviewed_at: str,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent KB reconcile 审批结论 contract。"""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="parent_kb_reconcile",
        requested_field="requested_operations",
        state_snapshot_field="readiness",
        commit_state_field="commit_state",
        extension_fields=("receipt_summary",),
    )
    approval_verdict = record_verdict(
        contract_name=CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME,
        request=generic_request,
        verdict=verdict,
        reason_codes=reason_codes,
        approved_items=approved_operations,
        reviewed_at=reviewed_at,
        request_id=request_id,
        operator_context=operator_context,
        extensions={
            "receipt_summary": approval_request.get("receipt_summary", {}),
        },
    )
    return {
        "contract_name": approval_verdict["contract_name"],
        "lane": approval_verdict["lane"],
        "request_id": approval_verdict["request_id"],
        "parent_run_id": approval_verdict["parent_run_id"],
        "requested_operations": list(approval_verdict["requested_items"]),
        "approved_operations": list(approval_verdict["approved_items"]),
        "verdict": approval_verdict["verdict"],
        "reason_codes": list(approval_verdict["reason_codes"]),
        "reviewed_at": approval_verdict["reviewed_at"],
        **_optional_operator_context(approval_verdict),
        "shared_consumers": list(approval_verdict["shared_consumers"]),
    }


def build_control_plane_parent_kb_reconcile_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    lease_id: str,
    lease_status: str,
    issued_at: str,
    expires_at: str,
    remaining_budget: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """返回 parent KB reconcile 执行租约 contract。"""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="parent_kb_reconcile",
        requested_field="requested_operations",
        state_snapshot_field="readiness",
        commit_state_field="commit_state",
        extension_fields=("receipt_summary",),
    )
    generic_verdict = _build_generic_verdict_from_payload(
        approval_verdict,
        requested_field="requested_operations",
        approved_field="approved_operations",
    )
    lease = acquire_lease(
        contract_name=CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME,
        request=generic_request,
        verdict=generic_verdict,
        lease_id=lease_id,
        lease_status=lease_status,
        issued_at=issued_at,
        expires_at=expires_at,
        remaining_budget=remaining_budget,
        request_id=request_id,
        operator_context=operator_context,
        extensions={
            "receipt_summary": approval_request.get("receipt_summary", {}),
        },
    )
    return {
        "contract_name": lease["contract_name"],
        "lane": lease["lane"],
        "request_id": lease["request_id"],
        "lease_id": lease["lease_id"],
        "lease_status": lease["lease_status"],
        "parent_run_id": lease["parent_run_id"],
        "requested_operations": list(lease["requested_items"]),
        "approved_operations": list(lease["approved_items"]),
        "issued_at": lease["issued_at"],
        "expires_at": lease["expires_at"],
        "remaining_budget": dict(lease["remaining_budget"]),
        **_optional_operator_context(lease),
        "shared_consumers": list(lease["shared_consumers"]),
    }


def build_control_plane_taskforge_inbox_batch_approval_request(
    *,
    preview: dict,
    requested_budget: dict,
    observed_budget: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """Return the approval request contract for TaskForge inbox batch apply."""
    request = build_approval_request(
        contract_name=CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME,
        lane="taskforge_inbox_batch",
        parent_run_id=str(preview.get("run_id", "") or "").strip(),
        requested_items=list(preview.get("requested_operations", []) or CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS),
        requested_budget=requested_budget,
        observed_budget=observed_budget,
        state_snapshot=dict(preview.get("selection_window", {}) or {}),
        request_id=request_id,
        operator_context=(operator_context or preview.get("operator_context")),
        extensions={
            "preview_summary": dict(preview.get("summary", {}) or {}),
            "preview_run_id": str(preview.get("run_id", "") or "").strip(),
        },
    )
    return {
        "contract_name": request["contract_name"],
        "lane": request["lane"],
        "request_id": request["request_id"],
        "parent_run_id": request["parent_run_id"],
        "preview_run_id": str(request.get("extensions", {}).get("preview_run_id", "") or ""),
        "requested_operations": list(request["requested_items"]),
        "selection_window": dict(request["state_snapshot"]),
        "preview_summary": dict(request.get("extensions", {}).get("preview_summary", {}) or {}),
        "requested_budget": dict(request["requested_budget"]),
        "observed_budget": dict(request["observed_budget"]),
        **_optional_operator_context(request),
        "shared_consumers": list(request["shared_consumers"]),
    }


def build_control_plane_taskforge_inbox_batch_approval_verdict(
    *,
    approval_request: dict,
    verdict: str,
    reason_codes: list[str],
    approved_operations: list[str],
    reviewed_at: str,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """Return the approval verdict contract for TaskForge inbox batch apply."""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="taskforge_inbox_batch",
        requested_field="requested_operations",
        state_snapshot_field="selection_window",
        extension_fields=("preview_summary", "preview_run_id"),
    )
    approval_verdict = record_verdict(
        contract_name=CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME,
        request=generic_request,
        verdict=verdict,
        reason_codes=reason_codes,
        approved_items=approved_operations,
        reviewed_at=reviewed_at,
        request_id=request_id,
        operator_context=operator_context,
        extensions={
            "preview_summary": approval_request.get("preview_summary", {}),
            "preview_run_id": approval_request.get("preview_run_id", approval_request.get("parent_run_id", "")),
        },
    )
    return {
        "contract_name": approval_verdict["contract_name"],
        "lane": approval_verdict["lane"],
        "request_id": approval_verdict["request_id"],
        "parent_run_id": approval_verdict["parent_run_id"],
        "preview_run_id": str(approval_verdict.get("extensions", {}).get("preview_run_id", "") or ""),
        "requested_operations": list(approval_verdict["requested_items"]),
        "approved_operations": list(approval_verdict["approved_items"]),
        "selection_window": dict(approval_request.get("selection_window", {}) or {}),
        "preview_summary": dict(approval_verdict.get("extensions", {}).get("preview_summary", {}) or {}),
        "verdict": approval_verdict["verdict"],
        "reason_codes": list(approval_verdict["reason_codes"]),
        "reviewed_at": approval_verdict["reviewed_at"],
        **_optional_operator_context(approval_verdict),
        "shared_consumers": list(approval_verdict["shared_consumers"]),
    }


def build_control_plane_taskforge_inbox_batch_execution_lease(
    *,
    approval_request: dict,
    approval_verdict: dict,
    lease_id: str,
    lease_status: str,
    issued_at: str,
    expires_at: str,
    remaining_budget: dict,
    request_id: str = "",
    operator_context: dict | None = None,
) -> dict:
    """Return the execution lease contract for TaskForge inbox batch apply."""
    generic_request = _build_generic_request_from_payload(
        approval_request,
        lane="taskforge_inbox_batch",
        requested_field="requested_operations",
        state_snapshot_field="selection_window",
        extension_fields=("preview_summary", "preview_run_id"),
    )
    generic_verdict = _build_generic_verdict_from_payload(
        approval_verdict,
        requested_field="requested_operations",
        approved_field="approved_operations",
        extension_fields=("preview_summary", "preview_run_id"),
    )
    lease = acquire_lease(
        contract_name=CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME,
        request=generic_request,
        verdict=generic_verdict,
        lease_id=lease_id,
        lease_status=lease_status,
        issued_at=issued_at,
        expires_at=expires_at,
        remaining_budget=remaining_budget,
        request_id=request_id,
        operator_context=operator_context,
        extensions={
            "preview_run_id": approval_request.get("preview_run_id", approval_request.get("parent_run_id", "")),
        },
    )
    return {
        "contract_name": lease["contract_name"],
        "lane": lease["lane"],
        "request_id": lease["request_id"],
        "lease_id": lease["lease_id"],
        "lease_status": lease["lease_status"],
        "parent_run_id": lease["parent_run_id"],
        "preview_run_id": str(lease.get("extensions", {}).get("preview_run_id", "") or ""),
        "requested_operations": list(lease["requested_items"]),
        "approved_operations": list(lease["approved_items"]),
        "selection_window": dict(
            approval_verdict.get("selection_window", {}) or approval_request.get("selection_window", {}) or {}
        ),
        "issued_at": lease["issued_at"],
        "expires_at": lease["expires_at"],
        "remaining_budget": dict(lease["remaining_budget"]),
        **_optional_operator_context(lease),
        "shared_consumers": list(lease["shared_consumers"]),
    }


def build_control_plane_write_execution_receipt(
    *,
    lane: str,
    parent_run_id: str,
    execution_tool: str,
    request_id: str,
    lease_id: str,
    execution_id: str,
    execution_status: str,
    applied_operations: list[str],
    blocked_operations: list[str],
    result_summary: dict,
    operator_context: dict | None = None,
) -> dict:
    """返回 approval-gated bounded write execution receipt。"""
    receipt = record_receipt(
        contract_name=CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME,
        lane=lane,
        parent_run_id=parent_run_id,
        execution_tool=execution_tool,
        request_id=request_id,
        lease_id=lease_id,
        execution_id=execution_id,
        execution_status=execution_status,
        applied_operations=applied_operations,
        blocked_operations=blocked_operations,
        result_summary=result_summary,
        operator_context=operator_context,
    )
    return {
        "contract_name": receipt["contract_name"],
        "lane": receipt["lane"],
        "parent_run_id": receipt["parent_run_id"],
        "execution_tool": receipt["execution_tool"],
        "request_id": receipt["request_id"],
        "lease_id": receipt["lease_id"],
        "execution_id": receipt["execution_id"],
        "execution_status": receipt["execution_status"],
        "applied_operations": list(receipt["applied_operations"]),
        "blocked_operations": list(receipt["blocked_operations"]),
        "result_summary": dict(receipt["result_summary"]),
        **_optional_operator_context(receipt),
        "shared_consumers": list(receipt["shared_consumers"]),
    }


__all__ = [
    "ApprovalRequest",
    "ApprovalVerdict",
    "CONTROL_PLANE_BOUNDARY_MODE",
    "CONTROL_PLANE_CAPABILITY_POLICY_CONTRACT_NAME",
    "CONTROL_PLANE_CAPABILITY_PROFILE_REGISTRY_CONTRACT_NAME",
    "CONTROL_PLANE_COCKPIT_REGISTRY_CONTRACT_NAME",
    "CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS",
    "CONTROL_PLANE_DEFAULT_CAPABILITY_PROFILE",
    "CONTROL_PLANE_DEFAULT_COCKPIT_NAME",
    "CONTROL_PLANE_DEFAULT_ACCESS",
    "CONTROL_PLANE_FORBIDDEN_CAPABILITIES",
    "CONTROL_PLANE_GOVERNANCE_PLAYBOOKS_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_REQUEST_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_KB_RECONCILE_APPROVAL_VERDICT_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_KB_RECONCILE_EXECUTION_LEASE_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS",
    "CONTROL_PLANE_PARENT_KB_RECONCILE_PREVIEW_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME",
    "CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES",
    "CONTROL_PLANE_QUOTA_REGISTRY_CONTRACT_NAME",
    "CONTROL_PLANE_SESSION_BOOTSTRAP_CONTRACT_NAME",
    "CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_REQUEST_CONTRACT_NAME",
    "CONTROL_PLANE_TASKFORGE_INBOX_BATCH_APPROVAL_VERDICT_CONTRACT_NAME",
    "CONTROL_PLANE_TASKFORGE_INBOX_BATCH_EXECUTION_LEASE_CONTRACT_NAME",
    "CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS",
    "CONTROL_PLANE_WRITE_LANE_INVENTORY_CONTRACT_NAME",
    "CONTROL_PLANE_WRITE_LIFECYCLE_EVENT_TYPES",
    "CONTROL_PLANE_WRITE_LIFECYCLE_POLICY_CONTRACT_NAME",
    "CONTROL_PLANE_WRITE_LIFECYCLE_RECOVERY_STATUSES",
    "CONTROL_PLANE_WRITE_EXECUTION_RECEIPT_CONTRACT_NAME",
    "CONTROL_PLANE_WRITE_LANES",
    "build_control_plane_capability_policy",
    "build_control_plane_capability_profile_registry",
    "build_control_plane_cockpit_registry",
    "build_control_plane_governance_playbooks",
    "build_control_plane_parent_kb_reconcile_approval_request",
    "build_control_plane_parent_kb_reconcile_approval_verdict",
    "build_control_plane_parent_kb_reconcile_execution_lease",
    "build_control_plane_parent_kb_reconcile_preview",
    "build_control_plane_parent_side_effect_approval_request",
    "build_control_plane_parent_side_effect_approval_verdict",
    "build_control_plane_parent_side_effect_execution_lease",
    "build_control_plane_quota_registry",
    "build_control_plane_session_bootstrap",
    "build_control_plane_taskforge_inbox_batch_approval_request",
    "build_control_plane_taskforge_inbox_batch_approval_verdict",
    "build_control_plane_taskforge_inbox_batch_execution_lease",
    "build_control_plane_write_lane_inventory",
    "build_control_plane_write_execution_receipt",
    "build_control_plane_write_lifecycle_policy",
    "ExecutionLease",
    "ExecutionReceipt",
    "LifecycleEvent",
    "resolve_control_plane_lane_execute_tool",
]
