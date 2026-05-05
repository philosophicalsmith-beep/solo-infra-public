"""YouTube channel feed discovery helpers."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import httpx
import yaml

from services.youtube.detector import extract_video_id, is_youtube_url


ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
YT_NS = {"yt": "http://www.youtube.com/xml/schemas/2015"}
MEDIA_NS = {"media": "http://search.yahoo.com/mrss/"}
INITIAL_DATA_RE = re.compile(r"var ytInitialData = (\{.*?\});", re.S)
WATCH_PUBLISH_DATE_PATTERNS = (
    re.compile(r'"publishDate":"([^"]+)"'),
    re.compile(r'"uploadDate":"([^"]+)"'),
    re.compile(r'<meta itemprop="datePublished" content="([^"]+)"'),
)
VIDEO_PAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "en-US,en;q=0.9",
}


def load_channel_configs(config_path: str) -> list[dict]:
    """Load enabled YouTube channel configs from YAML."""
    path = Path(config_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"YouTube 频道配置不存在: {path}")

    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    channels = payload.get("channels", [])
    if not isinstance(channels, list):
        raise ValueError("YouTube 频道配置格式错误：channels 必须是列表")

    normalized: list[dict] = []
    for index, item in enumerate(channels, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"YouTube 频道配置第 {index} 项必须是对象")
        if not item.get("enabled", True):
            continue
        feed_url = str(item.get("feed_url", "") or "").strip()
        channel_name = str(item.get("channel_name", "") or "").strip()
        channel_id = str(item.get("channel_id", "") or "").strip()
        channel_handle = _normalize_channel_handle(item.get("channel_handle", ""))
        channel_url = str(item.get("channel_url", "") or "").strip()
        if not feed_url and not channel_id and not channel_handle and not channel_url:
            raise ValueError(f"YouTube 频道配置至少需要 feed_url、channel_id、channel_handle、channel_url 之一: {channel_name or index}")
        normalized.append(
            {
                "channel_name": channel_name,
                "channel_id": channel_id,
                "channel_handle": channel_handle,
                "channel_url": channel_url,
                "feed_url": feed_url,
                "language_hint": str(item.get("language_hint", "") or "").strip(),
                "topic_tags": _normalize_tags(item.get("topic_tags", [])),
                "allow_shorts": bool(item.get("allow_shorts", False)),
            }
        )
    return normalized


def fetch_channel_videos(feed_url: str, *, timeout_seconds: float = 20.0) -> list[dict]:
    """Fetch and parse a YouTube channel Atom feed."""
    response = httpx.get(feed_url, timeout=timeout_seconds, follow_redirects=True)
    response.raise_for_status()
    root = ET.fromstring(response.text)

    videos: list[dict] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        url = _entry_url(entry)
        if not is_youtube_url(url):
            continue
        video_id = (
            _find_text(entry, "yt:videoId", YT_NS)
            or extract_video_id(url)
            or ""
        ).strip()
        if not video_id:
            continue

        videos.append(
            {
                "video_id": video_id,
                "url": url,
                "title": _find_text(entry, "atom:title", ATOM_NS),
                "channel_id": _find_text(entry, "yt:channelId", YT_NS),
                "channel_name": _find_text(entry, "atom:author/atom:name", ATOM_NS),
                "published_at": _normalize_timestamp(_find_text(entry, "atom:published", ATOM_NS)),
                "description": _find_text(entry, "media:group/media:description", MEDIA_NS),
            }
        )

    videos.sort(key=lambda item: item.get("published_at", ""), reverse=True)
    return videos


def fetch_channel_videos_from_page(channel_url: str, *, timeout_seconds: float = 20.0) -> list[dict]:
    """Fetch and parse videos from a YouTube channel /videos HTML page."""
    response = httpx.get(
        channel_url,
        timeout=timeout_seconds,
        follow_redirects=True,
        headers=VIDEO_PAGE_HEADERS,
    )
    response.raise_for_status()
    videos = parse_channel_videos_page(response.text)
    return _enrich_videos_with_publish_dates(videos, timeout_seconds=timeout_seconds)


def discover_recent_videos(
    config_path: str,
    *,
    max_videos_per_channel: int = 3,
    timeout_seconds: float = 20.0,
) -> list[dict]:
    """Discover recent videos from all enabled channels."""
    result = discover_recent_videos_with_audit(
        config_path,
        max_videos_per_channel=max_videos_per_channel,
        timeout_seconds=timeout_seconds,
    )
    return list(result["videos"])


def discover_recent_videos_with_audit(
    config_path: str,
    *,
    max_videos_per_channel: int = 3,
    timeout_seconds: float = 20.0,
) -> dict:
    """Discover recent videos and keep per-channel failure details for auditing."""
    channels = load_channel_configs(config_path)
    discovered: list[dict] = []
    channel_failures: list[dict] = []
    for channel in channels:
        discovery_result = _discover_channel_videos(channel, timeout_seconds=timeout_seconds)
        videos = list(discovery_result.get("videos", []))
        if not discovery_result.get("ok"):
            attempts = list(discovery_result.get("attempts", []))
            first_attempt = attempts[0] if attempts else {}
            channel_failures.append(
                {
                    "channel_name": channel.get("channel_name", ""),
                    "channel_id": channel.get("channel_id", ""),
                    "feed_url": channel.get("feed_url", ""),
                    "error_type": str(first_attempt.get("error_type", "DiscoveryFailed") or "DiscoveryFailed"),
                    "error_message": str(first_attempt.get("error_message", "频道发现失败") or "频道发现失败"),
                    "attempts": attempts,
                }
            )
            continue
        for video in videos[: max(1, max_videos_per_channel)]:
            merged = dict(video)
            merged["channel_name"] = merged.get("channel_name") or channel["channel_name"]
            merged["channel_id"] = merged.get("channel_id") or channel["channel_id"]
            merged["language_hint"] = channel["language_hint"]
            merged["topic_tags"] = list(channel["topic_tags"])
            merged["allow_shorts"] = bool(channel["allow_shorts"])
            merged["discovery_source"] = str(discovery_result.get("source", "") or "")
            discovered.append(merged)
    return {
        "videos": discovered,
        "channel_failures": channel_failures,
        "channel_count": len(channels),
    }


def _entry_url(entry: ET.Element) -> str:
    for link in entry.findall("atom:link", ATOM_NS):
        if link.attrib.get("rel") == "alternate" and link.attrib.get("href"):
            return link.attrib["href"].strip()
    return ""


def _find_text(entry: ET.Element, path: str, namespaces: dict[str, str]) -> str:
    node = entry.find(path, namespaces)
    if node is None or node.text is None:
        return ""
    return node.text.strip()


def _normalize_tags(raw_tags: object) -> list[str]:
    if isinstance(raw_tags, list):
        return [str(tag).strip() for tag in raw_tags if str(tag).strip()]
    if isinstance(raw_tags, str) and raw_tags.strip():
        return [raw_tags.strip()]
    return []


def _normalize_timestamp(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone().isoformat()
    except ValueError:
        return text


def parse_channel_videos_page(html: str) -> list[dict]:
    """Parse a YouTube channel videos page and extract visible video cards."""
    initial_data = _extract_initial_data(html)
    videos: list[dict] = []
    seen_video_ids: set[str] = set()
    for renderer in _iter_video_renderers(initial_data):
        video_id = str(renderer.get("videoId", "") or "").strip()
        if not video_id or video_id in seen_video_ids:
            continue
        seen_video_ids.add(video_id)
        videos.append(
            {
                "video_id": video_id,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "title": _renderer_text(renderer.get("title")),
                "channel_id": "",
                "channel_name": _renderer_text(renderer.get("ownerText")),
                "published_at": "",
                "description": _renderer_text(renderer.get("descriptionSnippet")),
                "duration_seconds": _parse_duration_seconds(renderer),
            }
        )
    return videos


def fetch_video_publish_date(video_url: str, *, timeout_seconds: float = 20.0) -> str:
    """Fetch the absolute publish timestamp from a YouTube watch page."""
    response = httpx.get(
        video_url,
        timeout=timeout_seconds,
        follow_redirects=True,
        headers=VIDEO_PAGE_HEADERS,
    )
    response.raise_for_status()
    html = response.text
    for pattern in WATCH_PUBLISH_DATE_PATTERNS:
        match = pattern.search(html)
        if match:
            return _normalize_timestamp(match.group(1))
    return ""


def _discover_channel_videos(channel: dict, *, timeout_seconds: float) -> dict:
    attempts: list[dict] = []
    feed_url = str(channel.get("feed_url", "") or "").strip()
    if feed_url:
        try:
            return {
                "ok": True,
                "videos": fetch_channel_videos(feed_url, timeout_seconds=timeout_seconds),
                "source": "atom_feed",
                "attempts": attempts,
            }
        except Exception as exc:
            attempts.append(_build_attempt("atom_feed", feed_url, exc))

    for channel_url in _channel_page_candidates(channel):
        try:
            return {
                "ok": True,
                "videos": fetch_channel_videos_from_page(channel_url, timeout_seconds=timeout_seconds),
                "source": "channel_videos_page",
                "attempts": attempts,
            }
        except Exception as exc:
            attempts.append(_build_attempt("channel_videos_page", channel_url, exc))

    return {
        "ok": False,
        "videos": [],
        "source": "",
        "attempts": attempts,
    }


def _channel_page_candidates(channel: dict) -> list[str]:
    candidates: list[str] = []
    channel_url = str(channel.get("channel_url", "") or "").strip()
    if channel_url:
        candidates.append(channel_url)
    handle = _normalize_channel_handle(channel.get("channel_handle", ""))
    if handle:
        candidates.append(f"https://www.youtube.com/@{handle}/videos")
    channel_id = str(channel.get("channel_id", "") or "").strip()
    if channel_id:
        candidates.append(f"https://www.youtube.com/channel/{channel_id}/videos")

    deduped: list[str] = []
    seen: set[str] = set()
    for url in candidates:
        if not url or url in seen:
            continue
        seen.add(url)
        deduped.append(url)
    return deduped


def _build_attempt(source: str, url: str, exc: Exception) -> dict:
    return {
        "source": source,
        "url": url,
        "error_type": type(exc).__name__,
        "error_message": str(exc),
    }


def _extract_initial_data(html: str) -> dict:
    match = INITIAL_DATA_RE.search(html)
    if not match:
        raise ValueError("YouTube channel page missing ytInitialData")
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ValueError("YouTube channel page ytInitialData is invalid JSON") from exc


def _iter_video_renderers(node: object):
    if isinstance(node, dict):
        renderer = node.get("videoRenderer")
        if isinstance(renderer, dict):
            yield renderer
        for value in node.values():
            yield from _iter_video_renderers(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_video_renderers(item)


def _renderer_text(value: object) -> str:
    if isinstance(value, dict):
        simple_text = str(value.get("simpleText", "") or "").strip()
        if simple_text:
            return simple_text
        runs = value.get("runs")
        if isinstance(runs, list):
            parts = [str(item.get("text", "") or "").strip() for item in runs if isinstance(item, dict)]
            return "".join(part for part in parts if part)
    return ""


def _parse_duration_seconds(renderer: dict) -> int:
    overlays = renderer.get("thumbnailOverlays")
    if not isinstance(overlays, list):
        return 0
    for overlay in overlays:
        if not isinstance(overlay, dict):
            continue
        time_renderer = overlay.get("thumbnailOverlayTimeStatusRenderer")
        if not isinstance(time_renderer, dict):
            continue
        text = _renderer_text(time_renderer.get("text"))
        seconds = _parse_clock_text_to_seconds(text)
        if seconds:
            return seconds
    return 0


def _parse_clock_text_to_seconds(text: str) -> int:
    parts = [part.strip() for part in str(text or "").split(":") if part.strip()]
    if not parts or any(not part.isdigit() for part in parts):
        return 0
    multipliers = [1, 60, 3600]
    total = 0
    for index, part in enumerate(reversed(parts[:3])):
        total += int(part) * multipliers[index]
    return total


def _normalize_channel_handle(value: object) -> str:
    text = str(value or "").strip()
    if text.startswith("@"):
        return text[1:]
    return text


def _enrich_videos_with_publish_dates(videos: list[dict], *, timeout_seconds: float) -> list[dict]:
    enriched: list[dict] = []
    for video in videos:
        normalized = dict(video)
        if not normalized.get("published_at") and normalized.get("url"):
            try:
                normalized["published_at"] = fetch_video_publish_date(
                    str(normalized["url"]),
                    timeout_seconds=timeout_seconds,
                )
            except Exception:
                normalized["published_at"] = normalized.get("published_at", "")
        enriched.append(normalized)
    return enriched
