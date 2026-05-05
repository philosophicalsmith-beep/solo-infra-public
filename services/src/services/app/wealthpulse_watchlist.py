"""WealthPulse watchlist / autopilot preview 读模型。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_holding_detail import execute as build_holding_detail
from services.app.wealthpulse_signal_ranking import execute as build_signal_ranking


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
    """输出一份可执行但只读的组合检查清单。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_limit = max(int(limit or 3), 1)
    ranking = build_signal_ranking(
        db_path,
        since_days=since_days,
        account=account,
        limit=normalized_limit,
        article_limit=article_limit,
        now=current,
    )
    items: list[dict] = []
    for row in ranking.get("rankings", []):
        detail = build_holding_detail(
            db_path,
            holding_id=str(row.get("holding", {}).get("id", "") or ""),
            account=str(row.get("account", "") or "") or "default",
            since_days=since_days,
            article_limit=max(int(article_limit or 50), 10),
            now=current,
        )
        items.append(
            {
                "symbol": row["symbol"],
                "account": row["account"],
                "signal_score": row["signal_score"],
                "signal_level": row["signal_level"],
                "priority": _resolve_priority(row["signal_score"]),
                "summary": row["summary"],
                "reasons": list(row.get("reasons", []) or []),
                "detail": detail,
                "checklist": _build_checklist(detail=detail, ranking=row),
                "headline": _build_headline(detail=detail, ranking=row),
            }
        )
    summary = _build_summary(items)
    markdown = render_watchlist(
        generated_at=current.isoformat(),
        since_days=int(ranking.get("since_days", since_days) or since_days),
        account=account,
        summary=summary,
        items=items,
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": int(ranking.get("since_days", since_days) or since_days),
        "account": account,
        "summary": summary,
        "items": items,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_watchlist_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_watchlist(*, generated_at: str, since_days: int, account: str, summary: dict, items: list[dict]) -> str:
    """渲染 watchlist Markdown。"""
    account_label = account or "all"
    lines = [
        "# WealthPulse Watchlist Preview",
        "",
        f"- 生成时间：{generated_at}",
        f"- 账户范围：{account_label}",
        f"- 观察窗口：最近 {since_days} 天",
        (
            f"- Top 持仓：{summary['item_count']}"
            f" | 高优先级 {summary['high_priority_count']}"
            f" | open 决策 {summary['open_decision_count']}"
            f" | 文章信号 {summary['article_signal_count']}"
        ),
    ]
    if not items:
        lines.extend(["", "- 当前没有需要优先检查的持仓。"])
        return "\n".join(lines).strip() + "\n"

    lines.extend(["", "## Watch Items", ""])
    for index, item in enumerate(items, start=1):
        lines.append(
            f"- #{index} [{item['priority']}] {item['symbol']} | score {item['signal_score']} | level {item['signal_level']} | 账户 {item['account']}"
        )
        lines.append(f"  headline: {item['headline']}")
        lines.append(f"  summary: {item['summary']}")
        if item["checklist"]:
            lines.append(f"  checklist: {'; '.join(item['checklist'])}")
    return "\n".join(lines).strip() + "\n"


def _build_summary(items: list[dict]) -> dict:
    return {
        "item_count": len(items),
        "high_priority_count": sum(1 for item in items if item["priority"] == "P1"),
        "open_decision_count": sum(int(item["detail"]["summary"]["open_decision_count"] or 0) for item in items),
        "article_signal_count": sum(int(item["detail"]["summary"]["article_count"] or 0) for item in items),
    }


def _resolve_priority(signal_score: int) -> str:
    if int(signal_score or 0) >= 90:
        return "P1"
    if int(signal_score or 0) >= 40:
        return "P2"
    return "P3"


def _build_headline(*, detail: dict, ranking: dict) -> str:
    detail_summary = detail.get("summary", {}) or {}
    if int(detail_summary.get("open_decision_count", 0) or 0) > 0:
        return (
            f"{ranking['symbol']} 有 open 决策待回看，且近窗内有新增信号，"
            f"优先确认判断是否需要落地。"
        )
    if int(detail_summary.get("transaction_count", 0) or 0) > 0:
        return f"{ranking['symbol']} 最近发生交易，优先核对仓位变化与初始 thesis 是否一致。"
    if int(detail_summary.get("article_count", 0) or 0) > 0:
        return f"{ranking['symbol']} 最近出现新闻信号，建议先判断是否只是噪音还是需要形成决策。"
    return f"{ranking['symbol']} 当前较安静，可低频复核。"


def _build_checklist(*, detail: dict, ranking: dict) -> list[str]:
    summary = detail.get("summary", {}) or {}
    checklist: list[str] = []
    if int(summary.get("open_decision_count", 0) or 0) > 0:
        checklist.append("确认 open 决策是否仍成立，是否需要转为执行或关闭")
    if int(summary.get("transaction_count", 0) or 0) > 0:
        checklist.append("核对最近交易后的仓位、均价和风险暴露是否符合预期")
    if int(summary.get("article_count", 0) or 0) > 0:
        checklist.append("快速过一遍相关文章，区分新增信息与重复噪音")
    if float(summary.get("realized_pnl_total", 0.0) or 0.0) != 0.0:
        checklist.append("回看已实现盈亏，确认这笔结果是否支持原判断")
    if ranking.get("signal_level") == "low" and not checklist:
        checklist.append("保持低频复核，暂时无需新动作")
    return checklist[:4]


def _write_watchlist_artifact(*, human_notes_path: str, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated_at.strftime('%Y%m%d')}__watchlist.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path
