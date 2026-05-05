"""Briefing runtime integration tests with monkeypatched services."""

import inspect
import json
import sqlite3
from pathlib import Path

import pytest

import solo_agent.tools.briefing_tools as briefing_tools
from solo_agent.core.config import load_runtime_config
from solo_agent.core.fact_store import init_fact_tables
from solo_agent.tools.briefing_tools import BriefingRuntime


RECENT_PUBLISHED = 2_000_000_000


def _make_cluster(event_id: str, *articles: dict, **overrides) -> list[dict]:
    ordered = [dict(article) for article in articles]
    representative = ordered[0]
    members = []
    for index, article in enumerate(ordered):
        members.append(
            {
                "article_id": str(article.get("id", "") or ""),
                "title": str(article.get("title", "") or ""),
                "published": int(article.get("published", 0) or 0),
                "role": "representative" if index == 0 else "incremental",
                "title_similarity": 1.0 if index == 0 else 0.8,
            }
        )
    payload = {
        "event_id": event_id,
        "title": str(representative.get("title", "") or ""),
        "representative_article_id": str(representative.get("id", "") or ""),
        "cluster_size": len(ordered),
        "duplicate_count": 0,
        "incremental_count": max(0, len(ordered) - 1),
        "members": members,
    }
    payload.update(overrides)
    return [payload]


def test_briefing_tools_module_does_not_import_event_clustering_v3_surface():
    source = inspect.getsource(briefing_tools)

    assert "services.app.event_clustering_v3" not in source


def _base_config(tmp_path):
    return {
        "prefilter": {
            "fetch_limit": 1000,
            "max_articles": 50,
            "dedup_title_threshold": 0.8,
            "skip_already_pushed": True,
        },
        "archival": {
            "enabled": True,
            "score_auto_archive": 80,
            "score_core_domain_archive": 70,
            "score_promote_candidate": 90,
            "staging_dir": str(tmp_path / "staging"),
            "core_domain_keywords": ["ai", "科技", "世界"],
            "non_archive_keywords": ["娱乐", "体育", "促销"],
        },
        "freshrss": {
            "url": "http://freshrss.local",
            "user": "user",
            "api_password": "pwd",
        },
        "telegram": {
            "bot_token": "bot",
            "chat_id": "chat",
        },
        "daily_commit": {
            "max_publish_events": 10,
            "min_publish_batches": 4,
            "min_publish_coverage_ratio": 0.25,
            "max_readback_articles": 15,
            "max_archive_exports": 10,
            "parent_archive_staging_dir": str(tmp_path / "parent-staging"),
        },
    }


def test_briefing_runtime_get_articles_and_merge(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            },
            {
                "id": "a2",
                "title": "库克终于掏出底牌",
                "content": "苹果今天发布了新机，主打更强芯片。",
                "url": "https://example.com/a2",
                "source": "B",
                "published": RECENT_PUBLISHED - 1,
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-1",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))
    merged = json.loads(registry.call("merge_similar_articles", article_ids='["a1","a2"]'))

    assert len(articles) == 1
    assert articles[0]["id"] == "a1"
    assert "content" not in articles[0]
    assert len(merged) == 1
    assert sorted(merged[0]["merged_ids"]) == ["a1", "a2"]

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        row = conn.execute(
            "SELECT title, first_seen_skill FROM ingested_articles WHERE article_id = 'a1'"
        ).fetchone()
        cluster_row = conn.execute(
            "SELECT cluster_size, duplicate_count, incremental_count FROM event_clusters WHERE run_id = 'run-1'"
        ).fetchone()
    assert row == ("苹果发布新机", "daily-briefing")
    assert cluster_row[0] == 2
    assert (cluster_row[1] + cluster_row[2]) == 1


def test_briefing_runtime_get_article_detail_returns_full_content(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机，带来更长的正文内容。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            }
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-detail",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    detail = json.loads(registry.call("get_article_detail", article_id="a1"))

    assert detail["id"] == "a1"
    assert detail["content"] == "苹果今天发布了新机，带来更长的正文内容。"


def test_daily_get_articles_reads_from_local_shadow_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [],
            "candidate_articles": [],
        },
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-shadow",
        fact_db_path=str(tmp_path / "fact.db"),
    )

    briefing_tools.record_ingested_articles(
        str(tmp_path / "fact.db"),
        "run-urgent",
        "urgent-scan",
        [
            {
                "id": "a1",
                "title": "白天已预警的大事",
                "content": "这是白天 urgent 已经看到的内容。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            }
        ],
    )
    briefing_tools.mark_articles_alerted(
        str(tmp_path / "fact.db"),
        "run-urgent",
        "urgent-scan",
        ["a1"],
    )

    registry = runtime.build_registry()
    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert len(articles) == 1
    assert articles[0]["id"] == "a1"
    assert articles[0]["title"] == "白天已预警的大事"


def test_get_event_clusters_returns_shadow_cluster_context(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            },
            {
                "id": "a2",
                "title": "库克终于掏出底牌",
                "content": "苹果今天发布了新机，主打更强芯片。",
                "url": "https://example.com/a2",
                "source": "B",
                "published": RECENT_PUBLISHED - 1,
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-clusters",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    clusters = json.loads(registry.call("get_event_clusters"))

    assert len(clusters) == 1
    assert clusters[0]["cluster_size"] == 2
    assert clusters[0]["representative_article_id"] == "a1"
    assert clusters[0]["representative_source"] == "A"
    assert clusters[0]["source_count"] == 2
    assert "members" not in clusters[0]


def test_get_event_cluster_detail_returns_members(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            },
            {
                "id": "a2",
                "title": "库克终于掏出底牌",
                "content": "苹果今天发布了新机，主打更强芯片。",
                "url": "https://example.com/a2",
                "source": "B",
                "published": RECENT_PUBLISHED - 1,
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-cluster-detail",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    clusters = json.loads(registry.call("get_event_clusters"))
    detail = json.loads(
        registry.call(
            "get_event_cluster_detail",
            event_id=clusters[0]["event_id"],
        )
    )

    assert detail["cluster_size"] == 2
    assert detail["members"][0]["role"] == "representative"
    assert detail["members"][0]["source"] == "A"


def test_shadow_serial_get_event_cluster_detail_has_budget(monkeypatch, tmp_path):
    articles = [
        {
            "id": "a1",
            "title": "苹果发布新机",
            "content": "苹果今天发布了新机。",
            "url": "https://example.com/a1",
            "source": "A",
            "published": RECENT_PUBLISHED,
        },
        {
            "id": "a2",
            "title": "库克终于掏出底牌",
            "content": "苹果今天发布了新机，主打更强芯片。",
            "url": "https://example.com/a2",
            "source": "B",
            "published": RECENT_PUBLISHED - 1,
        },
    ]
    clusters = _make_cluster("event-budget-001", *articles)

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-serial-budget",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
        daily_batch_index=1,
        precomputed_daily_plan={
            "snapshot_articles": articles,
            "candidate_articles": articles,
            "window_articles": articles,
            "deduped_window_articles": articles,
            "full_window_clusters": clusters,
            "ordered_clusters": clusters,
            "batches": briefing_tools._build_shadow_daily_batches(
                full_window_clusters=clusters,
                articles_by_id={article["id"]: dict(article) for article in articles},
                batch_size=50,
            ),
            "articles_by_id": {article["id"]: dict(article) for article in articles},
        },
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    serialized_clusters = json.loads(registry.call("get_event_clusters"))
    event_id = serialized_clusters[0]["event_id"]

    for _ in range(briefing_tools.SERIAL_SHADOW_EVENT_DETAIL_LIMIT):
        detail = json.loads(
            registry.call(
                "get_event_cluster_detail",
                event_id=event_id,
            )
        )
        assert detail["cluster_size"] == 2

    exhausted = json.loads(registry.call("get_event_cluster_detail", event_id=event_id))
    assert exhausted["budget_exhausted"] is True
    assert "已达到本批预算" in exhausted["message"]


def test_shadow_serial_get_article_detail_has_budget(monkeypatch, tmp_path):
    articles = [
        {
            "id": "a1",
            "title": "苹果发布新机",
            "content": "苹果今天发布了新机。",
            "url": "https://example.com/a1",
            "source": "A",
            "published": RECENT_PUBLISHED,
        },
        {
            "id": "a2",
            "title": "库克终于掏出底牌",
            "content": "苹果今天发布了新机，主打更强芯片。",
            "url": "https://example.com/a2",
            "source": "B",
            "published": RECENT_PUBLISHED - 1,
        },
    ]
    clusters = _make_cluster("event-article-001", *articles)

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-serial-article-budget",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
        daily_batch_index=1,
        precomputed_daily_plan={
            "snapshot_articles": articles,
            "candidate_articles": articles,
            "window_articles": articles,
            "deduped_window_articles": articles,
            "full_window_clusters": clusters,
            "ordered_clusters": clusters,
            "batches": briefing_tools._build_shadow_daily_batches(
                full_window_clusters=clusters,
                articles_by_id={article["id"]: dict(article) for article in articles},
                batch_size=50,
            ),
            "articles_by_id": {article["id"]: dict(article) for article in articles},
        },
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    for _ in range(briefing_tools.SERIAL_SHADOW_ARTICLE_DETAIL_LIMIT):
        detail = json.loads(
            registry.call(
                "get_article_detail",
                article_id="a1",
            )
        )
        assert detail["id"] == "a1"

    exhausted = json.loads(registry.call("get_article_detail", article_id="a1"))
    assert exhausted["budget_exhausted"] is True
    assert "已达到本批预算" in exhausted["message"]


def test_publish_briefing_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setattr(briefing_tools, "get_auth_token", lambda *args: "auth-token")
    calls = []
    (tmp_path / "staging").mkdir()

    monkeypatch.setattr(
        briefing_tools,
        "publish_briefing_message",
        lambda **kwargs: calls.append(kwargs) or {
            "message": "ok",
            "read_count": 2,
            "article_ids": ["a1"],
            "read_article_ids": kwargs.get("readback_article_ids") or ["a1"],
        },
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-1",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    runtime.articles_by_id = {
        "a1": {
            "id": "a1",
            "title": "标题",
            "content": "正文",
            "url": "https://example.com",
            "source": "源",
            "published": RECENT_PUBLISHED,
        },
        "a2": {
            "id": "a2",
            "title": "备选",
            "content": "候选正文",
            "url": "https://example.com/2",
            "source": "源2",
            "published": RECENT_PUBLISHED - 1,
        },
    }
    runtime.candidate_article_ids = ["a1", "a2"]

    payload = json.dumps(
        [
            {
                "id": "a1",
                "title": "标题",
                "source": "源",
                "url": "https://example.com",
                "score": 90,
                "summary": "摘要",
                "ai_category": "科技",
                "is_urgent": False,
                "event_id": "event-001",
                "event_title": "某个事件",
                "event_role": "representative",
                "folded_count": 1,
                "incremental_note": "补充信息",
                "related_sources": ["源2"],
            }
        ],
        ensure_ascii=False,
    )

    first = json.loads(registry.call("publish_briefing", scored_articles_json=payload, run_id="run-1"))
    second = json.loads(registry.call("publish_briefing", scored_articles_json=payload, run_id="run-1"))

    assert first["status"] == "published"
    assert first["read_article_count"] == 2
    assert first["archive_summary"]["exported_count"] == 1
    assert second["status"] == "skipped"
    assert second["reason"] == "duplicate_run"
    assert calls[0]["readback_article_ids"] == ["a1", "a2"]


def test_publish_briefing_supports_dry_run(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "publish_briefing_message",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("dry-run 不应触发真实发送")),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="urgent-scan",
        run_id="run-dry",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
    )
    registry = runtime.build_registry()

    payload = json.dumps(
        [
            {
                "id": "a1",
                "title": "标题",
                "source": "源",
                "url": "https://example.com",
                "score": 98,
                "summary": "摘要",
                "ai_category": "世界",
                "is_urgent": True,
            }
        ],
        ensure_ascii=False,
    )

    result = json.loads(
        registry.call("publish_briefing", scored_articles_json=payload, run_id="run-dry")
    )

    assert result["status"] == "dry_run"
    assert result["delivery_mode"] == "preview_only"
    assert result["article_count"] == 1
    assert result["telegram_sent"] is False
    assert result["readback_applied"] is False
    assert result["side_effects_applied"] is False
    assert "未发送 Telegram" in result["message"]
    assert result["preview"].startswith("🚨 <b>重要资讯</b>")
    assert "标题" in result["preview"]


def test_publish_briefing_tool_description_changes_in_dry_run(tmp_path):
    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-dry-desc",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
    )

    registry = runtime.build_registry()

    assert registry.get_spec("publish_briefing").description == "仅生成结构化简报预览，不发送 Telegram、不回写已读"


def test_urgent_publish_skips_immediate_readback(monkeypatch, tmp_path):
    monkeypatch.setattr(briefing_tools, "get_auth_token", lambda *args: "auth-token")
    calls = []
    monkeypatch.setattr(
        briefing_tools,
        "publish_briefing_message",
        lambda **kwargs: calls.append(kwargs) or {
            "message": "ok",
            "read_count": 0,
            "article_ids": ["a1"],
            "read_article_ids": [],
        },
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="urgent-scan",
        run_id="run-urgent",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    runtime.articles_by_id = {
        "a1": {"id": "a1", "title": "标题", "content": "正文"},
        "a2": {"id": "a2", "title": "标题2", "content": "正文2"},
    }
    runtime.candidate_article_ids = ["a1", "a2"]
    briefing_tools.record_ingested_articles(
        str(tmp_path / "fact.db"),
        "run-urgent",
        "urgent-scan",
        list(runtime.articles_by_id.values()),
    )
    briefing_tools.record_event_clusters(
        str(tmp_path / "fact.db"),
        "run-urgent",
        "urgent-scan",
        [
            {
                "event_id": "event-urgent-001",
                "title": "紧急事件",
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "标题", "published": RECENT_PUBLISHED, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "duplicate", "title": "标题2", "published": RECENT_PUBLISHED - 1, "title_similarity": 0.92},
                ],
            }
        ],
    )
    registry = runtime.build_registry()

    payload = json.dumps(
        [
            {
                "id": "a1",
                "title": "标题",
                "source": "源",
                "url": "https://example.com",
                "score": 98,
                "summary": "摘要",
                "ai_category": "世界",
                "is_urgent": True,
            }
        ],
        ensure_ascii=False,
    )

    result = json.loads(registry.call("publish_briefing", scored_articles_json=payload, run_id="run-urgent"))

    assert result["status"] == "published"
    assert result["read_article_count"] == 0
    assert result["archive_summary"]["decision_count"] == 0
    assert calls[0]["readback_article_ids"] is None

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        row = conn.execute(
            "SELECT alerted_at, settled_at FROM ingested_articles WHERE article_id = 'a1'"
        ).fetchone()
        cluster_row = conn.execute(
            "SELECT alerted_at, settled_at, pushed_at, pushed_article_count FROM event_clusters WHERE run_id = 'run-urgent'"
        ).fetchone()
    assert row is not None
    assert row[0]
    assert row[1] == ""
    assert cluster_row is not None
    assert cluster_row[0]
    assert cluster_row[1] == ""
    assert cluster_row[2]
    assert cluster_row[3] == 1


