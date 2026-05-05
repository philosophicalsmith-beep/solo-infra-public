"""WealthPulse control 读模型测试。"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_control import execute
from services.app.wealthpulse_decision_log import execute as log_decision
from services.wealthpulse.store import create_holding, create_transaction


def test_wealthpulse_control_builds_focus_cards_from_transactions_decisions_and_articles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    nvda_holding = create_holding(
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
        symbol="BTC",
        name="Bitcoin",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        now=datetime(2026, 4, 1, 9, 5, 0),
    )
    create_transaction(
        db_path,
        symbol="NVDA",
        action="buy",
        quantity=2,
        price=120,
        fees=2,
        account="ibkr",
        occurred_at=datetime(2026, 4, 2, 9, 0, 0),
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    log_decision(
        db_path,
        title="继续观察 NVDA",
        action="watch",
        symbol="NVDA",
        holding_id=nvda_holding["id"],
        account="ibkr",
        rationale="等待下一轮财报",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-nvda-1",
        title="NVIDIA pushes new AI server roadmap",
        summary="NVDA supply chain remains a focus for investors.",
        source="Reuters",
        published_at=datetime(2026, 4, 4, 9, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-tsla-1",
        title="Tesla cuts prices again",
        summary="EV competition heats up.",
        source="Bloomberg",
        published_at=datetime(2026, 4, 4, 10, 0, 0),
    )

    control = execute(
        db_path,
        since_days=7,
        account="ibkr",
        limit=3,
        article_limit=5,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert control["summary"]["position_count"] == 1
    assert control["summary"]["transaction_count"] == 1
    assert control["summary"]["decision_count"] == 1
    assert control["summary"]["article_signal_count"] == 1
    assert control["summary"]["focus_count"] == 1
    assert len(control["cards"]) == 1
    assert control["cards"][0]["holding"]["symbol"] == "NVDA"
    assert control["cards"][0]["focus_level"] == "active"
    assert control["cards"][0]["recent_articles"][0]["article_id"] == "article-nvda-1"
    assert Path(control["output_path"]).exists()
    markdown = Path(control["output_path"]).read_text(encoding="utf-8")
    assert "# WealthPulse Control" in markdown
    assert "NVIDIA pushes new AI server roadmap" in markdown
    assert "Tesla cuts prices again" not in markdown


def test_wealthpulse_control_handles_missing_article_table_and_quiet_holdings(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="AAPL",
        name="Apple",
        quantity=5,
        avg_cost=180,
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    control = execute(
        db_path,
        since_days=3,
        limit=3,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert control["summary"]["position_count"] == 1
    assert control["summary"]["transaction_count"] == 0
    assert control["summary"]["decision_count"] == 0
    assert control["summary"]["article_signal_count"] == 0
    assert control["cards"][0]["holding"]["symbol"] == "AAPL"
    assert control["cards"][0]["focus_level"] == "quiet"
    assert "当前较安静" in control["cards"][0]["headline"]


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
