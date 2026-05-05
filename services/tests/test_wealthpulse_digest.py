"""WealthPulse digest bundle 测试。"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute as log_decision
from services.app.wealthpulse_digest import execute
from services.wealthpulse.store import create_holding, create_transaction


def test_digest_combines_review_ranking_and_watchlist(tmp_path):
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

    digest = execute(
        db_path,
        since_days=7,
        account="ibkr",
        limit=2,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert digest["summary"]["position_count"] == 2
    assert digest["summary"]["transaction_count"] == 1
    assert digest["summary"]["decision_count"] == 1
    assert digest["summary"]["watch_item_count"] == 2
    assert digest["summary"]["high_priority_count"] == 1
    assert digest["summary"]["top_symbol"] == "NVDA"
    assert digest["watchlist"]["items"][0]["symbol"] == "NVDA"
    assert digest["ranking"]["rankings"][0]["symbol"] == "NVDA"
    assert Path(digest["output_path"]).exists()
    markdown = Path(digest["output_path"]).read_text(encoding="utf-8")
    assert "# WealthPulse Digest" in markdown
    assert "## Top Watch" in markdown
    assert "## Signal Ranking" in markdown
    assert "## Open Decisions" in markdown


def test_digest_handles_quiet_portfolio(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="BTC",
        name="Bitcoin",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    digest = execute(
        db_path,
        since_days=3,
        limit=1,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert digest["summary"]["position_count"] == 1
    assert digest["summary"]["transaction_count"] == 0
    assert digest["summary"]["decision_count"] == 0
    assert digest["summary"]["watch_item_count"] == 1
    assert digest["summary"]["top_symbol"] == "BTC"
    assert digest["watchlist"]["items"][0]["priority"] == "P3"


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
