"""CLI 入口：knowledge-base 的命令行接口"""

import argparse
import logging
import os
import sqlite3
import sys
from importlib import import_module
from types import SimpleNamespace
from typing import Any

from knowledge_base.chunker import chunk_text
from knowledge_base.commands import (
    admin as admin_commands,
    ckr as ckr_commands,
    governance as governance_commands,
    freshrss as freshrss_commands,
    import_cmd as import_commands,
    pipeline as pipeline_commands,
    search as search_commands,
    telegram as telegram_commands,
)
from knowledge_base.commands._cli_shared import (
    build_filters as _build_filters,
)
from knowledge_base.config import load_config
from knowledge_base.embedder import embed_texts, resolve_embedding_runtime_settings
from knowledge_base.extractor import extract_from_file, extract_from_url
from knowledge_base.human_notes import write_briefing_note, write_youtube_note
from knowledge_base.qa import ask as ask_question
from knowledge_base.staging_import import parse_staging_markdown, poll_staging_import
from knowledge_base.store import (
    apply_ckr_review_decision,
    delete_document,
    delete_knowledge_object,
    document_exists,
    get_document,
    get_documents_by_ids,
    get_registered_view,
    init_db,
    init_vector_store,
    list_all_documents,
    list_documents,
    list_knowledge_feedback,
    list_knowledge_objects,
    list_registered_views,
    record_knowledge_feedback,
    save_document,
    upsert_registered_view,
)
from knowledge_base.retriever import search
from knowledge_base.vector_repair import repair_stored_vectors
from knowledge_base.youtube_receipts import list_youtube_receipts
from knowledge_base.youtube_run_audit import build_youtube_run_audit, list_recent_youtube_run_audits
from services.app.knowledge_freshrss_readback import retry_failed_knowledge_freshrss_readback
from services.knowledge.index_api import refresh_index
from services.knowledge.pipeline_api import (
    build_structured_triage_batch_runner,
    build_structured_triage_runner,
    enqueue_normalized_items_to_inbox,
    ingest_documents_to_ckr,
    run_inbox_extract_worker,
    run_inbox_triage_worker,
    run_inbox_write_worker,
    sync_normalized_items_to_ckr,
)
from services.knowledge.wiki_api import (
    bridge_intelligence_wiki_to_knowledge,
    build_wiki_from_ckr,
    compile_event_dossier,
    compile_period_index,
    compile_registered_view,
    compile_topic_chronicle,
    compile_wiki_from_ckr,
    refresh_stale_views,
)
from services.sqlite_runtime import DEFAULT_BUSY_TIMEOUT_MS, observe_sqlite_operation

COMMAND_MODULES = (
    import_commands,
    search_commands,
    admin_commands,
    ckr_commands,
    governance_commands,
    freshrss_commands,
    telegram_commands,
    pipeline_commands,
)

logger = logging.getLogger(__name__)

_SQLITE_OBSERVED_COMMANDS = {
    "knowledge-freshrss-poll": ("knowledge-freshrss-poller", "freshrss_poll"),
    "knowledge-telegram-poll": ("knowledge-telegram-poller", "telegram_poll"),
    "knowledge-extract-run": ("knowledge-extract-worker", "extract_run"),
    "knowledge-triage-run": ("knowledge-triage-worker", "triage_run"),
    "knowledge-write-run": ("knowledge-write-worker", "write_run"),
    "knowledge-index-run": ("knowledge-index-worker", "index_run"),
    "knowledge-pipeline-run": ("knowledge-pipeline-worker", "pipeline_run"),
    "ckr-governance-apply": ("knowledge-governance-worker", "governance_apply"),
    "ckr-view-refresh": ("knowledge-view-refresh-worker", "view_refresh"),
}


def _load_topic_research_status_updater():
    try:
        module = import_module("services.app.topic_research.storage")
    except ModuleNotFoundError:
        return None
    return getattr(module, "update_kb_candidate_status", None)


_poll_knowledge_telegram_items = telegram_commands._poll_knowledge_telegram_items

