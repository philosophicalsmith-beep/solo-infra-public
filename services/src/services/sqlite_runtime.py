"""Shared SQLite runtime connection policy helpers.

This module owns connection-time pragmas and readonly/writable open modes.
Schema DDL still belongs to schema_root modules.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import logging
from pathlib import Path
import sqlite3
import time
from typing import Iterator


DEFAULT_BUSY_TIMEOUT_MS = 5000


class ManagedConnection(sqlite3.Connection):
    """sqlite3 connection that also closes on context manager exit."""

    def __exit__(self, exc_type, exc_val, exc_tb):  # type: ignore[override]
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()


def connect_sqlite(
    db_path: str,
    *,
    row_factory: bool = False,
    wal: bool = False,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    readonly: bool = False,
) -> sqlite3.Connection:
    path = Path(db_path).expanduser()
    if not readonly:
        path.parent.mkdir(parents=True, exist_ok=True)

    if readonly:
        conn = sqlite3.connect(
            f"file:{path}?mode=ro",
            uri=True,
            factory=ManagedConnection,
        )
    else:
        conn = sqlite3.connect(path, factory=ManagedConnection)

    if row_factory:
        conn.row_factory = sqlite3.Row

    if not readonly and wal:
        conn.execute("PRAGMA journal_mode=WAL")
    if busy_timeout_ms > 0:
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
    return conn


def classify_sqlite_error(exc: BaseException) -> str:
    if isinstance(exc, sqlite3.OperationalError):
        message = str(exc).lower()
        if "database is locked" in message:
            return "database_locked"
        if "database schema is locked" in message or "schema is locked" in message:
            return "schema_locked"
        if "readonly database" in message or "attempt to write a readonly database" in message:
            return "readonly_violation"
        return "sqlite_operational_error"
    if isinstance(exc, sqlite3.IntegrityError):
        return "sqlite_integrity_error"
    if isinstance(exc, sqlite3.DatabaseError):
        return "sqlite_database_error"
    return "non_sqlite_error"


def sqlite_db_path_type(db_path: str) -> str:
    name = Path(str(db_path or "")).name
    if name == "world-intelligence.fact.db":
        return "world"
    if name == "knowledge_base.db":
        return "knowledge"
    if name:
        return "sqlite"
    return "unknown"


def build_sqlite_observation(
    *,
    worker: str,
    stage: str,
    db_path: str,
    attempt: int,
    elapsed_ms: float,
    exc: BaseException,
) -> dict:
    return {
        "event": "sqlite_operation_failed",
        "worker": str(worker or "unknown"),
        "stage": str(stage or "unknown"),
        "db_path_type": sqlite_db_path_type(db_path),
        "db_path": str(db_path or ""),
        "attempt": max(int(attempt or 1), 1),
        "elapsed_ms": round(float(elapsed_ms), 3),
        "error_kind": classify_sqlite_error(exc),
        "error": str(exc),
    }


def log_sqlite_observation(logger: logging.Logger, payload: dict, *, exc_info: BaseException | None = None) -> None:
    logger.warning(
        "sqlite_lock_observation %s",
        json.dumps(payload, ensure_ascii=False, sort_keys=True),
        exc_info=exc_info is not None,
    )


@contextmanager
def observe_sqlite_operation(
    *,
    worker: str,
    stage: str,
    db_path: str,
    attempt: int = 1,
    logger: logging.Logger | None = None,
) -> Iterator[None]:
    started = time.perf_counter()
    try:
        yield
    except sqlite3.Error as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        payload = build_sqlite_observation(
            worker=worker,
            stage=stage,
            db_path=db_path,
            attempt=attempt,
            elapsed_ms=elapsed_ms,
            exc=exc,
        )
        log_sqlite_observation(logger or logging.getLogger(__name__), payload, exc_info=exc)
        raise
