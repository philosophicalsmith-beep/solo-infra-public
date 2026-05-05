from __future__ import annotations

from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_unified_search import search_world_intelligence_unified


def test_world_intelligence_unified_search_exposes_scoring_diagnostics_for_chinese_query(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category,
                source_count, importance_judgement, created_at,
                active_in_window, primary_geo
            )
            VALUES (?, 'run1', 'coffee-story', '2026-05-01', '2026-05-01',
                    ?, ?, ?, 'consumer', 1, 'medium', '2026-05-01T08:00:00+08:00', 1, 'domestic')
            """,
            ("wi-coffee-1", "咖啡消费趋势变化", "Coffee trend", "咖啡门店正在调整价格和供应链。"),
        )

    result = search_world_intelligence_unified(
        fact_db_path=db_path,
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "missing-kb.db")}},
        query="咖啡",
        limit=3,
    )

    assert result["status"] == "partial"
    assert result["events"][0]["event_id"] == "wi-coffee-1"
    assert result["events"][0]["search_mode"] == "sqlite_like_ranked"
    assert result["events"][0]["scoring_reason"] in {"manual_keyword_rank", "like_match_zero_rank"}
    assert result["events"][0]["relevance_label"] in {"normal", "low"}
    assert result["diagnostics"]["search_mode"] == "events_sqlite_like_plus_knowledge_fts"
    assert "score=0" in result["diagnostics"]["scoring_note"]
    assert "knowledge_base_not_initialized" in result["errors"]