_MODULE_BINDINGS: dict[object, dict[str, object]] = {
    import_commands: {
        "extract_from_url": lambda: extract_from_url,
        "extract_from_file": lambda: extract_from_file,
        "chunk_text": lambda: chunk_text,
        "resolve_embedding_runtime_settings": lambda: resolve_embedding_runtime_settings,
        "embed_texts": lambda: embed_texts,
        "document_exists": lambda: document_exists,
        "save_document": lambda: save_document,
        "list_documents": lambda: list_documents,
        "write_briefing_note": lambda: write_briefing_note,
        "write_youtube_note": lambda: write_youtube_note,
        "list_youtube_receipts": lambda: list_youtube_receipts,
        "list_all_documents": lambda: list_all_documents,
        "build_youtube_run_audit": lambda: build_youtube_run_audit,
        "list_recent_youtube_run_audits": lambda: list_recent_youtube_run_audits,
        "_youtube_note_handler": lambda: handle_youtube_note,
        "get_document": lambda: get_document,
        "delete_document": lambda: delete_document,
    },
    search_commands: {
        "resolve_embedding_runtime_settings": lambda: resolve_embedding_runtime_settings,
        "search": lambda: search,
        "ask_question": lambda: ask_question,
        "_ask_handler": lambda: handle_ask,
        "_search_handler": lambda: handle_search,
    },
    admin_commands: {
        "list_documents": lambda: list_documents,
        "repair_stored_vectors": lambda: repair_stored_vectors,
    },
    governance_commands: {},
    ckr_commands: {
        "list_knowledge_objects": lambda: list_knowledge_objects,
        "apply_ckr_review_decision": lambda: apply_ckr_review_decision,
        "record_knowledge_feedback": lambda: record_knowledge_feedback,
        "list_knowledge_feedback": lambda: list_knowledge_feedback,
        "delete_knowledge_object": lambda: delete_knowledge_object,
        "compile_wiki_from_ckr": lambda: compile_wiki_from_ckr,
        "build_wiki_from_ckr": lambda: build_wiki_from_ckr,
        "compile_event_dossier": lambda: compile_event_dossier,
        "compile_topic_chronicle": lambda: compile_topic_chronicle,
        "compile_period_index": lambda: compile_period_index,
        "upsert_registered_view": lambda: upsert_registered_view,
        "compile_registered_view": lambda: compile_registered_view,
        "get_registered_view": lambda: get_registered_view,
        "list_registered_views": lambda: list_registered_views,
        "refresh_stale_views": lambda: refresh_stale_views,
    },
    freshrss_commands: {
        "retry_failed_knowledge_freshrss_readback": lambda: retry_failed_knowledge_freshrss_readback,
        "enqueue_normalized_items_to_inbox": lambda: enqueue_normalized_items_to_inbox,
    },
    telegram_commands: {
        "_poll_knowledge_telegram_items": lambda: _poll_knowledge_telegram_items,
        "enqueue_normalized_items_to_inbox": lambda: enqueue_normalized_items_to_inbox,
    },
    pipeline_commands: {
        "poll_staging_import": lambda: poll_staging_import,
        "sync_normalized_items_to_ckr": lambda: sync_normalized_items_to_ckr,
        "build_structured_triage_runner": lambda: build_structured_triage_runner,
        "build_structured_triage_batch_runner": lambda: build_structured_triage_batch_runner,
        "_load_topic_research_status_updater": lambda: _load_topic_research_status_updater,
        "run_inbox_extract_worker": lambda: run_inbox_extract_worker,
        "run_inbox_triage_worker": lambda: run_inbox_triage_worker,
        "run_inbox_write_worker": lambda: run_inbox_write_worker,
        "refresh_index": lambda: refresh_index,
        "_knowledge_freshrss_poll_handler": lambda: handle_knowledge_freshrss_poll,
        "_knowledge_telegram_poll_handler": lambda: handle_knowledge_telegram_poll,
        "_youtube_staging_poll_handler": lambda: handle_youtube_staging_poll,
        "_knowledge_extract_run_handler": lambda: handle_knowledge_extract_run,
        "_knowledge_triage_run_handler": lambda: handle_knowledge_triage_run,
        "_knowledge_write_run_handler": lambda: handle_knowledge_write_run,
        "_knowledge_index_run_handler": lambda: handle_knowledge_index_run,
        "init_vector_store": lambda: init_vector_store,
        "bridge_intelligence_wiki_to_knowledge": lambda: bridge_intelligence_wiki_to_knowledge,
        "enqueue_normalized_items_to_inbox": lambda: enqueue_normalized_items_to_inbox,
        "get_documents_by_ids": lambda: get_documents_by_ids,
        "list_documents": lambda: list_documents,
        "parse_staging_markdown": lambda: parse_staging_markdown,
        "ingest_documents_to_ckr": lambda: ingest_documents_to_ckr,
    },
}


