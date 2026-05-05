"""Read-only governance action previews for World Intelligence events."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from services.app.intelligence.ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_models import format_dt, stable_source_item_id

_SUPPORTED_ACTION_TYPES = ("merge", "relink_as_increment", "split", "reclassify")
_SUPPORTED_ACTIONS = set(_SUPPORTED_ACTION_TYPES)
_GOVERNANCE_ACTION_RECEIPT_TABLE = "world_intel_governance_action_receipts"
_GOVERNANCE_ACTION_RISK_TIER = "L2"
_GOVERNANCE_ACTION_SCHEMA_VERSION = "1.0"
_GOVERNANCE_ACTION_SCHEMA_CONTRACT_NAME = "preview_world_intelligence_governance_actions_v1"
_INVALID_ACTION_ALIASES = {
    "relink": {
        "suggested_action_type": "relink_as_increment",
        "reason": "use relink_as_increment for governance re-linking as an incremental follow-up event",
    },
    "follow_event": {
        "suggested_action_type": "relink_as_increment",
        "reason": "follow_event is a feedback_type, not a governance action_type",
    },
    "merge_into": {
        "suggested_action_type": "merge",
        "reason": "use merge with source_event_id and target_event_id",
    },
    "increment": {
        "suggested_action_type": "relink_as_increment",
        "reason": "use the explicit governance action_type relink_as_increment",
    },
    "append_update": {
        "suggested_action_type": "relink_as_increment",
        "reason": "timeline-style follow-up governance uses relink_as_increment",
    },
}
_PREVIEW_REQUIRED_TABLES = (
    "world_intel_events",
    "world_intel_event_sources",
    "world_intel_event_updates",
    "world_intel_duplicate_candidates",
    "world_intel_governance_suggestions",
)
_EXECUTE_REQUIRED_TABLES = (*_PREVIEW_REQUIRED_TABLES, "world_intel_manual_corrections", _GOVERNANCE_ACTION_RECEIPT_TABLE)


def build_world_intelligence_governance_action_schema() -> dict[str, Any]:
    """Return the stable no-write schema for governance action previews."""

    expected_source_version_field = {
        "field": "expected_source_version",
        "aliases": ["expected_event_version"],
        "rule": "expected_event_version may be used instead of expected_source_version for source/event version checks",
    }
    event_id_alias = {
        "field": "event_id",
        "aliases": ["source_event_id"],
        "rule": "split and reclassify accept source_event_id as an alias for event_id",
    }
    merge_like_required = [
        "action_type",
        "source_event_id",
        "target_event_id",
        "expected_source_version|expected_event_version",
        "expected_target_version",
        "reason",
        "operator_note",
    ]
    merge_like_block_reasons = [
        "source_event_id_required",
        "target_event_id_required",
        "expected_event_version_required",
        "expected_target_version_required",
        "canonical_target_redirect_requires_repreview",
        "reason_required",
        "operator_note_required",
        "source_event_not_found",
        "target_event_not_found",
        "target_event_must_differ",
    ]
    return {
        "contract_name": _GOVERNANCE_ACTION_SCHEMA_CONTRACT_NAME,
        "schema_version": _GOVERNANCE_ACTION_SCHEMA_VERSION,
        "risk_level": _GOVERNANCE_ACTION_RISK_TIER,
        "mode": "preview_only_schema",
        "write_mode": "no_write",
        "allowed_action_types": list(_SUPPORTED_ACTION_TYPES),
        "invalid_aliases": {alias: dict(details) for alias, details in _INVALID_ACTION_ALIASES.items()},
        "field_aliases": [expected_source_version_field, event_id_alias],
        "per_action_type": {
            "merge": {
                "semantic": "Merge source event into target event; source becomes merged.",
                "required_fields": merge_like_required,
                "optional_fields": ["actor", "expected_canonical_target_version"],
                "field_aliases": [expected_source_version_field],
                "common_block_reasons": merge_like_block_reasons,
                "examples": [
                    {
                        "action_type": "merge",
                        "source_event_id": "wi-source",
                        "target_event_id": "wi-target",
                        "expected_event_version": 1,
                        "expected_target_version": 1,
                        "reason": "duplicate event",
                        "operator_note": "confirmed source and target describe the same event",
                    }
                ],
            },
            "relink_as_increment": {
                "semantic": "Attach source event as an incremental follow-up or later development of target event.",
                "required_fields": merge_like_required,
                "optional_fields": ["actor", "expected_canonical_target_version"],
                "field_aliases": [expected_source_version_field],
                "common_block_reasons": merge_like_block_reasons,
                "examples": [
                    {
                        "scenario": "将某条新闻作为伊朗局势主线的增量新闻",
                        "action_type": "relink_as_increment",
                        "source_event_id": "wi-hegseth-hearing",
                        "target_event_id": "wi-iran-critical-thread",
                        "expected_event_version": 1,
                        "expected_target_version": 3,
                        "reason": "same ongoing Iran situation thread; this is a later development",
                        "operator_note": "preview-only: relink as increment under the critical Iran focus event",
                    }
                ],
            },
            "split": {
                "semantic": "Split a timeline update from an event into a new event.",
                "required_fields": [
                    "action_type",
                    "event_id|source_event_id",
                    "update_id",
                    "new_title_cn",
                    "expected_source_version|expected_event_version",
                    "reason",
                    "operator_note",
                ],
                "optional_fields": ["actor"],
                "field_aliases": [event_id_alias, expected_source_version_field],
                "common_block_reasons": [
                    "event_id_required",
                    "expected_event_version_required",
                    "reason_required",
                    "operator_note_required",
                    "new_title_cn_required",
                    "event_not_found",
                    "update_not_found",
                ],
                "examples": [
                    {
                        "action_type": "split",
                        "event_id": "wi-mixed-event",
                        "update_id": "upd-1",
                        "new_title_cn": "能源价格单独上涨",
                        "expected_event_version": 1,
                        "reason": "timeline update should become its own event",
                        "operator_note": "preview split from the selected update",
                    }
                ],
            },
            "reclassify": {
                "semantic": "Change event geography, category, or importance.",
                "required_fields": [
                    "action_type",
                    "event_id|source_event_id",
                    "expected_source_version|expected_event_version",
                    "reason",
                    "operator_note",
                    "one_of:new_geo|new_category|new_importance",
                ],
                "optional_fields": ["actor"],
                "field_aliases": [event_id_alias, expected_source_version_field],
                "common_block_reasons": [
                    "event_id_required",
                    "expected_event_version_required",
                    "reason_required",
                    "operator_note_required",
                    "classification_change_required",
                    "event_not_found",
                ],
                "examples": [
                    {
                        "action_type": "reclassify",
                        "event_id": "wi-1",
                        "expected_event_version": 1,
                        "new_geo": "US",
                        "new_category": "国际",
                        "new_importance": "critical",
                        "reason": "classification should match event scope",
                        "operator_note": "preview classification change only",
                    }
                ],
            },
        },
        "examples": [
            {
                "description": "Preview-only relink of a news item as an Iran situation increment.",
                "actions": [
                    {
                        "action_type": "relink_as_increment",
                        "source_event_id": "wi-hegseth-hearing",
                        "target_event_id": "wi-iran-critical-thread",
                        "expected_event_version": 1,
                        "expected_target_version": 3,
                        "reason": "later development of the critical Iran situation focus",
                        "operator_note": "do not execute; produce L2 governance preview only",
                    }
                ],
            }
        ],
    }


def preview_world_intelligence_governance_actions(
    db_path: str,
    *,
    actions: list[dict[str, Any]],
    actor: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Build a no-write governance preview for manual event actions."""

    normalized_actions = _normalize_actions(actions)
    if not normalized_actions:
        return {
            "status": "invalid",
            "mode": "preview",
            "reason": "actions_required",
            "action_count": 0,
            "summary": {"action_count": 0, "ready_count": 0, "invalid_count": 0, "conflict_count": 0, "db_write_count": 0},
            "items": [],
            "action_schema": build_world_intelligence_governance_action_schema(),
        }

    db_status = _get_db_status(db_path)
    if str(db_status.get("status") or "") != "ok":
        return {
            "status": str(db_status.get("status") or "unavailable"),
            "mode": "preview",
            "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
            "action_count": len(normalized_actions),
            "summary": {
                "action_count": len(normalized_actions),
                "ready_count": 0,
                "invalid_count": len(normalized_actions),
                "conflict_count": 0,
                "db_write_count": 0,
            },
            "items": [],
            "action_schema": build_world_intelligence_governance_action_schema(),
            **({"missing_tables": list(db_status.get("missing_tables") or [])} if db_status.get("missing_tables") else {}),
        }

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        items = [
            _preview_action(conn, action=action, index=index)
            for index, action in enumerate(normalized_actions)
        ]

    ready_count = sum(1 for item in items if item["status"] == "ready")
    invalid_count = sum(1 for item in items if item["status"] == "invalid")
    conflict_count = sum(1 for item in items if item["status"] == "conflict")
    return {
        "status": "ok",
        "mode": "preview",
        "write_mode": "read_only",
        "actor": str(actor or "").strip(),
        "reason": str(reason or "").strip(),
        "action_count": len(items),
        "summary": {
            "action_count": len(items),
            "ready_count": ready_count,
            "invalid_count": invalid_count,
            "conflict_count": conflict_count,
            "db_write_count": 0,
        },
        "items": items,
        "action_schema": build_world_intelligence_governance_action_schema(),
    }


