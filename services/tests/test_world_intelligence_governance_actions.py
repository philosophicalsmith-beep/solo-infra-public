from __future__ import annotations

import sqlite3

import pytest

from services.app.world_intelligence_governance_suggestions import record_governance_suggestion
from services.app.world_intelligence_ingest import init_world_intelligence_tables

from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def _seed_governance_preview_fixture(db_path: str) -> str:
    init_world_intelligence_tables(db_path)
    candidate_id = "cand-governance-1"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-source", title_cn="美国与欧盟就 AI 治理举行会谈", main_category="科技")
        _insert_event(conn, event_id="wi-target", title_cn="欧美 AI 治理会谈进入新阶段", main_category="科技")
        _insert_event(conn, event_id="wi-relink-source", title_cn="欧美 AI 治理会谈后续声明", main_category="科技")
        _insert_event(conn, event_id="wi-relink-target", title_cn="欧美 AI 治理长期谈判", main_category="科技")
        _insert_event(conn, event_id="wi-split", title_cn="中东谈判与能源价格同时变化", main_category="国际")
        _insert_event(conn, event_id="wi-reclassify", title_cn="本地产业政策更新", main_category="社会")
        _insert_source(conn, "wi-source", "https://example.com/source-1")
        _insert_source(conn, "wi-target", "https://example.com/target-1", publisher="AP")
        _insert_source(conn, "wi-relink-source", "https://example.com/relink-source-1")
        _insert_source(conn, "wi-relink-target", "https://example.com/relink-target-1", publisher="AP")
        _insert_source(conn, "wi-split", "https://example.com/split-1", publisher="AFP")
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original,
                summary_cn, source_count, sources_json, published_at, continuity_state,
                material_update_reason, importance_judgement, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "upd-split-1",
                "wi-split",
                "story-wi-split",
                "increment",
                "能源价格单独上涨",
                "Energy prices rise",
                "能源价格因外部因素上涨，适合拆分为独立事件。",
                1,
                "[]",
                "2026-04-29T09:00:00Z",
                "continuing",
                "new_material",
                "medium",
                "2026-04-29T09:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate_id,
                "wi-source",
                "wi-target",
                0.91,
                '{"reason":"same actors and topic"}',
                "open",
                "2026-04-29T09:10:00Z",
                "2026-04-29T09:10:00Z",
            ),
        )
        conn.commit()
    record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id=candidate_id,
        recommended_action="merge",
        reason="同主体同议题，建议合并。",
        generator="test",
        input_payload={"candidate_id": candidate_id},
    )
    return candidate_id


def _seed_redirect_target_fixture(db_path: str) -> None:
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-redirect-source", title_cn="新事件需要合并", main_category="国际")
        _insert_event(
            conn,
            event_id="wi-redirect-old",
            title_cn="旧 canonical 事件",
            main_category="国际",
            merged_into_event_id="wi-redirect-active",
            governance_state="merged",
        )
        _insert_event(conn, event_id="wi-redirect-active", title_cn="活跃 canonical 事件", main_category="国际")
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0 WHERE event_id = 'wi-redirect-old'"
        )
        conn.execute(
            "UPDATE world_intel_events SET event_version = 7 WHERE event_id = 'wi-redirect-active'"
        )
        conn.commit()


def test_world_intelligence_governance_action_schema_is_discoverable_and_stable():
    from services.app.world_intelligence_governance_actions import build_world_intelligence_governance_action_schema

    schema = build_world_intelligence_governance_action_schema()

    assert schema["contract_name"] == "preview_world_intelligence_governance_actions_v1"
    assert schema["schema_version"] == "1.0"
    assert schema["risk_level"] == "L2"
    assert schema["mode"] == "preview_only_schema"
    assert schema["write_mode"] == "no_write"
    assert schema["allowed_action_types"] == ["merge", "relink_as_increment", "split", "reclassify"]
    assert schema["invalid_aliases"]["relink"]["suggested_action_type"] == "relink_as_increment"
    assert schema["invalid_aliases"]["follow_event"]["reason"] == "follow_event is a feedback_type, not a governance action_type"
    assert schema["invalid_aliases"]["merge_into"]["suggested_action_type"] == "merge"
    relink_schema = schema["per_action_type"]["relink_as_increment"]
    assert {
        "source_event_id",
        "target_event_id",
        "expected_source_version|expected_event_version",
        "expected_target_version",
        "reason",
        "operator_note",
    } <= set(relink_schema["required_fields"])
    assert "expected_canonical_target_version" in schema["per_action_type"]["merge"]["optional_fields"]
    assert "expected_canonical_target_version" in relink_schema["optional_fields"]
    assert any("伊朗局势主线的增量新闻" in item.get("scenario", "") for item in relink_schema["examples"])


