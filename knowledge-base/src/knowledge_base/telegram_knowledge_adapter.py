"""Telegram Knowledge Adapter — unified knowledge entry via Telegram Bot.

Supports two product-semantic input families:
  1. URL-only messages          → enqueue URL materials
  2. Text-bearing messages      → enqueue a primary text material
     (pure text or text + URLs) while preserving embedded URLs as child refs

All outputs conform to the normalized ingress contract consumed by the
knowledge inbox pipeline. Extraction and CKR writing happen later in async
workers, not during Telegram polling.

Config reuse: reads TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID from existing
knowledge-base config (knowledge_base.config.load_config).
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

import httpx

from knowledge_base.store import get_telegram_state, set_telegram_state
from services.youtube.detector import is_youtube_url

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"

# Classification thresholds
URL_PATTERN = re.compile(r"https?://[^\s<>\"')\]]+")
LONG_TEXT_MIN_CHARS = 200  # texts >= this are "long text", below are "notes"
TELEGRAM_IMAGE_SOURCE_TYPE = "telegram_image"


def poll_telegram_knowledge(
    *,
    conn: sqlite3.Connection,
    bot_token: str,
    chat_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Poll Telegram for new messages and convert to normalized ingress items."""
    report: dict[str, Any] = {
        "provider": "telegram_knowledge",
        "status": "ok",
        "messages_received": 0,
        "url_items": 0,
        "text_items": 0,
        "attachment_items": 0,
        "image_items": 0,
        "longtext_items": 0,
        "note_items": 0,
        "extract_errors": 0,
    }

    if not bot_token or not chat_id:
        report["status"] = "missing_config"
        report["error"] = "TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID 未配置"
        return [], report

    target_chat_id = str(chat_id).strip()

    # Read cursor
    last_update_id = get_telegram_state(conn, "last_update_id")
    offset = int(last_update_id) + 1 if last_update_id else None

    updates = _call_get_updates(bot_token, offset)
    if not updates.get("ok") or not updates.get("result"):
        report["status"] = "no_new_messages"
        return [], report

    normalized_items: list[dict[str, Any]] = []
    max_update_id = int(last_update_id) if last_update_id else 0

    for update in updates["result"]:
        update_id = update.get("update_id", 0)
        max_update_id = max(max_update_id, update_id)

        message = update.get("message", {})
        msg_chat_id = str(message.get("chat", {}).get("id", ""))
        text = str(message.get("text", "") or "").strip()
        caption = str(message.get("caption", "") or "").strip()
        msg_date = message.get("date", 0)
        message_id = message.get("message_id")
        image_attachments = _extract_image_attachments(message)

        if msg_chat_id != target_chat_id:
            continue
        if not text and not caption and not image_attachments:
            continue

        report["messages_received"] += 1

        items = _classify_and_normalize(
            text=text or caption,
            msg_date=msg_date,
            update_id=update_id,
            chat_id=msg_chat_id,
            message_id=message_id,
            attachments=image_attachments,
            report=report,
        )
        normalized_items.extend(items)

    # Advance cursor
    if max_update_id > 0:
        set_telegram_state(conn, "last_update_id", str(max_update_id))

    return normalized_items, report


