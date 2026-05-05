"""WealthPulse 组合控制视图读模型。

职责保持克制：
1. 汇总当前组合快照
2. 拉取近期交易 / 决策 / 命中持仓的文章
3. 产出稳定的卡片化只读视图
4. 可选写入 Markdown artifact
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from services.wealthpulse.news_linker import annotate_article_holding_mentions
from services.wealthpulse.store import list_decisions, list_transactions, summarize_portfolio


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    account: str = "",
    limit: int = 5,
    article_limit: int = 20,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """输出 WealthPulse 的控制视图。"""
    current = (now or datetime.now()).replace(microsecond=0)
    normalized_since_days = max(int(since_days or 7), 1)
    normalized_limit = max(int(limit or 5), 1)
    normalized_article_limit = max(int(article_limit or 20), normalized_limit)
    window_start = current - timedelta(days=normalized_since_days)

    portfolio = summarize_portfolio(db_path, status="active", account=account, limit=max(normalized_limit * 10, 50), now=current)
    holdings = list(portfolio.get("holdings", []) or [])
    transactions = _filter_recent_transactions(
        list_transactions(db_path, account=account, limit=max(normalized_limit * 20, 100)),
        since=window_start,
    )
    decisions = _filter_recent_decisions(
        db_path,
        list_decisions(db_path, limit=max(normalized_limit * 20, 100)),
        since=window_start,
        account=account,
    )
    articles = _list_recent_portfolio_articles(
        db_path,
        holdings=holdings,
        since=window_start,
        limit=normalized_article_limit,
    )
    cards = _build_holding_cards(
        holdings=holdings,
        transactions=transactions,
        decisions=decisions,
        articles=articles,
        limit=normalized_limit,
    )
    summary = _build_summary(
        portfolio=portfolio,
        transactions=transactions,
        decisions=decisions,
        articles=articles,
        cards=cards,
    )
    markdown = render_wealthpulse_control(
        generated_at=current.isoformat(),
        since_days=normalized_since_days,
        account=account,
        summary=summary,
        cards=cards,
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": normalized_since_days,
        "account": account,
        "portfolio": portfolio,
        "summary": summary,
        "cards": cards,
        "articles": articles,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_control_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_wealthpulse_control(*, generated_at: str, since_days: int, account: str, summary: dict, cards: list[dict]) -> str:
    """渲染人类可读的控制视图 Markdown。"""
    account_label = account or "all"
    lines = [
        "# WealthPulse Control",
        "",
        f"- 生成时间：{generated_at}",
        f"- 账户范围：{account_label}",
        f"- 观察窗口：最近 {since_days} 天",
        f"- Active 持仓：{summary['position_count']}",
        (
            f"- 近期交易：{summary['transaction_count']}"
            f" | 决策：{summary['decision_count']}"
            f" | 命中文章：{summary['article_signal_count']}"
        ),
        f"- 需要优先关注的持仓卡片：{summary['focus_count']}",
    ]
    if not cards:
        lines.extend(["", "- 当前没有 active 持仓。"])
        return "\n".join(lines).strip() + "\n"

    lines.extend(["", "## Focus Holdings", ""])
    for card in cards:
        lines.append(
            f"- [{card['focus_level']}] {card['holding']['symbol']} | 账户 {card['holding']['account']} | 数量 {card['holding']['quantity']} | 成本基准 {card['holding']['cost_basis']}"
        )
        lines.append(f"  headline: {card['headline']}")
        if card["recent_articles"]:
            latest_article = card["recent_articles"][0]
            lines.append(
                f"  latest_article: {latest_article['title']} | 来源 {latest_article['source']} | 时间 {latest_article['published_at']}"
            )
        if card["recent_decisions"]:
            latest_decision = card["recent_decisions"][0]
            lines.append(
                f"  latest_decision: {latest_decision['title']} | {latest_decision['action']} | {latest_decision['status']}"
            )
        if card["recent_transactions"]:
            latest_transaction = card["recent_transactions"][0]
            lines.append(
                f"  latest_transaction: {latest_transaction['action']} {latest_transaction['quantity']} @ {latest_transaction['price']} | {latest_transaction['occurred_at']}"
            )
    return "\n".join(lines).strip() + "\n"


def _build_summary(*, portfolio: dict, transactions: list[dict], decisions: list[dict], articles: list[dict], cards: list[dict]) -> dict:
    return {
        "position_count": int(portfolio.get("summary", {}).get("position_count", 0) or 0),
        "transaction_count": len(transactions),
        "decision_count": len(decisions),
        "article_signal_count": len(articles),
        "focus_count": len(cards),
    }


def _build_holding_cards(
    *,
    holdings: list[dict],
    transactions: list[dict],
    decisions: list[dict],
    articles: list[dict],
    limit: int,
) -> list[dict]:
    holdings_by_symbol: dict[str, list[dict]] = {}
    for holding in holdings:
        holdings_by_symbol.setdefault(str(holding.get("symbol", "") or ""), []).append(holding)

    cards: list[dict] = []
    for holding in holdings:
        symbol = str(holding.get("symbol", "") or "")
        scoped_transactions = [
            item
            for item in transactions
            if str(item.get("symbol", "") or "") == symbol and str(item.get("account", "") or "") == str(holding.get("account", "") or "")
        ]
        scoped_decisions = [
            item
            for item in decisions
            if _decision_matches_holding(item, holding=holding, sibling_count=len(holdings_by_symbol.get(symbol, [])))
        ]
        scoped_articles = [
            item
            for item in articles
            if symbol in list(item.get("portfolio_mentions", []) or [])
        ]
        if not scoped_transactions and not scoped_decisions and not scoped_articles:
            focus_level = "quiet"
        elif scoped_transactions or scoped_decisions:
            focus_level = "active"
        else:
            focus_level = "watch"
        cards.append(
            {
                "holding": holding,
                "focus_level": focus_level,
                "headline": _build_headline(
                    symbol=symbol,
                    transaction_count=len(scoped_transactions),
                    decision_count=len(scoped_decisions),
                    article_count=len(scoped_articles),
                ),
                "recent_transactions": scoped_transactions[:3],
                "recent_decisions": scoped_decisions[:3],
                "recent_articles": scoped_articles[:3],
                "activity_score": len(scoped_transactions) * 3 + len(scoped_decisions) * 2 + len(scoped_articles),
            }
        )

    cards.sort(
        key=lambda item: (
            -int(item["activity_score"]),
            str(item["holding"].get("symbol", "")),
            str(item["holding"].get("account", "")),
        )
    )
    return cards[: max(limit, 1)]


def _build_headline(*, symbol: str, transaction_count: int, decision_count: int, article_count: int) -> str:
    if transaction_count or decision_count:
        return (
            f"{symbol} 在观察窗口内有 {transaction_count} 笔交易、"
            f"{decision_count} 条决策，需优先确认仓位与判断是否一致。"
        )
    if article_count:
        return f"{symbol} 最近命中 {article_count} 篇相关新闻，但还没有新的交易或决策动作。"
    return f"{symbol} 当前较安静，窗口内没有新的交易、决策或相关新闻信号。"


def _filter_recent_transactions(transactions: list[dict], *, since: datetime) -> list[dict]:
    return [
        item
        for item in transactions
        if _parse_iso_datetime(item["occurred_at"]) >= since
    ]


def _filter_recent_decisions(db_path: str, decisions: list[dict], *, since: datetime, account: str = "") -> list[dict]:
    filtered: list[dict] = []
    for item in decisions:
        if _parse_iso_datetime(item["decided_at"]) < since:
            continue
        if account and not _decision_matches_account(db_path, item, account=account):
            continue
        filtered.append(item)
    return filtered


def _decision_matches_holding(decision: dict, *, holding: dict, sibling_count: int) -> bool:
    decision_holding_id = str(decision.get("holding_id", "") or "").strip()
    holding_id = str(holding.get("id", "") or "").strip()
    if decision_holding_id:
        return decision_holding_id == holding_id
    if sibling_count > 1:
        return False
    return str(decision.get("symbol", "") or "").strip().upper() == str(holding.get("symbol", "") or "").strip().upper()


def _decision_matches_account(db_path: str, decision: dict, *, account: str) -> bool:
    holding_id = str(decision.get("holding_id") or "").strip()
    if not holding_id:
        return False
    try:
        holding_account = _get_holding_account(db_path, holding_id=holding_id)
    except ValueError:
        return False
    return holding_account == str(account or "").strip()


def _get_holding_account(db_path: str, *, holding_id: str) -> str:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT account FROM wealthpulse_holdings WHERE id = ?",
            (str(holding_id).strip(),),
        ).fetchone()
    if row is None:
        raise ValueError(f"holding 不存在: {holding_id}")
    return str(row["account"] or "").strip()


def _list_recent_portfolio_articles(db_path: str, *, holdings: list[dict], since: datetime, limit: int) -> list[dict]:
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
            (max(int(limit or 20) * 5, 50),),
        ).fetchall()

    enriched: list[dict] = []
    for row in rows:
        article = _article_row_to_dict(row)
        if _coerce_article_datetime(article) < since:
            continue
        annotated = annotate_article_holding_mentions(article, holdings)
        if not annotated.get("portfolio_mentions"):
            continue
        enriched.append(annotated)
        if len(enriched) >= max(int(limit or 20), 1):
            break
    return enriched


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
        return _parse_iso_datetime(published_at)
    return datetime.fromtimestamp(0)


def _format_article_published_at(published: int, fallback: object) -> str:
    if int(published or 0) > 0:
        return datetime.fromtimestamp(int(published)).replace(microsecond=0).isoformat()
    fallback_text = str(fallback or "").strip()
    return fallback_text


def _load_payload(value: object) -> dict:
    try:
        payload = json.loads(str(value or "{}"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_control_artifact(*, human_notes_path: str, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated_at.strftime('%Y%m%d')}__control.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def _parse_iso_datetime(value: str) -> datetime:
    return datetime.fromisoformat(str(value or "").strip())
