"""Tests for daily shadow article helper extraction."""

import json
from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_daily as briefing_runtime_daily


def test_get_daily_shadow_articles_updates_runtime_state_and_records_outputs():
    articles_by_id = {
        "a1": {
            "id": "a1",
            "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
            "content": "苹果在英国上线年龄验证。",
            "source": "A",
            "url": "https://example.com/a1",
            "published": 2000000000,
        }
    }
    selected_clusters = [
        {
            "event_id": "event-apple",
            "title": articles_by_id["a1"]["title"],
            "representative_article_id": "a1",
            "cluster_size": 1,
            "duplicate_count": 0,
            "incremental_count": 0,
            "members": [{"article_id": "a1", "role": "representative"}],
        }
    ]
    runtime = SimpleNamespace(
        config={"prefilter": {"max_articles": 50}, "embedding": {}},
        skill_name="daily-briefing",
        run_id="run-daily-shadow",
        fact_db_path="/tmp/fact.db",
        dry_run=True,
        precomputed_daily_plan={
            "snapshot_articles": list(articles_by_id.values()),
            "candidate_articles": list(articles_by_id.values()),
            "window_articles": list(articles_by_id.values()),
            "deduped_window_articles": list(articles_by_id.values()),
            "full_window_clusters": selected_clusters,
            "ordered_clusters": selected_clusters,
            "articles_by_id": {"a1": dict(articles_by_id["a1"])},
            "batches": [{"batch_index": 1, "event_count": 1, "events": []}],
            "event_resolver_audit": {"resolver_mode": "pairwise_llm", "fallback_used": False, "llm_pair_count": 2},
        },
        daily_batch_index=1,
        serial_handoff_history=[{"batch_index": 1, "notes": ["watch"]}],
        shadow_event_clusters=[],
        articles_by_id={},
        active_article_ids=[],
        candidate_article_ids=[],
        event_resolver_audit={},
    )
    recorded = {}

    payload = briefing_runtime_daily.get_daily_shadow_articles(
        runtime,
        hours=24,
        limit=50,
        handlers={
            "prepare_shadow_daily_plan": lambda **kwargs: (_ for _ in ()).throw(AssertionError("已有 precomputed_daily_plan 时不应重新规划")),
            "record_ingested_articles": lambda fact_db_path, run_id, skill_name, snapshot_articles: recorded.update({"ingested": [article["id"] for article in snapshot_articles]}),
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [articles_by_id[cluster["representative_article_id"]] for cluster in clusters],
            "cluster_member_article_ids": lambda clusters: [
                article_id
                for cluster in clusters
                for member in cluster.get("members", [])
                for article_id in [member.get("article_id")]
                if article_id
            ],
            "build_daily_window_audit": lambda **kwargs: {"events": [{"event_id": "event-apple"}], "selected_batch_index": 1},
            "record_daily_window_audit": lambda fact_db_path, run_id, skill_name, audit: recorded.update({"daily_window_audit": audit}),
            "record_shadow_daily_batches": lambda fact_db_path, run_id, skill_name, batches, batch_size, selected_batch_index=1: recorded.update({"selected_batch_index": selected_batch_index, "batch_size": batch_size}),
            "articles_by_id_for_clusters": lambda clusters, articles_by_id: {"a1": dict(articles_by_id["a1"])},
            "record_candidate_articles": lambda fact_db_path, run_id, skill_name, article_ids: recorded.update({"candidate_ids": list(article_ids)}),
            "record_event_clusters": lambda fact_db_path, run_id, skill_name, clusters: recorded.update({"cluster_count": len(clusters)}),
            "record_event_resolver_run_audit": lambda fact_db_path, run_id, skill_name, audit: recorded.update({"event_resolver_audit": dict(audit)}),
            "build_shadow_soft_merge_groups": lambda selected_clusters, runtime_articles_by_id: ([{"group_id": "group-1"}], [{"pair_id": "pair-1"}]),
            "record_shadow_soft_merge_groups": lambda *args: recorded.update({"soft_merge_groups": True}),
            "record_shadow_soft_merge_near_misses": lambda *args: recorded.update({"soft_merge_near_misses": True}),
            "build_shadow_soft_merge_judgements": lambda groups, embedding_config=None: [{"pair_id": "pair-1"}],
            "record_shadow_soft_merge_judgements": lambda *args: recorded.update({"soft_merge_judgements": True}),
            "build_shadow_relation_judgements": lambda clusters, runtime_articles_by_id: [{"pair_id": "relation-1"}],
            "record_shadow_relation_judgements": lambda *args: recorded.update({"relation_judgements": True}),
            "relation_llm_shadow_config": lambda config: {"enabled": False},
            "build_shadow_relation_llm_judgements": lambda relation_pairs, relation_llm_config=None: None,
            "record_shadow_relation_llm_judgements": lambda *args: recorded.update({"relation_llm": True}),
            "representative_cluster_meta_by_article_id": lambda *args, **kwargs: {"a1": {"event_id": "event-apple", "serial_digest": "watch"}},
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [
                {"id": articles[0]["id"], "event_id": cluster_meta_by_article_id["a1"]["event_id"], "serial_digest": cluster_meta_by_article_id["a1"]["serial_digest"]}
            ],
        },
    )

    serialized = json.loads(payload)
    assert serialized == [{"id": "a1", "event_id": "event-apple", "serial_digest": "watch"}]
    assert runtime.active_article_ids == ["a1"]
    assert runtime.candidate_article_ids == ["a1"]
    assert runtime.shadow_event_clusters == selected_clusters
    assert runtime.articles_by_id["a1"]["title"] == articles_by_id["a1"]["title"]
    assert recorded["candidate_ids"] == ["a1"]
    assert recorded["cluster_count"] == 1
    assert runtime.event_resolver_audit["resolver_mode"] == "pairwise_llm"
    assert recorded["event_resolver_audit"]["llm_pair_count"] == 2


