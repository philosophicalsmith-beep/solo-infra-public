"""Tests for knowledge material pool dead letters read-only surface."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime


def test_build_dead_letters_lists_routine_dead_letters(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="dl-1",
        title="死信 A - extract failed",
        source_type="web_url",
        lane="routine",
        extract_status="dead_letter",
        triage_status="pending",
        write_status="pending",
        last_error="extract_timeout",
        attempt_count=3,
        created_at="2026-04-12T10:00:00+08:00",
        updated_at="2026-04-12T10:05:00+08:00",
    )
    _insert_inbox_item(
        conn,
        inbox_id="dl-2",
        title="死信 B - extract failed",
        source_type="rss",
        lane="routine",
        extract_status="dead_letter",
        triage_status="pending",
        write_status="pending",
        last_error="",
        provenance_json=json.dumps({"last_error_kind": "parse_failure"}),
        attempt_count=5,
        created_at="2026-04-12T09:00:00+08:00",
        updated_at="2026-04-12T09:10:00+08:00",
    )
    _insert_inbox_item(
        conn,
        inbox_id="normal-1",
        title="正常 item",
        source_type="rss",
        lane="routine",
        extract_status="done",
        triage_status="done",
        write_status="done",
        created_at="2026-04-12T08:00:00+08:00",
        updated_at="2026-04-12T08:30:00+08:00",
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["surface"] == "knowledge_material_pool_dead_letters"
    assert result["write_mode"] == "read_only"
    assert result["lane_filter"] == "routine"
    assert result["failure_stage_filter"] == ""
    assert result["total_count"] == 2
    assert len(result["items"]) == 2
    assert result["has_more"] is False
    assert result["next_offset"] is None

    item1 = result["items"][0]
    assert item1["inbox_id"] in {"dl-1", "dl-2"}
    assert item1["failure_stage"] in {"extract", "triage", "write"}
    assert item1["extract_status"] == "dead_letter"
    if item1["inbox_id"] == "dl-1":
        assert item1["failure_reason"] == "extract_timeout"
        assert item1["retry_count"] == 3
    elif item1["inbox_id"] == "dl-2":
        assert item1["failure_reason"] == "parse_failure"
        assert item1["retry_count"] == 5


def test_dead_letters_excludes_other_lanes_by_default(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(conn, inbox_id="routine-dl", lane="routine", extract_status="dead_letter")
    _insert_inbox_item(conn, inbox_id="interactive-dl", lane="interactive", extract_status="dead_letter")
    _insert_inbox_item(conn, inbox_id="longform-dl", lane="longform_video", extract_status="dead_letter")
    _insert_inbox_item(conn, inbox_id="bridge-dl", lane="system_bridge", extract_status="dead_letter")

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["total_count"] == 1
    assert result["items"][0]["inbox_id"] == "routine-dl"


def test_dead_letters_lane_filter_all(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(conn, inbox_id="routine-dl", lane="routine", extract_status="dead_letter")
    _insert_inbox_item(conn, inbox_id="interactive-dl", lane="interactive", extract_status="dead_letter")
    _insert_inbox_item(conn, inbox_id="longform-dl", lane="longform_video", extract_status="dead_letter")

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        lane_filter="all",
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["lane_filter"] == "all"
    assert result["total_count"] == 3


def test_dead_letters_lists_interactive_telegram_image_extract_failures(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="interactive-image-dl",
        title="Telegram 图片",
        source_type="telegram_image",
        source_channel="telegram",
        lane="interactive",
        extract_status="dead_letter",
        triage_status="pending",
        write_status="pending",
        last_error="unsupported_vision_extract: vision extract not implemented for telegram image attachment",
        provenance_json=json.dumps(
            {
                "attachment_kind": "image",
                "last_error_kind": "unsupported_vision_extract",
                "vision_extract_status": "unsupported",
            }
        ),
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        lane_filter="interactive",
        failure_stage_filter="extract",
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["total_count"] == 1
    item = result["items"][0]
    assert item["inbox_id"] == "interactive-image-dl"
    assert item["lane"] == "interactive"
    assert item["source_type"] == "telegram_image"
    assert item["failure_stage"] == "extract"
    assert item["failure_reason"] == "unsupported_vision_extract: vision extract not implemented for telegram image attachment"


def test_dead_letters_effective_lane_with_empty_column(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="empty-lane-watch",
        lane="",
        url="https://www.youtube.com/watch?v=abc",
        extract_status="dead_letter",
    )
    _insert_inbox_item(
        conn,
        inbox_id="empty-lane-embed",
        lane="",
        url="https://www.youtube.com/embed/xyz",
        extract_status="dead_letter",
    )
    _insert_inbox_item(
        conn,
        inbox_id="empty-lane-short",
        lane="",
        url="https://youtu.be/def",
        extract_status="dead_letter",
    )
    _insert_inbox_item(
        conn,
        inbox_id="empty-lane-no-special",
        lane="",
        url="https://example.com/article",
        extract_status="dead_letter",
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        lane_filter="all",
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    items_by_id = {item["inbox_id"]: item for item in result["items"]}
    assert items_by_id["empty-lane-watch"]["lane"] == "longform_video"
    assert items_by_id["empty-lane-embed"]["lane"] == "longform_video"
    assert items_by_id["empty-lane-short"]["lane"] == "longform_video"
    assert items_by_id["empty-lane-no-special"]["lane"] == "routine"


def test_dead_letters_failure_stage_filter(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(conn, inbox_id="extract-dl", lane="routine", extract_status="dead_letter", triage_status="pending", write_status="pending")
    _insert_inbox_item(conn, inbox_id="triage-dl", lane="routine", extract_status="done", triage_status="dead_letter", write_status="pending")
    _insert_inbox_item(conn, inbox_id="write-dl", lane="routine", extract_status="done", triage_status="done", write_status="dead_letter")

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        failure_stage_filter="extract",
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    assert result["failure_stage_filter"] == "extract"
    assert result["total_count"] == 1
    assert result["items"][0]["inbox_id"] == "extract-dl"
    assert result["items"][0]["failure_stage"] == "extract"


def test_dead_letters_failure_reason_fallback(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="no-error-no-provenance",
        lane="routine",
        extract_status="dead_letter",
        last_error="",
        provenance_json="{}",
    )
    _insert_inbox_item(
        conn,
        inbox_id="provenance-error-kind",
        lane="routine",
        extract_status="dead_letter",
        last_error="",
        provenance_json=json.dumps({"extract_error_kind": "connection_refused"}),
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    items_by_id = {item["inbox_id"]: item for item in result["items"]}
    assert items_by_id["no-error-no-provenance"]["failure_reason"] == "unknown"
    assert items_by_id["provenance-error-kind"]["failure_reason"] == "connection_refused"


def test_dead_letters_pagination(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    for i in range(10):
        _insert_inbox_item(
            conn,
            inbox_id=f"dl-{i:02d}",
            lane="routine",
            extract_status="dead_letter",
            created_at=f"2026-04-12T0{i}:00:00+08:00",
            updated_at=f"2026-04-12T0{i}:05:00+08:00",
        )

    page1 = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        offset=0,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )
    assert page1["total_count"] == 10
    assert len(page1["items"]) == 3
    assert page1["has_more"] is True
    assert page1["next_offset"] == 3

    page2 = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        offset=3,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )
    assert page2["total_count"] == 10
    assert len(page2["items"]) == 3
    assert page2["has_more"] is True
    assert page2["next_offset"] == 6

    last_page = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=3,
        offset=9,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )
    assert last_page["total_count"] == 10
    assert len(last_page["items"]) == 1
    assert last_page["has_more"] is False
    assert last_page["next_offset"] is None


def test_dead_letters_degrades_when_db_missing(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(tmp_path / "missing.db")}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "degraded"
    assert result["reason"] == "knowledge_base_not_initialized"
    assert result["total_count"] == 0
    assert result["items"] == []


def test_dead_letters_degrades_when_schema_not_ready(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "empty.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.commit()
    conn.close()

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "degraded"
    assert result["reason"] == "knowledge_schema_not_ready"


def test_dead_letters_item_has_all_required_fields(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(
        conn,
        inbox_id="full-dl",
        title="完整测试死信",
        source_type="web_url",
        source_channel="api",
        url="https://example.com/article",
        lane="routine",
        extract_status="dead_letter",
        triage_status="pending",
        write_status="pending",
        last_error="https_timeout",
        attempt_count=3,
        next_retry_at="2026-04-12T12:00:00+08:00",
        document_id="doc-abc",
        route_decision="knowledge",
        raw_content="这是正文内容，用于测试 excerpt 截断。",
        created_at="2026-04-12T10:00:00+08:00",
        updated_at="2026-04-12T10:05:00+08:00",
    )

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["status"] == "ok"
    item = result["items"][0]
    required_fields = [
        "inbox_id", "title", "source_url", "source_type", "source_channel",
        "lane", "failure_stage", "failure_reason", "retry_count",
        "next_retry_at", "created_at", "updated_at",
        "extract_status", "triage_status", "write_status",
        "document_id", "route_decision", "raw_content_excerpt",
    ]
    for field in required_fields:
        assert field in item, f"missing required field: {field}"

    assert item["inbox_id"] == "full-dl"
    assert item["title"] == "完整测试死信"
    assert item["source_url"] == "https://example.com/article"
    assert item["source_type"] == "web_url"
    assert item["source_channel"] == "api"
    assert item["failure_stage"] == "extract"
    assert item["failure_reason"] == "https_timeout"
    assert item["retry_count"] == 3
    assert item["document_id"] == "doc-abc"
    assert item["route_decision"] == "knowledge"
    assert "正文内容" in item["raw_content_excerpt"]


def test_dead_letters_identifies_write_stage(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(conn, inbox_id="write-dl", lane="routine", extract_status="done", triage_status="done", write_status="dead_letter")

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["total_count"] == 1
    assert result["items"][0]["failure_stage"] == "write"


def test_dead_letters_identifies_triage_stage(tmp_path):
    from services.app.knowledge.material_pool_dead_letters import (
        build_knowledge_material_pool_dead_letters,
    )

    db_path = tmp_path / "knowledge_base.db"
    conn = _init_kb_like_db(str(db_path))
    _insert_inbox_item(conn, inbox_id="triage-dl", lane="routine", extract_status="done", triage_status="dead_letter", write_status="pending")

    result = build_knowledge_material_pool_dead_letters(
        runtime_config={"knowledge_base": {"db_path": str(db_path)}},
        limit=50,
        now=datetime(2026, 4, 12, 11, 0, 0),
    )

    assert result["total_count"] == 1
    assert result["items"][0]["failure_stage"] == "triage"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _init_kb_like_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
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
    created_at: str = "2026-04-12T10:00:00+08:00",
    updated_at: str = "2026-04-12T10:00:00+08:00",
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
