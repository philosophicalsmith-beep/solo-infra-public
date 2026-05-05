from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3

from services.app.knowledge_wiki_compile import (
    CompilePlan,
    TopicPagePayload,
    build_wiki_from_ckr,
    compile_wiki_from_ckr,
    execute,
    lint_workspace,
    preview_sources,
)


def _build_human_notes_path(tmp_path: Path) -> str:
    return str(tmp_path / "human" / "notes")


def _build_runtime_config(tmp_path: Path) -> dict:
    return {
        "llm": {
            "base_url": "https://example.test/v1",
            "api_key": "test-key",
            "model": "qwen-test",
        },
        "knowledge_base": {
            "db_path": str(tmp_path / "knowledge_base.db"),
        },
        "knowledge_wiki": {
            "archive_documents_path": str(tmp_path / "archive" / "knowledge" / "documents"),
            "source_types": ["daily_briefing_archive"],
        },
    }


def _write_kb_doc(tmp_path: Path, *, doc_id: str, title: str, created_at: str, body: str) -> None:
    archive_dir = tmp_path / "archive" / "knowledge" / "documents" / "2026" / "04"
    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / f"{doc_id}.md").write_text(
        "\n".join(
            [
                "---",
                f'title: "{title}"',
                'source_type: "daily_briefing_archive"',
                "---",
                "",
                body,
                "",
            ]
        ),
        encoding="utf-8",
    )


def _init_kb_db(db_path: Path, *, doc_id: str, title: str, created_at: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            source_type TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            file_path TEXT DEFAULT '',
            tags TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}',
            chunk_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO documents (id, title, url, source_type, content_hash, tags, metadata_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc_id,
            title,
            "https://example.test/article",
            "daily_briefing_archive",
            "hash-1",
            json.dumps(["agent", "infra"], ensure_ascii=False),
            json.dumps({"summary": "总结了 agent framework 的最新演进。"}, ensure_ascii=False),
            created_at,
        ),
    )
    conn.commit()
    conn.close()


def _init_ckr_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL,
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_relations (
            id TEXT PRIMARY KEY,
            subject_id TEXT NOT NULL,
            relation_type TEXT NOT NULL,
            object_id TEXT NOT NULL,
            created_at TEXT NOT NULL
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
    conn.executemany(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "topic-1",
                "topic",
                "AI Agents",
                "主题聚合：AI Agents",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
                json.dumps([{"document_id": "doc-1"}], ensure_ascii=False),
                "shadow",
                "2026-04-12T00:00:00+00:00",
                "2026-04-12T00:00:00+00:00",
            ),
            (
                "event-topic-1",
                "event",
                "Agent Runtime Shift",
                "框架竞争开始转向 runtime discipline 与运维控制。",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
                json.dumps([{"document_id": "doc-1"}], ensure_ascii=False),
                "shadow",
                "2026-04-12T00:00:00+00:00",
                "2026-04-12T00:00:00+00:00",
            ),
            (
                "claim-1",
                "claim",
                "CLI-first 仍重要",
                "CLI-first agent 在可控性上仍有明显优势。",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
                json.dumps([{"document_id": "doc-1"}], ensure_ascii=False),
                "shadow",
                "2026-04-12T00:00:00+00:00",
                "2026-04-12T00:00:00+00:00",
            ),
            (
                "procedure-1",
                "procedure",
                "部署验证步骤",
                "先本地验证，再受控部署。",
                "compiled",
                "mid",
                "ai-agents",
                json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
                json.dumps([{"document_id": "doc-1"}], ensure_ascii=False),
                "shadow",
                "2026-04-12T00:00:00+00:00",
                "2026-04-12T00:00:00+00:00",
            ),
        ],
    )
    conn.commit()
    conn.close()


def _fake_llm_runner(*, response_model, messages, config):
    del messages
    del config
    if response_model is CompilePlan:
        return CompilePlan(
            pages=[
                {
                    "slug": "ai-agent-frameworks",
                    "title": "AI Agent Frameworks",
                    "why_update": "新归档材料补充了框架分层与 orchestration 视角。",
                    "document_ids": ["doc-agent-1"],
                }
            ]
        )
    if response_model is TopicPagePayload:
        return TopicPagePayload(
            title="AI Agent Frameworks",
            slug="ai-agent-frameworks",
            overview="聚焦 AI Agent 框架的当前理解与演进脉络。",
            current_understanding=[
                "框架差异正在从『能不能调用工具』转向『状态管理和 orchestration 设计』。",
            ],
            open_questions=[
                "多 agent 编排是否真的比单 agent + 工具路由更值当，仍缺长期证据。",
            ],
            source_threads=[
                "来源 doc-agent-1 提到 framework 竞争正从 prompt 工程进入 runtime discipline。",
            ],
            related_pages=[],
        )
    raise AssertionError(f"unexpected response model: {response_model}")


