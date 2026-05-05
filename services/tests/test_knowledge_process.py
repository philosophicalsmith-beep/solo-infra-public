"""Tests for knowledge_process — unified processing pipeline."""

from __future__ import annotations

import json

import pytest

from services.app.knowledge_process import process_knowledge_items
from services.app.knowledge_pipeline.schemas import TriageCandidate, TriageResult


@pytest.fixture
def kb_conn():
    """In-memory SQLite with full CKR schema for testing."""
    from knowledge_base.store import init_db
    conn = init_db(":memory:")
    return conn


def _make_item(
    title: str,
    content: str,
    source_type: str = "freshrss_knowledge",
    *,
    url: str = "",
    embedded_content_authoritative: bool = False,
) -> dict:
    provenance = {}
    if url:
        provenance["url"] = url
    if embedded_content_authoritative:
        provenance["embedded_content_authoritative"] = True
    return {
        "title": title,
        "content": content,
        "source_type": source_type,
        "status": "imported",
        "document_id": f"test-{hash(title) % 10000}",
        "provenance": provenance,
    }


def test_process_empty_items(kb_conn):
    report = process_knowledge_items(conn=kb_conn, normalized_items=[])
    assert report["total_items"] == 0
    assert report["processed"] == 0
    assert report["skipped"] == 0


def test_process_skips_non_imported(kb_conn):
    items = [_make_item("Test", "Body")]
    items[0]["status"] = "processed"
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["skipped"] == 1
    assert report["processed"] == 0


def test_process_skips_empty_title(kb_conn):
    items = [_make_item("", "Some content")]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["skipped"] == 1


def test_process_skips_empty_content(kb_conn):
    items = [_make_item("Good Title", "")]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["skipped"] == 1


def test_process_routes_items(kb_conn):
    """Items go through triage and get routed. Without LLM, triage uses fast lane."""
    items = [
        _make_item("全球供应链重构分析", "深度分析全球供应链在2026年的重要变化趋势和影响因素"),
        _make_item("简短新闻", "今日无事发生"),
    ]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["total_items"] == 2
    assert report["processed"] == 2
    total_routes = sum(report["routes"].values())
    assert total_routes == 2


def test_process_source_agnostic(kb_conn):
    """Pipeline doesn't care about source_type — all go through same path."""
    items = [
        _make_item("From FreshRSS", "Deep analysis content here with substance", "freshrss_knowledge"),
        _make_item("From YouTube", "Transcript of important video discussion", "youtube_transcript"),
        _make_item("From Telegram", "Forwarded article about technology trends", "telegram_import"),
        _make_item("From Staging", "Research notes on geopolitical analysis", "staging_markdown"),
    ]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["total_items"] == 4
    assert report["processed"] == 4
    assert report["errors"] == []


