"""FreshRSS readback for successfully consumed world intelligence items."""

from __future__ import annotations

import logging
from typing import Any

from services.app.world_intelligence_freshrss_adapter import resolve_freshrss_config
from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    format_dt,
    init_world_intelligence_tables,
)
from services.freshrss.client import get_auth_token
from services.freshrss.marker import mark_article_as_read

logger = logging.getLogger(__name__)


def mark_consumed_freshrss_items_read(
    db_path: str,
    *,
    raw_items: list[dict[str, Any]],
    event_id: str,
    processor_run_id: str,
    now=None,
) -> dict[str, int]:
    """Mark FreshRSS articles as read once they have a durable event destination."""
    init_world_intelligence_tables(db_path)
    selected_event_id = str(event_id or "").strip()
    if not selected_event_id:
        return {"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0}

    candidates = []
    for item in list(raw_items or []):
        raw_payload = dict(item.get("raw_payload") or {})
        freshrss_article_id = str(raw_payload.get("freshrss_id") or "").strip()
        source_item_id = str(item.get("source_item_id") or "").strip()
        if not freshrss_article_id or not source_item_id:
            continue
        candidates.append(
            {
                "source_name": str(item.get("source_name") or item.get("source_type") or ""),
                "source_item_id": source_item_id,
                "story_key": str(item.get("story_key") or "").strip(),
                "freshrss_article_id": freshrss_article_id,
            }
        )

    if not candidates:
        return {"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0}

    config = resolve_freshrss_config()
    timestamp = format_dt(now)
    if not config["base_url"] or not config["user"] or not config["password"]:
        for candidate in candidates:
            _upsert_consumption_audit(
                db_path,
                source_name=candidate["source_name"],
                source_item_id=candidate["source_item_id"],
                story_key=candidate["story_key"],
                freshrss_article_id=candidate["freshrss_article_id"],
                event_id=selected_event_id,
                processor_run_id=processor_run_id,
                mark_status="skipped_config",
                marked_read_at="",
                last_error="FRESHRSS_BASE_URL/USER/PASSWORD not set",
                now=timestamp,
            )
        return {
            "candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": 0,
            "skipped_count": len(candidates),
        }

    try:
        token = get_auth_token(config["base_url"], config["user"], config["password"])
    except Exception as exc:  # noqa: BLE001
        error_text = str(exc)
        for candidate in candidates:
            _upsert_consumption_audit(
                db_path,
                source_name=candidate["source_name"],
                source_item_id=candidate["source_item_id"],
                story_key=candidate["story_key"],
                freshrss_article_id=candidate["freshrss_article_id"],
                event_id=selected_event_id,
                processor_run_id=processor_run_id,
                mark_status="failed",
                marked_read_at="",
                last_error=error_text,
                now=timestamp,
            )
        return {
            "candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
            "skipped_count": 0,
        }

    marked_count = 0
    failed_count = 0
    skipped_count = 0
    for candidate in candidates:
        existing = _load_consumption_audit(
            db_path,
            source_name=candidate["source_name"],
            source_item_id=candidate["source_item_id"],
        )
        if str(existing.get("mark_status") or "") == "marked":
            skipped_count += 1
            continue
        try:
            mark_article_as_read(
                config["base_url"],
                token,
                candidate["freshrss_article_id"],
            )
            _upsert_consumption_audit(
                db_path,
                source_name=candidate["source_name"],
                source_item_id=candidate["source_item_id"],
                story_key=candidate["story_key"],
                freshrss_article_id=candidate["freshrss_article_id"],
                event_id=selected_event_id,
                processor_run_id=processor_run_id,
                mark_status="marked",
                marked_read_at=timestamp,
                last_error="",
                now=timestamp,
            )
            marked_count += 1
        except Exception as exc:  # noqa: BLE001
            _upsert_consumption_audit(
                db_path,
                source_name=candidate["source_name"],
                source_item_id=candidate["source_item_id"],
                story_key=candidate["story_key"],
                freshrss_article_id=candidate["freshrss_article_id"],
                event_id=selected_event_id,
                processor_run_id=processor_run_id,
                mark_status="failed",
                marked_read_at="",
                last_error=str(exc),
                now=timestamp,
            )
            failed_count += 1
            logger.warning(
                "world_intel_freshrss_readback_failed source_item_id=%s error=%s",
                candidate["source_item_id"],
                exc,
            )
    return {
        "candidate_count": len(candidates),
        "marked_count": marked_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
    }


def retry_failed_freshrss_readback(
    db_path: str,
    *,
    limit: int = 50,
    now=None,
) -> dict[str, int | str]:
    """Retry failed FreshRSS readback rows without touching the main processing state."""
    init_world_intelligence_tables(db_path)
    candidates = _list_failed_consumption_rows(db_path, limit=max(1, int(limit)))
    if not candidates:
        return {
            "status": "ok",
            "retry_candidate_count": 0,
            "retried_count": 0,
            "marked_count": 0,
            "failed_count": 0,
        }

    config = resolve_freshrss_config()
    timestamp = format_dt(now)
    if not config["base_url"] or not config["user"] or not config["password"]:
        for candidate in candidates:
            _upsert_consumption_audit(
                db_path,
                source_name=str(candidate.get("source_name") or ""),
                source_item_id=str(candidate.get("source_item_id") or ""),
                story_key=str(candidate.get("story_key") or ""),
                freshrss_article_id=str(candidate.get("freshrss_article_id") or ""),
                event_id=str(candidate.get("event_id") or ""),
                processor_run_id=str(candidate.get("processor_run_id") or ""),
                mark_status="failed",
                marked_read_at="",
                last_error="FRESHRSS_BASE_URL/USER/PASSWORD not set",
                now=timestamp,
            )
        return {
            "status": "ok",
            "retry_candidate_count": len(candidates),
            "retried_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
        }

    try:
        token = get_auth_token(config["base_url"], config["user"], config["password"])
    except Exception as exc:  # noqa: BLE001
        error_text = str(exc)
        for candidate in candidates:
            _upsert_consumption_audit(
                db_path,
                source_name=str(candidate.get("source_name") or ""),
                source_item_id=str(candidate.get("source_item_id") or ""),
                story_key=str(candidate.get("story_key") or ""),
                freshrss_article_id=str(candidate.get("freshrss_article_id") or ""),
                event_id=str(candidate.get("event_id") or ""),
                processor_run_id=str(candidate.get("processor_run_id") or ""),
                mark_status="failed",
                marked_read_at="",
                last_error=error_text,
                now=timestamp,
            )
        return {
            "status": "ok",
            "retry_candidate_count": len(candidates),
            "retried_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
        }

    marked_count = 0
    failed_count = 0
    for candidate in candidates:
        try:
            mark_article_as_read(
                config["base_url"],
                token,
                str(candidate.get("freshrss_article_id") or ""),
            )
            _upsert_consumption_audit(
                db_path,
                source_name=str(candidate.get("source_name") or ""),
                source_item_id=str(candidate.get("source_item_id") or ""),
                story_key=str(candidate.get("story_key") or ""),
                freshrss_article_id=str(candidate.get("freshrss_article_id") or ""),
                event_id=str(candidate.get("event_id") or ""),
                processor_run_id=str(candidate.get("processor_run_id") or ""),
                mark_status="marked",
                marked_read_at=timestamp,
                last_error="",
                now=timestamp,
            )
            marked_count += 1
        except Exception as exc:  # noqa: BLE001
            _upsert_consumption_audit(
                db_path,
                source_name=str(candidate.get("source_name") or ""),
                source_item_id=str(candidate.get("source_item_id") or ""),
                story_key=str(candidate.get("story_key") or ""),
                freshrss_article_id=str(candidate.get("freshrss_article_id") or ""),
                event_id=str(candidate.get("event_id") or ""),
                processor_run_id=str(candidate.get("processor_run_id") or ""),
                mark_status="failed",
                marked_read_at="",
                last_error=str(exc),
                now=timestamp,
            )
            failed_count += 1
    return {
        "status": "ok",
        "retry_candidate_count": len(candidates),
        "retried_count": len(candidates),
        "marked_count": marked_count,
        "failed_count": failed_count,
    }


def _load_consumption_audit(
    db_path: str,
    *,
    source_name: str,
    source_item_id: str,
) -> dict[str, str]:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT mark_status, marked_read_at, last_error
            FROM world_intel_freshrss_consumption
            WHERE source_name = ? AND source_item_id = ?
            """,
            (source_name, source_item_id),
        ).fetchone()
    if row is None:
        return {}
    return {
        "mark_status": str(row[0] or ""),
        "marked_read_at": str(row[1] or ""),
        "last_error": str(row[2] or ""),
    }


def _list_failed_consumption_rows(
    db_path: str,
    *,
    limit: int,
) -> list[dict[str, str]]:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                source_name,
                source_item_id,
                story_key,
                freshrss_article_id,
                event_id,
                processor_run_id
            FROM world_intel_freshrss_consumption
            WHERE mark_status = 'failed'
            ORDER BY updated_at DESC, source_item_id ASC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [
        {
            "source_name": str(row[0] or ""),
            "source_item_id": str(row[1] or ""),
            "story_key": str(row[2] or ""),
            "freshrss_article_id": str(row[3] or ""),
            "event_id": str(row[4] or ""),
            "processor_run_id": str(row[5] or ""),
        }
        for row in rows
    ]


def _upsert_consumption_audit(
    db_path: str,
    *,
    source_name: str,
    source_item_id: str,
    story_key: str,
    freshrss_article_id: str,
    event_id: str,
    processor_run_id: str,
    mark_status: str,
    marked_read_at: str,
    last_error: str,
    now: str,
) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_freshrss_consumption (
                source_name,
                source_item_id,
                story_key,
                freshrss_article_id,
                event_id,
                processor_run_id,
                mark_status,
                marked_read_at,
                last_error,
                created_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, source_item_id) DO UPDATE SET
                story_key = excluded.story_key,
                freshrss_article_id = excluded.freshrss_article_id,
                event_id = excluded.event_id,
                processor_run_id = excluded.processor_run_id,
                mark_status = excluded.mark_status,
                marked_read_at = excluded.marked_read_at,
                last_error = excluded.last_error,
                updated_at = excluded.updated_at
            """,
            (
                source_name,
                source_item_id,
                story_key,
                freshrss_article_id,
                event_id,
                processor_run_id,
                mark_status,
                marked_read_at,
                last_error,
                now,
                now,
            ),
        )
        conn.commit()
