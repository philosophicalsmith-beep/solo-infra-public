"""Read-only tool for listing knowledge inbox material pool dead letters."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
import sqlite3

from services.knowledge.runtime import open_existing_knowledge_db
from services.knowledge.store_api import (
    count_knowledge_inbox_dead_letters,
    list_knowledge_inbox_dead_letters,
)

DEFAULT_DEAD_LETTERS_LIMIT = 50
MAX_DEAD_LETTERS_LIMIT = 200


def build_knowledge_material_pool_dead_letters(
    *,
    runtime_config: dict,
    limit: int = DEFAULT_DEAD_LETTERS_LIMIT,
    offset: int = 0,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""

    normalized_limit = min(max(int(limit or DEFAULT_DEAD_LETTERS_LIMIT), 1), MAX_DEAD_LETTERS_LIMIT)
    normalized_offset = max(int(offset or 0), 0)
    normalized_lane = str(lane_filter or "routine").strip() or "routine"
    normalized_failure_stage = str(failure_stage_filter or "").strip().lower()

    base_payload = {
        "status": "ok",
        "surface": "knowledge_material_pool_dead_letters",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "lane_filter": normalized_lane,
        "failure_stage_filter": normalized_failure_stage,
    }

    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            **base_payload,
            "status": "degraded",
            "reason": "knowledge_base_not_initialized",
            "total_count": 0,
            "limit": normalized_limit,
            "offset": normalized_offset,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }

    try:
        with open_existing_knowledge_db(normalized_db_path) as conn:
            total_count = count_knowledge_inbox_dead_letters(
                conn,
                lane_filter=normalized_lane,
                failure_stage_filter=normalized_failure_stage,
            )
            raw_items = list_knowledge_inbox_dead_letters(
                conn,
                lane_filter=normalized_lane,
                failure_stage_filter=normalized_failure_stage,
                limit=normalized_limit,
                offset=normalized_offset,
            )
            items = [
                _build_dead_letter_item(item)
                for item in (raw_items or [])
            ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            **base_payload,
            "status": "degraded",
            "reason": "knowledge_schema_not_ready",
            "total_count": 0,
            "limit": normalized_limit,
            "offset": normalized_offset,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }

    next_offset = normalized_offset + len(items) if normalized_offset + len(items) < total_count else None
    has_more = next_offset is not None

    return {
        **base_payload,
        "total_count": total_count,
        "limit": normalized_limit,
        "offset": normalized_offset,
        "next_offset": next_offset,
        "has_more": has_more,
        "items": items,
    }


def _is_youtube_url(url: str) -> bool:
    """Mirrors _knowledge_inbox_youtube_url_sql() from store_inbox.py."""
    if not url:
        return False
    lower = url.lower()
    return (
        "youtu.be/" in lower
        or "youtube.com/watch" in lower
        or "youtube.com/embed/" in lower
    )


def _effective_lane(item: dict) -> str:
    lane = str(item.get("lane") or "").strip()
    if lane:
        return lane
    source_type = str(item.get("source_type") or "").strip()
    source_channel = str(item.get("source_channel") or "").strip()
    url = str(item.get("url") or "").strip()
    if (source_type in {"youtube_url", "youtube_transcript", "longform_video", "podcast_audio"}
        or _is_youtube_url(url)):
        return "longform_video"
    if source_type == "wiki_bridge":
        return "system_bridge"
    if source_type in {"telegram_url", "telegram_longtext", "telegram_note", "telegram_text", "telegram_image", "telegram_attachment"}:
        return "interactive"
    if source_channel.lower() in {"webui", "manual", "cli"}:
        return "interactive"
    return "routine"


def _build_dead_letter_item(item: dict) -> dict:
    extract_status = str(item.get("extract_status") or "").strip()
    triage_status = str(item.get("triage_status") or "").strip()
    write_status = str(item.get("write_status") or "").strip()

    failure_stage = ""
    if write_status == "dead_letter":
        failure_stage = "write"
    elif triage_status == "dead_letter":
        failure_stage = "triage"
    elif extract_status == "dead_letter":
        failure_stage = "extract"

    failure_reason = _derive_failure_reason(item, failure_stage)
    raw_content = str(item.get("raw_content") or "")
    raw_content_excerpt = " ".join(raw_content.split())[:280]

    return {
        "inbox_id": str(item.get("id") or "").strip(),
        "title": str(item.get("title") or "").strip(),
        "source_url": str(item.get("url") or "").strip(),
        "source_type": str(item.get("source_type") or "").strip(),
        "source_channel": str(item.get("source_channel") or "").strip(),
        "lane": _effective_lane(item),
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
        "retry_count": int(item.get("attempt_count") or 0),
        "next_retry_at": str(item.get("next_retry_at") or "").strip(),
        "created_at": str(item.get("created_at") or "").strip(),
        "updated_at": str(item.get("updated_at") or "").strip(),
        "extract_status": extract_status,
        "triage_status": triage_status,
        "write_status": write_status,
        "document_id": str(item.get("document_id") or "").strip(),
        "route_decision": str(item.get("route_decision") or "").strip(),
        "raw_content_excerpt": raw_content_excerpt,
    }


def _derive_failure_reason(item: dict, failure_stage: str) -> str:
    last_error = str(item.get("last_error") or "").strip()
    if last_error:
        return last_error

    raw_provenance = item.get("provenance_json")
    provenance: dict = {}
    if isinstance(raw_provenance, str) and raw_provenance.strip():
        try:
            provenance = dict(json.loads(raw_provenance))
        except (TypeError, ValueError, json.JSONDecodeError):
            provenance = {}

    error_kind = (
        str(provenance.get("last_error_kind") or "").strip()
        or str(provenance.get(f"{failure_stage}_error_kind") or "").strip()
    )
    if error_kind:
        return error_kind

    return "unknown"
