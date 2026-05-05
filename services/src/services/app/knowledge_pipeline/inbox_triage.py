"""Async triage worker for knowledge_inbox items."""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Callable

from services.app.error_classification import classify_llm_error_kind
from services.app.knowledge_freshrss_readback import (
    mark_consumed_knowledge_freshrss_items_read,
)
from services.app.knowledge.process import triage_material
from services.app.knowledge_pipeline.semantic_triage import (
    coerce_triage_result_output,
    hydrate_knowledge_result,
    needs_knowledge_payload_repair,
    sanitize_triage_result_topics,
    TriageContractError,
)
from services.app.knowledge_pipeline.schemas import TriageResult
from services.knowledge.store_api import (
    claim_knowledge_inbox_items,
    mark_knowledge_inbox_failed,
    mark_knowledge_inbox_triage_done,
)

logger = logging.getLogger(__name__)


def run_inbox_triage_worker(
    *,
    conn: sqlite3.Connection,
    llm_extract_runner: Callable[..., object] | None = None,
    llm_batch_runner: Callable[..., list[TriageResult | None]] | None = None,
    worker_name: str = "knowledge-triage-worker",
    limit: int = 20,
    llm_batch_size: int = 8,
    retry_after_seconds: int = 300,
    timeout_retry_after_seconds: int = 900,
    rate_limit_retry_after_seconds: int = 1800,
    max_attempts: int = 8,
) -> dict[str, Any]:
    claimed_items = claim_knowledge_inbox_items(
        conn,
        stage="triage",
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
        "triage_mode": (
            "llm_batch"
            if llm_batch_runner is not None
            else ("llm" if llm_extract_runner is not None else "fallback")
        ),
        "warnings": [] if (llm_extract_runner is not None or llm_batch_runner is not None) else ["llm_runner_unavailable"],
        "llm_batch_calls": 0,
        "llm_batch_attempts": 0,
        "llm_batch_items": 0,
        "llm_batch_shrinks": 0,
        "llm_single_fallbacks": 0,
        "llm_single_repairs": 0,
        "object_hydration_fallbacks": 0,
        "llm_batch_error_samples": [],
        "routes": {"knowledge": 0, "review": 0, "outbox": 0, "action": 0, "archive_only": 0},
        "readback": {"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0},
        "results": [],
    }
    readback_candidates: list[dict[str, Any]] = []

    pending_jobs: list[tuple[dict[str, Any], dict[str, str]]] = []
    for item in claimed_items:
        inbox_id = str(item.get("id") or "").strip()
        try:
            material = _load_triage_material(item)
            pending_jobs.append((item, material))
        except Exception as exc:
            error_kind = _classify_triage_error(exc)
            logger.warning(
                "knowledge_triage_failed inbox_id=%s error_kind=%s error=%s",
                inbox_id,
                error_kind,
                exc,
            )
            failure = mark_knowledge_inbox_failed(
                conn,
                inbox_id=inbox_id,
                stage="triage",
                error_message=str(exc),
                retry_after_seconds=retry_after_seconds,
                max_attempts=max_attempts,
                error_kind=error_kind,
            )
            report[str(failure.get("status") or "failed")] = int(
                report.get(str(failure.get("status") or "failed"), 0) or 0
            ) + 1
            report["results"].append({"inbox_id": inbox_id, "status": str(failure.get("status") or "failed"), "error": str(exc)})

    batch_results_by_index: dict[int, object] = {}
    deferred_retry_errors: dict[int, tuple[str, str]] = {}
    if pending_jobs and llm_batch_runner is not None:
        normalized_batch_size = max(1, int(llm_batch_size or 1))
        for chunk_start in range(0, len(pending_jobs), normalized_batch_size):
            chunk = pending_jobs[chunk_start: chunk_start + normalized_batch_size]
            deferred = _collect_batch_results(
                llm_batch_runner=llm_batch_runner,
                chunk=chunk,
                global_start=chunk_start,
                batch_results_by_index=batch_results_by_index,
                report=report,
            )
            if deferred is not None:
                for deferred_index in range(int(deferred["from_index"]), len(pending_jobs)):
                    deferred_retry_errors[deferred_index] = (
                        str(deferred["error"]),
                        str(deferred["error_kind"]),
                    )
                break

    for index, (item, material) in enumerate(pending_jobs):
        inbox_id = str(item.get("id") or "").strip()
        deferred_retry = deferred_retry_errors.get(index)
        if deferred_retry is not None:
            error_message, error_kind = deferred_retry
            failure = mark_knowledge_inbox_failed(
                conn,
                inbox_id=inbox_id,
                stage="triage",
                error_message=error_message,
                retry_after_seconds=_resolve_retry_after_seconds(
                    error_kind=error_kind,
                    retry_after_seconds=retry_after_seconds,
                    timeout_retry_after_seconds=timeout_retry_after_seconds,
                    rate_limit_retry_after_seconds=rate_limit_retry_after_seconds,
                ),
                max_attempts=_resolve_max_attempts(error_kind=error_kind, max_attempts=max_attempts),
                error_kind=error_kind,
            )
            report[str(failure.get("status") or "failed")] = int(
                report.get(str(failure.get("status") or "failed"), 0) or 0
            ) + 1
            report["results"].append(
                {
                    "inbox_id": inbox_id,
                    "status": str(failure.get("status") or "failed"),
                    "error": error_message,
                    "error_kind": error_kind,
                }
            )
            continue
        try:
            triage_result = batch_results_by_index.get(index)
            used_fallback = False
            if triage_result is None:
                triage_result, used_fallback = _run_contract_safe_triage(
                    material=material,
                    llm_extract_runner=llm_extract_runner,
                )
                if llm_batch_runner is not None:
                    report["llm_single_fallbacks"] += 1
                if used_fallback and llm_extract_runner is not None:
                    report["warnings"].append("triage_contract_fallback")
            else:
                try:
                    triage_result = coerce_triage_result_output(triage_result)
                except TriageContractError:
                    triage_result, used_fallback = _run_contract_safe_triage(
                        material=material,
                        llm_extract_runner=llm_extract_runner,
                    )
                    if llm_extract_runner is not None:
                        report["llm_single_repairs"] += 1
                    else:
                        report["llm_single_fallbacks"] += 1
                    if used_fallback:
                        report["warnings"].append("triage_contract_fallback")
                else:
                    if llm_extract_runner is not None and needs_knowledge_payload_repair(triage_result):
                        triage_result, used_fallback = _run_contract_safe_triage(
                            material=material,
                            llm_extract_runner=llm_extract_runner,
                        )
                        report["llm_single_repairs"] += 1
                        if used_fallback:
                            report["warnings"].append("triage_contract_fallback")
            triage_result, hydrated = hydrate_knowledge_result(
                triage_result=triage_result,
                title=material["title"],
                body=material["body"],
                source_type=material["source_type"],
            )
            if hydrated:
                report["object_hydration_fallbacks"] += 1
            triage_result = sanitize_triage_result_topics(
                triage_result,
                title=material["title"],
                body=material["body"],
            )
            payload = triage_result.model_dump(mode="json")
            payload["triage_mode"] = str(report.get("triage_mode") or "fallback")
            payload["triage_fallback"] = bool(used_fallback)
            route = str(payload.get("route") or "archive_only")
            mark_knowledge_inbox_triage_done(
                conn,
                inbox_id=inbox_id,
                route_decision=route,
                triage_payload=payload,
            )
            report["done"] += 1
            report["routes"][route] = int(report["routes"].get(route, 0) or 0) + 1
            report["results"].append({"inbox_id": inbox_id, "status": "done", "route": route})
            if route not in {"knowledge", "review"} and str(item.get("source_type") or "").strip() == "freshrss_knowledge":
                readback_candidates.append({**item, "route_decision": route})
        except Exception as exc:
            error_kind = _classify_triage_error(exc)
            logger.warning(
                "knowledge_triage_failed inbox_id=%s error_kind=%s error=%s",
                inbox_id,
                error_kind,
                exc,
            )
            failure = mark_knowledge_inbox_failed(
                conn,
                inbox_id=inbox_id,
                stage="triage",
                error_message=str(exc),
                retry_after_seconds=_resolve_retry_after_seconds(
                    error_kind=error_kind,
                    retry_after_seconds=retry_after_seconds,
                    timeout_retry_after_seconds=timeout_retry_after_seconds,
                    rate_limit_retry_after_seconds=rate_limit_retry_after_seconds,
                ),
                max_attempts=_resolve_max_attempts(error_kind=error_kind, max_attempts=max_attempts),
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
                stage="triage",
                worker_name=worker_name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("knowledge_freshrss_readback_failed stage=triage error=%s", exc)
            report["warnings"].append(f"knowledge_freshrss_readback_failed:{exc}")

    if report["failed"] or report["dead_letter"]:
        report["status"] = "partial"
    return report


def _load_triage_material(inbox_item: dict[str, Any]) -> dict[str, str]:
    title = str(inbox_item.get("title") or "").strip()
    body = str(inbox_item.get("raw_content") or "")
    source_type = str(inbox_item.get("source_type") or "").strip() or "unknown"
    if not body:
        body = str(((inbox_item.get("raw_payload") or {}).get("content") or "")).strip()
    if not body:
        raise ValueError("triage worker 找不到可用材料正文")
    if not title:
        title = "未命名材料"
    return {"title": title, "body": body, "source_type": source_type}


def _classify_triage_error(exc: Exception) -> str:
    return classify_llm_error_kind(exc)


def _resolve_retry_after_seconds(
    *,
    error_kind: str,
    retry_after_seconds: int,
    timeout_retry_after_seconds: int,
    rate_limit_retry_after_seconds: int,
) -> int:
    base_retry = max(int(retry_after_seconds or 0), 0)
    if error_kind == "timeout":
        return max(base_retry, int(timeout_retry_after_seconds or 0), 1)
    if error_kind == "rate_limit":
        return max(base_retry, int(rate_limit_retry_after_seconds or 0), 1)
    return base_retry


def _resolve_max_attempts(*, error_kind: str, max_attempts: int) -> int:
    base_attempts = max(int(max_attempts or 1), 1)
    if error_kind in {"timeout", "rate_limit"}:
        return max(base_attempts, 8)
    return base_attempts


def _collect_batch_results(
    *,
    llm_batch_runner: Callable[..., list[TriageResult | None]],
    chunk: list[tuple[dict[str, Any], dict[str, str]]],
    global_start: int,
    batch_results_by_index: dict[int, object],
    report: dict[str, Any],
) -> dict[str, str | int] | None:
    report["llm_batch_attempts"] = int(report.get("llm_batch_attempts", 0) or 0) + 1
    try:
        batch_results = llm_batch_runner(materials=[material for _, material in chunk])
        report["llm_batch_calls"] = int(report.get("llm_batch_calls", 0) or 0) + 1
        report["llm_batch_items"] = int(report.get("llm_batch_items", 0) or 0) + len(chunk)
        for offset, result in enumerate(list(batch_results or [])):
            if result is not None:
                batch_results_by_index[global_start + offset] = result
        return None
    except Exception as exc:
        error_kind = _classify_triage_error(exc)
        _append_batch_error_sample(report, exc)
        if error_kind == "rate_limit":
            logger.warning("knowledge_triage_batch_rate_limit from_index=%d error=%s", global_start, exc)
            report["warnings"].append("llm_batch_runner_rate_limit")
            return {"from_index": global_start, "error": str(exc), "error_kind": error_kind}
        if error_kind == "timeout":
            report["warnings"].append("llm_batch_runner_timeout")
            if len(chunk) <= 1:
                return {"from_index": global_start, "error": str(exc), "error_kind": error_kind}
            logger.warning(
                "knowledge_triage_batch_shrink chunk_size=%d error_kind=%s",
                len(chunk),
                error_kind,
            )
            report["llm_batch_shrinks"] = int(report.get("llm_batch_shrinks", 0) or 0) + 1
            mid = max(len(chunk) // 2, 1)
            deferred = _collect_batch_results(
                llm_batch_runner=llm_batch_runner,
                chunk=chunk[:mid],
                global_start=global_start,
                batch_results_by_index=batch_results_by_index,
                report=report,
            )
            if deferred is not None:
                return deferred
            return _collect_batch_results(
                llm_batch_runner=llm_batch_runner,
                chunk=chunk[mid:],
                global_start=global_start + mid,
                batch_results_by_index=batch_results_by_index,
                report=report,
            )
        if len(chunk) <= 1:
            report["warnings"].append("llm_batch_runner_failed")
            return None
        logger.warning(
            "knowledge_triage_batch_shrink chunk_size=%d error_kind=%s",
            len(chunk),
            error_kind,
        )
        report["llm_batch_shrinks"] = int(report.get("llm_batch_shrinks", 0) or 0) + 1
        mid = max(len(chunk) // 2, 1)
        deferred = _collect_batch_results(
            llm_batch_runner=llm_batch_runner,
            chunk=chunk[:mid],
            global_start=global_start,
            batch_results_by_index=batch_results_by_index,
            report=report,
        )
        if deferred is not None:
            return deferred
        return _collect_batch_results(
            llm_batch_runner=llm_batch_runner,
            chunk=chunk[mid:],
            global_start=global_start + mid,
            batch_results_by_index=batch_results_by_index,
            report=report,
        )


def _append_batch_error_sample(report: dict[str, Any], exc: Exception) -> None:
    samples = list(report.get("llm_batch_error_samples") or [])
    if len(samples) >= 3:
        report["llm_batch_error_samples"] = samples
        return
    samples.append(f"{type(exc).__name__}: {exc}"[:240])
    report["llm_batch_error_samples"] = samples


def _run_contract_safe_triage(
    *,
    material: dict[str, str],
    llm_extract_runner: Callable[..., object] | None,
) -> tuple[TriageResult, bool]:
    if llm_extract_runner is not None:
        try:
            return (
                triage_material(
                    title=material["title"],
                    body=material["body"],
                    source_type=material["source_type"],
                    llm_runner=llm_extract_runner,
                ),
                False,
            )
        except TriageContractError:
            pass
    return (
        triage_material(
            title=material["title"],
            body=material["body"],
            source_type=material["source_type"],
            llm_runner=None,
        ),
        True,
    )
