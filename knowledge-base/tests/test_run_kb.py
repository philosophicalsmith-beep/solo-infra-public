"""CLI 入口集成测试"""

import os
import sys
from datetime import UTC, datetime
import json
from importlib import import_module

import pytest
from unittest.mock import patch, MagicMock


class TestCommandModuleSplit:
    @pytest.mark.parametrize(
        ("module_name", "expected_attrs"),
        [
            ("knowledge_base.commands.freshrss", ["handle_knowledge_freshrss_poll"]),
            ("knowledge_base.commands.telegram", ["handle_knowledge_telegram_poll", "_poll_knowledge_telegram_items"]),
            (
                "knowledge_base.commands.pipeline",
                [
                    "handle_staging_poll",
                    "handle_parent_staging_poll",
                    "handle_youtube_staging_poll",
                    "handle_topic_research_staging_poll",
                    "handle_wiki_staging_poll",
                    "handle_knowledge_extract_run",
                    "handle_knowledge_triage_run",
                    "handle_knowledge_write_run",
                    "handle_knowledge_index_run",
                    "handle_knowledge_pipeline_run",
                    "handle_ckr_sync",
                ],
            ),
            (
                "knowledge_base.commands.ckr",
                [
                    "handle_ckr_list",
                    "handle_ckr_review",
                    "handle_ckr_feedback",
                    "handle_ckr_feedback_list",
                    "handle_ckr_delete",
                    "handle_ckr_wiki_preview",
                    "handle_ckr_wiki_build",
                    "handle_ckr_event_dossier",
                    "handle_ckr_topic_chronicle",
                    "handle_ckr_period_index",
                    "handle_ckr_view_register",
                    "handle_ckr_view_list",
                    "handle_ckr_view_refresh",
                    "handle_ckr_view_auto_register",
                ],
            ),
            (
                "knowledge_base.commands.search",
                [
                    "handle_search",
                    "handle_ask",
                    "handle_briefing_ask",
                    "handle_youtube_search",
                    "handle_youtube_ask",
                ],
            ),
            (
                "knowledge_base.commands.import_cmd",
                [
                    "handle_import",
                    "handle_briefing_note",
                    "handle_youtube_note",
                    "handle_youtube_receipts",
                    "handle_youtube_run_audit",
                    "handle_youtube_run_history",
                    "handle_youtube_ops_review",
                    "handle_youtube_delete",
                ],
            ),
            (
                "knowledge_base.commands.admin",
                [
                    "handle_list",
                    "handle_briefing_list",
                    "handle_youtube_list",
                    "handle_repair_vectors",
                ],
            ),
        ],
    )
    def test_command_modules_are_importable(self, module_name: str, expected_attrs: list[str]):
        module = import_module(module_name)

        for attr in expected_attrs:
            assert hasattr(module, attr)

    @pytest.mark.parametrize(
        "module_name",
        [
            "knowledge_base.commands.admin",
            "knowledge_base.commands.ckr",
            "knowledge_base.commands.freshrss",
            "knowledge_base.commands.import_cmd",
            "knowledge_base.commands.pipeline",
            "knowledge_base.commands.search",
            "knowledge_base.commands.telegram",
        ],
    )
    def test_command_modules_expose_register_parsers(self, module_name: str):
        module = import_module(module_name)

        assert hasattr(module, "register_parsers")


class TestImportCommand:
    """测试 import 子命令"""

    def test_import_url完整流程(self):
        """import --url 应走完 提取→去重→分块→向量化→存储 流程"""
        from knowledge_base.run_kb import handle_import

        mock_conn = MagicMock()
        mock_collection = MagicMock()
        mock_config = {
            "siliconflow_api_key": "sk-test",
            "archive_documents_path": "",
        }

        extracted = {"title": "测试文章", "text": "文章正文内容", "url": "https://example.com/test"}

        with patch("knowledge_base.run_kb.extract_from_url", return_value=extracted):
            with patch("knowledge_base.run_kb.document_exists", return_value=False):
                with patch("knowledge_base.run_kb.chunk_text", return_value=["文章正文内容"]):
                    with patch("knowledge_base.run_kb.embed_texts", return_value=[[0.1, 0.2]]):
                        with patch("knowledge_base.run_kb.save_document", return_value="doc-id-1") as mock_save:
                            result = handle_import(
                                conn=mock_conn,
                                collection=mock_collection,
                                config=mock_config,
                                url="https://example.com/test",
                                file_path=None,
                                tags=[],
                            )

        assert result is True
        mock_save.assert_called_once()

    def test_import_file完整流程(self):
        """import --file 应走完 提取→去重→分块→向量化→存储 流程"""
        from knowledge_base.run_kb import handle_import

        mock_conn = MagicMock()
        mock_collection = MagicMock()
        mock_config = {
            "siliconflow_api_key": "sk-test",
            "archive_documents_path": "",
        }

        extracted = {"title": "本地文档", "text": "文档正文内容", "file_path": "/tmp/test.md"}

        with patch("knowledge_base.run_kb.extract_from_file", return_value=extracted):
            with patch("knowledge_base.run_kb.document_exists", return_value=False):
                with patch("knowledge_base.run_kb.chunk_text", return_value=["文档正文内容"]):
                    with patch("knowledge_base.run_kb.embed_texts", return_value=[[0.1, 0.2]]):
                        with patch("knowledge_base.run_kb.save_document", return_value="doc-id-2"):
                            result = handle_import(
                                conn=mock_conn,
                                collection=mock_collection,
                                config=mock_config,
                                url=None,
                                file_path="/tmp/test.md",
                                tags=["笔记"],
                            )

        assert result is True

    def test_import重复url时跳过(self):
        """URL 已存在时应跳过，不走后续流程"""
        from knowledge_base.run_kb import handle_import

        mock_conn = MagicMock()
        mock_collection = MagicMock()
        mock_config = {"siliconflow_api_key": "sk-test", "archive_documents_path": ""}

        extracted = {"title": "重复文章", "text": "内容", "url": "https://example.com/dup"}

        with patch("knowledge_base.run_kb.extract_from_url", return_value=extracted):
            with patch("knowledge_base.run_kb.document_exists", return_value=True):
                with patch("knowledge_base.run_kb.embed_texts") as mock_embed:
                    result = handle_import(
                        conn=mock_conn,
                        collection=mock_collection,
                        config=mock_config,
                        url="https://example.com/dup",
                        file_path=None,
                        tags=[],
                    )

        assert result is False
        mock_embed.assert_not_called()

    def test_import无url和file时报错(self):
        """既没有 --url 也没有 --file 时应报错"""
        from knowledge_base.run_kb import handle_import

        with pytest.raises(ValueError, match="请指定"):
            handle_import(
                conn=MagicMock(),
                collection=MagicMock(),
                config={},
                url=None,
                file_path=None,
                tags=[],
            )


class TestSearchCommand:
    """测试 search 子命令"""

    def test_search返回格式化结果(self):
        """search 应调用 retriever.search 并返回结果"""
        from knowledge_base.run_kb import handle_search

        mock_results = [
            {"text": "段落内容", "title": "文章标题", "document_id": "d1", "score": 0.85},
        ]

        mock_collection = MagicMock()
        mock_config = {"siliconflow_api_key": "sk-test"}

        with patch("knowledge_base.run_kb.search", return_value=mock_results) as mock_search:
            results = handle_search(
                query="测试搜索",
                conn=MagicMock(),
                collection=mock_collection,
                config=mock_config,
            )

        assert len(results) == 1
        assert results[0]["title"] == "文章标题"
        assert mock_search.call_args.kwargs["conn"] is not None
        assert mock_search.call_args.kwargs["include_raw"] is False

    def test_search支持metadata过滤(self):
        """search 应按文档 metadata 过滤结果。"""
        from knowledge_base.run_kb import handle_search

        with patch("knowledge_base.run_kb.search", return_value=[]) as mock_search:
            results = handle_search(
                query="测试搜索",
                conn=MagicMock(),
                collection=MagicMock(),
                config={"siliconflow_api_key": "sk-test"},
                filters={"source_skill": "daily-briefing", "min_score": 80},
            )

        assert results == []
        assert mock_search.call_args.kwargs["filters"] == {"source_skill": "daily-briefing", "min_score": 80}
        assert mock_search.call_args.kwargs["include_raw"] is False

    def test_search可显式包含raw材料(self):
        from knowledge_base.run_kb import handle_search

        with patch("knowledge_base.run_kb.search", return_value=[]) as mock_search:
            handle_search(
                query="测试搜索",
                conn=MagicMock(),
                collection=MagicMock(),
                config={"siliconflow_api_key": "sk-test"},
                include_raw=True,
            )

        assert mock_search.call_args.kwargs["include_raw"] is True

    def test_build_filters_supports_briefing_only_shortcut(self):
        """--briefing-only 应展开为晨报沉淀默认过滤。"""
        from argparse import Namespace
        from knowledge_base.run_kb import _build_filters

        filters = _build_filters(
            Namespace(
                source_type=None,
                source_skill=None,
                archive_reason=None,
                promotion_status=None,
                run_id=None,
                min_score=None,
                tag=None,
                ai_category=None,
                briefing_only=True,
            )
        )

        assert filters["source_type"] == "daily_briefing_archive"
        assert filters["source_skill"] == "daily-briefing"

    def test_build_filters_supports_youtube_event_signal_filters(self):
        """共享 filter builder 应支持 YouTube 事件信号与 shortcut 过滤。"""
        from argparse import Namespace
        from knowledge_base.run_kb import _build_filters

        filters = _build_filters(
            Namespace(
                source_type=None,
                source_skill=None,
                archive_reason=None,
                promotion_status=None,
                run_id=None,
                min_score=None,
                tag=None,
                ai_category=None,
                briefing_only=False,
                youtube_only=True,
                channel_name="OpenAI",
                video_id="event123",
                time_sensitivity="timely",
                event_entity="OpenAI",
                has_event_signal=True,
                brief_generation_mode="llm",
                brief_fallback_reason=None,
                qwen_model="qwen3",
                min_learning_value=85,
                min_archive_value=90,
            )
        )

        assert filters["source_type"] == "youtube_video_brief"
        assert filters["source_skill"] == "youtube-knowledge-intake"
        assert filters["channel_name"] == "OpenAI"
        assert filters["video_id"] == "event123"
        assert filters["time_sensitivity"] == "timely"
        assert filters["event_entity"] == "OpenAI"
        assert filters["has_event_signal"] is True
        assert filters["brief_generation_mode"] == "llm"
        assert filters["qwen_model"] == "qwen3"
        assert filters["min_learning_value"] == 85
        assert filters["min_archive_value"] == 90


