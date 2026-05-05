"""World intelligence persistence helpers."""

from __future__ import annotations

from datetime import timedelta
import json
import logging
from typing import Any

from services.app.intelligence.config import (
    ATTENTION_STATE_FRESH,
    ATTENTION_STATE_SETTLED,
    ATTENTION_STATE_UPDATED,
    DEFAULT_SINCE_HOURS,
    READ_STATE_READ,
    READ_STATE_UNREAD,
)
from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_entities import extract_and_link_entities
from services.app.world_intelligence_models import dumps_json, format_dt, parse_dt

from services.app.intelligence.build_events import (
    _project_frontdoor_state,
    _sort_sources_by_priority,
    _write_world_intel_event,
)
from services.app.intelligence.build_merge import _sync_world_intel_thread_memory

logger = logging.getLogger("services.app.intelligence.build")


def load_previous_world_intel_events(
    db_path: str,
    *,
    before_window_start: str,
    since_hours: int = DEFAULT_SINCE_HOURS,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    lookback_start = format_dt(parse_dt(before_window_start) - timedelta(hours=max(1, since_hours)))
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                event_id,
                story_key,
                title_original,
                importance_judgement,
                main_category,
                topic_tags_json,
                source_count,
                rough_authority_count,
                continuity_state,
                why_included,
                read_state,
                attention_state,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                material_update_reason,
                last_read_at,
                read_version,
                window_end
            FROM world_intel_events
            WHERE window_end >= ? AND window_end < ?
            ORDER BY window_end DESC
            """,
            (lookback_start, before_window_start),
        ).fetchall()
    deduped: dict[str, dict[str, Any]] = {}
    for row in rows:
        story_key = str(row[1] or "")
        if not story_key or story_key in deduped:
            continue
        deduped[story_key] = {
            "event_id": row[0],
            "story_key": story_key,
            "title_original": row[2],
            "importance_judgement": row[3],
            "main_category": row[4],
            "topic_tags": json.loads(row[5] or "[]"),
            "source_count": int(row[6] or 0),
            "rough_authority_count": int(row[7] or 0),
            "continuity_state": row[8],
            "why_included": row[9],
            "read_state": row[10],
            "attention_state": row[11],
            "first_seen_at": row[12],
            "last_seen_at": row[13],
            "last_material_update_at": row[14],
            "material_update_reason": row[15],
            "last_read_at": row[16],
            "read_version": int(row[17] or 0),
            "window_end": row[18],
        }
    return list(deduped.values())


def load_current_world_intel_event_by_story_key(db_path: str, *, story_key: str) -> dict[str, Any] | None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                event_id,
                story_key,
                title_original,
                importance_judgement,
                main_category,
                topic_tags_json,
                source_count,
                rough_authority_count,
                continuity_state,
                why_included,
                read_state,
                attention_state,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                material_update_reason,
                last_read_at,
                read_version,
                window_end
            FROM world_intel_events
            WHERE story_key = ?
            ORDER BY last_seen_at DESC, created_at DESC
            LIMIT 1
            """,
            (story_key,),
        ).fetchone()
    if row is None:
        return None
    return {
        "event_id": row[0],
        "story_key": row[1],
        "title_original": row[2],
        "importance_judgement": row[3],
        "main_category": row[4],
        "topic_tags": json.loads(row[5] or "[]"),
        "source_count": int(row[6] or 0),
        "rough_authority_count": int(row[7] or 0),
        "continuity_state": row[8],
        "why_included": row[9],
        "read_state": row[10],
        "attention_state": row[11],
        "first_seen_at": row[12],
        "last_seen_at": row[13],
        "last_material_update_at": row[14],
        "material_update_reason": row[15],
        "last_read_at": row[16],
        "read_version": int(row[17] or 0),
        "window_end": row[18],
    }


