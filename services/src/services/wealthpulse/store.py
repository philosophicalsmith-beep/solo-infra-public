"""WealthPulse 持仓与交易的确定性存储层。

当前只做 Step 4.1 的最小闭环：
1. 持仓建表与基础 CRUD
2. 交易记录建表与写入
3. 从 `profiles/holdings.yaml` 导入初始持仓
4. 输出一个轻量 portfolio 摘要

这里刻意不接市场行情、不算浮盈亏、不碰 CLI。
先把 shared fact DB 里的底座搭稳。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3
from uuid import uuid4

import yaml

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


WEALTHPULSE_SCHEMA_NAME = "services.wealthpulse.store"
WEALTHPULSE_SCHEMA_VERSION = 1
HOLDING_CATEGORIES = ("stock", "etf", "crypto", "fund", "bond", "cash", "other")
HOLDING_STATUSES = ("active", "paused", "closed", "archived")
TRANSACTION_ACTIONS = ("buy", "sell", "dividend", "fee", "deposit", "withdraw")
DECISION_ACTIONS = ("buy", "sell", "hold", "reduce", "watch", "avoid", "rebalance")
DECISION_STATUSES = ("open", "executed", "cancelled", "reviewed")
ENTITY_LINK_RELATIONS = ("references", "triggers", "part_of", "relates_to")


def init_wealthpulse_tables(db_path: str) -> None:
    """初始化 WealthPulse 所需的数据表。"""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, WEALTHPULSE_SCHEMA_NAME, WEALTHPULSE_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wealthpulse_holdings (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'stock',
                quantity REAL NOT NULL DEFAULT 0,
                avg_cost REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'USD',
                account TEXT NOT NULL DEFAULT 'default',
                status TEXT NOT NULL DEFAULT 'active',
                thesis TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'manual',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_wealthpulse_holdings_symbol_account
            ON wealthpulse_holdings(symbol, account)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wealthpulse_holdings_status_category
            ON wealthpulse_holdings(status, category, updated_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wealthpulse_transactions (
                id TEXT PRIMARY KEY,
                holding_id TEXT DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                quantity REAL NOT NULL DEFAULT 0,
                price REAL NOT NULL DEFAULT 0,
                amount REAL NOT NULL DEFAULT 0,
                fees REAL NOT NULL DEFAULT 0,
                realized_pnl REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'USD',
                account TEXT NOT NULL DEFAULT 'default',
                note TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'manual',
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wealthpulse_transactions_symbol_occurred
            ON wealthpulse_transactions(symbol, occurred_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wealthpulse_transactions_holding_occurred
            ON wealthpulse_transactions(holding_id, occurred_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wealthpulse_decisions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                symbol TEXT NOT NULL DEFAULT '',
                holding_id TEXT DEFAULT '',
                action TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                confidence TEXT NOT NULL DEFAULT 'medium',
                rationale TEXT DEFAULT '',
                note TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'manual',
                decided_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wealthpulse_decisions_symbol_decided
            ON wealthpulse_decisions(symbol, decided_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wealthpulse_decisions_status_updated
            ON wealthpulse_decisions(status, updated_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS entity_links (
                id INTEGER PRIMARY KEY,
                from_type TEXT NOT NULL,
                from_id TEXT NOT NULL,
                to_type TEXT NOT NULL,
                to_id TEXT NOT NULL,
                relation TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(from_type, from_id, to_type, to_id, relation)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_entity_links_from
            ON entity_links(from_type, from_id, relation, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_entity_links_to
            ON entity_links(to_type, to_id, relation, created_at DESC)
            """
        )
        record_schema_version(conn, WEALTHPULSE_SCHEMA_NAME, WEALTHPULSE_SCHEMA_VERSION)
        conn.commit()


def create_holding(
    db_path: str,
    *,
    symbol: str,
    name: str = "",
    category: str = "stock",
    quantity: float = 0.0,
    avg_cost: float = 0.0,
    currency: str = "USD",
    account: str = "default",
    status: str = "active",
    thesis: str = "",
    source: str = "manual",
    now: datetime | None = None,
) -> dict:
    """创建一个持仓；同一 `symbol + account` 幂等收口。"""
    init_wealthpulse_tables(db_path)
    current = _resolve_datetime(now)
    normalized_symbol = _normalize_symbol(symbol)
    normalized_account = _normalize_text(account, default="default")
    existing = _find_holding_by_identity(db_path, symbol=normalized_symbol, account=normalized_account, now=current)
    if existing is not None:
        return update_holding(
            db_path,
            holding_id=existing["id"],
            name=name if name else None,
            category=category if category else None,
            quantity=quantity,
            avg_cost=avg_cost,
            currency=currency if currency else None,
            status=status if status else None,
            thesis=thesis if thesis else None,
            source=source if source else None,
            now=current,
        )

    normalized_name = str(name or "").strip() or normalized_symbol
    normalized_category = _normalize_choice(category, HOLDING_CATEGORIES, default="stock")
    normalized_quantity = _coerce_non_negative_float(quantity, field_name="quantity")
    normalized_avg_cost = _coerce_non_negative_float(avg_cost, field_name="avg_cost")
    normalized_currency = _normalize_text(currency, default="USD").upper()
    normalized_status = _normalize_choice(status, HOLDING_STATUSES, default="active")
    normalized_source = _normalize_text(source, default="manual")

    holding_id = str(uuid4())
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO wealthpulse_holdings (
                id, symbol, name, category, quantity, avg_cost, currency,
                account, status, thesis, source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                holding_id,
                normalized_symbol,
                normalized_name,
                normalized_category,
                normalized_quantity,
                normalized_avg_cost,
                normalized_currency,
                normalized_account,
                normalized_status,
                str(thesis or "").strip(),
                normalized_source,
                current.isoformat(),
                current.isoformat(),
            ),
        )
        conn.commit()
    return get_holding(db_path, holding_id=holding_id, now=current)


def get_holding(
    db_path: str,
    *,
    holding_id: str = "",
    symbol: str = "",
    account: str = "default",
    now: datetime | None = None,
) -> dict:
    """读取单个持仓。"""
    init_wealthpulse_tables(db_path)
    resolved = _resolve_holding_row(db_path, holding_id=holding_id, symbol=symbol, account=account)
    return _holding_row_to_dict(resolved, now=now)


def list_holdings(
    db_path: str,
    *,
    status: str = "active",
    account: str = "",
    limit: int = 20,
    now: datetime | None = None,
) -> list[dict]:
    """列出持仓。"""
    init_wealthpulse_tables(db_path)
    normalized_limit = max(int(limit or 20), 1)
    normalized_status = str(status or "active").strip().lower() or "active"
    normalized_account = str(account or "").strip()

    where_parts: list[str] = []
    parameters: list[object] = []
    if normalized_status != "all":
        where_parts.append("status = ?")
        parameters.append(_normalize_choice(normalized_status, HOLDING_STATUSES, default="active"))
    if normalized_account:
        where_parts.append("account = ?")
        parameters.append(normalized_account)
    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id, symbol, name, category, quantity, avg_cost, currency,
                account, status, thesis, source, created_at, updated_at
            FROM wealthpulse_holdings
            {where_sql}
            ORDER BY
                CASE status
                    WHEN 'active' THEN 0
                    WHEN 'paused' THEN 1
                    WHEN 'closed' THEN 2
                    ELSE 3
                END,
                CASE category
                    WHEN 'stock' THEN 0
                    WHEN 'etf' THEN 1
                    WHEN 'crypto' THEN 2
                    ELSE 3
                END,
                symbol ASC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
    return [_holding_row_to_dict(row, now=now) for row in rows]