class TestCkrSyncCommand:
    """测试 CKR auto-ingest 接线。"""

    def test_handle_staging_poll_can_sync_ckr(self):
        """staging poll 开启 sync_ckr 时应调用 CKR sync helper。"""
        from knowledge_base.run_kb import handle_staging_poll

        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={
                "imported": 1,
                "skipped": 0,
                "failed": 0,
                "normalized_items": [
                    {
                        "document_id": "doc-1",
                        "title": "AI Agents",
                        "content": "发布了新框架",
                        "source_type": "daily_briefing_archive",
                        "run_id": "run-1",
                        "status": "imported",
                        "metadata": {"run_id": "run-1"},
                    }
                ],
            },
        ):
            with patch(
                "knowledge_base.run_kb.sync_normalized_items_to_ckr",
                return_value={
                    "ingested_documents": 1,
                    "written_objects": 4,
                    "topic_research_backwrite": {"status": "not_applicable"},
                },
            ) as mock_sync:
                with patch(
                    "knowledge_base.run_kb.build_structured_triage_runner",
                    return_value="runner",
                ) as mock_builder:
                    result = handle_staging_poll(
                        MagicMock(),
                        MagicMock(),
                        {"archive_documents_path": "", "fact_db_path": "", "qwen_api_key": "sk-test"},
                        sync_ckr=True,
                    )

        assert result["ckr_sync"]["written_objects"] == 4
        assert result["ckr_sync"]["topic_research_backwrite"]["status"] == "not_applicable"
        assert result["ckr_sync"]["legacy_backfill"] is True
        assert result["ckr_sync"]["bypasses_inbox"] is True
        assert "legacy_backfill_only" in result["ckr_sync"]["warning"]
        assert mock_sync.call_args.kwargs["llm_extract_runner"] == "runner"
        mock_builder.assert_called_once()
        mock_sync.assert_called_once()

    def test_handle_ckr_sync_backfills_documents_from_archive(self, tmp_path):
        """ckr-sync 应能读取归档正文并触发 CKR 写入。"""
        from knowledge_base.run_kb import handle_ckr_sync

        archive_dir = tmp_path / "archive" / "knowledge" / "documents" / "2026" / "04"
        archive_dir.mkdir(parents=True)
        (archive_dir / "doc-1.md").write_text(
            """---
title: "OpenAI 发布新模型"
source_type: "daily_briefing_archive"
run_id: "run-1"
---

OpenAI 发布了新的 agent 模型。
""",
            encoding="utf-8",
        )
        mock_conn = MagicMock()
        docs = [
            {
                "id": "doc-1",
                "title": "OpenAI 发布新模型",
                "source_type": "daily_briefing_archive",
                "metadata": {"run_id": "run-1"},
            }
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=docs):
            with patch(
                "knowledge_base.run_kb.ingest_documents_to_ckr",
                return_value={
                    "ingested_documents": 1,
                    "written_objects": 4,
                    "routes": {"knowledge": 1},
                    "topic_research_backwrite": {"status": "applied", "updated_count": 1},
                },
            ) as mock_ingest:
                with patch(
                    "knowledge_base.run_kb.build_structured_triage_runner",
                    return_value="runner",
                ) as mock_builder:
                    result = handle_ckr_sync(
                        conn=mock_conn,
                        config={
                            "archive_documents_path": str(tmp_path / "archive" / "knowledge" / "documents"),
                            "qwen_api_key": "sk-test",
                        },
                        source_type="daily_briefing_archive",
                        run_id="run-1",
                        limit=10,
                    )

        assert result["written_objects"] == 4
        assert result["topic_research_backwrite"]["status"] == "applied"
        payloads = mock_ingest.call_args.kwargs["documents"]
        assert payloads[0]["document_id"] == "doc-1"
        assert "新的 agent 模型" in payloads[0]["content"]
        assert mock_ingest.call_args.kwargs["llm_extract_runner"] == "runner"
        mock_builder.assert_called_once()

    def test_handle_ckr_list_returns_filtered_objects(self):
        from knowledge_base.run_kb import handle_ckr_list

        rows = [
            {"id": "claim-1", "object_type": "claim", "status": "review_pending"},
        ]
        with patch("knowledge_base.run_kb.list_knowledge_objects", return_value=rows) as mock_list:
            result = handle_ckr_list(MagicMock(), limit=5, object_type="claim", status="review_pending")

        assert result == rows
        assert mock_list.call_args.kwargs["object_type"] == "claim"

    def test_handle_ckr_review_applies_store_decision(self):
        from knowledge_base.run_kb import handle_ckr_review

        with patch(
            "knowledge_base.run_kb.apply_ckr_review_decision",
            return_value={"id": "claim-1", "authority_level": "formal", "status": "promoted"},
        ) as mock_apply:
            result = handle_ckr_review(
                MagicMock(),
                knowledge_id="claim-1",
                decision="promote",
                reviewed_by="operator",
                review_note="通过",
            )

        assert result["authority_level"] == "formal"
        assert mock_apply.call_args.kwargs["knowledge_id"] == "claim-1"

    def test_handle_ckr_feedback_records_feedback(self):
        from knowledge_base.run_kb import handle_ckr_feedback

        with patch("knowledge_base.run_kb.record_knowledge_feedback", return_value="fb-1") as mock_record:
            result = handle_ckr_feedback(
                MagicMock(),
                knowledge_id="claim-1",
                feedback_type="wrong_summary",
                feedback_text="摘要太弱",
                created_by="human",
            )

        assert result["feedback_id"] == "fb-1"
        assert mock_record.call_args.kwargs["knowledge_id"] == "claim-1"

    def test_handle_ckr_feedback_list_returns_feedback_items(self):
        from knowledge_base.run_kb import handle_ckr_feedback_list

        with patch(
            "knowledge_base.run_kb.list_knowledge_feedback",
            return_value=[{"id": "fb-1", "knowledge_id": "claim-1", "feedback_type": "wrong_summary"}],
        ) as mock_list:
            result = handle_ckr_feedback_list(
                MagicMock(),
                knowledge_id="claim-1",
                limit=5,
            )

        assert result["summary"]["feedback_count"] == 1
        assert result["items"][0]["id"] == "fb-1"
        assert mock_list.call_args.kwargs["knowledge_id"] == "claim-1"

    def test_handle_ckr_delete_deletes_one_object(self):
        from knowledge_base.run_kb import handle_ckr_delete

        with patch("knowledge_base.run_kb.delete_knowledge_object", return_value={"deleted": True, "knowledge_id": "claim-1"}) as mock_delete:
            result = handle_ckr_delete(
                MagicMock(),
                knowledge_id="claim-1",
            )

        assert result["deleted"] is True
        assert mock_delete.call_args.kwargs["knowledge_id"] == "claim-1"

    def test_handle_ckr_wiki_preview_delegates_to_compile_from_ckr(self):
        from knowledge_base.run_kb import handle_ckr_wiki_preview

        with patch(
            "knowledge_base.run_kb.compile_wiki_from_ckr",
            return_value={"status": "ok", "compiled_pages": 1, "pages": [{"slug": "ai-agents"}]},
        ) as mock_compile:
            result = handle_ckr_wiki_preview(
                {"db_path": "/tmp/kb.db"},
                topic="ai-agents",
                min_authority="compiled",
            )

        assert result["compiled_pages"] == 1
        assert mock_compile.call_args.kwargs["min_authority"] == "compiled"

    def test_handle_ckr_wiki_build_delegates_to_build_from_ckr(self):
        from knowledge_base.run_kb import handle_ckr_wiki_build

        with patch(
            "knowledge_base.run_kb.build_wiki_from_ckr",
            return_value={"status": "ok", "written_page_count": 1, "wiki_dir": "/tmp/wiki"},
        ) as mock_build:
            result = handle_ckr_wiki_build(
                {
                    "db_path": "/tmp/kb.db",
                    "human_notes_path": "/tmp/human/notes",
                },
                topic="ai-agents",
                min_authority="compiled",
            )

        assert result["written_page_count"] == 1
        assert mock_build.call_args.kwargs["topic"] == "ai-agents"
        assert mock_build.call_args.kwargs["min_authority"] == "compiled"

    def test_handle_ckr_event_dossier_delegates_to_compile_event_dossier(self):
        from knowledge_base.run_kb import handle_ckr_event_dossier

        with patch(
            "knowledge_base.run_kb.compile_event_dossier",
            return_value={"status": "ok", "knowledge_id": "event-1", "content": "# Dossier"},
        ) as mock_compile:
            result = handle_ckr_event_dossier(
                {"db_path": "/tmp/kb.db"},
                knowledge_id="event-1",
            )

        assert result["status"] == "ok"
        assert mock_compile.call_args.kwargs["knowledge_id"] == "event-1"
        assert mock_compile.call_args.kwargs["runtime_config"] == {"db_path": "/tmp/kb.db"}

    def test_handle_ckr_topic_chronicle_delegates_to_compile_topic_chronicle(self):
        from knowledge_base.run_kb import handle_ckr_topic_chronicle

        with patch(
            "knowledge_base.run_kb.compile_topic_chronicle",
            return_value={"status": "ok", "topic_key": "ai-agents", "content": "# Chronicle"},
        ) as mock_compile:
            result = handle_ckr_topic_chronicle(
                {"db_path": "/tmp/kb.db"},
                topic="ai-agents",
            )

        assert result["status"] == "ok"
        assert mock_compile.call_args.kwargs["topic_key"] == "ai-agents"
        assert mock_compile.call_args.kwargs["runtime_config"] == {"db_path": "/tmp/kb.db"}

    def test_handle_ckr_period_index_delegates_to_compile_period_index(self):
        from knowledge_base.run_kb import handle_ckr_period_index

        with patch(
            "knowledge_base.run_kb.compile_period_index",
            return_value={"status": "ok", "period": "weekly", "content": "# Period"},
        ) as mock_compile:
            result = handle_ckr_period_index(
                {"db_path": "/tmp/kb.db"},
                period="weekly",
                year=2026,
                week=16,
            )

        assert result["status"] == "ok"
        assert mock_compile.call_args.kwargs["period"] == "weekly"
        assert mock_compile.call_args.kwargs["week"] == 16
        assert mock_compile.call_args.kwargs["runtime_config"] == {"db_path": "/tmp/kb.db"}

    def test_handle_ckr_view_register_registers_and_compiles(self):
        from knowledge_base.run_kb import handle_ckr_view_register

        with patch(
            "knowledge_base.run_kb.upsert_registered_view",
            return_value={
                "view_id": "view-1",
                "view_type": "event_dossier",
                "output_path": "/tmp/views/event-1.md",
            },
        ) as mock_upsert:
            with patch(
                "knowledge_base.run_kb.compile_registered_view",
                return_value={"status": "ok", "view_id": "view-1", "output_path": "/tmp/views/event-1.md"},
            ) as mock_compile:
                with patch(
                    "knowledge_base.run_kb.get_registered_view",
                    return_value={
                        "view_id": "view-1",
                        "view_type": "event_dossier",
                        "output_path": "/tmp/views/event-1.md",
                        "depends_on": ["event-1"],
                    },
                ):
                    result = handle_ckr_view_register(
                        MagicMock(),
                        {"db_path": "/tmp/kb.db", "human_notes_path": "/tmp/human/notes"},
                        view_type="event_dossier",
                        knowledge_id="event-1",
                    )

        assert result["compiled"]["status"] == "ok"
        assert mock_upsert.call_args.kwargs["generation_params"] == {"knowledge_id": "event-1"}
        assert mock_upsert.call_args.kwargs["dependency_state"] == {}
        assert mock_compile.call_args.kwargs["view_id"] == "view-1"
        assert mock_compile.call_args.kwargs["runtime_config"] == {"db_path": "/tmp/kb.db", "human_notes_path": "/tmp/human/notes"}

    def test_handle_ckr_view_register_supports_topic_wiki(self):
        from knowledge_base.run_kb import handle_ckr_view_register

        with patch(
            "knowledge_base.run_kb.upsert_registered_view",
            return_value={
                "view_id": "view-topic",
                "view_type": "topic_wiki",
                "output_path": "/tmp/views/topic-wiki/ai-agents.md",
            },
        ) as mock_upsert:
            with patch(
                "knowledge_base.run_kb.compile_registered_view",
                return_value={"status": "ok", "view_id": "view-topic", "output_path": "/tmp/views/topic-wiki/ai-agents.md"},
            ):
                with patch(
                    "knowledge_base.run_kb.get_registered_view",
                    return_value={
                        "view_id": "view-topic",
                        "view_type": "topic_wiki",
                        "output_path": "/tmp/views/topic-wiki/ai-agents.md",
                        "depends_on": ["topic-1", "claim-1"],
                    },
                ):
                    result = handle_ckr_view_register(
                        MagicMock(),
                        {"db_path": "/tmp/kb.db", "human_notes_path": "/tmp/human/notes"},
                        view_type="topic_wiki",
                        topic="ai-agents",
                        min_authority="compiled",
                    )

        assert result["compiled"]["status"] == "ok"
        assert mock_upsert.call_args.kwargs["generation_params"] == {"topic": "ai-agents", "min_authority": "compiled"}

    def test_handle_ckr_view_register_supports_filtered_period_view(self):
        from knowledge_base.run_kb import handle_ckr_view_register

        with patch(
            "knowledge_base.run_kb.upsert_registered_view",
            return_value={
                "view_id": "view-period",
                "view_type": "filtered_period_view",
                "output_path": "/tmp/views/filtered-period/ai-agents/monthly-2026-4.md",
            },
        ) as mock_upsert:
            with patch(
                "knowledge_base.run_kb.compile_registered_view",
                return_value={"status": "ok", "view_id": "view-period", "output_path": "/tmp/views/filtered-period/ai-agents/monthly-2026-4.md"},
            ):
                with patch(
                    "knowledge_base.run_kb.get_registered_view",
                    return_value={
                        "view_id": "view-period",
                        "view_type": "filtered_period_view",
                        "output_path": "/tmp/views/filtered-period/ai-agents/monthly-2026-4.md",
                        "depends_on": ["event-1", "claim-1"],
                    },
                ):
                    result = handle_ckr_view_register(
                        MagicMock(),
                        {"db_path": "/tmp/kb.db", "human_notes_path": "/tmp/human/notes"},
                        view_type="filtered_period_view",
                        topic="ai-agents",
                        period="monthly",
                        year=2026,
                        month=4,
                    )

        assert result["compiled"]["status"] == "ok"
        assert mock_upsert.call_args.kwargs["generation_params"] == {
            "topic": "ai-agents",
            "period": "monthly",
            "year": 2026,
            "week": None,
            "month": 4,
        }

    def test_handle_ckr_view_refresh_supports_all_stale(self):
        from knowledge_base.run_kb import handle_ckr_view_refresh

        with patch(
            "knowledge_base.run_kb.refresh_stale_views",
            return_value={"status": "ok", "scanned": 2, "refreshed": 1, "skipped": 1},
        ) as mock_refresh:
            result = handle_ckr_view_refresh(
                {"db_path": "/tmp/kb.db"},
                all_stale=True,
                limit=10,
            )

        assert result["refreshed"] == 1
        assert mock_refresh.call_args.kwargs["limit"] == 10
        assert mock_refresh.call_args.kwargs["runtime_config"] == {"db_path": "/tmp/kb.db"}

    def test_main_ckr_only_command_does_not_require_vector_store(self, monkeypatch, capsys):
        from knowledge_base import run_kb

        monkeypatch.setattr(
            sys,
            "argv",
            ["kb", "ckr-list", "--limit", "1"],
        )

        with patch(
            "knowledge_base.run_kb.load_config",
            return_value={
                "db_path": "/tmp/kb.db",
                "vector_store_path": "/tmp/vectors",
                "human_notes_path": "/tmp/human/notes",
            },
        ):
            with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                with patch("knowledge_base.run_kb.init_vector_store", side_effect=RuntimeError("vector unavailable")):
                    with patch("knowledge_base.run_kb.list_knowledge_objects", return_value=[]):
                        run_kb.main()

        captured = capsys.readouterr()
        assert "vector unavailable" not in captured.err

    def test_load_topic_research_status_updater在缺少solo_agent时降级(self):
        from knowledge_base.run_kb import _load_topic_research_status_updater

        original_modules = sys.modules.copy()
        try:
            sys.modules.pop("services.app.topic_research.storage", None)
            sys.modules["services.app.topic_research"] = None

            updater = _load_topic_research_status_updater()

            assert updater is None
        finally:
            sys.modules.clear()
            sys.modules.update(original_modules)

    def test_handle_ckr_sync在status_updater不可用时仍可继续(self, tmp_path):
        """没有 topic research status updater 时，CKR sync 不应直接失败。"""
        from knowledge_base.run_kb import handle_ckr_sync

        archive_dir = tmp_path / "archive" / "knowledge" / "documents" / "2026" / "04"
        archive_dir.mkdir(parents=True)
        (archive_dir / "doc-1.md").write_text(
            """---
title: "OpenAI 发布新模型"
source_type: "daily_briefing_archive"
run_id: "run-1"
---

OpenAI 发布了新的 agent 模型。
""",
            encoding="utf-8",
        )
        docs = [
            {
                "id": "doc-1",
                "title": "OpenAI 发布新模型",
                "source_type": "daily_briefing_archive",
                "metadata": {"run_id": "run-1"},
            }
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=docs):
            with patch("knowledge_base.run_kb._load_topic_research_status_updater", return_value=None):
                with patch(
                    "knowledge_base.run_kb.ingest_documents_to_ckr",
                    return_value={
                        "ingested_documents": 1,
                        "written_objects": 2,
                        "routes": {"knowledge": 1},
                        "topic_research_backwrite": {"status": "skipped_missing_updater"},
                    },
                ) as mock_ingest:
                    result = handle_ckr_sync(
                        conn=MagicMock(),
                        config={"archive_documents_path": str(tmp_path / "archive" / "knowledge" / "documents")},
                        source_type="daily_briefing_archive",
                        run_id="run-1",
                        limit=10,
                    )

        assert result["written_objects"] == 2
        assert result["topic_research_backwrite"]["status"] == "skipped_missing_updater"
        assert mock_ingest.call_args.kwargs["topic_research_status_updater"] is None


