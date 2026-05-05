"""Compatibility checks for extracted briefing runtime registry builder."""

import json
from types import SimpleNamespace

import pytest

import solo_agent.control_plane.command_center_bundle as command_center_bundle_module
import solo_agent.control_plane.calendar_time_bundle as calendar_time_bundle_module
import solo_agent.control_plane.lifelog_skill_bundle as lifelog_skill_bundle_module
import solo_agent.control_plane.mail_triage_bundle as mail_triage_bundle_module
import solo_agent.control_plane.survival_pack_bundle as survival_pack_bundle_module
from solo_agent.tools import briefing_runtime_registry
from solo_agent.tools import briefing_tools


def test_briefing_runtime_registry_registers_expected_tools():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="urgent-scan",
        fact_db_path="/tmp/fact.db",
        run_id="run-1",
        config={
            "web_search": {"api_key": "test-key"},
            "knowledge_base": {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/kb/vectors"},
            "embedding": {"api_key": "", "model": ""},
        },
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            # Weekly handlers
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            # Historical handlers
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    assert sorted(item["function"]["name"] for item in registry.list_for_llm()) == [
        "find_related_historical_events",
        "get_article_detail",
        "get_articles",
        "get_calendar_time_status_bundle",
        "get_command_center_bundle",
        "get_event_cluster_detail",
        "get_event_clusters",
        "get_lifelog_skill_status_bundle",
        "get_mail_triage_status_bundle",
        "get_survival_pack_status_bundle",
        "get_weekly_stats",
        "merge_similar_articles",
        "publish_briefing",
        "publish_weekly_digest",
        "search_private_knowledge_base",
        "web_search",
    ]


def test_briefing_runtime_registry_exposes_related_history_lookup():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="event-followup",
        fact_db_path="/tmp/fact.db",
        run_id="run-history",
    )
    captured = {}

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda db_path, event_titles, exclude_run_id, lookback_days=14: captured.update(
                {
                    "db_path": db_path,
                    "event_titles": list(event_titles),
                    "exclude_run_id": exclude_run_id,
                    "lookback_days": lookback_days,
                }
            )
            or {
                event_titles[0]: [
                    {"title": "旧事件", "run_id": "run-old", "created_at": "2026-03-30 10:00:00", "similarity": 0.8}
                ]
            },
        },
    )

    result = registry.call("find_related_historical_events", event_title="MCP 协议更新", lookback_days=21)

    assert captured == {
        "db_path": "/tmp/fact.db",
        "event_titles": ["MCP 协议更新"],
        "exclude_run_id": "run-history",
        "lookback_days": 21,
    }
    assert result == '[{"title": "旧事件", "run_id": "run-old", "created_at": "2026-03-30 10:00:00", "similarity": 0.8}]'


def test_briefing_runtime_registry_exposes_web_search_tool():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="event-followup",
        fact_db_path="/tmp/fact.db",
        run_id="run-search",
        config={
            "web_search": {
                "api_key": "key",
                "provider": "tavily",
                "base_url": "https://api.tavily.com/search",
                "search_depth": "advanced",
                "timeout_seconds": 15.0,
                "include_domains": ["example.com"],
            }
        },
    )
    captured = {}

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda query, **kwargs: captured.update({"query": query, **kwargs}) or {
                "status": "ok",
                "provider": "tavily",
                "query": query,
                "result_count": 1,
                "results": [
                    {
                        "title": "MCP",
                        "url": "https://example.com/mcp",
                        "snippet": "summary",
                        "source": "Example",
                        "score": 0.9,
                        "published_at": "2026-04-01",
                    }
                ],
            },
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = registry.call("web_search", query="MCP protocol", max_results=3)

    assert captured == {
        "query": "MCP protocol",
        "api_key": "key",
        "provider": "tavily",
        "base_url": "https://api.tavily.com/search",
        "max_results": 3,
        "search_depth": "advanced",
        "timeout_seconds": 15.0,
        "include_domains": ["example.com"],
    }
    assert result == '{"status": "ok", "provider": "tavily", "query": "MCP protocol", "result_count": 1, "results": [{"title": "MCP", "url": "https://example.com/mcp", "snippet": "summary", "source": "Example", "score": 0.9, "published_at": "2026-04-01"}]}'


def test_briefing_runtime_registry_exposes_web_search_tool_without_api_key():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="daily-briefing",
        fact_db_path="/tmp/fact.db",
        run_id="run-search-unconfigured",
        config={"web_search": {}},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = registry.call("web_search", query="MCP protocol", max_results=3)

    assert registry.has_tool("web_search") is True
    assert result == (
        '{"status": "unavailable", "reason": "web_search_not_configured", '
        '"query": "MCP protocol", "result_count": 0, "results": []}'
    )


