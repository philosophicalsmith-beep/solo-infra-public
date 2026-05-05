from __future__ import annotations

import json
import sqlite3
from typing import Any

from services.app.world_intelligence_build import (
    WorldIntelSoftDeadlineReached,
    _apply_merge_decision,
    _prepare_default_classification_map,
    _prepare_default_importance_map,
    build_candidate_items,
    execute_world_intelligence_build,
    execute_world_intelligence_processing_pass,
    mark_latest_world_intel_processing_run_status,
    build_world_intel_events,
    detect_continuity_state,
    load_world_intel_event_by_id,
    persist_world_intel_localization_tasks,
    persist_world_intel_review_samples,
    load_previous_world_intel_events,
    retrieve_merge_candidates,
    merge_candidate_items,
    rank_world_intel_event,
)
from services.app.world_intelligence_classify import classify_world_intel_event
from services.app.world_intelligence_inference import default_world_intelligence_merge_decision
from services.app.world_intelligence_ingest import init_world_intelligence_tables, record_world_intel_raw_items
from services.app.world_intelligence_models import normalize_title


def _insert_projection_event(
    db_path: str,
    *,
    event_id: str,
    story_key: str,
    title_cn: str,
    title_original: str,
    summary_cn: str,
    main_category: str,
    topic_tags_json: str,
    importance_judgement: str,
    continuity_state: str,
    why_included: str,
    read_state: str = "unread",
    attention_state: str = "fresh",
    first_seen_at: str = "2026-04-14T08:00:00Z",
    last_seen_at: str = "2026-04-14T08:00:00Z",
    last_material_update_at: str = "2026-04-14T08:00:00Z",
    material_update_reason: str = "new_event",
    last_read_at: str = "",
    read_version: int = 0,
    source_count: int = 2,
    rough_authority_count: int = 1,
    classification_confidence: float = 0.9,
    merge_confidence: float = 0.8,
    rank_bucket: str = "high",
    rank_tuple_json: str = "[3,2,1,2]",
    active_in_window: int = 1,
    window_start: str = "2026-04-14T08:00:00Z",
    window_end: str = "2026-04-15T08:00:00Z",
    created_at: str = "2026-04-15T08:00:00Z",
) -> None:
    from pathlib import Path

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
                attention_state, first_seen_at, last_seen_at, last_material_update_at,
                material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                "seed-run",
                story_key,
                window_start,
                window_end,
                title_cn,
                title_original,
                summary_cn,
                main_category,
                topic_tags_json,
                source_count,
                rough_authority_count,
                importance_judgement,
                continuity_state,
                why_included,
                classification_confidence,
                merge_confidence,
                "[\"legacy_feed\"]",
                rank_bucket,
                rank_tuple_json,
                read_state,
                attention_state,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                material_update_reason,
                last_read_at,
                read_version,
                active_in_window,
                "2026-04-15",
                "2026-W16",
                "2026-04",
                created_at,
            ),
        )
        conn.commit()


def _seed_thread_memory(
    db_path: str,
    *,
    event_id: str,
    canonical_story_key: str,
    title_cn: str,
    title_original: str,
    summary_cn: str,
    main_category: str,
    topic_tags_json: str,
    alias_story_keys: list[str] | None = None,
    alias_titles: list[str] | None = None,
    recent_titles: list[str] | None = None,
    first_seen_at: str = "2026-04-14T08:00:00Z",
    last_seen_at: str = "2026-04-14T08:00:00Z",
    last_material_update_at: str = "2026-04-14T08:00:00Z",
    continuity_state: str = "continuing",
    importance_judgement: str = "medium",
    active_in_window: int = 1,
    updated_at: str = "2026-04-14T08:00:00Z",
) -> None:
    alias_story_keys = list(alias_story_keys or [])
    alias_titles = list(alias_titles or [])
    recent_titles = list(recent_titles or [])
    recall_text = " | ".join(
        [
            value
            for value in [
                title_cn,
                title_original,
                summary_cn,
                *alias_titles[:4],
                *recent_titles[:4],
            ]
            if str(value or "").strip()
        ]
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_thread_memory (
                event_id, canonical_story_key, title_cn, title_original, summary_cn, normalized_title,
                main_category, topic_tags_json, alias_story_keys_json, alias_titles_json, recent_titles_json,
                recall_text, continuity_state, importance_judgement, first_seen_at, last_seen_at,
                last_material_update_at, active_in_window, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                canonical_story_key,
                title_cn,
                title_original,
                summary_cn,
                normalize_title(title_original or title_cn),
                main_category,
                topic_tags_json,
                json.dumps(alias_story_keys),
                json.dumps(alias_titles),
                json.dumps(recent_titles),
                recall_text,
                continuity_state,
                importance_judgement,
                first_seen_at,
                last_seen_at,
                last_material_update_at,
                active_in_window,
                updated_at,
            ),
        )
        for story_key in {canonical_story_key, *alias_story_keys}:
            if not story_key:
                continue
            conn.execute(
                """
                INSERT INTO world_intel_thread_aliases (
                    event_id, alias_kind, alias_value, normalized_value, first_seen_at, last_seen_at, hit_count
                ) VALUES (?, 'story_key', ?, ?, ?, ?, 1)
                """,
                (event_id, story_key, story_key, first_seen_at, last_seen_at),
            )
        for title in {title_cn, title_original, *alias_titles}:
            if not str(title or "").strip():
                continue
            conn.execute(
                """
                INSERT INTO world_intel_thread_aliases (
                    event_id, alias_kind, alias_value, normalized_value, first_seen_at, last_seen_at, hit_count
                ) VALUES (?, 'title', ?, ?, ?, ?, 1)
                """,
                (event_id, str(title), normalize_title(str(title)), first_seen_at, last_seen_at),
            )
        conn.commit()


def test_build_candidate_items_generates_lightweight_story_keys():
    candidates = build_candidate_items(
        [
            {
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "A new agent protocol is released.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "published_at": "2026-04-14T00:00:00Z",
            }
        ]
    )

    assert candidates[0]["story_key"]
    assert candidates[0]["normalized_title"] == "openai launches new agent tooling"


def test_build_candidate_items_keep_same_story_key_across_midnight_for_same_event():
    candidates = build_candidate_items(
        [
            {
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Release coverage.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "published_at": "2026-04-14T23:50:00Z",
            },
            {
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling with partner backing",
                "snippet_original": "Rollout coverage.",
                "url": "https://example.com/b",
                "publisher": "BBC",
                "published_at": "2026-04-15T00:10:00Z",
            },
        ]
    )

    assert candidates[0]["story_key"] == candidates[1]["story_key"]


def test_build_candidate_items_merge_cross_domain_legacy_feed_mentions_into_same_story_key():
    shared_export = [
        "1299227254", "20250415", "202504", "2025", "2025.2877", "USA", "UNITED STATES", "USA", "", "", "", "", "", "", "", "",
        "IRN", "IRAN", "IRN", "", "", "", "", "", "", "", "190", "190", "19", "1", "4.0", "10", "1", "10", "1.44927536231884", "1",
        "Strait of Hormuz", "IR", "IR", "", "26.57", "56.25", "IR", "1", "United States", "US", "US", "", "38", "-97", "US",
        "1", "Strait of Hormuz", "IR", "IR", "", "26.57", "56.25", "IR", "20260415004500", "",
    ]
    mention_reuters = [
        "1299227254", "20260415004500", "20260415004500", "1", "reuters.com",
        "https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/", "1", "1520", "1614", "1531", "1", "100", "1822", "1.44927536231884",
    ]
    mention_bbc = [
        "1299227254", "20260415004500", "20260415004500", "1", "bbc.com",
        "https://www.bbc.com/news/world-middle-east-12345678", "1", "1520", "1614", "1531", "1", "100", "1822", "1.44927536231884",
    ]

    candidates = build_candidate_items(
        [
            {
                "source_type": "legacy_feed",
                "title_original": "US warns shipping risk in Strait of Hormuz",
                "snippet_original": "Reuters reports maritime risk is rising.",
                "url": "https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/",
                "publisher": "reuters.com",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {"event_id": "1299227254", "export_row": shared_export, "mention_row": mention_reuters},
            },
            {
                "source_type": "legacy_feed",
                "title_original": "BBC tracks Strait of Hormuz shipping risk warning",
                "snippet_original": "BBC says military tensions are driving the alert.",
                "url": "https://www.bbc.com/news/world-middle-east-12345678",
                "publisher": "bbc.com",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {"event_id": "1299227254", "export_row": shared_export, "mention_row": mention_bbc},
            },
        ]
    )

    groups = merge_candidate_items(candidates)

    assert candidates[0]["story_key"] == candidates[1]["story_key"]
    assert len(groups) == 1
    assert groups[0]["source_count"] == 2


def test_build_candidate_items_keeps_distinct_legacy_feed_signatures_separate_even_when_titles_overlap():
    shared_keywords_title = "US warns shipping risk near key waterway"
    export_hormuz = [
        "1299227254", "20250415", "202504", "2025", "2025.2877", "USA", "UNITED STATES", "USA", "", "", "", "", "", "", "", "",
        "IRN", "IRAN", "IRN", "", "", "", "", "", "", "", "190", "190", "19", "1", "4.0", "10", "1", "10", "1.44927536231884", "1",
        "Strait of Hormuz", "IR", "IR", "", "26.57", "56.25", "IR", "1", "United States", "US", "US", "", "38", "-97", "US",
        "1", "Strait of Hormuz", "IR", "IR", "", "26.57", "56.25", "IR", "20260415004500", "",
    ]
    export_bab = [
        "1299227999", "20250415", "202504", "2025", "2025.2877", "USA", "UNITED STATES", "USA", "", "", "", "", "", "", "", "",
        "YEM", "YEMEN", "YEM", "", "", "", "", "", "", "", "190", "190", "19", "1", "4.0", "10", "1", "10", "1.44927536231884", "1",
        "Bab el-Mandeb", "YM", "YM", "", "12.58", "43.33", "YM", "1", "United States", "US", "US", "", "38", "-97", "US",
        "1", "Bab el-Mandeb", "YM", "YM", "", "12.58", "43.33", "YM", "20260415004500", "",
    ]

    candidates = build_candidate_items(
        [
            {
                "source_type": "legacy_feed",
                "title_original": shared_keywords_title,
                "snippet_original": "Hormuz warning.",
                "url": "https://www.reuters.com/world/hormuz-warning",
                "publisher": "reuters.com",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {"event_id": "1299227254", "export_row": export_hormuz, "mention_row": ["1299227254", "", "20260415004500", "", "reuters.com", "https://www.reuters.com/world/hormuz-warning"]},
            },
            {
                "source_type": "legacy_feed",
                "title_original": shared_keywords_title,
                "snippet_original": "Bab el-Mandeb warning.",
                "url": "https://www.apnews.com/world/bab-warning",
                "publisher": "apnews.com",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {"event_id": "1299227999", "export_row": export_bab, "mention_row": ["1299227999", "", "20260415004500", "", "apnews.com", "https://www.apnews.com/world/bab-warning"]},
            },
        ]
    )

    assert candidates[0]["story_key"] != candidates[1]["story_key"]


def test_merge_candidate_items_groups_clear_duplicates_without_full_semantic_clustering():
    groups = merge_candidate_items(
        [
            {
                "story_key": "example.com:agent|openai|tooling:2026-04-14",
                "title_original": "OpenAI launches new agent tooling",
                "publisher": "Reuters",
                "url": "https://example.com/a",
                "source_type": "legacy_feed",
                "published_at": "2026-04-14T00:00:00Z",
            },
            {
                "story_key": "example.com:agent|openai|tooling:2026-04-14",
                "title_original": "OpenAI launches new agent tooling",
                "publisher": "The Verge",
                "url": "https://example.com/b",
                "source_type": "legacy_feed",
                "published_at": "2026-04-14T00:10:00Z",
            },
        ]
    )

    assert len(groups) == 1
    assert groups[0]["source_count"] == 2
    assert groups[0]["merge_strategy"] == "story_key_exact"


def test_merge_candidate_items_splits_same_publisher_roundup_when_titles_diverge():
    groups = merge_candidate_items(
        [
            {
                "story_key": "周刊|刊提|提前|前读",
                "title_original": "【周刊提前读】“小升初”严禁重点班 广州深圳成效几何？",
                "publisher": "财新网 最新",
                "url": "https://database.caixin.com/2026-04-25/102437774.html",
                "source_type": "cn_wire",
                "published_at": "2026-04-25T08:00:00Z",
            },
            {
                "story_key": "周刊|刊提|提前|前读",
                "title_original": "【周刊提前读】评级虚高 中国评级业沉疴如何治理？",
                "publisher": "财新网 最新",
                "url": "https://database.caixin.com/2026-04-25/102437764.html",
                "source_type": "cn_wire",
                "published_at": "2026-04-25T08:02:00Z",
            },
            {
                "story_key": "周刊|刊提|提前|前读",
                "title_original": "【周刊提前读】新能源重型卡车跨过经济性拐点 技术路线仍存博弈",
                "publisher": "财新网 最新",
                "url": "https://database.caixin.com/2026-04-25/102437770.html",
                "source_type": "cn_wire",
                "published_at": "2026-04-25T08:03:00Z",
            },
        ]
    )

    assert len(groups) == 3
    assert {group["source_count"] for group in groups} == {1}
    assert all(group["merge_strategy"] == "story_key_title_split" for group in groups)


def test_merge_candidate_items_counts_same_domain_as_one_independent_source():
    groups = merge_candidate_items(
        [
            {
                "story_key": "federal|reserve|inflation|warning",
                "title_original": "Federal Reserve warns inflation pressure is returning",
                "publisher": "Reuters",
                "url": "https://www.reuters.com/markets/fed-inflation-warning",
                "source_type": "legacy_feed",
                "published_at": "2026-04-24T08:00:00Z",
            },
            {
                "story_key": "federal|reserve|inflation|warning",
                "title_original": "Federal Reserve warns inflation pressure is returning",
                "publisher": "Reuters",
                "url": "https://www.reuters.com/world/us/fed-inflation-warning",
                "source_type": "legacy_feed",
                "published_at": "2026-04-24T08:03:00Z",
            },
        ]
    )

    assert len(groups) == 1
    assert groups[0]["source_count"] == 1
    assert len(groups[0]["sources"]) == 2


def test_classify_world_intel_event_assigns_main_category_and_topic_tags():
    result = classify_world_intel_event(
        {
            "title_original": "OpenAI launches new agent tooling",
            "snippet_original": "A new agent protocol is released.",
        },
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.86,
            "title_cn": "OpenAI发布新智能体工具",
        },
    )

    assert result["main_category"] == "科技"
    assert result["topic_tags"] == ["AI", "平台"]
    assert result["classification_confidence"] == 0.86


def test_rank_world_intel_event_outputs_importance_and_detects_new_state():
    ranked = rank_world_intel_event(
        {
            "source_count": 4,
            "sources": [{"publisher": "Reuters"}, {"publisher": "BBC"}],
            "importance_judgement": "high",
            "continuity_state": "new",
        }
    )
    continuity = detect_continuity_state(current_event={"story_key": "openai-agent"}, previous_events=[])

    assert ranked["rough_authority_count"] == 2
    assert ranked["rank_bucket"] == "high"
    assert continuity["continuity_state"] == "new"


# --- 边界审计 #6: 权威来源 importance 保底 ---


def test_rank_world_intel_event_upgrades_low_to_medium_with_authority():
    """LLM 判定 low 但有权威来源时，代码应保底提升到 medium。"""
    ranked = rank_world_intel_event(
        {
            "source_count": 1,
            "sources": [{"publisher": "Reuters"}],
            "importance_judgement": "low",
        }
    )
    assert ranked["importance_judgement"] == "medium"
    assert ranked["rank_bucket"] == "medium"


