from __future__ import annotations

import json
import sqlite3

from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor
from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_models import assess_title_signal
from test_world_intelligence_duplicate_candidates import _insert_duplicate_candidate, _insert_event  # type: ignore


def test_frontdoor_groups_events_into_summary_priority_queue_category_views_and_read_archive():
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            {
                "event_id": "wi-1",
                "title_cn": "开放人工智能扩大智能体部署",
                "frontdoor_state": "未读",
                "main_category": "科技",
                "importance_judgement": "high",
                "rank_tuple": [3, 2, 1, 2],
            },
            {
                "event_id": "wi-2",
                "title_cn": "俄乌冲突出现新进展",
                "frontdoor_state": "增量",
                "main_category": "国际",
                "importance_judgement": "high",
                "rank_tuple": [3, 3, 1, 3],
            },
            {
                "event_id": "wi-3",
                "title_cn": "美联储维持利率不变",
                "frontdoor_state": "已读",
                "main_category": "经济",
                "importance_judgement": "medium",
                "rank_tuple": [2, 1, 0, 1],
            },
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )

    assert frontdoor["summary"]["incremental_count"] == 1
    assert frontdoor["priority_queue"][0]["frontdoor_state"] == "增量"
    assert frontdoor["read_archive"][0]["event_id"] == "wi-3"


def test_frontdoor_suppresses_entertainment_and_sports_but_keeps_society():
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            {
                "event_id": "wi-society",
                "title_cn": "华北暴雨引发多地预警",
                "title_original": "Storm alerts issued across North China",
                "summary_cn": "多地启动防汛响应。",
                "frontdoor_state": "未读",
                "main_category": "社会",
                "importance_judgement": "high",
                "rank_tuple": [3, 3, 1, 2],
            },
            {
                "event_id": "wi-sports",
                "title_cn": "CBA 总决赛进入抢七",
                "title_original": "CBA finals head to game seven",
                "summary_cn": "赛事进入最终决胜局。",
                "frontdoor_state": "未读",
                "main_category": "体育",
                "importance_judgement": "high",
                "rank_tuple": [3, 2, 0, 1],
            },
            {
                "event_id": "wi-ent",
                "title_cn": "某综艺公布新一季嘉宾阵容",
                "title_original": "Variety show announces new cast",
                "summary_cn": "平台发布新一季节目阵容。",
                "frontdoor_state": "未读",
                "main_category": "娱乐",
                "importance_judgement": "medium",
                "rank_tuple": [2, 2, 0, 1],
            },
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )

    assert [item["event_id"] for item in frontdoor["priority_queue"]] == ["wi-society"]
    assert {item["name"] for item in frontdoor["category_views"] if item.get("event_count")} == {"社会"}
    assert {item["suppression_reason"] for item in frontdoor["weak_signals"]} >= {"non_frontdoor_category"}


def test_frontdoor_suppresses_time_only_chinese_title_from_priority_queue():
    signal = assess_title_signal("4月27日凌晨")
    assert signal["level"] == "reject"
    assert signal["reason"] == "time_only_title"

    frontdoor = build_world_intelligence_frontdoor(
        events=[
            {
                "event_id": "wi-time",
                "title_cn": "4月27日凌晨",
                "title_original": "4月27日凌晨",
                "summary_cn": "多地出现新的公共安全通报，但标题缺少主体。",
                "frontdoor_state": "未读",
                "main_category": "社会",
                "importance_judgement": "high",
                "rank_tuple": [3, 3, 1, 3],
                "source_count": 5,
                "rough_authority_count": 2,
            },
            {
                "event_id": "wi-normal",
                "title_cn": "华北暴雨引发多地预警",
                "title_original": "Storm alerts issued across North China",
                "summary_cn": "多地启动防汛响应。",
                "frontdoor_state": "未读",
                "main_category": "社会",
                "importance_judgement": "high",
                "rank_tuple": [3, 2, 1, 2],
                "source_count": 3,
                "rough_authority_count": 1,
            },
        ],
        source_health="healthy",
        window_start="2026-04-27T00:00:00Z",
        window_end="2026-04-28T00:00:00Z",
    )

    assert [item["event_id"] for item in frontdoor["priority_queue"]] == ["wi-normal"]
    suppressed = {item["event_id"]: item for item in frontdoor["weak_signals"]}
    assert suppressed["wi-time"]["suppression_reason"] == "low_signal_frontdoor"
    assert suppressed["wi-time"]["title_signal_reason"] == "time_only_title"