def test_briefing_runtime_registry_command_center_bundle_uses_runtime_scope(monkeypatch):
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="urgent-scan",
        fact_db_path="/tmp/fact.db",
        run_id="run-scope",
        principal_id="local-operator",
        capability_profile="workflow_operator",
        cockpit_name="local_operator",
        session_id="local_operator:local-operator",
        config={
            "state": {"fact_db": "/tmp/fact.db"},
            "web_search": {"api_key": "test-key"},
            "knowledge_base": {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/kb/vectors"},
            "embedding": {"api_key": "", "model": ""},
        },
    )
    captured = {}

    monkeypatch.setattr(
        command_center_bundle_module,
        "build_command_center_bundle",
        lambda **kwargs: captured.update(kwargs) or {"status": "ok"},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = json.loads(registry.call("get_command_center_bundle", limit=3, max_gap_hours=12))

    assert result["status"] == "ok"
    assert captured["principal_id"] == "local-operator"
    assert captured["capability_profile"] == "workflow_operator"
    assert captured["cockpit_name"] == "local_operator"
    assert captured["session_id"] == "local_operator:local-operator"
    assert captured["limit"] == 3
    assert captured["max_gap_hours"] == 12


def test_briefing_runtime_registry_exposes_survival_pack_status_bundle(monkeypatch):
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="urgent-scan",
        fact_db_path="/tmp/fact.db",
        run_id="run-survival",
        config={"state": {"fact_db": "/tmp/fact.db"}},
    )
    captured = {}

    monkeypatch.setattr(
        survival_pack_bundle_module,
        "build_survival_pack_bundle",
        lambda **kwargs: captured.update(kwargs) or {"status": "attention", "surface": "survival_pack"},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = json.loads(registry.call("get_survival_pack_status_bundle"))

    assert result["status"] == "attention"
    assert result["surface"] == "survival_pack"
    assert captured["repo_root"]
    assert captured["runtime_config"] == runtime.config


def test_briefing_runtime_registry_exposes_mail_triage_status_bundle(monkeypatch):
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="urgent-scan",
        fact_db_path="/tmp/fact.db",
        run_id="run-mail",
        config={"state": {"fact_db": "/tmp/fact.db"}},
    )
    captured = {}

    monkeypatch.setattr(
        mail_triage_bundle_module,
        "build_mail_triage_bundle",
        lambda **kwargs: captured.update(kwargs)
        or {"status": "ok", "surface": "mail_triage", "write_mode": "preview_only"},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = json.loads(registry.call("get_mail_triage_status_bundle"))

    assert result["status"] == "ok"
    assert result["surface"] == "mail_triage"
    assert result["write_mode"] == "preview_only"
    assert captured["runtime_config"] == runtime.config


def test_briefing_runtime_registry_exposes_calendar_time_status_bundle(monkeypatch):
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="urgent-scan",
        fact_db_path="/tmp/fact.db",
        run_id="run-calendar",
        config={"state": {"fact_db": "/tmp/fact.db"}},
    )
    captured = {}

    monkeypatch.setattr(
        calendar_time_bundle_module,
        "build_calendar_time_bundle",
        lambda **kwargs: captured.update(kwargs)
        or {"status": "ok", "surface": "calendar_time", "write_mode": "read_only"},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = json.loads(registry.call("get_calendar_time_status_bundle"))

    assert result["status"] == "ok"
    assert result["surface"] == "calendar_time"
    assert result["write_mode"] == "read_only"
    assert captured["runtime_config"] == runtime.config


def test_briefing_runtime_registry_exposes_lifelog_skill_status_bundle(monkeypatch):
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="lifelog-digest",
        fact_db_path="/tmp/fact.db",
        run_id="run-lifelog-skill",
        config={"state": {"fact_db": "/tmp/fact.db"}},
    )
    captured = {}

    monkeypatch.setattr(
        lifelog_skill_bundle_module,
        "build_lifelog_skill_bundle",
        lambda **kwargs: captured.update(kwargs)
        or {"status": "ok", "surface": "lifelog_skill", "write_mode": "read_only"},
    )

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = json.loads(registry.call("get_lifelog_skill_status_bundle"))

    assert result["status"] == "ok"
    assert result["surface"] == "lifelog_skill"
    assert result["write_mode"] == "read_only"
    assert captured["runtime_config"] == runtime.config


