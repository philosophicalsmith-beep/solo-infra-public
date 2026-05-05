"""World intelligence raw ingest storage helpers."""

from __future__ import annotations

from datetime import timedelta
import json
import logging
import re
import sqlite3
from typing import Any

from services.app.intelligence.config import (
    DEFAULT_INACTIVE_EVENT_RETENTION_DAYS,
    DEFAULT_MAX_PROCESS_ATTEMPTS,
    DEFAULT_RAW_ITEM_RETENTION_DAYS,
    DEFAULT_STALE_CLAIM_MINUTES,
)
from services.app.world_intelligence_models import (
    assess_title_signal,
    build_story_key,
    canonical_domain,
    dumps_json,
    format_dt,
    is_rough_authority_source,
    normalize_text,
    parse_dt,
    stable_source_item_id,
)

from services.app.intelligence.schema import (
    WORLD_INTEL_SCHEMA_NAME as WORLD_INTEL_SCHEMA_NAME,
    WORLD_INTEL_SCHEMA_VERSION as WORLD_INTEL_SCHEMA_VERSION,
    WORLD_INTEL_SQLITE_BUSY_TIMEOUT_MS as WORLD_INTEL_SQLITE_BUSY_TIMEOUT_MS,
    _SCHEMA_INIT_DONE as _SCHEMA_INIT_DONE,
    configure_world_intelligence_connection as configure_world_intelligence_connection,
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)

logger = logging.getLogger(__name__)
def normalize_bocha_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    fetched_at = format_dt()
    for row in rows:
        url = str(row.get("url", "") or "").strip()
        title = normalize_text(row.get("title"))
        published_at = format_dt(parse_dt(str(row.get("published_at", "") or ""), fallback=parse_dt(fetched_at)))
        normalized.append(
            {
                "source_item_id": str(row.get("id") or stable_source_item_id("bocha", url, title, published_at)),
                "source_type": "bocha",
                "title_original": title,
                "snippet_original": normalize_text(row.get("snippet") or row.get("summary")),
                "url": url,
                "publisher": normalize_text(row.get("publisher") or canonical_domain(url)),
                "language": normalize_text(row.get("language") or "unknown"),
                "published_at": published_at,
                "fetched_at": fetched_at,
                "raw_payload": dict(row),
            }
        )
    return normalized
def record_world_intel_raw_items(
    db_path: str,
    *,
    run_id: str,
    source_name: str,
    items: list[dict[str, Any]],
    batch_id: str = "",
    query_text: str = "",
    status: str = "ok",
    raw_metadata: dict[str, Any] | None = None,
) -> int:
    init_world_intelligence_tables(db_path)
    started_at = format_dt()
    normalized_items = list(items or [])
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_raw_fetch_runs (
                run_id, source_name, query_text, status, item_count, started_at, finished_at, raw_metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                source_name = excluded.source_name,
                query_text = excluded.query_text,
                status = excluded.status,
                item_count = excluded.item_count,
                finished_at = excluded.finished_at,
                raw_metadata_json = excluded.raw_metadata_json
            """,
            (
                run_id,
                source_name,
                query_text,
                status,
                len(normalized_items),
                started_at,
                started_at,
                dumps_json(raw_metadata or {}),
            ),
        )
        inserted = 0
        for item in normalized_items:
            derived_story_key = build_story_key(
                title=str(item.get("title_original") or ""),
                url=str(item.get("url") or ""),
                published_at=str(item.get("published_at") or ""),
                publisher=str(item.get("publisher") or ""),
                raw_payload=dict(item.get("raw_payload") or {}),
            )
            source_item_id = str(item.get("source_item_id") or stable_source_item_id(
                str(item.get("source_type") or source_name),
                str(item.get("url") or ""),
                str(item.get("title_original") or ""),
                str(item.get("published_at") or ""),
            ))
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO world_intel_raw_items (
                    source_name,
                    source_item_id,
                    run_id,
                    batch_id,
                    source_type,
                    url,
                    domain,
                    story_key,
                    title_original,
                    snippet_original,
                    publisher,
                    language,
                    published_at,
                    fetched_at,
                    process_state,
                    process_attempts,
                    claimed_at,
                    claimed_by,
                    processed_at,
                    processor_run_id,
                    last_error,
                    raw_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_name,
                    source_item_id,
                    run_id,
                    str(batch_id or item.get("batch_id") or ""),
                    str(item.get("source_type") or source_name),
                    str(item.get("url") or ""),
                    canonical_domain(str(item.get("url") or ""), publisher=str(item.get("publisher") or "")),
                    derived_story_key,
                    str(item.get("title_original") or ""),
                    str(item.get("snippet_original") or ""),
                    str(item.get("publisher") or ""),
                    str(item.get("language") or ""),
                    str(item.get("published_at") or ""),
                    str(item.get("fetched_at") or started_at),
                    "pending",
                    0,
                    "",
                    "",
                    "",
                    "",
                    "",
                    dumps_json(item.get("raw_payload") or {}),
                ),
            )
            inserted += int(cursor.rowcount > 0)
        conn.commit()
    return inserted


def persist_world_intel_fetch_run(
    db_path: str,
    *,
    run_id: str,
    source_name: str,
    query_text: str = "",
    status: str = "ok",
    item_count: int = 0,
    started_at: str | None = None,
    finished_at: str | None = None,
    raw_metadata: dict[str, Any] | None = None,
) -> None:
    init_world_intelligence_tables(db_path)
    effective_started_at = str(started_at or format_dt())
    effective_finished_at = str(finished_at or effective_started_at)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_raw_fetch_runs (
                run_id, source_name, query_text, status, item_count, started_at, finished_at, raw_metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                source_name = excluded.source_name,
                query_text = excluded.query_text,
                status = excluded.status,
                item_count = excluded.item_count,
                finished_at = excluded.finished_at,
                raw_metadata_json = excluded.raw_metadata_json
            """,
            (
                run_id,
                source_name,
                query_text,
                status,
                int(item_count),
                effective_started_at,
                effective_finished_at,
                dumps_json(raw_metadata or {}),
            ),
        )
        conn.commit()


