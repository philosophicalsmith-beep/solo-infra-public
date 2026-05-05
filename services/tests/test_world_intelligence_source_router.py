from __future__ import annotations

import sqlite3

import pytest

from services.app.intelligence import config as intelligence_config
from services.app.world_intelligence_cn_hotlist import execute_world_intelligence_cn_hotlist_collect
from services.app.world_intelligence_cn_hotlist import (
    build_frontdoor_hotlist_payload_from_db,
    build_hotlist_projection,
    execute_approved_hotlist_intake,
    inspect_hotlist_intake_receipts,
    list_frontdoor_hotlist_items,
    preview_hotlist_intake,
    save_hotlist_item_to_intelligence,
)
from services.app.world_intelligence_cn_wire import (
    execute_world_intelligence_cn_wire_collect,
)
from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    get_world_intel_source_batch,
    get_world_intel_source_state,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_source_router import execute_world_intelligence_collect
from services.app.world_intelligence_sources import resolve_world_intelligence_sources


def test_execute_world_intelligence_collect_collects_cn_wire_report(tmp_path):
    db_path = str(tmp_path / "fact.db")

    payload = execute_world_intelligence_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        sources=["cn_wire"],
        collectors={
            "cn_wire": lambda fact_db_path, since_hours=24, now=None: {
                "status": "ok",
                "source": "cn_wire",
                "raw_item_count": 2,
                "inserted_raw_count": 2,
            },
        },
    )

    assert payload["status"] == "ok"
    assert payload["source"] == "cn_wire"
    assert payload["enabled_sources"] == ["cn_wire"]
    assert payload["raw_item_count"] == 2
    assert payload["inserted_raw_count"] == 2
    assert [item["source"] for item in payload["source_reports"]] == ["cn_wire"]


def test_resolve_world_intelligence_sources_defaults_to_cn_wire(monkeypatch):
    monkeypatch.delenv("WORLD_INTEL_ENABLED_SOURCES", raising=False)

    assert resolve_world_intelligence_sources() == ["cn_wire"]


