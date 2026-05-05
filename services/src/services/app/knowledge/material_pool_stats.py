"""Read-model helpers for knowledge inbox material-pool summary stats."""

from __future__ import annotations

from datetime import datetime
import json
import sqlite3


MATERIAL_POOL_LABELS = {
    "interactive_extract_pending": "人工入口待处理",
    "interactive_retry_waiting": "人工入口待重试",
    "interactive_dead_letter": "人工入口死信",
    "routine_extract_pending": "自动材料待抽取",
    "routine_triage_pending": "自动材料待分流/落库",
    "routine_retry_waiting": "自动材料待重试",
    "routine_dead_letter": "自动材料死信",
    "longform_waiting_transcript": "长视频待处理",
    "longform_retry_waiting": "长视频待重试",
    "longform_dead_letter": "长视频死信",
    "system_bridge_pending": "系统桥接待处理",
}
_PENDING_STATUSES = {"pending", "processing"}


def empty_knowledge_material_pool_stats(*, now: datetime | None = None) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    return {
        "summary": {
            "interactive_extract_pending": 0,
            "interactive_retry_waiting": 0,
            "interactive_dead_letter": 0,
            "routine_extract_pending": 0,
            "routine_triage_pending": 0,
            "routine_retry_waiting": 0,
            "routine_dead_letter": 0,
            "longform_waiting_transcript": 0,
            "longform_retry_waiting": 0,
            "longform_dead_letter": 0,
            "system_bridge_pending": 0,
            "last_computed_at": current.isoformat(),
        },
        "labels": dict(MATERIAL_POOL_LABELS),
    }


def build_knowledge_material_pool_stats(
    conn: sqlite3.Connection,
    *,
    now: datetime | None = None,
) -> dict:
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_inbox' LIMIT 1"
    ).fetchone()
    if table_row is None:
        return empty_knowledge_material_pool_stats(now=now)

    columns = {
        str(row[1] if isinstance(row, tuple) else row["name"])
        for row in conn.execute("PRAGMA table_info(knowledge_inbox)").fetchall()
    }
    rows = conn.execute(
        f"""
        SELECT
            source_type,
            {"source_channel" if "source_channel" in columns else "'' AS source_channel"},
            url,
            {"lane" if "lane" in columns else "'' AS lane"},
            extract_status,
            triage_status,
            write_status,
            {"provenance_json" if "provenance_json" in columns else "'{}' AS provenance_json"}
        FROM knowledge_inbox
        """
    ).fetchall()
    payload = empty_knowledge_material_pool_stats(now=now)
    summary = dict(payload["summary"])
    for row in rows:
        item = dict(row)
        lane = _effective_lane(item)
        extract_status = str(item.get("extract_status") or "").strip()
        triage_status = str(item.get("triage_status") or "").strip()
        write_status = str(item.get("write_status") or "").strip()
        stage_statuses = {extract_status, triage_status, write_status}
        longform_detail_status = _longform_detail_status(item)

        if lane == "interactive":
            if "dead_letter" in stage_statuses:
                summary["interactive_dead_letter"] += 1
            elif "failed" in stage_statuses:
                summary["interactive_retry_waiting"] += 1
            elif _has_pending_stage(extract_status, triage_status, write_status):
                summary["interactive_extract_pending"] += 1
            continue

        if lane == "routine":
            if "dead_letter" in stage_statuses:
                summary["routine_dead_letter"] += 1
            elif "failed" in stage_statuses:
                summary["routine_retry_waiting"] += 1
            elif extract_status in _PENDING_STATUSES:
                summary["routine_extract_pending"] += 1
            elif extract_status == "done" and _has_pending_stage(triage_status, write_status):
                summary["routine_triage_pending"] += 1
            continue

        if lane == "longform_video":
            if "dead_letter" in stage_statuses:
                summary["longform_dead_letter"] += 1
            elif longform_detail_status in {"transcript_missing", "longform_blocked"}:
                summary["longform_waiting_transcript"] += 1
            elif "failed" in stage_statuses:
                summary["longform_retry_waiting"] += 1
            elif _has_pending_stage(extract_status, triage_status, write_status):
                summary["longform_waiting_transcript"] += 1
            continue

        if lane == "system_bridge":
            if (
                "dead_letter" in stage_statuses
                or "failed" in stage_statuses
                or _has_pending_stage(extract_status, triage_status, write_status)
            ):
                summary["system_bridge_pending"] += 1

    payload["summary"] = summary
    return payload


def _effective_lane(item: dict) -> str:
    lane = str(item.get("lane") or "").strip()
    if lane:
        return lane
    source_type = str(item.get("source_type") or "").strip().lower()
    source_channel = str(item.get("source_channel") or "").strip().lower()
    url = str(item.get("url") or "").strip().lower()
    if source_type in {"youtube_url", "youtube_transcript", "longform_video", "podcast_audio"} or (
        "youtube.com/" in url or "youtu.be/" in url
    ):
        return "longform_video"
    if source_type == "wiki_bridge":
        return "system_bridge"
    if source_type in {"telegram_url", "telegram_longtext", "telegram_note"}:
        return "interactive"
    if source_channel in {"webui", "manual", "cli"}:
        return "interactive"
    return "routine"


def _longform_detail_status(item: dict) -> str:
    raw_provenance = item.get("provenance_json")
    provenance: dict = {}
    if isinstance(raw_provenance, str) and raw_provenance.strip():
        try:
            provenance = dict(json.loads(raw_provenance))
        except (TypeError, ValueError, json.JSONDecodeError):
            provenance = {}
    return str(
        provenance.get("longform_detail_status")
        or provenance.get("longform_sub_status")
        or provenance.get("longform_status")
        or ""
    ).strip()


def _has_pending_stage(*statuses: str) -> bool:
    return any(str(status or "").strip() in _PENDING_STATUSES for status in statuses)
