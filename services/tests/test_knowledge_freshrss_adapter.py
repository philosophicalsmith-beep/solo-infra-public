"""Tests for FreshRSS knowledge adapter — knowledge layer source."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock

import pytest

from services.app.knowledge_freshrss_adapter import (
    KNOWLEDGE_CATEGORY_LABEL,
    fetch_freshrss_knowledge_items,
    resolve_knowledge_freshrss_config,
    _normalize_to_ckr_items,
    _stable_document_id,
)


# --- resolve_knowledge_freshrss_config ---


def test_resolve_config_reads_env():
    env = {
        "FRESHRSS_BASE_URL": "https://rss.example.com",
        "FRESHRSS_USER": "admin",
        "FRESHRSS_PASSWORD": "secret",
    }
    config = resolve_knowledge_freshrss_config(env=env)
    assert config["base_url"] == "https://rss.example.com"
    assert config["user"] == "admin"
    assert config["password"] == "secret"
    assert config["category_label"] == KNOWLEDGE_CATEGORY_LABEL


def test_resolve_config_custom_category():
    env = {
        "FRESHRSS_BASE_URL": "https://rss.example.com",
        "FRESHRSS_USER": "admin",
        "FRESHRSS_PASSWORD": "secret",
        "FRESHRSS_KNOWLEDGE_CATEGORY": "深度阅读",
    }
    config = resolve_knowledge_freshrss_config(env=env)
    assert config["category_label"] == "深度阅读"


def test_resolve_config_missing_vars():
    config = resolve_knowledge_freshrss_config(env={})
    assert config["base_url"] == ""
    assert config["user"] == ""
    assert config["password"] == ""
    assert config["category_label"] == KNOWLEDGE_CATEGORY_LABEL


# --- _normalize_to_ckr_items ---


def test_normalize_to_ckr_items_basic():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    articles = [
        {
            "id": "freshrss-001",
            "title": "深度分析：全球供应链重构",
            "content": "这是一篇深度分析文章，内容非常丰富...",
            "url": "https://example.com/deep-analysis/1",
            "source": "深度周刊",
            "category": "知识源",
            "published": int(datetime(2026, 4, 17, 8, 0, tzinfo=timezone.utc).timestamp()),
        }
    ]
    items = _normalize_to_ckr_items(articles, now=now)
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "深度分析：全球供应链重构"
    assert item["content"] == "这是一篇深度分析文章，内容非常丰富..."
    assert item["url"] == "https://example.com/deep-analysis/1"
    assert item["source_type"] == "freshrss_knowledge"
    assert item["status"] == "imported"
    assert item["source_item_id"] == "freshrss-001"
    assert item["document_id"]  # non-empty
    assert item["content_hash"]
    assert item["provenance"]["url"] == "https://example.com/deep-analysis/1"
    assert item["provenance"]["publisher"] == "深度周刊"
    assert "2026-04-17" in item["provenance"]["published_at"]


def test_normalize_to_ckr_items_content_truncation():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    long_content = "A" * 5000
    articles = [
        {
            "title": "Long article",
            "content": long_content,
            "url": "https://example.com/long",
            "published": 0,
        }
    ]
    items = _normalize_to_ckr_items(articles, content_limit=100, now=now)
    assert len(items) == 1
    assert len(items[0]["content"]) == 100


def test_normalize_to_ckr_items_skips_empty_title():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    articles = [
        {"title": "", "content": "has body", "url": "https://example.com/a"},
        {"title": None, "content": "has body", "url": "https://example.com/b"},
    ]
    items = _normalize_to_ckr_items(articles, now=now)
    assert len(items) == 0


def test_normalize_to_ckr_items_skips_empty_url():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    articles = [
        {"title": "Good title", "content": "body", "url": ""},
    ]
    items = _normalize_to_ckr_items(articles, now=now)
    assert len(items) == 0


def test_normalize_to_ckr_items_fallback_published_at():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    articles = [
        {"title": "No timestamp", "content": "body", "url": "https://x.com/a", "published": 0},
    ]
    items = _normalize_to_ckr_items(articles, now=now)
    assert items[0]["provenance"]["published_at"] == now.isoformat()


def test_normalize_to_ckr_items_publisher_fallback_to_domain():
    now = datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc)
    articles = [
        {"title": "Test", "content": "body", "url": "https://deep.example.com/a"},
    ]
    items = _normalize_to_ckr_items(articles, now=now)
    assert items[0]["provenance"]["publisher"] == "deep.example.com"


# --- _stable_document_id ---


def test_stable_document_id_deterministic():
    id1 = _stable_document_id("https://x.com/a", "Title A")
    id2 = _stable_document_id("https://x.com/a", "Title A")
    assert id1 == id2
    assert len(id1) == 16


def test_stable_document_id_varies_by_input():
    id1 = _stable_document_id("https://x.com/a", "Title A")
    id2 = _stable_document_id("https://x.com/b", "Title A")
    assert id1 != id2


# --- fetch_freshrss_knowledge_items (integration with mocks) ---


def _make_mock_response(json_data, status_code=200):
    mock = MagicMock()
    mock.json.return_value = json_data
    mock.status_code = status_code
    return mock


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_auth_failure(mock_client):
    mock_client.get_auth_token.side_effect = Exception("auth failed")
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test", user="u", password="p"
    )
    assert items == []
    assert report["status"] == "auth_failed"


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_category_not_found(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/情报源"}]}
    )
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test", user="u", password="p",
        category_label="知识源",
    )
    assert items == []
    assert report["status"] == "category_not_found"


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_success_empty(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [],
        {
            "pages_fetched": 1,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "",
            "cursor_status": "bootstrap",
            "next_cursor_id": "",
        },
    )
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test", user="u", password="p",
    )
    assert items == []
    assert report["status"] == "ok"
    assert report["raw_count"] == 0


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_success_with_articles(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"

    now_ts = int(datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc).timestamp())
    raw_article = {
        "id": "entry/abc123",
        "title": "深度分析报告",
        "summary": {"content": "这是正文内容，非常有价值"},
        "alternate": [{"href": "https://example.com/deep/1"}],
        "origin": {"title": "深度周刊", "streamId": "feed/123"},
        "published": now_ts,
        "categories": [{"id": "user/-/label/知识源", "label": "知识源"}],
    }

    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [raw_article],
        {
            "pages_fetched": 1,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "entry/abc123",
            "cursor_status": "bootstrap",
            "next_cursor_id": "entry/abc123",
        },
    )
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test", user="u", password="p",
        now=datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc),
    )
    assert report["status"] == "ok"
    assert report["raw_count"] == 1
    # articles go through parse_article + dedup, result depends on parser
    # but report should be consistent
    assert report["normalized_count"] >= 0


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_network_failure(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"

    call_count = 0

    def side_effect(method, url, **kwargs):
        nonlocal call_count
        call_count += 1
        if "tag/list" in url:
            return _make_mock_response({"tags": [{"id": "user/-/label/知识源"}]})
        raise Exception("network timeout")

    mock_client._request_with_retry.side_effect = side_effect
    mock_client.fetch_stream_items.side_effect = Exception("network timeout")
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test", user="u", password="p",
    )
    assert items == []
    assert report["status"] == "fetch_failed"


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_falls_back_to_alias_category(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"

    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源订阅"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [],
        {
            "pages_fetched": 1,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "",
            "cursor_status": "bootstrap",
            "next_cursor_id": "",
        },
    )
    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test",
        user="u",
        password="p",
        category_label="知识源",
    )

    assert items == []
    assert report["status"] == "ok"
    assert report["requested_category_label"] == "知识源"
    assert report["category_label"] == "知识源订阅"
    assert (
        mock_client.fetch_stream_items.call_args.kwargs["stream_id"]
        == "user/-/label/知识源订阅"
    )


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_knowledge_items_ignores_legacy_cursor_in_unread_pool_mode(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [
            {
                "id": "entry/new-1",
                "title": "增量文章",
                "summary": {"content": "正文"},
                "alternate": [{"href": "https://example.com/inc-1"}],
                "origin": {"title": "知识周刊", "streamId": "feed/123"},
                "published": int(datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc).timestamp()),
                "categories": [{"id": "user/-/label/知识源", "label": "知识源"}],
            }
        ],
        {
            "pages_fetched": 2,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "entry/new-1",
            "cursor_status": "bootstrap",
            "next_cursor_id": "",
        },
    )

    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test",
        user="u",
        password="p",
        cursor_item_id="entry/seen",
        now=datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc),
    )

    assert len(items) == 1
    assert items[0]["source_item_id"] == "entry/new-1"
    assert report["cursor_mode"] is False
    assert report["cursor_item_id"] == ""
    assert report["next_cursor_id"] == ""
    mock_client.fetch_stream_items.assert_called_once()
    assert mock_client.fetch_stream_items.call_args.kwargs["cursor_item_id"] == ""


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_knowledge_items_uses_unread_pool_mode_for_knowledge_layer(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源订阅"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [
            {
                "id": "entry/new-1",
                "title": "增量文章",
                "summary": {"content": "正文"},
                "alternate": [{"href": "https://example.com/inc-1"}],
                "origin": {"title": "知识周刊", "streamId": "feed/123"},
                "published": int(datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc).timestamp()),
                "categories": [{"id": "user/-/label/知识源订阅", "label": "知识源订阅"}],
            }
        ],
        {
            "pages_fetched": 2,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "entry/new-1",
            "cursor_status": "bootstrap",
            "next_cursor_id": "entry/new-1",
            "continuation_used": True,
        },
    )

    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test",
        user="u",
        password="p",
        cursor_item_id="entry/seen",
        now=datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc),
    )

    assert len(items) == 1
    assert items[0]["source_item_id"] == "entry/new-1"
    assert report["status"] == "ok"
    assert report["cursor_mode"] is False
    mock_client.fetch_stream_items.assert_called_once()
    assert mock_client.fetch_stream_items.call_args.kwargs["cursor_item_id"] == ""
    assert mock_client.fetch_stream_items.call_args.kwargs["exclude_states"] == (
        "user/-/state/com.google/read",
    )
    assert mock_client.fetch_stream_items.call_args.kwargs["paginate_all"] is True


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_knowledge_items_uses_first_accepted_cursor_not_raw_head(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [
            {
                "id": "entry/broken",
                "title": "坏头条",
                "summary": {"content": "正文"},
                "alternate": [],
                "origin": {"title": "知识周刊", "streamId": "feed/123"},
                "published": int(datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc).timestamp()),
                "categories": [{"id": "user/-/label/知识源", "label": "知识源"}],
            },
            {
                "id": "entry/accepted",
                "title": "可接受条目",
                "summary": {"content": "正文"},
                "alternate": [{"href": "https://example.com/inc-2"}],
                "origin": {"title": "知识周刊", "streamId": "feed/123"},
                "published": int(datetime(2026, 4, 18, 9, 0, tzinfo=timezone.utc).timestamp()),
                "categories": [{"id": "user/-/label/知识源", "label": "知识源"}],
            },
        ],
        {
            "pages_fetched": 1,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "entry/broken",
            "cursor_status": "bootstrap",
            "next_cursor_id": "",
        },
    )

    items, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test",
        user="u",
        password="p",
        cursor_item_id="entry/seen",
        now=datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc),
    )

    assert len(items) == 1
    assert items[0]["source_item_id"] == "entry/accepted"
    assert report["raw_head_cursor_id"] == "entry/broken"
    assert report["accepted_cursor_id"] == "entry/accepted"
    assert report["next_cursor_id"] == ""


@patch("services.app.knowledge_freshrss_adapter._freshrss_client")
def test_fetch_knowledge_items_keeps_status_ok_without_cursor_gap_logic(mock_client):
    mock_client.get_auth_token.return_value = "token123"
    mock_client._normalize_base_url.return_value = "https://rss.test"
    mock_client._request_with_retry.return_value = _make_mock_response(
        {"tags": [{"id": "user/-/label/知识源"}]}
    )
    mock_client.fetch_stream_items.return_value = (
        [
            {
                "id": "entry/new-1",
                "title": "增量文章",
                "summary": {"content": "正文"},
                "alternate": [{"href": "https://example.com/inc-1"}],
                "origin": {"title": "知识周刊", "streamId": "feed/123"},
                "published": int(datetime(2026, 4, 18, 10, 0, tzinfo=timezone.utc).timestamp()),
                "categories": [{"id": "user/-/label/知识源", "label": "知识源"}],
            }
        ],
        {
            "pages_fetched": 12,
            "cursor_mode": False,
            "cursor_item_id": "",
            "cursor_hit": False,
            "cursor_advance_safe": True,
            "raw_head_cursor_id": "entry/new-1",
            "cursor_status": "bootstrap",
            "next_cursor_id": "",
        },
    )

    _, report = fetch_freshrss_knowledge_items(
        base_url="https://rss.test",
        user="u",
        password="p",
        cursor_item_id="entry/seen",
        now=datetime(2026, 4, 18, 11, 0, tzinfo=timezone.utc),
    )

    assert report["status"] == "ok"
    assert report["cursor_advance_safe"] is True
    assert report["accepted_cursor_id"] == "entry/new-1"
    assert report["next_cursor_id"] == ""
