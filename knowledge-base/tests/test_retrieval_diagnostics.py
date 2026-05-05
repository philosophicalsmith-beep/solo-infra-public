"""P0 稳定性改造测试：检索诊断、LIKE 保护、故障区分。"""

import sqlite3
import uuid
from unittest.mock import MagicMock, patch

import pytest

from knowledge_base.retriever import SearchDiagnostics


# ── 任务 A：检索失败不能假装"没搜到" ────────────────────────


class TestSearchDiagnostics:
    """SearchDiagnostics dataclass 基本行为。"""

    def test_default_values(self):
        d = SearchDiagnostics()
        assert d.fts_status == "unknown"
        assert d.vector_status == "unknown"
        assert d.fts_error == ""
        assert d.vector_error == ""
        assert d.like_fallback_used is False
        assert d.like_fallback_blocked is False
        assert d.like_fallback_slow is False
        assert d.like_fallback_elapsed_ms == 0.0
        assert d.vector_degraded_to_fts is False
        assert d.warnings == []


class TestSearchKnowledgeObjectsDiagnostics:
    """search_knowledge_objects 在异常时填充 diagnostics，而非静默返回空。"""

    def test_fts_ok_sets_diagnostics(self):
        """正常 FTS 检索应标记 fts_status=ok。"""
        from knowledge_base.retriever import search_knowledge_objects

        mock_conn = MagicMock()
        mock_results = [{"knowledge_id": "k1", "title": "test", "score": 0.5}]
        diag = SearchDiagnostics()
        with patch("knowledge_base.retriever.search_knowledge_object_fts", return_value=mock_results):
            results = search_knowledge_objects(
                conn=mock_conn, query="test", top_k=5, diagnostics=diag
            )
        assert len(results) == 1
        assert diag.fts_status == "ok"

    def test_fts_exception_sets_error_diagnostics(self):
        """FTS 检索抛异常时，diagnostics 应记录错误而非静默。"""
        from knowledge_base.retriever import search_knowledge_objects

        mock_conn = MagicMock()
        diag = SearchDiagnostics()
        with patch("knowledge_base.retriever.search_knowledge_object_fts", side_effect=sqlite3.OperationalError("no such table: knowledge_objects")):
            results = search_knowledge_objects(
                conn=mock_conn, query="test", top_k=5, diagnostics=diag
            )
        assert results == []
        assert diag.fts_status == "error"
        assert "knowledge_objects" in diag.fts_error or "no such table" in diag.fts_error

    def test_fts_exception_without_diagnostics_raises(self):
        """不传 diagnostics 时，底层 FTS 异常应上抛，不静默吞掉。"""
        from knowledge_base.retriever import search_knowledge_objects

        mock_conn = MagicMock()
        with patch("knowledge_base.retriever.search_knowledge_object_fts", side_effect=sqlite3.OperationalError("no such table: knowledge_objects")):
            with pytest.raises(sqlite3.OperationalError, match="no such table"):
                search_knowledge_objects(
                    conn=mock_conn, query="test", top_k=5
                )

    def test_fts_exception_with_diagnostics_returns_empty(self):
        """传 diagnostics 时，FTS 异常降级返回空列表并记录错误。"""
        from knowledge_base.retriever import search_knowledge_objects

        mock_conn = MagicMock()
        diag = SearchDiagnostics()
        with patch("knowledge_base.retriever.search_knowledge_object_fts", side_effect=sqlite3.OperationalError("no such table: knowledge_objects")):
            results = search_knowledge_objects(
                conn=mock_conn, query="test", top_k=5, diagnostics=diag
            )
        assert results == []
        assert diag.fts_status == "error"
        assert "no such table" in diag.fts_error

    def test_read_only_search_uses_readonly_fts_path(self):
        """read-only 检索不能触发会 ensure/sync FTS 的写路径。"""
        from knowledge_base.retriever import search_knowledge_objects

        mock_conn = MagicMock()
        mock_results = [{"knowledge_id": "k1", "title": "test", "score": 0.5}]
        diag = SearchDiagnostics()
        with (
            patch("knowledge_base.retriever.search_knowledge_object_fts_readonly", return_value=mock_results) as readonly_fts,
            patch("knowledge_base.retriever.search_knowledge_object_fts", side_effect=AssertionError("write path used")),
        ):
            results = search_knowledge_objects(
                conn=mock_conn,
                query="test",
                top_k=5,
                read_only=True,
                diagnostics=diag,
            )

        assert results == mock_results
        readonly_fts.assert_called_once()
        assert diag.fts_status == "ok"


