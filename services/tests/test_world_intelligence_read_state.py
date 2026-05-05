from __future__ import annotations

import sqlite3

from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_read_state import mark_event_read, mark_event_unread, project_frontdoor_state


def test_mark_event_read_moves_event_to_read_and_projected_state_changes(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 1, 0, 'medium', 'new', '', 0.9, 0.8, '[]', 'medium', '[2,1,0,2]', ?)
            """,
            (
                "wi-1",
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

    result = mark_event_read(db_path, event_id="wi-1", read_at="2026-04-14T08:00:00Z")

    assert result["status"] == "ok"
    projected = project_frontdoor_state({"read_state": "read", "attention_state": "settled"})
    assert projected == "已读"


def test_mark_event_read_clears_incremental_attention_state(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state, attention_state, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 1, 0, 'medium', 'new', '', 0.9, 0.8, '[]', 'medium', '[2,1,0,2]', 'read', 'updated', ?)
            """,
            (
                "wi-2",
                "run-1",
                "story-2",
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

    mark_event_read(db_path, event_id="wi-2", read_at="2026-04-14T09:00:00Z")

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT read_state, attention_state, last_read_at FROM world_intel_events WHERE event_id = ?",
            ("wi-2",),
        ).fetchone()

    assert row == ("read", "settled", "2026-04-14T09:00:00Z")


def test_mark_event_read_and_unread_return_not_found_for_missing_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    read_result = mark_event_read(
        db_path,
        event_id="wi-missing",
        read_at="2026-04-14T09:00:00Z",
    )
    unread_result = mark_event_unread(db_path, event_id="wi-missing")

    assert read_result == {
        "status": "not_found",
        "event_id": "wi-missing",
        "read_at": "2026-04-14T09:00:00Z",
    }
    assert unread_result == {"status": "not_found", "event_id": "wi-missing"}
