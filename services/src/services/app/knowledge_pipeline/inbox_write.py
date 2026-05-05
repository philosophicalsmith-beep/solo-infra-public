"""Async CKR write worker for knowledge_inbox items."""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from services.app.knowledge_freshrss_readback import (
    mark_consumed_knowledge_freshrss_items_read,
)
from services.app.knowledge.process import mark_written_object_ids_dirty, write_triage_result
from services.app.knowledge_pipeline.schemas import TriageResult
from services.knowledge.store_api import (
    claim_knowledge_inbox_items,
    mark_knowledge_inbox_failed,
    mark_knowledge_inbox_write_done,
)

logger = logging.getLogger(__name__)


def run_inbox_write_worker(
    *,
    conn: sqlite3.Connection,
    lane: str = "review_pending",
    worker_name: str = "knowledge-write-worker",
    limit: int = 20,
    retry_after_seconds: int = 120,
    max_attempts: int = 3,
) -> dict[str, Any]:
    claimed_items = claim_knowledge_inbox_items(
        conn,
        stage="write",
        worker_name=worker_name,
        limit=limit,
        max_attempts=max_attempts,
    )
    report: dict[str, Any] = {
        "status": "ok",
        "claimed": len(claimed_items),
        "done": 0,
        "failed": 0,
        "dead_letter": 0,
        "objects_written": 0,
        "relations_written": 0,
        "dirty_marked": 0,
        "readback": {"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0},
        "results": [],
    }
    readback_candidates: list[dict[str, Any]] = []

    for item in claimed_items:
        inbox_id = str(item.get("id") or "").strip()
        try:
            triage_result = TriageResult.model_validate(dict(item.get("triage_payload") or {}))
            _validate_write_ready_item(item=item, triage_result=triage_result)
            write_result = write_triage_result(
                conn=conn,
                triage_result=triage_result,
                source_refs=[_build_source_ref(item)],
                lane=lane,
            )
            object_ids = list((write_result.get("object_ids_by_type") or {}).values())
            dirty_marked = mark_written_object_ids_dirty(conn=conn, object_ids=object_ids)
            mark_knowledge_inbox_write_done(conn, inbox_id=inbox_id)
            report["done"] += 1
            report["objects_written"] += int(write_result.get("written_count", 0) or 0)
            report["relations_written"] += int(write_result.get("relation_count", 0) or 0)
            report["dirty_marked"] += int(dirty_marked or 0)
            report["results"].append({"inbox_id": inbox_id, "status": "done", "object_ids": object_ids})
            if str(item.get("source_type") or "").strip() == "freshrss_knowledge":
                readback_candidates.append(
                    {
                        **item,
                        "route_decision": str(triage_result.route or item.get("route_decision") or "knowledge"),
                    }
                )
        except Exception as exc:
            error_kind = _classify_write_error(exc)
            logger.warning("knowledge_write_failed inbox_id=%s error_kind=%s error=%s", inbox_id, error_kind, exc)
            failure = mark_knowledge_inbox_failed(
                conn,
                inbox_id=inbox_id,
                stage="write",
                error_message=str(exc),
                retry_after_seconds=retry_after_seconds,
                max_attempts=max_attempts,
                error_kind=error_kind,
            )
            report[str(failure.get("status") or "failed")] = int(
                report.get(str(failure.get("status") or "failed"), 0) or 0
            ) + 1
            report["results"].append(
                {
                    "inbox_id": inbox_id,
                    "status": str(failure.get("status") or "failed"),
                    "error": str(exc),
                    "error_kind": error_kind,
                }
            )

    if readback_candidates:
        try:
            report["readback"] = mark_consumed_knowledge_freshrss_items_read(
                conn=conn,
                inbox_items=readback_candidates,
                stage="write",
                worker_name=worker_name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("knowledge_freshrss_readback_failed stage=write error=%s", exc)
            report["results"].append({"status": "readback_failed", "error": str(exc)})

    if report["failed"] or report["dead_letter"]:
        report["status"] = "partial"
    return report


def _build_source_ref(inbox_item: dict[str, Any]) -> dict[str, Any]:
    provenance = dict(inbox_item.get("provenance") or {})
    raw_payload = dict(inbox_item.get("raw_payload") or {})
    return {
        "inbox_id": str(inbox_item.get("id") or "").strip(),
        "document_id": str(inbox_item.get("document_id") or "").strip(),
        "source_type": str(inbox_item.get("source_type") or "").strip(),
        "source_item_id": str(inbox_item.get("source_item_id") or "").strip(),
        "url": str(inbox_item.get("url") or provenance.get("url") or raw_payload.get("url") or "").strip(),
        "run_id": str(provenance.get("run_id") or raw_payload.get("run_id") or "").strip(),
        "provenance": provenance,
    }


def _validate_write_ready_item(*, item: dict[str, Any], triage_result: TriageResult) -> None:
    route_decision = str(item.get("route_decision") or "").strip()
    if route_decision not in {"knowledge", "review"}:
        raise ValueError(f"write worker cannot write route_decision={route_decision or '<empty>'}")
    if str(triage_result.route or "").strip() != route_decision:
        raise ValueError(
            f"triage payload route mismatch: route_decision={route_decision}, payload_route={triage_result.route}"
        )
    if not list(triage_result.object_candidates or []):
        raise ValueError("write worker requires at least one triage object_candidate")


def _classify_write_error(exc: Exception) -> str:
    if isinstance(exc, sqlite3.Error):
        return "sqlite_error"
    if isinstance(exc, ValueError):
        return "contract_error"
    return "worker_bug"
