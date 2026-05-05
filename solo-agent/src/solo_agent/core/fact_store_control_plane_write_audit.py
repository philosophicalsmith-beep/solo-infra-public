"""Control-plane bounded write ledger helpers for fact_store."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db

_WRITE_LANE_EVENT_ORDER = {
    "approval_request": 10,
    "approval_verdict": 20,
    "execution_lease": 30,
    "approval_cancellation": 40,
    "execution_receipt": 50,
    "lease_transition": 60,
    "recovery_action": 70,
}

_DEFAULT_EXECUTION_LEASE_TTL_SECONDS = 20 * 60


def record_control_plane_write_audit_event(
    db_path: str,
    *,
    lane: str,
    parent_run_id: str,
    event_type: str,
    payload: dict,
    request_id: str = "",
    lease_id: str = "",
    execution_id: str = "",
    record_status: str = "",
) -> None:
    """Persist one control-plane bounded write ledger event."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    event_payload = dict(payload or {})
    event_id = _resolve_event_id(
        event_type=event_type,
        event_payload=event_payload,
        request_id=request_id,
        lease_id=lease_id,
        execution_id=execution_id,
        parent_run_id=parent_run_id,
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO control_plane_write_audit_events (
            event_id,
            lane,
            parent_run_id,
            request_id,
            lease_id,
            execution_id,
            event_type,
            record_status,
            payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            str(lane or "").strip(),
            str(parent_run_id or "").strip(),
            str(request_id or event_payload.get("request_id", "") or "").strip(),
            str(lease_id or event_payload.get("lease_id", "") or "").strip(),
            str(execution_id or event_payload.get("execution_id", "") or "").strip(),
            str(event_type or "").strip(),
            str(record_status or "").strip(),
            json.dumps(event_payload, ensure_ascii=False),
        ),
    )
    conn.commit()
    conn.close()


def list_control_plane_write_audit_events(
    db_path: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
    event_types: list[str] | tuple[str, ...] | None = None,
) -> list[dict]:
    """Return bounded write ledger events ordered by most recent first."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row

    clauses = []
    params: list[object] = []
    normalized_lane = str(lane or "").strip()
    normalized_parent_run_id = str(parent_run_id or "").strip()
    normalized_event_types = [str(item or "").strip() for item in list(event_types or []) if str(item or "").strip()]
    if normalized_lane:
        clauses.append("lane = ?")
        params.append(normalized_lane)
    if normalized_parent_run_id:
        clauses.append("parent_run_id = ?")
        params.append(normalized_parent_run_id)
    if normalized_event_types:
        placeholders = ", ".join(["?"] * len(normalized_event_types))
        clauses.append(f"event_type IN ({placeholders})")
        params.extend(normalized_event_types)

    where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT
            event_id,
            lane,
            parent_run_id,
            request_id,
            lease_id,
            execution_id,
            event_type,
            record_status,
            payload_json,
            created_at
        FROM control_plane_write_audit_events
        {where_clause}
        ORDER BY created_at DESC, event_id DESC
        LIMIT ?
        """,
        (*params, max(1, int(limit or 20))),
    ).fetchall()
    conn.close()
    return [_decode_write_audit_row(dict(row)) for row in rows]


