"""Fact store tests."""

from pathlib import Path
import sqlite3

import pytest

from solo_agent.core.fact_store import (
    build_event_cluster_eval_sample,
    get_daily_batch_run_audit,
    get_shadow_daily_commit_run_audit,
    get_shadow_daily_serial_run_audit,
    get_daily_window_run_audit,
    get_event_settlement_run_audit,
    get_event_resolver_run_audit,
    get_cluster_run_audit,
    get_failed_archive_exports,
    get_ingested_article,
    get_recent_ingested_articles,
    get_shadow_relation_llm_run_audit,
    get_shadow_relation_run_audit,
    get_soft_merge_judgement_run_audit,
    get_soft_merge_near_miss_run_audit,
    get_soft_merge_run_audit,
    list_recent_daily_batch_runs,
    list_recent_shadow_daily_commit_runs,
    list_pending_parent_kb_reconciliations,
    list_recent_shadow_daily_serial_runs,
    list_recent_daily_window_runs,
    list_recent_event_settlement_runs,
    list_recent_cluster_runs,
    list_recent_soft_merge_judgement_runs,
    list_recent_soft_merge_near_miss_runs,
    list_recent_soft_merge_runs,
    get_pushed_article_ids,
    has_published_run,
    init_fact_tables,
    list_alerted_unsettled_articles,
    list_control_plane_pending_approval_requests,
    list_control_plane_recovery_required_requests,
    list_control_plane_write_lane_statuses,
    list_control_plane_write_audit_events,
    list_recent_snapshot_runs,
    list_recent_shadow_relation_llm_runs,
    list_recent_shadow_relation_runs,
    mark_event_clusters_alerted,
    mark_event_clusters_pushed,
    mark_event_clusters_settled,
    mark_event_clusters_settled_for_articles,
    mark_articles_alerted,
    mark_articles_settled,
    mark_shadow_daily_commit_publish_result,
    mark_shadow_daily_commit_readback_result,
    mark_shadow_daily_commit_settlement_result,
    mark_shadow_daily_commit_archive_result,
    mark_shadow_daily_commit_kb_result,
    record_ingested_articles,
    record_candidate_articles,
    record_event_clusters,
    record_event_resolver_run_audit,
    record_archive_decisions,
    record_archive_exports,
    record_daily_window_audit,
    record_shadow_daily_commit_run,
    record_shadow_daily_batches,
    record_shadow_daily_serial_run,
    record_control_plane_write_audit_event,
    record_publication,
    record_shadow_event_settlement_plans,
    record_shadow_relation_llm_judgements,
    record_shadow_relation_judgements,
    record_shadow_soft_merge_groups,
    record_shadow_soft_merge_judgements,
    record_shadow_soft_merge_near_misses,
    get_snapshot_run_audit,
)
from solo_agent.core.fact_store_schema import FACT_STORE_SCHEMA_VERSION


def test_record_publication_marks_run_and_articles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_publication(db_path, "run-1", "daily-briefing", ["a1", "a2"])

    assert has_published_run(db_path, "run-1") is True
    assert get_pushed_article_ids(db_path) == {"a1", "a2"}


def test_init_fact_tables_records_schema_version(tmp_path):
    db_path = str(tmp_path / "fact.db")

    init_fact_tables(db_path)

    with sqlite3.connect(Path(db_path)) as conn:
        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("solo_agent.fact_store",),
        ).fetchone()

    assert row is not None
    assert row[0] == FACT_STORE_SCHEMA_VERSION


def test_init_fact_tables_applies_runtime_sqlite_pragmas(tmp_path):
    db_path = str(tmp_path / "fact.db")

    init_fact_tables(db_path)

    with sqlite3.connect(Path(db_path)) as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]

    assert journal_mode == "wal"
    assert busy_timeout == 5000


