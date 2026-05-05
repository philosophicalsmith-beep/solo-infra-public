from __future__ import annotations

import sqlite3

from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_mark_read import (
    record_world_intelligence_batch_mark_read,
    record_world_intelligence_mark_read,
)
from services.app.world_intelligence_read_state import project_frontdoor_state


def _seed_unread_event(db_path: str, *, event_id: str = "wi-1") -> None:
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn,
                title_original, summary_cn, main_category, topic_tags_json,
                source_count, rough_authority_count, importance_judgement,
                continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json,
                created_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 1, 0, 'medium', 'new', '',
                0.9, 0.8, '[]', 'medium', '[2,1,0,2]', ?
            )
            """,
            (
                event_id,
                "run-1",
                "story-1",
                "2026-04-13T08:00:00Z",
                "2026-04-14T08:00:00Z",
                "标题",
                "Title",
                "摘要",
                "科技",
                "2026-04-14T08:00:00Z",
            ),
        )
        conn.commit()


def test_record_world_intelligence_mark_read_updates_state_and_receipt(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_unread_event(db_path)

    payload = record_world_intelligence_mark_read(
        db_path,
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
        actor="hermes",
        read_at="2026-05-02T12:00:00Z",
    )

    assert payload["status"] == "ok"
    assert payload["contract_name"] == "world_intelligence_mark_read_v1"
    assert payload["event_id"] == "wi-1"
    assert payload["frontdoor_state"] == "已读"
    assert payload["previous_frontdoor_state"] == "未读"
    assert payload["receipt"]["action_type"] == "mark_read"
    assert payload["receipt"]["effect"]["frontdoor_state_changed"] is True
    assert payload["idempotent_replay"] is False

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            """
            SELECT read_state, attention_state, last_read_at
            FROM world_intel_events
            WHERE event_id = ?
            """,
            ("wi-1",),
        ).fetchone()
        receipt_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM world_intel_batch_action_receipts
            WHERE request_id = ?
            """,
            ("wi-mark-read-20260502-120000",),
        ).fetchone()[0]

    assert (
        project_frontdoor_state(
            {"read_state": event_row[0], "attention_state": event_row[1]}
        )
        == "已读"
    )
    assert event_row[2] == "2026-05-02T12:00:00Z"
    assert receipt_count == 1


def test_record_world_intelligence_mark_read_replays_request_id(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_unread_event(db_path)

    first = record_world_intelligence_mark_read(
        db_path,
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
        actor="hermes",
        read_at="2026-05-02T12:00:00Z",
    )
    second = record_world_intelligence_mark_read(
        db_path,
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
        actor="hermes",
        read_at="2026-05-02T12:00:00Z",
    )

    assert first["status"] == "ok"
    assert second["status"] == "ok"
    assert second["idempotent_replay"] is True
    assert second["receipt"] == first["receipt"]


def test_record_world_intelligence_mark_read_requires_write_identity(tmp_path):
    db_path = str(tmp_path / "fact.db")

    payload = record_world_intelligence_mark_read(
        db_path,
        event_id="wi-1",
        reason="read from attention pack",
        request_id="wi-mark-read-20260502-120000",
        actor="",
    )

    assert payload == {
        "status": "invalid_input",
        "reason": "actor_required",
        "event_id": "wi-1",
        "request_id": "wi-mark-read-20260502-120000",
        "contract_name": "world_intelligence_mark_read_v1",
    }


def test_record_world_intelligence_batch_mark_read_is_idempotent_and_noops_read_events(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_unread_event(db_path, event_id="wi-1")
    _seed_unread_event(db_path, event_id="wi-2")

    first = record_world_intelligence_batch_mark_read(
        db_path,
        event_ids=["wi-1", "wi-2"],
        reason="清理已处理事件",
        request_id="wi-batch-mark-read-20260504-180000",
        actor="hermes",
        read_at="2026-05-04T18:00:00Z",
    )
    replay = record_world_intelligence_batch_mark_read(
        db_path,
        event_ids=["wi-1", "wi-2"],
        reason="清理已处理事件",
        request_id="wi-batch-mark-read-20260504-180000",
        actor="hermes",
        read_at="2026-05-04T18:00:00Z",
    )
    noop = record_world_intelligence_batch_mark_read(
        db_path,
        event_ids=["wi-1", "wi-missing"],
        reason="重复清理",
        request_id="wi-batch-mark-read-20260504-180500",
        actor="hermes",
        read_at="2026-05-04T18:05:00Z",
    )

    assert first["status"] == "ok"
    assert first["applied_count"] == 2
    assert first["noop_count"] == 0
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["receipt"] == first["receipt"]
    assert noop["status"] == "partial"
    assert noop["applied_count"] == 0
    assert noop["noop_count"] == 1
    assert noop["not_found_count"] == 1

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT event_id, read_state, attention_state, read_version
            FROM world_intel_events
            WHERE event_id IN ('wi-1', 'wi-2')
            ORDER BY event_id
            """
        ).fetchall()
        receipt_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM world_intel_batch_action_receipts
            """
        ).fetchone()[0]

    assert [(row[0], row[1], row[2], row[3]) for row in rows] == [
        ("wi-1", "read", "settled", 1),
        ("wi-2", "read", "settled", 1),
    ]
    assert receipt_count == 2


def test_record_world_intelligence_batch_mark_read_validates_limit_and_identity(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_unread_event(db_path, event_id="wi-1")

    too_many = record_world_intelligence_batch_mark_read(
        db_path,
        event_ids=["wi-1", "wi-2"],
        reason="清理",
        request_id="wi-batch-mark-read-20260504-181000",
        actor="hermes",
        max_event_ids=1,
    )
    missing_actor = record_world_intelligence_batch_mark_read(
        db_path,
        event_ids=["wi-1"],
        reason="清理",
        request_id="wi-batch-mark-read-20260504-181500",
        actor="",
    )

    assert too_many["status"] == "invalid_input"
    assert too_many["reason"] == "event_ids_limit_exceeded"
    assert too_many["receipt"] == {}
    assert missing_actor["status"] == "invalid_input"
    assert missing_actor["reason"] == "actor_required"

    with sqlite3.connect(db_path) as conn:
        read_version = conn.execute(
            "SELECT COALESCE(read_version, 0) FROM world_intel_events WHERE event_id = 'wi-1'"
        ).fetchone()[0]
        receipt_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_batch_action_receipts"
        ).fetchone()[0]

    assert read_version == 0
    assert receipt_count == 0