def list_control_plane_execution_receipts(
    db_path: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> list[dict]:
    """Return recent bounded write execution receipts."""
    return list_control_plane_write_audit_events(
        db_path,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=limit,
        event_types=["execution_receipt"],
    )


def list_control_plane_write_lane_statuses(
    db_path: str,
    *,
    lane: str = "",
    parent_run_id: str = "",
    limit: int = 20,
) -> list[dict]:
    """Return current per-request write-lane status derived from ledger events."""
    events = list_control_plane_write_audit_events(
        db_path,
        lane=lane,
        parent_run_id=parent_run_id,
        limit=max(max(1, int(limit or 20)) * 12, 120),
    )
    grouped: dict[str, dict] = {}
    for event in sorted(events, key=_write_lane_event_sort_key):
        request_id = str(event.get("request_id", "") or event.get("payload", {}).get("request_id", "") or "").strip()
        if not request_id:
            continue
        state = grouped.setdefault(request_id, _build_initial_lane_status(event))
        _apply_write_event_to_lane_status(state, event)

    statuses = [_finalize_lane_status(status) for status in grouped.values()]
    statuses.sort(
        key=lambda item: (
            str(item.get("latest_event_at", "") or ""),
            str(item.get("request_id", "") or ""),
        ),
        reverse=True,
    )
    return statuses[: max(1, int(limit or 20))]


def get_control_plane_execution_lease_status(
    db_path: str,
    *,
    lease_id: str = "",
    request_id: str = "",
    parent_run_id: str = "",
    lane: str = "",
) -> dict | None:
    """Return the authoritative derived status for one execution lease/request."""
    normalized_lease_id = str(lease_id or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_parent_run_id = str(parent_run_id or "").strip()
    normalized_lane = str(lane or "").strip()
    if not any((normalized_lease_id, normalized_request_id, normalized_parent_run_id)):
        return None

    conn = connect_fact_db(str(Path(db_path).expanduser()), readonly=True)
    conn.row_factory = sqlite3.Row
    clauses = []
    params: list[object] = []
    match_clauses = []
    if normalized_lease_id:
        match_clauses.append("lease_id = ?")
        params.append(normalized_lease_id)
    if normalized_request_id:
        match_clauses.append("request_id = ?")
        params.append(normalized_request_id)
    if normalized_parent_run_id:
        match_clauses.append("parent_run_id = ?")
        params.append(normalized_parent_run_id)
    clauses.append(f"({' OR '.join(match_clauses)})")
    if normalized_lane:
        clauses.append("lane = ?")
        params.append(normalized_lane)
    rows = conn.execute(
        f"""
        SELECT
            event_id,
            lane,
            parent_run_id,
            request_id,
            lease_id,
            execution_id,
            event_type,
            record_status,
            payload_json,
            created_at
        FROM control_plane_write_audit_events
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at ASC, event_id ASC
        LIMIT 1000
        """,
        tuple(params),
    ).fetchall()
    conn.close()
    if not rows:
        return None

    events = [_decode_write_audit_row(dict(row)) for row in rows]
    request_ids = {
        str(event.get("request_id", "") or event.get("payload", {}).get("request_id", "") or "").strip()
        for event in events
        if str(event.get("request_id", "") or event.get("payload", {}).get("request_id", "") or "").strip()
    }
    if request_ids:
        scoped_events = _list_control_plane_write_audit_events_for_requests(
            db_path,
            request_ids=request_ids,
            lane=normalized_lane,
        )
        if scoped_events:
            events = scoped_events

    grouped: dict[str, dict] = {}
    for event in sorted(events, key=_write_lane_event_sort_key):
        event_request_id = str(event.get("request_id", "") or event.get("payload", {}).get("request_id", "") or "").strip()
        if not event_request_id:
            continue
        state = grouped.setdefault(event_request_id, _build_initial_lane_status(event))
        _apply_write_event_to_lane_status(state, event)

    statuses = [_finalize_lane_status(status) for status in grouped.values()]
    if normalized_lease_id:
        exact = [
            status
            for status in statuses
            if str(status.get("lease_id", "") or "").strip() == normalized_lease_id
        ]
        if exact:
            return sorted(exact, key=lambda item: str(item.get("latest_event_at", "") or ""), reverse=True)[0]
    if normalized_request_id and normalized_request_id in grouped:
        return _finalize_lane_status(grouped[normalized_request_id])
    return sorted(statuses, key=lambda item: str(item.get("latest_event_at", "") or ""), reverse=True)[0] if statuses else None


def list_control_plane_pending_approval_requests(
    db_path: str,
    *,
    lane: str = "",
    limit: int = 20,
) -> list[dict]:
    """Return approved requests that are still pending operator action."""
    statuses = list_control_plane_write_lane_statuses(
        db_path,
        lane=lane,
        limit=max(1, int(limit or 20)),
    )
    return [
        status
        for status in statuses
        if status.get("request_status") == "approved" and status.get("execution_status") == "pending"
        and status.get("is_terminal") is not True
    ][: max(1, int(limit or 20))]


def list_control_plane_active_execution_leases(
    db_path: str,
    *,
    lane: str = "",
    limit: int = 20,
) -> list[dict]:
    """Return active leases that still require operator action."""
    statuses = list_control_plane_write_lane_statuses(
        db_path,
        lane=lane,
        limit=max(1, int(limit or 20)),
    )
    return [
        status
        for status in statuses
        if status.get("effective_lease_status") == "active"
        and status.get("is_actionable") is True
        and status.get("execution_status") == "pending"
    ][: max(1, int(limit or 20))]


def _list_control_plane_write_audit_events_for_requests(
    db_path: str,
    *,
    request_ids: set[str],
    lane: str = "",
) -> list[dict]:
    normalized_request_ids = [item for item in sorted(request_ids) if item]
    if not normalized_request_ids:
        return []
    conn = connect_fact_db(str(Path(db_path).expanduser()), readonly=True)
    conn.row_factory = sqlite3.Row
    placeholders = ", ".join(["?"] * len(normalized_request_ids))
    clauses = [f"request_id IN ({placeholders})"]
    params: list[object] = list(normalized_request_ids)
    normalized_lane = str(lane or "").strip()
    if normalized_lane:
        clauses.append("lane = ?")
        params.append(normalized_lane)
    rows = conn.execute(
        f"""
        SELECT
            event_id,
            lane,
            parent_run_id,
            request_id,
            lease_id,
            execution_id,
            event_type,
            record_status,
            payload_json,
            created_at
        FROM control_plane_write_audit_events
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at ASC, event_id ASC
        LIMIT 2000
        """,
        tuple(params),
    ).fetchall()
    conn.close()
    return [_decode_write_audit_row(dict(row)) for row in rows]


def list_control_plane_recovery_required_requests(
    db_path: str,
    *,
    lane: str = "",
    limit: int = 20,
) -> list[dict]:
    """Return requests that require recovery or compensation handling."""
    statuses = list_control_plane_write_lane_statuses(
        db_path,
        lane=lane,
        limit=max(1, int(limit or 20)),
    )
    return [
        status
        for status in statuses
        if status.get("recovery_status") == "recovery_pending"
    ][: max(1, int(limit or 20))]


def _decode_write_audit_row(row: dict) -> dict:
    payload = {}
    try:
        payload = json.loads(str(row.get("payload_json", "{}") or "{}"))
    except json.JSONDecodeError:
        payload = {}
    decoded = {
        "event_id": str(row.get("event_id", "") or ""),
        "lane": str(row.get("lane", "") or ""),
        "parent_run_id": str(row.get("parent_run_id", "") or ""),
        "request_id": str(row.get("request_id", "") or ""),
        "lease_id": str(row.get("lease_id", "") or ""),
        "execution_id": str(row.get("execution_id", "") or ""),
        "event_type": str(row.get("event_type", "") or ""),
        "record_status": str(row.get("record_status", "") or ""),
        "payload": payload if isinstance(payload, dict) else {},
        "created_at": str(row.get("created_at", "") or ""),
    }
    if decoded["event_type"] in {"execution_lease", "lease_transition"}:
        _annotate_lease_payload(decoded)
    return decoded


def _build_initial_lane_status(event: dict) -> dict:
    payload = dict(event.get("payload", {}) or {})
    return {
        "lane": str(event.get("lane", "") or ""),
        "parent_run_id": str(event.get("parent_run_id", "") or ""),
        "request_id": str(event.get("request_id", "") or payload.get("request_id", "") or ""),
        "request_status": "requested",
        "verdict": "",
        "lease_status": "not_issued",
        "stored_lease_status": "not_issued",
        "effective_lease_status": "not_issued",
        "is_actionable": False,
        "reason": "",
        "execution_status": "pending",
        "recovery_status": "recovery_not_needed",
        "requested_operations": [],
        "approved_operations": [],
        "lease_id": "",
        "execution_id": "",
        "issued_at": "",
        "expires_at": "",
        "cancel_reason": "",
        "recovery_reason": "",
        "operator_context": {},
        "latest_event_at": str(event.get("created_at", "") or ""),
    }


def _apply_write_event_to_lane_status(state: dict, event: dict) -> None:
    payload = dict(event.get("payload", {}) or {})
    event_type = str(event.get("event_type", "") or "")
    record_status = str(event.get("record_status", "") or "")
    state["latest_event_at"] = str(event.get("created_at", "") or state.get("latest_event_at", ""))
    state["lane"] = str(event.get("lane", "") or state.get("lane", ""))
    state["parent_run_id"] = str(event.get("parent_run_id", "") or state.get("parent_run_id", ""))
    if payload.get("operator_context"):
        state["operator_context"] = dict(payload.get("operator_context", {}) or {})
    requested_operations = _extract_requested_operations(payload)
    approved_operations = _extract_approved_operations(payload)
    if requested_operations:
        state["requested_operations"] = requested_operations
    if approved_operations:
        state["approved_operations"] = approved_operations
    if event_type == "approval_request":
        state["request_status"] = "requested"
    elif event_type == "approval_verdict":
        state["verdict"] = str(payload.get("verdict", record_status) or record_status or "")
        state["request_status"] = state["verdict"] or state["request_status"]
    elif event_type == "approval_cancellation":
        state["request_status"] = "cancelled"
        state["cancel_reason"] = str(payload.get("reason", "") or payload.get("cancel_reason", "") or "")
    elif event_type == "execution_lease":
        state["lease_status"] = str(payload.get("lease_status", record_status) or record_status or state["lease_status"])
        state["stored_lease_status"] = state["lease_status"]
        state["lease_id"] = str(payload.get("lease_id", event.get("lease_id", "")) or state.get("lease_id", ""))
        state["issued_at"] = str(payload.get("issued_at", "") or state.get("issued_at", "") or event.get("created_at", ""))
        state["expires_at"] = str(payload.get("expires_at", "") or state.get("expires_at", ""))
    elif event_type == "lease_transition":
        state["lease_status"] = str(payload.get("next_status", record_status) or record_status or state["lease_status"])
        state["stored_lease_status"] = state["lease_status"]
        state["lease_id"] = str(payload.get("lease_id", event.get("lease_id", "")) or state.get("lease_id", ""))
    elif event_type == "execution_receipt":
        state["execution_status"] = str(payload.get("execution_status", record_status) or record_status or "unknown")
        state["execution_id"] = str(payload.get("execution_id", event.get("execution_id", "")) or state.get("execution_id", ""))
        state["request_status"] = "executed"
        if state["lease_status"] not in {"expired", "revoked"}:
            state["lease_status"] = "consumed"
    elif event_type == "recovery_action":
        state["recovery_status"] = str(payload.get("recovery_status", record_status) or record_status or state["recovery_status"])
        state["recovery_reason"] = str(payload.get("reason", "") or payload.get("recovery_reason", "") or "")


def _finalize_lane_status(state: dict) -> dict:
    normalized = dict(state)
    if normalized["request_status"] == "approved" and normalized["execution_status"] == "pending":
        normalized["request_status"] = "approved"
    stored_lease_status = str(normalized.get("lease_status", "") or "not_issued")
    effective_lease_status, lease_reason = _derive_effective_lease_status(normalized)
    normalized["stored_lease_status"] = stored_lease_status
    normalized["effective_lease_status"] = effective_lease_status
    normalized["lease_status"] = effective_lease_status
    if normalized["execution_status"] in {"partial", "blocked", "failed"} and normalized["recovery_status"] == "recovery_not_needed":
        normalized["recovery_status"] = "recovery_pending"
    normalized["is_actionable"] = bool(
        normalized["request_status"] == "approved"
        and normalized["execution_status"] == "pending"
        and effective_lease_status == "active"
    )
    normalized["reason"] = lease_reason if not normalized["is_actionable"] else ""
    normalized["is_terminal"] = bool(
        normalized["request_status"] in {"executed", "cancelled", "rejected"}
        or effective_lease_status in {"consumed", "expired", "revoked"}
    )
    return normalized


def _extract_requested_operations(payload: dict) -> list[str]:
    for field_name in ("requested_side_effects", "requested_operations"):
        items = list(payload.get(field_name, []) or [])
        normalized = [str(item or "").strip() for item in items if str(item or "").strip()]
        if normalized:
            return normalized
    return []


def _extract_approved_operations(payload: dict) -> list[str]:
    for field_name in ("approved_side_effects", "approved_operations"):
        items = list(payload.get(field_name, []) or [])
        normalized = [str(item or "").strip() for item in items if str(item or "").strip()]
        if normalized:
            return normalized
    return []


def _iso_timestamp_is_past(value: str) -> bool:
    parsed = _parse_iso_timestamp(value)
    if parsed is None:
        return False
    return parsed <= datetime.now().astimezone()


def _derive_effective_lease_status(payload: dict) -> tuple[str, str]:
    stored_status = str(payload.get("lease_status", "") or payload.get("stored_lease_status", "") or "not_issued").strip()
    if stored_status != "active":
        return stored_status, "" if stored_status == "active" else f"lease_{stored_status or 'not_active'}"
    expires_at = str(payload.get("expires_at", "") or "").strip()
    if expires_at and _iso_timestamp_is_past(expires_at):
        return "expired", "lease_expired"
    issued_at = str(
        payload.get("issued_at", "")
        or payload.get("created_at", "")
        or payload.get("latest_event_at", "")
        or ""
    ).strip()
    ttl_seconds = _extract_lease_ttl_seconds(payload) or _DEFAULT_EXECUTION_LEASE_TTL_SECONDS
    issued_at_dt = _parse_iso_timestamp(issued_at)
    if issued_at_dt is not None and ttl_seconds > 0:
        if issued_at_dt + timedelta(seconds=ttl_seconds) <= datetime.now().astimezone():
            return "expired", "lease_expired"
        return "active", ""
    if not expires_at:
        return "not_verifiable", "lease_not_verifiable"
    return "active", ""


def _extract_lease_ttl_seconds(payload: dict) -> int:
    extensions = dict(payload.get("extensions", {}) or {}) if isinstance(payload.get("extensions"), dict) else {}
    candidates = (
        payload.get("ttl_seconds"),
        payload.get("lease_ttl_seconds"),
        extensions.get("ttl_seconds"),
        extensions.get("lease_ttl_seconds"),
    )
    for candidate in candidates:
        try:
            value = int(candidate or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    minute_candidates = (
        payload.get("ttl_minutes"),
        payload.get("lease_ttl_minutes"),
        payload.get("ttl"),
        extensions.get("ttl_minutes"),
        extensions.get("lease_ttl_minutes"),
        extensions.get("ttl"),
    )
    for candidate in minute_candidates:
        try:
            value = int(candidate or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value * 60
    return 0


def _parse_iso_timestamp(value: str) -> datetime | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _annotate_lease_payload(event: dict) -> None:
    payload = dict(event.get("payload", {}) or {})
    stored_status = str(
        payload.get("next_status", "")
        or payload.get("lease_status", "")
        or event.get("record_status", "")
        or ""
    ).strip()
    if not stored_status:
        return
    lease_payload = {
        **payload,
        "lease_status": stored_status,
        "created_at": str(event.get("created_at", "") or payload.get("created_at", "") or ""),
        "latest_event_at": str(event.get("created_at", "") or payload.get("latest_event_at", "") or ""),
    }
    effective_status, reason = _derive_effective_lease_status(lease_payload)
    payload["stored_lease_status"] = stored_status
    payload["effective_lease_status"] = effective_status
    payload["is_actionable"] = effective_status == "active"
    if reason:
        payload["reason"] = reason
    event["payload"] = payload
    event["stored_lease_status"] = stored_status
    event["effective_lease_status"] = effective_status
    event["is_actionable"] = effective_status == "active"
    if reason:
        event["reason"] = reason


def _write_lane_event_sort_key(event: dict) -> tuple[str, int, str]:
    return (
        str(event.get("created_at", "") or ""),
        _WRITE_LANE_EVENT_ORDER.get(str(event.get("event_type", "") or ""), 999),
        str(event.get("event_id", "") or ""),
    )


def _resolve_event_id(
    *,
    event_type: str,
    event_payload: dict,
    request_id: str,
    lease_id: str,
    execution_id: str,
    parent_run_id: str,
) -> str:
    explicit_event_id = str(event_payload.get("event_id", "") or "").strip()
    if explicit_event_id:
        return explicit_event_id
    normalized_event_type = str(event_type or "").strip()
    if normalized_event_type == "execution_receipt":
        candidate = str(execution_id or event_payload.get("execution_id", "") or "").strip()
        if candidate:
            return candidate
    if normalized_event_type == "execution_lease":
        candidate = str(lease_id or event_payload.get("lease_id", "") or "").strip()
        if candidate:
            return candidate
    candidate = str(request_id or event_payload.get("request_id", "") or "").strip()
    if candidate:
        return f"{normalized_event_type}:{candidate}"
    return f"{normalized_event_type}:{str(parent_run_id or '').strip()}"
