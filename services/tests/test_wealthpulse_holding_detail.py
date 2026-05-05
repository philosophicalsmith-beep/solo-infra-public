"""WealthPulse holding detail 读模型测试。"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute as log_decision
from services.app.wealthpulse_holding_detail import execute
from services.wealthpulse.store import create_holding, create_transaction


def test_holding_detail_builds_timeline_and_related_articles(tmp_path):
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
        account="default",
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
    create_transaction(
        db_path,
        symbol="NVDA",
        action="sell",
        quantity=1,
        price=150,
        fees=1,
        account="ibkr",
        occurred_at=datetime(2026, 4, 3, 9, 0, 0),
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    log_decision(
        db_path,
        title="继续观察 NVDA 供应链",
        action="watch",
        symbol="NVDA",
        holding_id=nvda["id"],
        account="ibkr",
        refs=["article:article-ref-1"],
        rationale="等下一次财报再决定",
        now=datetime(2026, 4, 4, 9, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-ref-1",
        title="NVIDIA supplier update points to stronger AI demand",
        summary="Channel checks suggest NVDA demand remains solid.",
        source="Reuters",
        published_at=datetime(2026, 4, 4, 8, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-mention-1",
        title="NVIDIA launches new enterprise platform",
        summary="NVDA expands enterprise AI infrastructure.",
        source="Bloomberg",
        published_at=datetime(2026, 4, 5, 8, 0, 0),
    )
    _insert_ingested_article(
        db_path,
        article_id="article-aapl-1",
        title="Apple refresh cycle remains steady",
        summary="AAPL demand is stable.",
        source="WSJ",
        published_at=datetime(2026, 4, 5, 7, 0, 0),
    )

    detail = execute(
        db_path,
        symbol="NVDA",
        account="ibkr",
        since_days=30,
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert detail["holding"]["symbol"] == "NVDA"
    assert detail["holding"]["account"] == "ibkr"
    assert detail["summary"]["transaction_count"] == 2
    assert detail["summary"]["decision_count"] == 1
    assert detail["summary"]["article_count"] == 2
    assert detail["summary"]["reference_article_count"] == 1
    assert detail["summary"]["mention_article_count"] == 2
    assert detail["timeline"][0]["kind"] == "article"
    assert Path(detail["output_path"]).exists()
    markdown = Path(detail["output_path"]).read_text(encoding="utf-8")
    assert "# WealthPulse Holding Detail · NVDA" in markdown
    assert "## Timeline" in markdown
    assert "## Related Articles" in markdown
    assert "NVIDIA launches new enterprise platform" in markdown
    assert "Apple refresh cycle remains steady" not in markdown


def test_holding_detail_handles_quiet_holding_without_article_table(tmp_path):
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

    detail = execute(
        db_path,
        symbol="BTC",
        since_days=3,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert detail["summary"]["transaction_count"] == 0
    assert detail["summary"]["decision_count"] == 0
    assert detail["summary"]["article_count"] == 0
    assert detail["timeline"] == []
    assert "当前窗口内没有新的交易、决策或文章信号" in detail["markdown"]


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
