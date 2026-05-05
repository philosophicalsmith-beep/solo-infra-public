from __future__ import annotations

import json
import sqlite3

from services.app.world_intelligence_duplicate_candidates import list_world_intel_duplicate_candidates
from services.app.world_intelligence_governance_suggestions import (
    list_governance_suggestions,
    record_governance_suggestion,
)
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables
from services.app.world_intelligence_models import format_dt
from services.app.world_intelligence_read_state import project_frontdoor_state

from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def _seed_pair_with_duplicate_candidate(db_path: str) -> str:
    init_world_intelligence_tables(db_path)
    candidate_id = "cand-batch-1"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-a", title_cn="美国与欧盟就 AI 法案举行会谈", main_category="科技")
        _insert_event(conn, event_id="wi-b", title_cn="美国与欧盟就AI法案举行会谈（更新）", main_category="科技")
        _insert_source(conn, "wi-a", "https://example.com/a1")
        _insert_source(conn, "wi-a", "https://example.com/a2", publisher="AP")
        _insert_source(conn, "wi-b", "https://example.com/b1")
        _insert_source(conn, "wi-b", "https://example.com/b2", publisher="AP")
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate_id,
                "wi-b",
                "wi-a",
                0.93,
                '{"reason":"title overlap"}',
                "open",
                "2026-04-28T10:00:00Z",
                "2026-04-28T10:00:00Z",
            ),
        )
        conn.commit()
    return candidate_id


def _seed_redirect_target_fixture(db_path: str) -> None:
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-batch-source", title_cn="待合并新事件", main_category="国际")
        _insert_event(
            conn,
            event_id="wi-batch-old",
            title_cn="旧主事件",
            main_category="国际",
            merged_into_event_id="wi-batch-active",
            governance_state="merged",
        )
        _insert_event(conn, event_id="wi-batch-active", title_cn="活跃主事件", main_category="国际")
        conn.execute("UPDATE world_intel_events SET active_in_window = 0 WHERE event_id = 'wi-batch-old'")
        conn.execute("UPDATE world_intel_events SET event_version = 9 WHERE event_id = 'wi-batch-active'")
        conn.commit()


def _seed_read_cleanup_candidates(db_path: str) -> dict[str, str]:
    init_world_intelligence_tables(db_path)
    current = format_dt()
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-low",
            title_cn="国际社会关注简讯",
            main_category="社会",
            source_count=1,
            last_seen_at=current,
            last_material_update_at=current,
        )
        _insert_event(
            conn,
            event_id="wi-normal",
            title_cn="欧洲科技监管进展观察",
            main_category="科技",
            source_count=2,
            last_seen_at=current,
            last_material_update_at=current,
        )
        _insert_event(
            conn,
            event_id="wi-follow",
            title_cn="全球供应链风险持续升级",
            main_category="国际",
            source_count=8,
            last_seen_at=current,
            last_material_update_at=current,
        )
        _insert_source(conn, "wi-low", "https://example.com/low-1")
        _insert_source(conn, "wi-normal", "https://example.com/normal-1")
        _insert_source(conn, "wi-normal", "https://example.com/normal-2", publisher="AP")
        _insert_source(conn, "wi-follow", "https://example.com/follow-1")
        _insert_source(conn, "wi-follow", "https://example.com/follow-2", publisher="AP")
        _insert_source(conn, "wi-follow", "https://example.com/follow-3", publisher="AFP")
        _insert_source(conn, "wi-follow", "https://example.com/follow-4", publisher="BBC")
        _insert_source(conn, "wi-follow", "https://example.com/follow-5", publisher="Bloomberg")
        _insert_source(conn, "wi-follow", "https://example.com/follow-6", publisher="CNN")
        _insert_source(conn, "wi-follow", "https://example.com/follow-7", publisher="WSJ")
        conn.execute(
            """
            UPDATE world_intel_events
            SET importance_judgement = 'low',
                rough_authority_count = 0,
                summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并进入低信号维护候选。'
            WHERE event_id = 'wi-low'
            """
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并进入批量已读预演列表。'
            WHERE event_id = 'wi-normal'
            """
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并保留持续关注的重要事件。'
            WHERE event_id = 'wi-follow'
            """
        )
        conn.commit()
    return {"low_signal": "wi-low", "normal": "wi-normal", "followup": "wi-follow"}