def latest_world_intel_fetch_finished_at(db_path: str, *, source_name: str) -> str:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT finished_at
            FROM world_intel_raw_fetch_runs
            WHERE source_name = ?
              AND status NOT IN ('skipped_interval', 'skipped')
            ORDER BY finished_at DESC
            LIMIT 1
            """,
            (source_name,),
        ).fetchone()
    return str(row[0] or "") if row else ""


def get_world_intel_source_state(
    db_path: str,
    *,
    source_name: str,
    state_key: str,
) -> str | None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT value
            FROM world_intel_source_state
            WHERE source_name = ? AND state_key = ?
            """,
            (source_name, state_key),
        ).fetchone()
    return str(row[0] or "") if row else None


def set_world_intel_source_state(
    db_path: str,
    *,
    source_name: str,
    state_key: str,
    value: str,
    now=None,
) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_source_state (
                source_name, state_key, value, updated_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(source_name, state_key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (source_name, state_key, str(value or ""), format_dt(now)),
        )
        conn.commit()


def list_world_intel_raw_items(
    db_path: str,
    *,
    window_start: str,
    window_end: str,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                source_name,
                source_item_id,
                run_id,
                batch_id,
                source_type,
                url,
                domain,
                story_key,
                title_original,
                snippet_original,
                publisher,
                language,
                published_at,
                fetched_at,
                process_state,
                process_attempts,
                claimed_at,
                claimed_by,
                processed_at,
                processor_run_id,
                last_error,
                raw_payload_json
            FROM world_intel_raw_items
            WHERE COALESCE(NULLIF(published_at, ''), fetched_at) >= ?
              AND COALESCE(NULLIF(published_at, ''), fetched_at) < ?
            ORDER BY COALESCE(NULLIF(published_at, ''), fetched_at) DESC, url ASC
            """,
            (window_start, window_end),
        ).fetchall()
    return [
        {
            "source_name": row[0],
            "source_item_id": row[1],
            "run_id": row[2],
            "batch_id": row[3],
            "source_type": row[4],
            "url": row[5],
            "domain": row[6],
            "story_key": row[7],
            "title_original": row[8],
            "snippet_original": row[9],
            "publisher": row[10],
            "language": row[11],
            "published_at": row[12],
            "fetched_at": row[13],
            "process_state": row[14],
            "process_attempts": row[15],
            "claimed_at": row[16],
            "claimed_by": row[17],
            "processed_at": row[18],
            "processor_run_id": row[19],
            "last_error": row[20],
            "raw_payload": json.loads(row[21] or "{}"),
        }
        for row in rows
    ]


def upsert_world_intel_source_batch(
    db_path: str,
    *,
    source_name: str,
    batch_id: str,
    status: str,
    raw_item_count: int = 0,
    inserted_raw_count: int = 0,
    metadata: dict[str, Any] | None = None,
    last_error: str = "",
) -> None:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        existing = conn.execute(
            """
            SELECT discovered_at
            FROM world_intel_source_batches
            WHERE source_name = ? AND batch_id = ?
            """,
            (source_name, batch_id),
        ).fetchone()
        existing_discovered_at = str(existing[0] or "") if existing else ""
        discovered_at = existing_discovered_at or timestamp
        conn.execute(
            """
            INSERT INTO world_intel_source_batches (
                source_name, batch_id, status, discovered_at, import_started_at, import_finished_at,
                raw_item_count, inserted_raw_count, metadata_json, last_error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, batch_id) DO UPDATE SET
                status = excluded.status,
                import_started_at = excluded.import_started_at,
                import_finished_at = excluded.import_finished_at,
                raw_item_count = MAX(world_intel_source_batches.raw_item_count, excluded.raw_item_count),
                inserted_raw_count = MAX(world_intel_source_batches.inserted_raw_count, excluded.inserted_raw_count),
                metadata_json = excluded.metadata_json,
                last_error = excluded.last_error
            """,
                (
                    source_name,
                    batch_id,
                    status,
                    discovered_at,
                    timestamp if status in {"discovered", "failed"} else existing_discovered_at,
                    timestamp if status in {"imported", "duplicate"} else "",
                    int(raw_item_count),
                int(inserted_raw_count),
                dumps_json(metadata or {}),
                last_error,
            ),
        )
        conn.commit()


def get_world_intel_source_batch(db_path: str, *, source_name: str, batch_id: str) -> dict[str, Any] | None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT source_name, batch_id, status, raw_item_count, inserted_raw_count, metadata_json, last_error
            FROM world_intel_source_batches
            WHERE source_name = ? AND batch_id = ?
            """,
            (source_name, batch_id),
        ).fetchone()
    if row is None:
        return None
    return {
        "source_name": row[0],
        "batch_id": row[1],
        "status": row[2],
        "raw_item_count": int(row[3] or 0),
        "inserted_raw_count": int(row[4] or 0),
        "metadata": json.loads(row[5] or "{}"),
        "last_error": str(row[6] or ""),
    }


def _list_claimable_story_keys_with_conn(
    conn: sqlite3.Connection,
    *,
    limit: int,
    timestamp: str,
    window_start: str | None,
    window_end: str | None,
    max_process_attempts: int,
) -> list[str]:
    normalized_limit = max(1, int(limit))
    effective_window_end = _processing_window_end_with_future_buffer(window_end)
    rows = conn.execute(
        """
        SELECT story_key, title_original, publisher, url,
               COALESCE(NULLIF(published_at, ''), fetched_at) AS item_time,
               source_item_id, process_attempts
        FROM world_intel_raw_items
        WHERE process_state = 'pending' AND story_key <> ''
          AND COALESCE(process_attempts, 0) < ?
          AND COALESCE(NULLIF(next_retry_at, ''), ?) <= ?
          AND (
            ? IS NULL
            OR COALESCE(NULLIF(published_at, ''), fetched_at) >= ?
            OR fetched_at >= ?
          )
          AND (? IS NULL OR COALESCE(NULLIF(published_at, ''), fetched_at) < ?)
        ORDER BY COALESCE(NULLIF(published_at, ''), fetched_at) ASC, source_item_id ASC
        """,
        (
            max(1, int(max_process_attempts)),
            timestamp,
            timestamp,
            window_start,
            window_start,
            window_start,
            effective_window_end,
            effective_window_end,
        ),
    ).fetchall()
    story_buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        story_key = str(row[0] or "")
        if not story_key:
            continue
        bucket = story_buckets.setdefault(
            story_key,
            {
                "story_key": story_key,
                "titles": [],
                "source_identities": set(),
                "authority_source_identities": set(),
                "oldest_time": str(row[4] or ""),
                "source_item_id": str(row[5] or ""),
                "max_attempts": 0,
            },
        )
        bucket["titles"].append(str(row[1] or ""))
        identity = canonical_domain(str(row[3] or ""), publisher=str(row[2] or ""))
        if identity:
            bucket["source_identities"].add(identity)
        if is_rough_authority_source(publisher=str(row[2] or ""), url=str(row[3] or "")) and identity:
            bucket["authority_source_identities"].add(identity)
        if str(row[4] or "") < str(bucket.get("oldest_time") or row[4] or ""):
            bucket["oldest_time"] = str(row[4] or "")
            bucket["source_item_id"] = str(row[5] or "")
        bucket["max_attempts"] = max(int(bucket.get("max_attempts") or 0), int(row[6] or 0))

    ordered = sorted(
        story_buckets.values(),
        key=lambda bucket: (
            -_claimable_story_priority(bucket),
            str(bucket.get("oldest_time") or ""),
            str(bucket.get("source_item_id") or ""),
        ),
    )
    return [str(bucket["story_key"]) for bucket in ordered[:normalized_limit]]


def _claimable_story_priority(bucket: dict[str, Any]) -> int:
    source_count = len(set(bucket.get("source_identities") or set()))
    authority_count = len(set(bucket.get("authority_source_identities") or set()))
    title_signal = 0
    for title in list(bucket.get("titles") or []):
        if str(assess_title_signal(str(title or "")).get("level") or "") == "strong":
            title_signal = 1
            break
    retry_penalty = min(3, int(bucket.get("max_attempts") or 0))
    return source_count * 10 + authority_count * 8 + title_signal * 2 - retry_penalty


def list_claimable_world_intel_story_keys(
    db_path: str,
    *,
    limit: int,
    processor_run_id: str,
    window_start: str | None = None,
    window_end: str | None = None,
    now: str | None = None,
    max_process_attempts: int = DEFAULT_MAX_PROCESS_ATTEMPTS,
) -> list[str]:
    init_world_intelligence_tables(db_path)
    del processor_run_id
    timestamp = str(now or format_dt())
    with connect_world_intelligence_db(db_path) as conn:
        return _list_claimable_story_keys_with_conn(
            conn,
            limit=limit,
            timestamp=timestamp,
            window_start=window_start,
            window_end=window_end,
            max_process_attempts=max_process_attempts,
        )


def claim_specific_world_intel_story_keys(
    db_path: str,
    *,
    story_keys: list[str],
    processor_run_id: str,
    now: str | None = None,
    max_process_attempts: int = DEFAULT_MAX_PROCESS_ATTEMPTS,
) -> list[str]:
    init_world_intelligence_tables(db_path)
    timestamp = str(now or format_dt())
    claimed_story_keys: list[str] = []
    deduped_story_keys: list[str] = []
    for story_key in list(story_keys or []):
        normalized_story_key = str(story_key or "").strip()
        if not normalized_story_key or normalized_story_key in deduped_story_keys:
            continue
        deduped_story_keys.append(normalized_story_key)
    with connect_world_intelligence_db(db_path) as conn:
        for story_key in deduped_story_keys:
            conn.execute(
                """
                UPDATE world_intel_raw_items
                SET
                    process_state = 'claimed',
                    process_attempts = COALESCE(process_attempts, 0) + 1,
                    claimed_at = ?,
                    claimed_by = ?,
                    processor_run_id = ?,
                    last_attempted_at = ?
                WHERE story_key = ?
                  AND process_state = 'pending'
                  AND COALESCE(process_attempts, 0) < ?
                  AND COALESCE(NULLIF(next_retry_at, ''), ?) <= ?
                """,
                (
                    timestamp,
                    processor_run_id,
                    processor_run_id,
                    timestamp,
                    story_key,
                    max(1, int(max_process_attempts)),
                    timestamp,
                    timestamp,
                ),
            )
            changed = conn.execute("SELECT changes()").fetchone()
            if int((changed or [0])[0] or 0) > 0:
                claimed_story_keys.append(story_key)
        conn.commit()
    return claimed_story_keys


def claim_world_intel_story_keys(
    db_path: str,
    *,
    limit: int,
    processor_run_id: str,
    window_start: str | None = None,
    window_end: str | None = None,
    now: str | None = None,
    max_process_attempts: int = DEFAULT_MAX_PROCESS_ATTEMPTS,
) -> list[str]:
    init_world_intelligence_tables(db_path)
    timestamp = str(now or format_dt())
    with connect_world_intelligence_db(db_path) as conn:
        story_keys = _list_claimable_story_keys_with_conn(
            conn,
            limit=limit,
            timestamp=timestamp,
            window_start=window_start,
            window_end=window_end,
            max_process_attempts=max_process_attempts,
        )
    return claim_specific_world_intel_story_keys(
        db_path,
        story_keys=story_keys,
        processor_run_id=processor_run_id,
        now=timestamp,
        max_process_attempts=max_process_attempts,
    )


def list_world_intel_story_raw_items(
    db_path: str,
    *,
    story_key: str,
    window_start: str,
    window_end: str,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    effective_window_end = _processing_window_end_with_future_buffer(window_end)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                source_name,
                source_item_id,
                run_id,
                batch_id,
                source_type,
                url,
                domain,
                story_key,
                title_original,
                snippet_original,
                publisher,
                language,
                published_at,
                fetched_at,
                process_state,
                process_attempts,
                claimed_at,
                claimed_by,
                processed_at,
                processor_run_id,
                last_error,
                next_retry_at,
                last_error_kind,
                last_attempted_at,
                raw_payload_json
            FROM world_intel_raw_items
            WHERE story_key = ?
              AND (
                  (COALESCE(NULLIF(published_at, ''), fetched_at) >= ?
                   AND COALESCE(NULLIF(published_at, ''), fetched_at) < ?)
                  OR fetched_at >= ?
              )
            ORDER BY COALESCE(NULLIF(published_at, ''), fetched_at) DESC, url ASC
            """,
            (story_key, window_start, effective_window_end, window_start),
        ).fetchall()
    return [
        {
            "source_name": row[0],
            "source_item_id": row[1],
            "run_id": row[2],
            "batch_id": row[3],
            "source_type": row[4],
            "url": row[5],
            "domain": row[6],
            "story_key": row[7],
            "title_original": row[8],
            "snippet_original": row[9],
            "publisher": row[10],
            "language": row[11],
            "published_at": row[12],
            "fetched_at": row[13],
            "process_state": row[14],
            "process_attempts": row[15],
            "claimed_at": row[16],
            "claimed_by": row[17],
            "processed_at": row[18],
            "processor_run_id": row[19],
            "last_error": row[20],
            "next_retry_at": row[21],
            "last_error_kind": row[22],
            "last_attempted_at": row[23],
            "raw_payload": json.loads(row[24] or "{}"),
        }
        for row in rows
    ]


def _processing_window_end_with_future_buffer(window_end: str | None) -> str | None:
    # Some upstream feeds can legitimately stamp published_at slightly past the
    # processor window end. Claim and subsequent story-item reads must use the
    # same buffered upper bound, or the processor can claim a story key and then
    # read back zero raw items for it.
    if not window_end:
        return window_end
    return format_dt(parse_dt(window_end) + timedelta(minutes=30))


def mark_world_intel_story_processed(
    db_path: str,
    *,
    story_key: str,
    processor_run_id: str,
) -> None:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt()
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET
                process_state = 'processed',
                processed_at = ?,
                processor_run_id = ?,
                last_error = '',
                next_retry_at = '',
                last_error_kind = '',
                last_attempted_at = ?,
                claimed_at = '',
                claimed_by = ''
            WHERE story_key = ? AND process_state = 'claimed' AND claimed_by = ?
            """,
            (timestamp, processor_run_id, timestamp, story_key, processor_run_id),
        )
        conn.commit()


def release_world_intel_story_claim(
    db_path: str,
    *,
    story_key: str,
    processor_run_id: str,
    now: str | None = None,
    reason: str = "soft_deadline_requeued",
    error_kind: str = "processor_deadline",
    retry_after_seconds: int | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = str(now or format_dt())
    next_retry_at = ""
    normalized_retry_after = max(int(retry_after_seconds or 0), 0)
    if normalized_retry_after > 0:
        next_retry_at = format_dt(parse_dt(timestamp) + timedelta(seconds=normalized_retry_after))
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT MAX(COALESCE(process_attempts, 0))
            FROM world_intel_raw_items
            WHERE story_key = ? AND process_state = 'claimed' AND claimed_by = ?
            """,
            (story_key, processor_run_id),
        ).fetchone()
        attempt_count = int(row[0] or 0)
        restored_attempt_count = max(0, attempt_count - 1)
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET
                process_state = 'pending',
                process_attempts = CASE
                    WHEN COALESCE(process_attempts, 0) > 0 THEN COALESCE(process_attempts, 0) - 1
                    ELSE 0
                END,
                claimed_at = '',
                claimed_by = '',
                processor_run_id = '',
                last_error = ?,
                next_retry_at = ?,
                last_error_kind = ?,
                last_attempted_at = ?
            WHERE story_key = ? AND process_state = 'claimed' AND claimed_by = ?
            """,
            (
                str(reason or "soft_deadline_requeued"),
                next_retry_at,
                str(error_kind or "processor_deadline"),
                timestamp,
                story_key,
                processor_run_id,
            ),
        )
        changed = conn.execute("SELECT changes()").fetchone()
        conn.commit()
    released = int((changed or [0])[0] or 0) > 0
    return {
        "story_key": story_key,
        "status": "pending" if released else "unchanged",
        "released": released,
        "process_attempts": restored_attempt_count if released else attempt_count,
        "last_error": str(reason or "soft_deadline_requeued"),
        "last_error_kind": str(error_kind or "processor_deadline"),
        "next_retry_at": next_retry_at if released else "",
    }


def mark_world_intel_story_failed(
    db_path: str,
    *,
    story_key: str,
    processor_run_id: str,
    error_message: str,
    error_kind: str = "other",
    retry_after_seconds: int | None = None,
    max_process_attempts: int = DEFAULT_MAX_PROCESS_ATTEMPTS,
    now: str | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = str(now or format_dt())
    next_retry_at = ""
    normalized_retry_after = max(int(retry_after_seconds or 0), 0)
    if normalized_retry_after > 0:
        next_retry_at = format_dt(parse_dt(timestamp) + timedelta(seconds=normalized_retry_after))
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT MAX(COALESCE(process_attempts, 0))
            FROM world_intel_raw_items
            WHERE story_key = ? AND process_state = 'claimed' AND claimed_by = ?
            """,
            (story_key, processor_run_id),
        ).fetchone()
        attempt_count = int((row[0] or 0))
        final_state = "dead_letter" if attempt_count >= max(1, int(max_process_attempts)) else "failed"
        effective_retry_at = ""
        if final_state != "dead_letter":
            effective_retry_at = next_retry_at or timestamp
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET
                process_state = ?,
                processor_run_id = ?,
                last_error = ?,
                next_retry_at = ?,
                last_error_kind = ?,
                last_attempted_at = ?,
                claimed_at = '',
                claimed_by = ''
            WHERE story_key = ? AND process_state = 'claimed' AND claimed_by = ?
            """,
            (
                final_state,
                processor_run_id,
                error_message,
                effective_retry_at,
                str(error_kind or "other"),
                timestamp,
                story_key,
                processor_run_id,
            ),
        )
        conn.commit()
    return {
        "status": final_state,
        "story_key": story_key,
        "error_kind": str(error_kind or "other"),
        "next_retry_at": effective_retry_at,
        "attempt_count": attempt_count,
    }


def count_world_intel_pending_raw_items(db_path: str) -> int:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM world_intel_raw_items WHERE process_state = 'pending'"
        ).fetchone()
    return int(row[0] or 0)


