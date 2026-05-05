from __future__ import annotations

import sqlite3

from services.app.world_intelligence_archive import export_world_intelligence_archive
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_export_world_intelligence_archive_groups_events_by_week_and_month(tmp_path):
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 2, 1, 'high', 'new', '', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', ?)
            """,
            (
                "wi-1",
                "run-1",
                "story-1",
                "2026-04-13T00:00:00Z",
                "2026-04-14T00:00:00Z",
                "OpenAI 发布新 Agent 协议",
                "OpenAI launches new agent tooling",
                "摘要",
                "科技",
                "2026-04-14T00:00:00Z",
            ),
        )
        conn.commit()

    payload = export_world_intelligence_archive(db_path, period_type="week", period_key="2026-W16")

    assert payload["period_type"] == "week"
    assert payload["period_key"] == "2026-W16"
    assert payload["top_events"]
    assert "summary_hook" in payload


def test_export_world_intelligence_archive_filters_to_requested_bucket(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, window_bucket_week, window_bucket_month, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 2, 1, 'high', 'new', '', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', ?, ?, ?)
            """,
            (
                "wi-keep",
                "run-1",
                "story-1",
                "2026-04-13T00:00:00Z",
                "2026-04-14T00:00:00Z",
                "本周事件",
                "This week event",
                "摘要",
                "科技",
                "2026-W16",
                "2026-04",
                "2026-04-14T00:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, window_bucket_week, window_bucket_month, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', 2, 1, 'high', 'new', '', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', ?, ?, ?)
            """,
            (
                "wi-drop",
                "run-2",
                "story-2",
                "2026-04-06T00:00:00Z",
                "2026-04-07T00:00:00Z",
                "上周事件",
                "Last week event",
                "摘要",
                "国际",
                "2026-W15",
                "2026-04",
                "2026-04-07T00:00:00Z",
            ),
        )
        conn.commit()

    payload = export_world_intelligence_archive(db_path, period_type="week", period_key="2026-W16")

    assert [item["event_id"] for item in payload["top_events"]] == ["wi-keep"]
