"""Append-only feedback receipts for World Intelligence events."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import time
from typing import Any

from services.app.intelligence.ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_consumption import WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME
from services.app.world_intelligence_models import format_dt, stable_source_item_id

WORLD_INTELLIGENCE_FEEDBACK_TYPES = {
    "follow_event",
    "mute_event",
    "boost_topic",
    "lower_source",
    "promote_to_knowledge_candidate",
    "use_for_writing",
}

_FEEDBACK_TABLE = "world_intel_feedback_receipts"


def preview_world_intelligence_feedback(
    db_path: str,
    *,
    event_id: str,
    feedback_type: str,
    reason: str,
    request_id: str = "",
    actor: str = "",
) -> dict[str, Any]:
    normalized = _normalize_feedback(
        event_id=event_id,
        feedback_type=feedback_type,
        reason=reason,
        request_id=request_id,
        actor=actor,
    )
    if str(normalized.get("status") or "") != "ok":
        return normalized
    event_exists = _event_exists(db_path, str(normalized["event_id"]))
    return {
        "status": "ok",
        "mode": "preview",
        "write_mode": "read_only",
        "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        "event_id": normalized["event_id"],
        "feedback_type": normalized["feedback_type"],
        "reason": normalized["reason"],
        "request_id": normalized["request_id"],
        "actor": normalized["actor"],
        "event_exists": event_exists,
        "summary": {
            "db_write_count": 0,
            "will_record_receipt": True,
            "will_change_ranking": False,
            "will_write_knowledge_layer": False,
            "will_call_writing_system": False,
        },
        "receipt": _feedback_receipt_preview(normalized),
    }


def record_world_intelligence_feedback(
    db_path: str,
    *,
    event_id: str,
    feedback_type: str,
    reason: str,
    request_id: str,
    actor: str = "",
) -> dict[str, Any]:
    normalized = _normalize_feedback(
        event_id=event_id,
        feedback_type=feedback_type,
        reason=reason,
        request_id=request_id,
        actor=actor,
    )
    if str(normalized.get("status") or "") != "ok":
        return normalized
    path = Path(str(db_path or "")).expanduser()
    init_world_intelligence_tables(str(path))
    existing = _find_feedback_by_request_id(str(path), str(normalized["request_id"]))
    if existing:
        existing_payload = _loads_payload(str(existing.get("payload_json") or "{}"))
        if _feedback_payload_matches(existing_payload, normalized):
            return {**existing_payload, "idempotent_replay": True}
        return {
            "status": "conflict",
            "reason": "request_id_conflict",
            "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
            "request_id": normalized["request_id"],
            "existing_receipt_id": str(existing.get("receipt_id") or ""),
            "conflict_fields": _feedback_conflict_fields(existing_payload, normalized),
            "receipt": {},
        }
    created_at = format_dt()
    receipt_id = stable_source_item_id(
        "world-intel-feedback",
        str(normalized["request_id"]),
        "|".join([str(normalized["event_id"]), str(normalized["feedback_type"]), str(time.time_ns())]),
        created_at,
    )
    receipt = {
        "receipt_id": receipt_id,
        "request_id": normalized["request_id"],
        "event_id": normalized["event_id"],
        "feedback_type": normalized["feedback_type"],
        "reason": normalized["reason"],
        "actor": normalized["actor"],
        "created_at": created_at,
        "effect": {
            "ranking_changed": False,
            "knowledge_layer_written": False,
            "writing_system_called": False,
            "personalization_signal": "future",
        },
    }
    payload = {
        "status": "ok",
        "mode": "record",
        "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        "event_id": normalized["event_id"],
        "feedback_type": normalized["feedback_type"],
        "reason": normalized["reason"],
        "request_id": normalized["request_id"],
        "actor": normalized["actor"],
        "created_at": created_at,
        "idempotent_replay": False,
        "receipt": receipt,
    }
    with connect_world_intelligence_db(str(path)) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_feedback_receipts (
                receipt_id, request_id, event_id, feedback_type, reason, actor, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt_id,
                str(normalized["request_id"]),
                str(normalized["event_id"]),
                str(normalized["feedback_type"]),
                str(normalized["reason"]),
                str(normalized["actor"]),
                created_at,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()
    return payload


def inspect_world_intelligence_feedback_receipts(
    db_path: str,
    *,
    request_id: str = "",
    event_id: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    db_status = _feedback_db_status(db_path)
    if str(db_status.get("status") or "") != "ok":
        return {**db_status, "count": 0, "items": []}
    normalized_limit = max(int(limit or 20), 1)
    clauses: list[str] = []
    params: list[Any] = []
    if str(request_id or "").strip():
        clauses.append("request_id = ?")
        params.append(str(request_id or "").strip())
    if str(event_id or "").strip():
        clauses.append("event_id = ?")
        params.append(str(event_id or "").strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            f"""
            SELECT payload_json
            FROM world_intel_feedback_receipts
            {where_sql}
            ORDER BY created_at DESC, receipt_id DESC
            LIMIT ?
            """,
            tuple(params + [normalized_limit]),
        ).fetchall()
    items = [_loads_payload(str(row[0] or "{}")) for row in rows]
    return {"status": "ok", "count": len(items), "items": items}


def _normalize_feedback(
    *,
    event_id: str,
    feedback_type: str,
    reason: str,
    request_id: str,
    actor: str,
) -> dict[str, Any]:
    normalized_event_id = str(event_id or "").strip()
    normalized_feedback_type = str(feedback_type or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_request_id = str(request_id or "").strip()
    if not normalized_event_id:
        return {"status": "invalid_input", "reason": "event_id_required", "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME}
    if normalized_feedback_type not in WORLD_INTELLIGENCE_FEEDBACK_TYPES:
        return {
            "status": "invalid_input",
            "reason": "unsupported_feedback_type",
            "feedback_type": normalized_feedback_type,
            "supported_feedback_types": sorted(WORLD_INTELLIGENCE_FEEDBACK_TYPES),
            "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        }
    if not normalized_reason:
        return {"status": "invalid_input", "reason": "reason_required", "event_id": normalized_event_id, "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME}
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
            "event_id": normalized_event_id,
            "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        }
    if not str(actor or "").strip():
        return {
            "status": "invalid_input",
            "reason": "actor_required",
            "event_id": normalized_event_id,
            "request_id": normalized_request_id,
            "contract_name": WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
        }
    return {
        "status": "ok",
        "event_id": normalized_event_id,
        "feedback_type": normalized_feedback_type,
        "reason": normalized_reason,
        "request_id": normalized_request_id,
        "actor": str(actor or "").strip(),
    }


def _feedback_receipt_preview(normalized: dict[str, Any]) -> dict[str, Any]:
    return {
        "request_id": str(normalized.get("request_id") or ""),
        "event_id": str(normalized.get("event_id") or ""),
        "feedback_type": str(normalized.get("feedback_type") or ""),
        "reason": str(normalized.get("reason") or ""),
        "append_only": True,
    }


def _event_exists(db_path: str, event_id: str) -> bool:
    path = Path(str(db_path or "")).expanduser()
    if not path.exists():
        return False
    try:
        with connect_world_intelligence_db(str(path), read_only=True) as conn:
            row = conn.execute("SELECT 1 FROM world_intel_events WHERE event_id = ? LIMIT 1", (event_id,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return False
    return row is not None


def _find_feedback_by_request_id(db_path: str, request_id: str) -> dict[str, Any] | None:
    columns = ("receipt_id", "request_id", "event_id", "feedback_type", "reason", "actor", "created_at", "payload_json")
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT receipt_id, request_id, event_id, feedback_type, reason, actor, created_at, payload_json
            FROM world_intel_feedback_receipts
            WHERE request_id = ?
            ORDER BY created_at ASC, receipt_id ASC
            LIMIT 1
            """,
            (request_id,),
        ).fetchone()
    return dict(zip(columns, row, strict=True)) if row else None