def test_control_plane_write_audit_events_can_be_recorded_and_listed(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_control_plane_write_audit_event(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        event_type="approval_verdict",
        request_id="req-1",
        record_status="approved",
        payload={
            "contract_name": "control_plane_parent_side_effect_approval_verdict_v1",
            "request_id": "req-1",
            "verdict": "approved",
        },
    )

    items = list_control_plane_write_audit_events(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        limit=5,
    )

    assert len(items) == 1
    assert items[0]["event_type"] == "approval_verdict"
    assert items[0]["record_status"] == "approved"
    assert items[0]["payload"]["request_id"] == "req-1"


def test_control_plane_write_lane_statuses_derive_current_request_state(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_control_plane_write_audit_event(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        event_type="approval_request",
        request_id="req-1",
        record_status="requested",
        payload={"request_id": "req-1", "requested_side_effects": ["publish"]},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        event_type="approval_verdict",
        request_id="req-1",
        record_status="approved",
        payload={"request_id": "req-1", "verdict": "approved", "approved_side_effects": ["publish"]},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        event_type="execution_lease",
        request_id="req-1",
        lease_id="lease-1",
        record_status="active",
        payload={"request_id": "req-1", "lease_id": "lease-1", "lease_status": "active"},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="parent_side_effects",
        parent_run_id="parent-run-1",
        event_type="recovery_action",
        request_id="req-1",
        lease_id="lease-1",
        record_status="recovery_pending",
        payload={"request_id": "req-1", "recovery_status": "recovery_pending", "reason": "partial_execution"},
    )

    statuses = list_control_plane_write_lane_statuses(db_path, lane="parent_side_effects", limit=10)
    pending = list_control_plane_pending_approval_requests(db_path, lane="parent_side_effects", limit=10)
    recovery_queue = list_control_plane_recovery_required_requests(db_path, lane="parent_side_effects", limit=10)

    assert len(statuses) == 1
    assert statuses[0]["request_id"] == "req-1"
    assert statuses[0]["request_status"] == "approved"
    assert statuses[0]["lease_status"] == "active"
    assert statuses[0]["execution_status"] == "pending"
    assert statuses[0]["recovery_status"] == "recovery_pending"
    assert statuses[0]["requested_operations"] == ["publish"]
    assert statuses[0]["approved_operations"] == ["publish"]
    assert pending[0]["request_id"] == "req-1"
    assert recovery_queue[0]["request_id"] == "req-1"


def test_control_plane_write_lane_statuses_keep_execution_terminal_even_when_events_share_second(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="approval_request",
        request_id="req-1",
        record_status="requested",
        payload={"request_id": "req-1", "requested_operations": ["apply_inbox_batch"]},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="approval_verdict",
        request_id="req-1",
        record_status="approved",
        payload={"request_id": "req-1", "verdict": "approved", "approved_operations": ["apply_inbox_batch"]},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="execution_lease",
        request_id="req-1",
        lease_id="lease-1",
        record_status="active",
        payload={"request_id": "req-1", "lease_id": "lease-1", "lease_status": "active"},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="execution_receipt",
        request_id="req-1",
        lease_id="lease-1",
        execution_id="exec-1",
        record_status="applied",
        payload={
            "request_id": "req-1",
            "lease_id": "lease-1",
            "execution_id": "exec-1",
            "execution_status": "applied",
            "applied_operations": ["apply_inbox_batch"],
        },
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="lease_transition",
        request_id="req-1",
        lease_id="lease-1",
        record_status="consumed",
        payload={"request_id": "req-1", "lease_id": "lease-1", "next_status": "consumed"},
    )
    record_control_plane_write_audit_event(
        db_path,
        lane="taskforge_inbox_batch",
        parent_run_id="preview-run-1",
        event_type="recovery_action",
        request_id="req-1",
        lease_id="lease-1",
        record_status="recovery_not_needed",
        payload={"request_id": "req-1", "recovery_status": "recovery_not_needed", "reason": ""},
    )

    statuses = list_control_plane_write_lane_statuses(db_path, lane="taskforge_inbox_batch", limit=10)

    assert len(statuses) == 1
    assert statuses[0]["request_status"] == "executed"
    assert statuses[0]["lease_status"] == "consumed"
    assert statuses[0]["execution_status"] == "applied"


def test_init_fact_tables_rejects_future_schema_version(tmp_path):
    db_path = str(tmp_path / "future-fact.db")

    with sqlite3.connect(Path(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE schema_versions (
                schema_name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO schema_versions (schema_name, version) VALUES (?, ?)",
            ("solo_agent.fact_store", 99),
        )
        conn.commit()

    with pytest.raises(RuntimeError, match="schema version"):
        init_fact_tables(db_path)


def test_get_pushed_article_ids_can_limit_to_recent_days(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_publication(db_path, "run-1", "daily-briefing", ["recent", "old"])

    with sqlite3.connect(Path(db_path)) as conn:
        conn.execute(
            "UPDATE pushed_articles SET pushed_at = datetime('now', '-10 days') WHERE article_id = 'old'"
        )
        conn.commit()

    assert get_pushed_article_ids(db_path, recent_days=7) == {"recent"}


def test_archive_decisions_and_exports_are_persisted(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_archive_decisions(
        db_path,
        "run-1",
        [
            {
                "article_id": "a1",
                "decision": "archived",
                "archive_reason": "high_score",
                "score": 88,
                "ai_category": "AI",
                "representative_id": "",
            }
        ],
    )
    record_archive_exports(
        db_path,
        "run-1",
        [
            {
                "article_id": "a1",
                "staging_path": "/tmp/a1.md",
                "status": "exported",
                "payload": {"title": "测试文章"},
                "error_message": "",
            }
        ],
    )

    with sqlite3.connect(Path(db_path)) as conn:
        decision = conn.execute(
            "SELECT decision, archive_reason FROM archive_decisions WHERE run_id = 'run-1' AND article_id = 'a1'"
        ).fetchone()
        export = conn.execute(
            "SELECT status FROM archive_exports WHERE run_id = 'run-1' AND article_id = 'a1'"
        ).fetchone()

    assert decision == ("archived", "high_score")
    assert export == ("exported",)


def test_get_failed_archive_exports_returns_payloads(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_archive_exports(
        db_path,
        "run-2",
        [
            {
                "article_id": "a9",
                "staging_path": "/tmp/a9.md",
                "status": "failed",
                "payload": {"article_id": "a9", "title": "待重放文章"},
                "error_message": "permission denied",
            }
        ],
    )

    failed = get_failed_archive_exports(db_path, run_id="run-2")

    assert len(failed) == 1
    assert failed[0]["article_id"] == "a9"
    assert failed[0]["payload"]["title"] == "待重放文章"


def test_daily_window_audit_can_be_recorded_and_loaded(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_daily_window_audit(
        db_path,
        "run-window",
        "daily-briefing",
        {
            "selected_batch_index": 1,
            "window_article_count": 200,
            "deduped_window_article_count": 180,
            "candidate_article_count": 50,
            "window_event_count": 120,
            "candidate_event_count": 50,
            "events_outside_candidate_count": 70,
            "alerted_unsettled_article_count": 13,
            "alerted_unsettled_event_count": 9,
            "alerted_candidate_event_count": 2,
            "alerted_outside_candidate_event_count": 7,
            "max_article_budget": 50,
            "events": [
                {
                    "event_id": "event-001",
                    "event_title": "事件1",
                    "representative_article_id": "a1",
                    "cluster_size": 3,
                    "has_alerted_member": True,
                    "in_candidate_set": False,
                    "excluded_reason": "outside_article_budget",
                }
            ],
        },
    )

    recent = list_recent_daily_window_runs(db_path, limit=5)
    audit = get_daily_window_run_audit(db_path, "run-window")

    assert recent[0]["run_id"] == "run-window"
    assert recent[0]["selected_batch_index"] == 1
    assert recent[0]["window_article_count"] == 200
    assert audit is not None
    assert audit["selected_batch_index"] == 1
    assert audit["window_event_count"] == 120
    assert audit["alerted_outside_candidate_event_count"] == 7
    assert audit["events"][0]["event_id"] == "event-001"
    assert audit["events"][0]["has_alerted_member"] is True
    assert audit["events"][0]["in_candidate_set"] is False


def test_shadow_daily_batch_audit_can_be_recorded_and_loaded(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_batches(
        db_path,
        "run-batch",
        "daily-briefing",
        [
            {
                "batch_index": 1,
                "event_count": 2,
                "alerted_event_count": 1,
                "first_published": 200,
                "last_published": 150,
                "events": [
                    {
                        "batch_position": 1,
                        "event_id": "event-001",
                        "event_title": "事件1",
                        "representative_article_id": "a1",
                        "cluster_size": 3,
                        "has_alerted_member": True,
                        "published": 200,
                    },
                    {
                        "batch_position": 2,
                        "event_id": "event-002",
                        "event_title": "事件2",
                        "representative_article_id": "a2",
                        "cluster_size": 1,
                        "has_alerted_member": False,
                        "published": 150,
                    },
                ],
            },
            {
                "batch_index": 2,
                "event_count": 1,
                "alerted_event_count": 0,
                "first_published": 120,
                "last_published": 120,
                "events": [
                    {
                        "batch_position": 1,
                        "event_id": "event-003",
                        "event_title": "事件3",
                        "representative_article_id": "a3",
                        "cluster_size": 2,
                        "has_alerted_member": False,
                        "published": 120,
                    }
                ],
            },
        ],
        batch_size=2,
        selected_batch_index=2,
    )

    recent = list_recent_daily_batch_runs(db_path, limit=5)
    audit = get_daily_batch_run_audit(db_path, "run-batch")

    assert recent[0]["run_id"] == "run-batch"
    assert recent[0]["selected_batch_index"] == 2
    assert recent[0]["planned_batch_count"] == 2
    assert recent[0]["deferred_event_count"] == 1
    assert audit is not None
    assert audit["selected_batch_index"] == 2
    assert audit["window_event_count"] == 3
    assert audit["current_batch_event_count"] == 2
    assert audit["batches"][0]["batch_index"] == 1
    assert audit["batches"][0]["events"][0]["event_id"] == "event-001"
    assert audit["batches"][0]["events"][0]["has_alerted_member"] is True


def test_record_ingested_articles_persists_shadow_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_ingested_articles(
        db_path,
        "run-1",
        "urgent-scan",
        [
            {
                "id": "a1",
                "title": "测试文章",
                "url": "https://example.com/a1",
                "source": "源A",
                "published": 123,
                "content": "正文",
            }
        ],
    )

    article = get_ingested_article(db_path, "a1")

    assert article is not None
    assert article["title"] == "测试文章"
    assert article["first_seen_run_id"] == "run-1"
    assert article["last_seen_skill"] == "urgent-scan"
    assert article["payload"]["content"] == "正文"


def test_mark_ingested_articles_alerted_and_settled(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_ingested_articles(
        db_path,
        "run-2",
        "daily-briefing",
        [{"id": "a1", "title": "测试文章", "url": "https://example.com/a1", "source": "源A", "published": 123}],
    )

    mark_articles_alerted(db_path, "run-2", "daily-briefing", ["a1"])
    mark_articles_settled(db_path, "run-2", "daily-briefing", ["a1"])
    record_publication(db_path, "run-2", "daily-briefing", ["a1"])

    article = get_ingested_article(db_path, "a1")
    assert article is not None
    assert article["alerted_at"]
    assert article["settled_at"]


def test_mark_event_clusters_settled_for_articles_marks_selected_cluster(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_event_clusters(
        db_path,
        "run-cluster",
        "daily-briefing",
        [
            {
                "event_id": "event-1",
                "title": "苹果年龄验证",
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "苹果年龄验证", "published": 1},
                    {"article_id": "a2", "role": "duplicate", "title": "Apple age checks", "published": 1},
                ],
            },
            {
                "event_id": "event-2",
                "title": "微软暂停招聘",
                "representative_article_id": "b1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "b1", "role": "representative", "title": "微软暂停招聘", "published": 1},
                ],
            },
        ],
    )

    mark_event_clusters_settled_for_articles(db_path, "run-cluster", ["a1", "a2"])

    with sqlite3.connect(Path(db_path)) as conn:
        rows = conn.execute(
            "SELECT event_id, settled_at FROM event_clusters WHERE run_id = 'run-cluster' ORDER BY event_id"
        ).fetchall()

    assert rows[0][0] == "event-1"
    assert rows[0][1] != ""
    assert rows[1][0] == "event-2"
    assert rows[1][1] == ""


def test_get_recent_ingested_articles_can_exclude_settled(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    now_published = 2_000_000_000
    record_ingested_articles(
        db_path,
        "run-3",
        "urgent-scan",
        [
            {"id": "a1", "title": "待结算", "url": "https://example.com/a1", "source": "A", "published": now_published},
            {"id": "a2", "title": "已结算", "url": "https://example.com/a2", "source": "B", "published": now_published},
        ],
    )
    mark_articles_settled(db_path, "run-3", "daily-briefing", ["a2"])

    recent = get_recent_ingested_articles(db_path, since_hours=24, unsettled_only=True)

    ids = {item["id"] for item in recent}
    assert "a1" in ids
    assert "a2" not in ids


def test_snapshot_run_audit_reports_event_counts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_ingested_articles(
        db_path,
        "run-audit",
        "daily-briefing",
        [
            {"id": "a1", "title": "A1", "url": "https://example.com/a1", "source": "A", "published": 2_000_000_000},
            {"id": "a2", "title": "A2", "url": "https://example.com/a2", "source": "A", "published": 2_000_000_000},
        ],
    )
    record_candidate_articles(db_path, "run-audit", "daily-briefing", ["a1", "a2"])
    mark_articles_settled(db_path, "run-audit", "daily-briefing", ["a1", "a2"])
    record_publication(db_path, "run-audit", "daily-briefing", ["a1"])

    audit = get_snapshot_run_audit(db_path, "run-audit")

    assert audit is not None
    assert audit["fetched_count"] == 2
    assert audit["candidate_count"] == 2
    assert audit["settled_count"] == 2
    assert audit["pushed_count"] == 1


def test_list_recent_snapshot_runs_and_alerted_unsettled_articles(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_ingested_articles(
        db_path,
        "run-urgent",
        "urgent-scan",
        [
            {"id": "a1", "title": "白天预警", "url": "https://example.com/a1", "source": "A", "published": 2_000_000_000},
        ],
    )
    record_candidate_articles(db_path, "run-urgent", "urgent-scan", ["a1"])
    mark_articles_alerted(db_path, "run-urgent", "urgent-scan", ["a1"])
    record_publication(db_path, "run-urgent", "urgent-scan", ["a1"])

    runs = list_recent_snapshot_runs(db_path, limit=5)
    backlog = list_alerted_unsettled_articles(db_path, since_hours=24, limit=10)

    assert runs[0]["run_id"] == "run-urgent"
    assert runs[0]["alerted_count"] == 1
    assert runs[0]["candidate_count"] == 1
    assert backlog[0]["article_id"] == "a1"


def test_record_event_clusters_and_cluster_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_event_clusters(
        db_path,
        "run-cluster",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "Apple event",
                "representative_article_id": "a1",
                "event_lifecycle": "new_event",
                "reused_existing_event": False,
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "new_member_count": 2,
                "new_duplicate_member_count": 1,
                "new_incremental_member_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "Apple event", "published": 2_000_000_000, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "duplicate", "title": "Apple event", "published": 1_999_999_999, "title_similarity": 0.98},
                ],
            }
        ],
    )

    runs = list_recent_cluster_runs(db_path, limit=5)
    audit = get_cluster_run_audit(db_path, "run-cluster")

    assert runs[0]["run_id"] == "run-cluster"
    assert runs[0]["cluster_count"] == 1
    assert runs[0]["new_event_count"] == 1
    assert runs[0]["updated_event_count"] == 0
    assert runs[0]["duplicate_count"] == 1
    assert runs[0]["new_member_count"] == 2
    assert runs[0]["new_duplicate_member_count"] == 1
    assert runs[0]["new_incremental_member_count"] == 0
    assert runs[0]["alerted_cluster_count"] == 0
    assert runs[0]["settled_cluster_count"] == 0
    assert runs[0]["pushed_cluster_count"] == 0
    assert runs[0]["candidate_only_cluster_count"] == 1
    assert audit is not None
    assert audit["cluster_count"] == 1
    assert audit["clusters"][0]["event_lifecycle"] == "new_event"
    assert audit["clusters"][0]["reused_existing_event"] is False
    assert audit["clusters"][0]["event_state"] == "candidate"
    assert audit["clusters"][0]["delivery_state"] == "not_pushed"
    assert audit["clusters"][0]["new_member_count"] == 2
    assert audit["clusters"][0]["new_duplicate_member_count"] == 1
    assert audit["clusters"][0]["new_incremental_member_count"] == 0
    assert audit["clusters"][0]["members"][0]["article_id"] == "a1"


def test_record_event_resolver_run_audit_and_readback(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_event_resolver_run_audit(
        db_path,
        "run-resolver",
        "daily-briefing",
        {
            "resolver_mode": "pairwise_llm",
            "fallback_used": False,
            "fallback_reason": "",
            "article_count": 8,
            "candidate_pair_count": 5,
            "llm_pair_count": 4,
            "incremental_merge_count": 2,
            "duplicate_merge_count": 1,
            "output_cluster_count": 5,
        },
    )

    audit = get_event_resolver_run_audit(db_path, "run-resolver")

    assert audit is not None
    assert audit["run_id"] == "run-resolver"
    assert audit["skill"] == "daily-briefing"
    assert audit["resolver_mode"] == "pairwise_llm"
    assert audit["fallback_used"] is False
    assert audit["article_count"] == 8
    assert audit["llm_pair_count"] == 4
    assert audit["incremental_merge_count"] == 2
    assert audit["output_cluster_count"] == 5


def test_mark_event_cluster_statuses(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_event_clusters(
        db_path,
        "run-status",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "Apple event",
                "representative_article_id": "a1",
                "event_lifecycle": "updated_event",
                "reused_existing_event": True,
                "cluster_size": 2,
                "duplicate_count": 1,
                "incremental_count": 0,
                "new_member_count": 1,
                "new_duplicate_member_count": 1,
                "new_incremental_member_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "Apple event", "published": 2_000_000_000, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "duplicate", "title": "Apple event", "published": 1_999_999_999, "title_similarity": 0.98},
                ],
            }
        ],
    )

    mark_event_clusters_alerted(db_path, "run-status", ["a1"])
    mark_event_clusters_pushed(db_path, "run-status", ["a1"])
    mark_event_clusters_settled(db_path, "run-status")

    runs = list_recent_cluster_runs(db_path, limit=5)
    audit = get_cluster_run_audit(db_path, "run-status")

    assert runs[0]["alerted_cluster_count"] == 1
    assert runs[0]["settled_cluster_count"] == 1
    assert runs[0]["pushed_cluster_count"] == 1
    assert runs[0]["new_event_count"] == 0
    assert runs[0]["updated_event_count"] == 1
    assert runs[0]["candidate_only_cluster_count"] == 0
    assert runs[0]["settled_pushed_cluster_count"] == 1
    assert audit is not None
    assert audit["clusters"][0]["event_lifecycle"] == "updated_event"
    assert audit["clusters"][0]["reused_existing_event"] is True
    assert audit["clusters"][0]["event_state"] == "settled"
    assert audit["clusters"][0]["delivery_state"] == "pushed"
    assert audit["clusters"][0]["alerted_at"] != ""
    assert audit["clusters"][0]["settled_at"] != ""
    assert audit["clusters"][0]["pushed_at"] != ""
    assert audit["clusters"][0]["pushed_article_count"] == 1


def test_record_shadow_event_settlement_plans_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_event_settlement_plans(
        db_path,
        "run-settlement",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "event_title": "Apple event",
                "representative_article_id": "a1",
                "cluster_size": 3,
                "settlement_decision": "would_settle",
                "decision_reason": "selected_for_daily_output_incrementals_held",
                "readback_mode": "representative+duplicate",
                "planned_readback_article_count": 2,
                "held_incremental_count": 1,
                "members": [
                    {"article_id": "a1", "member_role": "representative", "title": "Apple 1", "published": 2_000_000_000, "would_settle": True, "would_readback": True, "decision_reason": "follows_event_settlement"},
                    {"article_id": "a2", "member_role": "duplicate", "title": "Apple 2", "published": 1_999_999_999, "would_settle": True, "would_readback": True, "decision_reason": "follows_event_settlement"},
                    {"article_id": "a3", "member_role": "incremental", "title": "Apple 3", "published": 2_000_000_001, "would_settle": True, "would_readback": False, "decision_reason": "incremental_held_for_future_daily"},
                ],
            },
            {
                "event_id": "event-002",
                "event_title": "Other event",
                "representative_article_id": "b1",
                "cluster_size": 1,
                "settlement_decision": "would_skip",
                "decision_reason": "not_selected_for_daily_output",
                "readback_mode": "none",
                "planned_readback_article_count": 0,
                "held_incremental_count": 0,
                "members": [
                    {"article_id": "b1", "member_role": "representative", "title": "Other 1", "published": 1_999_999_998, "would_settle": False, "would_readback": False, "decision_reason": "event_not_selected_for_settlement"},
                ],
            },
        ],
    )

    runs = list_recent_event_settlement_runs(db_path, limit=5)
    audit = get_event_settlement_run_audit(db_path, "run-settlement")

    assert runs[0]["run_id"] == "run-settlement"
    assert runs[0]["planned_event_count"] == 2
    assert runs[0]["would_settle_event_count"] == 1
    assert runs[0]["would_skip_event_count"] == 1
    assert runs[0]["would_readback_article_count"] == 2
    assert runs[0]["incremental_held_count"] == 1
    assert audit is not None
    assert audit["events"][0]["event_id"] == "event-001"
    assert audit["events"][0]["readback_mode"] == "representative+duplicate"
    assert audit["events"][0]["members"][0]["member_role"] == "representative"
    assert audit["events"][1]["settlement_decision"] == "would_skip"
    incremental_member = next(
        member
        for member in audit["events"][0]["members"]
        if member["article_id"] == "a3"
    )
    assert incremental_member["would_settle"] is True
    assert incremental_member["would_readback"] is False


def test_record_shadow_soft_merge_groups_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_soft_merge_groups(
        db_path,
        "run-soft-merge",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "candidate_reason": "shared_anchor_tokens",
                "event_count": 2,
                "candidate_pair_count": 1,
                "max_title_similarity": 0.74,
                "shared_anchor_hints": ["sora", "openai"],
                "members": [
                    {
                        "event_id": "event-001",
                        "event_title": "OpenAI 发布 Sora",
                        "representative_article_id": "a1",
                        "cluster_size": 1,
                        "source_count": 1,
                        "published": 2_000_000_000,
                    },
                    {
                        "event_id": "event-002",
                        "event_title": "Sora 面向更多用户开放",
                        "representative_article_id": "a2",
                        "cluster_size": 1,
                        "source_count": 2,
                        "published": 1_999_999_999,
                    },
                ],
            }
        ],
    )

    runs = list_recent_soft_merge_runs(db_path, limit=5)
    audit = get_soft_merge_run_audit(db_path, "run-soft-merge")

    assert runs[0]["run_id"] == "run-soft-merge"
    assert runs[0]["candidate_group_count"] == 1
    assert runs[0]["candidate_event_count"] == 2
    assert runs[0]["candidate_pair_count"] == 1
    assert runs[0]["largest_group_size"] == 2
    assert audit is not None
    assert audit["groups"][0]["group_id"] == "soft-merge-001"
    assert audit["groups"][0]["shared_anchor_hints"] == ["sora", "openai"]
    assert audit["groups"][0]["members"][0]["event_id"] == "event-001"


def test_record_shadow_soft_merge_judgements_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_soft_merge_judgements(
        db_path,
        "run-soft-merge-judgement",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "group_decision": "needs_review",
                "event_count": 2,
                "pair_count": 1,
                "would_merge_pair_count": 0,
                "keep_separate_pair_count": 0,
                "needs_review_pair_count": 1,
                "pairs": [
                    {
                        "pair_id": "event-001::event-002",
                        "left_event_id": "event-001",
                        "right_event_id": "event-002",
                        "left_event_title": "Apple iPhone launch event",
                        "right_event_title": "Apple iPhone UK age checks",
                        "merge_decision": "needs_review",
                        "decision_reason": "shared_subject_with_diverging_titles",
                        "title_similarity": 0.41,
                        "shared_anchor_hints": ["apple", "iphone"],
                        "embedding_status": "scored",
                        "embedding_model": "Pro/BAAI/bge-m3",
                        "embedding_score": 0.8831,
                        "same_event_recommendation": "same_event_yes",
                        "same_event_reason": "embedding_score_high",
                    }
                ],
            }
        ],
    )

    runs = list_recent_soft_merge_judgement_runs(db_path, limit=5)
    audit = get_soft_merge_judgement_run_audit(db_path, "run-soft-merge-judgement")

    assert runs[0]["run_id"] == "run-soft-merge-judgement"
    assert runs[0]["judged_group_count"] == 1
    assert runs[0]["judged_event_count"] == 2
    assert runs[0]["judged_pair_count"] == 1
    assert runs[0]["needs_review_pair_count"] == 1
    assert audit is not None
    assert audit["groups"][0]["group_id"] == "soft-merge-001"
    assert audit["groups"][0]["group_decision"] == "needs_review"
    assert audit["groups"][0]["pairs"][0]["pair_id"] == "event-001::event-002"
    assert audit["groups"][0]["pairs"][0]["shared_anchor_hints"] == ["apple", "iphone"]
    assert audit["groups"][0]["pairs"][0]["embedding_status"] == "scored"
    assert audit["groups"][0]["pairs"][0]["same_event_recommendation"] == "same_event_yes"
    assert audit["groups"][0]["pairs"][0]["left_event_title"] == "Apple iPhone launch event"
    assert audit["groups"][0]["pairs"][0]["right_event_title"] == "Apple iPhone UK age checks"


