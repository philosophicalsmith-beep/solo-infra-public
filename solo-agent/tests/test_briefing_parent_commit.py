"""Tests for shadow parent commit plan helpers."""

import solo_agent.tools.briefing_parent_commit as briefing_parent_commit


def test_build_shadow_parent_commit_plan_marks_watch_and_archive_selection():
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "published": 1000,
    }
    second = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "published": 940,
    }
    finance = {
        "id": "a3",
        "title": "中国移动 2025 年算力投资同比增长 62.4%",
        "published": 880,
    }

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second, "a3": finance},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "cluster_size": 2,
                    "duplicate_count": 1,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a1", "role": "representative"},
                        {"article_id": "a2", "role": "duplicate"},
                    ],
                },
                {
                    "event_id": "event-mobile",
                    "title": finance["title"],
                    "representative_article_id": "a3",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [{"article_id": "a3", "role": "representative"}],
                },
            ],
            "batches": [{"batch_index": 1, "event_count": 1}, {"batch_index": 2, "event_count": 1}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "a1",
                        "event_id": "event-apple",
                        "event_title": first["title"],
                        "title": first["title"],
                        "score": 91,
                        "ai_category": "科技",
                        "summary": "苹果在英国上线年龄验证。",
                        "folded_count": 1,
                    }
                ],
            },
            {
                "batch_index": 2,
                "scored_articles": [
                    {
                        "id": "a3",
                        "event_id": "event-mobile",
                        "event_title": finance["title"],
                        "title": finance["title"],
                        "score": 72,
                        "ai_category": "基础设施",
                        "summary": "中国移动继续扩大算力投资。",
                        "folded_count": 0,
                    }
                ],
            },
        ],
        archival_config={"enabled": True},
        child_batches=[
            {"batch_index": 1, "health_state": "stable", "error": ""},
            {"batch_index": 2, "health_state": "watch", "error": ""},
        ],
        publish_config={"max_publish_events": 1},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-apple",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative+duplicate",
                    "planned_readback_article_count": 2,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}, {"article_id": "a2", "would_readback": True}],
                },
                {
                    "event_id": "event-mobile",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a3", "would_readback": True}],
                },
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
                "decisions": [{"article_id": "a1", "decision": "archived", "archive_reason": "high_score"}],
                "exports": [{"article_id": "a1", "title": first["title"]}],
            },
            "render_briefing": lambda articles, urgent_only=False: ["高关注（1）\n- [91] 苹果 iOS 26.4 在英国引入强制年龄验证"],
        },
    )

    assert plan["summary"]["publish_ready"] is True
    assert plan["summary"]["publish_health_state"] == "watch"
    assert plan["summary"]["readback_ready"] is True
    assert plan["summary"]["settlement_ready"] is True
    assert plan["summary"]["archive_ready"] is True
    assert plan["summary"]["published_archive_count"] == 1
    assert plan["items"][0]["publish_selected"] is True
    assert plan["items"][1]["publish_selected"] is False


def test_build_shadow_parent_commit_plan_marks_incomplete_batches_not_ready():
    first = {"id": "a1", "title": "苹果 iOS 26.4 在英国引入强制年龄验证", "published": 1000}
    second = {"id": "a2", "title": "中国移动 2025 年算力投资同比增长 62.4%", "published": 940}

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second},
            "ordered_clusters": [
                {"event_id": "event-apple", "title": first["title"], "representative_article_id": "a1", "members": [{"article_id": "a1"}]},
                {"event_id": "event-mobile", "title": second["title"], "representative_article_id": "a2", "members": [{"article_id": "a2"}]},
            ],
            "batches": [{"batch_index": 1, "event_count": 1}, {"batch_index": 2, "event_count": 1}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "a1",
                        "event_id": "event-apple",
                        "event_title": first["title"],
                        "title": first["title"],
                        "score": 90,
                        "ai_category": "科技",
                        "summary": "苹果在英国上线年龄验证。",
                        "folded_count": 0,
                    }
                ],
            }
        ],
        archival_config={"enabled": True},
        child_batches=[{"batch_index": 1, "health_state": "stable", "error": ""}],
        publish_config={"max_publish_events": 1, "min_publish_batches": 2, "min_publish_coverage_ratio": 0.75},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-apple",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}],
                }
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["高关注（1）\n- [90] 苹果 iOS 26.4 在英国引入强制年龄验证"],
        },
    )

    assert plan["summary"]["publish_ready"] is False
    assert "publish_batches_below_minimum" in plan["summary"]["publish_blockers"]
    assert "publish_coverage_ratio_below_minimum" in plan["summary"]["publish_blockers"]
    assert plan["summary"]["commit_ready"] is False
    assert plan["summary"]["failure_stage"] == "batch_coverage_gate"


