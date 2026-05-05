"""FreshRSS read-marker helpers."""

import httpx


def mark_article_as_read(base_url: str, token: str, article_id: str) -> None:
    """Mark a single article as read in FreshRSS."""
    if not article_id:
        raise ValueError("文章 ID 不能为空")

    try:
        response = httpx.post(
            f"{base_url}/api/greader.php/reader/api/0/edit-tag",
            headers={"Authorization": f"GoogleLogin auth={token}"},
            params={"client": "solo-agent"},
            data={
                "ac": "edit-tags",
                "i": article_id,
                "a": "user/-/state/com.google/read",
                "async": "true",
            },
            timeout=15,
        )
        response.raise_for_status()
    except httpx.ConnectError as exc:
        raise ConnectionError("无法连接到 FreshRSS，标记已读失败") from exc
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"标记已读失败 (HTTP {exc.response.status_code})") from exc


def mark_articles_as_read(base_url: str, token: str, article_ids: list[str]) -> int:
    """Mark many articles as read, continuing past per-item failures."""
    success_count = 0
    for article_id in article_ids:
        try:
            mark_article_as_read(base_url, token, article_id)
            success_count += 1
        except Exception as exc:
            print(f"[FreshRSS] 标记失败（{article_id}）：{exc}")
    return success_count