def test_soft_merge_judgement_audit_backfills_titles_from_event_clusters(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)
    record_event_clusters(
        db_path,
        "run-soft-merge-backfill",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "Outside Kennedy Center, Jane Fonda and Joan Baez Raise Voices in Protest",
                "representative_article_id": "a1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "t1", "published": 2_000_000_000, "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-002",
                "title": "New York City Ballet Pulls Out of Kennedy Center Performances",
                "representative_article_id": "a2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "a2", "role": "representative", "title": "t2", "published": 1_999_999_999, "title_similarity": 1.0},
                ],
            },
        ],
    )
    record_shadow_soft_merge_judgements(
        db_path,
        "run-soft-merge-backfill",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "group_decision": "keep_separate",
                "event_count": 2,
                "pair_count": 1,
                "would_merge_pair_count": 0,
                "keep_separate_pair_count": 1,
                "needs_review_pair_count": 0,
                "pairs": [
                    {
                        "pair_id": "event-001::event-002",
                        "left_event_id": "event-001",
                        "right_event_id": "event-002",
                        "merge_decision": "keep_separate",
                        "decision_reason": "weak_overlap_only",
                        "title_similarity": 0.28,
                    }
                ],
            }
        ],
    )

    audit = get_soft_merge_judgement_run_audit(db_path, "run-soft-merge-backfill")

    assert audit is not None
    assert audit["groups"][0]["pairs"][0]["left_event_title"] == "Outside Kennedy Center, Jane Fonda and Joan Baez Raise Voices in Protest"
    assert audit["groups"][0]["pairs"][0]["right_event_title"] == "New York City Ballet Pulls Out of Kennedy Center Performances"


