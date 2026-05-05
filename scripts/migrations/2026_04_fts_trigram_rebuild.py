"""Rebuild FTS5 indexes with the trigram tokenizer.

Background:
    Prior to 2026-04, ``documents_fts`` and ``knowledge_objects_fts`` used
    ``tokenize='unicode61'``. unicode61 does not split CJK runs, so the entire
    Chinese body became a single long token and ``MATCH '苹果'`` never hit
    documents containing "苹果App". The fix switches both virtual tables to
    ``tokenize='trigram'``.

    SQLite's built-in ``INSERT INTO fts(fts) VALUES('rebuild')`` only re-runs
    the original tokenizer, so it cannot migrate an existing unicode61 table
    to trigram. This script drops the FTS virtual tables (NOT the base
    ``documents`` / ``knowledge_objects`` tables) and recreates them so the
    new ``CREATE VIRTUAL TABLE`` declared in ``knowledge_base.fts_index``
    takes effect, then re-syncs from the base tables.

Usage (run on the deployment host after pulling main and ``uv sync``)::

    PYTHONPATH=services/src:knowledge-base/src \
        uv run python scripts/migrations/2026_04_fts_trigram_rebuild.py \
        /path/to/knowledge_base.db

The script is idempotent: re-running drops and rebuilds again, no data loss.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db_path", help="Path to the knowledge_base.db SQLite file")
    args = parser.parse_args(argv)

    db_path = Path(args.db_path)
    if not db_path.exists():
        print(f"ERROR: db_path does not exist: {db_path}", file=sys.stderr)
        return 2

    from knowledge_base.fts_index import rebuild_fts_indexes_with_current_tokenizer
    from services.sqlite_runtime import connect_sqlite

    with connect_sqlite(str(db_path), row_factory=True, wal=True, busy_timeout_ms=10000) as conn:
        report = rebuild_fts_indexes_with_current_tokenizer(conn)

    print(
        "fts_trigram_rebuild_done"
        f" documents_fts_synced={report['documents_fts_synced']}"
        f" knowledge_objects_fts_synced={report['knowledge_objects_fts_synced']}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
