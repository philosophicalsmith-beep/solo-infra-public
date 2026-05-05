"""Tests for the Wave 4 command center bundle."""

from __future__ import annotations

import json
from pathlib import Path

from solo_agent.control_plane.command_center_bundle import build_command_center_bundle


def test_build_command_center_bundle_summarizes_wave4_frontdoor(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    artifact_root = tmp_path / "artifacts"
    _write_json(
        artifact_root / "web-console" / "latest-manifest.json",
        {
            "contract_name": "control_plane_web_console_manifest_v1",
            "generated_at": "2026-04-10T20:10:00+0800",
            "artifact_path": str(artifact_root / "web-console" / "manifest.json"),
        },
    )
    _write_json(
        artifact_root / "telegram-inbox" / "latest.json",
        {
            "contract_name": "control_plane_telegram_inbox_snapshot_v1",
            "generated_at": "2026-04-10T20:11:00+0800",
            "artifact_path": str(artifact_root / "telegram-inbox" / "latest.json"),
        },
    )
    _write_json(
        artifact_root / "catalog" / "latest.json",
        {
            "contract_name": "control_plane_operator_artifact_catalog_v1",
            "collected_at": "2026-04-10T20:12:00+0800",
            "artifact_path": str(artifact_root / "catalog" / "latest.json"),
        },
    )
    _write_json(
        artifact_root / "resume" / "latest.json",
        {
            "contract_name": "control_plane_operator_resume_pack_v1",
            "generated_at": "2026-04-10T20:13:00+0800",
            "artifact_path": str(artifact_root / "resume" / "latest.json"),
            "summary": {"resume_mode": "continue_cli_triage", "last_command": "review-bundle"},
        },
    )

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}, "knowledge_base": {"db_path": str(tmp_path / "knowledge.db")}},
        artifact_root=str(artifact_root),
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
        about_builder=lambda **kwargs: {
            "status": "ok",
            "active_session": {
                "contract_name": "control_plane_session_bootstrap_v1",
                "principal": {
                    "principal_id": "hermes-bot",
                    "principal_type": "operator",
                    "capability_profile": "hermes_operator",
                },
                "session": {
                    "session_id": "hermes_operator:hermes-bot",
                    "cockpit_name": "hermes_operator",
                    "transport": "mcp",
                },
                "tool_names": ["control_plane_about", "command_center_bundle"],
                "tool_count": 2,
            },
            "client_contract": {
                "capability_profiles": {"profiles": [{"profile_name": "hermes_operator"}]},
                "cockpit_registry": {"cockpits": [{"cockpit_name": "hermes_operator"}]},
            },
            "operator_surface": {"primary_operator_tools": ["control_plane_about"]},
        },
        catalog_builder=lambda **kwargs: {
            "status": "ok",
            "tool_count": 2,
            "tools": [{"name": "control_plane_about"}, {"name": "command_center_bundle"}],
        },
        gate_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"overall_status": "passed"},
        },
        actions_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"pending_approval_count": 1},
            "recommended_tools": ["inspect_parent_approval_ledger"],
            "staged_workflow_governance": {
                "status": "ok",
                "skill_name": "event-followup",
                "boundary_kind": "public_private_context_boundary",
                "operator_gate": "phase_summary_required",
                "handoff_required": True,
                "private_phase_reason": "公开信息确认后，才允许带着事件摘要进入私有历史/KB 检索",
                "phase_boundaries": [
                    {
                        "from_phase": "public_research",
                        "to_phase": "private_synthesis",
                        "approval_mode": "operator_summary",
                        "required_summary_fields": [
                            "selected_event",
                            "why_it_matters",
                            "public_evidence",
                        ],
                    }
                ],
            },
        },
        governance_handler=lambda **kwargs: {
            "status": "ok",
            "summary": {"pending_lane_count": 1},
            "recommended_focus_lane": {"lane": "taskforge_inbox_batch", "tool_name": "inspect_parent_approval_ledger"},
        },
        transcript_handler=lambda fact_db_path, limit=10, audit_handler=None: {
            "status": "ok",
            "continuation_ready_count": 1,
            "operator_resume_blocked_count": 0,
            "runs": [],
        },
        resume_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"resume_mode": "continue_cli_triage", "last_command": "review-bundle"},
        },
        knowledge_governance_handler=lambda db_path, limit=5: {
            "status": "ok",
            "summary": {"candidate_count": 2, "pending_review_count": 1},
            "items": [{"document_id": "wiki-1"}],
        },
        knowledge_frontdoor_handler=lambda runtime_config, limit=5: {
            "status": "ok",
            "summary": {
                "pending_review_count": 1,
                "recent_object_count": 2,
                "configured_capture_surface_count": 2,
                "capture_surface_count": 3,
                "primary_capture_surface": "telegram_share",
            },
            "review_queue": {
                "summary": {"item_count": 1},
                "items": [{"knowledge_id": "claim-1", "title": "CLI-first 更稳"}],
            },
            "recent_objects": {
                "items": [{"knowledge_id": "claim-1"}],
            },
            "capture_surfaces": [
                {"surface": "telegram_share"},
                {"surface": "daily_briefing_staging"},
            ],
            "recommended_actions": [
                {"surface": "review_queue", "tool_name": "command_center_bundle"},
            ],
        },
        resume_recovery_engine_handler=lambda fact_db_path, limit=5: {
            "status": "ok",
            "summary": {
                "candidate_count": 1,
                "dispatchable_count": 1,
                "continue_ready_count": 1,
                "restart_ready_count": 0,
                "restart_fallback_count": 0,
                "cooldown_count": 0,
                "manual_review_count": 0,
                "blocked_count": 0,
                "wake_request_count": 0,
            },
            "items": [
                {
                    "run_id": "run-1",
                    "lane": "continue_from_transcript",
                    "dispatch_contract": {"resume_mode": "continue_from_transcript"},
                }
            ],
            "wake_requests": [],
        },
        resume_recovery_queue_handler=lambda fact_db_path, limit=5: {
            "status": "ok",
            "summary": {"item_count": 1, "continue_ready_count": 1},
            "items": [{"run_id": "run-1", "lane": "continue_from_transcript"}],
        },
    )

    assert result["status"] == "ok"
    assert result["legacy_compatible"] is True
    assert result["domain_status_source"] == "legacy_command_center_bundle"
    assert result["session_bootstrap"]["contract_name"] == "control_plane_session_bootstrap_v1"
    assert result["capability_profiles"]["profiles"][0]["profile_name"] == "hermes_operator"
    assert result["cockpit_registry"]["cockpits"][0]["cockpit_name"] == "hermes_operator"
    assert result["subsystem_inventory"]["summary"]["subsystem_count"] >= 6
    assert result["subsystem_status_summary"]["subsystem_count"] >= 6
    assert "cognition.intelligence" in {item["subsystem_id"] for item in result["subsystem_inventory"]["subsystems"]}
    assert result["action_catalog_summary"]["capability_count"] > 0
    assert result["profile_permission_summary"]["capability_profile"] == "hermes_operator"
    assert "capability_gate_summary" in result
    assert "gate_summary_by_state" in result
    assert "blocked_write_capabilities" in result
    assert "next_required_approvals" in result
    assert "identity_required_capabilities" in result
    assert "safe_preview_capabilities" in result
    assert "operator_brief_summary" in result
    assert "human_guidance" in result
    assert "suggested_prompts" in result
    assert result["confirmation_needed_count"] > 0
    assert result["safe_to_run_count"] > 0
    assert "确认" in result["human_guidance"]["guidance"]
    forbidden_prompt_words = ("已执行", "已保存", "已发布")
    assert not any(
        forbidden in prompt
        for prompt in result["suggested_prompts"]
        for forbidden in forbidden_prompt_words
    )
    assert result["write_lane_summary"]["lane_count"] >= 1
    assert result["recovery_entrypoint_summary"]["entrypoint_count"] >= 1
    assert {
        item["tool_name"]
        for item in result["blocked_write_capabilities"]
        if item["tool_name"].startswith(("execute_", "publish_", "upsert_", "record_"))
    }
    assert "next_safe_actions" in result
    assert not {
        item["tool_name"]
        for item in result["next_safe_actions"]
        if item["tool_name"].startswith("execute_approved_")
    }
    assert result["operator_gate"]["summary"]["overall_status"] == "passed"
    assert result["operator_actions"]["recommended_tools"] == ["inspect_parent_approval_ledger"]
    assert result["operator_workflow_governance"]["operator_gate"] == "phase_summary_required"
    assert result["transcript_resume"]["continuation_ready_count"] == 1
    assert result["operator_resume"]["summary"]["resume_mode"] == "continue_cli_triage"
    assert result["knowledge_governance"]["summary"]["candidate_count"] == 2
    assert result["knowledge_frontdoor"]["summary"]["primary_capture_surface"] == "telegram_share"
    assert result["frontdoor"]["today_summary"]["pending_knowledge_reviews"] == 1
    assert result["frontdoor"]["entrypoints"][0]["tool_name"] == "command_center_bundle"
    assert result["resume_recovery_queue"]["summary"]["item_count"] == 1
    assert result["resume_recovery_engine"]["status"] == "ok"
    assert result["resume_recovery_engine"]["summary"]["candidate_count"] == 1
    assert result["resume_recovery_engine"]["items"][0]["run_id"] == "run-1"
    assert result["cockpit_artifacts"]["summary"]["available_count"] == 4
    assert {item["surface"] for item in result["cockpit_artifacts"]["items"]} == {
        "artifact_catalog",
        "resume_pack",
        "telegram_inbox",
        "web_console",
    }