def test_compile_wiki_from_ckr_topic_only_group_renders_topic_canonical_text(tmp_path):
    """P0-3 回归：当某主题分组下只有 topic 行（无 event/claim/procedure）时，
    必须把 topic 自身 canonical_text 作为正文，不能渲染成 '暂无稳定结论' 空壳。
    """
    db_path = tmp_path / "knowledge_base.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL,
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_relations (
            id TEXT PRIMARY KEY, subject_id TEXT, relation_type TEXT,
            object_id TEXT, created_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE knowledge_feedback (
            id TEXT PRIMARY KEY, knowledge_id TEXT, feedback_type TEXT,
            feedback_text TEXT, source_run_id TEXT DEFAULT '',
            created_by TEXT, created_at TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES
            ('topic-orphan', 'topic', '边缘计算', '边缘计算用于在数据源附近完成处理，降低延迟与带宽。',
             'compiled', 'mid', 'edge-computing', '{}',
             '[{"document_id":"doc-edge-1"}]', 'shadow',
             '2026-04-18T10:00:00+00:00', '2026-04-18T10:00:00+00:00')
        """
    )
    conn.commit()
    conn.close()

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="edge-computing",
    )

    assert result["compiled_pages"] == 1
    page = result["pages"][0]
    content = page["content"]
    assert "暂无稳定结论" not in content, "topic-only 分组不应渲染为空壳"
    assert "主题主旨：边缘计算用于在数据源附近完成处理" in content
    assert "topic 来源：doc-edge-1" in content


def test_preview_sources_reads_recent_kb_archives(tmp_path):
    runtime_config = _build_runtime_config(tmp_path)
    created_at = datetime(2026, 4, 7, 1, 0, tzinfo=UTC).isoformat()
    _init_kb_db(tmp_path / "knowledge_base.db", doc_id="doc-agent-1", title="Agent Framework Shift", created_at=created_at)
    _write_kb_doc(
        tmp_path,
        doc_id="doc-agent-1",
        title="Agent Framework Shift",
        created_at=created_at,
        body="# Agent Framework Shift\n\nAgent framework 开始重视 runtime discipline。",
    )

    result = preview_sources(
        runtime_config,
        human_notes_path=_build_human_notes_path(tmp_path),
        window_days=7,
        limit=5,
        now=datetime(2026, 4, 7, 12, 0, tzinfo=UTC),
    )

    assert result["status"] == "ok"
    assert result["source_count"] == 1
    assert result["sources"][0]["doc_id"] == "doc-agent-1"
    assert result["sources"][0]["origin_path"].endswith("doc-agent-1.md")


def test_execute_compiles_topic_page_and_index(tmp_path):
    runtime_config = _build_runtime_config(tmp_path)
    created_at = datetime(2026, 4, 7, 1, 0, tzinfo=UTC).isoformat()
    _init_kb_db(tmp_path / "knowledge_base.db", doc_id="doc-agent-1", title="Agent Framework Shift", created_at=created_at)
    _write_kb_doc(
        tmp_path,
        doc_id="doc-agent-1",
        title="Agent Framework Shift",
        created_at=created_at,
        body="# Agent Framework Shift\n\nAgent framework 开始重视 runtime discipline。",
    )

    result = execute(
        runtime_config,
        human_notes_path=_build_human_notes_path(tmp_path),
        window_days=7,
        limit=5,
        topic_limit=3,
        now=datetime(2026, 4, 7, 12, 0, tzinfo=UTC),
        llm_runner=_fake_llm_runner,
    )

    workspace_root = Path(result["workspace_root"])
    page_path = workspace_root / "wiki" / "ai-agent-frameworks.md"
    index_path = workspace_root / "wiki" / "INDEX.md"
    claude_path = workspace_root / "CLAUDE.md"

    assert result["status"] == "ok"
    assert result["page_count"] == 1
    assert claude_path.exists()
    assert page_path.exists()
    assert index_path.exists()
    page_text = page_path.read_text(encoding="utf-8")
    assert "## Overview / 概述" in page_text
    assert "## Key Concepts / 关键词与定义" in page_text
    assert "## Core Claims / 核心论述" in page_text
    assert "## Evidence Chain / 证据链" in page_text
    assert "## Counterpoints or Uncertainties / 反证、限制、待验证点" in page_text
    assert "## Related Topics / 关联主题" in page_text
    assert "## Source Threads" in page_text
    assert "[[ai-agent-frameworks]]" in index_path.read_text(encoding="utf-8")
    assert result["lint"]["status"] == "ok"
    assert Path(result["output_path"]).exists()
    assert len(result["compiled_artifacts"]) == 1
    compiled_artifact_path = Path(result["compiled_artifacts"][0]["staging_path"])
    assert compiled_artifact_path.exists()
    compiled_artifact_markdown = compiled_artifact_path.read_text(encoding="utf-8")
    assert 'source_type: "wiki_compiled"' in compiled_artifact_markdown
    assert 'authority_level: "compiled"' in compiled_artifact_markdown
    assert 'promotion_status: "published"' in compiled_artifact_markdown
    assert f'page_slug: "{result["pages"][0]["slug"]}"' in compiled_artifact_markdown
    assert 'source_document_ids:' in compiled_artifact_markdown
    assert '  - "doc-agent-1"' in compiled_artifact_markdown


def test_lint_workspace_detects_broken_links_and_missing_sections(tmp_path):
    human_root = tmp_path / "human"
    wiki_dir = human_root / "knowledge-wiki" / "wiki"
    wiki_dir.mkdir(parents=True, exist_ok=True)
    (human_root / "knowledge-wiki" / "CLAUDE.md").write_text("# Test\n", encoding="utf-8")
    (wiki_dir / "INDEX.md").write_text("# Knowledge Wiki Index\n\n- [[broken-page]]\n", encoding="utf-8")
    (wiki_dir / "good-page.md").write_text(
        "\n".join(
            [
                "# Good Page",
                "",
                "## Current Understanding",
                "",
                "- [[broken-page]]",
                "",
                "## Open Questions",
                "",
                "- question",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = lint_workspace(human_notes_path=str(human_root / "notes"))

    assert result["status"] == "needs_attention"
    assert result["broken_link_count"] == 2
    assert result["missing_section_count"] >= 1
    assert any(item["missing_section"] == "## Source Threads" for item in result["missing_sections"])


def test_knowledge_wiki_compile_accepts_ckr_claim_topic_inputs(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
    )

    assert result["compiled_pages"] >= 1
    assert result["pages"][0]["slug"] == "ai-agents"
    assert "## Overview / 概述" in result["pages"][0]["content"]
    assert "## Key Concepts / 关键词与定义" in result["pages"][0]["content"]
    assert "## Core Claims / 核心论述" in result["pages"][0]["content"]
    assert "## Evidence Chain / 证据链" in result["pages"][0]["content"]
    assert "## Counterpoints or Uncertainties / 反证、限制、待验证点" in result["pages"][0]["content"]
    assert "## Related Topics / 关联主题" in result["pages"][0]["content"]
    assert "事件：[[agent-runtime-shift]]" in result["pages"][0]["content"]
    assert "[[部署验证步骤]]" in result["pages"][0]["content"]
    assert "[[agent-runtime-shift]]" in result["pages"][0]["content"]


def test_compile_wiki_from_ckr_exposes_related_pages_for_all_object_types(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
    )

    page = result["pages"][0]
    assert page["items"][0]["slug"]
    assert "related_pages:" in page["content"]
    assert "[[agent-runtime-shift]]" in page["content"]
    assert "[[cli-first-仍重要]]" in page["content"]
    assert "[[部署验证步骤]]" in page["content"]


def test_compile_wiki_from_ckr_humanizes_source_threads(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
    )

    content = result["pages"][0]["content"]
    assert "claim 来源：doc-1" in content
    assert "event 来源：doc-1" in content
    assert 'json' not in content.lower()


def test_compiled_wiki_marks_render_as_read_only(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
    )

    assert "<!-- SOLO-INFRA-HUMAN-RENDER: READ-ONLY -->" in result["pages"][0]["content"]


def test_compile_wiki_from_ckr_prefers_formal_objects_and_exposes_item_metadata(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-formal-1",
            "claim",
            "Formal claim",
            "形式化结论优先展示。",
            "formal",
            "high",
            "ai-agents",
            json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
            json.dumps([{"document_id": "doc-2"}], ensure_ascii=False),
            "promoted",
            "2026-04-12T01:00:00+00:00",
            "2026-04-12T01:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
        min_authority="compiled",
    )

    assert result["pages"][0]["items"][0]["authority_level"] == "formal"
    assert result["pages"][0]["items"][0]["status"] == "promoted"
    assert result["pages"][0]["items"][0]["source_refs"] == [{"document_id": "doc-2"}]


def test_compile_wiki_from_ckr_excludes_rejected_items_by_default(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-rejected-1",
            "claim",
            "Rejected claim",
            "这条结论已经被 operator 拒绝。",
            "compiled",
            "mid",
            "ai-agents",
            json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
            json.dumps([{"document_id": "doc-3"}], ensure_ascii=False),
            "rejected",
            "2026-04-12T02:00:00+00:00",
            "2026-04-12T02:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_wiki_from_ckr(
        db_path=str(db_path),
        topic="ai-agents",
        min_authority="compiled",
    )

    ids = [item["id"] for item in result["pages"][0]["items"]]
    assert "claim-rejected-1" not in ids


def test_build_wiki_from_ckr_writes_workspace_files(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    human_notes_path = _build_human_notes_path(tmp_path)

    result = build_wiki_from_ckr(
        human_notes_path=human_notes_path,
        db_path=str(db_path),
        topic="ai-agents",
        min_authority="compiled",
    )

    wiki_dir = Path(result["wiki_dir"])
    assert result["written_page_count"] >= 1
    assert (wiki_dir / "ai-agents.md").exists()
    assert (wiki_dir / "INDEX.md").exists()
    assert "<!-- SOLO-INFRA-HUMAN-RENDER: READ-ONLY -->" in (wiki_dir / "ai-agents.md").read_text(encoding="utf-8")


def test_build_wiki_from_ckr_bounds_long_chinese_wiki_filenames(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    very_long_topic = (
        "智能交通系统中的多模态基础模型与开放式视觉问答数据集构建方法论研究进展"
        "以陆路交通数据集和统一交通基础模型为例探索城市尺度下安全出行的统一感知推理架构"
        "及其在复杂多视角场景中的性能边界与局限性分析"
    )
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "topic-long-title",
            "topic",
            very_long_topic,
            "这个主题用于验证 wiki 文件名不会超过文件系统长度限制。",
            "compiled",
            "high",
            very_long_topic,
            json.dumps({"topics": [very_long_topic]}, ensure_ascii=False),
            json.dumps([{"document_id": "doc-long"}], ensure_ascii=False),
            "review_pending",
            "2026-04-18T00:00:00+00:00",
            "2026-04-18T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = build_wiki_from_ckr(
        human_notes_path=_build_human_notes_path(tmp_path),
        db_path=str(db_path),
        topic=very_long_topic,
        min_authority="compiled",
    )

    assert result["status"] == "ok"
    written_files = [Path(path) for path in result["written_files"]]
    assert written_files
    assert all(len(path.name.encode("utf-8")) <= 255 for path in written_files)
    assert any("-" in path.stem and len(path.stem.rsplit("-", 1)[-1]) == 8 for path in written_files)
    assert very_long_topic in written_files[0].read_text(encoding="utf-8")


def test_compile_event_dossier_renders_related_objects_and_feedback(tmp_path):
    from services.app.knowledge_wiki_compile import compile_event_dossier

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "event-1",
            "event",
            "OpenAI 发布 Agent SDK",
            "2026-04-18 事件：OpenAI 发布新的 Agent SDK 并强调可控执行。",
            "compiled",
            "high",
            "ai-agents",
            json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
            json.dumps([{"document_id": "doc-1", "source_type": "wiki_bridge", "url": "https://example.test/1"}], ensure_ascii=False),
            "shadow",
            "2026-04-18T00:00:00+00:00",
            "2026-04-18T00:00:00+00:00",
        ),
    )
    conn.execute(
        "INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at) VALUES (?, ?, ?, ?, ?)",
        ("rel-topic", "event-1", "belongs_to", "topic-1", "2026-04-18T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at) VALUES (?, ?, ?, ?, ?)",
        ("rel-claim", "claim-1", "derived_from", "event-1", "2026-04-18T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at) VALUES (?, ?, ?, ?, ?)",
        ("rel-proc", "procedure-1", "derived_from", "event-1", "2026-04-18T00:00:00+00:00"),
    )
    conn.execute(
        """
        INSERT INTO knowledge_feedback (
            id, knowledge_id, feedback_type, feedback_text, source_run_id, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        ("fb-1", "event-1", "needs_context", "需要补更多上下文", "", "operator", "2026-04-18T01:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    result = compile_event_dossier(db_path=str(db_path), knowledge_id="event-1")

    assert result["status"] == "ok"
    assert result["claim_count"] == 1
    assert result["procedure_count"] == 1
    assert "# OpenAI 发布 Agent SDK" in result["content"]
    assert "[[ai-agents]]" in result["content"]
    assert "## Feedback Ledger" in result["content"]


def test_compile_event_dossier_supports_llm_narrative(tmp_path):
    from services.app.knowledge_wiki_compile import EventDossierNarrative, compile_event_dossier

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "event-llm-1",
            "event",
            "多模型协调进入生产阶段",
            "事件显示多模型协调开始进入真实生产编排。",
            "compiled",
            "high",
            "ai-agents",
            json.dumps({"topics": ["ai-agents"]}, ensure_ascii=False),
            json.dumps([{"document_id": "doc-1"}], ensure_ascii=False),
            "shadow",
            "2026-04-18T00:00:00+00:00",
            "2026-04-18T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_event_dossier(
        db_path=str(db_path),
        knowledge_id="event-llm-1",
        runtime_config={"llm": {"api_key": "test-key"}},
        llm_runner=lambda *, response_model, messages, config: EventDossierNarrative(
            overview="这是模型编排后的事件摘要。",
            current_status=["主线已经从实验验证进入生产协调。"],
            feedback_watchpoints=["需要继续关注多模型失配风险。"],
            open_questions=["调度成本是否会继续上升，仍待观察。"],
        ),
    )

    assert result["status"] == "ok"
    assert "这是模型编排后的事件摘要。" in result["content"]
    assert "主线已经从实验验证进入生产协调。" in result["content"]
    assert "需要继续关注多模型失配风险。" in result["content"]


def test_compile_topic_chronicle_groups_objects_by_date(tmp_path):
    from services.app.knowledge_wiki_compile import compile_topic_chronicle

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "event-chronicle-1",
            "event",
            "Agent SDK 发布",
            "2026-04-18 事件：发布新的 Agent SDK。",
            "compiled",
            "high",
            "ai-agents",
            "{}",
            "[]",
            "shadow",
            "2026-04-18T00:00:00+00:00",
            "2026-04-18T00:00:00+00:00",
        ),
    )
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-chronicle-1",
            "claim",
            "CLI-first 更稳",
            "CLI-first agent 在可控性上更稳。",
            "formal",
            "high",
            "ai-agents",
            "{}",
            "[]",
            "promoted",
            "2026-04-19T00:00:00+00:00",
            "2026-04-19T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_topic_chronicle(db_path=str(db_path), topic_key="ai-agents")

    assert result["status"] == "ok"
    assert "## Timeline" in result["content"]
    assert "### 2026-04-18" in result["content"]
    assert "### 2026-04-19" in result["content"]
    assert "[[ai-agents]]" in result["content"]


def test_compile_topic_chronicle_supports_llm_narrative(tmp_path):
    from services.app.knowledge_wiki_compile import TopicChronicleNarrative, compile_topic_chronicle

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_topic_chronicle(
        db_path=str(db_path),
        topic_key="ai-agents",
        runtime_config={"llm": {"api_key": "test-key"}},
        llm_runner=lambda *, response_model, messages, config: TopicChronicleNarrative(
            overview="模型总结：该主题正在从工具调用转向运维治理。",
            active_threads=["生产治理开始成为主导矛盾。"],
            open_questions=["是否会沉淀新的 procedure 模板，仍需观察。"],
        ),
    )

    assert result["status"] == "ok"
    assert "模型总结：该主题正在从工具调用转向运维治理。" in result["content"]
    assert "生产治理开始成为主导矛盾。" in result["content"]


def test_compile_period_index_groups_by_object_type(tmp_path):
    from services.app.knowledge_wiki_compile import compile_period_index

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "event-period-1",
            "event",
            "OpenAI 发布 Agent SDK",
            "2026-04-18 事件：OpenAI 发布新的 Agent SDK。",
            "compiled",
            "high",
            "ai-agents",
            "{}",
            "[]",
            "shadow",
            "2026-04-18T00:00:00+00:00",
            "2026-04-18T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_period_index(
        db_path=str(db_path),
        period="weekly",
        year=2026,
        week=16,
    )

    assert result["status"] == "ok"
    assert "# 2026年第16周知识索引" in result["content"]
    assert "## Events" in result["content"]
    assert "## Claims" in result["content"]
    assert "[[knowledge-2026-w15]]" in result["content"]


