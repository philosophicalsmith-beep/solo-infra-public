"""Bounded L1 batch read-state lane for world intelligence."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from services.app.intelligence.ingest import connect_world_intelligence_db
from services.app.world_intelligence_bundle import build_world_intelligence_bundle_from_db
from services.app.world_intelligence_models import format_dt, stable_source_item_id
from services.app.world_intelligence_read_state import mark_event_read, mark_event_unread

_DEFAULT_STRATEGY_LIMIT = 50
_MAX_STRATEGY_LIMIT = 100
_MAX_EVENT_ID_LIST_LIMIT = 500
_DEFAULT_PREVIEW_SAMPLE_LIMIT = 10
_MAX_PREVIEW_SAMPLE_LIMIT = 50
_BATCH_ACTION_RECEIPT_TABLE = "world_intel_batch_action_receipts"
_BATCH_ACTION_PREVIEW_REQUIRED_TABLES = (
    "world_intel_events",
    "world_intel_event_updates",
    "world_intel_event_sources",
    "world_intel_duplicate_candidates",
    "world_intel_governance_suggestions",
)
_BATCH_ACTION_EXECUTE_REQUIRED_TABLES = (
    *_BATCH_ACTION_PREVIEW_REQUIRED_TABLES,
    "world_intel_manual_corrections",
    "world_intel_thread_memory",
    "world_intel_thread_aliases",
    _BATCH_ACTION_RECEIPT_TABLE,
)
_SUPPORTED_ACTIONS = {
    "merge",
    "relink_as_increment",
    "mark_read",
    "mark_read_by_event_ids",
    "mark_unread_by_event_ids",
    "cleanup_low_signal_unread",
    "mark_read_except_followup",
    "dismiss_duplicate_candidate",
    "resolve_duplicate_candidate",
    "reject_suggestion",
    "accept_suggestion",
}
_READ_STATE_ACTIONS = {
    "mark_read",
    "mark_read_by_event_ids",
    "mark_unread_by_event_ids",
    "cleanup_low_signal_unread",
    "mark_read_except_followup",
}
_GOVERNANCE_ACTIONS = _SUPPORTED_ACTIONS - _READ_STATE_ACTIONS


def list_world_intelligence_event_ids(
    db_path: str,
    *,
    before: str = "",
    after: str = "",
    timezone: str = "Asia/Shanghai",
    state_filter: str = "unread",
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Return lightweight event ids for structured batch operations."""

    db_status = _get_batch_action_db_status(db_path, required_tables=("world_intel_events",))
    if str(db_status.get("status") or "ok") != "ok":
        payload = {
            "status": str(db_status.get("status") or "unavailable"),
            "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
            "count": 0,
            "event_ids": [],
            "items": [],
        }
        if db_status.get("missing_tables"):
            payload["missing_tables"] = list(db_status.get("missing_tables") or [])
        return payload

    normalized_limit = _normalize_event_id_list_limit(limit)
    normalized_offset = max(int(offset or 0), 0)
    normalized_timezone = str(timezone or "Asia/Shanghai").strip()
    normalized_before = _normalize_time_bound(before, timezone_name=normalized_timezone)
    normalized_after = _normalize_time_bound(after, timezone_name=normalized_timezone)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        items = _select_event_id_items(
            conn,
            before=normalized_before,
            after=normalized_after,
            state_filter=str(state_filter or "unread").strip(),
            category_filter=str(category_filter or "").strip(),
            source_filter=str(source_filter or "").strip(),
            importance_filter=str(importance_filter or "").strip(),
            attention_tier_filter=str(attention_tier_filter or "").strip(),
            limit=normalized_limit,
            offset=normalized_offset,
        )
    return {
        "status": "ok",
        "count": len(items),
        "event_ids": [item["event_id"] for item in items],
        "items": items,
        "filters": {
            "before": normalized_before,
            "after": normalized_after,
            "timezone": normalized_timezone,
            "timezone_applied": _timezone_applied(before, timezone_name=normalized_timezone)
            or _timezone_applied(after, timezone_name=normalized_timezone),
            "state_filter": _normalize_state_filter(state_filter),
            "category_filter": str(category_filter or "").strip(),
            "source_filter": str(source_filter or "").strip(),
            "importance_filter": str(importance_filter or "").strip(),
            "attention_tier_filter": str(attention_tier_filter or "").strip(),
            "limit": normalized_limit,
            "offset": normalized_offset,
        },
    }


