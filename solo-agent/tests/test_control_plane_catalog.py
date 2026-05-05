"""控制平面 catalog 元数据测试。"""

import json

from services.app.knowledge.consumption import _build_object_safe_actions
from services.app.world_intelligence_consumption import build_world_intel_event_suggested_actions
from solo_agent.control_plane import catalog as catalog_module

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


def test_build_tool_catalog_returns_counts_and_risk_levels():
    result = catalog_module.build_tool_catalog()
    expected_controlled_execution_tools = (
        catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"]
    )
    expected_category_counts: dict[str, int] = {}
    for spec in catalog_module.CONTROL_PLANE_TOOL_SPECS:
        category = str(spec.get("category") or "")
        expected_category_counts[category] = expected_category_counts.get(category, 0) + 1

    assert result["status"] == "ok"
    assert result["server_name"] == catalog_module.CONTROL_PLANE_SERVER_NAME
    assert result["tool_count"] == len(result["tools"])
    assert result["category_counts"] == expected_category_counts
    assert result["risk_levels"] == sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS})
    assert result["risk_tiers"] == sorted(
        {
            str(t.get("risk_level") or "")
            for t in catalog_module.CONTROL_PLANE_TOOL_SPECS
            if str(t.get("risk_level") or "")
        }
    )
    assert "recent_traces" in {tool["name"] for tool in result["tools"]}
    assert "control_plane_operator_gate" in {tool["name"] for tool in result["tools"]}
    assert "wealthpulse_review" in {tool["name"] for tool in result["tools"]}
    assert "lifelog_review_hub_bundle" in {tool["name"] for tool in result["tools"]}
    assert "netweave_operator_review_bundle" in {tool["name"] for tool in result["tools"]}
    assert "hotlist_status_bundle" in {tool["name"] for tool in result["tools"]}
    assert "hotlist_radar_pack" in {tool["name"] for tool in result["tools"]}
    assert "preview_hotlist_intake" in {tool["name"] for tool in result["tools"]}
    assert "execute_approved_hotlist_intake" in {tool["name"] for tool in result["tools"]}
    assert "inspect_hotlist_intake_receipts" in {tool["name"] for tool in result["tools"]}
    assert "world_intelligence_frontdoor_bundle" in {tool["name"] for tool in result["tools"]}
    assert "world_intelligence_maintenance_candidates_bundle" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_frontdoor_bundle" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_maintenance_candidates_bundle" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_context_pack" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_object_decision_card" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_learning_pack" in {tool["name"] for tool in result["tools"]}
    assert "knowledge_governance_attention_pack" in {tool["name"] for tool in result["tools"]}
    assert "record_knowledge_feedback" in {tool["name"] for tool in result["tools"]}
    assert "world_intelligence_manual_merge" not in {tool["name"] for tool in result["tools"]}
    assert "world_intelligence_manual_split" not in {tool["name"] for tool in result["tools"]}
    assert "world_intelligence_manual_relink" not in {tool["name"] for tool in result["tools"]}
    assert result["operator_surface"] == {
        "server_name": catalog_module.CONTROL_PLANE_SERVER_NAME,
        "stage": catalog_module.CONTROL_PLANE_STAGE,
        "entrypoint": catalog_module.CONTROL_PLANE_ENTRYPOINT,
        "primary_consumption_surface": "control_plane",
        "default_access": "read_only",
        "boundary_mode": "read_mostly",
        "primary_operator_tools": list(catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
        "controlled_execution_tools": [
            *expected_controlled_execution_tools,
        ],
        "forbidden_capabilities": [
            "arbitrary_shell",
            "arbitrary_sql",
            "implicit_write_operations",
        ],
        "tool_count": len(result["tools"]),
        "risk_levels": sorted({t["risk"] for t in catalog_module.CONTROL_PLANE_TOOL_SPECS}),
        "risk_tiers": sorted(
            {
                str(t.get("risk_level") or "")
                for t in catalog_module.CONTROL_PLANE_TOOL_SPECS
                if str(t.get("risk_level") or "")
            }
        ),
    }


def test_build_tool_catalog_hides_legacy_internal_manual_contracts_and_legacy_cli_narrative():
    result = catalog_module.build_tool_catalog()
    serialized = json.dumps(result, ensure_ascii=False)

    assert "world_intelligence_manual_merge_v1" not in result["shared_contracts"]
    assert "world_intelligence_manual_split_v1" not in result["shared_contracts"]
    assert "world_intelligence_manual_relink_v1" not in result["shared_contracts"]
    assert "daily-briefing" not in serialized
    assert "urgent-scan" not in serialized
    assert "info-hub" not in serialized


def test_build_about_payload_reports_stage_and_entrypoint():
    result = catalog_module.build_about_payload(
        fact_db_path="/tmp/fact.db",
        artifact_root="/tmp/control-plane-artifacts",
    )
    expected_controlled_execution_tools = (
        catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"]
    )

    assert result["status"] == "ok"
    assert result["server_name"] == catalog_module.CONTROL_PLANE_SERVER_NAME
    assert result["stage"] == catalog_module.CONTROL_PLANE_STAGE
    assert result["stage"] == "p1-read-mostly"
    assert result["entrypoint"] == "solo-agent-control-plane"
    assert result["fact_db_configured"] is True
    assert result["tool_count"] == len(result["tool_names"])
    assert result["operator_surface"] == {
        "server_name": catalog_module.CONTROL_PLANE_SERVER_NAME,
        "stage": catalog_module.CONTROL_PLANE_STAGE,
        "entrypoint": catalog_module.CONTROL_PLANE_ENTRYPOINT,
        "primary_consumption_surface": "control_plane",
        "default_access": "read_only",
        "boundary_mode": "read_mostly",
        "primary_operator_tools": list(catalog_module.CONTROL_PLANE_PRIMARY_OPERATOR_TOOLS),
        "controlled_execution_tools": [
            *expected_controlled_execution_tools,
        ],
        "forbidden_capabilities": [
            "arbitrary_shell",
            "arbitrary_sql",
            "implicit_write_operations",
        ],
        "tool_count": len(result["tool_names"]),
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
        "artifact_root": "/tmp/control-plane-artifacts",
    }
    client_contract = result["client_contract"]
    assert client_contract["contract_name"] == "control_plane_external_client_v2"
    assert client_contract["about_tool"] == "control_plane_about"
    assert client_contract["catalog_tool"] == "list_control_plane_tools"
    assert client_contract["gate_tool"] == "control_plane_operator_gate"
    assert client_contract["primary_cockpit_tools"] == list(catalog_module.CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS)
    assert client_contract["default_cockpit_profile"] == catalog_module.CONTROL_PLANE_DEFAULT_COCKPIT_PROFILE
    assert client_contract["cockpit_inventory"] == catalog_module.build_cockpit_inventory_payload()
    assert client_contract["parameterized_read_tools"] == list(catalog_module.CONTROL_PLANE_PARAMETERIZED_READ_TOOLS)
    assert client_contract["operator_workflow_tools"] == list(catalog_module.CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS)
    assert client_contract["operator_workflow_sequence"] == list(catalog_module.CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE)
    assert client_contract["write_governance_tools"] == catalog_module.build_external_client_contract_payload()["write_governance_tools"]
    assert client_contract["write_lane_inventory"] == catalog_module.build_write_lane_inventory_payload()
    assert client_contract["write_contracts"] == catalog_module.build_write_contract_inventory_payload()
    assert client_contract["surface_manifest"] == catalog_module.build_surface_manifest_payload()
    assert client_contract["compatibility_summary"] == catalog_module.build_surface_compatibility_summary_payload()
    assert client_contract["capability_policy"]["contract_name"] == "control_plane_capability_policy_v1"
    assert client_contract["quota_registry"]["contract_name"] == "control_plane_quota_registry_v1"
    assert client_contract["write_lifecycle_policy"]["contract_name"] == "control_plane_write_lifecycle_policy_v1"
    assert client_contract["capability_profiles"] == catalog_module.build_capability_profile_registry_payload()
    assert client_contract["cockpit_registry"] == catalog_module.build_cockpit_registry_payload()
    assert client_contract["required_about_fields"] == [
        "status",
        "server_name",
        "stage",
        "entrypoint",
        "tool_count",
        "tool_names",
        "operator_surface",
        "client_contract",
    ]
    assert client_contract["required_catalog_fields"] == [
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
    ]


def test_legacy_audit_tools_are_not_advertised_in_catalog():
    result = catalog_module.build_tool_catalog()

    advertised_tool_names = {tool["name"] for tool in result["tools"]}

    assert LEGACY_AUDIT_TOOL_NAMES.isdisjoint(advertised_tool_names)
    assert "shadow_run_audit_v1" not in result["shared_contracts"]


def test_helper_operator_tools_advertise_shared_read_model_contracts():
    result = catalog_module.build_tool_catalog()

    assert result["shared_contracts"] | {
        "snapshot_backlog_v1": {
            "contract_name": "snapshot_backlog_v1",
            "payload_modes": ["backlog_window"],
            "shared_consumers": ["cli", "control_plane", "smoke_client"],
        },
        "incomplete_trace_audit_v1": {
            "contract_name": "incomplete_trace_audit_v1",
            "payload_modes": ["single_run", "recent_runs", "summary"],
            "shared_consumers": ["cli", "control_plane", "smoke_client"],
        },
        "parent_side_effect_approval_bundle_v1": {
            "contract_name": "parent_side_effect_approval_bundle_v1",
            "payload_modes": ["approval_bundle"],
            "required_fields": ["status", "parent_run_id", "requested_side_effects", "readiness", "commit_snapshot", "approval_request", "approval_verdict", "execution_lease"],
            "required_inputs": ["parent_run_id", "requested_side_effects"],
            "input_examples": [{"parent_run_id": "run-parent-1", "requested_side_effects": ["publish", "readback"]}],
            "missing_input_failure": {"status": "missing_input", "reason": "parent_run_id_required"},
            "approval_contracts": [
                "control_plane_parent_side_effect_approval_request_v1",
                "control_plane_parent_side_effect_approval_verdict_v1",
                "control_plane_parent_side_effect_execution_lease_v1",
            ],
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        },
    } == result["shared_contracts"]

    helper_tools = {
        tool["name"]: tool.get("contract")
        for tool in result["tools"]
        if tool["name"] in {"snapshot_backlog", "incomplete_trace_audit", "incomplete_trace_summary"}
    }

    assert helper_tools == {
        "snapshot_backlog": "snapshot_backlog_v1",
        "incomplete_trace_audit": "incomplete_trace_audit_v1",
        "incomplete_trace_summary": "incomplete_trace_audit_v1",
    }

    helper_entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"] in {"snapshot_backlog", "incomplete_trace_audit", "incomplete_trace_summary"}
    }
    assert helper_entries["snapshot_backlog"]["shared_contract"]["contract_name"] == "snapshot_backlog_v1"
    assert helper_entries["snapshot_backlog"]["operator_surface"] == {
        "tool_name": "snapshot_backlog",
        "tool_access": "read_only",
        "contract_name": "snapshot_backlog_v1",
    }
    assert helper_entries["incomplete_trace_summary"]["shared_contract"]["contract_name"] == "incomplete_trace_audit_v1"
    assert helper_entries["incomplete_trace_summary"]["operator_surface"] == {
        "tool_name": "incomplete_trace_summary",
        "tool_access": "read_only",
        "contract_name": "incomplete_trace_audit_v1",
    }