def test_compile_period_index_supports_llm_narrative(tmp_path):
    from services.app.knowledge_wiki_compile import PeriodIndexNarrative, compile_period_index

    db_path = tmp_path / "knowledge_base.db"
    _init_ckr_db(db_path)

    result = compile_period_index(
        db_path=str(db_path),
        period="weekly",
        year=2026,
        week=16,
        runtime_config={"llm": {"api_key": "test-key"}},
        llm_runner=lambda *, response_model, messages, config: PeriodIndexNarrative(
            summary="模型总结：本周知识层主线是治理与可控执行。",
            main_threads=["CLI-first 与治理收敛成核心主线。"],
            watchpoints=["仍需继续补 procedure 层沉淀。"],
        ),
    )

    assert result["status"] == "ok"
    assert "模型总结：本周知识层主线是治理与可控执行。" in result["content"]
    assert "CLI-first 与治理收敛成核心主线。" in result["content"]


def test_sanitize_slug_preserves_cjk_characters():
    from services.app.knowledge.wiki_compile import _sanitize_slug

    assert _sanitize_slug("AI 安全指引") == "ai-安全指引"
    assert _sanitize_slug("全球供应链重构") == "全球供应链重构"
    assert _sanitize_slug("OpenAI 发布新模型") == "openai-发布新模型"