def test_build_command_center_bundle_includes_fake_subsystem_without_main_flow_change(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}},
        subsystem_inventory_builder=lambda: {
            "status": "ok",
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
                    "discovery_state": "available",
                }
            ],
            "summary": {"subsystem_count": 1, "available_count": 1, "degraded_count": 0},
        },
        action_summary_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"capability_count": 1},
            "profile_permission_summary": {"capability_profile": kwargs["capability_profile"]},
            "next_safe_actions": [{"tool_name": "control_plane_about", "action_kind": "read", "risk_level": "L0"}],
        },
        knowledge_frontdoor_handler=lambda runtime_config, limit=5: {
            "status": "degraded",
            "summary": {"pending_review_count": 0, "configured_capture_surface_count": 0},
        },
    )

    assert result["subsystem_inventory"]["subsystems"][0]["subsystem_id"] == "fake.ops"
    assert result["subsystem_status_summary"]["items"][0]["subsystem_id"] == "fake.ops"
    assert result["action_catalog_summary"] == {"capability_count": 1}
    assert result["next_safe_actions"] == [
        {"tool_name": "control_plane_about", "action_kind": "read", "risk_level": "L0"}
    ]
    assert result["operator_brief_summary"]["next_safe_action_count"] == 1
    assert result["suggested_prompts"]
    assert result["gate_summary_by_state"] == {}
    assert result["blocked_write_capabilities"] == []


