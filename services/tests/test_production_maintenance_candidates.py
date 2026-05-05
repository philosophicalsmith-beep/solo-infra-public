from __future__ import annotations

import sqlite3

from knowledge_base.store import init_db as init_knowledge_db
from knowledge_base.store import upsert_knowledge_object, upsert_registered_view

from services.app.knowledge.frontdoor import build_knowledge_maintenance_candidates_bundle
from services.app.world_intelligence_frontdoor import (
    build_world_intelligence_maintenance_candidates_bundle,
)
from services.app.world_intelligence_governance_suggestions import record_governance_suggestion
from services.app.world_intelligence_ingest import init_world_intelligence_tables

from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def test_world_intelligence_maintenance_candidates_missing_db_is_unavailable_and_read_only(tmp_path):
    db_path = tmp_path / "missing.fact.db"

    payload = build_world_intelligence_maintenance_candidates_bundle(str(db_path), limit=3)

    assert payload["status"] == "unavailable"
    assert payload["reason"] == "world_intelligence_db_not_initialized"
    assert payload["surface"] == "world_intelligence_maintenance_candidates"
    assert payload["duplicate_candidates_open"] == []
    assert db_path.exists() is False


def test_world_intelligence_maintenance_candidates_empty_db_is_degraded_without_creating_schema(tmp_path):
    db_path = tmp_path / "empty.fact.db"
    sqlite3.connect(db_path).close()

    payload = build_world_intelligence_maintenance_candidates_bundle(str(db_path), limit=3)

    assert payload["status"] == "degraded"
    assert payload["reason"] == "world_intelligence_schema_not_ready"
    with sqlite3.connect(db_path) as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert tables == []