def _seed_dated_read_candidates(db_path: str) -> dict[str, str]:
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-apr-30",
            title_cn="4月30日旧事件",
            main_category="国际",
            last_seen_at="2026-04-30T09:00:00Z",
            last_material_update_at="2026-04-30T09:00:00Z",
        )
        _insert_event(
            conn,
            event_id="wi-may-01",
            title_cn="5月1日旧事件",
            main_category="科技",
            last_seen_at="2026-05-01T15:59:00Z",
            last_material_update_at="2026-05-01T15:59:00Z",
        )
        _insert_event(
            conn,
            event_id="wi-may-02",
            title_cn="5月2日新事件",
            main_category="财经",
            last_seen_at="2026-05-02T01:00:00Z",
            last_material_update_at="2026-05-02T01:00:00Z",
        )
        _insert_event(
            conn,
            event_id="wi-read-old",
            title_cn="已读旧事件",
            main_category="国际",
            last_seen_at="2026-04-29T09:00:00Z",
            last_material_update_at="2026-04-29T09:00:00Z",
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET read_state = 'read', attention_state = 'read'
            WHERE event_id = 'wi-read-old'
            """
        )
        conn.commit()
    return {
        "apr_30": "wi-apr-30",
        "may_01": "wi-may-01",
        "may_02": "wi-may-02",
        "read_old": "wi-read-old",
    }


def _seed_many_unread_events(db_path: str, count: int) -> list[str]:
    init_world_intelligence_tables(db_path)
    event_ids: list[str] = []
    with sqlite3.connect(db_path) as conn:
        for index in range(count):
            event_id = f"wi-bulk-{index:03d}"
            event_ids.append(event_id)
            _insert_event(
                conn,
                event_id=event_id,
                title_cn=f"批量未读事件 {index}",
                main_category="科技",
                source_count=1,
                last_seen_at="2026-05-01T00:00:00Z",
                last_material_update_at="2026-05-01T00:00:00Z",
            )
            _insert_source(conn, event_id, f"https://example.com/bulk/{index}")
            conn.execute(
                "UPDATE world_intel_events SET summary_cn = '这是一条足够长的中文摘要，用于批量预览压缩测试。' WHERE event_id = ?",
                (event_id,),
            )
        conn.commit()
    return event_ids


def test_list_world_intelligence_event_ids_defaults_naive_time_to_asia_shanghai(tmp_path):
    from services.app.world_intelligence_batch_actions import list_world_intelligence_event_ids

    db_path = str(tmp_path / "fact.db")
    _seed_dated_read_candidates(db_path)

    payload = list_world_intelligence_event_ids(
        db_path,
        after="2026-05-02T00:00:00",
        state_filter="unread",
        limit=10,
    )

    assert payload["status"] == "ok"
    assert payload["filters"]["timezone"] == "Asia/Shanghai"
    assert payload["filters"]["timezone_applied"] is True
    assert payload["filters"]["after"] == "2026-05-01T16:00:00Z"
    assert "wi-may-02" in payload["event_ids"]


def test_preview_world_intelligence_batch_actions_is_read_only(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    candidate_id = _seed_pair_with_duplicate_candidate(db_path)
    record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id=candidate_id,
        recommended_action="merge",
        reason="高相似度重复候选",
        generator="baseline",
        input_payload={"candidate_id": candidate_id},
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        correction_count_before = conn.execute(
            "SELECT COUNT(*) FROM world_intel_manual_corrections"
        ).fetchone()[0]
        read_state_before = conn.execute(
            "SELECT read_state FROM world_intel_events WHERE event_id = 'wi-a'"
        ).fetchone()[0]

    payload = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {"action_type": "merge", "source_event_id": "wi-b", "target_event_id": "wi-a"},
            {"action_type": "mark_read", "event_id": "wi-a"},
            {"action_type": "resolve_duplicate_candidate", "candidate_id": candidate_id},
            {"action_type": "reject_suggestion", "suggestion_id": list_governance_suggestions(db_path)[0]["suggestion_id"]},
            {"action_type": "accept_suggestion", "suggestion_id": list_governance_suggestions(db_path)[0]["suggestion_id"]},
        ],
        actor="copilot-cli",
        reason="batch triage preview",
        detail_mode="full",
    )

    assert payload["status"] == "ok"
    assert payload["mode"] == "preview"
    assert payload["detail_mode"] == "full"
    assert payload["summary"]["action_count"] == 5
    assert payload["summary"]["ready_count"] == 1
    assert payload["summary"]["blocked_count"] == 4
    assert payload["summary"]["db_write_count"] == 0
    assert payload["items"][1]["status"] == "ready"
    assert {item["reason"] for item in payload["items"] if item["status"] == "blocked"} == {
        "governance_action_requires_governance_lane"
    }

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        correction_count_after = conn.execute(
            "SELECT COUNT(*) FROM world_intel_manual_corrections"
        ).fetchone()[0]
        read_state_after = conn.execute(
            "SELECT read_state FROM world_intel_events WHERE event_id = 'wi-a'"
        ).fetchone()[0]

    assert correction_count_after == correction_count_before
    assert read_state_after == read_state_before


def test_world_intelligence_batch_actions_do_not_create_missing_db_on_preview_or_inspect(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        inspect_world_intelligence_batch_action_receipts,
        preview_world_intelligence_batch_actions,
    )

    db_path = tmp_path / "fact.db"

    preview = preview_world_intelligence_batch_actions(
        str(db_path),
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
        actor="copilot-cli",
        reason="missing db preview",
    )
    inspect = inspect_world_intelligence_batch_action_receipts(str(db_path), request_id="wi-batch-missing-001")

    assert preview["status"] == "unavailable"
    assert preview["reason"] == "world_intelligence_db_not_initialized"
    assert preview["summary"]["db_write_count"] == 0
    assert inspect["status"] == "unavailable"
    assert inspect["reason"] == "world_intelligence_db_not_initialized"
    assert db_path.exists() is False


def test_world_intelligence_batch_actions_leave_empty_db_uninitialized(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        inspect_world_intelligence_batch_action_receipts,
        preview_world_intelligence_batch_actions,
    )

    db_path = tmp_path / "fact.db"
    sqlite3.connect(db_path).close()

    preview = preview_world_intelligence_batch_actions(
        str(db_path),
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
        actor="copilot-cli",
        reason="empty db preview",
    )
    execute = execute_approved_world_intelligence_batch_actions(
        str(db_path),
        request_id="wi-batch-empty-001",
        reviewed_by="copilot-cli",
        reason="empty db execute",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    inspect = inspect_world_intelligence_batch_action_receipts(str(db_path), request_id="wi-batch-empty-001")

    assert preview["status"] == "degraded"
    assert "world_intel_events" in preview["missing_tables"]
    assert execute["status"] == "degraded"
    assert "world_intel_batch_action_receipts" in execute["missing_tables"]
    assert inspect["status"] == "degraded"
    assert inspect["missing_tables"] == ["world_intel_batch_action_receipts"]

    with sqlite3.connect(db_path) as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert tables == []


def test_preview_world_intelligence_batch_actions_defaults_to_compact_without_event_expansion(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_many_unread_events(db_path, 332)

    payload = preview_world_intelligence_batch_actions(
        db_path,
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": event_ids, "limit": 500}],
        actor="hermes",
        reason="compact preview",
    )

    assert payload["status"] == "ok"
    assert payload["detail_mode"] == "compact"
    assert payload["summary"]["ready_count"] == 1
    assert payload["summary"]["affected_event_count"] == 332
    item = payload["items"][0]
    assert item["affected_count"] == 332
    assert item["subject"]["event_id_count"] == 332
    assert "events" not in item["subject"]
    assert len(json.dumps(payload, ensure_ascii=False)) < 20000


def test_preview_world_intelligence_batch_actions_sample_limits_event_details(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_many_unread_events(db_path, 332)

    payload = preview_world_intelligence_batch_actions(
        db_path,
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": event_ids, "limit": 500}],
        actor="hermes",
        reason="sample preview",
        detail_mode="sample",
        sample_limit=3,
    )

    subject = payload["items"][0]["subject"]
    assert payload["detail_mode"] == "sample"
    assert subject["total_count"] == 332
    assert subject["sample_count"] == 3
    assert subject["truncated"] is True
    assert len(subject["events"]) == 3
    assert len(subject["event_ids"]) == 3


def test_preview_world_intelligence_batch_actions_full_preserves_event_details(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_many_unread_events(db_path, 12)

    payload = preview_world_intelligence_batch_actions(
        db_path,
        actions=[{"action_type": "mark_read_by_event_ids", "event_ids": event_ids, "limit": 50}],
        actor="hermes",
        reason="full preview",
        detail_mode="full",
    )

    subject = payload["items"][0]["subject"]
    assert payload["detail_mode"] == "full"
    assert len(subject["events"]) == 12
    assert subject["event_ids"] == event_ids


def test_execute_world_intelligence_batch_actions_writes_and_records_receipt(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        inspect_world_intelligence_batch_action_receipts,
    )

    db_path = str(tmp_path / "fact.db")
    candidate_id = _seed_pair_with_duplicate_candidate(db_path)
    suggestion = record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id=candidate_id,
        recommended_action="merge",
        reason="高相似度重复候选",
        generator="baseline",
        input_payload={"candidate_id": candidate_id},
    )

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-001",
        reviewed_by="codex-cli",
        reason="nightly batch closeout",
        actions=[
            {"action_type": "mark_read", "event_id": "wi-a"},
            {"action_type": "mark_read_by_event_ids", "event_ids": ["wi-b"]},
        ],
    )

    assert payload["status"] == "ok"
    assert payload["mode"] == "execute"
    assert payload["summary"]["success_count"] == 2
    assert payload["receipt"]["request_id"] == "wi-batch-001"
    assert len(payload["items"]) == 2

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        read_state = conn.execute(
            "SELECT read_state, attention_state FROM world_intel_events WHERE event_id = 'wi-a'"
        ).fetchone()
        merged_source = conn.execute(
            "SELECT read_state, attention_state FROM world_intel_events WHERE event_id = 'wi-b'"
        ).fetchone()
        correction_count = conn.execute(
            "SELECT COUNT(*) FROM world_intel_manual_corrections"
        ).fetchone()[0]

    assert project_frontdoor_state({"read_state": read_state[0], "attention_state": read_state[1]}) == "已读"
    assert project_frontdoor_state({"read_state": merged_source[0], "attention_state": merged_source[1]}) == "已读"
    assert correction_count == 0
    assert list_governance_suggestions(db_path, status="suggested")[0]["suggestion_id"] == suggestion["suggestion_id"]

    receipts = inspect_world_intelligence_batch_action_receipts(
        db_path,
        request_id="wi-batch-001",
    )
    assert receipts["status"] == "ok"
    assert receipts["count"] == 1
    assert receipts["items"][0]["request_id"] == "wi-batch-001"
    assert receipts["items"][0]["summary"]["success_count"] == 2


def test_execute_world_intelligence_batch_actions_replays_same_payload_and_rejects_conflict(tmp_path):
    from services.app.world_intelligence_batch_actions import execute_approved_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    _seed_pair_with_duplicate_candidate(db_path)

    first = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-idem-001",
        reviewed_by="codex-cli",
        reason="mark read",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    replay = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-idem-001",
        reviewed_by="codex-cli",
        reason="mark read",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    conflict = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-idem-001",
        reviewed_by="codex-cli",
        reason="different payload",
        actions=[{"action_type": "mark_read", "event_id": "wi-b"}],
    )

    assert first["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["request_id"] == "wi-batch-idem-001"
    assert conflict["status"] == "conflict"
    assert conflict["reason"] == "request_id_conflict"
    assert conflict["idempotent_replay"] is False


def test_execute_world_intelligence_batch_actions_compares_derivable_legacy_receipt(tmp_path):
    from services.app.world_intelligence_batch_actions import execute_approved_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    _seed_pair_with_duplicate_candidate(db_path)
    legacy_payload = {
        "status": "ok",
        "mode": "execute",
        "request_id": "wi-batch-legacy-derivable",
        "reviewed_by": "codex-cli",
        "reason": "legacy request",
        "request": {
            "request_id": "wi-batch-legacy-derivable",
            "reviewed_by": "codex-cli",
            "reason": "legacy request",
            "actions": [{"action_type": "mark_read", "event_id": "wi-a"}],
        },
        "summary": {"action_count": 1, "success_count": 1, "failed_count": 0},
        "receipt": {
            "receipt_id": "receipt-legacy-derivable",
            "request_id": "wi-batch-legacy-derivable",
            "reviewed_by": "codex-cli",
            "reason": "legacy request",
            "executed_at": "2026-05-04T00:00:00Z",
            "status": "ok",
        },
        "items": [],
    }
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_batch_action_receipts (
                receipt_id, request_id, reviewed_by, reason, status,
                action_count, success_count, failed_count, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "receipt-legacy-derivable",
                "wi-batch-legacy-derivable",
                "codex-cli",
                "legacy request",
                "ok",
                1,
                1,
                0,
                "2026-05-04T00:00:00Z",
                json.dumps(legacy_payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()

    replay = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-legacy-derivable",
        reviewed_by="codex-cli",
        reason="legacy request",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    conflict = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-legacy-derivable",
        reviewed_by="codex-cli",
        reason="different request",
        actions=[{"action_type": "mark_read", "event_id": "wi-b"}],
    )

    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["request_id"] == "wi-batch-legacy-derivable"
    assert conflict["status"] == "conflict"
    assert conflict["reason"] == "request_id_conflict"
    assert conflict["idempotent_replay"] is False


def test_execute_world_intelligence_batch_actions_rejects_unverifiable_legacy_receipt(tmp_path):
    from services.app.world_intelligence_batch_actions import execute_approved_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    _seed_pair_with_duplicate_candidate(db_path)
    legacy_payload = {
        "status": "ok",
        "mode": "execute",
        "summary": {"action_count": 1, "success_count": 1, "failed_count": 0},
        "receipt": {
            "receipt_id": "receipt-legacy-unverifiable",
            "request_id": "wi-batch-legacy-unverifiable",
            "reviewed_by": "codex-cli",
            "reason": "old request without request payload",
            "executed_at": "2026-05-04T00:00:00Z",
            "status": "ok",
        },
        "items": [],
    }
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_batch_action_receipts (
                receipt_id, request_id, reviewed_by, reason, status,
                action_count, success_count, failed_count, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "receipt-legacy-unverifiable",
                "wi-batch-legacy-unverifiable",
                "codex-cli",
                "old request without request payload",
                "ok",
                1,
                1,
                0,
                "2026-05-04T00:00:00Z",
                json.dumps(legacy_payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()

    replay = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-legacy-unverifiable",
        reviewed_by="codex-cli",
        reason="different request",
        actions=[{"action_type": "mark_read", "event_id": "wi-b"}],
    )

    assert replay["status"] == "conflict"
    assert replay["reason"] == "legacy_receipt_not_verifiable"
    assert replay["idempotent_replay"] is False


def test_execute_world_intelligence_batch_actions_blocks_merge_in_l1_lane(tmp_path):
    from services.app.world_intelligence_batch_actions import execute_approved_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    _seed_redirect_target_fixture(db_path)

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-canonical-target-20260503-001",
        reviewed_by="tester",
        reason="redirected canonical merge",
        actions=[
            {
                "action_type": "merge",
                "source_event_id": "wi-batch-source",
                "target_event_id": "wi-batch-old",
                "expected_event_version": 1,
                "expected_target_version": 1,
                "expected_canonical_target_version": 9,
            }
        ],
    )

    with sqlite3.connect(db_path) as conn:
        source_row = conn.execute(
            "SELECT active_in_window, merged_into_event_id FROM world_intel_events WHERE event_id = 'wi-batch-source'"
        ).fetchone()

    assert payload["status"] == "blocked"
    assert payload["reason"] == "governance_action_requires_governance_lane"
    assert payload["suggested_tools"] == [
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
    ]
    assert source_row == (1, "")


def test_execute_world_intelligence_batch_actions_rejects_missing_request_id_and_invalid_action(tmp_path):
    from services.app.world_intelligence_batch_actions import execute_approved_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    _seed_pair_with_duplicate_candidate(db_path)

    missing_request = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="",
        reviewed_by="copilot-cli",
        reason="missing request",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    assert missing_request == {"status": "invalid_input", "reason": "request_id_required"}

    invalid_action = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-002",
        reviewed_by="copilot-cli",
        reason="invalid action",
        actions=[{"action_type": "drop_table", "event_id": "wi-a"}],
    )
    assert invalid_action["status"] == "partial"
    assert invalid_action["summary"]["failed_count"] == 1
    assert invalid_action["items"][0]["reason"] == "unsupported_action_type"

    missing_reviewed_by = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-003",
        reviewed_by="",
        reason="missing reviewer",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    assert missing_reviewed_by == {"status": "invalid_input", "reason": "reviewed_by_required"}

    missing_reason = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-004",
        reviewed_by="copilot-cli",
        reason="",
        actions=[{"action_type": "mark_read", "event_id": "wi-a"}],
    )
    assert missing_reason == {"status": "invalid_input", "reason": "reason_required"}

    missing_actions = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-005",
        reviewed_by="copilot-cli",
        reason="empty actions",
        actions=[],
    )
    assert missing_actions == {"status": "invalid_input", "reason": "actions_required"}


def test_preview_world_intelligence_batch_actions_expands_strategy_read_cleanup_candidates(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_read_cleanup_candidates(db_path)

    payload = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {"action_type": "cleanup_low_signal_unread", "limit": 10},
            {
                "action_type": "mark_read_by_event_ids",
                "event_ids": [event_ids["low_signal"], event_ids["followup"], "wi-missing"],
                "limit": 10,
            },
        ],
        actor="codex-cli",
        reason="preview read cleanup",
        detail_mode="full",
    )

    assert payload["status"] == "ok"
    low_signal_subject = payload["items"][0]["subject"]
    explicit_subject = payload["items"][1]["subject"]
    assert low_signal_subject["event_ids"] == [event_ids["low_signal"]]
    assert low_signal_subject["events"][0]["filter_reason"].startswith("low_signal")
    assert explicit_subject["event_ids"] == [event_ids["low_signal"], event_ids["followup"]]
    assert explicit_subject["skipped_events"] == [
        {"event_id": "wi-missing", "filter_reason": "event_not_found"}
    ]


def test_execute_world_intelligence_batch_actions_marks_non_followup_only_and_respects_limit(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        inspect_world_intelligence_batch_action_receipts,
        preview_world_intelligence_batch_actions,
    )

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_read_cleanup_candidates(db_path)

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[{"action_type": "mark_read_except_followup", "limit": 1}],
        actor="codex-cli",
        reason="limit preview",
        detail_mode="full",
    )

    assert preview["items"][0]["status"] == "ready"
    assert preview["items"][0]["subject"]["selected_count"] == 1
    assert preview["items"][0]["subject"]["preserved_followup_events"][0]["event_id"] == event_ids["followup"]

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-read-cleanup-001",
        reviewed_by="codex-cli",
        reason="cleanup unread except followup",
        actions=[{"action_type": "mark_read_except_followup", "limit": 1}],
    )

    assert payload["status"] == "ok"
    assert payload["items"][0]["result"]["marked_count"] == 1

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = dict(
            conn.execute(
                "SELECT event_id, read_state FROM world_intel_events WHERE event_id IN (?, ?, ?)",
                (event_ids["low_signal"], event_ids["normal"], event_ids["followup"]),
            ).fetchall()
        )

    assert rows[event_ids["followup"]] == "unread"
    assert sum(1 for event_id in (event_ids["low_signal"], event_ids["normal"]) if rows[event_id] == "read") == 1

    receipts = inspect_world_intelligence_batch_action_receipts(
        db_path,
        request_id="wi-batch-read-cleanup-001",
    )
    assert receipts["status"] == "ok"
    assert receipts["count"] == 1
    assert receipts["items"][0]["items"][0]["result"]["marked_count"] == 1


def test_list_world_intelligence_event_ids_filters_by_date_and_state(tmp_path):
    from services.app.world_intelligence_batch_actions import list_world_intelligence_event_ids

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_dated_read_candidates(db_path)

    payload = list_world_intelligence_event_ids(
        db_path,
        before="2026-05-01T16:00:00Z",
        state_filter="unread",
        limit=10,
    )

    assert payload["status"] == "ok"
    assert payload["count"] == 2
    assert payload["event_ids"] == [event_ids["may_01"], event_ids["apr_30"]]
    assert payload["items"] == [
        {
            "event_id": event_ids["may_01"],
            "title_cn": "5月1日旧事件",
            "sort_time": "2026-05-01T15:59:00Z",
            "frontdoor_state": "未读",
        },
        {
            "event_id": event_ids["apr_30"],
            "title_cn": "4月30日旧事件",
            "sort_time": "2026-04-30T09:00:00Z",
            "frontdoor_state": "未读",
        },
    ]


def test_list_world_intelligence_event_ids_interprets_naive_bounds_in_requested_timezone(tmp_path):
    from services.app.world_intelligence_batch_actions import list_world_intelligence_event_ids

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_dated_read_candidates(db_path)

    payload = list_world_intelligence_event_ids(
        db_path,
        before="2026-05-02T00:00:00",
        timezone="Asia/Shanghai",
        state_filter="unread",
        limit=10,
    )

    assert payload["status"] == "ok"
    assert payload["filters"]["before"] == "2026-05-01T16:00:00Z"
    assert payload["filters"]["timezone"] == "Asia/Shanghai"
    assert payload["event_ids"] == [event_ids["may_01"], event_ids["apr_30"]]


def test_list_world_intelligence_event_titles_returns_minimal_page_for_duplicate_patrol(tmp_path):
    from services.app.world_intelligence_batch_actions import list_world_intelligence_event_titles

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_dated_read_candidates(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET title_original = 'Trump says new EU auto tariff is coming',
                importance_judgement = 'critical'
            WHERE event_id = ?
            """,
            (event_ids["apr_30"],),
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET title_original = 'Trump announces 25 percent tariff on EU cars',
                importance_judgement = 'medium'
            WHERE event_id = ?
            """,
            (event_ids["may_01"],),
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET title_original = 'Asia markets open higher',
                importance_judgement = 'low'
            WHERE event_id = ?
            """,
            (event_ids["may_02"],),
        )
        conn.commit()

    payload = list_world_intelligence_event_titles(
        db_path,
        state_filter="unread",
        sort_by="importance",
        limit=2,
        offset=0,
    )

    assert payload["status"] == "ok"
    assert payload["count"] == 2
    assert payload["filters"] == {
        "state_filter": "unread",
        "sort_by": "importance",
        "category_filter": "",
        "source_filter": "",
        "importance_filter": "",
        "attention_tier_filter": "",
        "limit": 2,
        "offset": 0,
    }
    assert payload["items"] == [
        {
            "event_id": event_ids["apr_30"],
            "title_cn": "4月30日旧事件",
            "title_original": "Trump says new EU auto tariff is coming",
            "sort_time": "2026-04-30T09:00:00Z",
            "frontdoor_state": "未读",
        },
        {
            "event_id": event_ids["may_01"],
            "title_cn": "5月1日旧事件",
            "title_original": "Trump announces 25 percent tariff on EU cars",
            "sort_time": "2026-05-01T15:59:00Z",
            "frontdoor_state": "未读",
        },
    ]