def update_holding(
    db_path: str,
    *,
    holding_id: str = "",
    symbol: str = "",
    account: str = "default",
    name: str | None = None,
    category: str | None = None,
    quantity: float | None = None,
    avg_cost: float | None = None,
    currency: str | None = None,
    status: str | None = None,
    thesis: str | None = None,
    source: str | None = None,
    now: datetime | None = None,
) -> dict:
    """更新持仓元信息。"""
    init_wealthpulse_tables(db_path)
    current = _resolve_datetime(now)
    existing = get_holding(db_path, holding_id=holding_id, symbol=symbol, account=account, now=current)
    next_name = str(name if name is not None else existing["name"]).strip() or existing["symbol"]
    next_category = (
        _normalize_choice(category, HOLDING_CATEGORIES, default=existing["category"])
        if category is not None
        else existing["category"]
    )
    next_quantity = (
        _coerce_non_negative_float(quantity, field_name="quantity")
        if quantity is not None
        else float(existing["quantity"])
    )
    next_avg_cost = (
        _coerce_non_negative_float(avg_cost, field_name="avg_cost")
        if avg_cost is not None
        else float(existing["avg_cost"])
    )
    next_currency = (
        _normalize_text(currency, default=existing["currency"]).upper()
        if currency is not None
        else existing["currency"]
    )
    next_status = (
        _normalize_choice(status, HOLDING_STATUSES, default=existing["status"])
        if status is not None
        else existing["status"]
    )
    next_thesis = str(thesis if thesis is not None else existing["thesis"]).strip()
    next_source = str(source if source is not None else existing["source"]).strip() or existing["source"]
    if next_quantity == 0 and next_status == "active":
        next_status = "closed"
    elif next_quantity > 0 and next_status == "closed":
        next_status = "active"

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            UPDATE wealthpulse_holdings
            SET
                name = ?,
                category = ?,
                quantity = ?,
                avg_cost = ?,
                currency = ?,
                status = ?,
                thesis = ?,
                source = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                next_name,
                next_category,
                next_quantity,
                next_avg_cost,
                next_currency,
                next_status,
                next_thesis,
                next_source,
                current.isoformat(),
                existing["id"],
            ),
        )
        conn.commit()
    return get_holding(db_path, holding_id=existing["id"], now=current)


