"""Repair missing or incomplete Chroma vectors from archived source documents."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import sqlite3

from knowledge_base.chunker import chunk_text
from knowledge_base.embedder import embed_texts, resolve_embedding_runtime_settings
from knowledge_base.staging_import import parse_staging_markdown
from knowledge_base.store import list_documents, update_document_chunk_count


def repair_stored_vectors(
    conn: sqlite3.Connection,
    collection: Any,
    config: dict,
    doc_id: str | None = None,
    limit: int = 20,
    dry_run: bool = False,
) -> dict:
    """Repair documents whose vector chunks are missing or incomplete."""
    candidates = list_documents_missing_vectors(
        conn=conn,
        collection=collection,
        limit=limit,
        doc_id=doc_id,
    )
    if not candidates:
        print("[Repair] 未发现缺失向量的文档。")
        return {"scanned": 0, "repaired": 0, "failed": 0, "skipped": 0}

    repaired = 0
    failed = 0
    skipped = 0

    for candidate in candidates:
        archive_file = find_archived_document_file(
            config.get("archive_documents_path", ""),
            candidate["id"],
        )
        if not archive_file:
            print(f"[Repair] 缺少原文归档，跳过: {candidate['id']}")
            skipped += 1
            continue

        if dry_run:
            print(f"[Repair] dry-run | 将重建: {candidate['id']} -> {archive_file}")
            skipped += 1
            continue

        try:
            _repair_one_document(
                conn=conn,
                collection=collection,
                config=config,
                candidate=candidate,
                archive_file=archive_file,
            )
            repaired += 1
        except Exception as exc:
            print(f"[Repair] 重建失败: {candidate['id']} - {exc}")
            failed += 1

    print(
        "[Repair] 向量修复完成 | "
        f"扫描: {len(candidates)} | 修复: {repaired} | 跳过: {skipped} | 失败: {failed}"
    )
    return {"scanned": len(candidates), "repaired": repaired, "failed": failed, "skipped": skipped}


def list_documents_missing_vectors(
    conn: sqlite3.Connection,
    collection: Any,
    limit: int = 20,
    doc_id: str | None = None,
) -> list[dict]:
    """Return documents whose stored chunk_count is greater than current vector count."""
    docs = [get_document_by_id(conn, doc_id)] if doc_id else list_documents(conn, limit=100000)
    missing: list[dict] = []

    for doc in docs:
        if not doc:
            continue
        expected_chunks = int(doc.get("chunk_count", 0) or 0)
        if expected_chunks <= 0:
            continue
        current_chunks = get_vector_chunk_count(collection, doc["id"])
        if current_chunks >= expected_chunks:
            continue
        missing.append({**doc, "vector_chunk_count": current_chunks})
        if len(missing) >= limit:
            break

    return missing


def get_vector_chunk_count(collection: Any, doc_id: str) -> int:
    """Count existing vector chunks for a document in Chroma."""
    result = collection.get(where={"document_id": doc_id}, include=[])
    ids = result.get("ids", []) if result else []
    if ids and isinstance(ids[0], list):
        ids = ids[0]
    return len(ids)


def find_archived_document_file(archive_documents_path: str, doc_id: str) -> Path | None:
    """Find archived markdown by doc_id under year/month subdirectories."""
    if not archive_documents_path:
        return None

    archive_root = Path(archive_documents_path).expanduser()
    if not archive_root.exists():
        return None

    matches = sorted(archive_root.glob(f"**/{doc_id}.md"))
    return matches[0] if matches else None


def _repair_one_document(
    conn: sqlite3.Connection,
    collection: Any,
    config: dict,
    candidate: dict,
    archive_file: Path,
) -> None:
    _, body = parse_staging_markdown(archive_file)
    chunks = chunk_text(body)
    if not chunks:
        raise ValueError("原文归档正文为空，无法重建向量")

    embedding_settings = resolve_embedding_runtime_settings(config)
    embeddings = embed_texts(
        chunks,
        api_key=embedding_settings["api_key"],
        model=embedding_settings["model"],
        base_url=embedding_settings["base_url"],
        provider=embedding_settings.get("provider"),
    )

    collection.delete(where={"document_id": candidate["id"]})
    collection.add(
        ids=[f"{candidate['id']}_chunk_{i}" for i in range(len(chunks))],
        embeddings=embeddings,
        documents=chunks,
        metadatas=[
            {
                "document_id": candidate["id"],
                "title": candidate.get("title", ""),
                "chunk_index": i,
            }
            for i in range(len(chunks))
        ],
    )
    update_document_chunk_count(conn, candidate["id"], len(chunks))


def get_document_by_id(conn: sqlite3.Connection, doc_id: str) -> dict | None:
    cursor = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
    row = cursor.fetchone()
    if not row:
        return None
    from knowledge_base.store import _row_to_dict

    return _row_to_dict(row)