def test_resolve_world_intelligence_sources_accepts_intel_feed_alias(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_ENABLED_SOURCES", "intel_feed,cn_hotlist")

    assert resolve_world_intelligence_sources() == ["cn_wire"]


def test_resolve_world_intelligence_sources_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_ENABLED_SOURCES", " INTEL_FEED ")

    assert resolve_world_intelligence_sources() == ["cn_wire"]


def test_resolve_world_intelligence_sources_rejects_gdelt(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_ENABLED_SOURCES", "gdelt")

    with pytest.raises(ValueError, match="retired_world_intelligence_source:gdelt"):
        resolve_world_intelligence_sources()


def test_resolve_world_intelligence_sources_rejects_unknown_source(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_ENABLED_SOURCES", "unknown_feed")

    with pytest.raises(ValueError, match="unknown_world_intelligence_source:unknown_feed"):
        resolve_world_intelligence_sources()


def test_active_intelligence_config_excludes_gdelt_defaults():
    assert not hasattr(intelligence_config, "DEFAULT_GDELT_QUERY")
    assert not hasattr(intelligence_config, "GDELT_DOC2_API_URL")
    assert not hasattr(intelligence_config, "GDELT_QUERY_HINTS_BY_CATEGORY")


def test_execute_world_intelligence_collect_rejects_gdelt_sources(tmp_path):
    db_path = str(tmp_path / "fact.db")

    with pytest.raises(ValueError, match="retired_world_intelligence_source:gdelt"):
        execute_world_intelligence_collect(db_path, since_hours=24, sources=["gdelt"])


def test_execute_world_intelligence_collect_reports_collector_error(tmp_path):
    db_path = str(tmp_path / "fact.db")

    def _raise(_db_path: str, *, since_hours: int = 24, now=None):
        raise RuntimeError(
            "collector_unavailable url=https://feed.example/rss?token=abc123 Authorization: Bearer secret-token"
        )

    payload = execute_world_intelligence_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        sources=["cn_wire"],
        collectors={"cn_wire": _raise},
    )

    assert payload["status"] == "degraded_source"
    assert payload["raw_item_count"] == 0
    assert payload["inserted_raw_count"] == 0
    assert payload["source_reports"] == [
        {
            "status": "failed",
            "source": "cn_wire",
            "window_start": "2026-04-15T12:00:00Z",
            "window_end": "2026-04-16T12:00:00Z",
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "error_kind": "collector_exception",
            "error_type": "RuntimeError",
            "error_message": "collector_unavailable url=[redacted_url] authorization=[redacted]",
        }
    ]
    serialized_report = str(payload["source_reports"][0])
    assert "feed.example" not in serialized_report
    assert "abc123" not in serialized_report
    assert "secret-token" not in serialized_report


def test_execute_world_intelligence_collect_preserves_empty_result_status(tmp_path):
    db_path = str(tmp_path / "fact.db")

    payload = execute_world_intelligence_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        sources=["cn_wire"],
        collectors={
            "cn_wire": lambda _db_path, since_hours=24, now=None: {
                "status": "skipped",
                "source": "cn_wire",
                "raw_item_count": 0,
                "inserted_raw_count": 0,
            },
        },
    )

    assert payload["status"] == "skipped"
    assert payload["source_reports"][0]["status"] == "skipped"


def test_execute_world_intelligence_cn_wire_collect_keeps_imported_batch_on_duplicate(tmp_path):
    db_path = str(tmp_path / "fact.db")
    fixture_rows = [
        {
            "id": "wire-1",
            "title": "广州发布楼市新政",
            "snippet": "限购政策出现调整",
            "url": "https://wire.example.cn/guangzhou-policy",
            "publisher": "测试通讯社",
            "language": "zh",
            "published_at": "2026-04-16T11:25:00Z",
        }
    ]

    first = execute_world_intelligence_cn_wire_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=fixture_rows,
    )
    second = execute_world_intelligence_cn_wire_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:05:00Z",
        fixture_rows=fixture_rows,
    )
    third = execute_world_intelligence_cn_wire_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:10:00Z",
        fixture_rows=fixture_rows,
    )
    batch = get_world_intel_source_batch(
        db_path,
        source_name="cn_wire",
        batch_id=str(first["batch_id"]),
    )

    assert first["status"] == "ok"
    assert second["status"] == "duplicate"
    assert third["status"] == "duplicate"
    assert second["inserted_raw_count"] == 0
    assert second["query_results"][0]["status"] == "duplicate"
    assert batch is not None
    assert batch["status"] == "imported"


def test_cn_hotlist_collects_into_frontdoor_hotlist_table(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    hotlist_report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=[
            {
                "title": "国产芯片补贴新政引发热议",
                "snippet": "深圳相关政策进入平台热榜。",
                "url": "https://hotlist.example.cn/topic/chip-subsidy",
                "publisher": "微博热榜",
                "language": "zh",
                "published_at": "2026-04-16T11:25:00Z",
                "platform": "weibo",
                "rank": 3,
                "hot_score": 982341,
                "cluster_hints": ["国产芯片", "补贴新政", "深圳"],
            }
        ],
    )

    items = list_frontdoor_hotlist_items(db_path)
    payload = build_frontdoor_hotlist_payload_from_db(
        db_path,
        now="2026-04-16T12:10:00Z",
    )

    assert hotlist_report["status"] == "ok"
    assert len(items) == 1
    assert items[0]["publisher"] == "微博热榜"
    assert payload["summary"]["hotlist_count"] == 1
    assert payload["summary"]["site_count"] == 1
    assert payload["summary"]["freshness_state"] == "fresh"
    assert payload["summary"]["last_success_run_id"] == hotlist_report["run_id"]