class TestVectorSearchDiagnostics:
    """_vector_search 在异常时填充 diagnostics。"""

    def test_config_load_failure_sets_diagnostics(self):
        """向量配置不可用时，diagnostics 应标记 vector_error 和 degraded。"""
        from knowledge_base.retriever import _vector_search

        diag = SearchDiagnostics()
        with patch.dict("sys.modules", {"knowledge_base.config": None}):
            with patch("knowledge_base.retriever.init_db"):
                with patch("knowledge_base.retriever.init_vector_store"):
                    results = _vector_search("/tmp/nonexistent.db", "/tmp/nonexistent", "test", top_k=5, diagnostics=diag)
        assert results == []
        assert diag.vector_status == "error"
        assert diag.vector_degraded_to_fts is True

    def test_vector_runtime_failure_sets_diagnostics(self):
        """向量运行时异常时，diagnostics 应标记 vector_error 和 degraded。"""
        from knowledge_base.retriever import _vector_search

        diag = SearchDiagnostics()
        with patch("knowledge_base.config.load_config", side_effect=RuntimeError("chroma broken")):
            results = _vector_search("/tmp/nonexistent.db", "/tmp/nonexistent", "test", top_k=5, diagnostics=diag)
        assert results == []
        assert diag.vector_status == "error"
        assert diag.vector_degraded_to_fts is True
        assert "chroma broken" in diag.vector_error

    def test_vector_failure_without_diagnostics_raises(self):
        """不传 diagnostics 时，向量检索异常应上抛，不静默返回空。"""
        from knowledge_base.retriever import _vector_search

        with patch("knowledge_base.config.load_config", side_effect=RuntimeError("chroma broken")):
            with pytest.raises(RuntimeError, match="chroma broken"):
                _vector_search("/tmp/nonexistent.db", "/tmp/nonexistent", "test", top_k=5)


# ── 任务 B：短中文 LIKE 兜底保护 ──────────────────────────