def test_world_intelligence_maintenance_candidates_bundle_returns_live_candidates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        recent_seen_at = "2026-04-28T10:00:00Z"
        _insert_event(
            conn,
            event_id="wi-watch",
            title_cn="国际社会关注简讯",
            main_category="社会",
            source_count=1,
            last_seen_at=recent_seen_at,
            last_material_update_at=recent_seen_at,
        )
        _insert_event(
            conn,
            event_id="wi-follow",
            title_cn="持续关注事件",
            main_category="国际",
            source_count=8,
            last_seen_at=recent_seen_at,
            last_material_update_at=recent_seen_at,
        )
        _insert_event(
            conn,
            event_id="wi-dup-a",
            title_cn="美国与欧盟举行会谈",
            main_category="国际",
            source_count=2,
            last_seen_at=recent_seen_at,
            last_material_update_at=recent_seen_at,
        )
        _insert_event(
            conn,
            event_id="wi-dup-b",
            title_cn="美国与欧盟举行会谈（更新）",
            main_category="国际",
            source_count=2,
            last_seen_at=recent_seen_at,
            last_material_update_at=recent_seen_at,
        )
        _insert_source(conn, "wi-watch", "https://example.com/watch")
        _insert_source(conn, "wi-follow", "https://example.com/follow-1")
        _insert_source(conn, "wi-follow", "https://example.com/follow-2", publisher="AP")
        _insert_source(conn, "wi-follow", "https://example.com/follow-3", publisher="AFP")
        _insert_source(conn, "wi-follow", "https://example.com/follow-4", publisher="Bloomberg")
        _insert_source(conn, "wi-follow", "https://example.com/follow-5", publisher="BBC")
        _insert_source(conn, "wi-follow", "https://example.com/follow-6", publisher="CNN")
        _insert_source(conn, "wi-follow", "https://example.com/follow-7", publisher="WSJ")
        _insert_source(conn, "wi-dup-a", "https://example.com/dup-a")
        _insert_source(conn, "wi-dup-b", "https://example.com/dup-b")
        conn.execute(
            """
            UPDATE world_intel_events
            SET importance_judgement = 'low',
                rough_authority_count = 0,
                summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并进入维护候选视图。'
            WHERE event_id = 'wi-watch'
            """
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET read_state = 'read',
                summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并进入维护候选视图。'
            WHERE event_id = 'wi-follow'
            """
        )
        conn.execute(
            """
            UPDATE world_intel_events
            SET summary_cn = '这是一条足够长的中文摘要，用于通过本地化校验并进入维护候选视图。'
            WHERE event_id IN ('wi-dup-a', 'wi-dup-b')
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cand-live-1",
                "wi-dup-b",
                "wi-dup-a",
                0.92,
                '{"reason":"title overlap"}',
                "open",
                "2026-04-28T10:00:00Z",
                "2026-04-28T10:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status, attempt_count,
                next_retry_at, cooldown_until, claimed_by, claimed_at, last_error, idempotency_key,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, '{}', ?, 1, '', '', '', '', ?, '', ?, ?)
            """,
            (
                "job-pending",
                "governance",
                "story-wi-watch",
                "wi-watch",
                "pending",
                "",
                "2026-04-28T10:01:00Z",
                "2026-04-28T10:01:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status, attempt_count,
                next_retry_at, cooldown_until, claimed_by, claimed_at, last_error, idempotency_key,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, '{}', ?, 2, '', '', '', '', ?, '', ?, ?)
            """,
            (
                "job-failed",
                "governance",
                "story-wi-dup-a",
                "wi-dup-a",
                "failed",
                "temporary failure",
                "2026-04-28T10:02:00Z",
                "2026-04-28T10:02:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status, attempt_count,
                next_retry_at, cooldown_until, claimed_by, claimed_at, last_error, idempotency_key,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, '{}', ?, 3, '', '', '', '', ?, '', ?, ?)
            """,
            (
                "job-dead",
                "governance",
                "story-wi-follow",
                "wi-follow",
                "dead_letter",
                "needs manual review",
                "2026-04-28T10:03:00Z",
                "2026-04-28T10:03:00Z",
            ),
        )
        conn.commit()

    record_governance_suggestion(
        db_path,
        subject_type="duplicate_candidate",
        subject_id="cand-live-1",
        recommended_action="merge",
        reason="高相似度重复候选",
        generator="baseline",
        input_payload={"candidate_id": "cand-live-1"},
    )

    payload = build_world_intelligence_maintenance_candidates_bundle(
        db_path,
        limit=5,
        now="2026-04-28T12:00:00Z",
    )

    assert payload["status"] == "ok"
    assert payload["summary"]["duplicate_candidate_count"] == 1
    assert payload["summary"]["suggestion_count"] == 1
    assert payload["summary"]["low_signal_unread_count"] == 1
    assert payload["summary"]["followup_worthy_count"] == 1
    assert payload["worker_backlog"]["failed_count"] == 1
    assert payload["worker_backlog"]["dead_letter_count"] == 1
    assert payload["duplicate_candidates_open"][0]["candidate_id"] == "cand-live-1"
    assert payload["governance_suggestions_suggested"][0]["recommended_action"] == "merge"
    assert payload["low_signal_unread_candidates"][0]["event_id"] == "wi-watch"
    assert payload["followup_worthy_candidates"][0]["event_id"] == "wi-follow"
    assert payload["dead_letter_candidates"][0]["event_id"] == "wi-follow"
    assert payload["recommended_actions"]


def test_world_intelligence_maintenance_candidates_exposes_duplicate_endpoint_merge_state(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        _insert_event(
            conn,
            event_id="wi-merged-source",
            title_cn="已经合并的来源事件",
            merged_into_event_id="wi-canonical",
            governance_state="merged",
        )
        _insert_event(conn, event_id="wi-active-target", title_cn="仍然活跃的目标事件")
        _insert_source(conn, "wi-merged-source", "https://example.com/source")
        _insert_source(conn, "wi-active-target", "https://example.com/target")
        conn.execute(
            """
            INSERT INTO world_intel_duplicate_candidates (
                candidate_id, source_event_id, target_event_id, score, reason_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cand-endpoint-state",
                "wi-merged-source",
                "wi-active-target",
                0.95,
                '{"reason":"already merged endpoint"}',
                "open",
                "2026-04-28T10:00:00Z",
                "2026-04-28T10:00:00Z",
            ),
        )
        conn.commit()

    payload = build_world_intelligence_maintenance_candidates_bundle(
        db_path,
        limit=5,
        now="2026-04-28T12:00:00Z",
    )

    candidate = payload["duplicate_candidates_open"][0]
    assert candidate["candidate_id"] == "cand-endpoint-state"
    assert candidate["source_merged_into"] == "wi-canonical"
    assert candidate["target_merged_into"] == ""
    assert candidate["source_merged_into_event_id"] == "wi-canonical"
    assert candidate["is_zombie_candidate"] is True

    zombie_only = build_world_intelligence_maintenance_candidates_bundle(
        db_path,
        limit=5,
        now="2026-04-28T12:00:00Z",
        zombie_filter="only",
    )
    assert [item["candidate_id"] for item in zombie_only["duplicate_candidates_open"]] == ["cand-endpoint-state"]