def test_rank_world_intel_event_caps_single_source_critical_to_high():
    ranked = rank_world_intel_event(
        {
            "source_count": 1,
            "sources": [{"publisher": "Reuters", "url": "https://www.reuters.com/world/hormuz"}],
            "importance_judgement": "critical",
        }
    )

    assert ranked["importance_judgement"] == "high"
    assert ranked["rank_bucket"] == "high"
    assert "单来源" in ranked["importance_guardrail_reason"]


def test_rank_world_intel_event_caps_single_non_authority_critical_to_medium():
    ranked = rank_world_intel_event(
        {
            "source_count": 1,
            "sources": [{"publisher": "random-blog", "url": "https://example.com/rumor"}],
            "importance_judgement": "critical",
        }
    )

    assert ranked["importance_judgement"] == "medium"
    assert ranked["rank_bucket"] == "medium"
    assert "单来源" in ranked["importance_guardrail_reason"]


def test_apply_merge_decision_keeps_source_count_independent_after_incremental_update():
    existing_event = {
        "event_id": "wi-existing",
        "story_key": "iran|talks",
        "title_cn": "伊朗谈判主线",
        "title_original": "Iran talks",
        "summary_cn": "伊朗谈判持续推进。",
        "main_category": "国际",
        "topic_tags": ["伊朗"],
        "importance_judgement": "high",
        "why_included": "持续主线",
        "classification_confidence": 0.9,
        "merge_confidence": 0.9,
        "source_mix": ["cn_wire"],
        "source_count": 1,
        "rough_authority_count": 1,
        "continuity_state": "continuing",
        "read_state": "unread",
        "read_version": 0,
        "first_seen_at": "2026-04-25T08:00:00Z",
        "last_material_update_at": "2026-04-25T08:00:00Z",
        "sources": [
            {
                "publisher": "中国新闻网 国际",
                "url": "https://www.chinanews.com.cn/gj/2026/04-25/10610658.shtml",
                "source_type": "cn_wire",
                "published_at": "2026-04-25T08:00:00Z",
                "title_original": "特朗普派维特科夫赴巴基斯坦重启伊朗战争谈判",
            }
        ],
    }
    incoming_event = {
        **existing_event,
        "event_id": "wi-incoming",
        "story_key": "iran|talks|update",
        "title_original": "特朗普派库什纳赴巴基斯坦重启伊朗战争谈判",
        "source_count": 1,
        "sources": [
            {
                "publisher": "中国新闻网 国际",
                "url": "https://www.chinanews.com.cn/gj/2026/04-25/10610674.shtml",
                "source_type": "cn_wire",
                "published_at": "2026-04-25T08:05:00Z",
                "title_original": "特朗普派库什纳赴巴基斯坦重启伊朗战争谈判",
            }
        ],
        "window_start": "2026-04-25T08:00:00Z",
        "window_end": "2026-04-25T09:00:00Z",
    }

    merged, _ = _apply_merge_decision(
        incoming_event,
        existing_event=existing_event,
        decision={"decision": "incremental_update", "target_event_id": "wi-existing"},
        window_end="2026-04-25T09:00:00Z",
    )

    assert len(merged["sources"]) == 2
    assert merged["source_count"] == 1
    assert merged["rough_authority_count"] == 1


def test_rank_world_intel_event_keeps_low_without_authority():
    """无权威来源时，low 应保持不变。"""
    ranked = rank_world_intel_event(
        {
            "source_count": 1,
            "sources": [{"publisher": "random-blog.com"}],
            "importance_judgement": "low",
        }
    )
    assert ranked["importance_judgement"] == "low"


def test_build_world_intel_events_routes_low_confidence_to_review_queue():
    events, review_queue, _ = build_world_intel_events(
        [
            {
                "story_key": "example.com:agent|openai|tooling:2026-04-14",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "A new agent protocol is released.",
                "source_count": 1,
                "sources": [{"publisher": "Example", "url": "https://example.com/a"}],
            }
        ],
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "title_cn": "开放人工智能推出新智能体工具",
            "summary_cn": "新智能体协议正式发布，但分类仍需人工复核。",
            "classification_confidence": 0.4,
        },
        importance_fn=lambda item: {"importance_judgement": "medium", "why_included": "结构性技术变化"},
    )

    assert events == []
    assert review_queue[0]["reason"] == "classification_confidence_low"


def test_build_world_intel_events_preserves_classification_summary_when_importance_falls_back_to_rules():
    events, review_queue, _ = build_world_intel_events(
        [
            {
                "story_key": "example.com:war|next|where:2026-04",
                "title_original": "where could the next war erupt",
                "snippet_original": "actor1=KABUL | actor2=ISLAMABAD | event_code=1123",
                "source_count": 1,
                "sources": [{"publisher": "Example", "url": "https://example.com/a"}],
                "source_mix": ["legacy_feed"],
                "merge_confidence": 0.72,
                "published_at": "2026-04-14T09:00:00Z",
            }
        ],
        classify_fn=lambda item: {
            "main_category": "军事",
            "topic_tags": ["军事"],
            "classification_confidence": 0.9,
            "title_cn": "何处将爆发下一场战争",
            "summary_cn": "喀布尔与伊斯兰堡之间的紧张局势正在升高。",
        },
        window_start="2026-04-14T08:00:00Z",
        window_end="2026-04-15T08:00:00Z",
    )

    assert review_queue == []
    assert events[0]["title_cn"] == "何处将爆发下一场战争"
    assert events[0]["summary_cn"] == "喀布尔与伊斯兰堡之间的紧张局势正在升高。"


def test_build_world_intel_events_promotes_single_source_authority_macro_signal_to_medium():
    events, review_queue, _ = build_world_intel_events(
        [
            {
                "story_key": "reuters.com:fed|inflation|pressure|warns:2026-04",
                "title_original": "Federal Reserve warns of renewed inflation pressure",
                "snippet_original": "Reuters reports policymakers may delay rate cuts after fresh inflation data.",
                "source_count": 1,
                "sources": [{"publisher": "Reuters", "url": "https://example.com/reuters-fed"}],
                "source_mix": ["legacy_feed"],
                "merge_confidence": 0.72,
                "published_at": "2026-04-14T09:00:00Z",
            }
        ],
        classify_fn=lambda item: {
            "main_category": "经济",
            "topic_tags": ["市场"],
            "classification_confidence": 0.9,
            "title_cn": "美联储警告通胀压力再起",
            "summary_cn": "权威媒体披露美联储可能推迟降息。",
        },
        window_start="2026-04-14T08:00:00Z",
        window_end="2026-04-15T08:00:00Z",
        inference_event_budget=0,
    )

    assert review_queue == []
    assert events[0]["importance_judgement"] == "medium"
    assert "权威来源" in events[0]["why_included"]


def test_build_world_intel_events_treats_authority_domains_as_authoritative_sources():
    events, review_queue, _ = build_world_intel_events(
        [
            {
                "story_key": "fed|inflation|warning",
                "title_original": "Federal Reserve warns of renewed inflation pressure",
                "snippet_original": "reuters.com reports policymakers may delay rate cuts after fresh inflation data.",
                "source_count": 1,
                "sources": [{"publisher": "reuters.com", "url": "https://www.reuters.com/world/us/fed-warning"}],
                "source_mix": ["legacy_feed"],
                "merge_confidence": 0.72,
                "published_at": "2026-04-14T09:00:00Z",
            }
        ],
        classify_fn=lambda item: {
            "main_category": "经济",
            "topic_tags": ["市场"],
            "classification_confidence": 0.9,
            "title_cn": "美联储警告通胀压力再起",
            "summary_cn": "权威媒体披露美联储可能推迟降息。",
        },
        window_start="2026-04-14T08:00:00Z",
        window_end="2026-04-15T08:00:00Z",
        inference_event_budget=0,
    )

    assert review_queue == []
    assert events[0]["importance_judgement"] == "medium"
    assert events[0]["rough_authority_count"] == 1


def test_micro_batch_build_persists_read_state_and_material_update_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "a1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "title_cn": "开放人工智能推出新智能体工具",
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "结构性变化",
            "summary_cn": "新智能体协议进入产品化阶段。",
        },
    )

    event = bundle["top_events"][0]
    assert event["read_state"] == "unread"
    assert event["attention_state"] == "fresh"
    assert event["first_seen_at"]
    assert event["last_seen_at"]
    assert event["last_material_update_at"]
    assert event["window_bucket_week"] == "2026-W16"
    assert event["frontdoor_state"] == "未读"


def test_existing_read_event_becomes_incremental_when_material_update_occurs(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "a1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    first_bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "title_cn": "开放人工智能推出新智能体工具",
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "初始版本",
            "summary_cn": "该事件完成首轮正式版本发布。",
        },
    )
    event_id = first_bundle["top_events"][0]["event_id"]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET read_state = 'read', attention_state = 'settled', last_read_at = ? WHERE event_id = ?",
            ("2026-04-14T08:05:00Z", event_id),
        )
        conn.commit()

    record_world_intel_raw_items(
        db_path,
        run_id="raw-2",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "a2",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling with partner backing",
                "snippet_original": "Reuters confirms the protocol moved into wider rollout.",
                "url": "https://example.com/b",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T09:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "a3",
                "source_type": "legacy_feed",
                "title_original": "BBC tracks OpenAI agent protocol expansion",
                "snippet_original": "BBC frames the release as a platform-level shift.",
                "url": "https://example.com/c",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-14T09:05:00Z",
                "raw_payload": {},
            },
        ],
    )

    bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T10:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "title_cn": "开放人工智能推出新智能体工具",
            "classification_confidence": 0.91,
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "来源数增加且权威来源进入，说明事件发生实质升级",
            "summary_cn": "新智能体协议从发布进入更广泛扩散阶段。",
        },
    )

    event = bundle["top_events"][0]
    assert event["read_state"] == "read"
    assert event["attention_state"] == "updated"
    assert event["frontdoor_state"] == "增量"
    assert event["material_update_reason"]


def test_execute_world_intelligence_processing_pass_consumes_pending_story_queue(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-processor",
        source_name="legacy_feed",
        batch_id="20260415004500",
        items=[
            {
                "source_item_id": "proc-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "title_cn": "开放人工智能推出新智能体工具",
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "结构性变化",
            "summary_cn": "新智能体协议进入产品化阶段。",
        },
    )

    assert report["processed_story_count"] == 1

    with sqlite3.connect(db_path) as conn:
        raw_row = conn.execute(
            "SELECT process_state, processor_run_id FROM world_intel_raw_items WHERE source_item_id = 'proc-1'"
        ).fetchone()
        event_row = conn.execute(
            "SELECT title_cn, active_in_window FROM world_intel_events WHERE story_key <> ''"
        ).fetchone()

    assert raw_row[0] == "processed"
    assert raw_row[1]
    assert event_row[0] == "开放人工智能推出新智能体工具"
    assert event_row[1] == 1


def test_execute_world_intelligence_processing_pass_marks_bad_story_failed_but_continues(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-processor",
        source_name="legacy_feed",
        batch_id="20260415004500",
        items=[
            {
                "source_item_id": "proc-bad",
                "source_type": "legacy_feed",
                "title_original": "Broken story payload",
                "snippet_original": "This story will fail classification.",
                "url": "https://example.com/bad",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "proc-good",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/good",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {},
            },
        ],
    )

    def _classify(item):
        title = str(item.get("title_original") or "")
        if title == "Broken story payload":
            raise ValueError("bad_llm_payload")
        return {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "title_cn": "开放人工智能推出新智能体工具",
            "classification_confidence": 0.9,
        }

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=_classify,
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "结构性变化",
            "summary_cn": "新智能体协议进入产品化阶段。",
        },
    )

    assert report["claimed_story_count"] == 2
    assert report["processed_story_count"] == 1

    with sqlite3.connect(db_path) as conn:
        raw_states = conn.execute(
            """
            SELECT source_item_id, process_state, last_error
            FROM world_intel_raw_items
            ORDER BY source_item_id
            """
        ).fetchall()
        event_titles = conn.execute(
            "SELECT title_cn FROM world_intel_events ORDER BY created_at ASC"
        ).fetchall()

    assert raw_states == [
        ("proc-bad", "failed", "bad_llm_payload"),
        ("proc-good", "processed", ""),
    ]
    assert event_titles == [("开放人工智能推出新智能体工具",)]


def test_execute_world_intelligence_processing_pass_emits_running_checkpoint_before_final_ok(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-checkpoint",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "checkpoint-1",
                "source_type": "legacy_feed",
                "title_original": "Checkpoint story",
                "snippet_original": "Should emit running checkpoint before final summary.",
                "url": "https://example.com/checkpoint-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {},
            }
        ],
    )

    calls: list[dict[str, Any]] = []
    original_persist = __import__(
        "services.app.world_intelligence_build",
        fromlist=["persist_world_intel_processing_run"],
    ).persist_world_intel_processing_run

    def _capture_persist(*args, **kwargs):
        if args:
            kwargs = {
                "db_path": args[0],
                **kwargs,
            }
        calls.append(
            {
                "run_id": kwargs["run_id"],
                "status": kwargs.get("status"),
                "summary": dict(kwargs.get("summary") or {}),
            }
        )
        return original_persist(**kwargs)

    monkeypatch.setattr("services.app.world_intelligence_build.persist_world_intel_processing_run", _capture_persist)

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "title_cn": "检查点故事",
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "检查点观测",
            "summary_cn": "该处理轮应先留下 running 状态，再完成最终落库。",
        },
    )

    assert calls[0]["status"] == "running"
    assert calls[0]["summary"]["phase"] == "startup"
    assert calls[-1]["status"] == "ok"
    assert calls[-1]["summary"]["timings_ms"]["total"] >= 0

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT status, summary_json FROM world_intel_runs WHERE run_id = ?",
            (report["run_id"],),
        ).fetchone()

    assert row is not None
    assert row[0] == "ok"
    assert json.loads(row[1])["timings_ms"]["total"] >= 0


def test_mark_latest_world_intel_processing_run_status_marks_running_row_timeout(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    persist_payload = {
        "phase": "story_process",
        "current_story_key": "story-1",
        "timings_ms": {"claim_and_pack": 12},
    }

    from services.app.world_intelligence_build import persist_world_intel_processing_run

    persist_world_intel_processing_run(
        db_path,
        run_id="wi-process:2026-04-15T08:00:00Z",
        window_start="2026-04-14T08:00:00Z",
        window_end="2026-04-15T08:00:00Z",
        raw_item_count=10,
        event_count=0,
        review_count=0,
        source_health="healthy",
        status="running",
        summary=persist_payload,
    )

    payload = mark_latest_world_intel_processing_run_status(
        db_path,
        from_status="running",
        status="timeout",
        summary_updates={
            "phase": "timeout",
            "timeout_reason": "tick_timeout",
            "timeout_seconds": 420,
        },
        now="2026-04-15T08:07:00Z",
    )

    assert payload["run_id"] == "wi-process:2026-04-15T08:00:00Z"
    assert payload["status"] == "timeout"

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT status, summary_json FROM world_intel_runs WHERE run_id = ?",
            ("wi-process:2026-04-15T08:00:00Z",),
        ).fetchone()

    assert row is not None
    assert row[0] == "timeout"
    summary = json.loads(row[1] or "{}")
    assert summary["phase"] == "timeout"
    assert summary["timeout_reason"] == "tick_timeout"
    assert summary["timeout_seconds"] == 420


