"""Agent-facing WealthPulse tool runtime."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from services.app.wealthpulse_review import execute as build_wealthpulse_review
from services.app.wealthpulse_watchlist import execute as build_wealthpulse_watchlist
from services.wealthpulse.store import list_decisions
from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime) -> ToolRegistry:
    registry = ToolRegistry()

    @registry.register(name="review_portfolio", description="查看最近组合回顾，并可选写入 Markdown 审计文件", kind="read")
    def review_portfolio(
        since_days: int = 30,
        account: str = "",
        output_path: str = "",
    ) -> str:
        review = build_wealthpulse_review(
            runtime.fact_db_path,
            since_days=max(int(since_days or 30), 1),
            account=account,
            human_notes_path=_resolve_human_notes_path(runtime),
            write_artifact=bool(str(output_path or "").strip()),
            now=datetime.now().replace(microsecond=0),
        )
        artifact = {"output_path": review["output_path"]} if review.get("output_path") else None
        if output_path:
            Path(output_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).expanduser().write_text(review["markdown"], encoding="utf-8")
            artifact = {"output_path": str(Path(output_path).expanduser())}
        return json.dumps(
            {
                "status": "ok",
                "review": review,
                "markdown": review["markdown"],
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    @registry.register(name="list_recent_wealth_decisions", description="查看最近的 WealthPulse 决策记录", kind="read")
    def list_recent_wealth_decisions(limit: int = 10) -> str:
        items = list_decisions(runtime.fact_db_path, limit=max(int(limit or 10), 1))
        return json.dumps(
            {
                "status": "ok",
                "summary": {"decision_count": len(items)},
                "items": items,
            },
            ensure_ascii=False,
        )

    @registry.register(name="list_holding_alerts", description="查看当前最值得优先复核的持仓清单，并可选写入 Markdown 审计文件", kind="read")
    def list_holding_alerts(
        since_days: int = 7,
        account: str = "",
        limit: int = 3,
        output_path: str = "",
    ) -> str:
        watchlist = build_wealthpulse_watchlist(
            runtime.fact_db_path,
            since_days=max(int(since_days or 7), 1),
            account=account,
            limit=max(int(limit or 3), 1),
            human_notes_path=_resolve_human_notes_path(runtime),
            write_artifact=bool(str(output_path or "").strip()),
            now=datetime.now().replace(microsecond=0),
        )
        artifact = {"output_path": watchlist["output_path"]} if watchlist.get("output_path") else None
        if output_path:
            Path(output_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).expanduser().write_text(watchlist["markdown"], encoding="utf-8")
            artifact = {"output_path": str(Path(output_path).expanduser())}
        return json.dumps(
            {
                "status": "ok",
                "summary": watchlist["summary"],
                "alerts": watchlist["items"],
                "watchlist": watchlist,
                "markdown": watchlist["markdown"],
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    return registry


def _resolve_human_notes_path(runtime) -> str:
    return str(((runtime.config.get("state") or {}).get("human_notes", "")) or "").strip()
