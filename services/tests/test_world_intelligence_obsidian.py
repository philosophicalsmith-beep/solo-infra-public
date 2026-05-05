"""Tests for world_intelligence_obsidian module."""

import json
import sqlite3
from datetime import datetime

import pytest

from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_obsidian import (
    build_world_intelligence_period_views_bundle,
    export_daily_index,
    export_entity_overview,
    export_entity_page,
    export_master_index,
    export_monthly_index,
    export_tag_index,
    export_tags_overview,
    export_weekly_index,
    export_yearly_index,
    _iso_weeks_in_month,
    _find_cross_week_labels,
    _adjacent_week,
    _parse_week_label,
    _parse_tags,
    _load_sources_for_events,
)


def _seed_events(db_path: str, events: list[dict]) -> None:
    """Insert test events into DB."""
    import sqlite3
    init_world_intelligence_tables(db_path)
    conn = sqlite3.connect(db_path)
    for ev in events:
        conn.execute(
            """
            INSERT OR IGNORE INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn,
                main_category, topic_tags_json,
                source_count, rough_authority_count,
                importance_judgement, continuity_state,
                why_included, classification_confidence, merge_confidence,
                source_mix_json, rank_bucket, rank_tuple_json,
                read_state, attention_state,
                first_seen_at, last_seen_at,
                last_material_update_at, material_update_reason,
                last_read_at, read_version,
                active_in_window, window_bucket_day,
                window_bucket_week, window_bucket_month,
                created_at, primary_geo
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?
            )
            """,
            (
                ev.get("event_id", ""),
                "test-run",
                ev.get("story_key", ""),
                ev.get("window_start", "2026-04-14T00:00:00"),
                ev.get("window_end", "2026-04-15T00:00:00"),
                ev.get("title_cn", "测试事件"),
                ev.get("title_original", "Test Event"),
                ev.get("summary_cn", "测试摘要"),
                ev.get("main_category", "国际"),
                json.dumps(ev.get("topic_tags", []), ensure_ascii=False),
                ev.get("source_count", 1),
                0,
                ev.get("importance_judgement", "medium"),
                ev.get("continuity_state", "new"),
                "",
                0.8,
                0.5,
                "[]",
                "",
                "[]",
                "unread",
                "unread",
                ev.get("first_seen_at", "2026-04-14T10:00:00"),
                ev.get("last_seen_at", "2026-04-14T12:00:00"),
                "",
                "",
                "",
                0,
                1,
                ev.get("window_bucket_day", "2026-04-14"),
                ev.get("window_bucket_week", "2026-W16"),
                ev.get("window_bucket_month", "2026-04"),
                "2026-04-14T10:00:00",
                ev.get("primary_geo", ""),
            ),
        )
    conn.commit()
    conn.close()


def _seed_event_updates(db_path: str, updates: list[dict]) -> None:
    """Insert event_updates with sources_json for source URL testing."""
    import sqlite3
    conn = sqlite3.connect(db_path)
    for u in updates:
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key,
                update_kind, title_cn, title_original, summary_cn,
                sources_json, published_at,
                continuity_state, importance_judgement,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                u.get("update_id", ""),
                u.get("event_id", ""),
                "",
                "initial",
                "",
                "",
                "",
                json.dumps(u.get("sources", []), ensure_ascii=False),
                "2026-04-14T10:00:00",
                "new",
                "medium",
                u.get("created_at", "2026-04-14T10:00:00"),
            ),
        )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Daily and period views bundle
# ---------------------------------------------------------------------------


def test_daily_index_with_events(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "ev1",
            "title_cn": "日视图事件",
            "summary_cn": "用于验证 daily view 的结构化摘要。",
            "importance_judgement": "high",
            "main_category": "科技",
            "window_bucket_day": "2026-04-14",
        },
    ])

    md = export_daily_index(db_path, day="2026-04-14")

    assert "2026-04-14 事件视图" in md
    assert "共 1 个事件" in md
    assert "日视图事件" in md
    assert "科技: 1 个事件" in md


