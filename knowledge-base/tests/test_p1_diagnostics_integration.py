"""P1 Diagnostics Integration Tests: CLI/RAG/Hermes health summary."""

import sqlite3
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from knowledge_base.retriever import SearchDiagnostics


# ── retriever helper functions ────────────────────────────────


class TestRetrievalHealthStatus:
    """retrieval_health_status() 状态判定逻辑。"""

    def test_unknown_when_all_unknown(self):
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(SearchDiagnostics()) == "unknown"

    def test_healthy_when_both_ok(self):
        diag = SearchDiagnostics(fts_status="ok", vector_status="ok")
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "healthy"

    def test_unavailable_when_both_error(self):
        diag = SearchDiagnostics(fts_status="error", vector_status="error")
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "unavailable"

    def test_degraded_when_fts_error_only(self):
        diag = SearchDiagnostics(fts_status="error", vector_status="ok")
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "degraded"

    def test_degraded_when_vector_error_only(self):
        diag = SearchDiagnostics(fts_status="ok", vector_status="error")
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "degraded"

    def test_blocked_when_like_fallback_blocked(self):
        diag = SearchDiagnostics(fts_status="ok", like_fallback_blocked=True)
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "blocked"

    def test_degraded_when_vector_degraded_to_fts(self):
        diag = SearchDiagnostics(fts_status="ok", vector_degraded_to_fts=True)
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "degraded"

    def test_attention_when_like_fallback_used(self):
        diag = SearchDiagnostics(fts_status="ok", like_fallback_used=True)
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "attention"

    def test_attention_when_like_fallback_slow(self):
        diag = SearchDiagnostics(fts_status="ok", like_fallback_slow=True)
        from knowledge_base.retriever import retrieval_health_status
        assert retrieval_health_status(diag) == "attention"


class TestFormatDiagnosticsSummary:
    """format_diagnostics_summary() CLI 输出。"""

    def test_healthy_returns_empty(self):
        from knowledge_base.retriever import format_diagnostics_summary
        assert format_diagnostics_summary(SearchDiagnostics()) == ""

    def test_fts_error_shown(self):
        diag = SearchDiagnostics(fts_status="error", fts_error="table missing")
        from knowledge_base.retriever import format_diagnostics_summary
        summary = format_diagnostics_summary(diag)
        assert "unavailable" in summary or "degraded" in summary
        assert "table missing" in summary

    def test_vector_degraded_shown(self):
        diag = SearchDiagnostics(vector_degraded_to_fts=True)
        from knowledge_base.retriever import format_diagnostics_summary
        summary = format_diagnostics_summary(diag)
        assert "降级" in summary

    def test_like_blocked_shown(self):
        diag = SearchDiagnostics(like_fallback_blocked=True)
        from knowledge_base.retriever import format_diagnostics_summary
        summary = format_diagnostics_summary(diag)
        assert "LIKE兜底被拒绝" in summary

    def test_like_slow_shown(self):
        diag = SearchDiagnostics(like_fallback_slow=True, like_fallback_elapsed_ms=5000.0)
        from knowledge_base.retriever import format_diagnostics_summary
        summary = format_diagnostics_summary(diag)
        assert "慢查询" in summary
        assert "5000" in summary

    def test_warnings_shown(self):
        diag = SearchDiagnostics(like_fallback_used=True, warnings=["LIKE fallback blocked: 10 tokens exceed limit"])
        from knowledge_base.retriever import format_diagnostics_summary
        summary = format_diagnostics_summary(diag)
        assert "exceed limit" in summary


# ── CLI handle_search diagnostics ────────────────────────────


