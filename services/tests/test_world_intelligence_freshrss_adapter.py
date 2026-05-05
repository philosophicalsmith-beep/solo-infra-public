"""Tests for FreshRSS intel adapter — world intelligence cn_wire provider."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from services.app.world_intelligence_freshrss_adapter import (
    INTEL_CATEGORY_LABEL,
    fetch_freshrss_intel_items,
    resolve_freshrss_config,
    _normalize_to_raw_items,
)


# --- resolve_freshrss_config ---


def test_resolve_freshrss_config_reads_env():
    env = {
        "FRESHRSS_BASE_URL": "https://rss.example.com",
        "FRESHRSS_USER": "admin",
        "FRESHRSS_PASSWORD": "secret",
    }
    config = resolve_freshrss_config(env=env)
    assert config["base_url"] == "https://rss.example.com"
    assert config["user"] == "admin"
    assert config["password"] == "secret"
    assert config["category_label"] == INTEL_CATEGORY_LABEL


def test_resolve_freshrss_config_custom_category():
    env = {
        "FRESHRSS_BASE_URL": "https://rss.example.com",
        "FRESHRSS_USER": "admin",
        "FRESHRSS_PASSWORD": "secret",
        "FRESHRSS_INTEL_CATEGORY": "自定义分类",
    }
    config = resolve_freshrss_config(env=env)
    assert config["category_label"] == "自定义分类"


def test_resolve_freshrss_config_missing_vars():
    config = resolve_freshrss_config(env={})
    assert config["base_url"] == ""
    assert config["user"] == ""
    assert config["password"] == ""
    assert config["category_label"] == INTEL_CATEGORY_LABEL


# --- _normalize_to_raw_items ---


def test_normalize_to_raw_items_basic():
    articles = [
        {
            "id": "freshrss-123",
            "title": "测试新闻标题",
            "content": "这是正文内容",
            "url": "https://example.com/article/1",
            "source": "示例新闻",
            "category": "情报源",
            "published": int(datetime(2026, 4, 17, 12, 0, tzinfo=timezone.utc).timestamp()),
        }
    ]
    items = _normalize_to_raw_items(articles, fetched_at="2026-04-17T13:00:00Z")
    assert len(items) == 1
    item = items[0]
    assert item["source_type"] == "cn_wire"
    assert item["title_original"] == "测试新闻标题"
    assert item["snippet_original"] == "这是正文内容"
    assert item["url"] == "https://example.com/article/1"
    assert item["publisher"] == "示例新闻"
    assert item["language"] == "zh"
    assert item["published_at"] == "2026-04-17T12:00:00Z"
    assert item["fetched_at"] == "2026-04-17T13:00:00Z"
    assert item["raw_payload"]["freshrss_id"] == "freshrss-123"


def test_normalize_to_raw_items_skips_empty():
    articles = [
        {"id": "1", "title": "", "url": "https://example.com/a", "published": 0},
        {"id": "2", "title": "有标题", "url": "", "published": 0},
    ]
    items = _normalize_to_raw_items(articles, fetched_at="2026-04-17T13:00:00Z")
    assert len(items) == 0


def test_normalize_to_raw_items_fallback_published_at():
    articles = [
        {
            "id": "1",
            "title": "标题",
            "url": "https://example.com/a",
            "published": 0,
        }
    ]
    items = _normalize_to_raw_items(articles, fetched_at="2026-04-17T13:00:00Z")
    assert len(items) == 1
    assert items[0]["published_at"] == "2026-04-17T13:00:00Z"


def test_normalize_to_raw_items_fallback_publisher():
    articles = [
        {
            "id": "1",
            "title": "标题",
            "url": "https://news.example.com/article",
            "source": "",
            "published": 1000000000,
        }
    ]
    items = _normalize_to_raw_items(articles, fetched_at="2026-04-17T13:00:00Z")
    assert items[0]["publisher"] == "news.example.com"


# --- fetch_freshrss_intel_items ---

FAKE_AUTH_RESPONSE = "SID=abc\nLSID=def\nAuth=test_token_12345"


def _make_fake_tag_list_response(category_label: str = "情报源"):
    """Tag/list response for category validation."""
    return _make_fake_response(
        json_body={
            "tags": [
                {"id": f"user/1/label/{category_label}", "type": "folder"},
            ]
        }
    )


def _make_fake_response(status_code=200, json_body=None, text=None):
    """Create a mock httpx.Response-like object."""

    class FakeResponse:
        def __init__(self):
            self.status_code = status_code
            self.text = text or ""
            self._json = json_body

        def raise_for_status(self):
            if self.status_code >= 400:
                import httpx
                raise httpx.HTTPStatusError(
                    "error", request=None, response=self
                )

        def json(self):
            return self._json

    return FakeResponse()


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_success(mock_request):
    """Full integration: auth + fetch + normalize."""
    article_ts = int(datetime(2026, 4, 17, 10, 0, tzinfo=timezone.utc).timestamp())

    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_resp = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/abc123",
                    "title": "中新网：国际会议在京召开",
                    "summary": {"content": "<p>会议内容摘要</p>"},
                    "alternate": [{"href": "https://chinanews.com/gj/2026/art1.html"}],
                    "origin": {"title": "中新网-国际"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts,
                },
                {
                    "id": "entry/def456",
                    "title": "36Kr：AI新突破",
                    "summary": {"content": "科技快讯正文"},
                    "alternate": [{"href": "https://36kr.com/p/123456"}],
                    "origin": {"title": "36Kr快讯"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 300,
                },
            ]
        }
    )
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        since_hours=24,
        category_label="情报源",
    )
    assert report["status"] == "ok"
    assert report["raw_count"] == 2
    assert report["normalized_count"] == 2
    assert len(items) == 2
    assert items[0]["source_type"] == "cn_wire"
    urls = {item["url"] for item in items}
    assert "https://chinanews.com/gj/2026/art1.html" in urls
    assert "https://36kr.com/p/123456" in urls


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_auth_failure(mock_request):
    import httpx
    mock_request.side_effect = httpx.ConnectError("connection refused")

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
    )
    assert items == []
    assert report["status"] == "auth_failed"
    assert "error" in report


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_fetch_failure(mock_request):
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    import httpx
    mock_request.side_effect = [auth_resp, tag_list_resp, httpx.TimeoutException("timeout")]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
    )
    assert items == []
    assert report["status"] == "fetch_failed"


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_category_isolation(mock_request):
    """HC-4a: Verify the request targets the correct category stream."""
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_resp = _make_fake_response(json_body={"items": []})
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        category_label="情报源",
    )

    # Third call should be the fetch with category in URL
    fetch_call = mock_request.call_args_list[2]
    url_arg = fetch_call[0][1]
    assert "user/-/label/情报源" in url_arg


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_falls_back_to_alias_category(mock_request):
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_response(
        json_body={
            "tags": [
                {"id": "user/1/label/情报源订阅", "type": "folder"},
            ]
        }
    )
    fetch_resp = _make_fake_response(json_body={"items": []})
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        category_label="世界新闻",
    )

    assert items == []
    assert report["status"] == "ok"
    assert report["requested_category_label"] == "世界新闻"
    assert report["category_label"] == "情报源订阅"

    fetch_call = mock_request.call_args_list[2]
    url_arg = fetch_call[0][1]
    assert "user/-/label/情报源订阅" in url_arg


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_deduplication(mock_request):
    """Articles with same URL should be deduped."""
    article_ts = int(time.time()) - 3600

    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_resp = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/1",
                    "title": "同一篇文章",
                    "alternate": [{"href": "https://example.com/same-article"}],
                    "origin": {"title": "来源A"},
                    "published": article_ts,
                },
                {
                    "id": "entry/2",
                    "title": "同一篇文章",
                    "alternate": [{"href": "https://example.com/same-article"}],
                    "origin": {"title": "来源B"},
                    "published": article_ts + 60,
                },
            ]
        }
    )
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
    )
    assert report["raw_count"] == 2
    assert report["deduped_count"] == 1
    assert len(items) == 1


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_category_not_found(mock_request):
    """HC-4a: If category doesn't exist in FreshRSS, report error."""
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    # Tag list with a different category — target not found
    tag_list_resp = _make_fake_response(
        json_body={"tags": [{"id": "user/1/label/其他分类", "type": "folder"}]}
    )
    mock_request.side_effect = [auth_resp, tag_list_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        category_label="情报源",
    )
    assert items == []
    assert report["status"] == "category_not_found"


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_uses_cursor_incremental_paging(mock_request):
    article_ts = int(datetime(2026, 4, 17, 10, 0, tzinfo=timezone.utc).timestamp())
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_page_1 = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/new-3",
                    "title": "芯片出口新规",
                    "summary": {"content": "摘要3"},
                    "alternate": [{"href": "https://example.com/3"}],
                    "origin": {"title": "来源3"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 300,
                },
                {
                    "id": "entry/new-2",
                    "title": "中东能源博弈",
                    "summary": {"content": "摘要2"},
                    "alternate": [{"href": "https://example.com/2"}],
                    "origin": {"title": "来源2"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 200,
                },
            ],
            "continuation": "page-2",
        }
    )
    fetch_page_2 = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/new-1",
                    "title": "海底光缆异常",
                    "summary": {"content": "摘要1"},
                    "alternate": [{"href": "https://example.com/1"}],
                    "origin": {"title": "来源1"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 100,
                },
                {
                    "id": "entry/seen",
                    "title": "旧消息",
                    "summary": {"content": "旧摘要"},
                    "alternate": [{"href": "https://example.com/seen"}],
                    "origin": {"title": "旧来源"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts,
                },
            ]
        }
    )
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_page_1, fetch_page_2]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        cursor_item_id="entry/seen",
        limit=2,
    )

    assert report["status"] == "ok"
    assert report["cursor_mode"] is True
    assert report["cursor_hit"] is True
    assert report["cursor_advance_safe"] is True
    assert report["pages_fetched"] == 2
    assert report["raw_count"] == 3
    assert report["accepted_cursor_id"] == "entry/new-3"
    assert report["next_cursor_id"] == "entry/new-3"
    assert len(items) == 3
    assert [item["raw_payload"]["freshrss_id"] for item in items] == [
        "entry/new-3",
        "entry/new-2",
        "entry/new-1",
    ]


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_uses_first_accepted_cursor_not_raw_head(mock_request):
    article_ts = int(datetime(2026, 4, 17, 10, 0, tzinfo=timezone.utc).timestamp())
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_resp = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/broken",
                    "title": "坏头条",
                    "summary": {"content": "摘要坏"},
                    "alternate": [],
                    "origin": {"title": "来源坏"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 300,
                },
                {
                    "id": "entry/accepted",
                    "title": "可接受条目",
                    "summary": {"content": "摘要好"},
                    "alternate": [{"href": "https://example.com/accepted"}],
                    "origin": {"title": "来源好"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 200,
                },
                {
                    "id": "entry/seen",
                    "title": "旧消息",
                    "summary": {"content": "旧摘要"},
                    "alternate": [{"href": "https://example.com/seen"}],
                    "origin": {"title": "旧来源"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts,
                },
            ]
        }
    )
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        cursor_item_id="entry/seen",
        limit=10,
    )

    assert len(items) == 1
    assert items[0]["raw_payload"]["freshrss_id"] == "entry/accepted"
    assert report["raw_head_cursor_id"] == "entry/broken"
    assert report["accepted_cursor_id"] == "entry/accepted"
    assert report["next_cursor_id"] == "entry/accepted"