def test_daily_publish_marks_candidate_articles_settled(monkeypatch, tmp_path):
    monkeypatch.setattr(briefing_tools, "get_auth_token", lambda *args: "auth-token")
    (tmp_path / "staging").mkdir()
    monkeypatch.setattr(
        briefing_tools,
        "publish_briefing_message",
        lambda **kwargs: {
            "message": "ok",
            "read_count": 2,
            "article_ids": ["a1"],
            "read_article_ids": kwargs.get("readback_article_ids") or ["a1"],
        },
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-settle",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    runtime.articles_by_id = {
        "a1": {"id": "a1", "title": "标题1", "content": "正文1", "url": "https://example.com/1", "source": "源1", "published": RECENT_PUBLISHED},
        "a2": {"id": "a2", "title": "标题2", "content": "正文2", "url": "https://example.com/2", "source": "源2", "published": RECENT_PUBLISHED - 1},
    }
    runtime.candidate_article_ids = ["a1", "a2"]
    briefing_tools.record_ingested_articles(
        str(tmp_path / "fact.db"),
        "run-settle",
        "daily-briefing",
        list(runtime.articles_by_id.values()),
    )
    briefing_tools.record_event_clusters(
        str(tmp_path / "fact.db"),
        "run-settle",
        "daily-briefing",
        [
            {
                "event_id": "event-daily-001",
                "title": "某个事件",
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "标题1", "published": RECENT_PUBLISHED, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "duplicate", "title": "标题2", "published": RECENT_PUBLISHED - 1, "title_similarity": 0.95},
                ],
            }
        ],
    )

    payload = json.dumps(
        [
            {
                "id": "a1",
                "title": "标题1",
                "source": "源1",
                "url": "https://example.com/1",
                "score": 92,
                "summary": "摘要",
                "ai_category": "科技",
                "is_urgent": False,
            }
        ],
        ensure_ascii=False,
    )

    result = json.loads(registry.call("publish_briefing", scored_articles_json=payload, run_id="run-settle"))

    assert result["status"] == "published"
    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        rows = conn.execute(
            "SELECT article_id, settled_at FROM ingested_articles ORDER BY article_id"
        ).fetchall()
        cluster_row = conn.execute(
            "SELECT alerted_at, settled_at, pushed_at, pushed_article_count FROM event_clusters WHERE run_id = 'run-settle'"
        ).fetchone()
    assert rows[0][0] == "a1" and rows[0][1]
    assert rows[1][0] == "a2" and rows[1][1]
    assert cluster_row is not None
    assert cluster_row[0] == ""
    assert cluster_row[1]
    assert cluster_row[2]
    assert cluster_row[3] == 1


def test_daily_publish_records_shadow_event_settlement_plan(monkeypatch, tmp_path):
    monkeypatch.setattr(briefing_tools, "get_auth_token", lambda *args: "auth-token")
    (tmp_path / "staging").mkdir()
    monkeypatch.setattr(
        briefing_tools,
        "publish_briefing_message",
        lambda **kwargs: {
            "message": "ok",
            "read_count": 4,
            "article_ids": ["a1"],
            "read_article_ids": kwargs.get("readback_article_ids") or ["a1"],
        },
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-shadow-settlement",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    runtime.articles_by_id = {
        "a1": {"id": "a1", "title": "标题1", "content": "正文1", "url": "https://example.com/1", "source": "源1", "published": RECENT_PUBLISHED},
        "a2": {"id": "a2", "title": "标题2", "content": "正文2", "url": "https://example.com/2", "source": "源2", "published": RECENT_PUBLISHED - 1},
        "a3": {"id": "a3", "title": "标题3", "content": "正文3", "url": "https://example.com/3", "source": "源3", "published": RECENT_PUBLISHED + 1},
        "b1": {"id": "b1", "title": "标题4", "content": "正文4", "url": "https://example.com/4", "source": "源4", "published": RECENT_PUBLISHED - 2},
    }
    runtime.candidate_article_ids = ["a1", "a2", "a3", "b1"]
    runtime.shadow_event_clusters = [
        {
            "event_id": "event-daily-001",
            "title": "某个事件",
            "representative_article_id": "a1",
            "cluster_size": 3,
            "duplicate_count": 1,
            "incremental_count": 1,
            "members": [
                {"article_id": "a1", "role": "representative", "title": "标题1", "published": RECENT_PUBLISHED, "title_similarity": 1.0},
                {"article_id": "a2", "role": "duplicate", "title": "标题2", "published": RECENT_PUBLISHED - 1, "title_similarity": 0.95},
                {"article_id": "a3", "role": "incremental", "title": "标题3", "published": RECENT_PUBLISHED + 1, "title_similarity": 0.88},
            ],
        },
        {
            "event_id": "event-daily-002",
            "title": "另一个事件",
            "representative_article_id": "b1",
            "cluster_size": 1,
            "duplicate_count": 0,
            "incremental_count": 0,
            "members": [
                {"article_id": "b1", "role": "representative", "title": "标题4", "published": RECENT_PUBLISHED - 2, "title_similarity": 1.0},
            ],
        },
    ]
    briefing_tools.record_ingested_articles(
        str(tmp_path / "fact.db"),
        "run-shadow-settlement",
        "daily-briefing",
        list(runtime.articles_by_id.values()),
    )
    briefing_tools.record_event_clusters(
        str(tmp_path / "fact.db"),
        "run-shadow-settlement",
        "daily-briefing",
        runtime.shadow_event_clusters,
    )

    payload = json.dumps(
        [
            {
                "id": "a1",
                "title": "标题1",
                "source": "源1",
                "url": "https://example.com/1",
                "score": 92,
                "summary": "摘要",
                "ai_category": "科技",
                "is_urgent": False,
                "event_id": "event-daily-001",
            }
        ],
        ensure_ascii=False,
    )

    result = json.loads(registry.call("publish_briefing", scored_articles_json=payload, run_id="run-shadow-settlement"))

    assert result["status"] == "published"
    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        plans = conn.execute(
            """
            SELECT event_id, settlement_decision, readback_mode, planned_readback_article_count, held_incremental_count
            FROM shadow_event_settlement_plans
            WHERE run_id = 'run-shadow-settlement'
            ORDER BY event_id
            """
        ).fetchall()
        members = conn.execute(
            """
            SELECT event_id, article_id, member_role, would_settle, would_readback, decision_reason
            FROM shadow_event_settlement_members
            WHERE run_id = 'run-shadow-settlement'
            ORDER BY event_id, article_id
            """
        ).fetchall()

    assert plans[0] == ("event-daily-001", "would_settle", "representative+duplicate", 2, 1)
    assert plans[1] == ("event-daily-002", "would_skip", "none", 0, 0)
    assert ("event-daily-001", "a1", "representative", 1, 1, "follows_event_settlement") in members
    assert ("event-daily-001", "a2", "duplicate", 1, 1, "follows_event_settlement") in members
    assert ("event-daily-001", "a3", "incremental", 1, 0, "incremental_held_for_future_daily") in members
    assert ("event-daily-002", "b1", "representative", 0, 0, "event_not_selected_for_settlement") in members


