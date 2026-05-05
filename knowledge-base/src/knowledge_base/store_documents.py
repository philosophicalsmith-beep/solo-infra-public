"""知识库存储：documents 与 formal knowledge 领域逻辑。"""

import json
import sqlite3
import uuid
from datetime import datetime
from importlib import import_module
from pathlib import Path
from typing import Any

from knowledge_base.store_common import _row_to_dict

FORMAL_KNOWLEDGE_SOURCE_TYPES = frozenset({"wiki_compiled", "topic_research_report", "topic_research"})

FORMAL_KNOWLEDGE_ACCEPT_STATUSES = frozenset({"published", "formalized", "promoted", "accepted"})



def _resolve_archive_document():

    return import_module("knowledge_base.store")._archive_document



def save_document(
    conn: sqlite3.Connection,
    collection: Any,
    doc: dict,
    chunks: list[str],
    embeddings: list[list[float]],
    archive_path: str = "",
    original_content: str = "",
) -> str:
    """
    保存文档：写入 SQLite 元数据 + ChromaDB 向量 + NAS 归档。

    参数：
        conn: SQLite 连接
        collection: ChromaDB 集合
        doc: 文档元数据字典，包含 title, url, source_type, content_hash, tags, metadata
        chunks: 文本分块列表
        embeddings: 对应的向量列表
        archive_path: NAS 归档目录（为空则跳过归档）
        original_content: 原始文档内容（用于归档）

    返回：
        文档 ID（UUID）
    """
    doc_id = str(uuid.uuid4())
    now = datetime.now().astimezone().isoformat()
    tags_json = json.dumps(doc.get("tags", []), ensure_ascii=False)
    metadata_json = json.dumps(doc.get("metadata", {}), ensure_ascii=False)

    archive_file: Path | None = None
    vector_write_started = bool(chunks and embeddings)

    try:
        # 先完成外部副作用，确保 SQLite 不会先暴露半成功文档。
        if vector_write_started:
            chunk_ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]
            metadatas = [
                {
                    "document_id": doc_id,
                    "title": doc["title"],
                    "chunk_index": i,
                }
                for i in range(len(chunks))
            ]
            collection.add(
                ids=chunk_ids,
                embeddings=embeddings,
                documents=chunks,
                metadatas=metadatas,
            )

        if archive_path and original_content:
            archive_file = _resolve_archive_document()(archive_path, doc_id, original_content, doc.get("url", ""))

        conn.execute(
            """
            INSERT INTO documents (
                id, title, url, source_type, content_hash, tags, metadata_json, chunk_count, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                doc["title"],
                doc.get("url", ""),
                doc["source_type"],
                doc["content_hash"],
                tags_json,
                metadata_json,
                len(chunks),
                now,
            ),
        )
        # A1: 同步写入正文副表供 FTS 全文检索
        if original_content:
            conn.execute(
                "INSERT OR REPLACE INTO documents_body (document_id, body) VALUES (?, ?)",
                (doc_id, str(original_content or "")),
            )
        conn.commit()
    except Exception:
        _cleanup_failed_save(
            conn=conn,
            collection=collection,
            doc_id=doc_id,
            archive_file=archive_file,
            cleanup_vectors=vector_write_started,
        )
        raise

    print(f"[存储] 文档已保存: {doc['title']} | ID: {doc_id} | 分块数: {len(chunks)}")
    return doc_id

def document_exists(conn: sqlite3.Connection, url: str | None = None, content_hash: str | None = None) -> bool:
    """
    检查文档是否已存在（去重）。

    参数：
        conn: SQLite 连接
        url: 按 URL 检查（可选）
        content_hash: 按内容哈希检查（可选）

    返回：
        True 表示已存在
    """
    if url:
        cursor = conn.execute("SELECT 1 FROM documents WHERE url = ? LIMIT 1", (url,))
        if cursor.fetchone():
            return True

    if content_hash:
        cursor = conn.execute("SELECT 1 FROM documents WHERE content_hash = ? LIMIT 1", (content_hash,))
        if cursor.fetchone():
            return True

    return False

def get_document(conn: sqlite3.Connection, doc_id: str) -> dict | None:
    """
    查询单个文档的元数据。

    参数：
        conn: SQLite 连接
        doc_id: 文档 ID

    返回：
        文档元数据字典，不存在则返回 None
    """
    cursor = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
    row = cursor.fetchone()
    if not row:
        return None

    return _row_to_dict(row)

def delete_document(
    conn: sqlite3.Connection,
    collection: Any,
    doc_id: str,
    *,
    archive_path: str = "",
    delete_archive: bool = False,
) -> dict:
    """Delete one document from SQLite and Chroma, optionally removing archived markdown."""
    document = get_document(conn, doc_id)
    if not document:
        return {"deleted": False, "archive_deleted": False}

    chunk_ids: list[str] = []
    try:
        result = collection.get(where={"document_id": doc_id}, include=[])
        chunk_ids = list(result.get("ids", []) or [])
    except Exception:
        chunk_ids = []

    if chunk_ids:
        collection.delete(ids=chunk_ids)
    else:
        try:
            collection.delete(where={"document_id": doc_id})
        except Exception:
            pass

    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    conn.commit()

    archive_deleted = False
    if delete_archive and archive_path:
        archive_root = Path(archive_path).expanduser()
        for file_path in sorted(archive_root.glob(f"**/{doc_id}.md")):
            file_path.unlink(missing_ok=True)
            archive_deleted = True

    return {"deleted": True, "archive_deleted": archive_deleted}

def get_documents_by_ids(conn: sqlite3.Connection, doc_ids: list[str]) -> dict[str, dict]:
    """
    按文档 ID 批量查询元数据。

    参数：
        conn: SQLite 连接
        doc_ids: 文档 ID 列表

    返回：
        以文档 ID 为键的元数据字典
    """
    normalized_ids = [str(doc_id).strip() for doc_id in doc_ids if str(doc_id).strip()]
    if not normalized_ids:
        return {}

    placeholders = ",".join("?" for _ in normalized_ids)
    cursor = conn.execute(
        f"SELECT * FROM documents WHERE id IN ({placeholders})",
        normalized_ids,
    )
    return {
        row["id"]: _row_to_dict(row)
        for row in cursor.fetchall()
    }

def list_documents(conn: sqlite3.Connection, limit: int = 20, filters: dict | None = None) -> list[dict]:
    """
    列出最近导入的文档（按时间倒序）。

    参数：
        conn: SQLite 连接
        limit: 最大返回数量
        filters: 元数据过滤条件

    返回：
        文档元数据列表
    """
    cursor = conn.execute("SELECT * FROM documents ORDER BY created_at DESC")
    docs: list[dict] = []
    for row in cursor.fetchall():
        doc = _row_to_dict(row)
        if not _matches_filters(doc, filters or {}):
            continue
        docs.append(doc)
        if len(docs) >= limit:
            break
    return docs

def list_all_documents(conn: sqlite3.Connection, filters: dict | None = None) -> list[dict]:
    """
    列出所有匹配过滤条件的文档（按时间倒序）。

    参数：
        conn: SQLite 连接
        filters: 元数据过滤条件

    返回：
        文档元数据列表
    """
    cursor = conn.execute("SELECT * FROM documents ORDER BY created_at DESC")
    docs: list[dict] = []
    for row in cursor.fetchall():
        doc = _row_to_dict(row)
        if not _matches_filters(doc, filters or {}):
            continue
        docs.append(doc)
    return docs

def update_document_chunk_count(conn: sqlite3.Connection, doc_id: str, chunk_count: int) -> None:
    """更新文档的 chunk_count，用于向量重建后的元数据修正。"""
    conn.execute(
        "UPDATE documents SET chunk_count = ? WHERE id = ?",
        (chunk_count, doc_id),
    )
    conn.commit()

def document_matches_filters(doc: dict, filters: dict | None) -> bool:
    """对外暴露统一的 metadata 过滤逻辑。"""
    return _matches_filters(doc, filters or {})

def derive_document_authority_level(doc: dict) -> str:
    metadata = doc.get("metadata", {}) or {}
    normalized_authority = str(metadata.get("authority_level", "") or "").strip()
    if normalized_authority:
        return normalized_authority

    formal_status = str(metadata.get("formal_knowledge_status", "") or "").strip()
    if formal_status == "accepted" or str(metadata.get("formal_promoted_at", "") or "").strip():
        return "promoted"

    source_type = str(doc.get("source_type", "") or "").strip()
    if source_type == "wiki_compiled":
        return "compiled"

    return "raw"

def derive_formal_knowledge_status(doc: dict) -> str:
    metadata = doc.get("metadata", {}) or {}
    explicit = str(metadata.get("formal_knowledge_status", "") or "").strip()
    if explicit:
        return explicit

    source_type = str(doc.get("source_type", "") or "").strip()
    if source_type not in FORMAL_KNOWLEDGE_SOURCE_TYPES:
        return "not_applicable"

    if str(metadata.get("authority_level", "") or "").strip() == "promoted" or str(metadata.get("formal_promoted_at", "") or "").strip():
        return "accepted"
    return "pending_review"

def list_formal_knowledge_candidates(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    docs = list_all_documents(conn)
    candidates: list[dict] = []
    for doc in docs:
        source_type = str(doc.get("source_type", "") or "").strip()
        if source_type not in FORMAL_KNOWLEDGE_SOURCE_TYPES:
            continue
        metadata = dict(doc.get("metadata", {}) or {})
        item = dict(doc)
        item["metadata"] = metadata
        item["authority_level"] = derive_document_authority_level(item)
        item["formal_knowledge_status"] = derive_formal_knowledge_status(item)
        item["recommended_decision"] = _derive_formal_knowledge_recommended_decision(item)
        candidates.append(item)

    candidates.sort(
        key=lambda item: (
            _formal_knowledge_status_priority(str(item.get("formal_knowledge_status", "") or "")),
            str(item.get("created_at", "") or ""),
        ),
        reverse=False,
    )
    return candidates[: max(int(limit or 20), 1)]

def apply_formal_knowledge_decision(
    conn: sqlite3.Connection,
    document_id: str,
    *,
    decision: str,
    reviewed_by: str,
    review_note: str = "",
    now: datetime | None = None,
) -> dict:
    doc = get_document(conn, document_id)
    if doc is None:
        raise ValueError(f"document not found: {document_id}")

    source_type = str(doc.get("source_type", "") or "").strip()
    if source_type not in FORMAL_KNOWLEDGE_SOURCE_TYPES:
        raise ValueError(f"document is not a formal knowledge candidate: {document_id}")

    normalized_decision = str(decision or "").strip().lower()
    if normalized_decision not in {"accept", "reject"}:
        raise ValueError(f"unsupported formal knowledge decision: {decision}")

    reviewed_at = (now or datetime.now().astimezone()).replace(microsecond=0).isoformat()
    metadata = dict(doc.get("metadata", {}) or {})
    metadata["formal_knowledge_status"] = "accepted" if normalized_decision == "accept" else "rejected"
    metadata["formal_reviewed_at"] = reviewed_at
    metadata["formal_reviewed_by"] = str(reviewed_by or "").strip()
    metadata["formal_review_note"] = str(review_note or "").strip()

    if normalized_decision == "accept":
        metadata["formal_promoted_at"] = reviewed_at
        metadata["authority_level"] = "promoted"
        if not str(metadata.get("promotion_status", "") or "").strip():
            metadata["promotion_status"] = "promoted"
    else:
        metadata.pop("formal_promoted_at", None)
        if str(metadata.get("authority_level", "") or "").strip() == "promoted":
            metadata["authority_level"] = "compiled" if source_type == "wiki_compiled" else "raw"

    _update_document_metadata(conn, document_id=document_id, metadata=metadata)

    updated = get_document(conn, document_id) or doc
    updated["authority_level"] = derive_document_authority_level(updated)
    updated["formal_knowledge_status"] = derive_formal_knowledge_status(updated)
    updated["recommended_decision"] = _derive_formal_knowledge_recommended_decision(updated)
    return updated

def _matches_filters(doc: dict, filters: dict) -> bool:
    if not filters:
        return True

    metadata = doc.get("metadata", {}) or {}
    tags = set(doc.get("tags", []) or [])

    source_type = filters.get("source_type")
    if source_type and doc.get("source_type") != source_type:
        return False

    source_skill = filters.get("source_skill")
    if source_skill and metadata.get("source_skill") != source_skill:
        return False

    archive_reason = filters.get("archive_reason")
    if archive_reason and metadata.get("archive_reason") != archive_reason:
        return False

    promotion_status = filters.get("promotion_status")
    if promotion_status and metadata.get("promotion_status") != promotion_status:
        return False

    authority_level = filters.get("authority_level")
    if authority_level and derive_document_authority_level(doc) != authority_level:
        return False

    run_id = filters.get("run_id")
    if run_id and metadata.get("run_id") != run_id:
        return False

    tag = filters.get("tag")
    if tag and tag not in tags:
        return False

    ai_category = filters.get("ai_category")
    if ai_category and metadata.get("ai_category") != ai_category:
        return False

    channel_name = filters.get("channel_name")
    if channel_name and metadata.get("channel_name") != channel_name:
        return False

    video_id = filters.get("video_id")
    if video_id and metadata.get("video_id") != video_id:
        return False

    time_sensitivity = filters.get("time_sensitivity")
    if time_sensitivity and metadata.get("time_sensitivity") != time_sensitivity:
        return False

    event_entity = filters.get("event_entity")
    if event_entity:
        entities = metadata.get("event_entities") or []
        if isinstance(entities, str):
            entities = [entities]
        if event_entity not in entities:
            return False

    has_event_signal = filters.get("has_event_signal")
    if has_event_signal is not None:
        has_signal = bool(str(metadata.get("event_signal_summary", "") or "").strip()) or bool(metadata.get("event_entities"))
        if bool(has_event_signal) != has_signal:
            return False

    brief_generation_mode = filters.get("brief_generation_mode")
    if brief_generation_mode and metadata.get("brief_generation_mode") != brief_generation_mode:
        return False

    brief_fallback_reason = filters.get("brief_fallback_reason")
    if brief_fallback_reason and metadata.get("brief_fallback_reason") != brief_fallback_reason:
        return False

    qwen_model = filters.get("qwen_model")
    if qwen_model and metadata.get("qwen_model") != qwen_model:
        return False

    min_learning_value = filters.get("min_learning_value")
    if min_learning_value is not None:
        try:
            learning_value = int(metadata.get("learning_value", 0))
        except (TypeError, ValueError):
            learning_value = 0
        if learning_value < int(min_learning_value):
            return False

    min_archive_value = filters.get("min_archive_value")
    if min_archive_value is not None:
        try:
            archive_value = int(metadata.get("archive_value", 0))
        except (TypeError, ValueError):
            archive_value = 0
        if archive_value < int(min_archive_value):
            return False

    min_score = filters.get("min_score")
    if min_score is not None:
        try:
            score = int(metadata.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        if score < int(min_score):
            return False

    return True

def _update_document_metadata(conn: sqlite3.Connection, *, document_id: str, metadata: dict) -> None:
    # Caller owns the transaction boundary so multi-document decisions can roll back atomically.
    conn.execute(
        "UPDATE documents SET metadata_json = ? WHERE id = ?",
        (json.dumps(metadata, ensure_ascii=False, sort_keys=True), document_id),
    )

def _derive_formal_knowledge_recommended_decision(doc: dict) -> str:
    status = derive_formal_knowledge_status(doc)
    if status in {"accepted", "rejected"}:
        return "keep"

    metadata = doc.get("metadata", {}) or {}
    promotion_status = str(metadata.get("promotion_status", "") or "").strip()
    source_type = str(doc.get("source_type", "") or "").strip()
    if source_type == "wiki_compiled" and promotion_status in FORMAL_KNOWLEDGE_ACCEPT_STATUSES:
        return "accept"
    if source_type == "topic_research_report" and promotion_status in FORMAL_KNOWLEDGE_ACCEPT_STATUSES:
        return "accept"
    return "review_manually"

def _formal_knowledge_status_priority(status: str) -> int:
    return {
        "pending_review": 0,
        "rejected": 1,
        "accepted": 2,
        "not_applicable": 99,
    }.get(status, 50)

def _archive_document(archive_path: str, doc_id: str, content: str, url: str) -> Path:
    """
    将原始文档归档到 NAS。

    参数：
        archive_path: 归档根目录
        doc_id: 文档 ID
        content: 原始文档内容
        url: 文档来源 URL
    """
    now = datetime.now().astimezone()
    # 按年月分目录
    sub_dir = Path(archive_path) / now.strftime("%Y") / now.strftime("%m")
    sub_dir.mkdir(parents=True, exist_ok=True)

    # 保存为 .md 文件
    file_path = sub_dir / f"{doc_id}.md"
    header = f"---\nurl: {url}\narchived_at: {now.isoformat()}\n---\n\n"
    try:
        file_path.write_text(header + content, encoding="utf-8")
    except Exception:
        file_path.unlink(missing_ok=True)
        raise

    print(f"[存储] 原始文档已归档: {file_path}")
    return file_path

def _cleanup_failed_save(
    conn: sqlite3.Connection,
    collection: Any,
    doc_id: str,
    archive_file: Path | None,
    cleanup_vectors: bool,
) -> None:
    """清理保存失败时已经落下的副作用，避免遗留半成功状态。"""
    try:
        conn.rollback()
    except sqlite3.Error:
        pass

    try:
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
    except sqlite3.Error as exc:
        print(f"[存储] 警告：清理 SQLite 元数据失败 - {exc}")
        try:
            conn.rollback()
        except sqlite3.Error:
            pass

    if cleanup_vectors:
        try:
            collection.delete(where={"document_id": doc_id})
        except Exception as exc:
            print(f"[存储] 警告：清理向量副作用失败 - {exc}")

    if archive_file:
        try:
            archive_file.unlink(missing_ok=True)
        except OSError as exc:
            print(f"[存储] 警告：清理归档副作用失败 - {exc}")

__all__ = ['FORMAL_KNOWLEDGE_SOURCE_TYPES', 'FORMAL_KNOWLEDGE_ACCEPT_STATUSES', 'save_document', 'document_exists', 'get_document', 'delete_document', 'get_documents_by_ids', 'list_documents', 'list_all_documents', 'update_document_chunk_count', 'document_matches_filters', 'derive_document_authority_level', 'derive_formal_knowledge_status', 'list_formal_knowledge_candidates', 'apply_formal_knowledge_decision', '_matches_filters', '_update_document_metadata', '_derive_formal_knowledge_recommended_decision', '_formal_knowledge_status_priority', '_archive_document', '_cleanup_failed_save']