def test_execute_world_intelligence_processing_pass_releases_unstarted_claims_when_soft_deadline_hits(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-soft-deadline",
        source_name="legacy_feed",
        batch_id="20260415004500",
        items=[
            {
                "source_item_id": "soft-deadline-1",
                "source_type": "legacy_feed",
                "title_original": "Alpha story headline",
                "snippet_original": "Alpha story should be deferred before processing starts.",
                "url": "https://example.com/soft-deadline-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "soft-deadline-2",
                "source_type": "legacy_feed",
                "title_original": "Beta story headline",
                "snippet_original": "Beta story should also be requeued.",
                "url": "https://example.com/soft-deadline-2",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-15T01:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build._resolve_processing_soft_deadline_seconds",
        lambda: 1,
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build._soft_deadline_reached",
        lambda *args, **kwargs: True,
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.95,
            "title_cn": "不会执行到这里",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "不会执行到这里",
            "summary_cn": "不会执行到这里",
        },
    )

    assert report["status"] == "partial"
    assert report["soft_deadline_hit"] is True
    assert report["deferred_story_count"] == 2
    assert report["processed_story_count"] == 0

    with sqlite3.connect(db_path) as conn:
        raw_rows = conn.execute(
            """
            SELECT source_item_id, process_state, process_attempts, claimed_by, processor_run_id, last_error, last_error_kind
            FROM world_intel_raw_items
            ORDER BY source_item_id ASC
            """
        ).fetchall()
        run_row = conn.execute(
            "SELECT status, summary_json FROM world_intel_runs WHERE run_id = ?",
            (report["run_id"],),
        ).fetchone()

    assert raw_rows == [
        ("soft-deadline-1", "pending", 0, "", "", "soft_deadline_requeued", "processor_deadline"),
        ("soft-deadline-2", "pending", 0, "", "", "soft_deadline_requeued", "processor_deadline"),
    ]
    assert run_row is not None
    assert run_row[0] == "partial"
    summary = json.loads(run_row[1] or "{}")
    assert summary["soft_deadline_hit"] is True
    assert summary["deferred_story_count"] == 2
    assert summary["phase"] == "soft_deadline"


def test_execute_world_intelligence_processing_pass_releases_current_claim_when_story_step_hits_soft_deadline(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-soft-deadline-mid-story",
        source_name="legacy_feed",
        batch_id="20260415014500",
        items=[
            {
                "source_item_id": "soft-deadline-mid-1",
                "source_type": "legacy_feed",
                "title_original": "Gamma story headline",
                "snippet_original": "Gamma story should be released when build step hits soft deadline.",
                "url": "https://example.com/soft-deadline-mid-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "soft-deadline-mid-2",
                "source_type": "legacy_feed",
                "title_original": "Delta story headline",
                "snippet_original": "Delta story should also be released.",
                "url": "https://example.com/soft-deadline-mid-2",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-15T01:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    def _raise_soft_deadline(*args, **kwargs):
        raise WorldIntelSoftDeadlineReached("build_world_intel_events")

    monkeypatch.setattr(
        "services.app.world_intelligence_build.build_world_intel_events",
        _raise_soft_deadline,
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.95,
            "title_cn": "不会执行到这里",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "不会执行到这里",
            "summary_cn": "不会执行到这里",
        },
    )

    assert report["status"] == "partial"
    assert report["soft_deadline_hit"] is True
    assert report["deferred_story_count"] == 2
    assert report["processed_story_count"] == 0

    with sqlite3.connect(db_path) as conn:
        raw_rows = conn.execute(
            """
            SELECT source_item_id, process_state, process_attempts, claimed_by, processor_run_id, last_error, last_error_kind
            FROM world_intel_raw_items
            ORDER BY source_item_id ASC
            """
        ).fetchall()
        run_row = conn.execute(
            "SELECT status, summary_json FROM world_intel_runs WHERE run_id = ?",
            (report["run_id"],),
        ).fetchone()

    assert raw_rows == [
        ("soft-deadline-mid-1", "pending", 0, "", "", "soft_deadline_requeued", "processor_deadline"),
        ("soft-deadline-mid-2", "pending", 0, "", "", "soft_deadline_requeued", "processor_deadline"),
    ]
    assert run_row is not None
    assert run_row[0] == "partial"
    summary = json.loads(run_row[1] or "{}")
    assert summary["soft_deadline_hit"] is True
    assert summary["deferred_story_count"] == 2
    assert summary["phase"] == "soft_deadline"
    assert summary["soft_deadline_phase"] == "build_world_intel_events"


def test_execute_world_intelligence_processing_pass_marks_freshrss_items_read_after_successful_consumption(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-freshrss-success",
        source_name="cn_wire",
        batch_id="20260418000000",
        items=[
            {
                "source_item_id": "freshrss-ok-1",
                "source_type": "cn_wire",
                "title_original": "US sanctions target shipping intermediaries",
                "snippet_original": "Treasury expands maritime sanctions list.",
                "url": "https://example.com/freshrss-ok-1",
                "publisher": "BBC",
                "language": "zh",
                "published_at": "2026-04-18T00:00:00Z",
                "raw_payload": {"freshrss_id": "feed/1/item/abc"},
            }
        ],
    )
    captured: list[tuple[str, str, str]] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token-1",
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: captured.append((base_url, token, article_id)),
    )

    monkeypatch.setenv("FRESHRSS_BASE_URL", "https://fresh.example.com")
    monkeypatch.setenv("FRESHRSS_USER", "tester")
    monkeypatch.setenv("FRESHRSS_PASSWORD", "secret")

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["制裁"],
            "classification_confidence": 0.9,
            "title_cn": "美国扩大航运制裁名单",
            "summary_cn": "新的制裁措施涉及航运中介。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "形成可追踪事件",
            "summary_cn": "系统已将来源归并为事件。",
        },
    )

    assert report["processed_story_count"] == 1
    assert captured == [("https://fresh.example.com", "token-1", "feed/1/item/abc")]

    with sqlite3.connect(db_path) as conn:
        audit_row = conn.execute(
            """
            SELECT source_item_id, freshrss_article_id, mark_status, event_id, processor_run_id, last_error
            FROM world_intel_freshrss_consumption
            """
        ).fetchone()

    assert audit_row is not None
    assert audit_row[0] == "freshrss-ok-1"
    assert audit_row[1] == "feed/1/item/abc"
    assert audit_row[2] == "marked"
    assert audit_row[3]
    assert audit_row[4].startswith("wi-process:")
    assert audit_row[5] == ""


def test_execute_world_intelligence_processing_pass_does_not_mark_freshrss_read_for_review_only_story(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-freshrss-review",
        source_name="cn_wire",
        batch_id="20260418001000",
        items=[
            {
                "source_item_id": "freshrss-review-1",
                "source_type": "cn_wire",
                "title_original": "Ambiguous policy rumor circulates",
                "snippet_original": "Signal too weak for event promotion.",
                "url": "https://example.com/freshrss-review-1",
                "publisher": "BBC",
                "language": "zh",
                "published_at": "2026-04-18T00:10:00Z",
                "raw_payload": {"freshrss_id": "feed/1/item/review"},
            }
        ],
    )
    captured: list[str] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token-2",
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: captured.append(article_id),
    )

    monkeypatch.setenv("FRESHRSS_BASE_URL", "https://fresh.example.com")
    monkeypatch.setenv("FRESHRSS_USER", "tester")
    monkeypatch.setenv("FRESHRSS_PASSWORD", "secret")

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["传闻"],
            "classification_confidence": 0.2,
            "title_cn": "模糊政策传闻",
            "summary_cn": "置信度不足，进入人工复核。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "low",
            "why_included": "仅用于复核测试",
            "summary_cn": "不会形成正式事件。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["review_count"] == 1
    assert captured == []

    with sqlite3.connect(db_path) as conn:
        audit_rows = conn.execute(
            "SELECT COUNT(*) FROM world_intel_freshrss_consumption"
        ).fetchone()

    assert audit_rows == (0,)


def test_execute_world_intelligence_processing_pass_keeps_successful_story_processed_when_freshrss_readback_fails(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-freshrss-fail",
        source_name="cn_wire",
        batch_id="20260418002000",
        items=[
            {
                "source_item_id": "freshrss-fail-1",
                "source_type": "cn_wire",
                "title_original": "European port checks tighten after alert",
                "snippet_original": "Authorities step up inspections.",
                "url": "https://example.com/freshrss-fail-1",
                "publisher": "BBC",
                "language": "zh",
                "published_at": "2026-04-18T00:20:00Z",
                "raw_payload": {"freshrss_id": "feed/1/item/fail"},
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token-3",
    )

    def _raise_mark_failure(base_url, token, article_id):
        raise RuntimeError("marker_down")

    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.mark_article_as_read",
        _raise_mark_failure,
    )

    monkeypatch.setenv("FRESHRSS_BASE_URL", "https://fresh.example.com")
    monkeypatch.setenv("FRESHRSS_USER", "tester")
    monkeypatch.setenv("FRESHRSS_PASSWORD", "secret")

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["港口"],
            "classification_confidence": 0.9,
            "title_cn": "欧洲港口提高检查强度",
            "summary_cn": "系统已完成事件消费。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "形成可追踪事件",
            "summary_cn": "读回写失败不应回滚主链。",
        },
    )

    assert report["processed_story_count"] == 1

    with sqlite3.connect(db_path) as conn:
        raw_state = conn.execute(
            """
            SELECT process_state
            FROM world_intel_raw_items
            WHERE source_item_id = 'freshrss-fail-1'
            """
        ).fetchone()
        audit_row = conn.execute(
            """
            SELECT mark_status, last_error
            FROM world_intel_freshrss_consumption
            WHERE source_item_id = 'freshrss-fail-1'
            """
        ).fetchone()

    assert raw_state == ("processed",)
    assert audit_row == ("failed", "marker_down")