def create_transaction(
    db_path: str,
    *,
    action: str,
    symbol: str = "",
    holding_id: str = "",
    quantity: float = 0.0,
    price: float = 0.0,
    amount: float | None = None,
    fees: float = 0.0,
    currency: str = "USD",
    account: str = "default",
    note: str = "",
    source: str = "manual",
    occurred_at: datetime | str | None = None,
    now: datetime | None = None,
) -> dict:
    """记录一笔交易，并在 buy/sell 时同步更新持仓。"""
    init_wealthpulse_tables(db_path)
    current = _resolve_datetime(now)
    normalized_action = _normalize_choice(action, TRANSACTION_ACTIONS, default="buy")
    normalized_fees = _coerce_non_negative_float(fees, field_name="fees")
    normalized_currency = _normalize_text(currency, default="USD").upper()
    normalized_account = _normalize_text(account, default="default")
    normalized_occurred_at = _coerce_datetime(occurred_at, default=current).isoformat()
    normalized_source = _normalize_text(source, default="manual")
    normalized_note = str(note or "").strip()

    resolved_holding: dict | None = None
    if holding_id or symbol:
        resolved_holding = get_holding(
            db_path,
            holding_id=holding_id,
            symbol=symbol,
            account=normalized_account,
            now=current,
        )

    normalized_symbol = (
        resolved_holding["symbol"]
        if resolved_holding is not None
        else _normalize_symbol(symbol)
    )
    normalized_quantity = _coerce_non_negative_float(quantity, field_name="quantity")
    normalized_price = _coerce_non_negative_float(price, field_name="price")

    if normalized_action in {"buy", "sell"}:
        if resolved_holding is None:
            raise ValueError("buy/sell 交易必须关联已存在 holding")
        if normalized_quantity <= 0:
            raise ValueError("buy/sell 交易 quantity 必须大于 0")
        if normalized_price <= 0:
            raise ValueError("buy/sell 交易 price 必须大于 0")

    normalized_amount = _resolve_transaction_amount(
        action=normalized_action,
        quantity=normalized_quantity,
        price=normalized_price,
        amount=amount,
        fees=normalized_fees,
    )

    realized_pnl = 0.0
    if normalized_action == "buy":
        assert resolved_holding is not None
        previous_quantity = float(resolved_holding["quantity"])
        previous_cost_basis = previous_quantity * float(resolved_holding["avg_cost"])
        gross_cost = normalized_quantity * normalized_price + normalized_fees
        next_quantity = previous_quantity + normalized_quantity
        next_avg_cost = (previous_cost_basis + gross_cost) / next_quantity if next_quantity > 0 else 0.0
        update_holding(
            db_path,
            holding_id=resolved_holding["id"],
            quantity=next_quantity,
            avg_cost=round(next_avg_cost, 6),
            currency=normalized_currency,
            source=normalized_source,
            now=current,
        )
    elif normalized_action == "sell":
        assert resolved_holding is not None
        previous_quantity = float(resolved_holding["quantity"])
        previous_avg_cost = float(resolved_holding["avg_cost"])
        if normalized_quantity > previous_quantity:
            raise ValueError("sell quantity 不能超过当前持仓数量")
        next_quantity = previous_quantity - normalized_quantity
        realized_pnl = (normalized_price - previous_avg_cost) * normalized_quantity - normalized_fees
        update_holding(
            db_path,
            holding_id=resolved_holding["id"],
            quantity=round(next_quantity, 6),
            avg_cost=0.0 if next_quantity == 0 else previous_avg_cost,
            currency=normalized_currency,
            source=normalized_source,
            now=current,
        )

    transaction_id = str(uuid4())
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO wealthpulse_transactions (
                id, holding_id, symbol, action, quantity, price, amount, fees,
                realized_pnl, currency, account, note, source, occurred_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id,
                str((resolved_holding or {}).get("id", "") or ""),
                normalized_symbol,
                normalized_action,
                normalized_quantity,
                normalized_price,
                normalized_amount,
                normalized_fees,
                round(realized_pnl, 6),
                normalized_currency,
                normalized_account,
                normalized_note,
                normalized_source,
                normalized_occurred_at,
                current.isoformat(),
            ),
        )
        conn.commit()
    return _get_transaction(db_path, transaction_id)


def list_transactions(
    db_path: str,
    *,
    symbol: str = "",
    holding_id: str = "",
    account: str = "",
    limit: int = 50,
) -> list[dict]:
    """列出交易记录。"""
    init_wealthpulse_tables(db_path)
    normalized_limit = max(int(limit or 50), 1)
    where_parts: list[str] = []
    parameters: list[object] = []
    if symbol:
        where_parts.append("symbol = ?")
        parameters.append(_normalize_symbol(symbol))
    if holding_id:
        where_parts.append("holding_id = ?")
        parameters.append(str(holding_id).strip())
    if account:
        where_parts.append("account = ?")
        parameters.append(str(account).strip())
    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id, holding_id, symbol, action, quantity, price, amount, fees,
                realized_pnl, currency, account, note, source, occurred_at, created_at
            FROM wealthpulse_transactions
            {where_sql}
            ORDER BY occurred_at DESC, created_at DESC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
    return [_transaction_row_to_dict(row) for row in rows]