def test_preview_merge_redirect_reports_canonical_target_version(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_redirect_target_fixture(db_path)

    payload = preview_world_intelligence_governance_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-redirect-source",
                "target_event_id": "wi-redirect-old",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "旧 target 已重定向",
                "operator_note": "需要 canonical target version",
            }
        ],
    )

    item = payload["items"][0]
    assert item["status"] == "conflict"
    assert item["reason"] == "canonical_target_redirect_requires_repreview"
    assert item["target_resolution"]["canonical_event_id"] == "wi-redirect-active"
    assert item["target_resolution"]["canonical_version"] == 7
    assert item["expected_impact"]["canonical_event_id"] == "wi-redirect-active"
    assert item["current_canonical_target_version"] == 7
    assert item["retry_action"]["expected_canonical_target_version"] == 7


def test_preview_relink_allows_inactive_terminal_target(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-increment", title_cn="战争新进展", main_category="国际")
        _insert_event(conn, event_id="wi-main", title_cn="战争长期主线", main_category="国际")
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, merged_into_event_id = '' WHERE event_id = 'wi-main'"
        )
        conn.commit()

    payload = preview_world_intelligence_governance_actions(
        db_path,
        actions=[
            {
                "action_type": "relink_as_increment",
                "source_event_id": "wi-increment",
                "target_event_id": "wi-main",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "持续事件增量",
                "operator_note": "挂到长期主线但不重新前台激活",
            }
        ],
    )

    item = payload["items"][0]
    assert item["status"] == "ready"
    assert item["target_resolution"]["inactive_terminal_allowed"] is True
    assert item["expected_impact"]["increment_update_target_event_ids"] == ["wi-main"]


def test_preview_world_intelligence_governance_actions_covers_four_action_types_and_is_read_only(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)
    with sqlite3.connect(db_path) as conn:
        correction_count_before = conn.execute("SELECT COUNT(*) FROM world_intel_manual_corrections").fetchone()[0]
        event_count_before = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]

    payload = preview_world_intelligence_governance_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-source",
                "target_event_id": "wi-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "重复事件",
                "operator_note": "确认来源和标题高度重合",
            },
            {
                "action_type": "relink_as_increment",
                "source_event_id": "wi-source",
                "target_event_id": "wi-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "更像同一线程增量",
                "operator_note": "保留为 target 的时间线更新",
            },
            {
                "action_type": "split",
                "event_id": "wi-split",
                "expected_event_version": 1,
                "new_title_cn": "能源价格单独上涨",
                "update_id": "upd-split-1",
                "reason": "混合事件需要拆分",
                "operator_note": "以增量更新作为新事件种子",
            },
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "new_importance": "medium",
                "reason": "原分类过泛",
                "operator_note": "按产业政策影响归入经济",
            },
        ],
        actor="workflow",
        reason="preview only",
    )

    assert payload["status"] == "ok"
    assert payload["action_schema"]["allowed_action_types"] == ["merge", "relink_as_increment", "split", "reclassify"]
    assert payload["action_count"] == 4
    assert payload["summary"]["ready_count"] == 4
    assert {item["action_type"] for item in payload["items"]} == {
        "merge",
        "relink_as_increment",
        "split",
        "reclassify",
    }
    merge = payload["items"][0]
    assert merge["source_event"]["event_id"] == "wi-source"
    assert merge["target_event"]["event_id"] == "wi-target"
    assert merge["version_check"]["source"]["expected_event_version"] == 1
    assert merge["expected_impact"]["merged_event_ids"] == ["wi-source"]
    assert merge["evidence"]["sources"]
    assert merge["evidence"]["duplicate_candidates"]
    assert merge["evidence"]["governance_suggestions"]
    split = payload["items"][2]
    assert split["expected_impact"]["new_event_count"] == 1
    reclassify = payload["items"][3]
    assert reclassify["expected_impact"]["classification_changes"]["category"] == {
        "old": "社会",
        "new": "经济",
    }

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM world_intel_manual_corrections").fetchone()[0] == correction_count_before
        assert conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0] == event_count_before