def test_daily_get_articles_records_full_window_audit(monkeypatch, tmp_path):
    backlog_article = {
        "id": "backlog",
        "title": "较早的预警事件",
        "content": "更早出现，但仍未结算。",
        "url": "https://example.com/backlog",
        "source": "A",
        "published": RECENT_PUBLISHED - 100,
    }
    newest_article = {
        "id": "a1",
        "title": "英伟达发布新芯片",
        "content": "英伟达公布新一代数据中心芯片与定价策略。",
        "url": "https://example.com/a1",
        "source": "B",
        "published": RECENT_PUBLISHED,
    }
    second_article = {
        "id": "a2",
        "title": "苹果宣布组织调整",
        "content": "苹果高层人事调整，重新划分 Siri 和硬件团队职责。",
        "url": "https://example.com/a2",
        "source": "C",
        "published": RECENT_PUBLISHED - 1,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [newest_article, second_article, backlog_article],
            "candidate_articles": [newest_article, second_article, backlog_article],
        },
    )

    config = _base_config(tmp_path)
    config["prefilter"]["max_articles"] = 2
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    briefing_tools.record_ingested_articles(
        db_path,
        "run-urgent",
        "urgent-scan",
        [backlog_article],
    )
    briefing_tools.mark_articles_alerted(
        db_path,
        "run-urgent",
        "urgent-scan",
        ["backlog"],
    )

    runtime = BriefingRuntime(
        config=config,
        skill_name="daily-briefing",
        run_id="run-window-audit",
        fact_db_path=db_path,
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["backlog", "a1"]

    with sqlite3.connect(Path(db_path)) as conn:
        summary = conn.execute(
            """
            SELECT
                selected_batch_index,
                window_article_count,
                deduped_window_article_count,
                candidate_article_count,
                window_event_count,
                candidate_event_count,
                alerted_unsettled_article_count,
                alerted_unsettled_event_count,
                alerted_outside_candidate_event_count,
                max_article_budget
            FROM daily_window_audits
            WHERE run_id = 'run-window-audit'
            """
        ).fetchone()
        event_row = conn.execute(
            """
            SELECT has_alerted_member, in_candidate_set, excluded_reason
            FROM daily_window_events
            WHERE run_id = 'run-window-audit' AND representative_article_id = 'backlog'
            """
        ).fetchone()

    assert summary == (1, 3, 3, 2, 3, 2, 1, 1, 0, 2)
    assert event_row == (1, 1, "")


def test_daily_get_articles_uses_fetch_limit_from_config(monkeypatch, tmp_path):
    seen = {}

    def fake_prepare(**kwargs):
        seen["limit"] = kwargs["limit"]
        return {
            "snapshot_articles": [],
            "candidate_articles": [],
        }

    monkeypatch.setattr(briefing_tools, "prepare_briefing_articles", fake_prepare)

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-fetch-limit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    json.loads(registry.call("get_articles", hours=24, limit=250))

    assert seen["limit"] == 1000


def test_daily_get_articles_records_shadow_daily_batches(monkeypatch, tmp_path):
    backlog = {
        "id": "backlog",
        "title": "回补事件",
        "content": "urgent backlog",
        "url": "https://example.com/backlog",
        "source": "A",
        "published": RECENT_PUBLISHED,
        "alerted_at": "2026-03-26T01:00:00+08:00",
    }
    latest = {
        "id": "a1",
        "title": "苹果发布新机",
        "content": "苹果今天发布了新机。",
        "url": "https://example.com/a1",
        "source": "B",
        "published": RECENT_PUBLISHED - 1,
    }
    later = {
        "id": "a2",
        "title": "谷歌更新 Gemini 功能",
        "content": "Gemini 新增企业功能。",
        "url": "https://example.com/a2",
        "source": "C",
        "published": RECENT_PUBLISHED - 2,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [backlog, latest, later],
            "candidate_articles": [backlog, latest],
        },
    )

    config = _base_config(tmp_path)
    config["prefilter"]["max_articles"] = 2
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    briefing_tools.record_ingested_articles(
        db_path,
        "run-urgent",
        "urgent-scan",
        [backlog],
    )
    briefing_tools.mark_articles_alerted(
        db_path,
        "run-urgent",
        "urgent-scan",
        ["backlog"],
    )

    runtime = BriefingRuntime(
        config=config,
        skill_name="daily-briefing",
        run_id="run-batch-audit",
        fact_db_path=db_path,
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["backlog", "a1"]

    with sqlite3.connect(Path(db_path)) as conn:
        summary = conn.execute(
            """
            SELECT
                selected_batch_index,
                window_event_count,
                batch_size,
                planned_batch_count,
                current_batch_event_count,
                deferred_event_count,
                alerted_event_count,
                current_batch_alerted_event_count
            FROM shadow_daily_batch_audits
            WHERE run_id = 'run-batch-audit'
            """
        ).fetchone()
        batch_one = conn.execute(
            """
            SELECT event_id, has_alerted_member
            FROM shadow_daily_batch_events
            WHERE run_id = 'run-batch-audit' AND batch_index = 1
            ORDER BY batch_position ASC
            """
        ).fetchall()
        batch_two = conn.execute(
            """
            SELECT event_id
            FROM shadow_daily_batch_events
            WHERE run_id = 'run-batch-audit' AND batch_index = 2
            """
        ).fetchall()

    assert summary == (1, 3, 2, 2, 2, 1, 1, 1)
    assert batch_one[0][1] == 1
    assert len(batch_one) == 2
    assert len(batch_two) == 1


def test_daily_get_articles_can_select_second_shadow_batch(monkeypatch, tmp_path):
    backlog = {
        "id": "backlog",
        "title": "回补事件",
        "content": "urgent backlog",
        "url": "https://example.com/backlog",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    latest = {
        "id": "a1",
        "title": "苹果发布新机",
        "content": "苹果今天发布了新机。",
        "url": "https://example.com/a1",
        "source": "B",
        "published": RECENT_PUBLISHED - 1,
    }
    later = {
        "id": "a2",
        "title": "谷歌更新 Gemini 功能",
        "content": "Gemini 新增企业功能。",
        "url": "https://example.com/a2",
        "source": "C",
        "published": RECENT_PUBLISHED - 2,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [backlog, latest, later],
            "candidate_articles": [backlog, latest],
        },
    )

    config = _base_config(tmp_path)
    config["prefilter"]["max_articles"] = 2
    db_path = str(tmp_path / "fact.db")

    runtime = BriefingRuntime(
        config=config,
        skill_name="daily-briefing",
        run_id="run-batch-two",
        fact_db_path=db_path,
        dry_run=True,
        daily_batch_index=2,
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["a2"]
    assert articles[0]["event_id"].startswith("compat-event-")
    assert articles[0]["event_cluster_size"] == 1
    assert articles[0]["event_source_count"] == 1

    with sqlite3.connect(Path(db_path)) as conn:
        summary = conn.execute(
            """
            SELECT selected_batch_index, candidate_article_count
            FROM daily_window_audits
            WHERE run_id = 'run-batch-two'
            """
        ).fetchone()
        batch_audit = conn.execute(
            """
            SELECT selected_batch_index, current_batch_event_count, deferred_event_count
            FROM shadow_daily_batch_audits
            WHERE run_id = 'run-batch-two'
            """
        ).fetchone()

    assert summary == (2, 1)
    assert batch_audit == (2, 2, 1)


def test_daily_get_articles_can_reuse_precomputed_daily_plan(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("不应重新抓取 FreshRSS")),
    )

    first = {
        "id": "a1",
        "title": "苹果发布新机",
        "content": "苹果今天发布了新机。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "谷歌更新 Gemini 功能",
        "content": "Gemini 新增企业功能。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 1,
    }
    batches = [
        {
            "batch_index": 1,
            "event_count": 1,
            "alerted_event_count": 0,
            "first_published": RECENT_PUBLISHED,
            "last_published": RECENT_PUBLISHED,
            "events": [
                {
                    "batch_position": 1,
                    "event_id": "event-001",
                    "event_title": "苹果发布新机",
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "has_alerted_member": False,
                    "published": RECENT_PUBLISHED,
                }
            ],
        },
        {
            "batch_index": 2,
            "event_count": 1,
            "alerted_event_count": 0,
            "first_published": RECENT_PUBLISHED - 1,
            "last_published": RECENT_PUBLISHED - 1,
            "events": [
                {
                    "batch_position": 1,
                    "event_id": "event-002",
                    "event_title": "谷歌更新 Gemini 功能",
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "has_alerted_member": False,
                    "published": RECENT_PUBLISHED - 1,
                }
            ],
        },
    ]

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-precomputed-plan",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
        daily_batch_index=2,
        precomputed_daily_plan={
            "snapshot_articles": [first, second],
            "candidate_articles": [first],
            "window_articles": [first, second],
            "deduped_window_articles": [first, second],
            "full_window_clusters": [
                {
                    "event_id": "event-001",
                    "title": "苹果发布新机",
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "members": [{"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]}],
                },
                {
                    "event_id": "event-002",
                    "title": "谷歌更新 Gemini 功能",
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "members": [{"article_id": "a2", "role": "representative", "title": second["title"], "published": second["published"]}],
                },
            ],
            "ordered_clusters": [
                {
                    "event_id": "event-001",
                    "title": "苹果发布新机",
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "members": [{"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]}],
                },
                {
                    "event_id": "event-002",
                    "title": "谷歌更新 Gemini 功能",
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "members": [{"article_id": "a2", "role": "representative", "title": second["title"], "published": second["published"]}],
                },
            ],
            "articles_by_id": {"a1": first, "a2": second},
            "batches": batches,
        },
    )
    runtime.config["prefilter"]["max_articles"] = 1
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["a2"]


def test_daily_get_articles_adds_batch_scoped_digest_for_serial_batches(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("不应重新抓取 FreshRSS")),
    )

    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国的 iOS 新版本中开始加入强制年龄验证，以满足新的平台合规要求。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "content": "Apple begins mandatory age checks in the UK as part of its latest iOS rollout.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 120,
    }

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-serial-digest",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=True,
        daily_batch_index=2,
        serial_handoff_history=[{"item_count": 1, "items": [{"title": first["title"]}]}],
        precomputed_daily_plan={
            "snapshot_articles": [first, second],
            "candidate_articles": [first],
            "window_articles": [first, second],
            "deduped_window_articles": [first, second],
            "full_window_clusters": [
                {
                    "event_id": "event-001",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "members": [{"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]}],
                },
                {
                    "event_id": "event-002",
                    "title": second["title"],
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "members": [{"article_id": "a2", "role": "representative", "title": second["title"], "published": second["published"]}],
                },
            ],
            "ordered_clusters": [
                {
                    "event_id": "event-001",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "members": [{"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]}],
                },
                {
                    "event_id": "event-002",
                    "title": second["title"],
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "members": [{"article_id": "a2", "role": "representative", "title": second["title"], "published": second["published"]}],
                },
            ],
            "articles_by_id": {"a1": first, "a2": second},
            "batches": [
                {
                    "batch_index": 1,
                    "event_count": 1,
                    "alerted_event_count": 0,
                    "first_published": RECENT_PUBLISHED,
                    "last_published": RECENT_PUBLISHED,
                    "events": [{"batch_position": 1, "event_id": "event-001", "event_title": first["title"], "representative_article_id": "a1", "cluster_size": 1, "has_alerted_member": False, "published": RECENT_PUBLISHED}],
                },
                {
                    "batch_index": 2,
                    "event_count": 1,
                    "alerted_event_count": 0,
                    "first_published": RECENT_PUBLISHED - 120,
                    "last_published": RECENT_PUBLISHED - 120,
                    "events": [{"batch_position": 1, "event_id": "event-002", "event_title": second["title"], "representative_article_id": "a2", "cluster_size": 1, "has_alerted_member": False, "published": RECENT_PUBLISHED - 120}],
                },
            ],
        },
    )
    runtime.config["prefilter"]["max_articles"] = 1
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["a2"]
    assert articles[0]["event_priority_hint"] == "fresh_single_event"
    assert articles[0]["event_handoff_status"] == "possible_follow_up"
    assert first["title"] in articles[0]["event_handoff_titles"]
    assert "前序批次" in articles[0]["event_decision_hint"]
    assert "Apple begins mandatory age checks in the UK" in articles[0]["event_representative_excerpt"]


def test_build_shadow_parent_commit_plan_aggregates_batches(monkeypatch, tmp_path):
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国的 iOS 新版本中开始加入强制年龄验证。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "content": "Apple begins mandatory age checks in the UK as part of its latest iOS rollout.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }
    finance = {
        "id": "a3",
        "title": "中国移动 2025 年算力投资同比增长 62.4%",
        "content": "中国移动继续扩大 AI 算力投资。",
        "url": "https://example.com/a3",
        "source": "C",
        "published": RECENT_PUBLISHED - 120,
    }

    monkeypatch.setattr(
        briefing_tools,
        "decide_archives",
        lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
            "decisions": [
                {
                    "article_id": "a1",
                    "decision": "archived",
                    "archive_reason": "high_score",
                    "score": 91,
                    "ai_category": "科技",
                    "representative_id": None,
                },
                {
                    "article_id": "a3",
                    "decision": "dismissed",
                    "archive_reason": "score_below_archive_threshold",
                    "score": 72,
                    "ai_category": "基础设施",
                    "representative_id": None,
                },
            ],
            "exports": [{"article_id": "a1"}],
        },
    )

    plan = briefing_tools.build_shadow_parent_commit_plan(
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
                        {"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]},
                        {"article_id": "a2", "role": "duplicate", "title": second["title"], "published": second["published"]},
                    ],
                },
                {
                    "event_id": "event-mobile",
                    "title": finance["title"],
                    "representative_article_id": "a3",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a3", "role": "representative", "title": finance["title"], "published": finance["published"]},
                    ],
                },
            ],
            "batches": [
                {"batch_index": 1, "event_count": 1},
                {"batch_index": 2, "event_count": 1},
            ],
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
        archival_config=_base_config(tmp_path)["archival"],
        child_batches=[
            {"batch_index": 1, "health_state": "stable", "error": ""},
            {"batch_index": 2, "health_state": "watch", "error": ""},
        ],
        publish_config={"max_publish_events": 1},
    )

    assert plan["summary"]["publish_limit"] == 1
    assert plan["summary"]["publish_ready"] is True
    assert plan["summary"]["publish_health_state"] == "watch"
    assert plan["summary"]["publish_blockers"] == []
    assert "publish_selection_clipped" in plan["summary"]["publish_warnings"]
    assert plan["summary"]["readback_ready"] is True
    assert plan["summary"]["readback_health_state"] == "watch"
    assert plan["summary"]["settlement_ready"] is True
    assert plan["summary"]["settlement_health_state"] == "watch"
    assert plan["summary"]["archive_ready"] is True
    assert plan["summary"]["archive_health_state"] == "watch"
    assert plan["summary"]["published_settle_event_count"] == 1
    assert plan["summary"]["deferred_settle_event_count"] == 1
    assert plan["summary"]["published_readback_article_count"] == 2
    assert plan["summary"]["deferred_readback_article_count"] == 1
    assert "deferred_events_not_readback" in plan["summary"]["readback_warnings"]
    assert "deferred_events_not_settled" in plan["summary"]["settlement_warnings"]
    assert "child_batch_watch_present" in plan["summary"]["archive_warnings"]
    assert plan["summary"]["publish_preview_text"].startswith("🗞️ <b>过去24小时全景概览</b>")
    assert "苹果 iOS 26.4 在英国引入强制年龄验证" in plan["summary"]["publish_preview_text"]
    assert plan["summary"]["planned_batch_count"] == 2
    assert plan["summary"]["selected_batch_count"] == 2
    assert plan["summary"]["unprocessed_batch_count"] == 0
    assert plan["summary"]["processed_event_count"] == 2
    assert plan["summary"]["final_event_count"] == 2
    assert plan["summary"]["would_publish_count"] == 1
    assert plan["summary"]["publish_deferred_count"] == 1
    assert plan["summary"]["would_archive_count"] == 1
    assert plan["summary"]["published_archive_count"] == 1
    assert plan["summary"]["deferred_archive_count"] == 0
    assert len(plan["published_archive_records"]) == 1
    assert plan["published_archive_records"][0]["article_id"] == "a1"
    assert plan["summary"]["batch_watch_count"] == 1
    assert plan["summary"]["health_state"] == "watch"
    assert plan["summary"]["commit_ready"] is True
    assert "child_batch_watch_present" in plan["summary"]["health_signals"]
    assert "publish_selection_clipped" in plan["summary"]["health_signals"]
    assert plan["items"][0]["event_id"] == "event-apple"
    assert plan["items"][0]["publish_selected"] is True
    assert plan["items"][0]["publish_rank"] == 1
    assert plan["items"][0]["settlement_decision"] == "would_settle"
    assert plan["items"][0]["planned_readback_article_count"] == 2
    assert plan["items"][0]["archive_decision"] == "archived"
    assert plan["items"][1]["publish_selected"] is False
    assert plan["items"][1]["publish_excluded_reason"] == "outside_parent_publish_limit"


def test_build_shadow_parent_commit_plan_marks_incomplete_batches_not_ready(monkeypatch, tmp_path):
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国的 iOS 新版本中开始加入强制年龄验证。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "中国移动 2025 年算力投资同比增长 62.4%",
        "content": "中国移动继续扩大 AI 算力投资。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "decide_archives",
        lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
            "decisions": [],
            "exports": [],
        },
    )

    plan = briefing_tools.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]},
                    ],
                },
                {
                    "event_id": "event-mobile",
                    "title": second["title"],
                    "representative_article_id": "a2",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a2", "role": "representative", "title": second["title"], "published": second["published"]},
                    ],
                },
            ],
            "batches": [
                {"batch_index": 1, "event_count": 1},
                {"batch_index": 2, "event_count": 1},
            ],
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
            },
        ],
        archival_config=_base_config(tmp_path)["archival"],
        child_batches=[
            {"batch_index": 1, "health_state": "stable", "error": ""},
        ],
        publish_config={
            "max_publish_events": 1,
            "min_publish_batches": 2,
            "min_publish_coverage_ratio": 0.75,
        },
    )

    assert plan["summary"]["selected_batch_count"] == 1
    assert plan["summary"]["unprocessed_batch_count"] == 1
    assert plan["summary"]["publish_ready"] is False
    assert plan["summary"]["publish_health_state"] == "attention_required"
    assert "publish_batches_below_minimum" in plan["summary"]["publish_blockers"]
    assert "publish_coverage_ratio_below_minimum" in plan["summary"]["publish_blockers"]
    assert plan["summary"]["readback_ready"] is True
    assert plan["summary"]["readback_health_state"] == "stable"
    assert plan["summary"]["settlement_ready"] is True
    assert plan["summary"]["settlement_health_state"] == "stable"
    assert plan["summary"]["archive_ready"] is False
    assert plan["summary"]["archive_health_state"] == "attention_required"
    assert "empty_published_archive_set" in plan["summary"]["archive_blockers"]
    assert plan["summary"]["published_readback_article_count"] == 1
    assert plan["summary"]["commit_ready"] is False
    assert plan["summary"]["health_state"] == "attention_required"
    assert plan["summary"]["failure_stage"] == "batch_coverage_gate"
    assert plan["summary"]["publish_preview_text"].startswith("🗞️ <b>过去24小时全景概览</b>")
    assert "incomplete_batch_coverage" in plan["summary"]["health_signals"]


