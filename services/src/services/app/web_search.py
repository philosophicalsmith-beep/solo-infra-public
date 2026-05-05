"""Public web search service backed by Tavily-compatible API."""

from collections.abc import Sequence
from urllib.parse import urlparse

import httpx


DEFAULT_WEB_SEARCH_BASE_URL = "https://api.tavily.com/search"
SUPPORTED_WEB_SEARCH_PROVIDERS = {"tavily"}


def search_web(
    query: str,
    *,
    api_key: str,
    provider: str = "tavily",
    base_url: str = DEFAULT_WEB_SEARCH_BASE_URL,
    max_results: int = 5,
    search_depth: str = "basic",
    timeout_seconds: float = 20.0,
    include_domains: list[str] | None = None,
    http_post=httpx.post,
) -> dict:
    """Run a public web search and normalize the response."""
    normalized_query = str(query or "").strip()
    normalized_provider = str(provider or "").strip().lower() or "tavily"
    if not normalized_query:
        return _error_result(
            provider=str(provider or "").strip() or "unknown",
            query="",
            error="query_empty",
            message="搜索词不能为空。",
        )

    if normalized_provider not in SUPPORTED_WEB_SEARCH_PROVIDERS:
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="provider_unsupported",
            message=f"不支持的 web_search provider：{normalized_provider}",
        )

    normalized_base_url = str(base_url or "").strip() or DEFAULT_WEB_SEARCH_BASE_URL
    parsed = urlparse(normalized_base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="base_url_invalid",
            message="web_search base_url 必须是合法的 http/https URL",
        )

    normalized_api_key = str(api_key or "").strip()
    if not normalized_api_key:
        return {
            "status": "disabled",
            "provider": normalized_provider,
            "query": normalized_query,
            "result_count": 0,
            "results": [],
            "error": "api_key_missing",
            "message": "TAVILY_API_KEY 未设置，无法执行公网搜索。",
        }

    try:
        normalized_max_results = max(1, min(int(max_results or 5), 10))
    except (TypeError, ValueError):
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="max_results_invalid",
            message="web_search max_results 必须是合法整数。",
        )

    try:
        normalized_timeout = max(float(timeout_seconds or 20.0), 1.0)
    except (TypeError, ValueError):
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="timeout_invalid",
            message="web_search timeout_seconds 必须是合法数字。",
        )

    payload = {
        "api_key": normalized_api_key,
        "query": normalized_query,
        "max_results": normalized_max_results,
        "search_depth": _normalize_search_depth(search_depth),
        "include_answer": False,
        "include_raw_content": False,
    }
    normalized_domains = _normalize_include_domains(include_domains)
    if normalized_domains:
        payload["include_domains"] = normalized_domains

    try:
        response = http_post(normalized_base_url, json=payload, timeout=normalized_timeout)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status_code = getattr(exc.response, "status_code", "unknown")
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="http_error",
            message=f"web_search 请求返回非成功状态：{status_code}",
        )
    except httpx.HTTPError as exc:
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="request_failed",
            message=f"web_search 请求失败：{exc}",
        )

    try:
        body = response.json()
    except (ValueError, TypeError):
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="response_invalid",
            message="web_search 响应不是合法 JSON。",
        )
    if not isinstance(body, dict):
        return _error_result(
            provider=normalized_provider,
            query=normalized_query,
            error="response_invalid",
            message="web_search 响应不是合法 JSON。",
        )

    raw_results = list(body.get("results", []) or [])
    normalized_results = [
        {
            "title": str(item.get("title", "") or ""),
            "url": str(item.get("url", "") or ""),
            "snippet": str(item.get("content", "") or ""),
            "source": str(item.get("source", "") or ""),
            "score": float(item.get("score", 0) or 0),
            "published_at": str(item.get("published_date", "") or ""),
        }
        for item in raw_results
        if str(item.get("url", "") or "").strip()
    ]
    return {
        "status": "ok",
        "provider": normalized_provider,
        "query": normalized_query,
        "result_count": len(normalized_results),
        "results": normalized_results,
    }


def _error_result(
    *,
    provider: str,
    query: str,
    error: str,
    message: str,
) -> dict:
    return {
        "status": "error",
        "provider": provider,
        "query": query,
        "result_count": 0,
        "results": [],
        "error": error,
        "message": message,
    }


def _normalize_search_depth(search_depth: str) -> str:
    normalized_search_depth = str(search_depth or "basic").strip().lower() or "basic"
    if normalized_search_depth not in {"basic", "advanced"}:
        return "basic"
    return normalized_search_depth


def _normalize_include_domains(include_domains: Sequence[str] | None) -> list[str]:
    if not include_domains:
        return []

    normalized_domains: list[str] = []
    seen_domains: set[str] = set()
    for domain in include_domains:
        normalized_domain = str(domain).strip()
        if not normalized_domain or normalized_domain in seen_domains:
            continue
        seen_domains.add(normalized_domain)
        normalized_domains.append(normalized_domain)
    return normalized_domains