def requeue_stale_world_intel_claims(
    db_path: str,
    *,
    now=None,
    stale_after_minutes: int = DEFAULT_STALE_CLAIM_MINUTES,
    max_process_attempts: int = DEFAULT_MAX_PROCESS_ATTEMPTS,
) -> int:
    init_world_intelligence_tables(db_path)
    anchor = parse_dt(str(now)) if now else parse_dt(format_dt())
    anchor_str = format_dt(anchor)
    cutoff = format_dt(anchor - timedelta(minutes=max(1, int(stale_after_minutes))))
    with connect_world_intelligence_db(db_path) as conn:
        # 回收超时的 claimed 条目
        claimed_cursor = conn.execute(
            """
            UPDATE world_intel_raw_items
            SET
                process_state = 'pending',
                claimed_at = '',
                claimed_by = '',
                processor_run_id = '',
                last_error = 'stale_claim_requeued'
            WHERE process_state = 'claimed'
              AND claimed_at <> ''
              AND claimed_at < ?
            """,
            (cutoff,),
        )
        claimed_count = int(claimed_cursor.rowcount or 0)
        # 回收未达重试上限且超过退避窗口的 failed 条目
        # 退避窗口复用 stale_after_minutes，基于 claimed_at（即上次 claim 时间）
        failed_cursor = conn.execute(
            """
            UPDATE world_intel_raw_items
            SET
                process_state = 'pending',
                claimed_at = '',
                claimed_by = '',
                processor_run_id = '',
                next_retry_at = '',
                last_error = 'failed_retry_requeued'
            WHERE process_state = 'failed'
              AND COALESCE(process_attempts, 0) < ?
              AND (
                (next_retry_at <> '' AND next_retry_at <= ?)
                OR (next_retry_at = '' AND claimed_at <> '' AND claimed_at < ?)
              )
            """,
            (max(1, int(max_process_attempts)), anchor_str, cutoff),
        )
        failed_count = int(failed_cursor.rowcount or 0)
        conn.commit()
    return claimed_count + failed_count


