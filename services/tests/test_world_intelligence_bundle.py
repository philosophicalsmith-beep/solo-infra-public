from __future__ import annotations

import sqlite3

from services.app import world_intelligence_bundle as bundle_module
from services.app import world_intelligence_config
from services.app.world_intelligence_bundle import (
    build_world_intelligence_bundle,
    build_world_intelligence_bundle_from_db,
    load_world_intelligence_event_detail_from_db,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_world_intelligence_config_exposes_main_categories_and_thresholds():
    assert world_intelligence_config.MAIN_CATEGORIES == (
        "政治",
        "国际",
        "军事",
        "经济",
        "科技",
        "社会",
        "文化",
        "娱乐",
        "体育",
    )
    assert world_intelligence_config.CLASSIFICATION_CONFIDENCE_THRESHOLD == 0.7
    assert world_intelligence_config.SOURCE_HEALTH_THRESHOLD_RATIO == 0.3
    assert world_intelligence_config.MODEL_MERGE_DECISION_BUDGET == 30
    # Core publishers must be present; set may be larger after expansion
    assert {"Reuters", "Associated Press", "BBC"}.issubset(
        world_intelligence_config.ROUGH_AUTHORITY_PUBLISHERS
    )


def test_build_world_intelligence_bundle_groups_events_by_main_category():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-1",
                "title_cn": "OpenAI 发布新 Agent 协议",
                "title_original": "OpenAI launches new agent tooling",
                "summary_cn": "Agent protocol 进入正式产品面。",
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "rank_bucket": "high",
                "continuity_state": "new",
                "sources": [{"publisher": "Reuters", "url": "https://example.com/a"}],
                "source_count": 1,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "why_included": "技术平台结构性变化",
            }
        ],
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
    )

    assert bundle["headline"]
    assert bundle["categories"][0]["name"] == "科技"
    assert bundle["categories"][0]["events"][0]["event_id"] == "wi-1"
    assert "quality_report" in bundle
    assert "classification_review_queue" in bundle


def test_build_world_intelligence_bundle_dedupes_with_category_bounded_comparisons(monkeypatch):
    comparisons = {"count": 0}

    def _counting_duplicate(left, right, *, shared_keywords=None):
        comparisons["count"] += 1
        return False

    monkeypatch.setattr(bundle_module, "_is_frontdoor_near_duplicate_from_context", _counting_duplicate)
    categories = ["国际", "政治", "经济", "科技", "军事"]
    events = [
        {
            "event_id": f"wi-{idx}",
            "title_cn": f"{categories[idx % len(categories)]}政策第{idx}轮进入正式谈判阶段",
            "title_original": f"policy round {idx}",
            "summary_cn": f"第{idx}条事件已经形成明确中文摘要，适合进入前台列表。",
            "main_category": categories[idx % len(categories)],
            "topic_tags": [categories[idx % len(categories)], f"议题{idx}"],
            "source_count": 3,
            "rough_authority_count": 1,
            "importance_judgement": "high",
            "rank_tuple": [3, 2, 1, 1],
            "frontdoor_state": "未读",
        }
        for idx in range(50)
    ]

    bundle = build_world_intelligence_bundle(
        events=events,
        window_start="2026-04-29T00:00:00Z",
        window_end="2026-04-29T06:00:00Z",
    )

    assert bundle["summary"]["event_count"] == 50
    assert comparisons["count"] < 400


def test_build_world_intelligence_bundle_can_limit_heavy_watch_and_weak_lists():
    events = [
        {
            "event_id": f"wi-watch-{idx}",
            "title_cn": f"观察事件{idx}仍需等待更多来源",
            "title_original": f"watch event {idx}",
            "summary_cn": f"第{idx}条弱信号事件已经落库，但仍等待更多独立来源确认。",
            "main_category": "国际",
            "topic_tags": [f"观察{idx}"],
            "source_count": 1,
            "rough_authority_count": 0,
            "importance_judgement": "low",
            "rank_tuple": [1, 1, 0, 0],
            "frontdoor_state": "未读",
        }
        for idx in range(8)
    ]

    bundle = build_world_intelligence_bundle(
        events=events,
        window_start="2026-04-29T00:00:00Z",
        window_end="2026-04-29T06:00:00Z",
        classification_review_queue=[{"story_key": f"review-{idx}"} for idx in range(5)],
        watch_queue_limit=3,
        weak_signal_limit=2,
    )

    assert bundle["summary"]["event_count"] == 8
    assert len(bundle["watch_queue"]) == 3
    assert len(bundle["weak_signals"]) == 2