def test_build_shadow_parent_commit_plan_allows_publish_before_full_commit(monkeypatch, tmp_path):
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国的 iOS 新版本中开始加入强制年龄验证。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "content": "Apple begins mandatory age checks in the UK as part of its latest iOS rollout.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }
    finance = {
        "id": "a3",
        "title": "中国移动 2025 年算力投资同比增长 62.4%",
        "content": "中国移动继续扩大 AI 算力投资。",
        "url": "https://example.com/a3",
        "source": "C",
        "published": RECENT_PUBLISHED - 120,
    }

    monkeypatch.setattr(
        briefing_tools,
        "decide_archives",
        lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
            "decisions": [],
            "exports": [],
        },
    )

    plan = briefing_tools.build_shadow_parent_commit_plan(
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
                        {"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]},
                        {"article_id": "a2", "role": "duplicate", "title": second["title"], "published": second["published"]},
                    ],
                },
                {
                    "event_id": "event-mobile",
                    "title": finance["title"],
                    "representative_article_id": "a3",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a3", "role": "representative", "title": finance["title"], "published": finance["published"]},
                    ],
                },
                {
                    "event_id": "event-empty-3",
                    "title": "备用事件 3",
                    "representative_article_id": "a3",
                    "cluster_size": 1,
                    "duplicate_count": 0,
                    "incremental_count": 0,
                    "members": [],
                },
            ],
            "batches": [
                {"batch_index": 1, "event_count": 1},
                {"batch_index": 2, "event_count": 1},
                {"batch_index": 3, "event_count": 1},
            ],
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
        archival_config=_base_config(tmp_path)["archival"],
        child_batches=[
            {"batch_index": 1, "health_state": "stable", "error": ""},
            {"batch_index": 2, "health_state": "watch", "error": ""},
        ],
        publish_config={
            "max_publish_events": 1,
            "min_publish_batches": 2,
            "min_publish_coverage_ratio": 0.5,
        },
    )

    assert plan["summary"]["selected_batch_count"] == 2
    assert plan["summary"]["planned_batch_count"] == 3
    assert plan["summary"]["publish_coverage_ratio"] == 0.6667
    assert plan["summary"]["publish_ready"] is True
    assert plan["summary"]["publish_health_state"] == "watch"
    assert plan["summary"]["publish_blockers"] == []
    assert plan["summary"]["readback_ready"] is True
    assert plan["summary"]["readback_health_state"] == "watch"
    assert plan["summary"]["settlement_ready"] is True
    assert plan["summary"]["settlement_health_state"] == "watch"
    assert plan["summary"]["archive_ready"] is False
    assert plan["summary"]["archive_health_state"] == "attention_required"
    assert "empty_published_archive_set" in plan["summary"]["archive_blockers"]
    assert plan["summary"]["published_settle_event_count"] == 1
    assert plan["summary"]["deferred_settle_event_count"] == 1
    assert plan["summary"]["published_readback_article_count"] == 2
    assert plan["summary"]["deferred_readback_article_count"] == 1
    assert "child_batch_watch_present" in plan["summary"]["publish_warnings"]
    assert plan["summary"]["commit_ready"] is False
    assert plan["summary"]["failure_stage"] == "batch_coverage_gate"


def test_build_shadow_parent_commit_plan_blocks_large_published_readback(monkeypatch, tmp_path):
    first = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国的 iOS 新版本中开始加入强制年龄验证。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "content": "Apple begins mandatory age checks in the UK as part of its latest iOS rollout.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "decide_archives",
        lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
            "decisions": [],
            "exports": [],
        },
    )

    plan = briefing_tools.build_shadow_parent_commit_plan(
        precomputed_daily_plan={
            "articles_by_id": {"a1": first, "a2": second},
            "ordered_clusters": [
                {
                    "event_id": "event-apple",
                    "title": first["title"],
                    "representative_article_id": "a1",
                    "cluster_size": 2,
                    "duplicate_count": 1,
                    "incremental_count": 0,
                    "members": [
                        {"article_id": "a1", "role": "representative", "title": first["title"], "published": first["published"]},
                        {"article_id": "a2", "role": "duplicate", "title": second["title"], "published": second["published"]},
                    ],
                },
            ],
            "batches": [
                {"batch_index": 1, "event_count": 1},
            ],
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
        ],
        archival_config=_base_config(tmp_path)["archival"],
        child_batches=[
            {"batch_index": 1, "health_state": "stable", "error": ""},
        ],
        publish_config={
            "max_publish_events": 1,
            "min_publish_batches": 1,
            "min_publish_coverage_ratio": 0.0,
            "max_readback_articles": 1,
        },
    )

    assert plan["summary"]["publish_ready"] is True
    assert plan["summary"]["readback_ready"] is False
    assert plan["summary"]["readback_health_state"] == "attention_required"
    assert plan["summary"]["settlement_ready"] is False
    assert plan["summary"]["settlement_health_state"] == "attention_required"
    assert plan["summary"]["archive_ready"] is False
    assert plan["summary"]["archive_health_state"] == "attention_required"
    assert "empty_published_archive_set" in plan["summary"]["archive_blockers"]
    assert "published_readback_fanout_large" in plan["summary"]["readback_blockers"]
    assert "published_readback_fanout_large" in plan["summary"]["settlement_blockers"]
    assert plan["summary"]["published_archive_count"] == 0
    assert plan["summary"]["published_readback_article_count"] == 2


