"""Tests for minimal event bus."""

from __future__ import annotations

import sqlite3

from services.event_bus import Event, consume_events, dead_letter, emit_event, mark_consumed
from services.spine import schema_lifecycle


def test_event_bus_emit_consume_and_mark_consumed_round_trip(tmp_path):
    db_path = str(tmp_path / "event-bus.db")

    emitted = emit_event(
        db_path,
        Event(
            event_type="heart.wake",
            source_module="services.heart.schedule_registry",
            payload={"skill_name": "daily-briefing"},
            created_at="2026-04-06T06:45:00+00:00",
        ),
    )

    consumed = consume_events(
        db_path,
        consumer_module="services.spine.control_plane_contract",
        event_types=["heart.wake"],
    )
    marked = mark_consumed(
        db_path,
        event_id=emitted["event_id"],
        consumer_module="services.spine.control_plane_contract",
    )
    consumed_again = consume_events(
        db_path,
        consumer_module="services.spine.control_plane_contract",
        event_types=["heart.wake"],
    )

    assert emitted["event_type"] == "heart.wake"
    assert len(consumed) == 1
    assert consumed[0]["payload"]["skill_name"] == "daily-briefing"
    assert marked["status"] == "consumed"
    assert consumed_again == []


def test_event_bus_dead_letter_records_failure_and_hides_event_from_same_consumer(tmp_path):
    db_path = str(tmp_path / "event-bus.db")
    emitted = emit_event(
        db_path,
        Event(
            event_type="spine.governance_gate",
            source_module="services.spine.governance_gate",
            payload={"gate_name": "health_gate"},
            created_at="2026-04-06T09:00:00+00:00",
        ),
    )

    first_pull = consume_events(
        db_path,
        consumer_module="services.event_bus.worker",
        event_types=["spine.governance_gate"],
    )
    letter = dead_letter(
        db_path,
        event_id=emitted["event_id"],
        consumer_module="services.event_bus.worker",
        error="worker timeout",
    )
    second_pull = consume_events(
        db_path,
        consumer_module="services.event_bus.worker",
        event_types=["spine.governance_gate"],
    )

    assert len(first_pull) == 1
    assert letter["status"] == "dead_lettered"
    assert letter["error"] == "worker timeout"
    assert second_pull == []


def test_event_bus_schema_is_managed_via_spine_schema_lifecycle(tmp_path):
    db_path = str(tmp_path / "event-bus.db")
    emitted = emit_event(
        db_path,
        Event(
            event_type="system.ready",
            source_module="services.tests",
            payload={"ok": True},
            created_at="2026-04-06T09:00:00+00:00",
        ),
    )

    with sqlite3.connect(db_path) as conn:
        schema_version = schema_lifecycle.get_schema_version(conn, "services.event_bus")
        event_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('events', 'event_consumptions')"
            ).fetchall()
        }

    assert emitted["event_id"] == 1
    assert schema_version == 1
    assert event_tables == {"events", "event_consumptions"}
