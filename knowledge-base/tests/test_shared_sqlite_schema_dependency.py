"""Integration test for shared sqlite schema dependency."""

import sqlite3

from services.sqlite_schema import ensure_schema_versions_table, record_schema_version


def test_knowledge_base_can_import_shared_sqlite_schema_helpers(tmp_path):
    db_path = tmp_path / "shared.db"

    with sqlite3.connect(db_path) as conn:
        ensure_schema_versions_table(conn)
        record_schema_version(conn, "knowledge_base.test", 1)
        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("knowledge_base.test",),
        ).fetchone()

    assert row is not None
    assert row[0] == 1