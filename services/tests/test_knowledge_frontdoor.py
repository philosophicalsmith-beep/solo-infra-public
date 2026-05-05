"""Tests for Hermes-facing knowledge frontdoor surfaces."""

from __future__ import annotations

import sqlite3
from datetime import datetime


def test_build_knowledge_frontdoor_summarizes_review_queue_and_capture_surfaces(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-1",
        title="CLI-first 更稳",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        primary_topic="ai-agents",
        updated_at="2026-04-12T10:00:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="topic-1",
        title="Agent OS",
        object_type="topic",
        authority_level="formal",
        status="promoted",
        primary_topic="agent-os",
        updated_at="2026-04-12T09:30:00+08:00",
    )
    _insert_feedback(
        conn,
        feedback_id="fb-1",
        knowledge_id="claim-1",
        feedback_type="wrong_summary",
        feedback_text="摘要还不够像人话",
        created_by="operator",
        created_at="2026-04-12T10:05:00+08:00",
    )

    result = build_knowledge_frontdoor(
        runtime_config={
            "knowledge_base": {
                "db_path": str(db_path),
                "telegram_bot_token": "bot-token",
                "telegram_chat_id": "123",
                "staging_inbox_path": str(tmp_path / "staging" / "daily"),
                "topic_research_staging_inbox_path": str(tmp_path / "staging" / "topic"),
            }
        },
        limit=5,
        now=datetime(2026, 4, 12, 10, 10, 0),
    )

    assert result["status"] == "ok"
    assert result["summary"]["pending_review_count"] == 1
    assert result["summary"]["recent_object_count"] == 2
    assert result["summary"]["object_total_count"] == 2
    assert result["summary"]["configured_capture_surface_count"] >= 2
    assert result["summary"]["primary_capture_surface"] == "telegram_share"
    assert result["review_queue"]["items"][0]["knowledge_id"] == "claim-1"
    assert result["review_queue"]["items"][0]["feedback_count"] == 1
    assert result["review_queue"]["items"][0]["feedback_preview"][0]["feedback_type"] == "wrong_summary"
    assert result["recent_objects"]["items"][0]["knowledge_id"] == "claim-1"
    assert {item["surface"] for item in result["capture_surfaces"]} >= {"telegram_share", "daily_briefing_staging"}
    capture_surfaces = {item["surface"]: item for item in result["capture_surfaces"]}
    assert capture_surfaces["telegram_share"]["handoff_command"] == "uv run kb knowledge-telegram-poll"
    assert capture_surfaces["telegram_share"]["handoff_mode"] == "main_chain"
    assert capture_surfaces["daily_briefing_staging"]["handoff_command"] == ""
    assert capture_surfaces["daily_briefing_staging"]["handoff_mode"] == "legacy_backfill_only"
    assert capture_surfaces["daily_briefing_staging"]["legacy_backfill_command"] == "uv run kb staging-poll --sync-ckr"
    assert capture_surfaces["topic_research_staging"]["handoff_command"] == ""
    assert capture_surfaces["topic_research_staging"]["handoff_mode"] == "legacy_backfill_only"
    assert "legacy_backfill_only" in capture_surfaces["topic_research_staging"]["legacy_backfill_warning"]
    assert result["recommended_actions"][0]["surface"] in {"review_queue", "capture_surfaces", "recent_objects"}