def create_decision(
    db_path: str,
    *,
    title: str,
    action: str,
    symbol: str = "",
    holding_id: str = "",
    account: str = "",
    status: str = "open",
    confidence: str = "medium",
    rationale: str = "",
    note: str = "",
    refs: list[str] | None = None,
    source: str = "manual",
    decided_at: datetime | str | None = None,
    now: datetime | None = None,
) -> dict:
    """记录一条投资决策，并自动写入实体关联。"""
    init_wealthpulse_tables(db_path)
    current = _resolve_datetime(now)
    normalized_title = str(title or "").strip()
    if not normalized_title:
        raise ValueError("title 不能为空")

    normalized_action = _normalize_choice(action, DECISION_ACTIONS, default="watch")
    normalized_status = _normalize_choice(status, DECISION_STATUSES, default="open")
    normalized_confidence = _normalize_confidence(confidence)
    normalized_source = _normalize_text(source, default="manual")
    normalized_rationale = str(rationale or "").strip()
    normalized_note = str(note or "").strip()
    normalized_decided_at = _coerce_datetime(decided_at, default=current).isoformat()

    resolved_holding: dict | None = None
    normalized_symbol = ""
    if holding_id or symbol:
        resolved_holding = get_holding(
            db_path,
            holding_id=holding_id,
            symbol=symbol,
            account=account or "default",
            now=current,
        )
        normalized_symbol = resolved_holding["symbol"]

    decision_id = str(uuid4())
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO wealthpulse_decisions (
                id, title, symbol, holding_id, action, status, confidence,
                rationale, note, source, decided_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                normalized_title,
                normalized_symbol,
                str((resolved_holding or {}).get("id", "") or ""),
                normalized_action,
                normalized_status,
                normalized_confidence,
                normalized_rationale,
                normalized_note,
                normalized_source,
                normalized_decided_at,
                current.isoformat(),
                current.isoformat(),
            ),
        )
        if resolved_holding is not None:
            _insert_entity_link(
                conn,
                from_type="decision",
                from_id=decision_id,
                to_type="holding",
                to_id=resolved_holding["symbol"],
                relation="references",
            )
        for ref in refs or []:
            normalized_ref = _normalize_entity_ref(ref)
            _insert_entity_link(
                conn,
                from_type="decision",
                from_id=decision_id,
                to_type=normalized_ref["entity_type"],
                to_id=normalized_ref["entity_id"],
                relation="references",
            )
        conn.commit()
    return get_decision(db_path, decision_id=decision_id)