def test_period_views_bundle_returns_daily_weekly_and_monthly_structured_content(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "ev1",
            "title_cn": "高优事件",
            "summary_cn": "高优摘要",
            "importance_judgement": "high",
            "main_category": "科技",
            "window_bucket_day": "2026-04-14",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
        {
            "event_id": "ev2",
            "title_cn": "中优事件",
            "summary_cn": "中优摘要",
            "importance_judgement": "medium",
            "main_category": "国际",
            "window_bucket_day": "2026-04-14",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])

    daily = build_world_intelligence_period_views_bundle(db_path, period="daily", date_key="2026-04-14", limit=1)
    weekly = build_world_intelligence_period_views_bundle(db_path, period="weekly", date_key="2026-W16")
    monthly = build_world_intelligence_period_views_bundle(db_path, period="monthly", date_key="2026-04")

    assert daily["status"] == "ok"
    assert daily["surface"] == "world_intelligence_period_views"
    assert daily["write_mode"] == "read_only"
    assert daily["period_key"] == "2026-04-14"
    assert daily["event_count"] == 2
    assert daily["importance_distribution"] == {"high": 1, "medium": 1}
    assert daily["category_distribution"] == {"科技": 1, "国际": 1}
    assert [item["event_id"] for item in daily["top_events"]] == ["ev1"]
    assert "高优事件" in daily["markdown_summary"]
    assert weekly["period_key"] == "2026-W16"
    assert weekly["event_count"] == 2
    assert "第16周" in weekly["markdown_summary"]
    assert monthly["period_key"] == "2026-04"
    assert monthly["event_count"] == 2
    assert "2026年4月事件汇总" in monthly["markdown_summary"]


def test_period_views_bundle_missing_db_returns_degraded_without_creating_file(tmp_path):
    db_path = tmp_path / "missing" / "fact.db"

    result = build_world_intelligence_period_views_bundle(str(db_path), period="daily", date_key="2026-04-14")

    assert result["status"] == "degraded"
    assert result["reason"] == "world_intelligence_db_not_initialized"
    assert result["write_mode"] == "read_only"
    assert not db_path.exists()


def test_period_views_bundle_missing_schema_returns_degraded(tmp_path):
    db_path = tmp_path / "empty.db"
    sqlite3.connect(db_path).close()

    result = build_world_intelligence_period_views_bundle(str(db_path), period="daily", date_key="2026-04-14")

    assert result["status"] == "degraded"
    assert result["reason"] == "world_intelligence_schema_not_ready"
    assert db_path.exists()


def test_period_views_bundle_read_only_does_not_change_schema(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "ev1",
            "title_cn": "只读事件",
            "window_bucket_day": "2026-04-14",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    conn = sqlite3.connect(db_path)
    before = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    conn.close()

    result = build_world_intelligence_period_views_bundle(db_path, period="weekly", date_key="2026-W16")

    conn = sqlite3.connect(db_path)
    after = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    conn.close()
    assert result["status"] == "ok"
    assert after == before


# ---------------------------------------------------------------------------
# Master index
# ---------------------------------------------------------------------------


def test_master_index_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_master_index(db_path)
    assert "世界情报总索引" in md
    assert "暂无数据" in md


def test_master_index_with_data(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "window_bucket_month": "2026-04"},
        {"event_id": "ev2", "window_bucket_month": "2026-03"},
        {"event_id": "ev3", "window_bucket_month": "2025-12"},
    ])
    md = export_master_index(db_path)
    assert "世界情报总索引" in md
    assert "累计 3 个事件" in md
    assert "覆盖 2 个年度" in md
    assert "[[2026年世界情报]]" in md
    assert "[[2025年世界情报]]" in md


# ---------------------------------------------------------------------------
# Yearly index
# ---------------------------------------------------------------------------


def test_yearly_index_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_yearly_index(db_path, year=2026)
    assert "2026年世界情报" in md
    assert "暂无事件记录" in md