def test_mark_read_by_event_ids_can_expand_before_filter(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        preview_world_intelligence_batch_actions,
    )

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_dated_read_candidates(db_path)

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {
                "action_type": "mark_read_by_event_ids",
                "before": "2026-05-01T16:00:00Z",
                "limit": 10,
            }
        ],
        actor="hermes",
        reason="date closeout preview",
        detail_mode="full",
    )

    assert preview["status"] == "ok"
    assert preview["items"][0]["status"] == "ready"
    assert preview["items"][0]["subject"]["selection_mode"] == "time_filter"
    assert preview["items"][0]["subject"]["event_ids"] == [event_ids["may_01"], event_ids["apr_30"]]
    assert preview["items"][0]["subject"]["selected_count"] == 2

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-before-20260502-001",
        reviewed_by="hermes",
        reason="mark all unread before May 2 Hong Kong date",
        actions=[
            {
                "action_type": "mark_read_by_event_ids",
                "before": "2026-05-01T16:00:00Z",
                "limit": 10,
            }
        ],
    )

    assert payload["status"] == "ok"
    assert payload["items"][0]["result"]["marked_event_ids"] == [event_ids["may_01"], event_ids["apr_30"]]
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = dict(conn.execute("SELECT event_id, read_state FROM world_intel_events").fetchall())

    assert rows[event_ids["apr_30"]] == "read"
    assert rows[event_ids["may_01"]] == "read"
    assert rows[event_ids["may_02"]] == "unread"
    assert rows[event_ids["read_old"]] == "read"


