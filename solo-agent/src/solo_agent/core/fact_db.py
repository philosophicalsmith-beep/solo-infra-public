"""Shared fact DB connection helpers for the root runtime."""

from __future__ import annotations

import sqlite3

from services.sqlite_runtime import DEFAULT_BUSY_TIMEOUT_MS, connect_sqlite


def connect_fact_db(
    db_path: str,
    *,
    row_factory: bool = False,
    readonly: bool = False,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> sqlite3.Connection:
    return connect_sqlite(
        db_path,
        row_factory=row_factory,
        wal=not readonly,
        busy_timeout_ms=busy_timeout_ms,
        readonly=readonly,
    )
