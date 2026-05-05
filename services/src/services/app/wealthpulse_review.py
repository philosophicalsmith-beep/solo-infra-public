"""WealthPulse 组合与决策回顾读模型。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from services.wealthpulse.store import get_holding, list_decisions, list_transactions, summarize_portfolio


def execute(
    db_path: str,
    *,
    since_days: int = 30,
    account: str = "",
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """汇总 portfolio snapshot、近期交易与近期决策。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_since_days = max(int(since_days or 30), 1)
    window_start = current - timedelta(days=normalized_since_days)

    portfolio = summarize_portfolio(db_path, status="all", account=account, limit=200, now=current)
    transactions = _filter_recent_transactions(
        list_transactions(db_path, account=account, limit=200),
        since=window_start,
    )
    decisions = _filter_recent_decisions(
        db_path,
        list_decisions(db_path, limit=200),
        since=window_start,
        account=account,
    )
    summary = _build_summary(portfolio=portfolio, transactions=transactions, decisions=decisions)
    activity = _build_activity_timeline(transactions=transactions, decisions=decisions)
    markdown = render_wealthpulse_review(
        generated_at=current.isoformat(),
        since_days=normalized_since_days,
        portfolio=portfolio,
        summary=summary,
        activity=activity,
    )
    result = {
        "generated_at": current.isoformat(),
        "since_days": normalized_since_days,
        "portfolio": portfolio,
        "summary": summary,
        "activity": activity,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_review_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            generated_at=current,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_wealthpulse_review(*, generated_at: str, since_days: int, portfolio: dict, summary: dict, activity: list[dict]) -> str:
    """渲染人类可读的 WealthPulse review。"""
    lines = [
        "# WealthPulse Review",
        "",
        f"- 生成时间：{generated_at}",
        f"- 回顾窗口：最近 {since_days} 天",
        f"- 持仓数量：{portfolio['summary']['position_count']}",
        f"- 覆盖账户：{portfolio['summary']['active_account_count']}",
        f"- 总成本基准：{portfolio['summary']['cost_basis_total']}",
        (
            f"- 近期交易：{summary['transaction_count']}"
            f" | 买入 {summary['buy_count']}"
            f" | 卖出 {summary['sell_count']}"
            f" | 已实现盈亏 {summary['realized_pnl_total']}"
        ),
        (
            f"- 近期决策：{summary['decision_count']}"
            f" | open {summary['open_decision_count']}"
            f" | executed {summary['executed_decision_count']}"
        ),
    ]

    if portfolio["breakdown"]:
        lines.extend(["", "## Portfolio Breakdown", ""])
        for item in portfolio["breakdown"]:
            lines.append(
                f"- {item['category']} | 持仓 {item['position_count']} | 数量 {item['total_quantity']} | 成本基准 {item['cost_basis_total']}"
            )

    if activity:
        lines.extend(["", "## Recent Activity", ""])
        for item in activity:
            if item["kind"] == "transaction":
                lines.append(
                    f"- [transaction] {item['occurred_at']} | {item['symbol']} | {item['action']} | 数量 {item['quantity']} | 金额 {item['amount']}"
                )
            else:
                lines.append(
                    f"- [decision] {item['occurred_at']} | {item['symbol'] or '未指定'} | {item['action']} | {item['title']}"
                )
    else:
        lines.extend(["", "## Recent Activity", "", "- 当前窗口内没有交易或决策记录。"])

    if summary["open_decisions"]:
        lines.extend(["", "## Open Decisions", ""])
        for item in summary["open_decisions"]:
            lines.append(
                f"- {item['title']} | {item['action']} | {item['symbol'] or '未指定'} | 决策于 {item['decided_at']}"
            )

    return "\n".join(lines).strip() + "\n"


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


def _build_summary(*, portfolio: dict, transactions: list[dict], decisions: list[dict]) -> dict:
    buy_count = sum(1 for item in transactions if item["action"] == "buy")
    sell_count = sum(1 for item in transactions if item["action"] == "sell")
    open_decisions = [item for item in decisions if item["status"] == "open"][:5]
    executed_decision_count = sum(1 for item in decisions if item["status"] == "executed")
    realized_pnl_total = round(
        sum(float(item["realized_pnl"] or 0.0) for item in transactions if item["action"] == "sell"),
        6,
    )
    return {
        "position_count": int(portfolio["summary"]["position_count"] or 0),
        "transaction_count": len(transactions),
        "buy_count": buy_count,
        "sell_count": sell_count,
        "decision_count": len(decisions),
        "open_decision_count": len([item for item in decisions if item["status"] == "open"]),
        "executed_decision_count": executed_decision_count,
        "realized_pnl_total": realized_pnl_total,
        "open_decisions": open_decisions,
    }


def _build_activity_timeline(*, transactions: list[dict], decisions: list[dict]) -> list[dict]:
    items: list[dict] = []
    for item in transactions:
        items.append(
            {
                "kind": "transaction",
                "occurred_at": item["occurred_at"],
                "symbol": item["symbol"],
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
                "symbol": item["symbol"],
                "action": item["action"],
                "title": item["title"],
            }
        )
    items.sort(key=lambda item: item["occurred_at"], reverse=True)
    return items[:10]


def _decision_matches_account(db_path: str, decision: dict, *, account: str) -> bool:
    holding_id = str(decision.get("holding_id") or "").strip()
    if not holding_id:
        return False
    try:
        holding = get_holding(db_path, holding_id=holding_id)
    except ValueError:
        return False
    return str(holding.get("account") or "").strip() == str(account or "").strip()


def _write_review_artifact(*, human_notes_path: str, generated_at: datetime, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{generated_at.strftime('%Y%m%d')}.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def _parse_iso_datetime(value: str) -> datetime:
    return datetime.fromisoformat(str(value or "").strip())
