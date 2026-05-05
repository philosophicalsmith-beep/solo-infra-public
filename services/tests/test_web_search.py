"""Tests for public web search service."""

import httpx

from services.app.web_search import search_web


def test_search_web_returns_disabled_when_api_key_missing():
    result = search_web("MCP protocol", api_key="")

    assert result["status"] == "disabled"
    assert result["error"] == "api_key_missing"
    assert result["results"] == []


def test_search_web_normalizes_tavily_response():
    def fake_post(url, json, timeout):
        assert url == "https://api.tavily.com/search"
        assert json["query"] == "MCP protocol"
        assert json["max_results"] == 3
        assert timeout == 12.0
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "MCP protocol overview",
                        "url": "https://example.com/mcp",
                        "content": "Model Context Protocol introduction",
                        "source": "Example",
                        "score": 0.91,
                        "published_date": "2026-03-30",
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    result = search_web(
        "MCP protocol",
        api_key="key",
        max_results=3,
        timeout_seconds=12.0,
        http_post=fake_post,
    )

    assert result == {
        "status": "ok",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 1,
        "results": [
            {
                "title": "MCP protocol overview",
                "url": "https://example.com/mcp",
                "snippet": "Model Context Protocol introduction",
                "source": "Example",
                "score": 0.91,
                "published_at": "2026-03-30",
            }
        ],
    }


def test_search_web_rejects_invalid_base_url():
    result = search_web("MCP protocol", api_key="key", base_url="ftp://bad-url")

    assert result == {
        "status": "error",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "base_url_invalid",
        "message": "web_search base_url 必须是合法的 http/https URL",
    }


def test_search_web_returns_error_for_unsupported_provider():
    result = search_web("MCP protocol", api_key="key", provider="bing")

    assert result == {
        "status": "error",
        "provider": "bing",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "provider_unsupported",
        "message": "不支持的 web_search provider：bing",
    }


def test_search_web_returns_error_for_invalid_max_results():
    result = search_web("MCP protocol", api_key="key", max_results="many")

    assert result == {
        "status": "error",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "max_results_invalid",
        "message": "web_search max_results 必须是合法整数。",
    }


def test_search_web_returns_error_for_invalid_timeout():
    result = search_web("MCP protocol", api_key="key", timeout_seconds="fast")

    assert result == {
        "status": "error",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "timeout_invalid",
        "message": "web_search timeout_seconds 必须是合法数字。",
    }


def test_search_web_returns_error_when_request_fails():
    def fake_post(url, json, timeout):
        raise httpx.ConnectError("boom", request=httpx.Request("POST", url))

    result = search_web("MCP protocol", api_key="key", http_post=fake_post)

    assert result["status"] == "error"
    assert result["provider"] == "tavily"
    assert result["query"] == "MCP protocol"
    assert result["result_count"] == 0
    assert result["results"] == []
    assert result["error"] == "request_failed"
    assert "web_search 请求失败" in result["message"]


def test_search_web_returns_error_when_http_status_is_bad():
    def fake_post(url, json, timeout):
        request = httpx.Request("POST", url)
        response = httpx.Response(503, json={"detail": "unavailable"}, request=request)
        raise httpx.HTTPStatusError("bad gateway", request=request, response=response)

    result = search_web("MCP protocol", api_key="key", http_post=fake_post)

    assert result == {
        "status": "error",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "http_error",
        "message": "web_search 请求返回非成功状态：503",
    }


def test_search_web_returns_error_when_response_json_is_invalid():
    def fake_post(url, json, timeout):
        class BadResponse:
            def raise_for_status(self):
                return None

            def json(self):
                raise ValueError("invalid json")

        return BadResponse()

    result = search_web("MCP protocol", api_key="key", http_post=fake_post)

    assert result == {
        "status": "error",
        "provider": "tavily",
        "query": "MCP protocol",
        "result_count": 0,
        "results": [],
        "error": "response_invalid",
        "message": "web_search 响应不是合法 JSON。",
    }


def test_search_web_defaults_invalid_search_depth_and_filters_domains():
    captured = {}

    def fake_post(url, json, timeout):
        captured["payload"] = json
        return httpx.Response(
            200,
            json={"results": []},
            request=httpx.Request("POST", url),
        )

    result = search_web(
        "MCP protocol",
        api_key="key",
        search_depth="weird",
        include_domains=["example.com", " ", "example.com", "docs.example.com"],
        http_post=fake_post,
    )

    assert result["status"] == "ok"
    assert captured["payload"]["search_depth"] == "basic"
    assert captured["payload"]["include_domains"] == ["example.com", "docs.example.com"]
