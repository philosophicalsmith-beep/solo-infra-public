from __future__ import annotations

import json

from solo_agent.tools import knowledge_wiki_tools
from solo_agent.tools.briefing_tools import BriefingRuntime


def _runtime(tmp_path, *, dry_run: bool = False):
    return BriefingRuntime(
        config={
            "state": {"human_notes": str(tmp_path / "human" / "notes")},
            "llm": {"api_key": "test-key", "model": "qwen-test", "base_url": "https://example.test/v1"},
            "knowledge_base": {"db_path": str(tmp_path / "knowledge_base.db")},
        },
        skill_name="knowledge-wiki-compile",
        run_id="run-1",
        fact_db_path=str(tmp_path / "fact.db"),
        dry_run=dry_run,
    )


def test_build_registry_exposes_knowledge_wiki_tools(tmp_path):
    runtime = _runtime(tmp_path)

    registry = runtime.build_registry()

    assert registry.has_tool("preview_knowledge_wiki_sources")
    assert registry.has_tool("execute_knowledge_wiki_compile")
    assert registry.has_tool("lint_knowledge_wiki")


def test_execute_knowledge_wiki_compile_forwards_runtime_state(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path, dry_run=True)
    captured = {}

    monkeypatch.setattr(
        knowledge_wiki_tools,
        "execute",
        lambda runtime_config, *, human_notes_path, window_days, limit, topic_limit, source_types, dry_run: captured.update(
            {
                "runtime_config": runtime_config,
                "human_notes_path": human_notes_path,
                "window_days": window_days,
                "limit": limit,
                "topic_limit": topic_limit,
                "source_types": source_types,
                "dry_run": dry_run,
            }
        )
        or {"status": "ok", "page_count": 1},
    )

    payload = json.loads(
        runtime.build_registry().call(
            "execute_knowledge_wiki_compile",
            window_days=14,
            limit=8,
            topic_limit=3,
            source_types="daily_briefing_archive,youtube_video_brief",
        )
    )

    assert payload["status"] == "ok"
    assert captured["human_notes_path"].endswith("/human/notes")
    assert captured["window_days"] == 14
    assert captured["limit"] == 8
    assert captured["topic_limit"] == 3
    assert captured["source_types"] == ["daily_briefing_archive", "youtube_video_brief"]
    assert captured["dry_run"] is True


def test_preview_and_lint_tools_return_json(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path)

    monkeypatch.setattr(
        knowledge_wiki_tools,
        "preview_sources",
        lambda runtime_config, *, human_notes_path, window_days, limit, source_types: {
            "status": "ok",
            "source_count": 2,
            "human_notes_path": human_notes_path,
        },
    )
    monkeypatch.setattr(
        knowledge_wiki_tools,
        "lint_workspace",
        lambda *, human_notes_path, runtime_config=None: {
            "status": "needs_attention",
            "broken_link_count": 1,
            "human_notes_path": human_notes_path,
        },
    )

    registry = runtime.build_registry()
    preview_payload = json.loads(registry.call("preview_knowledge_wiki_sources"))
    lint_payload = json.loads(registry.call("lint_knowledge_wiki"))

    assert preview_payload["status"] == "ok"
    assert preview_payload["source_count"] == 2
    assert lint_payload["status"] == "needs_attention"
    assert lint_payload["broken_link_count"] == 1
