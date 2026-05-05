"""Integration tests verifying that P1-2 / P1-3 lower-level fixes are
wired into the actual production worker / handler paths.

These tests do NOT re-test the bottom-level functions; they test that
calling the real worker/runner functions produces the expected observable
behaviour:
  - handle_knowledge_index_run emits a warning when vector path is absent.
  - run_inbox_extract/triage/write_worker dead-letters stale items that
    have exhausted their retries (via the new max_attempts wiring).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from knowledge_base.store import init_db
from knowledge_base.store_inbox import enqueue_knowledge_inbox_item, get_knowledge_inbox_item


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _stale_iso(minutes_ago: int = 90) -> str:
    """Return an ISO timestamp in the past, well beyond the 30-min stale TTL."""
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def _enqueue_extract_ready(conn: sqlite3.Connection, *, item_id: str) -> dict:
    return enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": item_id,
            "title": "stale test item",
            "raw_content": "content body",
            "content_hash": f"hash-{item_id}",
        },
    )


def _enqueue_triage_ready(conn: sqlite3.Connection, *, item_id: str) -> dict:
    item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": item_id,
            "title": "stale triage item",
            "raw_content": "body text here",
            "content_hash": f"hash-{item_id}",
        },
    )
    # Mark extract done so it's triage-ready
    conn.execute(
        "UPDATE knowledge_inbox SET extract_status = 'done', raw_content = 'body text here' WHERE id = ?",
        (item["inbox_id"],),
    )
    conn.commit()
    return item


def _enqueue_write_ready(conn: sqlite3.Connection, *, item_id: str) -> dict:
    import json
    from services.app.knowledge_pipeline.schemas import TriageResult, TriageCandidate

    item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": item_id,
            "title": "stale write item",
            "raw_content": "body text here",
            "content_hash": f"hash-{item_id}",
        },
    )
    payload = TriageResult(
        route="knowledge",
        primary_topic="test-topic",
        object_candidates=[
            TriageCandidate(object_type="topic", title="Test Topic", canonical_text="body")
        ],
    ).model_dump(mode="json")
    conn.execute(
        """UPDATE knowledge_inbox
           SET extract_status = 'done',
               triage_status = 'done',
               route_decision = 'knowledge',
               triage_payload_json = ?
           WHERE id = ?""",
        (json.dumps(payload), item["inbox_id"]),
    )
    conn.commit()
    return item


def _force_stale_processing(
    conn: sqlite3.Connection,
    inbox_id: str,
    *,
    stage_column: str,
    attempt_count: int,
) -> None:
    """Put item into stale 'processing' state with given attempt count."""
    conn.execute(
        f"""UPDATE knowledge_inbox
            SET {stage_column} = 'processing',
                claimed_by = 'old-worker',
                claimed_at = ?,
                attempt_count = ?
            WHERE id = ?""",
        (_stale_iso(), attempt_count, inbox_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# P1-2 wiring: handle_knowledge_index_run emits health-check warning
# ---------------------------------------------------------------------------

def test_handle_knowledge_index_run_logs_warning_when_vector_path_absent(
    tmp_path, caplog
):
    """handle_knowledge_index_run must log knowledge_index_run_vector_health
    warning when the configured vector path does not exist on disk."""
    import logging
    from knowledge_base.commands.pipeline import handle_knowledge_index_run

    conn = init_db(str(tmp_path / "k.db"))
    missing_path = str(tmp_path / "vectors_does_not_exist")

    with caplog.at_level(logging.WARNING):
        handle_knowledge_index_run(
            conn,
            config={"vector_store_path": missing_path},
        )

    assert any(
        "knowledge_index_run_vector_health" in r.message
        for r in caplog.records
    ), "Expected knowledge_index_run_vector_health warning in log"
    conn.close()


def test_handle_knowledge_index_run_no_warning_when_path_exists(tmp_path, caplog):
    """No health-check warning when the vector store directory exists."""
    import logging
    from knowledge_base.commands.pipeline import handle_knowledge_index_run
    from unittest.mock import patch

    conn = init_db(str(tmp_path / "k.db"))
    vector_path = tmp_path / "vectors"
    vector_path.mkdir()

    with caplog.at_level(logging.WARNING):
        with patch("services.knowledge.index_api.refresh_index", return_value={}):
            handle_knowledge_index_run(
                conn,
                config={
                    "vector_store_path": str(vector_path),
                    "embedding_api_key": "",  # no key → skip vector sync, but no path warning
                },
            )

    health_warnings = [
        r for r in caplog.records if "knowledge_index_run_vector_health" in r.message
    ]
    assert not health_warnings, f"Unexpected health warning: {health_warnings}"
    conn.close()


# ---------------------------------------------------------------------------
# P1-3 wiring: workers dead-letter stale items when max_attempts is set
# ---------------------------------------------------------------------------

def test_triage_worker_dead_letters_stale_items_via_max_attempts(tmp_path):
    """run_inbox_triage_worker must dead-letter stale 'processing' items whose
    attempt_count >= max_attempts (wiring test — exercises the real claim path)."""
    from services.app.knowledge_pipeline.inbox_triage import run_inbox_triage_worker

    conn = init_db(str(tmp_path / "k.db"))
    item = _enqueue_triage_ready(conn, item_id="stale-triage-1")
    _force_stale_processing(
        conn, item["inbox_id"], stage_column="triage_status", attempt_count=3
    )

    run_inbox_triage_worker(conn=conn, limit=10, max_attempts=3)

    row = get_knowledge_inbox_item(conn, item["inbox_id"])
    assert row is not None
    assert row["triage_status"] == "dead_letter", (
        f"Expected dead_letter, got {row['triage_status']!r}"
    )
    conn.close()


def test_triage_worker_requeues_stale_items_below_max_attempts(tmp_path):
    """Stale items under max_attempts threshold must be requeued to pending, not dead-lettered."""
    from services.app.knowledge_pipeline.inbox_triage import run_inbox_triage_worker

    conn = init_db(str(tmp_path / "k.db"))
    item = _enqueue_triage_ready(conn, item_id="stale-triage-2")
    _force_stale_processing(
        conn, item["inbox_id"], stage_column="triage_status", attempt_count=2
    )

    run_inbox_triage_worker(conn=conn, limit=10, max_attempts=3)

    row = get_knowledge_inbox_item(conn, item["inbox_id"])
    assert row is not None
    # Should be claimed (processing) by the worker OR pending if no runner given
    assert row["triage_status"] in {"pending", "processing", "done"}, (
        f"Expected pending/processing/done, got {row['triage_status']!r}"
    )
    conn.close()


def test_extract_worker_dead_letters_stale_items_via_max_attempts(tmp_path):
    """run_inbox_extract_worker must dead-letter stale 'processing' items whose
    attempt_count >= max_attempts."""
    from services.app.knowledge_pipeline.inbox_extract import run_inbox_extract_worker

    conn = init_db(str(tmp_path / "k.db"))
    item = _enqueue_extract_ready(conn, item_id="stale-extract-1")
    _force_stale_processing(
        conn, item["inbox_id"], stage_column="extract_status", attempt_count=3
    )

    run_inbox_extract_worker(conn=conn, limit=10, max_attempts=3)

    row = get_knowledge_inbox_item(conn, item["inbox_id"])
    assert row is not None
    assert row["extract_status"] == "dead_letter", (
        f"Expected dead_letter, got {row['extract_status']!r}"
    )
    conn.close()


def test_write_worker_dead_letters_stale_items_via_max_attempts(tmp_path):
    """run_inbox_write_worker must dead-letter stale 'processing' items whose
    attempt_count >= max_attempts."""
    from services.app.knowledge_pipeline.inbox_write import run_inbox_write_worker

    conn = init_db(str(tmp_path / "k.db"))
    item = _enqueue_write_ready(conn, item_id="stale-write-1")
    _force_stale_processing(
        conn, item["inbox_id"], stage_column="write_status", attempt_count=3
    )

    run_inbox_write_worker(conn=conn, limit=10, max_attempts=3)

    row = get_knowledge_inbox_item(conn, item["inbox_id"])
    assert row is not None
    assert row["write_status"] == "dead_letter", (
        f"Expected dead_letter, got {row['write_status']!r}"
    )
    conn.close()