def test_daily_get_articles_records_shadow_soft_merge_candidates(monkeypatch, tmp_path):
    sora_openai = {
        "id": "a1",
        "title": "OpenAI 发布 Sora 视频模型",
        "content": "OpenAI 发布 Sora，并展示视频生成能力。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    sora_availability = {
        "id": "a2",
        "title": "OpenAI Sora 视频模型向更多用户开放",
        "content": "OpenAI 宣布 Sora 面向更多付费用户逐步开放。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }
    unrelated = {
        "id": "a3",
        "title": "苹果更新 Mac 产品线",
        "content": "苹果更新 MacBook 产品线配置。",
        "url": "https://example.com/a3",
        "source": "C",
        "published": RECENT_PUBLISHED - 120,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [sora_openai, sora_availability, unrelated],
            "candidate_articles": [sora_openai, sora_availability, unrelated],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-001",
                "title": "OpenAI 发布 Sora 视频模型",
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": sora_openai["title"], "published": sora_openai["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-002",
                "title": "OpenAI Sora 视频模型向更多用户开放",
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": sora_availability["title"], "published": sora_availability["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-003",
                "title": "苹果更新 Mac 产品线",
                "representative_article_id": "a3",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a3", "role": "representative", "title": unrelated["title"], "published": unrelated["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-audit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id, candidate_reason, event_count, candidate_pair_count
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-audit'
            """
        ).fetchall()
        members = conn.execute(
            """
            SELECT event_title
            FROM shadow_soft_merge_group_members
            WHERE run_id = 'run-soft-merge-audit'
            ORDER BY published DESC
            """
        ).fetchall()

    assert groups == [("soft-merge-001", "shared_anchor_tokens", 2, 1)]
    assert [row[0] for row in members] == [
        "OpenAI 发布 Sora 视频模型",
        "OpenAI Sora 视频模型向更多用户开放",
    ]


def test_daily_get_articles_records_high_lexical_overlap_soft_merge_candidates(monkeypatch, tmp_path):
    obituary = {
        "id": "a1",
        "title": "“华人神探”李昌钰逝世享年 87 岁：从江苏如皋走出的“当代福尔摩斯”，曾参与 911、肯尼迪遇刺案等 8000 余起案件",
        "content": "据报道，著名华裔刑事鉴识专家李昌钰去世，享年 87 岁。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    followup = {
        "id": "a2",
        "title": "“华人神探”李昌钰去世 曾参与调查辛普森杀妻案",
        "content": "李昌钰去世的消息引发关注，他曾参与辛普森案调查。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [obituary, followup],
            "candidate_articles": [obituary, followup],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-obituary",
                "title": obituary["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a1", "role": "representative", "title": obituary["title"], "published": obituary["published"], "title_similarity": 1.0}],
            },
            {
                "event_id": "event-followup",
                "title": followup["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a2", "role": "representative", "title": followup["title"], "published": followup["published"], "title_similarity": 1.0}],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-lexical-overlap",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id, candidate_reason, event_count, candidate_pair_count
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-lexical-overlap'
            """
        ).fetchall()

    assert groups == [("soft-merge-001", "shared_shadow_lexical_tokens", 2, 1)]


def test_daily_get_articles_records_shadow_soft_merge_judgements(monkeypatch, tmp_path):
    sora_openai = {
        "id": "a1",
        "title": "OpenAI 发布 Sora 视频模型",
        "content": "OpenAI 发布 Sora，并展示视频生成能力。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    sora_availability = {
        "id": "a2",
        "title": "OpenAI Sora 视频模型向更多用户开放",
        "content": "OpenAI 宣布 Sora 面向更多付费用户逐步开放。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [sora_openai, sora_availability],
            "candidate_articles": [sora_openai, sora_availability],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-001",
                "title": "OpenAI 发布 Sora 视频模型",
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": sora_openai["title"], "published": sora_openai["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-002",
                "title": "OpenAI Sora 视频模型向更多用户开放",
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": sora_availability["title"], "published": sora_availability["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-judgement-audit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        summary = conn.execute(
            """
            SELECT judged_group_count, judged_pair_count, needs_review_pair_count
            FROM shadow_soft_merge_judgement_audits
            WHERE run_id = 'run-soft-merge-judgement-audit'
            """
        ).fetchone()
        groups = conn.execute(
            """
            SELECT group_id, group_decision, pair_count
            FROM shadow_soft_merge_judgement_groups
            WHERE run_id = 'run-soft-merge-judgement-audit'
            """
        ).fetchall()
        pairs = conn.execute(
            """
            SELECT pair_id, merge_decision, decision_reason
            FROM shadow_soft_merge_judgement_pairs
            WHERE run_id = 'run-soft-merge-judgement-audit'
            """
        ).fetchall()

    assert summary == (1, 1, 0)
    assert groups == [("soft-merge-001", "would_merge", 1)]
    assert pairs == [("event-001::event-002", "would_merge", "strong_title_and_anchor_overlap")]


def test_daily_get_articles_records_shadow_relation_judgements(monkeypatch, tmp_path):
    representative = {
        "id": "a1",
        "title": "OpenAI 发布 Sora 视频模型",
        "content": "OpenAI 发布 Sora，并展示视频生成能力。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    incremental = {
        "id": "a2",
        "title": "OpenAI 向更多用户开放 Sora 视频模型",
        "content": "OpenAI 宣布 Sora 面向更多付费用户逐步开放。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [representative, incremental],
            "candidate_articles": [representative, incremental],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-relation-shadow-audit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        summary = conn.execute(
            """
            SELECT judged_pair_count, incremental_pair_count, distinct_pair_count
            FROM shadow_relation_judgement_audits
            WHERE run_id = 'run-relation-shadow-audit'
            """
        ).fetchone()
        pairs = conn.execute(
            """
            SELECT pair_id, current_member_role, relation_recommendation, relation_reason
            FROM shadow_relation_judgement_pairs
            WHERE run_id = 'run-relation-shadow-audit'
            """
        ).fetchall()

    assert summary == (1, 1, 0)
    assert len(pairs) == 1
    assert pairs[0][0].endswith("::a1::a2")
    assert pairs[0][1:] == ("incremental", "incremental", "new_detail_hints")


def test_daily_get_articles_records_relation_llm_shadow_judgements(monkeypatch, tmp_path):
    representative = {
        "id": "a1",
        "title": "OpenAI 发布 Sora 视频模型",
        "content": "OpenAI 发布 Sora，并展示视频生成能力。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    boundary_pair = {
        "id": "a2",
        "title": "OpenAI 进一步说明 Sora 面向更多用户开放计划",
        "content": "OpenAI 说明 Sora 后续开放范围，但表述不够稳定。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [representative, boundary_pair],
            "candidate_articles": [representative, boundary_pair],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-001",
                "title": representative["title"],
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 0,
                "incremental_count": 1,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": representative["title"], "published": representative["published"], "title_similarity": 1.0},
                    {"article_id": "a2", "role": "incremental", "title": boundary_pair["title"], "published": boundary_pair["published"], "title_similarity": 0.71},
                ],
            },
        ],
    )
    captured = {}

    def _fake_build_shadow_relation_llm_judgements(relation_pairs, relation_llm_config=None):
        captured["relation_llm_config"] = dict(relation_llm_config or {})
        return [
            {
                "event_id": "event-001",
                "pair_id": relation_pairs[0]["pair_id"],
                "representative_article_id": "a1",
                "member_article_id": "a2",
                "representative_title": representative["title"],
                "member_title": boundary_pair["title"],
                "current_member_role": "incremental",
                "same_event_basis": "cluster_membership_shadow",
                "rule_relation_recommendation": "needs_review",
                "rule_relation_reason": "relation_boundary_uncertain",
                "title_similarity": 0.71,
                "left_action_hint": "launch",
                "right_action_hint": "launch",
                "left_topic_hint": "ai_tech",
                "right_topic_hint": "ai_tech",
                "left_primary_entity": "openai",
                "right_primary_entity": "openai",
                "shared_entity_hints": {"orgs": ["openai"]},
                "new_numeric_hints": [],
                "new_detail_hints": ["开放"],
                "new_focus_hints": ["更多用户"],
                "llm_status": "scored",
                "llm_model": "qwen-test",
                "llm_prompt_version": "relation_shadow_v2",
                "llm_relation_recommendation": "incremental",
                "llm_confidence": "high",
                "llm_reason": "新增开放范围，属于新进展。",
                "llm_evidence_summary": ["new_progress_detail"],
                "input_payload": {"member_title": boundary_pair["title"]},
                "response_payload": {"raw_content": "{\"label\":\"incremental\"}"},
            }
        ]

    monkeypatch.setattr(
        briefing_tools,
        "_build_shadow_relation_llm_judgements",
        _fake_build_shadow_relation_llm_judgements,
    )

    runtime_config = _base_config(tmp_path)
    runtime_config["llm"] = {"api_key": "key", "base_url": "http://llm.local", "model": "qwen-test"}
    runtime_config["relation_llm_shadow"] = {"enabled": True, "mode": "full_cluster"}
    runtime = BriefingRuntime(
        config=runtime_config,
        skill_name="daily-briefing",
        run_id="run-relation-llm-shadow-audit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        summary = conn.execute(
            """
            SELECT eligible_pair_count, scored_pair_count, incremental_pair_count
            FROM relation_llm_full_judgement_audits
            WHERE run_id = 'run-relation-llm-shadow-audit'
            """
        ).fetchone()
        pairs = conn.execute(
            """
            SELECT pair_id, rule_relation_recommendation, llm_relation_recommendation, llm_status
            FROM shadow_relation_llm_judgement_pairs
            WHERE run_id = 'run-relation-llm-shadow-audit'
            """
        ).fetchall()

    assert summary == (1, 1, 1)
    assert len(pairs) == 1
    assert pairs[0][1:] == ("needs_review", "incremental", "scored")
    assert captured["relation_llm_config"]["enabled"] is True
    assert captured["relation_llm_config"]["mode"] == "full_cluster"


def test_relation_llm_shadow_config_prefers_explicit_config_then_env(monkeypatch):
    monkeypatch.setenv("RELATION_LLM_SHADOW_API_KEY", "shadow-env-key")
    monkeypatch.setenv("RELATION_LLM_SHADOW_BASE_URL", "https://shadow-env.example/v1")
    monkeypatch.setenv("RELATION_LLM_SHADOW_MODEL", "shadow-env-model")
    monkeypatch.setenv("QWEN_API_KEY", "generic-env-key")
    monkeypatch.setenv("QWEN_BASE_URL", "https://generic-env.example/v1")
    monkeypatch.setenv("QWEN_MODEL", "generic-env-model")

    explicit = briefing_tools._relation_llm_shadow_config(
        {
            "llm": {
                "api_key": "llm-config-key",
                "base_url": "https://llm-config.example/v1",
                "model": "llm-config-model",
            },
            "relation_llm_shadow": {
                "enabled": True,
                "mode": "full_cluster",
                "api_key": "shadow-config-key",
                "base_url": "https://shadow-config.example/v1",
                "model": "shadow-config-model",
            },
        }
    )
    fallback = briefing_tools._relation_llm_shadow_config(
        {
            "llm": {
                "api_key": "llm-config-key",
                "base_url": "https://llm-config.example/v1",
                "model": "llm-config-model",
            },
            "relation_llm_shadow": {
                "enabled": True,
            },
        }
    )

    assert explicit["api_key"] == "shadow-config-key"
    assert explicit["base_url"] == "https://shadow-config.example/v1"
    assert explicit["model"] == "shadow-config-model"
    assert explicit["mode"] == "full_cluster"
    assert explicit["prompt_version"] == "relation_shadow_v2"
    assert fallback["api_key"] == "shadow-env-key"
    assert fallback["base_url"] == "https://shadow-env.example/v1"
    assert fallback["model"] == "shadow-env-model"
    assert fallback["mode"] == "shadow"
    assert fallback["prompt_version"] == "relation_shadow_v2"


def test_relation_llm_shadow_config_consumes_spine_quota(monkeypatch):
    monkeypatch.setattr(
        briefing_tools,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_pairs_per_run": 3},
    )

    config = briefing_tools._relation_llm_shadow_config(
        {
            "llm": {},
            "relation_llm_shadow": {"enabled": True},
        }
    )

    assert config["max_pairs_per_run"] == 3


def test_relation_llm_shadow_config_falls_back_to_knowledge_default_model_when_no_shadow_env(monkeypatch):
    monkeypatch.delenv("RELATION_LLM_SHADOW_API_KEY", raising=False)
    monkeypatch.delenv("RELATION_LLM_SHADOW_BASE_URL", raising=False)
    monkeypatch.delenv("RELATION_LLM_SHADOW_MODEL", raising=False)
    monkeypatch.setenv("QWEN_API_KEY", "shared-key")
    monkeypatch.setenv("QWEN_BASE_URL", "https://shared.example/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen3-coder-next")

    config = briefing_tools._relation_llm_shadow_config(
        {
            "llm": {},
            "relation_llm_shadow": {"enabled": True},
        }
    )

    assert config["api_key"] == "shared-key"
    assert config["base_url"] == "https://shared.example/v1"
    assert config["model"] == "qwen3-max-2026-01-23"


def test_load_runtime_config_enables_relation_llm_full_cluster_by_default(monkeypatch):
    monkeypatch.delenv("RELATION_LLM_SHADOW_API_KEY", raising=False)
    monkeypatch.delenv("RELATION_LLM_SHADOW_BASE_URL", raising=False)
    monkeypatch.delenv("RELATION_LLM_SHADOW_MODEL", raising=False)
    config = load_runtime_config()

    assert config["relation_llm_shadow"]["enabled"] is True
    assert config["relation_llm_shadow"]["mode"] == "full_cluster"


