"""CLI-first operator cockpit for control-plane workflow closeout."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

from solo_agent.control_plane.catalog import build_about_payload
from solo_agent.control_plane.operator_mvp_bundle import build_operator_mvp_service_bundle
from solo_agent.control_plane.read_models import (
    control_plane_batch_governance_data,
    control_plane_guided_workflow_data,
    control_plane_operator_actions_data,
    control_plane_operator_gate_data,
    inspect_parent_approval_ledger_data,
    inspect_parent_execution_receipts_data,
)
from solo_agent.control_plane.session_scope import (
    add_session_scope_arguments,
    build_server_cli_args,
    build_operator_trigger_bundle,
    default_artifact_root,
    resolve_fact_db_path,
    resolve_session_scope_args,
)
from solo_agent.core.config import load_runtime_config
from solo_agent.core.fact_store import list_control_plane_write_lane_statuses
from services.spine.control_plane_contract import (
    build_control_plane_governance_playbooks,
    build_control_plane_write_lane_inventory,
    build_control_plane_write_lifecycle_policy,
)


LOCAL_OPERATOR_COCKPIT_NAME = "local_operator"
LOCAL_OPERATOR_CAPABILITY_PROFILE = "workflow_operator"
LOCAL_OPERATOR_PRINCIPAL_ID = "local-operator"
ARTIFACT_HISTORY_RETENTION_LIMIT = 20
MAX_COMPACT_ARTIFACT_BYTES = 8 * 1024 * 1024
OPERATOR_WAVE2_GOVERNANCE_VERIFICATION_COMMANDS = [
    "scripts/run_control_plane_operator.sh status --limit 5",
    "scripts/run_control_plane_operator.sh batch-closeout --limit 5",
    "scripts/run_control_plane_operator.sh closeout --limit 5",
    "scripts/run_control_plane_operator.sh review-bundle --limit 5",
    "scripts/run_control_plane_operator.sh delta-pack",
    "scripts/run_control_plane_operator.sh contract-drift",
    "scripts/run_control_plane_operator.sh audit-timeline --limit 12",
    "scripts/run_control_plane_operator.sh resume-pack",
    "scripts/run_control_plane_operator.sh release-checklist",
]
OPERATOR_WAVE2_GOVERNANCE_DOCUMENT_PATHS = [
    "docs/private-runbooks/2026-04-05-control-plane-operator-cockpit-runbook.md",
    "docs/private-runbooks/2026-04-10-operator-ledger-closeout.md",
    "docs/current-state.md",
]


def build_operator_status_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 10,
    lease_warning_minutes: int = 30,
    gate_profile: str = "metadata-only",
    max_gap_hours: int = 28,
    about_builder=None,
    governance_handler=None,
    actions_handler=None,
    workflow_handler=None,
    gate_handler=None,
) -> dict:
    """Return one CLI-friendly operator status bundle."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator status bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-status",
        override_flags=[
            f"limit={max(int(limit or 10), 1)}",
            f"lease_warning_minutes={max(int(lease_warning_minutes or 30), 1)}",
            f"gate_profile={str(gate_profile or 'metadata-only').strip() or 'metadata-only'}",
            f"max_gap_hours={max(int(max_gap_hours or 28), 1)}",
        ],
        **scope,
    )
    resolved_about_builder = about_builder or build_about_payload
    about_payload = resolved_about_builder(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
        **scope,
    )
    batch_governance = control_plane_batch_governance_data(
        runtime_config=config,
        limit=limit,
        lease_warning_minutes=lease_warning_minutes,
        governance_handler=governance_handler,
    )
    actions_payload = control_plane_operator_actions_data(
        runtime_config=config,
        limit=limit,
        actions_handler=actions_handler,
    )
    workflow_payload = control_plane_guided_workflow_data(
        runtime_config=config,
        limit=limit,
        workflow_handler=workflow_handler,
    )
    gate_payload = control_plane_operator_gate_data(
        runtime_config=config,
        profile=gate_profile,
        max_gap_hours=max_gap_hours,
        gate_handler=gate_handler,
        **scope,
    )
    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().isoformat(),
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "about": about_payload,
        "batch_governance": batch_governance,
        "actions": actions_payload,
        "workflow": workflow_payload,
        "gate": gate_payload,
        "recommended_cli_commands": _build_status_cli_commands(
            scope=scope,
            batch_governance=batch_governance,
            workflow=workflow_payload,
        ),
    }


def build_operator_closeout_bundle(
    *,
    runtime_config: dict | None = None,
    request_id: str = "",
    lane: str = "",
    parent_run_id: str = "",
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 10,
    ledger_handler=None,
    receipts_handler=None,
    status_lister=None,
) -> dict:
    """Return one CLI-friendly closeout bundle for a request or lane."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator closeout bundle")
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-closeout",
        override_flags=[
            f"request_id={str(request_id or '').strip()}",
            f"lane={str(lane or '').strip()}",
            f"parent_run_id={str(parent_run_id or '').strip()}",
            f"limit={max(int(limit or 10), 1)}",
        ],
        **scope,
    )
    statuses = (status_lister or list_control_plane_write_lane_statuses)(
        fact_db_path,
        lane=str(lane or "").strip(),
        parent_run_id=str(parent_run_id or "").strip(),
        limit=max(int(limit or 10) * 12, 120),
    )
    matched = _select_closeout_status(
        statuses=statuses,
        request_id=request_id,
        lane=lane,
        parent_run_id=parent_run_id,
    )
    resolved_lane = str((matched or {}).get("lane", "") or lane or "").strip()
    resolved_parent_run_id = str((matched or {}).get("parent_run_id", "") or parent_run_id or "").strip()
    ledger_payload = inspect_parent_approval_ledger_data(
        runtime_config=config,
        lane=resolved_lane,
        parent_run_id=resolved_parent_run_id,
        limit=limit,
        ledger_handler=ledger_handler,
    )
    receipts_payload = inspect_parent_execution_receipts_data(
        runtime_config=config,
        lane=resolved_lane,
        parent_run_id=resolved_parent_run_id,
        limit=limit,
        receipts_handler=receipts_handler,
    )
    recommended_action = _build_closeout_recommendation(matched)
    return {
        "status": "ok" if matched is not None else "not_found",
        "generated_at": datetime.now().astimezone().isoformat(),
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "selected_request": dict(matched or {}),
        "approval_ledger": ledger_payload,
        "execution_receipts": receipts_payload,
        "recommended_action": recommended_action,
        "recommended_cli_commands": _build_closeout_cli_commands(
            scope=scope,
            matched=matched,
            recommendation=recommended_action,
        ),
    }


def build_operator_batch_closeout_bundle(
    *,
    runtime_config: dict | None = None,
    lane: str = "",
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 10,
    ledger_handler=None,
    receipts_handler=None,
    status_lister=None,
) -> dict:
    """Return one CLI-friendly lane-level batch closeout bundle."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator batch closeout bundle")
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-batch-closeout",
        override_flags=[
            f"lane={str(lane or '').strip()}",
            f"limit={max(int(limit or 10), 1)}",
        ],
        **scope,
    )
    statuses = list(
        (status_lister or list_control_plane_write_lane_statuses)(
            fact_db_path,
            lane=str(lane or "").strip(),
            limit=max(int(limit or 10) * 12, 120),
        )
        or []
    )
    selected_lane = str(lane or "").strip() or _select_batch_closeout_lane(statuses)
    lane_statuses = [
        dict(item)
        for item in statuses
        if not selected_lane or str(item.get("lane", "") or "").strip() == selected_lane
    ]
    lane_statuses.sort(key=_batch_closeout_status_sort_key, reverse=True)
    lane_statuses = lane_statuses[: max(int(limit or 10), 1)]
    lane_summaries = _build_batch_closeout_lane_summaries(statuses=statuses, limit=max(int(limit or 10), 1))
    ledger_payload = inspect_parent_approval_ledger_data(
        runtime_config=config,
        lane=selected_lane,
        limit=limit,
        ledger_handler=ledger_handler,
    )
    receipts_payload = inspect_parent_execution_receipts_data(
        runtime_config=config,
        lane=selected_lane,
        limit=limit,
        receipts_handler=receipts_handler,
    )
    work_items = [
        _build_batch_closeout_work_item(scope=scope, status=item)
        for item in lane_statuses
    ]
    lane_summary = _build_batch_closeout_lane_summary(selected_lane=selected_lane, statuses=lane_statuses)
    recommended_action = dict(work_items[0].get("recommended_action", {}) or {}) if work_items else {
        "tool_name": "control_plane_operator_gate",
        "reason": "当前没有待收口 request，回到全局 gate 与主读面观察",
    }
    return {
        "status": "ok" if selected_lane or lane_summaries else "idle",
        "generated_at": datetime.now().astimezone().isoformat(),
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "selected_lane": selected_lane,
        "lane_summary": lane_summary,
        "lane_summaries": lane_summaries,
        "work_items": work_items,
        "approval_ledger": ledger_payload,
        "execution_receipts": receipts_payload,
        "recommended_action": recommended_action,
        "recommended_cli_commands": _build_batch_closeout_cli_commands(
            scope=scope,
            selected_lane=selected_lane,
            work_items=work_items,
        ),
    }


def build_operator_handoff_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one operator handoff pack that indexes the latest cockpit artifacts."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator handoff bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-handoff-pack",
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    collected_at = datetime.now().astimezone().isoformat()
    latest_artifacts = _collect_handoff_latest_artifacts(
        artifact_root=artifact_root,
        runtime_config=config,
        scope=scope,
    )
    bundle: dict[str, object] = {
        "status": "ok",
        "contract_name": "control_plane_operator_handoff_pack_v1",
        "collected_at": collected_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "latest_artifacts": latest_artifacts,
    }
    bundle["summary"] = _build_handoff_summary(latest_artifacts)
    bundle["recommended_cli_commands"] = _build_handoff_cli_commands(scope=scope)
    artifact_paths = _write_handoff_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    bundle["artifact_paths"] = artifact_paths
    return bundle


