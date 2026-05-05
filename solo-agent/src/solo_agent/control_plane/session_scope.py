"""Shared helpers for scoped control-plane sessions."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from services.heart.gate_contract import (
    build_operator_trigger_payload,
    build_trigger_info,
    validate_operator_trigger_payload,
)


def add_session_scope_arguments(
    parser: argparse.ArgumentParser,
    *,
    default_principal_id: str = "",
    default_capability_profile: str = "",
    default_cockpit_name: str = "",
    default_session_id: str = "",
) -> None:
    """Add shared scoped-session flags to one control-plane CLI."""
    parser.add_argument("--principal-id", default=default_principal_id, help="当前 operator principal_id")
    parser.add_argument("--capability-profile", default=default_capability_profile, help="当前会话 capability profile")
    parser.add_argument("--cockpit-name", default=default_cockpit_name, help="当前驾驶舱名称")
    parser.add_argument("--session-id", default=default_session_id, help="当前会话 session_id")


def resolve_session_scope_args(
    args,
    *,
    default_principal_id: str = "",
    default_capability_profile: str = "",
    default_cockpit_name: str = "",
    default_session_id: str = "",
) -> dict:
    """Normalize one argparse namespace into scoped-session kwargs."""
    principal_id = str(getattr(args, "principal_id", "") or "").strip() or str(default_principal_id or "").strip()
    capability_profile = (
        str(getattr(args, "capability_profile", "") or "").strip()
        or str(default_capability_profile or "").strip()
    )
    cockpit_name = str(getattr(args, "cockpit_name", "") or "").strip() or str(default_cockpit_name or "").strip()
    session_id = str(getattr(args, "session_id", "") or "").strip() or str(default_session_id or "").strip()
    if not session_id and cockpit_name and principal_id:
        session_id = f"{cockpit_name}:{principal_id}"
    return {
        "principal_id": principal_id,
        "capability_profile": capability_profile,
        "cockpit_name": cockpit_name,
        "session_id": session_id,
    }


def build_operator_trigger_bundle(
    *,
    fact_db_path: str,
    principal_id: str = "",
    capability_profile: str = "",
    cockpit_name: str = "",
    session_id: str = "",
    trigger_source: str = "cli",
    trigger_profile: str = "",
    triggered_at: str = "",
    max_gap_hours: int | None = None,
    dry_run: bool | None = None,
    override_flags: list[str] | None = None,
) -> dict:
    """Build one Heart-owned operator trigger bundle for a scoped cockpit session."""
    session_scope = resolve_session_scope_args(
        argparse.Namespace(
            principal_id=principal_id,
            capability_profile=capability_profile,
            cockpit_name=cockpit_name,
            session_id=session_id,
        ),
    )
    resolved_triggered_at = str(triggered_at or "").strip() or datetime.now().astimezone().isoformat()
    resolved_trigger_profile = (
        str(trigger_profile or "").strip()
        or f"control-plane:{session_scope.get('cockpit_name', '') or 'operator'}:{session_scope.get('capability_profile', '') or 'default'}"
    )
    payload = build_operator_trigger_payload(
        triggered_at=resolved_triggered_at,
        trigger_source=str(trigger_source or "cli").strip() or "cli",
        trigger_profile=resolved_trigger_profile,
        db_path=str(fact_db_path or "").strip(),
        max_gap_hours=max_gap_hours,
        dry_run=dry_run,
        override_flags=list(override_flags or []) or None,
    )
    validation_errors = validate_operator_trigger_payload(payload)
    return {
        "status": "ok" if not validation_errors else "invalid",
        "session_scope": session_scope,
        "trigger_payload": payload,
        "trigger_info": build_trigger_info(
            triggered_at=payload.get("triggered_at"),
            trigger_source=payload.get("trigger_source"),
            trigger_profile=payload.get("trigger_profile"),
        ),
        "validation_errors": validation_errors,
    }


def build_server_cli_args(*, principal_id: str = "", capability_profile: str = "", cockpit_name: str = "", session_id: str = "") -> list[str]:
    """Build stable CLI flags for launching a scoped stdio server session."""
    args: list[str] = []
    if str(principal_id or "").strip():
        args.extend(["--principal-id", str(principal_id).strip()])
    if str(capability_profile or "").strip():
        args.extend(["--capability-profile", str(capability_profile).strip()])
    if str(cockpit_name or "").strip():
        args.extend(["--cockpit-name", str(cockpit_name).strip()])
    if str(session_id or "").strip():
        args.extend(["--session-id", str(session_id).strip()])
    return args


def resolve_fact_db_path(runtime_config: dict) -> str:
    """Extract the fact db path from runtime config."""
    return str(((runtime_config or {}).get("state", {}) or {}).get("fact_db", "") or "").strip()


def default_artifact_root(fact_db_path: str) -> str:
    """Return the default artifact directory adjacent to the fact db."""
    return str(Path(fact_db_path).expanduser().resolve().parent / "control-plane-artifacts")
