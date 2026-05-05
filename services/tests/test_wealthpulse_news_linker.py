"""WealthPulse 新闻×持仓关联测试。"""

import json
import sqlite3
from datetime import datetime

from services.app.wealthpulse_news_linker import execute
from services.wealthpulse.store import create_holding, update_holding
from services.wealthpulse.news_linker import (
    annotate_article_holding_mentions,
    find_holding_mentions,
    format_holding_mentions,
)


def test_find_holding_mentions_matches_symbol_and_company_name():
    holdings = [
        {"symbol": "AAPL", "name": "Apple Inc."},
        {"symbol": "BTC", "name": "Bitcoin"},
        {"symbol": "NVDA", "name": "NVIDIA"},
    ]

    mentions = find_holding_mentions(
        "Apple unveils new M-series chips while NVIDIA rallies",
        "Analysts say Apple Inc. remains resilient, while BTC is quiet today.",
        holdings,
    )

    assert mentions == ["AAPL", "BTC", "NVDA"]


def test_find_holding_mentions_avoids_ascii_substring_false_positive():
    holdings = [
        {"symbol": "AI", "name": "C3.ai"},
        {"symbol": "META", "name": "Meta Platforms"},
    ]

    mentions = find_holding_mentions(
        "Why artificial intelligence tools are booming",
        "The article talks about AI generally, not the ticker, and metaverse history.",
        holdings,
    )

    assert mentions == []


def test_annotate_article_holding_mentions_adds_rendered_text():
    article = {
        "title": "Bitcoin rebounds as Apple explores on-device AI",
        "summary": "BTC rises while Apple investors watch the next hardware cycle.",
    }
    holdings = [
        {"symbol": "AAPL", "name": "Apple"},
        {"symbol": "BTC", "name": "Bitcoin"},
    ]

    enriched = annotate_article_holding_mentions(article, holdings)

    assert enriched["portfolio_mentions"] == ["AAPL", "BTC"]
    assert enriched["portfolio_mention_text"] == "涉及持仓: AAPL, BTC"
    assert format_holding_mentions(["btc", "aapl"]) == "涉及持仓: AAPL, BTC"


def test_execute_builds_recent_holding_signal_digest(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="AAPL",
        name="Apple Inc.",
        quantity=10,
        avg_cost=180,
        account="ibkr",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    paused = create_holding(
        db_path,
        symbol="TSLA",
        name="Tesla",
        quantity=5,
        avg_cost=250,
        account="ibkr",
        now=datetime(2026, 4, 3, 9, 5, 0),
    )
    update_holding(
        db_path,
        holding_id=paused["id"],
        status="paused",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-aapl-1",
        title="Apple expands its on-device AI roadmap",
        summary="AAPL suppliers expect stronger demand next quarter.",
        source="Reuters",
        published_at=datetime(2026, 4, 5, 9, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-macro-1",
        title="Macro outlook stays mixed",
        summary="No portfolio company is mentioned here.",
        source="Bloomberg",
        published_at=datetime(2026, 4, 5, 8, 0, 0),
    )

    payload = execute(
        db_path,
        since_days=7,
        account="ibkr",
        limit=5,
        now=datetime(2026, 4, 6, 9, 0, 0),
    )

    assert payload["summary"]["holding_count"] == 1
    assert payload["summary"]["matched_article_count"] == 1
    assert payload["summary"]["matched_symbol_count"] == 1
    assert payload["items"][0]["article_id"] == "article-aapl-1"
    assert payload["items"][0]["portfolio_mentions"] == ["AAPL"]
    assert payload["items"][0]["portfolio_mention_text"] == "涉及持仓: AAPL"
    assert "# WealthPulse News Linker" in payload["message"]


def test_execute_handles_missing_article_table(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="BTC",
        name="Bitcoin",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    payload = execute(
        db_path,
        since_days=7,
        now=datetime(2026, 4, 6, 9, 0, 0),
    )

    assert payload["summary"]["holding_count"] == 1
    assert payload["summary"]["matched_article_count"] == 0
    assert payload["items"] == []
    assert "没有命中持仓" in payload["message"]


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
