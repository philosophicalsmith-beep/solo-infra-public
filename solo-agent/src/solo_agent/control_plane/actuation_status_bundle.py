"""Read-only Wave 6 actuation status bundle."""

from __future__ import annotations

from datetime import datetime
import sqlite3

from solo_agent.control_plane.actuation_registry import build_actuation_registry_payload
from solo_agent.core.fact_store_control_plane_write_audit import (
    list_control_plane_execution_receipts,
    list_control_plane_recovery_required_requests,
)


def build_actuation_status_bundle(
    *,
    runtime_config: dict | None = None,
    limit: int = 5,
    registry_builder=None,
    receipts_lister=None,
    recovery_lister=None,
) -> dict:
    """Build a read-only actuation readiness summary."""
    config = dict(runtime_config or {})
    fact_db_path = str(((config.get("state", {}) or {}).get("fact_db", "") or "")).strip()
    normalized_limit = max(int(limit or 5), 1)
    registry = dict((registry_builder or build_actuation_registry_payload)() or {})
    recent_receipts = _safe_list(
        lambda: (receipts_lister or list_control_plane_execution_receipts)(
            fact_db_path,
            limit=normalized_limit,
        ),
        fact_db_path=fact_db_path,
    )
    recovery_queue = _safe_list(
        lambda: (recovery_lister or list_control_plane_recovery_required_requests)(
            fact_db_path,
            limit=normalized_limit,
        ),
        fact_db_path=fact_db_path,
    )
    return {
        "status": "ok",
        "surface": "actuation",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "registry": registry,
        "summary": {
            "adapter_count": len(list(registry.get("adapters", []) or [])),
            "recent_receipt_count": len(recent_receipts),
            "recovery_pending_count": len(recovery_queue),
        },
        "recent_receipts": recent_receipts,
        "recovery_queue": recovery_queue,
        "recommended_tools": _build_recommended_tools(recovery_queue=recovery_queue),
    }


def _safe_list(loader, *, fact_db_path: str) -> list[dict]:
    if not fact_db_path:
        return []
    try:
        return list(loader() or [])
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return []


def _build_recommended_tools(*, recovery_queue: list[dict]) -> list[str]:
    tools = ["execute_actuation_adapter"]
    if recovery_queue:
        tools.insert(0, "actuation_status_bundle")
    return tools


__all__ = ["build_actuation_status_bundle"]