def test_build_command_center_bundle_degrades_transcript_resume_when_trace_schema_missing(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    artifact_root = tmp_path / "artifacts"
    _write_json(
        artifact_root / "resume" / "latest.json",
        {
            "contract_name": "control_plane_operator_resume_pack_v1",
            "generated_at": "2026-04-10T20:13:00+0800",
            "artifact_path": str(artifact_root / "resume" / "latest.json"),
        },
    )

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}},
        artifact_root=str(artifact_root),
        principal_id="hermes-bot",
        capability_profile="hermes_operator",
        cockpit_name="hermes_operator",
    )

    assert result["status"] == "ok"
    assert result["transcript_resume"]["status"] == "unavailable"
    assert result["transcript_resume"]["reason"] == "trace_schema_not_ready"
    assert result["transcript_resume"]["runs"] == []
    assert result["frontdoor"]["status"] == "attention"
    assert result["knowledge_frontdoor"]["status"] == "degraded"
    assert result["resume_recovery_queue"]["status"] == "unavailable"
    assert result["resume_recovery_queue"]["reason"] == "trace_schema_not_ready"
    assert result["resume_recovery_engine"]["status"] == "unavailable"
    assert result["resume_recovery_engine"]["reason"] == "trace_schema_not_ready"


def test_build_command_center_bundle_includes_wave5_high_frequency_surfaces(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}},
        mail_triage_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "mail_triage",
            "write_mode": "preview_only",
            "summary": {"reply_needed_count": 1},
            "recommended_next_steps": [{"tool_name": "mail_triage_status_bundle"}],
        },
        calendar_time_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "calendar_time",
            "write_mode": "read_only",
            "summary": {"event_count": 2},
            "recommended_next_steps": [{"tool_name": "calendar_time_status_bundle"}],
        },
        lifelog_skill_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "lifelog_skill",
            "write_mode": "read_only",
            "summary": {"entry_count": 3},
            "recommended_next_steps": [{"tool_name": "lifelog_skill_status_bundle"}],
        },
        actuation_status_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"adapter_count": 1, "recent_receipt_count": 0, "recovery_pending_count": 0},
            "recommended_tools": ["execute_actuation_adapter"],
        },
    )

    assert result["actuation_summary"]["summary"] == {
        "adapter_count": 1,
        "recent_receipt_count": 0,
        "recovery_pending_count": 0,
    }
    assert result["high_frequency_surfaces"]["summary"] == {
        "available_count": 3,
        "surface_count": 3,
    }
    assert {item["surface"] for item in result["high_frequency_surfaces"]["items"]} == {
        "mail_triage",
        "calendar_time",
        "lifelog_skill",
    }
    assert result["high_frequency_surfaces"]["items"][0]["recommended_next_steps_count"] == 1
    assert "execute_actuation_adapter" in result["recommended_tools"]