def test_execute_world_intelligence_processing_pass_accepts_legacy_claimed_story_keys_after_story_key_upgrade(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_raw_items (
                source_name, source_item_id, run_id, batch_id, source_type, url, domain, story_key,
                title_original, snippet_original, publisher, language, published_at, fetched_at,
                process_state, process_attempts, claimed_at, claimed_by, processed_at, processor_run_id,
                last_error, raw_payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy_feed",
                "legacy-1",
                "raw-legacy",
                "20260416000000",
                "legacy_feed",
                "https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/",
                "reuters.com",
                "legacy-domain-key",
                "US warns shipping risk in Strait of Hormuz",
                "Reuters reports maritime risk is rising.",
                "reuters.com",
                "English",
                "2026-04-16T00:00:00Z",
                "2026-04-16T00:01:00Z",
                "pending",
                0,
                "",
                "",
                "",
                "",
                "",
                "{\"event_id\":\"1299227254\",\"export_row\":[\"1299227254\",\"20250415\",\"202504\",\"2025\",\"2025.2877\",\"USA\",\"UNITED STATES\",\"USA\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"IRN\",\"IRAN\",\"IRN\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"190\",\"190\",\"19\",\"1\",\"4.0\",\"10\",\"1\",\"10\",\"1.44927536231884\",\"1\",\"Strait of Hormuz\",\"IR\",\"IR\",\"\",\"26.57\",\"56.25\",\"IR\",\"1\",\"United States\",\"US\",\"US\",\"\",\"38\",\"-97\",\"US\",\"1\",\"Strait of Hormuz\",\"IR\",\"IR\",\"\",\"26.57\",\"56.25\",\"IR\",\"20260415004500\",\"\"],\"mention_row\":[\"1299227254\",\"20260415004500\",\"20260416000000\",\"1\",\"reuters.com\",\"https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/\"]}",
            ),
        )
        conn.commit()

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-16T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.9,
            "title_cn": "霍尔木兹海峡航运风险升高",
            "summary_cn": "美国与伊朗相关航运风险正在升高。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "旧格式 story_key 仍应被处理",
            "summary_cn": "旧格式原始项完成向新线程键的兼容处理。",
        },
    )

    assert report["processed_story_count"] == 1
    with sqlite3.connect(db_path) as conn:
        raw_state = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE source_item_id = 'legacy-1'"
        ).fetchone()
        event_row = conn.execute(
            "SELECT story_key, title_cn FROM world_intel_events ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    assert raw_state == ("processed",)
    assert event_row is not None
    assert event_row[0] != "legacy-domain-key"
    assert event_row[1] == "霍尔木兹海峡航运风险升高"


def test_execute_world_intelligence_processing_pass_splits_legacy_claim_into_multiple_new_groups(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        rows = [
            (
                "legacy-a",
                "US warns shipping risk in Strait of Hormuz",
                "https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/",
                "{\"event_id\":\"1299227254\",\"export_row\":[\"1299227254\",\"20250415\",\"202504\",\"2025\",\"2025.2877\",\"USA\",\"UNITED STATES\",\"USA\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"IRN\",\"IRAN\",\"IRN\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"190\",\"190\",\"19\",\"1\",\"4.0\",\"10\",\"1\",\"10\",\"1.44927536231884\",\"1\",\"Strait of Hormuz\",\"IR\",\"IR\",\"\",\"26.57\",\"56.25\",\"IR\",\"1\",\"United States\",\"US\",\"US\",\"\",\"38\",\"-97\",\"US\",\"1\",\"Strait of Hormuz\",\"IR\",\"IR\",\"\",\"26.57\",\"56.25\",\"IR\",\"20260415004500\",\"\"],\"mention_row\":[\"1299227254\",\"20260415004500\",\"20260416000000\",\"1\",\"reuters.com\",\"https://www.reuters.com/world/middle-east/us-warns-shipping-risk-hormuz-2026-04-15/\"]}",
            ),
            (
                "legacy-b",
                "US warns shipping risk near Bab el-Mandeb",
                "https://apnews.com/article/us-warns-bab-el-mandeb-risk",
                "{\"event_id\":\"1299227999\",\"export_row\":[\"1299227999\",\"20250415\",\"202504\",\"2025\",\"2025.2877\",\"USA\",\"UNITED STATES\",\"USA\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"YEM\",\"YEMEN\",\"YEM\",\"\",\"\",\"\",\"\",\"\",\"\",\"\",\"190\",\"190\",\"19\",\"1\",\"4.0\",\"10\",\"1\",\"10\",\"1.44927536231884\",\"1\",\"Bab el-Mandeb\",\"YM\",\"YM\",\"\",\"12.58\",\"43.33\",\"YM\",\"1\",\"United States\",\"US\",\"US\",\"\",\"38\",\"-97\",\"US\",\"1\",\"Bab el-Mandeb\",\"YM\",\"YM\",\"\",\"12.58\",\"43.33\",\"YM\",\"20260415004500\",\"\"],\"mention_row\":[\"1299227999\",\"20260415004500\",\"20260416000500\",\"1\",\"apnews.com\",\"https://apnews.com/article/us-warns-bab-el-mandeb-risk\"]}",
            ),
        ]
        for source_item_id, title, url, raw_payload_json in rows:
            conn.execute(
                """
                INSERT INTO world_intel_raw_items (
                    source_name, source_item_id, run_id, batch_id, source_type, url, domain, story_key,
                    title_original, snippet_original, publisher, language, published_at, fetched_at,
                    process_state, process_attempts, claimed_at, claimed_by, processed_at, processor_run_id,
                    last_error, raw_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "legacy_feed",
                    source_item_id,
                    "raw-legacy-split",
                    "20260416000000",
                    "legacy_feed",
                    url,
                    "legacy.example",
                    "legacy-shared-domain-key",
                    title,
                    "legacy split payload",
                    "legacy.example",
                    "English",
                    "2026-04-16T00:00:00Z",
                    "2026-04-16T00:01:00Z",
                    "pending",
                    0,
                    "",
                    "",
                    "",
                    "",
                    "",
                    raw_payload_json,
                ),
            )
        conn.commit()

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-16T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["航运"],
            "classification_confidence": 0.9,
            "title_cn": "国际航运风险更新",
            "summary_cn": "旧 claim 在新键下被拆成多个事件。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "legacy claim 应拆分处理",
            "summary_cn": "旧 claim 下拆分出的多个新组都应被消费。",
        },
        merge_decision_fn=lambda group, candidates: {"decision": "new_thread"},
    )

    assert report["processed_story_count"] == 2
    with sqlite3.connect(db_path) as conn:
        raw_states = conn.execute(
            "SELECT source_item_id, process_state FROM world_intel_raw_items ORDER BY source_item_id ASC"
        ).fetchall()
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]

    assert raw_states == [("legacy-a", "processed"), ("legacy-b", "processed")]
    assert event_count == 2


def test_execute_world_intelligence_processing_pass_batches_default_cloud_inference(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-batch-cloud",
        source_name="legacy_feed",
        batch_id="20260415004500",
        items=[
            {
                "source_item_id": "batch-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/batch-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "batch-2",
                "source_type": "legacy_feed",
                "title_original": "Missile defense drill widens in region",
                "snippet_original": "Security officials watch the escalation.",
                "url": "https://example.com/batch-2",
                "publisher": "AP",
                "language": "English",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "batch-3",
                "source_type": "legacy_feed",
                "title_original": "Markets await inflation data",
                "snippet_original": "Investors reprice rate expectations.",
                "url": "https://example.com/batch-3",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-15T00:10:00Z",
                "raw_payload": {},
            },
        ],
    )

    calls = {"classification": 0, "importance": 0}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: calls.__setitem__("classification", calls["classification"] + 1) or [
            {
                "main_category": "科技" if "OpenAI" in str(item["event"].get("title_original") or "") else (
                    "军事冲突" if "Missile" in str(item["event"].get("title_original") or "") else "经济"
                ),
                "topic_tags": ["AI"] if "OpenAI" in str(item["event"].get("title_original") or "") else (
                    ["防务"] if "Missile" in str(item["event"].get("title_original") or "") else ["通胀"]
                ),
                "classification_confidence": 0.92,
                "classification_source": "cloud_model",
                "title_cn": "开放人工智能发布新智能体工具" if "OpenAI" in str(item["event"].get("title_original") or "") else (
                    "地区导弹防御演习扩大" if "Missile" in str(item["event"].get("title_original") or "") else "市场等待通胀数据"
                ),
                "summary_cn": "这是一条批量分类生成的中文摘要。",
            }
            for item in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: calls.__setitem__("importance", calls["importance"] + 1) or [
                {
                    "importance_judgement": "high",
                    "importance_source": "cloud_model",
                    "why_included": "批量重要性裁决",
                    "summary_cn": "这是一条批量重要性生成的中文摘要。",
                }
                for _ in items
            ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
    )

    assert report["processed_story_count"] == 3
    assert report["llm_story_budget"] >= 3
    assert report["llm_classification_attempted_count"] == 3
    assert report["llm_classification_succeeded_count"] == 3
    assert report["llm_classification_failed_count"] == 0
    assert report["llm_importance_attempted_count"] == 3
    assert report["llm_importance_succeeded_count"] == 3
    assert report["llm_importance_failed_count"] == 0
    assert report["llm_health_state"] == "healthy"
    assert report["warnings"] == []
    assert calls == {"classification": 1, "importance": 1}

    with sqlite3.connect(db_path) as conn:
        titles = conn.execute(
            "SELECT title_cn FROM world_intel_events ORDER BY title_cn ASC"
        ).fetchall()
        run_summary = conn.execute(
            "SELECT summary_json FROM world_intel_runs WHERE run_id = ?",
            (report["run_id"],),
        ).fetchone()

    assert titles == [
        ("地区导弹防御演习扩大",),
        ("市场等待通胀数据",),
        ("开放人工智能发布新智能体工具",),
    ]
    assert run_summary is not None
    assert "\"llm_classification_succeeded_count\": 3" in run_summary[0]


def test_execute_world_intelligence_processing_pass_reports_degraded_llm_health(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-batch-degraded",
        source_name="legacy_feed",
        batch_id="20260415004500",
        items=[
            {
                "source_item_id": "degraded-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/degraded-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "degraded-2",
                "source_type": "legacy_feed",
                "title_original": "Missile defense drill widens in region",
                "snippet_original": "Security officials watch the escalation.",
                "url": "https://example.com/degraded-2",
                "publisher": "AP",
                "language": "English",
                "published_at": "2026-04-15T00:05:00Z",
                "raw_payload": {},
            },
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.92,
                "classification_source": "cloud_model",
                "title_cn": "开放人工智能发布新智能体工具",
                "summary_cn": "这是一条批量分类生成的中文摘要。",
            },
            {
                "main_category": "军事冲突",
                "topic_tags": ["防务"],
                "classification_confidence": 0.92,
                "classification_source": "rules",
                "title_cn": "地区导弹防御演习扩大",
                "summary_cn": "这是一条规则降级生成的中文摘要。",
            },
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: [
                {
                    "importance_judgement": "high",
                    "importance_source": "cloud_model",
                    "why_included": "批量重要性裁决",
                    "summary_cn": "这是一条批量重要性生成的中文摘要。",
                },
                {
                    "importance_judgement": "medium",
                    "importance_source": "rules",
                    "why_included": "规则保底重要性",
                    "summary_cn": "这是一条规则保底重要性中文摘要。",
                },
            ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
    )

    assert report["llm_classification_attempted_count"] == 2
    assert report["llm_classification_succeeded_count"] == 1
    assert report["llm_classification_failed_count"] == 1
    assert report["llm_importance_attempted_count"] == 2
    assert report["llm_importance_succeeded_count"] == 1
    assert report["llm_importance_failed_count"] == 1
    assert report["llm_health_state"] == "degraded"
    assert report["warnings"] == [
        "classification_llm_partial_failures",
        "importance_llm_partial_failures",
    ]


def test_execute_world_intelligence_processing_pass_requeues_story_when_classification_falls_back_to_rules(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-batch-fallback-only",
        source_name="legacy_feed",
        batch_id="20260415005500",
        items=[
            {
                "source_item_id": "fallback-1",
                "source_type": "legacy_feed",
                "title_original": "Reuters says OpenAI tooling enters wider rollout",
                "snippet_original": "The deployment moves into a broader production phase.",
                "url": "https://example.com/fallback-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:10:00Z",
                "raw_payload": {},
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.45,
                "classification_source": "rules",
                "title_cn": "开放人工智能工具进入更广部署",
                "summary_cn": "这是一条规则保底分类生成的中文摘要。",
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        review_reasons = conn.execute(
            "SELECT reason FROM world_intel_review_samples WHERE run_id = ? ORDER BY created_at ASC",
            (report["run_id"],),
        ).fetchall()
        raw_states = conn.execute(
            "SELECT process_state, last_error FROM world_intel_raw_items ORDER BY source_item_id ASC",
        ).fetchall()

    assert report["frontdoor_event_count"] == 0
    assert report["review_count"] == 0
    assert report["llm_classification_failed_count"] == 1
    assert report["llm_health_state"] == "blocked"
    assert report["warnings"] == ["classification_llm_failed_all"]
    assert event_count == 0
    assert review_reasons == []
    assert raw_states == [("failed", "classification_not_ready")]


def test_prepare_default_inference_maps_keep_duplicate_story_keys_distinct(monkeypatch):
    story_contexts = [
        {
            "story_key": "dup-story",
            "group": {
                "story_key": "dup-story",
                "title_original": "US warns Iranian ports face blockade pressure",
                "snippet_original": "The standoff in the Gulf is nearing a new phase.",
                "source_count": 3,
                "sources": [{"publisher": "Reuters", "url": "https://example.com/a"}],
            },
        },
        {
            "story_key": "dup-story",
            "group": {
                "story_key": "dup-story",
                "title_original": "US says Iranian blockade is tightening",
                "snippet_original": "A second wire adds more detail to the same story family.",
                "source_count": 3,
                "sources": [{"publisher": "BBC", "url": "https://example.com/b"}],
            },
        },
    ]

    seen = {"classification_item_ids": [], "importance_item_ids": []}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: seen["classification_item_ids"].extend(str(item["item_id"]) for item in items) or [
            {
                "main_category": "军事",
                "topic_tags": ["中东"],
                "classification_confidence": 0.92,
                "classification_source": "cloud_model",
                "title_cn": f"分类结果 {index}",
                "summary_cn": "这是一条批量分类生成的中文摘要。",
            }
            for index, _ in enumerate(items, start=1)
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: seen["importance_item_ids"].extend(str(item["item_id"]) for item in items) or [
                {
                    "importance_judgement": "high",
                    "importance_source": "cloud_model",
                    "why_included": f"批量重要性裁决 {index}",
                    "summary_cn": "这是一条批量重要性生成的中文摘要。",
                }
                for index, _ in enumerate(items, start=1)
            ],
    )

    classifications, classification_stats = _prepare_default_classification_map(
        story_contexts=story_contexts,
        classification_story_budget=16,
    )
    importance, importance_stats = _prepare_default_importance_map(
        story_contexts=story_contexts,
        classifications_by_story=classifications,
        importance_story_budget=16,
    )

    assert len(set(seen["classification_item_ids"])) == 2
    assert len(set(seen["importance_item_ids"])) == 2
    assert classification_stats == {"attempted_count": 2, "succeeded_count": 2, "failed_count": 0}
    assert importance_stats == {"attempted_count": 2, "succeeded_count": 2, "failed_count": 0}
    assert classifications["dup-story"]["classification_source"] == "cloud_model"
    assert importance["dup-story"]["importance_source"] == "cloud_model"


def test_prepare_default_importance_map_skips_single_source_low_signal_items_from_cloud_budget(monkeypatch):
    calls = {"importance_batches": 0}
    story_contexts = [
        {
            "story_key": "single-source-low",
            "group": {
                "story_key": "single-source-low",
                "title_original": "local festival opens downtown",
                "snippet_original": "Crowds gather for the opening ceremony.",
                "source_count": 1,
                "sources": [{"publisher": "Metro News", "url": "https://example.com/local"}],
            },
        }
    ]

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: calls.__setitem__("importance_batches", calls["importance_batches"] + 1) or [],
    )

    importance, importance_stats = _prepare_default_importance_map(
        story_contexts=story_contexts,
        classifications_by_story={
            "single-source-low": {
                "main_category": "社会",
                "classification_confidence": 0.95,
                "classification_source": "cloud_model",
            }
        },
        importance_story_budget=16,
    )

    assert calls == {"importance_batches": 0}
    assert importance_stats == {"attempted_count": 0, "succeeded_count": 0, "failed_count": 0}
    assert importance["single-source-low"]["importance_judgement"] == "low"


def test_processing_pass_attaches_new_group_to_recent_matching_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-1",
        story_key="reuters.com:agent|openai|rollout",
        title_cn="开放人工智能智能体部署主线",
        title_original="OpenAI agent rollout",
        summary_cn="开放人工智能智能体部署已经进入产品化阶段。",
        main_category="科技",
        topic_tags_json="[\"AI\", \"平台\"]",
        importance_judgement="high",
        continuity_state="continuing",
        why_included="持续主线",
        first_seen_at="2026-04-10T08:00:00Z",
        last_seen_at="2026-04-14T08:00:00Z",
        last_material_update_at="2026-04-14T08:00:00Z",
        created_at="2026-04-14T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-recent-attach",
        source_name="legacy_feed",
        batch_id="20260415080000",
        items=[
            {
                "source_item_id": "recent-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI widens agent rollout",
                "snippet_original": "The product rollout reaches more partners.",
                "url": "https://example.com/recent-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:05:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.92,
            "title_cn": "开放人工智能扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "新阶段扩张",
            "summary_cn": "该部署已经扩展到更多合作伙伴。",
        },
        merge_decision_fn=lambda group, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi-1",
        },
    )

    assert report["processed_story_count"] == 1
    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            "SELECT event_id, attention_state, material_update_reason FROM world_intel_events WHERE event_id = ?",
            ("wi-1",),
        ).fetchone()
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-1",),
        ).fetchone()

    assert event_row == ("wi-1", "fresh", "incremental_update")
    assert update_row == ("wi-1", "incremental_update")


def test_processing_pass_queues_governance_for_cross_source_alignment_without_exact_story_key(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-chip",
        story_key="legacy_feed:chipmakers|subsidy|2026-04-16",
        title_cn="中国芯片补贴主线",
        title_original="China subsidy program expands for chipmakers",
        summary_cn="这是一条持续发酵的产业政策主线。",
        main_category="科技",
        topic_tags_json="[\"芯片\", \"产业\"]",
        importance_judgement="medium",
        continuity_state="continuing",
        why_included="产业政策持续发酵",
        first_seen_at="2026-04-15T08:00:00Z",
        last_seen_at="2026-04-16T08:00:00Z",
        last_material_update_at="2026-04-16T08:00:00Z",
        created_at="2026-04-16T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-cross-source",
        source_name="cn_wire",
        batch_id="cn-wire:20260416110000",
        items=[
            {
                "source_item_id": "cn-wire-1",
                "source_type": "cn_wire",
                "title_original": "Shenzhen subsidy plan targets more fabs",
                "snippet_original": "地方政策继续扩大对芯片制造环节的扶持。",
                "url": "https://wire.example.cn/subsidy-fabs",
                "publisher": "财联快讯",
                "language": "zh",
                "published_at": "2026-04-16T11:00:00Z",
                "raw_payload": {
                    "cluster_hints": ["芯片", "补贴", "深圳"],
                },
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-16T11:05:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["芯片", "产业"],
            "classification_confidence": 0.93,
            "title_cn": "深圳扩大芯片产业补贴",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "产业政策继续扩散",
            "summary_cn": "深圳继续扩大芯片产业补贴。",
        },
    )

    assert report["processed_story_count"] == 1
    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        merged_row = conn.execute(
            "SELECT event_id, source_count, material_update_reason FROM world_intel_events WHERE event_id = ?",
            ("wi-chip",),
        ).fetchone()
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-chip",),
        ).fetchone()
        governance_row = conn.execute(
            """
            SELECT job_type, event_id, payload_json
            FROM world_intel_governance_jobs
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert event_count == 2
    assert merged_row is not None
    assert merged_row[0] == "wi-chip"
    assert update_row is None
    assert governance_row is not None
    assert governance_row[0] == "event_governance"
    assert governance_row[1] != "wi-chip"
    assert '"reason": "ambiguous_merge"' in str(governance_row[2] or "")


def test_retrieve_merge_candidates_skips_same_projection_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-chip",
        story_key="cluster:chip|subsidy|2026-04-16",
        title_cn="中国芯片补贴主线",
        title_original="China subsidy program expands for chipmakers",
        summary_cn="A continuing industrial policy thread.",
        main_category="科技",
        topic_tags_json='["芯片", "产业"]',
        importance_judgement="medium",
        continuity_state="continuing",
        why_included="产业政策持续发酵",
        first_seen_at="2026-04-16T11:05:00Z",
        last_seen_at="2026-04-16T11:05:00Z",
        last_material_update_at="2026-04-16T11:05:00Z",
        created_at="2026-04-16T11:05:00Z",
    )

    candidates = retrieve_merge_candidates(
        db_path,
        event={
            "event_id": "wi-chip",
            "story_key": "cluster:chip|subsidy|2026-04-16",
            "title_original": "China subsidy program expands for chipmakers",
            "main_category": "科技",
            "topic_tags": ["芯片", "产业"],
            "last_seen_at": "2026-04-16T11:05:00Z",
            "window_end": "2026-04-16T11:05:00Z",
        },
        window_end="2026-04-16T11:05:00Z",
    )

    assert candidates == []


def test_retrieve_merge_candidates_prefers_thread_alias_story_hits(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-route",
        story_key="canonical:gulf-shipping-thread",
        title_cn="海湾航运风险主线",
        title_original="Gulf shipping risk thread",
        summary_cn="A continuing maritime risk thread.",
        main_category="国际",
        topic_tags_json='["航运", "中东"]',
        importance_judgement="high",
        continuity_state="continuing",
        why_included="持续主线",
    )
    _seed_thread_memory(
        db_path,
        event_id="wi-route",
        canonical_story_key="canonical:gulf-shipping-thread",
        title_cn="海湾航运风险主线",
        title_original="Gulf shipping risk thread",
        summary_cn="A continuing maritime risk thread.",
        main_category="国际",
        topic_tags_json='["航运", "中东"]',
        alias_story_keys=["alias:gulf-maritime-risk"],
        alias_titles=["Hormuz shipping alert expands"],
        recent_titles=["Hormuz shipping alert expands"],
    )

    candidates = retrieve_merge_candidates(
        db_path,
        event={
            "story_key": "alias:gulf-maritime-risk",
            "title_original": "Shipping warning expands around Hormuz",
            "main_category": "国际",
            "topic_tags": ["航运", "中东"],
        },
        window_end="2026-04-16T08:00:00Z",
    )

    assert candidates
    assert candidates[0]["event_id"] == "wi-route"
    assert candidates[0]["alias_story_hit"] is True


def test_retrieve_merge_candidates_skips_low_signal_machine_titles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-noisy",
        story_key="example.com:details|misc",
        title_cn="UNITED STATES 036 Spain",
        title_original="UNITED STATES 036 Spain",
        summary_cn="actor1=UNITED STATES | event_code=036",
        main_category="科技",
        topic_tags_json="[]",
        importance_judgement="low",
        continuity_state="new",
        why_included="噪声样本",
        source_count=1,
        rough_authority_count=0,
        rank_bucket="low",
        rank_tuple_json="[1,1,0,1]",
    )

    candidates = retrieve_merge_candidates(
        db_path,
        event={
            "story_key": "example.com:openai|agent|rollout",
            "title_original": "OpenAI agent rollout expands in Asia",
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
        },
        window_end="2026-04-15T08:00:00Z",
        limit=5,
    )

    assert candidates == []


def test_read_event_becomes_incremental_and_gains_update_timeline_entry(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-2",
        story_key="reuters.com:agent|openai|rollout",
        title_cn="开放人工智能智能体部署主线",
        title_original="OpenAI agent rollout",
        summary_cn="开放人工智能智能体部署已经进入产品化阶段。",
        main_category="科技",
        topic_tags_json="[\"AI\", \"平台\"]",
        importance_judgement="high",
        continuity_state="continuing",
        why_included="持续主线",
        read_state="read",
        attention_state="settled",
        last_read_at="2026-04-15T07:00:00Z",
        first_seen_at="2026-04-10T08:00:00Z",
        last_seen_at="2026-04-14T08:00:00Z",
        last_material_update_at="2026-04-14T08:00:00Z",
        created_at="2026-04-14T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-read-update",
        source_name="legacy_feed",
        batch_id="20260415083000",
        items=[
            {
                "source_item_id": "read-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI agent rollout reaches new phase",
                "snippet_original": "The rollout enters a broader production phase.",
                "url": "https://example.com/read-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:30:00Z",
                "raw_payload": {},
            }
        ],
    )

    execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:35:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.92,
            "title_cn": "开放人工智能扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "新阶段扩张",
            "summary_cn": "该部署已经扩展到更多合作伙伴。",
        },
        merge_decision_fn=lambda group, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi-2",
        },
    )

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            "SELECT read_state, attention_state, last_material_update_at FROM world_intel_events WHERE event_id = ?",
            ("wi-2",),
        ).fetchone()
        update_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_event_updates WHERE event_id = ?",
            ("wi-2",),
        ).fetchone()[0]

    assert event_row[0] == "read"
    assert event_row[1] == "updated"
    assert event_row[2] == "2026-04-15T08:35:00Z"
    assert update_count == 1