def test_build_world_intelligence_bundle_exposes_frontdoor_followup_watch_and_compact_categories():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-follow",
                "title_cn": "中东停火谈判持续推进",
                "title_original": "Ceasefire talks continue",
                "summary_cn": "多方继续围绕停火方案谈判，后续仍需持续关注。",
                "main_category": "国际",
                "topic_tags": ["停火"],
                "source_count": 7,
                "rough_authority_count": 2,
                "importance_judgement": "high",
                "rank_tuple": [3, 5, 2, 2],
                "frontdoor_state": "已读",
            },
            {
                "event_id": "wi-watch",
                "title_cn": "某地区政策传闻等待确认",
                "title_original": "Policy rumor awaits confirmation",
                "summary_cn": "该事项已有初步报道，但仍缺少足够独立来源确认。",
                "main_category": "政治",
                "topic_tags": ["政策"],
                "source_count": 1,
                "rough_authority_count": 0,
                "importance_judgement": "low",
                "rank_tuple": [1, 1, 0, 0],
                "frontdoor_state": "未读",
            },
        ],
        window_start="2026-04-29T00:00:00Z",
        window_end="2026-04-29T06:00:00Z",
    )

    assert bundle["summary"]["followup_count"] == 1
    assert bundle["summary"]["watch_count"] == 1
    assert bundle["followup_queue"][0]["event_id"] == "wi-follow"
    assert bundle["watch_queue"][0]["event_id"] == "wi-watch"
    compact_by_category = {item["name"]: item for item in bundle["category_views_compact"]}
    assert compact_by_category["国际"]["events"][0]["event_id"] == "wi-follow"
    assert compact_by_category["政治"]["events"][0]["event_id"] == "wi-watch"


def test_build_world_intelligence_bundle_keeps_window_and_active_unread_counts_separate():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-1",
                "title_cn": "OpenAI 发布新 Agent 协议",
                "title_original": "OpenAI launches new agent tooling",
                "summary_cn": "Agent protocol 进入正式产品面。",
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "rank_bucket": "high",
                "rank_tuple": [3, 2, 1, 2],
                "continuity_state": "new",
                "sources": [{"publisher": "Reuters", "url": "https://example.com/a"}],
                "source_count": 1,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "why_included": "技术平台结构性变化",
                "frontdoor_state": "未读",
            }
        ],
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
        active_unread_count=7,
    )

    assert bundle["summary"]["unread_count"] == 1
    assert bundle["summary"]["active_unread_count"] == 7


def test_build_world_intelligence_bundle_marks_possible_coverage_gap_for_empty_category():
    bundle = build_world_intelligence_bundle(
        events=[],
        window_start="2026-04-13T00:00:00Z",
        window_end="2026-04-14T00:00:00Z",
        source_health="degraded_source",
    )

    assert bundle["quality_report"]["source_health"] == "degraded_source"
    assert bundle["quality_report"]["coverage_status_by_category"]["政治"] == "possibly_coverage_gap"


