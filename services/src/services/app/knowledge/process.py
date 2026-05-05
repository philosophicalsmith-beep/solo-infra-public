"""Knowledge Processing Pipeline — unified processing for all knowledge sources.

Design: Source-agnostic. Consumes normalized_items from any adapter (FreshRSS,
YouTube, Telegram, staging, wiki_bridge), routes through triage → CKR → Index.

Consistency model:
  1. Triage (classify route: knowledge / outbox / archive)
  2. CKR write (SQLite commit)
  3. Mark dirty flags
  4. Idempotent FTS refresh
  5. Clear dirty flags
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from services.app.knowledge.index_sync import mark_index_dirty, refresh_index
from services.app.knowledge_pipeline.semantic_triage import semantic_extract_wave1_objects

logger = logging.getLogger(__name__)


def process_knowledge_items(
    *,
    conn: sqlite3.Connection,
    normalized_items: list[dict[str, Any]],
    lane: str = "review_pending",
    llm_extract_runner: Callable[..., object] | None = None,
    runtime_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compat shim that now drives the unified inbox workers synchronously."""
    report: dict[str, Any] = {
        "total_items": len(normalized_items or []),
        "processed": 0,
        "skipped": 0,
        "materials_archived": 0,
        "routes": {"knowledge": 0, "review": 0, "outbox": 0, "action": 0, "archive_only": 0},
        "objects_written": 0,
        "relations_written": 0,
        "index_report": {},
        "item_results": [],
        "errors": [],
    }
    queued_entries: list[tuple[int, dict[str, Any], dict[str, Any]]] = []

    for item_index, item in enumerate(list(normalized_items or [])):
        item_result: dict[str, Any] = {
            "item_index": item_index,
            "source_type": str(item.get("source_type", "") or "unknown").strip(),
            "document_id": str(item.get("document_id", "") or "").strip(),
            "title": str(item.get("title", "") or "").strip(),
            "route": "skipped",
            "object_ids": [],
        }
        if str(item.get("status", "") or "imported") != "imported":
            report["skipped"] += 1
            report["item_results"].append(item_result)
            continue

        title = str(item.get("title", "") or "").strip()
        body = _resolve_item_body(item).strip()
        source_type = str(item.get("source_type", "") or "unknown").strip()
        item_result["source_type"] = source_type
        item_result["title"] = title

        if not title or not body:
            report["skipped"] += 1
            report["item_results"].append(item_result)
            continue

        queued_entries.append((item_index, item, item_result))

    if queued_entries:
        if _table_exists(conn, "knowledge_inbox"):
            from services.app.knowledge_pipeline.inbox_extract import run_inbox_extract_worker
            from services.app.knowledge_pipeline.inbox_ingest import enqueue_normalized_items_to_inbox
            from services.app.knowledge_pipeline.inbox_triage import run_inbox_triage_worker
            from services.app.knowledge_pipeline.inbox_write import run_inbox_write_worker

            enqueue_report = enqueue_normalized_items_to_inbox(
                conn=conn,
                normalized_items=[_prepare_compat_inbox_item(item) for _, item, _ in queued_entries],
            )
            received_ids: list[str] = []
            received_results: list[tuple[str, dict[str, Any]]] = []
            for (_, _, item_result), enqueue_result in zip(
                queued_entries,
                list(enqueue_report.get("results") or []),
                strict=False,
            ):
                status = str(enqueue_result.get("status") or "received")
                inbox_id = str(enqueue_result.get("inbox_id") or "").strip()
                item_result["inbox_id"] = inbox_id
                if status == "duplicate":
                    item_result["route"] = "duplicate"
                    report["skipped"] += 1
                    report["item_results"].append(item_result)
                    continue
                if not inbox_id:
                    report["errors"].append(f"enqueue_missing_inbox_id:item[{item_result['item_index']}]")
                    report["skipped"] += 1
                    report["item_results"].append(item_result)
                    continue
                received_ids.append(inbox_id)
                received_results.append((inbox_id, item_result))

            if received_ids:
                extract_report = run_inbox_extract_worker(
                    conn=conn,
                    runtime_config=runtime_config,
                    limit=len(received_ids),
                )
                triage_report = run_inbox_triage_worker(
                    conn=conn,
                    llm_extract_runner=llm_extract_runner,
                    limit=len(received_ids),
                )
                write_report = run_inbox_write_worker(
                    conn=conn,
                    lane=lane,
                    limit=len(received_ids),
                )
                report["objects_written"] = int(write_report.get("objects_written", 0) or 0)
                report["relations_written"] = int(write_report.get("relations_written", 0) or 0)
                _append_worker_errors(report, extract_report=extract_report, triage_report=triage_report, write_report=write_report)

                write_results_by_id = {
                    str(result.get("inbox_id") or "").strip(): list(result.get("object_ids") or [])
                    for result in list(write_report.get("results") or [])
                    if str(result.get("status") or "") == "done"
                }

                for inbox_id, item_result in received_results:
                    inbox_row = _get_inbox_row(conn=conn, inbox_id=inbox_id)
                    if inbox_row is None:
                        report["errors"].append(f"inbox_row_missing:{inbox_id}")
                        report["skipped"] += 1
                        report["item_results"].append(item_result)
                        continue
                    report["processed"] += 1
                    route = str(inbox_row.get("route_decision") or "skipped").strip() or "skipped"
                    item_result["route"] = route
                    item_result["document_id"] = str(inbox_row.get("document_id") or item_result.get("document_id") or "").strip()
                    item_result["object_ids"] = write_results_by_id.get(inbox_id, [])
                    report["routes"][route] = int(report["routes"].get(route, 0) or 0) + 1
                    report["item_results"].append(item_result)

                _mark_ingest_done(conn=conn, inbox_ids=received_ids)
        else:
            _process_queued_entries_legacy(
                conn=conn,
                queued_entries=queued_entries,
                lane=lane,
                llm_extract_runner=llm_extract_runner,
                report=report,
            )

    try:
        report["index_report"] = refresh_index(conn, runtime_config=runtime_config)
    except Exception as exc:
        logger.warning("Index refresh failed: %s", exc)
        report["errors"].append(f"index_refresh: {exc}")

    return report