def test_processing_pass_syncs_thread_memory_tables(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-thread-memory",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "thread-memory-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "Protocol enters product phase.",
                "url": "https://example.com/thread-memory-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.92,
            "title_cn": "开放人工智能推出新智能体工具",
            "summary_cn": "新智能体协议进入产品化阶段。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "结构性技术变化",
            "summary_cn": "新智能体协议进入产品化阶段。",
        },
    )

    with sqlite3.connect(db_path) as conn:
        memory_row = conn.execute(
            """
            SELECT canonical_story_key, title_cn, main_category, active_in_window
            FROM world_intel_thread_memory
            LIMIT 1
            """
        ).fetchone()
        alias_rows = conn.execute(
            """
            SELECT alias_kind, COUNT(*)
            FROM world_intel_thread_aliases
            GROUP BY alias_kind
            ORDER BY alias_kind
            """
        ).fetchall()

    assert memory_row is not None
    assert memory_row[1] == "开放人工智能推出新智能体工具"
    assert memory_row[2] == "科技"
    assert memory_row[3] == 1
    assert alias_rows == [("story_key", 1), ("title", 2)]


def test_processing_pass_uses_alias_title_memory_to_link_incremental_update(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-chip",
        story_key="legacy_feed:chipmakers|subsidy|2026-04-16",
        title_cn="中国芯片补贴主线",
        title_original="China subsidy program expands for chipmakers",
        summary_cn="这是一条持续发酵的产业政策主线。",
        main_category="科技",
        topic_tags_json='["芯片", "产业"]',
        importance_judgement="medium",
        continuity_state="continuing",
        why_included="产业政策持续发酵",
        first_seen_at="2026-04-15T08:00:00Z",
        last_seen_at="2026-04-16T08:00:00Z",
        last_material_update_at="2026-04-16T08:00:00Z",
        created_at="2026-04-16T08:00:00Z",
    )
    _seed_thread_memory(
        db_path,
        event_id="wi-chip",
        canonical_story_key="legacy_feed:chipmakers|subsidy|2026-04-16",
        title_cn="中国芯片补贴主线",
        title_original="China subsidy program expands for chipmakers",
        summary_cn="这是一条持续发酵的产业政策主线。",
        main_category="科技",
        topic_tags_json='["芯片", "产业"]',
        alias_titles=["Shenzhen subsidy plan targets more fabs"],
        recent_titles=["China subsidy program expands for chipmakers"],
        first_seen_at="2026-04-15T08:00:00Z",
        last_seen_at="2026-04-16T08:00:00Z",
        last_material_update_at="2026-04-16T08:00:00Z",
        updated_at="2026-04-16T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-alias-title-link",
        source_name="cn_wire",
        batch_id="cn-wire:20260416110000",
        items=[
            {
                "source_item_id": "cn-wire-alias-1",
                "source_type": "cn_wire",
                "title_original": "Shenzhen subsidy plan targets more fabs",
                "snippet_original": "地方政策继续扩大对芯片制造环节的扶持。",
                "url": "https://wire.example.cn/subsidy-fabs",
                "publisher": "财联快讯",
                "language": "zh",
                "published_at": "2026-04-16T11:00:00Z",
                "raw_payload": {"cluster_hints": ["芯片", "补贴", "深圳"]},
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-16T11:05:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["芯片", "产业"],
            "classification_confidence": 0.93,
            "title_cn": "深圳扩大芯片产业补贴",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "产业政策继续扩散",
            "summary_cn": "深圳继续扩大芯片产业补贴。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["candidate_recall_count"] == 1
    assert report["alias_title_hit_count"] == 1
    assert report["linked_update_count"] == 1
    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        merged_row = conn.execute(
            "SELECT event_id, material_update_reason FROM world_intel_events WHERE event_id = ?",
            ("wi-chip",),
        ).fetchone()
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-chip",),
        ).fetchone()
        run_summary = conn.execute(
            "SELECT summary_json FROM world_intel_runs WHERE run_id = ?",
            (report["run_id"],),
        ).fetchone()

    assert event_count == 1
    assert merged_row == ("wi-chip", "incremental_update")
    assert update_row == ("wi-chip", "incremental_update")
    assert run_summary is not None
    summary_payload = json.loads(run_summary[0])
    assert summary_payload["candidate_recall_samples"][0]["target_event_id"] == "wi-chip"
    assert summary_payload["candidate_recall_samples"][0]["decision"] == "incremental_update"


def test_processing_pass_uses_alias_story_memory_to_link_low_overlap_continuation(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-openai",
        story_key="canonical-openai-agent-rollout",
        title_cn="OpenAI 智能体部署主线",
        title_original="OpenAI launches new agent tooling",
        summary_cn="这是一条持续推进的智能体部署主线。",
        main_category="科技",
        topic_tags_json='["AI", "平台"]',
        importance_judgement="high",
        continuity_state="continuing",
        why_included="智能体部署持续推进",
        first_seen_at="2026-04-15T08:00:00Z",
        last_seen_at="2026-04-16T08:00:00Z",
        last_material_update_at="2026-04-16T08:00:00Z",
        created_at="2026-04-16T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-alias-story-link",
        source_name="reuters",
        batch_id="reuters:20260416113000",
        items=[
            {
                "source_item_id": "alias-story-1",
                "source_type": "reuters",
                "title_original": "OpenAI broadens enterprise rollout across banks",
                "snippet_original": "The deployment continues into more regulated industries.",
                "url": "https://example.com/openai-banks",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-16T11:30:00Z",
                "raw_payload": {},
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [
            {
                "event_id": "wi-openai",
                "story_key": "canonical-openai-agent-rollout",
                "title_cn": "OpenAI 智能体部署主线",
                "title_original": "OpenAI launches new agent tooling",
                "summary_cn": "这是一条持续推进的智能体部署主线。",
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "source_count": 2,
                "importance_judgement": "high",
                "merge_score": 7.0,
                "last_seen_at": "2026-04-16T08:00:00Z",
                "alias_story_hit": True,
                "alias_title_hit": False,
                "is_near_field": True,
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-16T11:35:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.93,
            "title_cn": "OpenAI 扩大企业部署到银行场景",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "智能体部署进入新的企业行业",
            "summary_cn": "OpenAI 继续把智能体部署扩展到更多企业与银行场景。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["candidate_recall_count"] == 1
    assert report["alias_story_hit_count"] == 1
    assert report["linked_update_count"] == 1
    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        merged_row = conn.execute(
            "SELECT event_id, material_update_reason FROM world_intel_events WHERE event_id = ?",
            ("wi-openai",),
        ).fetchone()
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-openai",),
        ).fetchone()

    assert event_count == 1
    assert merged_row == ("wi-openai", "incremental_update")
    assert update_row == ("wi-openai", "incremental_update")


def test_processing_pass_uses_long_field_recall_for_old_but_continuing_thread(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-war",
        story_key="reuters.com:conflict|iran|israel|war",
        title_cn="中东冲突主线",
        title_original="Iran Israel conflict",
        summary_cn="这是一条持续升级的地区冲突主线。",
        main_category="军事冲突",
        topic_tags_json="[\"中东\", \"战争\"]",
        importance_judgement="critical",
        continuity_state="continuing",
        why_included="长期战争主线",
        first_seen_at="2026-01-01T08:00:00Z",
        last_seen_at="2026-02-10T08:00:00Z",
        last_material_update_at="2026-02-10T08:00:00Z",
        created_at="2026-02-10T08:00:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-long-recall",
        source_name="legacy_feed",
        batch_id="20260415080000",
        items=[
            {
                "source_item_id": "war-1",
                "source_type": "legacy_feed",
                "title_original": "Iran Israel conflict enters new escalation phase",
                "snippet_original": "The conflict expands into a new military stage.",
                "url": "https://example.com/war-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:05:00Z",
        classify_fn=lambda item: {
            "main_category": "军事冲突",
            "topic_tags": ["中东", "战争"],
            "classification_confidence": 0.95,
            "title_cn": "中东冲突进入新升级阶段",
        },
        importance_fn=lambda item: {
            "importance_judgement": "critical",
            "why_included": "军事升级",
            "summary_cn": "这场冲突正进入更危险的升级阶段。",
        },
        merge_decision_fn=lambda group, candidates: {
            "decision": "turning_update",
            "target_event_id": "wi-war",
        },
    )

    assert report["processed_story_count"] == 1
    with sqlite3.connect(db_path) as conn:
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-war",),
        ).fetchone()

    assert update_row == ("wi-war", "turning_update")


def test_retrieve_merge_candidates_only_hydrates_ranked_top_candidates(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    for index in range(8):
        _insert_projection_event(
            db_path,
            event_id=f"wi-{index}",
            story_key=f"candidate-{index}",
            title_cn=f"开放人工智能智能体部署第{index}阶段",
            title_original=f"OpenAI agent rollout phase {index}",
            summary_cn="开放人工智能智能体部署仍在持续推进之中。",
            main_category="科技",
            topic_tags_json='["AI", "平台"]',
            importance_judgement="high",
            continuity_state="continuing",
            why_included="持续主线",
            first_seen_at="2026-04-10T08:00:00Z",
            last_seen_at=f"2026-04-14T0{index % 8}:00:00Z",
            last_material_update_at=f"2026-04-14T0{index % 8}:00:00Z",
            created_at=f"2026-04-14T0{index % 8}:00:00Z",
        )

    original_loader = load_world_intel_event_by_id
    hydrated_ids: list[str] = []

    def _counting_loader(db_path: str, *, event_id: str):
        hydrated_ids.append(event_id)
        return original_loader(db_path, event_id=event_id)

    monkeypatch.setattr(
        "services.app.world_intelligence_build.load_world_intel_event_by_id",
        _counting_loader,
    )

    candidates = retrieve_merge_candidates(
        db_path,
        event={
            "story_key": "incoming-story",
            "title_original": "OpenAI agent rollout enters a broader partner phase",
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
        },
        window_end="2026-04-15T08:00:00Z",
        limit=3,
    )

    assert len(candidates) == 3
    assert len(hydrated_ids) == 3


def test_retrieve_merge_candidates_defaults_to_llm_candidate_cap(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    for index in range(8):
        _insert_projection_event(
            db_path,
            event_id=f"wi-default-{index}",
            story_key=f"default-candidate-{index}",
            title_cn=f"开放人工智能默认候选第{index}阶段",
            title_original=f"OpenAI default candidate phase {index}",
            summary_cn="默认候选仍在持续推进。",
            main_category="科技",
            topic_tags_json='["AI", "平台"]',
            importance_judgement="high",
            continuity_state="continuing",
            why_included="默认召回上限测试",
            first_seen_at="2026-04-10T08:00:00Z",
            last_seen_at=f"2026-04-14T0{index % 8}:00:00Z",
            last_material_update_at=f"2026-04-14T0{index % 8}:00:00Z",
            created_at=f"2026-04-14T0{index % 8}:00:00Z",
        )

    original_loader = load_world_intel_event_by_id
    hydrated_ids: list[str] = []

    def _counting_loader(db_path: str, *, event_id: str):
        hydrated_ids.append(event_id)
        return original_loader(db_path, event_id=event_id)

    monkeypatch.setattr(
        "services.app.world_intelligence_build.load_world_intel_event_by_id",
        _counting_loader,
    )

    candidates = retrieve_merge_candidates(
        db_path,
        event={
            "story_key": "incoming-default-story",
            "title_original": "OpenAI default candidate expansion reaches more partners",
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
        },
        window_end="2026-04-15T08:00:00Z",
    )

    assert len(candidates) == 3
    assert len(hydrated_ids) == 3


def test_processing_pass_short_circuits_new_thread_when_no_merge_candidates(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-fast-new-thread",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "fast-new-thread-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI broadens partner rollout",
                "snippet_original": "The deployment moves into a broader ecosystem stage.",
                "url": "https://example.com/fast-new-thread-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("merge llm should not be called")),
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:05:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.92,
            "title_cn": "OpenAI 扩大合作伙伴部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "进入更广泛生态扩张阶段",
            "summary_cn": "OpenAI 正将智能体部署扩展到更多合作伙伴。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["new_thread_count"] == 1
    assert report["linked_update_count"] == 0
    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]

    assert event_count == 1


def test_processing_pass_short_circuits_obvious_single_candidate_merge_without_llm(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-openai",
        story_key="reuters:openai|agent|rollout",
        title_cn="OpenAI 智能体部署主线",
        title_original="OpenAI agent rollout expands",
        summary_cn="这是 OpenAI 智能体部署的持续主线。",
        main_category="科技",
        topic_tags_json='["AI", "平台"]',
        importance_judgement="high",
        continuity_state="continuing",
        why_included="智能体部署持续扩张",
        first_seen_at="2026-04-15T06:00:00Z",
        last_seen_at="2026-04-15T07:30:00Z",
        last_material_update_at="2026-04-15T07:30:00Z",
        created_at="2026-04-15T07:30:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-fast-merge-link",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "fast-merge-link-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI agent rollout expands to more partners",
                "snippet_original": "The deployment widens to more strategic partners.",
                "url": "https://example.com/fast-merge-link-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [
            {
                "event_id": "wi-openai",
                "story_key": "reuters:openai|agent|rollout",
                "title_original": "OpenAI agent rollout expands",
                "title_cn": "OpenAI 智能体部署主线",
                "summary_cn": "这是 OpenAI 智能体部署的持续主线。",
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "merge_score": 9.0,
                "is_near_field": True,
                "alias_story_hit": True,
                "alias_title_hit": False,
                "last_seen_at": "2026-04-15T07:30:00Z",
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("merge llm should not be called")),
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:05:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.93,
            "title_cn": "OpenAI 扩大智能体合作伙伴部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "智能体部署继续扩大",
            "summary_cn": "OpenAI 正把智能体部署扩展到更多合作伙伴。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["new_thread_count"] == 0
    assert report["linked_update_count"] == 1
    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        event_row = conn.execute(
            "SELECT event_id, material_update_reason FROM world_intel_events WHERE event_id = ?",
            ("wi-openai",),
        ).fetchone()
        update_row = conn.execute(
            "SELECT event_id, update_kind FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            ("wi-openai",),
        ).fetchone()

    assert event_count == 1
    assert event_row == ("wi-openai", "new_event")
    assert update_row is None


def test_processing_pass_short_circuits_low_signal_single_source_candidate_without_llm(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-policy",
        story_key="policy:previous-thread",
        title_cn="退款争议升温",
        title_original="Spirit refund complaints surge",
        summary_cn="旧主线聚焦退款争议。",
        main_category="政治",
        topic_tags_json='["外交"]',
        importance_judgement="medium",
        continuity_state="continuing",
        why_included="企业争议延续",
        first_seen_at="2026-04-15T06:00:00Z",
        last_seen_at="2026-04-15T07:30:00Z",
        last_material_update_at="2026-04-15T07:30:00Z",
        created_at="2026-04-15T07:30:00Z",
        source_count=1,
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-fast-low-signal-thread",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "fast-low-signal-thread-1",
                "source_type": "legacy_feed",
                "title_original": "Spirit rescue talks widen",
                "snippet_original": "Officials discuss options for the carrier.",
                "url": "https://example.com/fast-low-signal-thread-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [
            {
                "event_id": "wi-policy",
                "story_key": "policy:previous-thread",
                "title_original": "Spirit refund complaints surge",
                "title_cn": "退款争议升温",
                "summary_cn": "旧主线聚焦退款争议。",
                "main_category": "政治",
                "topic_tags": ["外交"],
                "source_count": 1,
                "merge_score": 5.0,
                "is_near_field": True,
                "alias_story_hit": False,
                "alias_title_hit": False,
                "last_seen_at": "2026-04-15T07:30:00Z",
            }
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("merge llm should not be called")),
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:05:00Z",
        classify_fn=lambda item: {
            "main_category": "政治",
            "topic_tags": ["政策"],
            "classification_confidence": 0.93,
            "title_cn": "救助讨论扩大",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "企业救助相关进展",
            "summary_cn": "有关方面正在讨论对该航空公司的潜在救助方案。",
        },
    )

    assert report["processed_story_count"] == 1
    assert report["new_thread_count"] == 1
    assert report["linked_update_count"] == 0
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT event_id, material_update_reason FROM world_intel_events ORDER BY created_at ASC"
        ).fetchall()

    assert rows[0] == ("wi-policy", "new_event")
    assert rows[1][0].startswith("wi_")
    assert rows[1][0] != "wi-policy"
    assert rows[1][1] == "new_event"


def test_source_health_requires_more_than_a_thin_dozen_items_to_be_healthy(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-thin-health",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": f"thin-{i}",
                "source_type": "legacy_feed",
                "title_original": f"AI agent launch signal {i}",
                "snippet_original": "Structured signal enters deployment stage.",
                "url": f"https://example.com/thin-{i}",
                "publisher": "Reuters",
                "language": "English",
                "published_at": f"2026-04-14T{i:02d}:00:00Z",
                "raw_payload": {},
            }
            for i in range(15)
        ],
    )

    bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T20:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "薄输入样本",
            "summary_cn": "薄输入样本",
        },
    )

    assert bundle["quality_report"]["source_health"] == "partial_source"


def test_processing_pass_uses_queue_first_mode_and_keeps_model_inference_within_claimed_budget(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "3")
    monkeypatch.setenv("WORLD_INTEL_STORY_LIMIT", "3")
    record_world_intel_raw_items(
        db_path,
        run_id="raw-backlog",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "backlog-1",
                "source_type": "legacy_feed",
                "title_original": "AI agent platform launch expands",
                "snippet_original": "Structured signal enters deployment stage.",
                "url": "https://alpha.example.com/backlog-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T01:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "backlog-2",
                "source_type": "legacy_feed",
                "title_original": "Missile defense drill widens",
                "snippet_original": "Structured signal enters deployment stage.",
                "url": "https://beta.example.com/backlog-2",
                "publisher": "AP",
                "language": "English",
                "published_at": "2026-04-14T02:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "backlog-3",
                "source_type": "legacy_feed",
                "title_original": "Election reform vote advances",
                "snippet_original": "Structured signal enters deployment stage.",
                "url": "https://gamma.example.com/backlog-3",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-14T03:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    classification_calls = {"batches": 0, "items": 0}
    importance_calls = {"batches": 0, "items": 0}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: classification_calls.__setitem__("batches", classification_calls["batches"] + 1)
        or classification_calls.__setitem__("items", classification_calls["items"] + len(items))
        or [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.95,
                "classification_source": "cloud_model",
                "title_cn": "智能体平台启动扩展",
                "summary_cn": "结构化信号显示该平台进入部署阶段。",
            }
            for _ in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: importance_calls.__setitem__("batches", importance_calls["batches"] + 1)
        or importance_calls.__setitem__("items", importance_calls["items"] + len(items))
        or [
            {
                "importance_judgement": "high",
                "importance_source": "cloud_model",
                "why_included": "模型预算内事件",
                "summary_cn": "模型预算内事件",
            }
                for _ in items
            ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.extract_and_link_entities",
        lambda *args, **kwargs: [],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T10:00:00Z",
    )

    assert report["processor_mode"] == "queue_first"
    assert report["processed_story_count"] == 3
    assert classification_calls == {"batches": 1, "items": 3}
    assert importance_calls == {"batches": 1, "items": 3}


def test_queue_first_does_not_claim_more_story_keys_than_llm_budget(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "2")
    monkeypatch.setenv("WORLD_INTEL_STORY_LIMIT", "5")
    record_world_intel_raw_items(
        db_path,
        run_id="raw-backlog-oversubscribe",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": source_item_id,
                "source_type": "legacy_feed",
                "title_original": title_original,
                "snippet_original": "Structured signal enters deployment stage.",
                "url": url,
                "publisher": "Reuters",
                "language": "English",
                "published_at": published_at,
                "raw_payload": {},
            }
            for source_item_id, title_original, url, published_at in [
                ("oversubscribe-1", "AI platform launch expands", "https://alpha-news.com/story-1", "2026-04-14T01:00:00Z"),
                ("oversubscribe-2", "Missile defense drill widens", "https://beta-brief.com/story-2", "2026-04-14T02:00:00Z"),
                ("oversubscribe-3", "Election reform vote advances", "https://gamma-wire.com/story-3", "2026-04-14T03:00:00Z"),
                ("oversubscribe-4", "Oil sanctions pressure grows", "https://delta-desk.com/story-4", "2026-04-14T04:00:00Z"),
                ("oversubscribe-5", "Flood response rescue expands", "https://epsilon-post.com/story-5", "2026-04-14T05:00:00Z"),
            ]
        ],
    )

    classification_calls = {"batches": 0, "items": 0}
    importance_calls = {"batches": 0, "items": 0}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: classification_calls.__setitem__("batches", classification_calls["batches"] + 1)
        or classification_calls.__setitem__("items", classification_calls["items"] + len(items))
        or [
            {
                "main_category": "国际",
                "topic_tags": ["外交"],
                "classification_confidence": 0.95,
                "classification_source": "cloud_model",
                "title_cn": "回归测试事件",
                "summary_cn": "这是一条用于回归验证的中文测试事件。",
            }
            for _ in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: importance_calls.__setitem__("batches", importance_calls["batches"] + 1)
        or importance_calls.__setitem__("items", importance_calls["items"] + len(items))
        or [
            {
                "importance_judgement": "medium",
                "importance_source": "cloud_model",
                "why_included": "模型预算内事件",
                "summary_cn": "这是一条位于模型预算内的中文测试事件。",
            }
                for _ in items
            ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.extract_and_link_entities",
        lambda *args, **kwargs: [],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T10:00:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        state_counts = dict(
            conn.execute(
                """
                SELECT process_state, COUNT(*)
                FROM world_intel_raw_items
                GROUP BY process_state
                """
            ).fetchall()
        )

    assert report["processor_mode"] == "queue_first"
    assert report["claimed_story_count"] == 2
    assert report["processed_story_count"] == 2
    assert classification_calls == {"batches": 1, "items": 2}
    assert importance_calls == {"batches": 1, "items": 2}
    assert state_counts == {
        "pending": 3,
        "processed": 2,
    }


def test_processing_pass_packs_story_contexts_before_claiming_later_light_story_when_midstream_heavy_story_overflows_budget(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "3")
    monkeypatch.setenv("WORLD_INTEL_STORY_LIMIT", "3")
    monkeypatch.setenv("WORLD_INTEL_CONTEXT_BUDGET", "4")
    record_world_intel_raw_items(
        db_path,
        run_id="raw-pack-before-claim",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "pack-1",
                "source_type": "legacy_feed",
                "title_original": "AI platform launch expands",
                "snippet_original": "Compact story should fit first.",
                "url": "https://alpha-news.com/pack-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "pack-2a",
                "source_type": "legacy_feed",
                "title_original": "Chip subsidy package widens",
                "snippet_original": "Heavy story part A.",
                "url": "https://beta-brief.com/pack-2",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T02:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "pack-2b",
                "source_type": "legacy_feed",
                "title_original": "Chip subsidy package widens",
                "snippet_original": "Heavy story part B.",
                "url": "https://beta-brief.com/pack-2",
                "publisher": "AP",
                "language": "English",
                "published_at": "2026-04-18T02:05:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "pack-2c",
                "source_type": "legacy_feed",
                "title_original": "Chip subsidy package widens",
                "snippet_original": "Heavy story part C.",
                "url": "https://beta-brief.com/pack-2",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-18T02:10:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "pack-3",
                "source_type": "legacy_feed",
                "title_original": "Flood rescue expands",
                "snippet_original": "This later story should still be processed this round.",
                "url": "https://gamma-wire.com/pack-3",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T03:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    classification_calls = {"items": 0}
    importance_calls = {"items": 0}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: classification_calls.__setitem__("items", len(items))
        or [
            {
                "main_category": "国际",
                "topic_tags": ["外交"],
                "classification_confidence": 0.95,
                "classification_source": "cloud_model",
                "title_cn": "装箱前先选出的测试事件",
                "summary_cn": "这是一条通过装箱后进入处理主链的中文测试事件。",
            }
            for _ in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: importance_calls.__setitem__("items", len(items))
        or [
            {
                "importance_judgement": "medium",
                "importance_source": "cloud_model",
                "why_included": "进入装箱预算",
                "summary_cn": "这是一条进入装箱预算的中文测试事件。",
            }
            for _ in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.extract_and_link_entities",
        lambda *args, **kwargs: [],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T10:00:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        state_counts = dict(
            conn.execute(
                """
                SELECT process_state, COUNT(*)
                FROM world_intel_raw_items
                GROUP BY process_state
                """
            ).fetchall()
        )

    assert report["claimed_story_count"] == 3
    assert report["processed_story_count"] == 3
    assert classification_calls == {"items": 3}
    assert importance_calls == {"items": 3}
    assert state_counts == {
        "processed": 5,
    }


def test_processing_pass_uses_stage_specific_story_budgets(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "3")
    monkeypatch.setenv("WORLD_INTEL_CLASSIFICATION_STORY_BUDGET", "3")
    monkeypatch.setenv("WORLD_INTEL_IMPORTANCE_STORY_BUDGET", "1")
    monkeypatch.setenv("WORLD_INTEL_MERGE_STORY_BUDGET", "0")
    record_world_intel_raw_items(
        db_path,
        run_id="raw-stage-budget",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": f"stage-budget-{i}",
                "source_type": "legacy_feed",
                "title_original": title_original,
                "snippet_original": "Stage budget test item.",
                "url": url,
                "publisher": "Reuters",
                "language": "English",
                "published_at": published_at,
                "raw_payload": {},
            }
            for i, (title_original, url, published_at) in enumerate(
                [
                    ("AI platform launch expands", "https://alpha-news.com/stage-1", "2026-04-18T01:00:00Z"),
                    ("Missile defense drill widens", "https://beta-brief.com/stage-2", "2026-04-18T02:00:00Z"),
                    ("Election reform vote advances", "https://gamma-wire.com/stage-3", "2026-04-18T03:00:00Z"),
                ],
                start=1,
            )
        ],
    )

    calls = {"classification_items": 0, "importance_items": 0}
    merge_configs: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: calls.__setitem__("classification_items", len(items))
        or [
            {
                "main_category": "国际",
                "topic_tags": ["外交"],
                "classification_confidence": 0.95,
                "classification_source": "cloud_model",
                "title_cn": "阶段预算测试事件",
                "summary_cn": "阶段预算测试事件中文摘要。",
            }
            for _ in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: calls.__setitem__("importance_items", len(items))
        or [
            {
                "importance_judgement": "medium",
                "importance_source": "cloud_model",
                "why_included": "阶段预算命中",
                "summary_cn": "阶段预算命中中文摘要。",
            }
            for _ in items
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda event, *, candidates, merge_decision_fn=None, merge_decision_config=None: merge_configs.append(
            dict(merge_decision_config or {})
        ) or {"decision": "new_thread", "target_event_id": "", "used_cloud": False},
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.extract_and_link_entities",
        lambda *args, **kwargs: [],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T10:00:00Z",
        merge_decision_fn=lambda event, candidates: {},
    )

    assert report["processed_story_count"] == 3
    assert report["llm_classification_story_budget"] == 3
    assert report["llm_importance_story_budget"] == 1
    assert report["llm_merge_story_budget"] == 0
    assert calls == {"classification_items": 3, "importance_items": 1}
    assert merge_configs
    assert all(config.get("disable_cloud") is True for config in merge_configs)


def test_processing_pass_claims_failed_story_after_retry_window(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-failed-retry",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "retry-story-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI widens agent rollout",
                "snippet_original": "The product rollout reaches more partners.",
                "url": "https://example.com/retry-story-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T05:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    with sqlite3.connect(db_path) as conn:
        story_key = str(
            conn.execute(
                "SELECT story_key FROM world_intel_raw_items WHERE source_item_id = 'retry-story-1'"
            ).fetchone()[0]
        )
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_state = 'failed',
                process_attempts = 1,
                next_retry_at = '2026-04-14T07:55:00Z',
                last_error = 'Request timed out.',
                last_error_kind = 'merge_timeout'
            WHERE story_key = ?
            """,
            (story_key,),
        )
        conn.commit()

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.92,
            "title_cn": "OpenAI 扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "重试窗口到达后应重新处理",
            "summary_cn": "该部署扩展到了更多合作伙伴。",
        },
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, processor_run_id
            FROM world_intel_raw_items
            WHERE source_item_id = 'retry-story-1'
            """
        ).fetchone()

    assert report["claimed_story_count"] == 1
    assert report["processed_story_count"] == 1
    assert row == ("processed", report["run_id"])


def test_source_health_reports_partial_when_window_input_is_thin_but_not_empty(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-partial",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": f"a{i}",
                "source_type": "legacy_feed",
                "title_original": f"Event {i}",
                "snippet_original": "Thin input sample.",
                "url": f"https://example.com/{i}",
                "publisher": "Reuters",
                "language": "English",
                "published_at": f"2026-04-14T0{i}:00:00Z",
                "raw_payload": {},
            }
            for i in range(6)
        ],
    )

    bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T10:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "薄输入样本",
            "summary_cn": "薄输入样本",
        },
    )

    assert bundle["quality_report"]["source_health"] == "partial_source"
    assert bundle["quality_report"]["coverage_status_by_category"]["政治"] == "possibly_coverage_gap"


def test_processing_pass_reports_retry_and_timeout_counts_when_merge_times_out(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-merge-timeout",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "merge-timeout-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI widens agent rollout",
                "snippet_original": "The product rollout reaches more partners.",
                "url": "https://example.com/merge-timeout-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T05:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.92,
            "title_cn": "OpenAI 扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "merge timeout 回流测试",
            "summary_cn": "该部署扩展到了更多合作伙伴。",
        },
        merge_decision_fn=lambda group, candidates: (_ for _ in ()).throw(TimeoutError("Request timed out")),
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, last_error_kind, next_retry_at
            FROM world_intel_raw_items
            WHERE source_item_id = 'merge-timeout-1'
            """
        ).fetchone()
        governance_jobs = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            """
        ).fetchone()

    assert report["processed_story_count"] == 1
    assert report["retry_scheduled_count"] == 0
    assert report["merge_cloud_retry_scheduled_count"] == 0
    assert report["retry_exhausted_count"] == 0
    assert report["llm_stage_timeout_count"] == 1
    assert report["merge_cloud_timeout_count"] == 1
    assert report["merge_cloud_circuit_open"] is True
    assert report["merge_cloud_error_kind"] == "merge_timeout"
    assert row == ("processed", "", "")
    assert governance_jobs == (1,)


def test_processing_pass_caps_merge_cloud_timeout_by_remaining_soft_deadline(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-merge-timeout-budget",
        story_key="reuters:openai|agent|previous",
        title_cn="OpenAI 智能体部署主线",
        title_original="OpenAI agent rollout expands",
        summary_cn="这是 OpenAI 智能体部署的持续主线。",
        main_category="科技",
        topic_tags_json='["AI"]',
        importance_judgement="high",
        continuity_state="continuing",
        why_included="merge timeout budget 测试底座",
        first_seen_at="2026-04-14T04:00:00Z",
        last_seen_at="2026-04-14T04:30:00Z",
        last_material_update_at="2026-04-14T04:30:00Z",
        created_at="2026-04-14T04:30:00Z",
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-merge-timeout-budget",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "merge-timeout-budget-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI widens agent rollout",
                "snippet_original": "The product rollout reaches more partners.",
                "url": "https://example.com/merge-timeout-budget-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T05:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    captured_configs: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_build._remaining_soft_deadline_seconds",
        lambda **kwargs: 20,
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda event, *, candidates, merge_decision_fn=None, merge_decision_config=None: captured_configs.append(
            dict(merge_decision_config or {})
        ) or {"decision": "new_thread", "target_event_id": "", "used_cloud": False},
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [
            {
                "event_id": "wi-merge-timeout-budget",
                "story_key": "reuters:openai|agent|previous",
                "title_original": "OpenAI agent rollout expands",
                "title_cn": "OpenAI 智能体部署主线",
                "main_category": "科技",
                "topic_tags": ["AI"],
                "merge_score": 6.0,
                "is_near_field": True,
                "alias_story_hit": False,
                "alias_title_hit": False,
                "last_seen_at": "2026-04-14T04:30:00Z",
            }
        ],
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.92,
            "title_cn": "OpenAI 扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "merge timeout budget 测试",
            "summary_cn": "该部署扩展到了更多合作伙伴。",
        },
        merge_decision_fn=lambda event, candidates: {},
    )

    assert report["processed_story_count"] == 1
    assert captured_configs
    assert captured_configs[0]["cloud_timeout_seconds"] == 5.0


def test_processing_pass_opens_merge_circuit_breaker_after_first_merge_timeout(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-merge-circuit-breaker",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "merge-circuit-1",
                "source_type": "legacy_feed",
                "title_original": "Can Israel's economy sustain conflicts on multiple fronts?",
                "snippet_original": "Analysts question wartime resilience.",
                "url": "https://example.com/merge-circuit-1",
                "publisher": "The Hindu International",
                "language": "English",
                "published_at": "2026-04-14T05:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "merge-circuit-2",
                "source_type": "legacy_feed",
                "title_original": "Albanians in UK scapegoated by rightwing media and politicians, says ambassador",
                "snippet_original": "The envoy criticizes the political narrative.",
                "url": "https://example.com/merge-circuit-2",
                "publisher": "The Guardian World",
                "language": "English",
                "published_at": "2026-04-14T05:10:00Z",
                "raw_payload": {},
            },
        ],
    )

    merge_configs: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_build.retrieve_merge_candidates",
        lambda *args, **kwargs: [
            {
                "event_id": "wi-existing",
                "story_key": "existing-story",
                "title_original": "Israel warns economy faces mounting wartime pressure",
                "title_cn": "以色列警告战时经济压力加剧",
                "main_category": "国际",
                "topic_tags": ["经济"],
                "source_count": 2,
                "merge_score": 5.0,
                "last_seen_at": "2026-04-14T04:00:00Z",
            }
        ],
    )

    def _merge_with_breaker(event, *, candidates, merge_decision_fn=None, merge_decision_config=None):
        config = dict(merge_decision_config or {})
        merge_configs.append(config)
        if len(merge_configs) == 1:
            raise TimeoutError("Request timed out")
        assert config["disable_cloud"] is True
        assert config["fail_closed_on_cloud_required"] is True
        assert config["cloud_unavailable_error_kind"] == "merge_timeout"
        raise TimeoutError("merge_timeout circuit breaker active")

    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        _merge_with_breaker,
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["中东"] if "economy" in str(item.get("title_original") or "") else ["移民"],
            "classification_confidence": 0.92,
            "title_cn": (
                "以色列经济能否承受多线冲突压力"
                if "economy" in str(item.get("title_original") or "")
                else "英国阿尔巴尼亚移民遭右翼舆论污名化"
            ),
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "merge circuit breaker 测试",
            "summary_cn": (
                "分析人士关注以色列在多线冲突持续背景下能否维持经济承压能力。"
                if "economy" in str(item.get("title_original") or "")
                else "阿尔巴尼亚驻英大使批评英国右翼媒体与政客长期污名化移民群体。"
            ),
        },
        merge_decision_fn=lambda event, candidates: {},
    )

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_item_id, process_state, last_error_kind
            FROM world_intel_raw_items
            WHERE source_item_id IN ('merge-circuit-1', 'merge-circuit-2')
            ORDER BY source_item_id
            """
        ).fetchall()
        governance_jobs = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            """
        ).fetchone()

    assert len(merge_configs) == 2
    assert report["processed_story_count"] == 2
    assert report["retry_scheduled_count"] == 0
    assert report["merge_cloud_retry_scheduled_count"] == 0
    assert report["llm_stage_timeout_count"] == 2
    assert report["merge_cloud_timeout_count"] == 2
    assert report["merge_cloud_circuit_open"] is True
    assert report["merge_cloud_error_kind"] == "merge_timeout"
    assert rows == [
        ("merge-circuit-1", "processed", ""),
        ("merge-circuit-2", "processed", ""),
    ]
    assert governance_jobs == (2,)