def test_knowledge_maintenance_candidates_missing_db_is_unavailable_and_read_only(tmp_path):
    db_path = tmp_path / "missing-knowledge.db"

    payload = build_knowledge_maintenance_candidates_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
    )

    assert payload["status"] == "unavailable"
    assert payload["reason"] == "knowledge_base_not_initialized"
    assert payload["surface"] == "knowledge_maintenance_candidates"
    assert db_path.exists() is False


def test_knowledge_maintenance_candidates_empty_db_is_degraded_without_creating_schema(tmp_path):
    db_path = tmp_path / "empty-knowledge.db"
    sqlite3.connect(db_path).close()

    payload = build_knowledge_maintenance_candidates_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
    )

    assert payload["status"] == "degraded"
    assert payload["reason"] == "knowledge_schema_not_ready"
    with sqlite3.connect(db_path) as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert tables == []


def test_knowledge_maintenance_candidates_bundle_returns_live_candidates(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_knowledge_db(db_path)
    claim_id = upsert_knowledge_object(
        conn,
        object_id="claim-1",
        object_type="claim",
        title="CLI-first 更稳定",
        canonical_text="CLI-first 更稳定。",
        authority_level="compiled",
        confidence="high",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    review_id = upsert_knowledge_object(
        conn,
        object_id="claim-2",
        object_type="claim",
        title="索引还需观察",
        canonical_text="索引还需观察。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-2"}],
        status="review_pending",
    )
    reject_id = upsert_knowledge_object(
        conn,
        object_id="claim-3",
        object_type="claim",
        title="噪声条目",
        canonical_text="噪声条目。",
        authority_level="compiled",
        confidence="low",
        primary_topic="ops",
        source_refs=[{"document_id": "doc-3"}],
        status="rejected",
    )
    conn.execute(
        """
        UPDATE knowledge_objects
        SET governance_status = 'under_review'
        WHERE id = ?
        """,
        (review_id,),
    )
    conn.execute(
        """
        UPDATE knowledge_objects
        SET governance_status = 'rejected', index_sync_status = 'failed'
        WHERE id = ?
        """,
        (reject_id,),
    )
    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, title, route_decision, extract_status, triage_status, write_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "inbox-pending",
            "telegram_note",
            "待处理材料",
            "wiki",
            "done",
            "done",
            "pending",
            "2026-04-28T10:00:00+08:00",
            "2026-04-28T10:00:00+08:00",
        ),
    )
    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, title, route_decision, extract_status, triage_status, write_status, last_error, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "inbox-dead",
            "telegram_note",
            "失败材料",
            "note",
            "done",
            "done",
            "dead_letter",
            "worker failed",
            "2026-04-28T10:01:00+08:00",
            "2026-04-28T10:01:00+08:00",
        ),
    )
    upsert_registered_view(
        conn,
        view_type="wiki_topic",
        generation_params={"topic": "ops"},
        depends_on=["claim-1"],
        dependency_state={"claim-1": "pending"},
        output_path="/tmp/wiki-topic.md",
        allow_auto_refresh=True,
    )
    conn.commit()
    conn.close()

    payload = build_knowledge_maintenance_candidates_bundle(
        runtime_config={"knowledge_base": {"db_path": db_path}},
        limit=5,
    )

    assert payload["status"] == "ok"
    assert payload["summary"]["candidate_count"] >= 1
    assert payload["summary"]["under_review_count"] == 1
    assert payload["summary"]["promotable_count"] >= 1
    assert payload["summary"]["reject_count"] == 1
    assert any(item["knowledge_id"] == claim_id for item in payload["candidate_knowledge_objects"])
    assert any(item["knowledge_id"] == claim_id for item in payload["promotable_candidates"])
    assert any(item["knowledge_id"] == review_id for item in payload["hold_candidates"])
    assert any(item["knowledge_id"] == reject_id for item in payload["reject_candidates"])
    assert payload["processing_backlog"]["dead_letter_count"] == 1
    assert payload["index_health"]["failed_count"] == 1
    assert payload["wiki_health"]["registered_view_count"] == 1
    assert payload["ckr_merge_candidates"]["tool_name"] == "ckr_merge_health_check"
    assert payload["recommended_actions"]