def _feedback_payload_matches(payload: dict[str, Any], normalized: dict[str, Any]) -> bool:
    return all(
        _feedback_payload_value(payload, key) == str(normalized.get(key) or "")
        for key in ("event_id", "feedback_type", "reason", "actor", "request_id")
    )


def _feedback_conflict_fields(payload: dict[str, Any], normalized: dict[str, Any]) -> list[str]:
    return [
        key
        for key in ("event_id", "feedback_type", "reason", "actor")
        if _feedback_payload_value(payload, key) != str(normalized.get(key) or "")
    ]


def _feedback_payload_value(payload: dict[str, Any], key: str) -> str:
    if key in payload:
        return str(payload.get(key) or "")
    receipt = payload.get("receipt")
    if isinstance(receipt, dict):
        return str(receipt.get(key) or "")
    return ""


def _feedback_db_status(db_path: str) -> dict[str, Any]:
    path = Path(str(db_path or "")).expanduser()
    if not path.exists():
        return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
    try:
        with connect_world_intelligence_db(str(path), read_only=True) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                (_FEEDBACK_TABLE,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        row = None
    if row is None:
        return {"status": "degraded", "reason": "world_intelligence_schema_not_ready", "missing_tables": [_FEEDBACK_TABLE]}
    return {"status": "ok"}


def _loads_payload(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return dict(payload or {})
