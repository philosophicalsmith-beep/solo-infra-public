"""FreshRSS adapter for the world intelligence curated intel feed.

FreshRSS Google Reader API uses label-based stream IDs; the adapter
validates the target category exists before fetching and can fall back to
known category aliases used by older deployments.
FreshRSS is the current provider for the historical internal source name `cn_wire`.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any


from services.app.world_intelligence_models import (
    canonical_domain,
    format_dt,
    normalize_text,
    stable_source_item_id,
)
from services.freshrss import client as _freshrss_client
from services.freshrss.dedup import dedup_articles
from services.freshrss.parser import parse_article

logger = logging.getLogger(__name__)

INTEL_CATEGORY_LABEL = "情报源"
INTEL_CATEGORY_ALIASES = ("情报源订阅", "情报源", "世界新闻")

DEFAULT_FRESHRSS_SINCE_HOURS = 24
DEFAULT_FRESHRSS_LIMIT = 500


def resolve_freshrss_config(*, env: dict[str, str] | None = None) -> dict[str, str]:
    """Read FreshRSS connection config from environment."""
    selected_env = dict(os.environ if env is None else env)
    return {
        "base_url": (selected_env.get("FRESHRSS_BASE_URL") or "").strip(),
        "user": (selected_env.get("FRESHRSS_USER") or "").strip(),
        "password": (selected_env.get("FRESHRSS_PASSWORD") or "").strip(),
        "category_label": (
            selected_env.get("FRESHRSS_INTEL_CATEGORY") or INTEL_CATEGORY_LABEL
        ).strip(),
    }


def fetch_freshrss_intel_items(
    *,
    base_url: str,
    user: str,
    password: str,
    since_hours: int = DEFAULT_FRESHRSS_SINCE_HOURS,
    limit: int = DEFAULT_FRESHRSS_LIMIT,
    category_label: str = INTEL_CATEGORY_LABEL,
    now: datetime | None = None,
    cursor_item_id: str = "",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch articles from FreshRSS [情报源] category, normalize to WI raw items.

    Returns (normalized_items, report_dict).
    """
    report: dict[str, Any] = {
        "provider": "freshrss",
        "status": "ok",
        "category_label": category_label,
        "requested_category_label": category_label,
        "since_hours": since_hours,
        "cursor_item_id": cursor_item_id,
        "raw_count": 0,
        "deduped_count": 0,
        "normalized_count": 0,
    }

    try:
        token = _freshrss_client.get_auth_token(base_url, user, password)
    except Exception as exc:
        report["status"] = "auth_failed"
        report["error"] = str(exc)
        return [], report

    normalized_base_url = _freshrss_client._normalize_base_url(base_url)

    resolved_category_label = _resolve_category_label(
        normalized_base_url, token, category_label, INTEL_CATEGORY_ALIASES
    )
    if not resolved_category_label:
        report["status"] = "category_not_found"
        report["error"] = (
            f"FreshRSS 中未找到分类 '{category_label}'，"
            "请确认分类名称与 FRESHRSS_INTEL_CATEGORY 配置一致"
        )
        return [], report
    report["category_label"] = resolved_category_label

    stream_id = f"user/-/label/{resolved_category_label}"

    try:
        raw_items, fetch_meta = _freshrss_client.fetch_stream_items(
            base_url=normalized_base_url,
            token=token,
            stream_id=stream_id,
            since_hours=since_hours,
            limit=limit,
            cursor_item_id=cursor_item_id,
        )
    except Exception as exc:
        report["status"] = "fetch_failed"
        report["error"] = str(exc)
        return [], report

    report.update(fetch_meta)
    report["raw_count"] = len(raw_items)

    articles = [
        a
        for item in raw_items
        if isinstance(item, dict) and (a := parse_article(item))
    ]
    deduped = dedup_articles(articles)
    report["deduped_count"] = len(deduped)

    effective_fetched_at = format_dt(now)
    normalized = _normalize_to_raw_items(deduped, fetched_at=effective_fetched_at)
    report["normalized_count"] = len(normalized)
    accepted_cursor_id = _resolve_accepted_cursor_id(normalized)
    report["accepted_cursor_id"] = accepted_cursor_id
    report["next_cursor_id"] = (
        accepted_cursor_id if report.get("cursor_advance_safe") and accepted_cursor_id else ""
    )
    if cursor_item_id and not report.get("cursor_hit"):
        report["status"] = "cursor_gap_detected"
        report["warning"] = (
            "FreshRSS 历史游标未在分页窗口内命中，已停止推进游标，"
            "需要人工确认是否补抓历史。"
        )
    return normalized, report


def _normalize_to_raw_items(
    articles: list[dict[str, Any]],
    *,
    fetched_at: str,
) -> list[dict[str, Any]]:
    """Convert FreshRSS parsed articles to WI raw_item format."""
    normalized: list[dict[str, Any]] = []
    for article in articles:
        url = str(article.get("url") or "").strip()
        title = normalize_text(article.get("title") or "")
        if not url or not title:
            continue

        published_ts = int(article.get("published") or 0)
        if published_ts > 0:
            published_at = format_dt(
                datetime.fromtimestamp(published_ts, tz=timezone.utc)
            )
        else:
            published_at = fetched_at

        publisher = str(
            article.get("source") or canonical_domain(url) or "未知来源"
        ).strip()
        content = str(article.get("content") or "").strip()

        normalized.append(
            {
                "source_item_id": stable_source_item_id(
                    "cn_wire", url, title, published_at
                ),
                "source_type": "cn_wire",
                "title_original": title,
                "snippet_original": content,
                "url": url,
                "publisher": publisher,
                "language": "zh",
                "published_at": published_at,
                "fetched_at": fetched_at,
                "raw_payload": {
                    "freshrss_id": str(article.get("id") or ""),
                    "category": str(article.get("category") or ""),
                },
            }
        )
    return normalized


def _resolve_category_label(
    normalized_base_url: str,
    token: str,
    category_label: str,
    aliases: tuple[str, ...],
) -> str | None:
    """Resolve the effective FreshRSS category label with alias fallback."""
    api_url = f"{normalized_base_url}/api/greader.php/reader/api/0/tag/list"
    try:
        response = _freshrss_client._request_with_retry(
            "GET",
            api_url,
            headers={"Authorization": f"GoogleLogin auth={token}"},
            params={"output": "json"},
            timeout=15,
        )
        body = response.json()
    except Exception as exc:
        logger.warning("FreshRSS tag/list 请求失败，跳过分类验证: %s", exc)
        return category_label

    tags = body.get("tags", [])
    if not isinstance(tags, list):
        return category_label

    available_labels = {
        tag_id.rsplit("/label/", 1)[1]
        for tag in tags
        if (tag_id := str(tag.get("id") or "")).count("/label/")
    }
    for candidate in _candidate_category_labels(category_label, aliases):
        if candidate in available_labels:
            return candidate
    return None


def _candidate_category_labels(
    category_label: str, aliases: tuple[str, ...]
) -> list[str]:
    candidates: list[str] = []
    for label in (category_label, *aliases):
        normalized = label.strip()
        if normalized and normalized not in candidates:
            candidates.append(normalized)
    return candidates


def _resolve_accepted_cursor_id(normalized_items: list[dict[str, Any]]) -> str:
    for item in normalized_items:
        freshrss_id = str((item.get("raw_payload") or {}).get("freshrss_id") or "").strip()
        if freshrss_id:
            return freshrss_id
    return ""
