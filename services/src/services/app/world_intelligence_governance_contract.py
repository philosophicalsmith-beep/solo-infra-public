"""Unified governance mutation contract for world intelligence."""

from __future__ import annotations

import sqlite3
from typing import Any

from services.app.intelligence.ingest import connect_world_intelligence_db
from services.app.intelligence.ingest import init_world_intelligence_tables
from services.app.world_intelligence_manual_ops import (
    _load_event_from_conn,
    _manual_merge_events_tx,
    _manual_split_event_tx,
    _manual_reclassify_event_tx,
    _manual_relink_as_increment_tx,
    _log_correction,
    _record_audit_update,
    _sync_event_thread_memory,
)
from services.app.world_intelligence_models import format_dt
from services.app.world_intelligence_models import parse_dt


def apply_world_intel_governance_action(
    db_path: str,
    *,
    action_type: str,
    source_event_id: str,
    target_event_id: str = "",
    expected_source_version: int | None = None,
    expected_target_version: int | None = None,
    expected_canonical_target_version: int | None = None,
    actor: str,
    idempotency_key: str,
    reason: str = "",
    operator_note: str = "",
    candidate_snapshot: dict[str, Any] | None = None,
    cooldown_seconds: int = 900,
    now: str | None = None,
    **action_kwargs: Any,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    normalized_action_type = str(action_type or "").strip()
    normalized_source_event_id = str(source_event_id or "").strip()
    normalized_target_event_id = str(target_event_id or "").strip()
    normalized_actor = str(actor or "").strip()
    normalized_idempotency_key = str(idempotency_key or "").strip()
    if not normalized_action_type:
        return {"status": "invalid", "reason": "action_type_required"}
    if not normalized_source_event_id:
        return {"status": "invalid", "reason": "source_event_id_required"}
    if not normalized_actor:
        return {"status": "invalid", "reason": "actor_required"}
    if not normalized_idempotency_key:
        return {"status": "invalid", "reason": "idempotency_key_required"}

    with connect_world_intelligence_db(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _lookup_idempotency_record(conn, idempotency_key=normalized_idempotency_key)
        if existing is not None:
            return existing

        original_cooldown_hit = _check_action_cooldown_conn(
            conn,
            action_type=normalized_action_type,
            source_event_id=normalized_source_event_id,
            target_event_id=normalized_target_event_id,
            now=timestamp,
            cooldown_seconds=cooldown_seconds,
        )
        if original_cooldown_hit is not None:
            return {"status": "cooldown", "reason": "anti_thrashing_cooldown", "cooldown_hit": original_cooldown_hit}

        target_resolution: dict[str, Any] = {}
        original_target_event_id = normalized_target_event_id
        if normalized_action_type in {"merge", "relink_as_increment"} and normalized_target_event_id:
            target_resolution = _resolve_canonical_event_target_conn(
                conn,
                event_id=normalized_target_event_id,
                allow_inactive_terminal=normalized_action_type == "relink_as_increment",
            )
            if str(target_resolution.get("status") or "") == "not_found":
                return {"status": "not_found", "reason": "target_event_not_found"}
            if str(target_resolution.get("status") or "") != "ok":
                return {
                    "status": "error",
                    "reason": str(target_resolution.get("reason") or "target_resolution_failed"),
                    "target_resolution": target_resolution,
                }
            normalized_target_event_id = str(target_resolution.get("canonical_event_id") or normalized_target_event_id)

        cooldown_hit = _check_action_cooldown_conn(
            conn,
            action_type=normalized_action_type,
            source_event_id=normalized_source_event_id,
            target_event_id=normalized_target_event_id,
            now=timestamp,
            cooldown_seconds=cooldown_seconds,
        )
        if cooldown_hit is not None:
            return {"status": "cooldown", "reason": "anti_thrashing_cooldown", "cooldown_hit": cooldown_hit}

        source = _load_event_from_conn(conn, normalized_source_event_id)
        if source is None:
            return {"status": "not_found", "reason": "source_event_not_found"}
        target = _load_event_from_conn(conn, normalized_target_event_id) if normalized_target_event_id else None
        if normalized_target_event_id and target is None:
            return {"status": "not_found", "reason": "target_event_not_found"}

        if expected_source_version is not None and int(source.get("event_version") or 0) != int(expected_source_version):
            return {
                "status": "conflict",
                "reason": "event_version_mismatch",
                "detail": "source_event_version_mismatch",
                "expected_source_version": int(expected_source_version),
                "current_source_version": int(source.get("event_version") or 0),
            }
        # redirect 后校验目标版本：
        # - 无 redirect → 按原 expected_target_version 校验 target
        # - 有 redirect → 要求 expected_canonical_target_version 匹配 canonical target version
        #   否则返回 conflict，要求 caller 重新 preview
        redirected = original_target_event_id and original_target_event_id != normalized_target_event_id
        if target is not None:
            if redirected:
                if expected_canonical_target_version is None:
                    return {
                        "status": "conflict",
                        "reason": "canonical_target_redirect_requires_repreview",
                        "canonical_event_id": normalized_target_event_id,
                        "canonical_version": int(target.get("event_version") or 0),
                        "original_target_event_id": original_target_event_id,
                        "target_resolution": target_resolution,
                    }
                if int(target.get("event_version") or 0) != int(expected_canonical_target_version):
                    return {
                        "status": "conflict",
                        "reason": "event_version_mismatch",
                        "detail": "canonical_target_version_mismatch",
                        "canonical_event_id": normalized_target_event_id,
                        "expected_canonical_target_version": int(expected_canonical_target_version),
                        "actual_canonical_version": int(target.get("event_version") or 0),
                        "current_canonical_target_version": int(target.get("event_version") or 0),
                    }
                # canonical version 匹配，仍需校验原 target version（防止原 target 中途被改）
                if expected_target_version is not None:
                    original_target = _load_event_from_conn(conn, original_target_event_id)
                    if original_target is not None and int(original_target.get("event_version") or 0) != int(expected_target_version):
                        return {
                            "status": "conflict",
                            "reason": "event_version_mismatch",
                            "detail": "target_event_version_mismatch",
                            "expected_target_version": int(expected_target_version),
                            "current_target_version": int(original_target.get("event_version") or 0),
                        }
            elif expected_target_version is not None:
                if int(target.get("event_version") or 0) != int(expected_target_version):
                    return {
                        "status": "conflict",
                        "reason": "event_version_mismatch",
                        "detail": "target_event_version_mismatch",
                        "expected_target_version": int(expected_target_version),
                        "current_target_version": int(target.get("event_version") or 0),
                    }

        before_state = {
            "source_event_id": normalized_source_event_id,
            "target_event_id": normalized_target_event_id,
            "suggested_target_event_id": original_target_event_id,
            "canonical_target_event_id": normalized_target_event_id,
            "canonical_target_path": list(target_resolution.get("path") or []),
            "source_version": int(source.get("event_version") or 0),
            "target_version": int(target.get("event_version") or 0) if target is not None else 0,
            "source_title": str(source.get("title_cn") or ""),
            "target_title": str(target.get("title_cn") or "") if target is not None else "",
        }
        after_state = {
            "source_event_id": normalized_source_event_id,
            "target_event_id": normalized_target_event_id,
            "suggested_target_event_id": original_target_event_id,
            "canonical_target_event_id": normalized_target_event_id,
            "canonical_target_path": list(target_resolution.get("path") or []),
            "operator_note": str(operator_note or "").strip(),
        }
        correction_context = {
            "reason": str(reason or "").strip() or str(operator_note or "").strip(),
            "candidate_snapshot": dict(candidate_snapshot or {}),
            "before_state": before_state,
            "after_state": after_state,
            "operator_note": str(operator_note or "").strip(),
            "idempotency_key": normalized_idempotency_key,
        }

        try:
            if normalized_action_type == "merge":
                result = _manual_merge_events_tx(
                    conn,
                    source_event_id=normalized_source_event_id,
                    target_event_id=normalized_target_event_id,
                    operator=normalized_actor,
                    now=timestamp,
                    source_event=source,
                    target_event=target,
                    correction_context=correction_context,
                )
            elif normalized_action_type == "relink_as_increment":
                result = _manual_relink_as_increment_tx(
                    conn,
                    source_event_id=normalized_source_event_id,
                    target_event_id=normalized_target_event_id,
                    operator=normalized_actor,
                    now=timestamp,
                    source_event=source,
                    target_event=target,
                    correction_context=correction_context,
                )
            elif normalized_action_type == "reclassify":
                result = _manual_reclassify_event_tx(
                    conn,
                    event_id=normalized_source_event_id,
                    new_geo=action_kwargs.get("new_geo"),
                    new_category=action_kwargs.get("new_category"),
                    new_importance=action_kwargs.get("new_importance"),
                    operator=normalized_actor,
                    now=timestamp,
                    event=source,
                    correction_context=correction_context,
                )
            elif normalized_action_type == "split":
                result = _manual_split_event_tx(
                    conn,
                    event_id=normalized_source_event_id,
                    new_title_cn=str(action_kwargs.get("new_title_cn") or "").strip(),
                    new_summary_cn=str(action_kwargs.get("new_summary_cn") or "").strip(),
                    update_id=str(action_kwargs.get("update_id") or "").strip(),
                    operator=normalized_actor,
                    now=timestamp,
                    event=source,
                    correction_context=correction_context,
                )
            elif normalized_action_type == "canonical_title_fix":
                result = _apply_canonical_title_fix(
                    conn,
                    event_id=normalized_source_event_id,
                    actor=normalized_actor,
                    now=timestamp,
                    new_title_cn=str(action_kwargs.get("new_title_cn") or "").strip(),
                    new_summary_cn=str(action_kwargs.get("new_summary_cn") or "").strip(),
                    correction_context=correction_context,
                )
            elif normalized_action_type == "noop":
                result = _apply_noop_settlement(
                    conn,
                    event_id=normalized_source_event_id,
                    actor=normalized_actor,
                    now=timestamp,
                    correction_context=correction_context,
                )
            else:
                return {"status": "invalid", "reason": "unsupported_action_type"}
        except sqlite3.IntegrityError as exc:
            if "world_intel_manual_corrections.idempotency_key" in str(exc):
                existing = _lookup_idempotency_record(conn, idempotency_key=normalized_idempotency_key)
                if existing is not None:
                    return existing
            raise

        if not bool(result.get("ok")):
            return {"status": "error", "reason": str(result.get("error") or "mutation_failed")}

        return {
            "status": "ok",
            "action_type": normalized_action_type,
            "correction_id": str(result.get("correction_id") or "").strip(),
            "source_event_id": normalized_source_event_id,
            "target_event_id": normalized_target_event_id,
            "suggested_target_event_id": original_target_event_id,
            "new_event_id": str(result.get("new_event_id") or normalized_target_event_id or "").strip(),
            "resolved_duplicate_candidate_count": int(result.get("resolved_duplicate_candidate_count") or 0),
            "resolved_duplicate_candidate_ids": list(result.get("resolved_duplicate_candidate_ids") or []),
        }


def _apply_noop_settlement(
    conn,
    *,
    event_id: str,
    actor: str,
    now: str,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    event = _load_event_from_conn(conn, event_id)
    if event is None:
        return {"ok": False, "error": f"event {event_id} not found"}

    context = dict(correction_context or {})
    conn.execute(
        """
        UPDATE world_intel_events
        SET governance_state = 'stable',
            event_version = CASE
                WHEN COALESCE(governance_state, '') <> 'stable' THEN COALESCE(event_version, 1) + 1
                ELSE COALESCE(event_version, 1)
            END
        WHERE event_id = ?
        """,
        (event_id,),
    )
    event_after = _load_event_from_conn(conn, event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="noop",
        source_event_id=event_id,
        target_event_id=event_id,
        source_title=str(event.get("title_cn") or ""),
        target_title=str(event_after.get("title_cn") or ""),
        source_story_key=str(event.get("story_key") or ""),
        target_story_key=str(event_after.get("story_key") or ""),
        operator=actor,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(context.get("before_state") or {}),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": event_id,
                "target_event_id": event_id,
                "source_version": int(event_after.get("event_version") or 0),
                "target_version": int(event_after.get("event_version") or 0),
                "source_governance_state": str(event_after.get("governance_state") or ""),
                "target_governance_state": str(event_after.get("governance_state") or ""),
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now,
    )
    return {"ok": True, "event_id": event_id, "correction_id": correction_id}


def _check_action_cooldown(
    db_path: str,
    *,
    action_type: str,
    source_event_id: str,
    target_event_id: str,
    now: str,
    cooldown_seconds: int,
) -> dict[str, Any] | None:
    if action_type not in {"merge", "relink_as_increment"}:
        return None
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        return _check_action_cooldown_conn(
            conn,
            action_type=action_type,
            source_event_id=source_event_id,
            target_event_id=target_event_id,
            now=now,
            cooldown_seconds=cooldown_seconds,
        )


def _resolve_canonical_event_target_conn(
    conn,
    *,
    event_id: str,
    max_hops: int = 8,
    allow_inactive_terminal: bool = False,
) -> dict[str, Any]:
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return {"status": "invalid", "reason": "event_id_required", "path": []}

    path: list[str] = []
    seen: set[str] = set()
    current_event_id = normalized_event_id
    for _hop in range(max(int(max_hops or 0), 1)):
        if current_event_id in seen:
            return {
                "status": "cycle",
                "reason": "canonical_target_cycle",
                "path": [*path, current_event_id],
            }
        seen.add(current_event_id)
        path.append(current_event_id)
        event = _load_event_from_conn(conn, current_event_id)
        if event is None:
            return {
                "status": "not_found",
                "reason": "target_event_not_found",
                "path": path,
            }
        merged_into_event_id = str(event.get("merged_into_event_id") or "").strip()
        governance_state = str(event.get("governance_state") or "").strip()
        active_in_window = int(event.get("active_in_window") or 0)
        if governance_state == "merged" and merged_into_event_id:
            current_event_id = merged_into_event_id
            continue
        if active_in_window == 1:
            return {
                "status": "ok",
                "canonical_event_id": current_event_id,
                "path": path,
                "redirected": current_event_id != normalized_event_id,
            }
        # 目标已 inactive，但在声明 terminal 之前尝试继续追链
        # （目标可能 inactive 但其 merged_into_event_id 仍指向活跃 canonical）
        if merged_into_event_id:
            current_event_id = merged_into_event_id
            continue
        if allow_inactive_terminal:
            return {
                "status": "ok",
                "canonical_event_id": current_event_id,
                "path": path,
                "redirected": current_event_id != normalized_event_id,
                "inactive_terminal_allowed": True,
                "reason": "inactive_terminal_allows_increment_relink",
            }
        # 真正 terminal：无活跃 canonical 可追溯
        return {
            "status": "inactive_terminal",
            "reason": "canonical_target_inactive_terminal",
            "canonical_event_id": current_event_id,
            "path": path,
            "recovery_note": (
                f"指定目标 {normalized_event_id} 已 inactive 且无可追踪的活跃 canonical。"
                "如确需关联，请先用 repair：rebuild_canonical_from_latest_sources 修复目标事件，"
                "或手动指定新的活跃 canonical 作为 target。"
            ),
        }
    return {
        "status": "max_hops_exceeded",
        "reason": "canonical_target_max_hops_exceeded",
        "path": path,
    }


def _check_action_cooldown_conn(
    conn,
    *,
    action_type: str,
    source_event_id: str,
    target_event_id: str,
    now: str,
    cooldown_seconds: int,
) -> dict[str, Any] | None:
    if action_type not in {"merge", "relink_as_increment"}:
        return None
    row = conn.execute(
        """
        SELECT correction_id, operation_type, source_event_id, target_event_id, created_at
        FROM world_intel_manual_corrections
        WHERE operation_type IN ('merge', 'relink')
          AND (
                (source_event_id = ? AND target_event_id = ?)
             OR (source_event_id = ? AND target_event_id = ?)
          )
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (source_event_id, target_event_id, target_event_id, source_event_id),
    ).fetchone()
    if row is None:
        return None
    age_seconds = max((parse_dt(now) - parse_dt(str(row[4] or now))).total_seconds(), 0.0)
    if age_seconds > max(int(cooldown_seconds or 0), 0):
        return None
    return {
        "correction_id": str(row[0] or ""),
        "operation_type": str(row[1] or ""),
        "source_event_id": str(row[2] or ""),
        "target_event_id": str(row[3] or ""),
        "created_at": str(row[4] or ""),
    }


def _lookup_idempotency_record(conn, *, idempotency_key: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT correction_id, operation_type, source_event_id, target_event_id
        FROM world_intel_manual_corrections
        WHERE idempotency_key = ?
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (str(idempotency_key or "").strip(),),
    ).fetchone()
    if row is None:
        return None
    operation_type = str(row[1] or "")
    target_event_id = str(row[3] or "")
    return {
        "status": "idempotent_replay",
        "correction_id": str(row[0] or ""),
        "operation_type": operation_type,
        "source_event_id": str(row[2] or ""),
        "target_event_id": target_event_id,
        "new_event_id": target_event_id if operation_type == "split" else "",
    }


def _apply_canonical_title_fix(
    conn,
    *,
    event_id: str,
    actor: str,
    now: str,
    new_title_cn: str,
    new_summary_cn: str,
    correction_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    event = _load_event_from_conn(conn, event_id)
    if event is None:
        return {"ok": False, "error": f"event {event_id} not found"}
    if not new_title_cn:
        return {"ok": False, "error": "new_title_cn_required"}
    context = dict(correction_context or {})
    conn.execute(
        """
        UPDATE world_intel_events
        SET title_cn = ?,
            title_original = ?,
            summary_cn = CASE WHEN ? <> '' THEN ? ELSE summary_cn END,
            last_material_update_at = ?,
            material_update_reason = 'canonical_title_fix',
            governance_state = 'stable',
            event_version = COALESCE(event_version, 1) + 1
        WHERE event_id = ?
        """,
        (new_title_cn, new_title_cn, new_summary_cn, new_summary_cn, now, event_id),
    )
    _record_audit_update(
        conn,
        event_id=event_id,
        story_key=str(event.get("story_key") or ""),
        update_kind="canonical_title_fix",
        title_cn=new_title_cn,
        title_original=new_title_cn,
        summary_cn=new_summary_cn or str(event.get("summary_cn") or ""),
        importance=str(event.get("importance_judgement") or "medium"),
        now=now,
    )
    event_after = _load_event_from_conn(conn, event_id) or {}
    correction_id = _log_correction(
        conn,
        operation_type="canonical_title_fix",
        source_event_id=event_id,
        target_event_id=event_id,
        source_title=str(event.get("title_cn") or ""),
        target_title=new_title_cn,
        source_story_key=str(event.get("story_key") or ""),
        target_story_key=str(event.get("story_key") or ""),
        operator=actor,
        reason=str(context.get("reason") or "").strip(),
        candidate_snapshot=dict(context.get("candidate_snapshot") or {}),
        before_state=dict(context.get("before_state") or {}),
        after_state=dict(
            context.get("after_state")
            or {
                "source_event_id": event_id,
                "target_event_id": event_id,
                "source_version": int(event_after.get("event_version") or 0),
                "target_version": int(event_after.get("event_version") or 0),
                "source_governance_state": str(event_after.get("governance_state") or ""),
                "target_governance_state": str(event_after.get("governance_state") or ""),
                "operator_note": str(context.get("operator_note") or ""),
            }
        ),
        superseded_by_correction_id=str(context.get("superseded_by_correction_id") or ""),
        idempotency_key=str(context.get("idempotency_key") or ""),
        now=now,
    )
    _sync_event_thread_memory(conn, event_id=event_id, now=now, extra_title_aliases=[new_title_cn])
    return {"ok": True, "event_id": event_id, "correction_id": correction_id}