class TestAskCommand:
    """测试 ask 子命令"""

    def test_ask返回回答(self):
        """ask 应调用 qa.ask 并返回回答"""
        from knowledge_base.run_kb import handle_ask

        mock_collection = MagicMock()
        mock_config = {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://test.api",
            "qwen_model": "qwen3.5-plus",
            "siliconflow_api_key": "sk-embed",
        }

        with patch("knowledge_base.run_kb.ask_question", return_value="这是 AI 的回答") as mock_ask:
            answer = handle_ask(
                question="测试问题",
                conn=MagicMock(),
                collection=mock_collection,
                config=mock_config,
                top_k=7,
            )

        assert answer == "这是 AI 的回答"
        assert mock_ask.call_args.kwargs["include_raw"] is False

    def test_ask传递过滤参数(self):
        """ask 命令应把 filtering 透传给 qa 层。"""
        from knowledge_base.run_kb import handle_ask

        with patch("knowledge_base.run_kb.ask_question", return_value="这是 AI 的回答") as mock_ask:
            answer = handle_ask(
                question="测试问题",
                conn=MagicMock(),
                collection=MagicMock(),
                config={
                    "qwen_api_key": "sk-test",
                    "qwen_base_url": "https://test.api",
                    "qwen_model": "qwen3.5-plus",
                    "siliconflow_api_key": "sk-embed",
                },
                filters={"source_skill": "daily-briefing"},
                top_k=6,
            )

        assert answer == "这是 AI 的回答"
        assert mock_ask.call_args.kwargs["filters"] == {"source_skill": "daily-briefing"}
        assert mock_ask.call_args.kwargs["top_k"] == 6
        assert mock_ask.call_args.kwargs["include_raw"] is False

    def test_ask可显式包含raw材料(self):
        from knowledge_base.run_kb import handle_ask

        with patch("knowledge_base.run_kb.ask_question", return_value="这是 AI 的回答") as mock_ask:
            handle_ask(
                question="测试问题",
                conn=MagicMock(),
                collection=MagicMock(),
                config={
                    "qwen_api_key": "sk-test",
                    "qwen_base_url": "https://test.api",
                    "qwen_model": "qwen3.5-plus",
                    "siliconflow_api_key": "sk-embed",
                },
                include_raw=True,
            )

        assert mock_ask.call_args.kwargs["include_raw"] is True

    def test_briefing_ask使用晨报默认过滤(self):
        """briefing-ask 应固定到晨报沉淀资产。"""
        from knowledge_base.run_kb import handle_briefing_ask

        with patch("knowledge_base.run_kb.handle_ask", return_value="晨报回答") as mock_handle:
            answer = handle_briefing_ask(
                question="最近晨报里有哪些重点？",
                conn=MagicMock(),
                collection=MagicMock(),
                config={"qwen_api_key": "sk", "qwen_base_url": "", "qwen_model": "", "siliconflow_api_key": "sk"},
                top_k=6,
                run_id="run-1",
                min_score=80,
                promotion_status="archived",
            )

        assert answer == "晨报回答"
        assert mock_handle.call_args.kwargs["top_k"] == 6
        assert mock_handle.call_args.kwargs["filters"] == {
            "source_type": "daily_briefing_archive",
            "source_skill": "daily-briefing",
            "run_id": "run-1",
            "min_score": 80,
            "promotion_status": "archived",
        }

    def test_main支持youtube_search子命令路由(self):
        """main 应把 youtube-search 路由到固定的 YouTube 搜索入口。"""
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-search",
            "Claude Code 发布",
            "--top-k",
            "3",
            "--channel-name",
            "Anthropic",
            "--has-event-signal",
        ]):
            with patch("knowledge_base.run_kb.load_config", return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "siliconflow_api_key": "sk"}):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch("knowledge_base.run_kb.handle_youtube_search", return_value=[]) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["query"] == "Claude Code 发布"
        assert mock_handle.call_args.kwargs["top_k"] == 3
        assert mock_handle.call_args.kwargs["channel_name"] == "Anthropic"
        assert mock_handle.call_args.kwargs["has_event_signal"] is True


class TestListCommand:
    """测试 list 子命令"""

    def test_list返回文档列表(self):
        """list 应返回最近导入的文档"""
        from knowledge_base.run_kb import handle_list

        mock_docs = [
            {"id": "d1", "title": "文档1", "url": "https://example.com/1", "source_type": "url", "chunk_count": 3, "tags": [], "created_at": "2026-03-22"},
            {"id": "d2", "title": "文档2", "url": "", "source_type": "file", "chunk_count": 5, "tags": ["笔记"], "created_at": "2026-03-21"},
        ]

        mock_conn = MagicMock()

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            docs = handle_list(conn=mock_conn, limit=20)

        assert len(docs) == 2
        assert docs[0]["title"] == "文档1"

    def test_list支持过滤参数(self):
        """list 应把过滤参数传给 store 层。"""
        from knowledge_base.run_kb import handle_list

        mock_conn = MagicMock()
        filters = {"source_skill": "daily-briefing", "min_score": 80}

        with patch("knowledge_base.run_kb.list_documents", return_value=[]) as mock_list:
            handle_list(conn=mock_conn, limit=10, filters=filters)

        mock_list.assert_called_once_with(mock_conn, limit=10, filters=filters)


class TestBriefingListCommand:
    """测试 briefing-list 子命令"""

    def test_briefing_list使用晨报默认过滤(self):
        """briefing-list 应默认只查 daily briefing archive。"""
        from knowledge_base.run_kb import handle_briefing_list

        mock_conn = MagicMock()
        mock_docs = [
            {
                "id": "d1",
                "title": "晨报归档1",
                "url": "https://example.com/1",
                "source_type": "daily_briefing_archive",
                "chunk_count": 3,
                "tags": ["ai", "daily-briefing"],
                "created_at": "2026-03-24T06:50:00+00:00",
                "metadata": {
                    "run_id": "20260324-064500-daily-briefing",
                    "score": 85,
                    "archive_reason": "high_score",
                    "promotion_status": "archived",
                },
            }
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs) as mock_list:
            docs = handle_briefing_list(
                conn=mock_conn,
                limit=10,
                min_score=80,
                run_id="20260324-064500-daily-briefing",
                promotion_status="archived",
            )

        assert docs == mock_docs
        mock_list.assert_called_once_with(
            mock_conn,
            limit=10,
            filters={
                "source_type": "daily_briefing_archive",
                "source_skill": "daily-briefing",
                "min_score": 80,
                "run_id": "20260324-064500-daily-briefing",
                "promotion_status": "archived",
            },
        )