def test_build_command_center_bundle_includes_wave7_module_completion_surfaces(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}},
        lifelog_review_hub_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "lifelog_review_hub",
            "summary": {"skill_entry_count": 1},
            "recommended_next_steps": [{"tool_name": "lifelog_review_hub_bundle"}],
        },
        netweave_operator_review_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "netweave_operator_review",
            "summary": {"total_contacts": 2},
            "recommended_next_steps": [{"tool_name": "netweave_operator_review_bundle"}],
        },
        actuation_status_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "summary": {"adapter_count": 1, "recent_receipt_count": 0, "recovery_pending_count": 0},
            "recommended_tools": ["execute_actuation_adapter"],
        },
    )

    assert result["module_completion_surfaces"]["summary"] == {
        "available_count": 4,
        "surface_count": 4,
    }
    assert {item["surface"] for item in result["module_completion_surfaces"]["items"]} == {
        "lifelog_review_hub",
        "netweave_operator_review",
        "wealthpulse_review",
        "youtube_intake_review",
    }


def test_build_command_center_bundle_includes_three_layer_frontdoor_bundles(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")

    result = build_command_center_bundle(
        runtime_config={"state": {"fact_db": fact_db_path}, "knowledge_base": {"db_path": str(tmp_path / "knowledge.db")}},
        hotlist_status_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "hotlist_status",
            "write_mode": "read_only",
            "summary": {"freshness_state": "fresh", "item_count": 2, "source_site_count": 2, "anomaly_count": 0},
            "source_sites": [{"site_name": "澎湃"}],
            "anomalies": [],
            "recent_samples": [{"title_original": "热点样本"}],
        },
        world_intelligence_frontdoor_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "world_intelligence_frontdoor",
            "write_mode": "read_only",
            "summary": {
                "raw_item_count": 5,
                "event_count": 3,
                "stable_count": 1,
                "provisional_count": 1,
                "merged_count": 1,
                "duplicate_candidate_count": 1,
                "suggestion_count": 1,
            },
            "duplicate_candidates": [{"candidate_id": "cand-1"}],
            "suggestions": [{"suggestion_id": "sugg-1"}],
            "worker_backlog": {"pending_count": 1, "claimed_count": 0, "dead_letter_count": 0},
            "latest_high_value_events": [{"event_id": "wi-1"}],
            "merge_health": {"recent_manual_merge_count": 1},
        },
        knowledge_frontdoor_bundle_builder=lambda **kwargs: {
            "status": "ok",
            "surface": "knowledge_frontdoor",
            "write_mode": "read_only",
            "pipeline_status": {
                "inbox": {"received_count": 2},
                "extract": {"pending_count": 1, "failed_count": 0},
                "triage": {"pending_count": 1, "failed_count": 0},
                "write": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
                "index": {"pending_count": 1, "failed_count": 0},
                "ko": {"object_count": 4},
                "governance": {"candidate_count": 1},
                "wiki": {"pending_count": 0},
                "search": {"available": True},
            },
            "governance_distribution": {"candidate": 1, "under_review": 0, "promoted": 2, "held": 1, "rejected": 0},
            "processing_backlog": {"pending_count": 2, "failed_count": 0, "dead_letter_count": 0},
            "latest_knowledge_objects": [{"knowledge_id": "ko-1"}],
            "search_availability": {"status": "available"},
        },
    )

    assert result["hotlist_status_bundle"]["summary"]["item_count"] == 2
    assert result["world_intelligence_frontdoor_bundle"]["summary"]["duplicate_candidate_count"] == 1
    assert result["knowledge_frontdoor_bundle"]["governance_distribution"]["promoted"] == 2
    assert result["frontdoor"]["today_summary"]["hotlist_freshness_state"] == "fresh"
    assert result["frontdoor"]["today_summary"]["world_intelligence_event_count"] == 3
    assert result["frontdoor"]["today_summary"]["knowledge_pending_count"] == 2
    entry_sections = {item["section"] for item in result["frontdoor"]["entrypoints"]}
    assert {
        "hotlist_status_bundle.summary",
        "world_intelligence_frontdoor_bundle.latest_high_value_events",
        "knowledge_frontdoor_bundle.latest_knowledge_objects",
    } <= entry_sections


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
