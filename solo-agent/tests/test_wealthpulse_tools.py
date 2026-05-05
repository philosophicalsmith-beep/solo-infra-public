from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute as log_decision
from services.wealthpulse.store import create_holding, create_transaction
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.briefing_tools import BriefingRuntime
import solo_agent.tools.wealthpulse_tools as wealthpulse_tools_module


def _runtime(tmp_path) -> BriefingRuntime:
    return BriefingRuntime(
        config={
            "state": {
                "human_notes": str(tmp_path / "human" / "notes"),
            }
        },
        skill_name="portfolio-check",
        run_id="run-wealthpulse-tools",
        fact_db_path=str(tmp_path / "fact.db"),
    )


def test_portfolio_check_skill_declares_required_tools():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill("portfolio-check", str(skills_dir))

    assert "review_portfolio" in skill["tools_required"]
    assert "list_recent_wealth_decisions" in skill["tools_required"]
    assert "list_holding_alerts" in skill["tools_required"]


def test_build_registry_exposes_portfolio_check_tools(tmp_path):
    registry = _runtime(tmp_path).build_registry()

    assert registry.has_tool("review_portfolio")
    assert registry.has_tool("list_recent_wealth_decisions")
    assert registry.has_tool("list_holding_alerts")


def test_portfolio_tools_return_review_decisions_and_alerts(tmp_path, monkeypatch):
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is not None:
                return datetime(2026, 4, 5, 9, 0, 0, tzinfo=tz)
            return datetime(2026, 4, 5, 9, 0, 0)

    monkeypatch.setattr(wealthpulse_tools_module, "datetime", _FixedDateTime)

    runtime = _runtime(tmp_path)
    db_path = runtime.fact_db_path
    nvda = create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_transaction(
        db_path,
        symbol="NVDA",
        action="buy",
        quantity=2,
        price=120,
        fees=2,
        account="ibkr",
        occurred_at=datetime(2026, 4, 4, 9, 0, 0),
        now=datetime(2026, 4, 4, 9, 0, 0),
    )
    log_decision(
        db_path,
        title="继续观察 NVDA 估值",
        action="watch",
        symbol="NVDA",
        holding_id=nvda["id"],
        account="ibkr",
        refs=["article:article-nvda-1"],
        now=datetime(2026, 4, 4, 10, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-nvda-1",
        title="NVIDIA expands AI rack roadmap",
        summary="NVDA demand remains strong in enterprise AI.",
        source="Reuters",
        published_at=datetime(2026, 4, 4, 11, 0, 0),
    )

    registry = runtime.build_registry()
    review_output_path = tmp_path / "artifacts" / "wealthpulse-review.md"
    alerts_output_path = tmp_path / "artifacts" / "wealthpulse-watchlist.md"

    review_payload = json.loads(
        registry.call(
            "review_portfolio",
            since_days=7,
            account="ibkr",
            output_path=str(review_output_path),
        )
    )
    decisions_payload = json.loads(
        registry.call(
            "list_recent_wealth_decisions",
            limit=5,
        )
    )
    alerts_payload = json.loads(
        registry.call(
            "list_holding_alerts",
            since_days=7,
            account="ibkr",
            limit=3,
            output_path=str(alerts_output_path),
        )
    )

    assert review_payload["review"]["summary"]["position_count"] == 1
    assert review_payload["review"]["summary"]["decision_count"] == 1
    assert "# WealthPulse Review" in review_payload["markdown"]
    assert review_payload["artifact"]["output_path"] == str(review_output_path)
    assert review_output_path.exists()

    assert decisions_payload["summary"]["decision_count"] == 1
    assert decisions_payload["items"][0]["title"] == "继续观察 NVDA 估值"

    assert alerts_payload["summary"]["item_count"] == 1
    assert alerts_payload["alerts"][0]["symbol"] == "NVDA"
    assert "# WealthPulse Watchlist Preview" in alerts_payload["markdown"]
    assert alerts_payload["artifact"]["output_path"] == str(alerts_output_path)
    assert alerts_output_path.exists()


def _insert_ingested_article(
    db_path: str,
    *,
    article_id: str,
    title: str,
    summary: str,
    source: str,
    published_at: datetime,
) -> None:
    payload_json = json.dumps({"summary": summary}, ensure_ascii=False)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ingested_articles (
                article_id TEXT PRIMARY KEY,
                title TEXT DEFAULT '',
                url TEXT DEFAULT '',
                source TEXT DEFAULT '',
                published INTEGER DEFAULT 0,
                payload_json TEXT DEFAULT '{}',
                first_seen_run_id TEXT DEFAULT '',
                first_seen_skill TEXT DEFAULT '',
                last_seen_run_id TEXT DEFAULT '',
                last_seen_skill TEXT DEFAULT '',
                first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
                last_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
                alerted_at TEXT DEFAULT '',
                settled_at TEXT DEFAULT '',
                pushed_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            INSERT INTO ingested_articles (
                article_id, title, source, published, payload_json, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                article_id,
                title,
                source,
                int(published_at.timestamp()),
                payload_json,
                published_at.isoformat(),
            ),
        )
        conn.commit()