def execute_approved_world_intelligence_governance_actions(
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
        return {"status": "invalid_input", "reason": "reviewed_by_required", "request_id": normalized_request_id}
    if not normalized_reason:
        return {"status": "invalid_input", "reason": "reason_required", "request_id": normalized_request_id}
    if not normalized_actions:
        return {"status": "invalid_input", "reason": "actions_required", "request_id": normalized_request_id}

    path = Path(str(db_path or "")).expanduser()
    if not path.exists():
        return _execute_unavailable(
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            reason="world_intelligence_db_not_initialized",
        )
    init_world_intelligence_tables(str(path))
    existing = _load_receipt(str(path), request_id=normalized_request_id)
    if existing is not None:
        return {**existing, "idempotent_replay": True}

    db_status = _get_db_status(str(path), required_tables=_EXECUTE_REQUIRED_TABLES)
    if str(db_status.get("status") or "") != "ok":
        return _execute_unavailable(
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            reason=str(db_status.get("reason") or "world_intelligence_schema_not_ready"),
            missing_tables=list(db_status.get("missing_tables") or []),
        )

    preview = preview_world_intelligence_governance_actions(
        str(path),
        actions=normalized_actions,
        actor=normalized_reviewed_by,
        reason=normalized_reason,
    )
    if str(preview.get("status") or "") != "ok":
        return _execute_unavailable(
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            reason=str(preview.get("reason") or "preview_unavailable"),
            missing_tables=list(preview.get("missing_tables") or []),
        )

    created_at = format_dt()
    receipt_id = stable_source_item_id(
        "world-intel-governance-receipt",
        normalized_request_id,
        normalized_reviewed_by,
        created_at,
    )
    pending_payload = _receipt_payload(
        status="pending",
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        created_at=created_at,
        receipt_id=receipt_id,
        action_count=len(normalized_actions),
        success_count=0,
        failed_count=0,
        action_results=[],
        affected_event_ids=[],
    )
    inserted_existing = _insert_receipt(
        str(path),
        receipt_id=receipt_id,
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        status="pending",
        success_count=0,
        failed_count=0,
        created_at=created_at,
        payload=pending_payload,
    )
    if inserted_existing is not None:
        return {**inserted_existing, "idempotent_replay": True}

    action_results: list[dict[str, Any]] = []
    affected_event_ids: list[str] = []
    in_request_mutated_event_ids: set[str] = set()
    success_count = 0
    failed_count = 0
    preview_items = list(preview.get("items") or [])
    for index, preview_item in enumerate(preview_items):
        action = normalized_actions[index]
        if str(preview_item.get("status") or "") != "ready":
            failed_count += 1
            result = {
                "index": index,
                "action_id": _action_execution_id(
                    request_id=normalized_request_id,
                    index=index,
                    action_type=str(action.get("action_type") or ""),
                ),
                "action_type": str(action.get("action_type") or ""),
                "risk_tier": _GOVERNANCE_ACTION_RISK_TIER,
                "status": "failed",
                "reason": str(preview_item.get("reason") or "preview_blocked"),
                "before": _before_summary(preview_item),
                "after": {},
            }
            for key in (
                "current_source_version",
                "current_target_version",
                "current_canonical_target_version",
                "canonical_target_event_id",
                "retry_action",
                "retry_recommendation",
            ):
                if key in preview_item:
                    result[key] = preview_item[key]
            action_results.append(result)
            affected_event_ids.extend(_affected_ids_from_result(result))
            continue
        execution_action, version_refresh = _refresh_action_for_in_request_version_drift(
            str(path),
            action=action,
            mutated_event_ids=in_request_mutated_event_ids,
        )
        result = _execute_ready_action(
            str(path),
            action=execution_action,
            preview_item=dict(preview_item),
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            top_reason=normalized_reason,
            index=index,
        )
        if version_refresh:
            result.update(version_refresh)
        if result["status"] == "applied":
            success_count += 1
            in_request_mutated_event_ids.update(_affected_ids_from_result(result))
        else:
            failed_count += 1
        action_results.append(result)
        affected_event_ids.extend(_affected_ids_from_result(result))

    status = "ok" if failed_count == 0 else "partial"
    affected_event_ids = _dedupe_non_empty(affected_event_ids)
    version_conflict_count = sum(1 for item in action_results if _is_version_conflict_result(item))
    retryable_conflict_count = sum(1 for item in action_results if _is_version_conflict_result(item) and item.get("retry_action"))
    payload = _receipt_payload(
        status=status,
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        created_at=created_at,
        receipt_id=receipt_id,
        action_count=len(normalized_actions),
        success_count=success_count,
        failed_count=failed_count,
        version_conflict_count=version_conflict_count,
        retryable_conflict_count=retryable_conflict_count,
        action_results=action_results,
        affected_event_ids=affected_event_ids,
    )
    _update_receipt_final(
        str(path),
        request_id=normalized_request_id,
        status=status,
        success_count=success_count,
        failed_count=failed_count,
        payload=payload,
    )
    return payload


def inspect_world_intelligence_governance_action_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    db_status = _get_db_status(db_path, required_tables=(_GOVERNANCE_ACTION_RECEIPT_TABLE,))
    if str(db_status.get("status") or "") != "ok":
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
    if normalized_request_id:
        receipt = _load_receipt(db_path, request_id=normalized_request_id)
        return {"status": "ok", "count": 0 if receipt is None else 1, "items": [] if receipt is None else [receipt]}

    normalized_limit = max(int(limit or 10), 1)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT payload_json
            FROM world_intel_governance_action_receipts
            ORDER BY created_at DESC, receipt_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    items = [_deserialize_receipt_payload(str(row[0] or "")) for row in rows]
    return {"status": "ok", "count": len(items), "items": items}


def _execute_ready_action(
    db_path: str,
    *,
    action: dict[str, Any],
    preview_item: dict[str, Any],
    request_id: str,
    reviewed_by: str,
    top_reason: str,
    index: int,
) -> dict[str, Any]:
    action_type = str(action.get("action_type") or "").strip()
    action_id = _action_execution_id(
        request_id=request_id,
        index=index,
        action_type=action_type,
    )
    idempotency_key = action_id
    result = apply_world_intel_governance_action(
        db_path,
        action_type=action_type,
        source_event_id=_source_event_id(action, action_type=action_type),
        target_event_id=str(action.get("target_event_id") or "").strip(),
        expected_source_version=_expected_source_version(action),
        expected_target_version=_expected_optional_int(action.get("expected_target_version")),
        expected_canonical_target_version=_expected_optional_int(action.get("expected_canonical_target_version")),
        actor=reviewed_by,
        idempotency_key=idempotency_key,
        reason=str(action.get("reason") or top_reason or "").strip(),
        operator_note=str(action.get("operator_note") or "").strip(),
        candidate_snapshot=_candidate_snapshot(preview_item),
        new_geo=str(action.get("new_geo") or "").strip() or None,
        new_category=str(action.get("new_category") or "").strip() or None,
        new_importance=str(action.get("new_importance") or "").strip() or None,
        new_title_cn=str(action.get("new_title_cn") or "").strip(),
        new_summary_cn=str(action.get("new_summary_cn") or "").strip(),
        update_id=str(action.get("update_id") or "").strip(),
    )
    before = _before_summary(preview_item)
    after = _after_summary(db_path, result=result, action=action, action_type=action_type)
    if str(result.get("status") or "") == "ok":
        return {
            "index": index,
            "action_id": action_id,
            "action_type": action_type,
            "risk_tier": _GOVERNANCE_ACTION_RISK_TIER,
            "status": "applied",
            "result": dict(result),
            "resolved_duplicate_candidate_count": int(result.get("resolved_duplicate_candidate_count") or 0),
            "resolved_duplicate_candidate_ids": list(result.get("resolved_duplicate_candidate_ids") or []),
            "affected_event_ids": _dedupe_non_empty(
                [
                    str(result.get("source_event_id") or ""),
                    str(result.get("target_event_id") or ""),
                    str(result.get("new_event_id") or ""),
                    _source_event_id(action, action_type=action_type),
                    str(action.get("target_event_id") or ""),
                ]
            ),
            "before": before,
            "after": after,
        }
    conflict_details = (
        _execution_version_conflict_details(db_path, action=action, action_type=action_type)
        if _is_apply_version_conflict(result)
        else {}
    )
    return {
        "index": index,
        "action_id": action_id,
        "action_type": action_type,
        "risk_tier": _GOVERNANCE_ACTION_RISK_TIER,
        "status": "failed",
        "reason": str(result.get("reason") or "mutation_failed"),
        "result": dict(result),
        **conflict_details,
        "affected_event_ids": _dedupe_non_empty([_source_event_id(action, action_type=action_type), str(action.get("target_event_id") or "")]),
        "before": before,
        "after": after,
    }


def _action_execution_id(
    *,
    request_id: str,
    index: int,
    action_type: str,
) -> str:
    return stable_source_item_id(
        "world-intel-governance-action",
        request_id,
        str(index),
        action_type,
    )


def _refresh_action_for_in_request_version_drift(
    db_path: str,
    *,
    action: dict[str, Any],
    mutated_event_ids: set[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    action_type = str(action.get("action_type") or "").strip()
    if action_type not in {"merge", "relink_as_increment"} or not mutated_event_ids:
        return action, {}
    source_event_id = _source_event_id(action, action_type=action_type)
    target_event_id = str(action.get("target_event_id") or "").strip()
    if not target_event_id or source_event_id in mutated_event_ids:
        return action, {}
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        target_resolution = _resolve_preview_canonical_target(
            conn,
            event_id=target_event_id,
            allow_inactive_terminal=action_type == "relink_as_increment",
        )
        if str(target_resolution.get("status") or "") != "ok":
            return action, {}
        canonical_target_id = str(target_resolution.get("canonical_event_id") or target_event_id)
        if target_event_id not in mutated_event_ids and canonical_target_id not in mutated_event_ids:
            return action, {}
        source = _load_event(conn, event_id=source_event_id)
        if source is None or str(source.get("governance_state") or "") == "merged":
            return action, {}
        original_target = _load_event(conn, event_id=target_event_id)
        canonical_target = _load_event(conn, event_id=canonical_target_id)
    if canonical_target is None:
        return action, {}

    refreshed = dict(action)
    metadata: dict[str, Any] = {
        "version_refreshed": True,
        "refresh_reason": "in_request_prior_action_target_version_drift",
        "target_event_id": target_event_id,
        "canonical_target_event_id": canonical_target_id,
    }
    changed = False
    expected_target_version = _expected_optional_int(action.get("expected_target_version"))
    current_target_version = int((original_target or {}).get("event_version") or 0)
    if original_target is not None and expected_target_version is not None and current_target_version != expected_target_version:
        refreshed["expected_target_version"] = current_target_version
        metadata["old_expected_version"] = expected_target_version
        metadata["new_expected_version"] = current_target_version
        metadata["old_expected_target_version"] = expected_target_version
        metadata["new_expected_target_version"] = current_target_version
        changed = True

    redirected = canonical_target_id != target_event_id
    expected_canonical_version = _expected_optional_int(action.get("expected_canonical_target_version"))
    current_canonical_version = int(canonical_target.get("event_version") or 0)
    if redirected and expected_canonical_version is not None and current_canonical_version != expected_canonical_version:
        refreshed["expected_canonical_target_version"] = current_canonical_version
        metadata["old_expected_canonical_target_version"] = expected_canonical_version
        metadata["new_expected_canonical_target_version"] = current_canonical_version
        changed = True

    return (refreshed, metadata) if changed else (action, {})


def _is_apply_version_conflict(result: dict[str, Any]) -> bool:
    if str(result.get("status") or "") != "conflict":
        return False
    reason = str(result.get("reason") or "")
    detail = str(result.get("detail") or "")
    return "version_mismatch" in reason or "version_mismatch" in detail


def _is_version_conflict_result(result: dict[str, Any]) -> bool:
    reason = str(result.get("reason") or "")
    nested = dict(result.get("result") or {})
    detail = str(nested.get("detail") or "")
    if "version_mismatch" in reason and result.get("retry_action"):
        return True
    return (
        str(nested.get("status") or "") == "conflict"
        and ("version_mismatch" in reason or "version_mismatch" in detail)
    )


def _execution_version_conflict_details(
    db_path: str,
    *,
    action: dict[str, Any],
    action_type: str,
) -> dict[str, Any]:
    source_event_id = _source_event_id(action, action_type=action_type)
    target_event_id = str(action.get("target_event_id") or "").strip()
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source = _load_event(conn, event_id=source_event_id)
        target = _load_event(conn, event_id=target_event_id) if target_event_id else None
        target_resolution: dict[str, Any] = {}
        canonical_target = target
        if action_type in {"merge", "relink_as_increment"} and target_event_id:
            target_resolution = _resolve_preview_canonical_target(
                conn,
                event_id=target_event_id,
                allow_inactive_terminal=action_type == "relink_as_increment",
            )
            canonical_id = str(target_resolution.get("canonical_event_id") or target_event_id)
            canonical_target = _load_event(conn, event_id=canonical_id) if canonical_id else target
    if source is None:
        return {"retry_recommendation": "source_event_missing_or_changed"}
    return _retry_payload_for_current_versions(
        action=action,
        source=source,
        target=target,
        canonical_target=canonical_target,
        target_resolution=target_resolution,
    )


def _before_summary(preview_item: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_event": dict(preview_item.get("source_event") or {}),
        "target_event": dict(preview_item.get("target_event") or {}),
        "expected_impact": dict(preview_item.get("expected_impact") or {}),
    }


def _after_summary(db_path: str, *, result: dict[str, Any], action: dict[str, Any], action_type: str) -> dict[str, Any]:
    event_ids = _dedupe_non_empty(
        [
            _source_event_id(action, action_type=action_type),
            str(action.get("target_event_id") or ""),
            str(result.get("new_event_id") or ""),
            str(result.get("target_event_id") or ""),
        ]
    )
    if not event_ids:
        return {"events": []}
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        events = [_event_summary(_load_event(conn, event_id=event_id)) for event_id in event_ids]
    return {"events": [event for event in events if event]}


def _candidate_snapshot(preview_item: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_event": dict(preview_item.get("source_event") or {}),
        "target_event": dict(preview_item.get("target_event") or {}),
        "evidence": dict(preview_item.get("evidence") or {}),
        "version_check": dict(preview_item.get("version_check") or {}),
        "expected_impact": dict(preview_item.get("expected_impact") or {}),
    }


def _receipt_payload(
    *,
    status: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    created_at: str,
    receipt_id: str,
    action_count: int,
    success_count: int,
    failed_count: int,
    action_results: list[dict[str, Any]],
    affected_event_ids: list[str],
    version_conflict_count: int = 0,
    retryable_conflict_count: int = 0,
) -> dict[str, Any]:
    summary = {
        "action_count": action_count,
        "success_count": success_count,
        "failed_count": failed_count,
    }
    if version_conflict_count or retryable_conflict_count:
        summary["version_conflict_count"] = version_conflict_count
        summary["retryable_conflict_count"] = retryable_conflict_count
    return {
        "status": status,
        "mode": "execute",
        "risk_tier": _GOVERNANCE_ACTION_RISK_TIER,
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "reason": reason,
        "created_at": created_at,
        "summary": summary,
        "receipt": {
            "receipt_id": receipt_id,
            "request_id": request_id,
            "risk_tier": _GOVERNANCE_ACTION_RISK_TIER,
            "reviewed_by": reviewed_by,
            "reason": reason,
            "status": status,
            "created_at": created_at,
        },
        "action_results": action_results,
        "affected_event_ids": affected_event_ids,
        "items": action_results,
    }


def _insert_receipt(
    db_path: str,
    *,
    receipt_id: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    status: str,
    success_count: int,
    failed_count: int,
    created_at: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    try:
        with connect_world_intelligence_db(db_path) as conn:
            conn.execute(
                """
                INSERT INTO world_intel_governance_action_receipts (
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
                    created_at,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                ),
            )
            conn.commit()
    except sqlite3.IntegrityError:
        existing = _load_receipt(db_path, request_id=request_id)
        if existing is not None:
            return existing
        raise
    return None


def _update_receipt_final(
    db_path: str,
    *,
    request_id: str,
    status: str,
    success_count: int,
    failed_count: int,
    payload: dict[str, Any],
) -> None:
    with connect_world_intelligence_db(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE world_intel_governance_action_receipts
            SET status = ?, success_count = ?, failed_count = ?, payload_json = ?
            WHERE request_id = ?
            """,
            (
                status,
                success_count,
                failed_count,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                request_id,
            ),
        )
        conn.commit()
    if cursor.rowcount != 1:
        raise RuntimeError("governance_receipt_missing_after_pending_insert")


def _load_receipt(db_path: str, *, request_id: str) -> dict[str, Any] | None:
    db_status = _get_db_status(db_path, required_tables=(_GOVERNANCE_ACTION_RECEIPT_TABLE,))
    if str(db_status.get("status") or "") != "ok":
        return None
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT payload_json
            FROM world_intel_governance_action_receipts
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
    return dict(loaded) if isinstance(loaded, dict) else {}


def _execute_unavailable(
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    missing_tables: list[str] | None = None,
) -> dict[str, Any]:
    payload = {
        "status": "unavailable",
        "mode": "execute",
        "reason": reason,
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "summary": {"action_count": 0, "success_count": 0, "failed_count": 0},
        "receipt": {"request_id": request_id, "reviewed_by": reviewed_by},
        "action_results": [],
        "affected_event_ids": [],
        "items": [],
    }
    if missing_tables:
        payload["missing_tables"] = missing_tables
    return payload


def _affected_ids_from_result(result: dict[str, Any]) -> list[str]:
    return [
        str(event_id or "").strip()
        for event_id in list(result.get("affected_event_ids") or [])
        if str(event_id or "").strip()
    ]


def _dedupe_non_empty(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        ordered.append(normalized)
    return ordered


def _normalize_actions(actions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for action in list(actions or []):
        if isinstance(action, dict):
            normalized.append({str(key): value for key, value in dict(action).items()})
    return normalized


def _get_db_status(
    db_path: str,
    *,
    required_tables: tuple[str, ...] = _PREVIEW_REQUIRED_TABLES,
) -> dict[str, Any]:
    path = Path(str(db_path or "")).expanduser()
    if not path.exists():
        return {"status": "unavailable", "reason": "db_not_found"}
    try:
        with connect_world_intelligence_db(str(path), read_only=True) as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
    except sqlite3.OperationalError as exc:
        return {"status": "unavailable", "reason": str(exc)}
    tables = {str(row[0] or "") for row in rows}
    missing = [name for name in required_tables if name not in tables]
    if missing:
        return {"status": "unavailable", "reason": "missing_required_tables", "missing_tables": missing}
    return {"status": "ok"}


def _preview_action(conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    action_type = str(action.get("action_type") or "").strip()
    if action_type not in _SUPPORTED_ACTIONS:
        return _invalid_item(index=index, action_type=action_type, reason="unsupported_action_type")
    common_invalid = _validate_common_action(action, action_type=action_type)
    if common_invalid:
        return _invalid_item(index=index, action_type=action_type, reason=common_invalid)
    if action_type in {"merge", "relink_as_increment"}:
        return _preview_merge_like(conn, action=action, index=index, action_type=action_type)
    if action_type == "split":
        return _preview_split(conn, action=action, index=index)
    return _preview_reclassify(conn, action=action, index=index)


def _validate_common_action(action: dict[str, Any], *, action_type: str) -> str:
    if _source_event_id(action, action_type=action_type) == "":
        return "event_id_required" if action_type in {"split", "reclassify"} else "source_event_id_required"
    if _expected_source_version(action) is None:
        return "expected_event_version_required"
    if action_type in {"merge", "relink_as_increment"} and _expected_optional_int(action.get("expected_target_version")) is None:
        return "expected_target_version_required"
    if not str(action.get("reason") or "").strip():
        return "reason_required"
    if not str(action.get("operator_note") or "").strip():
        return "operator_note_required"
    return ""


def _preview_merge_like(conn, *, action: dict[str, Any], index: int, action_type: str) -> dict[str, Any]:
    source_event_id = str(action.get("source_event_id") or "").strip()
    target_event_id = str(action.get("target_event_id") or "").strip()
    if not target_event_id:
        return _invalid_item(index=index, action_type=action_type, reason="target_event_id_required")
    if source_event_id == target_event_id:
        return _invalid_item(index=index, action_type=action_type, reason="target_event_must_differ")
    source = _load_event(conn, event_id=source_event_id)
    if source is None:
        return _invalid_item(index=index, action_type=action_type, reason="source_event_not_found")
    target = _load_event(conn, event_id=target_event_id)
    if target is None:
        return _invalid_item(index=index, action_type=action_type, reason="target_event_not_found")
    target_resolution = _resolve_preview_canonical_target(
        conn,
        event_id=target_event_id,
        allow_inactive_terminal=action_type == "relink_as_increment",
    )
    if str(target_resolution.get("status") or "") != "ok":
        item = _conflict_item(
            index=index,
            action_type=action_type,
            reason=str(target_resolution.get("reason") or "target_resolution_failed"),
            source=source,
            target=target,
            action=action,
        )
        item["target_resolution"] = target_resolution
        return item
    canonical_target_id = str(target_resolution.get("canonical_event_id") or target_event_id)
    canonical_target = target if canonical_target_id == target_event_id else _load_event(conn, event_id=canonical_target_id)
    if canonical_target is None:
        return _invalid_item(index=index, action_type=action_type, reason="target_event_not_found")
    redirected = bool(target_resolution.get("redirected"))
    if redirected and _expected_optional_int(action.get("expected_canonical_target_version")) is None:
        item = _conflict_item(
            index=index,
            action_type=action_type,
            reason="canonical_target_redirect_requires_repreview",
            source=source,
            target=target,
            action=action,
        )
        item["target_resolution"] = target_resolution
        item.update(
            _retry_payload_for_current_versions(
                action=action,
                source=source,
                target=target,
                canonical_target=canonical_target,
                target_resolution=target_resolution,
            )
        )
        item["expected_impact"] = _merge_like_impact(
            action_type,
            source_event_id=source_event_id,
            target_event_id=canonical_target_id,
        )
        return item
    conflict = _version_conflict(action, source=source, target=target)
    if conflict:
        return _conflict_item(
            index=index,
            action_type=action_type,
            reason=conflict,
            source=source,
            target=target,
            action=action,
        )
    canonical_conflict = _canonical_target_version_conflict(action, target=canonical_target) if redirected else ""
    if canonical_conflict:
        item = _conflict_item(
            index=index,
            action_type=action_type,
            reason=canonical_conflict,
            source=source,
            target=canonical_target,
            action=action,
        )
        item["target_resolution"] = target_resolution
        item.update(
            _retry_payload_for_current_versions(
                action=action,
                source=source,
                target=target,
                canonical_target=canonical_target,
                target_resolution=target_resolution,
            )
        )
        return item
    item = _ready_item(
        conn,
        index=index,
        action_type=action_type,
        action=action,
        source=source,
        target=canonical_target,
        expected_impact=_merge_like_impact(action_type, source_event_id=source_event_id, target_event_id=canonical_target_id),
    )
    if redirected or bool(target_resolution.get("inactive_terminal_allowed")):
        item["target_resolution"] = target_resolution
    return item


def _preview_split(conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    event_id = _source_event_id(action, action_type="split")
    if not str(action.get("new_title_cn") or "").strip():
        return _invalid_item(index=index, action_type="split", reason="new_title_cn_required")
    source = _load_event(conn, event_id=event_id)
    if source is None:
        return _invalid_item(index=index, action_type="split", reason="event_not_found")
    update_id = str(action.get("update_id") or "").strip()
    if update_id and _load_update(conn, event_id=event_id, update_id=update_id) is None:
        return _invalid_item(index=index, action_type="split", reason="update_not_found")
    conflict = _version_conflict(action, source=source, target=None)
    if conflict:
        return _conflict_item(index=index, action_type="split", reason=conflict, source=source, target=None, action=action)
    return _ready_item(
        conn,
        index=index,
        action_type="split",
        action=action,
        source=source,
        target=None,
        expected_impact={
            "new_event_count": 1,
            "new_event_from_event_id": event_id,
            "created_event_title": str(action.get("new_title_cn") or "").strip(),
            "updated_event_ids": [event_id],
        },
    )


def _preview_reclassify(conn, *, action: dict[str, Any], index: int) -> dict[str, Any]:
    event_id = _source_event_id(action, action_type="reclassify")
    changes = {
        key: str(action.get(key) or "").strip()
        for key in ("new_geo", "new_category", "new_importance")
        if str(action.get(key) or "").strip()
    }
    if not changes:
        return _invalid_item(index=index, action_type="reclassify", reason="classification_change_required")
    source = _load_event(conn, event_id=event_id)
    if source is None:
        return _invalid_item(index=index, action_type="reclassify", reason="event_not_found")
    conflict = _version_conflict(action, source=source, target=None)
    if conflict:
        return _conflict_item(
            index=index,
            action_type="reclassify",
            reason=conflict,
            source=source,
            target=None,
            action=action,
        )
    expected_changes = {
        "geo": {"old": str(source.get("primary_geo") or ""), "new": changes["new_geo"]}
        if "new_geo" in changes
        else None,
        "category": {"old": str(source.get("main_category") or ""), "new": changes["new_category"]}
        if "new_category" in changes
        else None,
        "importance": {"old": str(source.get("importance_judgement") or ""), "new": changes["new_importance"]}
        if "new_importance" in changes
        else None,
    }
    return _ready_item(
        conn,
        index=index,
        action_type="reclassify",
        action=action,
        source=source,
        target=None,
        expected_impact={
            "reclassified_event_ids": [event_id],
            "classification_changes": {
                key: value for key, value in expected_changes.items() if value is not None
            },
            "updated_event_ids": [event_id],
        },
    )


def _ready_item(
    conn,
    *,
    index: int,
    action_type: str,
    action: dict[str, Any],
    source: dict[str, Any],
    target: dict[str, Any] | None,
    expected_impact: dict[str, Any],
) -> dict[str, Any]:
    return {
        "index": index,
        "action_type": action_type,
        "status": "ready",
        "validation": {"ok": True, "reason": ""},
        "reason": str(action.get("reason") or "").strip(),
        "operator_note": str(action.get("operator_note") or "").strip(),
        "source_event": _event_summary(source),
        "target_event": _event_summary(target) if target is not None else {},
        "evidence": _evidence_for_events(conn, _event_ids_for_evidence(source, target)),
        "version_check": _version_check_payload(action, source=source, target=target),
        "expected_impact": expected_impact,
    }


def _conflict_item(
    *,
    index: int,
    action_type: str,
    reason: str,
    source: dict[str, Any],
    target: dict[str, Any] | None,
    action: dict[str, Any],
) -> dict[str, Any]:
    item = {
        "index": index,
        "action_type": action_type,
        "status": "conflict",
        "validation": {"ok": False, "reason": reason},
        "reason": reason,
        "source_event": _event_summary(source),
        "target_event": _event_summary(target) if target is not None else {},
        "version_check": _version_check_payload(action, source=source, target=target),
        "expected_impact": {},
    }
    item.update(
        _retry_payload_for_current_versions(
            action=action,
            source=source,
            target=target,
            canonical_target=target,
            target_resolution={},
        )
    )
    return item


def _retry_payload_for_current_versions(
    *,
    action: dict[str, Any],
    source: dict[str, Any],
    target: dict[str, Any] | None,
    canonical_target: dict[str, Any] | None,
    target_resolution: dict[str, Any],
) -> dict[str, Any]:
    retry_action = dict(action)
    current_source_version = int(source.get("event_version") or 0)
    retry_action["expected_event_version"] = current_source_version
    retry_action["expected_source_version"] = current_source_version
    payload: dict[str, Any] = {
        "current_source_version": current_source_version,
        "retry_action": retry_action,
        "retry_recommendation": "refresh_versions_and_repreview_before_execute",
    }
    if target is not None:
        current_target_version = int(target.get("event_version") or 0)
        payload["current_target_version"] = current_target_version
        retry_action["expected_target_version"] = current_target_version
    if canonical_target is not None:
        current_canonical_version = int(canonical_target.get("event_version") or 0)
        payload["current_canonical_target_version"] = current_canonical_version
        if bool(target_resolution.get("redirected")):
            retry_action["expected_canonical_target_version"] = current_canonical_version
            retry_action["target_event_id"] = str(target_resolution.get("path", [""])[0] or retry_action.get("target_event_id") or "")
            payload["canonical_target_event_id"] = str(canonical_target.get("event_id") or "")
    return payload


def _invalid_item(*, index: int, action_type: str, reason: str) -> dict[str, Any]:
    item = {
        "index": index,
        "action_type": action_type,
        "status": "invalid",
        "validation": {"ok": False, "reason": reason},
        "reason": reason,
        "source_event": {},
        "target_event": {},
        "evidence": {},
        "version_check": {},
        "expected_impact": {},
    }
    if reason == "unsupported_action_type":
        item["action_schema"] = _governance_action_schema_summary()
        alias_hint = _invalid_alias_hint(action_type)
        if alias_hint:
            item["unsupported_action_hint"] = alias_hint
    return item


def _governance_action_schema_summary() -> dict[str, Any]:
    schema = build_world_intelligence_governance_action_schema()
    return {
        "contract_name": schema["contract_name"],
        "schema_version": schema["schema_version"],
        "allowed_action_types": list(schema["allowed_action_types"]),
        "invalid_aliases": dict(schema["invalid_aliases"]),
    }


def _invalid_alias_hint(action_type: str) -> dict[str, Any]:
    normalized = str(action_type or "").strip()
    details = _INVALID_ACTION_ALIASES.get(normalized)
    if details is None:
        return {}
    return {"invalid_alias": normalized, **dict(details)}


def _load_event(conn, *, event_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT event_id, title_cn, title_original, summary_cn, main_category,
               topic_tags_json, importance_judgement, source_count,
               first_seen_at, last_seen_at, active_in_window, read_state,
               attention_state, primary_geo, event_version, merged_into_event_id,
               governance_state
        FROM world_intel_events
        WHERE event_id = ?
        LIMIT 1
        """,
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "event_id": str(row[0] or ""),
        "title_cn": str(row[1] or ""),
        "title_original": str(row[2] or ""),
        "summary_cn": str(row[3] or ""),
        "main_category": str(row[4] or ""),
        "topic_tags": _loads_list(row[5]),
        "importance_judgement": str(row[6] or ""),
        "source_count": int(row[7] or 0),
        "first_seen_at": str(row[8] or ""),
        "last_seen_at": str(row[9] or ""),
        "active_in_window": int(row[10] or 0),
        "read_state": str(row[11] or ""),
        "attention_state": str(row[12] or ""),
        "primary_geo": str(row[13] or ""),
        "event_version": int(row[14] or 0),
        "merged_into_event_id": str(row[15] or ""),
        "governance_state": str(row[16] or ""),
    }


def _load_update(conn, *, event_id: str, update_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT update_id, title_cn, summary_cn, created_at
        FROM world_intel_event_updates
        WHERE event_id = ? AND update_id = ?
        LIMIT 1
        """,
        (event_id, update_id),
    ).fetchone()
    if row is None:
        return None
    return {
        "update_id": str(row[0] or ""),
        "title_cn": str(row[1] or ""),
        "summary_cn": str(row[2] or ""),
        "created_at": str(row[3] or ""),
    }


def _event_summary(event: dict[str, Any] | None) -> dict[str, Any]:
    if not event:
        return {}
    return {
        "event_id": str(event.get("event_id") or ""),
        "title": str(event.get("title_cn") or ""),
        "summary": str(event.get("summary_cn") or ""),
        "category": str(event.get("main_category") or ""),
        "importance": str(event.get("importance_judgement") or ""),
        "source_count": int(event.get("source_count") or 0),
        "primary_geo": str(event.get("primary_geo") or ""),
        "event_version": int(event.get("event_version") or 0),
        "governance_state": str(event.get("governance_state") or ""),
        "frontdoor_state": {
            "read_state": str(event.get("read_state") or ""),
            "attention_state": str(event.get("attention_state") or ""),
        },
        "merged_into_event_id": str(event.get("merged_into_event_id") or ""),
    }


def _evidence_for_events(conn, event_ids: list[str]) -> dict[str, Any]:
    duplicate_candidates = _load_duplicate_candidates(conn, event_ids=event_ids)
    suggestion_subject_ids = [
        *event_ids,
        *[str(item.get("candidate_id") or "") for item in duplicate_candidates],
    ]
    return {
        "sources": _load_sources(conn, event_ids=event_ids),
        "timeline_updates": _load_timeline_updates(conn, event_ids=event_ids),
        "duplicate_candidates": duplicate_candidates,
        "governance_suggestions": _load_governance_suggestions(conn, subject_ids=suggestion_subject_ids),
    }


def _load_sources(conn, *, event_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    if not event_ids:
        return []
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, publisher, url, source_type, published_at, title_original
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        ORDER BY published_at DESC, url ASC
        LIMIT ?
        """,
        (*event_ids, int(limit)),
    ).fetchall()
    return [
        {
            "event_id": str(row[0] or ""),
            "publisher": str(row[1] or ""),
            "url": str(row[2] or ""),
            "source_type": str(row[3] or ""),
            "published_at": str(row[4] or ""),
            "title_original": str(row[5] or ""),
        }
        for row in rows
    ]


def _load_timeline_updates(conn, *, event_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    if not event_ids:
        return []
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT update_id, event_id, update_kind, title_cn, summary_cn, created_at
        FROM world_intel_event_updates
        WHERE event_id IN ({placeholders})
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (*event_ids, int(limit)),
    ).fetchall()
    return [
        {
            "update_id": str(row[0] or ""),
            "event_id": str(row[1] or ""),
            "update_kind": str(row[2] or ""),
            "title_cn": str(row[3] or ""),
            "summary_cn": str(row[4] or ""),
            "created_at": str(row[5] or ""),
        }
        for row in rows
    ]


def _load_duplicate_candidates(conn, *, event_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    if not event_ids:
        return []
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT candidate_id, source_event_id, target_event_id, score, reason_json, status, updated_at
        FROM world_intel_duplicate_candidates
        WHERE source_event_id IN ({placeholders}) OR target_event_id IN ({placeholders})
        ORDER BY score DESC, updated_at DESC
        LIMIT ?
        """,
        (*event_ids, *event_ids, int(limit)),
    ).fetchall()
    return [
        {
            "candidate_id": str(row[0] or ""),
            "source_event_id": str(row[1] or ""),
            "target_event_id": str(row[2] or ""),
            "score": float(row[3] or 0),
            "reason": _loads_json(row[4]),
            "status": str(row[5] or ""),
            "updated_at": str(row[6] or ""),
        }
        for row in rows
    ]


def _load_governance_suggestions(conn, *, subject_ids: list[str], limit: int = 12) -> list[dict[str, Any]]:
    normalized_subject_ids = [subject_id for subject_id in subject_ids if subject_id]
    if not normalized_subject_ids:
        return []
    placeholders = ",".join("?" for _ in normalized_subject_ids)
    rows = conn.execute(
        f"""
        SELECT suggestion_id, subject_type, subject_id, recommended_action, reason,
               source_refs_json, status, generator, updated_at
        FROM world_intel_governance_suggestions
        WHERE subject_id IN ({placeholders})
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (*normalized_subject_ids, int(limit)),
    ).fetchall()
    return [
        {
            "suggestion_id": str(row[0] or ""),
            "subject_type": str(row[1] or ""),
            "subject_id": str(row[2] or ""),
            "recommended_action": str(row[3] or ""),
            "reason": str(row[4] or ""),
            "source_refs": _loads_list(row[5]),
            "status": str(row[6] or ""),
            "generator": str(row[7] or ""),
            "updated_at": str(row[8] or ""),
        }
        for row in rows
    ]


def _version_conflict(
    action: dict[str, Any],
    *,
    source: dict[str, Any],
    target: dict[str, Any] | None,
) -> str:
    expected_source_version = _expected_source_version(action)
    if expected_source_version is not None and int(source.get("event_version") or 0) != expected_source_version:
        return "source_event_version_mismatch"
    expected_target_version = _expected_optional_int(action.get("expected_target_version"))
    if target is not None and expected_target_version is not None:
        if int(target.get("event_version") or 0) != expected_target_version:
            return "target_event_version_mismatch"
    return ""


def _canonical_target_version_conflict(action: dict[str, Any], *, target: dict[str, Any]) -> str:
    expected = _expected_optional_int(action.get("expected_canonical_target_version"))
    if expected is None:
        return ""
    if int(target.get("event_version") or 0) != expected:
        return "canonical_target_event_version_mismatch"
    return ""


def _resolve_preview_canonical_target(
    conn,
    *,
    event_id: str,
    max_hops: int = 8,
    allow_inactive_terminal: bool = False,
) -> dict[str, Any]:
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return {"status": "invalid", "reason": "target_event_id_required", "path": []}
    path: list[str] = []
    seen: set[str] = set()
    current_event_id = normalized_event_id
    for _hop in range(max(int(max_hops or 0), 1)):
        if current_event_id in seen:
            return {"status": "cycle", "reason": "canonical_target_cycle", "path": [*path, current_event_id]}
        seen.add(current_event_id)
        path.append(current_event_id)
        event = _load_event(conn, event_id=current_event_id)
        if event is None:
            return {"status": "not_found", "reason": "target_event_not_found", "path": path}
        merged_into_event_id = str(event.get("merged_into_event_id") or "").strip()
        governance_state = str(event.get("governance_state") or "").strip()
        if governance_state == "merged" and merged_into_event_id:
            current_event_id = merged_into_event_id
            continue
        if int(event.get("active_in_window") or 0) == 1:
            return {
                "status": "ok",
                "canonical_event_id": current_event_id,
                "canonical_version": int(event.get("event_version") or 0),
                "path": path,
                "redirected": current_event_id != normalized_event_id,
            }
        if merged_into_event_id:
            current_event_id = merged_into_event_id
            continue
        if allow_inactive_terminal:
            return {
                "status": "ok",
                "canonical_event_id": current_event_id,
                "canonical_version": int(event.get("event_version") or 0),
                "path": path,
                "redirected": current_event_id != normalized_event_id,
                "inactive_terminal_allowed": True,
                "reason": "inactive_terminal_allows_increment_relink",
            }
        return {
            "status": "inactive_terminal",
            "reason": "canonical_target_inactive_terminal",
            "canonical_event_id": current_event_id,
            "canonical_version": int(event.get("event_version") or 0),
            "path": path,
        }
    return {"status": "max_hops_exceeded", "reason": "canonical_target_max_hops_exceeded", "path": path}


def _version_check_payload(
    action: dict[str, Any],
    *,
    source: dict[str, Any],
    target: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "source": {
            "event_id": str(source.get("event_id") or ""),
            "expected_event_version": _expected_source_version(action),
            "actual_event_version": int(source.get("event_version") or 0),
        },
        "target": (
            {
                "event_id": str(target.get("event_id") or ""),
                "expected_event_version": _expected_optional_int(action.get("expected_target_version")),
                "actual_event_version": int(target.get("event_version") or 0),
                "expected_canonical_target_version": _expected_optional_int(
                    action.get("expected_canonical_target_version")
                ),
            }
            if target is not None
            else {}
        ),
    }


def _merge_like_impact(action_type: str, *, source_event_id: str, target_event_id: str) -> dict[str, Any]:
    if action_type == "merge":
        return {
            "merged_event_ids": [source_event_id],
            "updated_event_ids": [target_event_id],
            "canonical_event_id": target_event_id,
        }
    return {
        "relinked_event_ids": [source_event_id],
        "increment_update_target_event_ids": [target_event_id],
        "updated_event_ids": [target_event_id, source_event_id],
    }


def _event_ids_for_evidence(source: dict[str, Any], target: dict[str, Any] | None) -> list[str]:
    ids = [str(source.get("event_id") or "").strip()]
    if target is not None:
        ids.append(str(target.get("event_id") or "").strip())
    return [event_id for event_id in ids if event_id]


def _source_event_id(action: dict[str, Any], *, action_type: str) -> str:
    if action_type in {"split", "reclassify"}:
        return str(action.get("event_id") or action.get("source_event_id") or "").strip()
    return str(action.get("source_event_id") or "").strip()


def _expected_source_version(action: dict[str, Any]) -> int | None:
    return _expected_optional_int(
        action.get("expected_source_version")
        if "expected_source_version" in action
        else action.get("expected_event_version")
    )


def _expected_optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _loads_json(value: Any) -> Any:
    try:
        return json.loads(str(value or "{}"))
    except json.JSONDecodeError:
        return {}


def _loads_list(value: Any) -> list[Any]:
    parsed = _loads_json(value)
    return parsed if isinstance(parsed, list) else []