def test_mark_read_by_event_ids_time_filter_accepts_timezone(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    event_ids = _seed_dated_read_candidates(db_path)

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {
                "action_type": "mark_read_by_event_ids",
                "before": "2026-05-02T00:00:00",
                "timezone": "Asia/Shanghai",
                "limit": 10,
            }
        ],
        actor="hermes",
        reason="date closeout preview",
        detail_mode="full",
    )

    assert preview["status"] == "ok"
    subject = preview["items"][0]["subject"]
    assert subject["before"] == "2026-05-01T16:00:00Z"
    assert subject["timezone"] == "Asia/Shanghai"
    assert subject["event_ids"] == [event_ids["may_01"], event_ids["apr_30"]]


def test_execute_world_intelligence_batch_actions_blocks_governance_actions_without_receipt(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        inspect_world_intelligence_batch_action_receipts,
        preview_world_intelligence_batch_actions,
    )

    db_path = str(tmp_path / "fact.db")
    candidate_id = _seed_pair_with_duplicate_candidate(db_path)
    suggestion = record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id=candidate_id,
        recommended_action="merge",
        reason="高相似度重复候选",
        generator="baseline",
        input_payload={"candidate_id": candidate_id},
    )

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {"action_type": "resolve_duplicate_candidate", "candidate_id": candidate_id},
            {"action_type": "accept_suggestion", "suggestion_id": suggestion["suggestion_id"]},
        ],
        actor="codex-cli",
        reason="governance action preview",
        detail_mode="full",
    )

    assert preview["status"] == "ok"
    assert preview["summary"]["ready_count"] == 0
    assert preview["summary"]["blocked_count"] == 2
    assert [item["reason"] for item in preview["items"]] == [
        "governance_action_requires_governance_lane",
        "governance_action_requires_governance_lane",
    ]
    assert preview["items"][0]["suggested_tools"] == [
        "preview_world_intelligence_governance_actions",
        "execute_approved_world_intelligence_governance_actions",
    ]

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-accept-001",
        reviewed_by="codex-cli",
        reason="resolve duplicate without merge",
        actions=[
            {"action_type": "resolve_duplicate_candidate", "candidate_id": candidate_id},
            {"action_type": "accept_suggestion", "suggestion_id": suggestion["suggestion_id"]},
        ],
    )

    assert payload["status"] == "blocked"
    assert payload["reason"] == "governance_action_requires_governance_lane"
    assert payload["governance_action_types"] == ["accept_suggestion", "resolve_duplicate_candidate"]

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        duplicate_status = conn.execute(
            "SELECT status FROM world_intel_duplicate_candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()[0]
        suggestion_status = conn.execute(
            "SELECT status FROM world_intel_governance_suggestions WHERE suggestion_id = ?",
            (suggestion["suggestion_id"],),
        ).fetchone()[0]

    assert duplicate_status == "open"
    assert suggestion_status == "suggested"
    assert list_world_intel_duplicate_candidates(db_path, status="open")[0]["candidate_id"] == candidate_id
    assert list_governance_suggestions(db_path, status="suggested")[0]["suggestion_id"] == suggestion["suggestion_id"]

    replay = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-accept-001",
        reviewed_by="codex-cli",
        reason="resolve duplicate without merge",
        actions=[
            {"action_type": "resolve_duplicate_candidate", "candidate_id": candidate_id},
            {"action_type": "accept_suggestion", "suggestion_id": suggestion["suggestion_id"]},
        ],
    )
    assert replay["status"] == "blocked"
    assert replay["reason"] == "governance_action_requires_governance_lane"

    receipts = inspect_world_intelligence_batch_action_receipts(
        db_path,
        request_id="wi-batch-accept-001",
    )
    assert receipts["status"] == "ok"
    assert receipts["count"] == 0