def test_build_world_intelligence_bundle_from_db_batches_source_loading(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        for index in range(2):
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
                    f"wi-{index}",
                    "processor-1",
                    f"story-{index}",
                    "2026-04-14T08:00:00Z",
                    "2026-04-15T08:00:00Z",
                        "世界科技事件甲" if index == 0 else "世界科技事件乙",
                        f"Event {index}",
                        "这是一条能够通过正式前台质量门的自然中文摘要内容甲。" if index == 0 else "这是一条能够通过正式前台质量门的自然中文摘要内容乙。",
                    "科技",
                    "[\"AI\"]",
                    1,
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
            conn.execute(
                """
                INSERT INTO world_intel_event_sources (
                    event_id, publisher, url, source_type, published_at, title_original
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"wi-{index}",
                    "Reuters",
                    f"https://example.com/{index}",
                    "legacy_feed",
                    "2026-04-15T08:00:00Z",
                    f"Event {index}",
                ),
            )
        conn.commit()

    import services.app.world_intelligence_bundle as bundle_module

    source_query_count = {"count": 0}
    original_connect = bundle_module.sqlite3.connect

    class _CountingConnection:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, parameters=()):
            if "FROM world_intel_event_sources" in str(sql):
                source_query_count["count"] += 1
            return self._inner.execute(sql, parameters)

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    monkeypatch.setattr(
        bundle_module.sqlite3,
        "connect",
        lambda *args, **kwargs: _CountingConnection(original_connect(*args, **kwargs)),
    )

    payload = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    assert payload["summary"]["active_unread_count"] == 2
    assert payload["summary"]["event_count"] >= 1
    assert source_query_count == {"count": 1}


def test_build_world_intelligence_bundle_from_db_trust_uses_actual_source_rows(tmp_path):
    """列表页 trust snapshot 不能用 events.source_count 伪装多源确认。"""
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
                governance_state
            ) VALUES (
                'wi-source-mismatch', 'processor-1', 'story-source-mismatch',
                '2026-04-14T08:00:00Z', '2026-04-15T08:00:00Z',
                '全球人工智能监管框架进入实质谈判阶段',
                'Global AI regulation talks advance',
                '多国监管机构围绕人工智能风险治理展开正式谈判，后续将影响平台合规路径。',
                '科技', '["AI"]', 2, 1, 'high', 'new', '结构性变化',
                0.9, 0.8, '["legacy_feed"]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-15T08:00:00Z', '2026-04-15T08:00:00Z',
                '2026-04-15T08:00:00Z', 'new_event', '', 0, 1,
                '2026-04-15', '2026-W16', '2026-04', '2026-04-15T08:00:00Z',
                'stable'
            )
            """
        )
        conn.commit()

    payload = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-15T08:30:00Z",
    )

    candidates = [
        item
        for section in ("priority_queue", "watch_queue", "read_archive")
        for item in list(payload.get(section) or [])
        if item.get("event_id") == "wi-source-mismatch"
    ]
    candidates.extend(
        item
        for category in list(payload.get("categories") or [])
        for item in list(category.get("events") or [])
        if item.get("event_id") == "wi-source-mismatch"
    )
    assert candidates
    snapshot = dict(candidates[0].get("trust_snapshot") or {})
    badge_kinds = {str(b.get("kind") or "") for b in list(snapshot.get("badges") or [])}
    assert snapshot["source_count"] == 0
    assert "multi_source_confirmed" not in badge_kinds
    assert "no_traceable_source" in badge_kinds


def test_event_detail_recounts_sources_and_marks_unfinished_governance(tmp_path):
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
                governance_state
            ) VALUES (
                'wi-detail', 'run-1', 'story-detail', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '详情事件', 'Detail Event', '摘要', '国际', '[]', 20, 0,
                'high', 'new', '', 0.9, 0.8, '[]', 'high', '[3,2,0,1]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z',
                'stable'
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES ('wi-detail', ?, ?, 'rss', '2026-04-24T10:00:00Z', ?)
            """,
            [
                ("Hindustan Times World", "https://ht.example/a", "同源 A"),
                ("Hindustan Times World", "https://ht.example/b", "同源 B"),
                ("DW Top Stories", "https://dw.example/a", "独立来源"),
            ],
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-pending', 'event_governance', 'story-detail', 'wi-detail', '{}', 'pending',
                0, '', '', '', '', '', '', '2026-04-24T11:00:00Z', '2026-04-24T11:00:00Z'
            )
            """
        )
        conn.commit()

    detail = load_world_intelligence_event_detail_from_db(db_path, event_id="wi-detail")

    assert detail is not None
    assert detail["source_count"] == 2
    assert detail["stored_source_count"] == 20
    assert detail["governance_state"] == "provisional"
    assert detail["stored_governance_state"] == "stable"
    assert detail["governance_job_summary"] == {"pending_count": 1, "claimed_count": 0, "dead_letter_count": 0}


