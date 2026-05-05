"""Read model for YouTube intake run review."""

from __future__ import annotations

from datetime import datetime
import json

from services.youtube.state import init_state_db


def get_latest_intake_runs(db_path: str, limit: int = 5) -> list[dict]:
    """Return the most recent YouTube intake runs."""
    normalized_limit = max(int(limit or 0), 0)
    if normalized_limit == 0:
        return []

    conn = init_state_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT *
            FROM youtube_runs
            ORDER BY COALESCE(finished_at, started_at) DESC, run_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    finally:
        conn.close()

    return [_normalize_run_row(dict(row)) for row in rows]


def list_recent_video_outcomes(db_path: str, limit: int = 20) -> list[dict]:
    """Return recent per-video outcomes for operator review."""
    normalized_limit = max(int(limit or 0), 0)
    if normalized_limit == 0:
        return []

    conn = init_state_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT *
            FROM youtube_videos
            ORDER BY last_seen_at DESC, first_seen_at DESC, video_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    finally:
        conn.close()

    return [_normalize_video_row(dict(row)) for row in rows]


def build_youtube_intake_review(db_path: str, limit: int = 5) -> dict:
    """Build a human-readable read model from YouTube intake state tables."""
    latest_runs = get_latest_intake_runs(db_path, limit=limit)
    recent_video_outcomes = list_recent_video_outcomes(db_path, limit=max(limit * 4, 20))

    conn = init_state_db(db_path)
    try:
        run_status_rows = conn.execute(
            """
            SELECT status, COUNT(*) AS count
            FROM youtube_runs
            GROUP BY status
            """
        ).fetchall()
        video_rows = [dict(row) for row in conn.execute("SELECT * FROM youtube_videos").fetchall()]
    finally:
        conn.close()

    run_status_counts = {
        str(row["status"] or "unknown"): int(row["count"] or 0)
        for row in run_status_rows
    }
    video_status_counts: dict[str, int] = {}
    retry_recommended_videos = 0
    for row in video_rows:
        outcome = _derive_video_outcome(row)
        video_status_counts[outcome] = video_status_counts.get(outcome, 0) + 1
        if int(row.get("retry_recommended", 0) or 0) == 1:
            retry_recommended_videos += 1

    latest_run = latest_runs[0] if latest_runs else {}
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "summary": {
            "total_runs": sum(run_status_counts.values()),
            "completed_runs": run_status_counts.get("completed", 0),
            "running_runs": run_status_counts.get("running", 0),
            "failed_runs": run_status_counts.get("failed", 0),
            "latest_run_id": str(latest_run.get("run_id", "") or ""),
            "latest_status": str(latest_run.get("status", "") or ""),
            "latest_discovered_count": int(latest_run.get("discovered_count", 0) or 0),
            "retry_recommended_videos": retry_recommended_videos,
            "fallback_videos": video_status_counts.get("fallback", 0),
            "staged_videos": video_status_counts.get("staged", 0),
            "failed_videos": video_status_counts.get("failed", 0),
            "status_counts": video_status_counts,
        },
        "latest_runs": latest_runs,
        "recent_video_outcomes": recent_video_outcomes,
    }


def _normalize_run_row(row: dict) -> dict:
    source_failures = _load_json(row.get("source_failures_json"), default=[])
    return {
        "run_id": str(row.get("run_id", "") or ""),
        "started_at": str(row.get("started_at", "") or ""),
        "finished_at": str(row.get("finished_at", "") or ""),
        "status": str(row.get("status", "") or ""),
        "channel_count": int(row.get("channel_count", 0) or 0),
        "discovered_count": int(row.get("discovered_count", 0) or 0),
        "source_failed_count": int(row.get("source_failed_count", 0) or 0),
        "source_failures": source_failures,
        "enriched_count": int(row.get("enriched_count", 0) or 0),
        "briefed_count": int(row.get("briefed_count", 0) or 0),
        "staged_count": int(row.get("staged_count", 0) or 0),
        "dismissed_count": int(row.get("dismissed_count", 0) or 0),
        "failed_count": int(row.get("failed_count", 0) or 0),
        "qwen_base_url": str(row.get("qwen_base_url", "") or ""),
        "qwen_model": str(row.get("qwen_model", "") or ""),
        "qwen_timeout_seconds": float(row.get("qwen_timeout_seconds", 0) or 0),
    }


def _normalize_video_row(row: dict) -> dict:
    return {
        "video_id": str(row.get("video_id", "") or ""),
        "title": str(row.get("title", "") or ""),
        "url": str(row.get("url", "") or ""),
        "channel_name": str(row.get("channel_name", "") or ""),
        "published_at": str(row.get("published_at", "") or ""),
        "last_seen_at": str(row.get("last_seen_at", "") or ""),
        "transcript_status": str(row.get("transcript_status", "") or ""),
        "brief_status": str(row.get("brief_status", "") or ""),
        "brief_generation_mode": str(row.get("brief_generation_mode", "") or ""),
        "brief_fallback_reason": str(row.get("brief_fallback_reason", "") or ""),
        "archive_status": str(row.get("archive_status", "") or ""),
        "retry_recommended": int(row.get("retry_recommended", 0) or 0),
        "retry_reason": str(row.get("retry_reason", "") or ""),
        "retry_count": int(row.get("retry_count", 0) or 0),
        "qwen_model": str(row.get("qwen_model", "") or ""),
        "topic_tags": _load_json(row.get("topic_tags_json"), default=[]),
        "outcome": _derive_video_outcome(row),
        "last_error": str(row.get("last_error", "") or ""),
    }


def _derive_video_outcome(row: dict) -> str:
    archive_status = str(row.get("archive_status", "") or "")
    transcript_status = str(row.get("transcript_status", "") or "")
    brief_status = str(row.get("brief_status", "") or "")

    if archive_status == "staged":
        return "staged"
    if int(row.get("retry_recommended", 0) or 0) == 1 or brief_status == "fallback":
        return "fallback"
    if archive_status == "dismissed":
        return "dismissed"
    if archive_status == "failed" or brief_status == "failed" or transcript_status == "failed":
        return "failed"
    if brief_status == "ready":
        return "ready"
    if transcript_status == "ready":
        return "enriched"
    return "discovered"


def _load_json(value: object, *, default: list | dict) -> list | dict:
    text = str(value or "").strip()
    if not text:
        return default
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return default
    return data if isinstance(data, type(default)) else default