def test_build_frontdoor_hotlist_payload_marks_stale_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=[
            {
                "title": "国产芯片补贴新政引发热议",
                "snippet": "深圳相关政策进入平台热榜。",
                "url": "https://hotlist.example.cn/topic/chip-subsidy",
                "publisher": "微博热榜",
                "language": "zh",
                "published_at": "2026-04-16T11:25:00Z",
                "platform": "weibo",
                "rank": 3,
                "hot_score": 982341,
            }
        ],
    )

    payload = build_frontdoor_hotlist_payload_from_db(
        db_path,
        now="2026-04-16T16:10:00Z",
    )

    assert payload["summary"]["freshness_state"] == "stale"
    assert payload["summary"]["freshness_seconds"] == 15000


def test_build_hotlist_projection_uses_current_time_when_now_is_omitted(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=[
            {
                "title": "国产芯片补贴新政引发热议",
                "snippet": "深圳相关政策进入平台热榜。",
                "url": "https://hotlist.example.cn/topic/chip-subsidy",
                "publisher": "微博热榜",
                "language": "zh",
                "published_at": "2026-04-16T11:25:00Z",
                "platform": "weibo",
                "rank": 3,
                "hot_score": 982341,
            }
        ],
    )

    monkeypatch.setattr(
        "services.app.world_intelligence_hotlist_projection.format_dt",
        lambda _dt=None: "2026-04-16T12:10:00Z",
    )

    payload = build_hotlist_projection(db_path)

    assert payload["summary"]["freshness_state"] == "fresh"
    assert payload["summary"]["freshness_seconds"] == 600


def test_build_frontdoor_hotlist_payload_filters_items_by_platform(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=[
            {
                "title": "头条热点",
                "url": "https://hotlist.example.cn/topic/toutiao",
                "publisher": "今日头条",
                "language": "zh",
                "published_at": "2026-04-16T11:25:00Z",
                "platform": "toutiao",
                "rank": 1,
                "hot_score": 100,
            },
            {
                "title": "新浪热点",
                "url": "https://hotlist.example.cn/topic/sina",
                "publisher": "新浪新闻",
                "language": "zh",
                "published_at": "2026-04-16T11:26:00Z",
                "platform": "sina-news",
                "rank": 2,
                "hot_score": 90,
            },
            {
                "title": "微博热点",
                "url": "https://hotlist.example.cn/topic/weibo",
                "publisher": "微博热搜",
                "language": "zh",
                "published_at": "2026-04-16T11:27:00Z",
                "platform": "weibo",
                "rank": 3,
                "hot_score": 80,
            },
        ],
    )

    payload = build_frontdoor_hotlist_payload_from_db(
        db_path,
        now="2026-04-16T12:10:00Z",
        platform_filter="weibo",
    )

    assert payload["summary"]["hotlist_count"] == 1
    assert payload["summary"]["platform_filter"] == "weibo"
    assert payload["summary"]["tab_label"] == "微博"
    assert [item["raw_payload"]["platform"] for item in payload["hotlist_items"]] == ["weibo"]


