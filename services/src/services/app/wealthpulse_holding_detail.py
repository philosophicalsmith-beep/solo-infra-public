"""WealthPulse 单标的详情读模型。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from services.wealthpulse.news_linker import annotate_article_holding_mentions
from services.wealthpulse.store import get_decision, get_holding, list_decisions, list_holdings, list_transactions


def execute(
    db_path: str,
    *,
    holding_id: str = "",
    symbol: str = "",
    account: str = "default",
    since_days: int = 30,
    article_limit: int = 20,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """返回单个 holding 的详情视图。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_since_days = max(int(since_days or 30), 1)
    normalized_article_limit = max(int(article_limit or 20), 1)
    window_start = current - timedelta(days=normalized_since_days)

    holding = get_holding(
        db_path,
        holding_id=holding_id,
        symbol=symbol,
        account=account,
        now=current,
    )
    transactions = _filter_recent_transactions(
        list_transactions(
            db_path,
            holding_id=holding["id"],
            account=holding["account"],
            limit=200,
        ),
        since=window_start,
    )
    decisions = _filter_recent_decisions(
        db_path,
        list_decisions(db_path, symbol=holding["symbol"], limit=200),
        since=window_start,
        holding=holding,
    )
    articles = _list_related_articles(
        db_path,
        holding=holding,
        decisions=decisions,
        since=window_start,
        limit=normalized_article_limit,
    )
    summary = _build_summary(
        holding=holding,
        transactions=transactions,
        decisions=decisions,
        articles=articles,
    )
    timeline = _build_timeline(
        transactions=transactions,
        decisions=decisions,
        articles=articles,
    )
    markdown = render_holding_detail(
        generated_at=current.isoformat(),
        since_days=normalized_since_days,
        holding=holding,
        summary=summary,
        transactions=transactions,
        decisions=decisions,
        articles=articles,
        timeline=timeline,
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": normalized_since_days,
        "holding": holding,
        "summary": summary,
        "transactions": transactions,
        "decisions": decisions,
        "articles": articles,
        "timeline": timeline,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_detail_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            holding=holding,
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_holding_detail(
    *,
    generated_at: str,
    since_days: int,
    holding: dict,
    summary: dict,
    transactions: list[dict],
    decisions: list[dict],
    articles: list[dict],
    timeline: list[dict],
) -> str:
    """渲染单标的 Markdown 详情。"""
    lines = [
        f"# WealthPulse Holding Detail · {holding['symbol']}",
        "",
        f"- 生成时间：{generated_at}",
        f"- 观察窗口：最近 {since_days} 天",
        f"- 账户：{holding['account']}",
        f"- 名称：{holding['name']}",
        f"- 状态：{holding['status']}",
        f"- 数量：{holding['quantity']}",
        f"- 均价：{holding['avg_cost']}",
        f"- 成本基准：{holding['cost_basis']}",
        (
            f"- 近期交易：{summary['transaction_count']}"
            f" | 决策：{summary['decision_count']}"
            f" | 相关文章：{summary['article_count']}"
        ),
    ]
    if holding.get("thesis"):
        lines.extend(["", "## Thesis", "", holding["thesis"]])

    lines.extend(["", "## Summary", ""])
    lines.append(f"- {summary['headline']}")
    if summary.get("last_activity_at"):
        lines.append(f"- 最近活动：{summary['last_activity_at']}")

    if timeline:
        lines.extend(["", "## Timeline", ""])
        for item in timeline:
            if item["kind"] == "transaction":
                lines.append(
                    f"- [transaction] {item['occurred_at']} | {item['action']} | 数量 {item['quantity']} | 金额 {item['amount']}"
                )
            elif item["kind"] == "decision":
                lines.append(
                    f"- [decision] {item['occurred_at']} | {item['action']} | {item['title']} | 状态 {item['status']}"
                )
            else:
                lines.append(
                    f"- [article] {item['occurred_at']} | {item['title']} | {item['article_source']}"
                )
    else:
        lines.extend(["", "## Timeline", "", "- 当前窗口内没有新的交易、决策或文章信号。"])

    if decisions:
        lines.extend(["", "## Decisions", ""])
        for item in decisions:
            lines.append(
                f"- {item['title']} | {item['action']} | {item['status']} | {item['decided_at']}"
            )

    if articles:
        lines.extend(["", "## Related Articles", ""])
        for item in articles:
            lines.append(
                f"- {item['title']} | {item['published_at']} | {' / '.join(item['reasons'])}"
            )

    return "\n".join(lines).strip() + "\n"


def _build_summary(*, holding: dict, transactions: list[dict], decisions: list[dict], articles: list[dict]) -> dict:
    open_decision_count = sum(1 for item in decisions if item["status"] == "open")
    realized_pnl_total = round(
        sum(float(item["realized_pnl"] or 0.0) for item in transactions if item["action"] == "sell"),
        6,
    )
    last_activity_at = max(
        [
            str(item.get("occurred_at", "") or "")
            for item in transactions
        ]
        + [
            str(item.get("decided_at", "") or "")
            for item in decisions
        ]
        + [
            str(item.get("published_at", "") or "")
            for item in articles
        ]
        + [""]
    )
    return {
        "transaction_count": len(transactions),
        "decision_count": len(decisions),
        "open_decision_count": open_decision_count,
        "article_count": len(articles),
        "reference_article_count": sum(1 for item in articles if "decision_reference" in item["reasons"]),
        "mention_article_count": sum(1 for item in articles if "portfolio_mention" in item["reasons"]),
        "realized_pnl_total": realized_pnl_total,
        "last_activity_at": last_activity_at,
        "headline": _build_headline(
            holding=holding,
            transaction_count=len(transactions),
            decision_count=len(decisions),
            article_count=len(articles),
            open_decision_count=open_decision_count,
        ),
    }


def _build_headline(*, holding: dict, transaction_count: int, decision_count: int, article_count: int, open_decision_count: int) -> str:
    symbol = holding["symbol"]
    if transaction_count or decision_count:
        return (
            f"{symbol} 近窗内有 {transaction_count} 笔交易、"
            f"{decision_count} 条决策，其中 open 决策 {open_decision_count} 条。"
        )
    if article_count:
        return f"{symbol} 没有新的交易或决策，但最近仍有 {article_count} 个文章信号。"
    return f"{symbol} 当前较安静，没有新的交易、决策或文章信号。"


def _filter_recent_transactions(transactions: list[dict], *, since: datetime) -> list[dict]:
    return [
        item
        for item in transactions
        if _parse_iso_datetime(item["occurred_at"]) >= since
    ]


def _filter_recent_decisions(db_path: str, decisions: list[dict], *, since: datetime, holding: dict) -> list[dict]:
    sibling_count = _count_symbol_siblings(db_path, symbol=holding["symbol"])
    filtered: list[dict] = []
    for item in decisions:
        if _parse_iso_datetime(item["decided_at"]) < since:
            continue
        if not _decision_matches_holding(item, holding=holding, sibling_count=sibling_count):
            continue
        filtered.append(item)
    return filtered


def _count_symbol_siblings(db_path: str, *, symbol: str) -> int:
    holdings = list_holdings(db_path, status="all", limit=200)
    return sum(1 for item in holdings if str(item.get("symbol", "") or "") == str(symbol or ""))


def _decision_matches_holding(decision: dict, *, holding: dict, sibling_count: int) -> bool:
    decision_holding_id = str(decision.get("holding_id", "") or "").strip()
    holding_id = str(holding.get("id", "") or "").strip()
    if decision_holding_id:
        return decision_holding_id == holding_id
    if sibling_count > 1:
        return False
    return str(decision.get("symbol", "") or "").strip().upper() == str(holding.get("symbol", "") or "").strip().upper()


def _list_related_articles(
    db_path: str,
    *,
    holding: dict,
    decisions: list[dict],
    since: datetime,
    limit: int,
) -> list[dict]:
    article_map: dict[str, dict] = {}
    article_refs = _collect_decision_article_refs(db_path, decisions=decisions)
    for article_id, payload in article_refs.items():
        article_map[article_id] = payload

    for article in _list_recent_holding_mentions(db_path, holding=holding, since=since, limit=limit * 3):
        article_id = article["article_id"]
        existing = article_map.get(article_id)
        if existing is None:
            article_map[article_id] = article
            continue
        merged_reasons = sorted(set(existing["reasons"] + article["reasons"]))
        existing["reasons"] = merged_reasons
        existing["portfolio_mentions"] = sorted(set(existing.get("portfolio_mentions", []) + article.get("portfolio_mentions", [])))
        if not existing.get("summary") and article.get("summary"):
            existing["summary"] = article["summary"]
        if article.get("published_at", "") > existing.get("published_at", ""):
            existing["published_at"] = article["published_at"]
        article_map[article_id] = existing

    articles = sorted(
        article_map.values(),
        key=lambda item: (
            str(item.get("published_at", "") or ""),
            str(item.get("article_id", "") or ""),
        ),
        reverse=True,
    )
    return articles[: max(limit, 1)]


def _collect_decision_article_refs(db_path: str, *, decisions: list[dict]) -> dict[str, dict]:
    articles: dict[str, dict] = {}
    for item in decisions:
        decision = get_decision(db_path, decision_id=item["id"])
        for link in decision.get("links", []):
            if str(link.get("to_type", "") or "") != "article":
                continue
            article_id = str(link.get("to_id", "") or "").strip()
            if not article_id:
                continue
            article = _get_ingested_article(db_path, article_id=article_id)
            if article is None:
                article = {
                    "article_id": article_id,
                    "title": article_id,
                    "url": "",
                    "source": "decision_reference",
                    "published_at": decision["decided_at"],
                    "summary": "",
                    "portfolio_mentions": [decision["symbol"]] if decision.get("symbol") else [],
                    "reasons": ["decision_reference"],
                }
            else:
                article["reasons"] = sorted(set(list(article.get("reasons", [])) + ["decision_reference"]))
            articles[article_id] = article
    return articles


def _list_recent_holding_mentions(db_path: str, *, holding: dict, since: datetime, limit: int) -> list[dict]:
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
            (max(int(limit or 20), 1),),
        ).fetchall()

    articles: list[dict] = []
    for row in rows:
        article = _article_row_to_dict(row)
        if _coerce_article_datetime(article) < since:
            continue
        annotated = annotate_article_holding_mentions(article, [holding])
        if holding["symbol"] not in annotated.get("portfolio_mentions", []):
            continue
        annotated["reasons"] = ["portfolio_mention"]
        articles.append(annotated)
    return articles


