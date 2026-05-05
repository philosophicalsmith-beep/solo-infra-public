"""Tests for publish shell helper extraction."""

import json
from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_delivery as briefing_runtime_delivery


def test_publish_scored_articles_returns_dry_run_preview():
    runtime = SimpleNamespace(
        skill_name="urgent-scan",
        run_id="run-dry",
        dry_run=True,
        fact_db_path="/tmp/fact.db",
        config={"telegram": {}, "freshrss": {}},
        candidate_article_ids=[],
    )

    result = json.loads(
        briefing_runtime_delivery.publish_scored_articles(
            runtime,
            scored_articles_json=json.dumps([
                {"id": "a1", "title": "标题", "summary": "摘要", "is_urgent": True}
            ], ensure_ascii=False),
            requested_run_id="run-dry",
            handlers={
                "has_published_run": lambda *args, **kwargs: False,
                "parse_scored_articles": lambda payload: json.loads(payload),
                "render_briefing": lambda scored_articles, urgent_only=False: ["[紧急扫描]\n- 标题"],
            },
        )
    )

    assert result["status"] == "dry_run"
    assert result["delivery_mode"] == "preview_only"
    assert result["telegram_sent"] is False
    assert "[紧急扫描]" in result["preview"]


def test_publish_scored_articles_joins_multi_message_preview():
    runtime = SimpleNamespace(
        skill_name="daily-briefing",
        run_id="run-preview",
        dry_run=True,
        fact_db_path="/tmp/fact.db",
        config={"telegram": {}, "freshrss": {}},
        candidate_article_ids=[],
    )

    result = json.loads(
        briefing_runtime_delivery.publish_scored_articles(
            runtime,
            scored_articles_json=json.dumps([
                {"id": "a1", "title": "标题", "summary": "摘要", "is_urgent": False}
            ], ensure_ascii=False),
            requested_run_id="run-preview",
            handlers={
                "has_published_run": lambda *args, **kwargs: False,
                "parse_scored_articles": lambda payload: json.loads(payload),
                "render_briefing": lambda scored_articles, urgent_only=False: ["第一张卡片", "第二张卡片"],
            },
        )
    )

    assert result["status"] == "dry_run"
    assert result["preview"] == "第一张卡片\n\n第二张卡片"


def test_publish_scored_articles_keeps_urgent_alert_path():
    runtime = SimpleNamespace(
        skill_name="urgent-scan",
        run_id="run-urgent",
        dry_run=False,
        fact_db_path="/tmp/fact.db",
        config={
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
            "freshrss": {"url": "http://rss", "user": "u", "api_password": "p"},
        },
        candidate_article_ids=["a1", "a2"],
    )
    recorded = {}

    result = json.loads(
        briefing_runtime_delivery.publish_scored_articles(
            runtime,
            scored_articles_json=json.dumps([
                {"id": "a1", "title": "标题", "summary": "摘要", "is_urgent": True}
            ], ensure_ascii=False),
            requested_run_id="run-urgent",
            handlers={
                "has_published_run": lambda *args, **kwargs: False,
                "parse_scored_articles": lambda payload: json.loads(payload),
                "get_auth_token": lambda *args, **kwargs: "token",
                "publish_briefing_message": lambda **kwargs: recorded.update({"publish_kwargs": kwargs}) or {
                    "article_ids": ["a1"],
                    "read_count": 0,
                    "read_article_ids": [],
                },
                "record_publication": lambda fact_db_path, run_id, skill_name, article_ids: recorded.update({"published_ids": list(article_ids)}),
                "mark_event_clusters_pushed": lambda fact_db_path, run_id, article_ids: recorded.update({"pushed_ids": list(article_ids)}),
                "mark_articles_alerted": lambda fact_db_path, run_id, skill_name, article_ids: recorded.update({"alerted_ids": list(article_ids)}),
                "mark_event_clusters_alerted": lambda fact_db_path, run_id, article_ids: recorded.update({"alerted_cluster_ids": list(article_ids)}),
                "apply_daily_publish_side_effects": lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("urgent path 不应进入 daily side effects")),
            },
        )
    )

    assert result["status"] == "published"
    assert result["archive_summary"] == {"decision_count": 0, "exported_count": 0, "failed_exports": 0}
    assert recorded["publish_kwargs"]["readback_article_ids"] is None
    assert result["read_article_count"] == 0
    assert recorded["alerted_ids"] == ["a1"]
    assert recorded["alerted_cluster_ids"] == ["a1"]


def test_publish_scored_articles_applies_daily_side_effects():
    runtime = SimpleNamespace(
        skill_name="daily-briefing",
        run_id="run-daily",
        dry_run=False,
        fact_db_path="/tmp/fact.db",
        config={
            "telegram": {"bot_token": "bot", "chat_id": "chat"},
            "freshrss": {"url": "http://rss", "user": "u", "api_password": "p"},
        },
        candidate_article_ids=["a1", "a2"],
    )
    recorded = {}

    result = json.loads(
        briefing_runtime_delivery.publish_scored_articles(
            runtime,
            scored_articles_json=json.dumps([
                {"id": "a1", "title": "标题", "summary": "摘要", "is_urgent": False}
            ], ensure_ascii=False),
            requested_run_id="run-daily",
            handlers={
                "has_published_run": lambda *args, **kwargs: False,
                "parse_scored_articles": lambda payload: json.loads(payload),
                "get_auth_token": lambda *args, **kwargs: "token",
                "publish_briefing_message": lambda **kwargs: {
                    "article_ids": ["a1"],
                    "read_count": 2,
                    "read_article_ids": ["a1", "a2"],
                },
                "record_publication": lambda *args, **kwargs: recorded.update({"publication": True}),
                "mark_event_clusters_pushed": lambda *args, **kwargs: recorded.update({"pushed": True}),
                "mark_articles_alerted": lambda *args, **kwargs: None,
                "mark_event_clusters_alerted": lambda *args, **kwargs: None,
                "apply_daily_publish_side_effects": lambda runtime_obj, normalized_run_id, scored_articles, result, handlers=None: recorded.update({"daily_side_effects": True, "result_ids": result["article_ids"]}) or {"decision_count": 1, "exported_count": 1, "failed_exports": 0},
            },
        )
    )

    assert result["status"] == "published"
    assert result["read_article_count"] == 2
    assert result["archive_summary"]["exported_count"] == 1
    assert recorded["daily_side_effects"] is True
    assert recorded["result_ids"] == ["a1"]


def test_publish_scored_articles_short_circuits_duplicate_run():
    runtime = SimpleNamespace(
        skill_name="daily-briefing",
        run_id="run-dup",
        dry_run=False,
        fact_db_path="/tmp/fact.db",
        config={"telegram": {}, "freshrss": {}},
        candidate_article_ids=[],
    )

    result = json.loads(
        briefing_runtime_delivery.publish_scored_articles(
            runtime,
            scored_articles_json="[]",
            requested_run_id="run-dup",
            handlers={
                "has_published_run": lambda *args, **kwargs: True,
                "parse_scored_articles": lambda payload: (_ for _ in ()).throw(AssertionError("duplicate run 不应再解析 payload")),
            },
        )
    )

    assert result == {"status": "skipped", "reason": "duplicate_run", "run_id": "run-dup"}