def _dispatch(module, handler_name: str, /, *args, **kwargs):
    for name, getter in _MODULE_BINDINGS.get(module, {}).items():
        setattr(module, name, getter())
    return getattr(module, handler_name)(*args, **kwargs)


def handle_import(conn, collection, config: dict, url: str | None, file_path: str | None, tags: list[str]) -> bool:
    return _dispatch(import_commands, "handle_import", conn=conn, collection=collection, config=config, url=url, file_path=file_path, tags=tags)


def handle_search(
    query: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    filters: dict | None = None,
    include_raw: bool = False,
) -> list[dict]:
    return _dispatch(search_commands, "handle_search", query=query, conn=conn, collection=collection, config=config, top_k=top_k, filters=filters, include_raw=include_raw)


def handle_ask(
    question: str,
    conn,
    collection,
    config: dict,
    filters: dict | None = None,
    top_k: int = 5,
    include_raw: bool = False,
) -> str:
    return _dispatch(search_commands, "handle_ask", question=question, conn=conn, collection=collection, config=config, filters=filters, top_k=top_k, include_raw=include_raw)


def handle_list(conn, limit: int = 20, filters: dict | None = None) -> list[dict]:
    return _dispatch(admin_commands, "handle_list", conn=conn, limit=limit, filters=filters)


def handle_briefing_list(
    conn,
    limit: int = 20,
    min_score: int | None = None,
    run_id: str | None = None,
    promotion_status: str | None = None,
) -> list[dict]:
    return _dispatch(admin_commands, "handle_briefing_list", conn=conn, limit=limit, min_score=min_score, run_id=run_id, promotion_status=promotion_status)


def handle_briefing_ask(
    question: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    run_id: str | None = None,
    min_score: int | None = None,
    promotion_status: str | None = None,
    include_raw: bool = False,
) -> str:
    return _dispatch(search_commands, "handle_briefing_ask", question=question, conn=conn, collection=collection, config=config, top_k=top_k, run_id=run_id, min_score=min_score, promotion_status=promotion_status, include_raw=include_raw)


def handle_briefing_note(
    conn,
    config: dict,
    limit: int = 20,
    run_id: str | None = None,
    min_score: int | None = None,
    promotion_status: str | None = None,
) -> dict[str, Any]:
    return _dispatch(import_commands, "handle_briefing_note", conn=conn, config=config, limit=limit, run_id=run_id, min_score=min_score, promotion_status=promotion_status)


def handle_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    return _dispatch(pipeline_commands, "handle_staging_poll", conn=conn, collection=collection, config=config, sync_ckr=sync_ckr)


def handle_parent_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    return _dispatch(pipeline_commands, "handle_parent_staging_poll", conn=conn, collection=collection, config=config, sync_ckr=sync_ckr)


def handle_youtube_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    return _dispatch(pipeline_commands, "handle_youtube_staging_poll", conn=conn, collection=collection, config=config, sync_ckr=sync_ckr)


def handle_topic_research_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    return _dispatch(pipeline_commands, "handle_topic_research_staging_poll", conn=conn, collection=collection, config=config, sync_ckr=sync_ckr)


def handle_wiki_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    return _dispatch(pipeline_commands, "handle_wiki_staging_poll", conn=conn, collection=collection, config=config, sync_ckr=sync_ckr)


def handle_knowledge_freshrss_poll(conn, config: dict) -> dict:
    return _dispatch(freshrss_commands, "handle_knowledge_freshrss_poll", conn=conn, config=config)


def handle_knowledge_telegram_poll(conn, config: dict) -> dict:
    return _dispatch(telegram_commands, "handle_knowledge_telegram_poll", conn=conn, config=config)