def test_build_shadow_parent_commit_plan_treats_zero_publish_limit_as_unlimited():
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "published": 1000,
    }
    second = {
        "id": "a2",
        "title": "中国移动 2025 年算力投资同比增长 62.4%",
        "published": 940,
    }

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "members": [{"article_id": "a1"}],
                },
                {
                    "event_id": "event-mobile",
                    "title": second["title"],
                    "representative_article_id": "a2",
                    "members": [{"article_id": "a2"}],
                },
            ],
            "batches": [{"batch_index": 1, "event_count": 2}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "a1",
                        "event_id": "event-apple",
                        "event_title": first["title"],
                        "title": first["title"],
                        "score": 91,
                        "ai_category": "科技",
                        "summary": "苹果在英国上线年龄验证。",
                        "folded_count": 0,
                    },
                    {
                        "id": "a2",
                        "event_id": "event-mobile",
                        "event_title": second["title"],
                        "title": second["title"],
                        "score": 72,
                        "ai_category": "基础设施",
                        "summary": "中国移动继续扩大算力投资。",
                        "folded_count": 0,
                    },
                ],
            }
        ],
        archival_config={"enabled": True},
        child_batches=[{"batch_index": 1, "health_state": "stable", "error": ""}],
        publish_config={"max_publish_events": 0},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-apple",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}],
                },
                {
                    "event_id": "event-mobile",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a2", "would_readback": True}],
                },
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["早报预览"],
        },
    )

    assert plan["summary"]["publish_limit"] == 0
    assert plan["summary"]["would_publish_count"] == 2
    assert plan["summary"]["publish_deferred_count"] == 0
    assert "publish_selection_clipped" not in plan["summary"]["publish_warnings"]
    assert all(item["publish_selected"] for item in plan["items"])
    assert all(item["publish_excluded_reason"] == "" for item in plan["items"])


def test_build_shadow_parent_commit_plan_allows_publish_for_completed_requested_batch_budget():
    articles_by_id = {
        "a1": {"id": "a1", "title": "事件 1", "published": 1000},
        "a2": {"id": "a2", "title": "事件 2", "published": 990},
        "a3": {"id": "a3", "title": "事件 3", "published": 980},
        "a4": {"id": "a4", "title": "事件 4", "published": 970},
        "a5": {"id": "a5", "title": "事件 5", "published": 960},
    }

    ordered_clusters = []
    batch_outputs = []
    child_batches = []
    settlement_plans = []
    for batch_index in range(1, 6):
        article_id = f"a{batch_index}"
        event_id = f"event-{batch_index}"
        ordered_clusters.append(
            {
                "event_id": event_id,
                "title": articles_by_id[article_id]["title"],
                "representative_article_id": article_id,
                "members": [{"article_id": article_id}],
            }
        )
        batch_outputs.append(
            {
                "batch_index": batch_index,
                "scored_articles": [
                    {
                        "id": article_id,
                        "event_id": event_id,
                        "event_title": articles_by_id[article_id]["title"],
                        "title": articles_by_id[article_id]["title"],
                        "score": 90 - batch_index,
                        "ai_category": "科技",
                        "summary": f"摘要 {batch_index}",
                        "folded_count": 0,
                    }
                ],
            }
        )
        child_batches.append(
            {
                "batch_index": batch_index,
                "health_state": "watch" if batch_index >= 4 else "stable",
                "error": "",
            }
        )
        settlement_plans.append(
            {
                "event_id": event_id,
                "settlement_decision": "would_settle",
                "readback_mode": "representative_only",
                "planned_readback_article_count": 1,
                "held_incremental_count": 0,
                "members": [{"article_id": article_id, "would_readback": True}],
            }
        )

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": articles_by_id,
            "ordered_clusters": ordered_clusters,
            "batches": [{"batch_index": batch_index, "event_count": 1} for batch_index in range(1, 25)],
        },
        batch_outputs=batch_outputs,
        archival_config={"enabled": True},
        child_batches=child_batches,
        requested_batch_count=5,
        publish_config={"max_publish_events": 10, "min_publish_batches": 4, "min_publish_coverage_ratio": 0.25},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: settlement_plans,
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["早报预览"],
        },
    )

    assert plan["summary"]["selected_batch_count"] == 5
    assert plan["summary"]["planned_batch_count"] == 24
    assert plan["summary"]["publish_coverage_ratio"] == 0.2083
    assert plan["summary"]["publish_gate_batch_target_count"] == 5
    assert plan["summary"]["publish_gate_coverage_ratio"] == 1.0
    assert plan["summary"]["publish_ready"] is True
    assert "publish_coverage_ratio_below_minimum" not in plan["summary"]["publish_blockers"]
    assert "child_batch_watch_present" in plan["summary"]["publish_warnings"]