def load_world_intel_event_by_id(db_path: str, *, event_id: str) -> dict[str, Any] | None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                event_id,
                story_key,
                title_cn,
                title_original,
                summary_cn,
                main_category,
                topic_tags_json,
                source_count,
                rough_authority_count,
                importance_judgement,
                continuity_state,
                why_included,
                classification_confidence,
                merge_confidence,
                source_mix_json,
                rank_bucket,
                rank_tuple_json,
                read_state,
                attention_state,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                material_update_reason,
                last_read_at,
                read_version,
                active_in_window,
                window_start,
                window_end,
                created_at
            FROM world_intel_events
            WHERE event_id = ?
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            return None
        sources = conn.execute(
            """
            SELECT publisher, url, source_type, published_at, title_original
            FROM world_intel_event_sources
            WHERE event_id = ?
            ORDER BY published_at DESC, url ASC
            """,
            (event_id,),
        ).fetchall()
        recent_updates = conn.execute(
            """
            SELECT update_id, story_key, update_kind, title_cn, title_original, summary_cn, created_at
            FROM world_intel_event_updates
            WHERE event_id = ?
            ORDER BY created_at DESC
            LIMIT 6
            """,
            (event_id,),
        ).fetchall()
    return {
        "event_id": row[0],
        "story_key": row[1],
        "title_cn": row[2],
        "title_original": row[3],
        "summary_cn": row[4],
        "main_category": row[5],
        "topic_tags": json.loads(row[6] or "[]"),
        "source_count": int(row[7] or 0),
        "rough_authority_count": int(row[8] or 0),
        "importance_judgement": row[9],
        "continuity_state": row[10],
        "why_included": row[11],
        "classification_confidence": float(row[12] or 0),
        "merge_confidence": float(row[13] or 0),
        "source_mix": json.loads(row[14] or "[]"),
        "rank_bucket": row[15],
        "rank_tuple": json.loads(row[16] or "[]"),
        "read_state": row[17],
        "attention_state": row[18],
        "first_seen_at": row[19],
        "last_seen_at": row[20],
        "last_material_update_at": row[21],
        "material_update_reason": row[22],
        "last_read_at": row[23],
        "read_version": int(row[24] or 0),
        "active_in_window": int(row[25] or 0),
        "window_start": row[26],
        "window_end": row[27],
        "created_at": row[28],
        "recent_updates": [
            {
                "update_id": update[0],
                "story_key": update[1],
                "update_kind": update[2],
                "title_cn": update[3],
                "title_original": update[4],
                "summary_cn": update[5],
                "created_at": update[6],
            }
            for update in recent_updates
        ],
        "sources": _sort_sources_by_priority(
            [
                {
                    "publisher": source[0],
                    "url": source[1],
                    "source_type": source[2],
                    "published_at": source[3],
                    "title_original": source[4],
                }
                for source in sources
            ]
        ),
    }


def upsert_world_intel_event(
    db_path: str,
    *,
    run_id: str,
    window_start: str,
    window_end: str,
    event: dict[str, Any],
    event_update: dict[str, Any] | None = None,
) -> None:
    init_world_intelligence_tables(db_path)
    created_at = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        current_row = conn.execute(
            """
            SELECT read_state, attention_state, first_seen_at, last_seen_at, last_material_update_at,
                   material_update_reason, last_read_at, read_version
            FROM world_intel_events
            WHERE event_id = ?
            """,
            (event["event_id"],),
        ).fetchone()
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0
            WHERE story_key = ? AND event_id <> ?
            """,
            (event["story_key"], event["event_id"]),
        )
        if current_row is not None:
            current_read_state = str(current_row[0] or READ_STATE_UNREAD)
            current_last_read_at = str(current_row[6] or "")
            current_read_version = int(current_row[7] or 0)
            incoming_read_version = int(event.get("read_version") or 0)
            preserve_human_state = current_read_version > incoming_read_version or (
                current_read_state == READ_STATE_READ and incoming_read_version <= current_read_version
            ) or bool(current_last_read_at)
            if preserve_human_state:
                event["read_state"] = current_read_state
                event["first_seen_at"] = str(current_row[2] or event.get("first_seen_at") or window_end)
                event["last_read_at"] = current_last_read_at
                event["read_version"] = current_read_version
                material_update = str(event.get("material_update_reason") or "") in {
                    "incremental_update",
                    "turning_update",
                }
                if current_read_state == READ_STATE_READ:
                    event["attention_state"] = ATTENTION_STATE_UPDATED if material_update else ATTENTION_STATE_SETTLED
                else:
                    event["attention_state"] = ATTENTION_STATE_FRESH
                event["frontdoor_state"] = _project_frontdoor_state(
                    read_state=str(event.get("read_state") or READ_STATE_UNREAD),
                    attention_state=str(event.get("attention_state") or ATTENTION_STATE_FRESH),
                )
        _write_world_intel_event(
            conn,
            event=event,
            run_id=run_id,
            window_start=window_start,
            window_end=window_end,
            created_at=created_at,
        )
        if event_update:
            conn.execute(
                """
                INSERT OR REPLACE INTO world_intel_event_updates (
                    update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                    source_count, sources_json, published_at, continuity_state, material_update_reason,
                    importance_judgement, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(event_update.get("update_id") or ""),
                    str(event_update.get("event_id") or ""),
                    str(event_update.get("story_key") or ""),
                    str(event_update.get("update_kind") or ""),
                    str(event_update.get("title_cn") or ""),
                    str(event_update.get("title_original") or ""),
                    str(event_update.get("summary_cn") or ""),
                    int(event_update.get("source_count") or 0),
                    str(event_update.get("sources_json") or "[]"),
                    str(event_update.get("published_at") or ""),
                    str(event_update.get("continuity_state") or ""),
                    str(event_update.get("material_update_reason") or ""),
                    str(event_update.get("importance_judgement") or ""),
                    str(event_update.get("created_at") or created_at),
                ),
            )
        _sync_world_intel_thread_memory(
            conn,
            event=event,
            event_update=event_update,
            now=created_at,
        )
        conn.commit()