def test_event_detail_returns_redirect_metadata_for_merged_tombstone(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                window_bucket_day, window_bucket_week, window_bucket_month, created_at,
                event_version, merged_into_event_id, governance_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "wi-merged",
                "processor-1",
                "story-merged",
                "2026-04-24T10:00:00Z",
                "2026-04-24T11:00:00Z",
                "旧事件",
                "Old Event",
                "已并入主事件。",
                "国际",
                "[]",
                1,
                1,
                "medium",
                "continuing",
                "",
                0.9,
                0.9,
                "[]",
                "mid",
                "[]",
                "unread",
                "fresh",
                "2026-04-24T10:00:00Z",
                "2026-04-24T10:30:00Z",
                "2026-04-24T10:30:00Z",
                "manual_merge",
                "",
                0,
                0,
                "2026-04-24",
                "2026-W17",
                "2026-04",
                "2026-04-24T10:00:00Z",
                2,
                "wi-target",
                "merged",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_event_detail_from_db

    detail = build_world_intelligence_event_detail_from_db(
        db_path,
        event_id="wi-merged",
        since_hours=24,
        now="2026-04-24T12:00:00Z",
    )

    assert detail is not None
    assert detail["event_id"] == "wi-merged"
    assert detail["redirect_to_event_id"] == "wi-target"
    assert detail["governance_state"] == "merged"


def test_frontdoor_bundle_reports_zombie_duplicate_candidates_separately(tmp_path):
    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_bundle_from_db

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-root", title_cn="主事件")
        _insert_event(conn, event_id="wi-source", title_cn="源事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_event(conn, event_id="wi-target", title_cn="目标事件", merged_into_event_id="wi-root", governance_state="merged")
        _insert_event(conn, event_id="wi-active-a", title_cn="候选事件A")
        _insert_event(conn, event_id="wi-active-b", title_cn="候选事件B")
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-zombie",
            source_event_id="wi-source",
            target_event_id="wi-target",
        )
        _insert_duplicate_candidate(
            conn,
            candidate_id="cand-active",
            source_event_id="wi-active-a",
            target_event_id="wi-active-b",
        )
        conn.commit()

    bundle = build_world_intelligence_frontdoor_bundle_from_db(
        db_path,
        since_hours=72,
        now="2026-04-15T12:00:00Z",
        limit=5,
    )

    assert bundle["summary"]["duplicate_candidate_count"] == 1
    assert bundle["summary"]["zombie_duplicate_count"] == 1
    assert bundle["merge_health"]["open_duplicate_count"] == 1
    assert bundle["merge_health"]["zombie_duplicate_count"] == 1
    assert [item["candidate_id"] for item in bundle["duplicate_candidates"]] == ["cand-active"]


def test_frontdoor_reads_current_active_events_without_latest_run_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-1",
                "processor-1",
                "story-1",
                "2026-04-14T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "开放人工智能智能体部署更新",
                "OpenAI agent update",
                "智能体协议进入更大范围部署阶段。",
                "科技",
                "[\"AI\"]",
                2,
                1,
                "high",
                "new",
                "结构性变化",
                0.9,
                0.8,
                "[\"legacy_feed\"]",
                "high",
                "[3,2,1,2]",
                "unread",
                "fresh",
                "2026-04-15T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "new_event",
                "",
                0,
                1,
                "2026-04-15",
                "2026-W16",
                "2026-04",
                "2026-04-15T08:00:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    assert frontdoor["summary"]["event_count"] == 1
    assert frontdoor["priority_queue"][0]["event_id"] == "wi-1"


def test_frontdoor_bundle_includes_recent_updates_for_each_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-1",
                "processor-1",
                "story-1",
                "2026-04-14T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "开放人工智能智能体部署更新",
                "OpenAI agent update",
                "智能体协议进入更大范围部署阶段。",
                "科技",
                "[\"AI\"]",
                2,
                1,
                "high",
                "continuing",
                "结构性变化",
                0.9,
                0.8,
                "[\"legacy_feed\"]",
                "high",
                "[3,2,1,2]",
                "read",
                "updated",
                "2026-04-14T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "2026-04-15T08:00:00Z",
                "incremental_update",
                "2026-04-14T12:00:00Z",
                1,
                1,
                "2026-04-15",
                "2026-W16",
                "2026-04",
                "2026-04-15T08:00:00Z",
            ),
        )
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
                "事件一新增进展",
                "Event one update",
                "该事件新增了一条实质性进展。",
                1,
                "[]",
                "2026-04-15T08:05:00Z",
                "continuing",
                "incremental_update",
                "high",
                "2026-04-15T08:05:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    assert frontdoor["priority_queue"][0]["event_id"] == "wi-1"
    assert frontdoor["priority_queue"][0]["recent_updates"][0]["update_id"] == "upd-1"


def test_frontdoor_from_db_normalizes_legacy_empty_primary_geo_to_world(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-world",
                "processor-1",
                "story-world",
                "2026-04-16T00:00:00Z",
                "2026-04-16T06:00:00Z",
                "法国巴黎举行全国性抗议活动",
                "Paris sees nationwide protests",
                "法国多地抗议活动继续扩大。",
                "国际",
                "[\"欧洲\"]",
                2,
                1,
                "high",
                "new",
                "欧洲局势出现新的街头动员。",
                0.91,
                0.83,
                "[\"legacy_feed\"]",
                "high",
                "[3,2,1,2]",
                "unread",
                "fresh",
                "2026-04-16T06:00:00Z",
                "2026-04-16T06:00:00Z",
                "2026-04-16T06:00:00Z",
                "new_event",
                "",
                0,
                1,
                "2026-04-16",
                "2026-W16",
                "2026-04",
                "2026-04-16T06:00:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-16T06:10:00Z",
    )
    china_frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-16T06:10:00Z",
        geo_filter="china",
    )

    assert frontdoor["summary"]["geo_distribution"]["world"] == 1
    assert frontdoor["priority_queue"][0]["primary_geo"] == "world"
    assert china_frontdoor["summary"]["event_count"] == 0