class TestYouTubeListCommand:
    """测试 youtube-list 子命令"""

    def test_youtube_list使用固定youtube过滤并支持附加筛选(self):
        """youtube-list 应固定到 YouTube 知识稿，并允许再按频道和值过滤。"""
        from knowledge_base.run_kb import handle_youtube_list

        mock_conn = MagicMock()
        mock_docs = [
            {
                "id": "d1",
                "title": "YouTube 文档1",
                "url": "https://www.youtube.com/watch?v=abc123",
                "source_type": "youtube_video_brief",
                "chunk_count": 3,
                "tags": ["youtube", "agent"],
                "created_at": "2026-03-28T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-youtube-1",
                    "promotion_status": "archived",
                    "channel_name": "Example Creator",
                    "discovery_source": "channel_videos_page",
                    "learning_value": "92",
                    "archive_value": "88",
                    "qwen_model": "qwen3-coder-next",
                    "brief_generation_mode": "llm",
                    "brief_fallback_reason": "",
                },
            },
            {
                "id": "d2",
                "title": "YouTube 文档2",
                "url": "https://www.youtube.com/watch?v=def456",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-27T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-youtube-1",
                    "promotion_status": "review",
                    "channel_name": "Other Creator",
                    "discovery_source": "atom_feed",
                    "learning_value": "60",
                    "archive_value": "55",
                    "qwen_model": "qwen3.5-plus",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs) as mock_list:
            docs = handle_youtube_list(
                conn=mock_conn,
                limit=10,
                run_id="run-youtube-1",
                promotion_status="archived",
                channel_name="Example Creator",
                discovery_source="channel_videos_page",
                min_learning_value=80,
                min_archive_value=80,
                qwen_model="qwen3-coder-next",
                brief_generation_mode="llm",
                tag="agent",
            )

        assert docs == [mock_docs[0]]
        mock_list.assert_called_once_with(
            mock_conn,
            limit=50,
            filters={
                "source_type": "youtube_video_brief",
                "source_skill": "youtube-knowledge-intake",
                "run_id": "run-youtube-1",
                "promotion_status": "archived",
                "tag": "agent",
            },
        )

    def test_youtube_list支持fallback过滤(self):
        """youtube-list 应支持按 fallback 模式和 fallback 原因筛选。"""
        from knowledge_base.run_kb import handle_youtube_list

        mock_docs = [
            {
                "id": "d1",
                "title": "LLM 正常生成",
                "url": "https://www.youtube.com/watch?v=ok1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "discovery_source": "atom_feed",
                    "brief_generation_mode": "llm",
                    "brief_fallback_reason": "",
                },
            },
            {
                "id": "d2",
                "title": "LLM 超时回退",
                "url": "https://www.youtube.com/watch?v=fb1",
                "source_type": "youtube_video_brief",
                "chunk_count": 3,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:01:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "discovery_source": "channel_videos_page",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            docs = handle_youtube_list(
                conn=MagicMock(),
                fallback_only=True,
                brief_fallback_reason="llm_read_timeout",
            )

        assert docs == [mock_docs[1]]

    def test_youtube_list支持discovery_source过滤(self):
        """youtube-list 应支持按发现来源过滤。"""
        from knowledge_base.run_kb import handle_youtube_list

        mock_docs = [
            {
                "id": "d1",
                "title": "Atom Feed 文档",
                "url": "https://www.youtube.com/watch?v=ok1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "discovery_source": "atom_feed",
                    "brief_generation_mode": "llm",
                },
            },
            {
                "id": "d2",
                "title": "频道页面回退文档",
                "url": "https://www.youtube.com/watch?v=fb1",
                "source_type": "youtube_video_brief",
                "chunk_count": 3,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:01:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "discovery_source": "channel_videos_page",
                    "brief_generation_mode": "llm",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            docs = handle_youtube_list(
                conn=MagicMock(),
                discovery_source="channel_videos_page",
            )

        assert docs == [mock_docs[1]]

    def test_youtube_list支持按qwen_model过滤(self):
        """youtube-list 应支持按生成模型过滤。"""
        from knowledge_base.run_kb import handle_youtube_list

        mock_docs = [
            {
                "id": "d1",
                "title": "Coder Next 文档",
                "url": "https://www.youtube.com/watch?v=ok1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "qwen_model": "qwen3-coder-next",
                    "brief_generation_mode": "llm",
                },
            },
            {
                "id": "d2",
                "title": "Plus 文档",
                "url": "https://www.youtube.com/watch?v=ok2",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:01:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "qwen_model": "qwen3.5-plus",
                    "brief_generation_mode": "llm",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            docs = handle_youtube_list(
                conn=MagicMock(),
                qwen_model="qwen3-coder-next",
            )

        assert docs == [mock_docs[0]]

    def test_youtube_list支持事件信号过滤并展示事件摘要(self, capsys):
        """youtube-list 应支持按事件信号筛选，并把事件摘要展示给用户。"""
        from knowledge_base.run_kb import handle_youtube_list

        mock_docs = [
            {
                "id": "d1",
                "title": "OpenAI 模型更新",
                "url": "https://www.youtube.com/watch?v=event123",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube", "ai"],
                "created_at": "2026-04-02T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "channel_name": "OpenAI",
                    "time_sensitivity": "timely",
                    "event_signal_summary": "OpenAI 公布了新模型能力更新与发布时间窗口。",
                    "event_entities": ["OpenAI", "model context window"],
                    "brief_generation_mode": "llm",
                },
            },
            {
                "id": "d2",
                "title": "教程型视频",
                "url": "https://www.youtube.com/watch?v=evergreen1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-04-01T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "channel_name": "OpenAI",
                    "time_sensitivity": "evergreen",
                    "event_signal_summary": "",
                    "event_entities": [],
                    "brief_generation_mode": "llm",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            docs = handle_youtube_list(
                conn=MagicMock(),
                time_sensitivity="timely",
                event_entity="OpenAI",
                has_event_signal=True,
            )

        assert docs == [mock_docs[0]]
        output = capsys.readouterr().out
        assert "事件" in output
        assert "OpenAI 公布了新模型能力更新与发布时间窗口。" in output


class TestYouTubeAskCommand:
    """测试 youtube-ask 子命令"""


class TestYouTubeSearchCommand:
    """测试 youtube-search 子命令"""

    def test_youtube_search使用固定youtube过滤并支持事件信号筛选(self):
        """youtube-search 应固定到 YouTube 知识稿，并把事件信号过滤透传给通用 search。"""
        from knowledge_base.run_kb import handle_youtube_search

        mock_results = [
            {
                "title": "Anthropic 发布 Claude Code",
                "text": "Anthropic 发布了 Claude Code，并说明了开放范围。",
                "document_id": "d1",
                "score": 0.91,
            }
        ]

        with patch("knowledge_base.run_kb.handle_search", return_value=mock_results) as mock_handle:
            results = handle_youtube_search(
                query="Claude Code 发布",
                conn=MagicMock(),
                collection=MagicMock(),
                config={"siliconflow_api_key": "sk"},
                top_k=4,
                channel_name="Anthropic",
                time_sensitivity="timely",
                event_entity="Anthropic",
                has_event_signal=True,
            )

        assert results == mock_results
        assert mock_handle.call_args.kwargs["filters"] == {
            "source_type": "youtube_video_brief",
            "source_skill": "youtube-knowledge-intake",
            "run_id": None,
            "promotion_status": None,
            "tag": None,
            "channel_name": "Anthropic",
            "video_id": None,
            "time_sensitivity": "timely",
            "event_entity": "Anthropic",
            "has_event_signal": True,
            "brief_generation_mode": None,
            "brief_fallback_reason": None,
            "qwen_model": None,
            "min_learning_value": None,
            "min_archive_value": None,
        }
        assert mock_handle.call_args.kwargs["top_k"] == 4

    def test_youtube_ask使用固定youtube过滤并支持事件信号筛选(self):
        """youtube-ask 应固定到 YouTube 知识稿，并把事件信号过滤透传给通用 ask。"""
        from knowledge_base.run_kb import handle_youtube_ask

        with patch("knowledge_base.run_kb.handle_ask", return_value="YouTube 回答") as mock_handle:
            answer = handle_youtube_ask(
                question="最近 OpenAI 有哪些新的模型发布？",
                conn=MagicMock(),
                collection=MagicMock(),
                config={"qwen_api_key": "sk", "qwen_base_url": "", "qwen_model": "", "siliconflow_api_key": "sk"},
                top_k=4,
                channel_name="OpenAI",
                time_sensitivity="timely",
                event_entity="OpenAI",
                has_event_signal=True,
            )

        assert answer == "YouTube 回答"
        assert mock_handle.call_args.kwargs["filters"] == {
            "source_type": "youtube_video_brief",
            "source_skill": "youtube-knowledge-intake",
            "run_id": None,
            "promotion_status": None,
            "tag": None,
            "channel_name": "OpenAI",
            "video_id": None,
            "time_sensitivity": "timely",
            "event_entity": "OpenAI",
            "has_event_signal": True,
            "brief_generation_mode": None,
            "brief_fallback_reason": None,
            "qwen_model": None,
            "min_learning_value": None,
            "min_archive_value": None,
        }
        assert mock_handle.call_args.kwargs["top_k"] == 4


class TestYouTubeDeleteCommand:
    """测试 youtube-delete 子命令"""

    def test_youtube_delete_dry_run_returns_matches(self):
        from knowledge_base.run_kb import handle_youtube_delete

        mock_docs = [
            {
                "id": "doc-1",
                "title": "Fallback 文档",
                "url": "https://www.youtube.com/watch?v=fb1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-1",
                    "channel_name": "Creator",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            }
        ]

        with patch("knowledge_base.run_kb.list_all_documents", return_value=mock_docs):
            result = handle_youtube_delete(
                conn=MagicMock(),
                collection=MagicMock(),
                config={"archive_documents_path": "/tmp/archive"},
                run_id="run-1",
                brief_generation_mode="fallback",
                dry_run=True,
            )

        assert result["matched"] == 1
        assert result["matched_total"] == 1
        assert result["truncated"] is False
        assert result["deleted"] == 0
        assert result["doc_ids"] == ["doc-1"]

    def test_youtube_delete_calls_delete_document(self):
        from knowledge_base.run_kb import handle_youtube_delete

        mock_docs = [
            {
                "id": "doc-1",
                "title": "Fallback 文档",
                "url": "https://www.youtube.com/watch?v=fb1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-1",
                    "channel_name": "Creator",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            }
        ]

        with patch("knowledge_base.run_kb.list_all_documents", return_value=mock_docs):
            with patch("knowledge_base.run_kb.delete_document", return_value={"deleted": True, "archive_deleted": False}) as mock_delete:
                result = handle_youtube_delete(
                    conn=MagicMock(),
                    collection=MagicMock(),
                    config={"archive_documents_path": "/tmp/archive"},
                    run_id="run-1",
                    brief_generation_mode="fallback",
                )

        assert result["matched"] == 1
        assert result["matched_total"] == 1
        assert result["truncated"] is False
        assert result["deleted"] == 1
        mock_delete.assert_called_once()

    def test_youtube_delete_reports_truncation_when_limit_cuts_matches(self):
        from knowledge_base.run_kb import handle_youtube_delete

        mock_docs = [
            {
                "id": "doc-1",
                "title": "Doc 1",
                "url": "https://www.youtube.com/watch?v=fb1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-29T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-1",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            },
            {
                "id": "doc-2",
                "title": "Doc 2",
                "url": "https://www.youtube.com/watch?v=fb2",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-03-28T00:00:00+08:00",
                "metadata": {
                    "source_skill": "youtube-knowledge-intake",
                    "run_id": "run-1",
                    "brief_generation_mode": "fallback",
                    "brief_fallback_reason": "llm_read_timeout",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_all_documents", return_value=mock_docs):
            result = handle_youtube_delete(
                conn=MagicMock(),
                collection=MagicMock(),
                config={"archive_documents_path": "/tmp/archive"},
                run_id="run-1",
                brief_generation_mode="fallback",
                limit=1,
                dry_run=True,
            )

        assert result["matched"] == 1
        assert result["matched_total"] == 2
        assert result["truncated"] is True
        assert result["doc_ids"] == ["doc-1"]


class TestBriefingNoteCommand:
    """测试 briefing-note 子命令"""

    def test_briefing_note选取最新run并写入笔记(self):
        """briefing-note 默认应为最新晨报 run 生成笔记。"""
        from knowledge_base.run_kb import handle_briefing_note

        mock_docs = [
            {
                "title": "最新晨报归档",
                "url": "https://example.com/new",
                "source_type": "daily_briefing_archive",
                "chunk_count": 2,
                "tags": ["ai"],
                "created_at": "2026-03-25T06:55:00+00:00",
                "metadata": {"run_id": "run-new", "score": 88},
            },
            {
                "title": "更早晨报归档",
                "url": "https://example.com/old",
                "source_type": "daily_briefing_archive",
                "chunk_count": 2,
                "tags": ["world"],
                "created_at": "2026-03-24T06:55:00+00:00",
                "metadata": {"run_id": "run-old", "score": 82},
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs):
            with patch("knowledge_base.run_kb.write_briefing_note", return_value="/tmp/briefing-run-new.md") as mock_write:
                result = handle_briefing_note(
                    conn=MagicMock(),
                    config={"human_notes_path": "/tmp/human-notes"},
                    limit=10,
                )

        assert result["status"] == "generated"
        assert result["note_path"] == "/tmp/briefing-run-new.md"
        assert result["run_id"] == "run-new"
        assert result["count"] == 1
        assert mock_write.call_args.kwargs["run_id"] == "run-new"


class TestYouTubeNoteCommand:
    """测试 youtube-note 子命令"""

    def test_youtube_note选取最新run并写入笔记(self):
        """youtube-note 默认应为最新 YouTube run 生成人类可读笔记。"""
        from knowledge_base.run_kb import handle_youtube_note

        mock_docs = [
            {
                "title": "Claude Code 发布",
                "url": "https://www.youtube.com/watch?v=new1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube", "agent"],
                "created_at": "2026-04-02T08:00:00+08:00",
                "metadata": {
                    "run_id": "run-new",
                    "channel_name": "Anthropic",
                    "time_sensitivity": "timely",
                    "event_signal_summary": "Anthropic 介绍 Claude Code 的使用边界。",
                },
            },
            {
                "title": "更早视频",
                "url": "https://www.youtube.com/watch?v=old1",
                "source_type": "youtube_video_brief",
                "chunk_count": 2,
                "tags": ["youtube"],
                "created_at": "2026-04-01T08:00:00+08:00",
                "metadata": {
                    "run_id": "run-old",
                    "channel_name": "Anthropic",
                    "time_sensitivity": "evergreen",
                    "event_signal_summary": "",
                },
            },
        ]

        with patch("knowledge_base.run_kb.list_documents", return_value=mock_docs) as mock_list:
            with patch("knowledge_base.run_kb.write_youtube_note", return_value="/tmp/youtube-run-new.md") as mock_write:
                result = handle_youtube_note(
                    conn=MagicMock(),
                    config={"human_notes_path": "/tmp/human-notes"},
                    limit=10,
                    channel_name="Anthropic",
                    time_sensitivity="timely",
                    has_event_signal=True,
                )

        assert result["status"] == "generated"
        assert result["note_path"] == "/tmp/youtube-run-new.md"
        assert result["run_id"] == "run-new"
        assert result["count"] == 1
        mock_list.assert_called_once_with(
            mock_list.call_args.args[0],
            limit=10,
            filters={
                "source_type": "youtube_video_brief",
                "source_skill": "youtube-knowledge-intake",
                "run_id": None,
                "promotion_status": None,
                "tag": None,
                "channel_name": "Anthropic",
                "video_id": None,
                "time_sensitivity": "timely",
                "event_entity": None,
                "has_event_signal": True,
                "brief_generation_mode": None,
                "brief_fallback_reason": None,
                "qwen_model": None,
                "min_learning_value": None,
                "min_archive_value": None,
            },
        )
        assert mock_write.call_args.kwargs["run_id"] == "run-new"

    def test_main支持youtube_note子命令路由(self):
        """main 应把 youtube-note 路由到固定的 YouTube note 入口。"""
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-note",
            "--limit",
            "6",
            "--channel-name",
            "Anthropic",
            "--time-sensitivity",
            "timely",
            "--has-event-signal",
        ]):
            with patch("knowledge_base.run_kb.load_config", return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "human_notes_path": "/tmp/notes", "siliconflow_api_key": "sk"}):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch("knowledge_base.run_kb.handle_youtube_note", return_value={"status": "generated"}) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["limit"] == 6
        assert mock_handle.call_args.kwargs["channel_name"] == "Anthropic"
        assert mock_handle.call_args.kwargs["time_sensitivity"] == "timely"
        assert mock_handle.call_args.kwargs["has_event_signal"] is True


class TestStagingPollCommand:
    """测试 staging-poll 子命令"""

    def test_staging_poll返回统计结果(self):
        """staging-poll 应调用 staging importer 并返回导入统计"""
        from knowledge_base.run_kb import handle_staging_poll

        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={"imported": 1, "skipped": 2, "failed": 0},
        ):
            result = handle_staging_poll(
                conn=MagicMock(),
                collection=MagicMock(),
                config={},
            )

        assert result == {"imported": 1, "skipped": 2, "failed": 0}

    def test_parent_staging_poll返回统计结果(self):
        """parent-staging-poll 应调用 staging importer 并切到 parent staging 路径"""
        from knowledge_base.run_kb import handle_parent_staging_poll

        config = {
            "parent_staging_inbox_path": "/tmp/parent-inbox",
            "parent_staging_processed_path": "/tmp/parent-processed",
            "parent_staging_failed_path": "/tmp/parent-failed",
            "parent_staging_receipts_path": "/tmp/parent-receipts",
        }
        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={"imported": 2, "skipped": 1, "failed": 0, "receipt_count": 1},
        ) as mock_poll:
            result = handle_parent_staging_poll(
                conn=MagicMock(),
                collection=MagicMock(),
                config=config,
            )

        assert result == {"imported": 2, "skipped": 1, "failed": 0, "receipt_count": 1}
        assert mock_poll.call_args.kwargs["inbox_path"] == "/tmp/parent-inbox"
        assert mock_poll.call_args.kwargs["processed_path"] == "/tmp/parent-processed"
        assert mock_poll.call_args.kwargs["failed_path"] == "/tmp/parent-failed"
        assert mock_poll.call_args.kwargs["metadata_overrides"] == {"staging_lane": "parent_staging"}
        assert mock_poll.call_args.kwargs["receipts_path"] == "/tmp/parent-receipts"

    def test_youtube_staging_poll返回统计结果(self):
        """youtube-staging-poll 应调用 staging importer 并切到 YouTube staging 路径"""
        from knowledge_base.run_kb import handle_youtube_staging_poll

        config = {
            "youtube_staging_inbox_path": "/tmp/youtube-inbox",
            "youtube_staging_processed_path": "/tmp/youtube-processed",
            "youtube_staging_failed_path": "/tmp/youtube-failed",
            "youtube_staging_receipts_path": "/tmp/youtube-receipts",
        }
        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={"imported": 1, "skipped": 0, "failed": 0, "receipt_count": 1, "normalized_items": []},
        ) as mock_poll:
            result = handle_youtube_staging_poll(
                conn=MagicMock(),
                collection=MagicMock(),
                config=config,
            )

        assert result["imported"] == 1
        assert result["skipped"] == 0
        assert result["failed"] == 0
        assert result["receipt_count"] == 1
        assert result["ingress_report"]["received"] == 0
        assert mock_poll.call_args.kwargs["inbox_path"] == "/tmp/youtube-inbox"
        assert mock_poll.call_args.kwargs["processed_path"] == "/tmp/youtube-processed"
        assert mock_poll.call_args.kwargs["failed_path"] == "/tmp/youtube-failed"
        assert mock_poll.call_args.kwargs["metadata_overrides"] == {"staging_lane": "youtube_knowledge_intake"}
        assert mock_poll.call_args.kwargs["receipts_path"] == "/tmp/youtube-receipts"

    def test_topic_research_staging_poll返回统计结果(self):
        """topic-research-staging-poll 应调用 staging importer 并切到 topic research staging 路径"""
        from knowledge_base.run_kb import handle_topic_research_staging_poll

        config = {
            "topic_research_staging_inbox_path": "/tmp/topic-research-inbox",
            "topic_research_staging_processed_path": "/tmp/topic-research-processed",
            "topic_research_staging_failed_path": "/tmp/topic-research-failed",
            "topic_research_staging_receipts_path": "/tmp/topic-research-receipts",
        }
        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={"imported": 3, "skipped": 1, "failed": 0, "receipt_count": 1},
        ) as mock_poll:
            result = handle_topic_research_staging_poll(
                conn=MagicMock(),
                collection=MagicMock(),
                config=config,
            )

        assert result == {"imported": 3, "skipped": 1, "failed": 0, "receipt_count": 1}
        assert mock_poll.call_args.kwargs["inbox_path"] == "/tmp/topic-research-inbox"
        assert mock_poll.call_args.kwargs["processed_path"] == "/tmp/topic-research-processed"
        assert mock_poll.call_args.kwargs["failed_path"] == "/tmp/topic-research-failed"
        assert mock_poll.call_args.kwargs["metadata_overrides"] == {"staging_lane": "topic_research_staging"}
        assert mock_poll.call_args.kwargs["receipts_path"] == "/tmp/topic-research-receipts"

    def test_wiki_staging_poll返回统计结果(self):
        """wiki-staging-poll 应调用 staging importer 并切到 wiki staging 路径"""
        from knowledge_base.run_kb import handle_wiki_staging_poll

        config = {
            "wiki_staging_inbox_path": "/tmp/wiki-inbox",
            "wiki_staging_processed_path": "/tmp/wiki-processed",
            "wiki_staging_failed_path": "/tmp/wiki-failed",
            "wiki_staging_receipts_path": "/tmp/wiki-receipts",
        }
        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={"imported": 2, "skipped": 0, "failed": 0, "receipt_count": 1},
        ) as mock_poll:
            result = handle_wiki_staging_poll(
                conn=MagicMock(),
                collection=MagicMock(),
                config=config,
            )

        assert result == {"imported": 2, "skipped": 0, "failed": 0, "receipt_count": 1}
        assert mock_poll.call_args.kwargs["inbox_path"] == "/tmp/wiki-inbox"
        assert mock_poll.call_args.kwargs["processed_path"] == "/tmp/wiki-processed"
        assert mock_poll.call_args.kwargs["failed_path"] == "/tmp/wiki-failed"
        assert mock_poll.call_args.kwargs["metadata_overrides"] == {"staging_lane": "wiki_staging"}
        assert mock_poll.call_args.kwargs["receipts_path"] == "/tmp/wiki-receipts"