def persist_world_intel_review_samples(
    db_path: str,
    *,
    run_id: str,
    review_queue: list[dict[str, Any]],
) -> None:
    if not review_queue:
        return
    init_world_intelligence_tables(db_path)
    created_at = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        for index, item in enumerate(review_queue):
            conn.execute(
                """
                INSERT INTO world_intel_review_samples (
                    sample_id, run_id, story_key, title_original, title_cn, summary_cn,
                    proposed_main_category, proposed_topic_tags_json, classification_confidence, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(sample_id) DO UPDATE SET
                    run_id = excluded.run_id,
                    title_cn = excluded.title_cn,
                    summary_cn = excluded.summary_cn,
                    proposed_main_category = excluded.proposed_main_category,
                    proposed_topic_tags_json = excluded.proposed_topic_tags_json,
                    classification_confidence = excluded.classification_confidence,
                    reason = excluded.reason,
                    created_at = excluded.created_at
                """,
                (
                    f"{run_id}:{index}",
                    run_id,
                    str(item.get("story_key") or ""),
                    str(item.get("title_original") or ""),
                    str(item.get("title_cn") or ""),
                    str(item.get("summary_cn") or ""),
                    str(item.get("proposed_main_category") or ""),
                    dumps_json(item.get("proposed_topic_tags") or []),
                    float(item.get("classification_confidence") or 0),
                    str(item.get("reason") or ""),
                    created_at,
                ),
            )
        conn.commit()


def mark_world_intel_events_outside_window_inactive(db_path: str, *, window_start: str) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0
            WHERE COALESCE(NULLIF(last_seen_at, ''), window_end) < ?
            """,
            (window_start,),
        )
        conn.execute(
            """
            UPDATE world_intel_thread_memory
            SET active_in_window = 0
            WHERE COALESCE(NULLIF(last_seen_at, ''), updated_at) < ?
            """,
            (window_start,),
        )
        conn.commit()


def persist_world_intel_processing_run(
    db_path: str,
    *,
    run_id: str,
    window_start: str,
    window_end: str,
    raw_item_count: int,
    event_count: int,
    review_count: int,
    source_health: str,
    status: str = "ok",
    summary: dict[str, Any],
) -> None:
    init_world_intelligence_tables(db_path)
    created_at = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_runs (
                run_id, window_start, window_end, raw_item_count, event_count, review_count,
                source_health, status, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                window_start = excluded.window_start,
                window_end = excluded.window_end,
                raw_item_count = excluded.raw_item_count,
                event_count = excluded.event_count,
                review_count = excluded.review_count,
                source_health = excluded.source_health,
                status = excluded.status,
                summary_json = excluded.summary_json,
                created_at = excluded.created_at
            """,
            (
                run_id,
                window_start,
                window_end,
                raw_item_count,
                event_count,
                review_count,
                source_health,
                str(status or "ok"),
                dumps_json(summary),
                created_at,
            ),
        )
        conn.commit()


