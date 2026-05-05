"""Tests for FreshRSS article parsing helpers."""

from services.freshrss.parser import clean_html, parse_article


def test_clean_html_removes_script_and_style() -> None:
    html = """
    <div>
      hello
      <script>alert(1)</script>
      <style>.x { color: red; }</style>
      <p>world</p>
    </div>
    """

    assert clean_html(html) == "hello world"


def test_parse_article_prefers_summary_content_and_extracts_metadata() -> None:
    article = parse_article(
        {
            "id": "item-1",
            "title": "MCP update",
            "summary": {"content": "<p>summary body</p>"},
            "content": {"content": "<p>content body</p>"},
            "alternate": [{"href": "https://example.com/article"}],
            "origin": {"title": "Example Feed"},
            "categories": ["user/-/label/AI", "user/-/state/com.google/reading-list"],
            "published": 1_700_000_000,
        }
    )

    assert article == {
        "id": "item-1",
        "title": "MCP update",
        "content": "summary body",
        "url": "https://example.com/article",
        "source": "Example Feed",
        "category": "AI",
        "published": 1_700_000_000,
    }


def test_parse_article_falls_back_to_canonical_and_truncates_content() -> None:
    article = parse_article(
        {
            "id": "item-2",
            "content": {"content": "<p>abcdefghij</p>"},
            "canonical": [{"href": "https://example.com/canonical"}],
            "published": 123,
        },
        content_limit=5,
    )

    assert article == {
        "id": "item-2",
        "title": "无标题",
        "content": "abcde...",
        "url": "https://example.com/canonical",
        "source": "未知来源",
        "category": "",
        "published": 123,
    }


def test_parse_article_returns_none_for_non_dict_item(capsys) -> None:
    article = parse_article(["bad-item"])  # type: ignore[arg-type]

    captured = capsys.readouterr()

    assert article is None
    assert captured.out == ""


def test_parse_article_tolerates_malformed_nested_fields() -> None:
    article = parse_article(
        {
            "id": "item-3",
            "summary": "not-a-dict",
            "alternate": ["not-a-dict"],
            "origin": "not-a-dict",
            "categories": [123, None],
        }
    )

    assert article == {
        "id": "item-3",
        "title": "无标题",
        "content": "",
        "url": "",
        "source": "未知来源",
        "category": "",
        "published": 0,
    }