def get_decision(db_path: str, *, decision_id: str) -> dict:
    """读取单条决策记录及其关联。"""
    init_wealthpulse_tables(db_path)
    normalized_decision_id = str(decision_id or "").strip()
    if not normalized_decision_id:
        raise ValueError("decision_id 不能为空")
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id, title, symbol, holding_id, action, status, confidence,
                rationale, note, source, decided_at, created_at, updated_at
            FROM wealthpulse_decisions
            WHERE id = ?
            """,
            (normalized_decision_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"decision 不存在: {normalized_decision_id}")
    payload = _decision_row_to_dict(row)
    payload["links"] = list_entity_links(db_path, from_type="decision", from_id=normalized_decision_id, limit=50)
    return payload


def list_decisions(
    db_path: str,
    *,
    symbol: str = "",
    action: str = "",
    status: str = "",
    limit: int = 20,
) -> list[dict]:
    """列出决策记录。"""
    init_wealthpulse_tables(db_path)
    normalized_limit = max(int(limit or 20), 1)
    where_parts: list[str] = []
    parameters: list[object] = []
    if symbol:
        where_parts.append("symbol = ?")
        parameters.append(_normalize_symbol(symbol))
    if action:
        where_parts.append("action = ?")
        parameters.append(_normalize_choice(action, DECISION_ACTIONS, default="watch"))
    if status:
        where_parts.append("status = ?")
        parameters.append(_normalize_choice(status, DECISION_STATUSES, default="open"))
    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id, title, symbol, holding_id, action, status, confidence,
                rationale, note, source, decided_at, created_at, updated_at
            FROM wealthpulse_decisions
            {where_sql}
            ORDER BY decided_at DESC, created_at DESC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
    return [_decision_row_to_dict(row) for row in rows]


def list_entity_links(
    db_path: str,
    *,
    from_type: str = "",
    from_id: str = "",
    to_type: str = "",
    to_id: str = "",
    relation: str = "",
    limit: int = 50,
) -> list[dict]:
    """列出实体关联。"""
    init_wealthpulse_tables(db_path)
    normalized_limit = max(int(limit or 50), 1)
    where_parts: list[str] = []
    parameters: list[object] = []
    if from_type:
        where_parts.append("from_type = ?")
        parameters.append(str(from_type).strip())
    if from_id:
        where_parts.append("from_id = ?")
        parameters.append(str(from_id).strip())
    if to_type:
        where_parts.append("to_type = ?")
        parameters.append(str(to_type).strip())
    if to_id:
        where_parts.append("to_id = ?")
        parameters.append(str(to_id).strip())
    if relation:
        where_parts.append("relation = ?")
        parameters.append(_normalize_choice(relation, ENTITY_LINK_RELATIONS, default="references"))
    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT id, from_type, from_id, to_type, to_id, relation, created_at
            FROM entity_links
            {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "from_type": str(row["from_type"] or ""),
            "from_id": str(row["from_id"] or ""),
            "to_type": str(row["to_type"] or ""),
            "to_id": str(row["to_id"] or ""),
            "relation": str(row["relation"] or ""),
            "created_at": str(row["created_at"] or ""),
        }
        for row in rows
    ]


def sync_holdings_from_profile(
    db_path: str,
    profile_path: str,
    *,
    now: datetime | None = None,
) -> dict:
    """从 YAML profile 导入持仓配置。"""
    init_wealthpulse_tables(db_path)
    path = Path(profile_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"holdings profile 不存在: {path}")

    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    holdings = payload.get("holdings", [])
    if not isinstance(holdings, list):
        raise ValueError("holdings profile 格式错误：holdings 必须是列表")

    current = _resolve_datetime(now)
    created_count = 0
    updated_count = 0
    imported_items: list[dict] = []

    for index, item in enumerate(holdings, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"holdings profile 第 {index} 项必须是对象")
        normalized_symbol = _normalize_symbol(item.get("symbol", ""))
        normalized_account = _normalize_text(item.get("account", "default"), default="default")
        existing = _find_holding_by_identity(
            db_path,
            symbol=normalized_symbol,
            account=normalized_account,
            now=current,
        )
        normalized_payload = {
            "symbol": normalized_symbol,
            "name": str(item.get("name", "") or "").strip() or normalized_symbol,
            "category": _normalize_choice(item.get("category", "stock"), HOLDING_CATEGORIES, default="stock"),
            "quantity": _coerce_non_negative_float(item.get("quantity", 0), field_name="quantity"),
            "avg_cost": _coerce_non_negative_float(item.get("avg_cost", 0), field_name="avg_cost"),
            "currency": _normalize_text(item.get("currency", "USD"), default="USD").upper(),
            "account": normalized_account,
            "status": _normalize_choice(item.get("status", "active"), HOLDING_STATUSES, default="active"),
            "thesis": str(item.get("thesis", "") or "").strip(),
            "source": "profile",
        }
        if existing is None:
            imported_items.append(create_holding(db_path, now=current, **normalized_payload))
            created_count += 1
        else:
            imported_items.append(update_holding(db_path, holding_id=existing["id"], now=current, **normalized_payload))
            updated_count += 1

    return {
        "profile_path": str(path),
        "created_count": created_count,
        "updated_count": updated_count,
        "holding_count": len(imported_items),
        "holdings": imported_items,
    }


def summarize_portfolio(
    db_path: str,
    *,
    status: str = "active",
    account: str = "",
    limit: int = 100,
    now: datetime | None = None,
) -> dict:
    """输出一个轻量 portfolio 摘要。"""
    holdings = list_holdings(db_path, status=status, account=account, limit=limit, now=now)
    category_totals: dict[str, dict] = {}
    total_cost_basis = 0.0
    total_quantity = 0.0
    for item in holdings:
        cost_basis = float(item["cost_basis"])
        total_cost_basis += cost_basis
        total_quantity += float(item["quantity"])
        bucket = category_totals.setdefault(
            item["category"],
            {"category": item["category"], "position_count": 0, "total_quantity": 0.0, "cost_basis_total": 0.0},
        )
        bucket["position_count"] += 1
        bucket["total_quantity"] += float(item["quantity"])
        bucket["cost_basis_total"] += cost_basis

    breakdown = sorted(
        (
            {
                "category": category,
                "position_count": data["position_count"],
                "total_quantity": round(data["total_quantity"], 6),
                "cost_basis_total": round(data["cost_basis_total"], 6),
            }
            for category, data in category_totals.items()
        ),
        key=lambda item: (-float(item["cost_basis_total"]), item["category"]),
    )
    return {
        "summary": {
            "position_count": len(holdings),
            "total_quantity": round(total_quantity, 6),
            "cost_basis_total": round(total_cost_basis, 6),
            "active_account_count": len({item["account"] for item in holdings}),
        },
        "breakdown": breakdown,
        "holdings": holdings,
    }


def _insert_entity_link(
    conn: sqlite3.Connection,
    *,
    from_type: str,
    from_id: str,
    to_type: str,
    to_id: str,
    relation: str,
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO entity_links (
            from_type, from_id, to_type, to_id, relation
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(from_type).strip(),
            str(from_id).strip(),
            str(to_type).strip(),
            str(to_id).strip(),
            _normalize_choice(relation, ENTITY_LINK_RELATIONS, default="references"),
        ),
    )


def _resolve_holding_row(db_path: str, *, holding_id: str, symbol: str, account: str) -> sqlite3.Row:
    normalized_id = str(holding_id or "").strip()
    normalized_symbol = str(symbol or "").strip().upper()
    normalized_account = _normalize_text(account, default="default")
    if not normalized_id and not normalized_symbol:
        raise ValueError("holding_id 或 symbol 至少提供一个")

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        if normalized_id:
            row = conn.execute(
                """
                SELECT
                    id, symbol, name, category, quantity, avg_cost, currency,
                    account, status, thesis, source, created_at, updated_at
                FROM wealthpulse_holdings
                WHERE id = ?
                """,
                (normalized_id,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT
                    id, symbol, name, category, quantity, avg_cost, currency,
                    account, status, thesis, source, created_at, updated_at
                FROM wealthpulse_holdings
                WHERE symbol = ? AND account = ?
                """,
                (normalized_symbol, normalized_account),
            ).fetchone()
    if row is None:
        raise ValueError(f"holding 不存在: {normalized_id or normalized_symbol}")
    return row


