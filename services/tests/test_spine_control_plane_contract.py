"""Spine control-plane contract tests."""

from services.spine.control_plane_contract import (
    CONTROL_PLANE_BOUNDARY_MODE,
    CONTROL_PLANE_CAPABILITY_POLICY_CONTRACT_NAME,
    CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS,
    CONTROL_PLANE_DEFAULT_ACCESS,
    CONTROL_PLANE_FORBIDDEN_CAPABILITIES,
    CONTROL_PLANE_PARENT_KB_RECONCILE_OPERATIONS,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
    CONTROL_PLANE_PARENT_SIDE_EFFECT_STAGES,
    CONTROL_PLANE_QUOTA_REGISTRY_CONTRACT_NAME,
    CONTROL_PLANE_TASKFORGE_INBOX_BATCH_OPERATIONS,
    build_control_plane_action_catalog_contract,
    build_control_plane_capability_policy,
    build_control_plane_parent_side_effect_approval_request,
    build_control_plane_parent_side_effect_approval_verdict,
    build_control_plane_parent_side_effect_execution_lease,
    build_control_plane_quota_registry,
    build_control_plane_session_start_contract,
    build_control_plane_subsystem_registry,
    build_control_plane_write_lane_inventory,
)


def test_build_control_plane_capability_policy_returns_authoritative_payload():
    result = build_control_plane_capability_policy(
        primary_consumption_surface="control_plane",
        risk_levels=["low"],
        risk_tiers=["L0"],
        tool_count=41,
    )

    assert result == {
        "contract_name": CONTROL_PLANE_CAPABILITY_POLICY_CONTRACT_NAME,
        "primary_consumption_surface": "control_plane",
        "default_access": CONTROL_PLANE_DEFAULT_ACCESS,
        "boundary_mode": CONTROL_PLANE_BOUNDARY_MODE,
        "controlled_execution_tools": list(CONTROL_PLANE_CONTROLLED_EXECUTION_TOOLS),
        "forbidden_capabilities": list(CONTROL_PLANE_FORBIDDEN_CAPABILITIES),
        "risk_levels": ["low"],
        "risk_tiers": ["L0"],
        "tool_count": 41,
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def test_build_control_plane_quota_registry_returns_bounded_execution_budget():
    result = build_control_plane_quota_registry()

    assert result == {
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
            },
        },
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
}


def test_build_control_plane_quota_registry_omits_retired_daily_briefing_surface():
    result = build_control_plane_quota_registry()

    assert "daily_briefing_dry_run" not in result["bounded_execution"]


