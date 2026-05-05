"""语义搜索模块：基于向量相似度检索相关文档段落"""

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from knowledge_base.embedder import embed_query, resolve_embedding_runtime_settings
from knowledge_base.fts_index import (
    fts_search,
    search_knowledge_object_fts,
    search_knowledge_object_fts_readonly,
)
from knowledge_base.store import init_db, init_vector_store
from knowledge_base.store import (
    derive_document_authority_level,
    document_matches_filters,
    get_documents_by_ids,
    get_knowledge_objects_by_document_ids,
)

if TYPE_CHECKING:
    pass


@dataclass
class SearchDiagnostics:
    """检索诊断信息容器，让调用方能区分"没搜到"和"系统坏了"。

    用法：传入 search() / hybrid_search() 的 diagnostics 参数，
    检索完成后读取各字段判断系统状态。不传则不影响原有行为。
    """

    fts_status: str = "unknown"
    vector_status: str = "unknown"
    fts_error: str = ""
    vector_error: str = ""
    like_fallback_used: bool = False
    like_fallback_blocked: bool = False
    like_fallback_slow: bool = False
    like_fallback_elapsed_ms: float = 0.0
    vector_degraded_to_fts: bool = False
    warnings: list[str] = field(default_factory=list)


FILTER_OVERSAMPLE_FACTOR = 5
FILTER_MIN_CANDIDATES = 20
FILTER_MAX_CANDIDATES = 100
YOUTUBE_EVENT_SOURCE_TYPE = "youtube_video_brief"
YOUTUBE_EVENT_SOURCE_SKILL = "youtube-knowledge-intake"
HYBRID_SIMPLE_QUERY_LENGTH = 10
AUTHORITY_RERANK_BONUS = {
    "raw": 0.0,
    "compiled": 0.03,
    "formal": 0.08,
    "promoted": 0.06,
}


def search(
    query: str,
    conn,
    collection: Any,
    api_key: str,
    model: str = "Pro/BAAI/bge-m3",
    base_url: str = "https://api.siliconflow.cn/v1",
    top_k: int = 5,
    filters: dict | None = None,
    include_raw: bool = False,
    read_only: bool = False,
    diagnostics: SearchDiagnostics | None = None,
) -> list[dict]:
    """
    语义搜索：将查询文本向量化，在 ChromaDB 中找到最相关的段落。

    参数：
        query: 查询文本
        conn: SQLite 连接
        collection: ChromaDB 集合
        api_key: embedding provider API Key
        model: embedding 模型名称
        base_url: API 基础地址
        top_k: 返回最相关的前 K 条结果
        filters: 元数据过滤条件
        diagnostics: 可选诊断容器，传入后会被填充系统状态

    返回：
        结果列表，每项包含：
        - text: 段落文本
        - title: 所属文档标题
        - document_id: 所属文档 ID
        - score: 相关度分数（0-1，越高越相关）
    """
    print(f"[搜索] 正在搜索: {query}")

    # 将查询文本向量化
    query_embedding = embed_query(query, api_key=api_key, model=model, base_url=base_url)

    vector_results = _query_with_optional_filter_expansion(
        conn=conn,
        collection=collection,
        query_embedding=query_embedding,
        top_k=top_k,
        filters=filters,
        include_raw=include_raw,
    )
    if diagnostics is not None and diagnostics.vector_status == "unknown":
        diagnostics.vector_status = "ok"
    ckr_results = search_knowledge_objects(
        conn=conn,
        query=query,
        top_k=top_k,
        filters=filters,
        read_only=read_only,
        diagnostics=diagnostics,
    )
    search_results = _merge_search_surfaces(
        vector_results=vector_results,
        ckr_results=ckr_results,
    )
    if not search_results:
        print("[搜索] 未找到相关结果")
        return []
    search_results = _rerank_results(query=query, search_results=search_results)[:top_k]

    print(f"[搜索] 找到 {len(search_results)} 条结果")
    return search_results


def search_knowledge_objects(
    *,
    conn,
    query: str,
    top_k: int,
    filters: dict | None = None,
    read_only: bool = False,
    diagnostics: SearchDiagnostics | None = None,
) -> list[dict]:
    try:
        search_fn = search_knowledge_object_fts_readonly if read_only else search_knowledge_object_fts
        results = search_fn(conn, query, limit=max(top_k, top_k * 2), diagnostics=diagnostics)
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.fts_status = "error"
            diagnostics.fts_error = _sanitize_error(str(exc))
        # 不传 diagnostics 时让异常上抛，保持旧行为；
        # 传了 diagnostics 时记录错误并返回空，代表明确降级。
        if diagnostics is not None:
            return []
        raise
    # 只在下层没有标记 error/skip 时才标 ok
    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"
    if not filters:
        return results[:top_k]
    filtered_results = _apply_filters(results, filters)
    return filtered_results[:top_k]


def _query_with_optional_filter_expansion(
    conn,
    collection: Any,
    query_embedding: list[float],
    top_k: int,
    filters: dict | None,
    include_raw: bool,
) -> list[dict]:
    n_results = top_k
    if filters:
        n_results = max(top_k * FILTER_OVERSAMPLE_FACTOR, FILTER_MIN_CANDIDATES)

    while True:
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
        )

        search_results = _parse_query_results(results)
        if not search_results:
            print("[搜索] 未找到相关结果")
            return []

        enriched_results = _attach_document_metadata(conn, search_results, include_raw=include_raw)

        if not filters:
            return enriched_results[:top_k]

        filtered_results = _apply_filters(enriched_results, filters)
        if len(filtered_results) >= top_k:
            return filtered_results[:top_k]

        # 已经拿不到更多候选，或已到扩张上限，则返回当前过滤后的全部结果
        if len(search_results) < n_results or n_results >= FILTER_MAX_CANDIDATES:
            return filtered_results[:top_k]

        n_results = min(n_results * 2, FILTER_MAX_CANDIDATES)


def _merge_search_surfaces(*, vector_results: list[dict], ckr_results: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}

    for item in vector_results + ckr_results:
        key = _search_result_key(item)
        current = merged.get(key)
        if current is None:
            merged[key] = dict(item)
            continue
        if _lightweight_rerank_score(item=item, query_tokens=set()) > _lightweight_rerank_score(item=current, query_tokens=set()):
            merged[key] = dict(item)

    return list(merged.values())


def _search_result_key(item: dict) -> str:
    knowledge_id = str(item.get("knowledge_id", "") or (item.get("metadata") or {}).get("knowledge_id", "") or "").strip()
    if knowledge_id:
        return f"knowledge:{knowledge_id}"
    document_id = str(item.get("document_id", "") or "").strip()
    if document_id:
        return f"document:{document_id}:{int(item.get('chunk_index', 0) or 0)}"
    title = str(item.get("title", "") or "").strip()
    object_type = str(item.get("object_type", "") or "").strip()
    return f"fallback:{object_type}:{title}"


def _parse_query_results(results: dict) -> list[dict]:
    if not results["ids"] or not results["ids"][0]:
        return []

    search_results = []
    ids = results["ids"][0]
    documents = results["documents"][0]
    metadatas = results["metadatas"][0]
    distances = results["distances"][0]

    for i in range(len(ids)):
        score = max(0.0, 1.0 - distances[i])
        metadata = dict(metadatas[i] or {})
        search_results.append({
            "text": documents[i],
            "title": metadata.get("title", ""),
            "document_id": metadata.get("document_id", ""),
            "chunk_index": metadata.get("chunk_index", 0),
            "score": round(score, 4),
            "metadata": metadata,
            "source_type": metadata.get("source_type", ""),
            "authority_level": metadata.get("authority_level", ""),
            "object_type": metadata.get("object_type", ""),
            "source_refs": metadata.get("source_refs", []),
        })

    return search_results


def _attach_document_metadata(conn, search_results: list[dict], *, include_raw: bool) -> list[dict]:
    documents_by_id = get_documents_by_ids(
        conn,
        [
            item.get("document_id", "")
            for item in search_results
            if not str((item.get("metadata") or {}).get("knowledge_id", "") or "").strip()
        ],
    )
    knowledge_objects_by_document_id = get_knowledge_objects_by_document_ids(
        conn,
        [
            item.get("document_id", "")
            for item in search_results
            if not str((item.get("metadata") or {}).get("knowledge_id", "") or "").strip()
        ],
    )
    enriched_results = []
    for item in search_results:
        item_metadata = dict(item.get("metadata", {}) or {})
        knowledge_id = str(item_metadata.get("knowledge_id", "") or "").strip()
        if knowledge_id:
            enriched_results.append({
                **item,
                "document_id": "",
                "source_type": str(item.get("source_type", "") or "canonical_knowledge"),
                "authority_level": str(item.get("authority_level", "") or ""),
                "object_type": str(item.get("object_type", "") or ""),
                "source_refs": list(item.get("source_refs", []) or []),
                "metadata": item_metadata,
            })
            continue
        doc = documents_by_id.get(item.get("document_id", ""), {})
        knowledge_object = knowledge_objects_by_document_id.get(item.get("document_id", ""), {})
        if knowledge_object:
            merged_metadata = {
                **dict(doc.get("metadata", {}) or {}),
                **item_metadata,
                "knowledge_id": str(knowledge_object.get("id", "") or "").strip(),
                "source_document_id": str(item.get("document_id", "") or "").strip(),
                "source_document_source_type": str(doc.get("source_type", "") or "").strip(),
            }
            primary_topic = str(knowledge_object.get("primary_topic", "") or "").strip()
            if primary_topic:
                merged_metadata["primary_topic"] = primary_topic
            enriched_results.append({
                **item,
                "title": str(knowledge_object.get("title", "") or item.get("title", "") or ""),
                "document_id": "",
                "source_type": "canonical_knowledge",
                "authority_level": str(knowledge_object.get("authority_level", "") or "").strip() or derive_document_authority_level(doc),
                "object_type": str(knowledge_object.get("object_type", "") or "").strip(),
                "source_refs": list(knowledge_object.get("source_refs", []) or []),
                "metadata": merged_metadata,
            })
            continue
        if _should_drop_unowned_document_result(item=item, doc=doc, include_raw=include_raw):
            continue
        authority_level = str(knowledge_object.get("authority_level", "") or "").strip() or derive_document_authority_level(doc)
        enriched_results.append({
            **item,
            "source_type": str(doc.get("source_type", "") or ""),
            "authority_level": authority_level,
            "object_type": str(knowledge_object.get("object_type", "") or ""),
            "source_refs": list(knowledge_object.get("source_refs", []) or []),
            "metadata": {
                **dict(doc.get("metadata", {}) or {}),
                **item_metadata,
            },
        })
    return enriched_results


def _should_drop_unowned_document_result(*, item: dict, doc: dict, include_raw: bool) -> bool:
    if include_raw:
        return False
    return True


def _apply_filters(search_results: list[dict], filters: dict) -> list[dict]:
    filtered_results = []
    for item in search_results:
        metadata = dict(item.get("metadata", {}) or {})
        if str(item.get("authority_level", "") or "").strip():
            metadata["authority_level"] = str(item.get("authority_level", "") or "").strip()
        if str(item.get("object_type", "") or "").strip():
            metadata["object_type"] = str(item.get("object_type", "") or "").strip()
        doc = {
            "source_type": (
                metadata.get("source_document_source_type")
                if str(item.get("source_type", "") or "").strip() == "canonical_knowledge"
                and str(metadata.get("source_document_source_type", "") or "").strip()
                else item.get("source_type", "")
            ),
            "metadata": metadata,
        }
        if not document_matches_filters(doc, filters):
            continue
        filtered_results.append(item)
    return _rank_filtered_results(filtered_results, filters)


def _rank_filtered_results(search_results: list[dict], filters: dict) -> list[dict]:
    if not _should_apply_youtube_event_bias(filters):
        return search_results
    return sorted(
        search_results,
        key=lambda item: (_youtube_event_rank_score(item), float(item.get("score", 0.0) or 0.0)),
        reverse=True,
    )


def _should_apply_youtube_event_bias(filters: dict) -> bool:
    return any(
        [
            filters.get("source_type") == YOUTUBE_EVENT_SOURCE_TYPE,
            filters.get("source_skill") == YOUTUBE_EVENT_SOURCE_SKILL,
            filters.get("time_sensitivity") is not None,
            filters.get("event_entity") is not None,
            filters.get("has_event_signal") is not None,
        ]
    )


def _youtube_event_rank_score(item: dict) -> float:
    metadata = item.get("metadata", {}) or {}
    score = float(item.get("score", 0.0) or 0.0)
    time_sensitivity = str(metadata.get("time_sensitivity", "") or "").strip().lower()
    if time_sensitivity == "breaking":
        score += 0.18
    elif time_sensitivity == "timely":
        score += 0.12
    elif time_sensitivity == "evergreen":
        score -= 0.03

    if str(metadata.get("event_signal_summary", "") or "").strip():
        score += 0.08

    event_entities = metadata.get("event_entities") or []
    if isinstance(event_entities, str):
        event_entities = [event_entities]
    if any(str(entity or "").strip() for entity in event_entities):
        score += 0.05

    return score