def test_processing_pass_restores_merge_circuit_breaker_from_recent_run(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    from services.app.world_intelligence_build import persist_world_intel_processing_run

    persist_world_intel_processing_run(
        db_path,
        run_id="wi-process:previous-timeout",
        window_start="2026-04-14T07:40:00Z",
        window_end="2026-04-14T08:00:00Z",
        raw_item_count=1,
        event_count=0,
        review_count=0,
        source_health="healthy",
        summary={
            "retry_scheduled_count": 1,
            "llm_stage_timeout_count": 1,
            "merge_cloud_timeout_count": 1,
            "merge_cloud_error_kind": "merge_timeout",
        },
    )
    record_world_intel_raw_items(
        db_path,
        run_id="raw-merge-circuit-restored",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "merge-circuit-restored-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI widens agent rollout",
                "snippet_original": "The product rollout reaches more partners.",
                "url": "https://example.com/merge-circuit-restored-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T08:05:00Z",
                "raw_payload": {},
            }
        ],
    )

    merge_configs: list[dict[str, Any]] = []

    monkeypatch.setattr(
        "services.app.world_intelligence_build.decide_world_intel_merge",
        lambda event, *, candidates, merge_decision_fn=None, merge_decision_config=None: merge_configs.append(
            dict(merge_decision_config or {})
        ) or {
            "decision": "new_thread",
            "target_event_id": "",
            "used_cloud": False,
            "cloud_error_kind": "merge_timeout",
            "queue_for_cloud_retry": True,
        },
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-14T08:20:00Z",
        classify_fn=lambda item: {
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.92,
            "title_cn": "OpenAI 扩大智能体部署",
        },
        importance_fn=lambda item: {
            "importance_judgement": "medium",
            "why_included": "recent merge timeout persistent circuit test",
            "summary_cn": "该部署扩展到了更多合作伙伴。",
        },
        merge_decision_fn=lambda event, candidates: {"decision": "new_thread"},
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, last_error_kind
            FROM world_intel_raw_items
            WHERE source_item_id = 'merge-circuit-restored-1'
            """
        ).fetchone()
        governance_jobs = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            """
        ).fetchone()

    assert merge_configs
    assert merge_configs[0]["disable_cloud"] is True
    assert merge_configs[0]["fail_closed_on_cloud_required"] is True
    assert merge_configs[0]["cloud_unavailable_error_kind"] == "merge_timeout"
    assert report["merge_cloud_circuit_open"] is True
    assert report["merge_cloud_error_kind"] == "merge_timeout"
    assert report["llm_stage_timeout_count"] == 0
    assert report["merge_cloud_timeout_count"] == 0
    assert report["processed_story_count"] == 1
    assert report["retry_scheduled_count"] == 0
    assert report["merge_cloud_retry_scheduled_count"] == 0
    assert row == ("processed", "")
    assert governance_jobs == (1,)


