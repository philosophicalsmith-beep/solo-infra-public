"""FreshRSS API client helpers."""

import time
from urllib.parse import urlparse

import httpx

from services.freshrss.parser import parse_article


def _request_with_retry(method: str, url: str, retries: int = 3, **kwargs) -> httpx.Response:
    """Retry transient FreshRSS network failures with a short backoff."""
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = httpx.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except httpx.ConnectError as exc:
            last_error = exc
        except httpx.TimeoutException as exc:
            last_error = exc
        if attempt < retries - 1:
            time.sleep(0.5 * (attempt + 1))

    if last_error is not None:
        raise last_error
    raise RuntimeError("FreshRSS 请求失败，但未捕获到底层异常")


def get_auth_token(base_url: str, user: str, password: str) -> str:
    """Fetch a Google Reader auth token from FreshRSS."""
    normalized_base_url = _normalize_base_url(base_url)
    normalized_user = str(user or "").strip()
    normalized_password = str(password or "").strip()
    if not normalized_user:
        raise ValueError("FreshRSS user 不能为空")
    if not normalized_password:
        raise ValueError("FreshRSS password 不能为空")

    login_url = f"{normalized_base_url}/api/greader.php/accounts/ClientLogin"
    data = {"Email": normalized_user, "Passwd": normalized_password}

    try:
        response = _request_with_retry(
            "POST",
            login_url,
            data=data,
            timeout=15,
        )
    except httpx.ConnectError as exc:
        raise ConnectionError(f"无法连接到 FreshRSS: {normalized_base_url}") from exc
    except httpx.TimeoutException as exc:
        raise TimeoutError(f"连接 FreshRSS 超时: {normalized_base_url}") from exc
    except httpx.HTTPStatusError as exc:
        raise ValueError(
            f"FreshRSS 登录失败 (HTTP {exc.response.status_code})"
        ) from exc

    for line in response.text.strip().splitlines():
        if line.startswith("Auth="):
            return line.split("=", 1)[1]

    raise ValueError("FreshRSS 登录响应中找不到 Auth Token")


def fetch_articles(
    base_url: str,
    token: str,
    since_hours: int = 24,
    limit: int = 250,
) -> list[dict]:
    """Fetch and normalize recent FreshRSS articles."""
    normalized_base_url = _normalize_base_url(base_url)
    normalized_token = str(token or "").strip()
    if not normalized_token:
        raise ValueError("FreshRSS token 不能为空")

    items, _ = fetch_stream_items(
        base_url=normalized_base_url,
        token=normalized_token,
        stream_id="reading-list",
        since_hours=since_hours,
        limit=limit,
    )

    articles: list[dict] = []
    for item in items:
        article = parse_article(item)
        if article:
            articles.append(article)
    return articles