def test_build_control_plane_write_lane_inventory_includes_v2_maintenance_lanes():
    result = build_control_plane_write_lane_inventory()

    lanes = {lane["lane"]: lane for lane in result["lanes"]}

    assert lanes["world_intelligence_governance_actions"] == {
        "lane": "world_intelligence_governance_actions",
        "risk_level": "L2",
        "approval_mode": "explicit_approval",
        "approval_tool": "preview_world_intelligence_governance_actions",
        "execute_tool": "execute_approved_world_intelligence_governance_actions",
        "inspect_tools": ["inspect_world_intelligence_governance_action_receipts"],
        "approval_contracts": ["preview_world_intelligence_governance_actions_v1"],
        "execution_contract": "execute_approved_world_intelligence_governance_actions_v1",
        "receipt_contract": "inspect_world_intelligence_governance_action_receipts_v1",
    }
    assert lanes["world_intelligence_batch_actions"] == {
        "lane": "world_intelligence_batch_actions",
        "risk_level": "L1",
        "approval_mode": "explicit_confirmation",
        "approval_tool": "",
        "preview_tool": "preview_world_intelligence_batch_actions",
        "execute_tool": "execute_approved_world_intelligence_batch_actions",
        "inspect_tools": ["inspect_world_intelligence_batch_action_receipts"],
        "approval_contracts": [],
        "execution_contract": "execute_approved_world_intelligence_batch_actions_v1",
        "receipt_contract": "inspect_world_intelligence_batch_action_receipts_v1",
    }
    assert lanes["world_intelligence_feedback"] == {
        "lane": "world_intelligence_feedback",
        "risk_level": "L1",
        "approval_mode": "append_only",
        "approval_tool": "",
        "execute_tool": "record_world_intelligence_feedback",
        "inspect_tools": ["inspect_world_intelligence_feedback_receipts"],
        "approval_contracts": [],
        "execution_contract": "world_intelligence_feedback_v1",
        "receipt_contract": "world_intelligence_feedback_v1",
    }
    assert lanes["knowledge_governance"] == {
        "lane": "knowledge_governance",
        "risk_level": "L2",
        "approval_mode": "explicit_approval",
        "approval_tool": "preview_knowledge_governance_decisions",
        "execute_tool": "execute_approved_knowledge_governance_decisions",
        "inspect_tools": ["inspect_knowledge_governance_receipts"],
        "approval_contracts": ["preview_knowledge_governance_decisions_v1"],
        "execution_contract": "execute_approved_knowledge_governance_decisions_v1",
        "receipt_contract": "inspect_knowledge_governance_receipts_v1",
    }
    assert lanes["knowledge_feedback"] == {
        "lane": "knowledge_feedback",
        "risk_level": "L1",
        "approval_mode": "append_only",
        "approval_tool": "",
        "execute_tool": "record_knowledge_feedback",
        "inspect_tools": ["knowledge_object_decision_card"],
        "approval_contracts": [],
        "execution_contract": "knowledge_feedback_v1",
        "receipt_contract": "knowledge_feedback_v1",
    }
    assert lanes["knowledge_dead_letter"] == {
        "lane": "knowledge_dead_letter",
        "risk_level": "L1",
        "approval_mode": "explicit_approval",
        "approval_tool": "preview_knowledge_dead_letter_actions",
        "execute_tool": "execute_approved_knowledge_dead_letter_actions",
        "inspect_tools": ["inspect_knowledge_dead_letter_action_receipts"],
        "approval_contracts": ["preview_knowledge_dead_letter_actions_v1"],
        "execution_contract": "execute_approved_knowledge_dead_letter_actions_v1",
        "receipt_contract": "inspect_knowledge_dead_letter_action_receipts_v1",
    }
    assert lanes["hotlist_intake"] == {
        "lane": "hotlist_intake",
        "risk_level": "L1",
        "approval_mode": "explicit_approval",
        "approval_tool": "preview_hotlist_intake",
        "execute_tool": "execute_approved_hotlist_intake",
        "inspect_tools": ["inspect_hotlist_intake_receipts"],
        "approval_contracts": ["preview_hotlist_intake_v1"],
        "execution_contract": "execute_approved_hotlist_intake_v1",
        "receipt_contract": "inspect_hotlist_intake_receipts_v1",
    }


def test_build_control_plane_subsystem_registry_returns_stable_cockpit_contract():
    result = build_control_plane_subsystem_registry()
    subsystem_ids = {item["subsystem_id"] for item in result["subsystems"]}
    serialized = str(result)

    assert result["contract_name"] == "control_plane_subsystem_registry_v1"
    assert {"control_plane.operations", "cognition.hotlist", "cognition.intelligence", "cognition.knowledge"} <= subsystem_ids
    assert {"taskforge", "heart", "spine"} <= subsystem_ids
    operations = next(item for item in result["subsystems"] if item["subsystem_id"] == "control_plane.operations")
    assert "operator_today_bundle" in operations["status_entry_tools"]
    assert "mark_test_artifact" in operations["capability_entry_tools"]
    assert "delete_data" in operations["non_goals"]
    intelligence = next(item for item in result["subsystems"] if item["subsystem_id"] == "cognition.intelligence")
    assert "views" in intelligence["domain_surfaces"]
    assert "world_intelligence_period_views_bundle" in intelligence["status_entry_tools"]
    assert "daily_brief_body" in intelligence["non_goals"]
    assert "WebUI" not in serialized
    assert "daily brief" not in serialized
    assert "writing draft" not in serialized
    for subsystem in result["subsystems"]:
        assert subsystem["risk_policy_ref"]
        assert subsystem["status_entry_tools"] or subsystem["non_goals"]


