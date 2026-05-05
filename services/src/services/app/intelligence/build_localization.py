"""World intelligence localization task helpers."""

from __future__ import annotations

from datetime import timedelta
import json
import sqlite3
from typing import Any

from services.app.intelligence.config import ATTENTION_STATE_FRESH, READ_STATE_UNREAD
from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.intelligence.inference import (
    assess_world_intelligence_localization,
    repair_world_intelligence_localization,
)
from services.app.world_intelligence_models import dumps_json, format_dt, parse_dt

from services.app.intelligence.build_events import (
    _build_localization_task,
    _project_frontdoor_state,
)
from services.app.intelligence.build_merge import (
    _apply_merge_decision,
    _enqueue_governance_job_best_effort,
    _resolve_online_merge_decision,
    _resolve_post_merge_governance_reason,
)
from services.app.intelligence.build_storage import (
    load_world_intel_event_by_id,
    persist_world_intel_review_samples,
    upsert_world_intel_event,
)


def persist_world_intel_localization_tasks(
    db_path: str,
    *,
    run_id: str,
    localization_queue: list[dict[str, Any]],
) -> None:
    if not localization_queue:
        return
    init_world_intelligence_tables(db_path)
    now = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        for item in list(localization_queue or []):
            conn.execute(
                """
                INSERT INTO world_intel_localization_tasks (
                    task_id, run_id, story_key, title_original, title_cn, summary_cn,
                    target_kind, reason, event_payload_json, review_payload_json, update_payload_json,
                    status, attempt_count, next_retry_at, last_attempt_at, last_error,
                    resolved_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, '', '', '', '', ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    run_id = excluded.run_id,
                    story_key = excluded.story_key,
                    title_original = excluded.title_original,
                    title_cn = excluded.title_cn,
                    summary_cn = excluded.summary_cn,
                    target_kind = excluded.target_kind,
                    reason = excluded.reason,
                    event_payload_json = excluded.event_payload_json,
                    review_payload_json = excluded.review_payload_json,
                    update_payload_json = excluded.update_payload_json,
                    status = 'pending',
                    updated_at = excluded.updated_at
                """,
                (
                    str(item.get("task_id") or ""),
                    run_id,
                    str(item.get("story_key") or ""),
                    str(item.get("title_original") or ""),
                    str(item.get("title_cn") or ""),
                    str(item.get("summary_cn") or ""),
                    str(item.get("target_kind") or ""),
                    str(item.get("reason") or ""),
                    dumps_json(item.get("event_payload") or {}),
                    dumps_json(item.get("review_payload") or {}),
                    dumps_json(item.get("update_payload") or {}),
                    now,
                    now,
                ),
            )
        conn.commit()


