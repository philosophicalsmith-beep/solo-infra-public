"""FreshRSS adapter for Knowledge Layer sources.

Outputs normalized ingress items for the knowledge inbox pipeline.

Unlike the intel adapter (world_intelligence_freshrss_adapter.py) which
produces WI raw_items for event processing, this adapter produces knowledge
source materials for inbox ingestion. It can resolve known category aliases
used by older deployments.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any

from services.freshrss import client as _freshrss_client
from services.freshrss.dedup import dedup_articles
from services.freshrss.parser import parse_article

logger = logging.getLogger(__name__)

KNOWLEDGE_CATEGORY_LABEL = "知识源"
KNOWLEDGE_CATEGORY_ALIASES = ("知识源订阅", "知识源")

DEFAULT_SINCE_HOURS = 48
DEFAULT_LIMIT = 200
DEFAULT_CONTENT_LIMIT = 4000
DEFAULT_MAX_PAGES = 3
READ_STATE_TAG = "user/-/state/com.google/read"


def resolve_knowledge_freshrss_config(
    *, env: dict[str, str] | None = None
) -> dict[str, str]:
    """Read FreshRSS connection config from environment."""
    import os

    selected_env = dict(os.environ if env is None else env)
    return {
        "base_url": (selected_env.get("FRESHRSS_BASE_URL") or "").strip(),
        "user": (selected_env.get("FRESHRSS_USER") or "").strip(),
        "password": (selected_env.get("FRESHRSS_PASSWORD") or "").strip(),
        "category_label": (
            selected_env.get("FRESHRSS_KNOWLEDGE_CATEGORY") or KNOWLEDGE_CATEGORY_LABEL
        ).strip(),
    }


def fetch_freshrss_knowledge_items(
    *,
    base_url: str,
    user: str,
    password: str,
    since_hours: int = DEFAULT_SINCE_HOURS,
    limit: int = DEFAULT_LIMIT,
    content_limit: int = DEFAULT_CONTENT_LIMIT,
    max_pages: int = DEFAULT_MAX_PAGES,
    category_label: str = KNOWLEDGE_CATEGORY_LABEL,
    now: datetime | None = None,
    cursor_item_id: str = "",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch articles from FreshRSS [知识源] category, normalize to ingress items.

    Returns (normalized_items, report_dict).
    normalized_items are compatible with the knowledge inbox ingress contract.
    """
    report: dict[str, Any] = {
        "provider": "freshrss_knowledge",
        "status": "ok",
        "category_label": category_label,
        "requested_category_label": category_label,
        "since_hours": since_hours,
        "cursor_item_id": "",
        "ingest_mode": "unread_pool",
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
        normalized_base_url, token, category_label, KNOWLEDGE_CATEGORY_ALIASES
    )
    if not resolved_category_label:
        report["status"] = "category_not_found"
        report["error"] = (
            f"FreshRSS 中未找到分类 '{category_label}'，"
            "请确认分类名称与 FRESHRSS_KNOWLEDGE_CATEGORY 配置一致"
        )
        return [], report
    report["category_label"] = resolved_category_label

    stream_id = f"user/-/label/{resolved_category_label}"

    try:
        raw_items, fetch_meta = _freshrss_client.fetch_stream_items(
            base_url=normalized_base_url,
            token=token,
            stream_id=stream_id,
            limit=limit,
            max_pages=max_pages,
            paginate_all=True,
            apply_since_filter=False,
            exclude_states=(READ_STATE_TAG,),
            cursor_item_id="",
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

    effective_now = now or datetime.now(tz=timezone.utc)
    normalized = _normalize_to_ckr_items(
        deduped, content_limit=content_limit, now=effective_now
    )
    report["normalized_count"] = len(normalized)
    accepted_cursor_id = _resolve_accepted_cursor_id(normalized)
    report["accepted_cursor_id"] = accepted_cursor_id
    report["next_cursor_id"] = ""
    return normalized, report


def _normalize_to_ckr_items(
    articles: list[dict[str, Any]],
    *,
    content_limit: int = DEFAULT_CONTENT_LIMIT,
    now: datetime,
) -> list[dict[str, Any]]:
    """Convert FreshRSS parsed articles to normalized ingress items."""
    normalized: list[dict[str, Any]] = []
    for article in articles:
        url = str(article.get("url") or "").strip()
        title = str(article.get("title") or "").strip()
        if not url or not title:
            continue

        content = str(article.get("content") or "").strip()
        if content and len(content) > content_limit:
            content = content[:content_limit]

        published_ts = int(article.get("published") or 0)
        if published_ts > 0:
            published_at = datetime.fromtimestamp(published_ts, tz=timezone.utc).isoformat()
        else:
            published_at = now.isoformat()

        publisher = str(
            article.get("source") or _canonical_domain(url) or "未知来源"
        ).strip()

        doc_id = _stable_document_id(url, title)
        content_hash = hashlib.sha256(
            f"{url}\n{title}\n{content}".encode("utf-8")
        ).hexdigest()
        freshrss_id = str(article.get("id") or "").strip()

        normalized.append(
            {
                "title": title,
                "content": content,
                "url": url,
                "source_type": "freshrss_knowledge",
                "status": "imported",
                "source_item_id": freshrss_id or doc_id,
                "document_id": doc_id,
                "content_hash": content_hash,
                "provenance": {
                    "url": url,
                    "publisher": publisher,
                    "published_at": published_at,
                    "fetched_at": now.isoformat(),
                    "freshrss_id": freshrss_id,
                    "category": str(article.get("category") or ""),
                },
            }
        )
    return normalized


def _stable_document_id(url: str, title: str) -> str:
    """Generate a stable document ID for dedup across runs."""
    raw = f"freshrss_knowledge:{url}:{title}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _resolve_accepted_cursor_id(normalized_items: list[dict[str, Any]]) -> str:
    for item in normalized_items:
        freshrss_id = str(
            (item.get("provenance") or {}).get("freshrss_id") or ""
        ).strip()
        if freshrss_id:
            return freshrss_id
    return ""


def _canonical_domain(url: str) -> str:
    """Extract domain from URL for publisher fallback."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return parsed.netloc or ""
    except Exception:
        return ""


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