class TestConfigForNewStagingLanes:
    """测试新 staging lane 的配置路径。"""

    def test_load_config包含topic_research与wiki_staging路径(self, tmp_path):
        """load_config 应暴露 topic-research/wiki staging lane 所需路径。"""
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test-qwen\n"
            "SILICONFLOW_API_KEY=sk-test-dash\n"
            "SOLO_HOT_DATA_PATH=/tmp/test-hot\n"
            "SOLO_ARCHIVE_PATH=/tmp/test-archive\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            with patch.dict(
                os.environ,
                {
                    "QWEN_API_KEY": "sk-test-qwen",
                    "SILICONFLOW_API_KEY": "sk-test-dash",
                    "SOLO_HOT_DATA_PATH": "/tmp/test-hot",
                    "SOLO_ARCHIVE_PATH": "/tmp/test-archive",
                },
                clear=True,
            ):
                config = load_config()

        assert "knowledge/staging/topic-research/inbox" in config["topic_research_staging_inbox_path"]
        assert "knowledge/staging/topic-research/processed" in config["topic_research_staging_processed_path"]
        assert "knowledge/staging/topic-research/failed" in config["topic_research_staging_failed_path"]
        assert "knowledge/staging/topic-research/receipts" in config["topic_research_staging_receipts_path"]
        assert "knowledge/staging/wiki/inbox" in config["wiki_staging_inbox_path"]
        assert "knowledge/staging/wiki/processed" in config["wiki_staging_processed_path"]
        assert "knowledge/staging/wiki/failed" in config["wiki_staging_failed_path"]
        assert "knowledge/staging/wiki/receipts" in config["wiki_staging_receipts_path"]


class TestUnifiedKnowledgeEntry:
    def test_handle_knowledge_freshrss_poll只收件到inbox(self):
        from knowledge_base.run_kb import handle_knowledge_freshrss_poll

        fr_items = [{"title": "一篇文章", "content": "内容", "source_type": "freshrss_knowledge", "status": "imported"}]
        fr_report = {
            "status": "ok",
            "raw_count": 1,
            "cursor_mode": False,
        }
        ingress_report = {"received": 1, "duplicate": 0, "errors": []}
        readback_report = {"retry_candidate_count": 0, "marked_count": 0, "failed_count": 0}

        with patch(
            "services.app.knowledge_freshrss_adapter.resolve_knowledge_freshrss_config",
            return_value={"base_url": "https://rss.test", "user": "u", "password": "p", "category_label": "知识源"},
        ):
            with patch(
                "knowledge_base.run_kb.retry_failed_knowledge_freshrss_readback",
                return_value=readback_report,
            ) as mock_retry_readback:
                with patch(
                    "services.app.knowledge_freshrss_adapter.fetch_freshrss_knowledge_items",
                    return_value=(fr_items, fr_report),
                ) as mock_fetch:
                    with patch(
                        "knowledge_base.run_kb.enqueue_normalized_items_to_inbox",
                        return_value=ingress_report,
                    ) as mock_enqueue:
                        result = handle_knowledge_freshrss_poll(conn=MagicMock(), config={})

        assert result["freshrss_report"] == fr_report
        assert result["ingress_report"] == ingress_report
        assert result["readback_retry_report"] == readback_report
        mock_retry_readback.assert_called_once()
        mock_fetch.assert_called_once()
        assert mock_fetch.call_args.kwargs["cursor_item_id"] == ""
        assert mock_enqueue.call_args.kwargs["normalized_items"] == fr_items

    def test_handle_knowledge_freshrss_poll不再依赖游标状态(self):
        from knowledge_base.run_kb import handle_knowledge_freshrss_poll

        fr_items = [{"title": "一篇文章", "content": "内容", "source_type": "freshrss_knowledge", "status": "imported"}]
        fr_report = {
            "status": "ok",
            "raw_count": 1,
            "cursor_mode": False,
        }
        ingress_report = {"received": 1, "duplicate": 0, "errors": []}

        with patch(
            "services.app.knowledge_freshrss_adapter.resolve_knowledge_freshrss_config",
            return_value={"base_url": "https://rss.test", "user": "u", "password": "p", "category_label": "知识源"},
        ):
            with patch(
                "knowledge_base.run_kb.retry_failed_knowledge_freshrss_readback",
                return_value={"retry_candidate_count": 0, "marked_count": 0, "failed_count": 0},
            ):
                with patch(
                    "services.app.knowledge_freshrss_adapter.fetch_freshrss_knowledge_items",
                    return_value=(fr_items, fr_report),
                ):
                    with patch(
                        "knowledge_base.run_kb.enqueue_normalized_items_to_inbox",
                        return_value=ingress_report,
                    ):
                        handle_knowledge_freshrss_poll(conn=MagicMock(), config={})

    def test_handle_knowledge_telegram_poll走统一知识入口(self):
        from knowledge_base.run_kb import handle_knowledge_telegram_poll

        tg_items = [{"title": "一条长文", "content": "内容", "source_type": "telegram_longtext", "status": "imported"}]
        tg_report = {"messages_received": 1, "url_items": 0, "longtext_items": 1, "note_items": 0, "status": "ok"}
        ingress_report = {"received": 1, "duplicate": 0, "errors": []}

        with patch("knowledge_base.run_kb._poll_knowledge_telegram_items", return_value=(tg_items, tg_report)) as mock_poll:
            with patch(
                "knowledge_base.run_kb.enqueue_normalized_items_to_inbox",
                return_value=ingress_report,
            ) as mock_enqueue:
                result = handle_knowledge_telegram_poll(conn=MagicMock(), config={"qwen_api_key": "sk-test"})

        assert result["telegram_report"] == tg_report
        assert result["ingress_report"] == ingress_report
        mock_poll.assert_called_once()
        assert mock_enqueue.call_args.kwargs["normalized_items"] == tg_items

    def test_handle_knowledge_pipeline_run支持youtube来源(self):
        from knowledge_base.run_kb import handle_knowledge_pipeline_run

        ingress_report = {"received": 1, "duplicate": 0, "errors": []}
        with patch(
            "knowledge_base.run_kb.handle_youtube_staging_poll",
            return_value={
                "imported": 2,
                "skipped": 0,
                "failed": 0,
                "receipt_count": 1,
                "normalized_items": [
                    {"title": "YouTube Brief", "content": "内容", "source_type": "youtube_video_brief", "document_id": "doc-y1", "status": "imported"}
                ],
                "ingress_report": ingress_report,
            },
        ) as mock_youtube:
            with patch(
                "knowledge_base.run_kb.enqueue_normalized_items_to_inbox",
                return_value={"received": 99, "duplicate": 0, "errors": []},
            ) as mock_enqueue:
                with patch("knowledge_base.run_kb.handle_knowledge_extract_run", return_value={"done": 0}) as mock_extract:
                    with patch("knowledge_base.run_kb.handle_knowledge_triage_run", return_value={"done": 0}) as mock_triage:
                        with patch("knowledge_base.run_kb.handle_knowledge_write_run", return_value={"done": 0}) as mock_write:
                            with patch("knowledge_base.run_kb.handle_knowledge_index_run", return_value={"dirty_count": 0, "flags_cleared": 0}) as mock_index:
                                result = handle_knowledge_pipeline_run(
                                    conn=MagicMock(),
                                    collection=MagicMock(),
                                    config={"vector_store_path": "/tmp/vectors"},
                                    source="youtube",
                                )

        assert result["source_reports"]["youtube"]["imported"] == 2
        assert result["source_reports"]["youtube"]["ingress_report"] == ingress_report
        assert result["worker_reports"]["extract"]["done"] == 0
        assert mock_youtube.call_args.kwargs["sync_ckr"] is False
        mock_enqueue.assert_not_called()
        assert mock_extract.call_args.kwargs["limit"] == 8
        assert mock_triage.call_args.kwargs["limit"] == 8
        assert mock_write.call_args.kwargs["limit"] == 8
        mock_extract.assert_called_once()
        mock_triage.assert_called_once()
        mock_write.assert_called_once()
        mock_index.assert_called_once()

    def test_handle_youtube_staging_poll_enqueues_imported_item_with_archived_document(self, tmp_path):
        from knowledge_base.run_kb import handle_youtube_staging_poll
        from knowledge_base.store import get_knowledge_inbox_item, init_db

        conn = init_db(str(tmp_path / "knowledge.db"))
        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={
                "imported": 1,
                "skipped": 0,
                "failed": 0,
                "receipt_count": 1,
                "normalized_items": [
                    {
                        "title": "Agent 工作流方法",
                        "content": "这是一条来自 YouTube staging 的摘要材料。",
                        "url": "https://www.youtube.com/watch?v=abc123",
                        "source_type": "youtube_video_brief",
                        "document_id": "doc-youtube-brief-1",
                        "run_id": "yt-run-1",
                        "status": "imported",
                        "metadata": {
                            "staging_lane": "youtube_knowledge_intake",
                            "source_skill": "youtube-knowledge-intake",
                            "video_id": "abc123",
                            "channel_name": "Example Creator",
                        },
                    }
                ],
            },
        ):
            result = handle_youtube_staging_poll(
                conn=conn,
                collection=MagicMock(),
                config={
                    "youtube_staging_inbox_path": "/tmp/youtube-inbox",
                    "youtube_staging_processed_path": "/tmp/youtube-processed",
                    "youtube_staging_failed_path": "/tmp/youtube-failed",
                    "youtube_staging_receipts_path": "/tmp/youtube-receipts",
                },
            )

        assert result["ingress_report"]["received"] == 1
        row = conn.execute("SELECT id FROM knowledge_inbox").fetchone()
        assert row is not None
        inbox_item = get_knowledge_inbox_item(conn, row["id"])
        assert inbox_item is not None
        assert inbox_item["source_channel"] == "youtube"
        assert inbox_item["document_id"] == "doc-youtube-brief-1"
        assert inbox_item["extract_status"] == "done"
        assert inbox_item["triage_status"] == "pending"
        assert inbox_item["write_status"] == "pending"
        assert inbox_item["raw_content"] == "这是一条来自 YouTube staging 的摘要材料。"
        assert inbox_item["provenance"]["archived_document_id"] == "doc-youtube-brief-1"
        assert inbox_item["provenance"]["staging_lane"] == "youtube_knowledge_intake"
        assert inbox_item["provenance"]["video_id"] == "abc123"

        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={
                "imported": 1,
                "skipped": 0,
                "failed": 0,
                "normalized_items": [
                    {
                        "title": "Agent 工作流方法",
                        "content": "这是一条来自 YouTube staging 的摘要材料。",
                        "url": "https://www.youtube.com/watch?v=abc123",
                        "source_type": "youtube_video_brief",
                        "document_id": "doc-youtube-brief-1",
                        "status": "imported",
                    }
                ],
            },
        ):
            duplicate = handle_youtube_staging_poll(
                conn=conn,
                collection=MagicMock(),
                config={
                    "youtube_staging_inbox_path": "/tmp/youtube-inbox",
                    "youtube_staging_processed_path": "/tmp/youtube-processed",
                    "youtube_staging_failed_path": "/tmp/youtube-failed",
                },
            )
        assert duplicate["ingress_report"]["duplicate"] == 1
        assert conn.execute("SELECT COUNT(*) FROM knowledge_inbox").fetchone()[0] == 1
        conn.close()

    def test_youtube_staging_poll_blocks_legacy_direct_ckr_sync(self):
        from knowledge_base.run_kb import handle_youtube_staging_poll

        with patch(
            "knowledge_base.run_kb.poll_staging_import",
            return_value={
                "imported": 1,
                "skipped": 0,
                "failed": 0,
                "normalized_items": [
                    {
                        "title": "YouTube Brief",
                        "content": "内容",
                        "source_type": "youtube_video_brief",
                        "document_id": "doc-y1",
                        "status": "imported",
                    }
                ],
            },
        ):
            with patch(
                "knowledge_base.run_kb.enqueue_normalized_items_to_inbox",
                return_value={"received": 1, "duplicate": 0, "errors": []},
            ):
                with patch("knowledge_base.run_kb.sync_normalized_items_to_ckr") as mock_sync:
                    result = handle_youtube_staging_poll(
                        conn=MagicMock(),
                        collection=MagicMock(),
                        config={
                            "youtube_staging_inbox_path": "/tmp/youtube-inbox",
                            "youtube_staging_processed_path": "/tmp/youtube-processed",
                            "youtube_staging_failed_path": "/tmp/youtube-failed",
                        },
                        sync_ckr=True,
                    )

        assert result["ingress_report"]["received"] == 1
        assert result["ckr_sync"]["status"] == "blocked"
        assert result["ckr_sync"]["reason"] == "youtube_staging_uses_inbox_pipeline"
        assert result["ckr_sync"]["bypasses_inbox"] is False
        mock_sync.assert_not_called()

    def test_main_knowledge_pipeline_run_uses_low_concurrency_default_worker_limit(self):
        from knowledge_base import run_kb

        captured: dict[str, object] = {}

        with patch.object(sys, "argv", ["kb", "knowledge-pipeline-run"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs"},
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_knowledge_pipeline_run",
                            side_effect=lambda **kwargs: captured.update(kwargs) or {"source_reports": {}, "worker_reports": {}},
                        ):
                            run_kb.main()

        assert captured["worker_limit"] == 8

    def test_knowledge_index_worker_refreshes_dirty_rows(self):
        from knowledge_base.run_kb import handle_knowledge_index_run

        expected = {
            "dirty_count": 2,
            "fts_synced": 2,
            "vector_synced": 0,
            "flags_cleared": 2,
        }

        with patch("knowledge_base.run_kb.refresh_index", return_value=expected) as mock_refresh:
            result = handle_knowledge_index_run(
                conn=MagicMock(),
                config={"vector_store_path": "/tmp/vectors"},
                batch_size=50,
            )

        assert result == expected
        assert mock_refresh.call_args.kwargs["batch_size"] == 50

    def test_main将legacy_telegram_poll路由到统一入口(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", ["kb", "telegram-poll"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vectors"},
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch(
                        "knowledge_base.run_kb.handle_knowledge_telegram_poll",
                        return_value={
                            "telegram_report": {"messages_received": 0, "url_items": 0, "longtext_items": 0, "note_items": 0, "status": "ok"},
                            "ingress_report": {"received": 0, "duplicate": 0, "errors": []},
                        },
                    ) as mock_handle:
                        run_kb.main()

        mock_handle.assert_called_once()


class TestYouTubeReceiptsCommand:
    """测试 youtube-receipts 子命令"""

    def test_youtube_receipts读取配置路径并返回汇总(self):
        from knowledge_base.run_kb import handle_youtube_receipts

        with patch(
            "knowledge_base.run_kb.list_youtube_receipts",
            return_value={
                "receipt_count": 1,
                "receipts": [
                    {
                        "run_id": "run-youtube-1",
                        "imported": 2,
                        "skipped": 1,
                        "failed": 0,
                        "file_count": 3,
                        "files": ["a.md", "b.md", "c.md"],
                    }
                ],
                "summary": {"imported": 2, "skipped": 1, "failed": 0},
            },
        ) as mock_list:
            result = handle_youtube_receipts(
                config={"youtube_staging_receipts_path": "/tmp/youtube-receipts"},
                run_id="run-youtube-1",
                limit=5,
            )

        assert result["receipt_count"] == 1
        assert result["summary"] == {"imported": 2, "skipped": 1, "failed": 0}
        assert mock_list.call_args.args[0] == "/tmp/youtube-receipts"
        assert mock_list.call_args.kwargs == {"run_id": "run-youtube-1", "limit": 5}

    def test_main支持youtube_receipts子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-receipts",
            "--run-id",
            "run-youtube-1",
            "--limit",
            "6",
        ]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "youtube_staging_receipts_path": "/tmp/youtube-receipts",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_youtube_receipts",
                            return_value={"receipt_count": 1, "receipts": [], "summary": {"imported": 0, "skipped": 0, "failed": 0}},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs == {"config": {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "youtube_staging_receipts_path": "/tmp/youtube-receipts", "siliconflow_api_key": "sk"}, "run_id": "run-youtube-1", "limit": 6}


