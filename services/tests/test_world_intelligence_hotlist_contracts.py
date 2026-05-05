import sqlite3

import httpx

from services.app.world_intelligence_cn_hotlist import (
    execute_world_intelligence_cn_hotlist_collect,
    fetch_dailyhot_rows,
    inspect_hotlist_intake_receipts,
    record_hotlist_candidate,
)
from services.app.world_intelligence_hotlist_projection import (
    build_hotlist_projection,
    build_hotlist_radar_pack,
    build_hotlist_status_bundle,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_dailyhot_fetch_errors_are_stable_and_scrubbed():
    def _boom(url: str, *, timeout: float):
        request = httpx.Request("GET", url, headers={"Authorization": "Bearer SECRET"})
        raise httpx.RequestError("failed https://example.test/path?token=SECRET", request=request)

    rows, reports = fetch_dailyhot_rows(http_get=_boom, sites=("thepaper",))

    assert rows == []
    assert reports == [
        {
            "site": "thepaper",
            "status": "failed",
            "message": "upstream_request_error",
            "item_count": 0,
        }
    ]
    serialized = str(reports)
    assert "SECRET" not in serialized
    assert "token" not in serialized
    assert "https://example.test" not in serialized


def test_collect_marks_all_duplicate_snapshot_without_losing_projection(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    rows = [
        {
            "id": "wb-1",
            "url": "https://example.test/hot/1",
            "title": "同一个热点",
            "platform": "weibo",
            "platform_title": "微博",
            "rank": 1,
        }
    ]

    first = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        now="2026-04-30T10:00:00Z",
        fixture_rows=rows,
    )
    second = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        now="2026-04-30T10:05:00Z",
        fixture_rows=rows,
    )
    projection = build_hotlist_projection(db_path, now="2026-04-30T10:06:00Z")

    assert first["status"] == "ok"
    assert second["status"] == "duplicate_snapshot"
    assert projection["status"] == "ok"
    assert projection["summary"]["last_success_status"] == "duplicate_snapshot"
    assert projection["summary"]["display_item_count"] == 1
    assert projection["hotlist_items"][0]["title_original"] == "同一个热点"


def test_dailyhot_partial_failure_gets_stable_status(monkeypatch, tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    monkeypatch.setenv("WORLD_INTEL_CN_HOTLIST_PROVIDER", "dailyhot")
    monkeypatch.setenv("WORLD_INTEL_DAILYHOT_SITES", "thepaper,qq-news")

    def _http_get(url: str, *, timeout: float):
        if url.endswith("/qq-news"):
            raise httpx.RequestError("failed https://example.test/?token=SECRET")
        return {
            "title": "澎湃",
            "data": [
                {
                    "id": "paper-1",
                    "title": "部分成功热点",
                    "url": "https://example.test/paper/1",
                    "rank": 1,
                }
            ],
        }

    result = execute_world_intelligence_cn_hotlist_collect(
        db_path,
        now="2026-04-30T10:00:00Z",
        http_get=_http_get,
    )
    projection = build_hotlist_projection(db_path, now="2026-04-30T10:01:00Z")
    status_bundle = build_hotlist_status_bundle(db_path, now="2026-04-30T10:01:00Z")

    assert result["status"] == "partial_source"
    assert projection["summary"]["source_health"] == "degraded"
    assert projection["summary"]["last_success_status"] == "partial_source"
    assert status_bundle["summary"]["anomaly_count"] == 1
    assert status_bundle["anomalies"][0]["status"] == "partial_source"
    assert "SECRET" not in str(result["query_results"])


def test_hotlist_radar_pack_is_read_only_topic_radar(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        now="2026-04-30T10:00:00Z",
        fixture_rows=[
            {
                "id": "wb-1",
                "url": "https://example.test/weibo/1",
                "title": "跨平台热点",
                "platform": "weibo",
                "platform_title": "微博",
                "rank": 1,
            },
            {
                "id": "tt-1",
                "url": "https://example.test/toutiao/1",
                "title": "跨平台热点",
                "platform": "toutiao",
                "platform_title": "头条",
                "rank": 2,
            },
        ],
    )

    pack = build_hotlist_radar_pack(db_path, now="2026-04-30T10:01:00Z")

    assert pack["contract_name"] == "hotlist_radar_pack_v1"
    assert pack["write_mode"] == "read_only"
    assert pack["suggested_actions"] == ["read", "preview_hotlist_intake"]
    assert "execute_approved_hotlist_intake" not in pack["suggested_actions"]
    assert "save" not in pack["suggested_actions"]
    assert pack["repeated_topics"][0]["title"] == "跨平台热点"
    assert pack["rising_or_cross_platform_items"][0]["platform_spread"]["count"] == 2
    assert pack["radar_items"][0]["safe_actions"] == ["read", "preview_hotlist_intake"]
    assert "writing_decision" in pack["consumption_semantics"]["non_goals"]
    assert "ckr_persistence" in pack["consumption_semantics"]["non_goals"]


def test_record_hotlist_candidate_is_append_only_idempotent_and_inspectable(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    item = {
        "source_platform": "test",
        "source_item_id": "hot-candidate-001",
        "title_original": "测试热点候选",
        "url": "https://example.test/hot-candidate-001",
        "rank": 1,
    }

    first = record_hotlist_candidate(
        db_path,
        request_id="hotlist-candidate-20260504-180000",
        actor="hermes",
        reason="临时保存热点候选",
        item=item,
    )
    replay = record_hotlist_candidate(
        db_path,
        request_id="hotlist-candidate-20260504-180000",
        actor="hermes",
        reason="临时保存热点候选",
        item=item,
    )
    inspected = inspect_hotlist_intake_receipts(
        db_path,
        request_id="hotlist-candidate-20260504-180000",
    )

    assert first["status"] == "ok"
    assert first["contract_name"] == "record_hotlist_candidate_v1"
    assert first["candidate_status"] == "pending_review"
    assert first["quarantine_state"] == "quarantine"
    assert first["summary"]["saved_count"] == 0
    assert first["forbidden_side_effects"] == ["publish", "persist_ckr", "write_article", "execute_governance"]
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["receipt"] == first["receipt"]
    assert inspected["status"] == "ok"
    assert inspected["items"][0]["candidate_id"] == first["candidate_id"]

    with sqlite3.connect(db_path) as conn:
        raw_count = conn.execute("SELECT COUNT(*) FROM world_intel_raw_items").fetchone()[0]
        receipt_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_hotlist_intake_receipts WHERE request_id = ?",
            ("hotlist-candidate-20260504-180000",),
        ).fetchone()[0]

    assert raw_count == 0
    assert receipt_count == 1


def test_record_hotlist_candidate_validates_required_inputs_without_receipt(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    missing_actor = record_hotlist_candidate(
        db_path,
        request_id="hotlist-candidate-20260504-181000",
        actor="",
        reason="临时保存热点候选",
        item={"source_platform": "test", "source_item_id": "hot-1", "title_original": "热点"},
    )
    missing_item = record_hotlist_candidate(
        db_path,
        request_id="hotlist-candidate-20260504-181500",
        actor="hermes",
        reason="临时保存热点候选",
        item={},
    )

    assert missing_actor["status"] == "invalid_input"
    assert missing_actor["reason"] == "actor_required"
    assert missing_actor["summary"]["db_write_count"] == 0
    assert missing_item["status"] == "invalid_input"
    assert missing_item["reason"] == "item_required"

    with sqlite3.connect(db_path) as conn:
        receipt_count = conn.execute("SELECT COUNT(*) FROM world_intel_hotlist_intake_receipts").fetchone()[0]

    assert receipt_count == 0