def test_preview_world_intelligence_governance_actions_reports_invalid_and_version_conflict(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)

    payload = preview_world_intelligence_governance_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-source",
                "target_event_id": "wi-target",
                "expected_event_version": 99,
                "expected_target_version": 1,
                "reason": "stale view",
                "operator_note": "should conflict",
            },
            {
                "action_type": "relink_as_increment",
                "source_event_id": "wi-relink-source",
                "target_event_id": "wi-relink-target",
                "expected_event_version": 1,
                "reason": "missing target version",
                "operator_note": "invalid",
            },
            {
                "action_type": "split",
                "event_id": "wi-split",
                "expected_event_version": 1,
                "reason": "missing title",
                "operator_note": "invalid",
            },
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "reason": "missing change",
                "operator_note": "invalid",
            },
        ],
    )

    assert payload["status"] == "ok"
    assert payload["summary"]["conflict_count"] == 1
    assert payload["summary"]["invalid_count"] == 3
    assert payload["items"][0]["status"] == "conflict"
    assert payload["items"][0]["reason"] == "source_event_version_mismatch"
    assert payload["items"][1]["reason"] == "expected_target_version_required"
    assert payload["items"][2]["reason"] == "new_title_cn_required"
    assert payload["items"][3]["reason"] == "classification_change_required"


def test_preview_world_intelligence_governance_actions_does_not_create_missing_db(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = tmp_path / "missing.db"

    payload = preview_world_intelligence_governance_actions(
        str(db_path),
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "a",
                "target_event_id": "b",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "test",
                "operator_note": "test",
            }
        ],
    )

    assert payload["status"] == "unavailable"
    assert payload["reason"] == "db_not_found"
    assert not db_path.exists()


def test_preview_world_intelligence_governance_actions_reports_invalid_alias_with_schema_hint(tmp_path):
    from services.app.world_intelligence_governance_actions import preview_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)

    payload = preview_world_intelligence_governance_actions(
        db_path,
        actions=[
            {
                "action_type": "relink",
                "source_event_id": "wi-relink-source",
                "target_event_id": "wi-relink-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "alias should be rejected",
                "operator_note": "preview only",
            }
        ],
    )

    assert payload["status"] == "ok"
    assert payload["summary"]["invalid_count"] == 1
    assert payload["summary"]["db_write_count"] == 0
    item = payload["items"][0]
    assert item["status"] == "invalid"
    assert item["reason"] == "unsupported_action_type"
    assert item["unsupported_action_hint"]["suggested_action_type"] == "relink_as_increment"
    assert "relink_as_increment" in item["action_schema"]["allowed_action_types"]
    assert payload["action_schema"]["invalid_aliases"]["relink"]["suggested_action_type"] == "relink_as_increment"


def test_execute_world_intelligence_governance_actions_applies_four_actions_and_records_receipt(tmp_path):
    from services.app.world_intelligence_governance_actions import (
        execute_approved_world_intelligence_governance_actions,
        inspect_world_intelligence_governance_action_receipts,
    )

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)

    approved_actions = [
        {
            "action_type": "merge",
            "source_event_id": "wi-source",
            "target_event_id": "wi-target",
            "expected_event_version": 1,
            "expected_target_version": 1,
            "reason": "重复事件",
            "operator_note": "确认合并",
        },
        {
            "action_type": "relink_as_increment",
            "source_event_id": "wi-relink-source",
            "target_event_id": "wi-relink-target",
            "expected_event_version": 1,
            "expected_target_version": 1,
            "reason": "增量更新",
            "operator_note": "挂接到主线程",
        },
        {
            "action_type": "split",
            "event_id": "wi-split",
            "expected_event_version": 1,
            "new_title_cn": "能源价格单独上涨",
            "update_id": "upd-split-1",
            "reason": "混合事件拆分",
            "operator_note": "单独保留能源事件",
        },
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "new_importance": "medium",
            "reason": "分类调整",
            "operator_note": "产业政策归入经济",
        },
    ]
    payload = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-001",
        reviewed_by="workflow",
        reason="user approved governance corrections",
        actions=approved_actions,
    )

    assert payload["status"] == "ok"
    assert payload["risk_tier"] == "L2"
    assert payload["request_id"] == "gov-001"
    assert payload["summary"] == {"action_count": 4, "success_count": 4, "failed_count": 0}
    assert len(payload["action_results"]) == 4
    assert {"wi-source", "wi-target", "wi-relink-source", "wi-relink-target", "wi-split", "wi-reclassify"} <= set(
        payload["affected_event_ids"]
    )
    assert payload["receipt"]["status"] == "ok"
    assert payload["receipt"]["request_id"] == "gov-001"
    assert payload["receipt"]["risk_tier"] == "L2"
    assert payload["action_results"][0]["before"]["source_event"]["event_id"] == "wi-source"
    assert payload["action_results"][0]["action_id"]
    assert payload["action_results"][0]["risk_tier"] == "L2"
    assert payload["action_results"][0]["result"]["status"] == "ok"
    assert payload["action_results"][0]["resolved_duplicate_candidate_count"] == 1
    assert payload["action_results"][0]["resolved_duplicate_candidate_ids"] == ["cand-governance-1"]
    assert payload["action_results"][0]["result"]["resolved_duplicate_candidate_count"] == 1
    assert payload["action_results"][0]["after"]["events"]

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-source'").fetchone()[0] == "wi-target"
        assert conn.execute("SELECT merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-relink-source'").fetchone()[0] == "wi-relink-target"
        assert conn.execute("SELECT main_category FROM world_intel_events WHERE event_id = 'wi-reclassify'").fetchone()[0] == "经济"
        assert conn.execute("SELECT COUNT(*) FROM world_intel_events WHERE title_cn = '能源价格单独上涨'").fetchone()[0] == 1
        assert conn.execute("SELECT status FROM world_intel_governance_action_receipts WHERE request_id = 'gov-001'").fetchone()[0] == "ok"
        assert conn.execute("SELECT status FROM world_intel_duplicate_candidates WHERE candidate_id = 'cand-governance-1'").fetchone()[0] == "resolved"

    replay = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-001",
        reviewed_by="workflow",
        reason="user approved governance corrections",
        actions=approved_actions,
    )
    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["receipt_id"] == payload["receipt"]["receipt_id"]
    assert replay["action_results"][0]["resolved_duplicate_candidate_ids"] == ["cand-governance-1"]

    inspected = inspect_world_intelligence_governance_action_receipts(db_path, request_id="gov-001")
    assert inspected["status"] == "ok"
    assert inspected["count"] == 1
    assert inspected["items"][0]["request_id"] == "gov-001"


