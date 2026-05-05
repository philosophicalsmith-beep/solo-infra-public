"""WealthPulse 决策日志测试。"""

from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute
from services.wealthpulse.store import create_holding, get_decision, list_decisions, list_entity_links


def test_create_decision_persists_links_to_holding_and_articles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    result = execute(
        db_path,
        title="加仓 NVDA",
        action="buy",
        symbol="NVDA",
        rationale="看好新一代芯片需求",
        refs=["article:12345", "article:67890"],
        confidence="high",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )

    decision = get_decision(db_path, decision_id=result["decision"]["id"])
    links = list_entity_links(db_path, from_type="decision", from_id=decision["id"], limit=10)

    assert decision["symbol"] == "NVDA"
    assert decision["action"] == "buy"
    assert decision["confidence"] == "high"
    assert [item["to_type"] for item in links] == ["article", "article", "holding"]
    assert {f"{item['to_type']}:{item['to_id']}" for item in links} == {
        "article:12345",
        "article:67890",
        "holding:NVDA",
    }


def test_execute_can_write_decision_markdown_artifact(tmp_path):
    db_path = str(tmp_path / "fact.db")
    human_notes = str(tmp_path / "human" / "notes")
    create_holding(
        db_path,
        symbol="BTC",
        name="Bitcoin",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    result = execute(
        db_path,
        title="继续持有 BTC",
        action="hold",
        symbol="BTC",
        rationale="短期波动不改变长期判断",
        note="等下一个宏观窗口再看",
        refs=["article:btc-1"],
        write_artifact=True,
        human_notes_path=human_notes,
        now=datetime(2026, 4, 3, 11, 0, 0),
    )

    assert Path(result["output_path"]).exists()
    markdown = Path(result["output_path"]).read_text(encoding="utf-8")
    assert "# Wealth Decision · 继续持有 BTC" in markdown
    assert "article:btc-1" in markdown
    assert "holding:BTC" in markdown


def test_list_decisions_supports_symbol_filter(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="AAPL",
        name="Apple",
        quantity=10,
        avg_cost=180,
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    create_holding(
        db_path,
        symbol="MSFT",
        name="Microsoft",
        quantity=8,
        avg_cost=400,
        now=datetime(2026, 4, 3, 9, 5, 0),
    )

    execute(
        db_path,
        title="继续观察 AAPL",
        action="watch",
        symbol="AAPL",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    execute(
        db_path,
        title="减仓 MSFT",
        action="reduce",
        symbol="MSFT",
        now=datetime(2026, 4, 3, 11, 0, 0),
    )

    decisions = list_decisions(db_path, symbol="AAPL", limit=10)

    assert len(decisions) == 1
    assert decisions[0]["title"] == "继续观察 AAPL"


def test_execute_supports_account_aware_holding_resolution(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        account="ibkr",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    result = execute(
        db_path,
        title="继续观察 NVDA",
        action="watch",
        symbol="NVDA",
        account="ibkr",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )

    assert result["decision"]["symbol"] == "NVDA"
    assert result["decision"]["holding_id"]