def test_frontdoor_summary_exposes_unknown_geo_count_explicitly():
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            {
                "event_id": "wi-unknown",
                "title_cn": "某地区局势仍待进一步确认",
                "summary_cn": "现有来源无法稳定定位到单一地理区域。",
                "frontdoor_state": "未读",
                "main_category": "国际",
                "importance_judgement": "medium",
                "rank_tuple": [2, 1, 0, 1],
                "primary_geo": "unknown",
            }
        ],
        source_health="healthy",
        window_start="2026-04-16T00:00:00Z",
        window_end="2026-04-16T06:00:00Z",
    )

    assert frontdoor["summary"]["geo_distribution"]["unknown"] == 1
    assert frontdoor["quality_report"]["unknown_primary_geo_count"] == 1


def test_frontdoor_from_db_reads_review_queue_chinese_fields(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_review_samples (
                sample_id, run_id, story_key, title_original, title_cn, summary_cn,
                proposed_main_category, proposed_topic_tags_json, classification_confidence, reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "sample-1",
                "run-1",
                "story-1",
                "OpenAI expands agent rollout",
                "OpenAI 扩大智能体部署",
                "该样本仍需人工确认分类，但不应继续向前台暴露英文原题。",
                "科技",
                "[\"AI\"]",
                0.41,
                "classification_confidence_low",
                "2026-04-15T08:05:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    assert frontdoor["classification_review_queue"][0]["title_cn"] == "OpenAI 扩大智能体部署"
    assert frontdoor["classification_review_queue"][0]["summary_cn"].startswith("该样本仍需人工确认分类")


def test_frontdoor_bundle_promotes_turning_update_to_current_theme_and_overview(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-2",
                "processor-2",
                "story-2",
                "2026-04-16T00:00:00Z",
                "2026-04-16T04:00:00Z",
                "特朗普称战争迫近",
                "Trump says war close to over",
                "中东局势正在快速升级并进入新阶段。",
                "军事冲突",
                "[\"中东\"]",
                3,
                1,
                "high",
                "turning",
                "局势升级进入新阶段",
                0.95,
                0.9,
                "[\"legacy_feed\"]",
                "high",
                "[3,3,1,3]",
                "unread",
                "fresh",
                "2026-04-16T00:00:00Z",
                "2026-04-16T04:00:00Z",
                "2026-04-16T04:00:00Z",
                "turning_update",
                "",
                0,
                1,
                "2026-04-16",
                "2026-W16",
                "2026-04",
                "2026-04-16T04:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "upd-turn",
                "wi-2",
                "story-2",
                "turning_update",
                "美伊战争爆发",
                "War begins",
                "冲突已经从威慑阶段升级为实际交战。",
                2,
                "[]",
                "2026-04-16T03:30:00Z",
                "turning",
                "turning_update",
                "high",
                "2026-04-16T03:30:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-16T04:10:00Z",
    )

    event = frontdoor["priority_queue"][0]
    assert event["current_theme_title"] == "美伊战争爆发"
    assert event["event_overview"] == "冲突已经从威慑阶段升级为实际交战。"
    assert event["timeline_updates"][0]["update_id"] == "upd-turn"


def test_event_detail_reads_full_thread_updates_instead_of_frontdoor_slice(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-thread",
                "processor-1",
                "story-thread",
                "2026-04-10T00:00:00Z",
                "2026-04-16T04:00:00Z",
                "美伊局势持续升级",
                "US-Iran confrontation deepens",
                "海湾局势持续紧张。",
                "军事",
                "[\"中东\"]",
                5,
                2,
                "high",
                "continuing",
                "持续影响地区局势",
                0.95,
                0.90,
                "[\"legacy_feed\"]",
                "high",
                "[3,5,2,2]",
                "unread",
                "fresh",
                "2026-04-10T00:00:00Z",
                "2026-04-16T04:00:00Z",
                "2026-04-16T04:00:00Z",
                "incremental_update",
                "",
                0,
                1,
                "2026-04-16",
                "2026-W16",
                "2026-04",
                "2026-04-16T04:00:00Z",
            ),
        )
        for index in range(5):
            conn.execute(
                """
                INSERT INTO world_intel_event_updates (
                    update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                    source_count, sources_json, published_at, continuity_state, material_update_reason,
                    importance_judgement, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"upd-{index}",
                    "wi-thread",
                    "story-thread",
                    "incremental_update",
                    f"第{index}轮阶段进展",
                    f"Update {index}",
                    f"这是第{index}轮线程进展的中文摘要。",
                    1,
                    "[]",
                    f"2026-04-1{index}T00:00:00Z",
                    "continuing",
                    "incremental_update",
                    "high",
                    f"2026-04-1{index}T00:00:00Z",
                ),
            )
        conn.commit()

    from services.app.world_intelligence_frontdoor import (
        build_world_intelligence_event_detail_from_db,
        build_world_intelligence_frontdoor_from_db,
    )

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-16T04:10:00Z",
    )
    detail = build_world_intelligence_event_detail_from_db(
        db_path,
        event_id="wi-thread",
        since_hours=24,
        now="2026-04-16T04:10:00Z",
    )

    assert len(frontdoor["priority_queue"][0]["timeline_updates"]) == 3
    assert detail is not None
    assert len(detail["recent_updates"]) == 5
    assert detail["recent_updates"][-1]["update_id"] == "upd-0"


def test_frontdoor_prefers_authority_source_as_primary_link(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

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
                "wi-link",
                "processor-1",
                "story-link",
                "2026-04-15T00:00:00Z",
                "2026-04-16T00:00:00Z",
                "美伊局势更新",
                "US-Iran update",
                "地区局势仍在持续升级并扩散影响。",
                "国际",
                "[\"中东\"]",
                2,
                1,
                "high",
                "continuing",
                "持续影响地区局势",
                0.95,
                0.90,
                "[\"legacy_feed\"]",
                "high",
                "[3,2,1,2]",
                "unread",
                "fresh",
                "2026-04-15T00:00:00Z",
                "2026-04-16T00:00:00Z",
                "2026-04-16T00:00:00Z",
                "incremental_update",
                "",
                0,
                1,
                "2026-04-16",
                "2026-W16",
                "2026-04",
                "2026-04-16T00:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (event_id, publisher, url, source_type, published_at, title_original)
            VALUES (?, ?, ?, ?, ?, ?), (?, ?, ?, ?, ?, ?)
            """,
            (
                "wi-link",
                "Random Blog",
                "https://example.com/random",
                "legacy_feed",
                "2026-04-16T00:10:00Z",
                "Random blog take",
                "wi-link",
                "Reuters",
                "https://example.com/reuters",
                "legacy_feed",
                "2026-04-15T23:50:00Z",
                "Reuters confirmation",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_from_db

    frontdoor = build_world_intelligence_frontdoor_from_db(
        db_path,
        since_hours=24,
        now="2026-04-16T00:20:00Z",
    )
    event = frontdoor["priority_queue"][0]

    assert event["sources"][0]["publisher"] == "Reuters"
    assert event["sources"][0]["url"] == "https://example.com/reuters"


def test_build_hotlist_status_bundle_summarizes_freshness_sites_anomalies_and_samples(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO frontdoor_hotlist_fetch_runs (
                run_id, batch_id, source_name, status, item_count, inserted_count, started_at, finished_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-ok",
                "batch-ok",
                "cn-hotlist",
                "ok",
                2,
                2,
                "2026-04-28T09:58:00Z",
                "2026-04-28T10:00:00Z",
                json.dumps({"sites": ["澎湃", "新浪新闻"]}, ensure_ascii=False),
            ),
        )
        conn.execute(
            """
            INSERT INTO frontdoor_hotlist_fetch_runs (
                run_id, batch_id, source_name, status, item_count, inserted_count, started_at, finished_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-failed",
                "batch-failed",
                "cn-hotlist",
                "failed",
                0,
                0,
                "2026-04-28T08:58:00Z",
                "2026-04-28T09:00:00Z",
                json.dumps({"error": "upstream timeout"}, ensure_ascii=False),
            ),
        )
        conn.executemany(
            """
            INSERT INTO frontdoor_hotlist_items (
                source_name, source_item_id, batch_id, title_original, publisher, url,
                published_at, fetched_at, platform_title, hotlist_type, rank, hot_score, raw_payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "cn-hotlist",
                    "item-1",
                    "batch-ok",
                    "OpenAI 发布新模型",
                    "澎湃",
                    "https://example.com/1",
                    "2026-04-28T09:50:00Z",
                    "2026-04-28T10:00:00Z",
                    "澎湃",
                    "news",
                    1,
                    "980w",
                    json.dumps({"platform": "thepaper"}, ensure_ascii=False),
                ),
                (
                    "cn-hotlist",
                    "item-2",
                    "batch-ok",
                    "美国大选最新民调",
                    "新浪新闻",
                    "https://example.com/2",
                    "2026-04-28T09:51:00Z",
                    "2026-04-28T10:00:00Z",
                    "新浪新闻",
                    "news",
                    2,
                    "640w",
                    json.dumps({"platform": "sina-news"}, ensure_ascii=False),
                ),
            ],
        )
        conn.commit()

    from services.app.world_intelligence_hotlist_projection import build_hotlist_status_bundle

    payload = build_hotlist_status_bundle(
        db_path,
        limit=2,
        now="2026-04-28T10:10:00Z",
    )

    assert payload["status"] == "ok"
    assert payload["surface"] == "hotlist_status"
    assert payload["write_mode"] == "read_only"
    assert payload["summary"]["freshness_state"] == "fresh"
    assert payload["summary"]["item_count"] == 2
    assert payload["summary"]["source_site_count"] == 2
    assert payload["summary"]["anomaly_count"] == 1
    assert {item["site_name"] for item in payload["source_sites"]} == {"澎湃", "新浪新闻"}
    assert payload["recent_samples"][0]["title_original"] == "OpenAI 发布新模型"
    assert payload["anomalies"][0]["status"] == "failed"
    assert payload["anomalies"][0]["reason"] == "upstream timeout"


def test_build_hotlist_status_bundle_missing_db_returns_unavailable_without_creating_file(tmp_path):
    db_path = tmp_path / "missing-hotlist.db"

    from services.app.world_intelligence_hotlist_projection import build_hotlist_status_bundle

    payload = build_hotlist_status_bundle(str(db_path), limit=2)

    assert payload["status"] == "unavailable"
    assert payload["reason"] == "world_intelligence_db_not_initialized"
    assert payload["write_mode"] == "read_only"
    assert payload["summary"]["item_count"] == 0
    assert payload["recent_samples"] == []
    assert not db_path.exists()


def test_build_world_intelligence_frontdoor_bundle_from_db_summarizes_mainline_queue_and_merge_health(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO world_intel_raw_items (
                source_name, source_item_id, run_id, batch_id, source_type, url, domain, story_key,
                title_original, snippet_original, publisher, language, published_at, fetched_at,
                process_state, process_attempts, claimed_at, claimed_by, processed_at, processor_run_id,
                last_error, raw_payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', '', '', '{}')
            """,
            [
                (
                    "legacy_feed",
                    "raw-1",
                    "run-1",
                    "batch-1",
                    "legacy_feed",
                    "https://example.com/raw-1",
                    "example.com",
                    "story-a",
                    "raw a",
                    "",
                    "Reuters",
                    "zh",
                    "2026-04-28T08:00:00Z",
                    "2026-04-28T08:05:00Z",
                    "pending",
                    0,
                ),
                (
                    "legacy_feed",
                    "raw-2",
                    "run-1",
                    "batch-1",
                    "legacy_feed",
                    "https://example.com/raw-2",
                    "example.com",
                    "story-b",
                    "raw b",
                    "",
                    "AP",
                    "zh",
                    "2026-04-28T08:10:00Z",
                    "2026-04-28T08:15:00Z",
                    "processed",
                    1,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
                attention_state, first_seen_at, last_seen_at, last_material_update_at,
                material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, created_at,
                event_version, merged_into_event_id, governance_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "wi-stable",
                    "run-1",
                    "story-a",
                    "2026-04-28T08:00:00Z",
                    "2026-04-28T10:00:00Z",
                    "OpenAI 扩大企业部署",
                    "OpenAI expands enterprise rollout",
                    "AI 智能体继续扩张。",
                    "科技",
                    "[\"AI\"]",
                    3,
                    1,
                    "high",
                    "continuing",
                    "结构性推进",
                    0.95,
                    0.88,
                    "[\"legacy_feed\"]",
                    "high",
                    "[3,2,1,2]",
                    "unread",
                    "fresh",
                    "2026-04-28T08:00:00Z",
                    "2026-04-28T09:40:00Z",
                    "2026-04-28T09:40:00Z",
                    "new_event",
                    "",
                    0,
                    1,
                    "2026-04-28",
                    "2026-W18",
                    "2026-04",
                    "2026-04-28T08:00:00Z",
                    1,
                    "",
                    "stable",
                ),
                (
                    "wi-provisional",
                    "run-1",
                    "story-b",
                    "2026-04-28T08:00:00Z",
                    "2026-04-28T10:00:00Z",
                    "美联储维持利率不变",
                    "Fed keeps rates unchanged",
                    "市场等待后续指引。",
                    "经济",
                    "[\"Fed\"]",
                    2,
                    1,
                    "high",
                    "continuing",
                    "宏观政策仍有变化空间",
                    0.91,
                    0.81,
                    "[\"legacy_feed\"]",
                    "high",
                    "[3,1,1,1]",
                    "read",
                    "updated",
                    "2026-04-28T08:10:00Z",
                    "2026-04-28T09:50:00Z",
                    "2026-04-28T09:50:00Z",
                    "incremental_update",
                    "2026-04-28T09:50:00Z",
                    1,
                    1,
                    "2026-04-28",
                    "2026-W18",
                    "2026-04",
                    "2026-04-28T08:10:00Z",
                    1,
                    "",
                    "provisional",
                ),
                (
                    "wi-merged",
                    "run-1",
                    "story-c",
                    "2026-04-28T08:00:00Z",
                    "2026-04-28T10:00:00Z",
                    "旧事件",
                    "Old event",
                    "已并入主线。",
                    "国际",
                    "[]",
                    1,
                    1,
                    "medium",
                    "continuing",
                    "",
                    0.7,
                    0.7,
                    "[\"legacy_feed\"]",
                    "mid",
                    "[1,1,0,0]",
                    "read",
                    "settled",
                    "2026-04-28T08:20:00Z",
                    "2026-04-28T08:40:00Z",
                    "2026-04-28T08:40:00Z",
                    "manual_merge",
                    "2026-04-28T08:40:00Z",
                    1,
                    0,
                    "2026-04-28",
                    "2026-W18",
                    "2026-04",
                    "2026-04-28T08:20:00Z",
                    2,
                    "wi-stable",
                    "merged",
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cand-1",
                "wi-provisional",
                "wi-stable",
                0.93,
                json.dumps({"reason": "title overlap"}, ensure_ascii=False),
                "open",
                "2026-04-28T09:00:00Z",
                "2026-04-28T09:01:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_suggestions (
                suggestion_id, subject_type, subject_id, recommended_action, reason, source_refs_json,
                status, generator, model_version, input_hash, output_hash, created_at, updated_at, operator_action_json
            ) VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?, ?, '{}')
            """,
            (
                "sugg-1",
                "duplicate_candidate",
                "cand-1",
                "merge",
                "高相似度重复候选",
                "suggested",
                "baseline",
                "",
                "input-1",
                "output-1",
                "2026-04-28T09:05:00Z",
                "2026-04-28T09:05:00Z",
            ),
        )
        conn.executemany(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status, attempt_count,
                next_retry_at, cooldown_until, claimed_by, claimed_at, last_error, idempotency_key,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, '{}', ?, 0, '', '', '', '', '', '', ?, ?)
            """,
            [
                (
                    "job-pending",
                    "merge",
                    "story-b",
                    "wi-provisional",
                    "pending",
                    "2026-04-28T09:10:00Z",
                    "2026-04-28T09:10:00Z",
                ),
                (
                    "job-dead",
                    "merge",
                    "story-b",
                    "wi-provisional",
                    "dead_letter",
                    "2026-04-28T09:20:00Z",
                    "2026-04-28T09:20:00Z",
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO world_intel_manual_corrections (
                correction_id, operation_type, source_event_id, target_event_id, source_title, target_title,
                source_story_key, target_story_key, operator, created_at, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "corr-1",
                "merge",
                "wi-older",
                "wi-stable",
                "旧标题",
                "OpenAI 扩大企业部署",
                "story-old",
                "story-a",
                "operator",
                "2026-04-28T09:30:00Z",
                "manual merge",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_bundle_from_db

    payload = build_world_intelligence_frontdoor_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-28T10:10:00Z",
        limit=5,
    )

    assert payload["status"] == "ok"
    assert payload["surface"] == "world_intelligence_frontdoor"
    assert payload["write_mode"] == "read_only"
    assert payload["summary"]["raw_item_count"] == 2
    assert payload["summary"]["event_count"] == 3
    assert payload["summary"]["stable_count"] == 1
    assert payload["summary"]["provisional_count"] == 1
    assert payload["summary"]["merged_count"] == 1
    assert payload["summary"]["duplicate_candidate_count"] == 1
    assert payload["summary"]["suggestion_count"] == 1
    assert payload["summary"]["followup_count"] == len(payload["followup_queue"])
    assert payload["summary"]["watch_count"] == len(payload["watch_queue"])
    assert payload["worker_backlog"]["pending_count"] == 1
    assert payload["worker_backlog"]["dead_letter_count"] == 1
    assert payload["latest_high_value_events"][0]["event_id"] == "wi-provisional"
    assert payload["duplicate_candidates"][0]["candidate_id"] == "cand-1"
    assert payload["suggestions"][0]["suggestion_id"] == "sugg-1"
    assert payload["merge_health"]["recent_manual_merge_count"] == 1


def test_build_world_intelligence_frontdoor_bundle_from_db_summary_counts_follow_returned_queues(monkeypatch):
    from services.app import world_intelligence_frontdoor as frontdoor_module

    monkeypatch.setattr(
        frontdoor_module,
        "build_world_intelligence_frontdoor_from_db",
        lambda db_path, since_hours=24, now=None, geo_filter="", category_filter="": {
            "status": "ok",
            "window": {"start": "2026-04-28T00:00:00Z", "end": "2026-04-28T23:59:59Z"},
            "top_events": [],
            "priority_queue": [],
            "category_views": [],
            "read_archive": [],
            "followup_queue": [
                {"event_id": "wi-follow-1", "title_cn": "持续关注-1", "frontdoor_state": "已读", "source_count": 6},
                {"event_id": "wi-follow-2", "title_cn": "持续关注-2", "frontdoor_state": "已读", "source_count": 5},
                {"event_id": "wi-follow-3", "title_cn": "持续关注-3", "frontdoor_state": "已读", "source_count": 4},
            ],
            "watch_queue": [
                {"event_id": "wi-watch-1", "title_cn": "待观察-1", "frontdoor_state": "未读", "source_count": 1},
                {"event_id": "wi-watch-2", "title_cn": "待观察-2", "frontdoor_state": "增量", "source_count": 1},
                {"event_id": "wi-watch-3", "title_cn": "待观察-3", "frontdoor_state": "未读", "source_count": 1},
            ],
            "category_views_compact": [],
        },
    )
    monkeypatch.setattr(
        frontdoor_module,
        "_load_frontdoor_bundle_summary",
        lambda db_path: {
            "raw_item_count": 8,
            "event_count": 6,
            "stable_count": 4,
            "provisional_count": 1,
            "merged_count": 1,
            "duplicate_candidate_count": 0,
            "suggestion_count": 0,
        },
    )
    monkeypatch.setattr(frontdoor_module, "list_world_intel_duplicate_candidates", lambda db_path, status="open", limit=5, **kwargs: [])
    monkeypatch.setattr(
        frontdoor_module,
        "inspect_world_intel_duplicate_candidate_reconciliation",
        lambda db_path: {"status": "ok", "open_duplicate_count": 0, "active_open_duplicate_count": 0, "zombie_duplicate_count": 0},
    )
    monkeypatch.setattr(frontdoor_module, "list_governance_suggestions", lambda db_path, status="suggested", limit=5: [])
    monkeypatch.setattr(frontdoor_module, "_load_worker_backlog", lambda db_path: {"pending_count": 0, "claimed_count": 0, "dead_letter_count": 0})
    monkeypatch.setattr(frontdoor_module, "_count_recent_manual_merges", lambda db_path: 0)

    payload = frontdoor_module.build_world_intelligence_frontdoor_bundle_from_db("/tmp/fact.db", limit=2)

    assert [item["event_id"] for item in payload["followup_queue"]] == ["wi-follow-1", "wi-follow-2"]
    assert [item["event_id"] for item in payload["watch_queue"]] == ["wi-watch-1", "wi-watch-2"]
    assert payload["summary"]["followup_count"] == 2
    assert payload["summary"]["watch_count"] == 2


def test_build_world_intelligence_frontdoor_bundle_missing_db_returns_unavailable_without_creating_file(tmp_path):
    db_path = tmp_path / "missing-frontdoor.db"

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_bundle_from_db

    payload = build_world_intelligence_frontdoor_bundle_from_db(str(db_path), since_hours=24, limit=3)

    assert payload["status"] == "unavailable"
    assert payload["reason"] == "world_intelligence_db_not_initialized"
    assert payload["write_mode"] == "read_only"
    assert payload["summary"]["event_count"] == 0
    assert payload["summary"]["followup_count"] == 0
    assert payload["summary"]["watch_count"] == 0
    assert payload["duplicate_candidates"] == []
    assert not db_path.exists()


def test_build_world_intelligence_frontdoor_bundle_empty_db_returns_degraded_without_creating_schema(tmp_path):
    db_path = tmp_path / "empty-frontdoor.db"
    sqlite3.connect(db_path).close()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_frontdoor_bundle_from_db

    payload = build_world_intelligence_frontdoor_bundle_from_db(str(db_path), since_hours=24, limit=3)

    assert payload["status"] == "degraded"
    assert payload["reason"] == "world_intelligence_schema_not_ready"
    assert payload["write_mode"] == "read_only"
    assert payload["summary"]["followup_count"] == 0
    assert payload["summary"]["watch_count"] == 0
    with sqlite3.connect(db_path) as conn:
        table_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name LIKE 'world_intel_%'"
        ).fetchone()[0]
    assert table_count == 0


def _seed_event(conn: sqlite3.Connection, event_id: str, *, title: str = "测试事件") -> None:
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
            event_id, "run-x", f"key-{event_id}",
            "2026-04-10T00:00:00Z", "2026-04-16T04:00:00Z",
            title, title,
            "摘要。", "国际", "[]", 3, 1, "high", "continuing", "测试", 0.9, 0.9,
            "[]", "high", "[3,3,1,1]", "unread", "fresh",
            "2026-04-10T00:00:00Z", "2026-04-16T04:00:00Z", "2026-04-16T04:00:00Z",
            "incremental_update", "", 0, 1,
            "2026-04-16", "2026-W16", "2026-04", "2026-04-16T04:00:00Z",
        ),
    )


def test_event_detail_includes_duplicate_candidates_and_governance_suggestions(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        _seed_event(conn, "wi-main", title="主线事件")
        _seed_event(conn, "wi-other", title="疑似重复事件")
        # Direct insert duplicate candidate (refresh_world_intel_duplicate_candidates also works,
        # but bypasses scoring threshold complexity for a focused unit test).
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cand-1", "wi-main", "wi-other", 0.85,
                json.dumps({"title_similarity": 0.9}),
                "open", "2026-04-16T03:00:00Z", "2026-04-16T03:00:00Z",
            ),
        )
        conn.commit()

    from services.app.world_intelligence_governance_suggestions import record_governance_suggestion
    record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id="cand-1",
        recommended_action="merge",
        reason="标题与时间窗高度重合",
        generator="rule_v1",
        model_version="2026.04",
    )

    from services.app.world_intelligence_frontdoor import build_world_intelligence_event_detail_from_db

    detail = build_world_intelligence_event_detail_from_db(
        db_path, event_id="wi-main", since_hours=24, now="2026-04-16T04:10:00Z"
    )

    assert detail is not None
    candidates = detail.get("duplicate_candidates")
    assert isinstance(candidates, list) and len(candidates) == 1
    assert candidates[0]["candidate_id"] == "cand-1"
    assert candidates[0]["source_event_id"] == "wi-main"
    assert candidates[0]["target_event_id"] == "wi-other"

    suggestions = detail.get("governance_suggestions")
    assert isinstance(suggestions, list) and len(suggestions) == 1
    assert suggestions[0]["subject_id"] == "cand-1"
    assert suggestions[0]["recommended_action"] == "merge"
    assert suggestions[0]["status"] == "suggested"


def test_event_detail_returns_empty_lists_when_no_duplicate_candidates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _seed_event(conn, "wi-solo", title="孤立事件")
        conn.commit()

    from services.app.world_intelligence_frontdoor import build_world_intelligence_event_detail_from_db

    detail = build_world_intelligence_event_detail_from_db(
        db_path, event_id="wi-solo", since_hours=24, now="2026-04-16T04:10:00Z"
    )

    assert detail is not None
    assert detail.get("duplicate_candidates") == []
    assert detail.get("governance_suggestions") == []


def _wi_event(event_id: str, **overrides) -> dict:
    base = {
        "event_id": event_id,
        "title_cn": f"事件-{event_id}",
        "frontdoor_state": "未读",
        "main_category": "国际",
        "importance_judgement": "high",
        "rank_tuple": [3, 1, 0, 0],
        "source_count": 1,
        "rough_authority_count": 0,
        "sources": [],
    }
    base.update(overrides)
    return base


def test_event_is_marked_followup_worthy_when_source_count_high():
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            # 已读 + 高来源 → 进入 followup_queue
            _wi_event(
                "wi-multi-source",
                frontdoor_state="已读",
                source_count=8,
                rank_tuple=[3, 8, 0, 0],
            ),
            _wi_event("wi-solo", source_count=1),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    by_id_priority = {e["event_id"]: e for e in frontdoor["priority_queue"]}
    by_id_archive = {e["event_id"]: e for e in frontdoor["read_archive"]}
    # is_followup_worthy 注解和 frontdoor_state 无关
    assert by_id_archive["wi-multi-source"].get("is_followup_worthy") is True
    assert by_id_priority["wi-solo"].get("is_followup_worthy") is False
    follow_ids = [e["event_id"] for e in frontdoor.get("followup_queue") or []]
    assert "wi-multi-source" in follow_ids
    assert "wi-solo" not in follow_ids


def test_followup_queue_excludes_unread_high_signal_events():
    """未读高信号事件已经在未读队列里显示，不应再重复出现在持续关注。"""
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            _wi_event(
                "wi-unread-hot",
                frontdoor_state="未读",
                source_count=9,
                rank_tuple=[3, 9, 0, 0],
            ),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    follow_ids = [e["event_id"] for e in frontdoor.get("followup_queue") or []]
    assert "wi-unread-hot" not in follow_ids


def test_followup_queue_keeps_read_events_with_high_signal():
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            _wi_event(
                "wi-read-but-hot",
                frontdoor_state="已读",
                source_count=9,
                rank_tuple=[3, 9, 0, 0],
            ),
            _wi_event("wi-fresh", source_count=2),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    follow_ids = [e["event_id"] for e in frontdoor.get("followup_queue") or []]
    assert "wi-read-but-hot" in follow_ids


def test_priority_queue_ranks_events_with_more_timeline_updates_higher():
    many_updates = [
        {"detected_at": "2026-04-13T0%d:00:00Z" % i, "title_cn": "更新%d" % i, "summary_cn": "事态推进%d" % i}
        for i in range(1, 6)
    ]
    # 让"忙碌"事件的 event_id 字典序在后；如果排序仅靠 event_id 兜底，
    # wi-zzz-busy 应排在 wi-aaa-quiet 之后。timeline_updates 真正参与排序时，
    # busy 才会因增量数高于 quiet 而排在前面。
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            _wi_event(
                "wi-zzz-busy",
                source_count=3,
                rank_tuple=[3, 3, 0, 0],
                recent_updates=many_updates,
            ),
            _wi_event("wi-aaa-quiet", source_count=3, rank_tuple=[3, 3, 0, 0]),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    ids = [e["event_id"] for e in frontdoor["priority_queue"]]
    assert ids.index("wi-zzz-busy") < ids.index("wi-aaa-quiet")


def test_top_events_ranks_events_with_more_timeline_updates_higher():
    many_updates = [
        {"detected_at": "2026-04-13T0%d:00:00Z" % i, "title_cn": "更新%d" % i, "summary_cn": "事态推进%d" % i}
        for i in range(1, 6)
    ]
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            _wi_event(
                "wi-zzz-busy",
                source_count=3,
                rank_tuple=[3, 3, 0, 0],
                recent_updates=many_updates,
                main_category="国际",
            ),
            _wi_event(
                "wi-aaa-quiet",
                source_count=3,
                rank_tuple=[3, 3, 0, 0],
                main_category="国际",
            ),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    assert [event["event_id"] for event in frontdoor["top_events"][:2]] == ["wi-zzz-busy", "wi-aaa-quiet"]


def test_category_view_ranks_events_with_more_timeline_updates_higher():
    many_updates = [
        {"detected_at": "2026-04-13T0%d:00:00Z" % i, "title_cn": "更新%d" % i, "summary_cn": "事态推进%d" % i}
        for i in range(1, 6)
    ]
    frontdoor = build_world_intelligence_frontdoor(
        events=[
            _wi_event(
                "wi-zzz-busy",
                source_count=3,
                rank_tuple=[3, 3, 0, 0],
                recent_updates=many_updates,
                main_category="国际",
            ),
            _wi_event(
                "wi-aaa-quiet",
                source_count=3,
                rank_tuple=[3, 3, 0, 0],
                main_category="国际",
            ),
        ],
        source_health="healthy",
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )
    international = next(item for item in frontdoor["category_views"] if item["name"] == "国际")
    assert [event["event_id"] for event in international["events"][:2]] == ["wi-zzz-busy", "wi-aaa-quiet"]