def test_compile_topic_wiki_uses_topic_title_for_cjk_slug(tmp_path):
    from services.app.knowledge.wiki_compile import compile_topic_wiki

    db_path = tmp_path / "ckr.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "topic-cjk",
            "topic",
            "全球供应链重构",
            "主题聚合：全球供应链重构",
            "compiled",
            "mid",
            "2026",
            "{}",
            "[]",
            "shadow",
            "2026-04-12T00:00:00+00:00",
            "2026-04-12T00:00:00+00:00",
        ),
    )
    conn.execute(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "claim-cjk",
            "claim",
            "产能分布转移",
            "关键产能正在向多区域冗余转移。",
            "compiled",
            "mid",
            "2026",
            "{}",
            "[]",
            "shadow",
            "2026-04-12T00:00:00+00:00",
            "2026-04-12T00:00:00+00:00",
        ),
    )
    conn.commit()
    conn.close()

    result = compile_topic_wiki(db_path=str(db_path), topic_key="2026")

    assert result["status"] == "ok"
    assert result["slug"] == "全球供应链重构"
    assert "slug: `全球供应链重构`" in result["content"]


def test_compile_topic_wiki_formal_topic_renders_thick_read_only_note(tmp_path):
    from services.app.knowledge.wiki_compile import compile_topic_wiki

    db_path = tmp_path / "ckr.db"
    _init_ckr_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE knowledge_objects SET authority_level = 'formal' WHERE primary_topic = 'ai-agents'")
    conn.commit()
    conn.close()

    result = compile_topic_wiki(db_path=str(db_path), topic_key="ai-agents", min_authority="formal")

    assert result["status"] == "ok"
    content = result["content"]
    assert "<!-- SOLO-INFRA-HUMAN-RENDER: READ-ONLY -->" in content
    assert "## Overview / 概述" in content
    assert "## Key Concepts / 关键词与定义" in content
    assert "主题主旨：主题聚合：AI Agents" in content
    assert "## Core Claims / 核心论述" in content
    assert "CLI-first agent 在可控性上仍有明显优势。" in content
    assert "## Evidence Chain / 证据链" in content
    assert "事件线索：[[agent-runtime-shift]]" in content
    assert "方法/操作证据：[[部署验证步骤]]" in content
    assert "## Counterpoints or Uncertainties / 反证、限制、待验证点" in content
    assert "哪些结论需要进一步验证" in content
    assert "## Source Threads" in content
    assert "doc-1" in content


