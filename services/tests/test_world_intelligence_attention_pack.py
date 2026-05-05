from __future__ import annotations

import json
import sqlite3

from services.app.world_intelligence_bundle import build_world_intelligence_attention_pack_from_db
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_attention_pack_from_db_exposes_contract_budget_and_items_without_brief_body(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)

    pack = build_world_intelligence_attention_pack_from_db(
        db_path,
        since_hours=24,
        now="2026-04-30T08:00:00Z",
        priority_limit=5,
        watch_limit=10,
        followup_limit=5,
        weak_signal_limit=5,
    )

    assert pack["status"] == "ok"
    assert pack["contract_name"] == "world_intelligence_attention_pack_v1"
    assert pack["attention_budget"] == {
        "priority_limit": 5,
        "watch_limit": 10,
        "followup_limit": 5,
        "weak_signal_limit": 5,
        "estimated_reading_minutes": pack["attention_budget"]["estimated_reading_minutes"],
        "policy_version": "world_intelligence_attention_policy_v1.0",
    }
    assert pack["priority_items"][0]["event_id"] == "wi-priority"
    assert pack["priority_items"][0]["why_this_matters"]["reason_code"] == "multi_source_authority"
    assert pack["priority_items"][0]["trust"]["level"] == "high"
    assert pack["watch_items"][0]["event_id"] == "wi-watch"
    assert pack["watch_items"][0]["why_this_matters"]["reason_code"] == "watch_low_signal"
    assert pack["followup_items"][0]["event_id"] == "wi-follow"
    assert pack["weak_signals"][0]["event_id"] == "wi-weak"
    assert pack["source_health"]["status"]
    assert "backlog_health" in pack
    assert pack["generated_at"] == "2026-04-30T08:00:00Z"

    encoded = json.dumps(pack, ensure_ascii=False)
    assert "daily_brief" not in encoded
    assert "brief_text" not in encoded
    assert "narrative" not in encoded


def test_attention_pack_limits_queues(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path, watch_count=12)

    pack = build_world_intelligence_attention_pack_from_db(
        db_path,
        since_hours=24,
        now="2026-04-30T08:00:00Z",
        priority_limit=1,
        watch_limit=3,
        followup_limit=1,
        weak_signal_limit=1,
    )

    assert len(pack["priority_items"]) == 1
    assert len(pack["watch_items"]) == 3
    assert len(pack["followup_items"]) == 1
    assert len(pack["weak_signals"]) == 1


def test_attention_pack_compact_detail_level_returns_small_items(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_attention_events(db_path)

    pack = build_world_intelligence_attention_pack_from_db(
        db_path,
        since_hours=24,
        now="2026-04-30T08:00:00Z",
        priority_limit=1,
        watch_limit=1,
        followup_limit=1,
        weak_signal_limit=1,
        detail_level="compact",
    )

    item = pack["priority_items"][0]
    assert pack["detail_level"] == "compact"
    assert item == {
        "event_id": "wi-priority",
        "title": "全球科技监管政策进入新阶段",
        "summary": "全球科技监管政策进入新阶段，已经形成可供阅读的中文摘要。",
        "main_category": "科技",
        "importance_judgement": "high",
        "frontdoor_state": "未读",
        "attention_tier": "priority",
    }
    assert "trust" not in item
    assert "source_basis" not in item
    assert "suggested_actions" not in item


def _seed_attention_events(db_path: str, *, watch_count: int = 1) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_runs (
                run_id, window_start, window_end, raw_item_count, event_count, review_count,
                source_health, status, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("run-1", "2026-04-29T08:00:00Z", "2026-04-30T08:00:00Z", 0, 4, 0, "healthy", "ok", "{}", "2026-04-30T08:00:00Z"),
        )
        _insert_event(conn, "wi-priority", "全球科技监管政策进入新阶段", "科技", "high", "unread", "fresh", 3, 1, "[3,3,1,1]")
        _insert_event(conn, "wi-follow", "中东停火谈判继续推进", "国际", "high", "read", "settled", 7, 2, "[3,5,2,2]")
        for idx in range(watch_count):
            _insert_event(
                conn,
                f"wi-watch-{idx}" if watch_count > 1 else "wi-watch",
                f"地区政策传闻等待更多来源确认{idx}",
                "政治",
                "low",
                "unread",
                "fresh",
                1,
                0,
                "[1,1,0,0]",
            )
        _insert_event(conn, "wi-weak", "CBA 总决赛进入抢七", "体育", "high", "unread", "fresh", 2, 0, "[3,2,0,1]")
        _insert_sources(conn, "wi-priority", ["Reuters", "Associated Press", "Tech News"])
        _insert_sources(conn, "wi-follow", ["Reuters", "BBC", "Associated Press", "Al Jazeera", "France24", "DW", "NYTimes"])
        for idx in range(watch_count):
            _insert_sources(conn, f"wi-watch-{idx}" if watch_count > 1 else "wi-watch", ["Local Blog"])
        _insert_sources(conn, "wi-weak", ["Sports Daily", "Arena News"])
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "upd-follow-1",
                "wi-follow",
                "story-wi-follow",
                "turning_update",
                "停火谈判出现新进展",
                "Talks update",
                "多方继续围绕停火方案展开谈判，后续仍需持续关注。",
                3,
                "[]",
                "2026-04-30T07:30:00Z",
                "continuing",
                "new_source_update",
                "high",
                "2026-04-30T07:30:00Z",
            ),
        )
        conn.commit()


def _insert_event(
    conn: sqlite3.Connection,
    event_id: str,
    title: str,
    category: str,
    importance: str,
    read_state: str,
    attention_state: str,
    source_count: int,
    authority_count: int,
    rank_tuple: str,
) -> None:
    conn.execute(
        """
        INSERT INTO world_intel_events (
            event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
            summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
            importance_judgement, continuity_state, why_included, classification_confidence,
            merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
            attention_state, first_seen_at, last_seen_at, last_material_update_at,
            material_update_reason, last_read_at, read_version, active_in_window,
            window_bucket_day, window_bucket_week, window_bucket_month, created_at, primary_geo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            "run-1",
            f"story-{event_id}",
            "2026-04-29T08:00:00Z",
            "2026-04-30T08:00:00Z",
            title,
            title,
            f"{title}，已经形成可供阅读的中文摘要。",
            category,
            "[\"topic\"]",
            source_count,
            authority_count,
            importance,
            "continuing" if event_id == "wi-follow" else "new",
            "frontdoor fixture",
            0.9,
            0.8,
            "[]",
            "high" if importance == "high" else "low",
            rank_tuple,
            read_state,
            attention_state,
            "2026-04-29T08:00:00Z",
            "2026-04-30T07:00:00Z",
            "2026-04-30T07:00:00Z",
            "new_event",
            "2026-04-30T06:00:00Z" if read_state == "read" else "",
            1 if read_state == "read" else 0,
            1,
            "2026-04-30",
            "2026-W18",
            "2026-04",
            "2026-04-30T07:00:00Z",
            "world",
        ),
    )


def _insert_sources(conn: sqlite3.Connection, event_id: str, publishers: list[str]) -> None:
    for idx, publisher in enumerate(publishers):
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                publisher,
                f"https://example.com/{event_id}/{idx}",
                "fixture",
                f"2026-04-30T0{idx % 8}:00:00Z",
                f"{publisher} reports {event_id}",
            ),
        )
