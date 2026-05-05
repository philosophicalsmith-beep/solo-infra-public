"""Tests for daily publish side-effect helper extraction."""

from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_publish as briefing_runtime_publish


def test_apply_daily_publish_side_effects_records_settlement_and_archive_summary():
    runtime = SimpleNamespace(
        config={
            "archival": {"enabled": True, "staging_dir": "/tmp/staging"},
            "taskforge": {
                "enabled": True,
                "auto_extract_from_briefing": True,
                "auto_extract_min_score": 85,
                "auto_extract_max_tasks": 5,
                "default_priority": "P2",
            },
        },
        skill_name="daily-briefing",
        run_id="run-daily-publish",
        fact_db_path="/tmp/fact.db",
        candidate_article_ids=["a1", "a2"],
        shadow_event_clusters=[{"event_id": "event-1", "members": [{"article_id": "a1"}, {"article_id": "a2"}]}],
        articles_by_id={
            "a1": {"id": "a1", "title": "苹果英国年龄验证"},
            "a2": {"id": "a2", "title": "Apple age checks in the UK"},
        },
    )
    recorded = {}

    archive_summary = briefing_runtime_publish.apply_daily_publish_side_effects(
        runtime,
        normalized_run_id="run-daily-publish",
        scored_articles=[{"id": "a1", "title": "苹果英国年龄验证", "score": 91}],
        result={"article_ids": ["a1"]},
        handlers={
            "mark_articles_settled": lambda fact_db_path, run_id, skill_name, article_ids: recorded.update({"settled_articles": list(article_ids)}),
            "mark_event_clusters_settled": lambda fact_db_path, run_id: recorded.update({"settled_clusters": run_id}),
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [{"event_id": "event-1", "planned_readback_article_count": 2}],
            "record_shadow_event_settlement_plans": lambda fact_db_path, run_id, skill_name, settlement_plans: recorded.update({"settlement_plans": settlement_plans}),
            "decide_archives": lambda scored_articles, articles_by_id, candidate_article_ids, archival_config: {
                "decisions": [{"article_id": "a1", "decision": "archived"}],
                "exports": [{"article_id": "a1", "title": "苹果英国年龄验证"}],
            },
            "record_archive_decisions": lambda fact_db_path, run_id, decisions: recorded.update({"archive_decisions": decisions}),
            "export_archives": lambda run_id, records, staging_dir: [{"article_id": "a1", "status": "exported", "staging_path": f"{staging_dir}/a1.md", "error_message": ""}],
            "attach_export_payloads": lambda exports, source_exports: [{**exports[0], "payload": source_exports[0]}],
            "record_archive_exports": lambda fact_db_path, run_id, exports: recorded.update({"archive_exports": exports}),
            "extract_tasks_from_briefing": lambda fact_db_path, scored_articles, min_score, max_tasks, default_priority: recorded.update(
                {
                    "task_extract": {
                        "article_ids": [item["id"] for item in scored_articles],
                        "min_score": min_score,
                        "max_tasks": max_tasks,
                        "default_priority": default_priority,
                    }
                }
            ) or [{"id": "task-1"}],
        },
    )

    assert recorded["settled_articles"] == ["a1", "a2"]
    assert recorded["settled_clusters"] == "run-daily-publish"
    assert recorded["settlement_plans"][0]["event_id"] == "event-1"
    assert recorded["task_extract"]["article_ids"] == ["a1"]
    assert recorded["archive_decisions"][0]["article_id"] == "a1"
    assert recorded["archive_exports"][0]["payload"]["article_id"] == "a1"
    assert archive_summary == {"decision_count": 1, "exported_count": 1, "failed_exports": 0, "task_created_count": 1}


def test_apply_daily_publish_side_effects_skips_archive_when_disabled():
    runtime = SimpleNamespace(
        config={
            "archival": {"enabled": False, "staging_dir": "/tmp/staging"},
            "taskforge": {
                "enabled": True,
                "auto_extract_from_briefing": True,
                "auto_extract_min_score": 85,
                "auto_extract_max_tasks": 5,
                "default_priority": "P2",
            },
        },
        skill_name="daily-briefing",
        run_id="run-no-archive",
        fact_db_path="/tmp/fact.db",
        candidate_article_ids=["a1"],
        shadow_event_clusters=[{"event_id": "event-1", "members": [{"article_id": "a1"}]}],
        articles_by_id={"a1": {"id": "a1", "title": "苹果英国年龄验证"}},
    )
    recorded = {}

    archive_summary = briefing_runtime_publish.apply_daily_publish_side_effects(
        runtime,
        normalized_run_id="run-no-archive",
        scored_articles=[{"id": "a1", "title": "苹果英国年龄验证", "score": 91}],
        result={"article_ids": ["a1"]},
        handlers={
            "mark_articles_settled": lambda *args, **kwargs: recorded.update({"settled": True}),
            "mark_event_clusters_settled": lambda *args, **kwargs: recorded.update({"clusters": True}),
            "build_shadow_event_settlement_plans": lambda scored_articles, clusters: [],
            "record_shadow_event_settlement_plans": lambda *args, **kwargs: recorded.update({"settlement_recorded": True}),
            "decide_archives": lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("archival disabled 时不应进入 decide_archives")),
            "record_archive_decisions": lambda *args, **kwargs: None,
            "export_archives": lambda *args, **kwargs: [],
            "attach_export_payloads": lambda exports, source_exports: exports,
            "record_archive_exports": lambda *args, **kwargs: None,
            "extract_tasks_from_briefing": lambda *args, **kwargs: [{"id": "task-1"}, {"id": "task-2"}],
        },
    )

    assert recorded["settled"] is True
    assert recorded["settlement_recorded"] is True
    assert archive_summary == {"decision_count": 0, "exported_count": 0, "failed_exports": 0, "task_created_count": 2}