def process_due_world_intel_localization_tasks(
    db_path: str,
    *,
    run_id: str,
    now: str,
    limit: int = 12,
    assess_localization_fn=assess_world_intelligence_localization,
    repair_localization_fn=repair_world_intelligence_localization,
    persist_review_samples_fn=persist_world_intel_review_samples,
    upsert_event_fn=upsert_world_intel_event,
    retrieve_merge_candidates_fn=None,
    load_event_by_id_fn=load_world_intel_event_by_id,
    resolve_online_merge_decision_fn=_resolve_online_merge_decision,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    report = {
        "retried": 0,
        "resolved": 0,
        "failed": 0,
        "dead_letter": 0,
    }
    due_rows: list[sqlite3.Row | tuple[Any, ...]]
    with connect_world_intelligence_db(db_path) as conn:
        due_rows = conn.execute(
            """
            SELECT
                task_id, run_id, story_key, title_original, title_cn, summary_cn,
                target_kind, reason, event_payload_json, review_payload_json, update_payload_json,
                attempt_count
            FROM world_intel_localization_tasks
            WHERE status = 'pending'
              AND (next_retry_at = '' OR next_retry_at <= ?)
            ORDER BY updated_at ASC
            LIMIT ?
            """,
            (now, max(int(limit or 0), 1)),
        ).fetchall()

    for row in due_rows:
        task = {
            "task_id": str(row[0] or ""),
            "run_id": str(row[1] or ""),
            "story_key": str(row[2] or ""),
            "title_original": str(row[3] or ""),
            "title_cn": str(row[4] or ""),
            "summary_cn": str(row[5] or ""),
            "target_kind": str(row[6] or ""),
            "reason": str(row[7] or ""),
            "event_payload": json.loads(row[8] or "{}"),
            "review_payload": json.loads(row[9] or "{}"),
            "update_payload": json.loads(row[10] or "{}"),
            "attempt_count": int(row[11] or 0),
        }
        report["retried"] += 1
        repaired = repair_localization_fn(
            event={
                "title_original": task["title_original"],
                "snippet_original": task["summary_cn"],
            },
            candidate={
                "title_cn": task["title_cn"],
                "summary_cn": task["summary_cn"],
                "classification_confidence": float(
                    (task["event_payload"] or {}).get("classification_confidence")
                    or (task["review_payload"] or {}).get("classification_confidence")
                    or 0
                ),
            },
        )
        assessment = assess_localization_fn(
            title_cn=str(repaired.get("title_cn") or task["title_cn"] or ""),
            summary_cn=str(repaired.get("summary_cn") or task["summary_cn"] or ""),
        )
        if assessment["ready"]:
            _apply_localization_task_resolution(
                db_path=db_path,
                task=task,
                run_id=run_id,
                now=now,
                title_cn=str(repaired.get("title_cn") or task["title_cn"] or ""),
                summary_cn=str(repaired.get("summary_cn") or task["summary_cn"] or ""),
                persist_review_samples_fn=persist_review_samples_fn,
                upsert_event_fn=upsert_event_fn,
                retrieve_merge_candidates_fn=retrieve_merge_candidates_fn,
                load_event_by_id_fn=load_event_by_id_fn,
                resolve_online_merge_decision_fn=resolve_online_merge_decision_fn,
            )
            report["resolved"] += 1
            continue

        next_attempt = task["attempt_count"] + 1
        status = "dead_letter" if next_attempt >= 8 else "pending"
        next_retry_at = "" if status == "dead_letter" else format_dt(
            parse_dt(now) + timedelta(seconds=_resolve_localization_retry_backoff_seconds(next_attempt))
        )
        with connect_world_intelligence_db(db_path) as conn:
            conn.execute(
                """
                UPDATE world_intel_localization_tasks
                SET title_cn = ?,
                    summary_cn = ?,
                    status = ?,
                    attempt_count = ?,
                    next_retry_at = ?,
                    last_attempt_at = ?,
                    last_error = ?,
                    updated_at = ?
                WHERE task_id = ?
                """,
                (
                    str(repaired.get("title_cn") or task["title_cn"] or ""),
                    str(repaired.get("summary_cn") or task["summary_cn"] or ""),
                    status,
                    next_attempt,
                    next_retry_at,
                    now,
                    str(assessment.get("reason") or task["reason"] or ""),
                    now,
                    task["task_id"],
                ),
            )
            conn.commit()
        if status == "dead_letter":
            report["dead_letter"] += 1
        else:
            report["failed"] += 1
    return report


def repair_existing_world_intel_localization_gaps(
    db_path: str,
    *,
    run_id: str,
    now: str,
    limit_per_kind: int = 12,
    assess_localization_fn=assess_world_intelligence_localization,
    repair_localization_fn=repair_world_intelligence_localization,
    persist_localization_tasks_fn=persist_world_intel_localization_tasks,
    upsert_event_fn=upsert_world_intel_event,
    load_event_sources_fn=None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    report = {"events_scanned": 0, "reviews_scanned": 0, "updates_scanned": 0, "queued": 0, "repaired": 0}
    with connect_world_intelligence_db(db_path) as conn:
        event_rows = conn.execute(
            """
            SELECT
                event_id, story_key, window_start, window_end, title_cn, title_original, summary_cn,
                main_category, topic_tags_json, source_count, rough_authority_count, importance_judgement,
                continuity_state, why_included, classification_confidence, merge_confidence, source_mix_json,
                rank_bucket, rank_tuple_json, read_state, attention_state, first_seen_at, last_seen_at,
                last_material_update_at, material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, COALESCE(primary_geo, '')
            FROM world_intel_events
            WHERE active_in_window = 1
            ORDER BY last_seen_at DESC, created_at DESC
            LIMIT ?
            """,
            (max(int(limit_per_kind or 0), 1),),
        ).fetchall()
        review_rows = conn.execute(
            """
            SELECT sample_id, story_key, title_original, title_cn, summary_cn, proposed_main_category,
                   proposed_topic_tags_json, classification_confidence, reason, created_at
            FROM world_intel_review_samples
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (max(int(limit_per_kind or 0), 1),),
        ).fetchall()
        update_rows = conn.execute(
            """
            SELECT update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                   source_count, sources_json, published_at, continuity_state, material_update_reason,
                   importance_judgement, created_at
            FROM world_intel_event_updates
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (max(int(limit_per_kind or 0), 1),),
        ).fetchall()

    load_sources = load_event_sources_fn or _load_event_sources_for_repair

    for row in event_rows:
        report["events_scanned"] += 1
        if assess_localization_fn(title_cn=str(row[4] or ""), summary_cn=str(row[6] or ""))["ready"]:
            continue
        repaired = repair_localization_fn(
            event={"title_original": str(row[5] or ""), "snippet_original": str(row[6] or "")},
            candidate={"title_cn": str(row[4] or ""), "summary_cn": str(row[6] or ""), "classification_confidence": float(row[14] or 0)},
        )
        assessment = assess_localization_fn(
            title_cn=str(repaired.get("title_cn") or row[4] or ""),
            summary_cn=str(repaired.get("summary_cn") or row[6] or ""),
        )
        if assessment["ready"]:
            upsert_event_fn(
                db_path,
                run_id=run_id,
                window_start=str(row[2] or ""),
                window_end=str(row[3] or ""),
                event={
                    "event_id": str(row[0] or ""),
                    "story_key": str(row[1] or ""),
                    "window_start": str(row[2] or ""),
                    "window_end": str(row[3] or ""),
                    "title_cn": str(repaired.get("title_cn") or row[4] or ""),
                    "title_original": str(row[5] or ""),
                    "summary_cn": str(repaired.get("summary_cn") or row[6] or ""),
                    "main_category": str(row[7] or ""),
                    "topic_tags": json.loads(row[8] or "[]"),
                    "source_count": int(row[9] or 0),
                    "rough_authority_count": int(row[10] or 0),
                    "importance_judgement": str(row[11] or "low"),
                    "continuity_state": str(row[12] or "new"),
                    "why_included": str(row[13] or ""),
                    "classification_confidence": float(row[14] or 0),
                    "merge_confidence": float(row[15] or 0),
                    "source_mix": json.loads(row[16] or "[]"),
                    "rank_bucket": str(row[17] or "low"),
                    "rank_tuple": json.loads(row[18] or "[]"),
                    "read_state": str(row[19] or READ_STATE_UNREAD),
                    "attention_state": str(row[20] or ATTENTION_STATE_FRESH),
                    "first_seen_at": str(row[21] or now),
                    "last_seen_at": str(row[22] or now),
                    "last_material_update_at": str(row[23] or now),
                    "material_update_reason": str(row[24] or "stable_refresh"),
                    "last_read_at": str(row[25] or ""),
                    "read_version": int(row[26] or 0),
                    "active_in_window": int(row[27] or 1),
                    "window_bucket_day": str(row[28] or ""),
                    "window_bucket_week": str(row[29] or ""),
                    "window_bucket_month": str(row[30] or ""),
                    "primary_geo": str(row[31] or ""),
                    "frontdoor_state": _project_frontdoor_state(
                        read_state=str(row[19] or READ_STATE_UNREAD),
                        attention_state=str(row[20] or ATTENTION_STATE_FRESH),
                    ),
                    "sources": load_sources(db_path, event_id=str(row[0] or "")),
                },
                event_update=None,
            )
            report["repaired"] += 1
            continue
        persist_localization_tasks_fn(
            db_path,
            run_id=run_id,
            localization_queue=[
                _build_localization_task(
                    group={"story_key": str(row[1] or ""), "title_original": str(row[5] or ""), "window_end": str(row[3] or now)},
                    title_cn=str(row[4] or ""),
                    summary_cn=str(row[6] or ""),
                    target_kind="existing_event_only",
                    reason=str(assessment.get("reason") or ""),
                    event_payload={
                        "event_id": str(row[0] or ""),
                        "story_key": str(row[1] or ""),
                        "window_start": str(row[2] or ""),
                        "window_end": str(row[3] or ""),
                        "title_cn": str(row[4] or ""),
                        "title_original": str(row[5] or ""),
                        "summary_cn": str(row[6] or ""),
                        "main_category": str(row[7] or ""),
                        "topic_tags": json.loads(row[8] or "[]"),
                        "source_count": int(row[9] or 0),
                        "rough_authority_count": int(row[10] or 0),
                        "importance_judgement": str(row[11] or "low"),
                        "continuity_state": str(row[12] or "new"),
                        "why_included": str(row[13] or ""),
                        "classification_confidence": float(row[14] or 0),
                        "merge_confidence": float(row[15] or 0),
                        "source_mix": json.loads(row[16] or "[]"),
                        "rank_bucket": str(row[17] or "low"),
                        "rank_tuple": json.loads(row[18] or "[]"),
                        "read_state": str(row[19] or READ_STATE_UNREAD),
                        "attention_state": str(row[20] or ATTENTION_STATE_FRESH),
                        "first_seen_at": str(row[21] or now),
                        "last_seen_at": str(row[22] or now),
                        "last_material_update_at": str(row[23] or now),
                        "material_update_reason": str(row[24] or "stable_refresh"),
                        "last_read_at": str(row[25] or ""),
                        "read_version": int(row[26] or 0),
                        "active_in_window": 0,
                        "window_bucket_day": str(row[28] or ""),
                        "window_bucket_week": str(row[29] or ""),
                        "window_bucket_month": str(row[30] or ""),
                        "primary_geo": str(row[31] or ""),
                        "frontdoor_state": _project_frontdoor_state(
                            read_state=str(row[19] or READ_STATE_UNREAD),
                            attention_state=str(row[20] or ATTENTION_STATE_FRESH),
                        ),
                        "sources": load_sources(db_path, event_id=str(row[0] or "")),
                    },
                )
            ],
        )
        with connect_world_intelligence_db(db_path) as conn:
            conn.execute("UPDATE world_intel_events SET active_in_window = 0 WHERE event_id = ?", (str(row[0] or ""),))
            conn.commit()
        report["queued"] += 1

    for row in review_rows:
        report["reviews_scanned"] += 1
        if assess_localization_fn(title_cn=str(row[3] or ""), summary_cn=str(row[4] or ""))["ready"]:
            continue
        repaired = repair_localization_fn(
            event={"title_original": str(row[2] or ""), "snippet_original": str(row[4] or "")},
            candidate={"title_cn": str(row[3] or ""), "summary_cn": str(row[4] or ""), "classification_confidence": float(row[7] or 0)},
        )
        assessment = assess_localization_fn(
            title_cn=str(repaired.get("title_cn") or row[3] or ""),
            summary_cn=str(repaired.get("summary_cn") or row[4] or ""),
        )
        if assessment["ready"]:
            with connect_world_intelligence_db(db_path) as conn:
                conn.execute(
                    """
                    UPDATE world_intel_review_samples
                    SET title_cn = ?, summary_cn = ?
                    WHERE sample_id = ?
                    """,
                    (
                        str(repaired.get("title_cn") or row[3] or ""),
                        str(repaired.get("summary_cn") or row[4] or ""),
                        str(row[0] or ""),
                    ),
                )
                conn.commit()
            report["repaired"] += 1
            continue
        persist_localization_tasks_fn(
            db_path,
            run_id=run_id,
            localization_queue=[
                _build_localization_task(
                    group={"story_key": str(row[1] or ""), "title_original": str(row[2] or ""), "window_end": now},
                    title_cn=str(row[3] or ""),
                    summary_cn=str(row[4] or ""),
                    target_kind="review_only",
                    reason=str(assessment.get("reason") or ""),
                    review_payload={
                        "story_key": str(row[1] or ""),
                        "title_original": str(row[2] or ""),
                        "title_cn": str(row[3] or ""),
                        "summary_cn": str(row[4] or ""),
                        "proposed_main_category": str(row[5] or ""),
                        "proposed_topic_tags": json.loads(row[6] or "[]"),
                        "classification_confidence": float(row[7] or 0),
                        "reason": str(row[8] or ""),
                    },
                )
            ],
        )
        with connect_world_intelligence_db(db_path) as conn:
            conn.execute("DELETE FROM world_intel_review_samples WHERE sample_id = ?", (str(row[0] or ""),))
            conn.commit()
        report["queued"] += 1

    for row in update_rows:
        report["updates_scanned"] += 1
        if assess_localization_fn(title_cn=str(row[4] or ""), summary_cn=str(row[6] or ""))["ready"]:
            continue
        repaired = repair_localization_fn(
            event={"title_original": str(row[5] or ""), "snippet_original": str(row[6] or "")},
            candidate={"title_cn": str(row[4] or ""), "summary_cn": str(row[6] or ""), "classification_confidence": 0.0},
        )
        assessment = assess_localization_fn(
            title_cn=str(repaired.get("title_cn") or row[4] or ""),
            summary_cn=str(repaired.get("summary_cn") or row[6] or ""),
        )
        if assessment["ready"]:
            with connect_world_intelligence_db(db_path) as conn:
                conn.execute(
                    """
                    UPDATE world_intel_event_updates
                    SET title_cn = ?, summary_cn = ?
                    WHERE update_id = ?
                    """,
                    (
                        str(repaired.get("title_cn") or row[4] or ""),
                        str(repaired.get("summary_cn") or row[6] or ""),
                        str(row[0] or ""),
                    ),
                )
                conn.commit()
            report["repaired"] += 1
            continue
        persist_localization_tasks_fn(
            db_path,
            run_id=run_id,
            localization_queue=[
                _build_localization_task(
                    group={"story_key": str(row[2] or ""), "title_original": str(row[5] or ""), "window_end": str(row[13] or now)},
                    title_cn=str(row[4] or ""),
                    summary_cn=str(row[6] or ""),
                    target_kind="event_update_only",
                    reason=str(assessment.get("reason") or ""),
                    update_payload={
                        "update_id": str(row[0] or ""),
                        "event_id": str(row[1] or ""),
                        "story_key": str(row[2] or ""),
                        "update_kind": str(row[3] or ""),
                        "title_cn": str(row[4] or ""),
                        "title_original": str(row[5] or ""),
                        "summary_cn": str(row[6] or ""),
                    },
                )
            ],
        )
        report["queued"] += 1
    return report


def _apply_localization_task_resolution(
    *,
    db_path: str,
    task: dict[str, Any],
    run_id: str,
    now: str,
    title_cn: str,
    summary_cn: str,
    persist_review_samples_fn=persist_world_intel_review_samples,
    upsert_event_fn=upsert_world_intel_event,
    retrieve_merge_candidates_fn=None,
    load_event_by_id_fn=load_world_intel_event_by_id,
    resolve_online_merge_decision_fn=_resolve_online_merge_decision,
) -> None:
    target_kind = str(task.get("target_kind") or "")
    if target_kind == "review_only":
        review_payload = dict(task.get("review_payload") or {})
        review_payload["title_cn"] = title_cn
        review_payload["summary_cn"] = summary_cn
        persist_review_samples_fn(db_path, run_id=run_id, review_queue=[review_payload])
    elif target_kind == "event_update_only":
        update_payload = dict(task.get("update_payload") or {})
        with connect_world_intelligence_db(db_path) as conn:
            conn.execute(
                """
                UPDATE world_intel_event_updates
                SET title_cn = ?, summary_cn = ?
                WHERE update_id = ?
                """,
                (title_cn, summary_cn, str(update_payload.get("update_id") or "")),
            )
            conn.commit()
    elif target_kind == "existing_event_only":
        event_payload = dict(task.get("event_payload") or {})
        event_payload["title_cn"] = title_cn
        event_payload["summary_cn"] = summary_cn
        event_payload["active_in_window"] = 1
        upsert_event_fn(
            db_path,
            run_id=run_id,
            window_start=str(event_payload.get("window_start") or ""),
            window_end=str(event_payload.get("window_end") or ""),
            event=event_payload,
            event_update=None,
        )
    else:
        if retrieve_merge_candidates_fn is None:
            raise ValueError("retrieve_merge_candidates_fn is required for event localization resolution")
        event_payload = dict(task.get("event_payload") or {})
        event_payload["title_cn"] = title_cn
        event_payload["summary_cn"] = summary_cn
        candidates = retrieve_merge_candidates_fn(
            db_path,
            event=event_payload,
            window_end=str(event_payload.get("window_end") or now),
        )
        merge_decision = resolve_online_merge_decision_fn(
            event_payload,
            candidates=candidates,
        )
        target_event_id = str(merge_decision.get("target_event_id") or "")
        existing_event = load_event_by_id_fn(db_path, event_id=target_event_id) if target_event_id else None
        projection_event, event_update = _apply_merge_decision(
            event_payload,
            existing_event=existing_event,
            decision=merge_decision,
            window_end=str(event_payload.get("window_end") or now),
        )
        projection_event["governance_state"] = "provisional"
        projection_event["merged_into_event_id"] = str(projection_event.get("merged_into_event_id") or "")
        upsert_event_fn(
            db_path,
            run_id=run_id,
            window_start=str(event_payload.get("window_start") or ""),
            window_end=str(event_payload.get("window_end") or ""),
            event=projection_event,
            event_update=event_update,
        )
        _enqueue_governance_job_best_effort(
            db_path,
            story_key=str(event_payload.get("story_key") or ""),
            event_id=str(projection_event.get("event_id") or ""),
            event=event_payload,
            candidates=candidates,
            reason=_resolve_post_merge_governance_reason(merge_decision),
            now=str(event_payload.get("window_end") or now),
        )
        if target_kind == "event_and_review":
            review_payload = dict(task.get("review_payload") or {})
            review_payload["title_cn"] = title_cn
            review_payload["summary_cn"] = summary_cn
            persist_review_samples_fn(db_path, run_id=run_id, review_queue=[review_payload])

    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_localization_tasks
            SET title_cn = ?, summary_cn = ?, status = 'resolved', resolved_at = ?, updated_at = ?
            WHERE task_id = ?
            """,
            (title_cn, summary_cn, now, now, str(task.get("task_id") or "")),
        )
        conn.commit()


def _resolve_localization_retry_backoff_seconds(attempt_count: int) -> int:
    return min(300 * (2 ** max(int(attempt_count or 1) - 1, 0)), 7200)


def _load_event_sources_for_repair(db_path: str, *, event_id: str) -> list[dict[str, Any]]:
    if not event_id:
        return []
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT publisher, url, source_type, published_at, title_original
            FROM world_intel_event_sources
            WHERE event_id = ?
            ORDER BY published_at DESC, url ASC
            """,
            (event_id,),
        ).fetchall()
    return [
        {
            "publisher": str(row[0] or ""),
            "url": str(row[1] or ""),
            "source_type": str(row[2] or ""),
            "published_at": str(row[3] or ""),
            "title_original": str(row[4] or ""),
        }
        for row in rows
    ]