def triage_material(
    *,
    title: str,
    body: str,
    source_type: str,
    llm_runner: Callable[..., object] | None = None,
) -> Any:
    return semantic_extract_wave1_objects(
        title=title,
        body=body,
        source_type=source_type,
        llm_runner=llm_runner,
    )


def write_triage_result(
    *,
    conn: sqlite3.Connection,
    triage_result: Any,
    source_refs: list[dict[str, Any]],
    lane: str = "review_pending",
) -> dict[str, Any]:
    from services.app.knowledge_pipeline.pipeline import process_wave1_knowledge

    return process_wave1_knowledge(
        conn=conn,
        triage_result=triage_result,
        source_refs=source_refs,
        lane=lane,
    )


def mark_written_object_ids_dirty(
    *,
    conn: sqlite3.Connection,
    object_ids: list[str],
) -> int:
    normalized_ids = [str(object_id or "").strip() for object_id in list(object_ids or []) if str(object_id or "").strip()]
    if not normalized_ids:
        return 0
    marked = mark_index_dirty(conn, object_ids=normalized_ids, mutation_type="upsert")
    conn.commit()
    return marked


def archive_material_document(
    *,
    conn: sqlite3.Connection,
    title: str,
    body: str,
    source_type: str,
    provenance: dict[str, Any],
    archive_path: str,
    document_id: str | None = None,
    content_hash: str | None = None,
    metadata_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_body = str(body or "")
    normalized_hash = str(content_hash or "").strip() or hashlib.sha256(normalized_body.encode("utf-8")).hexdigest()
    existing = conn.execute(
        "SELECT id, file_path FROM documents WHERE content_hash = ? LIMIT 1",
        (normalized_hash,),
    ).fetchone()
    if existing is not None:
        existing_id = existing["id"] if not isinstance(existing, tuple) else existing[0]
        existing_path = existing["file_path"] if not isinstance(existing, tuple) else existing[1]
        return {
            "status": "duplicate",
            "document_id": str(existing_id or ""),
            "file_path": str(existing_path or ""),
        }

    now = datetime.now().astimezone().isoformat()
    normalized_document_id = str(document_id or uuid.uuid4())
    url = str(provenance.get("url", "") or "").strip()
    metadata = {
        **dict(provenance or {}),
        "capture_mode": str(provenance.get("capture_mode", "") or "quick_note").strip() or "quick_note",
        "material_lane": "archive_only",
        "promotion_status": "material_only",
        "archive_reason": "telegram_note_material",
        **dict(metadata_overrides or {}),
    }
    archive_file = _archive_material_body(
        archive_path=archive_path,
        document_id=normalized_document_id,
        title=title,
        source_type=source_type,
        content=normalized_body,
        url=url,
    )
    try:
        conn.execute(
            """
            INSERT INTO documents (
                id, title, url, source_type, content_hash, file_path, tags, metadata_json, chunk_count, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, '[]', ?, 0, ?)
            """,
            (
                normalized_document_id,
                title,
                url,
                source_type,
                normalized_hash,
                str(archive_file or ""),
                json.dumps(metadata, ensure_ascii=False),
                now,
            ),
        )
        # A1: 同步写入正文副表供 FTS 全文检索
        conn.execute(
            "INSERT OR REPLACE INTO documents_body (document_id, body) VALUES (?, ?)",
            (normalized_document_id, normalized_body),
        )
        conn.commit()
    except Exception:
        if archive_file is not None:
            archive_file.unlink(missing_ok=True)
        raise
    return {
        "status": "created",
        "document_id": normalized_document_id,
        "archive_path": str(archive_file or ""),
        "file_path": str(archive_file or ""),
    }


def _archive_material_body(
    *,
    archive_path: str,
    document_id: str,
    title: str,
    source_type: str,
    content: str,
    url: str,
) -> Path | None:
    root = str(archive_path or "").strip()
    if not root:
        return None
    now = datetime.now().astimezone()
    target_dir = Path(root).expanduser() / now.strftime("%Y") / now.strftime("%m")
    target_dir.mkdir(parents=True, exist_ok=True)
    file_path = target_dir / f"{document_id}.md"
    header = (
        "---\n"
        f'title: "{title}"\n'
        f'source_type: "{source_type}"\n'
        f"url: {url}\n"
        f"archived_at: {now.isoformat()}\n"
        "---\n\n"
    )
    file_path.write_text(header + content, encoding="utf-8")
    return file_path


def _resolve_item_body(item: dict[str, Any]) -> str:
    return str(item.get("content") or item.get("raw_content") or "")


def _prepare_compat_inbox_item(item: dict[str, Any]) -> dict[str, Any]:
    return dict(item or {})


def _append_worker_errors(
    report: dict[str, Any],
    *,
    extract_report: dict[str, Any],
    triage_report: dict[str, Any],
    write_report: dict[str, Any],
) -> None:
    for worker_name, worker_report in (
        ("extract", extract_report),
        ("triage", triage_report),
        ("write", write_report),
    ):
        for result in list(worker_report.get("results") or []):
            status = str(result.get("status") or "").strip()
            if status in {"done", "created", "duplicate"}:
                continue
            error = str(result.get("error") or "").strip()
            if error:
                report["errors"].append(f"{worker_name}:{error}")


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
        (str(table_name or "").strip(),),
    ).fetchone()
    return row is not None