def test_record_shadow_soft_merge_near_misses_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_soft_merge_near_misses(
        db_path,
        "run-soft-merge-near-miss",
        "daily-briefing",
        [
            {
                "pair_id": "event-001::event-002",
                "left_event_id": "event-001",
                "right_event_id": "event-002",
                "block_reason": "topic_lane_conflict",
                "title_similarity": 0.71,
                "distinct_shared_anchor_count": 2,
                "substantive_shared_anchor_count": 2,
                "shared_anchor_tokens": ["swift"],
                "shared_focus_hints": ["swift"],
            },
            {
                "pair_id": "event-003::event-004",
                "left_event_id": "event-003",
                "right_event_id": "event-004",
                "block_reason": "weak_overlap_only",
                "title_similarity": 0.44,
                "distinct_shared_anchor_count": 1,
                "substantive_shared_anchor_count": 1,
                "shared_anchor_tokens": ["openai"],
                "shared_focus_hints": [],
            },
        ],
    )

    runs = list_recent_soft_merge_near_miss_runs(db_path, limit=5)
    audit = get_soft_merge_near_miss_run_audit(db_path, "run-soft-merge-near-miss")

    assert runs[0]["run_id"] == "run-soft-merge-near-miss"
    assert runs[0]["blocked_pair_count"] == 2
    assert runs[0]["topic_conflict_count"] == 1
    assert runs[0]["weak_signal_count"] == 1
    assert audit is not None
    assert audit["pairs"][0]["pair_id"] == "event-001::event-002"
    assert audit["pairs"][0]["shared_anchor_hints"] == ["swift"]


