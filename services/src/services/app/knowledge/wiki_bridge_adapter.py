"""Bridge curated world-intelligence materials into the unified knowledge lane."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.app.world_intelligence_ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)

_IMPORTANCE_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def bridge_intelligence_wiki_to_knowledge(
    wi_db_path: str,
    *,
    period: str = "weekly",
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    min_importance: str = "high",
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Produce normalized_items from curated intelligence event lines.

    The bridge intentionally reads structured world-intelligence tables directly
    instead of re-parsing rendered markdown. Output stays in the material lane
    via source_type=wiki_bridge and then flows through knowledge_process.py.
    """
    normalized_period = str(period or "weekly").strip().lower()
    if normalized_period not in {"weekly", "monthly"}:
        raise ValueError("period must be weekly or monthly")

    db_path = str(Path(wi_db_path).expanduser())
    init_world_intelligence_tables(db_path)
    current = now or datetime.now(UTC)
    effective_year = int(year or current.isocalendar().year if normalized_period == "weekly" else year or current.year)
    effective_week = int(week or current.isocalendar().week) if normalized_period == "weekly" else None
    effective_month = int(month or current.month) if normalized_period == "monthly" else None
    period_key = (
        f"{effective_year}-W{effective_week:02d}"
        if normalized_period == "weekly"
        else f"{effective_year}-{effective_month:02d}"
    )
    threshold = _IMPORTANCE_ORDER.get(str(min_importance or "high").strip(), 3)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        conn.row_factory = __import__("sqlite3").Row
        query = """
            SELECT event_id, title_cn, title_original, summary_cn, main_category,
                   topic_tags_json, importance_judgement, continuity_state,
                   why_included, first_seen_at, last_seen_at,
                   window_bucket_week, window_bucket_month, primary_geo
            FROM world_intel_events
            WHERE active_in_window = 1
        """
        if normalized_period == "weekly":
            query += " AND window_bucket_week = ?"
            rows = conn.execute(query + " ORDER BY last_seen_at DESC, created_at DESC", (period_key,)).fetchall()
        else:
            query += " AND window_bucket_month = ?"
            rows = conn.execute(query + " ORDER BY last_seen_at DESC, created_at DESC", (period_key,)).fetchall()

        all_event_ids = [str(row["event_id"] or "") for row in rows if str(row["event_id"] or "").strip()]
        sources_by_event = _load_sources_by_event(conn, event_ids=all_event_ids)
        updates_by_event = _load_updates_by_event(conn, event_ids=all_event_ids)

    normalized_items: list[dict[str, Any]] = []
    included = 0
    skipped_low_importance = 0

    for row in rows:
        importance = str(row["importance_judgement"] or "low").strip()
        if _IMPORTANCE_ORDER.get(importance, 0) < threshold:
            skipped_low_importance += 1
            continue

        event_id = str(row["event_id"] or "").strip()
        title = str(row["title_cn"] or row["title_original"] or event_id).strip()
        if not event_id or not title:
            continue
        included += 1
        tags = _safe_json_list(row["topic_tags_json"])
        sources = sources_by_event.get(event_id, [])
        updates = updates_by_event.get(event_id, [])
        content = _render_bridge_material(
            title=title,
            summary=str(row["summary_cn"] or "").strip(),
            main_category=str(row["main_category"] or "").strip(),
            importance=importance,
            continuity_state=str(row["continuity_state"] or "").strip(),
            primary_geo=str(row["primary_geo"] or "").strip(),
            why_included=str(row["why_included"] or "").strip(),
            first_seen_at=str(row["first_seen_at"] or "").strip(),
            last_seen_at=str(row["last_seen_at"] or "").strip(),
            tags=tags,
            sources=sources,
            updates=updates,
            period=normalized_period,
            period_key=period_key,
        )
        normalized_items.append(
            {
                "title": title,
                "content": content,
                "source_type": "wiki_bridge",
                "status": "imported",
                "document_id": f"wiki-bridge::{normalized_period}::{period_key}::{event_id}",
                "provenance": {
                    "bridge_source": "world_intelligence",
                    "event_id": event_id,
                    "period": normalized_period,
                    "period_key": period_key,
                    "importance": importance,
                    "main_category": str(row["main_category"] or "").strip(),
                    "topic_tags": tags,
                    "window_bucket_week": str(row["window_bucket_week"] or "").strip(),
                    "window_bucket_month": str(row["window_bucket_month"] or "").strip(),
                    "capture_mode": "wiki_bridge",
                    "source_urls": [str(item.get("url", "") or "").strip() for item in sources if str(item.get("url", "") or "").strip()],
                },
            }
        )

    report = {
        "status": "ok",
        "period": normalized_period,
        "period_key": period_key,
        "items": len(normalized_items),
        "included_events": included,
        "skipped_low_importance": skipped_low_importance,
        "min_importance": min_importance,
    }
    return normalized_items, report


