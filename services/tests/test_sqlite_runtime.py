import logging
import sqlite3

from services.sqlite_runtime import (
    build_sqlite_observation,
    classify_sqlite_error,
    connect_sqlite,
    observe_sqlite_operation,
    sqlite_db_path_type,
)


def test_connect_sqlite_applies_row_factory_wal_and_busy_timeout(tmp_path):
    db_path = tmp_path / "runtime.db"

    conn = connect_sqlite(
        str(db_path),
        row_factory=True,
        wal=True,
        busy_timeout_ms=7000,
    )

    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 7000
    finally:
        conn.close()


def test_connect_sqlite_supports_readonly_connections(tmp_path):
    db_path = tmp_path / "readonly.db"
    writable = connect_sqlite(str(db_path), wal=True, busy_timeout_ms=5000)
    writable.execute("CREATE TABLE items (id TEXT PRIMARY KEY)")
    writable.execute("INSERT INTO items (id) VALUES ('a1')")
    writable.commit()
    writable.close()

    conn = connect_sqlite(
        str(db_path),
        row_factory=True,
        wal=False,
        busy_timeout_ms=5000,
        readonly=True,
    )

    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("SELECT id FROM items").fetchone()["id"] == "a1"
    finally:
        conn.close()


def test_connect_sqlite_context_manager_closes_connection(tmp_path):
    db_path = tmp_path / "managed.db"

    with connect_sqlite(str(db_path), wal=True, busy_timeout_ms=5000) as conn:
        conn.execute("CREATE TABLE items (id TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO items (id) VALUES ('a1')")

    try:
        conn.execute("SELECT id FROM items").fetchone()
        raise AssertionError("connection should be closed after context manager exit")
    except sqlite3.ProgrammingError as exc:
        assert "closed" in str(exc).lower()


def test_sqlite_error_classification_and_db_path_type():
    assert classify_sqlite_error(sqlite3.OperationalError("database is locked")) == "database_locked"
    assert classify_sqlite_error(sqlite3.OperationalError("database schema is locked")) == "schema_locked"
    assert classify_sqlite_error(sqlite3.IntegrityError("constraint failed")) == "sqlite_integrity_error"
    assert sqlite_db_path_type("/srv/app/data/world-intelligence.fact.db") == "world"
    assert sqlite_db_path_type("/srv/app/data/knowledge_base.db") == "knowledge"


def test_build_sqlite_observation_includes_worker_stage_attempt_and_elapsed():
    payload = build_sqlite_observation(
        worker="knowledge-index-worker",
        stage="refresh_index",
        db_path="/srv/app/data/knowledge_base.db",
        attempt=2,
        elapsed_ms=12.3456,
        exc=sqlite3.OperationalError("database is locked"),
    )

    assert payload["event"] == "sqlite_operation_failed"
    assert payload["worker"] == "knowledge-index-worker"
    assert payload["stage"] == "refresh_index"
    assert payload["db_path_type"] == "knowledge"
    assert payload["attempt"] == 2
    assert payload["elapsed_ms"] == 12.346
    assert payload["error_kind"] == "database_locked"


def test_observe_sqlite_operation_logs_and_reraises_database_locked(caplog):
    logger_name = "tests.sqlite_runtime"
    with caplog.at_level("WARNING", logger=logger_name):
        try:
            with observe_sqlite_operation(
                worker="world-intelligence-processor",
                stage="process_pass",
                db_path="/srv/app/data/world-intelligence.fact.db",
                logger=logging.getLogger(logger_name),
            ):
                raise sqlite3.OperationalError("database is locked")
        except sqlite3.OperationalError:
            pass

    assert "sqlite_lock_observation" in caplog.text
    assert '"worker": "world-intelligence-processor"' in caplog.text
    assert '"stage": "process_pass"' in caplog.text
    assert '"db_path_type": "world"' in caplog.text
    assert '"error_kind": "database_locked"' in caplog.text
