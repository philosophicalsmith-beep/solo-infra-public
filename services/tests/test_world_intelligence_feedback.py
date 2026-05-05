from __future__ import annotations

import sqlite3

from services.app.world_intelligence_feedback import (
    inspect_world_intelligence_feedback_receipts,
    preview_world_intelligence_feedback,
    record_world_intelligence_feedback,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_preview_world_intelligence_feedback_is_read_only(tmp_path):
    db_path = str(tmp_path / "fact.db")

    preview = preview_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="follow_event",
        reason="track this event",
        request_id="fb-001",
        actor="agent",
    )

    assert preview["status"] == "ok"
    assert preview["mode"] == "preview"
    assert preview["write_mode"] == "read_only"
    assert preview["contract_name"] == "world_intelligence_feedback_v1"
    assert preview["event_id"] == "wi-1"
    assert preview["feedback_type"] == "follow_event"
    assert preview["reason"] == "track this event"
    assert preview["request_id"] == "fb-001"
    assert preview["summary"]["db_write_count"] == 0
    assert preview["summary"]["will_change_ranking"] is False
    assert preview["summary"]["will_write_knowledge_layer"] is False
    assert preview["summary"]["will_call_writing_system"] is False
    assert not sqlite3.connect(db_path).execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()


def test_record_world_intelligence_feedback_replays_same_request_id_idempotently(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    first = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="use_for_writing",
        reason="good writing angle",
        request_id="fb-001",
        actor="agent",
    )
    second = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="use_for_writing",
        reason="good writing angle",
        request_id="fb-001",
        actor="agent",
    )

    assert first["status"] == "ok"
    assert first["receipt"]["request_id"] == "fb-001"
    assert first["receipt"]["feedback_type"] == "use_for_writing"
    assert first["receipt"]["reason"] == "good writing angle"
    assert first["receipt"]["effect"]["knowledge_layer_written"] is False
    assert first["receipt"]["effect"]["writing_system_called"] is False
    assert first["idempotent_replay"] is False
    assert second["status"] == "ok"
    assert second["idempotent_replay"] is True
    assert second["receipt"] == first["receipt"]

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT request_id, feedback_type, reason FROM world_intel_feedback_receipts WHERE request_id = 'fb-001'"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "fb-001"
    assert rows[0][1] == "use_for_writing"

    inspected = inspect_world_intelligence_feedback_receipts(db_path, request_id="fb-001")
    assert inspected["status"] == "ok"
    assert inspected["count"] == 1
    assert inspected["items"][0]["reason"] == "good writing angle"


def test_record_world_intelligence_feedback_conflicts_on_changed_payload_replay(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    first = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="use_for_writing",
        reason="good writing angle",
        request_id="fb-001",
        actor="agent",
    )
    conflict = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="use_for_writing",
        reason="changed reason",
        request_id="fb-001",
        actor="agent",
    )

    assert first["status"] == "ok"
    assert conflict["status"] == "conflict"
    assert conflict["reason"] == "request_id_conflict"
    assert conflict["existing_receipt_id"] == first["receipt"]["receipt_id"]
    assert conflict["conflict_fields"] == ["reason"]

    with sqlite3.connect(db_path) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_feedback_receipts WHERE request_id = 'fb-001'"
        ).fetchone()[0]
    assert count == 1


def test_feedback_validates_required_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")

    missing_event = record_world_intelligence_feedback(
        db_path,
        event_id="",
        feedback_type="follow_event",
        reason="missing event",
        request_id="fb-missing",
    )
    unsupported_type = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="delete_event",
        reason="unsupported",
        request_id="fb-bad-type",
    )
    missing_reason = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="mute_event",
        reason="",
        request_id="fb-missing-reason",
        actor="agent",
    )
    missing_request = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="mute_event",
        reason="valid reason",
        request_id="",
        actor="agent",
    )
    missing_actor = record_world_intelligence_feedback(
        db_path,
        event_id="wi-1",
        feedback_type="mute_event",
        reason="valid reason",
        request_id="fb-missing-actor",
        actor="",
    )

    assert missing_event["reason"] == "event_id_required"
    assert unsupported_type["reason"] == "unsupported_feedback_type"
    assert missing_reason["reason"] == "reason_required"
    assert missing_request["reason"] == "request_id_required"
    assert missing_actor["reason"] == "actor_required"


def test_inspect_feedback_reports_missing_schema_without_creating_tables(tmp_path):
    db_path = tmp_path / "fact.db"
    sqlite3.connect(db_path).close()

    payload = inspect_world_intelligence_feedback_receipts(str(db_path), request_id="fb-001")

    assert payload["status"] == "degraded"
    assert payload["missing_tables"] == ["world_intel_feedback_receipts"]
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == []
