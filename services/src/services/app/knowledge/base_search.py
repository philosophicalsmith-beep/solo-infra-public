"""私有知识库只读搜索封装。

[V4.5 Preserve / Limbs]
- This file is the preserve-boundary KB search limb.
- It stays read-only and must not grow initialization or write-path side effects.
"""

import sqlite3

from pathlib import Path

from services.knowledge.runtime import open_existing_knowledge_db
from services.knowledge.search_api import search


DEFAULT_KNOWLEDGE_BASE_DB_PATH = "~/.solo-infra/knowledge_base.db"
DEFAULT_KNOWLEDGE_BASE_VECTOR_STORE_PATH = "~/.solo-infra/knowledge/vectors"
DEFAULT_KNOWLEDGE_BASE_COLLECTION = "knowledge_base"


def _derive_result_authority_level(*, source_type: str, metadata: dict) -> str:
    normalized_authority = str(metadata.get("authority_level", "") or "").strip()
    if normalized_authority:
        return normalized_authority

    promotion_status = str(metadata.get("promotion_status", "") or "").strip()
    if promotion_status in {"promoted", "accepted", "formalized", "published"}:
        return "promoted"
    if source_type == "wiki_compiled":
        return "compiled"
    return "raw"


def _normalize_result_metadata(item: dict) -> tuple[str, str, str, dict]:
    metadata = dict(item.get("metadata", {}) or {})
    source_type = str(item.get("source_type", "") or metadata.get("source_type", "") or "").strip()
    promotion_status = str(item.get("promotion_status", "") or metadata.get("promotion_status", "") or "unreviewed").strip() or "unreviewed"
    top_level_authority = str(item.get("authority_level", "") or "").strip()
    if top_level_authority:
        metadata["authority_level"] = top_level_authority
    metadata["promotion_status"] = promotion_status
    authority_level = _derive_result_authority_level(source_type=source_type, metadata=metadata)
    metadata.setdefault("source_type", source_type)
    metadata.setdefault("authority_level", authority_level)
    return source_type, authority_level, promotion_status, metadata


def _open_existing_db(db_path: str) -> sqlite3.Connection:
    """打开现有的 KB SQLite，不走任何初始化写路径。"""
    return open_existing_knowledge_db(db_path)


def _open_existing_vector_store(vector_store_path: str, *, collection_name: str):
    """打开现有的 KB 向量集合，不创建新 collection。"""
    import chromadb

    client = chromadb.PersistentClient(path=vector_store_path)
    return client.get_collection(name=collection_name)


def search_private_knowledge_base(
    query: str,
    *,
    db_path: str = DEFAULT_KNOWLEDGE_BASE_DB_PATH,
    vector_store_path: str = DEFAULT_KNOWLEDGE_BASE_VECTOR_STORE_PATH,
    embedding_api_key: str,
    embedding_model: str = "Pro/BAAI/bge-m3",
    embedding_base_url: str = "https://api.siliconflow.cn/v1",
    top_k: int = 5,
    filters: dict | None = None,
    collection_name: str = DEFAULT_KNOWLEDGE_BASE_COLLECTION,
    open_db_fn=None,
    open_vector_store_fn=None,
    search_fn=None,
) -> dict:
    """执行私有知识库的只读语义搜索，并返回统一结果。"""
    normalized_query = str(query or "").strip()
    if not normalized_query:
        return {
            "status": "error",
            "query": "",
            "result_count": 0,
            "results": [],
            "error": "query_empty",
            "message": "搜索词不能为空。",
        }

    normalized_api_key = str(embedding_api_key or "").strip()
    if not normalized_api_key:
        return {
            "status": "disabled",
            "query": normalized_query,
            "result_count": 0,
            "results": [],
            "error": "embedding_api_key_missing",
            "message": "未配置私有知识库检索所需的 embedding API Key。",
        }

    normalized_db_path = str(Path(str(db_path or DEFAULT_KNOWLEDGE_BASE_DB_PATH)).expanduser())
    normalized_vector_store_path = str(
        Path(str(vector_store_path or DEFAULT_KNOWLEDGE_BASE_VECTOR_STORE_PATH)).expanduser()
    )
    if not Path(normalized_db_path).exists() or not Path(normalized_vector_store_path).exists():
        return {
            "status": "unavailable",
            "query": normalized_query,
            "result_count": 0,
            "results": [],
            "error": "knowledge_base_not_initialized",
            "message": "私有知识库尚未初始化，暂时无法检索。",
        }

    effective_filters = dict(filters or {}) or None
    effective_top_k = max(1, min(int(top_k or 5), 10))

    if search_fn is None:
        search_fn = search

    db_factory = open_db_fn or _open_existing_db
    vector_store_factory = open_vector_store_fn or _open_existing_vector_store
    conn = None
    try:
        conn = db_factory(normalized_db_path)
        collection = vector_store_factory(
            normalized_vector_store_path,
            collection_name=collection_name,
        )
        raw_results = list(
            search_fn(
                query=normalized_query,
                conn=conn,
                collection=collection,
                api_key=normalized_api_key,
                model=str(embedding_model or "Pro/BAAI/bge-m3"),
                base_url=str(embedding_base_url or "https://api.siliconflow.cn/v1"),
                top_k=effective_top_k,
                filters=effective_filters,
                read_only=True,
            )
            or []
        )
    except Exception:
        return {
            "status": "error",
            "query": normalized_query,
            "result_count": 0,
            "results": [],
            "error": "knowledge_base_query_failed",
            "message": "私有知识库查询失败。",
        }
    finally:
        if conn is not None:
            conn.close()

    normalized_results = [
        _normalize_search_result(item)
        for item in raw_results
    ]
    return {
        "status": "ok",
        "query": normalized_query,
        "search_mode": "vector_semantic",
        "diagnostics": {
            "search_mode": "vector_semantic",
            "zero_score_count": sum(1 for item in normalized_results if float(item.get("score", 0) or 0) <= 0),
            "low_relevance_count": sum(1 for item in normalized_results if item.get("relevance_label") == "low"),
            "scoring_note": "score comes from the vector backend; score=0 is treated as low relevance, not as a confident match.",
        },
        "result_count": len(normalized_results),
        "results": normalized_results,
    }


def _normalize_search_result(item: dict) -> dict:
    source_type, authority_level, promotion_status, metadata = _normalize_result_metadata(item)
    score = float(item.get("score", 0) or 0)
    title = str(item.get("title", "") or "")
    snippet = str(item.get("text", "") or "")
    quality_flags = _search_result_quality_flags(
        source_type=source_type,
        metadata=metadata,
        title=title,
        snippet=snippet,
    )
    return {
        "title": title,
        "document_id": str(item.get("document_id", "") or ""),
        "snippet": snippet,
        "score": score,
        "search_mode": "vector_semantic",
        "scoring_reason": "vector_similarity" if score > 0 else "zero_score_from_vector_backend_low_relevance",
        "relevance_label": "low" if score <= 0 or quality_flags else "normal",
        "data_quality_flags": quality_flags,
        "source_type": source_type,
        "authority_level": authority_level,
        "object_type": str(item.get("object_type", "") or ""),
        "source_refs": list(item.get("source_refs", []) or []),
        "promotion_status": promotion_status,
        "metadata": metadata,
    }


def _search_result_quality_flags(*, source_type: str, metadata: dict, title: str, snippet: str) -> list[str]:
    haystack = " ".join(
        [
            source_type,
            str(metadata.get("source_channel", "") or ""),
            str(metadata.get("source_type", "") or ""),
            title,
            snippet,
        ]
    ).lower()
    flags: list[str] = []
    if any(token in haystack for token in ("heartbeat", "test", "测试")):
        flags.append("possible_test_or_heartbeat_data")
    if "telegram" in haystack:
        flags.append("telegram_source")
    return flags
