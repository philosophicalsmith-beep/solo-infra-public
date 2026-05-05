"""Tests for historical event lookup helpers."""

from datetime import datetime

from services.app.event_history import find_related_historical_events
from solo_agent.core.fact_store_schema import init_fact_tables

import sqlite3


def test_find_related_historical_events_returns_recent_similar_titles(tmp_path):
    db_path = tmp_path / "fact.db"
    init_fact_tables(str(db_path))

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO event_clusters (
                run_id, skill, event_id, title, representative_article_id,
                cluster_size, duplicate_count, incremental_count, pushed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-old",
                "daily-briefing",
                "event-001",
                "OpenAI 发布 MCP 协议更新说明",
                "article-1",
                1,
                0,
                0,
                "2026-04-01 08:00:00",
                "2026-04-01 08:00:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO event_clusters (
                run_id, skill, event_id, title, representative_article_id,
                cluster_size, duplicate_count, incremental_count, pushed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-noise",
                "daily-briefing",
                "event-002",
                "苹果发布新款 iPad",
                "article-2",
                1,
                0,
                0,
                "2026-04-01 09:00:00",
                "2026-04-01 09:00:00",
            ),
        )
        conn.commit()

    # Inject now= so test doesn't depend on wall-clock date
    frozen_now = datetime(2026, 4, 5, 12, 0, 0)
    result = find_related_historical_events(
        str(db_path),
        ["OpenAI 更新 MCP 协议文档"],
        exclude_run_id="run-current",
        lookback_days=14,
        now=frozen_now,
    )

    assert list(result) == ["OpenAI 更新 MCP 协议文档"]
    assert len(result["OpenAI 更新 MCP 协议文档"]) == 1
    assert result["OpenAI 更新 MCP 协议文档"][0]["title"] == "OpenAI 发布 MCP 协议更新说明"
    assert result["OpenAI 更新 MCP 协议文档"][0]["run_id"] == "run-old"


def test_find_related_historical_events_ignores_same_title_and_current_run(tmp_path):
    db_path = tmp_path / "fact.db"
    init_fact_tables(str(db_path))

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO event_clusters (
                run_id, skill, event_id, title, representative_article_id,
                cluster_size, duplicate_count, incremental_count, pushed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-current",
                "daily-briefing",
                "event-003",
                "Anthropic 发布新模型",
                "article-3",
                1,
                0,
                0,
                "2026-04-01 10:00:00",
                "2026-04-01 10:00:00",
            ),
        )
        conn.execute(
            """
            INSERT INTO event_clusters (
                run_id, skill, event_id, title, representative_article_id,
                cluster_size, duplicate_count, incremental_count, pushed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "run-old",
                "daily-briefing",
                "event-004",
                "Anthropic 发布新模型",
                "article-4",
                1,
                0,
                0,
                "2026-03-30 10:00:00",
                "2026-03-30 10:00:00",
            ),
        )
        conn.commit()

    # Inject now= so test doesn't depend on wall-clock date
    frozen_now = datetime(2026, 4, 5, 12, 0, 0)
    result = find_related_historical_events(
        str(db_path),
        ["Anthropic 发布新模型"],
        exclude_run_id="run-current",
        lookback_days=14,
        now=frozen_now,
    )

    assert result == {"Anthropic 发布新模型": []}