def hybrid_search(
    db_path: str,
    chroma_path: str,
    query: str,
    top_k: int = 10,
    vector_weight: float = 0.6,
    diagnostics: SearchDiagnostics | None = None,
) -> list[dict]:
    """混合检索：短关键词优先 FTS，其他查询合并 FTS 与向量结果。"""
    limit = max(1, int(top_k))
    fts_results = fts_search(db_path, query, limit=max(limit, limit * 2), diagnostics=diagnostics)
    # 只在下层没有标记 error 时标 ok
    if diagnostics is not None and diagnostics.fts_status == "unknown":
        diagnostics.fts_status = "ok"
    if _is_simple_keyword_query(query):
        return _rerank_results(
            query=query,
            search_results=[
            {**item, "sources": ["fts"]}
            for item in fts_results[:limit]
            ],
        )[:limit]

    vector_results = _vector_search(db_path, chroma_path, query, top_k=max(limit, limit * 2), diagnostics=diagnostics)
    # 只在下层没有标记 error 时标 ok
    if diagnostics is not None and diagnostics.vector_status == "unknown" and not diagnostics.vector_degraded_to_fts:
        diagnostics.vector_status = "ok"
    merged_results = _merge_hybrid_results(
        fts_results=fts_results,
        vector_results=vector_results,
        top_k=limit,
        vector_weight=vector_weight,
    )
    return _rerank_results(query=query, search_results=merged_results)[:limit]


def _vector_search(db_path: str, chroma_path: str, query: str, top_k: int, *, diagnostics: SearchDiagnostics | None = None) -> list[dict]:
    try:
        from knowledge_base.config import load_config
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.vector_status = "error"
            diagnostics.vector_error = _sanitize_error(str(exc))
            diagnostics.vector_degraded_to_fts = True
            print(f"[搜索] 警告：向量检索配置不可用，回退到 FTS5 - {exc}")
            return []
        # 不传 diagnostics 时让异常上抛，保持旧行为
        raise

    try:
        config = load_config()
        conn = init_db(db_path)
        try:
            collection = init_vector_store(chroma_path)
            embedding_settings = resolve_embedding_runtime_settings(config)
            return search(
                query=query,
                conn=conn,
                collection=collection,
                api_key=embedding_settings["api_key"],
                model=embedding_settings["model"],
                base_url=embedding_settings["base_url"],
                top_k=top_k,
                include_raw=True,
            )
        finally:
            conn.close()
    except Exception as exc:
        if diagnostics is not None:
            diagnostics.vector_status = "error"
            diagnostics.vector_error = _sanitize_error(str(exc))
            diagnostics.vector_degraded_to_fts = True
            print(f"[搜索] 警告：向量检索失败，回退到 FTS5 - {exc}")
            return []
        # 不传 diagnostics 时让异常上抛，保持旧行为
        raise


def _is_simple_keyword_query(query: str) -> bool:
    normalized = str(query or "").strip()
    if not normalized:
        return True
    if len(normalized) >= HYBRID_SIMPLE_QUERY_LENGTH:
        return False
    return len(normalized.split()) <= 3


def _merge_hybrid_results(
    *,
    fts_results: list[dict],
    vector_results: list[dict],
    top_k: int,
    vector_weight: float,
) -> list[dict]:
    vector_weight = min(max(float(vector_weight), 0.0), 1.0)
    fts_weight = 1.0 - vector_weight
    merged: dict[str, dict] = {}

    for item in fts_results:
        key = _search_result_key(item)
        if key.startswith("fallback:"):
            continue
        merged[key] = {
            **item,
            "fts_score": float(item.get("score", 0.0) or 0.0),
            "vector_score": 0.0,
            "sources": ["fts"],
        }

    for item in vector_results:
        key = _search_result_key(item)
        if key.startswith("fallback:"):
            continue
        current = merged.get(key)
        if current is None:
            merged[key] = {
                **item,
                "fts_score": 0.0,
                "vector_score": float(item.get("score", 0.0) or 0.0),
                "sources": ["vector"],
            }
            continue
        current["vector_score"] = float(item.get("score", 0.0) or 0.0)
        if "vector" not in current["sources"]:
            current["sources"].append("vector")

    ranked = []
    for item in merged.values():
        score = (item["fts_score"] * fts_weight) + (item["vector_score"] * vector_weight)
        ranked.append(
            {
                **item,
                "score": round(score, 4),
            }
        )

    return sorted(
        ranked,
        key=lambda item: (
            float(item.get("score", 0.0) or 0.0),
            float(item.get("vector_score", 0.0) or 0.0),
            float(item.get("fts_score", 0.0) or 0.0),
        ),
        reverse=True,
    )[:top_k]