def test_record_shadow_relation_judgements_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_relation_judgements(
        db_path,
        "run-relation-shadow",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "pair_id": "event-001::a1::a2",
                "representative_article_id": "a1",
                "member_article_id": "a2",
                "representative_title": "OpenAI 发布 Sora",
                "member_title": "OpenAI 向更多用户开放 Sora",
                "current_member_role": "incremental",
                "same_event_basis": "cluster_membership_shadow",
                "relation_recommendation": "incremental",
                "relation_reason": "new_detail_hints",
                "title_similarity": 0.79,
                "left_action_hint": "launch",
                "right_action_hint": "launch",
                "left_topic_hint": "ai_tech",
                "right_topic_hint": "ai_tech",
                "left_primary_entity": "openai",
                "right_primary_entity": "openai",
                "shared_entity_hints": {"orgs": ["openai"]},
                "new_numeric_hints": [],
                "new_detail_hints": ["开放"],
                "new_focus_hints": ["更多用户"],
            }
        ],
    )

    runs = list_recent_shadow_relation_runs(db_path, limit=5)
    audit = get_shadow_relation_run_audit(db_path, "run-relation-shadow")

    assert runs[0]["run_id"] == "run-relation-shadow"
    assert runs[0]["judged_pair_count"] == 1
    assert runs[0]["incremental_pair_count"] == 1
    assert audit is not None
    assert audit["pairs"][0]["pair_id"] == "event-001::a1::a2"
    assert audit["pairs"][0]["relation_recommendation"] == "incremental"
    assert audit["pairs"][0]["new_detail_hints"] == ["开放"]


def test_record_shadow_relation_llm_judgements_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_relation_llm_judgements(
        db_path,
        "run-relation-llm-shadow",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "pair_id": "event-001::a1::a2",
                "representative_article_id": "a1",
                "member_article_id": "a2",
                "representative_title": "OpenAI 发布 Sora",
                "member_title": "OpenAI 向更多用户开放 Sora",
                "current_member_role": "incremental",
                "same_event_basis": "cluster_membership_shadow",
                "rule_relation_recommendation": "needs_review",
                "rule_relation_reason": "relation_boundary_uncertain",
                "title_similarity": 0.79,
                "left_action_hint": "launch",
                "right_action_hint": "launch",
                "left_topic_hint": "ai_tech",
                "right_topic_hint": "ai_tech",
                "left_primary_entity": "openai",
                "right_primary_entity": "openai",
                "shared_entity_hints": {"orgs": ["openai"]},
                "new_numeric_hints": [],
                "new_detail_hints": ["开放"],
                "new_focus_hints": ["更多用户"],
                "llm_status": "scored",
                "llm_model": "qwen-test",
                "llm_prompt_version": "relation_shadow_v2",
                "llm_relation_recommendation": "incremental",
                "llm_confidence": "high",
                "llm_reason": "新增了开放范围，属于同一事件的新进展。",
                "llm_evidence_summary": ["new_progress_detail"],
                "input_payload": {"member_title": "OpenAI 向更多用户开放 Sora"},
                "response_payload": {"raw_content": "{\"label\":\"incremental\"}"},
            }
        ],
    )

    runs = list_recent_shadow_relation_llm_runs(db_path, limit=5)
    audit = get_shadow_relation_llm_run_audit(db_path, "run-relation-llm-shadow")

    assert runs[0]["run_id"] == "run-relation-llm-shadow"
    assert runs[0]["scored_pair_count"] == 1
    assert runs[0]["incremental_pair_count"] == 1
    assert audit is not None
    assert audit["pairs"][0]["pair_id"] == "event-001::a1::a2"
    assert audit["pairs"][0]["rule_relation_recommendation"] == "needs_review"
    assert audit["pairs"][0]["llm_relation_recommendation"] == "incremental"
    assert audit["pairs"][0]["llm_evidence_summary"] == ["new_progress_detail"]