def test_default_merge_decision_skips_cloud_for_low_importance_single_source_new_thread():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "blessing|fans|hatton|support",
            "title_original": "Support from fans a blessing for Hatton family",
            "title_cn": "球迷支持为 Hatton 家庭带来慰藉",
            "main_category": "国际",
            "topic_tags": ["人物"],
            "source_count": 1,
            "importance_judgement": "low",
        },
        candidates=[
            {
                "event_id": "wi-existing",
                "story_key": "chris|nanos|sheriff|who",
                "title_original": "Who is Chris Nanos? Sheriff in Nancy Guthrie case under probe over records",
                "title_cn": "Chris Nanos 案件调查",
                "main_category": "国际",
                "topic_tags": ["人物"],
                "source_count": 1,
                "importance_judgement": "low",
                "merge_score": 7.4,
                "is_near_field": True,
                "alias_story_hit": False,
                "alias_title_hit": False,
            }
        ],
        cloud_model_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("cloud should not be called")),
        include_meta=True,
    )

    assert result == {
        "decision": "new_thread",
        "target_event_id": "",
        "attempted_cloud": False,
        "used_cloud": False,
    }


def test_default_merge_decision_falls_back_to_new_thread_on_cloud_timeout():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "israel|economy|pressure",
            "title_original": "Israel economy pressure grows",
            "title_cn": "以色列经济压力上升",
            "main_category": "国际",
            "topic_tags": ["中东", "经济"],
            "source_count": 1,
            "importance_judgement": "medium",
        },
        candidates=[
            {
                "event_id": "wi-existing",
                "story_key": "existing-economy-pressure",
                "title_original": "Israel pressure rises after regional escalation",
                "title_cn": "地区升级后以色列压力上升",
                "main_category": "国际",
                "topic_tags": ["中东", "经济"],
                "source_count": 2,
                "importance_judgement": "medium",
                "merge_score": 7.4,
                "is_near_field": True,
                "alias_story_hit": False,
                "alias_title_hit": False,
            }
        ],
        cloud_model_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(TimeoutError("Request timed out after 45.0s")),
        include_meta=True,
    )

    assert result == {
        "decision": "new_thread",
        "target_event_id": "",
        "attempted_cloud": True,
        "used_cloud": False,
        "cloud_error_kind": "merge_timeout",
        "queue_for_cloud_retry": True,
    }


