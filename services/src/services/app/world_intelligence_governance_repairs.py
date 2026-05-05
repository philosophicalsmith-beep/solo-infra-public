from __future__ import annotations

import json
from typing import Any

from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_models import format_dt, normalize_text

_SUPPORTED_REPAIR_TYPES = frozenset(
    {
        "rebuild_canonical_from_latest_sources",
        "relink_inactive_target",
        "refresh_summary_after_conflict_drift",
        "retry_llm_with_reduced_scope",
    }
)
_REPAIR_TYPE_LABELS = {
    "rebuild_canonical_from_latest_sources": "按最新来源重建 canonical 摘要",
    "relink_inactive_target": "把事件重新关联到活跃主事件",
    "refresh_summary_after_conflict_drift": "按最新进展刷新摘要",
    "retry_llm_with_reduced_scope": "缩小范围后重试治理判断",
}


def list_world_intel_dead_letter_candidates(
    db_path: str,
    *,
    event_id: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    normalized_event_id = str(event_id or "").strip()
    query = """
        SELECT
            j.job_id,
            j.event_id,
            COALESCE(j.payload_json, '{}') AS payload_json,
            COALESCE(j.last_error, '') AS last_error,
            COALESCE(j.updated_at, j.created_at, '') AS last_failed_at,
            COALESCE(e.title_cn, '') AS title_cn,
            COALESCE(e.summary_cn, '') AS summary_cn,
            COALESCE(e.governance_state, 'stable') AS governance_state,
            COALESCE(e.merged_into_event_id, '') AS merged_into_event_id
        FROM world_intel_governance_jobs j
        JOIN world_intel_events e ON e.event_id = j.event_id
        WHERE j.job_status = 'dead_letter'
    """
    params: list[Any] = []
    if normalized_event_id:
        query += " AND j.event_id = ?"
        params.append(normalized_event_id)
    query += " ORDER BY COALESCE(j.updated_at, j.created_at, '') DESC LIMIT ?"
    params.append(max(1, int(limit)))

    candidates: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        for row in conn.execute(query, params).fetchall():
            current_event_id = str(row[1] or "").strip()
            if not current_event_id or current_event_id in seen_event_ids:
                continue
            seen_event_ids.add(current_event_id)
            payload = _json_loads_safe(row[2], default={})
            latest_update = _load_latest_localized_update(conn, event_id=current_event_id)
            candidate_event_ids = _candidate_event_ids(payload=payload, merged_into_event_id=str(row[8] or ""))
            recommended_repair_type = _recommend_repair_type(
                current_summary=str(row[6] or ""),
                latest_update=latest_update,
                last_error=str(row[3] or ""),
                candidate_event_ids=candidate_event_ids,
            )
            candidates.append(
                {
                    "event_id": current_event_id,
                    "job_id": str(row[0] or ""),
                    "title_cn": str(row[5] or ""),
                    "summary_cn": str(row[6] or ""),
                    "governance_state": str(row[7] or "stable"),
                    "last_error": str(row[3] or ""),
                    "last_failed_at": str(row[4] or ""),
                    "candidate_event_ids": candidate_event_ids,
                    "latest_update": latest_update,
                    "recommended_repair_type": recommended_repair_type,
                    "recommended_repair_label": _REPAIR_TYPE_LABELS[recommended_repair_type],
                    "helper_call": (
                        f"repair_world_intel_dead_letter_event(db_path, event_id='{current_event_id}', "
                        f"repair_type='{recommended_repair_type}')"
                    ),
                    "has_anomaly": True,
                }
            )
    return candidates


def repair_world_intel_dead_letter_event(
    db_path: str,
    *,
    event_id: str,
    repair_type: str = "",
    actor: str = "governance-helper",
    now: str | None = None,
) -> dict[str, Any]:
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return {"status": "invalid", "reason": "event_id_required"}
    candidate = next(
        iter(
            list_world_intel_dead_letter_candidates(
                db_path,
                event_id=normalized_event_id,
                limit=1,
            )
        ),
        None,
    )
    if candidate is None:
        return {"status": "not_found", "reason": "dead_letter_event_not_found", "event_id": normalized_event_id}
    requested_repair_type = str(repair_type or candidate.get("recommended_repair_type") or "").strip()
    if requested_repair_type not in _SUPPORTED_REPAIR_TYPES:
        return {"status": "invalid", "reason": "unsupported_repair_type", "event_id": normalized_event_id}
    effective_repair_type = (
        "rebuild_canonical_from_latest_sources"
        if requested_repair_type == "retry_llm_with_reduced_scope"
        else requested_repair_type
    )
    timestamp = format_dt(now)
    candidate_snapshot = {
        "job_id": str(candidate.get("job_id") or ""),
        "last_error": str(candidate.get("last_error") or ""),
        "candidate_event_ids": list(candidate.get("candidate_event_ids") or []),
        "recommended_repair_type": str(candidate.get("recommended_repair_type") or ""),
    }

    if effective_repair_type == "relink_inactive_target":
        target_event_id = next(iter(candidate_snapshot["candidate_event_ids"]), "")
        if not target_event_id:
            return {"status": "error", "reason": "missing_relink_target", "event_id": normalized_event_id}
        version_context = _load_relink_version_context(
            db_path,
            source_event_id=normalized_event_id,
            target_event_id=str(target_event_id),
        )
        if str(version_context.get("status") or "") != "ok":
            return {
                "status": "error",
                "reason": str(version_context.get("reason") or "relink_target_resolution_failed"),
                "event_id": normalized_event_id,
                "requested_repair_type": requested_repair_type,
                "effective_repair_type": effective_repair_type,
                "target_resolution": dict(version_context.get("target_resolution") or {}),
            }
        action_result = apply_world_intel_governance_action(
            db_path,
            action_type="relink_as_increment",
            source_event_id=normalized_event_id,
            target_event_id=str(target_event_id),
            expected_source_version=_optional_int(version_context.get("source_version")),
            expected_target_version=_optional_int(version_context.get("target_version")),
            expected_canonical_target_version=_optional_int(version_context.get("canonical_target_version")),
            actor=actor,
            idempotency_key=f"dead-letter:{normalized_event_id}:{effective_repair_type}:{timestamp}",
            reason=requested_repair_type,
            operator_note="phase1_dead_letter_repair",
            candidate_snapshot=candidate_snapshot,
            now=timestamp,
        )
    else:
        latest_update = dict(candidate.get("latest_update") or {})
        new_title_cn = str(latest_update.get("title_cn") or candidate.get("title_cn") or "").strip()
        new_summary_cn = str(latest_update.get("summary_cn") or candidate.get("summary_cn") or "").strip()
        if not new_title_cn and not new_summary_cn:
            return {"status": "error", "reason": "missing_latest_canonical_payload", "event_id": normalized_event_id}
        action_result = apply_world_intel_governance_action(
            db_path,
            action_type="canonical_title_fix",
            source_event_id=normalized_event_id,
            actor=actor,
            idempotency_key=f"dead-letter:{normalized_event_id}:{effective_repair_type}:{timestamp}",
            reason=requested_repair_type,
            operator_note="phase1_dead_letter_repair",
            candidate_snapshot=candidate_snapshot,
            new_title_cn=new_title_cn,
            new_summary_cn=new_summary_cn,
            now=timestamp,
        )
    if str(action_result.get("status") or "") != "ok":
        return {
            "status": "error",
            "reason": str(action_result.get("reason") or action_result.get("error") or "governance_action_failed"),
            "event_id": normalized_event_id,
            "requested_repair_type": requested_repair_type,
            "effective_repair_type": effective_repair_type,
        }

    settled_job_count = _settle_dead_letter_jobs(
        db_path,
        event_id=normalized_event_id,
        note=f"manually_repaired:{requested_repair_type}",
        now=timestamp,
    )
    return {
        "status": "ok",
        "event_id": normalized_event_id,
        "requested_repair_type": requested_repair_type,
        "effective_repair_type": effective_repair_type,
        "recommended_repair_label": _REPAIR_TYPE_LABELS[effective_repair_type],
        "settled_job_count": settled_job_count,
        "governance_action": dict(action_result),
    }


def _candidate_event_ids(*, payload: dict[str, Any], merged_into_event_id: str) -> list[str]:
    candidate_ids = [
        str(item or "").strip()
        for item in list(payload.get("candidate_event_ids") or [])
        if str(item or "").strip()
    ]
    if not candidate_ids and str(payload.get("candidate_event_id") or "").strip():
        candidate_ids.append(str(payload.get("candidate_event_id") or "").strip())
    normalized_merged_into = str(merged_into_event_id or "").strip()
    if normalized_merged_into and normalized_merged_into not in candidate_ids:
        candidate_ids.append(normalized_merged_into)
    return candidate_ids


def _json_loads_safe(raw_value: str, *, default: dict[str, Any]) -> dict[str, Any]:
    stripped = str(raw_value or "").strip()
    if not stripped:
        return dict(default)
    try:
        loaded = json.loads(stripped)
    except json.JSONDecodeError:
        return dict(default)
    return dict(loaded) if isinstance(loaded, dict) else dict(default)


def _optional_int(raw_value: Any) -> int | None:
    if raw_value is None:
        return None
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return None


def _load_relink_version_context(
    db_path: str,
    *,
    source_event_id: str,
    target_event_id: str,
) -> dict[str, Any]:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source = _load_event_version_row(conn, event_id=source_event_id)
        if source is None:
            return {"status": "error", "reason": "source_event_not_found"}
        target = _load_event_version_row(conn, event_id=target_event_id)
        if target is None:
            return {"status": "error", "reason": "target_event_not_found"}
        target_resolution = _resolve_repair_canonical_target(
            conn,
            event_id=target_event_id,
            allow_inactive_terminal=True,
        )
    if str(target_resolution.get("status") or "") != "ok":
        return {
            "status": "error",
            "reason": str(target_resolution.get("reason") or "target_resolution_failed"),
            "target_resolution": target_resolution,
        }
    return {
        "status": "ok",
        "source_version": int(source.get("event_version") or 0),
        "target_version": int(target.get("event_version") or 0),
        "canonical_target_version": (
            int(target_resolution.get("canonical_version") or 0)
            if bool(target_resolution.get("redirected"))
            else None
        ),
        "target_resolution": target_resolution,
    }


def _load_event_version_row(conn, *, event_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT event_id, event_version, active_in_window, governance_state, merged_into_event_id
        FROM world_intel_events
        WHERE event_id = ?
        LIMIT 1
        """,
        (str(event_id or "").strip(),),
    ).fetchone()
    if row is None:
        return None
    return {
        "event_id": str(row[0] or ""),
        "event_version": int(row[1] or 0),
        "active_in_window": int(row[2] or 0),
        "governance_state": str(row[3] or ""),
        "merged_into_event_id": str(row[4] or ""),
    }


def _resolve_repair_canonical_target(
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
        event = _load_event_version_row(conn, event_id=current_event_id)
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
                "reason": "inactive_terminal_allows_increment_relink",
                "canonical_event_id": current_event_id,
                "canonical_version": int(event.get("event_version") or 0),
                "path": path,
                "redirected": current_event_id != normalized_event_id,
                "inactive_terminal_allowed": True,
            }
        return {
            "status": "inactive_terminal",
            "reason": "canonical_target_inactive_terminal",
            "canonical_event_id": current_event_id,
            "canonical_version": int(event.get("event_version") or 0),
            "path": path,
        }
    return {"status": "max_hops_exceeded", "reason": "canonical_target_max_hops_exceeded", "path": path}


def _load_latest_localized_update(conn, *, event_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT
            COALESCE(title_cn, '') AS title_cn,
            COALESCE(summary_cn, '') AS summary_cn,
            COALESCE(published_at, created_at, '') AS published_at
        FROM world_intel_event_updates
        WHERE event_id = ?
          AND (COALESCE(title_cn, '') <> '' OR COALESCE(summary_cn, '') <> '')
        ORDER BY COALESCE(published_at, created_at, '') DESC
        LIMIT 1
        """,
        (str(event_id or "").strip(),),
    ).fetchone()
    if row is None:
        return {}
    return {
        "title_cn": str(row[0] or ""),
        "summary_cn": str(row[1] or ""),
        "published_at": str(row[2] or ""),
    }


def _recommend_repair_type(
    *,
    current_summary: str,
    latest_update: dict[str, Any],
    last_error: str,
    candidate_event_ids: list[str],
) -> str:
    normalized_error = str(last_error or "").lower()
    if "canonical_target_inactive_terminal" in normalized_error and candidate_event_ids:
        return "relink_inactive_target"
    latest_summary = str(latest_update.get("summary_cn") or "").strip()
    if latest_summary and normalize_text(latest_summary) and normalize_text(latest_summary) != normalize_text(current_summary):
        return "refresh_summary_after_conflict_drift"
    if latest_summary:
        return "rebuild_canonical_from_latest_sources"
    return "retry_llm_with_reduced_scope"


def _settle_dead_letter_jobs(
    db_path: str,
    *,
    event_id: str,
    note: str,
    now: str,
) -> int:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = 'done',
                next_retry_at = '',
                cooldown_until = '',
                claimed_by = '',
                claimed_at = '',
                last_error = CASE
                    WHEN COALESCE(last_error, '') = '' THEN ?
                    ELSE last_error || ' | ' || ?
                END,
                updated_at = ?
            WHERE event_id = ?
              AND job_status = 'dead_letter'
            """,
            (
                str(note or "").strip(),
                str(note or "").strip(),
                str(now or "").strip(),
                str(event_id or "").strip(),
            ),
        )
        conn.commit()
        return int(cursor.rowcount or 0)
