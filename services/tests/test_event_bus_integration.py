"""Integration tests for the minimal event bus."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from services.event_bus import Event, consume_events, dead_letter, emit_event, mark_consumed
from services.event_bus import bus as event_bus_module
from services.spine import schema_lifecycle


def test_event_bus_supports_briefing_published_round_trip(tmp_path):
    db_path = str(tmp_path / "event-bus.db")

    emitted = emit_event(
        db_path,
        Event(
            event_type="briefing_published",
            source_module="services.tests.briefing_publisher",
            payload={"briefing_id": "briefing-001", "channel": "daily"},
            created_at="2026-04-06T07:00:00+00:00",
        ),
    )

    pulled = consume_events(
        db_path,
        consumer_module="taskforge",
        event_types=["briefing_published"],
    )
    receipt = mark_consumed(
        db_path,
        event_id=emitted["event_id"],
        consumer_module="taskforge",
    )
    pulled_again = consume_events(
        db_path,
        consumer_module="taskforge",
        event_types=["briefing_published"],
    )

    assert emitted["event_type"] == "briefing_published"
    assert len(pulled) == 1
    assert pulled[0]["payload"]["briefing_id"] == "briefing-001"
    assert receipt["status"] == "consumed"
    assert pulled_again == []


def test_event_bus_dead_letters_after_three_failed_attempts(tmp_path):
    db_path = str(tmp_path / "event-bus.db")
    emitted = emit_event(
        db_path,
        Event(
            event_type="briefing_published",
            source_module="services.tests.briefing_publisher",
            payload={"briefing_id": "briefing-002"},
            created_at="2026-04-06T07:05:00+00:00",
        ),
    )

    attempts: list[list[dict]] = []
    for _ in range(3):
        attempts.append(
            consume_events(
                db_path,
                consumer_module="taskforge",
                event_types=["briefing_published"],
            )
        )

    dead_letter_receipt = dead_letter(
        db_path,
        event_id=emitted["event_id"],
        consumer_module="taskforge",
        error="retry budget exhausted after 3 failures",
    )
    pulled_after_dead_letter = consume_events(
        db_path,
        consumer_module="taskforge",
        event_types=["briefing_published"],
    )

    assert [len(attempt) for attempt in attempts] == [1, 1, 1]
    assert all(attempt[0]["event_id"] == emitted["event_id"] for attempt in attempts)
    assert dead_letter_receipt["status"] == "dead_lettered"
    assert dead_letter_receipt["error"] == "retry budget exhausted after 3 failures"
    assert pulled_after_dead_letter == []


def test_event_bus_consumption_ledger_and_schema_are_queryable(tmp_path):
    db_path = str(tmp_path / "event-bus.db")
    emit_event(
        db_path,
        Event(
            event_type="briefing_published",
            source_module="services.tests.briefing_publisher",
            payload={"briefing_id": "briefing-003"},
            created_at="2026-04-06T07:10:00+00:00",
        ),
    )
    emitted = emit_event(
        db_path,
        Event(
            event_type="briefing_published",
            source_module="services.tests.briefing_publisher",
            payload={"briefing_id": "briefing-004"},
            created_at="2026-04-06T07:15:00+00:00",
        ),
    )
    consumed = consume_events(
        db_path,
        consumer_module="taskforge",
        event_types=["briefing_published"],
        limit=1,
    )
    receipt = mark_consumed(
        db_path,
        event_id=consumed[0]["event_id"],
        consumer_module="taskforge",
    )

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        schema_version = schema_lifecycle.get_schema_version(conn, event_bus_module.EVENT_BUS_SCHEMA_NAME)
        consumed_rows = conn.execute(
            """
            SELECT
                c.event_id,
                c.consumer_module,
                c.consumed_at,
                c.dead_lettered_at,
                c.error,
                e.event_type
            FROM event_consumptions AS c
            JOIN events AS e ON e.id = c.event_id
            WHERE c.consumer_module = ?
            ORDER BY c.event_id ASC
            """,
            ("taskforge",),
        ).fetchall()
        event_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('events', 'event_consumptions')"
            ).fetchall()
        }

    module_source = Path(event_bus_module.__file__).read_text(encoding="utf-8")

    assert consumed[0]["event_id"] == emitted["event_id"] - 1
    assert receipt["status"] == "consumed"
    assert schema_version == event_bus_module.EVENT_BUS_SCHEMA_VERSION
    assert event_tables == {"events", "event_consumptions"}
    assert len(consumed_rows) == 1
    assert consumed_rows[0]["consumer_module"] == "taskforge"
    assert consumed_rows[0]["event_type"] == "briefing_published"
    assert consumed_rows[0]["consumed_at"] is not None
    assert consumed_rows[0]["dead_lettered_at"] is None
    assert consumed_rows[0]["error"] == ""
    assert "solo_agent" not in module_source
