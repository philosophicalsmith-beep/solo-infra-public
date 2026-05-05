"""内容提取模块测试"""

import pytest
import httpx
from unittest.mock import patch, MagicMock


class TestExtractFromUrl:
    """测试 URL 内容提取"""

    def test_成功提取网页正文(self):
        """给定有效 URL，应返回标题和正文"""
        from knowledge_base.extractor import extract_from_url

        # mock trafilatura 的提取结果
        mock_result = "这是一篇关于 Python 编程的文章内容。"
        mock_metadata = MagicMock()
        mock_metadata.title = "Python 编程入门"

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = "<html><body>mock html</body></html>"
            mock_traf.extract.return_value = mock_result
            mock_traf.extract_metadata.return_value = mock_metadata
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                result = extract_from_url("https://example.com/article")

        assert result["title"] == "Python 编程入门"
        assert result["text"] == mock_result
        assert result["url"] == "https://example.com/article"

    def test_网络请求失败时抛出中文异常(self):
        """URL 无法访问时，应抛出包含中文的异常"""
        from knowledge_base.extractor import extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = None
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                with pytest.raises(RuntimeError, match="无法获取网页内容"):
                    extract_from_url("https://invalid-url.example.com")

    def test_trafilatura获取失败时回退到jina_reader(self):
        """当 trafilatura 无法获取网页时，应尝试 Jina Reader fallback。"""
        from knowledge_base.extractor import extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = None
            with patch("knowledge_base.extractor.httpx.get") as mock_http_get:
                mock_http_get.return_value = httpx.Response(
                    200,
                    request=httpx.Request("GET", "https://r.jina.ai/http://example.com/article"),
                    text="Title: Jina Title\n\n这是来自 Jina Reader 的正文内容，足够长。",
                )

                result = extract_from_url("https://example.com/article")

        assert result["title"] == "Jina Title"
        assert "Jina Reader 的正文内容" in result["text"]
        assert result["url"] == "https://example.com/article"
        assert result["extraction_method"] == "jina_reader"

    def test_正文提取为空时抛出中文异常(self):
        """网页能访问但提取不到正文时，应抛出异常"""
        from knowledge_base.extractor import extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = "<html><body></body></html>"
            mock_traf.extract.return_value = None
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                with pytest.raises(RuntimeError, match="无法从网页中提取正文"):
                    extract_from_url("https://example.com/empty")

    def test_标题提取失败时用url兜底(self):
        """无法提取标题时，应使用 URL 作为兜底标题"""
        from knowledge_base.extractor import extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = "<html><body>content</body></html>"
            mock_traf.extract.return_value = "一些足够长的正文内容，用来确保不会触发 fallback。"
            mock_traf.extract_metadata.return_value = None
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                result = extract_from_url("https://example.com/no-title")

        assert result["title"] == "https://example.com/no-title"
        assert result["text"] == "一些足够长的正文内容，用来确保不会触发 fallback。"

    def test_正文过短时回退到jina_reader(self):
        """当 trafilatura 提取正文过短时，应尝试 Jina Reader fallback。"""
        from knowledge_base.extractor import extract_from_url

        mock_metadata = MagicMock()
        mock_metadata.title = "Traf Title"

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = "<html><body>short</body></html>"
            mock_traf.extract.return_value = "太短"
            mock_traf.extract_metadata.return_value = mock_metadata
            with patch("knowledge_base.extractor.httpx.get") as mock_http_get:
                mock_http_get.return_value = httpx.Response(
                    200,
                    request=httpx.Request("GET", "https://r.jina.ai/http://example.com/short"),
                    text="Title: Fallback Title\n\n这里是更长的 fallback 正文内容，用来替代过短正文。",
                )

                result = extract_from_url("https://example.com/short")

        assert result["title"] == "Fallback Title"
        assert "fallback 正文内容" in result["text"]
        assert result["extraction_method"] == "jina_reader"

    def test_主路径与fallback都失败时保持中文错误合同(self):
        """当主路径和 fallback 都失败时，应继续抛原有中文异常。"""
        from knowledge_base.extractor import extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = None
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                with pytest.raises(RuntimeError, match="无法获取网页内容"):
                    extract_from_url("https://example.com/all-failed")

    def test_jina_reader_timeout_preserves_retryable_category(self):
        """Jina Reader 超时应保留可恢复的 timeout 分类，供 worker backoff。"""
        from knowledge_base.extractor import KnowledgeExtractionError, extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = None
            with patch("knowledge_base.extractor.httpx.get", side_effect=httpx.TimeoutException("read timeout")):
                with pytest.raises(KnowledgeExtractionError) as exc_info:
                    extract_from_url("https://example.com/timeout")

        assert exc_info.value.category == "network_timeout"

    def test_empty_body_error_preserves_parser_category(self):
        """网页可访问但正文不可解析时，应保留 parser_error 分类。"""
        from knowledge_base.extractor import KnowledgeExtractionError, extract_from_url

        with patch("knowledge_base.extractor.trafilatura") as mock_traf:
            mock_traf.fetch_url.return_value = "<html><body></body></html>"
            mock_traf.extract.return_value = None
            with patch("knowledge_base.extractor._extract_via_jina_reader", return_value=None):
                with pytest.raises(KnowledgeExtractionError) as exc_info:
                    extract_from_url("https://example.com/empty")

        assert exc_info.value.category == "parser_error"