@patch("services.freshrss.client._request_with_retry")
def test_fetch_freshrss_intel_items_stops_cursor_advance_when_cursor_gap_detected(mock_request):
    article_ts = int(datetime(2026, 4, 17, 10, 0, tzinfo=timezone.utc).timestamp())
    auth_resp = _make_fake_response(text=FAKE_AUTH_RESPONSE)
    tag_list_resp = _make_fake_tag_list_response()
    fetch_resp = _make_fake_response(
        json_body={
            "items": [
                {
                    "id": "entry/new-1",
                    "title": "增量新闻",
                    "summary": {"content": "摘要"},
                    "alternate": [{"href": "https://example.com/1"}],
                    "origin": {"title": "来源1"},
                    "categories": ["user/-/label/情报源"],
                    "published": article_ts + 100,
                }
            ],
        }
    )
    mock_request.side_effect = [auth_resp, tag_list_resp, fetch_resp]

    items, report = fetch_freshrss_intel_items(
        base_url="https://rss.example.com",
        user="admin",
        password="secret",
        cursor_item_id="entry/seen",
        limit=10,
        now=datetime(2026, 4, 17, 11, 0, tzinfo=timezone.utc),
    )

    assert len(items) == 1
    assert report["status"] == "cursor_gap_detected"
    assert report["cursor_advance_safe"] is False
    assert report["accepted_cursor_id"] == "entry/new-1"
    assert report["next_cursor_id"] == ""
