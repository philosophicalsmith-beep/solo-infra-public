"""Shared CKR auto-ingest helpers for Wave 2A."""

from __future__ import annotations

from typing import Callable

import sqlite3

from services.app.knowledge_process import process_knowledge_items


def sync_normalized_items_to_ckr(
    *,
    conn: sqlite3.Connection,
    normalized_items: list[dict],
    lane: str = "review_pending",
    llm_extract_runner: Callable[..., object] | None = None,
    topic_research_status_updater: Callable[..., int] | None = None,
    fact_db_path: str = "",
    runtime_config: dict | None = None,
) -> dict:
    candidate_updates = 0
    topic_research_backwrite = {
        "status": "not_applicable",
        "topic_research_item_count": 0,
        "candidate_count": 0,
        "updated_count": 0,
        "skipped_missing_updater_count": 0,
        "skipped_missing_fact_db_count": 0,
        "skipped_missing_candidate_id_count": 0,
    }
    report = process_knowledge_items(
        conn=conn,
        normalized_items=list(normalized_items or []),
        lane=lane,
        llm_extract_runner=llm_extract_runner,
        runtime_config=runtime_config,
    )

    item_results = {
        int(result.get("item_index", -1)): result
        for result in list(report.get("item_results") or [])
        if int(result.get("item_index", -1)) >= 0
    }
    for index, item in enumerate(list(normalized_items or [])):
        source_type = str(item.get("source_type", "") or "daily_briefing_archive").strip() or "daily_briefing_archive"
        if source_type != "topic_research":
            continue
        item_result = item_results.get(index, {})
        if str(item_result.get("route", "") or "") != "knowledge":
            continue
        topic_research_backwrite["topic_research_item_count"] += 1
        candidate_id = _derive_topic_research_candidate_id(item)
        if not candidate_id:
            topic_research_backwrite["skipped_missing_candidate_id_count"] += 1
            continue

        topic_research_backwrite["candidate_count"] += 1
        if not topic_research_status_updater:
            topic_research_backwrite["skipped_missing_updater_count"] += 1
            continue
        if not str(fact_db_path or "").strip():
            topic_research_backwrite["skipped_missing_fact_db_count"] += 1
            continue

        updated_count = int(
            topic_research_status_updater(
                str(fact_db_path).strip(),
                candidate_ids=[candidate_id],
                status="imported_to_ckr",
                staging_path=str(((item.get("provenance") or {}).get("file_path", "")) or ""),
            )
            or 0
        )
        candidate_updates += updated_count
        topic_research_backwrite["updated_count"] += updated_count

    topic_research_backwrite["status"] = _derive_topic_research_backwrite_status(topic_research_backwrite)

    return {
        "ingested_documents": int(report.get("processed", 0) or 0),
        "written_objects": int(report.get("objects_written", 0) or 0),
        "relation_count": int(report.get("relations_written", 0) or 0),
        "candidate_updates": candidate_updates,
        "routes": dict(report.get("routes") or {}),
        "materials_archived": int(report.get("materials_archived", 0) or 0),
        "errors": list(report.get("errors") or []),
        "index_report": dict(report.get("index_report") or {}),
        "topic_research_backwrite": topic_research_backwrite,
    }


def ingest_documents_to_ckr(
    *,
    conn: sqlite3.Connection,
    documents: list[dict],
    lane: str = "review_pending",
    llm_extract_runner: Callable[..., object] | None = None,
    topic_research_status_updater: Callable[..., int] | None = None,
    fact_db_path: str = "",
    runtime_config: dict | None = None,
) -> dict:
    normalized_items = [
        {
            **dict(item),
            "status": str(item.get("status", "") or "imported"),
        }
        for item in list(documents or [])
    ]
    return sync_normalized_items_to_ckr(
        conn=conn,
        normalized_items=normalized_items,
        lane=lane,
        llm_extract_runner=llm_extract_runner,
        topic_research_status_updater=topic_research_status_updater,
        fact_db_path=fact_db_path,
        runtime_config=runtime_config,
    )


def _derive_topic_research_candidate_id(item: dict) -> str:
    source_type = str(item.get("source_type", "") or "").strip()
    if source_type != "topic_research":
        return ""
    metadata = dict(item.get("metadata") or {})
    candidate_id = str(metadata.get("candidate_id", "") or "").strip()
    if candidate_id:
        return candidate_id
    run_id = str(item.get("run_id", "") or metadata.get("run_id", "") or "").strip()
    finding_id = str(metadata.get("finding_id", "") or "").strip()
    if run_id and finding_id:
        return f"{run_id}:{finding_id}"
    return ""


def _derive_topic_research_backwrite_status(summary: dict) -> str:
    topic_research_item_count = int(summary.get("topic_research_item_count", 0) or 0)
    candidate_count = int(summary.get("candidate_count", 0) or 0)
    updated_count = int(summary.get("updated_count", 0) or 0)
    skipped_missing_updater_count = int(summary.get("skipped_missing_updater_count", 0) or 0)
    skipped_missing_fact_db_count = int(summary.get("skipped_missing_fact_db_count", 0) or 0)
    skipped_missing_candidate_id_count = int(summary.get("skipped_missing_candidate_id_count", 0) or 0)

    if topic_research_item_count == 0:
        return "not_applicable"
    if updated_count > 0 and skipped_missing_updater_count == 0 and skipped_missing_fact_db_count == 0 and skipped_missing_candidate_id_count == 0:
        return "applied"
    if updated_count > 0:
        return "partial"
    if candidate_count > 0 and skipped_missing_updater_count == candidate_count:
        return "skipped_missing_updater"
    if candidate_count > 0 and skipped_missing_fact_db_count == candidate_count:
        return "skipped_missing_fact_db"
    if skipped_missing_candidate_id_count == topic_research_item_count:
        return "skipped_missing_candidate_id"
    return "mixed"