def test_build_frontdoor_hotlist_payload_projects_latest_batch_and_dedupes_titles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T11:30:00Z",
        fixture_rows=[
            {
                "title": "旧批次热点",
                "url": "https://hotlist.example.cn/topic/old",
                "publisher": "旧站点",
                "language": "zh",
                "published_at": "2026-04-16T11:00:00Z",
                "platform": "legacy",
                "rank": 1,
                "hot_score": 300,
            }
        ],
    )
    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=[
            {
                "title": "广州楼市新政",
                "url": "https://hotlist.example.cn/topic/weibo-house",
                "publisher": "微博热搜",
                "language": "zh",
                "published_at": "2026-04-16T11:56:00Z",
                "platform": "weibo",
                "rank": 1,
                "hot_score": 999,
            },
            {
                "title": "广州楼市新政",
                "url": "https://hotlist.example.cn/topic/toutiao-house",
                "publisher": "今日头条",
                "language": "zh",
                "published_at": "2026-04-16T11:55:00Z",
                "platform": "toutiao",
                "rank": 2,
                "hot_score": 888,
            },
            {
                "title": "深圳机器人大会",
                "url": "https://hotlist.example.cn/topic/shenzhen-robot",
                "publisher": "腾讯新闻",
                "language": "zh",
                "published_at": "2026-04-16T11:54:00Z",
                "platform": "qq-news",
                "rank": 3,
                "hot_score": 777,
            },
        ],
    )

    payload = build_frontdoor_hotlist_payload_from_db(
        db_path,
        now="2026-04-16T12:10:00Z",
    )

    assert payload["summary"]["raw_item_count"] == 3
    assert payload["summary"]["display_item_count"] == 2
    assert payload["summary"]["hotlist_count"] == 2
    assert payload["summary"]["site_count"] == 3
    assert payload["summary"]["coverage_site_count"] == 3
    assert payload["summary"]["duplicate_group_count"] == 1
    assert payload["summary"]["latest_fetched_at"] == "2026-04-16T12:00:00Z"
    assert [item["title_original"] for item in payload["hotlist_items"]] == ["广州楼市新政", "深圳机器人大会"]
    assert payload["hotlist_items"][0]["duplicate_count"] == 2
    assert payload["hotlist_items"][0]["duplicate_sources"] == [
        {
            "publisher": "今日头条",
            "url": "https://hotlist.example.cn/topic/toutiao-house",
            "rank": 2,
        }
    ]


def test_cn_hotlist_collect_upserts_without_unbounded_duplicates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    fixture_rows = [
        {
            "title": "国产芯片补贴新政引发热议",
            "snippet": "深圳相关政策进入平台热榜。",
            "url": "https://hotlist.example.cn/topic/chip-subsidy",
            "publisher": "微博热榜",
            "language": "zh",
            "published_at": "2026-04-16T11:25:00Z",
            "platform": "weibo",
            "rank": 3,
            "hot_score": 982341,
        }
    ]
    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:00:00Z",
        fixture_rows=fixture_rows,
    )
    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:30:00Z",
        fixture_rows=fixture_rows,
    )

    items = list_frontdoor_hotlist_items(db_path)
    assert len(items) == 1


def test_save_hotlist_item_to_intelligence_creates_auditable_raw_intake_record(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    result = save_hotlist_item_to_intelligence(
        db_path,
        source_platform="weibo",
        source_item_id="wb-1",
        source_rank=3,
        title_original="国产芯片补贴新政引发热议",
        title_cn="国产芯片补贴新政引发热议",
        url="https://hotlist.example.cn/topic/chip-subsidy",
        publisher="微博热搜",
        snapshot_time="2026-04-16T11:27:00Z",
        fetched_at="2026-04-16T12:00:00Z",
        hot_score="982341",
        raw_payload={"platform": "weibo", "hotlist_type": "热搜榜"},
        save_reason="operator_saved",
        saved_by="tester",
        saved_at="2026-04-16T12:05:00Z",
    )

    assert result["status"] == "ok"
    assert result["inserted_raw_count"] == 1
    assert result["intake_record"]["source_platform"] == "weibo"
    assert result["intake_record"]["source_item_id"] == "wb-1"
    assert result["intake_record"]["saved_by"] == "tester"

    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT source_name, source_type, title_original, fetched_at, raw_payload_json
            FROM world_intel_raw_items
            WHERE source_name = ? AND source_item_id = ?
            """,
            ("cn_hotlist_saved", "cn_hotlist_saved:weibo:wb-1"),
        ).fetchone()

    assert row is not None
    assert row[0] == "cn_hotlist_saved"
    assert row[1] == "cn_hotlist_saved"
    assert row[2] == "国产芯片补贴新政引发热议"
    assert row[3] == "2026-04-16T12:05:00Z"
    assert "\"saved_by\": \"tester\"" in row[4]
    assert "\"source_platform\": \"weibo\"" in row[4]


def test_save_hotlist_item_to_intelligence_marks_cleanup_candidate_from_demo_reason(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    result = save_hotlist_item_to_intelligence(
        db_path,
        source_platform="weibo",
        source_item_id="wb-demo-1",
        source_rank=1,
        title_original="演示热点条目",
        title_cn="演示热点条目",
        url="https://hotlist.example.cn/topic/demo",
        publisher="微博热搜",
        snapshot_time="2026-04-16T11:27:00Z",
        fetched_at="2026-04-16T12:00:00Z",
        raw_payload={"platform": "weibo", "hotlist_type": "热搜榜"},
        save_reason="demo_probe_capture",
        saved_by="tester",
        saved_at="2026-04-16T12:05:00Z",
    )

    assert result["status"] == "ok"
    cleanup_markers = dict(result["intake_record"].get("cleanup_markers") or {})
    assert cleanup_markers["cleanup_candidate"] is True
    assert cleanup_markers["synthetic"] is True
    assert cleanup_markers["cleanup_scope"] == "synthetic_observation"
    assert "demo" in cleanup_markers["provenance_tags"]
    assert "probe" in cleanup_markers["provenance_tags"]

    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT raw_payload_json
            FROM world_intel_raw_items
            WHERE source_name = ? AND source_item_id = ?
            """,
            ("cn_hotlist_saved", "cn_hotlist_saved:weibo:wb-demo-1"),
        ).fetchone()

    assert row is not None
    assert "\"cleanup_candidate\": true" in row[0]
    assert "\"synthetic_observation\"" in row[0]


