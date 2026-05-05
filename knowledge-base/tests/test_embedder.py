"""向量生成模块测试"""

import pytest
from unittest.mock import patch, MagicMock


class TestEmbedTexts:
    """测试批量向量生成"""

    def test_单条文本生成向量(self):
        """单条文本应返回一个向量"""
        from knowledge_base.embedder import embed_texts

        mock_response = MagicMock()
        mock_embedding = MagicMock()
        mock_embedding.embedding = [0.1, 0.2, 0.3]
        mock_response.data = [mock_embedding]

        with patch("knowledge_base.embedder._call_embedding_api", return_value=mock_response):
            result = embed_texts(["测试文本"], api_key="sk-test")

        assert len(result) == 1
        assert result[0] == [0.1, 0.2, 0.3]

    def test_批量文本生成向量(self):
        """多条文本应返回对应数量的向量"""
        from knowledge_base.embedder import embed_texts

        texts = ["文本一", "文本二", "文本三"]
        mock_response = MagicMock()
        mock_embeddings = []
        for i in range(3):
            emb = MagicMock()
            emb.embedding = [float(i)] * 3
            mock_embeddings.append(emb)
        mock_response.data = mock_embeddings

        with patch("knowledge_base.embedder._call_embedding_api", return_value=mock_response):
            result = embed_texts(texts, api_key="sk-test")

        assert len(result) == 3

    def test_api错误时抛出中文异常(self):
        """API 调用失败时，应抛出包含中文的异常"""
        from knowledge_base.embedder import embed_texts

        with patch(
            "knowledge_base.embedder._call_embedding_api",
            side_effect=Exception("Connection error"),
        ):
            with pytest.raises(RuntimeError, match="向量生成失败"):
                embed_texts(["测试"], api_key="sk-test")

    def test_空列表返回空列表(self):
        """空输入应返回空列表"""
        from knowledge_base.embedder import embed_texts

        result = embed_texts([], api_key="sk-test")
        assert result == []

    def test_本地openai兼容端点允许空key(self):
        """localhost 兼容端点应允许空 key，并回退到占位 key。"""
        from knowledge_base.embedder import _call_embedding_api

        mock_client = MagicMock()
        mock_client.embeddings.create.return_value = MagicMock(data=[])

        with patch("knowledge_base.embedder.OpenAI", return_value=mock_client) as mock_openai:
            _call_embedding_api(
                ["测试文本"],
                api_key="",
                model="local-embed",
                base_url="http://127.0.0.1:11434/v1",
            )

        assert mock_openai.call_args.kwargs["api_key"] == "local-openai-compatible"
        assert mock_openai.call_args.kwargs["base_url"] == "http://127.0.0.1:11434/v1"

    def test_runtime_config优先使用generic_embedding_key(self):
        """统一运行时配置应优先消费 embedding_api_key。"""
        from knowledge_base.embedder import resolve_embedding_runtime_settings

        result = resolve_embedding_runtime_settings(
            {
                "embedding_api_key": "sk-generic",
                "siliconflow_api_key": "sk-legacy",
                "embedding_model": "bge-m3",
                "embedding_base_url": "http://127.0.0.1:11434/v1",
                "embedding_provider": "local-openai-compatible",
            }
        )

        assert result == {
            "api_key": "sk-generic",
            "model": "bge-m3",
            "base_url": "http://127.0.0.1:11434/v1",
            "provider": "local-openai-compatible",
        }

    def test_provider_label按base_url推断(self):
        """provider label 应根据 base_url 生成更中性的语义。"""
        from knowledge_base.embedder import resolve_embedding_provider_label

        assert resolve_embedding_provider_label("https://api.siliconflow.cn/v1") == "siliconflow"
        assert resolve_embedding_provider_label("http://127.0.0.1:11434/v1") == "local-openai-compatible"
        assert resolve_embedding_provider_label("https://api.openai.com/v1") == "openai-compatible"


class TestEmbedQuery:
    """测试查询向量生成"""

    def test_查询文本生成向量(self):
        """查询文本应返回单个向量"""
        from knowledge_base.embedder import embed_query

        mock_response = MagicMock()
        mock_embedding = MagicMock()
        mock_embedding.embedding = [0.5, 0.6, 0.7]
        mock_response.data = [mock_embedding]

        with patch("knowledge_base.embedder._call_embedding_api", return_value=mock_response):
            result = embed_query("搜索关键词", api_key="sk-test")

        assert result == [0.5, 0.6, 0.7]
