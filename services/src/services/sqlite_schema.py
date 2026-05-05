"""Shared SQLite schema lifecycle helpers.

Spine S4 ownership: shared schema versioning / migration safety helpers.
"""

import sqlite3


def ensure_schema_versions_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_versions (
            schema_name TEXT PRIMARY KEY,
            version INTEGER NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def ensure_table_column(
    conn: sqlite3.Connection, table_name: str, column_name: str, column_def: str
) -> None:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    existing_columns = {row[1] for row in rows}
    if column_name in existing_columns:
        return

    try:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")
        conn.commit()
    except sqlite3.OperationalError as exc:
        if "duplicate column name" not in str(exc).lower():
            raise


def get_schema_version(conn: sqlite3.Connection, schema_name: str) -> int | None:
    row = conn.execute(
        "SELECT version FROM schema_versions WHERE schema_name = ?",
        (schema_name,),
    ).fetchone()
    return int(row[0]) if row else None


def assert_supported_schema_version(
    conn: sqlite3.Connection, schema_name: str, current_version: int
) -> None:
    existing_version = get_schema_version(conn, schema_name)
    if existing_version is not None and existing_version > current_version:
        raise RuntimeError(
            f"{schema_name} schema version {existing_version} is newer than supported {current_version}"
        )


def record_schema_version(conn: sqlite3.Connection, schema_name: str, version: int) -> None:
    conn.execute(
        """
        INSERT INTO schema_versions (schema_name, version, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(schema_name) DO UPDATE SET
            version = excluded.version,
            updated_at = CURRENT_TIMESTAMP
        """,
        (schema_name, version),
    )