def test_non_daily_get_articles_returns_event_representatives_when_resolver_handler_is_supplied(monkeypatch, tmp_path):
    first = {
        "id": "a1",
        "title": "苹果发布新机",
        "content": "苹果今天发布了新机。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "苹果新机补充 AI 细节",
        "content": "补充了 AI 细节。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 1,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [first, second],
            "candidate_articles": [first, second],
        },
    )

    seen = {}

    monkeypatch.setattr(
        briefing_tools,
        "resolve_shadow_event_clusters",
        lambda articles, runtime_config, fact_db_path=":memory:", fallback_cluster_builder=None, completion_fn=None, audit_sink=None: seen.update(
            {
                "article_ids": [article["id"] for article in articles],
                "db_path": fact_db_path,
                "model": runtime_config.get("llm", {}).get("model", ""),
            }
        )
        or _make_cluster(
            "v3-event-001",
            first,
            second,
            event_lifecycle="updated_event",
            reused_existing_event=True,
            new_member_count=2,
            new_duplicate_member_count=0,
            new_incremental_member_count=1,
        ),
    )

    config = _base_config(tmp_path) | {
        "llm": {"model": "qwen3.5-plus", "base_url": "https://example.com/v1", "api_key": "key"},
        "event_clustering_v3": {"enabled": True},
    }
    runtime = BriefingRuntime(
        config=config,
        skill_name="urgent-scan",
        run_id="run-v3-urgent",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert seen["article_ids"] == ["a1", "a2"]
    assert seen["db_path"] == str(tmp_path / "fact.db")
    assert seen["model"] == "qwen3.5-plus"
    assert [article["id"] for article in articles] == ["a1"]
    assert articles[0]["event_id"] == "v3-event-001"
    assert articles[0]["event_lifecycle"] == "updated_event"
    assert articles[0]["event_lifecycle_label"] == "事件更新"
    assert articles[0]["incremental_note"] == "本轮新增 1 条进展"
    assert runtime.active_article_ids == ["a1"]
    assert runtime.candidate_article_ids == ["a1", "a2"]


def test_build_shadow_event_clusters_records_removed_surface_audit():
    audit = {}

    clusters = briefing_tools.build_shadow_event_clusters(
        [{"id": "a1", "title": "苹果发布新机"}],
        runtime_config={"event_clustering_v3": {"enabled": False}},
        audit_sink=audit,
    )

    assert len(clusters) == 1
    assert audit["fallback_used"] is True
    assert audit["fallback_reason"] == "local_compatibility_fallback"
    assert audit["output_cluster_count"] == 1
    assert audit["resolver_mode"] == "local_compatibility"
    assert audit["surface_status"] == "compatibility_fallback"


def test_resolve_shadow_event_clusters_records_removed_surface_audit():
    audit = {}

    clusters = briefing_tools.resolve_shadow_event_clusters(
        [{"id": "a1", "title": "苹果发布新机"}],
        {"event_clustering_v3": {"enabled": True}},
        fact_db_path=":memory:",
        audit_sink=audit,
    )

    assert len(clusters) == 1
    assert audit["fallback_used"] is True
    assert audit["fallback_reason"] == "local_compatibility_fallback"
    assert audit["surface_status"] == "compatibility_fallback"


def test_daily_get_articles_tracks_all_cluster_members_for_settlement(tmp_path):
    first = {
        "id": "a1",
        "title": "苹果发布新机",
        "content": "苹果今天发布了新机。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    second = {
        "id": "a2",
        "title": "苹果新机补充 AI 细节",
        "content": "补充了 AI 细节。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 1,
    }
    cluster = {
        "event_id": "v3-event-002",
        "event_lifecycle": "new_event",
        "title": first["title"],
        "representative_article_id": "a1",
        "cluster_size": 2,
        "duplicate_count": 0,
        "incremental_count": 1,
        "new_member_count": 2,
        "new_duplicate_member_count": 0,
        "new_incremental_member_count": 1,
        "members": [
            {"article_id": "a1", "title": first["title"], "published": first["published"], "role": "representative", "title_similarity": 1.0},
            {"article_id": "a2", "title": second["title"], "published": second["published"], "role": "incremental", "title_similarity": 0.72},
        ],
    }

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-daily-members",
        fact_db_path=str(tmp_path / "fact.db"),
        precomputed_daily_plan={
            "snapshot_articles": [first, second],
            "window_articles": [first, second],
            "deduped_window_articles": [first, second],
            "full_window_clusters": [cluster],
            "ordered_clusters": [cluster],
            "articles_by_id": {"a1": first, "a2": second},
            "batches": [
                {
                    "batch_index": 1,
                    "events": [
                        {
                            "batch_position": 1,
                            "event_id": "v3-event-002",
                            "event_title": first["title"],
                            "representative_article_id": "a1",
                            "cluster_size": 2,
                            "has_alerted_member": False,
                            "published": RECENT_PUBLISHED,
                        }
                    ],
                }
            ],
        },
    )
    registry = runtime.build_registry()

    articles = json.loads(registry.call("get_articles", hours=24, limit=50))

    assert [article["id"] for article in articles] == ["a1"]
    assert runtime.active_article_ids == ["a1"]
    assert runtime.candidate_article_ids == ["a1", "a2"]