def test_build_event_cluster_eval_sample_combines_audit_sources(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_event_clusters(
        db_path,
        "run-cluster-eval",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "title": "苹果在英国启用年龄验证",
                "representative_article_id": "a1",
                "cluster_size": 2,
                "duplicate_count": 0,
                "incremental_count": 1,
                "members": [
                    {"article_id": "a1", "role": "representative", "title": "苹果在英国启用年龄验证", "published": 1, "title_similarity": 1.0},
                    {"article_id": "a2", "role": "incremental", "title": "Apple begins age checks in the UK", "published": 2, "title_similarity": 0.62},
                ],
            },
            {
                "event_id": "event-010",
                "title": "OpenAI 发布新模型",
                "representative_article_id": "b1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "b1", "role": "representative", "title": "OpenAI 发布新模型", "published": 1, "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-011",
                "title": "OpenAI launches a new reasoning model",
                "representative_article_id": "b2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "b2", "role": "representative", "title": "OpenAI launches a new reasoning model", "published": 2, "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-020",
                "title": "Taylor Swift surprises fans",
                "representative_article_id": "c1",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "c1", "role": "representative", "title": "Taylor Swift surprises fans", "published": 3, "title_similarity": 1.0},
                ],
            },
            {
                "event_id": "event-021",
                "title": "Swift 6.3 compiler update arrives",
                "representative_article_id": "c2",
                "cluster_size": 1,
                "duplicate_count": 0,
                "incremental_count": 0,
                "members": [
                    {"article_id": "c2", "role": "representative", "title": "Swift 6.3 compiler update arrives", "published": 4, "title_similarity": 1.0},
                ],
            },
        ],
    )

    record_shadow_soft_merge_judgements(
        db_path,
        "run-cluster-eval",
        "daily-briefing",
        [
            {
                "group_id": "soft-merge-001",
                "group_decision": "needs_review",
                "event_count": 2,
                "pair_count": 1,
                "would_merge_pair_count": 0,
                "keep_separate_pair_count": 0,
                "needs_review_pair_count": 1,
                "pairs": [
                    {
                        "pair_id": "event-010::event-011",
                        "left_event_id": "event-010",
                        "right_event_id": "event-011",
                        "merge_decision": "needs_review",
                        "decision_reason": "shared_subject_with_diverging_titles",
                        "title_similarity": 0.58,
                        "shared_anchor_hints": ["openai"],
                    }
                ],
            }
        ],
    )

    record_shadow_soft_merge_near_misses(
        db_path,
        "run-cluster-eval",
        "daily-briefing",
        [
            {
                "pair_id": "event-020::event-021",
                "left_event_id": "event-020",
                "right_event_id": "event-021",
                "block_reason": "topic_lane_conflict",
                "title_similarity": 0.71,
                "distinct_shared_anchor_count": 2,
                "substantive_shared_anchor_count": 2,
                "shared_anchor_tokens": ["swift"],
                "shared_focus_hints": ["swift"],
            }
        ],
    )

    record_shadow_relation_judgements(
        db_path,
        "run-cluster-eval",
        "daily-briefing",
        [
            {
                "event_id": "event-001",
                "pair_id": "event-001::a1::a2",
                "representative_article_id": "a1",
                "member_article_id": "a2",
                "representative_title": "苹果在英国启用年龄验证",
                "member_title": "Apple begins age checks in the UK",
                "current_member_role": "incremental",
                "same_event_basis": "cluster_membership_shadow",
                "relation_recommendation": "needs_review",
                "relation_reason": "relation_boundary_uncertain",
                "title_similarity": 0.62,
                "left_action_hint": "policy_regulation",
                "right_action_hint": "generic",
                "left_topic_hint": "consumer_device",
                "right_topic_hint": "consumer_device",
                "left_primary_entity": "apple",
                "right_primary_entity": "apple",
                "shared_entity_hints": {"orgs": ["apple"], "persons": [], "products": ["iphone"], "countries_regions": ["uk"]},
                "new_numeric_hints": [],
                "new_detail_hints": [],
                "new_focus_hints": ["英国用户", "年龄验证"],
            }
        ],
    )

    sample = build_event_cluster_eval_sample(db_path, limit=5)

    assert sample["status"] == "ok"
    assert sample["label_schema"] == ["duplicate", "incremental", "distinct"]
    assert sample["dataset_tier"] == "seed_set"
    assert sample["benchmark_ready"] is False
    assert sample["sampling_strategy"] == "deterministic_priority_seed"
    assert sample["sample_count"] == 3
    assert sample["available_counts"]["soft_merge_judgement"] == 1
    assert sample["available_counts"]["soft_merge_near_miss"] == 1
    assert sample["available_counts"]["relation_shadow_pair"] == 1
    assert sample["available_counts"]["cluster_member_pair"] == 1
    assert sample["selected_counts"]["relation_shadow_pair"] == 1
    assert sample["selected_counts"]["cluster_member_pair"] == 0
    assert sample["coverage_warnings"] == ["judgement_coverage_thin", "relation_shadow_coverage_thin"]

    by_source = {item["source_kind"]: item for item in sample["samples"]}
    assert by_source["soft_merge_judgement"]["suggested_label"] == ""
    assert by_source["soft_merge_near_miss"]["suggested_label"] == "distinct"
    assert by_source["relation_shadow_pair"]["suggested_label"] == ""
    assert all(item["label"] == "" for item in sample["samples"])


def test_record_shadow_daily_serial_run_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_serial_run(
        db_path,
        "parent-run-1",
        "daily-briefing",
        {
            "requested_batch_count": 2,
            "executed_batch_count": 2,
            "completed_batch_count": 2,
            "window_event_count": 120,
            "planned_batch_count": 3,
            "cumulative_token_input": 5000,
            "cumulative_token_output": 700,
            "stopped_reason": "requested_batches_completed",
        },
        [
            {
                "batch_index": 1,
                "child_run_id": "parent-run-1-batch-01",
                "event_count": 50,
                "preview_item_count": 8,
                "handoff_item_count": 2,
                "handoff_summary": {
                    "item_count": 2,
                    "items": [
                        {"title": "苹果英国年龄验证", "summary": "iOS 新规落地"},
                        {"title": "OpenAI 新模型", "summary": "发布更强推理模型"},
                    ],
                },
                "health_state": "stable",
                "token_input": 2500,
                "token_output": 350,
                "result_summary": "batch 1 ok",
                "error": "",
            },
            {
                "batch_index": 2,
                "child_run_id": "parent-run-1-batch-02",
                "event_count": 50,
                "preview_item_count": 6,
                "handoff_item_count": 1,
                "handoff_summary": {
                    "item_count": 1,
                    "items": [
                        {"title": "第二批事件", "summary": "继续扩展"}
                    ],
                },
                "health_state": "watch",
                "token_input": 2500,
                "token_output": 350,
                "result_summary": "batch 2 ok",
                "error": "",
            },
        ],
    )

    runs = list_recent_shadow_daily_serial_runs(db_path, limit=5)
    audit = get_shadow_daily_serial_run_audit(db_path, "parent-run-1")

    assert runs[0]["run_id"] == "parent-run-1"
    assert runs[0]["requested_batch_count"] == 2
    assert runs[0]["planned_batch_count"] == 3
    assert runs[0]["cumulative_token_input"] == 5000
    assert audit is not None
    assert audit["completed_batch_count"] == 2
    assert audit["batches"][0]["child_run_id"] == "parent-run-1-batch-01"
    assert audit["batches"][0]["handoff_item_count"] == 2
    assert audit["batches"][0]["handoff_summary"]["items"][0]["title"] == "苹果英国年龄验证"
    assert audit["batches"][1]["health_state"] == "watch"