def test_get_daily_shadow_articles_rejects_out_of_range_batch_index():
    runtime = SimpleNamespace(
        config={"prefilter": {"max_articles": 1}, "embedding": {}},
        skill_name="daily-briefing",
        run_id="run-daily-shadow",
        fact_db_path="/tmp/fact.db",
        dry_run=True,
        precomputed_daily_plan={
            "snapshot_articles": [],
            "candidate_articles": [],
            "window_articles": [],
            "deduped_window_articles": [],
            "full_window_clusters": [{"event_id": "event-1"}],
            "ordered_clusters": [{"event_id": "event-1"}],
            "articles_by_id": {},
            "batches": [{"batch_index": 1, "event_count": 1, "events": []}],
        },
        daily_batch_index=3,
        serial_handoff_history=[],
        shadow_event_clusters=[],
        articles_by_id={},
        active_article_ids=[],
        candidate_article_ids=[],
    )

    try:
        briefing_runtime_daily.get_daily_shadow_articles(
            runtime,
            hours=24,
            limit=50,
            handlers={
                "prepare_shadow_daily_plan": lambda **kwargs: {},
                "record_ingested_articles": lambda *args, **kwargs: None,
                "representative_articles_from_clusters": lambda clusters, articles_by_id: [],
                "cluster_member_article_ids": lambda clusters: [
                    article_id
                    for cluster in clusters
                    for member in cluster.get("members", [])
                    for article_id in [member.get("article_id")]
                    if article_id
                ],
                "build_daily_window_audit": lambda **kwargs: {},
                "record_daily_window_audit": lambda *args, **kwargs: None,
                "record_shadow_daily_batches": lambda *args, **kwargs: None,
                "articles_by_id_for_clusters": lambda clusters, articles_by_id: {},
                "record_candidate_articles": lambda *args, **kwargs: None,
                "record_event_clusters": lambda *args, **kwargs: None,
                "build_shadow_soft_merge_groups": lambda selected_clusters, runtime_articles_by_id: ([], []),
                "record_shadow_soft_merge_groups": lambda *args, **kwargs: None,
                "record_shadow_soft_merge_near_misses": lambda *args, **kwargs: None,
                "build_shadow_soft_merge_judgements": lambda groups, embedding_config=None: [],
                "record_shadow_soft_merge_judgements": lambda *args, **kwargs: None,
                "build_shadow_relation_judgements": lambda clusters, runtime_articles_by_id: [],
                "record_shadow_relation_judgements": lambda *args, **kwargs: None,
                "relation_llm_shadow_config": lambda config: {"enabled": False},
                "build_shadow_relation_llm_judgements": lambda relation_pairs, relation_llm_config=None: None,
                "record_shadow_relation_llm_judgements": lambda *args, **kwargs: None,
                "representative_cluster_meta_by_article_id": lambda *args, **kwargs: {},
                "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            },
        )
    except ValueError as exc:
        assert "超出可用批次数" in str(exc)
    else:
        raise AssertionError("expected ValueError")