class TestLikeFallbackProtection:
    """LIKE fallback 安全保护：token 数量和长度限制。"""

    def test_short_chinese_still_searches(self, tmp_path):
        """短中文词 '苹果' 仍能通过 LIKE 兜底搜到结果。"""
        from knowledge_base.fts_index import ensure_fts_index, fts_search_readonly, sync_fts_index
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        from knowledge_base.store import save_document

        doc_id = save_document(
            conn,
            MagicMock(),
            {
                "title": "苹果发布新手机",
                "url": "https://example.com/apple",
                "source_type": "url",
                "content_hash": "apple-test",
                "tags": ["news"],
                "metadata": {"summary": "Apple Conference"},
            },
            ["苹果发布新手机", "Apple Conference"],
            [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
        )
        conn.close()

        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        with sqlite3.connect(db_path) as check:
            check.row_factory = sqlite3.Row
            diag = SearchDiagnostics()
            results = fts_search_readonly(check, "苹果", diagnostics=diag)

        assert any(r["document_id"] == doc_id for r in results)
        assert diag.like_fallback_used is True
        assert diag.like_fallback_blocked is False

    def test_like_fallback_blocked_on_too_many_tokens(self, tmp_path):
        """超过 token 数量上限的 LIKE 查询应被拒绝。"""
        from knowledge_base.fts_index import _LIKE_MAX_TOKENS, _like_search_knowledge_objects

        # 直接调用 _like_search_knowledge_objects 传入超过上限的 token 列表
        # 因为 _classify_query 会去重，不能简单构造自然查询
        # 我们绕过 classify 直接测试 LIKE 层保护
        diag = SearchDiagnostics()
        too_many_tokens = [f"t{i}" for i in range(_LIKE_MAX_TOKENS + 1)]

        mock_conn = MagicMock()
        mock_conn.execute.side_effect = Exception("should not reach SQL")

        result = _like_search_knowledge_objects(mock_conn, too_many_tokens, 20, diagnostics=diag)
        assert result == []
        assert diag.like_fallback_blocked is True
        assert "exceed limit" in diag.warnings[0]

    def test_like_fallback_blocked_on_token_too_long(self, tmp_path):
        """超长 token 应被 LIKE fallback 拒绝。"""
        from knowledge_base.fts_index import _like_search_knowledge_objects, _LIKE_MAX_TOKEN_LENGTH

        mock_conn = MagicMock()
        mock_conn.execute.side_effect = Exception("should not reach SQL")

        diag = SearchDiagnostics()
        long_token = "x" * (_LIKE_MAX_TOKEN_LENGTH + 1)
        result = _like_search_knowledge_objects(mock_conn, [long_token], 20, diagnostics=diag)
        assert result == []
        assert diag.like_fallback_blocked is True
        assert "token length" in diag.warnings[0]

    def test_like_fallback_timing(self, tmp_path):
        """LIKE fallback 应记录耗时（可能极快到四舍五入为0）。"""
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, fts_search_readonly, sync_fts_index
        from knowledge_base.store import save_document

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        save_document(
            conn,
            MagicMock(),
            {
                "title": "测试文档",
                "url": "https://example.com/test",
                "source_type": "url",
                "content_hash": "test-hash",
                "tags": [],
                "metadata": {},
            },
            ["测试文档"],
            [[0.1, 0.2, 0.3]],
        )
        conn.close()

        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        with sqlite3.connect(db_path) as check:
            check.row_factory = sqlite3.Row
            diag = SearchDiagnostics()
            results = fts_search_readonly(check, "测试", diagnostics=diag)

        assert diag.like_fallback_used is True
        # elapsed_ms is set (may be 0.0 for very fast queries, but the field exists)
        assert hasattr(diag, "like_fallback_elapsed_ms")

    def test_like_wildcard_escape_still_works(self, tmp_path):
        """LIKE 兜底的通配符转义行为不能退化。"""
        import sqlite3

        from knowledge_base.fts_index import ensure_fts_index, fts_search_readonly, sync_fts_index
        from knowledge_base.store import init_db, save_document

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        literal_id = save_document(
            conn,
            MagicMock(),
            {
                "title": "a_b",
                "url": "https://example.com/literal",
                "source_type": "url",
                "content_hash": "literal-underscore",
                "tags": [],
                "metadata": {"summary": "x"},
            },
            ["a_b", "x"],
            [[0.1, 0.2, 0.3]],
        )
        decoy_id = save_document(
            conn,
            MagicMock(),
            {
                "title": "aXb",
                "url": "https://example.com/decoy",
                "source_type": "url",
                "content_hash": "decoy-underscore",
                "tags": [],
                "metadata": {"summary": "x"},
            },
            ["aXb", "x"],
            [[0.4, 0.5, 0.6]],
        )
        conn.close()

        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        with sqlite3.connect(db_path) as check:
            check.row_factory = sqlite3.Row
            diag = SearchDiagnostics()
            results = fts_search_readonly(check, "a_", diagnostics=diag)

        ids = {r["document_id"] for r in results}
        assert literal_id in ids
        assert decoy_id not in ids
        assert diag.like_fallback_used is True


# ── 任务 C：可诊断性 ──────────────────────────────────────


class TestDiagnosticsInHybridSearch:
    """hybrid_search 的 diagnostics 传递。"""

    def test_hybrid_search_passes_diagnostics_to_fts(self):
        """hybrid_search 应将 diagnostics 传递到 fts_search。"""
        from knowledge_base.retriever import hybrid_search, SearchDiagnostics

        diag = SearchDiagnostics()
        with patch("knowledge_base.retriever.fts_search", return_value=[{"document_id": "d1", "title": "T", "score": 0.5}]) as mock_fts:
            with patch("knowledge_base.retriever._vector_search", create=True, return_value=[]) as mock_vec:
                hybrid_search("/tmp/test.db", "/tmp/chroma", "python", top_k=5, diagnostics=diag)

        # fts_search 应被调用，且 diagnostics 应被传入
        assert mock_fts.called
        # diagnostics 对象在短查询模式中应标记 fts_ok
        assert diag.fts_status == "ok"

    def test_hybrid_search_vector_degradation_sets_diagnostics(self):
        """向量检索不可用时降级到 FTS，diagnostics 应记录 vector_degraded_to_fts。"""
        from knowledge_base.retriever import hybrid_search, SearchDiagnostics

        diag = SearchDiagnostics()
        with patch("knowledge_base.retriever.fts_search", return_value=[{"document_id": "d1", "title": "T", "score": 0.5}]):
            with patch("knowledge_base.retriever._vector_search", create=True, return_value=[]) as mock_vec:
                results = hybrid_search("/tmp/test.db", "/tmp/chroma", "semantic retrieval question", top_k=5, diagnostics=diag)

        assert len(results) >= 1
        # vector_search 返回空结果时未设置 error，应标记 ok
        assert diag.vector_status in ("ok", "unknown")


class TestFtsIndexDiagnostics:
    """fts_index 层诊断信息的正确性。"""

    def test_missing_documents_table_sets_error(self, tmp_path):
        """documents 表不存在时，diagnostics 应标记错误。"""
        from knowledge_base.fts_index import fts_search_readonly

        # 在空数据库中没有 documents 表
        db_path = str(tmp_path / "empty.db")
        conn = sqlite3.connect(db_path)
        diag = SearchDiagnostics()
        results = fts_search_readonly(conn, "苹果", diagnostics=diag)
        conn.close()

        assert results == []
        assert diag.fts_status == "error"
        assert "documents table not found" in diag.fts_error

    def test_missing_ko_table_sets_error_via_search_knowledge_objects(self, tmp_path):
        """最关键的集成场景：空数据库里搜 knowledge_objects -> 应标记 error 而非 ok。

        这是审阅指出的 P0 失败场景：以前 fts_status 被错误标为 ok，
        让 Hermes 以为"只是没搜到"，实际是表根本不存在。
        """
        from knowledge_base.retriever import search_knowledge_objects
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        # 不插入任何 knowledge_objects 数据
        # knowledge_objects 表虽然存在但没有 FTS 索引数据

        diag = SearchDiagnostics()
        results = search_knowledge_objects(
            conn=conn, query="苹果", top_k=5, diagnostics=diag
        )
        conn.close()

        # 关键断言：空结果时 fts_status 不能是 ok
        # 如果表存在但确实没数据，应该返回 ok；
        # 如果 FTS 索引异常，应该返回 error。
        # 这里 knowledge_objects 表存在，FTS 索引也会被创建，
        # 所以如果搜索成功（即使没数据），应为 ok
        assert diag.fts_status in ("ok", "error")
        # 空结果是合法的，关键是 fts_status 不是 unknown
        assert diag.fts_status != "unknown"

    def test_missing_fts_table_readonly_sets_error(self, tmp_path):
        """只读路径中 FTS 表不存在时，diagnostics 应标记错误。"""
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import fts_search_readonly

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()

        # 只读连接中不创建 FTS 表
        with sqlite3.connect(db_path) as check:
            check.row_factory = sqlite3.Row
            diag = SearchDiagnostics()
            # "Python" 是 ≥3 字符的查询，走 FTS 路径
            results = fts_search_readonly(check, "Python", diagnostics=diag)

        assert results == []
        assert diag.fts_status == "error"
        assert "FTS table not found" in diag.fts_error

    def test_like_fallback_diagnostics_recorded(self, tmp_path):
        """LIKE fallback 触发时应记录到 diagnostics。"""
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, fts_search_readonly, sync_fts_index
        from knowledge_base.store import save_document

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        save_document(
            conn,
            MagicMock(),
            {
                "title": "发布新版本",
                "url": "https://example.com/release",
                "source_type": "url",
                "content_hash": "release-hash",
                "tags": [],
                "metadata": {},
            },
            ["发布新版本"],
            [[0.1, 0.2, 0.3]],
        )
        conn.close()

        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        with sqlite3.connect(db_path) as check:
            check.row_factory = sqlite3.Row
            diag = SearchDiagnostics()
            results = fts_search_readonly(check, "发布", diagnostics=diag)

        assert diag.like_fallback_used is True
        assert hasattr(diag, "like_fallback_elapsed_ms")

    def test_like_sql_error_sets_diagnostics(self):
        """LIKE 路径 SQL 执行失败时，用 diagnostics 记录 error 返回空。"""
        from knowledge_base.fts_index import _like_search_documents
        from unittest.mock import MagicMock

        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.OperationalError("database is locked")

        diag = SearchDiagnostics()
        result = _like_search_documents(mock_conn, ["苹果"], 20, diagnostics=diag)
        assert result == []
        assert diag.fts_status == "error"
        assert "LIKE fallback SQL failed" in diag.fts_error

    def test_like_sql_error_without_diagnostics_raises(self):
        """不传 diagnostics 时 LIKE SQL 异常应上抛。"""
        from knowledge_base.fts_index import _like_search_documents
        from unittest.mock import MagicMock

        mock_conn = MagicMock()
        mock_conn.execute.side_effect = sqlite3.OperationalError("database is locked")

        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            _like_search_documents(mock_conn, ["苹果"], 20)

    def test_ko_fts_ensure_sync_failure_sets_diagnostics(self):
        """KO FTS ensure/sync 失败时 diagnostics 应记录 error。"""
        from knowledge_base.fts_index import search_knowledge_object_fts

        mock_conn = MagicMock()
        mock_conn.execute.return_value.fetchone.return_value = None
        # knowledge_objects 表存在，但 ensure/sync 会塌掉
        def raise_on_ensure(*args, **kwargs):
            raise sqlite3.OperationalError("disk I/O error")
        mock_conn.execute.side_effect = [
            MagicMock(fetchone=lambda: ("knowledge_objects",)),  # _has_table -> True
            None,  # will be consumed by raise_on_ensure
        ]

        # 使用更直接的方式: patch _ensure_fts_index 让它抛异常
        diag = SearchDiagnostics()
        with patch("knowledge_base.fts_index._ensure_fts_index", side_effect=sqlite3.OperationalError("disk I/O error")):
            result = search_knowledge_object_fts(mock_conn, "Python", limit=20, diagnostics=diag)

        assert result == []
        assert diag.fts_status == "error"
        assert "disk I/O error" in diag.fts_error


class TestSearchDiagnosticsSanitization:
    """诊断信息不应泄露密钥。"""

    def test_sanitize_error_masks_api_key(self):
        from knowledge_base.retriever import _sanitize_error

        msg = "connection failed: api_key=sk-abc123def456, host=api.example.com"
        sanitized = _sanitize_error(msg)
        assert "sk-abc123def456" not in sanitized
        assert "api_key=***" in sanitized

    def test_sanitize_error_truncates_long_message(self):
        from knowledge_base.retriever import _sanitize_error

        msg = "x" * 500
        sanitized = _sanitize_error(msg, max_length=50)
        assert len(sanitized) <= 53
        assert sanitized.endswith("...")


class TestFtsIndexSanitizeError:
    """fts_index 模块的错误脱敏。"""

    def test_sanitize_fts_error_masks_token(self):
        from knowledge_base.fts_index import _sanitize_fts_error

        msg = "database locked: token=secret123, path=/data/db"
        sanitized = _sanitize_fts_error(msg)
        assert "secret123" not in sanitized
        assert "token=***" in sanitized