def test_yearly_index_with_data(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "重大事件", "importance_judgement": "critical", "window_bucket_month": "2026-04"},
        {"event_id": "ev2", "title_cn": "普通事件", "importance_judgement": "low", "window_bucket_month": "2026-04"},
        {"event_id": "ev3", "title_cn": "三月事件", "importance_judgement": "medium", "window_bucket_month": "2026-03"},
    ])
    md = export_yearly_index(db_path, year=2026)
    assert "2026年世界情报" in md
    assert "共 3 个事件" in md
    assert "[[世界情报总索引]]" in md
    assert "### 月度索引" in md
    assert "[[2026年3月事件汇总]]" in md
    assert "[[2026年4月事件汇总]]" in md
    assert "### 年度重要事件" in md
    assert "重大事件" in md
    assert "🔴" in md


def test_yearly_index_importance_distribution(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "importance_judgement": "critical", "window_bucket_month": "2026-04"},
        {"event_id": "ev2", "importance_judgement": "high", "window_bucket_month": "2026-04"},
        {"event_id": "ev3", "importance_judgement": "medium", "window_bucket_month": "2026-04"},
    ])
    md = export_yearly_index(db_path, year=2026)
    assert "### 重要性分布" in md
    assert "critical: 1" in md
    assert "high: 1" in md
    assert "medium: 1" in md


# ---------------------------------------------------------------------------
# Monthly index (updated format)
# ---------------------------------------------------------------------------


def test_monthly_index_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_monthly_index(db_path, year=2026, month=4)
    assert "2026年4月事件汇总" in md
    assert "暂无事件" in md


def test_monthly_index_with_events(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "高优事件", "importance_judgement": "high", "window_bucket_month": "2026-04"},
        {"event_id": "ev2", "title_cn": "中优事件", "importance_judgement": "medium", "window_bucket_month": "2026-04"},
        {"event_id": "ev3", "title_cn": "低优事件", "importance_judgement": "low", "window_bucket_month": "2026-04"},
    ])
    md = export_monthly_index(db_path, year=2026, month=4)
    assert "2026年4月事件汇总" in md
    assert "共 3 个事件" in md
    assert "🟠 high: 1" in md
    assert "🟡 medium: 1" in md
    assert "### 重要事件" in md
    assert "高优事件" in md


def test_monthly_index_navigation(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "window_bucket_month": "2026-04"},
    ])
    md = export_monthly_index(db_path, year=2026, month=4)
    assert "[[2026年3月事件汇总]]" in md
    assert "[[2026年世界情报]]" in md
    assert "[[2026年5月事件汇总]]" in md


def test_monthly_index_navigation_year_boundary(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "window_bucket_month": "2026-01"},
    ])
    md = export_monthly_index(db_path, year=2026, month=1)
    assert "[[2025年12月事件汇总]]" in md
    assert "[[2026年2月事件汇总]]" in md


def test_monthly_index_weekly_links(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "事件", "window_bucket_month": "2026-04"},
    ])
    md = export_monthly_index(db_path, year=2026, month=4)
    assert "### 周报链接" in md
    # Now uses Chinese week labels
    assert "事件汇总" in md


def test_monthly_index_category_stats(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "A", "main_category": "国际", "window_bucket_month": "2026-04"},
        {"event_id": "ev2", "title_cn": "B", "main_category": "国际", "window_bucket_month": "2026-04"},
        {"event_id": "ev3", "title_cn": "C", "main_category": "科技", "window_bucket_month": "2026-04"},
    ])
    md = export_monthly_index(db_path, year=2026, month=4)
    assert "国际: 2 个事件" in md
    assert "科技: 1 个事件" in md


# ---------------------------------------------------------------------------
# Weekly index (updated format)
# ---------------------------------------------------------------------------


def test_weekly_index_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "第16周" in md
    assert "暂无事件" in md


def test_weekly_index_with_events(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "测试事件A", "main_category": "国际", "importance_judgement": "high", "window_bucket_week": "2026-W16"},
        {"event_id": "ev2", "title_cn": "测试事件B", "main_category": "国际", "importance_judgement": "low", "window_bucket_week": "2026-W16"},
        {"event_id": "ev3", "title_cn": "测试事件C", "main_category": "科技", "importance_judgement": "medium", "window_bucket_week": "2026-W16"},
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "第16周" in md
    assert "共 3 个事件" in md
    assert "测试事件A" in md
    assert "测试事件B" in md
    assert "## 国际" in md
    assert "## 科技" in md