def _classify_and_normalize(
    *,
    text: str,
    msg_date: int,
    update_id: int,
    chat_id: str | None = None,
    message_id: int | str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    report: dict[str, Any],
) -> list[dict[str, Any]]:
    """Classify a single message and produce normalized_items."""
    now_iso = datetime.now(tz=timezone.utc).isoformat()
    msg_ts = (
        datetime.fromtimestamp(msg_date, tz=timezone.utc).isoformat()
        if msg_date > 0
        else now_iso
    )
    items: list[dict[str, Any]] = []
    normalized_attachments = list(attachments or [])
    caption_text = str(text or "").strip()

    urls = URL_PATTERN.findall(caption_text)
    remaining_text = caption_text
    for url in urls:
        remaining_text = remaining_text.replace(url, "").strip()

    primary_text_item: dict[str, Any] | None = None
    if remaining_text:
        primary_text_item = _normalize_text_message(
            text=remaining_text,
            msg_ts=msg_ts,
            update_id=update_id,
            chat_id=chat_id,
            message_id=message_id,
            embedded_urls=urls,
            mixed_message=bool(urls),
            report=report,
        )
        items.append(primary_text_item)

    for url_index, url in enumerate(urls):
        item = _normalize_url_message(
            url=url,
            context_text=remaining_text,
            msg_ts=msg_ts,
            update_id=update_id,
            chat_id=chat_id,
            message_id=message_id,
            url_index=url_index,
            parent_source_item_id=str((primary_text_item or {}).get("source_item_id") or "").strip(),
            embedded_urls=urls,
            report=report,
        )
        if item:
            items.append(item)

    if normalized_attachments:
        attachment_refs: list[dict[str, Any]] = []
        parent_source_item_id = str((primary_text_item or {}).get("source_item_id") or "").strip()
        for attachment_index, attachment in enumerate(normalized_attachments):
            item = _normalize_image_attachment(
                attachment=attachment,
                msg_ts=msg_ts,
                update_id=update_id,
                chat_id=chat_id,
                message_id=message_id,
                attachment_index=attachment_index,
                parent_source_item_id=parent_source_item_id,
                caption=caption_text,
                report=report,
            )
            items.append(item)
            attachment_refs.append(_attachment_ref_from_item(item))
        if primary_text_item and attachment_refs:
            primary_provenance = dict(primary_text_item.get("provenance") or {})
            primary_provenance["embedded_attachments"] = attachment_refs
            primary_text_item["provenance"] = primary_provenance

    return items


def _normalize_text_message(
    *,
    text: str,
    msg_ts: str,
    update_id: int,
    chat_id: str | None,
    message_id: int | str | None,
    embedded_urls: list[str],
    mixed_message: bool,
    report: dict[str, Any],
) -> dict[str, Any]:
    report["text_items"] = int(report.get("text_items", 0) or 0) + 1
    if len(text) >= LONG_TEXT_MIN_CHARS:
        report["longtext_items"] = int(report.get("longtext_items", 0) or 0) + 1
        return _normalize_longtext(
            text=text,
            msg_ts=msg_ts,
            update_id=update_id,
            chat_id=chat_id,
            message_id=message_id,
            embedded_urls=embedded_urls,
            mixed_message=mixed_message,
        )
    report["note_items"] = int(report.get("note_items", 0) or 0) + 1
    return _normalize_note(
        text=text,
        msg_ts=msg_ts,
        update_id=update_id,
        chat_id=chat_id,
        message_id=message_id,
        embedded_urls=embedded_urls,
        mixed_message=mixed_message,
    )


def _normalize_url_message(
    *,
    url: str,
    context_text: str,
    msg_ts: str,
    update_id: int,
    chat_id: str | None,
    message_id: int | str | None,
    url_index: int,
    parent_source_item_id: str,
    embedded_urls: list[str],
    report: dict[str, Any],
) -> dict[str, Any] | None:
    """Normalize URL messages without doing network extraction inline."""
    title = _title_from_url(url)
    report["url_items"] = int(report.get("url_items", 0) or 0) + 1
    source_type = "youtube_url" if is_youtube_url(url) else "telegram_url"
    capture_mode = "deferred_longform_extract" if source_type == "youtube_url" else "deferred_extract"
    provenance = {
        "url": url,
        "telegram_update_id": update_id,
        "telegram_chat_id": str(chat_id or "").strip(),
        "telegram_message_id": str(message_id or "").strip(),
        "received_at": msg_ts,
        "capture_mode": capture_mode,
        "context_text": context_text,
        "embedded_urls": list(embedded_urls or []),
    }
    if parent_source_item_id:
        provenance["parent_source_item_id"] = parent_source_item_id
    if source_type == "youtube_url":
        provenance["longform_input_ready"] = False
        provenance["longform_kind"] = "youtube_video"

    return {
        "title": title,
        "content": context_text,
        "url": url,
        "source_type": source_type,
        "status": "imported",
        "source_item_id": f"tg:{update_id}:url:{url_index}",
        "document_id": _stable_id(source_type, f"{update_id}:{url_index}:{url}"),
        "provenance": provenance,
    }


