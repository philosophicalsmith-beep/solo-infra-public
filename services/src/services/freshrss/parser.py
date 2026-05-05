"""FreshRSS article parsing helpers."""

from collections.abc import Mapping

from bs4 import BeautifulSoup


def clean_html(html: str) -> str:
    """Convert article HTML to plain text."""
    if not html:
        return ""

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text(separator=" ", strip=True)


def parse_article(item: dict, content_limit: int = 1000) -> dict | None:
    """Parse a Google Reader API article payload into a normalized dict."""
    if not isinstance(item, Mapping):
        return None

    article_id = str(item.get("id", "") or "")
    title = str(item.get("title", "无标题") or "无标题")

    content_html = ""
    summary = item.get("summary")
    content = item.get("content")
    if isinstance(summary, Mapping):
        content_html = str(summary.get("content", "") or "")
    elif isinstance(content, Mapping):
        content_html = str(content.get("content", "") or "")

    content_text = clean_html(content_html)
    if len(content_text) > content_limit:
        content_text = content_text[:content_limit] + "..."

    url = ""
    alternate = item.get("alternate")
    canonical = item.get("canonical")
    if isinstance(alternate, list) and alternate and isinstance(alternate[0], Mapping):
        url = str(alternate[0].get("href", "") or "")
    elif isinstance(canonical, list) and canonical and isinstance(canonical[0], Mapping):
        url = str(canonical[0].get("href", "") or "")

    origin = item.get("origin")
    source = "未知来源"
    if isinstance(origin, Mapping):
        source = str(origin.get("title", "未知来源") or "未知来源")

    category = ""
    for cat in item.get("categories", []):
        if isinstance(cat, str) and "/label/" in cat:
            category = cat.split("/label/")[-1]
            break

    return {
        "id": article_id,
        "title": title,
        "content": content_text,
        "url": url,
        "source": source,
        "category": category,
        "published": item.get("published", 0),
    }
