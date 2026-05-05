"""Tests for shared SQLite schema lifecycle helpers."""

import sqlite3

import pytest

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)


def test_record_schema_version_creates_and_updates_version_row(tmp_path):
    db_path = tmp_path / "schema.db"

    with sqlite3.connect(db_path) as conn:
        ensure_schema_versions_table(conn)
        record_schema_version(conn, "services.test.schema", 1)
        record_schema_version(conn, "services.test.schema", 2)
        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("services.test.schema",),
        ).fetchone()

    assert row is not None
    assert row[0] == 2


def test_assert_supported_schema_version_rejects_future_version(tmp_path):
    db_path = tmp_path / "future.db"

    with sqlite3.connect(db_path) as conn:
        ensure_schema_versions_table(conn)
        record_schema_version(conn, "services.test.schema", 99)

        with pytest.raises(RuntimeError, match="schema version"):
            assert_supported_schema_version(conn, "services.test.schema", 1)


def test_ensure_table_column_adds_missing_column_and_is_idempotent(tmp_path):
    db_path = tmp_path / "columns.db"

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE sample_items (
                id TEXT PRIMARY KEY
            )
            """
        )

        ensure_table_column(conn, "sample_items", "payload_json", "TEXT DEFAULT '{}'" )
        ensure_table_column(conn, "sample_items", "payload_json", "TEXT DEFAULT '{}'" )

        columns = {
            row[1]: row[4]
            for row in conn.execute("PRAGMA table_info(sample_items)").fetchall()
        }

    assert "payload_json" in columns
    assert columns["payload_json"] == "'{}'"