def build_operator_artifact_catalog_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return the authoritative latest-pointer catalog for control-plane artifacts."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 artifact catalog bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    collected_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-artifact-catalog",
        triggered_at=collected_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    entries = _build_artifact_catalog_entries(artifact_root=artifact_root)
    bundle = {
        "status": "ok",
        "contract_name": "control_plane_operator_artifact_catalog_v1",
        "collected_at": collected_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "entries": entries,
        "summary": _build_artifact_catalog_summary(entries),
        "recommended_cli_commands": _build_artifact_catalog_cli_commands(scope=scope),
    }
    bundle["artifact_paths"] = _write_artifact_catalog_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_review_bundle(
    *,
    runtime_config: dict | None = None,
    lane: str = "",
    parent_run_id: str = "",
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 10,
    write_artifact: bool = True,
    ledger_handler=None,
    receipts_handler=None,
    status_lister=None,
) -> dict:
    """Return one Spine-facing review bundle for approval/receipt/freeze/handoff audit."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator review bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    normalized_lane = str(lane or "").strip()
    normalized_parent_run_id = str(parent_run_id or "").strip()
    normalized_limit = max(int(limit or 10), 1)
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-review-bundle",
        override_flags=[
            f"lane={normalized_lane}",
            f"parent_run_id={normalized_parent_run_id}",
            f"limit={normalized_limit}",
            f"write_artifact={bool(write_artifact)}",
        ],
        **scope,
    )
    statuses = list(
        (status_lister or list_control_plane_write_lane_statuses)(
            fact_db_path,
            lane=normalized_lane,
            parent_run_id=normalized_parent_run_id,
            limit=max(normalized_limit * 12, 120),
        )
        or []
    )
    lane_summaries = _build_batch_closeout_lane_summaries(statuses=statuses, limit=normalized_limit)
    ledger_payload = inspect_parent_approval_ledger_data(
        runtime_config=config,
        lane=normalized_lane,
        parent_run_id=normalized_parent_run_id,
        limit=normalized_limit,
        ledger_handler=ledger_handler,
    )
    receipts_payload = inspect_parent_execution_receipts_data(
        runtime_config=config,
        lane=normalized_lane,
        parent_run_id=normalized_parent_run_id,
        limit=normalized_limit,
        receipts_handler=receipts_handler,
    )
    latest_artifacts = {
        "handoff": _read_json_if_exists(Path(artifact_root) / "handoff" / "latest.json"),
        "contract_freeze_local": _read_json_if_exists(Path(artifact_root) / "contract-freeze" / "latest-local.json"),
        "contract_freeze_stdio": _read_json_if_exists(Path(artifact_root) / "contract-freeze" / "latest-stdio.json"),
        "web_console": _read_json_if_exists(Path(artifact_root) / "web-console" / "latest.json"),
        "telegram_inbox": _read_json_if_exists(Path(artifact_root) / "telegram-inbox" / "latest.json"),
        "gate": _read_latest_json_artifact(Path(artifact_root) / "gate", "control-plane-gate-*.json"),
    }
    bundle = {
        "status": "ok",
        "contract_name": "control_plane_operator_review_bundle_v1",
        "generated_at": datetime.now().astimezone().isoformat(),
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "filters": {
            "lane": normalized_lane,
            "parent_run_id": normalized_parent_run_id,
            "limit": normalized_limit,
        },
        "spine_contracts": {
            "write_lifecycle_policy": build_control_plane_write_lifecycle_policy(),
            "write_lane_inventory": build_control_plane_write_lane_inventory(),
            "governance_playbooks": build_control_plane_governance_playbooks(),
        },
        "status_window": {
            "count": len(statuses[:normalized_limit]),
            "items": [dict(item) for item in statuses[:normalized_limit]],
            "lane_summaries": lane_summaries,
        },
        "approval_ledger": ledger_payload,
        "execution_receipts": receipts_payload,
        "latest_artifacts": latest_artifacts,
    }
    bundle["summary"] = _build_review_summary(bundle)
    bundle["recommended_cli_commands"] = _build_review_cli_commands(
        scope=scope,
        lane=normalized_lane,
        parent_run_id=normalized_parent_run_id,
    )
    bundle["artifact_paths"] = _write_review_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_delta_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one delta bundle that compares the latest handoff/review surfaces."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator delta bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    collected_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-delta-pack",
        triggered_at=collected_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    handoff_history = _read_recent_json_artifacts(
        Path(artifact_root) / "handoff",
        "control-plane-handoff-*.json",
        limit=2,
    )
    review_history = _read_recent_json_artifacts(
        Path(artifact_root) / "review",
        "control-plane-review-*.json",
        limit=2,
    )
    receipt_history = _read_recent_json_artifacts(
        Path(artifact_root) / "operator-receipts",
        "operator-run-receipt-*.json",
        limit=2,
    )
    delta = _build_operator_delta_surface(
        handoff_history=handoff_history,
        review_history=review_history,
        receipt_history=receipt_history,
    )
    bundle = {
        "status": str(delta.get("status", "") or "insufficient_history"),
        "contract_name": "control_plane_operator_delta_pack_v1",
        "collected_at": collected_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "delta": delta,
        "summary": _build_operator_delta_summary(delta),
        "recommended_cli_commands": _build_delta_cli_commands(scope=scope, delta=delta),
    }
    bundle["slim_projection"] = _build_operator_delta_slim_projection(bundle)
    bundle["artifact_paths"] = _write_delta_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_contract_drift_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one contract drift sentinel bundle based on the artifact catalog history."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator contract drift bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    generated_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-contract-drift",
        triggered_at=generated_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    catalog_history = _read_recent_json_artifacts(
        Path(artifact_root) / "catalog",
        "control-plane-artifact-catalog-*.json",
        limit=2,
    )
    drift = _build_operator_contract_drift_surface(catalog_history=catalog_history)
    bundle = {
        "status": str(drift.get("status", "") or "insufficient_history"),
        "contract_name": "control_plane_operator_contract_drift_v1",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "catalog_history": {
            "count": len(catalog_history),
            "latest_path": str(catalog_history[-1].get("artifact_path", "") or "") if catalog_history else "",
            "previous_path": str(catalog_history[-2].get("artifact_path", "") or "") if len(catalog_history) >= 2 else "",
        },
        "drift": drift,
        "summary": _build_operator_contract_drift_summary(drift),
        "recommended_cli_commands": _build_contract_drift_cli_commands(scope=scope, drift=drift),
    }
    bundle["slim_projection"] = _build_operator_contract_drift_slim_projection(bundle)
    bundle["artifact_paths"] = _write_contract_drift_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_audit_timeline_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 20,
    write_artifact: bool = True,
) -> dict:
    """Return one Spine-facing audit timeline bundle for recent operator artifacts."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator audit timeline bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    normalized_limit = max(int(limit or 20), 1)
    generated_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-audit-timeline",
        triggered_at=generated_at,
        override_flags=[
            f"limit={normalized_limit}",
            f"write_artifact={bool(write_artifact)}",
        ],
        **scope,
    )
    events = _build_operator_audit_timeline_events(artifact_root=artifact_root, limit=normalized_limit)
    bundle = {
        "status": "ok" if events else "idle",
        "contract_name": "control_plane_operator_audit_timeline_v1",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "limit": normalized_limit,
        "events": events,
        "summary": _build_operator_audit_timeline_summary(events),
        "recommended_cli_commands": _build_audit_timeline_cli_commands(scope=scope),
    }
    bundle["slim_projection"] = _build_operator_audit_timeline_slim_projection(bundle)
    bundle["artifact_paths"] = _write_audit_timeline_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_resume_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    artifact_root: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one resume pack that re-hydrates the latest operator read surfaces."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator resume bundle")
    artifact_root = str(artifact_root or "").strip() or default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    collected_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-resume-pack",
        triggered_at=collected_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    latest_surfaces = _read_operator_resume_surfaces(artifact_root=artifact_root)
    resume_assessment = _build_operator_resume_assessment(latest_surfaces)
    bundle = {
        "status": "ok",
        "contract_name": "control_plane_operator_resume_pack_v1",
        "collected_at": collected_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "latest_surfaces": latest_surfaces,
        "resume_assessment": resume_assessment,
        "summary": _build_operator_resume_summary(latest_surfaces=latest_surfaces, resume_assessment=resume_assessment),
        "recommended_cli_commands": _build_resume_cli_commands(scope=scope, latest_surfaces=latest_surfaces, resume_assessment=resume_assessment),
    }
    bundle["slim_projection"] = _build_operator_resume_slim_projection(bundle)
    bundle["artifact_paths"] = _write_resume_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_release_checklist_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one pass/attention release checklist across the operator read surfaces."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator release checklist bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    generated_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-release-checklist",
        triggered_at=generated_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    latest_surfaces = _read_operator_release_checklist_surfaces(artifact_root=artifact_root)
    checks = _build_operator_release_checks(latest_surfaces=latest_surfaces)
    bundle = {
        "status": "ok",
        "contract_name": "control_plane_operator_release_checklist_v1",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "latest_surfaces": latest_surfaces,
        "checks": checks,
        "summary": _build_operator_release_checklist_summary(checks),
        "verification_commands": list(OPERATOR_WAVE2_GOVERNANCE_VERIFICATION_COMMANDS),
        "document_paths": list(OPERATOR_WAVE2_GOVERNANCE_DOCUMENT_PATHS),
        "recommended_cli_commands": _build_release_checklist_cli_commands(scope=scope, checks=checks),
    }
    bundle["slim_projection"] = _build_operator_release_checklist_slim_projection(bundle)
    bundle["artifact_paths"] = _write_release_checklist_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_review_super_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    write_artifact: bool = True,
) -> dict:
    """Return one compact read-only aggregation across review/delta/drift/timeline/resume/checklist."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator review super bundle")
    artifact_root = default_artifact_root(fact_db_path)
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    generated_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-review-super-bundle",
        triggered_at=generated_at,
        override_flags=[f"write_artifact={bool(write_artifact)}"],
        **scope,
    )
    latest_surfaces = _read_operator_review_super_surfaces(artifact_root=artifact_root)
    summary = _build_operator_review_super_summary(latest_surfaces)
    bundle = {
        "status": "ok",
        "contract_name": "control_plane_operator_review_super_bundle_v1",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "artifact_root": artifact_root,
        "latest_surfaces": latest_surfaces,
        "summary": summary,
        "slim_projection": _build_operator_review_super_slim_projection(summary=summary, generated_at=generated_at),
        "recommended_cli_commands": _build_review_super_cli_commands(scope=scope, latest_surfaces=latest_surfaces),
    }
    bundle["artifact_paths"] = _write_review_super_artifacts(artifact_root=artifact_root, bundle=bundle) if write_artifact else {}
    return bundle


def build_operator_mvp_bundle(
    *,
    runtime_config: dict | None = None,
    principal_id: str = LOCAL_OPERATOR_PRINCIPAL_ID,
    capability_profile: str = LOCAL_OPERATOR_CAPABILITY_PROFILE,
    cockpit_name: str = LOCAL_OPERATOR_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 5,
    repo_root: str = "",
    review_super_builder=None,
    service_bundle_builder=None,
) -> dict:
    """Return the minimum delivery operator bundle for local/PVE deployment."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 operator mvp bundle")
    scope = _resolve_scope(
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
    )
    generated_at = datetime.now().astimezone().isoformat()
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source="cli",
        trigger_profile="control-plane-operator-mvp-bundle",
        triggered_at=generated_at,
        override_flags=[f"limit={max(int(limit or 5), 1)}"],
        **scope,
    )
    resolved_repo_root = str(repo_root or Path(__file__).resolve().parents[4]).strip()
    review_super = (review_super_builder or build_operator_review_super_bundle)(
        runtime_config=config,
        write_artifact=False,
        **scope,
    )
    service_bundle = (service_bundle_builder or build_operator_mvp_service_bundle)(
        fact_db_path=fact_db_path,
        repo_root=resolved_repo_root,
        limit=max(int(limit or 5), 1),
    )
    review_summary = dict(review_super.get("summary", {}) or {})
    service_summary = dict(service_bundle.get("summary", {}) or {})
    overall_status, attention_reasons = _build_operator_mvp_overall_status(
        review_summary=review_summary,
        service_summary=service_summary,
    )
    return {
        "status": "ok",
        "contract_name": "control_plane_operator_mvp_bundle_v1",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "repo_root": resolved_repo_root,
        "review_super": review_super,
        "service_bundle": service_bundle,
        "summary": {
            "overall_status": overall_status,
            "attention_reasons": attention_reasons,
            "open_count": int(service_summary.get("open_count", 0) or 0),
            "topic_run_count": int(service_summary.get("topic_run_count", 0) or 0),
            "topic_run_count_may_be_truncated": bool(service_summary.get("topic_run_count_may_be_truncated", False)),
            "pending_kb_candidate_count": int(service_summary.get("pending_kb_candidate_count", 0) or 0),
            "pending_kb_candidate_count_may_be_truncated": bool(
                service_summary.get("pending_kb_candidate_count_may_be_truncated", False)
            ),
            "missing_asset_count": int(service_summary.get("missing_asset_count", 0) or 0),
        },
        "recommended_cli_commands": _build_mvp_cli_commands(
            scope=scope,
            review_super=review_super,
        ),
    }