def test_event_detail_marks_geo_mismatch_as_provisional(tmp_path):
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
                primary_geo, governance_state
            ) VALUES (
                'wi-geo-mismatch', 'run-1', 'story-geo', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '马里国防部长萨迪奥·卡马拉在协调袭击中身亡', 'Mali defence minister killed',
                '马里多地发生协同攻击，国防部长在住所遭袭身亡。', '国际', '[]', 2, 1,
                'high', 'new', '', 0.9, 0.8, '[{\"source_type\":\"cn_wire\"}]', 'high', '[3,2,0,1]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z',
                'china', 'stable'
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES ('wi-geo-mismatch', ?, ?, 'cn_wire', '2026-04-24T10:00:00Z', ?)
            """,
            [
                ("Al Jazeera All", "https://world.example/mali-a", "Mali source A"),
                ("France24", "https://world.example/mali-b", "Mali source B"),
            ],
        )
        conn.commit()

    detail = load_world_intelligence_event_detail_from_db(db_path, event_id="wi-geo-mismatch")

    assert detail is not None
    assert detail["primary_geo"] == "world"
    assert detail["stored_governance_state"] == "stable"
    assert detail["governance_state"] == "provisional"


def test_event_detail_marks_dead_letter_governance_and_exposes_repair_helper(tmp_path):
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
                governance_state
            ) VALUES (
                'wi-dead-letter', 'run-1', 'story-dead-letter', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '旧摘要事件', 'Old Summary Event', '旧摘要', '国际', '[]', 2, 1,
                'high', 'continuing', '', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'conflict_drift', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z',
                'stable'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (
                'upd-dead-letter', 'wi-dead-letter', 'story-dead-letter', 'turning_update',
                '新摘要事件', 'New Summary Event', '新摘要已经反映最新主叙事。',
                2, '[]', '2026-04-24T11:30:00Z', 'continuing', 'conflict_drift',
                'high', '2026-04-24T11:30:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-dead', 'event_governance', 'story-dead-letter', 'wi-dead-letter',
                '{"candidate_event_ids":["wi-main"]}', 'dead_letter',
                2, '', '', '', '', 'summary_conflict_drift', '', '2026-04-24T11:00:00Z', '2026-04-24T11:31:00Z'
            )
            """
        )
        conn.commit()

    detail = load_world_intelligence_event_detail_from_db(db_path, event_id="wi-dead-letter")

    assert detail is not None
    assert detail["governance_state"] == "dead_letter"
    assert detail["governance_job_summary"] == {"pending_count": 0, "claimed_count": 0, "dead_letter_count": 1}
    assert detail["governance_repair"]["recommended_repair_type"] == "refresh_summary_after_conflict_drift"
    assert "repair_world_intel_dead_letter_event" in detail["governance_repair"]["helper_call"]