def prune_world_intelligence_hot_storage(
    db_path: str,
    *,
    now=None,
    raw_retention_days: int = DEFAULT_RAW_ITEM_RETENTION_DAYS,
    inactive_event_retention_days: int = DEFAULT_INACTIVE_EVENT_RETENTION_DAYS,
) -> dict[str, int]:
    init_world_intelligence_tables(db_path)
    anchor = parse_dt(str(now)) if now else parse_dt(format_dt())
    raw_cutoff = format_dt(anchor - timedelta(days=max(1, int(raw_retention_days))))
    inactive_cutoff = format_dt(anchor - timedelta(days=max(1, int(inactive_event_retention_days))))
    with connect_world_intelligence_db(db_path) as conn:
        raw_cursor = conn.execute(
            """
            DELETE FROM world_intel_raw_items
            WHERE COALESCE(NULLIF(published_at, ''), fetched_at) < ?
            """,
            (raw_cutoff,),
        )
        stale_event_ids = [
            row[0]
            for row in conn.execute(
                """
                SELECT event_id
                FROM world_intel_events
                WHERE active_in_window = 0
                  AND COALESCE(NULLIF(last_seen_at, ''), window_end) < ?
                """,
                (inactive_cutoff,),
            ).fetchall()
        ]
        update_deleted = 0
        source_deleted = 0
        event_deleted = 0
        if stale_event_ids:
            placeholders = ",".join("?" for _ in stale_event_ids)
            update_cursor = conn.execute(
                f"DELETE FROM world_intel_event_updates WHERE event_id IN ({placeholders})",
                tuple(stale_event_ids),
            )
            source_cursor = conn.execute(
                f"DELETE FROM world_intel_event_sources WHERE event_id IN ({placeholders})",
                tuple(stale_event_ids),
            )
            event_cursor = conn.execute(
                f"DELETE FROM world_intel_events WHERE event_id IN ({placeholders})",
                tuple(stale_event_ids),
            )
            update_deleted = int(update_cursor.rowcount or 0)
            source_deleted = int(source_cursor.rowcount or 0)
            event_deleted = int(event_cursor.rowcount or 0)
        conn.commit()
    return {
        "raw_items_deleted": int(raw_cursor.rowcount or 0),
        "events_deleted": event_deleted,
        "event_updates_deleted": update_deleted,
        "event_sources_deleted": source_deleted,
    }


def compute_window(*, since_hours: int, now=None) -> tuple[str, str]:
    window_end_dt = parse_dt(format_dt(now))
    window_start_dt = window_end_dt - timedelta(hours=max(1, int(since_hours)))
    return format_dt(window_start_dt), format_dt(window_end_dt)


def _slugify(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", normalize_text(value).lower()).strip("-")
    return normalized or "global"