def test_build_knowledge_frontdoor_degrades_when_db_is_missing(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    result = build_knowledge_frontdoor(
        runtime_config={
            "knowledge_base": {
                "db_path": str(tmp_path / "missing.db"),
                "staging_inbox_path": str(tmp_path / "staging" / "daily"),
            }
        },
        limit=3,
        now=datetime(2026, 4, 12, 10, 20, 0),
    )

    assert result["status"] == "degraded"
    assert result["reason"] == "knowledge_base_not_initialized"
    assert result["summary"]["pending_review_count"] == 0
    assert result["review_queue"]["items"] == []
    assert result["summary"]["configured_capture_surface_count"] == 1
    assert result["summary"]["primary_capture_surface"] == ""
    assert not any(action["surface"] == "capture_surfaces" for action in result["recommended_actions"])


def test_build_knowledge_frontdoor_degrades_when_schema_is_not_ready(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    db_path.write_text("", encoding="utf-8")

    result = build_knowledge_frontdoor(
        runtime_config={
            "knowledge_base": {
                "db_path": str(db_path),
                "telegram_bot_token": "bot-token",
                "telegram_chat_id": "123",
            }
        },
        limit=3,
        now=datetime(2026, 4, 12, 10, 25, 0),
    )

    assert result["status"] == "degraded"
    assert result["reason"] == "knowledge_schema_not_ready"
    assert result["summary"]["configured_capture_surface_count"] == 1
    assert result["review_queue"]["items"] == []


def test_build_knowledge_frontdoor_collapses_exact_title_duplicates_in_review_queue(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-dup-a",
        title="Mac mini M4 适合做家庭基础设施节点",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        primary_topic="homelab",
        updated_at="2026-04-12T10:00:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-dup-b",
        title="Mac mini M4 适合做家庭基础设施节点",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        primary_topic="homelab",
        updated_at="2026-04-12T10:05:00+08:00",
    )

    result = build_knowledge_frontdoor(
        runtime_config={
            "knowledge_base": {
                "db_path": str(db_path),
                "staging_inbox_path": str(tmp_path / "staging" / "daily"),
            }
        },
        limit=5,
        now=datetime(2026, 4, 12, 10, 10, 0),
    )

    assert result["status"] == "ok"
    assert result["summary"]["pending_review_count"] == 2
    assert len(result["review_queue"]["items"]) == 1
    assert result["review_queue"]["items"][0]["duplicate_count"] == 2
    assert set(result["review_queue"]["items"][0]["duplicate_knowledge_ids"]) == {"claim-dup-a", "claim-dup-b"}


def test_build_knowledge_frontdoor_keeps_total_pending_separate_from_current_page(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    for index in range(15):
        _insert_knowledge_object(
            conn,
            knowledge_id=f"claim-{index}",
            title=f"待审批对象 {index}",
            object_type="claim",
            authority_level="compiled",
            status="review_pending",
            governance_status="candidate",
            primary_topic="approval-queue",
            updated_at=f"2026-04-12T10:{index:02d}:00+08:00",
        )

    result = build_knowledge_frontdoor(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=12,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["summary"]["pending_review_count"] == 15
    assert result["summary"]["recent_object_count"] == 12
    assert result["summary"]["object_total_count"] == 15
    assert result["review_queue"]["summary"]["item_count"] == 12
    assert result["review_queue"]["summary"]["total_pending_count"] == 15
    assert result["review_queue"]["summary"]["candidate_count"] == 15
    assert result["recent_objects"]["summary"]["item_count"] == 12
    assert result["recent_objects"]["summary"]["total_count"] == 15
    assert len(result["review_queue"]["items"]) == 12


def test_knowledge_review_queue_list_reports_offset_out_of_range(tmp_path):
    from services.app.knowledge_frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    for index in range(15):
        _insert_knowledge_object(
            conn,
            knowledge_id=f"claim-page-{index}",
            title=f"分页对象 {index}",
            object_type="claim",
            authority_level="compiled",
            status="review_pending",
            governance_status="under_review",
            primary_topic="pagination",
            updated_at=f"2026-04-12T10:{index:02d}:00+08:00",
        )

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=10,
        offset=100,
        governance_status_filter="under_review",
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["total_count"] == 15
    assert result["items"] == []
    assert result["has_more"] is False
    assert result["next_offset"] is None
    assert result["pagination_state"] == "offset_out_of_range"
    assert result["suggested_offset"] == 0
    assert result["last_page_offset"] == 10
    assert result["should_reset_offset"] is True


def test_build_knowledge_frontdoor_surfaces_governance_and_index_status(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-governance",
        title="前台口径对齐",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="candidate",
        index_sync_status="pending",
        primary_topic="knowledge-governance",
        updated_at="2026-04-12T11:00:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-reviewing",
        title="人工审阅中",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="under_review",
        index_sync_status="synced",
        primary_topic="knowledge-governance",
        updated_at="2026-04-12T11:05:00+08:00",
    )

    result = build_knowledge_frontdoor(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=5,
        now=datetime(2026, 4, 12, 11, 10, 0),
    )

    assert result["status"] == "ok"
    assert result["summary"]["pending_review_count"] == 2
    statuses = {item["governance_status"] for item in result["review_queue"]["items"]}
    assert statuses == {"candidate", "under_review"}
    index_states = {item["knowledge_id"]: item["index_sync_status"] for item in result["review_queue"]["items"]}
    assert index_states["claim-governance"] == "pending"
    assert index_states["claim-reviewing"] == "synced"


def test_knowledge_governance_attention_pack_marks_promote_candidates_as_recommendations(tmp_path):
    from services.app.knowledge.consumption import build_knowledge_governance_attention_pack

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    for index in range(3):
        _insert_knowledge_object(
            conn,
            knowledge_id=f"claim-candidate-{index}",
            title=f"候选对象 {index}",
            object_type="claim",
            authority_level="compiled",
            status="review_pending",
            governance_status="candidate",
            primary_topic="attention",
            updated_at=f"2026-04-12T10:{index:02d}:00+08:00",
        )
    for index in range(2):
        _insert_knowledge_object(
            conn,
            knowledge_id=f"claim-under-review-{index}",
            title=f"审阅对象 {index}",
            object_type="claim",
            authority_level="compiled",
            status="review_pending",
            governance_status="under_review",
            primary_topic="attention",
            updated_at=f"2026-04-12T11:{index:02d}:00+08:00",
        )

    result = build_knowledge_governance_attention_pack(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=2,
        now=datetime(2026, 4, 12, 12, 0, 0),
    )

    summary = result["review_queue_summary"]
    assert summary["candidate_total"] == 3
    assert summary["under_review_total"] == 2
    assert summary["visible_promote_candidate_count"] == len(result["promote_candidates"])
    assert summary["promote_candidates_are_recommendations_only"] is True
    assert summary["suggested_tool"] == "knowledge_review_queue_list"


def test_knowledge_object_list_defaults_naive_time_to_asia_shanghai(tmp_path):
    from services.app.knowledge.consumption import build_knowledge_object_list

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_knowledge_object(
        conn,
        knowledge_id="claim-after-midnight",
        title="北京时间 5 月 2 日对象",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="candidate",
        primary_topic="timezone",
        updated_at="2026-05-01T16:30:00Z",
    )

    result = build_knowledge_object_list(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        updated_after="2026-05-02T00:00:00",
        limit=10,
    )

    assert result["status"] == "ok"
    assert result["filters"]["timezone"] == "Asia/Shanghai"
    assert result["filters"]["timezone_applied"] is True
    assert result["filters"]["updated_after"] == "2026-05-01T16:00:00Z"
    assert [item["knowledge_id"] for item in result["items"]] == ["claim-after-midnight"]


def test_build_knowledge_frontdoor_summarizes_material_pool_by_lane(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    rows = [
        ("inbox-interactive", "telegram_url", "interactive", "pending", "pending", "pending"),
        ("inbox-bridge", "wiki_bridge", "system_bridge", "pending", "pending", "pending"),
        ("inbox-routine", "freshrss_knowledge", "routine", "pending", "pending", "pending"),
        ("inbox-longform", "youtube_url", "longform_video", "pending", "pending", "pending"),
        ("inbox-retry", "freshrss_knowledge", "routine", "failed", "pending", "pending"),
        ("inbox-dead", "freshrss_knowledge", "routine", "dead_letter", "pending", "pending"),
    ]
    for inbox_id, source_type, lane, extract_status, triage_status, write_status in rows:
        conn.execute(
            """
            INSERT INTO knowledge_inbox (
                id, source_type, title, content_hash, lane, extract_status, triage_status,
                write_status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inbox_id,
                source_type,
                inbox_id,
                f"hash-{inbox_id}",
                lane,
                extract_status,
                triage_status,
                write_status,
                "2026-04-25T10:00:00+00:00",
                "2026-04-25T10:00:00+00:00",
            ),
        )
    conn.commit()

    result = build_knowledge_frontdoor(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=5,
        now=datetime(2026, 4, 25, 18, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["material_pool"]["summary"]["interactive_extract_pending"] == 1
    assert result["material_pool"]["summary"]["system_bridge_pending"] == 1
    assert result["material_pool"]["summary"]["routine_extract_pending"] == 1
    assert result["material_pool"]["summary"]["longform_waiting_transcript"] == 1
    assert result["material_pool"]["summary"]["routine_retry_waiting"] == 1
    assert result["material_pool"]["summary"]["routine_dead_letter"] == 1


def test_build_knowledge_frontdoor_material_pool_counts_routine_triage_backlog(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    rows = [
        ("routine-triage-pending", "done", "pending", "pending"),
        ("routine-write-pending", "done", "done", "pending"),
        ("routine-triage-failed", "done", "failed", "pending"),
        ("routine-triage-dead", "done", "dead_letter", "pending"),
    ]
    for inbox_id, extract_status, triage_status, write_status in rows:
        conn.execute(
            """
            INSERT INTO knowledge_inbox (
                id, source_type, title, content_hash, lane, extract_status, triage_status,
                write_status, created_at, updated_at
            )
            VALUES (?, 'freshrss_knowledge', ?, ?, 'routine', ?, ?, ?, ?, ?)
            """,
            (
                inbox_id,
                inbox_id,
                f"hash-{inbox_id}",
                extract_status,
                triage_status,
                write_status,
                "2026-04-25T10:00:00+00:00",
                "2026-04-25T10:00:00+00:00",
            ),
        )
    conn.commit()

    result = build_knowledge_frontdoor(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=5,
        now=datetime(2026, 4, 25, 18, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["material_pool"]["summary"]["routine_triage_pending"] == 2
    assert result["material_pool"]["summary"]["routine_retry_waiting"] == 1
    assert result["material_pool"]["summary"]["routine_dead_letter"] == 1


def test_build_knowledge_frontdoor_material_pool_counts_non_routine_post_extract_backlog(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    rows = [
        ("interactive-triage-pending", "telegram_url", "interactive", "done", "pending", "pending", "{}"),
        ("interactive-write-pending", "telegram_url", "interactive", "done", "done", "pending", "{}"),
        ("bridge-write-pending", "wiki_bridge", "system_bridge", "done", "done", "pending", "{}"),
        ("bridge-write-failed", "wiki_bridge", "system_bridge", "done", "done", "failed", "{}"),
        ("longform-triage-pending", "youtube_url", "longform_video", "done", "pending", "pending", "{}"),
    ]
    for inbox_id, source_type, lane, extract_status, triage_status, write_status, provenance_json in rows:
        conn.execute(
            """
            INSERT INTO knowledge_inbox (
                id, source_type, title, content_hash, lane, extract_status, triage_status,
                write_status, provenance_json, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inbox_id,
                source_type,
                inbox_id,
                f"hash-{inbox_id}",
                lane,
                extract_status,
                triage_status,
                write_status,
                provenance_json,
                "2026-04-25T10:00:00+00:00",
                "2026-04-25T10:00:00+00:00",
            ),
        )
    conn.commit()

    result = build_knowledge_frontdoor(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=5,
        now=datetime(2026, 4, 25, 18, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["material_pool"]["summary"]["interactive_extract_pending"] == 2
    assert result["material_pool"]["summary"]["system_bridge_pending"] == 2
    assert result["material_pool"]["summary"]["longform_waiting_transcript"] == 1


def _init_kb_like_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL DEFAULT 'compiled',
            confidence TEXT NOT NULL DEFAULT 'mid',
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'shadow',
            processing_status TEXT NOT NULL DEFAULT 'written',
            governance_status TEXT NOT NULL DEFAULT 'candidate',
            index_sync_status TEXT NOT NULL DEFAULT 'pending',
            reviewed_by TEXT DEFAULT '',
            reviewed_at TEXT DEFAULT '',
            review_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_feedback (
            id TEXT PRIMARY KEY,
            knowledge_id TEXT NOT NULL,
            feedback_type TEXT NOT NULL,
            feedback_text TEXT NOT NULL,
            source_run_id TEXT DEFAULT '',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_inbox (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            source_channel TEXT DEFAULT '',
            source_item_id TEXT DEFAULT '',
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            raw_content TEXT DEFAULT '',
            raw_payload_json TEXT DEFAULT '{}',
            provenance_json TEXT DEFAULT '{}',
            document_id TEXT DEFAULT '',
            route_hint TEXT DEFAULT '',
            route_decision TEXT DEFAULT '',
            triage_payload_json TEXT DEFAULT '{}',
            priority INTEGER NOT NULL DEFAULT 100,
            lane TEXT NOT NULL DEFAULT 'routine',
            ingest_status TEXT NOT NULL DEFAULT 'received',
            extract_status TEXT NOT NULL DEFAULT 'pending',
            triage_status TEXT NOT NULL DEFAULT 'pending',
            write_status TEXT NOT NULL DEFAULT 'pending',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            next_retry_at TEXT DEFAULT '',
            claimed_by TEXT DEFAULT '',
            claimed_at TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _insert_inbox_item(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    title: str = "Test item",
    source_type: str = "web_url",
    source_channel: str = "",
    url: str = "",
    lane: str = "routine",
    extract_status: str = "pending",
    triage_status: str = "pending",
    write_status: str = "pending",
    last_error: str = "",
    provenance_json: str = "{}",
    attempt_count: int = 0,
    next_retry_at: str = "",
    document_id: str = "",
    route_decision: str = "",
    raw_content: str = "",
    created_at: str = "2026-04-28T10:00:00+08:00",
    updated_at: str = "2026-04-28T10:00:00+08:00",
) -> None:
    conn.execute(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, source_channel, source_item_id, title, url, content_hash,
            raw_content, raw_payload_json, provenance_json, document_id, route_hint,
            route_decision, triage_payload_json, priority, lane, ingest_status,
            extract_status, triage_status, write_status, attempt_count,
            next_retry_at, claimed_by, claimed_at, last_error, created_at, updated_at
        )
        VALUES (?, ?, ?, '', ?, ?, '', ?, '{}', ?, ?, '', ?, '{}', 100, ?, 'received', ?, ?, ?, ?, ?, '', '', ?, ?, ?)
        """,
        (
            inbox_id, source_type, source_channel, title, url,
            raw_content, provenance_json, document_id,
            route_decision, lane,
            extract_status, triage_status, write_status,
            attempt_count, next_retry_at, last_error,
            created_at, updated_at,
        ),
    )
    conn.commit()


def _insert_knowledge_object(
    conn: sqlite3.Connection,
    *,
    knowledge_id: str,
    title: str,
    object_type: str,
    authority_level: str,
    status: str,
    governance_status: str = "candidate",
    index_sync_status: str = "pending",
    primary_topic: str,
    updated_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, processing_status,
            governance_status, index_sync_status, reviewed_by, reviewed_at,
            review_note, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, 'mid', ?, '{}', '[]', ?, 'written', ?, ?, '', '', '', ?, ?)
        """,
        (
            knowledge_id,
            object_type,
            title,
            f"{title} canonical text",
            authority_level,
            primary_topic,
            status,
            governance_status,
            index_sync_status,
            updated_at,
            updated_at,
        ),
    )
    conn.commit()


def _insert_feedback(
    conn: sqlite3.Connection,
    *,
    feedback_id: str,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO knowledge_feedback (
            id, knowledge_id, feedback_type, feedback_text, source_run_id, created_by, created_at
        )
        VALUES (?, ?, ?, ?, '', ?, ?)
        """,
        (
            feedback_id,
            knowledge_id,
            feedback_type,
            feedback_text,
            created_by,
            created_at,
        ),
    )
    conn.commit()


def test_build_knowledge_frontdoor_bundle_summarizes_pipeline_governance_and_search(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor_bundle

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    conn.executemany(
        """
        INSERT INTO knowledge_inbox (
            id, source_type, source_channel, title, url, raw_content, raw_payload_json, provenance_json,
            document_id, route_hint, route_decision, triage_payload_json, priority, lane, ingest_status,
            extract_status, triage_status, write_status, attempt_count, next_retry_at, claimed_by,
            claimed_at, last_error, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, '{}', '{}', ?, '', ?, '{}', ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?, ?)
        """,
        [
            (
                "inbox-pending",
                "telegram_url",
                "telegram",
                "待提取材料",
                "https://example.com/a",
                "raw-a",
                "doc-a",
                "claim",
                10,
                "interactive",
                "received",
                "pending",
                "pending",
                "pending",
                0,
                "",
                "",
                "2026-04-28T10:00:00+08:00",
                "2026-04-28T10:00:00+08:00",
            ),
            (
                "inbox-failed",
                "web_url",
                "webui",
                "提取失败材料",
                "https://example.com/b",
                "raw-b",
                "doc-b",
                "claim",
                20,
                "routine",
                "received",
                "failed",
                "pending",
                "pending",
                2,
                "2026-04-28T11:00:00+08:00",
                "extract timeout",
                "2026-04-28T09:00:00+08:00",
                "2026-04-28T09:05:00+08:00",
            ),
            (
                "inbox-dead",
                "wiki_bridge",
                "system",
                "写入死信材料",
                "https://example.com/c",
                "raw-c",
                "doc-c",
                "wiki",
                30,
                "system_bridge",
                "received",
                "done",
                "done",
                "dead_letter",
                4,
                "",
                "writer crashed",
                "2026-04-28T08:00:00+08:00",
                "2026-04-28T08:10:00+08:00",
            ),
        ],
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="ko-promoted",
        title="Agent cockpit contract",
        object_type="note",
        authority_level="formal",
        status="promoted",
        governance_status="promoted",
        index_sync_status="synced",
        primary_topic="agents",
        updated_at="2026-04-28T11:00:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="ko-held",
        title="Batch lane draft",
        object_type="claim",
        authority_level="compiled",
        status="shadow",
        governance_status="held",
        index_sync_status="pending",
        primary_topic="agents",
        updated_at="2026-04-28T10:30:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="ko-rejected",
        title="Old wrong summary",
        object_type="claim",
        authority_level="compiled",
        status="rejected",
        governance_status="rejected",
        index_sync_status="failed",
        primary_topic="agents",
        updated_at="2026-04-28T10:20:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="ko-candidate",
        title="Need review",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="candidate",
        index_sync_status="pending",
        primary_topic="agents",
        updated_at="2026-04-28T10:40:00+08:00",
    )

    payload = build_knowledge_frontdoor_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        now=datetime(2026, 4, 28, 11, 10, 0),
    )

    assert payload["status"] == "ok"
    assert payload["surface"] == "knowledge_frontdoor"
    assert payload["write_mode"] == "read_only"
    assert payload["pipeline_status"]["inbox"]["received_count"] == 3
    assert payload["pipeline_status"]["extract"]["pending_count"] == 1
    assert payload["pipeline_status"]["extract"]["failed_count"] == 1
    assert payload["pipeline_status"]["write"]["dead_letter_count"] == 1
    assert payload["pipeline_status"]["index"]["pending_count"] == 2
    assert payload["pipeline_status"]["index"]["failed_count"] == 1
    assert payload["governance_distribution"] == {
        "candidate": 1,
        "under_review": 0,
        "promoted": 1,
        "held": 1,
        "rejected": 1,
    }
    assert payload["processing_backlog"] == {
        "pending_count": 3,
        "failed_count": 2,
        "dead_letter_count": 1,
    }
    assert payload["summary"] == {
        "object_count": 4,
        "candidate_count": 1,
        "under_review_count": 0,
        "promoted_count": 1,
        "held_count": 1,
        "rejected_count": 1,
        "processing_pending_count": 3,
        "processing_failed_count": 2,
        "dead_letter_count": 1,
        "index_pending_count": 2,
        "index_failed_count": 1,
        "index_synced_count": 1,
        "search_status": "available",
    }
    assert [item["knowledge_id"] for item in payload["latest_knowledge_objects"]] == [
        "ko-promoted",
        "ko-candidate",
        "ko-held",
    ]
    assert payload["search_availability"]["status"] == "available"
    assert payload["review_queue"]["items"]
    assert payload["material_pool"]["summary"]["interactive_extract_pending"] == 1
    assert payload["material_pool"]["summary"]["routine_retry_waiting"] == 1
    assert payload["material_pool"]["summary"]["system_bridge_pending"] == 1
    assert [item["knowledge_id"] for item in payload["recent_objects"]["items"]] == [
        "ko-promoted",
        "ko-candidate",
        "ko-held",
    ]


def test_build_knowledge_frontdoor_bundle_includes_dead_letter_hint(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor_bundle

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="routine-dl-1",
        lane="routine",
        extract_status="dead_letter",
        triage_status="pending",
        write_status="pending",
        last_error="extract failed",
        created_at="2026-04-28T10:00:00+08:00",
        updated_at="2026-04-28T10:05:00+08:00",
    )

    payload = build_knowledge_frontdoor_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        now=datetime(2026, 4, 28, 11, 10, 0),
    )

    assert payload["status"] == "ok"
    material_pool = payload["material_pool"]
    assert material_pool["summary"]["routine_dead_letter"] == 1
    assert "dead_letter_hint" in material_pool
    hint = material_pool["dead_letter_hint"]
    assert hint["suggested_tool"] == "knowledge_material_pool_dead_letters"
    assert "routine_dead_letter=1" in hint["suggested_usage"]


def test_build_knowledge_frontdoor_bundle_no_dead_letter_hint_when_zero(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_frontdoor_bundle

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="clean-item",
        lane="routine",
        extract_status="done",
        triage_status="done",
        write_status="done",
        created_at="2026-04-28T10:00:00+08:00",
        updated_at="2026-04-28T10:30:00+08:00",
    )

    payload = build_knowledge_frontdoor_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        now=datetime(2026, 4, 28, 11, 10, 0),
    )

    assert payload["status"] == "ok"
    material_pool = payload["material_pool"]
    assert material_pool["summary"]["routine_dead_letter"] == 0
    assert "dead_letter_hint" not in material_pool


def test_knowledge_views_bundle_lists_and_reads_registered_view(tmp_path):
    from services.app.knowledge_frontdoor import build_knowledge_views_bundle
    from services.knowledge.store_api import init_db
    from knowledge_base.store_views import upsert_registered_view

    db_path = tmp_path / "knowledge_base.db"
    view_path = tmp_path / "views" / "agent.md"
    view_path.parent.mkdir()
    view_path.write_text("# Agent Cockpit\n\nCompiled knowledge view content.", encoding="utf-8")
    conn = init_db(str(db_path))
    try:
        upsert_registered_view(
            conn,
            view_id="view-agent",
            view_type="topic_wiki",
            generation_params={"topic": "Agent Cockpit"},
            depends_on=["ko-1"],
            dependency_state={"object_count": 1},
            output_path=str(view_path),
            last_compiled_at="2026-04-29T10:00:00+08:00",
        )
    finally:
        conn.close()

    listing = build_knowledge_views_bundle(runtime_config={"knowledge_base": {"db_path": str(db_path)}})
    detail = build_knowledge_views_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        view_id="view-agent",
    )

    assert listing["status"] == "ok"
    assert listing["registered_views"][0]["view_id"] == "view-agent"
    assert listing["registered_views"][0]["source_metadata"]["content_available"] is True
    assert "content_summary" not in listing["registered_views"][0]
    assert detail["status"] == "ok"
    assert detail["view"]["title"] == "Agent Cockpit"
    assert detail["view"]["source_metadata"]["depends_on"] == ["ko-1"]
    assert detail["view"]["source_metadata"]["content_available"] is True
    assert "Compiled knowledge view content" in detail["view"]["content_summary"]


# ── knowledge_review_queue_list tests ──


def _init_kb_like_db_review_queue(db_path: str) -> sqlite3.Connection:
    """Helper: create a DB with only the knowledge_objects table."""
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL DEFAULT 'compiled',
            confidence TEXT NOT NULL DEFAULT 'mid',
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'shadow',
            processing_status TEXT NOT NULL DEFAULT 'written',
            governance_status TEXT NOT NULL DEFAULT 'candidate',
            index_sync_status TEXT NOT NULL DEFAULT 'pending',
            reviewed_by TEXT DEFAULT '',
            reviewed_at TEXT DEFAULT '',
            review_note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _insert_ko_review(conn, knowledge_id, title, object_type="claim", authority_level="compiled",
                      governance_status="under_review", index_sync_status="pending",
                      primary_topic="test-topic", updated_at="2026-04-12T10:00:00+08:00",
                      canonical_text="Canonical text for test", confidence="mid",
                      source_refs_json='[]'):
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, processing_status,
            governance_status, index_sync_status, reviewed_by, reviewed_at,
            review_note, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, '{}', ?, 'review_pending', 'written', ?, ?, '', '', '', ?, ?)
        """,
        (knowledge_id, object_type, title, canonical_text, authority_level, confidence,
         primary_topic, source_refs_json, governance_status, index_sync_status,
         updated_at, updated_at),
    )
    conn.commit()


def test_list_knowledge_review_queue_paginates_correctly(tmp_path):
    """构造 25+ 条 under_review，验证分页正确。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    for i in range(1, 28):
        _insert_ko_review(
            conn,
            knowledge_id=f"under-review-{i}",
            title=f"待审核对象 {i}",
            governance_status="under_review",
            primary_topic="test-topic",
            updated_at=f"2026-04-12T10:{i:02d}:00+08:00",
        )
    conn.close()

    # Page 1: limit=10, offset=0
    r1 = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=10, offset=0,
    )
    assert r1["status"] == "ok"
    assert r1["total_count"] == 27
    assert len(r1["items"]) == 10
    assert r1["has_more"] is True
    assert r1["next_offset"] == 10

    # Page 2: limit=10, offset=10
    r2 = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=10, offset=10,
    )
    assert r2["status"] == "ok"
    assert r2["total_count"] == 27
    assert len(r2["items"]) == 10
    assert r2["has_more"] is True
    assert r2["next_offset"] == 20

    # Page 3: limit=10, offset=20 — 只有 7 条剩余
    r3 = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=10, offset=20,
    )
    assert r3["status"] == "ok"
    assert r3["total_count"] == 27
    assert len(r3["items"]) == 7
    assert r3["has_more"] is False
    assert r3["next_offset"] is None


def test_list_knowledge_review_queue_defaults_to_under_review_only(tmp_path):
    """默认只返回 under_review，不返回 promoted/rejected/formal 等非 under_review。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(conn, "ur-1", "Under Review 1", governance_status="under_review")
    _insert_ko_review(conn, "ur-2", "Under Review 2", governance_status="under_review")
    _insert_ko_review(conn, "promoted-1", "Promoted", governance_status="promoted")
    _insert_ko_review(conn, "rejected-1", "Rejected", governance_status="rejected")
    _insert_ko_review(conn, "held-1", "Held", governance_status="held")
    _insert_ko_review(conn, "candidate-1", "Candidate", governance_status="candidate")
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, offset=0,
    )
    assert result["status"] == "ok"
    ids = {item["knowledge_id"] for item in result["items"]}
    # 默认 governance_status_filter="under_review"，只返回 under_review
    assert ids == {"ur-1", "ur-2"}
    assert result["total_count"] == 2


def test_list_knowledge_review_queue_topic_filter(tmp_path):
    """topic_filter 只返回指定 topic 的 under_review 对象。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(conn, "ur-a1", "Topic A 1", governance_status="under_review", primary_topic="topic-a")
    _insert_ko_review(conn, "ur-a2", "Topic A 2", governance_status="under_review", primary_topic="topic-a")
    _insert_ko_review(conn, "ur-b1", "Topic B 1", governance_status="under_review", primary_topic="topic-b")
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, offset=0, topic_filter="topic-a",
    )
    assert result["status"] == "ok"
    assert result["total_count"] == 2
    assert {item["knowledge_id"] for item in result["items"]} == {"ur-a1", "ur-a2"}


def test_list_knowledge_review_queue_object_type_filter(tmp_path):
    """object_type_filter 只返回指定 object_type 的 under_review 对象。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(conn, "ur-claim-1", "Claim 1", object_type="claim", governance_status="under_review")
    _insert_ko_review(conn, "ur-proc-1", "Procedure 1", object_type="procedure", governance_status="under_review")
    _insert_ko_review(conn, "ur-claim-2", "Claim 2", object_type="claim", governance_status="under_review")
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, offset=0, object_type_filter="claim",
    )
    assert result["status"] == "ok"
    assert result["total_count"] == 2
    assert {item["knowledge_id"] for item in result["items"]} == {"ur-claim-1", "ur-claim-2"}


def test_list_knowledge_review_queue_fields_populated(tmp_path):
    """验证 items 字段：excerpt / source_ref_count / index_sync_status 等字段可用。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(
        conn, "ur-fields", "Fields Test", object_type="claim",
        governance_status="under_review", index_sync_status="synced",
        primary_topic="test-topic", authority_level="compiled",
        confidence="high", canonical_text="这是用来验证字段完整性的文本内容。",
        source_refs_json='[{"document_id": "doc-1", "url": "https://example.com"}]',
        updated_at="2026-04-12T10:00:00+08:00",
    )
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=10, offset=0,
    )

    assert result["status"] == "ok"
    item = result["items"][0]
    assert item["knowledge_id"] == "ur-fields"
    assert item["title"] == "Fields Test"
    assert item["object_type"] == "claim"
    assert item["primary_topic"] == "test-topic"
    assert item["governance_status"] == "under_review"
    assert item["authority_level"] == "compiled"
    assert item["confidence"] == "high"
    assert item["index_sync_status"] == "synced"
    assert item["source_ref_count"] == 1
    assert "验证字段完整性" in item["summary_excerpt"]
    assert "2026-04-12" in item["updated_at"]


def test_list_knowledge_review_queue_degraded_when_db_missing(tmp_path):
    """数据库缺失时返回 degraded 状态。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "missing.db")}},
    )
    assert result["status"] == "degraded"
    assert result["reason"] == "knowledge_base_not_initialized"
    assert result["total_count"] == 0
    assert result["items"] == []
    assert result["has_more"] is False


def test_list_knowledge_review_queue_respects_max_limit(tmp_path):
    """limit 超过 100 时被 clamp 到 100。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=200, offset=0,
    )
    assert result["limit"] == 100


def test_list_knowledge_review_queue_governance_status_filter(tmp_path):
    """governance_status_filter 支持逗号分隔的多个状态。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(conn, "ur-1", "UR 1", governance_status="under_review")
    _insert_ko_review(conn, "cand-1", "Candidate 1", governance_status="candidate")
    _insert_ko_review(conn, "held-1", "Held 1", governance_status="held")
    conn.close()

    # 默认只返回 under_review
    r_default = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20,
    )
    assert {item["knowledge_id"] for item in r_default["items"]} == {"ur-1"}

    # 显式传 under_review 只返回 under_review
    r_ur = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, governance_status_filter="under_review",
    )
    assert {item["knowledge_id"] for item in r_ur["items"]} == {"ur-1"}

    # 逗号分隔可返回 base set {candidate,under_review} 内的多个状态
    r_multi = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, governance_status_filter="under_review,candidate",
    )
    assert {item["knowledge_id"] for item in r_multi["items"]} == {"ur-1", "cand-1"}