def test_build_world_intelligence_bundle_from_db_demotes_dead_letter_event_to_watch_queue(tmp_path):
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
                primary_geo, governance_state
            ) VALUES (
                'wi-dead-frontdoor', 'run-1', 'story-dead', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '多国协调新一轮停火斡旋进入僵局', 'Dead-letter frontdoor event', '最新来源出现冲突，当前摘要等待修复后再恢复主链展示。', '国际', '[]', 2, 1,
                'high', 'continuing', '持续主线', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z',
                'world', 'stable'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-dead-frontdoor', 'event_governance', 'story-dead', 'wi-dead-frontdoor',
                '{"candidate_event_ids":["wi-main"]}', 'dead_letter',
                3, '', '', '', '', 'summary_conflict_drift', '',
                '2026-04-24T11:00:00Z', '2026-04-24T11:05:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES ('wi-dead-frontdoor', 'Reuters', 'https://world.example/dead', 'rss', '2026-04-24T10:00:00Z', 'Dead-letter frontdoor event')
            """
        )
        conn.commit()

    payload = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        geo_filter="world",
    )

    assert [item["event_id"] for item in payload["priority_queue"]] == []
    assert [item["event_id"] for item in payload["watch_queue"]] == ["wi-dead-frontdoor"]
    assert payload["watch_queue"][0]["governance_state"] == "dead_letter"


def test_build_world_intelligence_bundle_from_db_filters_before_loading_event_sources(tmp_path, monkeypatch):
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
                window_bucket_day, window_bucket_week, window_bucket_month, created_at, primary_geo
            ) VALUES (
                ?, 'run-1', ?, '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                ?, ?, ?, '国际', '[]', 1, 1,
                'high', 'new', '国际主线延伸', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z', ?
            )
            """,
            (
                "wi-world",
                "story-world",
                "全球芯片链调整进入新阶段",
                "World Event",
                "多家厂商同步调整供应链与投资节奏，形成持续主线。",
                "world",
            ),
        )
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
            ) VALUES (
                ?, 'run-1', ?, '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                ?, ?, ?, '国际', '[]', 1, 1,
                'high', 'new', '中国主线更新', 0.9, 0.8, '[]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z', ?
            )
            """,
            (
                "wi-china",
                "story-china",
                "中国 AI 产业政策继续加码",
                "China Event",
                "监管与地方产业政策同步推进，已形成可持续跟踪的中国主线。",
                "china",
            ),
        )
        conn.executemany(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, ?, ?, 'rss', '2026-04-24T10:00:00Z', ?)
            """,
            [
                ("wi-world", "Reuters", "https://world.example/a", "World Event"),
                ("wi-china", "新华社", "https://china.example/a", "China Event"),
            ],
        )
        conn.commit()

    import services.app.world_intelligence_bundle as bundle_module

    source_sql: list[str] = []
    original_connect = bundle_module.sqlite3.connect

    class _TrackingConnection:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, parameters=()):
            if "FROM world_intel_event_sources" in str(sql):
                source_sql.append(str(sql))
            return self._inner.execute(sql, parameters)

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    monkeypatch.setattr(
        bundle_module.sqlite3,
        "connect",
        lambda *args, **kwargs: _TrackingConnection(original_connect(*args, **kwargs)),
    )

    payload = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        geo_filter="china",
    )

    assert [item["event_id"] for item in payload["priority_queue"]] == ["wi-china"]
    assert source_sql
    assert "wi-world" not in source_sql[0]