def _find_holding_by_identity(
    db_path: str,
    *,
    symbol: str,
    account: str,
    now: datetime | None = None,
) -> dict | None:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id, symbol, name, category, quantity, avg_cost, currency,
                account, status, thesis, source, created_at, updated_at
            FROM wealthpulse_holdings
            WHERE symbol = ? AND account = ?
            """,
            (symbol, account),
        ).fetchone()
    if row is None:
        return None
    return _holding_row_to_dict(row, now=now)


def _holding_row_to_dict(row: sqlite3.Row, *, now: datetime | None = None) -> dict:
    _ = now
    quantity = float(row["quantity"] or 0.0)
    avg_cost = float(row["avg_cost"] or 0.0)
    return {
        "id": str(row["id"]),
        "symbol": str(row["symbol"]),
        "name": str(row["name"] or ""),
        "category": str(row["category"] or ""),
        "quantity": round(quantity, 6),
        "avg_cost": round(avg_cost, 6),
        "currency": str(row["currency"] or ""),
        "account": str(row["account"] or ""),
        "status": str(row["status"] or ""),
        "thesis": str(row["thesis"] or ""),
        "source": str(row["source"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "cost_basis": round(quantity * avg_cost, 6),
    }


def _get_transaction(db_path: str, transaction_id: str) -> dict:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id, holding_id, symbol, action, quantity, price, amount, fees,
                realized_pnl, currency, account, note, source, occurred_at, created_at
            FROM wealthpulse_transactions
            WHERE id = ?
            """,
            (transaction_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"transaction 不存在: {transaction_id}")
    return _transaction_row_to_dict(row)