def test_daily_get_articles_records_cross_language_soft_merge_candidates(monkeypatch, tmp_path):
    apple_cn = {
        "id": "a1",
        "title": "苹果 iOS 26.4 在英国引入强制年龄验证",
        "content": "苹果在英国推出年龄验证，iOS 26.4 开始生效。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    apple_en = {
        "id": "a2",
        "title": "Apple begins age checks in the UK with latest iOS update",
        "content": "Apple starts age verification in the UK with the latest iOS update.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [apple_cn, apple_en],
            "candidate_articles": [apple_cn, apple_en],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-apple-cn",
                "title": apple_cn["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": apple_cn["title"], "published": apple_cn["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-apple-en",
                "title": apple_en["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": apple_en["title"], "published": apple_en["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-cross-lang",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id, candidate_reason, event_count, candidate_pair_count
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-cross-lang'
            """
        ).fetchall()
        judgement_pairs = conn.execute(
            """
            SELECT shadow_lexical_mode, shadow_lexical_overlap, shared_shadow_lexical_tokens_json
            FROM shadow_soft_merge_judgement_pairs
            WHERE run_id = 'run-soft-merge-cross-lang'
            """
        ).fetchall()

    assert groups == [("soft-merge-001", "shared_anchor_tokens", 2, 1)]
    assert len(judgement_pairs) == 1
    lexical_mode, lexical_overlap, lexical_tokens_json = judgement_pairs[0]
    assert lexical_mode in {"jieba", "cjk_bigram_fallback"}
    assert lexical_overlap > 0
    assert "ios" in json.loads(lexical_tokens_json)


def test_daily_get_articles_does_not_record_generic_english_soft_merge_noise(monkeypatch, tmp_path):
    flacco = {
        "id": "a1",
        "title": "Flacco: Teams 'dumb' for not signing me to start",
        "content": "Joe Flacco says teams were dumb not to sign him to start.",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    yanks = {
        "id": "a2",
        "title": "Yanks' Cole to start season on 15-day IL, not 60",
        "content": "The Yankees expect Cole to begin the season on the 15-day injured list.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [flacco, yanks],
            "candidate_articles": [flacco, yanks],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-flacco",
                "title": flacco["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": flacco["title"], "published": flacco["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-yanks",
                "title": yanks["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": yanks["title"], "published": yanks["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-en",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-en'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_does_not_record_topic_or_action_conflict_soft_merge_candidates(monkeypatch, tmp_path):
    taylor = {
        "id": "a1",
        "title": "Taylor Swift, Travis Kelce make award show debut at iHeartRadio Music Awards",
        "content": "Entertainment coverage of Taylor Swift and Travis Kelce at the iHeartRadio Music Awards.",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    swift_lang = {
        "id": "a2",
        "title": "Swift 6.3 released with concurrency improvements",
        "content": "Swift 6.3 brings concurrency and tooling improvements for developers.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [taylor, swift_lang],
            "candidate_articles": [taylor, swift_lang],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-taylor",
                "title": taylor["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": taylor["title"], "published": taylor["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-swift-lang",
                "title": swift_lang["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": swift_lang["title"], "published": swift_lang["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-topic-conflict",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-topic-conflict'
            """
        ).fetchall()
        near_misses = conn.execute(
            """
            SELECT pair_id, block_reason
            FROM shadow_soft_merge_near_miss_pairs
            WHERE run_id = 'run-soft-merge-topic-conflict'
            """
        ).fetchall()

    assert groups == []
    assert near_misses == []


def test_daily_get_articles_records_roundup_format_conflict_near_miss(monkeypatch, tmp_path):
    roundup = {
        "id": "a1",
        "title": "GPT周报｜中国日均Token调用量已超140万亿；特朗普任命黄仁勋等为总统科技顾问委员会成员；OpenAI将停止Sora独立应用服务",
        "content": "周报中包含 OpenAI 将停止 Sora 独立应用服务 这一条。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    single = {
        "id": "a2",
        "title": "OpenAI 将停止 Sora 独立应用服务",
        "content": "OpenAI 将停止 Sora 独立应用服务。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [roundup, single],
            "candidate_articles": [roundup, single],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-roundup",
                "title": roundup["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": roundup["title"], "published": roundup["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-openai-sora",
                "title": single["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": single["title"], "published": single["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-roundup-conflict",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-roundup-conflict'
            """
        ).fetchall()
        near_misses = conn.execute(
            """
            SELECT pair_id, block_reason, shadow_lexical_mode, shared_shadow_lexical_tokens_json
            FROM shadow_soft_merge_near_miss_pairs
            WHERE run_id = 'run-soft-merge-roundup-conflict'
            """
        ).fetchall()

    assert groups == []
    assert len(near_misses) == 1
    pair_id, block_reason, lexical_mode, lexical_tokens_json = near_misses[0]
    assert (pair_id, block_reason) == ("event-roundup::event-openai-sora", "format_lane_conflict")
    assert lexical_mode in {"jieba", "cjk_bigram_fallback"}
    assert "sora" in json.loads(lexical_tokens_json)


def test_shadow_soft_merge_pair_keeps_topic_lane_conflict_separate():
    decision, reason = briefing_tools._judge_shadow_soft_merge_pair(
        {
            "title_similarity": 0.71,
            "distinct_shared_anchor_count": 2,
            "substantive_shared_anchor_count": 2,
            "left_action_hint": "award",
            "right_action_hint": "launch",
            "left_topic_hint": "entertainment",
            "right_topic_hint": "ai_tech",
            "shared_focus_hints": ["swift"],
        }
    )

    assert (decision, reason) == ("keep_separate", "topic_lane_conflict")


def test_shadow_soft_merge_pair_marks_product_conflict_for_review():
    decision, reason = briefing_tools._judge_shadow_soft_merge_pair(
        {
            "title_similarity": 0.74,
            "distinct_shared_anchor_count": 2,
            "substantive_shared_anchor_count": 2,
            "left_action_hint": "launch",
            "right_action_hint": "launch",
            "left_topic_hint": "consumer_device",
            "right_topic_hint": "consumer_device",
            "shared_focus_hints": ["apple"],
            "entity_boundary_reason": "entity_product_conflict",
        }
    )

    assert (decision, reason) == ("needs_review", "entity_product_conflict")


def test_shadow_soft_merge_pair_marks_high_lexical_overlap_name_pair_as_would_merge():
    decision, reason = briefing_tools._judge_shadow_soft_merge_pair(
        {
            "title_similarity": 0.3478,
            "distinct_shared_anchor_count": 1,
            "substantive_shared_anchor_count": 1,
            "left_action_hint": "generic",
            "right_action_hint": "litigation",
            "left_topic_hint": "science_research",
            "right_topic_hint": "other",
            "shared_focus_hints": ["华人神探"],
            "shared_shadow_lexical_tokens": ["华人", "参与", "李昌钰", "神探"],
            "shadow_lexical_overlap": 0.5,
        }
    )

    assert (decision, reason) == ("would_merge", "shared_shadow_lexical_overlap")


def test_shadow_soft_merge_judgements_add_embedding_recommendation_for_ambiguous_pairs(monkeypatch):
    monkeypatch.setattr(
        briefing_tools,
        "embed_shadow_texts",
        lambda texts, api_key, model, base_url: [
            [1.0, 0.0],
            [0.95, 0.05],
        ],
    )

    groups = briefing_tools._build_shadow_soft_merge_judgements(
        [
            {
                "group_id": "soft-merge-001",
                "event_count": 2,
                "pairs": [
                    {
                        "pair_id": "event-001::event-002",
                        "left_event_id": "event-001",
                        "right_event_id": "event-002",
                        "left_event_title": "苹果 iPhone 18 在英国引入强制年龄验证",
                        "right_event_title": "Apple iPhone 18 begins age checks in the UK",
                        "left_entity_hints": {"orgs": ["apple"], "products": ["iphone"], "countries_regions": ["uk"]},
                        "right_entity_hints": {"orgs": ["apple"], "products": ["iphone"], "countries_regions": ["uk"]},
                        "left_action_hint": "generic",
                        "right_action_hint": "generic",
                        "left_topic_hint": "consumer_device",
                        "right_topic_hint": "consumer_device",
                        "left_format_hint": "straight",
                        "right_format_hint": "straight",
                        "title_similarity": 0.41,
                        "distinct_shared_anchor_count": 2,
                        "substantive_shared_anchor_count": 2,
                        "shared_anchor_tokens": ["apple", "iphone"],
                        "shared_focus_hints": ["iphone"],
                    }
                ],
            }
        ],
        embedding_config={
            "enabled": True,
            "api_key": "sk-test",
            "model": "Pro/BAAI/bge-m3",
            "base_url": "https://api.siliconflow.cn/v1",
            "max_pairs_per_run": 4,
            "merge_threshold": 0.82,
            "separate_threshold": 0.55,
        },
    )

    pair = groups[0]["pairs"][0]
    assert pair["merge_decision"] == "keep_separate"
    assert pair["decision_reason"] == "low_similarity_no_anchor_auto"
    assert pair["embedding_status"] == "not_run"
    assert pair["same_event_recommendation"] == "not_run"
    assert pair["embedding_score"] is None


def test_shadow_soft_merge_judgements_fallback_when_embedding_unavailable():
    groups = briefing_tools._build_shadow_soft_merge_judgements(
        [
            {
                "group_id": "soft-merge-001",
                "event_count": 2,
                "pairs": [
                    {
                        "pair_id": "event-001::event-002",
                        "left_event_id": "event-001",
                        "right_event_id": "event-002",
                        "left_event_title": "苹果 iPhone 18 在英国引入强制年龄验证",
                        "right_event_title": "Apple iPhone 18 begins age checks in the UK",
                        "left_entity_hints": {"orgs": ["apple"], "products": ["iphone"], "countries_regions": ["uk"]},
                        "right_entity_hints": {"orgs": ["apple"], "products": ["iphone"], "countries_regions": ["uk"]},
                        "left_action_hint": "generic",
                        "right_action_hint": "generic",
                        "left_topic_hint": "consumer_device",
                        "right_topic_hint": "consumer_device",
                        "left_format_hint": "straight",
                        "right_format_hint": "straight",
                        "title_similarity": 0.41,
                        "distinct_shared_anchor_count": 2,
                        "substantive_shared_anchor_count": 2,
                        "shared_anchor_tokens": ["apple", "iphone"],
                        "shared_focus_hints": ["iphone"],
                    }
                ],
            }
        ],
        embedding_config={
            "enabled": True,
            "api_key": "",
            "model": "Pro/BAAI/bge-m3",
            "base_url": "https://api.siliconflow.cn/v1",
        },
    )

    pair = groups[0]["pairs"][0]
    assert pair["merge_decision"] == "keep_separate"
    assert pair["decision_reason"] == "low_similarity_no_anchor_auto"
    assert pair["embedding_status"] == "not_run"
    assert pair["same_event_recommendation"] == "not_run"


def test_shadow_relation_pair_marks_incremental_on_new_detail_hints():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints={
            "action_hint": "launch",
            "topic_hint": "ai_tech",
            "focus_hints": ["sora"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {"orgs": ["openai"], "products": ["sora"]},
            "primary_entity": "openai",
        },
        member_hints={
            "action_hint": "launch",
            "topic_hint": "ai_tech",
            "focus_hints": ["sora", "更多用户"],
            "numeric_hints": [],
            "detail_hints": ["开放"],
            "entity_hints": {"orgs": ["openai"], "products": ["sora"]},
            "primary_entity": "openai",
        },
        title_similarity=0.81,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("incremental", "new_detail_hints")
    assert details["new_detail_hints"] == ["开放"]


def test_shadow_relation_pair_can_mark_distinct_on_entity_conflict():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints={
            "action_hint": "investment",
            "topic_hint": "markets_capital",
            "focus_hints": ["入股"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {"orgs": ["alibaba"]},
            "primary_entity": "alibaba",
        },
        member_hints={
            "action_hint": "investment",
            "topic_hint": "markets_capital",
            "focus_hints": ["入股"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {"orgs": ["tencent"]},
            "primary_entity": "tencent",
        },
        title_similarity=0.77,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("distinct", "relation_entity_conflict")
    assert details["shared_entity_hints"] == {
        "orgs": [],
        "persons": [],
        "products": [],
        "countries_regions": [],
    }


def test_shadow_relation_pair_marks_pricing_launch_bridge_as_distinct_when_focus_shifts():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints={
            "action_hint": "pricing",
            "topic_hint": "other",
            "focus_hints": ["playstation", "ps5", "定价"],
            "numeric_hints": ["2", "4", "5"],
            "detail_hints": [],
            "entity_hints": {"orgs": ["sony"], "products": ["ps5"]},
            "primary_entity": "sony",
        },
        member_hints={
            "action_hint": "launch",
            "topic_hint": "other",
            "focus_hints": ["playstation", "ps5", "pssr", "int8", "首席架构师", "超分辨率升级"],
            "numeric_hints": ["5", "8"],
            "detail_hints": [],
            "entity_hints": {"orgs": ["sony"], "products": ["ps5"]},
            "primary_entity": "sony",
        },
        title_similarity=0.92,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("distinct", "relation_action_bridge_conflict")
    assert details["shared_entity_hints"]["orgs"] == ["sony"]


def test_shadow_relation_pair_marks_minimal_focus_rephrase_as_duplicate():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints={
            "action_hint": "generic",
            "topic_hint": "other",
            "focus_hints": ["国际民航组织"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {},
            "primary_entity": "",
        },
        member_hints={
            "action_hint": "generic",
            "topic_hint": "other",
            "focus_hints": ["国际民航组织", "每位乘客最多"],
            "numeric_hints": [],
            "detail_hints": [],
            "entity_hints": {},
            "primary_entity": "",
        },
        title_similarity=0.92,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("duplicate", "weak_focus_drift_duplicate")
    assert details["new_focus_hints"] == ["每位乘客最多"]


def test_shadow_relation_pair_ignores_low_confidence_person_phrase_conflict():
    representative_hints = briefing_tools.extract_event_quality_hints(
        "House Vote Sets Up Clash With the Senate on D.H.S. Funding, Prolonging Shutdown"
    )
    member_hints = briefing_tools.extract_event_quality_hints(
        "Senate Votes to Fund Most of D.H.S. in Bid to End Partial Shutdown"
    )

    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=representative_hints,
        member_hints=member_hints,
        title_similarity=0.92,
        current_member_role="incremental",
    )

    assert representative_hints["primary_entity"] == ""
    assert member_hints["primary_entity"] == ""
    assert (decision, reason) == ("incremental", "new_focus_hints")
    assert details["shared_entity_hints"]["persons"] == []


def test_extract_relation_quality_hints_prefers_title_for_topic_and_entity_boundaries():
    hints = briefing_tools._extract_relation_quality_hints(
        "White House Vows to Pay T.S.A. Workers as Partial Shutdown Continues",
        "Also, consumers are feeling the costs of the Iran war. Here's the latest at the end of Friday.",
    )

    assert hints["topic_hint"] == "other"
    assert hints["primary_entity"] == ""
    assert hints["entity_hints"]["countries_regions"] == []
    assert hints["detail_hints"] == ["latest"]


def test_shadow_relation_pair_marks_duplicate_cluster_with_shared_focus_and_new_focus_as_incremental():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "Antonelli beats Russell to Japanese Grand Prix pole"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Russell surprised by McLaren pace in Japan practice"
        ),
        title_similarity=0.6,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("incremental", "current_duplicate_with_new_focus")
    assert "russell" in details["shared_focus_hints"]


def test_shadow_relation_pair_keeps_high_similarity_shared_entity_rephrase_as_duplicate():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "Savannah Guthrie Is Returning to Today"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Savannah Guthrie to return to Today show as search for mother continues"
        ),
        title_similarity=0.92,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("duplicate", "shared_entity_rephrase_duplicate")
    assert details["shared_entity_hints"]["persons"] == ["savannah_guthrie"]


def test_shadow_relation_pair_keeps_shared_entity_duplicate_rephrase_for_messi_pair():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "Inter Miami honor Messi with stand in stadium"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Inter Miami name stand after Argentina great Messi"
        ),
        title_similarity=0.92,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("duplicate", "shared_entity_rephrase_duplicate")
    assert "inter_miami" in details["shared_entity_hints"]["persons"]


def test_shadow_relation_pair_keeps_school_attack_follow_up_incremental_without_shared_entity():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "Death toll rises after Iran school attack as officials confirm more victims"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Iran school attack kills more children as rescue search continues"
        ),
        title_similarity=0.92,
        current_member_role="duplicate",
    )

    assert (decision, reason) == ("incremental", "new_focus_hints")
    assert details["shared_entity_hints"]["persons"] == []


def test_shadow_relation_pair_ignores_crash_template_person_noise_and_keeps_incremental():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "We Analyzed the Deadly Crash at LaGuardia"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Before the LaGuardia Crash, Why Didn’t Truck 1 Stop?"
        ),
        title_similarity=0.74,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("incremental", "new_numeric_hints")
    assert details["shared_entity_hints"]["persons"] == []


def test_shadow_relation_pair_treats_titled_kash_patel_reports_as_incremental_not_entity_conflict():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "DOJ confirms FBI Director Kash Patel's personal email was hacked"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "Iran-backed hackers breach FBI director Kash Patel's personal emails"
        ),
        title_similarity=0.74,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("incremental", "new_focus_hints")
    assert details["shared_entity_hints"]["persons"] == ["kash_patel"]


def test_shadow_relation_pair_treats_kennedy_center_coverage_as_incremental_not_entity_conflict():
    decision, reason, details = briefing_tools._judge_shadow_relation_pair(
        representative_hints=briefing_tools._extract_relation_quality_hints(
            "Outside Kennedy Center, Jane Fonda and Joan Baez Raise Voices in Protest"
        ),
        member_hints=briefing_tools._extract_relation_quality_hints(
            "New York City Ballet Pulls Out of Kennedy Center Performances"
        ),
        title_similarity=0.74,
        current_member_role="incremental",
    )

    assert (decision, reason) == ("incremental", "new_focus_hints")
    assert details["shared_entity_hints"]["orgs"] == ["kennedy_center"]


def test_extract_relation_quality_hints_keeps_glm_launch_pair_inside_ai_topic_without_noise_person():
    left = briefing_tools._extract_relation_quality_hints(
        "GLM-5.1上线，编程表现贴Opus 4.6开大，Coding plan瞬间断货"
    )
    right = briefing_tools._extract_relation_quality_hints(
        "智谱 GLM-5.1 模型公布，所有 Coding Plan 用户均可调用"
    )

    assert left["topic_hint"] == "ai_tech"
    assert right["topic_hint"] == "ai_tech"
    assert left["primary_entity"] == ""
    assert right["primary_entity"] == ""


def test_shadow_soft_merge_near_miss_filter_ignores_low_signal_topic_noise():
    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="topic_lane_conflict",
        title_similarity=0.22,
        distinct_shared_anchor_count=0,
        substantive_shared_anchor_count=0,
        shared_focus_hint_count=0,
    ) is False

    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="topic_lane_conflict",
        title_similarity=0.31,
        distinct_shared_anchor_count=1,
        substantive_shared_anchor_count=1,
        shared_focus_hint_count=0,
    ) is False

    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="topic_lane_conflict",
        title_similarity=0.31,
        distinct_shared_anchor_count=2,
        substantive_shared_anchor_count=2,
        shared_focus_hint_count=0,
    ) is True

    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="entity_org_conflict",
        title_similarity=0.31,
        distinct_shared_anchor_count=2,
        substantive_shared_anchor_count=2,
        shared_focus_hint_count=0,
    ) is True

    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="weak_overlap_only",
        title_similarity=0.31,
        distinct_shared_anchor_count=1,
        substantive_shared_anchor_count=1,
        shared_focus_hint_count=0,
    ) is False

    assert briefing_tools._should_record_soft_merge_near_miss(
        block_reason="weak_overlap_only",
        title_similarity=0.33,
        distinct_shared_anchor_count=2,
        substantive_shared_anchor_count=2,
        shared_focus_hint_count=0,
    ) is True


def test_daily_get_articles_does_not_record_generic_sports_soft_merge_noise(monkeypatch, tmp_path):
    yankees = {
        "id": "a1",
        "title": "Follow live: Yankees jump out to big lead with five-run second inning",
        "content": "Live coverage as the Yankees build a five-run lead in the second inning.",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    man_united_analysis = {
        "id": "a2",
        "title": "Man United's big night was disappointing, but not their spirit",
        "content": "An analysis of Man United's spirit despite a disappointing night.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }
    man_utd_match = {
        "id": "a3",
        "title": "Man Utd down but not out - Skinner sure Bayern lead can be overturned",
        "content": "Match reaction after Man Utd went down but not out against Bayern.",
        "url": "https://example.com/a3",
        "source": "C",
        "published": RECENT_PUBLISHED - 120,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [yankees, man_united_analysis, man_utd_match],
            "candidate_articles": [yankees, man_united_analysis, man_utd_match],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-yankees",
                "title": yankees["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": yankees["title"], "published": yankees["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-man-analysis",
                "title": man_united_analysis["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": man_united_analysis["title"], "published": man_united_analysis["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-man-match",
                "title": man_utd_match["title"],
                "representative_article_id": "a3",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a3", "role": "representative", "title": man_utd_match["title"], "published": man_utd_match["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-sports",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-sports'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_records_entity_org_conflict_near_miss(monkeypatch, tmp_path):
    alibaba = {
        "id": "a1",
        "title": "阿里巴巴入股诺瓦聚变能源科技公司",
        "content": "阿里巴巴完成对诺瓦聚变能源科技公司的入股。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    tencent = {
        "id": "a2",
        "title": "腾讯入股诺瓦聚变能源科技公司",
        "content": "腾讯完成对诺瓦聚变能源科技公司的入股。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [alibaba, tencent],
            "candidate_articles": [alibaba, tencent],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-alibaba",
                "title": alibaba["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a1", "role": "representative", "title": alibaba["title"], "published": alibaba["published"], "title_similarity": 1.0}],
            },
            {
                "event_id": "event-tencent",
                "title": tencent["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a2", "role": "representative", "title": tencent["title"], "published": tencent["published"], "title_similarity": 1.0}],
            },
        ],
    )
    monkeypatch.setattr(
        briefing_tools,
        "_prepare_window_articles",
        lambda articles, dedup_title_threshold: list(articles),
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-entity-org-conflict",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-entity-org-conflict'
            """
        ).fetchall()
        near_misses = conn.execute(
            """
            SELECT pair_id, block_reason, shared_entity_hints_json, left_primary_entity, right_primary_entity
            FROM shadow_soft_merge_near_miss_pairs
            WHERE run_id = 'run-soft-merge-entity-org-conflict'
            """
        ).fetchall()

    assert groups == []
    assert len(near_misses) == 1
    pair_id, block_reason, shared_entity_hints_json, left_primary_entity, right_primary_entity = near_misses[0]
    assert (pair_id, block_reason) == ("event-alibaba::event-tencent", "entity_org_conflict")
    assert json.loads(shared_entity_hints_json)["orgs"] == []
    assert left_primary_entity == "alibaba"
    assert right_primary_entity == "tencent"


def test_daily_get_articles_does_not_record_generic_financial_digest_soft_merge_noise(monkeypatch, tmp_path):
    digest = {
        "id": "a1",
        "title": "IT早报 0326：小米回应新车动力差异；OpenAI 将停止 Sora 业务；32.29 万元起搭载华为乾崑智驾全新奥迪 A6L 上市；拼多多 2025 营收 4318 亿元同比增长 10%...",
        "content": "早报摘要里包含拼多多营收 4318 亿元同比增长 10%。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    earnings = {
        "id": "a2",
        "title": "激光雷达厂商速腾聚创首次单季盈利，2025 全年营收约 19.41 亿元同比增长 17.7%",
        "content": "速腾聚创 2025 年营收约 19.41 亿元，同比增长 17.7%。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [digest, earnings],
            "candidate_articles": [digest, earnings],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-digest",
                "title": digest["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": digest["title"], "published": digest["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-earnings",
                "title": earnings["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": earnings["title"], "published": earnings["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-financial-digest",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-financial-digest'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_does_not_record_year_and_unit_only_soft_merge_noise(monkeypatch, tmp_path):
    cnooc = {
        "id": "a1",
        "title": "中国海油：2025年净利润1220.82亿元，同比下降11.5%",
        "content": "中国海油披露 2025 年净利润 1220.82 亿元。",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    taibao = {
        "id": "a2",
        "title": "中国太保：2025年归母净利535.05亿元，同比增长19%",
        "content": "中国太保披露 2025 年归母净利 535.05 亿元。",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [cnooc, taibao],
            "candidate_articles": [cnooc, taibao],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-cnooc",
                "title": cnooc["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a1", "role": "representative", "title": cnooc["title"], "published": cnooc["published"], "title_similarity": 1.0}],
            },
            {
                "event_id": "event-taibao",
                "title": taibao["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a2", "role": "representative", "title": taibao["title"], "published": taibao["published"], "title_similarity": 1.0}],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-year-unit",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-year-unit'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_does_not_record_generic_wants_your_soft_merge_noise(monkeypatch, tmp_path):
    eu_privacy = {
        "id": "a1",
        "title": "The EU still wants to scan your private messages and photos",
        "content": "The EU still wants to scan your private messages and photos.",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    robot_school = {
        "id": "a2",
        "title": "Melania Trump wants a robot to homeschool your child",
        "content": "Melania Trump wants a robot to homeschool your child.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [eu_privacy, robot_school],
            "candidate_articles": [eu_privacy, robot_school],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-eu-privacy",
                "title": eu_privacy["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": eu_privacy["title"], "published": eu_privacy["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-robot-school",
                "title": robot_school["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": robot_school["title"], "published": robot_school["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-wants-your",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-wants-your'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_does_not_record_could_next_soft_merge_noise(monkeypatch, tmp_path):
    salah = {
        "id": "a1",
        "title": "Saudi Pro League, MLS or elsewhere: Where could Salah go next?",
        "content": "Where Mohamed Salah could go next after Liverpool.",
        "url": "https://example.com/a1",
        "source": "A",
        "published": RECENT_PUBLISHED,
    }
    nfl = {
        "id": "a2",
        "title": "An early look at 2027 NFL free agency: Which playmakers could be available next March?",
        "content": "An early look at which NFL playmakers could be available next March.",
        "url": "https://example.com/a2",
        "source": "B",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [salah, nfl],
            "candidate_articles": [salah, nfl],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-salah",
                "title": salah["title"],
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [{"article_id": "a1", "role": "representative", "title": salah["title"], "published": salah["published"], "title_similarity": 1.0}],
            },
            {
                "event_id": "event-nfl",
                "title": nfl["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [{"article_id": "a2", "role": "representative", "title": nfl["title"], "published": nfl["published"], "title_similarity": 1.0}],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-could-next",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-could-next'
            """
        ).fetchall()

    assert groups == []


def test_daily_get_articles_does_not_record_academic_soft_merge_noise(monkeypatch, tmp_path):
    rl_paper = {
        "id": "a1",
        "title": "Off-Policy Value-Based Reinforcement Learning for Large Language Models",
        "content": "Off-Policy Value-Based Reinforcement Learning for Large Language Models",
        "url": "https://example.com/a1",
        "source": "arXiv",
        "published": RECENT_PUBLISHED,
    }
    agent_paper = {
        "id": "a2",
        "title": "VLGOR: Visual-Language Knowledge Guided Offline Reinforcement Learning for Generalizable Agents",
        "content": "VLGOR: Visual-Language Knowledge Guided Offline Reinforcement Learning for Generalizable Agents",
        "url": "https://example.com/a2",
        "source": "arXiv",
        "published": RECENT_PUBLISHED - 60,
    }

    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: {
            "snapshot_articles": [rl_paper, agent_paper],
            "candidate_articles": [rl_paper, agent_paper],
        },
    )
    monkeypatch.setattr(
        briefing_tools,
        "build_shadow_event_clusters",
        lambda *args, **kwargs: [
            {
                "event_id": "event-rl",
                "title": rl_paper["title"],
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": rl_paper["title"], "published": rl_paper["published"], "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-agent",
                "title": agent_paper["title"],
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": agent_paper["title"], "published": agent_paper["published"], "title_similarity": 1.0},
                ],
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-soft-merge-negative-academic",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()

    json.loads(registry.call("get_articles", hours=24, limit=50))

    with sqlite3.connect(Path(tmp_path / "fact.db")) as conn:
        groups = conn.execute(
            """
            SELECT group_id
            FROM shadow_soft_merge_groups
            WHERE run_id = 'run-soft-merge-negative-academic'
            """
        ).fetchall()

    assert groups == []


def test_merge_similar_articles_rejects_invalid_selection(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            }
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-2",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    try:
        registry.call("merge_similar_articles", article_ids='["a1","missing"]')
    except ValueError as exc:
        assert str(exc) == "merge_similar_articles 至少需要 2 篇有效文章"
    else:
        raise AssertionError("expected ValueError")


def test_merge_similar_articles_parses_greader_ids_from_comma_string(monkeypatch, tmp_path):
    monkeypatch.setattr(
        briefing_tools,
        "prepare_briefing_articles",
        lambda **kwargs: [
            {
                "id": "tag:google.com,2005:reader/item/aaa111",
                "title": "苹果发布新机",
                "content": "苹果今天发布了新机。",
                "url": "https://example.com/a1",
                "source": "A",
                "published": RECENT_PUBLISHED,
            },
            {
                "id": "tag:google.com,2005:reader/item/bbb222",
                "title": "库克终于掏出底牌",
                "content": "苹果今天发布了新机，主打更强芯片。",
                "url": "https://example.com/a2",
                "source": "B",
                "published": RECENT_PUBLISHED - 1,
            },
        ],
    )

    runtime = BriefingRuntime(
        config=_base_config(tmp_path),
        skill_name="daily-briefing",
        run_id="run-3",
        fact_db_path=str(tmp_path / "fact.db"),
    )
    registry = runtime.build_registry()
    registry.call("get_articles", hours=24, limit=50)

    merged = json.loads(
        registry.call(
            "merge_similar_articles",
            article_ids=(
                "tag:google.com,2005:reader/item/aaa111,"
                "tag:google.com,2005:reader/item/bbb222"
            ),
        )
    )

    assert len(merged) == 1
    assert sorted(merged[0]["merged_ids"]) == [
        "tag:google.com,2005:reader/item/aaa111",
        "tag:google.com,2005:reader/item/bbb222",
    ]


def test_article_summary_omits_content_and_transcript():
    serialized = briefing_tools._serialize_article_summaries(
        [
            {
                "id": "youtube-1",
                "title": "长视频",
                "content": "a" * 800,
                "url": "https://youtube.com/watch?v=1",
                "source": "YouTube",
                "published": 1,
                "is_youtube": True,
                "transcript_language": "中文",
                "transcript_text": "b" * 2500,
            }
        ]
    )

    assert "content" not in serialized[0]
    assert "transcript_text" not in serialized[0]


def test_article_detail_caps_transcript():
    detail = briefing_tools._serialize_article_detail(
        {
            "id": "youtube-1",
            "title": "长视频",
            "content": "a" * 800,
            "url": "https://youtube.com/watch?v=1",
            "source": "YouTube",
            "published": 1,
            "is_youtube": True,
            "transcript_language": "中文",
            "transcript_text": "b" * 2500,
        }
    )

    assert detail["content"] == "a" * 800
    assert len(detail["transcript_text"]) == 2000
