"""WealthPulse news linker app service."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from services.wealthpulse.news_linker import annotate_article_holding_mentions
from services.wealthpulse.store import list_holdings


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    account: str = "",
    limit: int = 10,
    now: datetime | None = None,
) -> dict:
    """Build one recent holding-news signal digest."""
    current = (now or datetime.now()).replace(microsecond=0)
    normalized_since_days = max(int(since_days or 7), 1)
    normalized_limit = max(int(limit or 10), 1)
    holdings = list_holdings(
        db_path,
        status="active",
        account=account,
        limit=max(normalized_limit * 5, 20),
        now=current,
    )
    items = _list_recent_holding_articles(
        db_path,
        holdings=holdings,
        since=current - timedelta(days=normalized_since_days),
        limit=normalized_limit,
    )
    summary = {
        "holding_count": len(holdings),
        "matched_article_count": len(items),
        "matched_symbol_count": len({symbol for item in items for symbol in item.get("portfolio_mentions", [])}),
    }
    payload = {
        "generated_at": current.isoformat(),
        "since_days": normalized_since_days,
        "account": account,
        "summary": summary,
        "items": items,
    }
    payload["message"] = render_news_linker(payload)
    return payload


def render_news_linker(payload: dict) -> str:
    """Render one human-readable holding-news digest."""
    summary = dict(payload.get("summary", {}) or {})
    items = list(payload.get("items", []) or [])
    lines = [
        "# WealthPulse News Linker",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        f"- 观察窗口：最近 {payload.get('since_days', 0)} 天",
        (
            f"- Active 持仓：{summary.get('holding_count', 0)}"
            f" | 命中文章：{summary.get('matched_article_count', 0)}"
            f" | 命中 symbol：{summary.get('matched_symbol_count', 0)}"
        ),
    ]
    if not items:
        lines.extend(["", "- 当前窗口内没有命中持仓的文章。"])
        return "\n".join(lines).strip()

    lines.extend(["", "## Matched Articles", ""])
    for item in items:
        lines.append(
            f"- {item['published_at']} | {item['title']} | {item['portfolio_mention_text'] or '未命中'} | 来源 {item['source'] or '未知'}"
        )
    return "\n".join(lines).strip()


def _list_recent_holding_articles(
    db_path: str,
    *,
    holdings: list[dict],
    since: datetime,
    limit: int,
) -> list[dict]:
    if not holdings:
        return []
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        table_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'ingested_articles'"
        ).fetchone()
        if table_row is None:
            return []
        rows = conn.execute(
            """
            SELECT article_id, title, url, source, published, payload_json, last_seen_at
            FROM ingested_articles
            ORDER BY published DESC, last_seen_at DESC, article_id DESC
            LIMIT ?
            """,
            (max(int(limit or 10) * 5, 50),),
        ).fetchall()

    items: list[dict] = []
    for row in rows:
        article = _article_row_to_dict(row)
        if _coerce_article_datetime(article) < since:
            continue
        annotated = annotate_article_holding_mentions(article, holdings)
        if not annotated.get("portfolio_mentions"):
            continue
        items.append(annotated)
        if len(items) >= max(int(limit or 10), 1):
            break
    return items


def _article_row_to_dict(row: sqlite3.Row) -> dict:
    payload = _load_payload(row["payload_json"])
    summary = str(payload.get("summary", "") or payload.get("content", "") or "")
    published_value = int(row["published"] or 0)
    return {
        "article_id": str(row["article_id"] or ""),
        "title": str(row["title"] or ""),
        "url": str(row["url"] or ""),
        "source": str(row["source"] or ""),
        "published": published_value,
        "published_at": _format_article_published_at(published_value, row["last_seen_at"]),
        "summary": summary[:500],
    }


def _coerce_article_datetime(article: dict) -> datetime:
    published = int(article.get("published", 0) or 0)
    if published > 0:
        return datetime.fromtimestamp(published)
    published_at = str(article.get("published_at", "") or "").strip()
    if published_at:
        return datetime.fromisoformat(published_at)
    return datetime.fromtimestamp(0)


def _format_article_published_at(published: int, fallback: object) -> str:
    if int(published or 0) > 0:
        return datetime.fromtimestamp(int(published)).replace(microsecond=0).isoformat()
    return str(fallback or "").strip()


def _load_payload(value: object) -> dict:
    try:
        payload = json.loads(str(value or "{}"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}