def _get_ingested_article(db_path: str, *, article_id: str) -> dict | None:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        table_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'ingested_articles'"
        ).fetchone()
        if table_row is None:
            return None
        row = conn.execute(
            """
            SELECT article_id, title, url, source, published, payload_json, last_seen_at
            FROM ingested_articles
            WHERE article_id = ?
            """,
            (str(article_id).strip(),),
        ).fetchone()
    if row is None:
        return None
    article = _article_row_to_dict(row)
    article["reasons"] = []
    return article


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
        "portfolio_mentions": [],
        "reasons": [],
    }


def _coerce_article_datetime(article: dict) -> datetime:
    published = int(article.get("published", 0) or 0)
    if published > 0:
        return datetime.fromtimestamp(published)
    published_at = str(article.get("published_at", "") or "").strip()
    if published_at:
        return _parse_iso_datetime(published_at)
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


def _build_timeline(*, transactions: list[dict], decisions: list[dict], articles: list[dict]) -> list[dict]:
    items: list[dict] = []
    for item in transactions:
        items.append(
            {
                "kind": "transaction",
                "occurred_at": item["occurred_at"],
                "action": item["action"],
                "quantity": item["quantity"],
                "amount": item["amount"],
            }
        )
    for item in decisions:
        items.append(
            {
                "kind": "decision",
                "occurred_at": item["decided_at"],
                "action": item["action"],
                "title": item["title"],
                "status": item["status"],
            }
        )
    for item in articles:
        items.append(
            {
                "kind": "article",
                "occurred_at": item["published_at"],
                "title": item["title"],
                "article_source": item["source"],
            }
        )
    items.sort(key=lambda item: item["occurred_at"], reverse=True)
    return items[:20]


def _write_detail_artifact(*, human_notes_path: str, holding: dict, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{generated_at.strftime('%Y%m%d')}__{holding['symbol'].lower()}__detail"
    output_path = output_dir / f"{stem}.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def _parse_iso_datetime(value: str) -> datetime:
    return datetime.fromisoformat(str(value or "").strip())