def handle_knowledge_extract_run(conn, config: dict, *, limit: int = 20) -> dict:
    return _dispatch(pipeline_commands, "handle_knowledge_extract_run", conn=conn, config=config, limit=limit)


def handle_knowledge_triage_run(conn, config: dict, *, limit: int = 20) -> dict:
    return _dispatch(pipeline_commands, "handle_knowledge_triage_run", conn=conn, config=config, limit=limit)


def handle_knowledge_write_run(conn, config: dict, *, limit: int = 20) -> dict:
    return _dispatch(pipeline_commands, "handle_knowledge_write_run", conn=conn, config=config, limit=limit)


def handle_knowledge_index_run(conn, config: dict, *, batch_size: int = 500) -> dict:
    return _dispatch(pipeline_commands, "handle_knowledge_index_run", conn=conn, config=config, batch_size=batch_size)


def handle_knowledge_pipeline_run(
    conn,
    collection,
    config: dict,
    *,
    source: str = "all",
    wiki_bridge_period: str = "weekly",
    wiki_bridge_year: int | None = None,
    wiki_bridge_week: int | None = None,
    wiki_bridge_month: int | None = None,
    worker_limit: int = 8,
) -> dict:
    return _dispatch(
        pipeline_commands,
        "handle_knowledge_pipeline_run",
        conn=conn,
        collection=collection,
        config=config,
        source=source,
        wiki_bridge_period=wiki_bridge_period,
        wiki_bridge_year=wiki_bridge_year,
        wiki_bridge_week=wiki_bridge_week,
        wiki_bridge_month=wiki_bridge_month,
        worker_limit=worker_limit,
    )


def handle_ckr_sync(
    *,
    conn,
    config: dict,
    source_type: str | None = None,
    run_id: str | None = None,
    limit: int = 20,
    document_ids: list[str] | None = None,
) -> dict:
    return _dispatch(pipeline_commands, "handle_ckr_sync", conn=conn, config=config, source_type=source_type, run_id=run_id, limit=limit, document_ids=document_ids)


def handle_ckr_list(conn, *, limit: int = 20, object_type: str | None = None, status: str | None = None) -> list[dict]:
    return _dispatch(ckr_commands, "handle_ckr_list", conn=conn, limit=limit, object_type=object_type, status=status)


def handle_ckr_review(conn, *, knowledge_id: str, decision: str, reviewed_by: str, review_note: str = "") -> dict:
    return _dispatch(ckr_commands, "handle_ckr_review", conn, knowledge_id=knowledge_id, decision=decision, reviewed_by=reviewed_by, review_note=review_note)


def handle_ckr_feedback(
    conn,
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    source_run_id: str = "",
) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_feedback", conn, knowledge_id=knowledge_id, feedback_type=feedback_type, feedback_text=feedback_text, created_by=created_by, source_run_id=source_run_id)


def handle_ckr_feedback_list(conn, *, knowledge_id: str, limit: int = 20) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_feedback_list", conn, knowledge_id=knowledge_id, limit=limit)


def handle_ckr_delete(conn, *, knowledge_id: str) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_delete", conn, knowledge_id=knowledge_id)


def handle_ckr_wiki_preview(config: dict, *, topic: str | None = None, min_authority: str | None = None) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_wiki_preview", config, topic=topic, min_authority=min_authority)


def handle_ckr_wiki_build(config: dict, *, topic: str | None = None, min_authority: str | None = None) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_wiki_build", config, topic=topic, min_authority=min_authority)


def handle_ckr_event_dossier(config: dict, *, knowledge_id: str) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_event_dossier", config, knowledge_id=knowledge_id)


def handle_ckr_topic_chronicle(config: dict, *, topic: str) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_topic_chronicle", config, topic=topic)