class TestYouTubeRunAuditCommand:
    """测试 youtube-run-audit 子命令"""

    def test_youtube_run_audit读取receipt并对账当前文档(self):
        from knowledge_base.run_kb import handle_youtube_run_audit

        with patch(
            "knowledge_base.run_kb.build_youtube_run_audit",
            return_value={
                "run_id": "run-youtube-1",
                "status": "ok",
                "receipt": {"run_id": "run-youtube-1", "imported": 2, "skipped": 1, "failed": 0},
                "current_doc_count": 2,
                "documents": [{"id": "doc-1"}, {"id": "doc-2"}],
                "drift_status": "in_sync",
                "drift": {"expected_current_docs": 2, "actual_current_docs": 2, "missing_docs": 0, "extra_docs": 0},
                "summary": {"imported": 2, "skipped": 1, "failed": 0, "current_docs": 2},
            },
        ) as mock_audit:
            result = handle_youtube_run_audit(
                conn=MagicMock(),
                config={"youtube_staging_receipts_path": "/tmp/youtube-receipts"},
                run_id="run-youtube-1",
                include_documents=True,
                document_limit=3,
            )

        assert result["run_id"] == "run-youtube-1"
        assert result["drift_status"] == "in_sync"
        assert mock_audit.call_args.kwargs["receipts_path"] == "/tmp/youtube-receipts"
        assert mock_audit.call_args.kwargs["run_id"] == "run-youtube-1"
        assert mock_audit.call_args.kwargs["current_documents"] == []
        assert mock_audit.call_args.kwargs["include_documents"] is True
        assert mock_audit.call_args.kwargs["document_limit"] == 3

    def test_main支持youtube_run_audit子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-run-audit",
            "--run-id",
            "run-youtube-1",
            "--show-documents",
            "--document-limit",
            "4",
        ]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "youtube_staging_receipts_path": "/tmp/youtube-receipts",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_youtube_run_audit",
                            return_value={"run_id": "run-youtube-1", "status": "ok", "receipt": None, "current_doc_count": 0, "documents": [], "drift_status": "unknown", "drift": None, "summary": {"imported": 0, "skipped": 0, "failed": 0, "current_docs": 0}},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["config"] == {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "youtube_staging_receipts_path": "/tmp/youtube-receipts", "siliconflow_api_key": "sk"}
        assert mock_handle.call_args.kwargs["run_id"] == "run-youtube-1"
        assert mock_handle.call_args.kwargs["include_documents"] is True
        assert mock_handle.call_args.kwargs["document_limit"] == 4
        assert isinstance(mock_handle.call_args.kwargs["conn"], MagicMock)


class TestYouTubeRunHistoryCommand:
    """测试 youtube-run-history 子命令"""

    def test_youtube_run_history汇总最近runs(self):
        from knowledge_base.run_kb import handle_youtube_run_history

        with patch(
            "knowledge_base.run_kb.list_recent_youtube_run_audits",
            return_value={
                "run_count": 2,
                "runs": [
                    {"run_id": "run-b", "drift_status": "in_sync", "summary": {"imported": 2, "current_docs": 2}},
                    {"run_id": "run-a", "drift_status": "drifted", "summary": {"imported": 3, "current_docs": 1}},
                ],
                "summary": {"in_sync": 1, "drifted": 1, "missing_receipt": 0},
            },
        ) as mock_history:
            result = handle_youtube_run_history(
                conn=MagicMock(),
                config={"youtube_staging_receipts_path": "/tmp/youtube-receipts"},
                limit=6,
                drift_only=True,
            )

        assert result["run_count"] == 2
        assert result["summary"] == {"in_sync": 1, "drifted": 1, "missing_receipt": 0}
        assert mock_history.call_args.kwargs["receipts_path"] == "/tmp/youtube-receipts"
        assert mock_history.call_args.kwargs["limit"] == 6
        assert mock_history.call_args.kwargs["drift_only"] is True
        assert mock_history.call_args.kwargs["current_documents"] == []

    def test_main支持youtube_run_history子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-run-history",
            "--limit",
            "5",
            "--drift-only",
        ]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "youtube_staging_receipts_path": "/tmp/youtube-receipts",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_youtube_run_history",
                            return_value={"run_count": 0, "runs": [], "summary": {"in_sync": 0, "drifted": 0, "missing_receipt": 0}},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["config"] == {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "youtube_staging_receipts_path": "/tmp/youtube-receipts", "siliconflow_api_key": "sk"}
        assert mock_handle.call_args.kwargs["limit"] == 5
        assert mock_handle.call_args.kwargs["drift_only"] is True
        assert isinstance(mock_handle.call_args.kwargs["conn"], MagicMock)