def test_preview_hotlist_intake_missing_db_returns_unavailable_without_creating_file(tmp_path):
    db_path = str(tmp_path / "missing.db")

    result = preview_hotlist_intake(
        db_path,
        items=[
            {
                "source_platform": "weibo",
                "source_item_id": "wb-1",
                "title_original": "国产芯片补贴新政引发热议",
                "url": "https://hotlist.example.cn/topic/chip-subsidy",
            }
        ],
    )

    assert result["status"] == "unavailable"
    assert result["reason"] == "world_intelligence_db_not_initialized"
    assert not (tmp_path / "missing.db").exists()


def test_execute_approved_hotlist_intake_empty_db_returns_degraded_without_creating_schema(tmp_path):
    db_path = str(tmp_path / "empty.db")
    sqlite3.connect(db_path).close()

    result = execute_approved_hotlist_intake(
        db_path,
        request_id="hotlist-001",
        reviewed_by="workflow-operator",
        reason="nightly hotlist intake",
        items=[
            {
                "source_platform": "weibo",
                "source_item_id": "wb-1",
                "title_original": "国产芯片补贴新政引发热议",
                "url": "https://hotlist.example.cn/topic/chip-subsidy",
            }
        ],
    )

    assert result["status"] == "degraded"
    assert result["reason"] == "world_intelligence_schema_not_ready"

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

    assert "world_intel_raw_items" not in tables
    assert "world_intel_hotlist_intake_receipts" not in tables