def test_hotlist_radar_pack_catalog_separates_read_and_write_gates():
    result = catalog_module.build_tool_catalog()
    radar_contract = result["shared_contracts"]["hotlist_radar_pack_v1"]
    tools = {tool["name"]: tool for tool in result["tools"]}

    assert tools["hotlist_radar_pack"]["risk_level"] == "L0"
    assert tools["hotlist_radar_pack"]["contract"] == "hotlist_radar_pack_v1"
    assert radar_contract["tool_access"] == "read_only"
    assert radar_contract["safe_actions"] == ["read", "preview_hotlist_intake"]
    assert "execute_approved_hotlist_intake" in radar_contract["forbidden_actions"]
    assert "writing_decision" in radar_contract["non_goals"]
    assert tools["preview_hotlist_intake"]["tool_access"] == "preview_only"
    assert tools["execute_approved_hotlist_intake"]["execution_contract"]["contract_name"] == "execute_approved_hotlist_intake_v1"


def test_actuation_status_bundle_is_advertised_in_catalog():
    result = catalog_module.build_tool_catalog()

    assert result["shared_contracts"]["actuation_status_bundle_v1"] == {
        "contract_name": "actuation_status_bundle_v1",
        "payload_modes": ["actuation_status_bundle"],
        "required_fields": [
            "status",
            "registry",
            "recent_receipts",
            "recovery_queue",
            "recommended_tools",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    }

    tool_entry = next(tool for tool in result["tools"] if tool["name"] == "actuation_status_bundle")
    assert tool_entry["contract"] == "actuation_status_bundle_v1"
    assert tool_entry["shared_contract"]["contract_name"] == "actuation_status_bundle_v1"
    assert tool_entry["operator_surface"] == {
        "tool_name": "actuation_status_bundle",
        "tool_access": "read_only",
        "contract_name": "actuation_status_bundle_v1",
    }


def test_maintenance_candidate_bundles_are_advertised_in_catalog():
    result = catalog_module.build_tool_catalog()

    assert result["shared_contracts"]["world_intelligence_maintenance_candidates_bundle_v1"] == {
        "contract_name": "world_intelligence_maintenance_candidates_bundle_v1",
        "payload_modes": ["world_intelligence_maintenance_candidates_bundle"],
        "required_fields": [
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
        "optional_inputs": ["limit", "metadata_level", "zombie_filter"],
        "metadata_level_values": ["full", "compact", "none"],
        "zombie_filter_values": ["include", "exclude", "only"],
        "zombie_filter_default": "include",
        "duplicate_candidate_extra_fields": [
            "source_merged_into",
            "target_merged_into",
            "source_merged_into_event_id",
            "target_merged_into_event_id",
            "source_canonical_event_id",
            "target_canonical_event_id",
            "is_zombie_candidate",
            "zombie_reason",
        ],
        "shared_consumers": ["control_plane", "external_client"],
    }
    assert result["shared_contracts"]["knowledge_maintenance_candidates_bundle_v1"] == {
        "contract_name": "knowledge_maintenance_candidates_bundle_v1",
        "payload_modes": ["knowledge_maintenance_candidates_bundle"],
        "required_fields": [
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
        "shared_consumers": ["control_plane", "external_client"],
    }
    maintenance_entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"] in {
            "world_intelligence_maintenance_candidates_bundle",
            "knowledge_maintenance_candidates_bundle",
        }
    }
    assert maintenance_entries["world_intelligence_maintenance_candidates_bundle"]["operator_surface"] == {
        "tool_name": "world_intelligence_maintenance_candidates_bundle",
        "tool_access": "read_only",
        "contract_name": "world_intelligence_maintenance_candidates_bundle_v1",
    }
    assert maintenance_entries["knowledge_maintenance_candidates_bundle"]["operator_surface"] == {
        "tool_name": "knowledge_maintenance_candidates_bundle",
        "tool_access": "read_only",
        "contract_name": "knowledge_maintenance_candidates_bundle_v1",
    }
    assert result["shared_contracts"]["knowledge_context_pack_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "query",
        "topic",
        "use_case",
        "generated_at",
        "context_items",
        "evidence_items",
        "background_items",
        "counterpoints",
        "open_questions",
        "source_basis",
        "trust_summary",
        "wiki_refs",
        "vector_status",
        "suggested_next_actions",
    ]
    assert result["shared_contracts"]["knowledge_object_decision_card_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "knowledge_id",
        "title",
        "object_type",
        "canonical_text",
        "authority_level",
        "governance_status",
        "confidence",
        "source_refs",
        "relations",
        "feedback_summary",
        "index_status",
        "wiki_status",
        "trust_explanation",
        "usage_recommendation",
        "safe_actions",
    ]
    assert result["shared_contracts"]["knowledge_learning_pack_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "topic",
        "core_claims",
        "procedures",
        "events",
        "related_topics",
        "contradictions",
        "outdated_or_weak_items",
        "recommended_views",
        "wiki_targets",
        "study_order",
        "open_questions",
    ]
    assert result["shared_contracts"]["knowledge_governance_attention_pack_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "surface",
        "write_mode",
        "generated_at",
        "promote_candidates",
        "review_queue_summary",
        "hold_candidates",
        "merge_candidates_hint",
        "source_repair_items",
        "index_repair_items",
        "wiki_refresh_items",
        "backlog_health",
        "recommended_actions",
    ]
    assert "knowledge_feedback_v1" not in result["shared_contracts"]
    assert result["write_contracts"]["knowledge_feedback_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "risk_tier",
        "tool_access",
        "knowledge_id",
        "feedback_type",
        "request_id",
        "actor",
        "receipt",
    ]
    assert result["write_contracts"]["knowledge_feedback_v1"]["required_inputs"] == [
        "knowledge_id",
        "feedback_type",
        "feedback_text",
        "request_id",
    ]
    assert result["write_contracts"]["knowledge_feedback_v1"]["actor_resolution"] == "explicit_actor_or_control_plane_session"
    assert result["write_contracts"]["world_intelligence_feedback_v1"]["side_effect_scope"] == (
        "append_only_feedback_receipt"
    )
    assert result["write_contracts"]["world_intelligence_feedback_v1"]["supported_feedback_types"] == [
        "follow_event",
        "mute_event",
        "boost_topic",
        "lower_source",
        "promote_to_knowledge_candidate",
        "use_for_writing",
    ]
    assert result["write_contracts"]["world_intelligence_mark_read_v1"]["side_effect_scope"] == (
        "event_read_state_update_with_receipt"
    )
    assert result["write_contracts"]["world_intelligence_mark_read_v1"]["state_transition"] == {
        "frontdoor_state": "未读|增量 -> 已读"
    }
    hotlist_candidate = result["write_contracts"]["record_hotlist_candidate_v1"]
    assert hotlist_candidate["risk_level"] == "L1"
    assert hotlist_candidate["operator_tool_access"] == "append_only_write"
    assert hotlist_candidate["approval_required"] is False
    assert hotlist_candidate["required_confirmation"] is True
    assert hotlist_candidate["required_inputs"] == ["request_id", "actor", "reason", "item"]
    assert hotlist_candidate["receipt_contract"] == "inspect_hotlist_intake_receipts_v1"
    assert hotlist_candidate["forbidden_actions"] == ["publish", "persist_ckr", "write_article", "execute_governance"]
    batch_mark_read = result["write_contracts"]["world_intelligence_batch_mark_read_v1"]
    assert batch_mark_read["risk_level"] == "L1"
    assert batch_mark_read["operator_tool_access"] == "state_write"
    assert batch_mark_read["approval_required"] is False
    assert batch_mark_read["required_confirmation"] is True
    assert batch_mark_read["max_event_ids"] == 20
    assert batch_mark_read["non_goals"] == ["governance_action", "merge", "relink", "suppress", "tag_mutation"]


def test_world_intelligence_batch_action_contract_examples_are_l1_read_state_only():
    result = catalog_module.build_tool_catalog()

    tool_entry = next(
        tool
        for tool in result["tools"]
        if tool["name"] == "execute_approved_world_intelligence_batch_actions"
    )
    examples = tool_entry["execution_contract"]["input_examples"]
    action_types = {
        action["action_type"]
        for example in examples
        for action in example["actions"]
    }

    assert {
        "mark_read",
        "mark_read_by_event_ids",
        "mark_unread_by_event_ids",
        "cleanup_low_signal_unread",
        "mark_read_except_followup",
    } <= action_types
    assert "resolve_duplicate_candidate" not in action_types
    assert "accept_suggestion" not in action_types
    contract = tool_entry["execution_contract"]
    assert contract["operator_tool_access"] == "state_write"
    assert contract["approval_required"] is False
    assert contract["required_confirmation"] is True
    assert contract["approval_mode"] == "explicit_confirmation"
    assert contract["required_inputs"] == ["request_id", "reviewed_by", "reason", "actions"]
    assert contract["governance_action_policy"] == "blocked_and_redirect_to_world_intelligence_governance_actions"
    assert any(
        action["action_type"] == "mark_read_by_event_ids"
        and action.get("before") == "2026-05-01T16:00:00Z"
        and action.get("limit") == 500
        for example in examples
        for action in example["actions"]
    )


def test_execute_approved_contracts_require_verdict_and_lease():
    result = catalog_module.build_tool_catalog(capability_profile="hermes_operator", cockpit_name="hermes_operator")
    tools = {tool["name"]: tool for tool in result["tools"]}

    for tool_name in [
        "execute_approved_hotlist_intake",
        "execute_approved_knowledge_governance_decisions",
        "execute_approved_knowledge_merge_actions",
        "execute_approved_knowledge_dead_letter_actions",
    ]:
        entry = tools[tool_name]
        contract = entry["execution_contract"]
        assert contract["approval_required"] is True
        assert contract["approval_mode"] == "explicit_approval"
        assert entry["operator_surface"]["tool_access"] == "approval_gated_write"
        assert "approval_verdict" in contract["required_inputs"]
        assert "execution_lease" in contract["required_inputs"]

    batch_entry = tools["execute_approved_world_intelligence_batch_actions"]
    batch_contract = batch_entry["execution_contract"]
    assert batch_contract["approval_required"] is False
    assert batch_contract["required_confirmation"] is True
    assert batch_contract["approval_mode"] == "explicit_confirmation"
    assert batch_entry["operator_surface"]["tool_access"] == "state_write"
    assert "approval_verdict" not in batch_contract["required_inputs"]
    assert "execution_lease" not in batch_contract["required_inputs"]


def test_knowledge_dead_letter_execute_is_advertised_in_knowledge_capability_metadata():
    inventory = catalog_module.build_subsystem_inventory_payload()
    knowledge = next(item for item in inventory["subsystems"] if item["subsystem_id"] == "cognition.knowledge")
    action_catalog = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    dead_letter_capability = next(
        item
        for item in action_catalog["capabilities"]
        if item["tool_name"] == "execute_approved_knowledge_dead_letter_actions"
    )

    assert "execute_approved_knowledge_dead_letter_actions" in knowledge["available_capability_entry_tools"]
    controlled_execution_tools = (
        catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"]
    )
    assert "execute_approved_knowledge_dead_letter_actions" in controlled_execution_tools
    assert "knowledge_dead_letter" in knowledge["write_lanes"]
    assert dead_letter_capability["current_profile_allowed"] is True
    assert dead_letter_capability["required_inputs"]
    assert "approval_verdict" in dead_letter_capability["required_inputs"]
    assert "execution_lease" in dead_letter_capability["required_inputs"]
    assert dead_letter_capability["requires_preview"] is True
    assert dead_letter_capability["requires_reason"] is True
    assert dead_letter_capability["produces_receipt"] is True
    assert "execute_approved_knowledge_dead_letter_actions" not in {
        item["tool_name"] for item in action_catalog["next_safe_actions"]
    }


def test_convenience_tool_metadata_is_visible_but_not_safe_recommended():
    result = catalog_module.build_tool_catalog(capability_profile="hermes_operator", cockpit_name="hermes_operator")
    tool_entries = {tool["name"]: tool for tool in result["tools"]}
    action_catalog = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    safe_names = {item["tool_name"] for item in action_catalog["next_safe_actions"]}
    controlled_execution_tools = catalog_module.build_external_client_contract_payload()["capability_policy"][
        "controlled_execution_tools"
    ]

    assert {
        "taskforge_dashboard",
        "taskforge_project_review",
        "taskforge_inbox",
        "preview_taskforge_inbox_batch_apply",
        "record_hotlist_candidate",
        "world_intelligence_batch_mark_read",
        "preview_topic_research_execution_request",
        "operator_today_bundle",
        "control_plane_receipt_lookup_by_request_id",
        "profile_tool_coverage_diff",
        "control_plane_tool_health_matrix",
        "mark_test_artifact",
    } <= set(tool_entries)
    assert "execute_approved_taskforge_inbox_batch_apply" not in tool_entries
    assert tool_entries["preview_taskforge_inbox_batch_apply"]["shared_contract"]["tool_access"] == "preview_only"
    assert tool_entries["preview_taskforge_inbox_batch_apply"]["shared_contract"]["db_write_count"] == 0
    assert tool_entries["record_hotlist_candidate"]["write_contract"]["approval_required"] is False
    assert tool_entries["world_intelligence_batch_mark_read"]["write_contract"]["approval_required"] is False
    assert tool_entries["preview_topic_research_execution_request"]["shared_contract"]["persistence"]["write_count"] == 0
    assert tool_entries["operator_today_bundle"]["shared_contract"]["tool_access"] == "read_only"
    assert tool_entries["control_plane_receipt_lookup_by_request_id"]["shared_contract"]["required_inputs"] == ["request_id"]
    assert tool_entries["profile_tool_coverage_diff"]["shared_contract"]["non_goals"] == [
        "change_profile_scope",
        "grant_permission",
        "recommend_opening_l2_by_default",
    ]
    assert tool_entries["control_plane_tool_health_matrix"]["shared_contract"]["failure_surface"] == [
        "metadata_missing",
        "receipt_source_unavailable",
        "partial_data",
    ]
    assert tool_entries["mark_test_artifact"]["write_contract"]["approval_required"] is False
    assert tool_entries["mark_test_artifact"]["write_contract"]["required_confirmation"] is True
    assert tool_entries["mark_test_artifact"]["write_contract"]["non_goals"] == [
        "delete_data",
        "rollback_state",
        "mutate_business_object",
        "hide_audit_log",
        "arbitrary_sql",
    ]
    assert "record_hotlist_candidate" not in safe_names
    assert "world_intelligence_batch_mark_read" not in safe_names
    assert "mark_test_artifact" not in safe_names
    assert "execute_approved_taskforge_inbox_batch_apply" not in safe_names
    assert "execute_approved_taskforge_inbox_batch_apply" in controlled_execution_tools


def test_read_inspect_tools_do_not_inherit_write_lane_approval_metadata():
    action_catalog = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    capabilities = {item["tool_name"]: item for item in action_catalog["capabilities"]}

    for tool_name in ["topic_research_history", "topic_research_run_detail"]:
        capability = capabilities[tool_name]
        assert capability["contract_type"] == "read"
        assert capability["risk_level"] == "L0"
        assert capability["requires_approval"] is False
        assert capability["approval_tool"] == ""
        assert capability["recovery_tool"] == ""
        assert capability["gate_state"] != "requires_approval"

    receipt_capability = capabilities["inspect_parent_execution_receipts"]
    assert receipt_capability["contract_type"] == "receipt_read"
    assert receipt_capability["risk_level"] == "L0"
    assert receipt_capability["requires_approval"] is False
    assert receipt_capability["approval_tool"] == ""
    assert receipt_capability["approval_tool"] != "preview_taskforge_inbox_batch_apply"
    assert receipt_capability["gate_state"] == "inspect_only"


def test_knowledge_governance_receipt_lane_is_advertised_for_workflow_operator():
    result = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert {
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
    } <= tool_names

    execution_entry = next(
        tool for tool in result["tools"] if tool["name"] == "execute_approved_knowledge_governance_decisions"
    )
    assert execution_entry["execution_contract"]["contract_name"] == "execute_approved_knowledge_governance_decisions_v1"


def test_workflow_operator_inherits_primary_frontdoor_read_surface():
    result = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert {
        "hotlist_status_bundle",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_attention_pack",
        "world_intelligence_event_detail",
        "world_intelligence_event_decision_card",
        "world_intelligence_mark_read",
        "world_intelligence_unified_search",
        "world_intelligence_period_views_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_views_bundle",
        "knowledge_review_queue_list",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_maintenance_candidates_bundle",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_hotlist_intake",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
    } <= tool_names


def test_action_catalog_exposes_world_intelligence_governance_action_schema():
    result = catalog_module.build_action_catalog_payload(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    capabilities = {item["tool_name"]: item for item in result["capabilities"]}
    preview = capabilities["preview_world_intelligence_governance_actions"]
    schema = preview["action_schema"]

    assert schema["risk_level"] == "L2"
    assert schema["mode"] == "preview_only_schema"
    assert schema["write_mode"] == "no_write"
    assert set(schema["allowed_action_types"]) == {"merge", "relink_as_increment", "split", "reclassify"}
    relink_required = set(schema["per_action_type"]["relink_as_increment"]["required_fields"])
    assert {
        "source_event_id",
        "target_event_id",
        "expected_source_version|expected_event_version",
        "expected_target_version",
        "reason",
        "operator_note",
    } <= relink_required
    assert {"relink", "follow_event", "merge_into"} <= set(schema["invalid_aliases"])
    tool_catalog = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )
    preview_tool = next(tool for tool in tool_catalog["tools"] if tool["name"] == "preview_world_intelligence_governance_actions")
    assert preview_tool["shared_contract"]["action_schema"]["allowed_action_types"] == schema["allowed_action_types"]
    assert "execute_approved_world_intelligence_governance_actions" not in {
        item["tool_name"] for item in result["next_safe_actions"]
    }


def test_action_catalog_exposes_world_intelligence_discovery_metadata():
    result = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    capabilities = {item["tool_name"]: item for item in result["capabilities"]}

    preview = capabilities["preview_world_intelligence_batch_actions"]
    assert preview["l1_action_types"] == [
        "mark_read",
        "mark_read_by_event_ids",
        "mark_unread_by_event_ids",
        "cleanup_low_signal_unread",
        "mark_read_except_followup",
    ]
    assert preview["action_types"] == preview["l1_action_types"]
    assert "mark_read_by_event_ids" in preview["per_action_type_inputs"]
    mark_read_inputs = preview["per_action_type_inputs"]["mark_read_by_event_ids"]
    assert "event_ids" in mark_read_inputs["required_any"]
    assert {"before", "after", "timezone", "state_filter", "limit"} <= set(mark_read_inputs["optional"])
    assert preview["input_examples"][0]["actions"][0]["action_type"] == "mark_read_by_event_ids"
    assert any("detail_mode=compact" in hint for hint in preview["operator_hints"])

    execute = capabilities["execute_approved_world_intelligence_batch_actions"]
    assert execute["approval_required"] is False
    assert execute["required_confirmation"] is True
    assert execute["requires_approval"] is False
    assert execute["gate_state"] == "requires_preview"
    assert execute["required_inputs"] == ["request_id", "reviewed_by", "reason", "actions"]
    assert execute["l1_action_types"] == preview["l1_action_types"]
    assert "approval_verdict" in execute["optional_inputs"]
    assert any("L1 read-state" in hint or "用户确认" in hint for hint in execute["operator_hints"])

    detail = capabilities["world_intelligence_event_detail"]
    assert "fields" in detail["optional_inputs"]
    assert {"title_cn", "governance_state", "merged_into_event_id", "event_version"} <= set(detail["common_fields"])
    assert detail["field_projection_hints"]["behavior"] == (
        "empty_fields_returns_full_event; unknown_fields_are_ignored; only_existing_fields_are_returned"
    )

    event_id_list = capabilities["list_intelligence_event_ids"]
    assert event_id_list["required_inputs"] == []
    assert event_id_list["gate_state"] == "allowed"
    assert {"before", "after", "state_filter", "limit", "offset"} <= set(event_id_list["optional_inputs"])
    assert not set(event_id_list["required_inputs"]) & set(event_id_list["optional_inputs"])
    assert event_id_list["default_state_filter"] == "unread"
    assert event_id_list["default_limit"] == 100
    assert event_id_list["default_offset"] == 0


def test_hotlist_intake_lane_is_advertised_for_workflow_operator():
    result = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert {
        "preview_hotlist_intake",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
    } <= tool_names

    preview_entry = next(tool for tool in result["tools"] if tool["name"] == "preview_hotlist_intake")
    execution_entry = next(tool for tool in result["tools"] if tool["name"] == "execute_approved_hotlist_intake")
    receipt_entry = next(tool for tool in result["tools"] if tool["name"] == "inspect_hotlist_intake_receipts")

    assert preview_entry["operator_surface"] == {
        "tool_name": "preview_hotlist_intake",
        "tool_access": "preview_only",
        "contract_name": "preview_hotlist_intake_v1",
    }
    assert preview_entry["risk_level"] == "L0"
    assert execution_entry["execution_contract"]["contract_name"] == "execute_approved_hotlist_intake_v1"
    assert execution_entry["risk_level"] == "L1"
    assert execution_entry["execution_contract"]["risk_level"] == "L1"
    assert execution_entry["execution_contract"]["approval_mode"] == "explicit_approval"
    assert execution_entry["execution_contract"]["approval_required"] is True
    assert "approval_verdict" in execution_entry["execution_contract"]["required_inputs"]
    assert "execution_lease" in execution_entry["execution_contract"]["required_inputs"]
    assert receipt_entry["operator_surface"] == {
        "tool_name": "inspect_hotlist_intake_receipts",
        "tool_access": "read_only",
        "contract_name": "inspect_hotlist_intake_receipts_v1",
    }
    assert receipt_entry["risk_level"] == "L0"


def test_workflow_operator_hides_legacy_direct_knowledge_apply_tools():
    result = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert "apply_knowledge_governance_decisions" not in tool_names
    assert "apply_ckr_merge" not in tool_names


def test_catalog_does_not_advertise_legacy_direct_knowledge_governance_apply():
    result = catalog_module.build_tool_catalog(
        capability_profile="diagnostic_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert "apply_knowledge_governance_decisions" not in tool_names
    assert "apply_knowledge_governance_decisions_v1" not in result["shared_contracts"]


def test_wave7_module_completion_tools_are_advertised_in_catalog():
    result = catalog_module.build_tool_catalog()

    assert result["shared_contracts"]["lifelog_review_hub_bundle_v1"] == {
        "contract_name": "lifelog_review_hub_bundle_v1",
        "payload_modes": ["lifelog_review_hub_bundle"],
        "required_fields": ["status", "surface", "write_mode", "generated_at", "summary", "weekly", "monthly", "calendar", "skill_log", "time_allocation", "recommended_next_steps"],
        "shared_consumers": ["control_plane", "external_client"],
    }
    assert result["shared_contracts"]["netweave_operator_review_bundle_v1"] == {
        "contract_name": "netweave_operator_review_bundle_v1",
        "payload_modes": ["netweave_operator_review_bundle"],
        "required_fields": ["status", "surface", "write_mode", "generated_at", "summary", "operator_review", "decision_queue", "recommended_next_steps"],
        "shared_consumers": ["control_plane", "external_client"],
    }
    lifelog_entry = next(tool for tool in result["tools"] if tool["name"] == "lifelog_review_hub_bundle")
    netweave_entry = next(tool for tool in result["tools"] if tool["name"] == "netweave_operator_review_bundle")

    assert lifelog_entry["contract"] == "lifelog_review_hub_bundle_v1"
    assert lifelog_entry["operator_surface"] == {
        "tool_name": "lifelog_review_hub_bundle",
        "tool_access": "read_only",
        "contract_name": "lifelog_review_hub_bundle_v1",
    }
    assert netweave_entry["contract"] == "netweave_operator_review_bundle_v1"
    assert netweave_entry["operator_surface"] == {
        "tool_name": "netweave_operator_review_bundle",
        "tool_access": "read_only",
        "contract_name": "netweave_operator_review_bundle_v1",
    }
def test_retired_content_creation_tools_are_not_advertised_for_hermes():
    result = catalog_module.build_tool_catalog()

    retired_tools = {"content_headline_topic_candidates", "content_headline_draft_pack", "contentmill_session_bundle"}
    assert retired_tools.isdisjoint({tool["name"] for tool in result["tools"]})
    assert "content_headline_topic_candidates_v1" not in result["shared_contracts"]
    assert "content_headline_draft_pack_v1" not in result["shared_contracts"]
    assert "contentmill_session_bundle_v1" not in result["shared_contracts"]

    hermes_result = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes",
    )
    hermes_tools = {item["tool_name"] for item in hermes_result["capabilities"] if item["current_profile_allowed"]}
    assert retired_tools.isdisjoint(hermes_tools)

    inventory = catalog_module.build_subsystem_inventory_payload()
    creation = next(item for item in inventory["subsystems"] if item["subsystem_id"] == "cognition.creation")
    assert creation["lifecycle_state"] == "active"
    assert creation["discovery_state"] == "available"
    assert "content_headline_candidates" in creation["available_status_entry_tools"]
    assert "content_headline_draft_context" in creation["available_status_entry_tools"]
    assert "content_headline_project_create" in creation["available_capability_entry_tools"]
    assert "content_headline_draft_record" in creation["available_capability_entry_tools"]


def test_primary_cockpit_tool_list_has_no_duplicate_entries():
    names = list(catalog_module.CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS)

    assert len(names) == len(set(names))


def test_execute_actuation_adapter_is_advertised_in_catalog():
    result = catalog_module.build_tool_catalog()

    tool_entry = next(tool for tool in result["tools"] if tool["name"] == "execute_actuation_adapter")
    assert tool_entry["execution_contract"]["contract_name"] == "execute_actuation_adapter_v1"
    assert tool_entry["execution_contract"]["required_inputs"] == ["adapter_name", "operation", "approval_token"]
    assert tool_entry["operator_surface"] == {
        "tool_name": "execute_actuation_adapter",
        "tool_access": "approval_gated_write",
        "contract_name": "execute_actuation_adapter_v1",
    }


def test_primary_cockpit_tools_advertise_stable_external_contracts():
    result = catalog_module.build_tool_catalog()

    assert result["client_contract"]["primary_cockpit_tools"] == list(catalog_module.CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS)

    primary_entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"]
        in {
            "control_plane_operator_gate",
            "taskforge_dashboard",
            "taskforge_project_review",
            "taskforge_inbox",
            "private_knowledge_base_search",
        }
    }

    assert primary_entries["control_plane_operator_gate"]["shared_contract"] == {
        "contract_name": "control_plane_operator_gate_v1",
        "payload_modes": ["gate_summary"],
        "required_fields": ["status", "summary", "operator_summary"],
        "operator_summary_fields": ["status", "summary", "operator_summary"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert primary_entries["control_plane_operator_gate"]["operator_surface"] == {
        "tool_name": "control_plane_operator_gate",
        "tool_access": "read_only",
        "contract_name": "control_plane_operator_gate_v1",
    }
    assert primary_entries["taskforge_dashboard"]["shared_contract"] == {
        "contract_name": "taskforge_dashboard_v1",
        "payload_modes": ["dashboard_snapshot"],
        "required_fields": ["status", "generated_at", "drift_alerts"],
        "operator_summary_fields": ["status", "generated_at", "drift_alerts"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert primary_entries["taskforge_project_review"]["shared_contract"] == {
        "contract_name": "taskforge_project_review_v1",
        "payload_modes": ["project_review"],
        "required_fields": ["status", "project", "control"],
        "required_inputs": ["project_id"],
        "input_examples": [{"project_id": "proj-123"}],
        "missing_input_failure": {"status": "missing_input", "reason": "project_id_required"},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert primary_entries["taskforge_inbox"]["shared_contract"] == {
        "contract_name": "taskforge_inbox_v1",
        "payload_modes": ["inbox_snapshot"],
        "required_fields": ["status", "summary", "items"],
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
    assert primary_entries["private_knowledge_base_search"]["shared_contract"] == {
        "contract_name": "private_knowledge_base_search_v1",
        "payload_modes": ["search_results"],
        "required_fields": ["status", "query", "result_count", "results"],
        "result_item_fields": ["title", "document_id", "snippet", "score", "source_type", "authority_level", "promotion_status", "metadata"],
        "required_inputs": ["query"],
        "input_examples": [{"query": "control plane cockpit"}],
        "missing_input_failure": {"status": "missing_input", "reason": "query_required"},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def test_external_client_contract_advertises_operator_workflow_sequence():
    result = catalog_module.build_tool_catalog()

    assert result["client_contract"]["operator_workflow_tools"] == list(catalog_module.CONTROL_PLANE_OPERATOR_WORKFLOW_TOOLS)
    assert result["client_contract"]["operator_workflow_sequence"] == list(catalog_module.CONTROL_PLANE_OPERATOR_WORKFLOW_SEQUENCE)


def test_external_client_contract_advertises_surface_manifest():
    result = catalog_module.build_tool_catalog()

    assert result["client_contract"]["surface_manifest"] == catalog_module.build_surface_manifest_payload()


def test_external_client_contract_advertises_compatibility_summary():
    result = catalog_module.build_tool_catalog()

    assert result["client_contract"]["compatibility_summary"] == catalog_module.build_surface_compatibility_summary_payload()


def test_external_client_contract_advertises_cockpit_inventory_and_spine_contracts():
    result = catalog_module.build_tool_catalog()
    client_contract = result["client_contract"]

    assert client_contract["default_cockpit_profile"] == "primary_operator"
    assert client_contract["cockpit_inventory"] == catalog_module.build_cockpit_inventory_payload()
    assert client_contract["capability_policy"]["controlled_execution_tools"] == catalog_module.build_external_client_contract_payload()["capability_policy"]["controlled_execution_tools"]
    assert client_contract["quota_registry"] == catalog_module.build_external_client_contract_payload()["quota_registry"]
    assert client_contract["write_lifecycle_policy"]["event_types"] == [
        "approval_request",
        "approval_verdict",
        "approval_cancellation",
        "execution_lease",
        "lease_transition",
        "execution_receipt",
        "recovery_action",
    ]


def test_build_tool_catalog_can_scope_surface_by_capability_profile():
    result = catalog_module.build_tool_catalog(
        capability_profile="approval_inbox",
        cockpit_name="telegram_operator",
        principal_id="tg-bot",
        session_id="session-approval-inbox",
    )

    tool_names = {tool["name"] for tool in result["tools"]}
    assert result["active_session"]["contract_name"] == "control_plane_session_bootstrap_v1"
    assert result["active_session"]["principal"]["principal_id"] == "tg-bot"
    assert result["active_session"]["principal"]["capability_profile"] == "approval_inbox"
    assert result["active_session"]["session"]["cockpit_name"] == "telegram_operator"
    assert "cancel_parent_write_request" in tool_names
    assert "taskforge_dashboard" not in tool_names
    assert "control_plane_operator_actions" in tool_names


def test_build_tool_catalog_freezes_hermes_full_business_cockpit():
    result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}
    expected_topic_research_read_tools = {
        "topic_research_history",
        "topic_research_run_detail",
        "topic_research_findings",
        "topic_watchlist_registry",
        "topic_research_kb_candidates",
        "monthly_topic_landscape_status",
        "preview_topic_research_execution_request",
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
        "control_plane_operator_gate",
        "private_knowledge_base_search",
        "ckr_merge_health_check",
        "preview_knowledge_merge_actions",
        "inspect_knowledge_merge_action_receipts",
        "world_intelligence_maintenance_candidates_bundle",
        "preview_world_intelligence_feedback",
        "record_world_intelligence_feedback",
        "record_hotlist_candidate",
        "inspect_world_intelligence_feedback_receipts",
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "preview_hotlist_intake",
        "record_hotlist_candidate",
        "execute_approved_hotlist_intake",
        "inspect_hotlist_intake_receipts",
        "knowledge_maintenance_candidates_bundle",
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
        "execute_approved_knowledge_merge_actions",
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
        *expected_topic_research_read_tools,
    }

    assert result["active_session"]["principal"]["capability_profile"] == "hermes_operator"
    assert result["active_session"]["session"]["cockpit_name"] == "hermes_operator"
    assert expected_hermes_core_tools <= tool_names
    assert {
        "taskforge_dashboard",
        "taskforge_project_review",
        "taskforge_inbox",
        "preview_taskforge_inbox_batch_apply",
    } <= tool_names
    assert "execute_approved_taskforge_inbox_batch_apply" not in tool_names
    assert "cancel_parent_write_request" in tool_names
    assert "execute_actuation_adapter" not in tool_names
    assert "recent_traces" in tool_names
    assert {
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "command_center_bundle",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_maintenance_candidates_bundle",
    } <= set(result["client_contract"]["primary_cockpit_tools"])
    assert result["client_contract"]["default_cockpit_profile"] == "hermes_operator"
    assert result["client_contract"]["cockpit_inventory"]["default_profile"] == "hermes_operator"
    assert [
        item["profile_name"]
        for item in result["client_contract"]["cockpit_inventory"]["profiles"]
    ] == ["hermes_operator"]
    assert {
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_maintenance_candidates_bundle",
    } <= set(result["client_contract"]["cockpit_inventory"]["profiles"][0]["tool_names"])
    assert {
        "session_start_bundle",
        "agent_cockpit_operator_brief",
        "agent_cockpit_action_plan_preview",
        "agent_cockpit_permission_explain",
        "action_catalog",
        "command_center_bundle",
        "private_knowledge_base_search",
        "knowledge_context_pack",
        "knowledge_object_decision_card",
        "knowledge_learning_pack",
        "knowledge_review_queue_list",
        "knowledge_material_pool_dead_letters",
        "world_intelligence_event_detail",
        "world_intelligence_event_decision_card",
        "world_intelligence_unified_search",
        "world_intelligence_period_views_bundle",
        "hotlist_radar_pack",
        "knowledge_views_bundle",
        "topic_research_run_detail",
        "topic_research_findings",
        "topic_watchlist_registry",
        "topic_research_kb_candidates",
        "inspect_parent_approval_ledger",
        "inspect_parent_execution_receipts",
    } <= set(result["client_contract"]["parameterized_read_tools"])
    assert set(result["client_contract"]["operator_workflow_tools"]) >= {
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
        "preview_knowledge_governance_decisions",
        "execute_approved_knowledge_governance_decisions",
        "inspect_knowledge_governance_receipts",
        "record_knowledge_feedback",
        "cancel_parent_write_request",
        "control_plane_operator_gate",
    }
    assert set(result["client_contract"]["operator_workflow_sequence"]) >= {
        "request_parent_side_effect_approval",
        "execute_approved_parent_side_effects",
        "preview_parent_kb_reconcile",
        "execute_approved_parent_kb_reconcile",
        "publish_topic_research_report",
    }
    assert set(result["client_contract"]["write_governance_tools"]) >= {
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
        "inspect_world_intelligence_governance_action_receipts",
        "preview_world_intelligence_batch_actions",
        "execute_approved_world_intelligence_batch_actions",
        "inspect_world_intelligence_batch_action_receipts",
        "record_world_intelligence_feedback",
        "world_intelligence_mark_read",
        "world_intelligence_batch_mark_read",
        "record_knowledge_feedback",
        "cancel_parent_write_request",
    }

    capability_profile_registry = result["client_contract"]["capability_profiles"]
    cockpit_registry = result["client_contract"]["cockpit_registry"]
    assert capability_profile_registry["default_profile"] == "hermes_operator"
    assert [item["profile_name"] for item in capability_profile_registry["profiles"]] == ["hermes_operator"]
    hermes_profile = capability_profile_registry["profiles"][0]
    assert cockpit_registry["default_cockpit"] == "hermes_operator"
    assert [item["cockpit_name"] for item in cockpit_registry["cockpits"]] == ["hermes_operator"]
    hermes_cockpit = cockpit_registry["cockpits"][0]
    assert hermes_profile["access_mode"] == "mixed"
    assert expected_hermes_core_tools <= set(hermes_profile["tool_names"])
    assert hermes_cockpit["default_capability_profile"] == "hermes_operator"
    assert set(hermes_cockpit["entry_tools"]) == {
        "command_center_bundle",
        "control_plane_about",
        "list_control_plane_tools",
        "control_plane_operator_gate",
    }


def test_world_intelligence_suggested_actions_map_to_hermes_visible_tools():
    result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    contract_to_tools: dict[str, set[str]] = {}
    for tool in result["tools"]:
        for metadata_key in ("shared_contract", "write_contract", "execution_contract"):
            metadata = tool.get(metadata_key)
            if isinstance(metadata, dict):
                contract_name = str(metadata.get("contract_name") or "")
                if contract_name:
                    contract_to_tools.setdefault(contract_name, set()).add(tool["name"])

    scenarios = [
        {
            "event_id": "wi-high",
            "frontdoor_state": "未读",
            "frontdoor_visibility_tier": "priority",
            "importance_judgement": "high",
            "summary_source_basis": [{"publisher": "Reuters", "url": "https://example.com"}],
        },
        {
            "event_id": "wi-watch",
            "frontdoor_state": "未读",
            "frontdoor_visibility_tier": "watch",
            "importance_judgement": "low",
            "summary_source_basis": [{"publisher": "blog", "url": "https://example.com"}],
        },
        {
            "event_id": "wi-governance",
            "frontdoor_state": "未读",
            "governance_state": "dead_letter",
            "summary_source_basis": [{"publisher": "Reuters", "url": "https://example.com"}],
        },
    ]

    missing = []
    for event in scenarios:
        for action in build_world_intel_event_suggested_actions(event):
            contract_name = str(action.get("contract_name") or "")
            if contract_name.startswith("future_contract:"):
                continue
            if not contract_to_tools.get(contract_name):
                missing.append((action["action_type"], contract_name))

    assert missing == []


def test_knowledge_safe_actions_map_to_hermes_visible_tools():
    result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    contract_to_tools: dict[str, set[str]] = {}
    for tool in result["tools"]:
        for metadata_key in ("shared_contract", "write_contract", "execution_contract"):
            metadata = tool.get(metadata_key)
            if isinstance(metadata, dict):
                contract_name = str(metadata.get("contract_name") or "")
                if contract_name:
                    contract_to_tools.setdefault(contract_name, set()).add(tool["name"])

    safe_actions = _build_object_safe_actions(
        {
            "id": "claim-hermes",
            "object_type": "claim",
            "title": "Hermes control surface should be discoverable",
            "governance_status": "candidate",
        },
        generated_at="2026-05-02T08:00:00+00:00",
    )
    missing = [
        (action["action_type"], action.get("contract_name"))
        for action in safe_actions
        if not contract_to_tools.get(str(action.get("contract_name") or ""))
    ]

    assert missing == []


def test_knowledge_review_queue_list_is_visible_in_hermes_and_workflow_profiles():
    hermes_result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    workflow_result = catalog_module.build_tool_catalog(
        capability_profile="workflow_operator",
        cockpit_name="copilot_cli",
        principal_id="copilot-bot",
        session_id="session-copilot-1",
    )

    hermes_tool_names = {tool["name"] for tool in hermes_result["tools"]}
    workflow_tool_names = {tool["name"] for tool in workflow_result["tools"]}

    assert "knowledge_review_queue_list" in hermes_tool_names, (
        "knowledge_review_queue_list should be visible in hermes_operator scoped catalog"
    )
    assert "knowledge_review_queue_list" in workflow_tool_names, (
        "knowledge_review_queue_list should be visible in workflow_operator scoped catalog"
    )

    # Verify shared contract metadata
    hermes_entry = next(
        tool for tool in hermes_result["tools"] if tool["name"] == "knowledge_review_queue_list"
    )
    assert hermes_entry["risk_level"] == "L0"
    assert hermes_entry["operator_surface"]["tool_access"] == "read_only"
    assert hermes_entry["shared_contract"]["contract_name"] == "knowledge_review_queue_list_v1"
    assert hermes_entry["shared_contract"]["required_inputs"] == []
    assert set(hermes_entry["shared_contract"]["optional_inputs"]) == {
        "limit", "offset", "topic_filter", "object_type_filter", "governance_status_filter",
    }

    # Verify visible in hermes action_catalog as allowed/safe
    hermes_action = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    hermes_capabilities = {item["tool_name"]: item for item in hermes_action["capabilities"]}
    assert "knowledge_review_queue_list" in hermes_capabilities
    hermes_cap = hermes_capabilities["knowledge_review_queue_list"]
    assert hermes_cap["current_profile_allowed"] is True
    assert hermes_cap["risk_level"] == "L0"
    assert hermes_cap["contract_type"] == "read"


def test_hermes_catalog_exposes_content_workspace_write_tools_in_unified_profile():
    hermes_result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )
    hermes_tool_names = {tool["name"] for tool in hermes_result["tools"]}

    assert {
        "content_headline_candidates",
        "content_headline_draft_context",
        "content_headline_project_create",
        "content_headline_draft_record",
    } <= hermes_tool_names


def test_external_agent_cockpit_registry_includes_codex_copilot_and_claude_sse_variant():
    registry = catalog_module.build_cockpit_registry_payload()
    cockpits = {item["cockpit_name"]: item for item in registry["cockpits"]}

    assert {"codex_cli", "copilot_cli", "claude_code", "claude_code_sse"} <= set(cockpits)
    assert cockpits["claude_code"]["transport"] == "stdio"
    assert cockpits["claude_code_sse"]["transport"] == "sse"
    assert cockpits["codex_cli"]["default_capability_profile"] == "primary_operator"
    assert cockpits["copilot_cli"]["default_capability_profile"] == "primary_operator"
    assert set(cockpits["codex_cli"]["entry_tools"]) >= {
        "control_plane_about",
        "list_control_plane_tools",
        "hotlist_status_bundle",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_event_detail",
        "world_intelligence_unified_search",
        "world_intelligence_period_views_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_views_bundle",
        "control_plane_operator_gate",
    }


def test_build_tool_catalog_scopes_codex_cli_to_frontdoor_surface_without_write_tools():
    result = catalog_module.build_tool_catalog(
        cockpit_name="codex_cli",
        principal_id="codex",
        session_id="session-codex-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert result["active_session"]["principal"]["capability_profile"] == "primary_operator"
    assert result["active_session"]["session"]["cockpit_name"] == "codex_cli"
    assert {
        "control_plane_about",
        "list_control_plane_tools",
        "command_center_bundle",
        "hotlist_status_bundle",
        "world_intelligence_frontdoor_bundle",
        "world_intelligence_maintenance_candidates_bundle",
        "knowledge_frontdoor_bundle",
        "knowledge_maintenance_candidates_bundle",
        "control_plane_operator_gate",
    } <= tool_names
    assert "world_intelligence_manual_merge" not in tool_names
    assert "execute_approved_world_intelligence_governance_actions" not in tool_names
    assert "execute_approved_world_intelligence_batch_actions" not in tool_names
    assert "preview_hotlist_intake" not in tool_names
    assert "execute_approved_hotlist_intake" not in tool_names
    assert "inspect_hotlist_intake_receipts" not in tool_names
    assert "execute_approved_knowledge_governance_decisions" not in tool_names


def test_topic_research_closeout_bundle_is_available_in_diagnostic_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="diagnostic_operator",
        cockpit_name="local_operator",
        principal_id="local-dev",
        session_id="session-local-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert "topic_research_closeout_bundle" in tool_names


def test_command_center_bundle_is_available_in_hermes_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes-bot",
        session_id="session-hermes-1",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert "command_center_bundle" in tool_names


def test_survival_pack_status_bundle_is_available_in_primary_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        principal_id="web-operator",
        session_id="web_operator:web-operator",
    )

    entry = next(tool for tool in result["tools"] if tool["name"] == "survival_pack_status_bundle")

    assert entry["shared_contract"]["contract_name"] == "survival_pack_status_bundle_v1"
    assert entry["operator_surface"]["tool_name"] == "survival_pack_status_bundle"
    assert entry["operator_surface"]["tool_access"] == "read_only"


def test_mail_triage_status_bundle_is_available_in_primary_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        principal_id="web-operator",
        session_id="web_operator:web-operator",
    )

    entry = next(tool for tool in result["tools"] if tool["name"] == "mail_triage_status_bundle")

    assert entry["shared_contract"]["contract_name"] == "mail_triage_status_bundle_v1"
    assert entry["operator_surface"]["tool_name"] == "mail_triage_status_bundle"
    assert entry["operator_surface"]["tool_access"] == "preview_only"


def test_calendar_time_status_bundle_is_available_in_primary_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        principal_id="web-operator",
        session_id="web_operator:web-operator",
    )

    entry = next(tool for tool in result["tools"] if tool["name"] == "calendar_time_status_bundle")

    assert entry["shared_contract"]["contract_name"] == "calendar_time_status_bundle_v1"
    assert entry["operator_surface"]["tool_name"] == "calendar_time_status_bundle"
    assert entry["operator_surface"]["tool_access"] == "read_only"


def test_lifelog_skill_status_bundle_is_available_in_primary_catalog():
    result = catalog_module.build_tool_catalog(
        capability_profile="primary_operator",
        cockpit_name="web_operator",
        principal_id="web-operator",
        session_id="web_operator:web-operator",
    )

    entry = next(tool for tool in result["tools"] if tool["name"] == "lifelog_skill_status_bundle")

    assert entry["shared_contract"]["contract_name"] == "lifelog_skill_status_bundle_v1"
    assert entry["operator_surface"]["tool_name"] == "lifelog_skill_status_bundle"
    assert entry["operator_surface"]["tool_access"] == "read_only"


def test_operator_workflow_tools_advertise_stable_summary_fields():
    result = catalog_module.build_tool_catalog()
    entries = {tool["name"]: tool for tool in result["tools"]}

    assert entries["control_plane_batch_governance"]["shared_contract"]["operator_summary_fields"] == ["status", "summary", "recommended_focus_lane", "lane_summaries"]
    assert entries["control_plane_operator_actions"]["shared_contract"]["operator_summary_fields"] == ["status", "generated_at", "summary", "recommended_tools"]
    assert entries["control_plane_guided_workflow"]["shared_contract"]["operator_summary_fields"] == ["status", "summary", "next_step", "recommended_sequence"]
    assert entries["control_plane_operator_gate"]["shared_contract"]["operator_summary_fields"] == ["status", "summary", "operator_summary"]


def test_parameterized_read_tools_advertise_input_contracts():
    result = catalog_module.build_tool_catalog()

    assert result["client_contract"]["parameterized_read_tools"] == list(catalog_module.CONTROL_PLANE_PARAMETERIZED_READ_TOOLS)

    parameterized_entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"]
        in {
            "taskforge_project_review",
            "taskforge_task_memory",
            "taskforge_task_execution_brief",
            "private_knowledge_base_search",
            "knowledge_context_pack",
            "knowledge_object_decision_card",
            "knowledge_learning_pack",
            "inspect_parent_approval_ledger",
            "inspect_parent_execution_receipts",
        }
    }

    assert parameterized_entries["taskforge_project_review"]["shared_contract"]["required_inputs"] == ["project_id"]
    assert parameterized_entries["taskforge_project_review"]["shared_contract"]["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "project_id_required",
    }
    assert parameterized_entries["taskforge_task_memory"]["shared_contract"]["required_inputs"] == ["task_id"]
    assert parameterized_entries["taskforge_task_memory"]["shared_contract"]["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "task_id_required",
    }
    assert parameterized_entries["taskforge_task_execution_brief"]["shared_contract"]["required_inputs"] == ["task_id"]
    assert parameterized_entries["taskforge_task_execution_brief"]["shared_contract"]["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "task_id_required",
    }
    assert parameterized_entries["private_knowledge_base_search"]["shared_contract"]["required_inputs"] == ["query"]
    assert parameterized_entries["private_knowledge_base_search"]["shared_contract"]["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "query_required",
    }
    assert parameterized_entries["knowledge_context_pack"]["operator_surface"]["tool_access"] == "read_only"
    assert parameterized_entries["knowledge_context_pack"]["shared_contract"]["required_fields"][0] == "status"
    assert parameterized_entries["knowledge_object_decision_card"]["shared_contract"]["required_inputs"] == ["knowledge_id"]
    assert parameterized_entries["knowledge_object_decision_card"]["shared_contract"]["missing_input_failure"] == {
        "status": "missing_input",
        "reason": "knowledge_id_required",
    }
    assert parameterized_entries["knowledge_learning_pack"]["shared_contract"]["required_inputs"] == [
        "topic",
        "limit",
        "min_authority",
    ]
    assert parameterized_entries["inspect_parent_approval_ledger"]["shared_contract"]["required_inputs"] == ["lane", "parent_run_id", "limit"]
    assert parameterized_entries["inspect_parent_execution_receipts"]["shared_contract"]["required_inputs"] == ["lane", "parent_run_id", "limit"]


def test_parameterized_read_tools_do_not_include_l1_write_tools():
    result = catalog_module.build_tool_catalog()
    tools = {tool["name"]: tool for tool in result["tools"]}
    parameterized_reads = set(result["client_contract"]["parameterized_read_tools"])

    l1_write_tools = {
        name
        for name, tool in tools.items()
        if str(tool.get("risk_level") or "") == "L1"
        and str((tool.get("operator_surface") or {}).get("tool_access") or "") not in {"read_only", "preview_only"}
    }

    assert "record_world_intelligence_feedback" in l1_write_tools
    assert "record_knowledge_feedback" in l1_write_tools
    assert l1_write_tools.isdisjoint(parameterized_reads)
    assert "record_world_intelligence_feedback" in set(result["client_contract"]["write_governance_tools"])
    assert "record_knowledge_feedback" in set(result["client_contract"]["write_governance_tools"])
    assert "shared_contract" not in tools["record_knowledge_feedback"]
    assert tools["record_knowledge_feedback"]["write_contract"]["contract_name"] == "knowledge_feedback_v1"


def test_controlled_execution_tools_advertise_stable_execution_contracts():
    result = catalog_module.build_tool_catalog()

    controlled_execution_entries = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"]
        in {
            "execute_approved_parent_side_effects",
            "execute_approved_parent_kb_reconcile",
            "execute_approved_taskforge_inbox_batch_apply",
            "execute_approved_knowledge_dead_letter_actions",
            "cancel_parent_write_request",
        }
    }

    assert controlled_execution_entries["execute_approved_parent_side_effects"]["execution_contract"] == {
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
        "summary_fields": ["status", "parent_run_id", "approved_side_effects", "applied_side_effects", "blocked_side_effects", "tool_calls"],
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
    } | {
        "summary_fields": ["status", "parent_run_id", "approved_side_effects", "applied_side_effects", "blocked_side_effects", "tool_calls", "execution_receipt"],
    }
    assert controlled_execution_entries["execute_approved_parent_side_effects"]["operator_surface"] == {
        "tool_name": "execute_approved_parent_side_effects",
        "tool_access": "approval_gated_write",
        "contract_name": "approved_parent_side_effect_execution_v1",
    }
    assert controlled_execution_entries["execute_approved_parent_kb_reconcile"]["execution_contract"]["contract_name"] == "approved_parent_kb_reconcile_execution_v1"
    assert controlled_execution_entries["execute_approved_parent_kb_reconcile"]["operator_surface"]["tool_access"] == "approval_gated_write"
    assert controlled_execution_entries["execute_approved_taskforge_inbox_batch_apply"]["execution_contract"]["contract_name"] == "approved_taskforge_inbox_batch_apply_execution_v1"
    assert controlled_execution_entries["execute_approved_taskforge_inbox_batch_apply"]["operator_surface"]["tool_access"] == "approval_gated_write"
    assert controlled_execution_entries["execute_approved_knowledge_dead_letter_actions"]["execution_contract"]["contract_name"] == "execute_approved_knowledge_dead_letter_actions_v1"
    assert controlled_execution_entries["execute_approved_knowledge_dead_letter_actions"]["operator_surface"]["tool_access"] == "approval_gated_write"
    assert controlled_execution_entries["cancel_parent_write_request"]["execution_contract"]["contract_name"] == "control_plane_write_request_cancellation_v1"
    assert controlled_execution_entries["cancel_parent_write_request"]["operator_surface"]["tool_access"] == "governance_write"


def test_parent_side_effect_approval_tool_advertises_shared_contract():
    result = catalog_module.build_tool_catalog()

    approval_entry = {
        tool["name"]: tool
        for tool in result["tools"]
        if tool["name"] == "request_parent_side_effect_approval"
    }["request_parent_side_effect_approval"]

    assert approval_entry["shared_contract"]["contract_name"] == "parent_side_effect_approval_bundle_v1"
    assert approval_entry["operator_surface"] == {
        "tool_name": "request_parent_side_effect_approval",
        "tool_access": "approval_request",
        "contract_name": "parent_side_effect_approval_bundle_v1",
    }


def test_remaining_read_tools_advertise_stable_shared_contracts():
    result = catalog_module.build_tool_catalog()

    expectations = {
        "taskforge_daily_review": {
            "contract_name": "taskforge_daily_review_v1",
            "payload_modes": ["daily_review"],
            "required_fields": ["status", "generated_at", "summary", "daily_loop"],
        },
        "taskforge_project_controls": {
            "contract_name": "taskforge_project_controls_v1",
            "payload_modes": ["project_controls"],
            "required_fields": ["status", "items", "count"],
        },
        "taskforge_control_history": {
            "contract_name": "taskforge_control_history_v1",
            "payload_modes": ["control_history"],
            "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        },
        "taskforge_governance_snapshot": {
            "contract_name": "taskforge_governance_snapshot_v1",
            "payload_modes": ["governance_snapshot"],
            "required_fields": ["status", "governance_score", "project_controls", "run_count"],
        },
        "taskforge_autopilot_history": {
            "contract_name": "taskforge_autopilot_history_v1",
            "payload_modes": ["autopilot_history"],
            "required_fields": ["status", "generated_at", "scope", "summary", "runs"],
        },
        "taskforge_today_plan": {
            "contract_name": "taskforge_today_plan_v1",
            "payload_modes": ["today_plan"],
            "required_fields": ["status", "generated_at", "execution_queue", "focus_budget", "commitment_summary"],
        },
        "taskforge_reminders": {
            "contract_name": "taskforge_reminders_v1",
            "payload_modes": ["reminders"],
            "required_fields": ["status", "generated_at", "summary", "reminders", "escalations"],
        },
        "taskforge_control_actions": {
            "contract_name": "taskforge_control_actions_v1",
            "payload_modes": ["control_actions"],
            "required_fields": ["status", "generated_at", "actions", "summary"],
        },
        "taskforge_control_remediation": {
            "contract_name": "taskforge_control_remediation_v1",
            "payload_modes": ["control_remediation"],
            "required_fields": ["status", "generated_at", "hooks", "summary"],
        },
        "taskforge_project_feedback_preview": {
            "contract_name": "taskforge_project_feedback_preview_v1",
            "payload_modes": ["project_feedback_preview"],
            "required_fields": ["status", "generated_at", "governance_score", "items", "apply_updates"],
        },
        "taskforge_inbox_batch_preview": {
            "contract_name": "taskforge_inbox_batch_preview_v1",
            "payload_modes": ["inbox_batch_preview"],
            "required_fields": ["status", "generated_at", "summary", "decisions"],
        },
        "youtube_intake_review": {
            "contract_name": "youtube_intake_review_v1",
            "payload_modes": ["youtube_intake_review"],
            "required_fields": ["status", "generated_at", "summary", "latest_runs", "recent_video_outcomes"],
        },
        "youtube_receipts": {
            "contract_name": "youtube_receipts_v1",
            "payload_modes": ["youtube_receipts"],
            "required_fields": ["status", "receipt_count", "receipts", "summary"],
        },
        "wealthpulse_review": {
            "contract_name": "wealthpulse_review_v1",
            "payload_modes": ["wealthpulse_review"],
            "required_fields": ["status", "generated_at", "since_days", "portfolio", "summary", "activity"],
        },
    }

    entries = {tool["name"]: tool for tool in result["tools"] if tool["name"] in expectations}
    assert set(entries) == set(expectations)

    for tool_name, expectation in expectations.items():
        entry = entries[tool_name]
        contract_name = expectation["contract_name"]
        assert result["shared_contracts"][contract_name] == {
            "contract_name": contract_name,
            "payload_modes": expectation["payload_modes"],
            "required_fields": expectation["required_fields"],
                **(
                    {"operator_summary_fields": expectation["required_fields"]}
                    if tool_name in {"taskforge_control_history", "taskforge_control_actions", "taskforge_control_remediation"}
                    else {}
                ),
            "shared_consumers": ["control_plane", "smoke_client", "external_client"],
        }
        assert entry["contract"] == contract_name
        assert entry["shared_contract"] == result["shared_contracts"][contract_name]
        assert entry["operator_surface"] == {
            "tool_name": tool_name,
            "tool_access": "read_only",
            "contract_name": contract_name,
        }


def test_build_subsystem_inventory_payload_is_registry_driven_and_extensible():
    result = catalog_module.build_subsystem_inventory_payload(
        registry_payload={
            "contract_name": "control_plane_subsystem_registry_v1",
            "subsystems": [
                {
                    "subsystem_id": "fake.ops",
                    "display_name": "Fake Ops",
                    "lifecycle_state": "active",
                    "domain_surfaces": ["fake"],
                    "status_entry_tools": ["control_plane_about"],
                    "capability_entry_tools": ["action_catalog"],
                    "write_lanes": [],
                    "risk_policy_ref": "control_plane_capability_policy_v1#read_mostly",
                    "operator_profiles": ["primary_operator"],
                    "health_signals": ["fake_health"],
                    "non_goals": [],
                }
            ],
            "shared_consumers": ["control_plane"],
        }
    )

    assert result["contract_name"] == "control_plane_subsystem_registry_v1"
    assert result["subsystems"][0]["subsystem_id"] == "fake.ops"
    assert result["subsystems"][0]["discovery_state"] == "available"
    assert result["subsystems"][0]["available_status_entry_tools"] == ["control_plane_about"]


def test_build_action_catalog_payload_marks_profile_safe_actions_and_write_risk():
    result = catalog_module.build_action_catalog_payload()
    capabilities = {item["tool_name"]: item for item in result["capabilities"]}
    safe_tool_names = {item["tool_name"] for item in result["next_safe_actions"]}

    assert result["contract_name"] == "control_plane_action_catalog_v1"
    assert result["capability_gate_summary"]
    gate_by_tool = {item["tool_name"]: item for item in result["capability_gate_summary"]}
    assert "execute_approved_hotlist_intake" not in safe_tool_names
    assert "execute_approved_world_intelligence_governance_actions" not in safe_tool_names
    assert "record_world_intelligence_feedback" not in safe_tool_names
    assert capabilities["record_world_intelligence_feedback"]["contract_type"] == "append_only_write"
    assert capabilities["record_world_intelligence_feedback"]["risk_level"] == "L1"
    assert capabilities["record_knowledge_feedback"]["contract_type"] == "append_only_write"
    assert capabilities["record_knowledge_feedback"]["risk_level"] == "L1"
    assert capabilities["execute_approved_hotlist_intake"]["requires_preview"] is True
    assert capabilities["execute_approved_hotlist_intake"]["gate_state"] != "allowed"
    assert gate_by_tool["execute_approved_hotlist_intake"]["gate_state"] in {
        "hidden_by_profile",
        "requires_approval",
    }
    assert capabilities["execute_approved_hotlist_intake"]["produces_receipt"] is True
    assert capabilities["execute_approved_hotlist_intake"]["receipt_tool"] == "inspect_hotlist_intake_receipts"
    assert capabilities["execute_approved_world_intelligence_governance_actions"]["receipt_tool"] == (
        "inspect_world_intelligence_governance_action_receipts"
    )
    assert capabilities["execute_approved_knowledge_governance_decisions"]["receipt_tool"] == (
        "inspect_knowledge_governance_receipts"
    )
    assert capabilities["execute_approved_knowledge_merge_actions"]["risk_level"] == "L2"
    assert capabilities["execute_approved_knowledge_merge_actions"]["requires_approval"] is True
    assert capabilities["execute_approved_knowledge_merge_actions"]["approval_tool"] == (
        "preview_knowledge_merge_actions"
    )
    assert capabilities["execute_approved_knowledge_merge_actions"]["produces_receipt"] is True
    assert capabilities["execute_approved_knowledge_merge_actions"]["receipt_tool"] == (
        "inspect_knowledge_merge_action_receipts"
    )


def test_hermes_operator_is_single_mixed_cockpit_profile():
    catalog = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )
    tool_names = {tool["name"] for tool in catalog["tools"]}

    assert {
        "command_center_bundle",
        "session_start_bundle",
        "hotlist_radar_pack",
        "world_intelligence_frontdoor_bundle",
        "knowledge_frontdoor_bundle",
        "content_headline_candidates",
        "content_headline_draft_context",
        "preview_hotlist_intake",
        "preview_world_intelligence_governance_actions",
        "preview_world_intelligence_batch_actions",
        "preview_knowledge_governance_decisions",
        "preview_knowledge_dead_letter_actions",
        "preview_knowledge_merge_actions",
        "record_world_intelligence_feedback",
        "world_intelligence_mark_read",
        "execute_approved_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_batch_actions",
        "execute_approved_knowledge_governance_decisions",
        "execute_approved_knowledge_merge_actions",
        "record_knowledge_feedback",
        "content_headline_project_create",
        "content_headline_draft_record",
    } <= tool_names
    assert catalog["client_contract"]["default_cockpit_profile"] == "hermes_operator"

    action_catalog = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes",
    )
    safe_tool_names = {item["tool_name"] for item in action_catalog["next_safe_actions"]}
    assert not {
        tool_name
        for tool_name in safe_tool_names
        if tool_name.startswith(("execute", "record", "publish", "upsert"))
    }
    gates = {item["tool_name"]: item for item in action_catalog["capability_gate_summary"]}
    assert gates["content_headline_project_create"]["gate_state"] == "input_required"
    assert gates["content_headline_draft_record"]["gate_state"] == "input_required"


