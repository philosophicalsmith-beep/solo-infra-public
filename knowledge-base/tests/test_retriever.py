"""语义搜索模块测试"""

import pytest
from unittest.mock import patch, MagicMock


class TestSearch:
    """测试语义搜索"""

    def test_搜索返回相关段落(self):
        """搜索时应返回包含文本、标题、文档ID、分数的结果列表"""
        from knowledge_base.retriever import search

        # mock ChromaDB 查询结果
        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["doc1_chunk_0", "doc2_chunk_1"]],
            "documents": [["Python 异步编程的核心概念", "asyncio 事件循环详解"]],
            "metadatas": [[
                {"document_id": "doc1", "title": "Python 高级编程", "chunk_index": 0},
                {"document_id": "doc2", "title": "异步编程指南", "chunk_index": 1},
            ]],
            "distances": [[0.2, 0.5]],
        }

        mock_query_embedding = [0.1, 0.2, 0.3]

        with patch("knowledge_base.retriever.embed_query", return_value=mock_query_embedding):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "doc1": {"id": "doc1", "source_type": "url", "metadata": {}},
                    "doc2": {"id": "doc2", "source_type": "url", "metadata": {}},
                },
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    results = search(
                        query="Python 异步编程",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        top_k=5,
                        include_raw=True,
                    )

        assert len(results) == 2
        assert results[0]["text"] == "Python 异步编程的核心概念"
        assert results[0]["title"] == "Python 高级编程"
        assert results[0]["document_id"] == "doc1"
        assert "score" in results[0]

    def test_知识库为空时返回空列表(self):
        """知识库没有数据时，搜索应返回空列表"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [[]],
            "documents": [[]],
            "metadatas": [[]],
            "distances": [[]],
        }

        mock_query_embedding = [0.1, 0.2, 0.3]

        with patch("knowledge_base.retriever.embed_query", return_value=mock_query_embedding):
            results = search(
                query="任意查询",
                conn=MagicMock(),
                collection=mock_collection,
                api_key="sk-test",
            )

        assert results == []

    def test_搜索结果按相关度排序(self):
        """结果应按相关度从高到低排序（距离越小越相关）"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1", "c2", "c3"]],
            "documents": [["文档A", "文档B", "文档C"]],
            "metadatas": [[
                {"document_id": "d1", "title": "A", "chunk_index": 0},
                {"document_id": "d2", "title": "B", "chunk_index": 0},
                {"document_id": "d3", "title": "C", "chunk_index": 0},
            ]],
            "distances": [[0.1, 0.3, 0.5]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {"id": "d1", "source_type": "url", "metadata": {}},
                    "d2": {"id": "d2", "source_type": "url", "metadata": {}},
                    "d3": {"id": "d3", "source_type": "url", "metadata": {}},
                },
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    results = search("查询", conn=MagicMock(), collection=mock_collection, api_key="sk-test", include_raw=True)

        # 分数应从高到低（距离越小分数越高）
        assert results[0]["score"] >= results[1]["score"]
        assert results[1]["score"] >= results[2]["score"]

    def test_搜索支持briefing过滤(self):
        """search 应支持按 metadata 过滤晨报沉淀文档。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1", "c2"]],
            "documents": [["晨报段落", "普通段落"]],
            "metadatas": [[
                {"document_id": "d1", "title": "晨报归档", "chunk_index": 0},
                {"document_id": "d2", "title": "普通文档", "chunk_index": 0},
            ]],
            "distances": [[0.1, 0.2]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {"id": "d1", "source_type": "url", "metadata": {"source_skill": "daily-briefing"}},
                    "d2": {"id": "d2", "source_type": "url", "metadata": {"source_skill": "telegram-import"}},
                },
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        filters={"source_skill": "daily-briefing"},
                        include_raw=True,
                    )

        assert len(results) == 1
        assert results[0]["document_id"] == "d1"

    def test_过滤场景会扩大召回窗口(self):
        """带过滤条件时应自动扩大 n_results，避免先 top_k 后过滤导致召回不足。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1"]],
            "documents": [["命中文档"]],
            "metadatas": [[
                {"document_id": "d1", "title": "晨报归档", "chunk_index": 0},
            ]],
            "distances": [[0.1]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {"id": "d1", "source_type": "url", "metadata": {"source_skill": "daily-briefing"}},
                },
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        top_k=5,
                        filters={"source_skill": "daily-briefing"},
                        include_raw=True,
                    )

        assert len(results) == 1
        assert mock_collection.query.call_args.kwargs["n_results"] == 25

    def test_过滤后不足时会继续补拉候选(self):
        """过滤后结果不足 top_k 时，应继续扩大窗口而不是直接返回空。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        first_ids = [f"c{i}" for i in range(20)]
        first_docs = [f"无关{i}" for i in range(20)]
        first_metadatas = [
            {"document_id": f"d{i}", "title": f"普通文档{i}", "chunk_index": 0}
            for i in range(20)
        ]
        second_ids = first_ids + ["c20"]
        second_docs = first_docs + ["命中段落"]
        second_metadatas = first_metadatas + [
            {"document_id": "d20", "title": "晨报归档", "chunk_index": 0}
        ]
        mock_collection.query.side_effect = [
            {
                "ids": [first_ids],
                "documents": [first_docs],
                "metadatas": [first_metadatas],
                "distances": [[0.1 + i * 0.01 for i in range(20)]],
            },
            {
                "ids": [second_ids],
                "documents": [second_docs],
                "metadatas": [second_metadatas],
                "distances": [[0.1 + i * 0.01 for i in range(21)]],
            },
        ]

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                side_effect=[
                    {
                        f"d{i}": {"id": f"d{i}", "source_type": "url", "metadata": {"source_skill": "telegram-import"}}
                        for i in range(20)
                    },
                    {
                        **{
                            f"d{i}": {"id": f"d{i}", "source_type": "url", "metadata": {"source_skill": "telegram-import"}}
                            for i in range(20)
                        },
                        "d20": {"id": "d20", "source_type": "url", "metadata": {"source_skill": "daily-briefing"}},
                    },
                ],
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    side_effect=[{}, {}],
                ):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        top_k=1,
                        filters={"source_skill": "daily-briefing"},
                        include_raw=True,
                    )

        assert len(results) == 1
        assert results[0]["document_id"] == "d20"
        assert mock_collection.query.call_count == 2

    def test_搜索支持authority_level过滤(self):
        """search 应支持按 authority_level 过滤统一检索面结果。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1", "c2"]],
            "documents": [["wiki 段落", "raw 段落"]],
            "metadatas": [[
                {"document_id": "d1", "title": "Wiki 文档", "chunk_index": 0},
                {"document_id": "d2", "title": "原始文档", "chunk_index": 0},
            ]],
            "distances": [[0.1, 0.2]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {"id": "d1", "source_type": "wiki_compiled", "metadata": {"promotion_status": "unreviewed"}},
                    "d2": {"id": "d2", "source_type": "daily_briefing_archive", "metadata": {}},
                },
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    return_value={
                        "d1": {
                            "id": "ko-d1",
                            "title": "Wiki 文档",
                            "object_type": "claim",
                            "authority_level": "compiled",
                            "source_refs": [{"document_id": "d1"}],
                            "primary_topic": "wiki",
                        }
                    },
                ):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        filters={"authority_level": "compiled"},
                    )

        assert len(results) == 1
        assert results[0]["document_id"] == ""
        assert results[0]["source_type"] == "canonical_knowledge"
        assert results[0]["authority_level"] == "compiled"

    def test_无过滤搜索也会补齐统一检索面metadata(self):
        """无 filters 的默认路径也应返回统一 metadata 语义。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1"]],
            "documents": [["wiki 段落"]],
            "metadatas": [[
                {"document_id": "d1", "title": "Wiki 文档", "chunk_index": 0},
            ]],
            "distances": [[0.1]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {
                        "id": "d1",
                        "source_type": "wiki_compiled",
                        "metadata": {"promotion_status": "unreviewed"},
                    },
                },
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    return_value={
                        "d1": {
                            "id": "ko-wiki-1",
                            "title": "Wiki 文档",
                            "object_type": "topic",
                            "authority_level": "compiled",
                            "source_refs": [{"document_id": "d1"}],
                            "primary_topic": "wiki",
                        }
                    },
                ):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                    )

        assert len(results) == 1
        assert results[0]["title"] == "Wiki 文档"
        assert results[0]["document_id"] == ""
        assert results[0]["source_type"] == "canonical_knowledge"
        assert results[0]["authority_level"] == "compiled"
        assert results[0]["object_type"] == "topic"
        assert results[0]["source_refs"] == [{"document_id": "d1"}]
        assert results[0]["metadata"]["knowledge_id"] == "ko-wiki-1"
        assert results[0]["metadata"]["source_document_id"] == "d1"
        assert results[0]["metadata"]["source_document_source_type"] == "wiki_compiled"

    def test_搜索结果返回ckr对象元数据(self):
        """检索结果应补齐 CKR object_type 与 source_refs。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1"]],
            "documents": [["正式知识段落"]],
            "metadatas": [[
                {"document_id": "d1", "title": "正式知识对象", "chunk_index": 0},
            ]],
            "distances": [[0.1]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {
                        "id": "d1",
                        "source_type": "daily_briefing_archive",
                        "metadata": {},
                    },
                },
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    return_value={
                        "d1": {
                            "id": "ko-1",
                            "object_type": "claim",
                            "authority_level": "compiled",
                            "source_refs": [{"document_id": "d1"}],
                            "primary_topic": "ai-agents",
                            "status": "shadow",
                        },
                    },
                ):
                    results = search(
                        "查询",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                    )

        assert results[0]["document_id"] == ""
        assert results[0]["object_type"] == "claim"
        assert results[0]["authority_level"] == "compiled"
        assert results[0]["source_refs"] == [{"document_id": "d1"}]
        assert results[0]["metadata"]["knowledge_id"] == "ko-1"

    def test_搜索可直接命中ckr对象(self):
        """即使没有向量命中，也应能直接返回 CKR object 检索结果。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [[]],
            "documents": [[]],
            "metadatas": [[]],
            "distances": [[]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.search_knowledge_objects",
                return_value=[
                    {
                        "text": "CLI-first agent 在可控性上更稳。",
                        "title": "CLI-first 更稳",
                        "document_id": "",
                        "score": 0.72,
                        "source_type": "canonical_knowledge",
                        "authority_level": "formal",
                        "object_type": "claim",
                        "source_refs": [{"document_id": "doc-1"}],
                        "metadata": {"knowledge_id": "ko-1", "primary_topic": "ai-agents"},
                    }
                ],
            ):
                results = search(
                    "CLI-first 更稳",
                    conn=MagicMock(),
                    collection=mock_collection,
                    api_key="sk-test",
                )

        assert len(results) == 1
        assert results[0]["object_type"] == "claim"
        assert results[0]["authority_level"] == "formal"
        assert results[0]["metadata"]["knowledge_id"] == "ko-1"

    def test_搜索可识别ckr向量块元数据(self):
        """CKR 向量块应保留 knowledge_id/object_type 语义，不再回落到 documents 表。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["knowledge::ko-1::0"]],
            "documents": [["正式知识对象的向量段落"]],
            "metadatas": [[
                {
                    "knowledge_id": "ko-1",
                    "title": "CLI-first 更稳",
                    "chunk_index": 0,
                    "object_type": "claim",
                    "authority_level": "formal",
                    "source_type": "canonical_knowledge",
                    "primary_topic": "ai-agents",
                    "source_refs": [{"document_id": "doc-1"}],
                },
            ]],
            "distances": [[0.1]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            results = search(
                "查询",
                conn=MagicMock(),
                collection=mock_collection,
                api_key="sk-test",
            )

        assert len(results) == 1
        assert results[0]["document_id"] == ""
        assert results[0]["object_type"] == "claim"
        assert results[0]["authority_level"] == "formal"
        assert results[0]["metadata"]["knowledge_id"] == "ko-1"

    def test_ckr命中会优先于raw文档命中(self):
        """当 CKR formal claim 与 raw document 同时命中时，CKR 结果应优先。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1"]],
            "documents": [["系统设计综述"]],
            "metadatas": [[
                {"document_id": "d1", "title": "系统设计综述", "chunk_index": 0},
            ]],
            "distances": [[0.05]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {
                        "id": "d1",
                        "source_type": "url",
                        "metadata": {},
                    },
                },
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    with patch(
                        "knowledge_base.retriever.search_knowledge_objects",
                        return_value=[
                            {
                                "text": "Hermes 前台权限应在注册期收窄。",
                                "title": "Hermes 前台权限",
                                "document_id": "",
                                "score": 0.62,
                                "source_type": "canonical_knowledge",
                                "authority_level": "formal",
                                "object_type": "claim",
                                "source_refs": [{"document_id": "doc-2"}],
                                "metadata": {"knowledge_id": "ko-2", "primary_topic": "hermes"},
                            }
                        ],
                    ):
                        results = search(
                            "Hermes 前台权限",
                            conn=MagicMock(),
                            collection=mock_collection,
                            api_key="sk-test",
                            include_raw=True,
                        )

        assert results[0]["object_type"] == "claim"
        assert results[0]["authority_level"] == "formal"
        assert results[1]["document_id"] == "d1"

    def test_youtube事件稿在搜索时优先于evergreen教程稿(self):
        """YouTube 定向搜索时，应优先返回带事件信号的 timely 稿件。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1", "c2"]],
            "documents": [["Claude Code 教程", "Anthropic 发布 Claude Code"]],
            "metadatas": [[
                {"document_id": "d1", "title": "Claude Code 教程", "chunk_index": 0},
                {"document_id": "d2", "title": "Anthropic 发布 Claude Code", "chunk_index": 0},
            ]],
            "distances": [[0.1, 0.18]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {
                        "id": "d1",
                        "source_type": "youtube_video_brief",
                        "metadata": {
                            "source_skill": "youtube-knowledge-intake",
                            "time_sensitivity": "evergreen",
                            "channel_name": "JasonEfficiencyLab",
                        },
                    },
                    "d2": {
                        "id": "d2",
                        "source_type": "youtube_video_brief",
                        "metadata": {
                            "source_skill": "youtube-knowledge-intake",
                            "time_sensitivity": "timely",
                            "event_signal_summary": "Anthropic 发布 Claude Code。",
                            "event_entities": ["Anthropic", "Claude Code"],
                            "channel_name": "Anthropic",
                        },
                    },
                },
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    return_value={
                        "d1": {
                            "id": "ko-yt-1",
                            "title": "Claude Code 教程",
                            "object_type": "procedure",
                            "authority_level": "compiled",
                            "source_refs": [{"document_id": "d1"}],
                            "primary_topic": "claude-code",
                        },
                        "d2": {
                            "id": "ko-yt-2",
                            "title": "Anthropic 发布 Claude Code",
                            "object_type": "event",
                            "authority_level": "compiled",
                            "source_refs": [{"document_id": "d2"}],
                            "primary_topic": "claude-code",
                        },
                    },
                ):
                    results = search(
                        "Claude Code 发布",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        top_k=2,
                        filters={
                            "source_type": "youtube_video_brief",
                            "source_skill": "youtube-knowledge-intake",
                        },
                    )

        assert [item["title"] for item in results] == ["Anthropic 发布 Claude Code", "Claude Code 教程"]

    def test_搜索会按authority与词面命中做轻量重排(self):
        """同等向量召回下，promoted 且标题更贴近查询的结果应更稳定前移。"""
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1", "c2"]],
            "documents": [["系统设计综述", "Hermes 前台权限收口说明"]],
            "metadatas": [[
                {"document_id": "d1", "title": "系统设计综述", "chunk_index": 0},
                {"document_id": "d2", "title": "Hermes 前台权限", "chunk_index": 0},
            ]],
            "distances": [[0.06, 0.08]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={
                    "d1": {
                        "id": "d1",
                        "source_type": "url",
                        "metadata": {},
                    },
                    "d2": {
                        "id": "d2",
                        "source_type": "wiki_compiled",
                        "metadata": {"promotion_status": "promoted"},
                    },
                },
            ):
                with patch(
                    "knowledge_base.retriever.get_knowledge_objects_by_document_ids",
                    return_value={
                        "d2": {
                            "id": "ko-hermes-1",
                            "title": "Hermes 前台权限",
                            "object_type": "claim",
                            "authority_level": "promoted",
                            "source_refs": [{"document_id": "d2"}],
                            "primary_topic": "hermes",
                        }
                    },
                ):
                    results = search(
                        "Hermes 前台权限",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                        include_raw=True,
                    )

        assert [item["title"] for item in results] == ["Hermes 前台权限", "系统设计综述"]

    def test_默认搜索不会返回未晋升raw材料(self):
        from knowledge_base.retriever import search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {
            "ids": [["c1"]],
            "documents": [["一段原始摘录"]],
            "metadatas": [[
                {"document_id": "d1", "title": "原始文档", "chunk_index": 0},
            ]],
            "distances": [[0.1]],
        }

        with patch("knowledge_base.retriever.embed_query", return_value=[0.1]):
            with patch(
                "knowledge_base.retriever.get_documents_by_ids",
                return_value={"d1": {"id": "d1", "source_type": "url", "metadata": {}}},
            ):
                with patch("knowledge_base.retriever.get_knowledge_objects_by_document_ids", return_value={}):
                    results = search(
                        "原始材料",
                        conn=MagicMock(),
                        collection=mock_collection,
                        api_key="sk-test",
                    )

        assert results == []