def test_hotlist_intake_preview_execute_receipts_and_replay_support_duplicates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    save_hotlist_item_to_intelligence(
        db_path,
        source_platform="weibo",
        source_item_id="wb-existing",
        title_original="既有热点条目",
        url="https://hotlist.example.cn/topic/existing",
        publisher="微博热搜",
        fetched_at="2026-04-28T10:00:00Z",
    )

    items = [
        {
            "source_platform": "weibo",
            "source_item_id": "wb-duplicate-url",
            "title_original": "既有热点条目",
            "url": "https://hotlist.example.cn/topic/existing",
        },
        {
            "source_platform": "weibo",
            "source_item_id": "wb-new-1",
            "title_original": "新增热点条目",
            "url": "https://hotlist.example.cn/topic/new",
            "publisher": "微博热搜",
            "fetched_at": "2026-04-28T10:30:00Z",
        },
    ]

    preview = preview_hotlist_intake(db_path, items=items)

    assert preview["status"] == "ok"
    assert preview["summary"] == {
        "item_count": 2,
        "ready_count": 1,
        "blocked_count": 1,
        "db_write_count": 0,
    }
    assert preview["items"][0]["status"] == "blocked"
    assert preview["items"][0]["reason"] == "already_saved"
    assert preview["items"][0]["existing_matches"][0]["match_types"] == ["url"]
    assert preview["items"][1]["status"] == "ready"

    executed = execute_approved_hotlist_intake(
        db_path,
        request_id="hotlist-001",
        reviewed_by="workflow-operator",
        reason="nightly hotlist intake",
        items=items,
    )

    assert executed["status"] == "ok"
    assert executed["summary"] == {
        "item_count": 2,
        "saved_count": 1,
        "duplicate_count": 1,
        "failed_count": 0,
    }
    assert [item["status"] for item in executed["items"]] == ["duplicate", "saved"]

    receipt = inspect_hotlist_intake_receipts(db_path, request_id="hotlist-001")

    assert receipt["status"] == "ok"
    assert receipt["count"] == 1
    assert receipt["items"][0]["receipt"]["request_id"] == "hotlist-001"
    assert receipt["items"][0]["summary"]["duplicate_count"] == 1

    replay = execute_approved_hotlist_intake(
        db_path,
        request_id="hotlist-001",
        reviewed_by="workflow-operator",
        reason="nightly hotlist intake",
        items=items,
    )

    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["request_id"] == "hotlist-001"

    with connect_world_intelligence_db(db_path) as conn:
        raw_item_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_raw_items WHERE source_name = 'cn_hotlist_saved'"
        ).fetchone()[0]

    assert raw_item_count == 2


