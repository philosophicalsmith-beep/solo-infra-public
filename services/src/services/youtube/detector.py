"""YouTube URL detection helpers."""

from urllib.parse import parse_qs, urlparse


def is_youtube_url(url: str | None) -> bool:
    """Return whether the URL points to a single YouTube video."""
    if not url:
        return False

    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if host == "youtu.be" and parsed.path and len(parsed.path) > 1:
            return True
        if host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
            if parsed.path == "/watch" and "v" in parse_qs(parsed.query):
                return True
            if parsed.path.startswith("/embed/") and len(parsed.path) > 7:
                return True
    except Exception:
        return False

    return False


def extract_video_id(url: str) -> str | None:
    """Extract the video ID from a supported YouTube video URL."""
    if not url:
        return None

    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if host == "youtu.be":
            value = parsed.path.lstrip("/").split("/")[0]
            return value or None
        if host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
            if parsed.path == "/watch":
                values = parse_qs(parsed.query).get("v", [])
                return values[0] if values else None
            if parsed.path.startswith("/embed/"):
                value = parsed.path.split("/embed/")[1].split("/")[0]
                return value or None
    except Exception:
        return None

    return None