def _rerank_results(*, query: str, search_results: list[dict]) -> list[dict]:
    if len(search_results) <= 1:
        return search_results

    query_tokens = _tokenize_text(query)
    if not query_tokens and not any(str(item.get("authority_level", "") or "").strip() for item in search_results):
        return search_results

    return sorted(
        search_results,
        key=lambda item: (
            _lightweight_rerank_score(item=item, query_tokens=query_tokens),
            float(item.get("score", 0.0) or 0.0),
            float(item.get("vector_score", 0.0) or 0.0),
            float(item.get("fts_score", 0.0) or 0.0),
        ),
        reverse=True,
    )


def _lightweight_rerank_score(*, item: dict, query_tokens: set[str]) -> float:
    score = float(item.get("score", 0.0) or 0.0)
    authority_level = str(item.get("authority_level", "") or "").strip().lower()
    score += AUTHORITY_RERANK_BONUS.get(authority_level, 0.0)
    if str(item.get("source_type", "") or "").strip() == "canonical_knowledge":
        score += 0.18

    if not query_tokens:
        return round(score, 6)

    title_tokens = _tokenize_text(str(item.get("title", "") or ""))
    text_tokens = _tokenize_text(str(item.get("text", "") or ""))
    score += len(query_tokens & title_tokens) * 0.08
    score += len(query_tokens & text_tokens) * 0.02
    return round(score, 6)


def _tokenize_text(value: str) -> set[str]:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return set()
    tokens = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", normalized)
    return {token for token in tokens if token}


_SENSITIVE_PATTERNS = re.compile(
    r"(api[_-]?key|token|secret|password|credential)[\s:=]+[^\s,;]+",
    re.IGNORECASE,
)


def _sanitize_error(msg: str, max_length: int = 300) -> str:
    """去除错误消息中的密钥等敏感信息，截断过长消息。"""
    sanitized = _SENSITIVE_PATTERNS.sub(r"\1=***", msg)
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length] + "..."
    return sanitized


def retrieval_health_status(diag: SearchDiagnostics) -> str:
    """根据 diagnostics 判定检索健康状态。

    返回值：
        "healthy"   — FTS 和 vector 都正常
        "attention" — LIKE fallback 被触发或慢查询，但没有硬错误
        "blocked"   — LIKE fallback 被拒绝
        "degraded"  — vector 降级到 FTS
        "unavailable" — FTS 或 vector 出错
    """
    has_fts_error = diag.fts_status == "error"
    has_vector_error = diag.vector_status == "error"
    if has_fts_error and has_vector_error:
        return "unavailable"
    if has_fts_error or has_vector_error:
        return "degraded"
    if diag.like_fallback_blocked:
        return "blocked"
    if diag.vector_degraded_to_fts:
        return "degraded"
    if diag.like_fallback_used or diag.like_fallback_slow:
        return "attention"
    if diag.fts_status == "unknown" or diag.vector_status == "unknown":
        return "unknown"
    return "healthy"


def format_diagnostics_summary(diag: SearchDiagnostics) -> str:
    """将 diagnostics 格式化为 CLI 可读的单行摘要。

    只在有异常时输出内容；全部正常时返回空字符串。
    """
    status = retrieval_health_status(diag)
    if status in {"healthy", "unknown"}:
        return ""

    parts: list[str] = []
    parts.append(f"[检索诊断] 状态: {status}")

    if diag.fts_status == "error":
        parts.append(f"FTS错误: {diag.fts_error}")
    if diag.vector_status == "error":
        parts.append(f"向量错误: {diag.vector_error}")
    if diag.vector_degraded_to_fts:
        parts.append("向量检索已降级到 FTS")
    if diag.like_fallback_used:
        parts.append("LIKE兜底已使用")
    if diag.like_fallback_blocked:
        parts.append("LIKE兜底被拒绝")
    if diag.like_fallback_slow:
        parts.append(f"LIKE兜底慢查询: {diag.like_fallback_elapsed_ms:.0f}ms")
    if diag.warnings:
        parts.append(f"警告: {'; '.join(diag.warnings)}")

    return " | ".join(parts)