def test_execute_world_intelligence_governance_actions_passes_canonical_target_version(tmp_path):
    from services.app.world_intelligence_governance_actions import execute_approved_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_redirect_target_fixture(db_path)

    payload = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-redirect-ok",
        reviewed_by="workflow",
        reason="approved redirected canonical target",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-redirect-source",
                "target_event_id": "wi-redirect-old",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "expected_canonical_target_version": 7,
                "reason": "旧 target 已重定向",
                "operator_note": "已确认 canonical target version",
            }
        ],
    )

    assert payload["status"] == "ok"
    assert payload["summary"] == {"action_count": 1, "success_count": 1, "failed_count": 0}
    assert payload["action_results"][0]["status"] == "applied"
    assert payload["action_results"][0]["result"]["target_event_id"] == "wi-redirect-active"
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-redirect-source'"
        ).fetchone()[0] == "wi-redirect-active"


def test_execute_world_intelligence_governance_actions_refreshes_same_request_target_version_drift(tmp_path):
    from services.app.world_intelligence_governance_actions import execute_approved_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-source-a", title_cn="同目标来源 A", main_category="国际")
        _insert_event(conn, event_id="wi-source-b", title_cn="同目标来源 B", main_category="国际")
        _insert_event(conn, event_id="wi-shared-target", title_cn="共同目标", main_category="国际")
        conn.commit()

    payload = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-same-target-refresh",
        reviewed_by="workflow",
        reason="merge several duplicates into one target",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-source-a",
                "target_event_id": "wi-shared-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "重复事件 A",
                "operator_note": "合并到共同目标",
            },
            {
                "action_type": "merge",
                "source_event_id": "wi-source-b",
                "target_event_id": "wi-shared-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "重复事件 B",
                "operator_note": "同批继续合并到共同目标",
            },
        ],
    )

    assert payload["status"] == "ok"
    assert payload["summary"] == {"action_count": 2, "success_count": 2, "failed_count": 0}
    assert payload["action_results"][1]["version_refreshed"] is True
    assert payload["action_results"][1]["old_expected_version"] == 1
    assert payload["action_results"][1]["new_expected_version"] == 2
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-source-a'"
        ).fetchone()[0] == "wi-shared-target"
        assert conn.execute(
            "SELECT merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-source-b'"
        ).fetchone()[0] == "wi-shared-target"


