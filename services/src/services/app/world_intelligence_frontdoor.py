"""Frontdoor read model for world intelligence."""

from __future__ import annotations

import json
import sqlite3

from services.app.intelligence.ingest import connect_world_intelligence_db
from services.app.world_intelligence_duplicate_candidates import (
    inspect_world_intel_duplicate_candidate_reconciliation,
    list_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_governance_suggestions import list_governance_suggestions
from services.app.world_intelligence_bundle import (
    build_world_intelligence_bundle,
    build_world_intelligence_bundle_from_db,
    load_world_intelligence_event_detail_from_db,
)


def build_world_intelligence_frontdoor(
    *,
    events: list[dict],
    source_health: str,
    window_start: str,
    window_end: str,
    review_queue: list[dict] | None = None,
) -> dict:
    return build_world_intelligence_bundle(
        events=events,
        window_start=window_start,
        window_end=window_end,
        source_health=source_health,
        classification_review_queue=review_queue,
    )


def build_world_intelligence_frontdoor_from_db(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    geo_filter: str = "",
    category_filter: str = "",
    watch_queue_limit: int | None = None,
    weak_signal_limit: int | None = None,
) -> dict:
    return build_world_intelligence_bundle_from_db(
        db_path, since_hours=since_hours, now=now,
        geo_filter=geo_filter, category_filter=category_filter,
        watch_queue_limit=watch_queue_limit,
        weak_signal_limit=weak_signal_limit,
    )


def build_world_intelligence_event_detail_from_db(
    db_path: str,
    *,
    event_id: str,
    since_hours: int = 24,
    now=None,
) -> dict | None:
    target_event_id = str(event_id or "")
    if not target_event_id:
        return None
    detail = load_world_intelligence_event_detail_from_db(db_path, event_id=target_event_id)
    if detail is None:
        return None
    merged_into_event_id = str(detail.get("merged_into_event_id") or "").strip()
    if str(detail.get("governance_state") or "") == "merged" and merged_into_event_id:
        return {
            **dict(detail),
            "redirect_to_event_id": merged_into_event_id,
        }
    # 注入疑似重复候选与 AI 建议，供详情页展示并预填 merge/relink 弹窗。
    # suggestions 的 subject_id 是 candidate_id，需按事件下的候选逐个查询。
    # 任何失败都降级为空列表，不阻断主体详情。
    try:
        duplicate_candidates = list_world_intel_duplicate_candidates(
            db_path,
            status="open",
            event_id=target_event_id,
            limit=10,
            exclude_zombies=True,
        )
    except Exception:
        duplicate_candidates = []
    # 为每个候选附上对端事件的 title / event_version，让前端 merge/relink 弹窗
    # 可以直接展示标题并执行（confirmOp 需要 expected_target_version）。
    other_ids: list[str] = []
    for cand in duplicate_candidates:
        source_id = str(cand.get("source_event_id") or "")
        target_id = str(cand.get("target_event_id") or "")
        other = target_id if source_id == target_event_id else source_id
        if other and other != target_event_id and other not in other_ids:
            other_ids.append(other)
    other_lookup: dict[str, dict] = {}
    if other_ids:
        try:
            with connect_world_intelligence_db(db_path, read_only=True) as conn:
                placeholders = ",".join(["?"] * len(other_ids))
                rows = conn.execute(
                    f"""
                    SELECT event_id, title_cn, title_original, main_category,
                           importance_judgement, COALESCE(event_version, 1)
                    FROM world_intel_events
                    WHERE event_id IN ({placeholders})
                    """,
                    tuple(other_ids),
                ).fetchall()
                for row in rows:
                    other_lookup[str(row[0])] = {
                        "event_id": row[0],
                        "title_cn": row[1],
                        "title_original": row[2],
                        "main_category": row[3],
                        "importance_judgement": row[4],
                        "event_version": int(row[5] or 1),
                    }
        except Exception:
            other_lookup = {}
    enriched_candidates: list[dict] = []
    for cand in duplicate_candidates:
        source_id = str(cand.get("source_event_id") or "")
        target_id = str(cand.get("target_event_id") or "")
        other = target_id if source_id == target_event_id else source_id
        meta = other_lookup.get(other) or {}
        enriched_candidates.append({
            **dict(cand),
            "other_event_id": other,
            "other_title_cn": meta.get("title_cn") or "",
            "other_title_original": meta.get("title_original") or "",
            "other_main_category": meta.get("main_category") or "",
            "other_importance_judgement": meta.get("importance_judgement") or "",
            "other_event_version": int(meta.get("event_version") or 1),
        })
    suggestions: list[dict] = []
    try:
        for cand in duplicate_candidates:
            cid = str(cand.get("candidate_id") or "")
            if not cid:
                continue
            suggestions.extend(
                list_governance_suggestions(
                    db_path,
                    subject_type="duplicate_candidate",
                    subject_id=cid,
                    status="suggested",
                    limit=5,
                )
            )
    except Exception:
        suggestions = []
    return {
        **dict(detail),
        "governance_suggestions": list(suggestions),
        "duplicate_candidates": list(enriched_candidates),
        "ai_suggestions_state": "present" if suggestions else "empty",
    }


def build_world_intelligence_frontdoor_bundle_from_db(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    geo_filter: str = "",
    category_filter: str = "",
    limit: int = 5,
    zombie_filter: str = "exclude",
) -> dict:
    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=since_hours,
        now=now,
        geo_filter=geo_filter,
        category_filter=category_filter,
    )
    if str(frontdoor.get("status") or "ok") != "ok":
        return _build_unavailable_frontdoor_bundle(frontdoor)
    summary = _load_frontdoor_bundle_summary(db_path)
    normalized_limit = max(int(limit or 5), 1)
    try:
        duplicate_reconciliation = inspect_world_intel_duplicate_candidate_reconciliation(db_path)
        duplicate_candidates = list_world_intel_duplicate_candidates(
            db_path,
            status="open",
            limit=normalized_limit,
            zombie_filter=zombie_filter,
        )
        suggestions = list_governance_suggestions(db_path, status="suggested", limit=normalized_limit)
        latest_high_value_events = list(frontdoor.get("top_events") or [])[:normalized_limit]
        if not latest_high_value_events:
            latest_high_value_events = list(frontdoor.get("priority_queue") or [])[:normalized_limit]
        if not latest_high_value_events:
            latest_high_value_events = _iter_bundle_events(frontdoor)[:normalized_limit]
        worker_backlog = _load_worker_backlog(db_path)
        followup_queue = [
            _compact_event_for_cockpit(item)
            for item in list(frontdoor.get("followup_queue") or [])[:normalized_limit]
        ]
        watch_queue = [
            _compact_event_for_cockpit(item)
            for item in list(frontdoor.get("watch_queue") or [])[:normalized_limit]
        ]
        summary = {
            **dict(summary),
            "followup_count": len(followup_queue),
            "watch_count": len(watch_queue),
        }
        merge_health = {
            "status": "attention" if worker_backlog["dead_letter_count"] > 0 or summary["duplicate_candidate_count"] > 0 else "healthy",
            "recent_manual_merge_count": _count_recent_manual_merges(db_path),
            "open_duplicate_count": int(summary["duplicate_candidate_count"]),
            "zombie_duplicate_count": int(summary.get("zombie_duplicate_count") or 0),
            "duplicate_reconciliation": duplicate_reconciliation,
            "zombie_candidate_ids": list(duplicate_reconciliation.get("zombie_candidate_ids") or []),
            "zombie_samples": list(duplicate_reconciliation.get("zombie_samples") or [])[:normalized_limit],
            "suggested_merge_count": int(
                sum(1 for item in suggestions if str(item.get("recommended_action") or "") == "merge")
            ),
            "dead_letter_count": int(worker_backlog["dead_letter_count"]),
        }
        return {
            "status": str(frontdoor.get("status") or "ok"),
            "surface": "world_intelligence_frontdoor",
            "write_mode": "read_only",
            "window": dict(frontdoor.get("window") or {}),
            "summary": summary,
            "duplicate_candidates": duplicate_candidates,
            "suggestions": suggestions,
            "worker_backlog": worker_backlog,
            "latest_high_value_events": latest_high_value_events,
            "followup_queue": followup_queue,
            "watch_queue": watch_queue,
            "category_views_compact": list(frontdoor.get("category_views_compact") or [])[: max(normalized_limit * 2, normalized_limit)],
            "merge_health": merge_health,
        }
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return _build_unavailable_frontdoor_bundle(
            {
                **dict(frontdoor),
                "status": "degraded",
                "reason": "world_intelligence_schema_not_ready",
            }
        )


