"""Tests for briefing runtime detail helper extraction."""

import json
from types import SimpleNamespace

import solo_agent.tools.briefing_runtime_detail as briefing_runtime_detail


def test_get_event_cluster_detail_returns_members_and_enforces_budget():
    runtime = SimpleNamespace(
        precomputed_daily_plan={"batches": [{"batch_index": 1}]},
        skill_name="daily-briefing",
        dry_run=True,
        serial_event_cluster_detail_calls=0,
        shadow_event_clusters=[
            {
                "event_id": "event-1",
                "cluster_size": 2,
                "members": [
                    {"article_id": "a1", "role": "representative"},
                    {"article_id": "a2", "role": "duplicate"},
                ],
            }
        ],
        articles_by_id={
            "a1": {"id": "a1", "title": "标题1", "source": "源1", "published": 1},
            "a2": {"id": "a2", "title": "标题2", "source": "源2", "published": 2},
        },
    )

    detail = json.loads(
        briefing_runtime_detail.get_event_cluster_detail(
            runtime,
            event_id="event-1",
            handlers={
                "event_detail_limit": 1,
                "serialize_event_cluster_detail": lambda cluster, articles_by_id: {
                    "event_id": cluster["event_id"],
                    "cluster_size": cluster["cluster_size"],
                    "member_count": len(cluster["members"]),
                },
            },
        )
    )

    assert detail == {"event_id": "event-1", "cluster_size": 2, "member_count": 2}
    assert runtime.serial_event_cluster_detail_calls == 1

    exhausted = json.loads(
        briefing_runtime_detail.get_event_cluster_detail(
            runtime,
            event_id="event-1",
            handlers={
                "event_detail_limit": 1,
                "serialize_event_cluster_detail": lambda cluster, articles_by_id: {},
            },
        )
    )
    assert exhausted["budget_exhausted"] is True
    assert "已达到本批预算" in exhausted["message"]


def test_get_article_detail_returns_payload_and_enforces_budget():
    runtime = SimpleNamespace(
        precomputed_daily_plan={"batches": [{"batch_index": 1}]},
        skill_name="daily-briefing",
        dry_run=True,
        serial_article_detail_calls=0,
        articles_by_id={
            "a1": {
                "id": "a1",
                "title": "标题1",
                "content": "正文1",
                "source": "源1",
                "url": "https://example.com/a1",
                "published": 1,
            }
        },
    )

    detail = json.loads(
        briefing_runtime_detail.get_article_detail(
            runtime,
            article_id="a1",
            handlers={
                "article_detail_limit": 1,
                "serialize_article_detail": lambda article: {
                    "id": article["id"],
                    "content": article["content"],
                },
            },
        )
    )

    assert detail == {"id": "a1", "content": "正文1"}
    assert runtime.serial_article_detail_calls == 1

    exhausted = json.loads(
        briefing_runtime_detail.get_article_detail(
            runtime,
            article_id="a1",
            handlers={
                "article_detail_limit": 1,
                "serialize_article_detail": lambda article: {},
            },
        )
    )
    assert exhausted["budget_exhausted"] is True
    assert "已达到本批预算" in exhausted["message"]