def test_build_world_intelligence_bundle_from_db_excludes_foreign_event_with_stale_china_geo(tmp_path):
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
                window_bucket_day, window_bucket_week, window_bucket_month, created_at, primary_geo
            ) VALUES (
                'wi-foreign-stale-geo', 'run-1', 'story-foreign', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '马里国防部长萨迪奥·卡马拉在协调袭击中身亡', 'Mali defence minister killed',
                '马里多地发生协同攻击，国防部长在住所遭袭身亡。', '国际', '[]', 2, 1,
                'high', 'new', '国际冲突主线', 0.9, 0.8, '[{\"source_type\":\"cn_wire\"}]', 'high', '[3,2,1,2]', 'unread',
                'fresh', '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                '2026-04-24T11:00:00Z', 'new_event', '', 0, 1,
                '2026-04-24', '2026-W17', '2026-04', '2026-04-24T10:00:00Z', 'china'
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES ('wi-foreign-stale-geo', ?, ?, 'cn_wire', '2026-04-24T10:00:00Z', ?)
            """,
            [
                ("Al Jazeera All", "https://world.example/mali-a", "Mali source A"),
                ("France24", "https://world.example/mali-b", "Mali source B"),
            ],
        )
        conn.commit()

    payload = build_world_intelligence_bundle_from_db(
        db_path,
        since_hours=24,
        now="2026-04-24T12:00:00Z",
        geo_filter="china",
    )

    assert [item["event_id"] for item in payload["priority_queue"]] == []


def test_build_world_intelligence_bundle_suppresses_low_signal_frontdoor_events():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-strong",
                "title_cn": "OpenAI 扩大 agent 部署",
                "title_original": "OpenAI widens agent rollout",
                "summary_cn": "Agent rollout enters a broader phase.",
                "main_category": "科技",
                "topic_tags": ["AI"],
                "source_count": 3,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "continuing",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-noisy",
                "title_cn": "Details",
                "title_original": "Details",
                "summary_cn": "actor1=UNITED STATES | event_code=036",
                "main_category": "科技",
                "topic_tags": ["AI"],
                "source_count": 1,
                "rough_authority_count": 0,
                "importance_judgement": "low",
                "continuity_state": "new",
                "rank_bucket": "low",
                "rank_tuple": [1, 1, 0, 1],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["summary"]["event_count"] == 1
    assert [item["event_id"] for item in bundle["priority_queue"]] == ["wi-strong"]
    assert bundle["category_views"][0]["events"][0]["event_id"] == "wi-strong"
    assert bundle["weak_signals"][0]["event_id"] == "wi-noisy"
    assert bundle["weak_signals"][0]["suppression_reason"] == "low_signal_frontdoor"


def test_build_world_intelligence_bundle_suppresses_single_source_low_importance_social_noise():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-social-noise",
                "title_cn": "马来西亚社区枪击致3死",
                "title_original": "Neighbours shocked after man arrested in Malaysia for gunning down 3",
                "summary_cn": "马来西亚一处社区发生枪击，警方已拘捕涉案男子。",
                "main_category": "社会",
                "topic_tags": ["治安"],
                "source_count": 1,
                "rough_authority_count": 0,
                "importance_judgement": "low",
                "continuity_state": "continuing",
                "rank_bucket": "medium",
                "rank_tuple": [2, 2, 0, 1],
                "frontdoor_state": "增量",
                "recent_updates": [],
            }
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["summary"]["event_count"] == 1
    assert bundle["priority_queue"] == []
    assert bundle["watch_queue"][0]["event_id"] == "wi-social-noise"
    assert bundle["watch_queue"][0]["suppression_reason"] == "low_signal_social"


def test_build_world_intelligence_bundle_suppresses_hotlist_like_topics_even_when_misclassified():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-hard-news",
                "title_cn": "华北暴雨引发多地防汛预警",
                "title_original": "Storm alerts issued across North China",
                "summary_cn": "多地启动防汛响应并加强交通疏导。",
                "main_category": "社会",
                "topic_tags": ["防汛"],
                "source_count": 3,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-hotlist-noise",
                "title_cn": "瓜迪奥拉称曼城已准备好冲击三冠，球迷赛后高唱夺冠口号",
                "title_original": "Guardiola says Manchester City are ready for a treble push as fans celebrate after the match",
                "summary_cn": "赛后球迷持续高唱夺冠口号，主帅评价球队状态稳定。",
                "main_category": "国际",
                "topic_tags": ["英超", "曼城"],
                "source_count": 4,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "continuing",
                "rank_bucket": "high",
                "rank_tuple": [3, 2, 1, 2],
                "frontdoor_state": "增量",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert [item["event_id"] for item in bundle["priority_queue"]] == ["wi-hard-news"]
    assert bundle["watch_queue"] == []
    assert any(
        item["event_id"] == "wi-hotlist-noise" and item["suppression_reason"] == "hotlist_only_topic"
        for item in bundle["weak_signals"]
    )


def test_build_world_intelligence_bundle_suppresses_visible_near_duplicates():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-apple-strong",
                "title_cn": "苹果董事会敲定库克接班人，特纳斯成下一任 CEO 首选",
                "title_original": "Apple board picks Ternus as top successor to Tim Cook",
                "summary_cn": "苹果内部 succession 线进入明确阶段，特纳斯成为下一任 CEO 首选。",
                "main_category": "科技",
                "topic_tags": ["苹果", "CEO"],
                "source_count": 4,
                "rough_authority_count": 2,
                "importance_judgement": "high",
                "continuity_state": "continuing",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 2, 3],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-apple-dup",
                "title_cn": "苹果 CEO 接班线升温：特纳斯被视为接替库克的头号人选",
                "title_original": "Apple succession heats up with Ternus seen as Cook replacement",
                "summary_cn": "同一条苹果 CEO 接班主线继续发酵，多家媒体重复跟进。",
                "main_category": "科技",
                "topic_tags": ["苹果", "CEO"],
                "source_count": 2,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "continuing",
                "rank_bucket": "high",
                "rank_tuple": [3, 2, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert [item["event_id"] for item in bundle["priority_queue"]] == ["wi-apple-strong"]
    assert bundle["summary"]["event_count"] == 2
    assert bundle["watch_queue"][0]["event_id"] == "wi-apple-dup"
    assert bundle["watch_queue"][0]["suppression_reason"] == "duplicate_frontdoor"
    assert bundle["watch_queue"][0]["duplicate_of_event_id"] == "wi-apple-strong"


def test_build_world_intelligence_bundle_suppresses_weak_titles_even_when_multi_source():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-clean",
                "title_cn": "美联储延后降息预期",
                "title_original": "Federal Reserve delays rate-cut outlook",
                "summary_cn": "市场重新定价美元与债券路径。",
                "main_category": "经济",
                "topic_tags": ["市场"],
                "source_count": 4,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-weak",
                "title_cn": "middle east article",
                "title_original": "middle east article",
                "summary_cn": "多源重复收录但标题信息密度很差。",
                "main_category": "国际",
                "topic_tags": ["国际"],
                "source_count": 14,
                "rough_authority_count": 0,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 0, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert [item["event_id"] for item in bundle["top_events"]] == ["wi-clean"]
    assert any(item["event_id"] == "wi-weak" for item in bundle["weak_signals"])


def test_build_world_intelligence_bundle_suppresses_untranslated_machine_summary_events():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-translated",
                "title_cn": "美联储延后降息预期",
                "title_original": "Federal Reserve delays rate-cut outlook",
                "summary_cn": "市场重新定价美元与债券路径。",
                "main_category": "经济",
                "topic_tags": ["市场"],
                "source_count": 4,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-half-baked",
                "title_cn": "us opening of strait of hormuz",
                "title_original": "us opening of strait of hormuz",
                "summary_cn": "actor1=BEIJING | actor2=CHINA | event_code=051 | location=-1898541 | tone=-5.62 | source=klewtv.com",
                "main_category": "科技",
                "topic_tags": ["科技"],
                "source_count": 4,
                "rough_authority_count": 0,
                "importance_judgement": "low",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 0, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert [item["event_id"] for item in bundle["top_events"]] == ["wi-translated"]
    assert any(item["event_id"] == "wi-half-baked" for item in bundle["weak_signals"])


def test_build_world_intelligence_bundle_rewrites_untranslated_title_from_human_summary():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-rewrite",
                "title_cn": "days as military blocks iranian ports",
                "title_original": "days as military blocks iranian ports",
                "summary_cn": "据whro.org报道，以美国为首的军事力量对伊朗港口实施封锁行动（事件代码1053：展示武力/军事存在），事件情感倾向显著负面，反映美伊紧张关系升级。",
                "main_category": "国际",
                "topic_tags": ["国际"],
                "source_count": 3,
                "rough_authority_count": 0,
                "importance_judgement": "medium",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 2, 0, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            }
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["top_events"][0]["title_cn"] == "以美国为首的军事力量对伊朗港口实施封锁行动"


def test_build_world_intelligence_bundle_suppresses_translated_events_backed_by_weak_original_titles():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-clean",
                "title_cn": "美联储延后降息预期",
                "title_original": "Federal Reserve delays rate-cut outlook",
                "summary_cn": "市场重新定价美元与债券路径。",
                "main_category": "经济",
                "topic_tags": ["市场"],
                "source_count": 4,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-weak-original",
                "title_cn": "康宁公司提前发布财报信息",
                "title_original": "articles know ahead corning earnings release",
                "summary_cn": "康宁公司提前披露其财报发布时间安排，引发市场关注。",
                "main_category": "科技",
                "topic_tags": ["财报"],
                "source_count": 3,
                "rough_authority_count": 0,
                "importance_judgement": "medium",
                "continuity_state": "new",
                "rank_bucket": "medium",
                "rank_tuple": [2, 3, 0, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["summary"]["event_count"] == 2
    assert [item["event_id"] for item in bundle["priority_queue"]] == ["wi-clean"]
    assert any(item["event_id"] == "wi-weak-original" for item in bundle["watch_queue"])


def test_build_world_intelligence_bundle_keeps_low_signal_but_human_events_visible_in_watch_queue():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-priority",
                "title_cn": "欧洲央行暗示维持紧缩立场",
                "title_original": "ECB signals tighter stance for longer",
                "summary_cn": "市场重新评估欧元区利率路径。",
                "main_category": "经济",
                "topic_tags": ["欧洲央行"],
                "source_count": 4,
                "rough_authority_count": 1,
                "importance_judgement": "high",
                "continuity_state": "new",
                "rank_bucket": "high",
                "rank_tuple": [3, 3, 1, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
            {
                "event_id": "wi-watch",
                "title_cn": "沃什称不会对特朗普作出降息承诺",
                "title_original": "Warsh says he made no rate-cut promises to Trump",
                "summary_cn": "沃什表示不会向特朗普作出预先降息承诺，并强调美联储独立性。",
                "main_category": "经济",
                "topic_tags": ["美联储", "特朗普"],
                "source_count": 1,
                "rough_authority_count": 0,
                "importance_judgement": "low",
                "continuity_state": "new",
                "rank_bucket": "low",
                "rank_tuple": [1, 2, 0, 2],
                "frontdoor_state": "未读",
                "recent_updates": [],
            },
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["summary"]["event_count"] == 2
    assert [item["event_id"] for item in bundle["priority_queue"]] == ["wi-priority"]
    assert [item["event_id"] for item in bundle["watch_queue"]] == ["wi-watch"]
    assert bundle["watch_queue"][0]["suppression_reason"] == "low_signal_frontdoor"


def test_build_world_intelligence_bundle_does_not_fallback_to_machine_why_included():
    bundle = build_world_intelligence_bundle(
        events=[
            {
                "event_id": "wi-machine-why",
                "title_cn": "霍尔木兹海峡美国中程指挥部停火",
                "title_original": "strait of hormuz us central command ceasefire",
                "summary_cn": "",
                "why_included": "actor1=CHINA | actor2=IRAN | event_code=030 | location=IR | tone=-0.4 | source=wgxa.tv",
                "main_category": "国际",
                "topic_tags": ["国际"],
                "source_count": 2,
                "rough_authority_count": 1,
                "importance_judgement": "low",
                "continuity_state": "continuing",
                "rank_bucket": "low",
                "rank_tuple": [1, 2, 1, 2],
                "frontdoor_state": "已读",
                "recent_updates": [],
            }
        ],
        window_start="2026-04-14T00:00:00Z",
        window_end="2026-04-15T00:00:00Z",
    )

    assert bundle["read_archive"][0]["event_overview"] == ""


def test_event_detail_demotes_stable_to_provisional_when_open_duplicate_candidate(tmp_path):
    """detail page: stable + open duplicate candidate => effective state = provisional."""
    import sqlite3 as _sqlite3

    from services.app.world_intelligence_bundle import load_world_intelligence_event_detail_from_db
    from services.app.world_intelligence_ingest import init_world_intelligence_tables

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with _sqlite3.connect(db_path) as conn:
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
                primary_geo, governance_state
            ) VALUES (?, 'r', ?, '2026-04-14T08:00:00Z', '2026-04-15T08:00:00Z', ?, ?,
                '摘要', '国际', '[]', 2, 0, 'high', 'new', '', 0.9, 0.8, '[]',
                'high', '[3,2,0,1]', 'unread', 'fresh',
                '2026-04-14T08:00:00Z', '2026-04-15T08:00:00Z', '2026-04-15T08:00:00Z',
                'new_event', '', 0, 1,
                '2026-04-15', '2026-W16', '2026-04', '2026-04-14T08:00:00Z',
                'global', 'stable')
            """,
            [
                ("wi-dup-x", "story-x", "标题 X", "Title X"),
                ("wi-dup-y", "story-y", "标题 Y", "Title Y"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, 'Reuters', ?, 'rss', '2026-04-15T07:00:00Z', '原文')
            """,
            [
                ("wi-dup-x", "https://ex.com/x"),
                ("wi-dup-y", "https://ex.com/y"),
            ],
        )
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json,
                status, created_at, updated_at
            ) VALUES ('wid_test', 'wi-dup-x', 'wi-dup-y', 0.85, '{}', 'open',
                      '2026-04-15T09:00:00Z', '2026-04-15T09:00:00Z')
            """
        )
        conn.commit()

    detail = load_world_intelligence_event_detail_from_db(db_path, event_id="wi-dup-y")
    assert detail is not None
    assert detail["stored_governance_state"] == "stable"
    assert detail["governance_state"] == "provisional"
    assert len(detail.get("duplicate_candidates") or []) == 1