def _get_inbox_row(*, conn: sqlite3.Connection, inbox_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM knowledge_inbox WHERE id = ?", (str(inbox_id or "").strip(),)).fetchone()
    if row is None:
        return None
    return dict(row)


def _mark_ingest_done(*, conn: sqlite3.Connection, inbox_ids: list[str]) -> None:
    normalized_ids = [str(inbox_id or "").strip() for inbox_id in list(inbox_ids or []) if str(inbox_id or "").strip()]
    if not normalized_ids:
        return
    placeholders = ",".join("?" for _ in normalized_ids)
    now = datetime.now().astimezone().isoformat()
    conn.execute(
        f"""
        UPDATE knowledge_inbox
        SET ingest_status = 'done',
            updated_at = ?
        WHERE id IN ({placeholders})
        """,
        [now, *normalized_ids],
    )
    conn.commit()


def _process_queued_entries_legacy(
    *,
    conn: sqlite3.Connection,
    queued_entries: list[tuple[int, dict[str, Any], dict[str, Any]]],
    lane: str,
    llm_extract_runner: Callable[..., object] | None,
    report: dict[str, Any],
) -> None:
    for item_index, item, item_result in queued_entries:
        title = str(item.get("title", "") or "").strip()
        body = _resolve_item_body(item).strip()
        source_type = str(item.get("source_type", "") or "unknown").strip()
        try:
            triage_result = triage_material(
                title=title,
                body=body,
                source_type=source_type,
                llm_runner=llm_extract_runner,
            )
            route = str(getattr(triage_result, "route", "") or "").strip() or "skipped"
            item_result["route"] = route
            item_result["item_index"] = item_index
            if route in {"knowledge", "review"}:
                write_result = write_triage_result(
                    conn=conn,
                    triage_result=triage_result,
                    source_refs=[
                        {
                            "document_id": str(item.get("document_id", "") or "").strip(),
                            "source_type": source_type,
                            "url": str((item.get("provenance") or {}).get("url", "") or "").strip(),
                            "run_id": str(item.get("run_id", "") or ((item.get("metadata") or {}).get("run_id", "")) or "").strip(),
                        }
                    ],
                    lane=lane,
                )
                object_ids = list((write_result.get("object_ids_by_type") or {}).values())
                mark_written_object_ids_dirty(conn=conn, object_ids=object_ids)
                item_result["object_ids"] = object_ids
                report["objects_written"] += int(write_result.get("written_count", 0) or 0)
                report["relations_written"] += int(write_result.get("relation_count", 0) or 0)
            report["processed"] += 1
            report["routes"][route] = int(report["routes"].get(route, 0) or 0) + 1
            report["item_results"].append(item_result)
        except Exception as exc:
            report["errors"].append(f"legacy_process:item[{item_index}]: {exc}")
            report["skipped"] += 1
            report["item_results"].append(item_result)