def _compact_event_for_cockpit(item: dict) -> dict:
    return {
        "event_id": str(item.get("event_id") or ""),
        "title_cn": str(item.get("title_cn") or ""),
        "title_original": str(item.get("title_original") or ""),
        "summary_cn": str(item.get("event_overview") or item.get("summary_cn") or "")[:220],
        "main_category": str(item.get("main_category") or ""),
        "importance_judgement": str(item.get("importance_judgement") or ""),
        "frontdoor_state": str(item.get("frontdoor_state") or ""),
        "governance_state": str(item.get("governance_state") or ""),
        "event_version": int(item.get("event_version") or 1),
        "source_count": int(item.get("source_count") or 0),
        "last_material_update_at": str(item.get("last_material_update_at") or ""),
    }


def _normalize_zombie_filter(value: str) -> str:
    normalized = str(value or "include").strip().lower()
    if normalized in {"only", "zombie_only", "zombies_only"}:
        return "only"
    if normalized in {"exclude", "active", "non_zombie", "non_zombies"}:
        return "exclude"
    return "include"


def build_world_intelligence_maintenance_candidates_bundle(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    limit: int = 5,
    zombie_filter: str = "include",
) -> dict:
    frontdoor = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=since_hours,
        now=now,
    )
    status = str(frontdoor.get("status") or "ok")
    if status != "ok":
        return _build_unavailable_world_intelligence_maintenance_candidates_bundle(
            status=status,
            reason=str(frontdoor.get("reason") or "world_intelligence_db_not_initialized"),
            window=dict(frontdoor.get("window") or {}),
        )
    normalized_limit = max(int(limit or 5), 1)
    try:
        duplicate_candidates = list_world_intel_duplicate_candidates(
            db_path,
            status="open",
            limit=normalized_limit,
            zombie_filter=zombie_filter,
        )
        with connect_world_intelligence_db(db_path, read_only=True) as conn:
            suggestions = _load_suggested_governance_suggestion_samples(conn, limit=normalized_limit)
            worker_backlog = _load_world_intelligence_worker_backlog_with_failures(conn)
            dead_letter_candidates = _load_dead_letter_candidate_samples(conn, limit=normalized_limit)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return _build_unavailable_world_intelligence_maintenance_candidates_bundle(
            status="degraded",
            reason="world_intelligence_schema_not_ready",
            window=dict(frontdoor.get("window") or {}),
        )
    low_signal_unread_candidates = [
        _build_world_intelligence_event_candidate(item, candidate_kind="low_signal_unread")
        for item in list(frontdoor.get("watch_queue") or [])
        if str(item.get("frontdoor_state") or "") == "未读"
        and str(item.get("suppression_reason") or "").startswith("low_signal")
    ][:normalized_limit]
    followup_worthy_candidates = [
        _build_world_intelligence_event_candidate(item, candidate_kind="followup_worthy")
        for item in list(frontdoor.get("followup_queue") or [])
    ][:normalized_limit]
    recommended_actions = _build_world_intelligence_maintenance_recommended_actions(
        duplicate_candidates=duplicate_candidates,
        suggestions=suggestions,
        low_signal_unread_candidates=low_signal_unread_candidates,
        followup_worthy_candidates=followup_worthy_candidates,
        worker_backlog=worker_backlog,
        dead_letter_candidates=dead_letter_candidates,
    )
    return {
        "status": "ok",
        "surface": "world_intelligence_maintenance_candidates",
        "write_mode": "read_only",
        "window": dict(frontdoor.get("window") or {}),
        "summary": {
            "duplicate_candidate_count": len(duplicate_candidates),
            "suggestion_count": len(suggestions),
            "low_signal_unread_count": len(low_signal_unread_candidates),
            "followup_worthy_count": len(followup_worthy_candidates),
            "pending_worker_count": int(worker_backlog.get("pending_count") or 0),
            "failed_worker_count": int(worker_backlog.get("failed_count") or 0),
                "dead_letter_count": int(worker_backlog.get("dead_letter_count") or 0),
                "zombie_filter": _normalize_zombie_filter(zombie_filter),
            },
        "duplicate_candidates_open": duplicate_candidates,
        "governance_suggestions_suggested": suggestions,
        "low_signal_unread_candidates": low_signal_unread_candidates,
        "followup_worthy_candidates": followup_worthy_candidates,
        "dead_letter_candidates": dead_letter_candidates,
        "worker_backlog": worker_backlog,
        "recommended_actions": recommended_actions,
    }


