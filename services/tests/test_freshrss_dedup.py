"""Tests for FreshRSS dedup helpers."""

from services.freshrss.dedup import dedup_articles, normalize_url


def test_normalize_url_strips_tracking_fragment_and_trailing_slash() -> None:
    normalized = normalize_url(
        "https://Example.com/post/?utm_source=x&fbclid=y&keep=1#section"
    )

    assert normalized == "https://example.com/post?keep=1"


def test_dedup_articles_prefers_richer_article_for_same_url() -> None:
    deduped = dedup_articles(
        [
            {
                "id": "older",
                "title": "MCP update",
                "url": "https://example.com/post?utm_source=x",
                "content": "short",
                "published": 100,
            },
            {
                "id": "richer",
                "title": "MCP update detailed",
                "url": "https://example.com/post",
                "content": "much longer body",
                "published": 100,
            },
        ]
    )

    assert [item["id"] for item in deduped] == ["richer"]
    assert deduped[0]["normalized_url"] == "https://example.com/post"


def test_dedup_articles_collapses_similar_titles_without_urls() -> None:
    deduped = dedup_articles(
        [
            {
                "id": "newer",
                "title": "MCP protocol update",
                "url": "",
                "content": "body",
                "published": 200,
            },
            {
                "id": "older",
                "title": "MCP protocol updates",
                "url": "",
                "content": "body",
                "published": 100,
            },
        ],
        title_threshold=0.95,
    )

    assert [item["id"] for item in deduped] == ["newer"]


def test_dedup_articles_keeps_distinct_titles_below_threshold() -> None:
    deduped = dedup_articles(
        [
            {
                "id": "a",
                "title": "MCP protocol ships",
                "url": "",
                "content": "body",
                "published": 200,
            },
            {
                "id": "b",
                "title": "GPT-5.5 launches",
                "url": "",
                "content": "body",
                "published": 100,
            },
        ],
        title_threshold=0.95,
    )

    assert [item["id"] for item in deduped] == ["a", "b"]
