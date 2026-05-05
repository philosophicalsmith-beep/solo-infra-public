"""WealthPulse 组合 digest bundle。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_review import execute as build_review
from services.app.wealthpulse_signal_ranking import execute as build_signal_ranking
from services.app.wealthpulse_watchlist import execute as build_watchlist


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    account: str = "",
    limit: int = 3,
    article_limit: int = 50,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """输出一份组合级 digest。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    review = build_review(
        db_path,
        since_days=since_days,
        account=account,
        now=current,
    )
    ranking = build_signal_ranking(
        db_path,
        since_days=since_days,
        account=account,
        limit=limit,
        article_limit=article_limit,
        now=current,
    )
    watchlist = build_watchlist(
        db_path,
        since_days=since_days,
        account=account,
        limit=limit,
        article_limit=article_limit,
        now=current,
    )
    summary = _build_summary(
        review=review,
        ranking=ranking,
        watchlist=watchlist,
    )
    markdown = render_digest(
        generated_at=current.isoformat(),
        since_days=since_days,
        account=account,
        summary=summary,
        review=review,
        ranking=ranking,
        watchlist=watchlist,
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": since_days,
        "account": account,
        "summary": summary,
        "review": review,
        "ranking": ranking,
        "watchlist": watchlist,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_digest_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_digest(
    *,
    generated_at: str,
    since_days: int,
    account: str,
    summary: dict,
    review: dict,
    ranking: dict,
    watchlist: dict,
) -> str:
    """渲染 digest Markdown。"""
    account_label = account or "all"
    lines = [
        "# WealthPulse Digest",
        "",
        f"- 生成时间：{generated_at}",
        f"- 账户范围：{account_label}",
        f"- 观察窗口：最近 {since_days} 天",
        f"- 持仓数量：{summary['position_count']}",
        (
            f"- 近期交易：{summary['transaction_count']}"
            f" | 决策：{summary['decision_count']}"
            f" | 文章信号：{summary['article_signal_count']}"
        ),
        (
            f"- Watchlist 项：{summary['watch_item_count']}"
            f" | 高优先级：{summary['high_priority_count']}"
            f" | Top 标的：{summary['top_symbol'] or '无'}"
        ),
    ]

    if watchlist.get("items"):
        lines.extend(["", "## Top Watch", ""])
        for item in watchlist["items"][: min(len(watchlist["items"]), 3)]:
            lines.append(
                f"- [{item['priority']}] {item['symbol']} | score {item['signal_score']} | {item['headline']}"
            )

    if ranking.get("rankings"):
        lines.extend(["", "## Signal Ranking", ""])
        for index, item in enumerate(ranking["rankings"][:3], start=1):
            lines.append(
                f"- #{index} {item['symbol']} | {item['signal_level']} | score {item['signal_score']} | {item['summary']}"
            )

    if review.get("summary", {}).get("open_decisions", []):
        lines.extend(["", "## Open Decisions", ""])
        for item in review["summary"]["open_decisions"][:3]:
            lines.append(
                f"- {item['symbol'] or '未指定'} | {item['action']} | {item['title']} | {item['decided_at']}"
            )

    if review.get("activity"):
        lines.extend(["", "## Recent Activity", ""])
        for item in review["activity"][:5]:
            if item["kind"] == "transaction":
                lines.append(
                    f"- [transaction] {item['occurred_at']} | {item['symbol']} | {item['action']} | 数量 {item['quantity']}"
                )
            else:
                lines.append(
                    f"- [decision] {item['occurred_at']} | {item['symbol'] or '未指定'} | {item['title']}"
                )
    return "\n".join(lines).strip() + "\n"


def _build_summary(*, review: dict, ranking: dict, watchlist: dict) -> dict:
    review_summary = dict(review.get("summary", {}) or {})
    watch_summary = dict(watchlist.get("summary", {}) or {})
    rankings = list(ranking.get("rankings", []) or [])
    return {
        "position_count": int(review_summary.get("position_count", 0) or 0),
        "transaction_count": int(review_summary.get("transaction_count", 0) or 0),
        "decision_count": int(review_summary.get("decision_count", 0) or 0),
        "article_signal_count": int(watch_summary.get("article_signal_count", 0) or 0),
        "watch_item_count": len(list(watchlist.get("items", []) or [])),
        "high_priority_count": int(watch_summary.get("high_priority_count", 0) or 0),
        "top_symbol": str(rankings[0]["symbol"]) if rankings else "",
    }


def _write_digest_artifact(*, human_notes_path: str, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated_at.strftime('%Y%m%d')}__digest.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path