def test_build_shadow_parent_commit_plan_blocks_large_published_readback():
    first = {"id": "a1", "title": "苹果 iOS 26.4 在英国引入强制年龄验证", "published": 1000}
    second = {"id": "a2", "title": "Apple begins age checks in the UK with latest iOS update", "published": 940}

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "members": [{"article_id": "a1"}, {"article_id": "a2"}],
                }
            ],
            "batches": [{"batch_index": 1, "event_count": 1}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "a1",
                        "event_id": "event-apple",
                        "event_title": first["title"],
                        "title": first["title"],
                        "score": 91,
                        "ai_category": "科技",
                        "summary": "苹果在英国上线年龄验证。",
                        "folded_count": 1,
                    }
                ],
            }
        ],
        archival_config={"enabled": True},
        child_batches=[{"batch_index": 1, "health_state": "stable", "error": ""}],
        publish_config={"max_publish_events": 1, "min_publish_batches": 1, "min_publish_coverage_ratio": 0.0, "max_readback_articles": 1},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-apple",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative+duplicate",
                    "planned_readback_article_count": 2,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}, {"article_id": "a2", "would_readback": True}],
                }
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["高关注（1）\n- [91] 苹果 iOS 26.4 在英国引入强制年龄验证"],
        },
    )

    assert plan["summary"]["publish_ready"] is True
    assert plan["summary"]["readback_ready"] is False
    assert "published_readback_fanout_large" in plan["summary"]["readback_blockers"]
    assert plan["summary"]["settlement_ready"] is False


def test_build_shadow_parent_commit_plan_joins_multi_message_preview_text():
    article = {"id": "a1", "title": "苹果发布会", "published": 1000}

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": article},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": article["title"],
                    "representative_article_id": "a1",
                    "members": [{"article_id": "a1"}],
                }
            ],
            "batches": [{"batch_index": 1, "event_count": 1}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "a1",
                        "event_id": "event-apple",
                        "event_title": article["title"],
                        "title": article["title"],
                        "score": 91,
                        "summary": "苹果发布新内容。",
                    }
                ],
            }
        ],
        archival_config={"enabled": False},
        child_batches=[{"batch_index": 1, "health_state": "stable", "error": ""}],
        publish_config={"max_publish_events": 1},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-apple",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}],
                }
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["第一张卡片", "第二张卡片"],
        },
    )

    assert plan["summary"]["publish_preview_text"] == "第一张卡片\n\n第二张卡片"


def test_build_shadow_parent_commit_plan_breaks_publish_ties_deterministically():
    first = {"id": "a1", "title": "事件 A", "published": 1000}
    second = {"id": "b1", "title": "事件 B", "published": 1000}

    plan = briefing_parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "b1": second},
            "ordered_clusters": [
                {
                    "event_id": "event-a",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "members": [{"article_id": "a1"}],
                },
                {
                    "event_id": "event-b",
                    "title": second["title"],
                    "representative_article_id": "b1",
                    "members": [{"article_id": "b1"}],
                },
            ],
            "batches": [{"batch_index": 1, "event_count": 2}],
        },
        batch_outputs=[
            {
                "batch_index": 1,
                "scored_articles": [
                    {
                        "id": "b1",
                        "event_id": "event-b",
                        "event_title": second["title"],
                        "title": second["title"],
                        "score": 90,
                        "summary": "摘要 B",
                    },
                    {
                        "id": "a1",
                        "event_id": "event-a",
                        "event_title": first["title"],
                        "title": first["title"],
                        "score": 90,
                        "summary": "摘要 A",
                    },
                ],
            }
        ],
        archival_config={"enabled": False},
        child_batches=[{"batch_index": 1, "health_state": "stable", "error": ""}],
        publish_config={"max_publish_events": 1},
        handlers={
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [
                {
                    "event_id": "event-a",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "a1", "would_readback": True}],
                },
                {
                    "event_id": "event-b",
                    "settlement_decision": "would_settle",
                    "readback_mode": "representative_only",
                    "planned_readback_article_count": 1,
                    "held_incremental_count": 0,
                    "members": [{"article_id": "b1", "would_readback": True}],
                },
            ],
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {"decisions": [], "exports": []},
            "render_briefing": lambda articles, urgent_only=False: ["早报预览"],
        },
    )

    assert [item["event_id"] for item in plan["items"]] == ["event-a", "event-b"]
    assert plan["items"][0]["publish_selected"] is True
    assert plan["items"][1]["publish_selected"] is False