def test_record_shadow_daily_commit_run_and_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-commit",
        "daily-briefing",
        {
            "publish_preview_text": "高关注（1）\n- [92] 苹果英国年龄验证",
            "publish_ready": False,
            "publish_health_state": "attention_required",
            "publish_blockers": ["incomplete_batch_coverage"],
            "publish_warnings": ["publish_selection_clipped"],
            "readback_ready": True,
            "readback_health_state": "watch",
            "readback_blockers": [],
            "readback_warnings": ["deferred_events_not_readback"],
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "settlement_blockers": [],
            "settlement_warnings": ["deferred_events_not_settled"],
            "archive_ready": True,
            "archive_health_state": "watch",
            "archive_blockers": [],
            "archive_warnings": ["deferred_events_not_archived"],
            "publish_limit": 10,
            "planned_batch_count": 4,
            "selected_batch_count": 3,
            "unprocessed_batch_count": 1,
            "processed_event_count": 150,
            "final_candidate_count": 24,
            "final_event_count": 20,
            "would_publish_count": 10,
            "publish_deferred_count": 10,
            "would_settle_event_count": 20,
            "published_settle_event_count": 9,
            "deferred_settle_event_count": 11,
            "would_readback_article_count": 23,
            "published_readback_article_count": 9,
            "published_incremental_hold_count": 2,
            "deferred_readback_article_count": 14,
            "would_archive_count": 7,
            "published_archive_count": 3,
            "deferred_archive_count": 4,
            "batch_watch_count": 1,
            "batch_attention_count": 0,
            "batch_error_count": 0,
            "commit_ready": False,
            "health_state": "attention_required",
            "health_signals": ["incomplete_batch_coverage", "child_batch_watch_present"],
            "failure_stage": "batch_coverage_gate",
            "publish_applied": False,
            "publish_delivery_mode": "",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": False,
            "readback_delivery_mode": "",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": False,
            "settlement_delivery_mode": "",
            "settlement_applied_at": "",
            "settlement_error": "",
            "archive_applied": False,
            "archive_delivery_mode": "",
            "archive_applied_at": "",
            "archive_error": "",
            "commit_status": "planned",
        },
        [
            {
                "event_id": "event-001",
                "selected_rank": 1,
                "publish_rank": 1,
                "source_batch_index": 1,
                "representative_article_id": "a1",
                "event_title": "苹果英国年龄验证",
                "score": 92,
                "ai_category": "科技",
                "folded_count": 1,
                "selection_reason": "best_score_for_event",
                "publish_selected": True,
                "publish_excluded_reason": "",
                "settlement_decision": "would_settle",
                "readback_mode": "representative+duplicate",
                "planned_readback_article_count": 2,
                "held_incremental_count": 1,
                "archive_decision": "archived",
                "archive_reason": "high_score",
                "summary": "iOS 新规落地",
            }
        ],
    )

    runs = list_recent_shadow_daily_commit_runs(db_path, limit=5)
    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-commit")

    assert runs[0]["run_id"] == "parent-run-commit"
    assert "苹果英国年龄验证" in runs[0]["publish_preview_text"]
    assert runs[0]["publish_ready"] == 0
    assert runs[0]["publish_health_state"] == "attention_required"
    assert "incomplete_batch_coverage" in runs[0]["publish_blockers"]
    assert runs[0]["readback_ready"] == 1
    assert runs[0]["readback_health_state"] == "watch"
    assert "deferred_events_not_readback" in runs[0]["readback_warnings"]
    assert runs[0]["settlement_ready"] == 1
    assert runs[0]["settlement_health_state"] == "watch"
    assert "deferred_events_not_settled" in runs[0]["settlement_warnings"]
    assert runs[0]["archive_ready"] == 1
    assert runs[0]["archive_health_state"] == "watch"
    assert "deferred_events_not_archived" in runs[0]["archive_warnings"]
    assert runs[0]["publish_limit"] == 10
    assert runs[0]["planned_batch_count"] == 4
    assert runs[0]["selected_batch_count"] == 3
    assert runs[0]["unprocessed_batch_count"] == 1
    assert runs[0]["publish_deferred_count"] == 10
    assert runs[0]["would_archive_count"] == 7
    assert runs[0]["published_archive_count"] == 3
    assert runs[0]["deferred_archive_count"] == 4
    assert runs[0]["health_state"] == "attention_required"
    assert runs[0]["failure_stage"] == "batch_coverage_gate"
    assert audit is not None
    assert audit["commit_status"] == "planned"
    assert audit["commit_ready"] == 0
    assert audit["publish_ready"] == 0
    assert audit["publish_health_state"] == "attention_required"
    assert "incomplete_batch_coverage" in audit["publish_blockers"]
    assert "publish_selection_clipped" in audit["publish_warnings"]
    assert audit["readback_ready"] == 1
    assert audit["readback_health_state"] == "watch"
    assert audit["settlement_ready"] == 1
    assert audit["settlement_health_state"] == "watch"
    assert audit["archive_ready"] == 1
    assert audit["archive_health_state"] == "watch"
    assert audit["published_settle_event_count"] == 9
    assert audit["deferred_settle_event_count"] == 11
    assert audit["published_readback_article_count"] == 9
    assert audit["published_incremental_hold_count"] == 2
    assert audit["deferred_readback_article_count"] == 14
    assert "deferred_events_not_readback" in audit["readback_warnings"]
    assert "deferred_events_not_settled" in audit["settlement_warnings"]
    assert "deferred_events_not_archived" in audit["archive_warnings"]
    assert "incomplete_batch_coverage" in audit["health_signals"]
    assert "苹果英国年龄验证" in audit["publish_preview_text"]
    assert audit["items"][0]["event_id"] == "event-001"
    assert audit["items"][0]["publish_rank"] == 1
    assert audit["items"][0]["publish_selected"] == 1
    assert audit["items"][0]["archive_decision"] == "archived"
    assert audit["items"][0]["planned_readback_article_count"] == 2


def test_mark_shadow_daily_commit_publish_result_updates_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-publish",
        "daily-briefing",
        {
            "publish_preview_text": "高关注（1）\n- [92] 苹果英国年龄验证",
            "publish_ready": True,
            "publish_health_state": "watch",
            "publish_blockers": [],
            "publish_warnings": ["publish_selection_clipped"],
            "readback_ready": True,
            "readback_health_state": "watch",
            "readback_blockers": [],
            "readback_warnings": ["published_incremental_held"],
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "settlement_blockers": [],
            "settlement_warnings": ["published_incremental_held"],
            "publish_limit": 10,
            "planned_batch_count": 4,
            "selected_batch_count": 4,
            "unprocessed_batch_count": 0,
            "processed_event_count": 200,
            "final_candidate_count": 20,
            "final_event_count": 15,
            "would_publish_count": 10,
            "publish_deferred_count": 5,
            "would_settle_event_count": 15,
            "published_settle_event_count": 10,
            "deferred_settle_event_count": 5,
            "would_readback_article_count": 18,
            "published_readback_article_count": 10,
            "published_incremental_hold_count": 1,
            "deferred_readback_article_count": 8,
            "would_archive_count": 10,
            "batch_watch_count": 1,
            "batch_attention_count": 0,
            "batch_error_count": 0,
            "commit_ready": False,
            "health_state": "attention_required",
            "health_signals": ["incomplete_batch_coverage", "publish_selection_clipped"],
            "failure_stage": "batch_coverage_gate",
            "publish_applied": False,
            "publish_delivery_mode": "",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": False,
            "readback_delivery_mode": "",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": False,
            "settlement_delivery_mode": "",
            "settlement_applied_at": "",
            "settlement_error": "",
            "commit_status": "planned",
        },
        [],
    )

    mark_shadow_daily_commit_publish_result(
        db_path,
        "parent-run-publish",
        applied=True,
        delivery_mode="telegram_only",
        error="",
        commit_status="published_telegram_only",
    )

    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-publish")

    assert audit is not None
    assert audit["publish_applied"] == 1
    assert audit["publish_delivery_mode"] == "telegram_only"
    assert audit["publish_error"] == ""
    assert audit["publish_applied_at"] != ""
    assert audit["commit_status"] == "published_telegram_only"
    assert audit["readback_ready"] == 1
    assert audit["settlement_ready"] == 1
    assert audit["published_readback_article_count"] == 10


def test_mark_shadow_daily_commit_readback_result_updates_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-readback",
        "daily-briefing",
        {
            "publish_preview_text": "高关注（1）\n- [92] 苹果英国年龄验证",
            "publish_ready": True,
            "publish_health_state": "watch",
            "publish_blockers": [],
            "publish_warnings": [],
            "readback_ready": True,
            "readback_health_state": "watch",
            "readback_blockers": [],
            "readback_warnings": ["published_incremental_held"],
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "settlement_blockers": [],
            "settlement_warnings": ["published_incremental_held"],
            "publish_limit": 10,
            "planned_batch_count": 4,
            "selected_batch_count": 4,
            "unprocessed_batch_count": 0,
            "processed_event_count": 200,
            "final_candidate_count": 20,
            "final_event_count": 15,
            "would_publish_count": 10,
            "publish_deferred_count": 5,
            "would_settle_event_count": 15,
            "published_settle_event_count": 10,
            "deferred_settle_event_count": 5,
            "would_readback_article_count": 18,
            "published_readback_article_count": 10,
            "published_incremental_hold_count": 1,
            "deferred_readback_article_count": 8,
            "would_archive_count": 10,
            "batch_watch_count": 1,
            "batch_attention_count": 0,
            "batch_error_count": 0,
            "commit_ready": False,
            "health_state": "attention_required",
            "health_signals": ["incomplete_batch_coverage"],
            "failure_stage": "batch_coverage_gate",
            "publish_applied": True,
            "publish_delivery_mode": "telegram_only",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": False,
            "readback_delivery_mode": "",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": False,
            "settlement_delivery_mode": "",
            "settlement_applied_at": "",
            "settlement_error": "",
            "commit_status": "published_telegram_only",
        },
        [],
    )

    mark_shadow_daily_commit_readback_result(
        db_path,
        "parent-run-readback",
        applied=True,
        delivery_mode="published_events_only",
        error="",
        commit_status="published_and_readback_applied",
    )

    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-readback")

    assert audit is not None
    assert audit["readback_applied"] == 1
    assert audit["readback_delivery_mode"] == "published_events_only"
    assert audit["readback_error"] == ""
    assert audit["readback_applied_at"] != ""
    assert audit["commit_status"] == "published_and_readback_applied"


