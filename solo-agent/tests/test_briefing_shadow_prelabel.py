"""Tests for removed briefing shadow prelabel and clustering surfaces."""

import inspect

from solo_agent.tools import briefing_shadow


def _base_config():
    return {
        "freshrss": {
            "url": "http://example.test",
            "user": "user",
            "api_password": "pass",
        },
        "prefilter": {
            "fetch_limit": 50,
            "max_articles": 10,
            "dedup_title_threshold": 0.8,
            "skip_already_pushed": False,
        },
        "event_resolver": {
            "max_daily_resolver_articles": 0,
        },
    }


def test_prepare_shadow_daily_plan_records_removed_surface_audit(monkeypatch):
    window_articles = [
        {
            "id": "a1",
            "title": "苹果发布季度财报",
            "published": 200,
            "payload_json": {},
        }
    ]

    monkeypatch.setattr(
        briefing_shadow,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": list(window_articles),
            "candidate_articles": list(window_articles),
        },
    )
    monkeypatch.setattr(briefing_shadow, "record_ingested_articles", lambda *args, **kwargs: None)
    monkeypatch.setattr(briefing_shadow, "get_recent_ingested_articles", lambda *args, **kwargs: list(window_articles))
    monkeypatch.setattr(
        briefing_shadow,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )
    monkeypatch.setattr(
        briefing_shadow,
        "_build_shadow_daily_batches",
        lambda **kwargs: [{"batch_index": 1, "event_count": 0, "events": []}],
    )
    monkeypatch.setattr(
        briefing_shadow,
        "_order_daily_candidate_clusters",
        lambda clusters, articles_by_id: list(clusters),
    )

    plan = briefing_shadow.prepare_shadow_daily_plan(
        _base_config(),
        fact_db_path="/tmp/fact.db",
        run_id="run-removed-surface",
        since_hours=24,
        limit=20,
    )

    assert plan["event_resolver_audit"]["prelabel_surface_status"] == "removed"
    assert plan["event_resolver_audit"]["prelabel_reason"] == "legacy_surface_removed"
    assert plan["event_resolver_audit"]["resolver_mode"] == "local_compatibility"
    assert plan["event_resolver_audit"]["fallback_reason"] == "local_compatibility_fallback"
    assert plan["event_resolver_audit"]["surface_status"] == "compatibility_fallback"
    assert plan["event_resolver_audit"]["output_cluster_count"] == 1


def test_briefing_shadow_module_does_not_import_event_clustering_v3_surface():
    source = inspect.getsource(briefing_shadow)

    assert "services.app.event_clustering_v3" not in source
