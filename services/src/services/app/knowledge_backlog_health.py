"""Read-only backlog health for the knowledge pipeline."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sqlite3
from typing import Any

from services.sqlite_runtime import DEFAULT_BUSY_TIMEOUT_MS


def build_knowledge_backlog_health(db_path: str, *, now: str | None = None) -> dict[str, Any]:
    """Summarize knowledge_inbox and index backlog without mutating the database."""
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    cutoff = _format_dt(now_dt - timedelta(minutes=15))
    now_value = _format_dt(now_dt)
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.execute(f"PRAGMA busy_timeout={int(DEFAULT_BUSY_TIMEOUT_MS)}")
    except sqlite3.Error:
        return _empty_health(status="unavailable", bottleneck_stage="database")
    try:
        queues = {
            "extract": _stage_queue(conn, column="extract_status", ready_sql="1=1", now=now_value, cutoff=cutoff),
            "triage": _stage_queue(conn, column="triage_status", ready_sql="extract_status = 'done'", now=now_value, cutoff=cutoff),
            "write": _stage_queue(
                conn,
                column="write_status",
                ready_sql="triage_status = 'done' AND route_decision IN ('knowledge', 'review')",
                now=now_value,
                cutoff=cutoff,
            ),
            "index": _index_queue(conn, now=now_value),
        }
        recent_failures = _recent_failures(conn)
    finally:
        conn.close()
    summary = {
        "pending_count": sum(int(item.get("pending_count") or 0) for item in queues.values()),
        "claimed_count": sum(int(item.get("claimed_count") or 0) for item in queues.values()),
        "retry_count": sum(int(item.get("retry_count") or 0) for item in queues.values()),
        "failed_count": sum(int(item.get("failed_count") or 0) for item in queues.values()),
        "dead_letter_count": sum(int(item.get("dead_letter_count") or 0) for item in queues.values()),
        "stale_claimed_count": sum(int(item.get("stale_claimed_count") or 0) for item in queues.values()),
    }
    return {
        "status": _overall_status(queues),
        "bottleneck_stage": _pick_bottleneck(queues),
        "queues": queues,
        "summary": summary,
        "recent_failures": recent_failures,
    }


def _stage_queue(conn: sqlite3.Connection, *, column: str, ready_sql: str, now: str, cutoff: str) -> dict[str, Any]:
    row = _safe_row(
        conn,
        f"""
        SELECT
            SUM(CASE WHEN {column} = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN {column} = 'processing' THEN 1 ELSE 0 END),
            SUM(CASE WHEN {column} = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN {column} = 'dead_letter' THEN 1 ELSE 0 END),
            MIN(CASE WHEN {column} IN ('pending', 'failed') THEN created_at ELSE NULL END),
            SUM(CASE WHEN {column} = 'done' AND updated_at >= ? THEN 1 ELSE 0 END),
            SUM(CASE WHEN {column} = 'processing' AND claimed_at <> '' AND claimed_at < ? THEN 1 ELSE 0 END)
        FROM knowledge_inbox
        WHERE ingest_status = 'received'
          AND ({ready_sql})
        """,
        (cutoff, cutoff),
    )
    return _queue_payload(
        pending=row[0],
        claimed=row[1],
        retry=row[2],
        dead=row[3],
        oldest_at=row[4],
        throughput=row[5],
        stale=row[6],
        now=now,
    )


def _index_queue(conn: sqlite3.Connection, *, now: str) -> dict[str, Any]:
    dirty_row = _safe_row(
        conn,
        """
        SELECT COUNT(*), MIN(dirty_since)
        FROM knowledge_index_dirty
        """,
    )
    failed_row = _safe_row(
        conn,
        """
        SELECT COUNT(*), MIN(updated_at)
        FROM knowledge_objects
        WHERE COALESCE(index_sync_status, '') = 'failed'
        """,
    )
    pending_count = int(dirty_row[0] or 0)
    failed_count = int(failed_row[0] or 0)
    return {
        "pending_count": pending_count,
        "claimed_count": 0,
        "retry_count": failed_count,
        "failed_count": failed_count,
        "dead_letter_count": 0,
        "oldest_pending_age_minutes": _age_minutes(str(dirty_row[1] or failed_row[1] or ""), now=now),
        "throughput_last_15m": 0,
        "backlog_trend": "blocked" if failed_count else ("growing" if pending_count else "draining"),
        "stale_claimed_count": 0,
    }


def _queue_payload(
    *,
    pending: Any,
    claimed: Any,
    retry: Any,
    dead: Any,
    oldest_at: Any,
    throughput: Any,
    stale: Any,
    now: str,
) -> dict[str, Any]:
    pending_count = int(pending or 0)
    throughput_count = int(throughput or 0)
    dead_count = int(dead or 0)
    return {
        "pending_count": pending_count,
        "claimed_count": int(claimed or 0),
        "retry_count": int(retry or 0),
        "failed_count": int(retry or 0),
        "dead_letter_count": dead_count,
        "oldest_pending_age_minutes": _age_minutes(str(oldest_at or ""), now=now),
        "throughput_last_15m": throughput_count,
        "backlog_trend": _trend(pending_count=pending_count, throughput=throughput_count, dead_count=dead_count),
        "stale_claimed_count": int(stale or 0),
    }


def _empty_health(*, status: str, bottleneck_stage: str) -> dict[str, Any]:
    return {
        "status": status,
        "bottleneck_stage": bottleneck_stage,
        "queues": {},
        "summary": {
            "pending_count": 0,
            "claimed_count": 0,
            "retry_count": 0,
            "failed_count": 0,
            "dead_letter_count": 0,
            "stale_claimed_count": 0,
        },
        "recent_failures": [],
    }


def _overall_status(queues: dict[str, dict[str, Any]]) -> str:
    if any(int(item.get("dead_letter_count") or 0) > 0 for item in queues.values()):
        return "blocked"
    if any(int(item.get("stale_claimed_count") or 0) > 0 for item in queues.values()):
        return "attention"
    if any(int(item.get("pending_count") or 0) > 0 or int(item.get("retry_count") or 0) > 0 for item in queues.values()):
        return "attention"
    return "healthy"


def _pick_bottleneck(queues: dict[str, dict[str, Any]]) -> str:
    ranked = sorted(
        queues.items(),
        key=lambda item: (
            int(item[1].get("dead_letter_count") or 0) * 1000
            + int(item[1].get("stale_claimed_count") or 0) * 100
            + int(item[1].get("pending_count") or 0)
            + int(item[1].get("retry_count") or 0)
        ),
        reverse=True,
    )
    if not ranked:
        return "none"
    top = ranked[0]
    if (
        int(top[1].get("pending_count") or 0) <= 0
        and int(top[1].get("retry_count") or 0) <= 0
        and int(top[1].get("dead_letter_count") or 0) <= 0
        and int(top[1].get("stale_claimed_count") or 0) <= 0
    ):
        return "none"
    return str(top[0])


def _recent_failures(conn: sqlite3.Connection, *, limit: int = 5) -> list[dict[str, Any]]:
    rows = _safe_rows(
        conn,
        """
        SELECT
            CASE
                WHEN extract_status IN ('failed', 'dead_letter') THEN 'extract'
                WHEN triage_status IN ('failed', 'dead_letter') THEN 'triage'
                WHEN write_status IN ('failed', 'dead_letter') THEN 'write'
                ELSE 'unknown'
            END AS stage,
            title,
            source_type,
            source_item_id,
            last_error,
            updated_at
        FROM knowledge_inbox
        WHERE last_error <> ''
          AND (
              extract_status IN ('failed', 'dead_letter')
              OR triage_status IN ('failed', 'dead_letter')
              OR write_status IN ('failed', 'dead_letter')
          )
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    )
    failures: list[dict[str, Any]] = []
    for row in rows:
        failures.append(
            {
                "stage": str(row[0] or "unknown"),
                "title": _truncate(str(row[1] or ""), 80),
                "source_type": str(row[2] or ""),
                "source_item_id": str(row[3] or ""),
                "last_error": _truncate(str(row[4] or ""), 160),
                "updated_at": str(row[5] or ""),
            }
        )
    return failures


def _trend(*, pending_count: int, throughput: int, dead_count: int) -> str:
    if dead_count > 0:
        return "blocked"
    if pending_count <= 0:
        return "draining"
    if throughput <= 0:
        return "growing"
    if pending_count > throughput * 4:
        return "growing"
    if pending_count > throughput:
        return "stable"
    return "draining"


def _safe_row(conn: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...]:
    try:
        row = conn.execute(query, params).fetchone()
    except sqlite3.Error:
        row = None
    return tuple(row or (0, 0, 0, 0, "", 0, 0))


def _safe_rows(conn: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    try:
        rows = conn.execute(query, params).fetchall()
    except sqlite3.Error:
        rows = []
    return [tuple(row) for row in rows]


def _truncate(value: str, max_chars: int) -> str:
    normalized = " ".join(str(value or "").split())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max(max_chars - 1, 0)].rstrip() + "…"


def _age_minutes(value: str, *, now: str) -> int:
    dt = _parse_dt(value)
    now_dt = _parse_dt(now)
    if dt is None or now_dt is None:
        return 0
    return max(int((now_dt - dt).total_seconds() // 60), 0)


def _parse_dt(value: str | None) -> datetime | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_dt(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