def test_mark_shadow_daily_commit_settlement_result_updates_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-settlement",
        "daily-briefing",
        {
            "publish_preview_text": "高关注（1）\n- [92] 苹果英国年龄验证",
            "publish_ready": True,
            "publish_health_state": "watch",
            "publish_blockers": [],
            "publish_warnings": [],
            "readback_ready": True,
            "readback_health_state": "watch",
            "readback_blockers": [],
            "readback_warnings": [],
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "settlement_blockers": [],
            "settlement_warnings": ["published_incremental_held"],
            "publish_limit": 10,
            "planned_batch_count": 4,
            "selected_batch_count": 4,
            "unprocessed_batch_count": 0,
            "processed_event_count": 200,
            "final_candidate_count": 20,
            "final_event_count": 15,
            "would_publish_count": 10,
            "publish_deferred_count": 5,
            "would_settle_event_count": 15,
            "published_settle_event_count": 10,
            "deferred_settle_event_count": 5,
            "would_readback_article_count": 18,
            "published_readback_article_count": 10,
            "published_incremental_hold_count": 1,
            "deferred_readback_article_count": 8,
            "would_archive_count": 10,
            "batch_watch_count": 1,
            "batch_attention_count": 0,
            "batch_error_count": 0,
            "commit_ready": False,
            "health_state": "attention_required",
            "health_signals": ["incomplete_batch_coverage"],
            "failure_stage": "batch_coverage_gate",
            "publish_applied": True,
            "publish_delivery_mode": "telegram_only",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": True,
            "readback_delivery_mode": "published_events_only",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": False,
            "settlement_delivery_mode": "",
            "settlement_applied_at": "",
            "settlement_error": "",
            "commit_status": "published_and_readback_applied",
        },
        [],
    )

    mark_shadow_daily_commit_settlement_result(
        db_path,
        "parent-run-settlement",
        applied=True,
        delivery_mode="published_events_only",
        error="",
        commit_status="settlement_applied_shadow_commit_pending",
    )

    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-settlement")

    assert audit is not None
    assert audit["settlement_applied"] == 1
    assert audit["settlement_delivery_mode"] == "published_events_only"
    assert audit["settlement_error"] == ""
    assert audit["settlement_applied_at"] != ""
    assert audit["commit_status"] == "settlement_applied_shadow_commit_pending"


def test_mark_shadow_daily_commit_archive_result_updates_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-archive",
        "daily-briefing",
        {
            "publish_preview_text": "高关注（1）\n- [92] 苹果英国年龄验证",
            "publish_ready": True,
            "publish_health_state": "watch",
            "publish_blockers": [],
            "publish_warnings": [],
            "readback_ready": True,
            "readback_health_state": "watch",
            "readback_blockers": [],
            "readback_warnings": [],
            "settlement_ready": True,
            "settlement_health_state": "watch",
            "settlement_blockers": [],
            "settlement_warnings": [],
            "archive_ready": True,
            "archive_health_state": "watch",
            "archive_blockers": [],
            "archive_warnings": ["deferred_events_not_archived"],
            "publish_limit": 10,
            "planned_batch_count": 4,
            "selected_batch_count": 4,
            "unprocessed_batch_count": 0,
            "processed_event_count": 200,
            "final_candidate_count": 20,
            "final_event_count": 15,
            "would_publish_count": 10,
            "publish_deferred_count": 5,
            "would_settle_event_count": 15,
            "published_settle_event_count": 10,
            "deferred_settle_event_count": 5,
            "would_readback_article_count": 18,
            "published_readback_article_count": 10,
            "published_incremental_hold_count": 1,
            "deferred_readback_article_count": 8,
            "would_archive_count": 10,
            "published_archive_count": 6,
            "deferred_archive_count": 4,
            "batch_watch_count": 0,
            "batch_attention_count": 0,
            "batch_error_count": 0,
            "commit_ready": False,
            "health_state": "attention_required",
            "health_signals": ["incomplete_batch_coverage"],
            "failure_stage": "batch_coverage_gate",
            "publish_applied": True,
            "publish_delivery_mode": "telegram_only",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": True,
            "readback_delivery_mode": "published_events_only",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": True,
            "settlement_delivery_mode": "published_events_only",
            "settlement_applied_at": "",
            "settlement_error": "",
            "archive_applied": False,
            "archive_delivery_mode": "",
            "archive_applied_at": "",
            "archive_error": "",
            "commit_status": "published_readback_and_settlement_applied",
        },
        [],
    )

    mark_shadow_daily_commit_archive_result(
        db_path,
        "parent-run-archive",
        applied=True,
        delivery_mode="published_events_only",
        error="",
        commit_status="archive_applied_shadow_kb_pending",
    )

    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-archive")

    assert audit is not None
    assert audit["archive_applied"] == 1
    assert audit["archive_delivery_mode"] == "published_events_only"
    assert audit["archive_error"] == ""
    assert audit["archive_applied_at"] != ""
    assert audit["commit_status"] == "archive_applied_shadow_kb_pending"


def test_mark_shadow_daily_commit_kb_result_updates_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-run-kb",
        "daily-briefing",
        {
            "publish_ready": True,
            "readback_ready": True,
            "settlement_ready": True,
            "archive_ready": True,
            "published_archive_count": 10,
            "archive_applied": True,
            "archive_delivery_mode": "published_events_only_parent_staging",
            "commit_status": "archive_applied_shadow_kb_pending",
        },
        [],
    )

    mark_shadow_daily_commit_kb_result(
        db_path,
        "parent-run-kb",
        applied=True,
        delivery_mode="parent_staging_receipt",
        receipt_path="/tmp/receipts/parent-run-kb.json",
        imported_count=10,
        skipped_count=0,
        failed_count=0,
        error="",
        commit_status="full_commit_completed_parent_staging",
    )

    audit = get_shadow_daily_commit_run_audit(db_path, "parent-run-kb")

    assert audit is not None
    assert audit["kb_reconciled"] == 1
    assert audit["kb_delivery_mode"] == "parent_staging_receipt"
    assert audit["kb_receipt_path"] == "/tmp/receipts/parent-run-kb.json"
    assert audit["kb_imported_count"] == 10
    assert audit["kb_skipped_count"] == 0
    assert audit["kb_failed_count"] == 0
    assert audit["kb_error"] == ""
    assert audit["kb_reconciled_at"] != ""
    assert audit["commit_status"] == "full_commit_completed_parent_staging"


def test_list_pending_parent_kb_reconciliations_returns_only_pending_parent_lane(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_shadow_daily_commit_run(
        db_path,
        "parent-pending",
        "daily-briefing",
        {
            "archive_applied": True,
            "archive_delivery_mode": "published_events_only_parent_staging",
            "published_archive_count": 10,
            "kb_reconciled": False,
            "commit_status": "archive_applied_shadow_kb_pending",
        },
        [],
    )
    record_shadow_daily_commit_run(
        db_path,
        "parent-done",
        "daily-briefing",
        {
            "archive_applied": True,
            "archive_delivery_mode": "published_events_only_parent_staging",
            "published_archive_count": 10,
            "kb_reconciled": True,
            "commit_status": "full_commit_completed_parent_staging",
        },
        [],
    )
    record_shadow_daily_commit_run(
        db_path,
        "parent-no-archive",
        "daily-briefing",
        {
            "archive_applied": False,
            "published_archive_count": 0,
            "kb_reconciled": False,
            "commit_status": "planned",
        },
        [],
    )

    rows = list_pending_parent_kb_reconciliations(db_path, limit=10)

    assert len(rows) == 1
    assert rows[0]["run_id"] == "parent-pending"
    assert rows[0]["published_archive_count"] == 10