def fetch_stream_items(
    *,
    base_url: str,
    token: str,
    stream_id: str,
    since_hours: int | None = None,
    limit: int = 250,
    cursor_item_id: str = "",
    max_pages: int = 12,
    paginate_all: bool = False,
    apply_since_filter: bool = True,
    exclude_states: tuple[str, ...] = (),
) -> tuple[list[dict], dict]:
    """Fetch FreshRSS stream items with optional cursor-based incremental paging."""
    normalized_base_url = _normalize_base_url(base_url)
    normalized_token = str(token or "").strip()
    if not normalized_token:
        raise ValueError("FreshRSS token 不能为空")
    normalized_limit = _coerce_positive_int(limit, field_name="limit")
    normalized_max_pages = _coerce_positive_int(max_pages, field_name="max_pages")
    normalized_cursor = str(cursor_item_id or "").strip()

    normalized_exclude_states = tuple(
        str(state or "").strip()
        for state in tuple(exclude_states or ())
        if str(state or "").strip()
    )
    since_timestamp: int | None = None
    if not normalized_cursor and apply_since_filter:
        effective_since_hours = 24 if since_hours is None else since_hours
        normalized_since_hours = _coerce_positive_int(
            effective_since_hours, field_name="since_hours"
        )
        since_timestamp = int(time.time()) - (normalized_since_hours * 3600)

    api_url = (
        f"{normalized_base_url}/api/greader.php/reader/api/0/stream/contents/{stream_id}"
    )
    headers = {"Authorization": f"GoogleLogin auth={normalized_token}"}
    collected: list[dict] = []
    continuation = ""
    cursor_hit = False
    pages_fetched = 0

    while True:
        params: dict[str, str | int | list[str]] = {"output": "json", "n": normalized_limit}
        if normalized_cursor:
            if continuation:
                params["c"] = continuation
        else:
            if continuation:
                params["c"] = continuation
            elif since_timestamp is not None:
                params["ot"] = since_timestamp
        if normalized_exclude_states:
            params["xt"] = (
                normalized_exclude_states[0]
                if len(normalized_exclude_states) == 1
                else list(normalized_exclude_states)
            )

        try:
            response = _request_with_retry(
                "GET",
                api_url,
                headers=headers,
                params=params,
                timeout=30,
            )
        except httpx.ConnectError as exc:
            raise ConnectionError(f"无法连接到 FreshRSS: {normalized_base_url}") from exc
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"拉取 FreshRSS 文章超时: {normalized_base_url}") from exc
        except httpx.HTTPStatusError as exc:
            raise ValueError(
                f"拉取文章失败 (HTTP {exc.response.status_code})"
            ) from exc

        body = _parse_stream_body(response)
        pages_fetched += 1
        items = body["items"]

        if not normalized_cursor:
            collected.extend(list(items))
            continuation = str(body.get("continuation") or "").strip()
            if not paginate_all or not continuation or pages_fetched >= normalized_max_pages:
                break
            continue

        for item in items:
            item_id = str(item.get("id") or "").strip()
            if item_id and item_id == normalized_cursor:
                cursor_hit = True
                break
            collected.append(item)

        continuation = str(body.get("continuation") or "").strip()
        if cursor_hit or not continuation:
            break
        if pages_fetched >= normalized_max_pages:
            break

    raw_head_cursor_id = ""
    if collected:
        raw_head_cursor_id = str(collected[0].get("id") or "").strip()
    cursor_advance_safe = (not normalized_cursor) or cursor_hit
    next_cursor = raw_head_cursor_id if cursor_advance_safe else ""
    cursor_status = "bootstrap"
    if normalized_cursor:
        cursor_status = "caught_up" if cursor_hit else "gap_detected"

    return collected, {
        "pages_fetched": pages_fetched,
        "cursor_mode": bool(normalized_cursor),
        "cursor_item_id": normalized_cursor,
        "cursor_hit": cursor_hit,
        "cursor_status": cursor_status,
        "cursor_advance_safe": cursor_advance_safe,
        "raw_head_cursor_id": raw_head_cursor_id,
        "next_cursor_id": next_cursor,
        "continuation_used": pages_fetched > 1,
    }


def _normalize_base_url(base_url: str) -> str:
    normalized_base_url = str(base_url or "").strip()
    if not normalized_base_url:
        raise ValueError("FreshRSS base_url 不能为空")
    parsed = urlparse(normalized_base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("FreshRSS base_url 必须是合法的 http/https URL")
    return normalized_base_url.rstrip("/")


def _coerce_positive_int(value: int, *, field_name: str) -> int:
    try:
        normalized_value = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"FreshRSS {field_name} 必须是正整数") from exc
    if normalized_value <= 0:
        raise ValueError(f"FreshRSS {field_name} 必须是正整数")
    return normalized_value


def _parse_stream_body(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except (TypeError, ValueError) as exc:
        raise ValueError("FreshRSS 文章响应格式非法") from exc
    if not isinstance(body, dict):
        raise ValueError("FreshRSS 文章响应格式非法")
    items = body.get("items", [])
    if not isinstance(items, list):
        raise ValueError("FreshRSS 文章响应格式非法")
    body["items"] = items
    return body