def test_execute_world_intelligence_cn_wire_collect_persists_freshrss_cursor(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_WIRE_PROVIDER", "freshrss")

    monkeypatch.setattr(
        "services.app.world_intelligence_cn_wire.resolve_freshrss_config",
        lambda: {
            "base_url": "https://rss.test",
            "user": "u",
            "password": "p",
            "category_label": "情报源",
        },
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_cn_wire.fetch_freshrss_intel_items",
        lambda **kwargs: (
            [
                {
                    "source_item_id": "wi-1",
                    "source_type": "cn_wire",
                    "title_original": "增量新闻",
                    "snippet_original": "正文",
                    "url": "https://example.com/intel-1",
                    "publisher": "来源",
                    "language": "zh",
                    "published_at": "2026-04-19T10:00:00Z",
                    "fetched_at": "2026-04-19T10:05:00Z",
                    "raw_payload": {"freshrss_id": "entry/new-1"},
                }
            ],
            {"status": "ok", "cursor_advance_safe": True, "next_cursor_id": "entry/new-1"},
        ),
    )

    report = execute_world_intelligence_cn_wire_collect(
        db_path,
        since_hours=24,
        now="2026-04-19T10:05:00Z",
    )

    assert report["status"] == "ok"
    assert (
        get_world_intel_source_state(
            db_path,
            source_name="cn_wire",
            state_key="freshrss_last_cursor",
        )
        == "entry/new-1"
    )


def test_execute_world_intelligence_cn_wire_collect_does_not_persist_unsafe_cursor(
    tmp_path,
    monkeypatch,
):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_WIRE_PROVIDER", "freshrss")

    monkeypatch.setattr(
        "services.app.world_intelligence_cn_wire.resolve_freshrss_config",
        lambda: {
            "base_url": "https://rss.test",
            "user": "u",
            "password": "p",
            "category_label": "情报源",
        },
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_cn_wire.fetch_freshrss_intel_items",
        lambda **kwargs: (
            [
                {
                    "source_item_id": "wi-1",
                    "source_type": "cn_wire",
                    "title_original": "增量新闻",
                    "snippet_original": "正文",
                    "url": "https://example.com/intel-1",
                    "publisher": "来源",
                    "language": "zh",
                    "published_at": "2026-04-19T10:00:00Z",
                    "fetched_at": "2026-04-19T10:05:00Z",
                    "raw_payload": {"freshrss_id": "entry/new-1"},
                }
            ],
            {
                "status": "cursor_gap_detected",
                "cursor_advance_safe": False,
                "next_cursor_id": "entry/new-1",
            },
        ),
    )

    report = execute_world_intelligence_cn_wire_collect(
        db_path,
        since_hours=24,
        now="2026-04-19T10:05:00Z",
    )

    assert report["status"] == "ok"
    assert (
        get_world_intel_source_state(
            db_path,
            source_name="cn_wire",
            state_key="freshrss_last_cursor",
        )
        is None
    )


def test_execute_world_intelligence_cn_hotlist_collect_uses_dailyhot_provider(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_BASE_URL", "https://dailyhot.example/api")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "thepaper,weibo")
    monkeypatch.delenv("WORLD_INTEL_CN_HOTLIST_FIXTURE", raising=False)

    seen_urls: list[str] = []

    def _http_get(url: str, *, timeout: float) -> dict[str, object]:
        seen_urls.append(url)
        if url.endswith("/thepaper"):
            return {
                "name": "thepaper",
                "title": "澎湃新闻",
                "type": "热榜",
                "description": "澎湃热榜",
                "fromCache": False,
                "updateTime": "2026-04-16 12:00:00",
                "data": [
                    {
                        "id": "paper-1",
                        "title": "广州发布楼市新政",
                        "desc": "限购政策出现调整",
                        "hot": 91342,
                        "timestamp": 1776331200,
                        "url": "https://www.thepaper.cn/newsDetail_forward_1",
                        "mobileUrl": "https://m.thepaper.cn/newsDetail_forward_1",
                    }
                ],
            }
        if url == "https://weibo.com/ajax/side/hotSearch":
            return {
                "ok": 1,
                "data": {
                    "realtime": [
                        {
                            "realpos": 9,
                            "word": "广州楼市新政",
                            "word_scheme": "#广州楼市新政#",
                            "note": "广州楼市新政",
                            "num": 512000,
                        }
                    ]
                },
            }
        raise AssertionError(f"unexpected url: {url}")

    report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:05:00Z",
        http_get=_http_get,
    )
    items = list_frontdoor_hotlist_items(db_path)

    assert report["status"] == "ok"
    assert report["inserted_raw_count"] == 2
    assert report["query_results"][0]["mode"] == "dailyhot"
    assert report["query_results"][0]["site_reports"][0]["site"] == "thepaper"
    assert report["query_results"][0]["site_reports"][1]["site"] == "weibo"
    assert len(items) == 2
    assert {item["source_name"] for item in items} == {"cn_hotlist"}
    assert items[0]["raw_payload"]["platform"] in {"thepaper", "weibo"}
    assert items[0]["raw_payload"]["hotlist_title"]
    assert seen_urls == [
        "https://dailyhot.example/api/thepaper",
        "https://weibo.com/ajax/side/hotSearch",
    ]


def test_execute_world_intelligence_cn_hotlist_collect_falls_back_to_dailyhot_weibo_when_direct_fails(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_BASE_URL", "https://dailyhot.example/api")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "weibo")
    monkeypatch.delenv("WORLD_INTEL_CN_HOTLIST_FIXTURE", raising=False)

    seen_urls: list[str] = []

    def _http_get(url: str, *, timeout: float) -> dict[str, object]:
        seen_urls.append(url)
        if url == "https://weibo.com/ajax/side/hotSearch":
            raise RuntimeError("weibo_ajax_blocked")
        if url.endswith("/weibo"):
            return {
                "name": "weibo",
                "title": "微博",
                "type": "热搜榜",
                "description": "微博热搜",
                "fromCache": True,
                "updateTime": "2026-04-16 12:01:00",
                "data": [
                    {
                        "id": "wb-9",
                        "title": "广州楼市新政",
                        "desc": "#广州楼市新政#",
                        "hot": 512000,
                        "timestamp": 1776331260,
                        "url": "https://s.weibo.com/weibo?q=%E5%B9%BF%E5%B7%9E%E6%A5%BC%E5%B8%82%E6%96%B0%E6%94%BF",
                        "mobileUrl": "https://m.weibo.cn/search?containerid=100103type%3D1%26q%3D%E5%B9%BF%E5%B7%9E%E6%A5%BC%E5%B8%82%E6%96%B0%E6%94%BF",
                    }
                ],
            }
        raise AssertionError(f"unexpected url: {url}")

    report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:05:00Z",
        http_get=_http_get,
    )
    items = list_frontdoor_hotlist_items(db_path)

    assert report["status"] == "ok"
    assert report["inserted_raw_count"] == 1
    assert len(items) == 1
    assert items[0]["raw_payload"]["platform"] == "weibo"
    assert seen_urls == [
        "https://weibo.com/ajax/side/hotSearch",
        "https://dailyhot.example/api/weibo",
    ]


def test_execute_world_intelligence_cn_hotlist_collect_skips_dailyhot_when_all_sites_fail(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_BASE_URL", "https://dailyhot.example/api")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "thepaper")
    monkeypatch.delenv("WORLD_INTEL_CN_HOTLIST_FIXTURE", raising=False)

    def _http_get(url: str, *, timeout: float) -> dict[str, object]:
        raise RuntimeError("dailyhot_unreachable")

    report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:05:00Z",
        http_get=_http_get,
    )

    assert report["status"] == "degraded_source"
    assert report["raw_item_count"] == 0
    assert report["query_results"][0]["mode"] == "dailyhot"
    assert report["query_results"][0]["site_reports"][0]["status"] == "failed"


def test_execute_world_intelligence_cn_hotlist_collect_accepts_dailyhot_millisecond_timestamps(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_BASE_URL", "https://dailyhot.example/api")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "qq-news")
    monkeypatch.delenv("WORLD_INTEL_CN_HOTLIST_FIXTURE", raising=False)

    def _http_get(url: str, *, timeout: float) -> dict[str, object]:
        return {
            "name": "qq-news",
            "title": "腾讯新闻",
            "type": "热点榜",
            "description": "腾讯新闻热点榜",
            "fromCache": False,
            "updateTime": "2026-04-16 12:10:00",
            "data": [
                {
                    "id": "qq-1",
                    "title": "广州发布楼市新政",
                    "desc": "限购政策出现调整",
                    "hot": 91342,
                    "timestamp": 1776331200000,
                    "url": "https://news.qq.com/rain/a/20260416A00001",
                    "mobileUrl": "https://view.inews.qq.com/a/20260416A00001",
                }
            ],
        }

    report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:15:00Z",
        http_get=_http_get,
    )
    items = list_frontdoor_hotlist_items(db_path)

    assert report["status"] == "ok"
    assert report["inserted_raw_count"] == 1
    assert len(items) == 1
    assert items[0]["published_at"] == "2026-04-16T09:20:00Z"


def test_execute_world_intelligence_cn_hotlist_collect_falls_back_from_unrealistic_dailyhot_timestamp(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_BASE_URL", "https://dailyhot.example/api")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "toutiao")
    monkeypatch.delenv("WORLD_INTEL_CN_HOTLIST_FIXTURE", raising=False)

    def _http_get(url: str, *, timeout: float) -> dict[str, object]:
        return {
            "name": "toutiao",
            "title": "今日头条",
            "type": "热榜",
            "description": "今日头条热榜",
            "fromCache": False,
            "updateTime": "2026-04-16 12:10:00",
            "data": [
                {
                    "id": "tt-1",
                    "title": "广州发布楼市新政",
                    "desc": "限购政策出现调整",
                    "hot": 99123,
                    "timestamp": 7629295029332410000,
                    "url": "https://www.toutiao.com/trending/123",
                    "mobileUrl": "https://m.toutiao.com/trending/123",
                }
            ],
        }

    report = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-16T12:15:00Z",
        http_get=_http_get,
    )
    items = list_frontdoor_hotlist_items(db_path)

    assert report["status"] == "ok"
    assert report["inserted_raw_count"] == 1
    assert len(items) == 1
    assert items[0]["published_at"] == "2026-04-16T12:15:00Z"  # clamped to fetched_at (update_time had TZ ambiguity)