def test_agent_cockpit_human_consumption_contracts_are_l0_read_only():
    result = catalog_module.build_tool_catalog()
    entries = {tool["name"]: tool for tool in result["tools"]}

    expected_contracts = {
        "agent_cockpit_operator_brief": "agent_cockpit_operator_brief_v1",
        "agent_cockpit_action_plan_preview": "agent_cockpit_action_plan_preview_v1",
        "agent_cockpit_permission_explain": "agent_cockpit_permission_explain_v1",
    }
    for tool_name, contract_name in expected_contracts.items():
        assert entries[tool_name]["risk_level"] == "L0"
        assert entries[tool_name]["operator_surface"] == {
            "tool_name": tool_name,
            "tool_access": "read_only",
            "contract_name": contract_name,
        }
        assert result["shared_contracts"][contract_name]["contract_name"] == contract_name

    assert result["shared_contracts"]["agent_cockpit_operator_brief_v1"]["required_fields"] == [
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
    ]
    assert result["shared_contracts"]["agent_cockpit_action_plan_preview_v1"]["required_fields"] == [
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
    ]
    assert result["shared_contracts"]["agent_cockpit_permission_explain_v1"]["required_fields"] == [
        "status",
        "contract_name",
        "session_context",
        "allowed_now",
        "needs_input",
        "needs_confirmation",
        "hidden_or_unavailable",
        "dangerous_or_forbidden",
        "switching_profile_guidance",
    ]


