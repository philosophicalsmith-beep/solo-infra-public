"""WealthPulse 持仓数据层测试。"""

from datetime import datetime

from services.wealthpulse.store import (
    create_holding,
    create_transaction,
    get_holding,
    list_holdings,
    list_transactions,
    summarize_portfolio,
    sync_holdings_from_profile,
    update_holding,
)


def test_create_holding_is_idempotent_for_same_symbol_and_account(tmp_path):
    db_path = str(tmp_path / "fact.db")

    first = create_holding(
        db_path,
        symbol="AAPL",
        name="Apple Inc.",
        quantity=10,
        avg_cost=180,
        account="ibkr",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    second = create_holding(
        db_path,
        symbol="aapl",
        name="Apple",
        quantity=12,
        avg_cost=178.5,
        thesis="长期持有",
        account="ibkr",
        now=datetime(2026, 4, 3, 10, 0, 0),
    )
    holdings = list_holdings(db_path, status="all", limit=10)

    assert first["id"] == second["id"]
    assert second["name"] == "Apple"
    assert second["quantity"] == 12.0
    assert second["avg_cost"] == 178.5
    assert second["thesis"] == "长期持有"
    assert len(holdings) == 1


def test_create_transaction_buy_and_sell_updates_position_and_realized_pnl(tmp_path):
    db_path = str(tmp_path / "fact.db")
    holding = create_holding(
        db_path,
        symbol="NVDA",
        name="NVIDIA",
        quantity=10,
        avg_cost=100,
        account="default",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    buy = create_transaction(
        db_path,
        holding_id=holding["id"],
        action="buy",
        quantity=5,
        price=120,
        fees=5,
        occurred_at=datetime(2026, 4, 2, 9, 0, 0),
        now=datetime(2026, 4, 2, 9, 0, 0),
    )
    sell = create_transaction(
        db_path,
        symbol="NVDA",
        action="sell",
        quantity=8,
        price=150,
        fees=4,
        occurred_at=datetime(2026, 4, 3, 9, 0, 0),
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    refreshed = get_holding(db_path, symbol="NVDA")
    transactions = list_transactions(db_path, symbol="NVDA", limit=10)

    assert buy["amount"] == 605.0
    assert sell["amount"] == 1200.0
    assert round(sell["realized_pnl"], 3) == 340.0
    assert round(refreshed["quantity"], 6) == 7.0
    assert round(refreshed["avg_cost"], 6) == 107.0
    assert [item["action"] for item in transactions] == ["sell", "buy"]


def test_create_transaction_rejects_sell_above_position(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="BTC",
        quantity=0.5,
        avg_cost=60000,
        category="crypto",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    try:
        create_transaction(
            db_path,
            symbol="BTC",
            action="sell",
            quantity=1.0,
            price=65000,
            occurred_at=datetime(2026, 4, 2, 9, 0, 0),
            now=datetime(2026, 4, 2, 9, 0, 0),
        )
    except ValueError as exc:
        assert "不能超过当前持仓数量" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_sync_holdings_from_profile_imports_and_updates_existing_positions(tmp_path):
    db_path = str(tmp_path / "fact.db")
    profile_path = tmp_path / "holdings.yaml"
    profile_path.write_text(
        """
holdings:
  - symbol: AAPL
    name: Apple Inc.
    quantity: 100
    avg_cost: 178.5
    category: stock
    account: ibkr
  - symbol: BTC
    name: Bitcoin
    quantity: 0.5
    avg_cost: 62000
    category: crypto
""".strip(),
        encoding="utf-8",
    )
    create_holding(
        db_path,
        symbol="AAPL",
        quantity=50,
        avg_cost=170,
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )

    result = sync_holdings_from_profile(
        db_path,
        str(profile_path),
        now=datetime(2026, 4, 3, 9, 0, 0),
    )
    holdings = list_holdings(db_path, status="all", limit=10)

    assert result["created_count"] == 1
    assert result["updated_count"] == 1
    assert result["holding_count"] == 2
    assert [item["symbol"] for item in holdings] == ["AAPL", "BTC"]
    assert get_holding(db_path, symbol="AAPL", account="ibkr")["quantity"] == 100.0


def test_summarize_portfolio_groups_holdings_by_category_and_account(tmp_path):
    db_path = str(tmp_path / "fact.db")
    create_holding(
        db_path,
        symbol="AAPL",
        quantity=10,
        avg_cost=180,
        category="stock",
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 0, 0),
    )
    create_holding(
        db_path,
        symbol="QQQ",
        quantity=5,
        avg_cost=400,
        category="etf",
        account="ibkr",
        now=datetime(2026, 4, 1, 9, 5, 0),
    )
    create_holding(
        db_path,
        symbol="BTC",
        quantity=0.5,
        avg_cost=62000,
        category="crypto",
        account="wallet",
        now=datetime(2026, 4, 1, 9, 10, 0),
    )
    update_holding(
        db_path,
        symbol="QQQ",
        account="ibkr",
        status="paused",
        now=datetime(2026, 4, 3, 9, 0, 0),
    )

    summary = summarize_portfolio(db_path, status="all", limit=10)

    assert summary["summary"]["position_count"] == 3
    assert summary["summary"]["active_account_count"] == 2
    assert summary["summary"]["cost_basis_total"] == 34800.0
    assert [item["category"] for item in summary["breakdown"]] == ["crypto", "etf", "stock"]