def test_sanitize_slug_keeps_ascii_behavior_unchanged():
    from services.app.knowledge.wiki_compile import _sanitize_slug

    assert _sanitize_slug("ai-agent-frameworks") == "ai-agent-frameworks"
    assert _sanitize_slug("MIRROR: A Benchmark") == "mirror-a-benchmark"
    assert _sanitize_slug("") == ""
    assert _sanitize_slug("hello_world") == "hello-world"


def test_wiki_link_regex_matches_cjk_slugs():
    from services.app.knowledge.wiki_compile import WIKI_LINK_RE

    assert WIKI_LINK_RE.findall("参见 [[ai-安全指引]] 了解详情") == ["ai-安全指引"]
    assert WIKI_LINK_RE.findall("[[全球供应链重构]]") == ["全球供应链重构"]
    assert WIKI_LINK_RE.findall("[[ai-agents]] and [[治理收敛]]") == ["ai-agents", "治理收敛"]


# ── require_promoted 参数 ────────────────────────────────────────────

def _ckr_db_with_gov(tmp_path: Path) -> Path:
    """Create a CKR DB with governance_status column for require_promoted tests."""
    db_path = tmp_path / "knowledge_gov.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY,
            object_type TEXT NOT NULL,
            title TEXT NOT NULL,
            canonical_text TEXT NOT NULL,
            authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL,
            primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}',
            source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL,
            governance_status TEXT DEFAULT 'candidate',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    return db_path