class TestExtractFromFile:
    """测试本地文件内容提取"""

    def test_提取markdown文件(self, tmp_path):
        """应成功提取 .md 文件的标题和内容"""
        from knowledge_base.extractor import extract_from_file

        md_file = tmp_path / "test.md"
        md_file.write_text("# 我的笔记\n\n这是笔记正文内容。", encoding="utf-8")

        result = extract_from_file(str(md_file))

        assert result["title"] == "我的笔记"
        assert "笔记正文内容" in result["text"]

    def test_提取txt文件(self, tmp_path):
        """应成功提取 .txt 文件"""
        from knowledge_base.extractor import extract_from_file

        txt_file = tmp_path / "notes.txt"
        txt_file.write_text("这是一段纯文本笔记。", encoding="utf-8")

        result = extract_from_file(str(txt_file))

        assert result["title"] == "notes"  # 文件名作为标题
        assert "纯文本笔记" in result["text"]

    def test_提取html文件(self, tmp_path):
        """应成功提取 .html 文件，去除标签"""
        from knowledge_base.extractor import extract_from_file

        html_file = tmp_path / "page.html"
        html_file.write_text(
            "<html><head><title>测试页面</title></head>"
            "<body><p>HTML 正文内容</p></body></html>",
            encoding="utf-8",
        )

        result = extract_from_file(str(html_file))

        assert result["title"] == "测试页面"
        assert "HTML 正文内容" in result["text"]
        assert "<p>" not in result["text"]  # HTML 标签应被清除

    def test_不支持的文件格式报中文错误(self, tmp_path):
        """不支持的文件格式应抛出中文异常"""
        from knowledge_base.extractor import extract_from_file

        pdf_file = tmp_path / "doc.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 fake pdf")

        with pytest.raises(ValueError, match="不支持的文件格式"):
            extract_from_file(str(pdf_file))

    def test_文件不存在时报中文错误(self):
        """文件不存在时应抛出中文异常"""
        from knowledge_base.extractor import extract_from_file

        with pytest.raises(FileNotFoundError, match="找不到文件"):
            extract_from_file("/nonexistent/path/file.md")

    def test_md文件无标题时用文件名兜底(self, tmp_path):
        """Markdown 文件没有 # 标题行时，应用文件名作为标题"""
        from knowledge_base.extractor import extract_from_file

        md_file = tmp_path / "no-heading.md"
        md_file.write_text("没有标题的内容。\n\n第二段。", encoding="utf-8")

        result = extract_from_file(str(md_file))

        assert result["title"] == "no-heading"
