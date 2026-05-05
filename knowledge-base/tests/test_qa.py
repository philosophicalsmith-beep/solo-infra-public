"""RAG 问答模块测试"""

import pytest
from unittest.mock import patch, MagicMock


class TestAsk:
    """测试 RAG 问答"""

    def test_问答返回含来源的回答(self):
        """问答时应返回大模型的回答，且包含来源标注"""
        from knowledge_base.qa import ask

        # mock 搜索结果
        mock_search_results = [
            {"text": "RAG 是检索增强生成的缩写", "title": "RAG 入门", "document_id": "d1", "score": 0.9},
            {"text": "RAG 通过检索外部知识来增强生成", "title": "AI 技术", "document_id": "d2", "score": 0.7},
        ]

        # mock LLM 回答
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "RAG（检索增强生成）是一种结合检索和生成的技术。\n\n来源：RAG 入门、AI 技术"

        mock_collection = MagicMock()

        with patch("knowledge_base.qa.search", return_value=mock_search_results):
            with patch("knowledge_base.qa.OpenAI") as mock_openai_cls:
                mock_client = MagicMock()
                mock_openai_cls.return_value = mock_client
                mock_client.chat.completions.create.return_value = mock_response

                answer = ask(
                    question="RAG 是什么？",
                    conn=MagicMock(),
                    collection=mock_collection,
                    config={
                        "qwen_api_key": "sk-test",
                        "qwen_base_url": "https://test.api",
                        "qwen_model": "qwen3.5-plus",
                        "siliconflow_api_key": "sk-embed",
                    },
                )

        assert "RAG" in answer
        assert len(answer) > 0

    def test_无相关资料时如实回答(self):
        """搜索无结果时，应返回提示信息而非调用 LLM"""
        from knowledge_base.qa import ask

        mock_collection = MagicMock()

        with patch("knowledge_base.qa.search", return_value=[]):
            answer = ask(
                question="量子纠缠是什么？",
                conn=MagicMock(),
                collection=mock_collection,
                config={
                    "qwen_api_key": "sk-test",
                    "qwen_base_url": "https://test.api",
                    "qwen_model": "qwen3.5-plus",
                    "siliconflow_api_key": "sk-embed",
                },
            )

        assert "未找到" in answer or "没有" in answer

    def test_llm调用失败时抛中文异常(self):
        """LLM API 调用失败时应抛出包含中文的异常"""
        from knowledge_base.qa import ask

        mock_search_results = [
            {"text": "一些内容", "title": "标题", "document_id": "d1", "score": 0.9},
        ]

        mock_collection = MagicMock()

        with patch("knowledge_base.qa.search", return_value=mock_search_results):
            with patch("knowledge_base.qa.OpenAI") as mock_openai_cls:
                mock_client = MagicMock()
                mock_openai_cls.return_value = mock_client
                mock_client.chat.completions.create.side_effect = Exception("API Error")

                with pytest.raises(RuntimeError, match="问答失败"):
                    ask(
                        question="测试问题",
                        conn=MagicMock(),
                        collection=mock_collection,
                        config={
                            "qwen_api_key": "sk-test",
                            "qwen_base_url": "https://test.api",
                            "qwen_model": "qwen3.5-plus",
                            "siliconflow_api_key": "sk-embed",
                        },
                    )

    def test_问答支持briefing过滤(self):
        """ask 应把过滤条件传递给检索层。"""
        from knowledge_base.qa import ask

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "这是基于晨报沉淀的回答。"

        with patch("knowledge_base.qa.search", return_value=[{
            "text": "晨报内容",
            "title": "晨报归档",
            "document_id": "d1",
            "score": 0.9,
        }]) as mock_search:
            with patch("knowledge_base.qa.OpenAI") as mock_openai_cls:
                mock_client = MagicMock()
                mock_openai_cls.return_value = mock_client
                mock_client.chat.completions.create.return_value = mock_response

                answer = ask(
                    question="昨天晨报里有哪些 AI 资讯？",
                    conn=MagicMock(),
                    collection=MagicMock(),
                    config={
                        "qwen_api_key": "sk-test",
                        "qwen_base_url": "https://test.api",
                        "qwen_model": "qwen3.5-plus",
                        "siliconflow_api_key": "sk-embed",
                    },
                    filters={"source_skill": "daily-briefing"},
                )

        assert "晨报沉淀" in answer
        assert mock_search.call_args.kwargs["filters"] == {"source_skill": "daily-briefing"}

    def test_问答按检索排序拼接上下文(self):
        """ask 应保持检索结果顺序，先把高优先级事件稿放进上下文。"""
        from knowledge_base.qa import ask

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "这是回答。"

        ranked_results = [
            {
                "text": "Anthropic 发布 Claude Code。",
                "title": "Anthropic 发布 Claude Code",
                "document_id": "d2",
                "score": 0.94,
            },
            {
                "text": "Claude Code 教程。",
                "title": "Claude Code 教程",
                "document_id": "d1",
                "score": 0.9,
            },
        ]

        with patch("knowledge_base.qa.search", return_value=ranked_results):
            with patch("knowledge_base.qa.OpenAI") as mock_openai_cls:
                mock_client = MagicMock()
                mock_openai_cls.return_value = mock_client
                mock_client.chat.completions.create.return_value = mock_response

                ask(
                    question="Claude Code 最近有什么发布？",
                    conn=MagicMock(),
                    collection=MagicMock(),
                    config={
                        "qwen_api_key": "sk-test",
                        "qwen_base_url": "https://test.api",
                        "qwen_model": "qwen3.5-plus",
                        "siliconflow_api_key": "sk-embed",
                    },
                    filters={"source_type": "youtube_video_brief"},
                )

        user_prompt = mock_client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        assert user_prompt.index("Anthropic 发布 Claude Code") < user_prompt.index("Claude Code 教程")