def _iter_bundle_events(bundle: dict) -> list[dict]:
    seen: set[str] = set()
    ordered: list[dict] = []
    for event in list(bundle.get("priority_queue") or []):
        _append_event_once(ordered, seen, event)
    for category in list(bundle.get("category_views") or []):
        for event in list(category.get("events") or []):
            _append_event_once(ordered, seen, event)
    for event in list(bundle.get("read_archive") or []):
        _append_event_once(ordered, seen, event)
    for event in list(bundle.get("top_events") or []):
        _append_event_once(ordered, seen, event)
    return ordered


def _append_event_once(ordered: list[dict], seen: set[str], event: dict) -> None:
    event_id = str(event.get("event_id") or "")
    if not event_id or event_id in seen:
        return
    seen.add(event_id)
    ordered.append(dict(event))


def _load_frontdoor_bundle_summary(db_path: str) -> dict[str, int]:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*),
                SUM(CASE WHEN COALESCE(governance_state, 'stable') = 'stable' THEN 1 ELSE 0 END),
                SUM(CASE WHEN COALESCE(governance_state, 'stable') = 'provisional' THEN 1 ELSE 0 END),
                SUM(CASE WHEN COALESCE(governance_state, 'stable') = 'merged' THEN 1 ELSE 0 END)
            FROM world_intel_events
            """
        ).fetchone()
        raw_item_count = conn.execute("SELECT COUNT(*) FROM world_intel_raw_items").fetchone()[0]
        suggestion_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_governance_suggestions WHERE status = 'suggested'"
        ).fetchone()[0]
    duplicate_reconciliation = inspect_world_intel_duplicate_candidate_reconciliation(db_path)
    return {
        "raw_item_count": int(raw_item_count or 0),
        "event_count": int((row or [0, 0, 0, 0])[0] or 0),
        "stable_count": int((row or [0, 0, 0, 0])[1] or 0),
        "provisional_count": int((row or [0, 0, 0, 0])[2] or 0),
        "merged_count": int((row or [0, 0, 0, 0])[3] or 0),
        "duplicate_candidate_count": int(duplicate_reconciliation.get("active_open_duplicate_count") or 0),
        "zombie_duplicate_count": int(duplicate_reconciliation.get("zombie_duplicate_count") or 0),
        "suggestion_count": int(suggestion_count or 0),
    }


def _load_worker_backlog(db_path: str) -> dict[str, int]:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
            FROM world_intel_governance_jobs
            """
        ).fetchone()
    return {
        "pending_count": int((row or [0, 0, 0])[0] or 0),
        "claimed_count": int((row or [0, 0, 0])[1] or 0),
        "dead_letter_count": int((row or [0, 0, 0])[2] or 0),
    }


