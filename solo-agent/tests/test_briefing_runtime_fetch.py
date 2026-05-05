"""Tests for non-daily article fetch helper extraction."""

import json
from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_fetch as briefing_runtime_fetch


def test_get_non_daily_articles_fetches_and_updates_runtime_state():
    fetched_candidates = [
        {
            "id": "a1",
            "title": "紧急事件 1",
            "content": "正文 1",
            "url": "https://example.com/a1",
            "source": "A",
            "published": 1,
        },
        {
            "id": "a2",
            "title": "紧急事件 2",
            "content": "正文 2",
            "url": "https://example.com/a2",
            "source": "B",
            "published": 2,
        },
    ]
    runtime = SimpleNamespace(
        config={
            "prefilter": {
                "fetch_limit": 100,
                "max_articles": 50,
                "dedup_title_threshold": 0.8,
                "skip_already_pushed": True,
                "pushed_history_days": 7,
            },
            "freshrss": {"url": "http://rss", "user": "u", "api_password": "p"},
        },
        skill_name="urgent-scan",
        run_id="run-fetch",
        fact_db_path="/tmp/fact.db",
        articles_by_id={},
        active_article_ids=[],
        candidate_article_ids=[],
        shadow_event_clusters=[],
    )
    recorded = {}

    payload = briefing_runtime_fetch.get_non_daily_articles(
        runtime,
        hours=24,
        limit=10,
        handlers={
            "get_pushed_article_ids": lambda fact_db_path, recent_days=None: {"old-1"},
            "prepare_briefing_articles": lambda **kwargs: recorded.update({"prepare_kwargs": kwargs}) or {
                "snapshot_articles": list(fetched_candidates),
                "candidate_articles": list(fetched_candidates),
            },
            "record_ingested_articles": lambda fact_db_path, run_id, skill_name, snapshot_articles: recorded.update({"snapshot_ids": [item["id"] for item in snapshot_articles]}),
            "record_candidate_articles": lambda fact_db_path, run_id, skill_name, article_ids: recorded.update({"candidate_ids": list(article_ids)}),
            "build_shadow_event_clusters": lambda articles: [
                {
                    "event_id": "event-1",
                    "representative_article_id": "a1",
                    "cluster_size": len(articles),
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [{"article_id": article["id"], "role": "representative"} for article in articles],
                }
            ],
            "resolve_shadow_event_clusters": lambda articles, runtime_config, fallback_cluster_builder=None, audit_sink=None: (
                audit_sink.update({
                    "resolver_mode": "pairwise_llm",
                    "fallback_used": False,
                    "fallback_reason": "",
                    "llm_pair_count": 1,
                })
                or [
                    {
                        "event_id": "event-1",
                        "title": "紧急事件 1",
                        "representative_article_id": "a1",
                        "cluster_size": len(articles),
                        "duplicate_count": 0,
                        "incremental_count": 1,
                        "members": [
                            {"article_id": "a1", "role": "representative"},
                            {"article_id": "a2", "role": "incremental"},
                        ],
                    }
                ]
            ),
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [
                articles_by_id[cluster["representative_article_id"]]
                for cluster in clusters
                if cluster.get("representative_article_id") in articles_by_id
            ],
            "representative_cluster_meta_by_article_id": lambda clusters, articles_by_id: {
                "a1": {"event_id": "event-1"}
            },
            "cluster_member_article_ids": lambda clusters: [
                article_id
                for cluster in clusters
                for member in cluster.get("members", [])
                for article_id in [member.get("article_id")]
                if article_id
            ],
            "record_event_clusters": lambda fact_db_path, run_id, skill_name, clusters: recorded.update({"cluster_count": len(clusters)}),
            "record_event_resolver_run_audit": lambda fact_db_path, run_id, skill_name, audit: recorded.update({"event_resolver_audit": dict(audit)}),
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [
                {
                    "id": article["id"],
                    "title": article["title"],
                    **((cluster_meta_by_article_id or {}).get(article["id"], {})),
                }
                for article in articles
            ],
        },
    )

    assert recorded["prepare_kwargs"]["since_hours"] == 2
    assert recorded["prepare_kwargs"]["limit"] == 100
    assert recorded["prepare_kwargs"]["already_pushed_ids"] == {"old-1"}
    assert runtime.active_article_ids == ["a1"]
    assert runtime.candidate_article_ids == ["a1", "a2"]
    assert runtime.shadow_event_clusters[0]["cluster_size"] == 2
    assert runtime.event_resolver_audit["resolver_mode"] == "pairwise_llm"
    assert recorded["candidate_ids"] == ["a1", "a2"]
    assert recorded["cluster_count"] == 1
    assert recorded["event_resolver_audit"]["llm_pair_count"] == 1
    assert json.loads(payload) == [
        {"id": "a1", "title": "紧急事件 1", "event_id": "event-1"},
    ]


def test_get_non_daily_articles_accepts_plain_list_payload():
    runtime = SimpleNamespace(
        config={
            "prefilter": {
                "fetch_limit": 5,
                "max_articles": 50,
                "dedup_title_threshold": 0.8,
                "skip_already_pushed": False,
            },
            "freshrss": {"url": "http://rss", "user": "u", "api_password": "p"},
        },
        skill_name="research-briefing",
        run_id="run-fetch-list",
        fact_db_path="/tmp/fact.db",
        articles_by_id={},
        active_article_ids=[],
        candidate_article_ids=[],
        shadow_event_clusters=[],
    )

    payload = briefing_runtime_fetch.get_non_daily_articles(
        runtime,
        hours=12,
        limit=3,
        handlers={
            "get_pushed_article_ids": lambda fact_db_path, recent_days=None: (_ for _ in ()).throw(AssertionError("skip_already_pushed=False 时不应查询 pushed ids")),
            "prepare_briefing_articles": lambda **kwargs: [
                {
                    "id": "b1",
                    "title": "普通简报",
                    "content": "正文",
                    "url": "https://example.com/b1",
                    "source": "C",
                    "published": 3,
                }
            ],
            "record_ingested_articles": lambda *args, **kwargs: None,
            "record_candidate_articles": lambda *args, **kwargs: None,
            "build_shadow_event_clusters": lambda articles: [],
            "representative_articles_from_clusters": lambda clusters, articles_by_id: [
                articles_by_id[cluster["representative_article_id"]]
                for cluster in clusters
                if cluster.get("representative_article_id") in articles_by_id
            ],
            "representative_cluster_meta_by_article_id": lambda clusters, articles_by_id: {},
            "cluster_member_article_ids": lambda clusters: [
                article_id
                for cluster in clusters
                for member in cluster.get("members", [])
                for article_id in [member.get("article_id")]
                if article_id
            ],
            "record_event_clusters": lambda *args, **kwargs: None,
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [{"id": article["id"]} for article in articles],
        },
    )

    assert runtime.active_article_ids == ["b1"]
    assert runtime.candidate_article_ids == ["b1"]
    assert json.loads(payload) == [{"id": "b1"}]
