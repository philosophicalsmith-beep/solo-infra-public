"""Read-only command center bundle with Wave 5 frontdoor summary."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sqlite3

from solo_agent.control_plane.catalog import (
    build_about_payload,
    build_cockpit_human_guidance_summary_payload,
    build_session_action_summary_payload,
    build_subsystem_inventory_payload,
    build_tool_catalog,
    build_write_lane_inventory_payload,
)
from solo_agent.control_plane.session_scope import default_artifact_root, resolve_fact_db_path


DEFAULT_COMMAND_CENTER_PRINCIPAL = "hermes-bot"
DEFAULT_COMMAND_CENTER_PROFILE = "hermes_operator"
DEFAULT_COMMAND_CENTER_COCKPIT = "hermes_operator"
DEFAULT_ARTIFACT_SPECS = (
    {"surface": "web_console", "relative_path": "web-console/latest-manifest.json"},
    {"surface": "telegram_inbox", "relative_path": "telegram-inbox/latest.json"},
    {"surface": "artifact_catalog", "relative_path": "catalog/latest.json"},
    {"surface": "resume_pack", "relative_path": "resume/latest.json"},
)


def build_command_center_bundle(
    *,
    runtime_config: dict | None = None,
    artifact_root: str = "",
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    limit: int = 5,
    max_gap_hours: int = 28,
    about_builder=None,
    catalog_builder=None,
    gate_handler=None,
    actions_handler=None,
    governance_handler=None,
    transcript_handler=None,
    resume_bundle_builder=None,
    hotlist_status_bundle_builder=None,
    world_intelligence_frontdoor_bundle_builder=None,
    knowledge_governance_handler=None,
    knowledge_frontdoor_handler=None,
    knowledge_frontdoor_bundle_builder=None,
    resume_recovery_queue_handler=None,
    resume_recovery_engine_handler=None,
    actuation_status_bundle_builder=None,
    mail_triage_bundle_builder=None,
    calendar_time_bundle_builder=None,
    lifelog_skill_bundle_builder=None,
    lifelog_review_hub_bundle_builder=None,
    netweave_operator_review_bundle_builder=None,
    subsystem_inventory_builder=None,
    action_summary_builder=None,
) -> dict:
    """Build a read-only command center frontdoor bundle."""
    config = dict(runtime_config or {})
    fact_db_path = resolve_fact_db_path(config)
    resolved_artifact_root = str(artifact_root or "").strip() or (
        default_artifact_root(fact_db_path) if fact_db_path else ""
    )
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    generated_at = datetime.now().astimezone().replace(microsecond=0).isoformat()
    about_payload = (about_builder or build_about_payload)(
        fact_db_path=fact_db_path,
        artifact_root=resolved_artifact_root,
        **scope,
    )
    catalog_payload = (catalog_builder or build_tool_catalog)(**scope)
    active_session = dict((about_payload.get("active_session") or catalog_payload.get("active_session") or {}) or {})
    client_contract = dict((about_payload.get("client_contract") or catalog_payload.get("client_contract") or {}) or {})
    subsystem_inventory = (subsystem_inventory_builder or build_subsystem_inventory_payload)()
    action_summary = (action_summary_builder or build_session_action_summary_payload)(
        capability_profile=scope["capability_profile"],
        cockpit_name=scope["cockpit_name"],
        principal_id=scope["principal_id"],
        session_id=scope["session_id"],
    )

    operator_gate = _build_operator_gate(
        runtime_config=config,
        scope=scope,
        max_gap_hours=max_gap_hours,
        gate_handler=gate_handler,
        fact_db_path=fact_db_path,
    )
    operator_actions = _build_operator_actions(
        runtime_config=config,
        limit=limit,
        actions_handler=actions_handler,
        fact_db_path=fact_db_path,
    )
    batch_governance = _build_batch_governance(
        runtime_config=config,
        limit=limit,
        governance_handler=governance_handler,
        fact_db_path=fact_db_path,
    )
    transcript_resume = _build_transcript_resume(
        fact_db_path=fact_db_path,
        limit=limit,
        transcript_handler=transcript_handler,
    )
    operator_resume = _build_operator_resume(
        runtime_config=config,
        scope=scope,
        resume_bundle_builder=resume_bundle_builder,
        fact_db_path=fact_db_path,
        artifact_root=resolved_artifact_root,
    )
    hotlist_status_bundle = _build_hotlist_status_bundle(
        runtime_config=config,
        limit=limit,
        hotlist_status_bundle_builder=hotlist_status_bundle_builder,
        fact_db_path=fact_db_path,
    )
    world_intelligence_frontdoor_bundle = _build_world_intelligence_frontdoor_bundle(
        runtime_config=config,
        limit=limit,
        world_intelligence_frontdoor_bundle_builder=world_intelligence_frontdoor_bundle_builder,
        fact_db_path=fact_db_path,
    )
    knowledge_governance = _build_knowledge_governance(
        runtime_config=config,
        knowledge_governance_handler=knowledge_governance_handler,
    )
    knowledge_frontdoor = _build_knowledge_frontdoor(
        runtime_config=config,
        knowledge_frontdoor_handler=knowledge_frontdoor_handler,
        limit=limit,
    )
    knowledge_frontdoor_bundle = _build_knowledge_frontdoor_bundle(
        runtime_config=config,
        limit=limit,
        knowledge_frontdoor_bundle_builder=knowledge_frontdoor_bundle_builder,
        fact_db_path=fact_db_path,
    )
    resume_recovery_engine = _build_resume_recovery_engine(
        fact_db_path=fact_db_path,
        limit=limit,
        resume_recovery_engine_handler=resume_recovery_engine_handler,
    )
    resume_recovery_queue = _build_resume_recovery_queue(
        fact_db_path=fact_db_path,
        limit=limit,
        resume_recovery_queue_handler=resume_recovery_queue_handler,
        engine_payload=resume_recovery_engine,
    )
    cockpit_artifacts = _build_cockpit_artifacts(artifact_root=resolved_artifact_root)
    actuation_summary = _build_actuation_summary(
        runtime_config=config,
        fact_db_path=fact_db_path,
        actuation_status_bundle_builder=actuation_status_bundle_builder,
    )
    high_frequency_surfaces = _build_high_frequency_surfaces(
        runtime_config=config,
        fact_db_path=fact_db_path,
        mail_triage_bundle_builder=mail_triage_bundle_builder,
        calendar_time_bundle_builder=calendar_time_bundle_builder,
        lifelog_skill_bundle_builder=lifelog_skill_bundle_builder,
    )
    module_completion_surfaces = _build_module_completion_surfaces(
        runtime_config=config,
        fact_db_path=fact_db_path,
        lifelog_review_hub_bundle_builder=lifelog_review_hub_bundle_builder,
        netweave_operator_review_bundle_builder=netweave_operator_review_bundle_builder,
    )
    frontdoor = _build_frontdoor(
        operator_gate=operator_gate,
        hotlist_status_bundle=hotlist_status_bundle,
        world_intelligence_frontdoor_bundle=world_intelligence_frontdoor_bundle,
        knowledge_frontdoor=knowledge_frontdoor,
        knowledge_frontdoor_bundle=knowledge_frontdoor_bundle,
        resume_recovery_engine=resume_recovery_engine,
        high_frequency_surfaces=high_frequency_surfaces,
    )
    recovery_entrypoints = {
        "status": str(resume_recovery_engine.get("status", "") or "unknown"),
        "entrypoints": [
            {
                "tool_name": "resume_recovery_engine",
                "status": str(resume_recovery_engine.get("status", "") or "unknown"),
                "reason": str(resume_recovery_engine.get("reason", "") or ""),
            }
        ],
    }
    human_guidance_summary = build_cockpit_human_guidance_summary_payload(
        action_summary=action_summary,
        session_context=scope,
        limit=limit,
    )

    return {
        "status": "ok",
        "generated_at": generated_at,
        "legacy_compatible": True,
        "domain_status_source": "legacy_command_center_bundle",
        "session_scope": scope,
        "session_bootstrap": active_session,
        "capability_profiles": dict(client_contract.get("capability_profiles", {}) or {}),
        "cockpit_registry": dict(client_contract.get("cockpit_registry", {}) or {}),
        "subsystem_inventory": subsystem_inventory,
        "subsystem_status_summary": _build_subsystem_status_summary(subsystem_inventory),
        "action_catalog_summary": dict(action_summary.get("summary", {}) or {}),
        "profile_permission_summary": dict(action_summary.get("profile_permission_summary", {}) or {}),
        "capability_gate_summary": list(action_summary.get("capability_gate_summary", []) or []),
        "gate_summary_by_state": dict(action_summary.get("gate_summary_by_state", {}) or {}),
        "blocked_write_capabilities": list(action_summary.get("blocked_write_capabilities", []) or []),
        "next_required_approvals": list(action_summary.get("next_required_approvals", []) or []),
        "identity_required_capabilities": list(action_summary.get("identity_required_capabilities", []) or []),
        "safe_preview_capabilities": list(action_summary.get("safe_preview_capabilities", []) or []),
        "operator_brief_summary": dict(human_guidance_summary.get("operator_brief_summary", {}) or {}),
        "human_guidance": dict(human_guidance_summary.get("human_guidance", {}) or {}),
        "suggested_prompts": list(human_guidance_summary.get("suggested_prompts", []) or []),
        "confirmation_needed_count": int(human_guidance_summary.get("confirmation_needed_count", 0) or 0),
        "safe_to_run_count": int(human_guidance_summary.get("safe_to_run_count", 0) or 0),
        "write_lane_summary": _build_write_lane_summary(action_summary),
        "recovery_entrypoint_summary": _build_recovery_entrypoint_summary(recovery_entrypoints),
        "next_safe_actions": list(action_summary.get("next_safe_actions", []) or []),
        "about": {
            "status": str(about_payload.get("status", "") or ""),
            "tool_count": int(about_payload.get("tool_count", 0) or 0),
            "tool_names": list(about_payload.get("tool_names", []) or []),
        },
        "catalog": {
            "status": str(catalog_payload.get("status", "") or ""),
            "tool_count": int(catalog_payload.get("tool_count", 0) or 0),
            "tool_names": [
                str(item.get("name", "") or "").strip()
                for item in list(catalog_payload.get("tools", []) or [])
                if str(item.get("name", "") or "").strip()
            ],
        },
        "operator_gate": operator_gate,
        "operator_actions": operator_actions,
        "operator_workflow_governance": dict(operator_actions.get("staged_workflow_governance", {}) or {}),
        "batch_governance": batch_governance,
        "transcript_resume": transcript_resume,
        "operator_resume": operator_resume,
        "frontdoor": frontdoor,
        "hotlist_status_bundle": hotlist_status_bundle,
        "world_intelligence_frontdoor_bundle": world_intelligence_frontdoor_bundle,
        "knowledge_governance": knowledge_governance,
        "knowledge_frontdoor": knowledge_frontdoor,
        "knowledge_frontdoor_bundle": knowledge_frontdoor_bundle,
        "resume_recovery_queue": resume_recovery_queue,
        "resume_recovery_engine": resume_recovery_engine,
        "cockpit_artifacts": cockpit_artifacts,
        "actuation_summary": actuation_summary,
        "high_frequency_surfaces": high_frequency_surfaces,
        "module_completion_surfaces": module_completion_surfaces,
        "recommended_tools": _collect_recommended_tools(
            operator_actions=operator_actions,
            batch_governance=batch_governance,
            actuation_summary=actuation_summary,
            hotlist_status_bundle=hotlist_status_bundle,
            world_intelligence_frontdoor_bundle=world_intelligence_frontdoor_bundle,
            knowledge_frontdoor_bundle=knowledge_frontdoor_bundle,
        ),
    }


def _resolve_scope(*, principal_id: str, capability_profile: str, cockpit_name: str, session_id: str) -> dict:
    resolved_principal = str(principal_id or "").strip() or DEFAULT_COMMAND_CENTER_PRINCIPAL
    resolved_profile = str(capability_profile or "").strip() or DEFAULT_COMMAND_CENTER_PROFILE
    resolved_cockpit = str(cockpit_name or "").strip() or DEFAULT_COMMAND_CENTER_COCKPIT
    resolved_session_id = str(session_id or "").strip() or f"{resolved_cockpit}:{resolved_principal}"
    return {
        "principal_id": resolved_principal,
        "capability_profile": resolved_profile,
        "cockpit_name": resolved_cockpit,
        "session_id": resolved_session_id,
    }


def _build_subsystem_status_summary(subsystem_inventory: dict) -> dict:
    subsystems = [dict(item) for item in list(subsystem_inventory.get("subsystems", []) or [])]
    return {
        "status": str(subsystem_inventory.get("status", "") or "unknown"),
        "subsystem_count": len(subsystems),
        "available_count": sum(1 for item in subsystems if item.get("discovery_state") == "available"),
        "degraded_count": sum(1 for item in subsystems if item.get("discovery_state") != "available"),
        "items": [
            {
                "subsystem_id": str(item.get("subsystem_id", "") or ""),
                "lifecycle_state": str(item.get("lifecycle_state", "") or ""),
                "discovery_state": str(item.get("discovery_state", "") or ""),
                "status_entry_tools": list(item.get("available_status_entry_tools", []) or []),
                "capability_entry_tools": list(item.get("available_capability_entry_tools", []) or []),
            }
            for item in subsystems
        ],
    }


def _build_write_lane_summary(action_summary: dict) -> dict:
    lane_inventory = build_write_lane_inventory_payload()
    lanes = [dict(item) for item in list(lane_inventory.get("lanes", []) or [])]
    blocked_tools = {
        str(item.get("tool_name", "") or "").strip()
        for item in list(action_summary.get("blocked_write_capabilities", []) or [])
        if str(item.get("tool_name", "") or "").strip()
    }
    return {
        "contract_name": str(lane_inventory.get("contract_name", "") or ""),
        "lane_count": len(lanes),
        "blocked_capability_count": len(blocked_tools),
        "lanes": [
            {
                "lane": str(item.get("lane", "") or ""),
                "risk_level": str(item.get("risk_level", "") or ""),
                "approval_mode": str(item.get("approval_mode", "") or ""),
                "execute_tool": str(item.get("execute_tool", "") or ""),
                "is_blocked_for_current_session": str(item.get("execute_tool", "") or "") in blocked_tools,
                "inspect_tools": list(item.get("inspect_tools", []) or []),
            }
            for item in lanes
        ],
    }


def _build_recovery_entrypoint_summary(recovery_entrypoints: dict) -> dict:
    entrypoints = [dict(item) for item in list(recovery_entrypoints.get("entrypoints", []) or [])]
    return {
        "status": str(recovery_entrypoints.get("status", "") or "unknown"),
        "entrypoint_count": len(entrypoints),
        "entrypoints": [
            {
                "tool_name": str(item.get("tool_name", "") or ""),
                "status": str(item.get("status", "") or ""),
                "reason": str(item.get("reason", "") or ""),
            }
            for item in entrypoints
        ],
    }


def _build_operator_gate(*, runtime_config: dict, scope: dict, max_gap_hours: int, gate_handler, fact_db_path: str) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured"}
    from solo_agent.control_plane.read_models import control_plane_operator_gate_data

    return control_plane_operator_gate_data(
        runtime_config=runtime_config,
        profile="metadata-only",
        max_gap_hours=max(int(max_gap_hours or 28), 1),
        gate_handler=gate_handler,
        **scope,
    )


def _build_operator_actions(*, runtime_config: dict, limit: int, actions_handler, fact_db_path: str) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "recommended_tools": []}
    from solo_agent.control_plane.read_models import control_plane_operator_actions_data

    return control_plane_operator_actions_data(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
        actions_handler=actions_handler,
    )


def _build_batch_governance(*, runtime_config: dict, limit: int, governance_handler, fact_db_path: str) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "recommended_tools": []}
    from solo_agent.control_plane.read_models import control_plane_batch_governance_data

    return control_plane_batch_governance_data(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
        lease_warning_minutes=30,
        governance_handler=governance_handler,
    )


def _build_transcript_resume(*, fact_db_path: str, limit: int, transcript_handler) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "runs": []}
    handler = transcript_handler
    if handler is None:
        from solo_agent.control_plane.read_models import incomplete_trace_summary as handler

    try:
        return handler(
            fact_db_path,
            limit=max(int(limit or 5), 1),
        )
    except sqlite3.OperationalError as exc:
        if "no such table: traces" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "trace_schema_not_ready",
            "runs": [],
        }


def _build_operator_resume(
    *,
    runtime_config: dict,
    scope: dict,
    resume_bundle_builder,
    fact_db_path: str,
    artifact_root: str,
) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured"}
    builder = resume_bundle_builder
    if builder is None:
        from solo_agent.control_plane.operator_cli import build_operator_resume_bundle

        builder = build_operator_resume_bundle
    return builder(
        runtime_config=runtime_config,
        write_artifact=False,
        artifact_root=str(artifact_root or "").strip(),
        **scope,
    )


def _build_hotlist_status_bundle(
    *,
    runtime_config: dict,
    limit: int,
    hotlist_status_bundle_builder,
    fact_db_path: str,
) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "summary": {"item_count": 0}}
    handler = hotlist_status_bundle_builder
    if handler is None:
        from solo_agent.control_plane.read_models import hotlist_status_bundle_data as handler

    return handler(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
    )


def _build_world_intelligence_frontdoor_bundle(
    *,
    runtime_config: dict,
    limit: int,
    world_intelligence_frontdoor_bundle_builder,
    fact_db_path: str,
) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "summary": {"item_count": 0}}
    handler = world_intelligence_frontdoor_bundle_builder
    if handler is None:
        from solo_agent.control_plane.read_models import world_intelligence_frontdoor_bundle_data as handler

    return handler(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
    )


def _build_knowledge_governance(*, runtime_config: dict, knowledge_governance_handler) -> dict:
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    if not db_path:
        return {
            "status": "unavailable",
            "reason": "knowledge_base_not_configured",
            "summary": {"candidate_count": 0},
            "items": [],
        }

    handler = knowledge_governance_handler
    if handler is None:
        from services.app.formal_knowledge_governance import execute as handler

    return handler(db_path, limit=5)


def _build_knowledge_frontdoor(*, runtime_config: dict, knowledge_frontdoor_handler, limit: int) -> dict:
    handler = knowledge_frontdoor_handler
    if handler is None:
        from services.app.knowledge_frontdoor import build_knowledge_frontdoor as handler

    return handler(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
    )


def _build_knowledge_frontdoor_bundle(
    *,
    runtime_config: dict,
    limit: int,
    knowledge_frontdoor_bundle_builder,
    fact_db_path: str,
) -> dict:
    if not fact_db_path:
        return {"status": "unavailable", "reason": "fact_db_not_configured", "summary": {"pending_count": 0}}
    handler = knowledge_frontdoor_bundle_builder
    if handler is None:
        from solo_agent.control_plane.read_models import knowledge_frontdoor_bundle_data as handler

    return handler(
        runtime_config=runtime_config,
        limit=max(int(limit or 5), 1),
    )


def _build_frontdoor(
    *,
    operator_gate: dict,
    hotlist_status_bundle: dict,
    world_intelligence_frontdoor_bundle: dict,
    knowledge_frontdoor: dict,
    knowledge_frontdoor_bundle: dict,
    resume_recovery_engine: dict,
    high_frequency_surfaces: dict,
) -> dict:
    operator_status = str(
        ((operator_gate.get("summary") or {}).get("overall_status", "") or operator_gate.get("status", "unknown"))
    ).strip() or "unknown"
    hotlist_summary = dict(hotlist_status_bundle.get("summary") or {})
    world_summary = dict(world_intelligence_frontdoor_bundle.get("summary") or {})
    knowledge_bundle_summary = dict(knowledge_frontdoor_bundle.get("summary") or {})
    knowledge_processing_backlog = dict(knowledge_frontdoor_bundle.get("processing_backlog") or {})
    pending_reviews = int(((knowledge_frontdoor.get("summary") or {}).get("pending_review_count", 0) or 0))
    configured_capture_surfaces = int(
        ((knowledge_frontdoor.get("summary") or {}).get("configured_capture_surface_count", 0) or 0)
    )
    frontdoor_status = "ok" if operator_status == "passed" else "attention"
    if configured_capture_surfaces == 0:
        frontdoor_status = "attention"
    if str(knowledge_frontdoor.get("status", "") or "unknown").strip() != "ok":
        frontdoor_status = "attention"

    return {
        "status": frontdoor_status,
        "mode": "hermes_wave8_frontdoor",
        "primary_entry": {
            "tool_name": "command_center_bundle",
            "section": "frontdoor",
        },
        "today_summary": {
            "operator_status": operator_status,
            "hotlist_freshness_state": str(hotlist_summary.get("freshness_state", "") or "unknown").strip() or "unknown",
            "hotlist_freshness_status": str(hotlist_summary.get("freshness_state", "") or "unknown").strip() or "unknown",
            "hotlist_item_count": int(hotlist_summary.get("item_count", 0) or 0),
            "world_intelligence_event_count": int(world_summary.get("event_count", 0) or 0),
            "world_event_count": int(world_summary.get("event_count", 0) or 0),
            "world_duplicate_candidate_count": int(world_summary.get("duplicate_candidate_count", 0) or 0),
            "world_suggestion_count": int(world_summary.get("suggestion_count", 0) or 0),
            "pending_knowledge_reviews": pending_reviews,
            "recent_knowledge_objects": int(
                ((knowledge_frontdoor.get("summary") or {}).get("recent_object_count", 0) or 0)
            ),
            "knowledge_pending_count": int(
                knowledge_processing_backlog.get("pending_count", knowledge_bundle_summary.get("pending_count", 0)) or 0
            ),
            "knowledge_failed_count": int(
                knowledge_processing_backlog.get("failed_count", knowledge_bundle_summary.get("failed_count", 0)) or 0
            ),
            "capture_surface_count": int(
                ((knowledge_frontdoor.get("summary") or {}).get("capture_surface_count", 0) or 0)
            ),
            "configured_capture_surface_count": configured_capture_surfaces,
            "primary_capture_surface": str(
                ((knowledge_frontdoor.get("summary") or {}).get("primary_capture_surface", "") or "")
            ).strip(),
            "high_frequency_surface_count": int(
                ((high_frequency_surfaces.get("summary") or {}).get("surface_count", 0) or 0)
            ),
            "recovery_status": str(resume_recovery_engine.get("status", "") or "unknown").strip() or "unknown",
        },
        "entrypoints": [
            {
                "label": "start_here",
                "tool_name": "command_center_bundle",
                "section": "frontdoor",
                "reason": "先看今天状态，再决定是搜索、治理还是补采集入口",
            },
            {
                "label": "inspect_hotlist",
                "tool_name": "hotlist_status_bundle",
                "section": "hotlist_status_bundle.summary",
                "reason": "先确认热点抓取 freshness、来源站点和异常。",
            },
            {
                "label": "inspect_world_intelligence",
                "tool_name": "world_intelligence_frontdoor_bundle",
                "section": "world_intelligence_frontdoor_bundle.latest_high_value_events",
                "reason": "进入情报层主线，看 duplicate / suggestion / merge 健康。",
            },
            {
                "label": "inspect_knowledge_pipeline",
                "tool_name": "knowledge_frontdoor_bundle",
                "section": "knowledge_frontdoor_bundle.latest_knowledge_objects",
                "reason": "查看知识层 pipeline、治理分布与搜索可用性。",
            },
            {
                "label": "search_private_knowledge",
                "tool_name": "private_knowledge_base_search",
                "section": "knowledge_frontdoor.recent_objects",
                "reason": "查最近沉淀或具体问题时，直接走私有知识检索",
            },
            {
                "label": "review_pending_knowledge",
                "tool_name": "command_center_bundle",
                "section": "knowledge_frontdoor.review_queue",
                "reason": "待 review 的对象统一从这里看，而不是手工翻 knowledge_id",
            },
            {
                "label": "capture_new_information",
                "tool_name": "command_center_bundle",
                "section": "knowledge_frontdoor.capture_surfaces",
                "reason": "新信息统一投递到 capture surfaces，不再猜该走哪个 staging lane",
            },
        ],
        "recommended_actions": list(knowledge_frontdoor.get("recommended_actions", []) or []),
    }


def _build_resume_recovery_queue(*, fact_db_path: str, limit: int, resume_recovery_queue_handler, engine_payload: dict | None) -> dict:
    if not fact_db_path:
        return {
            "status": "unavailable",
            "reason": "fact_db_not_configured",
            "summary": {"item_count": 0},
            "items": [],
        }

    handler = resume_recovery_queue_handler
    if handler is None:
        from solo_agent.control_plane.read_models import resume_recovery_queue_data as handler

    try:
        if resume_recovery_queue_handler is None:
            return handler(
                fact_db_path,
                limit=max(int(limit or 5), 1),
                engine_payload=dict(engine_payload or {}),
            )
        return handler(fact_db_path, limit=max(int(limit or 5), 1))
    except sqlite3.OperationalError as exc:
        if "no such table: traces" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "trace_schema_not_ready",
            "summary": {"item_count": 0},
            "items": [],
        }


def _build_resume_recovery_engine(*, fact_db_path: str, limit: int, resume_recovery_engine_handler) -> dict:
    if not fact_db_path:
        return {
            "status": "unavailable",
            "reason": "fact_db_not_configured",
            "summary": {"candidate_count": 0},
            "items": [],
            "wake_requests": [],
        }

    handler = resume_recovery_engine_handler
    if handler is None:
        from solo_agent.control_plane.read_models import resume_recovery_engine_data as handler

    try:
        return handler(fact_db_path, limit=max(int(limit or 5), 1))
    except sqlite3.OperationalError as exc:
        if "no such table: traces" not in str(exc):
            raise
        return {
            "status": "unavailable",
            "reason": "trace_schema_not_ready",
            "summary": {"candidate_count": 0},
            "items": [],
            "wake_requests": [],
        }


def _build_cockpit_artifacts(*, artifact_root: str) -> dict:
    items = []
    base = Path(artifact_root).expanduser() if str(artifact_root or "").strip() else None
    for spec in DEFAULT_ARTIFACT_SPECS:
        latest_path = (base / str(spec["relative_path"])) if base is not None else None
        payload = _read_json_if_exists(latest_path) if latest_path is not None else {}
        items.append(
            {
                "surface": str(spec["surface"]),
                "available": bool(payload),
                "latest_path": str(latest_path) if latest_path is not None else "",
                "artifact_path": str(payload.get("artifact_path", "") or ""),
                "contract_name": str(payload.get("contract_name", "") or ""),
                "collected_at": str(
                    payload.get("collected_at", "")
                    or payload.get("generated_at", "")
                    or payload.get("created_at", "")
                    or ""
                ),
            }
        )
    available_count = sum(1 for item in items if item["available"])
    return {
        "summary": {
            "available_count": available_count,
            "missing_count": len(items) - available_count,
        },
        "items": items,
    }


def _build_actuation_summary(
    *,
    runtime_config: dict,
    fact_db_path: str,
    actuation_status_bundle_builder,
) -> dict:
    if not fact_db_path:
        return {
            "status": "unavailable",
            "reason": "fact_db_not_configured",
            "summary": {},
            "recommended_tools": [],
        }
    builder = actuation_status_bundle_builder
    if builder is None:
        from solo_agent.control_plane.actuation_status_bundle import build_actuation_status_bundle

        builder = build_actuation_status_bundle
    payload = dict(builder(runtime_config=runtime_config, limit=5) or {})
    return {
        "status": str(payload.get("status", "") or ""),
        "summary": dict(payload.get("summary", {}) or {}),
        "recommended_tools": list(payload.get("recommended_tools", []) or []),
    }


def _build_high_frequency_surfaces(
    *,
    runtime_config: dict,
    fact_db_path: str,
    mail_triage_bundle_builder,
    calendar_time_bundle_builder,
    lifelog_skill_bundle_builder,
) -> dict:
    if not fact_db_path:
        items = [
            _build_unavailable_high_frequency_surface(
                surface="mail_triage",
                write_mode="preview_only",
                reason="fact_db_not_configured",
            ),
            _build_unavailable_high_frequency_surface(
                surface="calendar_time",
                write_mode="read_only",
                reason="fact_db_not_configured",
            ),
            _build_unavailable_high_frequency_surface(
                surface="lifelog_skill",
                write_mode="read_only",
                reason="fact_db_not_configured",
            ),
        ]
    else:
        items = [
            _normalize_high_frequency_surface(
                (mail_triage_bundle_builder or _default_mail_triage_bundle_builder)(
                    runtime_config=runtime_config,
                    limit=1,
                    unread_only=True,
                )
            ),
            _normalize_high_frequency_surface(
                (calendar_time_bundle_builder or _default_calendar_time_bundle_builder)(
                    runtime_config=runtime_config,
                )
            ),
            _normalize_high_frequency_surface(
                (lifelog_skill_bundle_builder or _default_lifelog_skill_bundle_builder)(
                    runtime_config=runtime_config,
                )
            ),
        ]
    available_count = sum(1 for item in items if item["status"] == "ok")
    return {
        "summary": {
            "available_count": available_count,
            "surface_count": len(items),
        },
        "items": items,
    }


def _build_unavailable_high_frequency_surface(*, surface: str, write_mode: str, reason: str) -> dict:
    return {
        "surface": surface,
        "status": "unavailable",
        "write_mode": write_mode,
        "summary": {},
        "reason": reason,
        "recommended_next_steps_count": 0,
    }


def _normalize_high_frequency_surface(payload: dict) -> dict:
    normalized_payload = dict(payload or {})
    return {
        "surface": str(normalized_payload.get("surface", "") or ""),
        "status": str(normalized_payload.get("status", "") or ""),
        "write_mode": str(normalized_payload.get("write_mode", "") or ""),
        "summary": dict(normalized_payload.get("summary", {}) or {}),
        "reason": str(normalized_payload.get("reason", "") or ""),
        "recommended_next_steps_count": len(list(normalized_payload.get("recommended_next_steps", []) or [])),
    }


def _default_mail_triage_bundle_builder(*, runtime_config: dict, limit: int, unread_only: bool) -> dict:
    from solo_agent.control_plane.mail_triage_bundle import build_mail_triage_bundle

    return build_mail_triage_bundle(
        runtime_config=runtime_config,
        limit=limit,
        unread_only=unread_only,
    )


def _default_calendar_time_bundle_builder(*, runtime_config: dict) -> dict:
    from solo_agent.control_plane.calendar_time_bundle import build_calendar_time_bundle

    return build_calendar_time_bundle(runtime_config=runtime_config)


def _default_lifelog_skill_bundle_builder(*, runtime_config: dict) -> dict:
    from solo_agent.control_plane.lifelog_skill_bundle import build_lifelog_skill_bundle

    return build_lifelog_skill_bundle(runtime_config=runtime_config)


def _build_module_completion_surfaces(
    *,
    runtime_config: dict,
    fact_db_path: str,
    lifelog_review_hub_bundle_builder,
    netweave_operator_review_bundle_builder,
) -> dict:
    if not fact_db_path:
        items = [
            _build_unavailable_module_completion_surface(surface="youtube_intake_review", reason="fact_db_not_configured"),
            _build_unavailable_module_completion_surface(surface="wealthpulse_review", reason="fact_db_not_configured"),
            _build_unavailable_module_completion_surface(surface="lifelog_review_hub", reason="fact_db_not_configured"),
            _build_unavailable_module_completion_surface(surface="netweave_operator_review", reason="fact_db_not_configured"),
        ]
    else:
        items = [
            _normalize_module_completion_surface(
                _default_youtube_intake_review_builder(runtime_config=runtime_config),
                fallback_surface="youtube_intake_review",
            ),
            _normalize_module_completion_surface(
                _default_wealthpulse_review_builder(runtime_config=runtime_config),
                fallback_surface="wealthpulse_review",
            ),
            _normalize_module_completion_surface(
                (lifelog_review_hub_bundle_builder or _default_lifelog_review_hub_bundle_builder)(
                    runtime_config=runtime_config,
                ),
                fallback_surface="lifelog_review_hub",
            ),
            _normalize_module_completion_surface(
                (netweave_operator_review_bundle_builder or _default_netweave_operator_review_bundle_builder)(
                    runtime_config=runtime_config,
                    limit=5,
                    due_within_days=7,
                    session_id="",
                ),
                fallback_surface="netweave_operator_review",
            ),
        ]
    available_count = sum(1 for item in items if item["status"] == "ok")
    return {
        "summary": {
            "available_count": available_count,
            "surface_count": len(items),
        },
        "items": items,
    }


def _build_unavailable_module_completion_surface(*, surface: str, reason: str) -> dict:
    return {
        "surface": surface,
        "status": "unavailable",
        "summary": {},
        "reason": reason,
        "recommended_next_steps_count": 0,
    }


def _normalize_module_completion_surface(payload: dict, *, fallback_surface: str) -> dict:
    normalized_payload = dict(payload or {})
    return {
        "surface": str(normalized_payload.get("surface", "") or fallback_surface),
        "status": str(normalized_payload.get("status", "") or ""),
        "summary": dict(normalized_payload.get("summary", {}) or {}),
        "reason": str(normalized_payload.get("reason", "") or ""),
        "recommended_next_steps_count": len(list(normalized_payload.get("recommended_next_steps", []) or [])),
    }


def _default_youtube_intake_review_builder(*, runtime_config: dict) -> dict:
    from services.app.youtube_intake_review import build_youtube_intake_review

    return {
        "status": "ok",
        "surface": "youtube_intake_review",
        **dict(build_youtube_intake_review(resolve_fact_db_path(runtime_config), limit=5) or {}),
    }


def _default_wealthpulse_review_builder(*, runtime_config: dict) -> dict:
    from services.app.wealthpulse_review import execute as build_wealthpulse_review

    return {
        "status": "ok",
        "surface": "wealthpulse_review",
        **dict(
            build_wealthpulse_review(
                resolve_fact_db_path(runtime_config),
                since_days=30,
                write_artifact=False,
            )
            or {}
        ),
    }


def _default_lifelog_review_hub_bundle_builder(*, runtime_config: dict) -> dict:
    from solo_agent.control_plane.lifelog_review_hub_bundle import build_lifelog_review_hub_bundle

    return build_lifelog_review_hub_bundle(runtime_config=runtime_config)


def _default_netweave_operator_review_bundle_builder(
    *,
    runtime_config: dict,
    limit: int,
    due_within_days: int,
    session_id: str,
) -> dict:
    from solo_agent.control_plane.netweave_operator_review_bundle import build_netweave_operator_review_bundle

    return build_netweave_operator_review_bundle(
        runtime_config=runtime_config,
        limit=limit,
        due_within_days=due_within_days,
        session_id=session_id,
    )


def _collect_recommended_tools(
    *,
    operator_actions: dict,
    batch_governance: dict,
    actuation_summary: dict,
    hotlist_status_bundle: dict,
    world_intelligence_frontdoor_bundle: dict,
    knowledge_frontdoor_bundle: dict,
) -> list[str]:
    tools: list[str] = []
    if str(hotlist_status_bundle.get("status", "") or "") == "ok":
        tools.append("hotlist_status_bundle")
    if str(world_intelligence_frontdoor_bundle.get("status", "") or "") == "ok":
        tools.append("world_intelligence_frontdoor_bundle")
    if str(knowledge_frontdoor_bundle.get("status", "") or "") == "ok":
        tools.append("knowledge_frontdoor_bundle")
    tools.extend(
        str(tool_name or "").strip()
        for tool_name in list(operator_actions.get("recommended_tools", []) or [])
        if str(tool_name or "").strip()
    )
    focus_tool = str(dict(batch_governance.get("recommended_focus_lane", {}) or {}).get("tool_name", "") or "").strip()
    if focus_tool:
        tools.append(focus_tool)
    tools.extend(
        str(tool_name or "").strip()
        for tool_name in list(actuation_summary.get("recommended_tools", []) or [])
        if str(tool_name or "").strip()
    )
    return list(dict.fromkeys(tools))


def _read_json_if_exists(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(payload, dict):
        payload.setdefault("artifact_path", str(path))
        return payload
    return {"artifact_path": str(path), "payload": payload}
