"""WealthPulse signal ranking 读模型测试。"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute as log_decision
from services.app.wealthpulse_signal_ranking import execute
from services.wealthpulse.store import create_holding, create_transaction


def test_signal_ranking_prioritizes_holdings_with_more_recent_signals(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")

    nvda = create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_holding(
        db_path,
        symbol="AAPL",
        name="Apple",
        quantity=5,
        avg_cost=180,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 5, 0),
    )
    create_holding(
        db_path,
        symbol="BTC",
        name="Bitcoin",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        now=datetime(2026, 4, 1, 9, 10, 0),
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
        title="继续观察 NVDA",
        action="watch",
        symbol="NVDA",
        holding_id=nvda["id"],
        account="ibkr",
        now=datetime(2026, 4, 4, 10, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-nvda-1",
        title="NVIDIA extends AI server roadmap",
        summary="NVDA remains in focus after demand guidance.",
        source="Reuters",
        published_at=datetime(2026, 4, 4, 11, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-aapl-1",
        title="Apple explores on-device AI upgrades",
        summary="AAPL may benefit from the next refresh cycle.",
        source="Bloomberg",
        published_at=datetime(2026, 4, 3, 9, 0, 0),
    )

    ranking = execute(
        db_path,
        since_days=7,
        account="ibkr",
        limit=3,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert ranking["total_positions"] == 2
    assert [item["symbol"] for item in ranking["rankings"]] == ["NVDA", "AAPL", "BTC"][: len(ranking["rankings"])]
    assert ranking["rankings"][0]["signal_level"] == "high"
    assert ranking["rankings"][0]["signal_score"] > ranking["rankings"][1]["signal_score"]
    assert any("最近交易" in reason for reason in ranking["rankings"][0]["reasons"])
    assert Path(ranking["output_path"]).exists()
    markdown = Path(ranking["output_path"]).read_text(encoding="utf-8")
    assert "# WealthPulse Signal Ranking" in markdown
    assert "#1 NVDA" in markdown


def test_signal_ranking_returns_low_signal_summary_for_quiet_holdings(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="TSM",
        name="TSMC",
        quantity=8,
        avg_cost=140,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    ranking = execute(
        db_path,
        since_days=3,
        limit=3,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert ranking["total_positions"] == 1
    assert ranking["rankings"][0]["symbol"] == "TSM"
    assert ranking["rankings"][0]["signal_level"] == "low"
    assert "无新增交易、决策或新闻信号" in ranking["rankings"][0]["reasons"][0]


def test_signal_ranking_prefers_fresher_signal_when_counts_are_equal(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="AMD",
        name="AMD",
        quantity=6,
        avg_cost=150,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_holding(
        db_path,
        symbol="MSFT",
        name="Microsoft",
        quantity=4,
        avg_cost=400,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 5, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-amd-1",
        title="AMD refreshes AI accelerator roadmap",
        summary="AMD remains in focus for AI infrastructure buyers.",
        source="Reuters",
        published_at=datetime(2026, 4, 4, 11, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-msft-1",
        title="Microsoft expands cloud compliance tooling",
        summary="MSFT cloud business keeps growing.",
        source="Bloomberg",
        published_at=datetime(2026, 4, 2, 11, 0, 0),
    )

    ranking = execute(
        db_path,
        since_days=7,
        account="ibkr",
        limit=2,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert [item["symbol"] for item in ranking["rankings"]] == ["AMD", "MSFT"]
    assert ranking["rankings"][0]["signal_score"] > ranking["rankings"][1]["signal_score"]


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
