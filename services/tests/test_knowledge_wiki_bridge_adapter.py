from __future__ import annotations

import sqlite3

from knowledge_base.store import init_db
from services.app.knowledge_process import process_knowledge_items
from services.app.knowledge_wiki_bridge_adapter import bridge_intelligence_wiki_to_knowledge
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def _seed_world_intel(db_path: str) -> None:
    init_world_intelligence_tables(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end,
            title_cn, title_original, summary_cn,
            main_category, topic_tags_json,
            source_count, rough_authority_count,
            importance_judgement, continuity_state,
            why_included, classification_confidence, merge_confidence,
            source_mix_json, rank_bucket, rank_tuple_json,
            read_state, attention_state,
            first_seen_at, last_seen_at,
            last_material_update_at, material_update_reason,
            last_read_at, read_version,
            active_in_window, window_bucket_day,
            window_bucket_week, window_bucket_month,
            created_at, primary_geo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ev-1",
            "run-1",
            "story-1",
            "2026-04-14T00:00:00",
            "2026-04-15T00:00:00",
            "OpenAI 发布 Agent SDK",
            "OpenAI launches Agent SDK",
            "OpenAI 发布新的 Agent SDK，强调可控执行、工具编排和企业治理。",
            "科技",
            '["ai-agents","openai"]',
            2,
            2,
            "high",
            "new",
            "对 agent runtime 有长期影响",
            0.8,
            0.7,
            "[]",
            "high",
            "[]",
            "unread",
            "fresh",
            "2026-04-14T10:00:00",
            "2026-04-14T12:00:00",
            "",
            "",
            "",
            0,
            1,
            "2026-04-14",
            "2026-W16",
            "2026-04",
            "2026-04-14T10:00:00",
            "global",
        ),
    )
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end,
            title_cn, title_original, summary_cn,
            main_category, topic_tags_json,
            source_count, rough_authority_count,
            importance_judgement, continuity_state,
            why_included, classification_confidence, merge_confidence,
            source_mix_json, rank_bucket, rank_tuple_json,
            read_state, attention_state,
            first_seen_at, last_seen_at,
            last_material_update_at, material_update_reason,
            last_read_at, read_version,
            active_in_window, window_bucket_day,
            window_bucket_week, window_bucket_month,
            created_at, primary_geo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ev-2",
            "run-1",
            "story-2",
            "2026-04-14T00:00:00",
            "2026-04-15T00:00:00",
            "低优事件",
            "Low priority event",
            "这是一条应被桥接过滤掉的低优事件。",
            "科技",
            '["misc"]',
            1,
            1,
            "low",
            "new",
            "",
            0.5,
            0.4,
            "[]",
            "low",
            "[]",
            "unread",
            "fresh",
            "2026-04-14T10:00:00",
            "2026-04-14T12:00:00",
            "",
            "",
            "",
            0,
            1,
            "2026-04-14",
            "2026-W16",
            "2026-04",
            "2026-04-14T10:00:00",
            "global",
        ),
    )
    conn.execute(
        """
        INSERT INTO world_intel_event_sources (
            event_id, publisher, url, source_type, published_at, title_original
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        ("ev-1", "OpenAI", "https://example.test/openai", "rss", "2026-04-14T10:00:00", "OpenAI launches Agent SDK"),
    )
    conn.execute(
        """
        INSERT INTO world_intel_event_updates (
            update_id, event_id, story_key, update_kind, title_cn, title_original,
            summary_cn, source_count, sources_json, published_at, continuity_state,
            material_update_reason, importance_judgement, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "upd-1",
            "ev-1",
            "story-1",
            "incremental_update",
            "OpenAI 发布 Agent SDK",
            "OpenAI launches Agent SDK",
            "新增企业治理与工具执行细节。",
            1,
            '[{"publisher":"OpenAI","url":"https://example.test/openai"}]',
            "2026-04-14T11:00:00",
            "new",
            "new_material",
            "high",
            "2026-04-14T11:00:00",
        ),
    )
    conn.commit()
    conn.close()


def test_bridge_intelligence_wiki_to_knowledge_filters_low_priority(tmp_path):
    wi_db = str(tmp_path / "world-intelligence.fact.db")
    _seed_world_intel(wi_db)

    items, report = bridge_intelligence_wiki_to_knowledge(
        wi_db,
        period="weekly",
        year=2026,
        week=16,
    )

    assert report["status"] == "ok"
    assert report["items"] == 1
    assert report["skipped_low_importance"] == 1
    assert items[0]["source_type"] == "wiki_bridge"
    assert items[0]["provenance"]["bridge_source"] == "world_intelligence"
    assert "## Source URLs" in items[0]["content"]


def test_bridge_items_flow_into_knowledge_process(tmp_path):
    wi_db = str(tmp_path / "world-intelligence.fact.db")
    _seed_world_intel(wi_db)
    items, _ = bridge_intelligence_wiki_to_knowledge(
        wi_db,
        period="weekly",
        year=2026,
        week=16,
    )

    kb_conn = init_db(str(tmp_path / "knowledge.db"))
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)

    assert report["total_items"] == 1
    assert report["processed"] == 1
    assert report["objects_written"] >= 1
    inbox_row = kb_conn.execute(
        """
        SELECT source_type, ingest_status, extract_status, triage_status, write_status
        FROM knowledge_inbox
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert inbox_row is not None
    assert inbox_row["source_type"] == "wiki_bridge"
    assert inbox_row["ingest_status"] == "done"
    assert inbox_row["extract_status"] == "done"
    assert inbox_row["triage_status"] == "done"
    assert inbox_row["write_status"] == "done"
    rows = kb_conn.execute("SELECT COUNT(*) AS c FROM knowledge_objects").fetchone()
    assert rows["c"] >= 1