def _normalize_image_attachment(
    *,
    attachment: dict[str, Any],
    msg_ts: str,
    update_id: int,
    chat_id: str | None,
    message_id: int | str | None,
    attachment_index: int,
    parent_source_item_id: str,
    caption: str,
    report: dict[str, Any],
) -> dict[str, Any]:
    report["attachment_items"] = int(report.get("attachment_items", 0) or 0) + 1
    report["image_items"] = int(report.get("image_items", 0) or 0) + 1

    file_id = str(attachment.get("telegram_file_id") or "").strip()
    file_unique_id = str(attachment.get("telegram_file_unique_id") or "").strip()
    file_size = attachment.get("telegram_file_size")
    mime_type = str(attachment.get("mime_type") or "").strip()
    file_name = str(attachment.get("file_name") or "").strip()
    source_suffix = _compact_attachment_identifier(file_unique_id or file_id or str(attachment_index))
    message_part = str(message_id or update_id or attachment_index).strip() or str(update_id)
    provenance: dict[str, Any] = {
        "telegram_update_id": update_id,
        "telegram_chat_id": str(chat_id or "").strip(),
        "telegram_message_id": str(message_id or "").strip(),
        "telegram_file_id": file_id,
        "telegram_file_unique_id": file_unique_id,
        "attachment_kind": "image",
        "caption": caption,
        "received_at": msg_ts,
        "vision_extract_status": "pending",
    }
    if file_size not in (None, ""):
        provenance["telegram_file_size"] = int(file_size)
    if mime_type:
        provenance["mime_type"] = mime_type
    if file_name:
        provenance["telegram_file_name"] = file_name
    for key in ("width", "height", "photo_variant_count"):
        value = attachment.get(key)
        if value not in (None, ""):
            provenance[f"telegram_{key}"] = int(value)
    if parent_source_item_id:
        provenance["parent_source_item_id"] = parent_source_item_id

    return {
        "title": _derive_attachment_title(caption=caption, file_name=file_name),
        "content": "",
        "source_type": TELEGRAM_IMAGE_SOURCE_TYPE,
        "source_channel": "telegram",
        "lane": "interactive",
        "priority": 16,
        "status": "imported",
        "source_item_id": f"tg:{message_part}:image:{source_suffix}",
        "document_id": _stable_id(
            TELEGRAM_IMAGE_SOURCE_TYPE,
            f"{message_part}:{attachment_index}:{file_unique_id or file_id or source_suffix}",
        ),
        "provenance": provenance,
    }


def _normalize_longtext(
    *,
    text: str,
    msg_ts: str,
    update_id: int,
    chat_id: str | None,
    message_id: int | str | None,
    embedded_urls: list[str],
    mixed_message: bool,
) -> dict[str, Any]:
    """Normalize a long text message as article-grade knowledge material."""
    title = _derive_title(text)
    return {
        "title": title,
        "content": text,
        "source_type": "telegram_longtext",
        "status": "imported",
        "source_item_id": f"tg:{update_id}:longtext",
        "document_id": _stable_id("telegram_longtext", text),
        "provenance": {
            "telegram_update_id": update_id,
            "telegram_chat_id": str(chat_id or "").strip(),
            "telegram_message_id": str(message_id or "").strip(),
            "received_at": msg_ts,
            "capture_mode": "manual_paste",
            "message_kind": "mixed_text" if mixed_message else "text_only",
            "embedded_urls": list(embedded_urls or []),
        },
    }


