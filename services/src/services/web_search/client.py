"""Web search service using Tavily API.

失败时返回空列表，不阻断上游流程。
"""

import httpx


def search(query: str, api_key: str, max_results: int = 5) -> list[dict]:
    """调用 Tavily Search API 搜索补充多角度来源。

    返回:
        [{"title": str, "url": str, "snippet": str}, ...]
    """
    if not api_key or not query:
        return []
    try:
        response = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
            timeout=15,
        )
        if response.status_code != 200:
            return []
        results = response.json().get("results", [])
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("content", ""),
            }
            for r in results[:max_results]
        ]
    except Exception:
        return []
