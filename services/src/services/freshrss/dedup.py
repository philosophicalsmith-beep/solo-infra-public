"""Deterministic article dedup helpers."""

from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


TRACKING_QUERY_KEYS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
}


def normalize_url(url: str) -> str:
    """Normalize URLs so obvious tracking-only variants collapse together."""
    if not url:
        return ""

    parsed = urlparse(url)
    normalized_path = parsed.path[:-1] if parsed.path.endswith("/") and parsed.path != "/" else parsed.path
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key not in TRACKING_QUERY_KEYS
    ]
    normalized = parsed._replace(
        netloc=parsed.netloc.lower(),
        path=normalized_path,
        query=urlencode(query, doseq=True),
        fragment="",
    )
    url_value = urlunparse(normalized)
    return url_value


def dedup_articles(
    articles: list[dict],
    title_threshold: float = 0.8,
) -> list[dict]:
    """Deduplicate articles by normalized URL and similar titles."""
    if not articles:
        return []

    # Prefer richer and newer articles when duplicates collide.
    candidates = sorted(
        articles,
        key=lambda article: (
            int(article.get("published", 0)),
            len(article.get("content", "")),
        ),
        reverse=True,
    )

    deduped: list[dict] = []
    seen_urls: set[str] = set()
    kept_titles: list[str] = []

    for article in candidates:
        normalized_url = normalize_url(article.get("url", ""))
        if normalized_url and normalized_url in seen_urls:
            continue

        title = article.get("title", "").strip()
        if title and _is_similar_to_any(title, kept_titles, title_threshold):
            continue

        if normalized_url:
            seen_urls.add(normalized_url)
        if title:
            kept_titles.append(title)
        article = dict(article)
        article["normalized_url"] = normalized_url
        deduped.append(article)

    return sorted(deduped, key=lambda article: int(article.get("published", 0)), reverse=True)


def _is_similar_to_any(title: str, existing_titles: list[str], threshold: float) -> bool:
    for existing in existing_titles:
        ratio = SequenceMatcher(None, title, existing).ratio()
        if ratio >= threshold:
            return True
    return False