def test_execute_world_intelligence_build_caps_default_model_inference_for_large_windows(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_MODEL_EVENT_BUDGET", "2")

    calls = {"classify_batches": 0, "classify_items": 0, "importance_batches": 0, "importance_items": 0}

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        lambda *, items, **kwargs: calls.__setitem__("classify_batches", calls["classify_batches"] + 1)
        or calls.__setitem__("classify_items", calls["classify_items"] + len(items))
        or [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.9,
                "classification_source": "cloud_model",
                "title_cn": (
                    "智能体平台启动"
                    if "AI agent" in str(item["event"].get("title_original") or "")
                    else (
                        "市场通胀预警"
                        if "Market" in str(item["event"].get("title_original") or "")
                        else (
                            "导弹打击升级"
                            if "Missile" in str(item["event"].get("title_original") or "")
                            else "选举改革投票推进"
                        )
                    )
                ),
                "summary_cn": "结构化信号显示该事件进入部署阶段。",
            }
            for item in items
        ],
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        lambda *, items, **kwargs: calls.__setitem__("importance_batches", calls["importance_batches"] + 1)
        or calls.__setitem__("importance_items", calls["importance_items"] + len(items))
        or [
            {
                "importance_judgement": "high",
                "importance_source": "cloud_model",
                "why_included": "模型预算内事件",
                "summary_cn": "这是一条位于模型预算内的中文测试事件。",
            }
            for item in items
        ],
    )

    record_world_intel_raw_items(
        db_path,
        run_id="raw-budget",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": f"budget-{i}",
                "source_type": "legacy_feed",
                "title_original": title,
                "snippet_original": "Structured signal enters deployment stage.",
                "url": url,
                "publisher": "Reuters",
                "language": "English",
                "published_at": f"2026-04-14T0{i}:00:00Z",
                "raw_payload": {},
            }
            for i, (title, url) in enumerate(
                [
                    ("AI agent platform launch", "https://alpha.example.com/budget-1"),
                    ("Market inflation alert", "https://beta.example.com/budget-2"),
                    ("Missile strike escalation", "https://gamma.example.com/budget-3"),
                    ("Election policy reform", "https://delta.example.com/budget-4"),
                ],
                start=1,
            )
        ],
    )

    bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-14T10:00:00Z",
    )

    assert len(bundle["top_events"]) == 2
    assert calls == {"classify_batches": 1, "classify_items": 2, "importance_batches": 1, "importance_items": 2}


def test_incremental_update_does_not_overwrite_thread_theme_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        batch_id="20260415000000",
        items=[
            {
                "source_item_id": "t1",
                "source_type": "legacy_feed",
                "title_original": "US warns Iranian ports face blockade pressure",
                "snippet_original": "The standoff in the Gulf is nearing a new phase.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    first_bundle = execute_world_intelligence_build(
        db_path,
        since_hours=24,
        now="2026-04-15T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "军事",
            "topic_tags": ["中东", "伊朗"],
            "classification_confidence": 0.95,
            "title_cn": "美国施压伊朗港口",
            "summary_cn": "美国与伊朗在海湾港口问题上持续对峙。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "涉及地区军事态势变化。",
            "summary_cn": "美国与伊朗在海湾港口问题上持续对峙。",
        },
    )
    event_id = first_bundle["top_events"][0]["event_id"]

    record_world_intel_raw_items(
        db_path,
        run_id="raw-2",
        source_name="legacy_feed",
        batch_id="20260415010000",
        items=[
            {
                "source_item_id": "t2",
                "source_type": "legacy_feed",
                "title_original": "Ukraine war report gets folded into Gulf live coverage",
                "snippet_original": "A noisy roundup mixes unrelated war developments into one live blog.",
                "url": "https://example.com/b",
                "publisher": "Example",
                "language": "English",
                "published_at": "2026-04-15T01:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T09:00:00Z",
        classify_fn=lambda item: {
            "main_category": "国际",
            "topic_tags": ["乌克兰"],
            "classification_confidence": 0.96,
            "title_cn": "乌克兰战报被错误混入海湾动态",
            "summary_cn": "一篇噪声汇总稿把无关战况混入海湾事件。",
        },
        importance_fn=lambda item: {
            "importance_judgement": "low",
            "why_included": "噪声事件",
            "summary_cn": "一篇噪声汇总稿把无关战况混入海湾事件。",
        },
        merge_decision_fn=lambda event, candidates: {
            "decision": "incremental_update",
            "target_event_id": event_id,
        },
    )

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            "SELECT title_cn, main_category, summary_cn FROM world_intel_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        update_row = conn.execute(
            "SELECT title_cn, summary_cn FROM world_intel_event_updates WHERE event_id = ? ORDER BY created_at DESC LIMIT 1",
            (event_id,),
        ).fetchone()

    assert event_row == (
        "美国施压伊朗港口",
        "军事",
        "美国与伊朗在海湾港口问题上持续对峙。",
    )
    assert update_row == (
        "乌克兰战报被错误混入海湾动态",
        "一篇噪声汇总稿把无关战况混入海湾事件。",
    )


# --- Regression: localization gate blocks untranslated items from formal frontdoor ---

def test_build_world_intel_events_routes_unlocalized_event_into_localization_queue():
    """未达中文质量门的条目不应直入正式事件，而应进入待本地化重试队列。"""
    from services.app.world_intelligence_build import build_world_intel_events

    groups = [
        {
            "story_key": "us-trade-deal",
            "title_original": "US Trade Deal Reaches Final Stage",
            "summary": "The trade deal between the US and EU is nearing completion.",
            "source_count": 2,
            "sources": [{"source_type": "legacy_feed", "publisher": "Reuters"}],
            "source_mix": [{"source_type": "legacy_feed"}],
            "window_start": "2026-04-17T00:00:00Z",
            "window_end": "2026-04-17T12:00:00Z",
        }
    ]

    def mock_classify(group):
        return {
            "main_category": "经济",
            "topic_tags": ["贸易"],
            "title_cn": "",  # LLM failed to translate
            "summary_cn": "美欧贸易协议接近尾声。",
            "classification_confidence": 0.85,
        }

    def mock_importance(group):
        return {"importance_judgement": "medium", "why_included": "trade"}

    events, review_queue, localization_queue = build_world_intel_events(
        groups,
        classify_fn=mock_classify,
        importance_fn=mock_importance,
    )
    assert events == []
    assert review_queue == []
    assert len(localization_queue) == 1
    assert localization_queue[0]["target_kind"] == "event_only"
    assert localization_queue[0]["reason"] == "title_not_localized"


def test_chinese_title_cn_no_translation_marker():
    """Chinese title_cn should NOT get the [待翻译] prefix."""
    from services.app.world_intelligence_build import build_world_intel_events

    groups = [
        {
            "story_key": "iran-sanctions",
            "title_original": "Iran faces new sanctions",
            "summary": "New sanctions imposed on Iran.",
            "source_count": 1,
            "sources": [{"source_type": "legacy_feed", "publisher": "AP"}],
            "source_mix": [{"source_type": "legacy_feed"}],
            "window_start": "2026-04-17T00:00:00Z",
            "window_end": "2026-04-17T12:00:00Z",
        }
    ]

    def mock_classify(group):
        return {
            "main_category": "国际",
            "topic_tags": ["制裁"],
            "title_cn": "伊朗面临新制裁",
            "summary_cn": "伊朗遭受新一轮制裁。",
            "classification_confidence": 0.9,
        }

    def mock_importance(group):
        return {"importance_judgement": "high", "why_included": "geopolitics"}

    events, review_queue, localization_queue = build_world_intel_events(
        groups,
        classify_fn=mock_classify,
        importance_fn=mock_importance,
    )
    assert len(events) == 1
    assert review_queue == []
    assert localization_queue == []
    assert events[0]["classification_confidence"] == 0.9


def test_build_world_intel_events_collects_substage_timings():
    diagnostics: dict[str, Any] = {}
    groups = [
        {
            "story_key": "macron-lebanon-visit",
            "title_original": "Macron to host Lebanon's PM Nawaf Salam",
            "summary": "French president hosts Lebanon PM for ceasefire talks.",
            "source_count": 1,
            "sources": [{"source_type": "cn_wire", "publisher": "France24"}],
            "source_mix": [{"source_type": "cn_wire"}],
            "window_start": "2026-04-22T07:00:00Z",
            "window_end": "2026-04-22T07:10:03Z",
        }
    ]

    events, review_queue, localization_queue = build_world_intel_events(
        groups,
        classify_fn=lambda group: {
            "main_category": "国际",
            "topic_tags": ["外交", "中东"],
            "title_cn": "马克龙将会见黎巴嫩总理",
            "summary_cn": "法国总统将在巴黎会见黎巴嫩总理，讨论停火与地区局势。",
            "classification_confidence": 0.92,
        },
        importance_fn=lambda group: {
            "importance_judgement": "medium",
            "why_included": "涉及地区外交与停火协调",
            "summary_cn": "法国与黎巴嫩将围绕停火与地区局势展开会谈。",
        },
        diagnostics=diagnostics,
    )

    assert len(events) == 1
    assert review_queue == []
    assert localization_queue == []
    assert diagnostics["last_stage"] == "complete"
    assert diagnostics["timings_ms"]["classification"] >= 0
    assert diagnostics["timings_ms"]["importance"] >= 0
    assert diagnostics["timings_ms"]["review_localization"] >= 0
    assert diagnostics["timings_ms"]["continuity_rank"] >= 0
    assert diagnostics["timings_ms"]["event_localization"] >= 0


def test_persist_world_intel_review_samples_keeps_cn_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    persist_world_intel_review_samples(
        db_path,
        run_id="wi-run-1",
        review_queue=[
            {
                "story_key": "story-1",
                "title_original": "OpenAI expands agent rollout",
                "title_cn": "OpenAI 扩大智能体部署",
                "summary_cn": "该样本仍需人工确认分类，但标题与摘要应先完成中文化。",
                "proposed_main_category": "科技",
                "proposed_topic_tags": ["AI"],
                "classification_confidence": 0.41,
                "reason": "classification_confidence_low",
            }
        ],
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT title_original, title_cn, summary_cn
            FROM world_intel_review_samples
            WHERE run_id = ?
            """,
            ("wi-run-1",),
        ).fetchone()

    assert row == (
        "OpenAI expands agent rollout",
        "OpenAI 扩大智能体部署",
        "该样本仍需人工确认分类，但标题与摘要应先完成中文化。",
    )


def test_execute_world_intelligence_processing_pass_retries_localization_tasks_into_formal_events(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    persist_world_intel_localization_tasks(
        db_path,
        run_id="queue-run-1",
        localization_queue=[
            {
                "task_id": "loc-task-1",
                "story_key": "story-1",
                "title_original": "OpenAI expands agent rollout",
                "title_cn": "OpenAI expands agent rollout",
                "summary_cn": "The deployment moves into a broader production phase.",
                "target_kind": "event_only",
                "reason": "title_not_localized",
                "event_payload": {
                    "event_id": "wi-story-1",
                    "story_key": "story-1",
                    "window_start": "2026-04-15T00:00:00Z",
                    "window_end": "2026-04-15T08:00:00Z",
                    "title_cn": "OpenAI expands agent rollout",
                    "title_original": "OpenAI expands agent rollout",
                    "summary_cn": "The deployment moves into a broader production phase.",
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "source_count": 1,
                    "sources": [{"publisher": "Reuters", "url": "https://example.com/openai", "source_type": "legacy_feed"}],
                    "rough_authority_count": 1,
                    "importance_judgement": "high",
                    "why_included": "结构性平台变更",
                    "classification_confidence": 0.9,
                    "merge_confidence": 0.8,
                    "source_mix": ["legacy_feed"],
                    "rank_bucket": "high",
                    "rank_tuple": [3, 1, 1, 1],
                    "continuity_state": "new",
                    "read_state": "unread",
                    "attention_state": "fresh",
                    "first_seen_at": "2026-04-15T08:00:00Z",
                    "last_seen_at": "2026-04-15T08:00:00Z",
                    "last_material_update_at": "2026-04-15T08:00:00Z",
                    "material_update_reason": "new_event",
                    "last_read_at": "",
                    "read_version": 0,
                    "active_in_window": 1,
                    "window_bucket_day": "2026-04-15",
                    "window_bucket_week": "2026-W16",
                    "window_bucket_month": "2026-04",
                    "frontdoor_state": "未读",
                },
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_build.repair_world_intelligence_localization",
        lambda **kwargs: {
            **dict(kwargs.get("candidate") or {}),
            "title_cn": "OpenAI 扩大智能体部署",
            "summary_cn": "该部署进入更大范围的正式生产阶段。",
        },
    )

    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        event_row = conn.execute(
            "SELECT title_cn, summary_cn, governance_state FROM world_intel_events WHERE story_key = ?",
            ("story-1",),
        ).fetchone()
        queue_row = conn.execute(
            "SELECT status FROM world_intel_localization_tasks WHERE task_id = ?",
            ("loc-task-1",),
        ).fetchone()
        governance_job_count = conn.execute(
            """
            SELECT count(*)
            FROM world_intel_governance_jobs
            WHERE story_key = 'story-1'
            """
        ).fetchone()

    assert report["localization_retry_resolved_count"] >= 1
    assert event_row == ("OpenAI 扩大智能体部署", "该部署进入更大范围的正式生产阶段。", "provisional")
    assert queue_row == ("resolved",)
    assert governance_job_count == (1,)


def test_execute_world_intelligence_processing_pass_repairs_existing_bad_event_updates(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_projection_event(
        db_path,
        event_id="wi-1",
        story_key="story-1",
        title_cn="美国施压伊朗港口",
        title_original="US pressure on Iranian ports",
        summary_cn="美国与伊朗在港口问题上持续对峙。",
        main_category="国际",
        topic_tags_json="[\"中东\"]",
        importance_judgement="high",
        continuity_state="continuing",
        why_included="地缘政治持续升温",
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "upd-1",
                "wi-1",
                "story-1",
                "incremental_update",
                "[待翻译] Ports face new pressure",
                "Ports face new pressure",
                "Ports face new pressure as tensions rise.",
                1,
                "[]",
                "2026-04-15T08:10:00Z",
                "continuing",
                "incremental_update",
                "high",
                "2026-04-15T08:10:00Z",
            ),
        )
        conn.commit()

    monkeypatch.setattr(
        "services.app.world_intelligence_build.repair_world_intelligence_localization",
        lambda **kwargs: {
            **dict(kwargs.get("candidate") or {}),
            "title_cn": "港口压力继续升级",
            "summary_cn": "随着局势升温，相关港口承受的新一轮压力持续扩大。",
        },
    )

    execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        update_row = conn.execute(
            "SELECT title_cn, summary_cn FROM world_intel_event_updates WHERE update_id = ?",
            ("upd-1",),
        ).fetchone()

    assert update_row == ("港口压力继续升级", "随着局势升温，相关港口承受的新一轮压力持续扩大。")


def test_processing_pass_auto_extracts_entities(tmp_path):
    """Entity extraction runs automatically after event upsert."""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-ent-auto",
        source_name="legacy_feed",
        batch_id="20260418000000",
        items=[
            {
                "source_item_id": "ent-auto-1",
                "source_type": "legacy_feed",
                "title_original": "Trump announces new tariff on China",
                "snippet_original": "The policy targets imports.",
                "url": "https://example.com/ent1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    report = execute_world_intelligence_processing_pass(
        db_path,
        since_hours=24,
        now="2026-04-18T08:00:00Z",
        classify_fn=lambda item: {
            "main_category": "经济",
            "topic_tags": ["贸易"],
            "title_cn": "特朗普宣布对中国加征新关税",
            "classification_confidence": 0.9,
        },
        importance_fn=lambda item: {
            "importance_judgement": "high",
            "why_included": "贸易战升级",
            "summary_cn": "特朗普政府对中国进口商品加征新一轮关税",
        },
    )
    assert report["processed_story_count"] == 1

    with sqlite3.connect(db_path) as conn:
        entities = conn.execute(
            "SELECT name_canonical, entity_type FROM world_intel_entities ORDER BY name_canonical"
        ).fetchall()
        links = conn.execute(
            "SELECT COUNT(*) FROM world_intel_entity_links"
        ).fetchone()

    entity_names = [e[0] for e in entities]
    assert "特朗普" in entity_names
    assert links[0] >= 1  # at least 1 entity-event link (特朗普)


def test_init_schema_creates_entity_tables(tmp_path):
    """init_world_intelligence_tables creates entity tables without extra init_entity_tables call."""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        ]
    assert "world_intel_entities" in tables
    assert "world_intel_entity_links" in tables