def handle_ckr_period_index(
    config: dict,
    *,
    period: str,
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_period_index", config, period=period, year=year, week=week, month=month)


def handle_ckr_view_register(
    conn,
    config: dict,
    *,
    view_type: str,
    output_path: str | None = None,
    knowledge_id: str | None = None,
    topic: str | None = None,
    period: str | None = None,
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    min_authority: str | None = None,
    view_id: str | None = None,
    allow_auto_refresh: bool = True,
    compile_now: bool = True,
) -> dict:
    return _dispatch(
        ckr_commands,
        "handle_ckr_view_register",
        conn,
        config,
        view_type=view_type,
        output_path=output_path,
        knowledge_id=knowledge_id,
        topic=topic,
        period=period,
        year=year,
        week=week,
        month=month,
        min_authority=min_authority,
        view_id=view_id,
        allow_auto_refresh=allow_auto_refresh,
        compile_now=compile_now,
    )


def handle_ckr_view_list(conn, *, view_type: str | None = None, limit: int = 20) -> list[dict]:
    return _dispatch(ckr_commands, "handle_ckr_view_list", conn, view_type=view_type, limit=limit)


def handle_ckr_view_refresh(config: dict, *, view_id: str | None = None, all_stale: bool = False, limit: int | str = 50) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_view_refresh", config, view_id=view_id, all_stale=all_stale, limit=limit)


def handle_ckr_view_auto_register(
    conn,
    config: dict,
    *,
    topic_limit: int | str = 0,
    event_limit: int | str = 0,
    min_authority: str = "formal",
    compile_now: bool = False,
) -> dict:
    return _dispatch(ckr_commands, "handle_ckr_view_auto_register", conn, config, topic_limit=topic_limit, event_limit=event_limit, min_authority=min_authority, compile_now=compile_now)


def handle_ckr_governance_preview(conn, *, sample_limit: int = 5) -> dict:
    """KO 治理策略 B1 预览：评估所有候选 KO，不写库。"""
    from services.app.knowledge_pipeline.ko_governance_policy import (
        run_policy_preview,
    )

    report = run_policy_preview(conn, sample_limit=sample_limit)
    return report


def handle_ckr_governance_apply(conn, *, limit: int = 50, reviewed_by: str = "") -> dict:
    """KO 治理策略 B1 应用：真写入 governance_status。"""
    from services.app.knowledge_pipeline.ko_governance_policy import apply_ko_policy

    report = apply_ko_policy(conn, limit=limit, reviewed_by=reviewed_by)
    return report


def handle_youtube_list(
    conn,
    limit: int = 20,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    discovery_source: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    qwen_model: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    fallback_only: bool = False,
    tag: str | None = None,
) -> list[dict]:
    return _dispatch(
        admin_commands,
        "handle_youtube_list",
        conn=conn,
        limit=limit,
        run_id=run_id,
        promotion_status=promotion_status,
        channel_name=channel_name,
        video_id=video_id,
        discovery_source=discovery_source,
        time_sensitivity=time_sensitivity,
        event_entity=event_entity,
        has_event_signal=has_event_signal,
        min_learning_value=min_learning_value,
        min_archive_value=min_archive_value,
        qwen_model=qwen_model,
        brief_generation_mode=brief_generation_mode,
        brief_fallback_reason=brief_fallback_reason,
        fallback_only=fallback_only,
        tag=tag,
    )


def handle_youtube_ask(
    question: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    qwen_model: str | None = None,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    tag: str | None = None,
    include_raw: bool = False,
) -> str:
    return _dispatch(search_commands, "handle_youtube_ask", question=question, conn=conn, collection=collection, config=config, top_k=top_k, run_id=run_id, promotion_status=promotion_status, channel_name=channel_name, video_id=video_id, time_sensitivity=time_sensitivity, event_entity=event_entity, has_event_signal=has_event_signal, brief_generation_mode=brief_generation_mode, brief_fallback_reason=brief_fallback_reason, qwen_model=qwen_model, min_learning_value=min_learning_value, min_archive_value=min_archive_value, tag=tag, include_raw=include_raw)


def handle_youtube_search(
    query: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    qwen_model: str | None = None,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    tag: str | None = None,
    include_raw: bool = False,
) -> list[dict]:
    return _dispatch(search_commands, "handle_youtube_search", query=query, conn=conn, collection=collection, config=config, top_k=top_k, run_id=run_id, promotion_status=promotion_status, channel_name=channel_name, video_id=video_id, time_sensitivity=time_sensitivity, event_entity=event_entity, has_event_signal=has_event_signal, brief_generation_mode=brief_generation_mode, brief_fallback_reason=brief_fallback_reason, qwen_model=qwen_model, min_learning_value=min_learning_value, min_archive_value=min_archive_value, tag=tag, include_raw=include_raw)


def handle_youtube_note(
    conn,
    config: dict,
    limit: int = 20,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    qwen_model: str | None = None,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    tag: str | None = None,
) -> dict:
    return _dispatch(import_commands, "handle_youtube_note", conn=conn, config=config, limit=limit, run_id=run_id, promotion_status=promotion_status, channel_name=channel_name, video_id=video_id, time_sensitivity=time_sensitivity, event_entity=event_entity, has_event_signal=has_event_signal, brief_generation_mode=brief_generation_mode, brief_fallback_reason=brief_fallback_reason, qwen_model=qwen_model, min_learning_value=min_learning_value, min_archive_value=min_archive_value, tag=tag)


def handle_youtube_receipts(config: dict, run_id: str | None = None, limit: int = 20) -> dict:
    return _dispatch(import_commands, "handle_youtube_receipts", config=config, run_id=run_id, limit=limit)


def handle_youtube_run_audit(
    conn,
    config: dict,
    run_id: str,
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    return _dispatch(import_commands, "handle_youtube_run_audit", conn=conn, config=config, run_id=run_id, include_documents=include_documents, document_limit=document_limit)


def handle_youtube_run_history(
    conn,
    config: dict,
    limit: int = 10,
    drift_only: bool = False,
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    return _dispatch(import_commands, "handle_youtube_run_history", conn=conn, config=config, limit=limit, drift_only=drift_only, include_documents=include_documents, document_limit=document_limit)


def handle_youtube_ops_review(
    conn,
    config: dict,
    run_id: str | None = None,
    limit: int = 10,
    document_limit: int = 5,
    write_note: bool = False,
) -> dict:
    return _dispatch(import_commands, "handle_youtube_ops_review", conn=conn, config=config, run_id=run_id, limit=limit, document_limit=document_limit, write_note=write_note)


def handle_repair_vectors(
    conn,
    collection,
    config: dict,
    doc_id: str | None = None,
    limit: int = 20,
    dry_run: bool = False,
) -> dict:
    return _dispatch(admin_commands, "handle_repair_vectors", conn=conn, collection=collection, config=config, doc_id=doc_id, limit=limit, dry_run=dry_run)


def handle_youtube_delete(
    conn,
    collection,
    config: dict,
    *,
    doc_id: str | None = None,
    run_id: str | None = None,
    channel_name: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    limit: int = 20,
    dry_run: bool = False,
    delete_archive: bool = False,
) -> dict:
    return _dispatch(import_commands, "handle_youtube_delete", conn=conn, collection=collection, config=config, doc_id=doc_id, run_id=run_id, channel_name=channel_name, brief_generation_mode=brief_generation_mode, brief_fallback_reason=brief_fallback_reason, limit=limit, dry_run=dry_run, delete_archive=delete_archive)


_build_view_generation_params = ckr_commands._build_view_generation_params
_default_registered_view_output_path = ckr_commands._default_registered_view_output_path
_knowledge_views_base_dir = ckr_commands._knowledge_views_base_dir
_default_auto_registered_view_output_path = ckr_commands._default_auto_registered_view_output_path
_build_auto_registered_view_specs = ckr_commands._build_auto_registered_view_specs
_auto_registered_view_spec = ckr_commands._auto_registered_view_spec
_auto_registered_view_id = ckr_commands._auto_registered_view_id
_registered_view_identity = ckr_commands._registered_view_identity
_is_auto_registered_view = ckr_commands._is_auto_registered_view
_safe_view_path_segment = ckr_commands._safe_view_path_segment
_select_auto_view_topics = ckr_commands._select_auto_view_topics
_select_auto_view_event_ids = ckr_commands._select_auto_view_event_ids
_authority_meets_minimum = ckr_commands._authority_meets_minimum
_authority_rank = ckr_commands._authority_rank
_parse_iso_datetime = ckr_commands._parse_iso_datetime
_print_knowledge_pipeline_report = telegram_commands._print_knowledge_pipeline_report
_print_topic_research_backwrite = pipeline_commands._print_topic_research_backwrite

VECTOR_REQUIRED_COMMANDS = frozenset(
    {
        "import",
        "search",
        "ask",
        "youtube-search",
        "briefing-ask",
        "youtube-ask",
        "staging-poll",
        "youtube-staging-poll",
        "topic-research-staging-poll",
        "wiki-staging-poll",
        "parent-staging-poll",
        "youtube-delete",
        "repair-vectors",
    }
)

# B1 preview 只读命令：不应触发 init_db() 的 schema 创建/迁移/治理回填 UPDATE
READONLY_PREVIEW_COMMANDS = frozenset({"ckr-governance-preview"})


def _command_requires_vector_store(command: str | None) -> bool:
    return str(command or "").strip() in VECTOR_REQUIRED_COMMANDS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Knowledge Base - 知识库管理工具")
    subparsers = parser.add_subparsers(dest="command", help="可用命令")
    for module in COMMAND_MODULES:
        module.register_parsers(subparsers)
    return parser


def _build_handlers() -> SimpleNamespace:
    names = (
        "handle_import",
        "handle_search",
        "handle_ask",
        "handle_list",
        "handle_briefing_list",
        "handle_briefing_ask",
        "handle_briefing_note",
        "handle_staging_poll",
        "handle_parent_staging_poll",
        "handle_youtube_staging_poll",
        "handle_topic_research_staging_poll",
        "handle_wiki_staging_poll",
        "handle_knowledge_freshrss_poll",
        "handle_knowledge_telegram_poll",
        "handle_knowledge_extract_run",
        "handle_knowledge_triage_run",
        "handle_knowledge_write_run",
        "handle_knowledge_index_run",
        "handle_knowledge_pipeline_run",
        "handle_ckr_sync",
        "handle_ckr_list",
        "handle_ckr_review",
        "handle_ckr_feedback",
        "handle_ckr_feedback_list",
        "handle_ckr_delete",
        "handle_ckr_wiki_preview",
        "handle_ckr_wiki_build",
        "handle_ckr_event_dossier",
        "handle_ckr_topic_chronicle",
        "handle_ckr_period_index",
        "handle_ckr_view_register",
        "handle_ckr_view_list",
        "handle_ckr_view_refresh",
        "handle_ckr_view_auto_register",
        "handle_ckr_governance_preview",
        "handle_ckr_governance_apply",
        "handle_youtube_list",
        "handle_youtube_ask",
        "handle_youtube_search",
        "handle_youtube_note",
        "handle_youtube_receipts",
        "handle_youtube_run_audit",
        "handle_youtube_run_history",
        "handle_youtube_ops_review",
        "handle_repair_vectors",
        "handle_youtube_delete",
    )
    return SimpleNamespace(**{name: globals()[name] for name in names})


def _run_cli_with_open_connections(args, *, config: dict) -> bool:
    db_path = config["db_path"]
    if args.command in READONLY_PREVIEW_COMMANDS:
        if os.path.exists(db_path):
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.execute(f"PRAGMA busy_timeout={int(DEFAULT_BUSY_TIMEOUT_MS)}")
            conn.row_factory = sqlite3.Row
        else:
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
        collection = None
    else:
        conn = init_db(db_path)
        collection = init_vector_store(config["vector_store_path"]) if _command_requires_vector_store(args.command) else None
    try:
        handlers = _build_handlers()
        for module in COMMAND_MODULES:
            if module.run_cli(args, handlers=handlers, conn=conn, collection=collection, config=config, build_filters=_build_filters):
                return True
        return False
    finally:
        conn.close()


def main():
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, force=False)
    parser = build_parser()
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        raise SystemExit(1)

    try:
        config = load_config()
        observed = _SQLITE_OBSERVED_COMMANDS.get(str(args.command or ""))
        if observed is not None:
            worker, stage = observed
            with observe_sqlite_operation(
                worker=worker,
                stage=stage,
                db_path=str(config["db_path"]),
                logger=logger,
            ):
                handled = _run_cli_with_open_connections(args, config=config)
        else:
            handled = _run_cli_with_open_connections(args, config=config)
        if not handled:
            parser.print_help()
            raise SystemExit(1)
    except KeyboardInterrupt:
        print("\n[系统] 已取消操作")
        raise SystemExit(0)
    except Exception as e:
        print(f"\n[错误] {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
