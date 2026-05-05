"""WealthPulse 持仓信号排序读模型。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_control import execute as build_control_view
from services.wealthpulse.store import summarize_portfolio


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    account: str = "",
    limit: int = 5,
    article_limit: int = 50,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """输出按信号强度排序的持仓列表。"""
    current = (now or datetime.now()).replace(microsecond=0)
    normalized_limit = max(int(limit or 5), 1)
    portfolio = summarize_portfolio(db_path, status="active", account=account, limit=200, now=current)
    position_count = max(int(portfolio.get("summary", {}).get("position_count", 0) or 0), 1)

    control = build_control_view(
        db_path,
        since_days=since_days,
        account=account,
        limit=max(position_count, normalized_limit),
        article_limit=max(int(article_limit or 50), position_count * 5),
        now=current,
    )
    rankings = _rank_cards(control.get("cards", []), now=current)
    markdown = render_signal_ranking(
        generated_at=current.isoformat(),
        since_days=int(control.get("since_days", since_days) or since_days),
        account=account,
        total_positions=int(control.get("summary", {}).get("position_count", 0) or 0),
        rankings=rankings[:normalized_limit],
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": int(control.get("since_days", since_days) or since_days),
        "account": account,
        "total_positions": int(control.get("summary", {}).get("position_count", 0) or 0),
        "rankings": rankings[:normalized_limit],
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_ranking_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_signal_ranking(*, generated_at: str, since_days: int, account: str, total_positions: int, rankings: list[dict]) -> str:
    """渲染排序结果 Markdown。"""
    account_label = account or "all"
    lines = [
        "# WealthPulse Signal Ranking",
        "",
        f"- 生成时间：{generated_at}",
        f"- 账户范围：{account_label}",
        f"- 观察窗口：最近 {since_days} 天",
        f"- Active 持仓：{total_positions}",
        f"- 排行输出：{len(rankings)}",
    ]
    if not rankings:
        lines.extend(["", "- 当前没有可排序的持仓信号。"])
        return "\n".join(lines).strip() + "\n"

    lines.extend(["", "## Ranked Holdings", ""])
    for index, item in enumerate(rankings, start=1):
        lines.append(
            f"- #{index} {item['symbol']} | score {item['signal_score']} | level {item['signal_level']} | 账户 {item['account']}"
        )
        lines.append(f"  summary: {item['summary']}")
        lines.append(f"  reasons: {'; '.join(item['reasons'])}")
    return "\n".join(lines).strip() + "\n"


def _rank_cards(cards: list[dict], *, now: datetime) -> list[dict]:
    rankings: list[dict] = []
    for card in cards:
        transaction_count = len(card.get("recent_transactions", []) or [])
        decision_count = len(card.get("recent_decisions", []) or [])
        article_count = len(card.get("recent_articles", []) or [])
        open_decision_count = sum(
            1
            for item in list(card.get("recent_decisions", []) or [])
            if str(item.get("status", "") or "") == "open"
        )
        score = (
            transaction_count * 35
            + decision_count * 24
            + article_count * 12
            + open_decision_count * 8
            + _freshness_bonus(card, now=now)
        )
        rankings.append(
            {
                "symbol": str(card.get("holding", {}).get("symbol", "") or ""),
                "account": str(card.get("holding", {}).get("account", "") or ""),
                "signal_score": int(score),
                "signal_level": _resolve_signal_level(score),
                "summary": _build_summary(card, score=score),
                "reasons": _build_reasons(card),
                "latest_signal_at": _latest_signal_at(card),
                "focus_level": str(card.get("focus_level", "") or ""),
                "holding": card.get("holding", {}),
            }
        )
    rankings.sort(
        key=lambda item: (
            -int(item["signal_score"]),
            str(item["latest_signal_at"] or ""),
            str(item["symbol"]),
            str(item["account"]),
        ),
        reverse=False,
    )
    return rankings


def _freshness_bonus(card: dict, *, now: datetime) -> int:
    latest_signal = _latest_signal_at(card)
    if not latest_signal:
        return 0
    latest_dt = datetime.fromisoformat(latest_signal)
    age_days = max((now.replace(tzinfo=None) - latest_dt.replace(tzinfo=None)).days, 0)
    if age_days <= 0:
        return 18
    if age_days <= 1:
        return 12
    if age_days <= 3:
        return 6
    return 2


def _latest_signal_at(card: dict) -> str:
    candidates: list[str] = []
    for transaction in list(card.get("recent_transactions", []) or []):
        value = str(transaction.get("occurred_at", "") or "").strip()
        if value:
            candidates.append(value)
    for decision in list(card.get("recent_decisions", []) or []):
        value = str(decision.get("decided_at", "") or "").strip()
        if value:
            candidates.append(value)
    for article in list(card.get("recent_articles", []) or []):
        value = str(article.get("published_at", "") or "").strip()
        if value:
            candidates.append(value)
    if not candidates:
        return ""
    return max(candidates)


def _resolve_signal_level(score: int) -> str:
    if score >= 90:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


def _build_summary(card: dict, *, score: int) -> str:
    symbol = str(card.get("holding", {}).get("symbol", "") or "")
    transaction_count = len(card.get("recent_transactions", []) or [])
    decision_count = len(card.get("recent_decisions", []) or [])
    article_count = len(card.get("recent_articles", []) or [])
    return (
        f"{symbol} 近窗内累计 {transaction_count} 笔交易、"
        f"{decision_count} 条决策、{article_count} 个新闻信号，综合得分 {int(score)}。"
    )


def _build_reasons(card: dict) -> list[str]:
    reasons: list[str] = []
    transactions = list(card.get("recent_transactions", []) or [])
    decisions = list(card.get("recent_decisions", []) or [])
    articles = list(card.get("recent_articles", []) or [])
    if transactions:
        latest_transaction = transactions[0]
        reasons.append(
            f"最近交易 {latest_transaction['action']} {latest_transaction['quantity']} @ {latest_transaction['price']}"
        )
    if decisions:
        latest_decision = decisions[0]
        reasons.append(
            f"最近决策 {latest_decision['action']} / {latest_decision['status']}: {latest_decision['title']}"
        )
    if articles:
        latest_article = articles[0]
        reasons.append(
            f"最近新闻 {latest_article['title']}"
        )
    if not reasons:
        reasons.append("当前窗口内无新增交易、决策或新闻信号")
    return reasons


def _write_ranking_artifact(*, human_notes_path: str, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated_at.strftime('%Y%m%d')}__ranking.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path