def mark_latest_world_intel_processing_run_status(
    db_path: str,
    *,
    from_status: str = "running",
    status: str,
    summary_updates: dict[str, Any] | None = None,
    now=None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = str(now or format_dt())
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT run_id, summary_json
            FROM world_intel_runs
            WHERE status = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (str(from_status or "running"),),
        ).fetchone()
        if not row:
            return {}
        run_id = str(row[0] or "")
        summary = json.loads(row[1] or "{}")
        if summary_updates:
            summary.update(dict(summary_updates))
        conn.execute(
            """
            UPDATE world_intel_runs
            SET status = ?, summary_json = ?, created_at = ?
            WHERE run_id = ?
            """,
            (
                str(status or "ok"),
                dumps_json(summary),
                timestamp,
                run_id,
            ),
        )
        conn.commit()
    return {
        "run_id": run_id,
        "status": str(status or "ok"),
        "summary_updates": dict(summary_updates or {}),
    }


def persist_world_intel_build(
    db_path: str,
    *,
    run_id: str,
    window_start: str,
    window_end: str,
    raw_item_count: int,
    events: list[dict[str, Any]],
    review_queue: list[dict[str, Any]],
    source_health: str,
) -> None:
    init_world_intelligence_tables(db_path)
    created_at = format_dt()
    summary = {
        "raw_item_count": raw_item_count,
        "event_count": len(events),
        "review_count": len(review_queue),
        "source_health": source_health,
    }
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "DELETE FROM world_intel_event_sources WHERE event_id IN (SELECT event_id FROM world_intel_events WHERE run_id = ?)",
            (run_id,),
        )
        conn.execute("DELETE FROM world_intel_events WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM world_intel_review_samples WHERE run_id = ?", (run_id,))
        conn.execute(
            """
            INSERT INTO world_intel_runs (
                run_id, window_start, window_end, raw_item_count, event_count, review_count,
                source_health, status, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ok', ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                window_start = excluded.window_start,
                window_end = excluded.window_end,
                raw_item_count = excluded.raw_item_count,
                event_count = excluded.event_count,
                review_count = excluded.review_count,
                source_health = excluded.source_health,
                summary_json = excluded.summary_json,
                created_at = excluded.created_at
            """,
            (
                run_id,
                window_start,
                window_end,
                raw_item_count,
                len(events),
                len(review_queue),
                source_health,
                dumps_json(summary),
                created_at,
            ),
        )
        for event in events:
            conn.execute("DELETE FROM world_intel_events WHERE event_id = ?", (event["event_id"],))
            _write_world_intel_event(
                conn,
                event=event,
                run_id=run_id,
                window_start=window_start,
                window_end=window_end,
                created_at=created_at,
            )
        for index, item in enumerate(review_queue):
            conn.execute(
                """
                INSERT INTO world_intel_review_samples (
                    sample_id, run_id, story_key, title_original, title_cn, summary_cn,
                    proposed_main_category, proposed_topic_tags_json, classification_confidence, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{run_id}:{index}",
                    run_id,
                    str(item.get("story_key") or ""),
                    str(item.get("title_original") or ""),
                    str(item.get("title_cn") or ""),
                    str(item.get("summary_cn") or ""),
                    str(item.get("proposed_main_category") or ""),
                    dumps_json(item.get("proposed_topic_tags") or []),
                    float(item.get("classification_confidence") or 0),
                    str(item.get("reason") or ""),
                    created_at,
                ),
            )
        conn.commit()

    for event in events:
        try:
            extract_and_link_entities(
                db_path,
                event_id=event["event_id"],
                title_cn=str(event.get("title_cn") or ""),
                summary_cn=str(event.get("summary_cn") or ""),
            )
        except Exception:
            logger.debug("entity extraction failed for %s", event.get("event_id"), exc_info=True)