def test_process_knowledge_items_uses_authoritative_embedded_content_without_fetching_url(kb_conn, monkeypatch):
    from services.app.knowledge_pipeline import inbox_extract

    def fail_if_called(url):
        raise AssertionError(f"unexpected network extraction for {url}")

    monkeypatch.setattr(inbox_extract, "extract_from_url", fail_if_called)

    report = process_knowledge_items(
        conn=kb_conn,
        normalized_items=[
            _make_item(
                "本地正文优先",
                "这是一段已经由上游提供的正文，单测不应该再访问公网 URL。",
                url="https://example.com/test/embedded-authoritative",
                embedded_content_authoritative=True,
            )
        ],
    )

    assert report["processed"] == 1
    assert report["errors"] == []
    inbox_row = kb_conn.execute(
        """
        SELECT extract_status, raw_content, provenance_json
        FROM knowledge_inbox
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert inbox_row is not None
    assert inbox_row["extract_status"] == "done"
    assert "这是一段已经由上游提供的正文" in inbox_row["raw_content"]
    assert json.loads(inbox_row["provenance_json"])["extraction_method"] == "embedded_content"


def test_process_knowledge_items_fetches_url_when_embedded_content_is_not_authoritative(kb_conn, monkeypatch):
    from services.app.knowledge_pipeline import inbox_extract

    calls = []

    def fake_extract_from_url(url):
        calls.append(url)
        return {
            "title": "URL 抓取后的完整标题",
            "text": "这是通过 URL 抓取到的完整正文，不应继续使用上游摘要。",
            "url": url,
            "extraction_method": "test_url_fetch",
        }

    monkeypatch.setattr(inbox_extract, "extract_from_url", fake_extract_from_url)

    report = process_knowledge_items(
        conn=kb_conn,
        normalized_items=[
            _make_item(
                "上游摘要标题",
                "上游摘要",
                url="https://example.com/test/full-body-required",
            )
        ],
    )

    assert calls == ["https://example.com/test/full-body-required"]
    assert report["processed"] == 1
    assert report["errors"] == []
    inbox_row = kb_conn.execute(
        """
        SELECT title, raw_content, provenance_json
        FROM knowledge_inbox
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert inbox_row is not None
    assert inbox_row["title"] == "URL 抓取后的完整标题"
    assert "通过 URL 抓取到的完整正文" in inbox_row["raw_content"]
    assert json.loads(inbox_row["provenance_json"])["extraction_method"] == "test_url_fetch"


def test_process_report_structure(kb_conn):
    """Report has all expected fields."""
    report = process_knowledge_items(conn=kb_conn, normalized_items=[])
    assert "total_items" in report
    assert "processed" in report
    assert "skipped" in report
    assert "routes" in report
    assert "objects_written" in report
    assert "relations_written" in report
    assert "materials_archived" in report
    assert "item_results" in report
    assert "index_report" in report
    assert "errors" in report


def test_process_telegram_note_routes_into_knowledge_pipeline(kb_conn):
    """telegram_note now follows the knowledge inbox path instead of archive-only."""
    items = [
        {
            "title": "碎片想法：试试新方法",
            "content": "碎片想法：试试新的知识抽取方法，并记录适用边界。",
            "source_type": "telegram_note",
            "status": "imported",
            "document_id": "note-test-001",
            "provenance": {"capture_mode": "quick_note"},
        }
    ]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["total_items"] == 1
    assert report["processed"] == 1
    assert report["routes"]["knowledge"] + report["routes"]["review"] == 1
    assert report["materials_archived"] == 0
    assert report["objects_written"] >= 1
    assert report["errors"] == []
    assert kb_conn.execute("SELECT COUNT(*) AS count FROM knowledge_objects").fetchone()["count"] >= 1


def test_process_non_telegram_note_can_still_archive_only(kb_conn):
    """Archive-only behavior still exists for non-Telegram scratch notes."""
    items = [
        {
            "title": "快笔记",
            "content": "快笔记内容",
            "source_type": "scratchpad_note",
            "status": "imported",
            "document_id": "note-test-002",
            "provenance": {},
        },
        _make_item("正常知识内容", "深度分析全球供应链在2026年的重要变化趋势"),
    ]
    report = process_knowledge_items(conn=kb_conn, normalized_items=items)
    assert report["total_items"] == 2
    assert report["processed"] == 2
    assert report["routes"]["archive_only"] >= 1
    assert report["errors"] == []


def test_process_knowledge_items_writes_chinese_knowledge_objects(kb_conn):
    report = process_knowledge_items(
        conn=kb_conn,
        normalized_items=[
            _make_item(
                "AI 安全分析",
                "这份材料讨论模型越狱、攻击链放大与企业防护策略。",
            )
        ],
        llm_extract_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="AI 安全治理",
            object_candidates=[
                TriageCandidate(
                    object_type="topic",
                    title="AI 安全治理",
                    canonical_text="主题聚合：AI 安全治理",
                ),
                TriageCandidate(
                    object_type="claim",
                    title="模型越狱风险正在上升",
                    canonical_text="生成式模型正在放大攻击链自动化风险，企业需要补充更强的防护约束。",
                ),
            ],
        ),
    )

    assert report["objects_written"] >= 2
    rows = kb_conn.execute(
        "SELECT title, canonical_text FROM knowledge_objects ORDER BY created_at DESC LIMIT 2"
    ).fetchall()
    assert rows
    for row in rows:
        assert any("\u4e00" <= char <= "\u9fff" for char in row["title"])
        assert any("\u4e00" <= char <= "\u9fff" for char in row["canonical_text"])


def test_process_knowledge_items_records_inbox_flow_before_writing_objects(kb_conn):
    report = process_knowledge_items(
        conn=kb_conn,
        normalized_items=[
            _make_item(
                "知识入口统一收件",
                "这份材料用于验证 compat 入口会先写入 knowledge_inbox，再进入 triage 和 write。",
                source_type="wiki_bridge",
            )
        ],
        llm_extract_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="知识入口统一收件",
            object_candidates=[
                TriageCandidate(
                    object_type="event",
                    title="知识入口统一收件",
                    canonical_text="所有正式知识材料都要先进入统一 inbox。",
                ),
                TriageCandidate(
                    object_type="topic",
                    title="知识入口",
                    canonical_text="知识层统一入口主题。",
                ),
            ],
        ),
    )

    assert report["processed"] == 1
    inbox_row = kb_conn.execute(
        """
        SELECT source_type, ingest_status, extract_status, triage_status, write_status
        FROM knowledge_inbox
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert inbox_row is not None
    assert inbox_row["source_type"] == "wiki_bridge"
    assert inbox_row["ingest_status"] == "done"
    assert inbox_row["extract_status"] == "done"
    assert inbox_row["triage_status"] == "done"
    assert inbox_row["write_status"] == "done"
    assert kb_conn.execute("SELECT COUNT(*) AS count FROM knowledge_objects").fetchone()["count"] >= 2