def list_world_intelligence_event_titles(
    db_path: str,
    *,
    state_filter: str = "unread",
    sort_by: str = "sort_time",
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Return lightweight event titles for manual duplicate patrol."""

    db_status = _get_batch_action_db_status(db_path, required_tables=("world_intel_events",))
    if str(db_status.get("status") or "ok") != "ok":
        payload = {
            "status": str(db_status.get("status") or "unavailable"),
            "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
            "count": 0,
            "items": [],
        }
        if db_status.get("missing_tables"):
            payload["missing_tables"] = list(db_status.get("missing_tables") or [])
        return payload

    normalized_limit = _normalize_event_id_list_limit(limit)
    normalized_offset = max(int(offset or 0), 0)
    normalized_state_filter = _normalize_state_filter(state_filter)
    normalized_sort_by = _normalize_event_title_sort_by(sort_by)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        items = _select_event_title_items(
            conn,
            state_filter=normalized_state_filter,
            sort_by=normalized_sort_by,
            category_filter=str(category_filter or "").strip(),
            source_filter=str(source_filter or "").strip(),
            importance_filter=str(importance_filter or "").strip(),
            attention_tier_filter=str(attention_tier_filter or "").strip(),
            limit=normalized_limit,
            offset=normalized_offset,
        )
    return {
        "status": "ok",
        "count": len(items),
        "items": items,
        "filters": {
            "state_filter": normalized_state_filter,
            "sort_by": normalized_sort_by,
            "category_filter": str(category_filter or "").strip(),
            "source_filter": str(source_filter or "").strip(),
            "importance_filter": str(importance_filter or "").strip(),
            "attention_tier_filter": str(attention_tier_filter or "").strip(),
            "limit": normalized_limit,
            "offset": normalized_offset,
        },
    }


def preview_world_intelligence_batch_actions(
    db_path: str,
    *,
    actions: list[dict[str, Any]],
    actor: str = "",
    reason: str = "",
    detail_mode: str = "compact",
    sample_limit: int = _DEFAULT_PREVIEW_SAMPLE_LIMIT,
) -> dict[str, Any]:
    normalized_actions = _normalize_actions(actions)
    if not normalized_actions:
        return {"status": "invalid_input", "reason": "actions_required"}
    normalized_detail_mode = _normalize_detail_mode(detail_mode)
    normalized_sample_limit = _normalize_preview_sample_limit(sample_limit)
    db_status = _get_batch_action_db_status(db_path, required_tables=_BATCH_ACTION_PREVIEW_REQUIRED_TABLES)
    if str(db_status.get("status") or "ok") != "ok":
        return _build_batch_action_preview_unavailable(db_status, detail_mode=normalized_detail_mode)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        items = [
            _preview_action(db_path, conn, action=action, index=index)
            for index, action in enumerate(normalized_actions)
        ]

    ready_count = sum(1 for item in items if item["status"] == "ready")
    blocked_count = len(items) - ready_count
    affected_event_count = sum(_preview_item_affected_count(item) for item in items if item["status"] == "ready")
    return {
        "status": "ok",
        "mode": "preview",
        "detail_mode": normalized_detail_mode,
        "sample_limit": normalized_sample_limit,
        "actor": str(actor or "").strip(),
        "reason": str(reason or "").strip(),
        "summary": {
            "action_count": len(items),
            "ready_count": ready_count,
            "blocked_count": blocked_count,
            "affected_event_count": affected_event_count,
            "db_write_count": 0,
        },
        "items": _shape_preview_items(
            items,
            detail_mode=normalized_detail_mode,
            sample_limit=normalized_sample_limit,
        ),
    }


def execute_approved_world_intelligence_batch_actions(
    db_path: str,
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict[str, Any]],
) -> dict[str, Any]:
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_actions = _normalize_actions(actions)
    if not normalized_request_id:
        return {"status": "invalid_input", "reason": "request_id_required"}
    if not normalized_reviewed_by:
        return {"status": "invalid_input", "reason": "reviewed_by_required"}
    if not normalized_reason:
        return {"status": "invalid_input", "reason": "reason_required"}
    if not normalized_actions:
        return {"status": "invalid_input", "reason": "actions_required"}
    governance_action_types = _extract_governance_action_types(normalized_actions)
    if governance_action_types:
        return _build_batch_action_governance_blocked(
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            governance_action_types=governance_action_types,
        )
    db_status = _get_batch_action_db_status(db_path, required_tables=_BATCH_ACTION_EXECUTE_REQUIRED_TABLES)
    if str(db_status.get("status") or "ok") != "ok":
        return _build_batch_action_execute_unavailable(
            db_status,
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
        )

    request_fingerprint = _build_batch_action_request_fingerprint(
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        actions=normalized_actions,
    )
    existing = _load_receipt(db_path, request_id=normalized_request_id)
    if existing is not None:
        existing_fingerprint = str(existing.get("request_fingerprint") or "")
        if not existing_fingerprint:
            existing_fingerprint = _derive_legacy_receipt_request_fingerprint(existing)
        if not existing_fingerprint:
            return _build_legacy_receipt_not_verifiable(existing, request_id=normalized_request_id)
        if existing_fingerprint != request_fingerprint:
            return _build_request_id_conflict(existing, request_id=normalized_request_id)
        return {**existing, "idempotent_replay": True}

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=normalized_actions,
        actor=normalized_reviewed_by,
        reason=normalized_reason,
        detail_mode="full",
    )
    if str(preview.get("status") or "ok") != "ok":
        return _build_batch_action_execute_unavailable(
            preview,
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
        )
    preview_items = list(preview.get("items") or [])
    executed_at = format_dt()
    results: list[dict[str, Any]] = []
    success_count = 0
    failed_count = 0

    for index, preview_item in enumerate(preview_items):
        action = normalized_actions[index]
        if preview_item["status"] != "ready":
            failed_count += 1
            results.append(
                {
                    "index": index,
                    "action_type": str(action.get("action_type") or ""),
                    "status": "failed",
                    "reason": str(preview_item.get("reason") or "preview_blocked"),
                    "subject": dict(preview_item.get("subject") or {}),
                }
            )
            continue
        result = _execute_action(
            db_path,
            action=action,
            preview_item=preview_item,
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            reason=normalized_reason,
            action_index=index,
        )
        if result["status"] == "applied":
            success_count += 1
        else:
            failed_count += 1
        results.append(result)

    status = "ok" if failed_count == 0 else "partial"
    receipt_id = stable_source_item_id(
        "world-intel-batch-receipt",
        normalized_request_id,
        normalized_reviewed_by,
        executed_at,
    )
    payload = {
        "status": status,
        "mode": "execute",
        "request_id": normalized_request_id,
        "reviewed_by": normalized_reviewed_by,
        "reason": normalized_reason,
        "executed_at": executed_at,
        "request_fingerprint": request_fingerprint,
        "request": {
            "request_id": normalized_request_id,
            "reviewed_by": normalized_reviewed_by,
            "reason": normalized_reason,
            "actions": normalized_actions,
        },
        "summary": {
            "action_count": len(normalized_actions),
            "success_count": success_count,
            "failed_count": failed_count,
        },
        "receipt": {
            "receipt_id": receipt_id,
            "request_id": normalized_request_id,
            "reviewed_by": normalized_reviewed_by,
            "reason": normalized_reason,
            "executed_at": executed_at,
            "status": status,
        },
        "items": results,
    }
    _store_receipt(
        db_path,
        receipt_id=receipt_id,
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        executed_at=executed_at,
        status=status,
        success_count=success_count,
        failed_count=failed_count,
        payload=payload,
    )
    return payload


def inspect_world_intelligence_batch_action_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    db_status = _get_batch_action_db_status(db_path, required_tables=(_BATCH_ACTION_RECEIPT_TABLE,))
    if str(db_status.get("status") or "ok") != "ok":
        payload = {
            "status": str(db_status.get("status") or "unavailable"),
            "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
            "count": 0,
            "items": [],
        }
        if db_status.get("missing_tables"):
            payload["missing_tables"] = list(db_status.get("missing_tables") or [])
        return payload
    normalized_request_id = str(request_id or "").strip()
    normalized_limit = max(int(limit or 10), 1)
    if normalized_request_id:
        payload = _load_receipt(db_path, request_id=normalized_request_id)
        return {
            "status": "ok",
            "count": 0 if payload is None else 1,
            "items": [] if payload is None else [payload],
        }

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT payload_json
            FROM world_intel_batch_action_receipts
            ORDER BY created_at DESC, receipt_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    items = [_deserialize_receipt_payload(str(row[0] or "")) for row in rows]
    return {"status": "ok", "count": len(items), "items": items}


def _normalize_actions(actions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for action in list(actions or []):
        if not isinstance(action, dict):
            continue
        normalized.append({str(key): value for key, value in dict(action).items()})
    return normalized


def _normalize_detail_mode(raw_mode: Any) -> str:
    normalized = str(raw_mode or "compact").strip().lower()
    if normalized in {"compact", "sample", "full"}:
        return normalized
    return "compact"


def _normalize_preview_sample_limit(raw_limit: Any) -> int:
    try:
        normalized = int(raw_limit or _DEFAULT_PREVIEW_SAMPLE_LIMIT)
    except (TypeError, ValueError):
        normalized = _DEFAULT_PREVIEW_SAMPLE_LIMIT
    return min(max(normalized, 1), _MAX_PREVIEW_SAMPLE_LIMIT)


def _shape_preview_items(
    items: list[dict[str, Any]],
    *,
    detail_mode: str,
    sample_limit: int,
) -> list[dict[str, Any]]:
    if detail_mode == "full":
        return items
    if detail_mode == "sample":
        return [_sample_preview_item(item, sample_limit=sample_limit) for item in items]
    return [_compact_preview_item(item) for item in items]


def _compact_preview_item(item: dict[str, Any]) -> dict[str, Any]:
    subject = dict(item.get("subject") or {})
    payload = {
        "index": int(item.get("index") or 0),
        "action_type": str(item.get("action_type") or ""),
        "status": str(item.get("status") or ""),
        "reason": str(item.get("reason") or ""),
        "affected_count": _preview_item_affected_count(item),
        "subject": _summarize_preview_subject(subject),
    }
    if item.get("suggested_tools"):
        payload["suggested_tools"] = list(item.get("suggested_tools") or [])
    return payload


def _sample_preview_item(item: dict[str, Any], *, sample_limit: int) -> dict[str, Any]:
    subject = dict(item.get("subject") or {})
    events = list(subject.get("events") or [])
    event_ids = [str(event_id or "").strip() for event_id in list(subject.get("event_ids") or [])]
    if not event_ids and subject.get("event_id"):
        event_ids = [str(subject.get("event_id") or "").strip()]
    samples = events[:sample_limit]
    sample_event_ids = event_ids[:sample_limit]
    total_count = _preview_item_affected_count(item)
    sampled_subject = _summarize_preview_subject(subject)
    sampled_subject.update(
        {
            "event_ids": sample_event_ids,
            "events": samples,
            "total_count": total_count,
            "sample_count": len(samples) if samples else len(sample_event_ids),
            "truncated": bool(total_count > sample_limit or subject.get("truncated")),
        }
    )
    if subject.get("skipped_events"):
        skipped_events = list(subject.get("skipped_events") or [])
        sampled_subject["skipped_events"] = skipped_events[:sample_limit]
        sampled_subject["skipped_count"] = len(skipped_events)
    if subject.get("preserved_followup_events"):
        preserved_events = list(subject.get("preserved_followup_events") or [])
        sampled_subject["preserved_followup_events"] = preserved_events[:sample_limit]
        sampled_subject["preserved_followup_count"] = len(preserved_events)
    payload = {
        "index": int(item.get("index") or 0),
        "action_type": str(item.get("action_type") or ""),
        "status": str(item.get("status") or ""),
        "reason": str(item.get("reason") or ""),
        "affected_count": total_count,
        "subject": sampled_subject,
    }
    if item.get("suggested_tools"):
        payload["suggested_tools"] = list(item.get("suggested_tools") or [])
    return payload


def _summarize_preview_subject(subject: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for key in (
        "selection_mode",
        "event_id",
        "source_event_id",
        "target_event_id",
        "candidate_id",
        "suggestion_id",
        "subject_id",
        "selected_count",
        "requested_count",
        "limit",
        "before",
        "after",
        "timezone",
        "state_filter",
        "truncated",
    ):
        if key in subject:
            summary[key] = subject.get(key)
    if "event_ids" in subject:
        summary["event_id_count"] = len(list(subject.get("event_ids") or []))
    if "events" in subject:
        summary["event_count"] = len(list(subject.get("events") or []))
    if "skipped_events" in subject:
        summary["skipped_count"] = len(list(subject.get("skipped_events") or []))
    if "preserved_followup_events" in subject:
        summary["preserved_followup_count"] = len(list(subject.get("preserved_followup_events") or []))
    return summary


def _preview_item_affected_count(item: dict[str, Any]) -> int:
    subject = dict(item.get("subject") or {})
    if "selected_count" in subject:
        return int(subject.get("selected_count") or 0)
    if subject.get("event_ids"):
        return len(list(subject.get("event_ids") or []))
    if subject.get("events"):
        return len(list(subject.get("events") or []))
    if subject.get("event_id"):
        return 1
    return 0


def _extract_governance_action_types(actions: list[dict[str, Any]]) -> list[str]:
    action_types = [
        str(action.get("action_type") or "").strip()
        for action in actions
        if str(action.get("action_type") or "").strip() in _GOVERNANCE_ACTIONS
    ]
    return sorted(set(action_types))


def _build_batch_action_request_fingerprint(
    *,
    reviewed_by: str,
    reason: str,
    actions: list[dict[str, Any]],
) -> str:
    payload = {
        "reviewed_by": reviewed_by,
        "reason": reason,
        "actions": actions,
    }
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _derive_legacy_receipt_request_fingerprint(existing: dict[str, Any]) -> str:
    request_payload = existing.get("request")
    if not isinstance(request_payload, dict):
        return ""
    reviewed_by = str(request_payload.get("reviewed_by") or existing.get("reviewed_by") or "").strip()
    reason = str(request_payload.get("reason") or existing.get("reason") or "").strip()
    actions = request_payload.get("actions")
    if not reviewed_by or not reason or not isinstance(actions, list):
        return ""
    normalized_actions = _normalize_actions(actions)
    if not normalized_actions:
        return ""
    return _build_batch_action_request_fingerprint(
        reviewed_by=reviewed_by,
        reason=reason,
        actions=normalized_actions,
    )


def _expected_optional_int(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        text = str(raw).strip()
    except Exception:
        return None
    if not text:
        return None
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _expected_source_version(action: dict[str, Any]) -> int | None:
    return _expected_optional_int(action.get("expected_source_version") or action.get("expected_event_version"))


def _preview_action(db_path: str, conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    action_type = str(action.get("action_type") or "").strip()
    if action_type not in _SUPPORTED_ACTIONS:
        return {
            "index": index,
            "action_type": action_type,
            "status": "blocked",
            "reason": "unsupported_action_type",
            "subject": {},
        }
    if action_type in _GOVERNANCE_ACTIONS:
        return {
            "index": index,
            "action_type": action_type,
            "status": "blocked",
            "reason": "governance_action_requires_governance_lane",
            "subject": {},
            "suggested_tools": [
                "preview_world_intelligence_governance_actions",
                "execute_approved_world_intelligence_governance_actions",
            ],
        }
    if action_type == "mark_read_by_event_ids":
        return _preview_mark_read_by_event_ids(conn, action=action, index=index)
    if action_type == "mark_unread_by_event_ids":
        return _preview_mark_unread_by_event_ids(conn, action=action, index=index)
    if action_type in {"cleanup_low_signal_unread", "mark_read_except_followup"}:
        return _preview_strategy_mark_read_action(db_path, action=action, index=index)
    if action_type in {"merge", "relink_as_increment"}:
        source_event_id = str(action.get("source_event_id") or "").strip()
        target_event_id = str(action.get("target_event_id") or "").strip()
        if not source_event_id:
            return _blocked_preview(index=index, action_type=action_type, reason="source_event_id_required")
        if not target_event_id:
            return _blocked_preview(index=index, action_type=action_type, reason="target_event_id_required")
        if source_event_id == target_event_id:
            return _blocked_preview(index=index, action_type=action_type, reason="target_event_must_differ")
        if _fetch_event(conn, event_id=source_event_id) is None:
            return _blocked_preview(index=index, action_type=action_type, reason="source_event_not_found")
        if _fetch_event(conn, event_id=target_event_id) is None:
            return _blocked_preview(index=index, action_type=action_type, reason="target_event_not_found")
        return {
            "index": index,
            "action_type": action_type,
            "status": "ready",
            "subject": {"source_event_id": source_event_id, "target_event_id": target_event_id},
        }
    if action_type == "mark_read":
        event_id = str(action.get("event_id") or "").strip()
        if not event_id:
            return _blocked_preview(index=index, action_type=action_type, reason="event_id_required")
        if _fetch_event(conn, event_id=event_id) is None:
            return _blocked_preview(index=index, action_type=action_type, reason="event_not_found")
        return {
            "index": index,
            "action_type": action_type,
            "status": "ready",
            "subject": {"event_id": event_id},
        }
    if action_type in {"dismiss_duplicate_candidate", "resolve_duplicate_candidate"}:
        candidate_id = str(action.get("candidate_id") or "").strip()
        if not candidate_id:
            return _blocked_preview(index=index, action_type=action_type, reason="candidate_id_required")
        candidate_row = conn.execute(
            """
            SELECT status, source_event_id, target_event_id
            FROM world_intel_duplicate_candidates
            WHERE candidate_id = ?
            """,
            (candidate_id,),
        ).fetchone()
        if candidate_row is None:
            return _blocked_preview(index=index, action_type=action_type, reason="candidate_not_found")
        if str(candidate_row[0] or "") != "open":
            return _blocked_preview(index=index, action_type=action_type, reason="candidate_not_open")
        return {
            "index": index,
            "action_type": action_type,
            "status": "ready",
            "subject": {
                "candidate_id": candidate_id,
                "source_event_id": str(candidate_row[1] or ""),
                "target_event_id": str(candidate_row[2] or ""),
            },
        }
    suggestion_id = str(action.get("suggestion_id") or "").strip()
    if not suggestion_id:
        return _blocked_preview(index=index, action_type=action_type, reason="suggestion_id_required")
    suggestion_row = conn.execute(
        """
        SELECT status, subject_id
        FROM world_intel_governance_suggestions
        WHERE suggestion_id = ?
        """,
        (suggestion_id,),
    ).fetchone()
    if suggestion_row is None:
        return _blocked_preview(index=index, action_type=action_type, reason="suggestion_not_found")
    if str(suggestion_row[0] or "") != "suggested":
        return _blocked_preview(index=index, action_type=action_type, reason="suggestion_not_open")
    return {
        "index": index,
        "action_type": action_type,
        "status": "ready",
        "subject": {"suggestion_id": suggestion_id, "subject_id": str(suggestion_row[1] or "")},
    }


def _preview_mark_read_by_event_ids(conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    limit = _normalize_event_id_list_limit(action.get("limit"))
    timezone_name = str(action.get("timezone") or "Asia/Shanghai").strip()
    before = _normalize_time_bound(action.get("before"), timezone_name=timezone_name)
    after = _normalize_time_bound(action.get("after"), timezone_name=timezone_name)
    timezone_applied = _timezone_applied(action.get("before"), timezone_name=timezone_name) or _timezone_applied(
        action.get("after"),
        timezone_name=timezone_name,
    )
    state_filter = str(action.get("state_filter") or "unread").strip()
    if before or after:
        selected_events = _select_event_id_items(
            conn,
            before=before,
            after=after,
            state_filter=state_filter,
            limit=limit,
            offset=max(int(action.get("offset") or 0), 0),
        )
        if not selected_events:
            return _blocked_preview(index=index, action_type="mark_read_by_event_ids", reason="no_matching_events")
        return {
            "index": index,
            "action_type": "mark_read_by_event_ids",
            "status": "ready",
            "subject": {
                "selection_mode": "time_filter",
                "event_ids": [item["event_id"] for item in selected_events],
                "events": [
                    {
                        **item,
                        "main_category": "",
                        "filter_reason": "time_filter",
                    }
                    for item in selected_events
                ],
                "skipped_events": [],
                "selected_count": len(selected_events),
                "requested_count": len(selected_events),
                "limit": limit,
                "before": before,
                "after": after,
                "timezone": timezone_name,
                "timezone_applied": timezone_applied,
                "state_filter": _normalize_state_filter(state_filter),
                "truncated": len(selected_events) >= limit,
            },
        }

    requested_ids = [
        str(event_id or "").strip()
        for event_id in list(action.get("event_ids") or [])
        if str(event_id or "").strip()
    ]
    if not requested_ids:
        return _blocked_preview(index=index, action_type="mark_read_by_event_ids", reason="event_ids_required")
    unique_ids: list[str] = []
    seen: set[str] = set()
    for event_id in requested_ids:
        if event_id in seen:
            continue
        seen.add(event_id)
        unique_ids.append(event_id)
    selected_ids = unique_ids[:limit]
    selected_events: list[dict[str, Any]] = []
    skipped_events: list[dict[str, Any]] = []
    for event_id in selected_ids:
        row = conn.execute(
            """
            SELECT event_id, title_cn, main_category, read_state, attention_state
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            skipped_events.append({"event_id": event_id, "filter_reason": "event_not_found"})
            continue
        frontdoor_state = _project_preview_frontdoor_state(read_state=row[3], attention_state=row[4])
        if frontdoor_state == "已读":
            skipped_events.append({"event_id": event_id, "filter_reason": "already_read"})
            continue
        selected_events.append(
            {
                "event_id": str(row[0] or ""),
                "title_cn": str(row[1] or ""),
                "main_category": str(row[2] or ""),
                "frontdoor_state": frontdoor_state,
                "filter_reason": "explicit_event_id",
            }
        )
    if not selected_events:
        return _blocked_preview(index=index, action_type="mark_read_by_event_ids", reason="no_matching_events")
    return {
        "index": index,
        "action_type": "mark_read_by_event_ids",
        "status": "ready",
        "subject": {
            "event_ids": [item["event_id"] for item in selected_events],
            "events": selected_events,
            "skipped_events": skipped_events,
            "selected_count": len(selected_events),
            "requested_count": len(unique_ids),
            "limit": limit,
            "truncated": len(unique_ids) > limit,
        },
    }


def _preview_mark_unread_by_event_ids(conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    """预览 mark_unread_by_event_ids 动作。与 mark_read 对称，选择已读事件恢复未读。"""
    limit = _normalize_event_id_list_limit(action.get("limit"))
    timezone_name = str(action.get("timezone") or "Asia/Shanghai").strip()
    before = _normalize_time_bound(action.get("before"), timezone_name=timezone_name)
    after = _normalize_time_bound(action.get("after"), timezone_name=timezone_name)
    timezone_applied = _timezone_applied(action.get("before"), timezone_name=timezone_name) or _timezone_applied(
        action.get("after"),
        timezone_name=timezone_name,
    )
    state_filter = str(action.get("state_filter") or "read").strip()
    if before or after:
        selected_events = _select_event_id_items(
            conn,
            before=before,
            after=after,
            state_filter=state_filter,
            limit=limit,
            offset=max(int(action.get("offset") or 0), 0),
        )
        if not selected_events:
            return _blocked_preview(index=index, action_type="mark_unread_by_event_ids", reason="no_matching_events")
        return {
            "index": index,
            "action_type": "mark_unread_by_event_ids",
            "status": "ready",
            "subject": {
                "selection_mode": "time_filter",
                "event_ids": [item["event_id"] for item in selected_events],
                "events": [
                    {
                        **item,
                        "main_category": "",
                        "filter_reason": "time_filter",
                    }
                    for item in selected_events
                ],
                "skipped_events": [],
                "selected_count": len(selected_events),
                "requested_count": len(selected_events),
                "limit": limit,
                "before": before,
                "after": after,
                "timezone": timezone_name,
                "timezone_applied": timezone_applied,
                "state_filter": _normalize_state_filter(state_filter),
                "truncated": len(selected_events) >= limit,
            },
        }

    requested_ids = [
        str(event_id or "").strip()
        for event_id in list(action.get("event_ids") or [])
        if str(event_id or "").strip()
    ]
    if not requested_ids:
        return _blocked_preview(index=index, action_type="mark_unread_by_event_ids", reason="event_ids_required")
    unique_ids: list[str] = []
    seen: set[str] = set()
    for event_id in requested_ids:
        if event_id in seen:
            continue
        seen.add(event_id)
        unique_ids.append(event_id)
    selected_ids = unique_ids[:limit]
    selected_events: list[dict[str, Any]] = []
    skipped_events: list[dict[str, Any]] = []
    for event_id in selected_ids:
        row = conn.execute(
            """
            SELECT event_id, title_cn, main_category, read_state, attention_state
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            skipped_events.append({"event_id": event_id, "filter_reason": "event_not_found"})
            continue
        frontdoor_state = _project_preview_frontdoor_state(read_state=row[3], attention_state=row[4])
        if frontdoor_state == "未读":
            skipped_events.append({"event_id": event_id, "filter_reason": "already_unread"})
            continue
        selected_events.append(
            {
                "event_id": str(row[0] or ""),
                "title_cn": str(row[1] or ""),
                "main_category": str(row[2] or ""),
                "frontdoor_state": frontdoor_state,
                "filter_reason": "explicit_event_id",
            }
        )
    if not selected_events:
        return _blocked_preview(index=index, action_type="mark_unread_by_event_ids", reason="no_matching_events")
    return {
        "index": index,
        "action_type": "mark_unread_by_event_ids",
        "status": "ready",
        "subject": {
            "event_ids": [item["event_id"] for item in selected_events],
            "events": selected_events,
            "skipped_events": skipped_events,
            "selected_count": len(selected_events),
            "requested_count": len(unique_ids),
            "limit": limit,
            "truncated": len(unique_ids) > limit,
        },
    }


def _preview_strategy_mark_read_action(
    db_path: str,
    *,
    action: dict[str, Any],
    index: int,
) -> dict[str, Any]:
    action_type = str(action.get("action_type") or "").strip()
    limit = _normalize_strategy_limit(action.get("limit"))
    bundle = build_world_intelligence_bundle_from_db(db_path)
    if str(bundle.get("status") or "") != "ok":
        return _blocked_preview(index=index, action_type=action_type, reason=str(bundle.get("reason") or "bundle_unavailable"))
    unread_events = _load_unread_frontdoor_events(bundle)
    if action_type == "cleanup_low_signal_unread":
        selected_events = [
            _build_mark_read_candidate(
                event,
                filter_reason=str(event.get("suppression_reason") or "").strip() or "low_signal_frontdoor",
            )
            for event in unread_events
            if str(event.get("suppression_reason") or "").startswith("low_signal")
        ][:limit]
        preserved_events: list[dict[str, Any]] = []
    else:
        selected_events = []
        preserved_events = []
        for event in unread_events:
            if bool(event.get("is_followup_worthy")):
                preserved_events.append(_build_mark_read_candidate(event, filter_reason="preserved_followup_worthy"))
                continue
            selected_events.append(_build_mark_read_candidate(event, filter_reason="unread_non_followup"))
            if len(selected_events) >= limit:
                break
    if not selected_events:
        return _blocked_preview(index=index, action_type=action_type, reason="no_matching_events")
    return {
        "index": index,
        "action_type": action_type,
        "status": "ready",
        "subject": {
            "event_ids": [item["event_id"] for item in selected_events],
            "events": selected_events,
            "selected_count": len(selected_events),
            "limit": limit,
            "truncated": len(selected_events) >= limit,
            "preserved_followup_events": preserved_events if action_type == "mark_read_except_followup" else [],
        },
    }


def _blocked_preview(*, index: int, action_type: str, reason: str) -> dict[str, Any]:
    return {
        "index": index,
        "action_type": action_type,
        "status": "blocked",
        "reason": reason,
        "subject": {},
    }


def _fetch_event(conn, *, event_id: str) -> tuple[Any, ...] | None:
    return conn.execute(
        "SELECT event_id, title_cn FROM world_intel_events WHERE event_id = ? LIMIT 1",
        (event_id,),
    ).fetchone()


def _execute_action(
    db_path: str,
    *,
    action: dict[str, Any],
    preview_item: dict[str, Any],
    request_id: str,
    reviewed_by: str,
    reason: str,
    action_index: int,
) -> dict[str, Any]:
    action_type = str(action.get("action_type") or "").strip()
    if action_type in _GOVERNANCE_ACTIONS:
        return {
            "index": action_index,
            "action_type": action_type,
            "status": "failed",
            "reason": "governance_action_requires_governance_lane",
        }
    if action_type == "mark_read":
        result = mark_event_read(
            db_path,
            event_id=str(action.get("event_id") or "").strip(),
        )
        if str(result.get("status") or "") == "ok":
            return {
                "index": action_index,
                "action_type": action_type,
                "status": "applied",
                "result": dict(result),
            }
        return {
            "index": action_index,
            "action_type": action_type,
            "status": "failed",
            "reason": str(result.get("reason") or "mark_read_failed"),
            "result": dict(result),
        }
    if action_type in {"mark_read_by_event_ids", "cleanup_low_signal_unread", "mark_read_except_followup"}:
        selected_events = list((preview_item.get("subject") or {}).get("events") or [])
        results = [
            mark_event_read(
                db_path,
                event_id=str(item.get("event_id") or "").strip(),
            )
            for item in selected_events
        ]
        return {
            "index": action_index,
            "action_type": action_type,
            "status": "applied",
            "result": {
                "marked_event_ids": [str(item.get("event_id") or "").strip() for item in selected_events],
                "marked_count": len(results),
                "events": selected_events,
                "limit": int((preview_item.get("subject") or {}).get("limit") or 0),
            },
        }
    if action_type == "mark_unread_by_event_ids":
        selected_events = list((preview_item.get("subject") or {}).get("events") or [])
        results = [
            mark_event_unread(
                db_path,
                event_id=str(item.get("event_id") or "").strip(),
            )
            for item in selected_events
        ]
        return {
            "index": action_index,
            "action_type": action_type,
            "status": "applied",
            "result": {
                "marked_event_ids": [str(item.get("event_id") or "").strip() for item in selected_events],
                "marked_count": len(results),
                "events": selected_events,
                "limit": int((preview_item.get("subject") or {}).get("limit") or 0),
            },
        }
    return {
        "index": action_index,
        "action_type": action_type,
        "status": "failed",
        "reason": "unsupported_action_type",
    }


def _store_receipt(
    db_path: str,
    *,
    receipt_id: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    executed_at: str,
    status: str,
    success_count: int,
    failed_count: int,
    payload: dict[str, Any],
) -> None:
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_batch_action_receipts (
                receipt_id, request_id, reviewed_by, reason, status,
                action_count, success_count, failed_count, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt_id,
                request_id,
                reviewed_by,
                reason,
                status,
                int((payload.get("summary") or {}).get("action_count") or 0),
                success_count,
                failed_count,
                executed_at,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()


def _load_receipt(db_path: str, *, request_id: str) -> dict[str, Any] | None:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT payload_json
            FROM world_intel_batch_action_receipts
            WHERE request_id = ?
            LIMIT 1
            """,
            (request_id,),
        ).fetchone()
    if row is None:
        return None
    return _deserialize_receipt_payload(str(row[0] or ""))


def _deserialize_receipt_payload(raw_payload: str) -> dict[str, Any]:
    loaded = json.loads(str(raw_payload or "{}") or "{}")
    payload = dict(loaded) if isinstance(loaded, dict) else {}
    receipt = dict(payload.get("receipt") or {})
    if receipt:
        payload.setdefault("request_id", str(receipt.get("request_id") or ""))
        payload.setdefault("reviewed_by", str(receipt.get("reviewed_by") or ""))
        payload.setdefault("reason", str(receipt.get("reason") or ""))
        payload.setdefault("executed_at", str(receipt.get("executed_at") or ""))
    return payload


def _get_batch_action_db_status(
    db_path: str,
    *,
    required_tables: tuple[str, ...],
) -> dict[str, Any]:
    path = Path(db_path).expanduser()
    if not path.exists():
        return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
    try:
        with connect_world_intelligence_db(str(path), read_only=True) as conn:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    except sqlite3.OperationalError as exc:
        db_error = _build_batch_action_db_error(exc)
        if db_error is not None:
            return db_error
        raise
    existing_tables = {str(row[0] or "") for row in rows}
    missing_tables = sorted(set(required_tables) - existing_tables)
    if missing_tables:
        return {
            "status": "degraded",
            "reason": "world_intelligence_schema_not_ready",
            "missing_tables": missing_tables,
        }
    return {"status": "ok"}


def _build_batch_action_db_error(exc: sqlite3.OperationalError) -> dict[str, Any] | None:
    message = str(exc or "")
    if "unable to open database file" in message:
        return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
    if "no such table:" in message:
        return {
            "status": "degraded",
            "reason": "world_intelligence_schema_not_ready",
            "missing_tables": [_extract_missing_table_name(message)],
        }
    return None


def _extract_missing_table_name(message: str) -> str:
    _, _, suffix = str(message or "").partition("no such table:")
    return str(suffix or "").strip().strip("'").strip('"')


def _build_batch_action_preview_unavailable(db_status: dict[str, Any], *, detail_mode: str = "compact") -> dict[str, Any]:
    payload = {
        "status": str(db_status.get("status") or "unavailable"),
        "mode": "preview",
        "detail_mode": detail_mode,
        "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
        "summary": {
            "action_count": 0,
            "ready_count": 0,
            "blocked_count": 0,
            "affected_event_count": 0,
            "db_write_count": 0,
        },
        "items": [],
    }
    if db_status.get("missing_tables"):
        payload["missing_tables"] = list(db_status.get("missing_tables") or [])
    return payload


def _build_batch_action_execute_unavailable(
    db_status: dict[str, Any],
    *,
    request_id: str,
    reviewed_by: str,
) -> dict[str, Any]:
    payload = {
        "status": str(db_status.get("status") or "unavailable"),
        "mode": "execute",
        "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
        "receipt": {"request_id": request_id, "reviewed_by": reviewed_by},
        "items": [],
    }
    if db_status.get("missing_tables"):
        payload["missing_tables"] = list(db_status.get("missing_tables") or [])
    return payload


def _build_batch_action_governance_blocked(
    *,
    request_id: str,
    reviewed_by: str,
    governance_action_types: list[str],
) -> dict[str, Any]:
    return {
        "status": "blocked",
        "mode": "execute",
        "reason": "governance_action_requires_governance_lane",
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "summary": {
            "action_count": len(governance_action_types),
            "success_count": 0,
            "failed_count": len(governance_action_types),
        },
        "governance_action_types": governance_action_types,
        "suggested_tools": [
            "preview_world_intelligence_governance_actions",
            "execute_approved_world_intelligence_governance_actions",
        ],
        "items": [
            {
                "action_type": action_type,
                "status": "blocked",
                "reason": "governance_action_requires_governance_lane",
            }
            for action_type in governance_action_types
        ],
    }


def _build_request_id_conflict(existing: dict[str, Any], *, request_id: str) -> dict[str, Any]:
    return {
        "status": "conflict",
        "mode": "execute",
        "reason": "request_id_conflict",
        "request_id": request_id,
        "existing_receipt": {
            "receipt_id": str((existing.get("receipt") or {}).get("receipt_id") or ""),
            "request_id": str((existing.get("receipt") or {}).get("request_id") or request_id),
            "status": str((existing.get("receipt") or {}).get("status") or existing.get("status") or ""),
            "created_at": str((existing.get("receipt") or {}).get("executed_at") or existing.get("executed_at") or ""),
        },
        "idempotent_replay": False,
    }


def _build_legacy_receipt_not_verifiable(existing: dict[str, Any], *, request_id: str) -> dict[str, Any]:
    payload = _build_request_id_conflict(existing, request_id=request_id)
    payload["reason"] = "legacy_receipt_not_verifiable"
    return payload


def _normalize_strategy_limit(raw_limit: Any) -> int:
    try:
        normalized = int(raw_limit or _DEFAULT_STRATEGY_LIMIT)
    except (TypeError, ValueError):
        normalized = _DEFAULT_STRATEGY_LIMIT
    return min(max(normalized, 1), _MAX_STRATEGY_LIMIT)


def _normalize_event_id_list_limit(raw_limit: Any) -> int:
    try:
        normalized = int(raw_limit or _DEFAULT_STRATEGY_LIMIT)
    except (TypeError, ValueError):
        normalized = _DEFAULT_STRATEGY_LIMIT
    return min(max(normalized, 1), _MAX_EVENT_ID_LIST_LIMIT)


def _normalize_state_filter(raw_state_filter: str) -> str:
    normalized = str(raw_state_filter or "unread").strip().lower()
    aliases = {
        "未读": "unread",
        "增量": "unread",
        "已读": "read",
        "read": "read",
        "unread": "unread",
        "all": "all",
    }
    return aliases.get(normalized, "unread")


def _normalize_event_title_sort_by(raw_sort_by: str) -> str:
    normalized = str(raw_sort_by or "sort_time").strip().lower()
    if normalized in {"importance", "重要性"}:
        return "importance"
    return "sort_time"


def _normalize_time_bound(raw_value: Any, *, timezone_name: str) -> str:
    text = str(raw_value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        if not timezone_name:
            return text
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
        except ZoneInfoNotFoundError:
            parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _timezone_applied(raw_value: Any, *, timezone_name: str) -> bool:
    text = str(raw_value or "").strip()
    if not text or not timezone_name:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is None


def _select_event_id_items(
    conn,
    *,
    before: str,
    after: str,
    state_filter: str,
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    sort_expr = "COALESCE(NULLIF(last_material_update_at, ''), NULLIF(last_seen_at, ''), NULLIF(first_seen_at, ''), created_at, '')"
    clauses = ["active_in_window = 1"]
    params: list[Any] = []
    if before:
        clauses.append(f"{sort_expr} < ?")
        params.append(before)
    if after:
        clauses.append(f"{sort_expr} >= ?")
        params.append(after)
    if category_filter:
        clauses.append("main_category = ?")
        params.append(category_filter)
    if importance_filter:
        clauses.append("importance_judgement = ?")
        params.append(importance_filter)
    if attention_tier_filter:
        clauses.append("rank_bucket = ?")
        params.append(attention_tier_filter)
    if source_filter:
        clauses.append("event_id IN (SELECT DISTINCT event_id FROM world_intel_event_sources WHERE publisher = ?)")
        params.append(source_filter)
    normalized_state_filter = _normalize_state_filter(state_filter)
    if normalized_state_filter == "unread":
        clauses.append("(COALESCE(read_state, '') != 'read' OR COALESCE(attention_state, '') = 'updated')")
    elif normalized_state_filter == "read":
        clauses.append("COALESCE(read_state, '') = 'read' AND COALESCE(attention_state, '') != 'updated'")
    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT event_id, title_cn, {sort_expr} AS sort_time, read_state, attention_state
        FROM world_intel_events
        WHERE {where_sql}
        ORDER BY sort_time DESC, event_id ASC
        LIMIT ? OFFSET ?
        """,
        (*params, _normalize_event_id_list_limit(limit), max(int(offset or 0), 0)),
    ).fetchall()
    return [
        {
            "event_id": str(row[0] or ""),
            "title_cn": str(row[1] or ""),
            "sort_time": str(row[2] or ""),
            "frontdoor_state": _project_preview_frontdoor_state(read_state=row[3], attention_state=row[4]),
        }
        for row in rows
    ]


def _select_event_title_items(
    conn,
    *,
    state_filter: str,
    sort_by: str,
    category_filter: str = "",
    source_filter: str = "",
    importance_filter: str = "",
    attention_tier_filter: str = "",
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    sort_expr = "COALESCE(NULLIF(last_material_update_at, ''), NULLIF(last_seen_at, ''), NULLIF(first_seen_at, ''), created_at, '')"
    clauses = ["active_in_window = 1"]
    params: list[Any] = []
    if category_filter:
        clauses.append("main_category = ?")
        params.append(category_filter)
    if importance_filter:
        clauses.append("importance_judgement = ?")
        params.append(importance_filter)
    if attention_tier_filter:
        clauses.append("rank_bucket = ?")
        params.append(attention_tier_filter)
    if source_filter:
        clauses.append("event_id IN (SELECT DISTINCT event_id FROM world_intel_event_sources WHERE publisher = ?)")
        params.append(source_filter)
    normalized_state_filter = _normalize_state_filter(state_filter)
    if normalized_state_filter == "unread":
        clauses.append("(COALESCE(read_state, '') != 'read' OR COALESCE(attention_state, '') = 'updated')")
    elif normalized_state_filter == "read":
        clauses.append("COALESCE(read_state, '') = 'read' AND COALESCE(attention_state, '') != 'updated'")
    where_sql = " AND ".join(clauses)
    order_sql = "sort_time DESC, event_id ASC"
    if _normalize_event_title_sort_by(sort_by) == "importance":
        order_sql = """
            CASE importance_judgement
                WHEN 'critical' THEN 4
                WHEN 'high' THEN 3
                WHEN 'medium' THEN 2
                WHEN 'low' THEN 1
                ELSE 0
            END DESC,
            sort_time DESC,
            event_id ASC
        """
    rows = conn.execute(
        f"""
        SELECT event_id, title_cn, title_original, {sort_expr} AS sort_time, read_state, attention_state
        FROM world_intel_events
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        (*params, _normalize_event_id_list_limit(limit), max(int(offset or 0), 0)),
    ).fetchall()
    return [
        {
            "event_id": str(row[0] or ""),
            "title_cn": str(row[1] or ""),
            "title_original": str(row[2] or ""),
            "sort_time": str(row[3] or ""),
            "frontdoor_state": _project_preview_frontdoor_state(read_state=row[4], attention_state=row[5]),
        }
        for row in rows
    ]


def _project_preview_frontdoor_state(*, read_state: str, attention_state: str) -> str:
    state = {
        "read_state": str(read_state or ""),
        "attention_state": str(attention_state or ""),
    }
    if state["read_state"] != "read":
        return "未读"
    if state["attention_state"] == "updated":
        return "增量"
    return "已读"


def _load_unread_frontdoor_events(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key in ("priority_queue", "watch_queue"):
        for event in list(bundle.get(key) or []):
            event_id = str(event.get("event_id") or "").strip()
            if not event_id or event_id in seen:
                continue
            seen.add(event_id)
            if str(event.get("frontdoor_state") or "") != "未读":
                continue
            ordered.append(dict(event))
    return ordered


def _build_mark_read_candidate(event: dict[str, Any], *, filter_reason: str) -> dict[str, Any]:
    return {
        "event_id": str(event.get("event_id") or ""),
        "title_cn": str(event.get("title_cn") or ""),
        "main_category": str(event.get("main_category") or ""),
        "frontdoor_state": str(event.get("frontdoor_state") or ""),
        "importance_judgement": str(event.get("importance_judgement") or ""),
        "source_count": int(event.get("source_count") or 0),
        "timeline_updates_count": int(event.get("timeline_updates_count") or 0),
        "suppression_reason": str(event.get("suppression_reason") or ""),
        "filter_reason": filter_reason,
        "is_followup_worthy": bool(event.get("is_followup_worthy")),
    }
