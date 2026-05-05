from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json

import pytest

from knowledge_base.store import get_registered_view, init_db, record_knowledge_feedback, upsert_registered_view
from services.app.knowledge_view_factory import compile_registered_view, refresh_stale_views


@pytest.fixture(autouse=True)
def _disable_live_llm_for_view_factory_tests(monkeypatch):
    for key in ("QWEN_API_KEY", "OPENAI_API_KEY", "QWEN_BASE_URL", "OPENAI_BASE_URL"):
        monkeypatch.setenv(key, "")


def _seed_ckr_db(db_path: Path) -> None:
    conn = init_db(str(db_path))
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "topic-1",
            "topic",
            "AI Agents",
            "主题聚合：AI Agents",
            "compiled",
            "mid",
            "ai-agents",
            json.dumps({}),
            json.dumps([{"document_id": "doc-1"}]),
            "shadow",
            "2026-04-12T00:00:00+00:00",
            "2026-04-12T00:00:00+00:00",
        ),
    )
    conn.executemany(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "event-1",
                "event",
                "Agent Runtime Shift",
                "框架竞争正在转向 runtime discipline。",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({}),
                json.dumps([{"document_id": "doc-1"}]),
                "shadow",
                "2026-04-15T00:00:00+00:00",
                "2026-04-15T00:00:00+00:00",
            ),
            (
                "claim-1",
                "claim",
                "CLI-first 仍重要",
                "CLI-first 仍然更利于生产控制。",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({}),
                json.dumps([{"document_id": "doc-1"}]),
                "shadow",
                "2026-04-15T00:00:00+00:00",
                "2026-04-15T00:00:00+00:00",
            ),
        ],
    )
    conn.executemany(
        """
        INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            ("rel-1", "event-1", "belongs_to", "topic-1", "2026-04-15T00:00:00+00:00"),
            ("rel-2", "claim-1", "derived_from", "event-1", "2026-04-15T00:00:00+00:00"),
        ],
    )
    conn.commit()
    conn.close()


def test_compile_registered_view_writes_markdown_and_updates_registry(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-1",
        view_type="event_dossier",
        generation_params={"knowledge_id": "event-1"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "event-1.md"),
    )
    conn.close()

    result = compile_registered_view(db_path=str(db_path), view_id="view-1")

    assert result["status"] == "ok"
    assert Path(result["output_path"]).exists()
    compiled_text = Path(result["output_path"]).read_text(encoding="utf-8")
    assert "<!-- BEGIN SYSTEM GENERATED -->" in compiled_text
    assert "<!-- BEGIN USER NOTES -->" in compiled_text
    assert "# Agent Runtime Shift" in compiled_text

    check_conn = init_db(str(db_path))
    saved = get_registered_view(check_conn, "view-1")
    check_conn.close()
    assert saved["last_compiled_at"]
    assert "event-1" in saved["depends_on"]
    assert "claim-1" in saved["depends_on"]
    assert saved["dependency_state"]["object_count"] >= 3


def test_refresh_stale_views_rebuilds_changed_auto_views_only(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-auto",
        view_type="topic_chronicle",
        generation_params={"topic": "ai-agents"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "topic.md"),
        allow_auto_refresh=True,
    )
    upsert_registered_view(
        conn,
        view_id="view-manual",
        view_type="event_dossier",
        generation_params={"knowledge_id": "event-1"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "manual.md"),
        allow_auto_refresh=False,
    )
    conn.close()

    compile_registered_view(db_path=str(db_path), view_id="view-auto")
    compile_registered_view(db_path=str(db_path), view_id="view-manual")

    first = refresh_stale_views(db_path=str(db_path))
    assert first["refreshed"] == 0

    update_conn = init_db(str(db_path))
    update_conn.execute(
        "UPDATE knowledge_objects SET canonical_text = ?, updated_at = ? WHERE id = ?",
        ("CLI-first 更利于生产环境控制。", "2026-04-20T00:00:00+00:00", "claim-1"),
    )
    update_conn.commit()
    update_conn.close()

    second = refresh_stale_views(db_path=str(db_path))
    assert second["refreshed"] == 1
    assert second["refreshed_view_ids"] == ["view-auto"]


def test_compile_registered_view_preserves_user_notes_block(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-note",
        view_type="event_dossier",
        generation_params={"knowledge_id": "event-1"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "event-note.md"),
    )
    conn.close()

    first = compile_registered_view(db_path=str(db_path), view_id="view-note")
    view_path = Path(first["output_path"])
    original = view_path.read_text(encoding="utf-8")
    edited = original.replace(
        "<!-- BEGIN USER NOTES -->\n\n<!-- END USER NOTES -->",
        "<!-- BEGIN USER NOTES -->\n人工补充：这里需要保留我的判断。\n<!-- END USER NOTES -->",
    )
    view_path.write_text(edited, encoding="utf-8")

    update_conn = init_db(str(db_path))
    update_conn.execute(
        "UPDATE knowledge_objects SET canonical_text = ?, updated_at = ? WHERE id = ?",
        ("框架竞争开始收敛到 runtime discipline 与运维控制。", "2026-04-22T00:00:00+00:00", "event-1"),
    )
    update_conn.commit()
    update_conn.close()

    second = compile_registered_view(db_path=str(db_path), view_id="view-note")
    refreshed = Path(second["output_path"]).read_text(encoding="utf-8")

    assert "人工补充：这里需要保留我的判断。" in refreshed
    assert "runtime discipline 与运维控制" in refreshed


def test_compile_registered_view_preserves_notes_outside_markers(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-outside-note",
        view_type="event_dossier",
        generation_params={"knowledge_id": "event-1"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "event-outside-note.md"),
    )
    conn.close()

    first = compile_registered_view(db_path=str(db_path), view_id="view-outside-note")
    view_path = Path(first["output_path"])
    original = view_path.read_text(encoding="utf-8")
    view_path.write_text(original + "\n\n人工补充：这段写在保护块外，也不能丢。\n", encoding="utf-8")

    second = compile_registered_view(db_path=str(db_path), view_id="view-outside-note")
    refreshed = Path(second["output_path"]).read_text(encoding="utf-8")

    assert "人工补充：这段写在保护块外，也不能丢。" in refreshed


def test_refresh_stale_views_rebuilds_when_feedback_changes(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-feedback",
        view_type="event_dossier",
        generation_params={"knowledge_id": "event-1"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "event-feedback.md"),
        allow_auto_refresh=True,
    )
    conn.close()

    compile_registered_view(db_path=str(db_path), view_id="view-feedback")

    update_conn = init_db(str(db_path))
    record_knowledge_feedback(
        update_conn,
        knowledge_id="event-1",
        feedback_type="review_note",
        feedback_text="需要补一条关于生产约束的说明。",
        created_by="tester",
        now=datetime(2026, 4, 23, tzinfo=timezone.utc),
    )
    update_conn.close()

    result = refresh_stale_views(db_path=str(db_path))
    assert result["refreshed"] == 1
    assert result["refreshed_view_ids"] == ["view-feedback"]


def test_compile_registered_view_supports_topic_wiki(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-topic-wiki",
        view_type="topic_wiki",
        generation_params={"topic": "ai-agents", "min_authority": "compiled"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "topic-wiki.md"),
    )
    conn.close()

    result = compile_registered_view(db_path=str(db_path), view_id="view-topic-wiki")

    assert result["status"] == "ok"
    compiled_text = Path(result["output_path"]).read_text(encoding="utf-8")
    assert "# AI Agents" in compiled_text
    assert "事件：[[agent-runtime-shift]]" in compiled_text
    assert "CLI-first 仍然更利于生产控制。" in compiled_text
    assert set(result["depends_on"]) == {"topic-1", "event-1", "claim-1"}


def test_compile_registered_view_supports_filtered_period_view(tmp_path):
    db_path = tmp_path / "knowledge.db"
    _seed_ckr_db(db_path)
    conn = init_db(str(db_path))
    upsert_registered_view(
        conn,
        view_id="view-filtered-period",
        view_type="filtered_period_view",
        generation_params={"topic": "ai-agents", "period": "monthly", "year": 2026, "month": 4},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "views" / "filtered-period.md"),
    )
    conn.close()

    result = compile_registered_view(db_path=str(db_path), view_id="view-filtered-period")

    assert result["status"] == "ok"
    compiled_text = Path(result["output_path"]).read_text(encoding="utf-8")
    assert "知识视图" in compiled_text
    assert "topic: [[ai-agents]]" in compiled_text
    assert "CLI-first 仍然更利于生产控制。" in compiled_text
    assert set(result["depends_on"]) == {"topic-1", "event-1", "claim-1"}