def _load_sources_by_event(conn, *, event_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, publisher, url, source_type, published_at, title_original
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        ORDER BY published_at DESC, url ASC
        """,
        event_ids,
    ).fetchall()
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        event_id = str(row["event_id"] or "").strip()
        result.setdefault(event_id, []).append(
            {
                "publisher": str(row["publisher"] or "").strip(),
                "url": str(row["url"] or "").strip(),
                "source_type": str(row["source_type"] or "").strip(),
                "published_at": str(row["published_at"] or "").strip(),
                "title_original": str(row["title_original"] or "").strip(),
            }
        )
    return result


def _load_updates_by_event(conn, *, event_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, update_kind, title_cn, summary_cn, importance_judgement,
               created_at, sources_json
        FROM world_intel_event_updates
        WHERE event_id IN ({placeholders})
          AND update_kind NOT LIKE 'manual_%'
        ORDER BY created_at DESC
        """,
        event_ids,
    ).fetchall()
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        event_id = str(row["event_id"] or "").strip()
        result.setdefault(event_id, []).append(
            {
                "update_kind": str(row["update_kind"] or "").strip(),
                "title_cn": str(row["title_cn"] or "").strip(),
                "summary_cn": str(row["summary_cn"] or "").strip(),
                "importance_judgement": str(row["importance_judgement"] or "").strip(),
                "created_at": str(row["created_at"] or "").strip(),
                "sources": _safe_json_list_of_dicts(row["sources_json"]),
            }
        )
    return result


def _render_bridge_material(
    *,
    title: str,
    summary: str,
    main_category: str,
    importance: str,
    continuity_state: str,
    primary_geo: str,
    why_included: str,
    first_seen_at: str,
    last_seen_at: str,
    tags: list[str],
    sources: list[dict[str, Any]],
    updates: list[dict[str, Any]],
    period: str,
    period_key: str,
) -> str:
    lines = [
        f"# {title}",
        "",
        "## Bridge Context",
        "- bridge_source: world_intelligence",
        f"- period: {period}",
        f"- period_key: {period_key}",
        f"- importance: {importance}",
        f"- continuity_state: {continuity_state or 'unknown'}",
        f"- category: {main_category or '未分类'}",
        f"- geo: {primary_geo or 'global'}",
        f"- first_seen_at: {first_seen_at or 'unknown'}",
        f"- last_seen_at: {last_seen_at or 'unknown'}",
        "",
        "## Summary",
        summary or "暂无摘要。",
        "",
    ]
    if why_included:
        lines.extend(["## Why Included", why_included, ""])
    if tags:
        lines.extend(["## Topic Tags", ", ".join(tags), ""])
    if updates:
        lines.extend(["## Update Timeline", ""])
        for item in updates[:6]:
            lines.append(
                f"- [{item.get('created_at', '')[:16]}] "
                f"{item.get('update_kind', 'update')} / {item.get('importance_judgement', '')}: "
                f"{item.get('summary_cn') or item.get('title_cn') or ''}".strip()
            )
        lines.append("")
    if sources:
        lines.extend(["## Source URLs", ""])
        seen_urls: set[str] = set()
        for item in sources[:12]:
            url = str(item.get("url", "") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            publisher = str(item.get("publisher", "") or "unknown").strip()
            source_title = str(item.get("title_original", "") or "").strip()
            label = f"{publisher}: {source_title}" if source_title else publisher
            lines.append(f"- {label} | {url}")
        lines.append("")
    return "\n".join(lines).strip()


def _safe_json_list(value: Any) -> list[str]:
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _safe_json_list_of_dicts(value: Any) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [dict(item) for item in parsed if isinstance(item, dict)]