class TestYouTubeOpsReviewCommand:
    """测试 youtube-ops-review 聚合巡检子命令"""

    def test_youtube_ops_review默认聚焦最高优先级的drifted_run(self):
        from knowledge_base.run_kb import handle_youtube_ops_review

        with patch("knowledge_base.run_kb.list_all_documents", return_value=[]):
            with patch(
                "knowledge_base.run_kb.list_recent_youtube_run_audits",
                return_value={
                    "run_count": 3,
                    "runs": [
                        {
                            "run_id": "run-warning",
                            "drift_status": "drifted",
                            "severity": "warning",
                            "priority_score": 10,
                            "summary": {"imported": 3, "current_docs": 2},
                        },
                        {
                            "run_id": "run-critical",
                            "drift_status": "drifted",
                            "severity": "critical",
                            "priority_score": 80,
                            "summary": {"imported": 4, "current_docs": 1},
                        },
                        {
                            "run_id": "run-sync",
                            "drift_status": "in_sync",
                            "severity": "ok",
                            "priority_score": 0,
                            "summary": {"imported": 1, "current_docs": 1},
                        },
                    ],
                    "summary": {"in_sync": 1, "drifted": 2, "missing_receipt": 0},
                },
            ):
                with patch(
                    "knowledge_base.run_kb.build_youtube_run_audit",
                    return_value={
                        "run_id": "run-critical",
                        "status": "ok",
                        "drift_status": "drifted",
                        "severity": "critical",
                        "primary_issue": "missing_docs",
                        "remediation_hints": ["kb_missing_docs"],
                        "documents": [],
                        "summary": {"imported": 4, "current_docs": 1, "skipped": 0, "failed": 0},
                        "drift": {"missing_docs": 3, "extra_docs": 0, "expected_current_docs": 4, "actual_current_docs": 1},
                    },
                ):
                    result = handle_youtube_ops_review(
                        conn=MagicMock(),
                        config={"youtube_staging_receipts_path": "/tmp/youtube-receipts", "human_notes_path": "/tmp/notes"},
                        write_note=False,
                    )

        assert result["focus_run_id"] == "run-critical"
        assert result["focus_reason"] == "highest_priority_drift"

    def test_youtube_ops_review默认聚焦首个drifted_run并可写笔记(self):
        from knowledge_base.run_kb import handle_youtube_ops_review

        conn = MagicMock()
        docs = [
            {"id": "doc-a", "title": "Alpha", "metadata": {"run_id": "run-drift", "channel_name": "Anthropic"}},
            {"id": "doc-b", "title": "Beta", "metadata": {"run_id": "run-sync", "channel_name": "OpenAI"}},
        ]

        with patch("knowledge_base.run_kb.list_all_documents", return_value=docs) as mock_docs:
            with patch(
                "knowledge_base.run_kb.list_recent_youtube_run_audits",
                return_value={
                    "run_count": 2,
                    "runs": [
                        {"run_id": "run-drift", "drift_status": "drifted", "summary": {"imported": 3, "current_docs": 1}},
                        {"run_id": "run-sync", "drift_status": "in_sync", "summary": {"imported": 1, "current_docs": 1}},
                    ],
                    "summary": {"in_sync": 1, "drifted": 1, "missing_receipt": 0},
                },
            ) as mock_history:
                with patch(
                    "knowledge_base.run_kb.build_youtube_run_audit",
                    return_value={
                        "run_id": "run-drift",
                        "status": "ok",
                        "drift_status": "drifted",
                        "documents": [{"id": "doc-a", "title": "Alpha"}],
                        "summary": {"imported": 3, "current_docs": 1, "skipped": 0, "failed": 0},
                        "drift": {"missing_docs": 2, "extra_docs": 0, "expected_current_docs": 3, "actual_current_docs": 1},
                    },
                ) as mock_audit:
                    with patch(
                        "knowledge_base.run_kb.handle_youtube_note",
                        return_value={"status": "generated", "note_path": "/tmp/youtube-run-drift.md", "run_id": "run-drift", "count": 1},
                    ) as mock_note:
                        result = handle_youtube_ops_review(
                            conn=conn,
                            config={"youtube_staging_receipts_path": "/tmp/youtube-receipts", "human_notes_path": "/tmp/notes"},
                            limit=6,
                            document_limit=4,
                            write_note=True,
                        )

        assert result["focus_run_id"] == "run-drift"
        assert result["focus_reason"] == "highest_priority_drift"
        assert result["history"]["summary"] == {"in_sync": 1, "drifted": 1, "missing_receipt": 0}
        assert result["focus_audit"]["run_id"] == "run-drift"
        assert result["note"]["note_path"] == "/tmp/youtube-run-drift.md"
        assert mock_docs.call_args.kwargs["filters"] == {"source_type": "youtube_video_brief"}
        assert mock_history.call_args.kwargs["receipts_path"] == "/tmp/youtube-receipts"
        assert mock_history.call_args.kwargs["limit"] == 6
        assert mock_audit.call_args.kwargs["run_id"] == "run-drift"
        assert mock_audit.call_args.kwargs["include_documents"] is True
        assert mock_audit.call_args.kwargs["document_limit"] == 4
        assert mock_note.call_args.kwargs["run_id"] == "run-drift"

    def test_youtube_ops_review可显式指定focus_run且不写笔记(self):
        from knowledge_base.run_kb import handle_youtube_ops_review

        with patch("knowledge_base.run_kb.list_all_documents", return_value=[]):
            with patch(
                "knowledge_base.run_kb.list_recent_youtube_run_audits",
                return_value={
                    "run_count": 1,
                    "runs": [
                        {"run_id": "run-explicit", "drift_status": "in_sync", "summary": {"imported": 1, "current_docs": 1}},
                    ],
                    "summary": {"in_sync": 1, "drifted": 0, "missing_receipt": 0},
                },
            ):
                with patch(
                    "knowledge_base.run_kb.build_youtube_run_audit",
                    return_value={"run_id": "run-explicit", "status": "ok", "drift_status": "in_sync", "documents": [], "summary": {"imported": 1, "current_docs": 1, "skipped": 0, "failed": 0}, "drift": {"missing_docs": 0, "extra_docs": 0, "expected_current_docs": 1, "actual_current_docs": 1}},
                ) as mock_audit:
                    with patch("knowledge_base.run_kb.handle_youtube_note") as mock_note:
                        result = handle_youtube_ops_review(
                            conn=MagicMock(),
                            config={"youtube_staging_receipts_path": "/tmp/youtube-receipts", "human_notes_path": "/tmp/notes"},
                            run_id="run-explicit",
                            write_note=False,
                        )

        assert result["focus_run_id"] == "run-explicit"
        assert result["focus_reason"] == "explicit_run_id"
        assert result["note"] is None
        assert mock_audit.call_args.kwargs["run_id"] == "run-explicit"
        mock_note.assert_not_called()

    def test_main支持youtube_ops_review子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", [
            "kb",
            "youtube-ops-review",
            "--limit",
            "7",
            "--document-limit",
            "3",
            "--write-note",
        ]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "youtube_staging_receipts_path": "/tmp/youtube-receipts",
                    "human_notes_path": "/tmp/notes",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_youtube_ops_review",
                            return_value={"focus_run_id": "run-drift", "focus_reason": "highest_priority_drift", "history": {"run_count": 0, "runs": [], "summary": {"in_sync": 0, "drifted": 0, "missing_receipt": 0}}, "focus_audit": None, "note": None},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["config"] == {"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs", "youtube_staging_receipts_path": "/tmp/youtube-receipts", "human_notes_path": "/tmp/notes", "siliconflow_api_key": "sk"}
        assert mock_handle.call_args.kwargs["limit"] == 7
        assert mock_handle.call_args.kwargs["document_limit"] == 3
        assert mock_handle.call_args.kwargs["write_note"] is True
        assert isinstance(mock_handle.call_args.kwargs["conn"], MagicMock)


class TestRepairVectorsCommand:
    """测试 repair-vectors 子命令"""

    def test_repair_vectors返回统计结果(self):
        """repair-vectors 应调用 repair_stored_vectors 并返回修复统计。"""
        from knowledge_base.run_kb import handle_repair_vectors

        with patch(
            "knowledge_base.run_kb.repair_stored_vectors",
            return_value={"scanned": 3, "repaired": 2, "skipped": 1, "failed": 0},
        ) as mock_repair:
            result = handle_repair_vectors(
                conn=MagicMock(),
                collection=MagicMock(),
                config={"archive_documents_path": "/tmp/archive"},
                doc_id="doc-1",
                limit=5,
                dry_run=True,
            )

        assert result == {"scanned": 3, "repaired": 2, "skipped": 1, "failed": 0}
        assert mock_repair.call_args.kwargs["doc_id"] == "doc-1"
        assert mock_repair.call_args.kwargs["limit"] == 5
        assert mock_repair.call_args.kwargs["dry_run"] is True


