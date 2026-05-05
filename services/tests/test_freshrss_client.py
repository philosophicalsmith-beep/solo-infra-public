"""Tests for FreshRSS client helpers."""

from __future__ import annotations

import httpx
import pytest

from services.freshrss import client


def test_request_with_retry_retries_connect_error_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    sleeps: list[float] = []
    request = httpx.Request("GET", "https://rss.example.com")

    def fake_request(method: str, url: str, **kwargs) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    monkeypatch.setattr(client.httpx, "request", fake_request)
    monkeypatch.setattr(client.time, "sleep", sleeps.append)

    response = client._request_with_retry("GET", "https://rss.example.com", timeout=10)

    assert response.status_code == 200
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_request_with_retry_retries_timeout_then_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    request = httpx.Request("GET", "https://rss.example.com")

    def fake_request(method: str, url: str, **kwargs) -> httpx.Response:
        raise httpx.TimeoutException("slow", request=request)

    monkeypatch.setattr(client.httpx, "request", fake_request)
    monkeypatch.setattr(client.time, "sleep", sleeps.append)

    with pytest.raises(httpx.TimeoutException):
        client._request_with_retry("GET", "https://rss.example.com", timeout=10)

    assert sleeps == [0.5, 1.0]


def test_get_auth_token_returns_token(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("POST", "https://rss.example.com/api/greader.php/accounts/ClientLogin")

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        assert method == "POST"
        assert kwargs["data"] == {"Email": "alice", "Passwd": "secret"}
        return httpx.Response(200, text="SID=foo\nAuth=test-token\n", request=request)

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    token = client.get_auth_token("https://rss.example.com", "alice", "secret")

    assert token == "test-token"


def test_get_auth_token_wraps_connect_error(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("POST", "https://rss.example.com/api/greader.php/accounts/ClientLogin")

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(ConnectionError, match="无法连接到 FreshRSS: https://rss.example.com"):
        client.get_auth_token("https://rss.example.com", "alice", "secret")


def test_get_auth_token_reports_missing_auth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("POST", "https://rss.example.com/api/greader.php/accounts/ClientLogin")

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        return httpx.Response(200, text="SID=foo\nLSID=bar\n", request=request)

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(ValueError, match="FreshRSS 登录响应中找不到 Auth Token"):
        client.get_auth_token("https://rss.example.com", "alice", "secret")


def test_fetch_articles_normalizes_items(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("GET", "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/reading-list")
    parsed_items: list[dict] = []

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        assert method == "GET"
        assert kwargs["headers"] == {"Authorization": "GoogleLogin auth=token"}
        assert kwargs["params"]["n"] == 20
        assert kwargs["params"]["ot"] == 1_700_000_000 - 6 * 3600
        return httpx.Response(
            200,
            json={
                "items": [
                    {"id": "1", "title": "A"},
                    {"id": "2", "title": "B"},
                ]
            },
            request=request,
        )

    def fake_parse_article(item: dict) -> dict | None:
        parsed_items.append(item)
        if item["id"] == "2":
            return None
        return {"id": item["id"], "title": item["title"]}

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)
    monkeypatch.setattr(client, "parse_article", fake_parse_article)
    monkeypatch.setattr(client.time, "time", lambda: 1_700_000_000)

    articles = client.fetch_articles("https://rss.example.com", "token", since_hours=6, limit=20)

    assert parsed_items == [{"id": "1", "title": "A"}, {"id": "2", "title": "B"}]
    assert articles == [{"id": "1", "title": "A"}]


def test_fetch_articles_wraps_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("GET", "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/reading-list")

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        raise httpx.TimeoutException("slow", request=request)

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(TimeoutError, match="拉取 FreshRSS 文章超时: https://rss.example.com"):
        client.fetch_articles("https://rss.example.com", "token")


def test_fetch_articles_reports_invalid_response_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    request = httpx.Request("GET", "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/reading-list")

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        return httpx.Response(200, json=["not-a-dict"], request=request)

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    with pytest.raises(ValueError, match="FreshRSS 文章响应格式非法"):
        client.fetch_articles("https://rss.example.com", "token")


def test_fetch_articles_requires_token() -> None:
    with pytest.raises(ValueError, match="FreshRSS token 不能为空"):
        client.fetch_articles("https://rss.example.com", "")


def test_fetch_stream_items_uses_cursor_pagination_until_seen_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = httpx.Request(
        "GET",
        "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/user/-/label/知识源",
    )
    seen_params: list[dict] = []

    responses = [
        httpx.Response(
            200,
            json={
                "items": [
                    {"id": "entry/new-3", "title": "A"},
                    {"id": "entry/new-2", "title": "B"},
                ],
                "continuation": "page-2",
            },
            request=request,
        ),
        httpx.Response(
            200,
            json={
                "items": [
                    {"id": "entry/new-1", "title": "C"},
                    {"id": "entry/seen", "title": "Seen"},
                    {"id": "entry/old", "title": "Old"},
                ]
            },
            request=request,
        ),
    ]

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        assert method == "GET"
        seen_params.append(dict(kwargs["params"]))
        return responses[len(seen_params) - 1]

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    items, meta = client.fetch_stream_items(
        base_url="https://rss.example.com",
        token="token",
        stream_id="user/-/label/知识源",
        cursor_item_id="entry/seen",
        limit=2,
    )

    assert [item["id"] for item in items] == [
        "entry/new-3",
        "entry/new-2",
        "entry/new-1",
    ]
    assert seen_params == [
        {"output": "json", "n": 2},
        {"output": "json", "n": 2, "c": "page-2"},
    ]
    assert meta["cursor_mode"] is True
    assert meta["cursor_hit"] is True
    assert meta["cursor_advance_safe"] is True
    assert meta["cursor_status"] == "caught_up"
    assert meta["raw_head_cursor_id"] == "entry/new-3"
    assert meta["next_cursor_id"] == "entry/new-3"


def test_fetch_stream_items_does_not_offer_cursor_advance_when_cursor_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = httpx.Request(
        "GET",
        "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/user/-/label/知识源",
    )
    responses = [
        httpx.Response(
            200,
            json={
                "items": [
                    {"id": "entry/new-2", "title": "A"},
                    {"id": "entry/new-1", "title": "B"},
                ],
                "continuation": "page-2",
            },
            request=request,
        ),
    ]

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        return responses[0]

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    items, meta = client.fetch_stream_items(
        base_url="https://rss.example.com",
        token="token",
        stream_id="user/-/label/知识源",
        cursor_item_id="entry/seen",
        limit=2,
        max_pages=1,
    )

    assert [item["id"] for item in items] == ["entry/new-2", "entry/new-1"]
    assert meta["cursor_mode"] is True
    assert meta["cursor_hit"] is False
    assert meta["cursor_advance_safe"] is False
    assert meta["cursor_status"] == "gap_detected"
    assert meta["raw_head_cursor_id"] == "entry/new-2"
    assert meta["next_cursor_id"] == ""


def test_fetch_stream_items_supports_unread_filter_and_full_pagination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = httpx.Request(
        "GET",
        "https://rss.example.com/api/greader.php/reader/api/0/stream/contents/user/-/label/知识源",
    )
    seen_params: list[dict] = []
    responses = [
        httpx.Response(
            200,
            json={
                "items": [
                    {"id": "entry/new-3", "title": "A"},
                    {"id": "entry/new-2", "title": "B"},
                ],
                "continuation": "page-2",
            },
            request=request,
        ),
        httpx.Response(
            200,
            json={
                "items": [
                    {"id": "entry/new-1", "title": "C"},
                ],
            },
            request=request,
        ),
    ]

    def fake_request_with_retry(method: str, url: str, **kwargs) -> httpx.Response:
        assert method == "GET"
        seen_params.append(dict(kwargs["params"]))
        return responses[len(seen_params) - 1]

    monkeypatch.setattr(client, "_request_with_retry", fake_request_with_retry)

    items, meta = client.fetch_stream_items(
        base_url="https://rss.example.com",
        token="token",
        stream_id="user/-/label/知识源",
        limit=2,
        max_pages=2,
        paginate_all=True,
        apply_since_filter=False,
        exclude_states=("user/-/state/com.google/read",),
        since_hours=None,
    )

    assert [item["id"] for item in items] == [
        "entry/new-3",
        "entry/new-2",
        "entry/new-1",
    ]
    assert seen_params == [
        {
            "output": "json",
            "n": 2,
            "xt": "user/-/state/com.google/read",
        },
        {
            "output": "json",
            "n": 2,
            "xt": "user/-/state/com.google/read",
            "c": "page-2",
        },
    ]
    assert meta["cursor_mode"] is False
    assert meta["pages_fetched"] == 2
    assert meta["continuation_used"] is True