def _load_world_intelligence_worker_backlog_with_failures(conn) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
        FROM world_intel_governance_jobs
        """
    ).fetchone()
    return {
        "pending_count": int((row or [0, 0, 0, 0])[0] or 0),
        "claimed_count": int((row or [0, 0, 0, 0])[1] or 0),
        "failed_count": int((row or [0, 0, 0, 0])[2] or 0),
        "dead_letter_count": int((row or [0, 0, 0, 0])[3] or 0),
    }


def _count_recent_manual_merges(db_path: str) -> int:
    try:
        with connect_world_intelligence_db(db_path, read_only=True) as conn:
            return int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM world_intel_manual_corrections
                    WHERE operation_type = 'merge'
                    """
                ).fetchone()[0]
                or 0
            )
    except sqlite3.OperationalError:
        return 0


def _build_unavailable_frontdoor_bundle(frontdoor: dict) -> dict:
    return {
        "status": str(frontdoor.get("status") or "unavailable"),
        "reason": str(frontdoor.get("reason") or "world_intelligence_db_not_initialized"),
        "surface": "world_intelligence_frontdoor",
        "write_mode": "read_only",
        "window": dict(frontdoor.get("window") or {}),
        "summary": {
            "raw_item_count": 0,
            "event_count": 0,
            "stable_count": 0,
            "provisional_count": 0,
            "merged_count": 0,
            "duplicate_candidate_count": 0,
            "suggestion_count": 0,
            "followup_count": 0,
            "watch_count": 0,
        },
        "duplicate_candidates": [],
        "suggestions": [],
        "worker_backlog": {"pending_count": 0, "claimed_count": 0, "dead_letter_count": 0},
        "latest_high_value_events": [],
        "merge_health": {
            "status": "unavailable",
            "recent_manual_merge_count": 0,
            "open_duplicate_count": 0,
            "suggested_merge_count": 0,
            "dead_letter_count": 0,
        },
    }