def main() -> None:
    """CLI entrypoint for operator cockpit workflows."""
    parser = argparse.ArgumentParser(description="solo-agent control-plane operator cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser("status", help="返回 operator 总览状态")
    status_parser.add_argument("--limit", type=int, default=10, help="每组列表最多返回多少条记录")
    status_parser.add_argument("--lease-warning-minutes", type=int, default=30, help="active lease 提前告警分钟数")
    status_parser.add_argument("--gate-profile", default="metadata-only", choices=["metadata-only"], help="附带 gate 时使用的固定 profile")
    status_parser.add_argument("--max-gap-hours", type=int, default=28, help="附带 gate 时允许的最大前门健康窗口")
    add_session_scope_arguments(
        status_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )

    closeout_parser = subparsers.add_parser("closeout", help="返回 request/lane 的 closeout 摘要")
    closeout_parser.add_argument("--request-id", default="", help="优先按 request_id 聚焦单个 bounded write request")
    closeout_parser.add_argument("--lane", default="", help="可选限定 lane")
    closeout_parser.add_argument("--parent-run-id", default="", help="可选限定 parent_run_id")
    closeout_parser.add_argument("--limit", type=int, default=10, help="ledger/receipt 最多读取多少条记录")
    add_session_scope_arguments(
        closeout_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    batch_closeout_parser = subparsers.add_parser("batch-closeout", help="返回 lane 级 batch closeout 工作台")
    batch_closeout_parser.add_argument("--lane", default="", help="可选聚焦某条 bounded write lane")
    batch_closeout_parser.add_argument("--limit", type=int, default=10, help="最多返回多少条 request 与 lane 摘要")
    add_session_scope_arguments(
        batch_closeout_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    handoff_parser = subparsers.add_parser("handoff-pack", help="汇总最新 cockpit artifacts 的 operator handoff pack")
    handoff_parser.add_argument("--no-artifact", action="store_true", help="只输出 handoff pack，不写最新 handoff artifact")
    add_session_scope_arguments(
        handoff_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    catalog_parser = subparsers.add_parser("artifact-catalog", help="返回 control-plane authoritative artifact catalog")
    catalog_parser.add_argument("--no-artifact", action="store_true", help="只输出 catalog，不写 latest catalog artifact")
    add_session_scope_arguments(
        catalog_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    review_parser = subparsers.add_parser("review-bundle", help="返回 Spine review/audit 使用的 operator review bundle")
    review_parser.add_argument("--lane", default="", help="可选限定某条 bounded write lane")
    review_parser.add_argument("--parent-run-id", default="", help="可选限定 parent_run_id")
    review_parser.add_argument("--limit", type=int, default=10, help="最多聚合多少条 status / ledger / receipt")
    review_parser.add_argument("--no-artifact", action="store_true", help="只输出 review bundle，不写最新 review artifact")
    add_session_scope_arguments(
        review_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    delta_parser = subparsers.add_parser("delta-pack", help="比较最新两轮 handoff/review/receipt 的 read-surface delta")
    delta_parser.add_argument("--no-artifact", action="store_true", help="只输出 delta pack，不写最新 delta artifact")
    add_session_scope_arguments(
        delta_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    drift_parser = subparsers.add_parser("contract-drift", help="基于 artifact catalog history 检查 cockpit contract drift")
    drift_parser.add_argument("--no-artifact", action="store_true", help="只输出 contract drift，不写最新 drift artifact")
    add_session_scope_arguments(
        drift_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    timeline_parser = subparsers.add_parser("audit-timeline", help="返回 Spine audit timeline 视图")
    timeline_parser.add_argument("--limit", type=int, default=20, help="最多返回多少条 timeline 事件")
    timeline_parser.add_argument("--no-artifact", action="store_true", help="只输出 timeline，不写最新 timeline artifact")
    add_session_scope_arguments(
        timeline_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    resume_parser = subparsers.add_parser("resume-pack", help="汇总最新 review/handoff/delta/timeline/receipt 的 session resume pack")
    resume_parser.add_argument("--no-artifact", action="store_true", help="只输出 resume pack，不写最新 resume artifact")
    add_session_scope_arguments(
        resume_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    checklist_parser = subparsers.add_parser("release-checklist", help="返回 operator read surface release checklist")
    checklist_parser.add_argument("--no-artifact", action="store_true", help="只输出 checklist，不写最新 checklist artifact")
    add_session_scope_arguments(
        checklist_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    review_super_parser = subparsers.add_parser("review-super-bundle", help="聚合 review/delta/drift/timeline/resume/checklist 的只读 super bundle")
    review_super_parser.add_argument("--no-artifact", action="store_true", help="只输出 super bundle，不写最新 super bundle artifact")
    add_session_scope_arguments(
        review_super_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    mvp_parser = subparsers.add_parser("mvp-bundle", help="返回最小交付态 operator MVP bundle")
    mvp_parser.add_argument("--limit", type=int, default=5, help="Topic Research 与 TaskForge surface 的默认读取条数")
    add_session_scope_arguments(
        mvp_parser,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )

    args = parser.parse_args()
    config = load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    scope = resolve_session_scope_args(
        args,
        default_principal_id=LOCAL_OPERATOR_PRINCIPAL_ID,
        default_capability_profile=LOCAL_OPERATOR_CAPABILITY_PROFILE,
        default_cockpit_name=LOCAL_OPERATOR_COCKPIT_NAME,
    )
    if args.command == "status":
        result = build_operator_status_bundle(
            runtime_config=config,
            limit=args.limit,
            lease_warning_minutes=args.lease_warning_minutes,
            gate_profile=args.gate_profile,
            max_gap_hours=args.max_gap_hours,
            **scope,
        )
    elif args.command == "closeout":
        result = build_operator_closeout_bundle(
            runtime_config=config,
            request_id=str(args.request_id or "").strip(),
            lane=str(args.lane or "").strip(),
            parent_run_id=str(args.parent_run_id or "").strip(),
            limit=args.limit,
            **scope,
        )
    elif args.command == "handoff-pack":
        result = build_operator_handoff_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "artifact-catalog":
        result = build_operator_artifact_catalog_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "review-bundle":
        result = build_operator_review_bundle(
            runtime_config=config,
            lane=str(args.lane or "").strip(),
            parent_run_id=str(args.parent_run_id or "").strip(),
            limit=args.limit,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "delta-pack":
        result = build_operator_delta_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "contract-drift":
        result = build_operator_contract_drift_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "audit-timeline":
        result = build_operator_audit_timeline_bundle(
            runtime_config=config,
            limit=args.limit,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "resume-pack":
        result = build_operator_resume_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "release-checklist":
        result = build_operator_release_checklist_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "review-super-bundle":
        result = build_operator_review_super_bundle(
            runtime_config=config,
            write_artifact=not bool(getattr(args, "no_artifact", False)),
            **scope,
        )
    elif args.command == "mvp-bundle":
        result = build_operator_mvp_bundle(
            runtime_config=config,
            limit=args.limit,
            **scope,
        )
    else:
        result = build_operator_batch_closeout_bundle(
            runtime_config=config,
            lane=str(args.lane or "").strip(),
            limit=args.limit,
            **scope,
        )
    if fact_db_path:
        result["operator_run_receipt"] = write_operator_run_receipt(
            artifact_root=default_artifact_root(fact_db_path),
            command=str(args.command or "").strip(),
            result=result,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _resolve_scope(*, principal_id: str, capability_profile: str, cockpit_name: str, session_id: str) -> dict:
    normalized_principal_id = str(principal_id or "").strip() or LOCAL_OPERATOR_PRINCIPAL_ID
    normalized_capability_profile = str(capability_profile or "").strip() or LOCAL_OPERATOR_CAPABILITY_PROFILE
    normalized_cockpit_name = str(cockpit_name or "").strip() or LOCAL_OPERATOR_COCKPIT_NAME
    normalized_session_id = str(session_id or "").strip() or f"{normalized_cockpit_name}:{normalized_principal_id}"
    return {
        "principal_id": normalized_principal_id,
        "capability_profile": normalized_capability_profile,
        "cockpit_name": normalized_cockpit_name,
        "session_id": normalized_session_id,
    }


def _select_closeout_status(*, statuses: list[dict], request_id: str, lane: str, parent_run_id: str) -> dict | None:
    normalized_request_id = str(request_id or "").strip()
    if normalized_request_id:
        return next((item for item in statuses if str(item.get("request_id", "") or "") == normalized_request_id), None)
    normalized_lane = str(lane or "").strip()
    normalized_parent_run_id = str(parent_run_id or "").strip()
    if normalized_lane or normalized_parent_run_id:
        return next(
            (
                item
                for item in statuses
                if (not normalized_lane or str(item.get("lane", "") or "") == normalized_lane)
                and (not normalized_parent_run_id or str(item.get("parent_run_id", "") or "") == normalized_parent_run_id)
            ),
            None,
        )
    return statuses[0] if statuses else None


def _build_closeout_recommendation(status: dict | None) -> dict:
    if status is None:
        return {
            "tool_name": "control_plane_operator_gate",
            "reason": "未匹配到 request/lane，回到全局 operator gate 重新定位",
        }
    if str(status.get("recovery_status", "") or "") == "recovery_pending":
        return {
            "tool_name": "cancel_parent_write_request",
            "reason": "该 request 进入 recovery_pending，优先显式取消或收口恢复",
        }
    if str(status.get("execution_status", "") or "") == "pending" and str(status.get("lease_status", "") or "") == "active":
        return {
            "tool_name": _lane_execute_tool_name(str(status.get("lane", "") or "")),
            "reason": "该 request 已持有 active lease，可直接执行或先复核 ledger",
        }
    if str(status.get("execution_status", "") or "") == "pending":
        return {
            "tool_name": "inspect_parent_approval_ledger",
            "reason": "该 request 尚未执行，先核对 approval/verdict/lease",
        }
    return {
        "tool_name": "inspect_parent_execution_receipts",
        "reason": "该 request 已进入终态，优先核对 execution receipt 与闭环状态",
    }


def _build_status_cli_commands(*, scope: dict, batch_governance: dict, workflow: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    recommended_focus_lane = dict(batch_governance.get("recommended_focus_lane", {}) or {})
    recommended = [
        "scripts/run_control_plane_operator.sh status " + " ".join(scope_args),
        "scripts/run_control_plane_gate.sh --profile metadata-only " + " ".join(scope_args),
    ]
    tool_name = str(recommended_focus_lane.get("tool_name", "") or dict(workflow.get("next_step", {}) or {}).get("tool_name", "") or "").strip()
    lane = str(recommended_focus_lane.get("lane", "") or "").strip()
    if lane or tool_name:
        closeout_bits = ["scripts/run_control_plane_operator.sh", "batch-closeout"]
        if lane:
            closeout_bits.extend(["--lane", lane])
        closeout_bits.extend(scope_args)
        recommended.append(" ".join(bit for bit in closeout_bits if str(bit).strip()))
    return list(dict.fromkeys(command.strip() for command in recommended if command.strip()))


def _build_closeout_cli_commands(*, scope: dict, matched: dict | None, recommendation: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands: list[str] = []
    if matched:
        closeout_bits = ["scripts/run_control_plane_operator.sh", "closeout"]
        if str(matched.get("request_id", "") or "").strip():
            closeout_bits.extend(["--request-id", str(matched.get("request_id", "") or "").strip()])
        if str(matched.get("lane", "") or "").strip():
            closeout_bits.extend(["--lane", str(matched.get("lane", "") or "").strip()])
        if str(matched.get("parent_run_id", "") or "").strip():
            closeout_bits.extend(["--parent-run-id", str(matched.get("parent_run_id", "") or "").strip()])
        closeout_bits.extend(scope_args)
        commands.append(" ".join(bit for bit in closeout_bits if str(bit).strip()))
    tool_name = str(recommendation.get("tool_name", "") or "").strip()
    if tool_name == "cancel_parent_write_request" and matched:
        commands.append(
            " ".join(
                bit
                for bit in (
                    ["uv", "run", "solo-agent-control-plane", tool_name]
                    + ["--request-id", str(matched.get("request_id", "") or "").strip()]
                    + (["--lane", str(matched.get("lane", "") or "").strip()] if str(matched.get("lane", "") or "").strip() else [])
                    + scope_args
                )
                if str(bit).strip()
            )
        )
    return list(dict.fromkeys(command.strip() for command in commands if command.strip()))


def _build_batch_closeout_cli_commands(*, scope: dict, selected_lane: str, work_items: list[dict]) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands: list[str] = []
    batch_bits = ["scripts/run_control_plane_operator.sh", "batch-closeout"]
    if str(selected_lane or "").strip():
        batch_bits.extend(["--lane", str(selected_lane or "").strip()])
    batch_bits.extend(scope_args)
    commands.append(" ".join(bit for bit in batch_bits if str(bit).strip()))
    for item in work_items[:3]:
        status = dict(item.get("status", {}) or {})
        closeout_bits = ["scripts/run_control_plane_operator.sh", "closeout"]
        if str(status.get("request_id", "") or "").strip():
            closeout_bits.extend(["--request-id", str(status.get("request_id", "") or "").strip()])
        if str(status.get("lane", "") or "").strip():
            closeout_bits.extend(["--lane", str(status.get("lane", "") or "").strip()])
        closeout_bits.extend(scope_args)
        commands.append(" ".join(bit for bit in closeout_bits if str(bit).strip()))
    return list(dict.fromkeys(command.strip() for command in commands if command.strip()))


def _build_handoff_cli_commands(*, scope: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "status", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "batch-closeout", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_web_console.sh"]).strip(),
        " ".join(["scripts/run_control_plane_client_smoke.sh", "--profile", "metadata-only", "--write-freeze-report"]).strip(),
        " ".join(["scripts/run_control_plane_stdio_client_smoke.sh", "--profile", "metadata-only", "--write-freeze-report"]).strip(),
    ]
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_review_cli_commands(*, scope: dict, lane: str, parent_run_id: str) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = []
    review_bits = ["scripts/run_control_plane_operator.sh", "review-bundle"]
    if lane:
        review_bits.extend(["--lane", lane])
    if parent_run_id:
        review_bits.extend(["--parent-run-id", parent_run_id])
    review_bits.extend(scope_args)
    commands.append(" ".join(bit for bit in review_bits if str(bit).strip()))
    closeout_bits = ["scripts/run_control_plane_operator.sh", "closeout"]
    if lane:
        closeout_bits.extend(["--lane", lane])
    if parent_run_id:
        closeout_bits.extend(["--parent-run-id", parent_run_id])
    closeout_bits.extend(scope_args)
    commands.append(" ".join(bit for bit in closeout_bits if str(bit).strip()))
    commands.append(" ".join(["scripts/run_control_plane_operator.sh", "handoff-pack", *scope_args]).strip())
    commands.append(" ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip())
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_artifact_catalog_cli_commands(*, scope: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "handoff-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_web_console.sh"]).strip(),
    ]
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_delta_cli_commands(*, scope: dict, delta: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "handoff-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
    ]
    if str(delta.get("status", "") or "") == "insufficient_history":
        commands.insert(0, " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip())
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_contract_drift_cli_commands(*, scope: dict, drift: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
    ]
    if list(dict(drift.get("identity_gaps", {}) or {}).get("surfaces", []) or []):
        commands.append(" ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip())
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_audit_timeline_cli_commands(*, scope: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "status", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "audit-timeline", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
    ]
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_resume_cli_commands(*, scope: dict, latest_surfaces: dict, resume_assessment: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [" ".join(["scripts/run_control_plane_operator.sh", "status", *scope_args]).strip()]
    if str(resume_assessment.get("resume_mode", "") or "") == "refresh_delta":
        commands.extend(
            [
                " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
                " ".join(["scripts/run_control_plane_operator.sh", "handoff-pack", *scope_args]).strip(),
                " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
            ]
        )
    elif str(resume_assessment.get("resume_mode", "") or "") == "stabilize_contract_identity":
        commands.extend(
            [
                " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip(),
                " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
                " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
            ]
        )
    else:
        last_command = str(dict(latest_surfaces.get("operator_receipt", {}) or {}).get("command", "") or "").strip()
        if last_command:
            commands.append(" ".join(["scripts/run_control_plane_operator.sh", last_command, *scope_args]).strip())
        commands.append(" ".join(["scripts/run_control_plane_operator.sh", "resume-pack", *scope_args]).strip())
    commands.append(" ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip())
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_release_checklist_cli_commands(*, scope: dict, checks: list[dict]) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "release-checklist", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
    ]
    failed_checks = [str(item.get("check_name", "") or "") for item in checks if str(item.get("status", "") or "") != "pass"]
    command_map = {
        "web_console_latest_pointer": "scripts/run_control_plane_web_console.sh",
        "web_console_bi_sqlite": "scripts/run_control_plane_web_console.sh",
        "artifact_catalog": " ".join(["scripts/run_control_plane_operator.sh", "artifact-catalog", *scope_args]).strip(),
        "handoff_pack": " ".join(["scripts/run_control_plane_operator.sh", "handoff-pack", *scope_args]).strip(),
        "review_bundle": " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        "delta_pack": " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
        "contract_drift": " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
        "audit_timeline": " ".join(["scripts/run_control_plane_operator.sh", "audit-timeline", *scope_args]).strip(),
        "resume_pack": " ".join(["scripts/run_control_plane_operator.sh", "resume-pack", *scope_args]).strip(),
        "operator_receipt": " ".join(["scripts/run_control_plane_operator.sh", "status", *scope_args]).strip(),
    }
    for name in failed_checks:
        command = command_map.get(name)
        if command:
            commands.append(command)
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _select_batch_closeout_lane(statuses: list[dict]) -> str:
    lane_summaries = _build_batch_closeout_lane_summaries(statuses=statuses, limit=1)
    if not lane_summaries:
        return ""
    return str(lane_summaries[0].get("lane", "") or "")


def _build_batch_closeout_lane_summaries(*, statuses: list[dict], limit: int) -> list[dict]:
    lane_index: dict[str, list[dict]] = {}
    for item in statuses:
        lane = str(item.get("lane", "") or "").strip()
        if not lane:
            continue
        lane_index.setdefault(lane, []).append(dict(item))
    summaries = []
    for lane, items in lane_index.items():
        summaries.append(_build_batch_closeout_lane_summary(selected_lane=lane, statuses=items))
    summaries.sort(key=_batch_closeout_lane_summary_sort_key, reverse=True)
    return summaries[: max(int(limit or 10), 1)]


def _build_batch_closeout_lane_summary(*, selected_lane: str, statuses: list[dict]) -> dict:
    items = list(statuses or [])
    return {
        "lane": str(selected_lane or "").strip(),
        "request_count": len(items),
        "pending_approval_count": sum(1 for item in items if item.get("request_status") == "approved" and item.get("execution_status") == "pending"),
        "active_lease_count": sum(1 for item in items if item.get("lease_status") == "active" and item.get("execution_status") == "pending"),
        "recovery_required_count": sum(1 for item in items if item.get("recovery_status") == "recovery_pending"),
        "terminal_count": sum(1 for item in items if bool(item.get("is_terminal"))),
        "latest_event_at": max((str(item.get("latest_event_at", "") or "") for item in items), default=""),
    }


def _build_batch_closeout_work_item(*, scope: dict, status: dict) -> dict:
    recommendation = _build_closeout_recommendation(status)
    return {
        "request_id": str(status.get("request_id", "") or ""),
        "parent_run_id": str(status.get("parent_run_id", "") or ""),
        "lane": str(status.get("lane", "") or ""),
        "status": dict(status or {}),
        "recommended_action": recommendation,
        "recommended_cli_commands": _build_closeout_cli_commands(
            scope=scope,
            matched=status,
            recommendation=recommendation,
        ),
    }


def _batch_closeout_status_sort_key(status: dict) -> tuple[int, int, int, int, str, str]:
    recovery_score = 1 if str(status.get("recovery_status", "") or "") == "recovery_pending" else 0
    active_lease_score = 1 if str(status.get("lease_status", "") or "") == "active" and str(status.get("execution_status", "") or "") == "pending" else 0
    pending_score = 1 if str(status.get("request_status", "") or "") == "approved" and str(status.get("execution_status", "") or "") == "pending" else 0
    terminal_score = 0 if bool(status.get("is_terminal")) else 1
    return (
        recovery_score,
        active_lease_score,
        pending_score,
        terminal_score,
        str(status.get("latest_event_at", "") or ""),
        str(status.get("request_id", "") or ""),
    )


def _batch_closeout_lane_summary_sort_key(summary: dict) -> tuple[int, int, int, int, str, str]:
    return (
        int(summary.get("recovery_required_count", 0) or 0),
        int(summary.get("active_lease_count", 0) or 0),
        int(summary.get("pending_approval_count", 0) or 0),
        int(summary.get("request_count", 0) or 0),
        str(summary.get("latest_event_at", "") or ""),
        str(summary.get("lane", "") or ""),
    )


def _lane_execute_tool_name(lane: str) -> str:
    from solo_agent.control_plane.operator_workflow_owner import lane_execute_tool_name

    return lane_execute_tool_name(lane) or "inspect_parent_approval_ledger"


def _read_latest_json_artifact(directory: Path, pattern: str) -> dict:
    candidates = sorted(directory.glob(pattern))
    if not candidates:
        return {}
    latest = candidates[-1]
    payload = _read_json_if_exists(latest)
    if payload:
        payload["artifact_path"] = str(latest)
    return payload


def _read_json_if_exists(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(payload, dict):
        payload.setdefault("artifact_path", str(path))
        return payload
    return {"artifact_path": str(path), "payload": payload}


def _read_compact_json_if_exists(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = 0
    if size_bytes > MAX_COMPACT_ARTIFACT_BYTES:
        return {
            "status": "oversized_artifact",
            "contract_name": "oversized_artifact",
            "artifact_path": str(path),
            "summary": {
                "overall_status": "attention",
                "reason": f"artifact exceeds safe read threshold ({size_bytes} bytes)",
            },
        }
    payload = _read_json_if_exists(path)
    if not payload:
        return {}
    compact: dict[str, object] = {}
    for key in (
        "status",
        "contract_name",
        "generated_at",
        "collected_at",
        "sent_at",
        "artifact_path",
        "artifact_root",
        "command",
        "result_status",
        "snapshot_id",
        "bi_manifest_path",
        "output_dir",
        "profile",
        "severity",
        "transport",
    ):
        if key in payload:
            compact[key] = payload[key]
    if isinstance(payload.get("summary"), dict):
        compact["summary"] = dict(payload["summary"])
    if isinstance(payload.get("slim_projection"), dict):
        compact["slim_projection"] = dict(payload["slim_projection"])
    commands = payload.get("recommended_cli_commands")
    if isinstance(commands, list):
        compact["recommended_cli_commands"] = [str(item).strip() for item in commands if str(item).strip()]
    return compact


def _read_recent_json_artifacts(directory: Path, pattern: str, *, limit: int) -> list[dict]:
    candidates = sorted(directory.glob(pattern))
    payloads: list[dict] = []
    for path in candidates[-max(int(limit or 1), 1):]:
        payload = _read_json_if_exists(path)
        if payload:
            payloads.append(payload)
    return payloads


def _prune_artifact_history(*, directory: Path, pattern: str, keep: int = ARTIFACT_HISTORY_RETENTION_LIMIT) -> list[str]:
    candidates = sorted(path for path in directory.glob(pattern) if path.is_file())
    retained = max(int(keep or ARTIFACT_HISTORY_RETENTION_LIMIT), 1)
    removed_paths: list[str] = []
    for path in candidates[:-retained]:
        try:
            path.unlink()
        except OSError:
            continue
        removed_paths.append(str(path))
    return removed_paths


def _artifact_history_timestamp() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")


def _artifact_timestamp(payload: dict) -> str:
    return str(payload.get("generated_at", "") or payload.get("collected_at", "") or payload.get("sent_at", "") or "")


def _build_summary_field_changes(*, previous: dict, current: dict, fields: list[str]) -> list[dict]:
    changes: list[dict] = []
    for field in fields:
        previous_value = previous.get(field)
        current_value = current.get(field)
        if previous_value != current_value:
            changes.append(
                {
                    "field": field,
                    "previous": previous_value,
                    "current": current_value,
                }
            )
    return changes


def _build_handoff_summary(latest_artifacts: dict) -> dict:
    web_console = dict(latest_artifacts.get("web_console", {}) or {})
    telegram_inbox = dict(latest_artifacts.get("telegram_inbox", {}) or {})
    contract_freeze_local = dict(latest_artifacts.get("contract_freeze_local", {}) or {})
    contract_freeze_stdio = dict(latest_artifacts.get("contract_freeze_stdio", {}) or {})
    client_smoke = dict(latest_artifacts.get("client_smoke", {}) or {})
    stdio_client_smoke = dict(latest_artifacts.get("stdio_client_smoke", {}) or {})
    gate = dict(latest_artifacts.get("gate", {}) or {})
    review = dict(latest_artifacts.get("review", {}) or {})
    artifact_catalog = dict(latest_artifacts.get("artifact_catalog", {}) or {})
    delta = dict(latest_artifacts.get("delta", {}) or {})
    contract_drift = dict(latest_artifacts.get("contract_drift", {}) or {})
    audit_timeline = dict(latest_artifacts.get("audit_timeline", {}) or {})
    resume_pack = dict(latest_artifacts.get("resume_pack", {}) or {})
    release_checklist = dict(latest_artifacts.get("release_checklist", {}) or {})
    operator_receipt = dict(latest_artifacts.get("operator_receipt", {}) or {})
    return {
        "web_console_snapshot_id": str(web_console.get("snapshot_id", "") or ""),
        "web_console_generated_at": str(web_console.get("generated_at", "") or ""),
        "telegram_last_sent_at": str(telegram_inbox.get("sent_at", "") or telegram_inbox.get("generated_at", "") or ""),
        "telegram_last_severity": str(telegram_inbox.get("severity", "") or dict(telegram_inbox.get("delivery_plan", {}) or {}).get("severity", "") or ""),
        "client_smoke_overall_status": str(dict(client_smoke.get("summary", {}) or {}).get("overall_status", "") or ""),
        "stdio_client_smoke_overall_status": str(dict(stdio_client_smoke.get("summary", {}) or {}).get("overall_status", "") or ""),
        "gate_overall_status": str(dict(gate.get("summary", {}) or {}).get("overall_status", "") or ""),
        "review_generated_at": str(review.get("generated_at", "") or ""),
        "artifact_catalog_collected_at": str(artifact_catalog.get("collected_at", "") or artifact_catalog.get("generated_at", "") or ""),
        "artifact_catalog_available_count": int(dict(artifact_catalog.get("summary", {}) or {}).get("available_count", 0) or 0),
        "freeze_local_transport": str(contract_freeze_local.get("transport", "") or ""),
        "freeze_stdio_transport": str(contract_freeze_stdio.get("transport", "") or ""),
        "freeze_cockpit_count": len(list(dict(contract_freeze_local.get("cockpit_registry", {}) or {}).get("cockpits", []) or [])),
        "delta_status": str(delta.get("status", "") or ""),
        "contract_drift_overall_status": str(dict(contract_drift.get("summary", {}) or {}).get("overall_status", "") or ""),
        "audit_timeline_latest_event_at": str(dict(audit_timeline.get("summary", {}) or {}).get("latest_generated_at", "") or ""),
        "resume_last_command": str(dict(resume_pack.get("summary", {}) or {}).get("last_command", "") or ""),
        "release_checklist_overall_status": str(dict(release_checklist.get("summary", {}) or {}).get("overall_status", "") or ""),
        "operator_receipt_command": str(operator_receipt.get("command", "") or ""),
    }


def _write_handoff_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    handoff_dir = Path(artifact_root).expanduser().resolve() / "handoff"
    handoff_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = handoff_dir / f"control-plane-handoff-{timestamp}.json"
    latest_path = handoff_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=handoff_dir, pattern="control-plane-handoff-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _build_review_summary(bundle: dict) -> dict:
    ledger_payload = dict(bundle.get("approval_ledger", {}) or {})
    receipts_payload = dict(bundle.get("execution_receipts", {}) or {})
    latest_artifacts = dict(bundle.get("latest_artifacts", {}) or {})
    handoff = dict(latest_artifacts.get("handoff", {}) or {})
    freeze_local = dict(latest_artifacts.get("contract_freeze_local", {}) or {})
    freeze_stdio = dict(latest_artifacts.get("contract_freeze_stdio", {}) or {})
    gate = dict(latest_artifacts.get("gate", {}) or {})
    status_window = dict(bundle.get("status_window", {}) or {})
    return {
        "status_window_count": int(status_window.get("count", 0) or 0),
        "lane_summary_count": len(list(status_window.get("lane_summaries", []) or [])),
        "ledger_request_count": int(ledger_payload.get("count", len(list(ledger_payload.get("request_statuses", []) or []))) or 0),
        "receipt_count": int(receipts_payload.get("count", len(list(receipts_payload.get("items", []) or []))) or 0),
        "handoff_generated_at": str(handoff.get("collected_at", "") or handoff.get("generated_at", "") or ""),
        "handoff_gate_overall_status": str(dict(handoff.get("summary", {}) or {}).get("gate_overall_status", "") or ""),
        "freeze_local_transport": str(freeze_local.get("transport", "") or ""),
        "freeze_stdio_transport": str(freeze_stdio.get("transport", "") or ""),
        "gate_overall_status": str(dict(gate.get("summary", {}) or {}).get("overall_status", "") or ""),
    }


def _write_review_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    review_dir = Path(artifact_root).expanduser().resolve() / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = review_dir / f"control-plane-review-{timestamp}.json"
    latest_path = review_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=review_dir, pattern="control-plane-review-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _build_artifact_catalog_entries(*, artifact_root: str) -> list[dict]:
    entries: list[dict] = []
    for spec in _artifact_catalog_specs():
        key = str(spec["key"])
        payload = (
            _read_latest_json_artifact(Path(artifact_root) / str(spec["directory"]), str(spec["pattern"]))
            if spec["mode"] == "latest_glob"
            else _read_json_if_exists(Path(artifact_root) / str(spec["path"]))
        )
        artifact_path = str(payload.get("artifact_path", "") or "")
        contract_name = str(payload.get("contract_name", "") or "")
        generated_at = str(
            payload.get("generated_at", "")
            or payload.get("collected_at", "")
            or payload.get("sent_at", "")
            or ""
        )
        entries.append(
            {
                "surface": key,
                "status": "available" if artifact_path else "missing",
                "artifact_path": artifact_path,
                "contract_name": contract_name,
                "generated_at": generated_at,
                "summary": _extract_artifact_catalog_entry_summary(key=key, payload=payload),
            }
        )
    return entries


def _artifact_catalog_specs() -> list[dict]:
    return [
        {"key": "web_console", "mode": "file", "path": "web-console/latest.json"},
        {"key": "telegram_inbox", "mode": "file", "path": "telegram-inbox/latest.json"},
        {"key": "contract_freeze_local", "mode": "file", "path": "contract-freeze/latest-local.json"},
        {"key": "contract_freeze_stdio", "mode": "file", "path": "contract-freeze/latest-stdio.json"},
        {"key": "client_smoke", "mode": "latest_glob", "directory": "client-smoke", "pattern": "control-plane-client-smoke-*.json"},
        {"key": "stdio_client_smoke", "mode": "latest_glob", "directory": "stdio-client-smoke", "pattern": "control-plane-stdio-client-smoke-*.json"},
        {"key": "gate", "mode": "latest_glob", "directory": "gate", "pattern": "control-plane-gate-*.json"},
        {"key": "operator_receipt", "mode": "file", "path": "operator-receipts/latest.json"},
        {"key": "handoff", "mode": "file", "path": "handoff/latest.json"},
        {"key": "review", "mode": "file", "path": "review/latest.json"},
        {"key": "review_super", "mode": "file", "path": "review-super/latest.json"},
        {"key": "delta", "mode": "file", "path": "delta/latest.json"},
        {"key": "contract_drift", "mode": "file", "path": "contract-drift/latest.json"},
        {"key": "audit_timeline", "mode": "file", "path": "audit-timeline/latest.json"},
        {"key": "resume_pack", "mode": "file", "path": "resume/latest.json"},
        {"key": "release_checklist", "mode": "file", "path": "release-checklist/latest.json"},
    ]


def _extract_artifact_catalog_entry_summary(*, key: str, payload: dict) -> dict:
    if not payload:
        return {}
    summary = dict(payload.get("summary", {}) or {})
    if key == "telegram_inbox":
        return {
            "severity": str(payload.get("severity", "") or ""),
            "sent_at": str(payload.get("sent_at", "") or payload.get("generated_at", "") or ""),
        }
    if key in {"client_smoke", "stdio_client_smoke", "gate"}:
        return {
            "overall_status": str(dict(payload.get("summary", {}) or {}).get("overall_status", "") or ""),
            "profile": str(payload.get("profile", "") or ""),
        }
    if key == "web_console":
        return {
            "snapshot_id": str(payload.get("snapshot_id", "") or ""),
            "bi_manifest_path": str(payload.get("bi_manifest_path", "") or ""),
        }
    if key == "operator_receipt":
        return {
            "command": str(payload.get("command", "") or ""),
            "result_status": str(payload.get("result_status", "") or ""),
        }
    if key in {"handoff", "review", "review_super"}:
        return summary
    if key in {"delta", "contract_drift", "audit_timeline", "resume_pack", "release_checklist"}:
        return summary
    return summary


def _build_artifact_catalog_summary(entries: list[dict]) -> dict:
    available = [entry for entry in entries if entry.get("status") == "available"]
    missing = [str(entry.get("surface", "") or "") for entry in entries if entry.get("status") != "available"]
    return {
        "surface_count": len(entries),
        "available_count": len(available),
        "missing_count": len(missing),
        "missing_surfaces": missing,
        "available_surfaces": [str(entry.get("surface", "") or "") for entry in available],
    }


def _write_artifact_catalog_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    catalog_dir = Path(artifact_root).expanduser().resolve() / "catalog"
    catalog_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = catalog_dir / f"control-plane-artifact-catalog-{timestamp}.json"
    latest_path = catalog_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=catalog_dir, pattern="control-plane-artifact-catalog-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def write_operator_run_receipt(*, artifact_root: str, command: str, result: dict) -> dict:
    receipt_dir = Path(artifact_root).expanduser().resolve() / "operator-receipts"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    payload = _build_operator_run_receipt_payload(command=command, result=result)
    timestamp = _artifact_history_timestamp()
    command_slug = str(command or "unknown").strip().replace("_", "-")
    history_path = receipt_dir / f"operator-run-receipt-{command_slug}-{timestamp}.json"
    latest_path = receipt_dir / "latest.json"
    latest_command_path = receipt_dir / f"latest-{command_slug}.json"
    history_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_command_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=receipt_dir, pattern="operator-run-receipt-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "latest_command_path": str(latest_command_path),
        "summary": dict(payload.get("summary", {}) or {}),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _build_operator_run_receipt_payload(*, command: str, result: dict) -> dict:
    generated_at = str(result.get("generated_at", "") or result.get("collected_at", "") or datetime.now().astimezone().isoformat())
    return {
        "status": "ok",
        "contract_name": "control_plane_operator_run_receipt_v1",
        "generated_at": generated_at,
        "command": str(command or "").strip(),
        "session_scope": dict(result.get("session_scope", {}) or {}),
        "operator_trigger": dict(result.get("operator_trigger", {}) or {}),
        "result_status": str(result.get("status", "") or ""),
        "summary": _build_operator_run_receipt_summary(command=command, result=result),
    }


def _build_operator_run_receipt_summary(*, command: str, result: dict) -> dict:
    summary: dict[str, object] = {
        "command": str(command or "").strip(),
        "result_status": str(result.get("status", "") or ""),
    }
    if command == "status":
        summary.update(
            {
                "focus_lane": str(dict(result.get("batch_governance", {}) or {}).get("recommended_focus_lane", {}).get("lane", "") or ""),
                "gate_overall_status": str(dict(dict(result.get("gate", {}) or {}).get("summary", {}) or {}).get("overall_status", "") or ""),
                "pending_approval_count": int(dict(dict(result.get("actions", {}) or {}).get("summary", {}) or {}).get("pending_approval_count", 0) or 0),
            }
        )
    elif command == "closeout":
        selected = dict(result.get("selected_request", {}) or {})
        summary.update(
            {
                "lane": str(selected.get("lane", "") or ""),
                "request_id": str(selected.get("request_id", "") or ""),
                "parent_run_id": str(selected.get("parent_run_id", "") or ""),
                "recommended_tool": str(dict(result.get("recommended_action", {}) or {}).get("tool_name", "") or ""),
            }
        )
    elif command == "batch-closeout":
        summary.update(
            {
                "selected_lane": str(result.get("selected_lane", "") or ""),
                "request_count": int(dict(result.get("lane_summary", {}) or {}).get("request_count", 0) or 0),
                "recovery_required_count": int(dict(result.get("lane_summary", {}) or {}).get("recovery_required_count", 0) or 0),
            }
        )
    elif command == "artifact-catalog":
        artifact_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "available_count": int(artifact_summary.get("available_count", 0) or 0),
                "missing_count": int(artifact_summary.get("missing_count", 0) or 0),
            }
        )
    elif command == "handoff-pack":
        handoff_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "gate_overall_status": str(handoff_summary.get("gate_overall_status", "") or ""),
                "review_generated_at": str(handoff_summary.get("review_generated_at", "") or ""),
            }
        )
    elif command == "review-bundle":
        review_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "receipt_count": int(review_summary.get("receipt_count", 0) or 0),
                "ledger_request_count": int(review_summary.get("ledger_request_count", 0) or 0),
                "gate_overall_status": str(review_summary.get("gate_overall_status", "") or ""),
            }
        )
    elif command == "delta-pack":
        delta_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "changed_surface_count": int(delta_summary.get("changed_surface_count", 0) or 0),
                "delta_status": str(delta_summary.get("delta_status", "") or ""),
            }
        )
    elif command == "contract-drift":
        drift_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "overall_status": str(drift_summary.get("overall_status", "") or ""),
                "drift_count": int(drift_summary.get("drift_count", 0) or 0),
                "identity_gap_count": int(drift_summary.get("identity_gap_count", 0) or 0),
            }
        )
    elif command == "audit-timeline":
        timeline_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "event_count": int(timeline_summary.get("event_count", 0) or 0),
                "latest_event_type": str(timeline_summary.get("latest_event_type", "") or ""),
            }
        )
    elif command == "resume-pack":
        resume_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "last_command": str(resume_summary.get("last_command", "") or ""),
                "resume_mode": str(resume_summary.get("resume_mode", "") or ""),
            }
        )
    elif command == "release-checklist":
        checklist_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "overall_status": str(checklist_summary.get("overall_status", "") or ""),
                "failed_check_count": int(checklist_summary.get("failed_check_count", 0) or 0),
            }
        )
    elif command == "review-super-bundle":
        super_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "overall_status": str(super_summary.get("overall_status", "") or ""),
                "available_surface_count": int(super_summary.get("available_surface_count", 0) or 0),
                "checklist_overall_status": str(super_summary.get("checklist_overall_status", "") or ""),
            }
        )
    elif command == "mvp-bundle":
        mvp_summary = dict(result.get("summary", {}) or {})
        summary.update(
            {
                "overall_status": str(mvp_summary.get("overall_status", "") or ""),
                "open_count": int(mvp_summary.get("open_count", 0) or 0),
                "topic_run_count": int(mvp_summary.get("topic_run_count", 0) or 0),
                "missing_asset_count": int(mvp_summary.get("missing_asset_count", 0) or 0),
            }
        )
    return summary


def _build_operator_delta_surface(*, handoff_history: list[dict], review_history: list[dict], receipt_history: list[dict]) -> dict:
    current_handoff = dict(handoff_history[-1] if handoff_history else {})
    previous_handoff = dict(handoff_history[-2] if len(handoff_history) >= 2 else {})
    current_review = dict(review_history[-1] if review_history else {})
    previous_review = dict(review_history[-2] if len(review_history) >= 2 else {})
    current_receipt = dict(receipt_history[-1] if receipt_history else {})
    previous_receipt = dict(receipt_history[-2] if len(receipt_history) >= 2 else {})
    sufficient_history = len(handoff_history) >= 2 and len(review_history) >= 2
    handoff_changes = _build_summary_field_changes(
        previous=dict(previous_handoff.get("summary", {}) or {}),
        current=dict(current_handoff.get("summary", {}) or {}),
        fields=[
            "web_console_snapshot_id",
            "telegram_last_severity",
            "client_smoke_overall_status",
            "stdio_client_smoke_overall_status",
            "gate_overall_status",
            "artifact_catalog_available_count",
            "delta_status",
            "contract_drift_overall_status",
        ],
    ) if previous_handoff else []
    review_changes = _build_summary_field_changes(
        previous=dict(previous_review.get("summary", {}) or {}),
        current=dict(current_review.get("summary", {}) or {}),
        fields=[
            "status_window_count",
            "lane_summary_count",
            "ledger_request_count",
            "receipt_count",
            "handoff_gate_overall_status",
            "gate_overall_status",
        ],
    ) if previous_review else []
    receipt_changes = _build_summary_field_changes(
        previous=dict(previous_receipt.get("summary", {}) or {}),
        current=dict(current_receipt.get("summary", {}) or {}),
        fields=[
            "command",
            "result_status",
            "gate_overall_status",
            "overall_status",
        ],
    ) if previous_receipt else []
    changed_surfaces = [
        surface
        for surface, changes in (
            ("handoff", handoff_changes),
            ("review", review_changes),
            ("operator_receipt", receipt_changes),
        )
        if changes
    ]
    status = "ok" if sufficient_history else "insufficient_history"
    return {
        "status": status,
        "history_ready": sufficient_history,
        "handoff": {
            "current_path": str(current_handoff.get("artifact_path", "") or ""),
            "previous_path": str(previous_handoff.get("artifact_path", "") or ""),
            "current_collected_at": _artifact_timestamp(current_handoff),
            "previous_collected_at": _artifact_timestamp(previous_handoff),
            "changes": handoff_changes,
        },
        "review": {
            "current_path": str(current_review.get("artifact_path", "") or ""),
            "previous_path": str(previous_review.get("artifact_path", "") or ""),
            "current_generated_at": _artifact_timestamp(current_review),
            "previous_generated_at": _artifact_timestamp(previous_review),
            "changes": review_changes,
        },
        "operator_receipt": {
            "current_path": str(current_receipt.get("artifact_path", "") or ""),
            "previous_path": str(previous_receipt.get("artifact_path", "") or ""),
            "current_generated_at": _artifact_timestamp(current_receipt),
            "previous_generated_at": _artifact_timestamp(previous_receipt),
            "changes": receipt_changes,
        },
        "changed_surfaces": changed_surfaces,
        "delta_assessment": _build_operator_delta_assessment(
            sufficient_history=sufficient_history,
            changed_surfaces=changed_surfaces,
            handoff_changes=handoff_changes,
            review_changes=review_changes,
        ),
    }


def _build_operator_delta_assessment(
    *,
    sufficient_history: bool,
    changed_surfaces: list[str],
    handoff_changes: list[dict],
    review_changes: list[dict],
) -> dict:
    if not sufficient_history:
        return {
            "delta_grade": "insufficient",
            "primary_driver": "history_not_ready",
            "governance_action": "collect_more_real_runs",
        }
    if not changed_surfaces:
        return {
            "delta_grade": "stable",
            "primary_driver": "no_surface_changes",
            "governance_action": "observe_stable_read_surface",
        }
    important_fields = {"gate_overall_status", "receipt_count", "ledger_request_count", "artifact_catalog_available_count"}
    has_material_change = any(change.get("field") in important_fields for change in handoff_changes + review_changes)
    return {
        "delta_grade": "medium" if has_material_change else "low",
        "primary_driver": changed_surfaces[0],
        "governance_action": "review_read_surface_delta",
    }


def _build_operator_delta_summary(delta: dict) -> dict:
    changed_surfaces = list(delta.get("changed_surfaces", []) or [])
    assessment = dict(delta.get("delta_assessment", {}) or {})
    delta_status = str(delta.get("status", "") or "")
    if delta_status == "insufficient_history":
        overall_status = "attention"
        reason = "delta history 尚未形成，先补一轮 review/handoff/delta"
    elif changed_surfaces:
        overall_status = "attention"
        reason = "检测到 read surface 变化，优先复核变更摘要"
    else:
        overall_status = "passed"
        reason = "最近两轮 read surface 无差异"
    return {
        "delta_status": delta_status,
        "overall_status": overall_status,
        "reason": reason,
        "history_ready": bool(delta.get("history_ready")),
        "changed_surface_count": len(changed_surfaces),
        "changed_surfaces": changed_surfaces,
        "delta_grade": str(assessment.get("delta_grade", "") or ""),
        "governance_action": str(assessment.get("governance_action", "") or ""),
    }


def _write_delta_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    delta_dir = Path(artifact_root).expanduser().resolve() / "delta"
    delta_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = delta_dir / f"control-plane-delta-{timestamp}.json"
    latest_path = delta_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=delta_dir, pattern="control-plane-delta-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _build_operator_contract_drift_surface(*, catalog_history: list[dict]) -> dict:
    current_catalog = dict(catalog_history[-1] if catalog_history else {})
    previous_catalog = dict(catalog_history[-2] if len(catalog_history) >= 2 else {})
    current_entries = {str(item.get("surface", "") or ""): dict(item) for item in list(current_catalog.get("entries", []) or [])}
    previous_entries = {str(item.get("surface", "") or ""): dict(item) for item in list(previous_catalog.get("entries", []) or [])}
    surfaces = sorted(set(current_entries) | set(previous_entries))
    contract_changes = []
    availability_changes = []
    identity_gap_surfaces = []
    for surface in surfaces:
        current_entry = dict(current_entries.get(surface, {}) or {})
        previous_entry = dict(previous_entries.get(surface, {}) or {})
        current_status = str(current_entry.get("status", "") or "")
        previous_status = str(previous_entry.get("status", "") or "")
        current_contract_name = str(current_entry.get("contract_name", "") or "")
        previous_contract_name = str(previous_entry.get("contract_name", "") or "")
        if previous_entry and current_status != previous_status:
            availability_changes.append(
                {
                    "surface": surface,
                    "previous_status": previous_status,
                    "current_status": current_status,
                }
            )
        if previous_entry and current_contract_name != previous_contract_name:
            contract_changes.append(
                {
                    "surface": surface,
                    "previous_contract_name": previous_contract_name,
                    "current_contract_name": current_contract_name,
                }
            )
        if current_status == "available" and not current_contract_name:
            identity_gap_surfaces.append(surface)
    added_surfaces = [surface for surface in surfaces if surface not in previous_entries and surface in current_entries]
    removed_surfaces = [surface for surface in surfaces if surface not in current_entries and surface in previous_entries]
    status = "ok" if len(catalog_history) >= 2 else "insufficient_history"
    return {
        "status": status,
        "current_catalog_path": str(current_catalog.get("artifact_path", "") or ""),
        "previous_catalog_path": str(previous_catalog.get("artifact_path", "") or ""),
        "current_collected_at": _artifact_timestamp(current_catalog),
        "previous_collected_at": _artifact_timestamp(previous_catalog),
        "surface_count": len(current_entries),
        "added_surfaces": added_surfaces,
        "removed_surfaces": removed_surfaces,
        "availability_changes": availability_changes,
        "contract_changes": contract_changes,
        "identity_gaps": {
            "count": len(identity_gap_surfaces),
            "surfaces": identity_gap_surfaces,
        },
    }


def _build_operator_contract_drift_summary(drift: dict) -> dict:
    drift_count = (
        len(list(drift.get("added_surfaces", []) or []))
        + len(list(drift.get("removed_surfaces", []) or []))
        + len(list(drift.get("availability_changes", []) or []))
        + len(list(drift.get("contract_changes", []) or []))
    )
    identity_gap_count = int(dict(drift.get("identity_gaps", {}) or {}).get("count", 0) or 0)
    overall_status = "passed" if drift_count == 0 and identity_gap_count == 0 and str(drift.get("status", "") or "") == "ok" else "attention"
    if str(drift.get("status", "") or "") == "insufficient_history":
        reason = "catalog history 尚未形成，先补两轮 artifact-catalog"
    elif identity_gap_count > 0:
        reason = "存在 artifact contract identity gap"
    elif drift_count > 0:
        reason = "最近两轮 catalog 出现 surface/contract 漂移"
    else:
        reason = "最近两轮 catalog contract identity 稳定"
    return {
        "comparison_status": str(drift.get("status", "") or ""),
        "overall_status": overall_status,
        "reason": reason,
        "drift_count": drift_count,
        "identity_gap_count": identity_gap_count,
        "added_surface_count": len(list(drift.get("added_surfaces", []) or [])),
        "removed_surface_count": len(list(drift.get("removed_surfaces", []) or [])),
    }


def _write_contract_drift_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    drift_dir = Path(artifact_root).expanduser().resolve() / "contract-drift"
    drift_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = drift_dir / f"control-plane-contract-drift-{timestamp}.json"
    latest_path = drift_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=drift_dir, pattern="control-plane-contract-drift-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _build_operator_audit_timeline_events(*, artifact_root: str, limit: int) -> list[dict]:
    event_specs = [
        {"event_type": "operator_receipt", "directory": "operator-receipts", "pattern": "operator-run-receipt-*.json"},
        {"event_type": "artifact_catalog", "directory": "catalog", "pattern": "control-plane-artifact-catalog-*.json"},
        {"event_type": "handoff", "directory": "handoff", "pattern": "control-plane-handoff-*.json"},
        {"event_type": "review", "directory": "review", "pattern": "control-plane-review-*.json"},
        {"event_type": "review_super", "directory": "review-super", "pattern": "control-plane-review-super-*.json"},
        {"event_type": "delta", "directory": "delta", "pattern": "control-plane-delta-*.json"},
        {"event_type": "contract_drift", "directory": "contract-drift", "pattern": "control-plane-contract-drift-*.json"},
    ]
    events: list[dict] = []
    per_source_limit = max(int(limit or 20), 1)
    for spec in event_specs:
        payloads = _read_recent_json_artifacts(
            Path(artifact_root) / str(spec["directory"]),
            str(spec["pattern"]),
            limit=per_source_limit,
        )
        for payload in payloads:
            events.append(
                {
                    "event_type": str(spec["event_type"]),
                    "generated_at": _artifact_timestamp(payload),
                    "artifact_path": str(payload.get("artifact_path", "") or ""),
                    "contract_name": str(payload.get("contract_name", "") or ""),
                    "summary": dict(payload.get("summary", {}) or {}),
                    "status": str(payload.get("status", "") or ""),
                }
            )
    events.sort(
        key=lambda item: (
            str(item.get("generated_at", "") or ""),
            str(item.get("event_type", "") or ""),
            str(item.get("artifact_path", "") or ""),
        ),
        reverse=True,
    )
    return events[:per_source_limit]


def _build_operator_audit_timeline_summary(events: list[dict]) -> dict:
    latest_event = dict(events[0] if events else {})
    counts: dict[str, int] = {}
    for item in events:
        event_type = str(item.get("event_type", "") or "")
        counts[event_type] = counts.get(event_type, 0) + 1
    overall_status = "passed" if events else "idle"
    reason = "timeline 已收集最近 operator audit 事件" if events else "尚无 operator artifact timeline 事件"
    return {
        "overall_status": overall_status,
        "reason": reason,
        "event_count": len(events),
        "event_type_counts": counts,
        "latest_event_type": str(latest_event.get("event_type", "") or ""),
        "latest_generated_at": str(latest_event.get("generated_at", "") or ""),
    }


def _write_audit_timeline_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    timeline_dir = Path(artifact_root).expanduser().resolve() / "audit-timeline"
    timeline_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = timeline_dir / f"control-plane-audit-timeline-{timestamp}.json"
    latest_path = timeline_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=timeline_dir, pattern="control-plane-audit-timeline-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _read_operator_resume_surfaces(*, artifact_root: str) -> dict:
    base = Path(artifact_root)
    return {
        "artifact_catalog": _read_compact_json_if_exists(base / "catalog" / "latest.json"),
        "operator_receipt": _read_compact_json_if_exists(base / "operator-receipts" / "latest.json"),
        "handoff": _read_compact_json_if_exists(base / "handoff" / "latest.json"),
        "review": _read_compact_json_if_exists(base / "review" / "latest.json"),
        "review_super": _read_compact_json_if_exists(base / "review-super" / "latest.json"),
        "delta": _read_compact_json_if_exists(base / "delta" / "latest.json"),
        "contract_drift": _read_compact_json_if_exists(base / "contract-drift" / "latest.json"),
        "audit_timeline": _read_compact_json_if_exists(base / "audit-timeline" / "latest.json"),
    }


def _build_operator_resume_assessment(latest_surfaces: dict) -> dict:
    delta = dict(latest_surfaces.get("delta", {}) or {})
    contract_drift = dict(latest_surfaces.get("contract_drift", {}) or {})
    receipt = dict(latest_surfaces.get("operator_receipt", {}) or {})
    drift_summary = dict(contract_drift.get("summary", {}) or {})
    if str(delta.get("status", "") or "") == "insufficient_history":
        return {
            "resume_mode": "refresh_delta",
            "reason": "delta history 尚未形成，先补一轮 review/handoff/delta",
        }
    if str(drift_summary.get("overall_status", "") or "") == "attention":
        return {
            "resume_mode": "stabilize_contract_identity",
            "reason": "contract drift sentinel 发现 attention，先稳定 catalog/contract identity",
        }
    return {
        "resume_mode": "continue_cli_triage",
        "reason": f"延续最近一次 operator 命令: {str(receipt.get('command', '') or 'status')}",
    }


def _build_operator_resume_summary(*, latest_surfaces: dict, resume_assessment: dict) -> dict:
    receipt = dict(latest_surfaces.get("operator_receipt", {}) or {})
    delta = dict(latest_surfaces.get("delta", {}) or {})
    timeline = dict(latest_surfaces.get("audit_timeline", {}) or {})
    drift_summary = dict(dict(latest_surfaces.get("contract_drift", {}) or {}).get("summary", {}) or {})
    return {
        "overall_status": "passed" if str(resume_assessment.get("resume_mode", "") or "") == "continue_cli_triage" else "attention",
        "reason": str(resume_assessment.get("reason", "") or ""),
        "last_command": str(receipt.get("command", "") or ""),
        "last_result_status": str(receipt.get("result_status", "") or ""),
        "delta_status": str(delta.get("status", "") or ""),
        "drift_overall_status": str(drift_summary.get("overall_status", "") or ""),
        "timeline_event_count": int(dict(timeline.get("summary", {}) or {}).get("event_count", 0) or 0),
        "resume_mode": str(resume_assessment.get("resume_mode", "") or ""),
    }


def _write_resume_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    resume_dir = Path(artifact_root).expanduser().resolve() / "resume"
    resume_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = resume_dir / f"control-plane-resume-pack-{timestamp}.json"
    latest_path = resume_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=resume_dir, pattern="control-plane-resume-pack-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _read_operator_release_checklist_surfaces(*, artifact_root: str) -> dict:
    base = Path(artifact_root)
    return {
        "web_console": _read_compact_json_if_exists(base / "web-console" / "latest.json"),
        "artifact_catalog": _read_compact_json_if_exists(base / "catalog" / "latest.json"),
        "operator_receipt": _read_compact_json_if_exists(base / "operator-receipts" / "latest.json"),
        "handoff": _read_compact_json_if_exists(base / "handoff" / "latest.json"),
        "review": _read_compact_json_if_exists(base / "review" / "latest.json"),
        "delta": _read_compact_json_if_exists(base / "delta" / "latest.json"),
        "contract_drift": _read_compact_json_if_exists(base / "contract-drift" / "latest.json"),
        "audit_timeline": _read_compact_json_if_exists(base / "audit-timeline" / "latest.json"),
        "resume": _read_compact_json_if_exists(base / "resume" / "latest.json"),
        "release_checklist": _read_compact_json_if_exists(base / "release-checklist" / "latest.json"),
    }


def _build_operator_release_checks(*, latest_surfaces: dict) -> list[dict]:
    web_console = dict(latest_surfaces.get("web_console", {}) or {})
    contract_drift = dict(latest_surfaces.get("contract_drift", {}) or {})
    contract_drift_status = str(dict(contract_drift.get("summary", {}) or {}).get("overall_status", "") or "missing")
    checks = [
        _build_release_check(
            check_name="web_console_latest_pointer",
            passed=bool(web_console.get("artifact_path")),
            reason="存在 web console latest.json 稳定指针",
            detail=str(web_console.get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="web_console_bi_sqlite",
            passed=bool(_resolve_web_console_bi_sqlite_path(web_console)),
            reason="存在 Web/BI SQLite 导出",
            detail=_resolve_web_console_bi_sqlite_path(web_console),
        ),
        _build_release_check(
            check_name="artifact_catalog",
            passed=bool(dict(latest_surfaces.get("artifact_catalog", {}) or {}).get("artifact_path")),
            reason="存在 authoritative artifact catalog",
            detail=str(dict(latest_surfaces.get("artifact_catalog", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="operator_receipt",
            passed=bool(dict(latest_surfaces.get("operator_receipt", {}) or {}).get("artifact_path")),
            reason="存在 operator latest receipt",
            detail=str(dict(latest_surfaces.get("operator_receipt", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="handoff_pack",
            passed=bool(dict(latest_surfaces.get("handoff", {}) or {}).get("artifact_path")),
            reason="存在 handoff pack",
            detail=str(dict(latest_surfaces.get("handoff", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="review_bundle",
            passed=bool(dict(latest_surfaces.get("review", {}) or {}).get("artifact_path")),
            reason="存在 review bundle",
            detail=str(dict(latest_surfaces.get("review", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="delta_pack",
            passed=str(dict(latest_surfaces.get("delta", {}) or {}).get("status", "") or "") == "ok",
            reason="delta pack 已形成可比较历史",
            detail=str(dict(latest_surfaces.get("delta", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="contract_drift",
            passed=contract_drift_status == "passed",
            reason=f"contract drift sentinel 处于 {contract_drift_status}",
            detail=str(dict(contract_drift.get("artifact_paths", {}) or {}).get("latest_path", "") or str(contract_drift.get("artifact_path", "") or "")),
        ),
        _build_release_check(
            check_name="audit_timeline",
            passed=bool(dict(latest_surfaces.get("audit_timeline", {}) or {}).get("artifact_path")),
            reason="存在 audit timeline",
            detail=str(dict(latest_surfaces.get("audit_timeline", {}) or {}).get("artifact_path", "") or ""),
        ),
        _build_release_check(
            check_name="resume_pack",
            passed=bool(dict(latest_surfaces.get("resume", {}) or {}).get("artifact_path")),
            reason="存在 resume pack",
            detail=str(dict(latest_surfaces.get("resume", {}) or {}).get("artifact_path", "") or ""),
        ),
    ]
    return checks


def _build_release_check(*, check_name: str, passed: bool, reason: str, detail: str) -> dict:
    return {
        "check_name": check_name,
        "status": "pass" if passed else "attention",
        "reason": reason,
        "detail": detail,
    }


def _resolve_web_console_bi_sqlite_path(web_console: dict) -> str:
    bi_manifest_path = str(web_console.get("bi_manifest_path", "") or "")
    if bi_manifest_path:
        candidate = Path(bi_manifest_path).expanduser().resolve().parent / "control-plane-bi.sqlite"
        if candidate.exists():
            return str(candidate)
    output_dir = str(web_console.get("output_dir", "") or "")
    if output_dir:
        candidate = Path(output_dir).expanduser().resolve() / "bi" / "control-plane-bi.sqlite"
        if candidate.exists():
            return str(candidate)
    return ""


def _build_operator_release_checklist_summary(checks: list[dict]) -> dict:
    failed_checks = [str(item.get("check_name", "") or "") for item in checks if str(item.get("status", "") or "") != "pass"]
    return {
        "overall_status": "passed" if not failed_checks else "attention",
        "reason": "release 所需 read surfaces 已齐备" if not failed_checks else "仍有 release surface 未闭环",
        "check_count": len(checks),
        "failed_check_count": len(failed_checks),
        "failed_checks": failed_checks,
    }


def _write_release_checklist_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    checklist_dir = Path(artifact_root).expanduser().resolve() / "release-checklist"
    checklist_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = checklist_dir / f"control-plane-release-checklist-{timestamp}.json"
    latest_path = checklist_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=checklist_dir, pattern="control-plane-release-checklist-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


def _collect_handoff_latest_artifacts(*, artifact_root: str, runtime_config: dict, scope: dict) -> dict:
    latest_artifacts = {
        "web_console": _read_compact_json_if_exists(Path(artifact_root) / "web-console" / "latest.json"),
        "telegram_inbox": _read_compact_json_if_exists(Path(artifact_root) / "telegram-inbox" / "latest.json"),
        "contract_freeze_local": _read_compact_json_if_exists(Path(artifact_root) / "contract-freeze" / "latest-local.json"),
        "contract_freeze_stdio": _read_compact_json_if_exists(Path(artifact_root) / "contract-freeze" / "latest-stdio.json"),
        "client_smoke": _read_latest_json_artifact(Path(artifact_root) / "client-smoke", "control-plane-client-smoke-*.json"),
        "stdio_client_smoke": _read_latest_json_artifact(Path(artifact_root) / "stdio-client-smoke", "control-plane-stdio-client-smoke-*.json"),
        "gate": _read_latest_json_artifact(Path(artifact_root) / "gate", "control-plane-gate-*.json"),
        "operator_receipt": _read_compact_json_if_exists(Path(artifact_root) / "operator-receipts" / "latest.json"),
        "review": _read_compact_json_if_exists(Path(artifact_root) / "review" / "latest.json"),
        "delta": _read_compact_json_if_exists(Path(artifact_root) / "delta" / "latest.json"),
        "contract_drift": _read_compact_json_if_exists(Path(artifact_root) / "contract-drift" / "latest.json"),
        "audit_timeline": _read_compact_json_if_exists(Path(artifact_root) / "audit-timeline" / "latest.json"),
        "resume_pack": _read_compact_json_if_exists(Path(artifact_root) / "resume" / "latest.json"),
        "release_checklist": _read_compact_json_if_exists(Path(artifact_root) / "release-checklist" / "latest.json"),
    }
    latest_artifacts["artifact_catalog"] = build_operator_artifact_catalog_bundle(
        runtime_config=runtime_config,
        principal_id=str(scope.get("principal_id", "") or LOCAL_OPERATOR_PRINCIPAL_ID),
        capability_profile=str(scope.get("capability_profile", "") or LOCAL_OPERATOR_CAPABILITY_PROFILE),
        cockpit_name=str(scope.get("cockpit_name", "") or LOCAL_OPERATOR_COCKPIT_NAME),
        session_id=str(scope.get("session_id", "") or ""),
        write_artifact=False,
    )
    return latest_artifacts


def _build_operator_delta_slim_projection(bundle: dict) -> dict:
    summary = dict(bundle.get("summary", {}) or {})
    return {
        "surface": "delta_pack",
        "collected_at": str(bundle.get("collected_at", "") or ""),
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "changed_surface_count": int(summary.get("changed_surface_count", 0) or 0),
        "changed_surfaces": list(summary.get("changed_surfaces", []) or []),
    }


def _build_operator_contract_drift_slim_projection(bundle: dict) -> dict:
    summary = dict(bundle.get("summary", {}) or {})
    return {
        "surface": "contract_drift",
        "generated_at": str(bundle.get("generated_at", "") or ""),
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "drift_count": int(summary.get("drift_count", 0) or 0),
        "identity_gap_count": int(summary.get("identity_gap_count", 0) or 0),
    }


def _build_operator_audit_timeline_slim_projection(bundle: dict) -> dict:
    summary = dict(bundle.get("summary", {}) or {})
    return {
        "surface": "audit_timeline",
        "generated_at": str(bundle.get("generated_at", "") or ""),
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "event_count": int(summary.get("event_count", 0) or 0),
        "latest_event_type": str(summary.get("latest_event_type", "") or ""),
    }


def _build_operator_resume_slim_projection(bundle: dict) -> dict:
    summary = dict(bundle.get("summary", {}) or {})
    return {
        "surface": "resume_pack",
        "collected_at": str(bundle.get("collected_at", "") or ""),
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "resume_mode": str(summary.get("resume_mode", "") or ""),
        "last_command": str(summary.get("last_command", "") or ""),
    }


def _build_operator_release_checklist_slim_projection(bundle: dict) -> dict:
    summary = dict(bundle.get("summary", {}) or {})
    return {
        "surface": "release_checklist",
        "generated_at": str(bundle.get("generated_at", "") or ""),
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "failed_check_count": int(summary.get("failed_check_count", 0) or 0),
        "failed_checks": list(summary.get("failed_checks", []) or []),
    }


def _read_operator_review_super_surfaces(*, artifact_root: str) -> dict:
    base = Path(artifact_root)
    return {
        "review": _read_compact_json_if_exists(base / "review" / "latest.json"),
        "delta": _read_compact_json_if_exists(base / "delta" / "latest.json"),
        "contract_drift": _read_compact_json_if_exists(base / "contract-drift" / "latest.json"),
        "audit_timeline": _read_compact_json_if_exists(base / "audit-timeline" / "latest.json"),
        "resume": _read_compact_json_if_exists(base / "resume" / "latest.json"),
        "release_checklist": _read_compact_json_if_exists(base / "release-checklist" / "latest.json"),
    }


def _build_operator_review_super_summary(latest_surfaces: dict) -> dict:
    available_surface_count = sum(1 for payload in latest_surfaces.values() if bool(dict(payload or {}).get("artifact_path")))
    missing_surfaces = [name for name, payload in latest_surfaces.items() if not bool(dict(payload or {}).get("artifact_path"))]
    review_summary = dict(dict(latest_surfaces.get("review", {}) or {}).get("summary", {}) or {})
    delta_summary = dict(dict(latest_surfaces.get("delta", {}) or {}).get("summary", {}) or {})
    drift_summary = dict(dict(latest_surfaces.get("contract_drift", {}) or {}).get("summary", {}) or {})
    timeline_summary = dict(dict(latest_surfaces.get("audit_timeline", {}) or {}).get("summary", {}) or {})
    resume_summary = dict(dict(latest_surfaces.get("resume", {}) or {}).get("summary", {}) or {})
    checklist_summary = dict(dict(latest_surfaces.get("release_checklist", {}) or {}).get("summary", {}) or {})
    overall_status = str(checklist_summary.get("overall_status", "") or ("attention" if missing_surfaces else "passed"))
    reason = str(checklist_summary.get("reason", "") or resume_summary.get("reason", "") or "super bundle 已聚合最新 read surfaces")
    return {
        "overall_status": overall_status,
        "reason": reason,
        "available_surface_count": available_surface_count,
        "missing_surfaces": missing_surfaces,
        "review_receipt_count": int(review_summary.get("receipt_count", 0) or 0),
        "delta_overall_status": str(delta_summary.get("overall_status", "") or ""),
        "drift_overall_status": str(drift_summary.get("overall_status", "") or ""),
        "timeline_event_count": int(timeline_summary.get("event_count", 0) or 0),
        "resume_mode": str(resume_summary.get("resume_mode", "") or ""),
        "checklist_overall_status": str(checklist_summary.get("overall_status", "") or ""),
        "checklist_failed_check_count": int(checklist_summary.get("failed_check_count", 0) or 0),
    }


def _build_operator_review_super_slim_projection(*, summary: dict, generated_at: str) -> dict:
    return {
        "surface": "review_super_bundle",
        "generated_at": generated_at,
        "overall_status": str(summary.get("overall_status", "") or ""),
        "reason": str(summary.get("reason", "") or ""),
        "available_surface_count": int(summary.get("available_surface_count", 0) or 0),
        "missing_surfaces": list(summary.get("missing_surfaces", []) or []),
        "resume_mode": str(summary.get("resume_mode", "") or ""),
        "checklist_overall_status": str(summary.get("checklist_overall_status", "") or ""),
    }


def _build_review_super_cli_commands(*, scope: dict, latest_surfaces: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "delta-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "contract-drift", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "audit-timeline", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "resume-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "release-checklist", *scope_args]).strip(),
    ]
    checklist_commands = list(dict(latest_surfaces.get("release_checklist", {}) or {}).get("recommended_cli_commands", []) or [])
    commands.extend(str(command).strip() for command in checklist_commands if str(command).strip())
    return [command for command in dict.fromkeys(commands) if command.strip()]


def _build_mvp_cli_commands(*, scope: dict, review_super: dict) -> list[str]:
    scope_args = build_server_cli_args(**scope)
    commands = [
        " ".join(["scripts/run_control_plane_operator.sh", "mvp-bundle", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "status", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "resume-pack", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "closeout", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "release-checklist", *scope_args]).strip(),
        " ".join(["scripts/run_control_plane_operator.sh", "review-super-bundle", *scope_args]).strip(),
        "bash scripts/check_min_survival_pack.sh",
        "bash scripts/check_operator_night_closeout.sh",
    ]
    commands.extend(list(dict(review_super or {}).get("recommended_cli_commands", []) or []))
    return [command for command in dict.fromkeys(str(command).strip() for command in commands if str(command).strip())]


def _build_operator_mvp_overall_status(*, review_summary: dict, service_summary: dict) -> tuple[str, list[str]]:
    reasons: list[str] = []
    review_overall_status = str(review_summary.get("overall_status", "") or "").strip()
    if review_overall_status and review_overall_status != "passed":
        reasons.append(f"review_super:{review_overall_status}")
    if int(service_summary.get("missing_asset_count", 0) or 0) > 0:
        reasons.append("survival_pack_missing_assets")
    if reasons:
        return "attention_required", reasons
    if review_overall_status == "passed":
        return "passed", []
    return "ok", []


def _write_review_super_artifacts(*, artifact_root: str, bundle: dict) -> dict:
    review_super_dir = Path(artifact_root).expanduser().resolve() / "review-super"
    review_super_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _artifact_history_timestamp()
    history_path = review_super_dir / f"control-plane-review-super-{timestamp}.json"
    latest_path = review_super_dir / "latest.json"
    history_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    pruned_paths = _prune_artifact_history(directory=review_super_dir, pattern="control-plane-review-super-*.json")
    return {
        "history_path": str(history_path),
        "latest_path": str(latest_path),
        "pruned_history_count": len(pruned_paths),
        "retention_limit": ARTIFACT_HISTORY_RETENTION_LIMIT,
    }


if __name__ == "__main__":
    main()