def test_build_action_catalog_payload_exposes_workflow_chain_without_recommending_execute():
    result = catalog_module.build_action_catalog_payload(
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
    )
    capabilities = {item["tool_name"]: item for item in result["capabilities"]}
    safe_tool_names = {item["tool_name"] for item in result["next_safe_actions"]}

    assert capabilities["preview_hotlist_intake"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_hotlist_intake"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_hotlist_intake"]["requires_preview"] is True
    assert capabilities["execute_approved_hotlist_intake"]["requires_approval"] is True
    assert capabilities["execute_approved_hotlist_intake"]["discovery_state"] == "requires_approval"
    assert capabilities["execute_approved_hotlist_intake"]["gate_state"] == "requires_approval"
    assert capabilities["record_world_intelligence_feedback"]["gate_state"] == "identity_required"
    assert capabilities["record_knowledge_feedback"]["gate_state"] == "identity_required"
    assert capabilities["preview_hotlist_intake"]["gate_state"] in {"allowed", "input_required"}
    assert result["gate_summary_by_state"]["requires_approval"] >= 1
    assert {
        item["tool_name"] for item in result["identity_required_capabilities"]
    } >= {"record_world_intelligence_feedback", "record_knowledge_feedback"}
    assert "execute_approved_hotlist_intake" not in safe_tool_names
    assert "execute_approved_world_intelligence_governance_actions" not in safe_tool_names
    # workflow_operator sees all three knowledge_merge tools
    assert capabilities["preview_knowledge_merge_actions"]["current_profile_allowed"] is True
    assert capabilities["inspect_knowledge_merge_action_receipts"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_knowledge_merge_actions"]["current_profile_allowed"] is True
    assert capabilities["execute_approved_knowledge_merge_actions"]["requires_approval"] is True
    # Hermes profile is a full business cockpit, but write execution stays gated.
    hermes_result = catalog_module.build_action_catalog_payload(
        capability_profile="hermes_operator",
        cockpit_name="local_operator",
    )
    hermes_capabilities = {item["tool_name"]: item for item in hermes_result["capabilities"]}
    assert "preview_knowledge_merge_actions" in hermes_capabilities
    assert "inspect_knowledge_merge_action_receipts" in hermes_capabilities
    assert "execute_approved_knowledge_merge_actions" in hermes_capabilities
    assert hermes_capabilities["execute_approved_knowledge_merge_actions"]["current_profile_allowed"] is True
    assert hermes_capabilities["execute_approved_knowledge_merge_actions"]["gate_state"] == "requires_approval"
    assert hermes_capabilities["world_intelligence_mark_read"]["current_profile_allowed"] is True
    assert hermes_capabilities["world_intelligence_mark_read"]["contract_type"] == "controlled_write_like"
    assert hermes_capabilities["world_intelligence_mark_read"]["risk_level"] == "L1"


def test_hermes_profile_exposes_current_cognition_ops_tools_and_hides_future_placeholders():
    result = catalog_module.build_tool_catalog(
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        principal_id="hermes",
        session_id="session-hermes-ops",
    )
    tool_names = {tool["name"] for tool in result["tools"]}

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


def test_catalog_does_not_advertise_legacy_direct_ckr_merge_tool():
    result = catalog_module.build_tool_catalog(
        capability_profile="diagnostic_operator",
        cockpit_name="codex_cli",
        principal_id="codex",
        session_id="session-codex-legacy-check",
    )

    tool_names = {tool["name"] for tool in result["tools"]}

    assert "apply_ckr_merge" not in tool_names


def test_build_action_catalog_payload_classifies_topic_research_write_like_tools():
    result = catalog_module.build_action_catalog_payload(
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
    )
    capabilities = {item["tool_name"]: item for item in result["capabilities"]}
    safe_tool_names = {item["tool_name"] for item in result["next_safe_actions"]}

    assert capabilities["upsert_topic_watchlist"]["contract_type"] == "controlled_write_like"
    assert capabilities["upsert_topic_watchlist"]["current_profile_allowed"] is True
    assert capabilities["upsert_topic_watchlist"]["gate_state"] == "identity_required"
    assert capabilities["upsert_topic_watchlist"]["writes_fact_store"] is True
    assert capabilities["execute_topic_research"]["current_profile_allowed"] is True
    assert capabilities["execute_topic_research"]["gate_state"] == "requires_preview"
    assert capabilities["execute_topic_research"]["writes_fact_store"] is True
    assert capabilities["execute_topic_research"]["stages_kb_candidates"] is True
    assert capabilities["execute_monthly_topic_landscape"]["current_profile_allowed"] is True
    assert capabilities["execute_monthly_topic_landscape"]["gate_state"] == "requires_preview"
    assert capabilities["execute_monthly_topic_landscape"]["writes_fact_store"] is True
    assert capabilities["publish_topic_research_report"]["current_profile_allowed"] is True
    assert capabilities["publish_topic_research_report"]["risk_level"] == "L2"
    assert capabilities["publish_topic_research_report"]["requires_approval"] is True
    assert capabilities["publish_topic_research_report"]["gate_state"] == "requires_approval"
    assert capabilities["cancel_parent_write_request"]["requires_pending_request_context"] is True
    assert not {"upsert_topic_watchlist", "execute_topic_research", "publish_topic_research_report"} & safe_tool_names
    assert {
        item["tool_name"] for item in result["blocked_write_capabilities"]
    } >= {"upsert_topic_watchlist", "execute_topic_research", "publish_topic_research_report"}


def test_topic_research_execution_contracts_expose_write_risk_semantics():
    watchlist = catalog_module.build_execution_contract_payload("upsert_topic_watchlist_v1")
    execute_research = catalog_module.build_execution_contract_payload("execute_topic_research_v1")
    monthly = catalog_module.build_execution_contract_payload("execute_monthly_topic_landscape_v1")
    publish = catalog_module.build_execution_contract_payload("publish_topic_research_report_v1")
    cancellation = catalog_module.build_execution_contract_payload("control_plane_write_request_cancellation_v1")

    assert watchlist["risk_level"] == "L1"
    assert watchlist["writes_fact_store"] is True
    assert execute_research["writes_fact_store"] is True
    assert execute_research["stages_kb_candidates"] is True
    assert monthly["writes_fact_store"] is True
    assert monthly["stages_kb_candidates"] is True
    assert publish["risk_level"] == "L2"
    assert publish["requires_explicit_approval"] is True
    assert publish["telegram_required"] is True
    assert cancellation["risk_level"] == "inherits_lane_risk"
    assert cancellation["requires_pending_request_context"] is True


def test_knowledge_material_pool_dead_letters_in_catalog():
    result = catalog_module.build_tool_catalog()
    tool_names = {tool["name"] for tool in result["tools"]}
    assert "knowledge_material_pool_dead_letters" in tool_names
    tool = [t for t in result["tools"] if t["name"] == "knowledge_material_pool_dead_letters"][0]
    assert tool["risk"] == "low"
    assert tool["risk_level"] == "L0"
    assert tool["category"] == "knowledge_base"


def test_knowledge_material_pool_dead_letters_visible_to_hermes():
    assert "knowledge_material_pool_dead_letters" in catalog_module.CONTROL_PLANE_HERMES_SCOPED_READ_TOOLS
    assert "knowledge_material_pool_dead_letters" in catalog_module.CONTROL_PLANE_PRIMARY_COCKPIT_TOOLS
    assert "knowledge_material_pool_dead_letters" in catalog_module.CONTROL_PLANE_PARAMETERIZED_READ_TOOLS


def test_knowledge_material_pool_dead_letters_contract():
    contract = catalog_module.build_shared_contract_payload(
        catalog_module.KNOWLEDGE_MATERIAL_POOL_DEAD_LETTERS_CONTRACT_NAME
    )
    assert contract["contract_name"] == "knowledge_material_pool_dead_letters_v1"
    assert contract["required_inputs"] == []
    assert "limit" in contract["optional_inputs"]
    assert "offset" in contract["optional_inputs"]
    assert "lane_filter" in contract["optional_inputs"]
    assert "failure_stage_filter" in contract["optional_inputs"]
