"""Thin services-owned facade over knowledge indexing helpers."""

from __future__ import annotations

from importlib import import_module
from typing import Any


def sync_knowledge_object_fts_index(conn) -> int:
    return import_module("knowledge_base.fts_index").sync_knowledge_object_fts_index(conn)


def knowledge_object_fts_table_name() -> str:
    return str(import_module("knowledge_base.fts_index").KNOWLEDGE_OBJECT_FTS_TABLE_NAME)


def build_knowledge_object_fts_hash(row) -> str:
    return str(import_module("knowledge_base.fts_index")._build_knowledge_object_hash(row))


def sync_documents_fts_index(conn) -> int:
    return import_module("knowledge_base.fts_index").sync_documents_fts_index(conn)


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50):
    return import_module("knowledge_base.chunker").chunk_text(
        text,
        chunk_size=chunk_size,
        overlap=overlap,
    )


def embed_texts(*args, **kwargs):
    return import_module("knowledge_base.embedder").embed_texts(*args, **kwargs)


def resolve_embedding_runtime_settings(config: dict):
    return import_module("knowledge_base.embedder").resolve_embedding_runtime_settings(config)


def init_vector_store(path: str):
    return import_module("knowledge_base.store").init_vector_store(path)


def check_vector_path_health(runtime_config: dict | None = None) -> dict:
    from services.app.knowledge.index_sync import check_vector_path_health as _check

    return _check(runtime_config)


def mark_index_dirty(conn, *, object_ids: list[str], mutation_type: str = "upsert", now=None):
    from services.app.knowledge.index_sync import mark_index_dirty as _mark_index_dirty

    return _mark_index_dirty(
        conn,
        object_ids=object_ids,
        mutation_type=mutation_type,
        now=now,
    )


def refresh_index(
    conn,
    *,
    batch_size: int = 500,
    runtime_config: dict[str, Any] | None = None,
    chroma_path: str | None = None,
    embedding_api_key: str | None = None,
    embedding_base_url: str | None = None,
):
    from services.app.knowledge.index_sync import refresh_index as _refresh_index

    effective_runtime = dict(runtime_config or {})
    if chroma_path and "vector_store_path" not in effective_runtime:
        effective_runtime["vector_store_path"] = chroma_path
    if embedding_api_key and "embedding_api_key" not in effective_runtime:
        effective_runtime["embedding_api_key"] = embedding_api_key
    if embedding_base_url and "embedding_base_url" not in effective_runtime:
        effective_runtime["embedding_base_url"] = embedding_base_url

    return _refresh_index(
        conn,
        batch_size=batch_size,
        runtime_config=effective_runtime or None,
    )