def test_require_promoted_false_shows_all_non_rejected(tmp_path):
    """默认 require_promoted=False 时，所有非 rejected KO 都可见。"""
    db_path = _ckr_db_with_gov(tmp_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-1", "claim", "已放行", "正文", "compiled", "high",
         "ai", "{}", "[]", "review_pending", "promoted",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-2", "claim", "候选", "正文", "compiled", "mid",
         "ai", "{}", "[]", "review_pending", "candidate",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()
    result = compile_wiki_from_ckr(db_path=str(db_path), require_promoted=False)
    assert result["compiled_pages"] == 1
    items = result["pages"][0]["items"]
    assert len(items) == 2
    ids = {it["id"] for it in items}
    assert ids == {"ko-1", "ko-2"}


def test_require_promoted_true_only_shows_promoted(tmp_path):
    """require_promoted=True 时只渲染 governance_status=promoted 的 KO。"""
    db_path = _ckr_db_with_gov(tmp_path)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-1", "claim", "已放行", "正文", "compiled", "high",
         "ai", "{}", "[]", "review_pending", "promoted",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-2", "claim", "候选", "正文", "compiled", "mid",
         "ai", "{}", "[]", "review_pending", "candidate",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()
    result = compile_wiki_from_ckr(db_path=str(db_path), require_promoted=True)
    assert result["compiled_pages"] == 1
    items = result["pages"][0]["items"]
    assert len(items) == 1
    assert items[0]["id"] == "ko-1"


def test_require_promoted_true_without_gov_column_shows_none(tmp_path):
    """没有 governance_status 列且 require_promoted=True 时安全降级为空。"""
    db_path = tmp_path / "knowledge_legacy.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT NOT NULL, title TEXT NOT NULL,
            canonical_text TEXT NOT NULL, authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL, primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}', source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-1", "claim", "测试", "正文", "compiled", "high",
         "ai", "{}", "[]", "review_pending",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()
    result = compile_wiki_from_ckr(db_path=str(db_path), require_promoted=True)
    assert result["compiled_pages"] == 0


def test_require_promoted_false_without_gov_column_shows_all(tmp_path):
    """没有 governance_status 列但 require_promoted=False 时行为不变（向后兼容）。"""
    db_path = tmp_path / "knowledge_legacy2.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE knowledge_objects (
            id TEXT PRIMARY KEY, object_type TEXT NOT NULL, title TEXT NOT NULL,
            canonical_text TEXT NOT NULL, authority_level TEXT NOT NULL,
            confidence TEXT NOT NULL, primary_topic TEXT DEFAULT '',
            facets_json TEXT DEFAULT '{}', source_refs_json TEXT DEFAULT '[]',
            status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO knowledge_objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ko-1", "claim", "测试", "正文", "compiled", "high",
         "ai", "{}", "[]", "review_pending",
         "2026-04-01T00:00:00+00:00", "2026-04-01T00:00:00+00:00"),
    )
    conn.commit()
    conn.close()
    result = compile_wiki_from_ckr(db_path=str(db_path), require_promoted=False)
    assert result["compiled_pages"] == 1
    items = result["pages"][0]["items"]
    assert len(items) == 1