def test_execute_world_intelligence_governance_actions_reports_retry_action_for_external_version_drift(tmp_path):
    from services.app.world_intelligence_governance_actions import execute_approved_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-drift-source", title_cn="漂移来源", main_category="国际")
        _insert_event(conn, event_id="wi-drift-target", title_cn="漂移目标", main_category="国际")
        conn.execute("UPDATE world_intel_events SET event_version = 3 WHERE event_id = 'wi-drift-target'")
        conn.commit()

    payload = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-external-drift",
        reviewed_by="workflow",
        reason="stale preview should produce retry action",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-drift-source",
                "target_event_id": "wi-drift-target",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "reason": "重复事件",
                "operator_note": "target version stale",
            }
        ],
    )

    result = payload["action_results"][0]
    assert payload["status"] == "partial"
    assert payload["summary"]["version_conflict_count"] == 1
    assert payload["summary"]["retryable_conflict_count"] == 1
    assert result["status"] == "failed"
    assert result["reason"] == "target_event_version_mismatch"
    assert result["current_source_version"] == 1
    assert result["current_target_version"] == 3
    assert result["retry_action"]["expected_target_version"] == 3
    assert result["retry_action"]["expected_event_version"] == 1
    assert result["retry_recommendation"] == "refresh_versions_and_repreview_before_execute"


def test_execute_world_intelligence_governance_actions_supports_partial_success(tmp_path):
    from services.app.world_intelligence_governance_actions import execute_approved_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)

    payload = execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-partial",
        reviewed_by="workflow",
        reason="user approved one valid correction",
        actions=[
            {
                "action_type": "reclassify",
                "event_id": "wi-reclassify",
                "expected_event_version": 1,
                "new_category": "经济",
                "reason": "分类调整",
                "operator_note": "valid",
            },
            {
                "action_type": "split",
                "event_id": "wi-split",
                "expected_event_version": 1,
                "reason": "缺少标题",
                "operator_note": "invalid",
            },
        ],
    )

    assert payload["status"] == "partial"
    assert payload["summary"] == {"action_count": 2, "success_count": 1, "failed_count": 1}
    assert payload["action_results"][0]["status"] == "applied"
    assert payload["action_results"][1]["status"] == "failed"
    assert payload["action_results"][1]["action_id"]
    assert payload["action_results"][1]["risk_tier"] == "L2"
    assert payload["action_results"][1]["reason"] == "new_title_cn_required"


def test_execute_world_intelligence_governance_actions_keeps_pending_receipt_if_mutation_fails(tmp_path, monkeypatch):
    from services.app import world_intelligence_governance_actions as actions_module

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)

    approved_actions = [
        {
            "action_type": "reclassify",
            "event_id": "wi-reclassify",
            "expected_event_version": 1,
            "new_category": "经济",
            "reason": "分类调整",
            "operator_note": "valid",
        }
    ]

    def _raise_after_pending_receipt(*args, **kwargs):
        raise RuntimeError("simulated mutation failure")

    monkeypatch.setattr(actions_module, "_execute_ready_action", _raise_after_pending_receipt)

    with pytest.raises(RuntimeError, match="simulated mutation failure"):
        actions_module.execute_approved_world_intelligence_governance_actions(
            db_path,
            request_id="gov-pending",
            reviewed_by="workflow",
            reason="user approved correction",
            actions=approved_actions,
        )

    inspected = actions_module.inspect_world_intelligence_governance_action_receipts(db_path, request_id="gov-pending")
    assert inspected["status"] == "ok"
    assert inspected["count"] == 1
    assert inspected["items"][0]["status"] == "pending"
    assert inspected["items"][0]["summary"] == {"action_count": 1, "success_count": 0, "failed_count": 0}
    assert inspected["items"][0]["action_results"] == []

    replay = actions_module.execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-pending",
        reviewed_by="workflow",
        reason="user approved correction",
        actions=approved_actions,
    )
    assert replay["idempotent_replay"] is True
    assert replay["status"] == "pending"


def test_execute_world_intelligence_governance_actions_rejects_missing_approval_fields(tmp_path):
    from services.app.world_intelligence_governance_actions import execute_approved_world_intelligence_governance_actions

    db_path = str(tmp_path / "fact.db")
    _seed_governance_preview_fixture(db_path)
    action = {
        "action_type": "reclassify",
        "event_id": "wi-reclassify",
        "expected_event_version": 1,
        "new_category": "经济",
        "reason": "分类调整",
        "operator_note": "valid",
    }

    assert execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="",
        reviewed_by="workflow",
        reason="approved",
        actions=[action],
    )["reason"] == "request_id_required"
    assert execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-missing-reviewer",
        reviewed_by="",
        reason="approved",
        actions=[action],
    )["reason"] == "reviewed_by_required"
    assert execute_approved_world_intelligence_governance_actions(
        db_path,
        request_id="gov-missing-reason",
        reviewed_by="workflow",
        reason="",
        actions=[action],
    )["reason"] == "reason_required"