class TestHandleSearchDiagnostics:
    """handle_search 打印诊断摘要。"""

    def test_healthy_search_prints_no_diagnostics(self, capsys):
        from knowledge_base.commands.search import handle_search

        mock_collection = MagicMock()
        mock_collection.query.return_value = {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

        with patch("knowledge_base.commands.search.resolve_embedding_runtime_settings", return_value={"api_key": "sk", "model": "m", "base_url": "u"}):
            with patch("knowledge_base.commands.search.search", return_value=[]):
                handle_search("query", MagicMock(), mock_collection, {"siliconflow_api_key": "sk"})

        captured = capsys.readouterr()
        # 健康时不应出现诊断行
        assert "[检索诊断]" not in captured.out

    def test_fts_error_prints_diagnostics_and_error_message(self, capsys):
        from knowledge_base.commands.search import handle_search

        def mock_search(*args, diagnostics=None, **kwargs):
            if diagnostics:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = "table missing"
            return []

        with patch("knowledge_base.commands.search.resolve_embedding_runtime_settings", return_value={"api_key": "sk", "model": "m", "base_url": "u"}):
            with patch("knowledge_base.commands.search.search", side_effect=mock_search):
                handle_search("query", MagicMock(), MagicMock(), {"siliconflow_api_key": "sk"})

        captured = capsys.readouterr()
        assert "[检索诊断]" in captured.out
        assert "检索系统异常" in captured.out


# ── RAG ask diagnostics ──────────────────────────────────────


class TestAskDiagnostics:
    """ask() 区分检索故障和正常无结果。"""

    def test_search_failure_raises_SearchFailureError(self):
        from knowledge_base.qa import SearchFailureError, ask

        def mock_search(*args, diagnostics=None, **kwargs):
            if diagnostics:
                diagnostics.fts_status = "error"
                diagnostics.fts_error = "no such table"
            return []

        with patch("knowledge_base.qa.resolve_embedding_runtime_settings", return_value={"api_key": "sk", "model": "m", "base_url": "u"}):
            with patch("knowledge_base.qa.search", side_effect=mock_search):
                with pytest.raises(SearchFailureError, match="检索系统故障"):
                    ask("question", MagicMock(), MagicMock(), {"qwen_api_key": "k", "qwen_base_url": "u", "qwen_model": "m", "siliconflow_api_key": "sk"})

    def test_no_results_returns_message_not_exception(self):
        from knowledge_base.qa import ask

        def mock_search(*args, diagnostics=None, **kwargs):
            if diagnostics:
                diagnostics.fts_status = "ok"
            return []

        with patch("knowledge_base.qa.resolve_embedding_runtime_settings", return_value={"api_key": "sk", "model": "m", "base_url": "u"}):
            with patch("knowledge_base.qa.search", side_effect=mock_search):
                result = ask("question", MagicMock(), MagicMock(), {"qwen_api_key": "k", "qwen_base_url": "u", "qwen_model": "m", "siliconflow_api_key": "sk"})

        assert "未找到" in result

    def test_vector_error_raises_SearchFailureError(self):
        from knowledge_base.qa import SearchFailureError, ask

        def mock_search(*args, diagnostics=None, **kwargs):
            if diagnostics:
                diagnostics.vector_status = "error"
                diagnostics.vector_error = "chroma broken"
            return []

        with patch("knowledge_base.qa.resolve_embedding_runtime_settings", return_value={"api_key": "sk", "model": "m", "base_url": "u"}):
            with patch("knowledge_base.qa.search", side_effect=mock_search):
                with pytest.raises(SearchFailureError, match="检索系统故障"):
                    ask("question", MagicMock(), MagicMock(), {"qwen_api_key": "k", "qwen_base_url": "u", "qwen_model": "m", "siliconflow_api_key": "sk"})


# ── CLI handle_ask catches SearchFailureError ────────────────


class TestHandleAskCatchesSearchFailure:
    """handle_ask 应捕获 SearchFailureError 并返回错误消息。"""

    def test_search_failure_returns_error_string(self, capsys):
        from knowledge_base.commands.search import handle_ask
        from knowledge_base.qa import SearchFailureError

        with patch("knowledge_base.commands.search.ask_question", side_effect=SearchFailureError("FTS broken")):
            result = handle_ask("q", MagicMock(), MagicMock(), {"qwen_api_key": "k", "qwen_base_url": "u", "qwen_model": "m", "siliconflow_api_key": "sk"})

        assert "FTS broken" in result
        captured = capsys.readouterr()
        assert "检索系统故障" in captured.out


# ── knowledge_retrieval_health service ────────────────────────


class TestKnowledgeRetrievalHealth:
    """build_knowledge_retrieval_health 服务层测试。"""

    def test_missing_db_returns_unavailable(self, tmp_path):
        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": str(tmp_path / "nonexistent.db")}},
        )
        assert result["status"] == "unavailable"
        assert result["fts_status"] == "error"
        assert any("不存在" in e for e in result["recent_errors"])
        assert len(result["suggested_next_actions"]) > 0

    def test_healthy_db_returns_ok(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        vector_path = tmp_path / "vectors"
        vector_path.mkdir()
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path, "vector_store_path": str(vector_path)}},
        )
        # LIKE fallback is used for "苹果" query → attention, not healthy
        assert result["status"] in ("healthy", "attention")
        assert result["fts_status"] == "ok"
        assert result["vector_status"] == "ok"
        assert result["generated_at"] is not None
        assert len(result["sample_queries"]) == 2
        assert result["like_fallback_used"] is True  # "苹果" triggers LIKE

    def test_missing_vector_path_returns_degraded(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={
                "knowledge_base": {
                    "db_path": db_path,
                    "vector_store_path": str(tmp_path / "missing-vectors"),
                }
            },
        )

        assert result["status"] == "degraded"
        assert result["fts_status"] == "ok"
        assert result["vector_status"] == "error"
        assert any("向量" in e for e in result["recent_errors"])

    def test_unconfigured_vector_path_returns_skipped(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path}},
        )

        assert result["vector_status"] == "skipped"
        assert any("向量" in warning for warning in result["warnings"])
        assert any("vector_store_path" in action for action in result["suggested_next_actions"])

    def test_missing_fts_table_returns_error(self, tmp_path):
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        # No ensure_fts_index → FTS tables don't exist

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path}},
        )
        # FTS table missing → error
        assert result["fts_status"] == "error"
        assert len(result["recent_errors"]) > 0

    def test_fts_search_exception_returns_error(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        def broken_fts(conn, query, limit=20, diagnostics=None):
            raise sqlite3.OperationalError("disk I/O error")

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path}},
            fts_search_fn=broken_fts,
        )
        assert result["fts_status"] == "error"
        assert any("disk I/O" in e for e in result["recent_errors"])

    def test_sample_queries_structure(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path}},
        )
        for sq in result["sample_queries"]:
            assert "query" in sq
            assert "description" in sq
            assert "result_count" in sq
            assert "diagnostics" in sq
            assert "status" in sq
            diag = sq["diagnostics"]
            assert "fts_status" in diag
            assert "like_fallback_used" in diag
            assert "like_fallback_blocked" in diag

    def test_suggested_actions_present(self, tmp_path):
        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": str(tmp_path / "nonexistent.db")}},
        )
        assert len(result["suggested_next_actions"]) > 0
        assert isinstance(result["suggested_next_actions"], list)

    def test_generated_at_is_iso_format(self, tmp_path):
        from knowledge_base.store import init_db
        from knowledge_base.fts_index import ensure_fts_index, sync_fts_index

        db_path = str(tmp_path / "knowledge.db")
        conn = init_db(db_path)
        conn.close()
        ensure_fts_index(db_path)
        sync_fts_index(db_path)

        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": db_path}},
        )
        assert result["generated_at"].endswith("Z")
        datetime.fromisoformat(result["generated_at"].replace("Z", "+00:00"))

    def test_no_secrets_in_output(self, tmp_path):
        from services.app.knowledge.retrieval_health import build_knowledge_retrieval_health

        result = build_knowledge_retrieval_health(
            runtime_config={"knowledge_base": {"db_path": str(tmp_path / "nonexistent.db")}},
        )
        full_str = str(result)
        assert "api_key" not in full_str.lower() or "api_key=***" in full_str
        assert "sk-" not in full_str