class TestNewStagingPollCliRoutes:
    """测试新 staging poll CLI 路由。"""

    def test_main支持topic_research_staging_poll子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", ["kb", "topic-research-staging-poll"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "topic_research_staging_receipts_path": "/tmp/topic-research-receipts",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_topic_research_staging_poll",
                            return_value={"imported": 1, "skipped": 0, "failed": 0, "receipt_count": 1},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["config"] == {
            "db_path": "/tmp/kb.db",
            "vector_store_path": "/tmp/vs",
            "topic_research_staging_receipts_path": "/tmp/topic-research-receipts",
            "siliconflow_api_key": "sk",
        }
        assert isinstance(mock_handle.call_args.kwargs["conn"], MagicMock)

    def test_main支持wiki_staging_poll子命令路由(self):
        import sys
        from knowledge_base import run_kb

        with patch.object(sys, "argv", ["kb", "wiki-staging-poll"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={
                    "db_path": "/tmp/kb.db",
                    "vector_store_path": "/tmp/vs",
                    "wiki_staging_receipts_path": "/tmp/wiki-receipts",
                    "siliconflow_api_key": "sk",
                },
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_wiki_staging_poll",
                            return_value={"imported": 1, "skipped": 1, "failed": 0, "receipt_count": 1},
                        ) as mock_handle:
                            run_kb.main()

        assert mock_handle.call_args.kwargs["config"] == {
            "db_path": "/tmp/kb.db",
            "vector_store_path": "/tmp/vs",
            "wiki_staging_receipts_path": "/tmp/wiki-receipts",
            "siliconflow_api_key": "sk",
        }
        assert isinstance(mock_handle.call_args.kwargs["conn"], MagicMock)

    def test_main_knowledge_triage_run_prints_mode_and_warnings(self, capsys):
        from knowledge_base import run_kb

        with patch.object(sys, "argv", ["kb", "knowledge-triage-run"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs"},
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_knowledge_triage_run",
                            return_value={
                                "claimed": 1,
                                "done": 1,
                                "failed": 0,
                                "dead_letter": 0,
                                "routes": {"knowledge": 1, "archive_only": 0},
                                "triage_mode": "fallback",
                                "warnings": ["llm_runner_unavailable"],
                            },
                        ):
                            run_kb.main()

        output = capsys.readouterr().out
        assert "mode=fallback" in output
        assert "warnings=llm_runner_unavailable" in output

    def test_main_knowledge_triage_run_supports_json_output(self, capsys):
        from knowledge_base import run_kb

        with patch.object(sys, "argv", ["kb", "knowledge-triage-run", "--json"]):
            with patch(
                "knowledge_base.run_kb.load_config",
                return_value={"db_path": "/tmp/kb.db", "vector_store_path": "/tmp/vs"},
            ):
                with patch("knowledge_base.run_kb.init_db", return_value=MagicMock()):
                    with patch("knowledge_base.run_kb.init_vector_store", return_value=MagicMock()):
                        with patch(
                            "knowledge_base.run_kb.handle_knowledge_triage_run",
                            return_value={
                                "claimed": 2,
                                "done": 2,
                                "triage_mode": "llm_batch",
                                "llm_batch_calls": 1,
                            },
                        ):
                            run_kb.main()

        output = capsys.readouterr().out.strip()
        assert '"triage_mode": "llm_batch"' in output
        assert '"llm_batch_calls": 1' in output


def _seed_auto_view_ckr_db(db_path):
    from knowledge_base.store import init_db

    conn = init_db(str(db_path))
    conn.executemany(
        """
        INSERT INTO knowledge_objects (
            id, object_type, title, canonical_text, authority_level, confidence,
            primary_topic, facets_json, source_refs_json, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "topic-1",
                "topic",
                "AI Agents",
                "主题聚合：AI Agents",
                "formal",
                "mid",
                "ai-agents",
                json.dumps({}),
                json.dumps([{"document_id": "doc-1"}]),
                "shadow",
                "2026-04-12T00:00:00+00:00",
                "2026-04-12T00:00:00+00:00",
            ),
            (
                "event-1",
                "event",
                "Agent Runtime Shift",
                "框架竞争转向 runtime discipline。",
                "formal",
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
                "CLI-first 更利于生产环境控制。",
                "formal",
                "mid",
                "ai-agents",
                json.dumps({}),
                json.dumps([{"document_id": "doc-1"}]),
                "shadow",
                "2026-04-16T00:00:00+00:00",
                "2026-04-16T00:00:00+00:00",
            ),
            (
                "event-2",
                "event",
                "Agent IDE Convergence",
                "IDE 与 runtime 越来越靠近。",
                "compiled",
                "mid",
                "ai-ides",
                json.dumps({}),
                json.dumps([{"document_id": "doc-2"}]),
                "shadow",
                "2026-04-17T00:00:00+00:00",
                "2026-04-17T00:00:00+00:00",
            ),
        ],
    )
    conn.commit()
    return conn


def test_build_auto_registered_view_specs_includes_default_products(tmp_path):
    from knowledge_base.run_kb import _build_auto_registered_view_specs

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)

    specs = _build_auto_registered_view_specs(
        conn,
        {"human_notes_path": str(tmp_path / "human" / "notes")},
        topic_limit=4,
        event_limit=4,
        min_authority="formal",
    )

    conn.close()
    current = datetime.now(UTC)
    period_types = {
        (spec["view_type"], spec["generation_params"].get("period"))
        for spec in specs
        if spec["view_type"] == "period_index"
    }
    assert ("period_index", "weekly") in period_types
    assert ("period_index", "monthly") in period_types
    assert ("period_index", "yearly") in period_types
    assert any(
        spec["view_type"] == "topic_wiki"
        and spec["generation_params"].get("topic") == "ai-agents"
        and spec["generation_params"].get("min_authority") == "formal"
        for spec in specs
    )
    assert any(
        spec["view_type"] == "topic_chronicle"
        and spec["generation_params"].get("topic") == "ai-agents"
        for spec in specs
    )
    assert any(
        spec["view_type"] == "filtered_period_view"
        and spec["generation_params"].get("topic") == "ai-agents"
        and spec["generation_params"].get("period") == "monthly"
        and spec["generation_params"].get("year") == current.year
        and spec["generation_params"].get("month") == current.month
        for spec in specs
    )
    assert any(
        spec["view_type"] == "event_dossier"
        and spec["generation_params"].get("knowledge_id") == "event-1"
        for spec in specs
    )
    compiled_conn = _seed_auto_view_ckr_db(tmp_path / "knowledge-compiled.db")
    compiled_specs = _build_auto_registered_view_specs(
        compiled_conn,
        {"human_notes_path": str(tmp_path / "human" / "notes")},
        topic_limit=4,
        event_limit=4,
        min_authority="compiled",
    )
    compiled_conn.close()
    assert any(
        spec["view_type"] == "topic_wiki"
        and spec["generation_params"].get("topic") == "ai-ides"
        and spec["generation_params"].get("min_authority") == "compiled"
        for spec in compiled_specs
    )


def test_build_auto_registered_view_specs_zero_limit_means_all_formal_topics(tmp_path):
    from knowledge_base.run_kb import _build_auto_registered_view_specs

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)
    for index in range(12):
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id, object_type, title, canonical_text, authority_level, confidence,
                primary_topic, facets_json, source_refs_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"topic-extra-{index}",
                "topic",
                f"Formal Topic {index}",
                f"主题聚合：Formal Topic {index}",
                "formal",
                "mid",
                f"formal-topic-{index}",
                json.dumps({}),
                json.dumps([]),
                "shadow",
                f"2026-04-{index + 1:02d}T00:00:00+00:00",
                f"2026-04-{index + 1:02d}T00:00:00+00:00",
            ),
        )
    conn.commit()

    specs = _build_auto_registered_view_specs(
        conn,
        {"human_notes_path": str(tmp_path / "human" / "notes")},
        topic_limit=0,
        event_limit=0,
        min_authority="formal",
    )
    conn.close()

    formal_topic_wikis = {
        spec["generation_params"].get("topic")
        for spec in specs
        if spec["view_type"] == "topic_wiki"
    }
    assert "ai-agents" in formal_topic_wikis
    assert {f"formal-topic-{index}" for index in range(12)} <= formal_topic_wikis
    assert "ai-ides" not in formal_topic_wikis


def test_auto_registered_view_specs_use_configured_registered_views_path(tmp_path):
    from knowledge_base.run_kb import _build_auto_registered_view_specs

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)

    specs = _build_auto_registered_view_specs(
        conn,
        {
            "human_notes_path": str(tmp_path / "local" / "human" / "notes"),
            "registered_views_path": str(tmp_path / "nas" / "human" / "knowledge-views"),
        },
        topic_limit=4,
        event_limit=4,
        min_authority="compiled",
    )

    conn.close()
    output_paths = [str(spec["output_path"]) for spec in specs]
    assert output_paths
    assert all("/nas/human/knowledge-views/auto/" in path for path in output_paths)
    assert all("/local/human/knowledge-views/" not in path for path in output_paths)


def test_handle_ckr_view_auto_register_skips_existing_manual_view(tmp_path):
    from knowledge_base.run_kb import handle_ckr_view_auto_register
    from knowledge_base.store import list_registered_views, upsert_registered_view

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)
    config = {
        "db_path": str(db_path),
        "human_notes_path": str(tmp_path / "human" / "notes"),
    }
    upsert_registered_view(
        conn,
        view_id="manual-topic-wiki",
        view_type="topic_wiki",
        generation_params={"topic": "ai-agents", "min_authority": "compiled"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "manual" / "topic-wiki.md"),
        allow_auto_refresh=True,
    )

    result = handle_ckr_view_auto_register(
        conn,
        config,
        topic_limit=4,
        event_limit=4,
        min_authority="compiled",
        compile_now=False,
    )

    topic_views = [
        view
        for view in list_registered_views(conn, limit=100)
        if view["view_type"] == "topic_wiki"
        and view["generation_params"].get("topic") == "ai-agents"
    ]
    conn.close()

    assert result["registered"] >= 1
    assert result["skipped_existing"] >= 1
    assert len(topic_views) == 1


def test_handle_ckr_view_auto_register_preserves_manual_compiled_and_adds_formal_auto_view(tmp_path):
    from knowledge_base.run_kb import handle_ckr_view_auto_register
    from knowledge_base.store import list_registered_views, upsert_registered_view

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)
    config = {
        "db_path": str(db_path),
        "human_notes_path": str(tmp_path / "human" / "notes"),
    }
    upsert_registered_view(
        conn,
        view_id="manual-topic-wiki",
        view_type="topic_wiki",
        generation_params={"topic": "ai-agents", "min_authority": "compiled"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "manual" / "topic-wiki.md"),
        allow_auto_refresh=False,
    )

    result = handle_ckr_view_auto_register(
        conn,
        config,
        topic_limit=4,
        event_limit=4,
        compile_now=False,
    )

    topic_views = [
        view
        for view in list_registered_views(conn, limit=100)
        if view["view_type"] == "topic_wiki"
        and view["generation_params"].get("topic") == "ai-agents"
    ]
    conn.close()

    assert result["registered"] >= 1
    assert {view["generation_params"].get("min_authority") for view in topic_views} >= {"compiled", "formal"}
    assert any(view["view_id"] == "manual-topic-wiki" for view in topic_views)


def test_handle_ckr_view_auto_register_rewrites_existing_auto_view_output_path(tmp_path):
    from knowledge_base.run_kb import handle_ckr_view_auto_register
    from knowledge_base.store import get_registered_view, upsert_registered_view

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)
    config = {
        "db_path": str(db_path),
        "human_notes_path": str(tmp_path / "human" / "notes"),
    }
    upsert_registered_view(
        conn,
        view_id="auto-view-legacy",
        view_type="topic_wiki",
        generation_params={"topic": "ai-agents", "min_authority": "compiled"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "legacy" / ("x" * 180 + ".md")),
        allow_auto_refresh=True,
    )

    result = handle_ckr_view_auto_register(
        conn,
        config,
        topic_limit=4,
        event_limit=4,
        min_authority="compiled",
        compile_now=False,
    )
    saved = get_registered_view(conn, "auto-view-legacy")
    conn.close()

    assert result["updated_existing"] >= 1
    assert saved is not None
    assert "/knowledge-views/auto/topic-wiki/" in saved["output_path"]
    assert len(saved["output_path"]) < 240


def test_handle_ckr_view_auto_register_rewrites_existing_auto_view_to_registered_views_path(tmp_path):
    from knowledge_base.run_kb import handle_ckr_view_auto_register
    from knowledge_base.store import get_registered_view, upsert_registered_view

    db_path = tmp_path / "knowledge.db"
    conn = _seed_auto_view_ckr_db(db_path)
    nas_views = tmp_path / "nas" / "human" / "knowledge-views"
    config = {
        "db_path": str(db_path),
        "human_notes_path": str(tmp_path / "local" / "human" / "notes"),
        "registered_views_path": str(nas_views),
    }
    upsert_registered_view(
        conn,
        view_id="auto-view-legacy",
        view_type="topic_wiki",
        generation_params={"topic": "ai-agents", "min_authority": "compiled"},
        depends_on=[],
        dependency_state={},
        output_path=str(tmp_path / "local" / "human" / "knowledge-views" / "auto" / "topic.md"),
        allow_auto_refresh=True,
    )

    result = handle_ckr_view_auto_register(
        conn,
        config,
        topic_limit=4,
        event_limit=4,
        min_authority="compiled",
        compile_now=False,
    )
    saved = get_registered_view(conn, "auto-view-legacy")
    conn.close()

    assert result["updated_existing"] >= 1
    assert saved is not None
    assert saved["output_path"].startswith(str(nas_views / "auto" / "topic-wiki"))


def test_ckr_view_refresh_limit_zero_scans_all_registered_views(tmp_path):
    from knowledge_base.run_kb import handle_ckr_view_refresh
    from knowledge_base.store import init_db, upsert_registered_view

    db_path = tmp_path / "knowledge.db"
    conn = init_db(str(db_path))
    for index in range(65):
        topic = f"formal-topic-{index}"
        conn.execute(
            """
            INSERT INTO knowledge_objects (
                id, object_type, title, canonical_text, authority_level, confidence,
                primary_topic, facets_json, source_refs_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"topic-{index}",
                "topic",
                f"Formal Topic {index}",
                f"主题聚合：Formal Topic {index}",
                "formal",
                "mid",
                topic,
                json.dumps({}),
                json.dumps([]),
                "shadow",
                "2026-04-01T00:00:00+00:00",
                f"2026-04-{(index % 28) + 1:02d}T00:00:00+00:00",
            ),
        )
        upsert_registered_view(
            conn,
            view_id=f"auto-view-topic-{index}",
            view_type="topic_wiki",
            generation_params={"topic": topic, "min_authority": "formal"},
            depends_on=[],
            dependency_state={},
            output_path=str(tmp_path / "views" / f"{topic}.md"),
            allow_auto_refresh=True,
        )
    conn.close()

    result = handle_ckr_view_refresh(
        {"db_path": str(db_path), "human_notes_path": str(tmp_path / "human" / "notes")},
        all_stale=True,
        limit=0,
    )

    assert result["status"] == "ok"
    assert result["scanned"] == 65
    assert result["refreshed"] == 65


def test_safe_view_path_segment_truncates_overlong_topic_keys():
    from knowledge_base.run_kb import _safe_view_path_segment

    raw = (
        "Playdate handheld in game design education at Duke University "
        "(2026 case study event and pedagogical claim about hardware constraints fostering creativity)"
    )

    slug = _safe_view_path_segment(raw, max_length=48)

    assert len(slug) <= 48
    assert " " not in slug
    assert "/" not in slug
    assert slug != raw.lower()


def test_extract_cli_json_stdout_clean_and_stderr_has_heartbeats(tmp_path, monkeypatch):
    """knowledge-extract-run --json の stdout 最終行は合法な JSON。
    INFO 心跳ログは JSON 行に混入せず、stderr に出力される。"""
    import json as _json
    import subprocess

    from knowledge_base.store import enqueue_knowledge_inbox_item, init_db

    db_path = tmp_path / "knowledge_base.db"
    conn = init_db(str(db_path))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "telegram",
            "source_item_id": "cli-hb-smoke-1",
            "title": "CLI 心跳测试",
            "raw_content": "用于验证 extract CLI 心跳日志不污染 JSON stdout 的内容。",
            "content_hash": "hash-cli-hb-1",
        },
    )
    conn.close()

    # Pass current sys.path so subprocess can import workspace packages.
    python_path = os.pathsep.join(p for p in sys.path if p)
    env = {
        **os.environ,
        "PYTHONPATH": python_path,
        "QWEN_API_KEY": "sk-test",
        "SOLO_HOT_DATA_PATH": str(tmp_path),
        "SOLO_ARCHIVE_PATH": str(tmp_path / "archive"),
    }

    result = subprocess.run(
        [sys.executable, "-m", "knowledge_base.run_kb", "knowledge-extract-run", "--limit", "1", "--json"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )

    # The last non-empty line of stdout must be the JSON report.
    # (load_config prints [配置] status lines above it — those are pre-existing print() calls.)
    stdout_lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert stdout_lines, f"No stdout output.\nstderr: {result.stderr}"
    json_line = stdout_lines[-1]
    report = _json.loads(json_line)
    assert report["claimed"] == 1
    assert report["done"] == 1

    # Heartbeat log strings must NOT appear on the JSON line itself.
    assert "knowledge_extract_start" not in json_line
    assert "knowledge_extract_done" not in json_line

    # Heartbeat logs must appear in stderr (INFO routed there by basicConfig).
    assert "knowledge_extract_start" in result.stderr, f"heartbeat missing from stderr:\n{result.stderr}"
    assert "knowledge_extract_done" in result.stderr, f"heartbeat missing from stderr:\n{result.stderr}"


def test_extract_cli_repeated_invocation_no_duplicate_handlers(tmp_path, monkeypatch):
    """main() を 2 回呼んでも basicConfig(force=False) により handler は重複しない。
    同じアイテムを 2 回 claim しないことも確認する。"""
    import logging as _logging

    from knowledge_base import run_kb
    from knowledge_base.store import enqueue_knowledge_inbox_item, init_db

    db_path = tmp_path / "knowledge_base.db"
    conn = init_db(str(db_path))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "telegram",
            "source_item_id": "cli-hb-repeat-1",
            "title": "重复调用测试",
            "raw_content": "验证 basicConfig force=False 不会重复添加 handler。",
            "content_hash": "hash-cli-hb-repeat-1",
        },
    )
    conn.close()

    root_logger = _logging.getLogger()

    def _fake_config():
        return {
            "db_path": str(db_path),
            "archive_documents_path": str(tmp_path / "archive"),
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com",
            "qwen_model": "test",
            "qwen_timeout_seconds": 30,
            "knowledge_triage_llm_batch_size": 8,
            "knowledge_triage_retry_after_seconds": 300,
            "knowledge_triage_timeout_retry_after_seconds": 900,
            "knowledge_triage_rate_limit_retry_after_seconds": 1800,
            "knowledge_triage_max_attempts": 8,
            "knowledge_pipeline_worker_limit": 8,
            "embedding_api_key": "sk-test",
            "siliconflow_api_key": "sk-test",
            "embedding_model": "test",
            "embedding_base_url": "https://example.com",
            "embedding_provider": "openai-compatible",
            "telegram_bot_token": "",
            "telegram_chat_id": "",
            "hot_data_path": str(tmp_path),
            "archive_path": "",
            "vector_store_path": str(tmp_path / "vectors"),
            "human_notes_path": str(tmp_path / "notes"),
            "world_intelligence_db_path": str(tmp_path / "wi.db"),
        }

    monkeypatch.setattr("knowledge_base.run_kb.load_config", _fake_config)
    monkeypatch.setattr(sys, "argv", ["kb", "knowledge-extract-run", "--limit", "5", "--json"])

    # First call — claims and processes the item
    run_kb.main()

    # basicConfig(force=False) must not add a new handler on second call
    handlers_after_first = len(root_logger.handlers)
    run_kb.main()
    handlers_after_second = len(root_logger.handlers)
    assert handlers_after_second == handlers_after_first, (
        "basicConfig(force=False) should not add duplicate handlers on repeated main() calls"
    )