def test_list_knowledge_review_queue_combined_filters(tmp_path):
    """topic + object_type + governance_status 组合筛选。"""
    from services.app.knowledge.frontdoor import list_knowledge_review_queue

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db_review_queue(str(db_path))
    _insert_ko_review(conn, "ur-claim-t1", "UR Claim T1", object_type="claim",
                      governance_status="under_review", primary_topic="topic-1")
    _insert_ko_review(conn, "ur-proc-t1", "UR Proc T1", object_type="procedure",
                      governance_status="under_review", primary_topic="topic-1")
    _insert_ko_review(conn, "ur-claim-t2", "UR Claim T2", object_type="claim",
                      governance_status="under_review", primary_topic="topic-2")
    conn.close()

    result = list_knowledge_review_queue(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=20, offset=0,
        topic_filter="topic-1",
        object_type_filter="claim",
        governance_status_filter="under_review",
    )
    assert result["status"] == "ok"
    assert result["total_count"] == 1
    assert result["items"][0]["knowledge_id"] == "ur-claim-t1"


def test_knowledge_frontdoor_bundle_includes_pagination_hint(tmp_path):
    """knowledge_frontdoor_bundle 在 review_queue 中暴露 pagination_hint。"""
    from services.app.knowledge.frontdoor import build_knowledge_frontdoor_bundle
    from datetime import datetime

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_knowledge_object(
        conn,
        knowledge_id="ur-1",
        title="Under Review 1",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="under_review",
        primary_topic="test-topic",
        updated_at="2026-04-12T10:00:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="ur-2",
        title="Under Review 2",
        object_type="claim",
        authority_level="compiled",
        status="review_pending",
        governance_status="under_review",
        primary_topic="test-topic",
        updated_at="2026-04-12T10:05:00+08:00",
    )
    _insert_knowledge_object(
        conn,
        knowledge_id="promoted-1",
        title="Promoted",
        object_type="claim",
        authority_level="formal",
        status="promoted",
        governance_status="promoted",
        primary_topic="test-topic",
        updated_at="2026-04-12T10:10:00+08:00",
    )
    conn.close()

    payload = build_knowledge_frontdoor_bundle(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=1,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert payload["status"] == "ok"
    hint = payload.get("review_queue", {}).get("pagination_hint")
    assert hint is not None
    assert hint["review_queue_total_count"] == 2
    assert hint["has_more"] is True
    assert hint["suggested_tool"] == "knowledge_review_queue_list"
