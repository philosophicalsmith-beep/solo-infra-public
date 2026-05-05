"""Knowledge inbox ingress helpers.

Source adapters normalize raw source payloads into a shared material contract.
This module converts those ingress items into `knowledge_inbox` rows so source
pollers stop writing CKR synchronously.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from services.knowledge.store_api import (
    enqueue_knowledge_inbox_item,
    get_knowledge_inbox_item,
    patch_knowledge_inbox_provenance,
)


def enqueue_normalized_items_to_inbox(
    *,
    conn: sqlite3.Connection,
    normalized_items: list[dict[str, Any]],
    source_name: str = "",
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "status": "ok",
        "total_items": len(list(normalized_items or [])),
        "received": 0,
        "duplicate": 0,
        "errors": [],
        "results": [],
    }

    for index, item in enumerate(list(normalized_items or [])):
        try:
            result = enqueue_knowledge_inbox_item(
                conn,
                _normalized_item_to_inbox_row(
                    item=item,
                    source_name=source_name,
                    item_index=index,
                ),
            )
            report["results"].append({"item_index": index, **result})
            report[str(result.get("status") or "received")] = int(
                report.get(str(result.get("status") or "received"), 0) or 0
            ) + 1
        except Exception as exc:
            report["errors"].append(f"item[{index}]: {exc}")

    if report["errors"]:
        report["status"] = "partial" if (report["received"] or report["duplicate"]) else "error"

    _write_back_duplicate_url_refs(
        conn=conn,
        normalized_items=list(normalized_items or []),
        report_results=report["results"],
    )

    return report


def _write_back_duplicate_url_refs(
    *,
    conn: sqlite3.Connection,
    normalized_items: list[dict[str, Any]],
    report_results: list[dict[str, Any]],
) -> None:
    """For each URL child that was deduped, write a reference back to the parent's provenance.

    This preserves end-to-end traceability: even if the URL child already existed,
    the parent text item will carry a `deduped_embedded_url_refs` list so users can
    trace which existing inbox row the URL resolved to.
    """
    # Build source_item_id -> inbox_id for items that were freshly received
    parent_sid_to_inbox_id: dict[str, str] = {}
    for result in report_results:
        if result.get("status") == "received":
            idx = result.get("item_index")
            if idx is None or idx >= len(normalized_items):
                continue
            item = normalized_items[idx]
            sid = str(item.get("source_item_id") or "").strip()
            iid = str(result.get("inbox_id") or "").strip()
            if sid and iid:
                parent_sid_to_inbox_id[sid] = iid

    for result in report_results:
        if result.get("status") != "duplicate":
            continue
        idx = result.get("item_index")
        if idx is None or idx >= len(normalized_items):
            continue
        item = normalized_items[idx]
        source_type = str(item.get("source_type") or "").strip()
        # Only process URL-typed child items that may have a parent
        if source_type not in {"telegram_url", "youtube_url"}:
            continue
        provenance = dict(item.get("provenance") or {})
        parent_source_item_id = str(provenance.get("parent_source_item_id") or "").strip()
        if not parent_source_item_id:
            continue
        parent_inbox_id = parent_sid_to_inbox_id.get(parent_source_item_id, "")
        if not parent_inbox_id:
            continue

        url = str(item.get("url") or "").strip()
        source_item_id = str(item.get("source_item_id") or "").strip()
        existing_inbox_id = str(result.get("inbox_id") or "").strip()
        existing_source_item_id = str(result.get("existing_source_item_id") or "").strip()

        deduped_ref: dict[str, Any] = {
            "url": url,
            "source_item_id": source_item_id,
            "duplicate_of_inbox_id": existing_inbox_id,
            "parent_source_item_id": parent_source_item_id,
        }
        if existing_source_item_id:
            deduped_ref["existing_source_item_id"] = existing_source_item_id

        parent_item = get_knowledge_inbox_item(conn, parent_inbox_id)
        if parent_item is None:
            continue
        current_refs = list((parent_item.get("provenance") or {}).get("deduped_embedded_url_refs") or [])
        current_refs.append(deduped_ref)
        patch_knowledge_inbox_provenance(
            conn,
            inbox_id=parent_inbox_id,
            provenance_updates={"deduped_embedded_url_refs": current_refs},
        )


def _normalized_item_to_inbox_row(
    *,
    item: dict[str, Any],
    source_name: str,
    item_index: int,
) -> dict[str, Any]:
    normalized = dict(item or {})
    provenance = dict(normalized.get("provenance") or {})
    source_type = str(normalized.get("source_type") or "").strip()
    title = str(normalized.get("title") or "").strip()
    if not source_type:
        raise ValueError("normalized item missing source_type")
    if not title:
        raise ValueError("normalized item missing title")

    url = str(normalized.get("url") or provenance.get("url") or "").strip()
    raw_content = str(normalized.get("raw_content") or normalized.get("content") or "")
    legacy_document_id = str(normalized.get("document_id") or "").strip()
    extract_status = str(normalized.get("extract_status") or "").strip() or "pending"
    document_id = legacy_document_id if extract_status == "done" else ""
    source_item_id = _resolve_source_item_id(
        normalized=normalized,
        provenance=provenance,
        url=url,
        item_index=item_index,
    )
    content_hash = str(normalized.get("content_hash") or "").strip() or _compute_content_hash(
        source_type=source_type,
        title=title,
        url=url,
        raw_content=raw_content,
    )

    inbox_row = {
        "source_type": source_type,
        "source_channel": str(source_name or normalized.get("source_channel") or source_type.split("_", 1)[0]).strip(),
        "source_item_id": source_item_id,
        "title": title,
        "url": url,
        "content_hash": content_hash,
        "raw_content": raw_content,
        "raw_payload": {
            **normalized,
            "provenance": provenance,
            "legacy_document_id": legacy_document_id,
        },
        "provenance": provenance,
        "document_id": document_id,
        "extract_status": extract_status,
        "route_hint": _derive_route_hint(source_type),
    }
    if normalized.get("lane") not in (None, ""):
        inbox_row["lane"] = normalized.get("lane")
    if normalized.get("priority") not in (None, ""):
        inbox_row["priority"] = normalized.get("priority")
    return inbox_row


def _resolve_source_item_id(
    *,
    normalized: dict[str, Any],
    provenance: dict[str, Any],
    url: str,
    item_index: int,
) -> str:
    explicit = str(normalized.get("source_item_id") or "").strip()
    if explicit:
        return explicit

    for key in ("freshrss_id", "telegram_update_id"):
        value = str(provenance.get(key) or "").strip()
        if value:
            if key == "telegram_update_id" and url:
                return f"tg:{value}:{_short_hash(url)}"
            return value

    legacy_document_id = str(normalized.get("document_id") or "").strip()
    if legacy_document_id:
        return legacy_document_id
    if url:
        return url
    return f"fallback:{item_index}:{_short_hash(str(normalized))}"


def _derive_route_hint(source_type: str) -> str:
    if source_type.startswith("telegram_"):
        return "telegram_material"
    if source_type == "freshrss_knowledge":
        return "knowledge_feed"
    return "knowledge_material"

def _compute_content_hash(
    *,
    source_type: str,
    title: str,
    url: str,
    raw_content: str,
) -> str:
    raw = f"{source_type}\n{title}\n{url}\n{raw_content}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
