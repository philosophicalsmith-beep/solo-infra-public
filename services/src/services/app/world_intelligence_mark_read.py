"""Single-event read-state write lane for World Intelligence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_config import ATTENTION_STATE_SETTLED, READ_STATE_READ
from services.app.world_intelligence_models import format_dt, stable_source_item_id
from services.app.world_intelligence_read_state import (
    mark_event_read,
    project_frontdoor_state,
)

WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME = "world_intelligence_mark_read_v1"
WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME = "world_intelligence_batch_mark_read_v1"

_BATCH_ACTION_RECEIPT_TABLE = "world_intel_batch_action_receipts"
_BATCH_MARK_READ_LIMIT = 20


def record_world_intelligence_mark_read(
    db_path: str,
    *,
    event_id: str,
    reason: str,
    request_id: str,
    actor: str = "",
    read_at: str = "",
) -> dict[str, Any]:
    normalized = _normalize_mark_read(
        event_id=event_id,
        reason=reason,
        request_id=request_id,
        actor=actor,
    )
    if str(normalized.get("status") or "") != "ok":
        return normalized

    path = Path(str(db_path or "")).expanduser()
    init_world_intelligence_tables(str(path))

    existing = _find_receipt_by_request_id(str(path), str(normalized["request_id"]))
    if existing:
        existing_payload = _loads_payload(str(existing.get("payload_json") or "{}"))
        if _mark_read_payload_matches(existing_payload, normalized):
            return {**existing_payload, "idempotent_replay": True}
        return {
            "status": "conflict",
            "reason": "request_id_conflict",
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
            "request_id": normalized["request_id"],
            "existing_receipt_id": str(existing.get("receipt_id") or ""),
            "conflict_fields": _mark_read_conflict_fields(existing_payload, normalized),
            "receipt": {},
        }

    before_state = _load_event_frontdoor_state(str(path), str(normalized["event_id"]))
    if before_state is None:
        return {
            "status": "not_found",
            "reason": "event_not_found",
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
            "event_id": normalized["event_id"],
            "request_id": normalized["request_id"],
            "receipt": {},
        }

    mark_result = mark_event_read(
        str(path),
        event_id=str(normalized["event_id"]),
        read_at=str(read_at or "").strip(),
    )
    if str(mark_result.get("status") or "") != "ok":
        return {
            "status": str(mark_result.get("status") or "failed"),
            "reason": str(mark_result.get("reason") or "mark_read_failed"),
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
            "event_id": normalized["event_id"],
            "request_id": normalized["request_id"],
            "receipt": {},
        }

    after_state = (
        _load_event_frontdoor_state(str(path), str(normalized["event_id"])) or {}
    )
    created_at = str(mark_result.get("read_at") or "")
    receipt_id = stable_source_item_id(
        "world-intel-mark-read",
        str(normalized["request_id"]),
        str(normalized["event_id"]),
        created_at,
    )
    previous_frontdoor_state = str(before_state.get("frontdoor_state") or "")
    frontdoor_state = str(after_state.get("frontdoor_state") or "")
    receipt = {
        "receipt_id": receipt_id,
        "request_id": normalized["request_id"],
        "event_id": normalized["event_id"],
        "action_type": "mark_read",
        "reason": normalized["reason"],
        "actor": normalized["actor"],
        "created_at": created_at,
        "effect": {
            "frontdoor_state_changed": previous_frontdoor_state != frontdoor_state,
            "previous_frontdoor_state": previous_frontdoor_state,
            "frontdoor_state": frontdoor_state,
            "read_state": str(after_state.get("read_state") or ""),
            "attention_state": str(after_state.get("attention_state") or ""),
        },
    }
    payload = {
        "status": "ok",
        "mode": "record",
        "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        "event_id": normalized["event_id"],
        "reason": normalized["reason"],
        "request_id": normalized["request_id"],
        "actor": normalized["actor"],
        "created_at": created_at,
        "read_at": created_at,
        "previous_frontdoor_state": previous_frontdoor_state,
        "frontdoor_state": frontdoor_state,
        "idempotent_replay": False,
        "receipt": receipt,
    }
    _store_receipt(str(path), payload=payload)
    return payload


def record_world_intelligence_batch_mark_read(
    db_path: str,
    *,
    event_ids: list[str] | None,
    reason: str,
    request_id: str,
    actor: str = "",
    read_at: str = "",
    max_event_ids: int = _BATCH_MARK_READ_LIMIT,
) -> dict[str, Any]:
    normalized = _normalize_batch_mark_read(
        event_ids=event_ids,
        reason=reason,
        request_id=request_id,
        actor=actor,
        max_event_ids=max_event_ids,
    )
    if str(normalized.get("status") or "") != "ok":
        return normalized

    path = Path(str(db_path or "")).expanduser()
    init_world_intelligence_tables(str(path))

    existing = _find_receipt_by_request_id(str(path), str(normalized["request_id"]))
    if existing:
        existing_payload = _loads_payload(str(existing.get("payload_json") or "{}"))
        if _batch_mark_read_payload_matches(existing_payload, normalized):
            return {**existing_payload, "idempotent_replay": True}
        return {
            "status": "conflict",
            "reason": "request_id_conflict",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "request_id": normalized["request_id"],
            "existing_receipt_id": str(existing.get("receipt_id") or ""),
            "conflict_fields": _batch_mark_read_conflict_fields(existing_payload, normalized),
            "receipt": {},
        }

    timestamp = str(read_at or format_dt())
    event_ids_list = list(normalized["event_ids"])
    results: list[dict[str, Any]] = []
    applied_count = 0
    noop_count = 0
    not_found_count = 0
    with connect_world_intelligence_db(str(path)) as conn:
        for event_id in event_ids_list:
            row = conn.execute(
                """
                SELECT read_state, attention_state, COALESCE(read_version, 0)
                FROM world_intel_events
                WHERE event_id = ?
                LIMIT 1
                """,
                (event_id,),
            ).fetchone()
            if row is None:
                not_found_count += 1
                results.append({"event_id": event_id, "status": "not_found", "reason": "event_not_found"})
                continue
            before = {
                "read_state": str(row[0] or ""),
                "attention_state": str(row[1] or ""),
                "read_version": int(row[2] or 0),
            }
            if before["read_state"] == READ_STATE_READ and before["attention_state"] == ATTENTION_STATE_SETTLED:
                noop_count += 1
                results.append({"event_id": event_id, "status": "noop", "reason": "already_read", "read_version": before["read_version"]})
                continue
            conn.execute(
                """
                UPDATE world_intel_events
                SET read_state = ?,
                    attention_state = ?,
                    last_read_at = ?,
                    read_version = COALESCE(read_version, 0) + 1
                WHERE event_id = ?
                """,
                (READ_STATE_READ, ATTENTION_STATE_SETTLED, timestamp, event_id),
            )
            applied_count += 1
            results.append(
                {
                    "event_id": event_id,
                    "status": "applied",
                    "previous_read_state": before["read_state"],
                    "previous_attention_state": before["attention_state"],
                    "previous_read_version": before["read_version"],
                    "read_version": before["read_version"] + 1,
                }
            )
        conn.commit()

    status = "ok" if not_found_count == 0 else "partial"
    receipt_id = stable_source_item_id(
        "world-intel-batch-mark-read",
        str(normalized["request_id"]),
        ",".join(event_ids_list),
        timestamp,
    )
    payload = {
        "status": status,
        "mode": "batch_mark_read",
        "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
        "event_ids": event_ids_list,
        "reason": normalized["reason"],
        "request_id": normalized["request_id"],
        "actor": normalized["actor"],
        "created_at": timestamp,
        "read_at": timestamp,
        "applied_count": applied_count,
        "noop_count": noop_count,
        "not_found_count": not_found_count,
        "idempotent_replay": False,
        "receipt": {
            "receipt_id": receipt_id,
            "request_id": normalized["request_id"],
            "event_ids": event_ids_list,
            "action_type": "batch_mark_read",
            "reason": normalized["reason"],
            "actor": normalized["actor"],
            "created_at": timestamp,
            "applied_count": applied_count,
            "noop_count": noop_count,
            "not_found_count": not_found_count,
        },
        "results": results,
    }
    _store_batch_mark_read_receipt(str(path), payload=payload)
    return payload


def _normalize_mark_read(
    *,
    event_id: str,
    reason: str,
    request_id: str,
    actor: str,
) -> dict[str, Any]:
    normalized_event_id = str(event_id or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_actor = str(actor or "").strip()
    if not normalized_event_id:
        return {
            "status": "invalid_input",
            "reason": "event_id_required",
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        }
    if not normalized_reason:
        return {
            "status": "invalid_input",
            "reason": "reason_required",
            "event_id": normalized_event_id,
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        }
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
            "event_id": normalized_event_id,
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        }
    if not normalized_actor:
        return {
            "status": "invalid_input",
            "reason": "actor_required",
            "event_id": normalized_event_id,
            "request_id": normalized_request_id,
            "contract_name": WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
        }
    return {
        "status": "ok",
        "event_id": normalized_event_id,
        "reason": normalized_reason,
        "request_id": normalized_request_id,
        "actor": normalized_actor,
    }


def _normalize_batch_mark_read(
    *,
    event_ids: list[str] | None,
    reason: str,
    request_id: str,
    actor: str,
    max_event_ids: int,
) -> dict[str, Any]:
    normalized_event_ids = []
    seen: set[str] = set()
    for event_id in list(event_ids or []):
        normalized = str(event_id or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        normalized_event_ids.append(normalized)
    normalized_reason = str(reason or "").strip()
    normalized_request_id = str(request_id or "").strip()
    normalized_actor = str(actor or "").strip()
    limit = max(1, int(max_event_ids or _BATCH_MARK_READ_LIMIT))
    if not normalized_event_ids:
        return {
            "status": "invalid_input",
            "reason": "event_ids_required",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "receipt": {},
        }
    if len(normalized_event_ids) > limit:
        return {
            "status": "invalid_input",
            "reason": "event_ids_limit_exceeded",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "event_count": len(normalized_event_ids),
            "max_event_ids": limit,
            "receipt": {},
        }
    if not normalized_reason:
        return {
            "status": "invalid_input",
            "reason": "reason_required",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "event_ids": normalized_event_ids,
            "receipt": {},
        }
    if not normalized_request_id:
        return {
            "status": "invalid_input",
            "reason": "request_id_required",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "event_ids": normalized_event_ids,
            "receipt": {},
        }
    if not normalized_actor:
        return {
            "status": "invalid_input",
            "reason": "actor_required",
            "contract_name": WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
            "event_ids": normalized_event_ids,
            "request_id": normalized_request_id,
            "receipt": {},
        }
    return {
        "status": "ok",
        "event_ids": normalized_event_ids,
        "reason": normalized_reason,
        "request_id": normalized_request_id,
        "actor": normalized_actor,
        "max_event_ids": limit,
    }


def _load_event_frontdoor_state(db_path: str, event_id: str) -> dict[str, Any] | None:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT read_state, attention_state
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
    if row is None:
        return None
    state = {"read_state": str(row[0] or ""), "attention_state": str(row[1] or "")}
    return {**state, "frontdoor_state": project_frontdoor_state(state)}


def _store_receipt(db_path: str, *, payload: dict[str, Any]) -> None:
    receipt = dict(payload.get("receipt") or {})
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            f"""
            INSERT INTO {_BATCH_ACTION_RECEIPT_TABLE} (
                receipt_id, request_id, reviewed_by, reason, status,
                action_count, success_count, failed_count, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(receipt.get("receipt_id") or ""),
                str(payload.get("request_id") or ""),
                str(payload.get("actor") or ""),
                str(payload.get("reason") or ""),
                str(payload.get("status") or "ok"),
                1,
                1,
                0,
                str(payload.get("created_at") or ""),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()


def _store_batch_mark_read_receipt(db_path: str, *, payload: dict[str, Any]) -> None:
    receipt = dict(payload.get("receipt") or {})
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            f"""
            INSERT INTO {_BATCH_ACTION_RECEIPT_TABLE} (
                receipt_id, request_id, reviewed_by, reason, status,
                action_count, success_count, failed_count, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(receipt.get("receipt_id") or ""),
                str(payload.get("request_id") or ""),
                str(payload.get("actor") or ""),
                str(payload.get("reason") or ""),
                str(payload.get("status") or "ok"),
                len(list(payload.get("event_ids") or [])),
                int(payload.get("applied_count") or 0),
                int(payload.get("not_found_count") or 0),
                str(payload.get("created_at") or ""),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()


def _find_receipt_by_request_id(db_path: str, request_id: str) -> dict[str, Any] | None:
    columns = (
        "receipt_id",
        "request_id",
        "reviewed_by",
        "reason",
        "status",
        "payload_json",
    )
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            f"""
            SELECT receipt_id, request_id, reviewed_by, reason, status, payload_json
            FROM {_BATCH_ACTION_RECEIPT_TABLE}
            WHERE request_id = ?
            LIMIT 1
            """,
            (request_id,),
        ).fetchone()
    return dict(zip(columns, row, strict=True)) if row else None


def _loads_payload(raw_payload: str) -> dict[str, Any]:
    try:
        loaded = json.loads(str(raw_payload or "{}"))
    except json.JSONDecodeError:
        return {}
    return dict(loaded) if isinstance(loaded, dict) else {}


def _mark_read_payload_matches(
    existing_payload: dict[str, Any],
    normalized: dict[str, Any],
) -> bool:
    if (
        str(existing_payload.get("contract_name") or "")
        != WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME
    ):
        return False
    return not _mark_read_conflict_fields(existing_payload, normalized)


def _mark_read_conflict_fields(
    existing_payload: dict[str, Any],
    normalized: dict[str, Any],
) -> list[str]:
    fields: list[str] = []
    for field in ("event_id", "reason", "request_id", "actor"):
        if str(existing_payload.get(field) or "") != str(normalized.get(field) or ""):
            fields.append(field)
    if str(existing_payload.get("contract_name") or "") not in {
        "",
        WORLD_INTELLIGENCE_MARK_READ_CONTRACT_NAME,
    }:
        fields.append("contract_name")
    return fields


def _batch_mark_read_payload_matches(
    existing_payload: dict[str, Any],
    normalized: dict[str, Any],
) -> bool:
    if str(existing_payload.get("contract_name") or "") != WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME:
        return False
    return not _batch_mark_read_conflict_fields(existing_payload, normalized)


def _batch_mark_read_conflict_fields(
    existing_payload: dict[str, Any],
    normalized: dict[str, Any],
) -> list[str]:
    fields: list[str] = []
    expected_event_ids = [str(item or "") for item in list(normalized.get("event_ids") or [])]
    existing_event_ids = [str(item or "") for item in list(existing_payload.get("event_ids") or [])]
    if existing_event_ids != expected_event_ids:
        fields.append("event_ids")
    for field in ("reason", "request_id", "actor"):
        if str(existing_payload.get(field) or "") != str(normalized.get(field) or ""):
            fields.append(field)
    if str(existing_payload.get("contract_name") or "") not in {
        "",
        WORLD_INTELLIGENCE_BATCH_MARK_READ_CONTRACT_NAME,
    }:
        fields.append("contract_name")
    return fields