def _transaction_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"]),
        "holding_id": str(row["holding_id"] or ""),
        "symbol": str(row["symbol"] or ""),
        "action": str(row["action"] or ""),
        "quantity": round(float(row["quantity"] or 0.0), 6),
        "price": round(float(row["price"] or 0.0), 6),
        "amount": round(float(row["amount"] or 0.0), 6),
        "fees": round(float(row["fees"] or 0.0), 6),
        "realized_pnl": round(float(row["realized_pnl"] or 0.0), 6),
        "currency": str(row["currency"] or ""),
        "account": str(row["account"] or ""),
        "note": str(row["note"] or ""),
        "source": str(row["source"] or ""),
        "occurred_at": str(row["occurred_at"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def _decision_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"]),
        "title": str(row["title"] or ""),
        "symbol": str(row["symbol"] or ""),
        "holding_id": str(row["holding_id"] or ""),
        "action": str(row["action"] or ""),
        "status": str(row["status"] or ""),
        "confidence": str(row["confidence"] or ""),
        "rationale": str(row["rationale"] or ""),
        "note": str(row["note"] or ""),
        "source": str(row["source"] or ""),
        "decided_at": str(row["decided_at"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _resolve_transaction_amount(
    *,
    action: str,
    quantity: float,
    price: float,
    amount: float | None,
    fees: float,
) -> float:
    if amount is not None:
        resolved_amount = float(amount)
    elif action in {"buy", "sell"}:
        resolved_amount = quantity * price
    else:
        resolved_amount = 0.0
    if action in {"buy", "fee", "withdraw"}:
        return round(abs(resolved_amount) + fees, 6)
    if action in {"sell", "dividend", "deposit"}:
        return round(abs(resolved_amount), 6)
    return round(abs(resolved_amount), 6)


def _normalize_symbol(value: object) -> str:
    normalized = str(value or "").strip().upper()
    if not normalized:
        raise ValueError("symbol 不能为空")
    return normalized


def _normalize_choice(value: object, choices: tuple[str, ...], *, default: str) -> str:
    normalized = str(value or default).strip().lower() or default
    if normalized not in choices:
        raise ValueError(f"invalid choice: {value}")
    return normalized


def _normalize_confidence(value: object) -> str:
    normalized = str(value or "medium").strip().lower() or "medium"
    if normalized not in {"high", "medium", "low"}:
        raise ValueError(f"invalid confidence: {value}")
    return normalized


def _normalize_entity_ref(value: object) -> dict:
    text = str(value or "").strip()
    if ":" not in text:
        raise ValueError(f"invalid entity ref: {value}")
    entity_type, entity_id = text.split(":", 1)
    normalized_type = str(entity_type).strip()
    normalized_id = str(entity_id).strip()
    if not normalized_type or not normalized_id:
        raise ValueError(f"invalid entity ref: {value}")
    return {"entity_type": normalized_type, "entity_id": normalized_id}


def _normalize_text(value: object, *, default: str) -> str:
    normalized = str(value or default).strip()
    return normalized or default


def _coerce_non_negative_float(value: object, *, field_name: str) -> float:
    try:
        normalized = float(value or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} 必须是数字") from exc
    if normalized < 0:
        raise ValueError(f"{field_name} 不能为负数")
    return normalized


def _resolve_datetime(value: datetime | None) -> datetime:
    return (value or datetime.now().astimezone()).replace(microsecond=0)


def _coerce_datetime(value: datetime | str | None, *, default: datetime) -> datetime:
    if value is None:
        return default
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    return datetime.fromisoformat(str(value).strip()).replace(microsecond=0)