def test_briefing_runtime_registry_exposes_private_kb_search_tool():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="event-followup",
        fact_db_path="/tmp/fact.db",
        run_id="run-kb",
        config={
            "embedding": {
                "api_key": "embed-key",
                "model": "bge-m3",
                "base_url": "https://embed.example.com",
            },
            "knowledge_base": {
                "db_path": "~/.solo-infra/knowledge_base.db",
                "vector_store_path": "~/.solo-infra/knowledge/vectors",
                "filters": {"source_type": "daily_briefing_archive"},
            },
        },
    )
    captured = {}

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "search_private_knowledge_base": lambda query, **kwargs: captured.update({"query": query, **kwargs}) or {
                "status": "ok",
                "query": query,
                "result_count": 1,
                "results": [
                    {
                        "title": "MCP briefing note",
                        "document_id": "doc-1",
                        "snippet": "private note",
                        "score": 0.86,
                        "metadata": {"source_type": "daily_briefing_archive", "run_id": "run-1"},
                    }
                ],
            },
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    result = registry.call("search_private_knowledge_base", query="MCP protocol", max_results=4)

    assert captured == {
        "query": "MCP protocol",
        "db_path": "~/.solo-infra/knowledge_base.db",
        "vector_store_path": "~/.solo-infra/knowledge/vectors",
        "embedding_api_key": "embed-key",
        "embedding_model": "bge-m3",
        "embedding_base_url": "https://embed.example.com",
        "top_k": 4,
        "filters": {"source_type": "daily_briefing_archive"},
    }
    assert result == '{"status": "ok", "query": "MCP protocol", "result_count": 1, "results": [{"title": "MCP briefing note", "document_id": "doc-1", "snippet": "private note", "score": 0.86, "metadata": {"source_type": "daily_briefing_archive", "run_id": "run-1"}}]}'


def test_briefing_runtime_registry_private_kb_defaults_to_unfiltered_search():
    runtime = SimpleNamespace(
        dry_run=False,
        precomputed_daily_plan=None,
        skill_name="event-followup",
        fact_db_path="/tmp/fact.db",
        run_id="run-kb",
        config={
            "embedding": {
                "api_key": "embed-key",
                "model": "bge-m3",
                "base_url": "https://embed.example.com",
            },
            "knowledge_base": {
                "db_path": "~/.solo-infra/knowledge_base.db",
                "vector_store_path": "~/.solo-infra/knowledge/vectors",
            },
        },
    )
    captured = {}

    registry = briefing_runtime_registry.build_registry(
        runtime,
        handlers={
            "serial_shadow_event_detail_limit": 6,
            "serial_shadow_article_detail_limit": 5,
            "search_web": lambda *args, **kwargs: {},
            "search_private_knowledge_base": lambda query, **kwargs: captured.update({"query": query, **kwargs}) or {
                "status": "ok",
                "query": query,
                "result_count": 0,
                "results": [],
            },
            "get_daily_shadow_articles": lambda *args, **kwargs: "[]",
            "get_non_daily_articles": lambda *args, **kwargs: "[]",
            "daily_shadow_handlers": {},
            "non_daily_handlers": {},
            "get_event_clusters": lambda *args, **kwargs: "[]",
            "serialize_event_cluster_summaries": lambda *args, **kwargs: [],
            "get_event_cluster_detail": lambda *args, **kwargs: "{}",
            "serialize_event_cluster_detail": lambda *args, **kwargs: {},
            "get_article_detail": lambda *args, **kwargs: "{}",
            "serialize_article_detail": lambda *args, **kwargs: {},
            "merge_similar_articles": lambda *args, **kwargs: "[]",
            "parse_article_ids": lambda article_ids: [],
            "merge_articles": lambda articles: [],
            "serialize_article_summaries": lambda articles, cluster_meta_by_article_id=None: [],
            "publish_scored_articles": lambda *args, **kwargs: "{}",
            "has_published_run": lambda *args, **kwargs: False,
            "parse_scored_articles": lambda payload: [],
            "render_briefing": lambda *args, **kwargs: [],
            "get_auth_token": lambda *args, **kwargs: "",
            "publish_briefing_message": lambda *args, **kwargs: {},
            "record_publication": lambda *args, **kwargs: None,
            "mark_event_clusters_pushed": lambda *args, **kwargs: None,
            "mark_articles_alerted": lambda *args, **kwargs: None,
            "mark_event_clusters_alerted": lambda *args, **kwargs: None,
            "apply_daily_publish_side_effects": lambda *args, **kwargs: {},
            "get_weekly_stats": lambda *args, **kwargs: "{}",
            "send_message": lambda *args, **kwargs: None,
            "find_related_historical_events": lambda *args, **kwargs: {},
        },
    )

    registry.call("search_private_knowledge_base", query="MCP protocol", max_results=4)

    assert captured["query"] == "MCP protocol"
    assert captured["filters"] is None


def test_briefing_runtime_build_registry_delegates_to_registry_module(monkeypatch, tmp_path):
    captured = {}

    def fake_build_registry(runtime, *, handlers):
        captured["runtime"] = runtime
        captured["handlers"] = dict(handlers)
        return "registry-object"

    monkeypatch.setattr(briefing_tools._runtime_registry, "build_registry", fake_build_registry)

    runtime = briefing_tools.BriefingRuntime(
        config={"state": {}, "freshrss": {}, "telegram": {}, "prefilter": {}},
        skill_name="daily-briefing",
        run_id="run-1",
        fact_db_path=str(tmp_path / "fact.db"),
    )

    registry = runtime.build_registry()

    assert registry == "registry-object"
    assert captured["runtime"] is runtime
    assert callable(captured["handlers"]["get_daily_shadow_articles"])
    assert callable(captured["handlers"]["get_non_daily_articles"])
    assert callable(captured["handlers"]["apply_daily_publish_side_effects"])
