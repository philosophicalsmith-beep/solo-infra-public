"""WealthPulse review 读模型测试。"""

from datetime import datetime
from pathlib import Path

from services.app.wealthpulse_decision_log import execute as log_decision
from services.app.wealthpulse_review import execute
from services.wealthpulse.store import create_holding, create_transaction


def test_wealthpulse_review_writes_markdown_and_summarizes_recent_activity(tmp_path):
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
        symbol="AAPL",
        name="Apple",
        quantity=5,
        avg_cost=180,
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
        quantity=3,
        price=150,
        fees=3,
        account="ibkr",
        occurred_at=datetime(2026, 4, 3, 9, 0, 0),
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    log_decision(
        db_path,
        title="继续观察 NVDA",
        action="watch",
        symbol="NVDA",
        holding_id=nvda_holding["id"],
        account="ibkr",
        rationale="等待下一次财报确认",
        now=datetime(2026, 4, 4, 9, 0, 0),
    )
    log_decision(
        db_path,
        title="继续观察 AAPL",
        action="watch",
        symbol="AAPL",
        now=datetime(2026, 4, 4, 10, 0, 0),
    )

    review = execute(
        db_path,
        since_days=30,
        account="ibkr",
        human_notes_path=human_notes,
        write_artifact=True,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert review["summary"]["position_count"] == 1
    assert review["summary"]["transaction_count"] == 2
    assert review["summary"]["buy_count"] == 1
    assert review["summary"]["sell_count"] == 1
    assert review["summary"]["decision_count"] == 1
    assert review["summary"]["open_decision_count"] == 1
    assert round(review["summary"]["realized_pnl_total"], 3) == 136.5
    assert Path(review["output_path"]).exists()
    markdown = Path(review["output_path"]).read_text(encoding="utf-8")
    assert "# WealthPulse Review" in markdown
    assert "## Portfolio Breakdown" in markdown
    assert "## Recent Activity" in markdown
    assert "## Open Decisions" in markdown
    assert "继续观察 NVDA" in markdown
    assert "继续观察 AAPL" not in markdown


def test_wealthpulse_review_handles_empty_window(tmp_path):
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

    review = execute(
        db_path,
        since_days=3,
        now=datetime(2026, 4, 5, 9, 0, 0),
    )

    assert review["summary"]["position_count"] == 1
    assert review["summary"]["transaction_count"] == 0
    assert review["summary"]["decision_count"] == 0
    assert review["activity"] == []
    assert "当前窗口内没有交易或决策记录" in review["markdown"]
