"""WealthPulse briefing 标记辅助测试。"""

from datetime import datetime

from services.app.wealthpulse_briefing import annotate_articles_with_portfolio_mentions
from services.wealthpulse.store import create_holding, update_holding


def test_annotate_articles_with_portfolio_mentions_reads_active_holdings_only(tmp_path):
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

    articles = [
        {"title": "Apple Inc. prepares a new product push", "summary": "AAPL remains in focus."},
        {"title": "Tesla cuts prices again", "summary": "EV market pressure continues."},
    ]

    enriched = annotate_articles_with_portfolio_mentions(db_path, articles, account="ibkr")

    assert enriched[0]["portfolio_mentions"] == ["AAPL"]
    assert enriched[0]["portfolio_mention_text"] == "涉及持仓: AAPL"
    assert enriched[1]["portfolio_mentions"] == []


def test_annotate_articles_with_portfolio_mentions_keeps_articles_without_matches(tmp_path):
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

    enriched = annotate_articles_with_portfolio_mentions(
        db_path,
        [{"title": "Macro outlook stays mixed", "summary": "No portfolio company is mentioned."}],
    )

    assert enriched[0]["portfolio_mentions"] == []
    assert enriched[0]["portfolio_mention_text"] == ""