def _build_unavailable_world_intelligence_maintenance_candidates_bundle(
    *,
    status: str,
    reason: str,
    window: dict,
) -> dict:
    return {
        "status": status,
        "reason": reason,
        "surface": "world_intelligence_maintenance_candidates",
        "write_mode": "read_only",
        "window": dict(window or {}),
        "summary": {
            "duplicate_candidate_count": 0,
            "suggestion_count": 0,
            "low_signal_unread_count": 0,
            "followup_worthy_count": 0,
            "pending_worker_count": 0,
            "failed_worker_count": 0,
            "dead_letter_count": 0,
        },
        "duplicate_candidates_open": [],
        "governance_suggestions_suggested": [],
        "low_signal_unread_candidates": [],
        "followup_worthy_candidates": [],
        "dead_letter_candidates": [],
        "worker_backlog": {
            "pending_count": 0,
            "claimed_count": 0,
            "failed_count": 0,
            "dead_letter_count": 0,
        },
        "recommended_actions": [],
    }


def _load_open_duplicate_candidate_samples(conn, *, limit: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            c.candidate_id,
            c.source_event_id,
            c.target_event_id,
            c.score,
            c.reason_json,
            c.status,
            c.updated_at,
            COALESCE(source_event.title_cn, '') AS source_title_cn,
            COALESCE(target_event.title_cn, '') AS target_title_cn,
            COALESCE(source_event.merged_into_event_id, '') AS source_merged_into,
            COALESCE(target_event.merged_into_event_id, '') AS target_merged_into
        FROM world_intel_duplicate_candidates c
        LEFT JOIN world_intel_events source_event ON source_event.event_id = c.source_event_id
        LEFT JOIN world_intel_events target_event ON target_event.event_id = c.target_event_id
        WHERE c.status = 'open'
        ORDER BY c.updated_at DESC, c.candidate_id DESC
        LIMIT ?
        """,
        (max(int(limit or 5), 1),),
    ).fetchall()
    items: list[dict] = []
    for row in rows:
        items.append(
            {
                "candidate_id": str(row[0] or ""),
                "source_event_id": str(row[1] or ""),
                "target_event_id": str(row[2] or ""),
                "score": float(row[3] or 0.0),
                "reason": _json_loads_safe(str(row[4] or "")),
                "status": str(row[5] or ""),
                "updated_at": str(row[6] or ""),
                "source_title_cn": str(row[7] or ""),
                "target_title_cn": str(row[8] or ""),
                "source_merged_into": str(row[9] or ""),
                "target_merged_into": str(row[10] or ""),
            }
        )
    return items


def _load_suggested_governance_suggestion_samples(conn, *, limit: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            suggestion_id,
            subject_type,
            subject_id,
            recommended_action,
            reason,
            status,
            generator,
            updated_at
        FROM world_intel_governance_suggestions
        WHERE status = 'suggested'
        ORDER BY updated_at DESC, suggestion_id DESC
        LIMIT ?
        """,
        (max(int(limit or 5), 1),),
    ).fetchall()
    return [
        {
            "suggestion_id": str(row[0] or ""),
            "subject_type": str(row[1] or ""),
            "subject_id": str(row[2] or ""),
            "recommended_action": str(row[3] or ""),
            "reason": str(row[4] or ""),
            "status": str(row[5] or ""),
            "generator": str(row[6] or ""),
            "updated_at": str(row[7] or ""),
        }
        for row in rows
    ]


