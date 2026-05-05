"""Canonical app service for YouTube retry and fallback review."""

from __future__ import annotations

from datetime import datetime

from services.youtube.state import init_state_db, list_retry_candidates


def build_retry_review(db_path: str, limit: int = 10) -> dict:
    """Build the canonical review payload for YouTube retry operations."""
    return {
        "review_type": "youtube_retry_review",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "summary": summarize_retry_pressure(db_path),
        "candidates": _list_retry_candidates(db_path, limit=limit),
        "audit_samples": list_fallback_audit_samples(db_path, limit=limit),
    }


def list_fallback_audit_samples(db_path: str, limit: int = 10) -> list[dict]:
    """List recent fallback outputs for operator audit, including non-retry fallbacks."""
    normalized_limit = max(int(limit or 0), 0)
    if normalized_limit == 0:
        return []

    conn = init_state_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT *
            FROM youtube_videos
            WHERE brief_generation_mode = 'fallback' OR brief_status = 'fallback'
            ORDER BY COALESCE(last_seen_at, first_seen_at) DESC, video_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    finally:
        conn.close()

    return [_normalize_video_row(dict(row)) for row in rows]


def summarize_retry_pressure(db_path: str) -> dict:
    """Summarize retryable fallback pressure across the full state DB."""
    conn = init_state_db(db_path)
    try:
        count_row = conn.execute(
            """
            SELECT COUNT(*) AS retry_candidates
            FROM youtube_videos
            WHERE retry_recommended = 1
            """
        ).fetchone()
        grouped_rows = conn.execute(
            """
            SELECT
                COALESCE(NULLIF(retry_reason, ''), NULLIF(brief_fallback_reason, ''), 'unknown') AS retry_reason,
                COALESCE(NULLIF(qwen_model, ''), 'unknown') AS qwen_model,
                COUNT(*) AS candidate_count
            FROM youtube_videos
            WHERE retry_recommended = 1
            GROUP BY retry_reason, qwen_model
            ORDER BY candidate_count DESC, retry_reason ASC, qwen_model ASC
            """
        ).fetchall()
    finally:
        conn.close()

    reason_counts: dict[str, int] = {}
    model_counts: dict[str, int] = {}
    for row in grouped_rows:
        reason = str(row["retry_reason"] or "unknown")
        model = str(row["qwen_model"] or "unknown")
        count = int(row["candidate_count"] or 0)
        reason_counts[reason] = reason_counts.get(reason, 0) + count
        model_counts[model] = model_counts.get(model, 0) + count

    return {
        "retry_candidates": int(count_row["retry_candidates"] or 0) if count_row is not None else 0,
        "reason_counts": reason_counts,
        "model_counts": model_counts,
    }


def _list_retry_candidates(db_path: str, *, limit: int) -> list[dict]:
    normalized_limit = max(int(limit or 0), 0)
    if normalized_limit == 0:
        return []

    conn = init_state_db(db_path)
    try:
        rows = list_retry_candidates(conn, limit=normalized_limit)
    finally:
        conn.close()

    return [_normalize_video_row(dict(row)) for row in rows]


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
        "last_error": str(row.get("last_error", "") or ""),
        "outcome": _derive_video_outcome(row),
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
