"""Read-only retrieval health smoke test for Hermes/AI diagnostics.

Runs lightweight FTS smoke queries against the knowledge base to surface
system-level retrieval issues (missing tables, FTS errors, LIKE fallback
blocked/slow) without touching the vector store or mutating data.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from knowledge_base.fts_index import fts_search_readonly
from knowledge_base.retriever import SearchDiagnostics, retrieval_health_status
from services.app.knowledge.index_sync import check_vector_path_health

DEFAULT_KNOWLEDGE_BASE_DB_PATH = "~/.solo-infra/knowledge_base.db"

# Smoke queries: one short Chinese (triggers LIKE fallback), one longer (triggers FTS MATCH).
_SMOKE_QUERIES = [
    {"query": "苹果", "expect_mode": "like", "description": "短中文 LIKE 兜底"},
    {"query": "Python 异步编程", "expect_mode": "fts", "description": "较长关键词 FTS MATCH"},
]


def build_knowledge_retrieval_health(
    *,
    runtime_config: dict,
    now: datetime | None = None,
    fts_search_fn=None,
) -> dict[str, Any]:
    """Run read-only FTS smoke tests and return structured diagnostics.

    Parameters
    ----------
    runtime_config : dict
        Standard runtime config with ``knowledge_base.db_path``.
    now : datetime, optional
        Override for generated_at timestamp (testing).
    fts_search_fn : callable, optional
        Injected FTS search function for testing.

    Returns
    -------
    dict
        Structured health report with status, diagnostics per sample query,
        and suggested actions.
    """
    current = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    config = dict(runtime_config or {})
    kb_config = dict(config.get("knowledge_base", {}) or {})
    raw_db_path = str(kb_config.get("db_path", "") or "").strip()
    db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else str(Path(DEFAULT_KNOWLEDGE_BASE_DB_PATH).expanduser())
    vector_status, vector_errors, vector_warnings = _check_vector_status(kb_config)

    if not Path(db_path).exists():
        return _build_payload(
            status="unavailable",
            generated_at=current,
            fts_status="error",
            vector_status=vector_status,
            sample_queries=[],
            recent_errors=[f"数据库不存在: {db_path}", *vector_errors],
            warnings=vector_warnings,
            suggested_next_actions=["检查 knowledge_base.db_path 配置或初始化知识库"],
        )

    search_fn = fts_search_fn or fts_search_readonly
    sample_results: list[dict[str, Any]] = []
    all_warnings: list[str] = []
    all_errors: list[str] = []
    worst_status = "healthy"

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row

        for smoke in _SMOKE_QUERIES:
            diag = SearchDiagnostics()
            try:
                results = search_fn(conn, smoke["query"], limit=3, diagnostics=diag)
            except Exception as exc:
                diag.fts_status = "error"
                diag.fts_error = str(exc)[:200]
                results = []

            query_status = retrieval_health_status(diag)
            if _status_severity(query_status) > _status_severity(worst_status):
                worst_status = query_status

            sample_entry: dict[str, Any] = {
                "query": smoke["query"],
                "description": smoke["description"],
                "result_count": len(results),
                "diagnostics": {
                    "fts_status": diag.fts_status,
                    "fts_error": diag.fts_error,
                    "like_fallback_used": diag.like_fallback_used,
                    "like_fallback_blocked": diag.like_fallback_blocked,
                    "like_fallback_slow": diag.like_fallback_slow,
                    "like_fallback_elapsed_ms": diag.like_fallback_elapsed_ms,
                },
                "status": query_status,
            }
            sample_results.append(sample_entry)

            if diag.fts_error:
                all_errors.append(f"[{smoke['query']}] {diag.fts_error}")
            all_warnings.extend(diag.warnings)
    finally:
        if conn is not None:
            conn.close()

    all_errors.extend(vector_errors)
    all_warnings.extend(vector_warnings)
    status = _combine_status(worst_status, vector_status)
    suggested_actions = _build_suggested_actions(status, all_errors, all_warnings)

    return _build_payload(
        status=status,
        generated_at=current,
        fts_status=_aggregate_fts_status(sample_results),
        vector_status=vector_status,
        sample_queries=sample_results,
        recent_errors=all_errors,
        warnings=all_warnings,
        suggested_next_actions=suggested_actions,
    )


def _build_payload(
    *,
    status: str,
    generated_at: datetime,
    fts_status: str,
    vector_status: str,
    sample_queries: list[dict],
    recent_errors: list[str],
    warnings: list[str],
    suggested_next_actions: list[str],
) -> dict[str, Any]:
    return {
        "status": status,
        "generated_at": generated_at.isoformat().replace("+00:00", "Z"),
        "fts_status": fts_status,
        "vector_status": vector_status,
        "like_fallback_used": any(
            sq.get("diagnostics", {}).get("like_fallback_used") for sq in sample_queries
        ),
        "like_fallback_blocked": any(
            sq.get("diagnostics", {}).get("like_fallback_blocked") for sq in sample_queries
        ),
        "like_fallback_slow": any(
            sq.get("diagnostics", {}).get("like_fallback_slow") for sq in sample_queries
        ),
        "sample_queries": sample_queries,
        "recent_errors": recent_errors,
        "warnings": warnings,
        "suggested_next_actions": suggested_next_actions,
    }


def _aggregate_fts_status(sample_results: list[dict]) -> str:
    statuses = [
        sq.get("diagnostics", {}).get("fts_status", "unknown")
        for sq in sample_results
    ]
    if any(s == "error" for s in statuses):
        return "error"
    if all(s == "ok" for s in statuses):
        return "ok"
    return "unknown"


def _check_vector_status(kb_config: dict) -> tuple[str, list[str], list[str]]:
    raw_vector_path = str(kb_config.get("vector_store_path", "") or "").strip()
    if not raw_vector_path:
        return "skipped", [], ["向量库路径未配置，已跳过向量健康检查"]
    vector_path = str(Path(raw_vector_path).expanduser())
    try:
        report = check_vector_path_health({"vector_store_path": vector_path})
    except Exception as exc:
        return "error", [f"向量库健康检查失败: {str(exc)[:200]}"], []
    report_status = str(report.get("status", "") or "").strip()
    if report_status == "ok":
        return "ok", [], []
    if report_status == "not_configured":
        return "skipped", [], ["向量库路径未配置，已跳过向量健康检查"]
    detail = str(report.get("detail", "") or "").strip()
    message = f"向量库不可用: {detail or report_status or 'unknown'}"
    return "error", [message], []


_SEVERITY_ORDER = {"healthy": 0, "unknown": 1, "attention": 2, "degraded": 3, "blocked": 4, "unavailable": 5}


def _status_severity(status: str) -> int:
    return _SEVERITY_ORDER.get(status, 0)


def _combine_status(fts_status: str, vector_status: str) -> str:
    if vector_status == "error":
        vector_overall = "degraded"
    elif vector_status == "skipped":
        vector_overall = "unknown"
    else:
        vector_overall = "healthy"
    return max((fts_status, vector_overall), key=_status_severity)


def _build_suggested_actions(status: str, errors: list[str], warnings: list[str]) -> list[str]:
    actions: list[str] = []
    if status == "unavailable":
        actions.append("检查知识库数据库文件是否存在且可读")
        actions.append("运行 knowledge FTS 索引同步: sync_fts_index")
    elif status == "degraded":
        actions.append("检查 FTS 索引或向量库路径状态")
    elif status == "blocked":
        actions.append("LIKE 兜底被阻断: 检查查询 token 数量和长度是否超出限制")
    elif status == "unknown":
        actions.append("补齐 vector_store_path 配置后重新运行检索健康检查")
    elif status == "attention":
        if any("向量" in warning for warning in warnings):
            actions.append("补齐 vector_store_path 配置后重新运行检索健康检查")
        if any("LIKE" in warning or "like" in warning for warning in warnings):
            actions.append("LIKE 兜底慢查询: 考虑优化索引或减少数据量")
    if not actions:
        actions.append("无需操作")
    return actions
