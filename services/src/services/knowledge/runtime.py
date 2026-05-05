"""Shared runtime helpers for knowledge DB consumers."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from services.sqlite_runtime import connect_sqlite


DEFAULT_BUSY_TIMEOUT_MS = 5000


def open_existing_knowledge_db(
    db_path: str | Path,
    *,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> sqlite3.Connection:
    return connect_sqlite(
        str(Path(db_path).expanduser()),
        row_factory=True,
        readonly=True,
        busy_timeout_ms=busy_timeout_ms,
    )