def test_weekly_index_navigation(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "window_bucket_week": "2026-W16"},
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "[[2026年第15周事件汇总]]" in md
    assert "[[2026年第17周事件汇总]]" in md
    # Parent month (W16 Thursday = Apr 16)
    assert "[[2026年4月事件汇总]]" in md


def test_weekly_index_geo_in_metadata(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "中国事件", "primary_geo": "china", "window_bucket_week": "2026-W16"},
        {"event_id": "ev2", "title_cn": "无锡事件", "primary_geo": "wuxi", "window_bucket_week": "2026-W16"},
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "**地理**: 中国" in md
    assert "**地理**: 无锡" in md


def test_weekly_index_importance_emoji(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "重大事件", "importance_judgement": "critical", "window_bucket_week": "2026-W16"},
        {"event_id": "ev2", "title_cn": "普通事件", "importance_judgement": "low", "window_bucket_week": "2026-W16"},
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "🔴" in md  # critical
    assert "⚪" in md  # low


def test_weekly_index_event_details(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "ev1",
            "title_cn": "详细事件",
            "summary_cn": "这是一段摘要",
            "importance_judgement": "high",
            "primary_geo": "china",
            "first_seen_at": "2026-04-14T10:00:00",
            "last_seen_at": "2026-04-15T15:00:00",
            "window_bucket_week": "2026-W16",
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "### 🟠 详细事件" in md
    assert "**重要性**: high" in md
    assert "**地理**: 中国" in md
    assert "**时间**:" in md
    assert "这是一段摘要" in md


def test_weekly_index_with_source_urls(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "有来源事件", "window_bucket_week": "2026-W16"},
    ])
    _seed_event_updates(db_path, [
        {
            "update_id": "u1",
            "event_id": "ev1",
            "sources": [
                {"url": "https://example.com/a", "publisher": "新华网", "title_original": "原标题A"},
                {"url": "https://example.com/b", "publisher": "中新网", "title_original": "原标题B"},
            ],
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "**来源:**" in md
    assert "[新华网: 原标题A](https://example.com/a)" in md
    assert "[中新网: 原标题B](https://example.com/b)" in md


def test_weekly_index_source_urls_deduplicated(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {"event_id": "ev1", "title_cn": "去重事件", "window_bucket_week": "2026-W16"},
    ])
    _seed_event_updates(db_path, [
        {
            "update_id": "u1",
            "event_id": "ev1",
            "sources": [
                {"url": "https://example.com/same", "publisher": "新华网"},
            ],
        },
        {
            "update_id": "u2",
            "event_id": "ev1",
            "sources": [
                {"url": "https://example.com/same", "publisher": "新华网"},
            ],
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert md.count("https://example.com/same") == 1


def test_weekly_index_continuing_events_get_cross_links(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "ev1",
            "title_cn": "持续事件",
            "continuity_state": "continuing",
            "first_seen_at": "2026-04-10T10:00:00",
            "last_seen_at": "2026-04-20T12:00:00",
            "window_bucket_week": "2026-W16",
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "持续事件" in md
    assert "跨周关联" in md
    assert "[[" in md


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------


def test_load_sources_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    result = _load_sources_for_events(db_path, [])
    assert result == {}


def test_load_sources_with_data(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    _seed_event_updates(db_path, [
        {
            "update_id": "u1",
            "event_id": "ev1",
            "sources": [
                {"url": "https://example.com", "publisher": "Test"},
            ],
        },
    ])
    result = _load_sources_for_events(db_path, ["ev1"])
    assert "ev1" in result
    assert len(result["ev1"]) == 1
    assert result["ev1"][0]["url"] == "https://example.com"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_iso_weeks_in_month():
    weeks = _iso_weeks_in_month(2026, 4)
    assert len(weeks) >= 4
    assert all(isinstance(w, tuple) and len(w) == 2 for w in weeks)
    assert weeks == sorted(weeks)


def test_iso_weeks_in_month_cross_year():
    """January 2027 starts on Friday → first days are ISO week 53 of 2026."""
    weeks = _iso_weeks_in_month(2027, 1)
    iso_years = {y for y, _ in weeks}
    assert (2026, 53) in weeks
    assert 2026 in iso_years


def test_find_cross_week_labels_no_spanning():
    ev = {"first_seen_at": "2026-04-14T10:00:00", "last_seen_at": "2026-04-14T12:00:00"}
    labels = _find_cross_week_labels(ev, 2026, 16)
    assert labels == []


def test_find_cross_week_labels_with_spanning():
    ev = {"first_seen_at": "2026-04-10T10:00:00", "last_seen_at": "2026-04-20T12:00:00"}
    labels = _find_cross_week_labels(ev, 2026, 16)
    assert len(labels) >= 1


def test_adjacent_week_forward():
    y, w = _adjacent_week(2026, 16, 1)
    assert (y, w) == (2026, 17)


def test_adjacent_week_backward():
    y, w = _adjacent_week(2026, 16, -1)
    assert (y, w) == (2026, 15)


def test_adjacent_week_year_boundary():
    y, w = _adjacent_week(2026, 1, -1)
    assert y == 2025
    assert w >= 52


def test_parse_week_label():
    assert _parse_week_label("2026-W16") == (2026, 16)
    assert _parse_week_label("invalid") == (0, 0)


# ---------------------------------------------------------------------------
# W4: Topic tags and bidirectional links
# ---------------------------------------------------------------------------


def test_parse_tags_valid():
    assert _parse_tags('["AI", "宏观经济"]') == ["AI", "宏观经济"]


def test_parse_tags_empty():
    assert _parse_tags(None) == []
    assert _parse_tags("") == []
    assert _parse_tags("[]") == []


def test_parse_tags_invalid_json():
    assert _parse_tags("not json") == []


def test_weekly_index_contains_tag_wikilinks(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_tag1",
            "title_cn": "AI大模型发布",
            "topic_tags": ["AI", "科技"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "[[标签:AI]]" in md
    assert "[[标签:科技]]" in md
    assert "🏷️" in md


def test_weekly_index_no_tags_no_tag_line(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_notag",
            "title_cn": "无标签事件",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_weekly_index(db_path, year=2026, week=16)
    assert "🏷️" not in md


def test_master_index_contains_tags_link(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_mi",
            "title_cn": "事件",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_master_index(db_path)
    assert "[[标签总览]]" in md


def test_tags_overview_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_tags_overview(db_path)
    assert "标签总览" in md
    assert "暂无标签数据" in md


def test_tags_overview_with_data(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_t1",
            "title_cn": "事件1",
            "topic_tags": ["AI", "科技"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
        {
            "event_id": "wi_t2",
            "title_cn": "事件2",
            "topic_tags": ["AI", "经济"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_tags_overview(db_path)
    assert "[[标签:AI]]" in md
    assert "(2 个事件)" in md
    assert "[[标签:科技]]" in md
    assert "[[标签:经济]]" in md


def test_tag_index_empty(tmp_path):
    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path)
    md = export_tag_index(db_path, tag="AI")
    assert "标签:AI" in md
    assert "暂无" in md


def test_tag_index_with_events(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_a1",
            "title_cn": "AI大模型发布",
            "topic_tags": ["AI", "科技"],
            "importance_judgement": "high",
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
            "first_seen_at": "2026-04-14T10:00:00",
        },
        {
            "event_id": "wi_a2",
            "title_cn": "经济数据",
            "topic_tags": ["经济"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_tag_index(db_path, tag="AI")
    assert "AI大模型发布" in md
    assert "经济数据" not in md
    assert "2026-04" in md
    assert "1 个事件" in md


def test_tag_index_no_false_match(tmp_path):
    """Tags like 'AI' should not match 'FAIR' via LIKE."""
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_fair",
            "title_cn": "FAIR研究",
            "topic_tags": ["FAIR"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
        },
    ])
    md = export_tag_index(db_path, tag="AI")
    assert "暂无" in md


def test_tag_index_grouped_by_month(tmp_path):
    db_path = str(tmp_path / "test.db")
    _seed_events(db_path, [
        {
            "event_id": "wi_m1",
            "title_cn": "四月事件",
            "topic_tags": ["科技"],
            "window_bucket_week": "2026-W16",
            "window_bucket_month": "2026-04",
            "first_seen_at": "2026-04-14T10:00:00",
        },
        {
            "event_id": "wi_m2",
            "title_cn": "三月事件",
            "topic_tags": ["科技"],
            "window_bucket_week": "2026-W13",
            "window_bucket_month": "2026-03",
            "first_seen_at": "2026-03-20T10:00:00",
        },
    ])
    md = export_tag_index(db_path, tag="科技")
    assert "2 个事件" in md
    lines = md.split("\n")
    month_headers = [l for l in lines if l.startswith("## ")]
    assert len(month_headers) == 2
    assert "2026-04" in month_headers[0]
    assert "2026-03" in month_headers[1]


# ---------------------------------------------------------------------------
# Entity wiki page tests
# ---------------------------------------------------------------------------


class TestExportEntityOverview:
    def test_empty_db(self, tmp_path):
        db_path = str(tmp_path / "fact.db")
        init_world_intelligence_tables(db_path)
        md = export_entity_overview(db_path)
        assert "实体总览" in md
        assert "世界情报总索引" in md
        assert "人物" in md

    def test_with_entities(self, tmp_path):
        db_path = str(tmp_path / "fact.db")
        _seed_events(db_path, [
            {
                "event_id": "wi_ent1",
                "title_cn": "特朗普发布声明",
                "window_bucket_week": "2026-W16",
                "window_bucket_month": "2026-04",
                "first_seen_at": "2026-04-14T10:00:00",
            },
        ])
        from services.app.world_intelligence_entities import extract_and_link_entities
        extract_and_link_entities(db_path, event_id="wi_ent1", title_cn="特朗普发布声明")
        md = export_entity_overview(db_path)
        assert "实体总览" in md
        assert "[[实体:特朗普]]" in md


class TestExportEntityPage:
    def test_entity_not_found(self, tmp_path):
        db_path = str(tmp_path / "fact.db")
        init_world_intelligence_tables(db_path)
        md = export_entity_page(db_path, entity_name="不存在的实体")
        assert "未找到" in md

    def test_entity_with_events(self, tmp_path):
        db_path = str(tmp_path / "fact.db")
        _seed_events(db_path, [
            {
                "event_id": "wi_ep1",
                "title_cn": "特朗普宣布新政策",
                "window_bucket_week": "2026-W16",
                "window_bucket_month": "2026-04",
                "first_seen_at": "2026-04-14T10:00:00",
            },
            {
                "event_id": "wi_ep2",
                "title_cn": "特朗普接受采访",
                "window_bucket_week": "2026-W16",
                "window_bucket_month": "2026-04",
                "first_seen_at": "2026-04-15T10:00:00",
            },
        ])
        from services.app.world_intelligence_entities import extract_and_link_entities
        extract_and_link_entities(db_path, event_id="wi_ep1", title_cn="特朗普宣布新政策")
        extract_and_link_entities(db_path, event_id="wi_ep2", title_cn="特朗普接受采访")
        md = export_entity_page(db_path, entity_name="特朗普")
        assert "实体:特朗普" in md
        assert "人物" in md
        assert "关联事件" in md
        assert "特朗普宣布新政策" in md
        assert "特朗普接受采访" in md


class TestMasterIndexIncludesEntities:
    def test_master_index_has_entity_link(self, tmp_path):
        db_path = str(tmp_path / "fact.db")
        _seed_events(db_path, [
            {
                "event_id": "wi_mi1",
                "title_cn": "测试事件",
                "window_bucket_week": "2026-W16",
                "window_bucket_month": "2026-04",
                "first_seen_at": "2026-04-14T10:00:00",
            },
        ])
        md = export_master_index(db_path)
        assert "实体索引" in md
        assert "[[实体总览]]" in md