def _normalize_note(
    *,
    text: str,
    msg_ts: str,
    update_id: int,
    chat_id: str | None,
    message_id: int | str | None,
    embedded_urls: list[str],
    mixed_message: bool,
) -> dict[str, Any]:
    """Normalize a short Telegram text as a knowledge-bound primary material."""
    title = _derive_title(text, max_len=60)
    return {
        "title": title,
        "content": text,
        "source_type": "telegram_note",
        "status": "imported",
        "source_item_id": f"tg:{update_id}:note",
        "document_id": _stable_id("telegram_note", text),
        "provenance": {
            "telegram_update_id": update_id,
            "telegram_chat_id": str(chat_id or "").strip(),
            "telegram_message_id": str(message_id or "").strip(),
            "received_at": msg_ts,
            "capture_mode": "quick_note",
            "message_kind": "mixed_text" if mixed_message else "text_only",
            "embedded_urls": list(embedded_urls or []),
        },
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _derive_title(text: str, max_len: int = 80) -> str:
    """Extract first meaningful line as title."""
    first_line = text.split("\n")[0].strip()
    if len(first_line) > max_len:
        return first_line[:max_len - 3] + "..."
    return first_line or "Telegram 消息"


def _derive_attachment_title(*, caption: str, file_name: str, max_len: int = 80) -> str:
    if caption.strip():
        return _derive_title(caption.strip(), max_len=max_len)
    if file_name:
        if len(file_name) > max_len:
            return file_name[:max_len - 3] + "..."
        return file_name
    return "Telegram 图片"


def _title_from_url(url: str) -> str:
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return parsed.netloc or url[:60]
    except Exception:
        return url[:60]


def _stable_id(prefix: str, content: str) -> str:
    raw = f"{prefix}:{content}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _extract_image_attachments(message: dict[str, Any]) -> list[dict[str, Any]]:
    attachments: list[dict[str, Any]] = []
    raw_photos = message.get("photo")
    if isinstance(raw_photos, list) and raw_photos:
        preferred_photo = _select_preferred_photo(raw_photos)
        if preferred_photo:
            attachments.append(
                {
                    "telegram_file_id": str(preferred_photo.get("file_id") or "").strip(),
                    "telegram_file_unique_id": str(preferred_photo.get("file_unique_id") or "").strip(),
                    "telegram_file_size": preferred_photo.get("file_size"),
                    "width": preferred_photo.get("width"),
                    "height": preferred_photo.get("height"),
                    "photo_variant_count": len(raw_photos),
                }
            )

    document = message.get("document")
    if isinstance(document, dict):
        mime_type = str(document.get("mime_type") or "").strip()
        if mime_type.lower().startswith("image/"):
            attachments.append(
                {
                    "telegram_file_id": str(document.get("file_id") or "").strip(),
                    "telegram_file_unique_id": str(document.get("file_unique_id") or "").strip(),
                    "telegram_file_size": document.get("file_size"),
                    "mime_type": mime_type,
                    "file_name": str(document.get("file_name") or "").strip(),
                }
            )
    return attachments


def _select_preferred_photo(photos: list[dict[str, Any]]) -> dict[str, Any]:
    selected = photos[-1]
    selected_size = _safe_int(selected.get("file_size"))
    for candidate in photos:
        candidate_size = _safe_int(candidate.get("file_size"))
        if candidate_size >= selected_size:
            selected = candidate
            selected_size = candidate_size
    return dict(selected)


def _attachment_ref_from_item(item: dict[str, Any]) -> dict[str, Any]:
    provenance = dict(item.get("provenance") or {})
    ref: dict[str, Any] = {
        "source_item_id": str(item.get("source_item_id") or "").strip(),
        "attachment_kind": str(provenance.get("attachment_kind") or "").strip() or "attachment",
        "title": str(item.get("title") or "").strip(),
    }
    for key in (
        "telegram_file_id",
        "telegram_file_unique_id",
        "telegram_file_name",
        "mime_type",
        "telegram_file_size",
        "telegram_width",
        "telegram_height",
    ):
        value = provenance.get(key)
        if value not in (None, "", []):
            ref[key] = value
    return ref


def _compact_attachment_identifier(raw_value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "", str(raw_value or ""))
    if cleaned:
        return cleaned[:16]
    return _stable_id("telegram_attachment", str(raw_value or "attachment"))[:16]


def _safe_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _call_get_updates(bot_token: str, offset: int | None = None) -> dict:
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/getUpdates"
    params: dict[str, Any] = {"timeout": 5}
    if offset is not None:
        params["offset"] = offset
    try:
        response = httpx.get(url, params=params, timeout=30.0)
        response.raise_for_status()
        return response.json()
    except Exception as exc:
        logger.warning("Telegram getUpdates failed: %s", exc)
        return {"ok": False, "result": []}


def send_reply(bot_token: str, chat_id: str, text: str) -> None:
    """Send a reply message via Bot API."""
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    try:
        httpx.post(url, json={"chat_id": chat_id, "text": text}, timeout=30.0)
    except Exception as exc:
        logger.warning("Telegram reply failed: %s", exc)