def test_mark_unread_by_event_ids_preview_and_execute(tmp_path):
    from services.app.world_intelligence_batch_actions import (
        execute_approved_world_intelligence_batch_actions,
        inspect_world_intelligence_batch_action_receipts,
        preview_world_intelligence_batch_actions,
    )
    from services.app.world_intelligence_read_state import mark_event_read

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-ready", title_cn="已读事件1", main_category="科技",
                       source_count=1, last_seen_at=format_dt(), last_material_update_at=format_dt())
        _insert_event(conn, event_id="wi-unread", title_cn="未读事件1", main_category="国际",
                       source_count=1, last_seen_at=format_dt(), last_material_update_at=format_dt())
        _insert_source(conn, "wi-ready", "https://example.com/ready")
        _insert_source(conn, "wi-unread", "https://example.com/unread")
        conn.execute(
            "UPDATE world_intel_events SET summary_cn = '足够长的中文摘要用于通过校验。' WHERE event_id = 'wi-ready'"
        )
        conn.execute(
            "UPDATE world_intel_events SET summary_cn = '足够长的中文摘要用于通过校验。' WHERE event_id = 'wi-unread'"
        )

    mark_event_read(db_path, event_id="wi-ready")

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {
                "action_type": "mark_unread_by_event_ids",
                "event_ids": ["wi-ready", "wi-unread", "wi-missing"],
                "limit": 10,
            },
        ],
        actor="codex-cli",
        reason="preview unread",
        detail_mode="full",
    )

    assert preview["status"] == "ok"
    subject = preview["items"][0]["subject"]
    assert subject["event_ids"] == ["wi-ready"]
    assert subject["selected_count"] == 1
    assert subject["events"][0]["event_id"] == "wi-ready"
    assert {"event_id": "wi-unread", "filter_reason": "already_unread"} in subject["skipped_events"]
    assert {"event_id": "wi-missing", "filter_reason": "event_not_found"} in subject["skipped_events"]

    payload = execute_approved_world_intelligence_batch_actions(
        db_path,
        request_id="wi-batch-unread-001",
        reviewed_by="codex-cli",
        reason="restore unread",
        actions=[{"action_type": "mark_unread_by_event_ids", "event_ids": ["wi-ready"], "limit": 10}],
    )

    assert payload["status"] == "ok"
    assert payload["items"][0]["status"] == "applied"
    assert payload["items"][0]["result"]["marked_count"] == 1

    receipts = inspect_world_intelligence_batch_action_receipts(
        db_path,
        request_id="wi-batch-unread-001",
    )
    assert receipts["status"] == "ok"
    assert receipts["count"] == 1

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT read_state, attention_state FROM world_intel_events WHERE event_id = ?",
            ("wi-ready",),
        ).fetchone()
    assert row[0] == "unread"
    assert row[1] == "fresh"


def test_mark_unread_by_event_ids_time_filter_preview(tmp_path):
    from services.app.world_intelligence_batch_actions import preview_world_intelligence_batch_actions

    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-old", title_cn="旧已读事件", main_category="经济",
                       source_count=1, last_seen_at="2026-04-01T00:00:00Z", last_material_update_at="2026-04-01T00:00:00Z")
        _insert_source(conn, "wi-old", "https://example.com/old")
        conn.execute(
            "UPDATE world_intel_events SET summary_cn = '足够长的中文摘要。', read_state = 'read', attention_state = 'settled' WHERE event_id = 'wi-old'"
        )

    preview = preview_world_intelligence_batch_actions(
        db_path,
        actions=[
            {
                "action_type": "mark_unread_by_event_ids",
                "before": "",
                "after": "2026-04-01T00:00:00Z",
                "state_filter": "read",
                "limit": 10,
            },
        ],
        actor="codex-cli",
        reason="time filter preview",
        detail_mode="full",
    )

    assert preview["status"] == "ok"
    subject = preview["items"][0]["subject"]
    assert subject["selected_count"] >= 1
    assert "wi-old" in subject["event_ids"]