def _load_dead_letter_candidate_samples(conn, *, limit: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            j.job_id,
            j.event_id,
            COALESCE(e.title_cn, '') AS title_cn,
            COALESCE(j.last_error, '') AS last_error,
            COALESCE(j.updated_at, j.created_at, '') AS last_failed_at
        FROM world_intel_governance_jobs j
        LEFT JOIN world_intel_events e ON e.event_id = j.event_id
        WHERE j.job_status = 'dead_letter'
        ORDER BY COALESCE(j.updated_at, j.created_at, '') DESC, j.job_id DESC
        LIMIT ?
        """,
        (max(int(limit or 5), 1),),
    ).fetchall()
    return [
        {
            "job_id": str(row[0] or ""),
            "event_id": str(row[1] or ""),
            "title_cn": str(row[2] or ""),
            "last_error": str(row[3] or ""),
            "last_failed_at": str(row[4] or ""),
        }
        for row in rows
    ]


def _build_world_intelligence_event_candidate(event: dict, *, candidate_kind: str) -> dict:
    suppression_reason = str(event.get("suppression_reason") or "")
    followup_reason = (
        "source_count_or_timeline_updates_threshold"
        if bool(event.get("is_followup_worthy"))
        else ""
    )
    return {
        "candidate_kind": candidate_kind,
        "event_id": str(event.get("event_id") or ""),
        "title_cn": str(event.get("title_cn") or ""),
        "main_category": str(event.get("main_category") or ""),
        "frontdoor_state": str(event.get("frontdoor_state") or ""),
        "importance_judgement": str(event.get("importance_judgement") or ""),
        "source_count": int(event.get("source_count") or 0),
        "timeline_updates_count": int(event.get("timeline_updates_count") or 0),
        "suppression_reason": suppression_reason,
        "followup_reason": followup_reason,
    }


def _build_world_intelligence_maintenance_recommended_actions(
    *,
    duplicate_candidates: list[dict],
    suggestions: list[dict],
    low_signal_unread_candidates: list[dict],
    followup_worthy_candidates: list[dict],
    worker_backlog: dict[str, int],
    dead_letter_candidates: list[dict],
) -> list[dict]:
    actions: list[dict] = []
    if duplicate_candidates:
        actions.append(
            {
                "action_name": "review_duplicate_candidates",
                "suggested_tool": "world_intelligence_maintenance_candidates_bundle",
                "reason": f"open_duplicate_candidates={len(duplicate_candidates)}",
            }
        )
    if suggestions:
        actions.append(
            {
                "action_name": "review_governance_suggestions",
                "suggested_tool": "world_intelligence_maintenance_candidates_bundle",
                "reason": f"suggested_governance_actions={len(suggestions)}",
            }
        )
    if low_signal_unread_candidates:
        actions.append(
            {
                "action_name": "prepare_low_signal_cleanup_preview",
                "suggested_tool": "world_intelligence_maintenance_candidates_bundle",
                "reason": f"low_signal_unread_candidates={len(low_signal_unread_candidates)}",
            }
        )
    if followup_worthy_candidates:
        actions.append(
            {
                "action_name": "preserve_followup_worthy_events",
                "suggested_tool": "world_intelligence_maintenance_candidates_bundle",
                "reason": f"followup_worthy_candidates={len(followup_worthy_candidates)}",
            }
        )
    if int(worker_backlog.get("pending_count") or 0) > 0 or dead_letter_candidates:
        actions.append(
            {
                "action_name": "inspect_worker_backlog",
                "suggested_tool": "world_intelligence_maintenance_candidates_bundle",
                "reason": (
                    "pending_worker_count="
                    f"{int(worker_backlog.get('pending_count') or 0)},dead_letter_count="
                    f"{int(worker_backlog.get('dead_letter_count') or 0)}"
                ),
            }
        )
    return actions


def _json_loads_safe(raw_value: str) -> dict:
    try:
        loaded = json.loads(str(raw_value or "{}") or "{}")
    except json.JSONDecodeError:
        return {}
    return dict(loaded) if isinstance(loaded, dict) else {}
