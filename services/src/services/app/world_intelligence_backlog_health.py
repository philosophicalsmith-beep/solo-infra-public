"""Read-only backlog health for the world intelligence pipeline."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from services.app.intelligence.ingest import connect_world_intelligence_db


def build_world_intelligence_backlog_health(db_path: str, *, now: str | None = None) -> dict[str, Any]:
    """Summarize raw-item and governance backlog without mutating the database."""
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    cutoff = _format_dt(now_dt - timedelta(minutes=15))
    now_value = _format_dt(now_dt)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        raw_queue = _raw_item_queue(conn, now=now_value, cutoff=cutoff)
        governance_queue = _governance_queue(conn, now=now_value, cutoff=cutoff)
        observation_windows = _observation_windows(conn, now=now_dt)
        provisional_count = _safe_scalar(
            conn,
            """
            SELECT COUNT(*)
            FROM world_intel_events
            WHERE COALESCE(governance_state, '') = 'provisional'
            """,
        )
    queues = {
        "raw_items": raw_queue,
        "governance": governance_queue,
        "provisional_events": {
            "pending_count": provisional_count,
            "claimed_count": 0,
            "retry_count": 0,
            "dead_letter_count": 0,
            "oldest_pending_age_minutes": 0,
            "throughput_last_15m": 0,
            "backlog_trend": "stable" if provisional_count else "draining",
        },
    }
    bottleneck_stage = _pick_bottleneck(queues)
    status = _overall_status(queues)
    return {
        "status": status,
        "bottleneck_stage": bottleneck_stage,
        "queues": queues,
        "summary": {
            "pending_count": sum(int(item.get("pending_count") or 0) for item in queues.values()),
            "claimed_count": sum(int(item.get("claimed_count") or 0) for item in queues.values()),
            "retry_count": sum(int(item.get("retry_count") or 0) for item in queues.values()),
            "dead_letter_count": sum(int(item.get("dead_letter_count") or 0) for item in queues.values()),
        },
        "observation_windows": observation_windows,
        "observation_policy": {
            "cadence": ["T0", "T+15m", "T+30m"],
            "p2_if": "pending is steadily draining and dead_letter/readback failures do not grow",
            "p1_if": "pending stays above threshold or grows across observation windows",
        },
    }


def _raw_item_queue(conn, *, now: str, cutoff: str) -> dict[str, Any]:
    row = _safe_row(
        conn,
        """
        SELECT
            SUM(CASE WHEN process_state IN ('pending', 'failed') THEN 1 ELSE 0 END),
            SUM(CASE WHEN process_state = 'claimed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN process_state = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN process_state = 'dead_letter' THEN 1 ELSE 0 END),
            MIN(CASE WHEN process_state IN ('pending', 'failed') THEN created_at ELSE NULL END),
            SUM(CASE WHEN process_state = 'processed' AND updated_at >= ? THEN 1 ELSE 0 END)
        FROM world_intel_raw_items
        """,
        (cutoff,),
    )
    return _queue_payload(
        pending=row[0],
        claimed=row[1],
        retry=row[2],
        dead=row[3],
        oldest_at=row[4],
        throughput=row[5],
        now=now,
    )


def _governance_queue(conn, *, now: str, cutoff: str) -> dict[str, Any]:
    row = _safe_row(
        conn,
        """
        SELECT
            SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'pending' AND attempt_count > 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END),
            MIN(CASE WHEN job_status = 'pending' THEN created_at ELSE NULL END),
            SUM(CASE WHEN job_status = 'done' AND updated_at >= ? THEN 1 ELSE 0 END)
        FROM world_intel_governance_jobs
        """,
        (cutoff,),
    )
    return _queue_payload(
        pending=row[0],
        claimed=row[1],
        retry=row[2],
        dead=row[3],
        oldest_at=row[4],
        throughput=row[5],
        now=now,
    )


def _observation_windows(conn, *, now: datetime) -> dict[str, Any]:
    windows: dict[str, Any] = {}
    for minutes in (15, 30):
        cutoff = _format_dt(now - timedelta(minutes=minutes))
        windows[f"last_{minutes}m"] = {
            "raw_processed_count": _safe_scalar(
                conn,
                """
                SELECT COUNT(*)
                FROM world_intel_raw_items
                WHERE process_state = 'processed' AND processed_at >= ?
                """,
                (cutoff,),
            ),
            "governance_done_count": _safe_scalar(
                conn,
                """
                SELECT COUNT(*)
                FROM world_intel_governance_jobs
                WHERE job_status = 'done' AND updated_at >= ?
                """,
                (cutoff,),
            ),
            "readback_marked_count": _safe_scalar(
                conn,
                """
                SELECT COUNT(*)
                FROM world_intel_freshrss_consumption
                WHERE mark_status = 'marked' AND marked_read_at >= ?
                """,
                (cutoff,),
            ),
            "readback_failed_count": _safe_scalar(
                conn,
                """
                SELECT COUNT(*)
                FROM world_intel_freshrss_consumption
                WHERE mark_status = 'failed' AND updated_at >= ?
                """,
                (cutoff,),
            ),
        }
    return windows


def _queue_payload(
    *,
    pending: Any,
    claimed: Any,
    retry: Any,
    dead: Any,
    oldest_at: Any,
    throughput: Any,
    now: str,
) -> dict[str, Any]:
    pending_count = int(pending or 0)
    claimed_count = int(claimed or 0)
    retry_count = int(retry or 0)
    dead_count = int(dead or 0)
    throughput_count = int(throughput or 0)
    return {
        "pending_count": pending_count,
        "claimed_count": claimed_count,
        "retry_count": retry_count,
        "dead_letter_count": dead_count,
        "oldest_pending_age_minutes": _age_minutes(str(oldest_at or ""), now=now),
        "throughput_last_15m": throughput_count,
        "backlog_trend": _trend(pending_count=pending_count, throughput=throughput_count, dead_count=dead_count),
    }


def _overall_status(queues: dict[str, dict[str, Any]]) -> str:
    if any(int(item.get("dead_letter_count") or 0) > 0 for item in queues.values()):
        return "blocked"
    if any(int(item.get("pending_count") or 0) > 0 or int(item.get("retry_count") or 0) > 0 for item in queues.values()):
        return "attention"
    return "healthy"


def _pick_bottleneck(queues: dict[str, dict[str, Any]]) -> str:
    ranked = sorted(
        queues.items(),
        key=lambda item: (
            int(item[1].get("dead_letter_count") or 0) * 1000
            + int(item[1].get("pending_count") or 0)
            + int(item[1].get("retry_count") or 0)
        ),
        reverse=True,
    )
    if not ranked:
        return "none"
    if int(ranked[0][1].get("pending_count") or 0) <= 0 and int(ranked[0][1].get("dead_letter_count") or 0) <= 0:
        return "none"
    return str(ranked[0][0])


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


def _safe_row(conn, query: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...]:
    try:
        row = conn.execute(query, params).fetchone()
    except Exception:
        row = None
    return tuple(row or (0, 0, 0, 0, "", 0))


def _safe_scalar(conn, query: str, params: tuple[Any, ...] = ()) -> int:
    try:
        row = conn.execute(query, params).fetchone()
    except Exception:
        row = None
    return int((row[0] if row else 0) or 0)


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
