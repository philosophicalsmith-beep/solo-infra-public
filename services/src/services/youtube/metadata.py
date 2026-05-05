"""YouTube metadata normalization helpers."""

from __future__ import annotations


def normalize_video_metadata(video: dict) -> dict:
    """Normalize lightweight metadata for V1 intake."""
    normalized = dict(video)
    normalized["duration_seconds"] = _coerce_int(video.get("duration_seconds"))
    normalized["is_short"] = is_short_video(normalized)
    return normalized


def is_short_video(video: dict) -> bool:
    """Best-effort Shorts detection for V1."""
    url = str(video.get("url", "") or "").lower()
    title = str(video.get("title", "") or "").lower()
    description = str(video.get("description", "") or "").lower()
    duration_seconds = _coerce_int(video.get("duration_seconds"))

    if "/shorts/" in url:
        return True
    if "#shorts" in title or "#shorts" in description:
        return True
    if duration_seconds and duration_seconds <= 180:
        return True
    return False


def _coerce_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
