"""TaskForge intake tests for topic research findings."""

from services.app.task_topic_research_intake import (
    ingest_from_topic_research_run,
    preview_topic_research_inbox_items,
)
from services.app.topic_research.storage import persist_research_bundle
from services.taskforge.store import accept_inbox_item, create_project


def test_preview_topic_research_inbox_items_builds_accept_candidates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    project = create_project(
        db_path,
        name="AI infra 主线",
        weekly_goal="跟进 AI infra",
        next_action="推进 AI infra 调研",
    )
    persist_research_bundle(
        db_path,
        {
            "run_id": "research-run-1",
            "parent_run_id": "",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {},
            "report_json": {},
            "report_markdown": "# Topic Research Report",
            "findings": [
                {
                    "finding_id": "finding-1",
                    "run_id": "research-run-1",
                    "topic": "AI infra",
                    "locale": "en",
                    "platform": "reddit",
                    "title": "AI infra demand stays strong",
                    "summary": "GPU infra and agent frameworks keep accelerating.",
                    "url": "https://example.com/r1",
                    "score": 92,
                    "source": "LocalLLaMA",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [],
        },
    )

    result = preview_topic_research_inbox_items(
        db_path,
        run_id="research-run-1",
        min_score=80,
        limit=5,
    )

    assert result["summary"]["selected_count"] == 1
    assert result["summary"]["candidate_accept_count"] == 1
    payload = result["items"][0]["inbox_payload"]
    assert payload["policy_action"] == "accept"
    assert payload["recommended_project_id"] == project["id"]
    assert payload["source_type"] == "topic_research"
    assert payload["title"].startswith("跟进研究信号：")


def test_ingest_from_topic_research_run_merges_repeated_findings(tmp_path):
    db_path = str(tmp_path / "fact.db")
    persist_research_bundle(
        db_path,
        {
            "run_id": "research-run-2",
            "parent_run_id": "",
            "topic": "AI coding agents",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {},
            "report_json": {},
            "report_markdown": "# Topic Research Report",
            "findings": [
                {
                    "finding_id": "finding-2",
                    "run_id": "research-run-2",
                    "topic": "AI coding agents",
                    "locale": "en",
                    "platform": "hackernews",
                    "title": "Open source AI coding agent traction",
                    "summary": "Open tooling is getting sustained operator attention.",
                    "url": "https://news.ycombinator.com/item?id=1",
                    "score": 84,
                    "source": "Hacker News",
                    "relevance": "medium",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [],
        },
    )

    first = ingest_from_topic_research_run(
        db_path,
        run_id="research-run-2",
        min_score=70,
        limit=5,
    )
    second = ingest_from_topic_research_run(
        db_path,
        run_id="research-run-2",
        min_score=70,
        limit=5,
    )

    assert first["summary"]["created_count"] == 1
    assert second["summary"]["created_count"] == 1
    assert second["items"][0]["id"] == first["items"][0]["id"]
    assert second["items"][0]["merge_count"] >= 2


def test_preview_topic_research_inbox_items_requires_existing_run(tmp_path):
    db_path = str(tmp_path / "fact.db")

    try:
        preview_topic_research_inbox_items(db_path, run_id="missing-run")
    except KeyError as exc:
        assert "missing-run" in str(exc)
    else:
        raise AssertionError("expected missing run to raise KeyError")


def test_topic_research_inbox_lineage_survives_accept_into_task(tmp_path):
    db_path = str(tmp_path / "fact.db")
    persist_research_bundle(
        db_path,
        {
            "run_id": "research-run-3",
            "parent_run_id": "",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {},
            "report_json": {},
            "report_markdown": "# Topic Research Report",
            "findings": [
                {
                    "finding_id": "finding-3",
                    "run_id": "research-run-3",
                    "topic": "AI infra",
                    "locale": "en",
                    "platform": "reddit",
                    "title": "AI infra consolidation continues",
                    "summary": "Operators should review durable infra winners.",
                    "url": "https://example.com/r3",
                    "score": 89,
                    "source": "LocalLLaMA",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [],
        },
    )

    intake = ingest_from_topic_research_run(
        db_path,
        run_id="research-run-3",
        min_score=80,
        limit=5,
    )
    accepted = accept_inbox_item(db_path, intake["items"][0]["id"])

    assert accepted["inbox_item"]["source_type"] == "topic_research"
    assert accepted["task"]["source_type"] == "topic_research"
    assert accepted["task"]["source_ref"].startswith("research-run-3:finding-3")
