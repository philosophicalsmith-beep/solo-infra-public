"""State tracking for YouTube knowledge intake V1."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sqlite3

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)

RETRYABLE_FALLBACK_REASONS = {
    "llm_read_timeout",
    "llm_connect_timeout",
    "llm_pool_timeout",
    "llm_request_timeout",
}
YOUTUBE_STATE_SCHEMA_NAME = "services.youtube.state"
YOUTUBE_STATE_SCHEMA_VERSION = 1


def init_state_db(db_path: str) -> sqlite3.Connection:
    """Initialize the local state DB for YouTube intake."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(conn, YOUTUBE_STATE_SCHEMA_NAME, YOUTUBE_STATE_SCHEMA_VERSION)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS youtube_videos (
            video_id TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            channel_name TEXT DEFAULT '',
            published_at TEXT DEFAULT '',
            description TEXT DEFAULT '',
            duration_seconds INTEGER DEFAULT 0,
            is_short INTEGER DEFAULT 0,
            transcript_status TEXT DEFAULT '',
            brief_status TEXT DEFAULT '',
            brief_generation_mode TEXT DEFAULT '',
            brief_fallback_reason TEXT DEFAULT '',
            qwen_base_url TEXT DEFAULT '',
            qwen_model TEXT DEFAULT '',
            qwen_timeout_seconds REAL DEFAULT 0,
            archive_status TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            topic_tags_json TEXT DEFAULT '[]',
            staging_path TEXT DEFAULT '',
            brief_started_at TEXT DEFAULT '',
            retry_recommended INTEGER DEFAULT 0,
            retry_reason TEXT DEFAULT '',
            retry_count INTEGER DEFAULT 0,
            next_retry_after TEXT DEFAULT '',
            last_retry_at TEXT DEFAULT '',
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            last_error TEXT DEFAULT ''
        )
        """
    )
    ensure_table_column(conn, "youtube_videos", "brief_generation_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "brief_fallback_reason", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "qwen_base_url", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "qwen_model", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "qwen_timeout_seconds", "REAL DEFAULT 0")
    ensure_table_column(conn, "youtube_videos", "brief_started_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "topic_tags_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "youtube_videos", "retry_recommended", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "youtube_videos", "retry_reason", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "retry_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "youtube_videos", "next_retry_after", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_videos", "last_retry_at", "TEXT DEFAULT ''")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS youtube_runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT DEFAULT '',
            qwen_base_url TEXT DEFAULT '',
            qwen_model TEXT DEFAULT '',
            qwen_timeout_seconds REAL DEFAULT 0,
            channel_count INTEGER DEFAULT 0,
            discovered_count INTEGER DEFAULT 0,
            source_failed_count INTEGER DEFAULT 0,
            source_failures_json TEXT DEFAULT '[]',
            enriched_count INTEGER DEFAULT 0,
            briefed_count INTEGER DEFAULT 0,
            staged_count INTEGER DEFAULT 0,
            dismissed_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            status TEXT DEFAULT ''
        )
        """
    )
    ensure_table_column(conn, "youtube_runs", "channel_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "youtube_runs", "qwen_base_url", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_runs", "qwen_model", "TEXT DEFAULT ''")
    ensure_table_column(conn, "youtube_runs", "qwen_timeout_seconds", "REAL DEFAULT 0")
    ensure_table_column(conn, "youtube_runs", "source_failed_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "youtube_runs", "source_failures_json", "TEXT DEFAULT '[]'")
    record_schema_version(conn, YOUTUBE_STATE_SCHEMA_NAME, YOUTUBE_STATE_SCHEMA_VERSION)
    conn.commit()
    return conn


def begin_run(conn: sqlite3.Connection, run_id: str) -> None:
    """Record the start of an intake run."""
    conn.execute(
        """
        INSERT OR REPLACE INTO youtube_runs (
            run_id, started_at, status
        ) VALUES (?, ?, ?)
        """,
        (run_id, _now(), "running"),
    )
    conn.commit()


def finish_run(conn: sqlite3.Connection, run_id: str, summary: dict) -> None:
    """Persist run summary once the intake finishes."""
    conn.execute(
        """
        UPDATE youtube_runs
        SET finished_at = ?,
            qwen_base_url = ?,
            qwen_model = ?,
            qwen_timeout_seconds = ?,
            channel_count = ?,
            discovered_count = ?,
            source_failed_count = ?,
            source_failures_json = ?,
            enriched_count = ?,
            briefed_count = ?,
            staged_count = ?,
            dismissed_count = ?,
            failed_count = ?,
            status = ?
        WHERE run_id = ?
        """,
        (
            _now(),
            str(summary.get("qwen_base_url", "") or ""),
            str(summary.get("qwen_model", "") or ""),
            float(summary.get("qwen_timeout_seconds", 0) or 0),
            int(summary.get("channel_count", 0) or 0),
            int(summary.get("discovered", 0) or 0),
            int(summary.get("source_failed", 0) or 0),
            json.dumps(summary.get("channel_failures", []), ensure_ascii=False, sort_keys=True),
            int(summary.get("enriched", 0) or 0),
            int(summary.get("briefed", 0) or 0),
            int(summary.get("staged", 0) or 0),
            int(summary.get("dismissed", 0) or 0),
            int(summary.get("failed", 0) or 0),
            "completed",
            run_id,
        ),
    )
    conn.commit()


def upsert_discovered_video(conn: sqlite3.Connection, video: dict) -> None:
    """Insert or update the discovered state for one video."""
    existing = get_video_state(conn, str(video.get("video_id", "") or ""))
    first_seen_at = existing.get("first_seen_at", "") if existing else _now()

    conn.execute(
        """
        INSERT OR REPLACE INTO youtube_videos (
            video_id, url, title, channel_id, channel_name, published_at, description,
            duration_seconds, is_short, transcript_status, brief_status, brief_generation_mode,
            brief_fallback_reason, qwen_base_url, qwen_model, qwen_timeout_seconds, archive_status,
            content_hash, topic_tags_json, staging_path, brief_started_at,
            retry_recommended, retry_reason, retry_count, next_retry_after, last_retry_at,
            first_seen_at, last_seen_at, last_error
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(video.get("video_id", "") or ""),
            str(video.get("url", "") or ""),
            str(video.get("title", "") or ""),
            str(video.get("channel_id", "") or ""),
            str(video.get("channel_name", "") or ""),
            str(video.get("published_at", "") or ""),
            str(video.get("description", "") or ""),
            int(video.get("duration_seconds", 0) or 0),
            1 if video.get("is_short") else 0,
            existing.get("transcript_status", "") if existing else "",
            existing.get("brief_status", "") if existing else "",
            existing.get("brief_generation_mode", "") if existing else "",
            existing.get("brief_fallback_reason", "") if existing else "",
            existing.get("qwen_base_url", "") if existing else "",
            existing.get("qwen_model", "") if existing else "",
            existing.get("qwen_timeout_seconds", 0) if existing else 0,
            existing.get("archive_status", "") if existing else "",
            existing.get("content_hash", "") if existing else "",
            json.dumps(video.get("topic_tags", []), ensure_ascii=False) if video.get("topic_tags") is not None else (existing.get("topic_tags_json", "[]") if existing else "[]"),
            existing.get("staging_path", "") if existing else "",
            existing.get("brief_started_at", "") if existing else "",
            existing.get("retry_recommended", 0) if existing else 0,
            existing.get("retry_reason", "") if existing else "",
            existing.get("retry_count", 0) if existing else 0,
            existing.get("next_retry_after", "") if existing else "",
            existing.get("last_retry_at", "") if existing else "",
            first_seen_at,
            _now(),
            existing.get("last_error", "") if existing else "",
        ),
    )
    conn.commit()


def get_video_state(conn: sqlite3.Connection, video_id: str) -> dict | None:
    """Load the current state for one video."""
    row = conn.execute(
        "SELECT * FROM youtube_videos WHERE video_id = ?",
        (video_id,),
    ).fetchone()
    return dict(row) if row else None


def should_skip_video(conn: sqlite3.Connection, video_id: str) -> bool:
    """Return whether the video has already been staged successfully."""
    state = get_video_state(conn, video_id)
    if not state:
        return False
    return str(state.get("archive_status", "") or "") == "staged"


def mark_video_short_skipped(conn: sqlite3.Connection, video_id: str) -> None:
    """Record a video skipped because it is a short."""
    _update_video_status(
        conn,
        video_id,
        archive_status="dismissed",
        last_error="short_skipped",
    )


def mark_transcript_failed(conn: sqlite3.Connection, video_id: str, reason: str = "transcript_unavailable") -> None:
    """Record transcript fetch failure."""
    _update_video_status(
        conn,
        video_id,
        transcript_status="failed",
        archive_status="failed",
        last_error=reason,
    )


def mark_video_failed(conn: sqlite3.Connection, video_id: str, reason: str = "processing_failed") -> None:
    """Record a non-transcript per-video processing failure."""
    _update_video_status(
        conn,
        video_id,
        brief_status="failed",
        brief_generation_mode="failed",
        brief_fallback_reason="",
        archive_status="failed",
        retry_recommended=0,
        retry_reason="",
        next_retry_after="",
        last_error=reason,
    )


def mark_video_enriched(conn: sqlite3.Connection, video_id: str) -> None:
    """Record transcript fetch success."""
    _update_video_status(conn, video_id, transcript_status="ready", last_error="")


def mark_video_briefed(conn: sqlite3.Connection, video_id: str) -> None:
    """Record brief generation success."""
    _update_video_status(conn, video_id, brief_status="ready", last_error="")


def mark_video_brief_started(conn: sqlite3.Connection, video_id: str) -> None:
    """Record that LLM brief generation has started."""
    _update_video_status(
        conn,
        video_id,
        brief_status="generating",
        brief_generation_mode="llm_pending",
        brief_fallback_reason="",
        brief_started_at=_now(),
        last_error="llm_request_in_progress",
    )


def mark_video_brief_config(
    conn: sqlite3.Connection,
    video_id: str,
    *,
    qwen_base_url: str,
    qwen_model: str,
    qwen_timeout_seconds: float,
) -> None:
    """Persist which LLM config was used for this video's brief generation."""
    _update_video_status(
        conn,
        video_id,
        qwen_base_url=qwen_base_url,
        qwen_model=qwen_model,
        qwen_timeout_seconds=float(qwen_timeout_seconds or 0),
    )


def mark_video_brief_result(
    conn: sqlite3.Connection,
    video_id: str,
    *,
    generation_mode: str,
    fallback_reason: str = "",
) -> None:
    """Record whether the brief came from normal LLM output or fallback generation."""
    brief_status = "ready" if generation_mode == "llm" else "fallback"
    retry_recommended = 1 if generation_mode != "llm" and fallback_reason in RETRYABLE_FALLBACK_REASONS else 0
    _update_video_status(
        conn,
        video_id,
        brief_status=brief_status,
        brief_generation_mode=generation_mode,
        brief_fallback_reason=fallback_reason,
        retry_recommended=retry_recommended,
        retry_reason=fallback_reason if retry_recommended else "",
        next_retry_after=_now() if retry_recommended else "",
        last_error=fallback_reason if generation_mode != "llm" else "",
    )


def mark_video_staged(conn: sqlite3.Connection, video_id: str, staging_path: str) -> None:
    """Record successful staging export."""
    _update_video_status(
        conn,
        video_id,
        archive_status="staged",
        staging_path=staging_path,
    )


def mark_video_retry_attempted(conn: sqlite3.Connection, video_id: str) -> None:
    """Record one manual retry attempt for a previously retryable fallback."""
    state = get_video_state(conn, video_id) or {}
    retry_count = int(state.get("retry_count", 0) or 0) + 1
    _update_video_status(
        conn,
        video_id,
        retry_count=retry_count,
        last_retry_at=_now(),
        last_error="llm_retry_in_progress",
    )


def list_retry_candidates(conn: sqlite3.Connection, limit: int = 10) -> list[dict]:
    """Return videos marked as retryable fallbacks."""
    rows = conn.execute(
        """
        SELECT * FROM youtube_videos
        WHERE retry_recommended = 1
        ORDER BY COALESCE(next_retry_after, ''), last_seen_at DESC
        LIMIT ?
        """,
        (max(int(limit or 0), 1),),
    ).fetchall()
    return [dict(row) for row in rows]


def build_retry_report(conn: sqlite3.Connection, limit: int = 10) -> dict:
    """Return a lightweight report for retryable fallback candidates."""
    candidates = list_retry_candidates(conn, limit=limit)
    rows = conn.execute(
        """
        SELECT brief_fallback_reason, qwen_model, COUNT(*) AS candidate_count
        FROM youtube_videos
        WHERE retry_recommended = 1
        GROUP BY brief_fallback_reason, qwen_model
        ORDER BY candidate_count DESC, brief_fallback_reason ASC, qwen_model ASC
        """
    ).fetchall()

    reason_counts: dict[str, int] = {}
    model_counts: dict[str, int] = {}
    for row in rows:
        reason = str(row["brief_fallback_reason"] or "unknown")
        model = str(row["qwen_model"] or "unknown")
        count = int(row["candidate_count"] or 0)
        reason_counts[reason] = reason_counts.get(reason, 0) + count
        model_counts[model] = model_counts.get(model, 0) + count

    return {
        "retry_candidates": len(candidates),
        "reason_counts": reason_counts,
        "model_counts": model_counts,
        "candidates": candidates,
    }


def build_trial_stats(conn: sqlite3.Connection) -> dict:
    """Aggregate a lightweight quality summary from the local YouTube state DB."""
    rows = [dict(row) for row in conn.execute("SELECT * FROM youtube_videos ORDER BY last_seen_at DESC").fetchall()]

    transcript_counts = {"ready": 0, "failed": 0, "unknown": 0}
    generation_mode_counts: dict[str, int] = {}
    fallback_reason_counts: dict[str, int] = {}
    model_counts: dict[str, int] = {}
    channel_counts: dict[str, dict[str, int]] = {}
    retry_recommended_count = 0

    for row in rows:
        transcript_status = str(row.get("transcript_status", "") or "")
        if transcript_status == "ready":
            transcript_counts["ready"] += 1
        elif transcript_status == "failed":
            transcript_counts["failed"] += 1
        else:
            transcript_counts["unknown"] += 1

        generation_mode = str(row.get("brief_generation_mode", "") or "unknown")
        generation_mode_counts[generation_mode] = generation_mode_counts.get(generation_mode, 0) + 1

        fallback_reason = str(row.get("brief_fallback_reason", "") or "")
        if fallback_reason:
            fallback_reason_counts[fallback_reason] = fallback_reason_counts.get(fallback_reason, 0) + 1

        qwen_model = str(row.get("qwen_model", "") or "")
        if qwen_model:
            model_counts[qwen_model] = model_counts.get(qwen_model, 0) + 1

        channel_name = str(row.get("channel_name", "") or "unknown")
        bucket = channel_counts.setdefault(
            channel_name,
            {"total": 0, "llm": 0, "fallback": 0, "transcript_failed": 0},
        )
        bucket["total"] += 1
        if generation_mode == "llm":
            bucket["llm"] += 1
        elif generation_mode == "fallback":
            bucket["fallback"] += 1
        if transcript_status == "failed":
            bucket["transcript_failed"] += 1

        if int(row.get("retry_recommended", 0) or 0) == 1:
            retry_recommended_count += 1

    ordered_channels = [
        {"channel_name": channel_name, **counts}
        for channel_name, counts in sorted(channel_counts.items(), key=lambda item: (-item[1]["total"], item[0]))
    ]

    return {
        "total_videos": len(rows),
        "transcript_counts": transcript_counts,
        "generation_mode_counts": generation_mode_counts,
        "fallback_reason_counts": fallback_reason_counts,
        "model_counts": model_counts,
        "retry_recommended_count": retry_recommended_count,
        "channels": ordered_channels,
    }


def _update_video_status(
    conn: sqlite3.Connection,
    video_id: str,
    *,
    transcript_status: str | None = None,
    brief_status: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    qwen_base_url: str | None = None,
    qwen_model: str | None = None,
    qwen_timeout_seconds: float | None = None,
    archive_status: str | None = None,
    staging_path: str | None = None,
    brief_started_at: str | None = None,
    retry_recommended: int | None = None,
    retry_reason: str | None = None,
    retry_count: int | None = None,
    next_retry_after: str | None = None,
    last_retry_at: str | None = None,
    last_error: str | None = None,
) -> None:
    state = get_video_state(conn, video_id)
    if not state:
        return

    conn.execute(
        """
        UPDATE youtube_videos
        SET transcript_status = ?,
            brief_status = ?,
            brief_generation_mode = ?,
            brief_fallback_reason = ?,
            qwen_base_url = ?,
            qwen_model = ?,
            qwen_timeout_seconds = ?,
            archive_status = ?,
            staging_path = ?,
            brief_started_at = ?,
            retry_recommended = ?,
            retry_reason = ?,
            retry_count = ?,
            next_retry_after = ?,
            last_retry_at = ?,
            last_error = ?,
            last_seen_at = ?
        WHERE video_id = ?
        """,
        (
            transcript_status if transcript_status is not None else state.get("transcript_status", ""),
            brief_status if brief_status is not None else state.get("brief_status", ""),
            brief_generation_mode if brief_generation_mode is not None else state.get("brief_generation_mode", ""),
            brief_fallback_reason if brief_fallback_reason is not None else state.get("brief_fallback_reason", ""),
            qwen_base_url if qwen_base_url is not None else state.get("qwen_base_url", ""),
            qwen_model if qwen_model is not None else state.get("qwen_model", ""),
            float(qwen_timeout_seconds) if qwen_timeout_seconds is not None else state.get("qwen_timeout_seconds", 0),
            archive_status if archive_status is not None else state.get("archive_status", ""),
            staging_path if staging_path is not None else state.get("staging_path", ""),
            brief_started_at if brief_started_at is not None else state.get("brief_started_at", ""),
            retry_recommended if retry_recommended is not None else state.get("retry_recommended", 0),
            retry_reason if retry_reason is not None else state.get("retry_reason", ""),
            retry_count if retry_count is not None else state.get("retry_count", 0),
            next_retry_after if next_retry_after is not None else state.get("next_retry_after", ""),
            last_retry_at if last_retry_at is not None else state.get("last_retry_at", ""),
            last_error if last_error is not None else state.get("last_error", ""),
            _now(),
            video_id,
        ),
    )
    conn.commit()


def _now() -> str:
    return datetime.now().astimezone().isoformat()