def test_build_control_plane_action_catalog_contract_defines_required_capability_fields():
    result = build_control_plane_action_catalog_contract()

    assert result["contract_name"] == "control_plane_action_catalog_v1"
    assert set(result["capability_fields"]) == {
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
    }
    assert result["safe_action_policy"]["l1_l2_execute_recommendable"] is False


def test_build_control_plane_session_start_contract_names_required_sections():
    result = build_control_plane_session_start_contract()

    assert result["contract_name"] == "control_plane_session_start_bundle_v1"
    assert {
        "session_bootstrap",
        "subsystem_inventory",
        "action_catalog_summary",
        "profile_permission_summary",
        "operator_gate_summary",
        "next_safe_actions",
    } <= set(result["required_sections"])
    assert result["risk_boundary"]["write_tools"] == "discoverable_but_not_recommendable"


def test_build_control_plane_parent_side_effect_approval_request_returns_authoritative_payload():
    result = build_control_plane_parent_side_effect_approval_request(
        parent_run_id="run-parent-1",
        requested_side_effects=["publish", "readback"],
        readiness_snapshot={"status": "ok"},
        requested_budget={"publish_count": 3},
        observed_budget={"would_publish_count": 3},
        commit_state={"publish_ready": True},
    )

    assert result == {
        "contract_name": CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_REQUEST_CONTRACT_NAME,
        "lane": "parent_side_effects",
        "request_id": "",
        "parent_run_id": "run-parent-1",
        "requested_side_effects": ["publish", "readback"],
        "readiness_snapshot": {"status": "ok"},
        "requested_budget": {"publish_count": 3},
        "observed_budget": {"would_publish_count": 3},
        "commit_state": {"publish_ready": True},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def test_build_control_plane_parent_side_effect_approval_verdict_returns_authoritative_payload():
    approval_request = {
        "parent_run_id": "run-parent-1",
        "requested_side_effects": ["publish", "readback"],
    }

    result = build_control_plane_parent_side_effect_approval_verdict(
        approval_request=approval_request,
        verdict="approved",
        reason_codes=[],
        approved_side_effects=["publish", "readback"],
        controller_verdict="continue_controlled_trial",
        reviewed_at="2026-04-04T11:00:00+08:00",
    )

    assert result == {
        "contract_name": CONTROL_PLANE_PARENT_SIDE_EFFECT_APPROVAL_VERDICT_CONTRACT_NAME,
        "lane": "parent_side_effects",
        "request_id": "",
        "parent_run_id": "run-parent-1",
        "requested_side_effects": ["publish", "readback"],
        "approved_side_effects": ["publish", "readback"],
        "verdict": "approved",
        "reason_codes": [],
        "controller_verdict": "continue_controlled_trial",
        "reviewed_at": "2026-04-04T11:00:00+08:00",
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }


def test_build_control_plane_parent_side_effect_execution_lease_returns_authoritative_payload():
    approval_request = {
        "parent_run_id": "run-parent-1",
        "requested_side_effects": ["publish", "readback"],
    }
    approval_verdict = {
        "approved_side_effects": ["publish", "readback"],
    }

    result = build_control_plane_parent_side_effect_execution_lease(
        approval_request=approval_request,
        approval_verdict=approval_verdict,
        lease_id="lease-1",
        lease_status="active",
        issued_at="2026-04-04T11:00:00+08:00",
        expires_at="2026-04-04T11:20:00+08:00",
        remaining_budget={"publish_count": 3},
    )

    assert result == {
        "contract_name": CONTROL_PLANE_PARENT_SIDE_EFFECT_EXECUTION_LEASE_CONTRACT_NAME,
        "lane": "parent_side_effects",
        "request_id": "",
        "lease_id": "lease-1",
        "lease_status": "active",
        "parent_run_id": "run-parent-1",
        "requested_side_effects": ["publish", "readback"],
        "approved_side_effects": ["publish", "readback"],
        "issued_at": "2026-04-04T11:00:00+08:00",
        "expires_at": "2026-04-04T11:20:00+08:00",
        "remaining_budget": {"publish_count": 3},
        "shared_consumers": ["control_plane", "smoke_client", "external_client"],
    }
