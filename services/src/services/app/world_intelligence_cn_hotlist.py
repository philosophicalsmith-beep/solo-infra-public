"""Chinese hotlist source adapters for world intelligence."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import httpx

from services.app.world_intelligence_ingest import (
    compute_window,
    connect_world_intelligence_db,
    init_world_intelligence_tables,
    persist_world_intel_fetch_run,
    record_world_intel_raw_items,
)
from services.app.world_intelligence_hotlist_projection import build_hotlist_projection
from services.app.world_intelligence_models import canonical_domain, format_dt, normalize_text, parse_dt, stable_source_item_id
from services.app.world_intelligence_sources import (
    load_world_intelligence_fixture_rows,
    normalize_cluster_hints,
    stable_world_intelligence_batch_id,
)

DEFAULT_DAILYHOT_BASE_URL = "https://api-hot.imsyy.top"
DEFAULT_DAILYHOT_TIMEOUT_SECONDS = 20.0
DEFAULT_WEIBO_HOT_URL = "https://weibo.com/ajax/side/hotSearch"
DEFAULT_DAILYHOT_SITES = (
    "thepaper",
    "qq-news",
    "sina-news",
    "netease-news",
    "toutiao",
    "baidu",
    "weibo",
    "zhihu",
)
_HOTLIST_FRESH_SECONDS = 45 * 60
_HOTLIST_LAGGING_SECONDS = 3 * 60 * 60
_HOTLIST_INTAKE_RECEIPT_TABLE = "world_intel_hotlist_intake_receipts"
RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME = "record_hotlist_candidate_v1"


def normalize_cn_hotlist_items(rows: list[dict[str, Any]], *, fetched_at: str | None = None) -> list[dict[str, Any]]:
    effective_fetched_at = str(fetched_at or format_dt())
    normalized: list[dict[str, Any]] = []
    for row in list(rows or []):
        url = str(row.get("url") or row.get("mobileUrl") or "").strip()
        title = normalize_text(row.get("title") or row.get("headline"))
        if not url or not title:
            continue
        published_at = _normalize_hotlist_datetime(
            row.get("published_at")
            or row.get("datetime")
            or row.get("timestamp")
            or row.get("update_time")
            or effective_fetched_at,
            fallback=row.get("update_time") or effective_fetched_at,
        )
        published_at = _clamp_hotlist_published_at(published_at, effective_fetched_at)
        cluster_hints = normalize_cluster_hints(
            row.get("cluster_hints") or row.get("topic_tags") or row.get("keywords"),
            title=title,
        )
        platform = normalize_text(row.get("platform") or row.get("site") or row.get("source") or "")
        raw_payload = dict(row)
        if cluster_hints:
            raw_payload["cluster_hints"] = cluster_hints
        normalized.append(
            {
                "source_item_id": str(
                    row.get("id")
                    or stable_source_item_id(f"cn_hotlist:{platform or 'default'}", url, title, published_at)
                ),
                "source_type": "cn_hotlist",
                "title_original": title,
                "snippet_original": normalize_text(row.get("snippet") or row.get("summary") or row.get("content") or row.get("desc")),
                "url": url,
                "publisher": normalize_text(
                    row.get("publisher")
                    or row.get("hotlist_title")
                    or row.get("platform_title")
                    or platform
                    or canonical_domain(url)
                ),
                "language": normalize_text(row.get("language") or "zh"),
                "published_at": published_at,
                "fetched_at": effective_fetched_at,
                "platform_title": normalize_text(row.get("platform_title") or row.get("hotlist_title") or platform),
                "hotlist_type": normalize_text(row.get("hotlist_type") or row.get("type") or ""),
                "rank": _normalize_hotlist_rank(row.get("rank")),
                "hot_score": str(row.get("hot_score") or row.get("hot") or "").strip(),
                "raw_payload": raw_payload,
            }
        )
    return normalized


def fetch_dailyhot_rows(
    *,
    http_get=None,
    base_url: str | None = None,
    sites: tuple[str, ...] = DEFAULT_DAILYHOT_SITES,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    getter = http_get or _default_dailyhot_http_get
    selected_base_url = str(base_url or os.environ.get("WORLD_INTEL_DAILYHOT_BASE_URL", DEFAULT_DAILYHOT_BASE_URL)).strip().rstrip("/")
    rows: list[dict[str, Any]] = []
    site_reports: list[dict[str, Any]] = []
    for site in sites:
        site_name = str(site or "").strip()
        if not site_name:
            continue
        try:
            report, site_rows = _fetch_dailyhot_site_rows(
                site=site_name,
                getter=getter,
                base_url=selected_base_url,
            )
        except Exception as exc:
            report = {
                "site": site_name,
                "status": "failed",
                "message": _classify_hotlist_fetch_exception(exc),
                "item_count": 0,
            }
            site_rows = []
        site_reports.append(report)
        rows.extend(site_rows)
    return rows, site_reports


def _default_dailyhot_http_get(url: str, *, timeout: float) -> dict[str, Any]:
    response = httpx.get(url, timeout=timeout)
    response.raise_for_status()
    return dict(response.json())


def _default_weibo_hot_http_get(url: str, *, timeout: float) -> dict[str, Any]:
    response = httpx.get(
        url,
        timeout=timeout,
        headers={
            "Referer": "https://weibo.com/hot/search",
            "User-Agent": "Mozilla/5.0",
        },
    )
    response.raise_for_status()
    return dict(response.json())


def _fetch_dailyhot_site_rows(
    *,
    site: str,
    getter,
    base_url: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    site_name = str(site or "").strip()
    request_url = f"{base_url}/{site_name}"
    if site_name != "weibo":
        payload = getter(request_url, timeout=DEFAULT_DAILYHOT_TIMEOUT_SECONDS)
        return _parse_dailyhot_response(site=site_name, payload=payload)
    direct_errors: list[str] = []
    weibo_getter = getter if getter is not _default_dailyhot_http_get else _default_weibo_hot_http_get
    try:
        payload = weibo_getter(DEFAULT_WEIBO_HOT_URL, timeout=DEFAULT_DAILYHOT_TIMEOUT_SECONDS)
        return _parse_weibo_hot_response(payload=payload)
    except Exception as exc:
        direct_errors.append(f"weibo_ajax_failed:{_classify_hotlist_fetch_exception(exc)}")
    try:
        payload = getter(request_url, timeout=DEFAULT_DAILYHOT_TIMEOUT_SECONDS)
        report, rows = _parse_dailyhot_response(site=site_name, payload=payload)
        if direct_errors:
            report["message"] = "; ".join(direct_errors)
            report["fetch_strategy"] = "dailyhot_fallback"
        return report, rows
    except Exception as exc:
        direct_errors.append(f"dailyhot_weibo_failed:{_classify_hotlist_fetch_exception(exc)}")
        raise RuntimeError("; ".join(direct_errors))


def _parse_dailyhot_response(*, site: str, payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = list(payload.get("data") or [])
    hotlist_title = normalize_text(payload.get("title") or payload.get("name") or site)
    hotlist_type = normalize_text(payload.get("type"))
    description = normalize_text(payload.get("description"))
    update_time = str(payload.get("updateTime") or "").strip()
    from_cache = bool(payload.get("fromCache"))
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(data, start=1):
        row = dict(item or {})
        title = normalize_text(row.get("title"))
        url = str(row.get("url") or row.get("mobileUrl") or "").strip()
        if not title or not url:
            continue
        row["platform"] = site
        row["site"] = site
        row["platform_title"] = hotlist_title
        row["hotlist_title"] = hotlist_title
        row["hotlist_type"] = hotlist_type
        row["description"] = description
        row["update_time"] = update_time
        row["from_cache"] = from_cache
        row["published_at"] = row.get("published_at") or row.get("timestamp") or update_time
        row["summary"] = row.get("summary") or row.get("desc") or description
        row["rank"] = row.get("rank") or index
        row["hot_score"] = row.get("hot")
        rows.append(row)
    return {
        "site": site,
        "status": "ok" if rows else "empty",
        "item_count": len(rows),
        "from_cache": from_cache,
        "update_time": update_time,
        "title": hotlist_title,
    }, rows


def _parse_weibo_hot_response(*, payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    realtime = list(dict(payload.get("data") or {}).get("realtime") or [])
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(realtime, start=1):
        row = dict(item or {})
        if row.get("is_ad") or row.get("topic_ad"):
            continue
        title = normalize_text(row.get("note") or row.get("word"))
        if not title:
            continue
        query = normalize_text(row.get("word_scheme") or row.get("note") or row.get("word"))
        search_url = f"https://s.weibo.com/weibo?{httpx.QueryParams({'q': query, 't': '31', 'band_rank': '1', 'Refer': 'top'})}"
        rows.append(
            {
                "id": str(row.get("mid") or row.get("itemid") or f"weibo-{row.get('realpos') or index}"),
                "title": title,
                "desc": normalize_text(row.get("word_scheme") or ""),
                "hot": row.get("num"),
                "timestamp": "",
                "url": search_url,
                "mobileUrl": str(row.get("scheme") or "").strip(),
                "rank": row.get("realpos") or index,
                "platform": "weibo",
                "site": "weibo",
                "platform_title": "微博",
                "hotlist_title": "微博热搜",
                "hotlist_type": "热搜榜",
                "description": "微博热搜",
                "update_time": "",
                "from_cache": False,
                "published_at": "",
                "summary": normalize_text(row.get("label_name") or row.get("word_scheme") or ""),
            }
        )
    return {
        "site": "weibo",
        "status": "ok" if rows else "empty",
        "item_count": len(rows),
        "from_cache": False,
        "update_time": "",
        "title": "微博热搜",
        "fetch_strategy": "weibo_ajax",
    }, rows


def execute_world_intelligence_cn_hotlist_collect(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    fixture_rows: list[dict[str, Any]] | None = None,
    fixture_path: str | None = None,
    http_get=None,
) -> dict[str, Any]:
    window_start, window_end = compute_window(since_hours=since_hours, now=now)
    run_started_at = format_dt(now)
    run_id = f"wi-cn-hotlist:{window_end}"
    provider = str(os.environ.get("WORLD_INTEL_CN_HOTLIST_PROVIDER", "fixture") or "fixture").strip().lower()
    rows = list(
        fixture_rows or load_world_intelligence_fixture_rows(env_key="WORLD_INTEL_CN_HOTLIST_FIXTURE", fixture_path=fixture_path)
    )
    mode = "fixture"
    site_reports: list[dict[str, Any]] = []
    if not rows and provider == "dailyhot":
        rows, site_reports = fetch_dailyhot_rows(
            http_get=http_get,
            sites=_resolve_dailyhot_sites(),
        )
        mode = "dailyhot"
    run_finished_at = format_dt(now)
    if not rows:
        if mode == "dailyhot":
            status = "degraded_source" if any(str(item.get("status") or "") == "failed" for item in site_reports) else "skipped"
            persist_world_intel_fetch_run(
                db_path,
                run_id=run_id,
                source_name="cn_hotlist",
                query_text="dailyhot",
                status=status,
                item_count=0,
                finished_at=run_finished_at,
                raw_metadata={
                    "mode": mode,
                    "site_reports": site_reports,
                    "window_start": window_start,
                    "window_end": window_end,
                    "collector_started_at": run_started_at,
                    "collector_finished_at": run_finished_at,
                },
            )
            return {
                "status": status,
                "source": "cn_hotlist",
                "window_start": window_start,
                "window_end": window_end,
                "raw_item_count": 0,
                "inserted_raw_count": 0,
                "query_results": [{"mode": mode, "site_reports": site_reports}],
            }
        return {
            "status": "skipped",
            "source": "cn_hotlist",
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [],
        }
    items = normalize_cn_hotlist_items(rows, fetched_at=format_dt(now))
    metadata = {
        "mode": mode,
        "window_start": window_start,
        "window_end": window_end,
        "site_reports": site_reports,
        "collector_started_at": run_started_at,
        "collector_finished_at": run_finished_at,
        "upstream_row_count": len(rows),
    }
    if not items:
        batch_id = stable_world_intelligence_batch_id("cn_hotlist", [], fallback_time=window_end)
        record_frontdoor_hotlist_items(
            db_path,
            run_id=run_id,
            batch_id=batch_id,
            source_name="cn_hotlist",
            items=[],
            started_at=run_started_at,
            finished_at=run_finished_at,
            metadata=metadata,
            run_status="empty_normalized",
        )
        return {
            "status": "empty_normalized",
            "source": "cn_hotlist",
            "run_id": run_id,
            "batch_id": batch_id,
            "window_start": window_start,
            "window_end": window_end,
            "upstream_row_count": len(rows),
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [
                {
                    "batch_id": batch_id,
                    "raw_item_count": 0,
                    "inserted_raw_count": 0,
                    "mode": mode,
                    "site_reports": site_reports,
                    "status": "empty_normalized",
                }
            ],
        }
    batch_id = stable_world_intelligence_batch_id("cn_hotlist", items, fallback_time=window_end)
    has_partial_failure = mode == "dailyhot" and any(str(item.get("status") or "") == "failed" for item in site_reports)
    run_status = "partial_source" if has_partial_failure else "ok"
    inserted_raw_count = record_frontdoor_hotlist_items(
        db_path,
        run_id=run_id,
        batch_id=batch_id,
        source_name="cn_hotlist",
        items=items,
        started_at=run_started_at,
        finished_at=run_finished_at,
        metadata=metadata,
        run_status=run_status,
    )
    if inserted_raw_count == 0:
        run_status = "duplicate_snapshot"
        record_frontdoor_hotlist_items(
            db_path,
            run_id=run_id,
            batch_id=batch_id,
            source_name="cn_hotlist",
            items=items,
            started_at=run_started_at,
            finished_at=run_finished_at,
            metadata=metadata,
            run_status=run_status,
        )
    if mode == "dailyhot":
        persist_world_intel_fetch_run(
            db_path,
            run_id=run_id,
            source_name="cn_hotlist_frontdoor",
            query_text="dailyhot",
            status=run_status,
            item_count=len(items),
            finished_at=run_finished_at,
            raw_metadata={
                "mode": mode,
                "site_reports": site_reports,
                "window_start": window_start,
                "window_end": window_end,
                "collector_started_at": run_started_at,
                "collector_finished_at": run_finished_at,
            },
        )
    return {
        "status": run_status,
        "source": "cn_hotlist",
        "run_id": run_id,
        "batch_id": batch_id,
        "window_start": window_start,
        "window_end": window_end,
        "raw_item_count": len(items),
        "inserted_raw_count": inserted_raw_count,
        "query_results": [
            {
                "batch_id": batch_id,
                "raw_item_count": len(items),
                "inserted_raw_count": inserted_raw_count,
                "mode": mode,
                "site_reports": site_reports,
                "status": run_status,
            }
        ],
    }


def record_frontdoor_hotlist_items(
    db_path: str,
    *,
    run_id: str,
    batch_id: str,
    source_name: str,
    items: list[dict[str, Any]],
    started_at: str,
    finished_at: str,
    metadata: dict[str, Any] | None = None,
    run_status: str = "ok",
) -> int:
    init_world_intelligence_tables(db_path)
    inserted_count = 0
    with connect_world_intelligence_db(db_path) as conn:
        for item in list(items or []):
            source_item_id = str(item.get("source_item_id") or "").strip()
            if not source_item_id:
                continue
            existing = conn.execute(
                """
                SELECT 1
                FROM frontdoor_hotlist_items
                WHERE source_name = ? AND source_item_id = ?
                """,
                (source_name, source_item_id),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO frontdoor_hotlist_items (
                    source_name,
                    source_item_id,
                    batch_id,
                    title_original,
                    publisher,
                    url,
                    published_at,
                    fetched_at,
                    platform_title,
                    hotlist_type,
                    rank,
                    hot_score,
                    raw_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_name, source_item_id) DO UPDATE SET
                    batch_id = excluded.batch_id,
                    title_original = excluded.title_original,
                    publisher = excluded.publisher,
                    url = excluded.url,
                    published_at = excluded.published_at,
                    fetched_at = excluded.fetched_at,
                    platform_title = excluded.platform_title,
                    hotlist_type = excluded.hotlist_type,
                    rank = excluded.rank,
                    hot_score = excluded.hot_score,
                    raw_payload_json = excluded.raw_payload_json
                """,
                (
                    source_name,
                    source_item_id,
                    batch_id,
                    str(item.get("title_original") or "").strip(),
                    str(item.get("publisher") or "").strip(),
                    str(item.get("url") or "").strip(),
                    str(item.get("published_at") or "").strip(),
                    str(item.get("fetched_at") or "").strip(),
                    str(item.get("platform_title") or "").strip(),
                    str(item.get("hotlist_type") or "").strip(),
                    _normalize_hotlist_rank(item.get("rank")),
                    str(item.get("hot_score") or "").strip(),
                    json.dumps(item.get("raw_payload") or {}, ensure_ascii=False, sort_keys=True),
                ),
            )
            if existing is None:
                inserted_count += 1
        conn.execute(
            """
            INSERT INTO frontdoor_hotlist_fetch_runs (
                run_id,
                batch_id,
                source_name,
                status,
                item_count,
                inserted_count,
                started_at,
                finished_at,
                metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                batch_id = excluded.batch_id,
                source_name = excluded.source_name,
                status = excluded.status,
                item_count = excluded.item_count,
                inserted_count = excluded.inserted_count,
                started_at = excluded.started_at,
                finished_at = excluded.finished_at,
                metadata_json = excluded.metadata_json
            """,
            (
                run_id,
                batch_id,
                source_name,
                str(run_status or "ok").strip() or "ok",
                len(list(items or [])),
                inserted_count,
                started_at,
                finished_at,
                json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
            ),
        )
    return inserted_count


def _classify_hotlist_fetch_exception(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "upstream_timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        return f"upstream_http_status_{status_code}" if status_code else "upstream_http_status_error"
    if isinstance(exc, httpx.RequestError):
        return "upstream_request_error"
    if isinstance(exc, (json.JSONDecodeError, ValueError)):
        return "upstream_invalid_response"
    return "upstream_fetch_failed"


def list_frontdoor_hotlist_items(db_path: str, *, limit: int = 80) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        conn.row_factory = None
        rows = conn.execute(
            """
            SELECT
                source_name,
                source_item_id,
                batch_id,
                title_original,
                publisher,
                url,
                published_at,
                fetched_at,
                platform_title,
                hotlist_type,
                rank,
                hot_score,
                raw_payload_json
            FROM frontdoor_hotlist_items
            ORDER BY fetched_at DESC, publisher ASC, rank ASC, published_at DESC
            LIMIT ?
            """,
            (max(int(limit or 0), 1),),
        ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        (
            source_name,
            source_item_id,
            batch_id,
            title_original,
            publisher,
            url,
            published_at,
            fetched_at,
            platform_title,
            hotlist_type,
            rank,
            hot_score,
            raw_payload_json,
        ) = row
        try:
            raw_payload = json.loads(str(raw_payload_json or "{}"))
        except Exception:
            raw_payload = {}
        items.append(
            {
                "source_name": str(source_name or ""),
                "source_item_id": str(source_item_id or ""),
                "batch_id": str(batch_id or ""),
                "title_original": str(title_original or ""),
                "publisher": str(publisher or ""),
                "url": str(url or ""),
                "published_at": str(published_at or ""),
                "fetched_at": str(fetched_at or ""),
                "platform_title": str(platform_title or ""),
                "hotlist_type": str(hotlist_type or ""),
                "rank": int(rank or 0),
                "hot_score": str(hot_score or ""),
                "raw_payload": raw_payload,
            }
        )
    return items


def build_frontdoor_hotlist_payload_from_db(
    db_path: str,
    *,
    limit: int = 80,
    now: str | None = None,
    platform_filter: str = "",
) -> dict[str, Any]:
    return build_hotlist_projection(
        db_path,
        limit=limit,
        now=now,
        platform_filter=platform_filter,
    )


def save_hotlist_item_to_intelligence(
    db_path: str,
    *,
    source_platform: str,
    source_item_id: str,
    title_original: str,
    url: str = "",
    publisher: str = "",
    source_rank: int = 0,
    hot_score: str = "",
    title_cn: str = "",
    snapshot_time: str = "",
    fetched_at: str = "",
    raw_payload: dict[str, Any] | None = None,
    save_reason: str = "",
    saved_by: str = "web-operator",
    saved_at: str = "",
    cleanup_scope: str = "",
    cleanup_note: str = "",
    provenance_tags: list[str] | tuple[str, ...] | None = None,
    cleanup_candidate: bool | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    effective_saved_at = str(saved_at or fetched_at or format_dt())
    effective_snapshot_time = str(snapshot_time or fetched_at or effective_saved_at)
    effective_source_platform = normalize_text(source_platform or "")
    effective_source_item_id = str(source_item_id or "").strip()
    effective_title = normalize_text(title_original or "")
    cleanup_markers = _normalize_cleanup_markers(
        save_reason=save_reason,
        cleanup_scope=cleanup_scope,
        cleanup_note=cleanup_note,
        provenance_tags=provenance_tags,
        cleanup_candidate=cleanup_candidate,
    )
    if not effective_source_platform:
        return {"status": "error", "error": "source_platform is required"}
    if not effective_source_item_id:
        return {"status": "error", "error": "source_item_id is required"}
    if not effective_title:
        return {"status": "error", "error": "title_original is required"}

    saved_source_item_id = f"cn_hotlist_saved:{effective_source_platform}:{effective_source_item_id}"
    intake_record = {
        "source_platform": effective_source_platform,
        "source_item_id": effective_source_item_id,
        "saved_source_item_id": saved_source_item_id,
        "source_rank": max(int(source_rank or 0), 0),
        "title_original": effective_title,
        "title_cn": normalize_text(title_cn or effective_title),
        "snapshot_time": effective_snapshot_time,
        "fetched_at": effective_saved_at,
        "save_reason": str(save_reason or "").strip(),
        "saved_by": str(saved_by or "").strip() or "web-operator",
        "saved_at": effective_saved_at,
        "publisher": str(publisher or "").strip(),
        "url": str(url or "").strip(),
        "hot_score": str(hot_score or "").strip(),
    }
    if cleanup_markers:
        intake_record["cleanup_markers"] = dict(cleanup_markers)
    intake_payload = dict(raw_payload or {})
    intake_payload.update(intake_record)
    batch_id = stable_world_intelligence_batch_id(
        "cn_hotlist_saved",
        [{"source_item_id": saved_source_item_id, "title_original": effective_title, "published_at": effective_snapshot_time}],
        fallback_time=effective_saved_at,
    )
    run_id = f"wi-cn-hotlist-save:{effective_saved_at}:{effective_source_platform}:{effective_source_item_id}"
    inserted_raw_count = record_world_intel_raw_items(
        db_path,
        run_id=run_id,
        source_name="cn_hotlist_saved",
        batch_id=batch_id,
        raw_metadata={
            "save_reason": intake_record["save_reason"],
            "saved_by": intake_record["saved_by"],
            "saved_at": intake_record["saved_at"],
            "source_platform": effective_source_platform,
            **({"cleanup_markers": dict(cleanup_markers)} if cleanup_markers else {}),
        },
        items=[
            {
                "source_item_id": saved_source_item_id,
                "source_type": "cn_hotlist_saved",
                "title_original": effective_title,
                "snippet_original": normalize_text(str((raw_payload or {}).get("summary") or (raw_payload or {}).get("desc") or "")),
                "url": intake_record["url"] or f"https://hotlist.local/{effective_source_platform}/{effective_source_item_id}",
                "publisher": intake_record["publisher"] or _hotlist_platform_label(effective_source_platform) or effective_source_platform,
                "language": "zh",
                "published_at": effective_snapshot_time,
                "fetched_at": effective_saved_at,
                "raw_payload": intake_payload,
            }
        ],
    )
    return {
        "status": "ok" if inserted_raw_count > 0 else "duplicate",
        "inserted_raw_count": int(inserted_raw_count),
        "run_id": run_id,
        "batch_id": batch_id,
        "intake_record": intake_record,
    }


def preview_hotlist_intake(
    db_path: str,
    *,
    items: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    normalized_items = _normalize_hotlist_intake_items(items)
    if not normalized_items:
        return {
            "status": "invalid_input",
            "mode": "preview",
            "reason": "items_required",
            "summary": {"item_count": 0, "ready_count": 0, "blocked_count": 0, "db_write_count": 0},
            "items": [],
        }
    db_status = _get_hotlist_intake_db_status(db_path, require_receipts=False)
    if str(db_status.get("status") or "ok") != "ok":
        return _build_hotlist_intake_preview_unavailable(db_status)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        preview_items = [
            _preview_hotlist_intake_item(conn, item=item, index=index)
            for index, item in enumerate(normalized_items)
        ]
    ready_count = sum(1 for item in preview_items if item["status"] == "ready")
    blocked_count = len(preview_items) - ready_count
    return {
        "status": "ok",
        "mode": "preview",
        "summary": {
            "item_count": len(preview_items),
            "ready_count": ready_count,
            "blocked_count": blocked_count,
            "db_write_count": 0,
        },
        "items": preview_items,
    }


def execute_approved_hotlist_intake(
    db_path: str,
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    items: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_items = _normalize_hotlist_intake_items(items)
    if not normalized_request_id:
        return _build_hotlist_intake_execute_invalid("request_id_required")
    if not normalized_reviewed_by:
        return _build_hotlist_intake_execute_invalid("reviewed_by_required")
    if not normalized_reason:
        return _build_hotlist_intake_execute_invalid("reason_required")
    if not normalized_items:
        return _build_hotlist_intake_execute_invalid("items_required")

    existing_receipt = _load_hotlist_intake_receipt(db_path, request_id=normalized_request_id)
    if existing_receipt is not None:
        return {**existing_receipt, "idempotent_replay": True}

    db_status = _get_hotlist_intake_db_status(db_path, require_receipts=True)
    if str(db_status.get("status") or "ok") != "ok":
        return _build_hotlist_intake_execute_unavailable(
            db_status,
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
        )

    preview = preview_hotlist_intake(db_path, items=normalized_items)
    preview_items = list(preview.get("items") or [])
    executed_at = format_dt()
    saved_count = 0
    duplicate_count = 0
    failed_count = 0
    results: list[dict[str, Any]] = []
    for index, preview_item in enumerate(preview_items):
        item = normalized_items[index]
        subject = dict(preview_item.get("subject") or _build_hotlist_intake_subject(item))
        preview_reason = str(preview_item.get("reason") or "")
        if preview_item.get("status") != "ready":
            if preview_reason == "already_saved":
                duplicate_count += 1
                results.append(
                    {
                        "index": index,
                        "status": "duplicate",
                        "reason": preview_reason,
                        "subject": subject,
                        "existing_matches": list(preview_item.get("existing_matches") or []),
                    }
                )
                continue
            failed_count += 1
            results.append(
                {
                    "index": index,
                    "status": "failed",
                    "reason": preview_reason or "preview_blocked",
                    "subject": subject,
                }
            )
            continue
        raw_payload = dict(item.get("raw_payload") or {})
        raw_payload.update(
            {
                "intake_request_id": normalized_request_id,
                "intake_reviewed_by": normalized_reviewed_by,
                "intake_reason": normalized_reason,
            }
        )
        save_result = save_hotlist_item_to_intelligence(
            db_path,
            source_platform=str(item.get("source_platform") or ""),
            source_item_id=str(item.get("source_item_id") or ""),
            title_original=str(item.get("title_original") or ""),
            url=str(item.get("url") or ""),
            publisher=str(item.get("publisher") or ""),
            source_rank=int(item.get("source_rank") or 0),
            hot_score=str(item.get("hot_score") or ""),
            title_cn=str(item.get("title_cn") or ""),
            snapshot_time=str(item.get("snapshot_time") or ""),
            fetched_at=str(item.get("fetched_at") or ""),
            raw_payload=raw_payload,
            save_reason=normalized_reason,
            saved_by=normalized_reviewed_by,
            saved_at=executed_at,
            cleanup_scope=str(item.get("cleanup_scope") or ""),
            cleanup_note=str(item.get("cleanup_note") or ""),
            provenance_tags=list(item.get("provenance_tags") or []),
            cleanup_candidate=item.get("cleanup_candidate"),
        )
        save_status = str(save_result.get("status") or "")
        if save_status == "ok":
            saved_count += 1
            results.append(
                {
                    "index": index,
                    "status": "saved",
                    "reason": "saved",
                    "subject": subject,
                    "run_id": str(save_result.get("run_id") or ""),
                    "batch_id": str(save_result.get("batch_id") or ""),
                }
            )
            continue
        if save_status == "duplicate":
            duplicate_count += 1
            results.append(
                {
                    "index": index,
                    "status": "duplicate",
                    "reason": "already_saved",
                    "subject": subject,
                    "run_id": str(save_result.get("run_id") or ""),
                    "batch_id": str(save_result.get("batch_id") or ""),
                }
            )
            continue
        failed_count += 1
        results.append(
            {
                "index": index,
                "status": "failed",
                "reason": str(save_result.get("error") or save_status or "save_failed"),
                "subject": subject,
            }
        )

    status = "ok" if failed_count == 0 else "partial"
    receipt_id = stable_source_item_id(
        "hotlist-intake-receipt",
        normalized_request_id,
        normalized_reviewed_by,
        executed_at,
    )
    payload = {
        "status": status,
        "mode": "execute",
        "request_id": normalized_request_id,
        "reviewed_by": normalized_reviewed_by,
        "reason": normalized_reason,
        "executed_at": executed_at,
        "summary": {
            "item_count": len(normalized_items),
            "saved_count": saved_count,
            "duplicate_count": duplicate_count,
            "failed_count": failed_count,
        },
        "receipt": {
            "receipt_id": receipt_id,
            "request_id": normalized_request_id,
            "reviewed_by": normalized_reviewed_by,
            "reason": normalized_reason,
            "executed_at": executed_at,
            "status": status,
        },
        "items": results,
    }
    _store_hotlist_intake_receipt(
        db_path,
        receipt_id=receipt_id,
        request_id=normalized_request_id,
        reviewed_by=normalized_reviewed_by,
        reason=normalized_reason,
        executed_at=executed_at,
        status=status,
        item_count=len(normalized_items),
        saved_count=saved_count,
        duplicate_count=duplicate_count,
        failed_count=failed_count,
        payload=payload,
    )
    return payload


def record_hotlist_candidate(
    db_path: str,
    *,
    request_id: str,
    actor: str,
    reason: str,
    item: dict[str, Any] | None,
) -> dict[str, Any]:
    """Append a quarantined hotlist candidate receipt without promoting it to intelligence."""
    normalized_request_id = str(request_id or "").strip()
    normalized_actor = str(actor or "").strip()
    normalized_reason = str(reason or "").strip()
    if not isinstance(item, dict) or not item:
        normalized_items: list[dict[str, Any]] = []
    else:
        normalized_items = _normalize_hotlist_intake_items([item])
    if not normalized_request_id:
        return _build_hotlist_candidate_invalid("request_id_required")
    if not normalized_actor:
        return _build_hotlist_candidate_invalid("actor_required", request_id=normalized_request_id)
    if not normalized_reason:
        return _build_hotlist_candidate_invalid("reason_required", request_id=normalized_request_id, actor=normalized_actor)
    if not normalized_items:
        return _build_hotlist_candidate_invalid("item_required", request_id=normalized_request_id, actor=normalized_actor)

    normalized_item = normalized_items[0]
    source_platform = str(normalized_item.get("source_platform") or "")
    source_item_id = str(normalized_item.get("source_item_id") or "")
    title_original = str(normalized_item.get("title_original") or "")
    if not source_platform:
        return _build_hotlist_candidate_invalid("source_platform_required", request_id=normalized_request_id, actor=normalized_actor)
    if not source_item_id:
        return _build_hotlist_candidate_invalid("source_item_id_required", request_id=normalized_request_id, actor=normalized_actor)
    if not title_original:
        return _build_hotlist_candidate_invalid("title_original_required", request_id=normalized_request_id, actor=normalized_actor)

    existing_receipt = _load_hotlist_intake_receipt(db_path, request_id=normalized_request_id)
    if existing_receipt is not None:
        if _hotlist_candidate_payload_matches(existing_receipt, item=normalized_item, actor=normalized_actor, reason=normalized_reason):
            return {**existing_receipt, "idempotent_replay": True}
        return {
            "status": "conflict",
            "mode": "candidate_record",
            "contract_name": RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
            "reason": "request_id_conflict",
            "request_id": normalized_request_id,
            "candidate_id": str(existing_receipt.get("candidate_id") or ""),
            "receipt": dict(existing_receipt.get("receipt") or {}),
        }

    db_status = _get_hotlist_intake_db_status(db_path, require_receipts=True)
    if str(db_status.get("status") or "ok") != "ok":
        return _build_hotlist_candidate_unavailable(db_status, request_id=normalized_request_id, actor=normalized_actor)

    recorded_at = format_dt()
    candidate_id = stable_source_item_id(
        "hotlist-candidate",
        source_platform,
        source_item_id,
        normalized_request_id,
    )
    receipt_id = stable_source_item_id(
        "hotlist-candidate-receipt",
        normalized_request_id,
        normalized_actor,
        recorded_at,
    )
    subject = _build_hotlist_intake_subject(normalized_item)
    payload = {
        "status": "ok",
        "mode": "candidate_record",
        "contract_name": RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
        "request_id": normalized_request_id,
        "actor": normalized_actor,
        "reason": normalized_reason,
        "recorded_at": recorded_at,
        "candidate_id": candidate_id,
        "candidate_status": "pending_review",
        "quarantine_state": "quarantine",
        "idempotent_replay": False,
        "forbidden_side_effects": ["publish", "persist_ckr", "write_article", "execute_governance"],
        "summary": {
            "item_count": 1,
            "candidate_count": 1,
            "saved_count": 0,
            "duplicate_count": 0,
            "failed_count": 0,
            "db_write_count": 1,
        },
        "receipt": {
            "receipt_id": receipt_id,
            "request_id": normalized_request_id,
            "actor": normalized_actor,
            "reason": normalized_reason,
            "recorded_at": recorded_at,
            "status": "ok",
            "candidate_id": candidate_id,
            "candidate_status": "pending_review",
        },
        "candidate": {
            "candidate_id": candidate_id,
            "candidate_status": "pending_review",
            "quarantine_state": "quarantine",
            "subject": subject,
            "item": normalized_item,
        },
    }
    _store_hotlist_intake_receipt(
        db_path,
        receipt_id=receipt_id,
        request_id=normalized_request_id,
        reviewed_by=normalized_actor,
        reason=normalized_reason,
        executed_at=recorded_at,
        status="ok",
        item_count=1,
        saved_count=0,
        duplicate_count=0,
        failed_count=0,
        payload=payload,
    )
    return payload


def inspect_hotlist_intake_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    db_status = _get_hotlist_intake_db_status(db_path, require_receipts=True)
    if str(db_status.get("status") or "ok") != "ok":
        return {
            "status": str(db_status.get("status") or "unavailable"),
            "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
            "count": 0,
            "items": [],
        }
    normalized_request_id = str(request_id or "").strip()
    normalized_limit = max(int(limit or 20), 1)
    if normalized_request_id:
        payload = _load_hotlist_intake_receipt(db_path, request_id=normalized_request_id)
        return {
            "status": "ok",
            "count": 0 if payload is None else 1,
            "items": [] if payload is None else [payload],
        }
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            f"""
            SELECT payload_json
            FROM {_HOTLIST_INTAKE_RECEIPT_TABLE}
            ORDER BY created_at DESC, receipt_id DESC
            LIMIT ?
            """,
            (normalized_limit,),
        ).fetchall()
    return {
        "status": "ok",
        "count": len(rows),
        "items": [_deserialize_hotlist_intake_receipt_payload(str(row[0] or "")) for row in rows],
    }


def _normalize_cleanup_markers(
    *,
    save_reason: str,
    cleanup_scope: str,
    cleanup_note: str,
    provenance_tags: list[str] | tuple[str, ...] | None,
    cleanup_candidate: bool | None,
) -> dict[str, Any]:
    normalized_scope = str(cleanup_scope or "").strip()
    normalized_note = str(cleanup_note or "").strip()
    normalized_tags = _normalize_provenance_tags(provenance_tags)
    inferred_tags: list[str] = []
    lowered_reason = str(save_reason or "").strip().lower()
    for marker in ("test", "demo", "fixture", "probe", "stub", "seed", "smoke"):
        if marker in lowered_reason and marker not in normalized_tags and marker not in inferred_tags:
            inferred_tags.append(marker)
    if inferred_tags and "cleanup_candidate" not in normalized_tags:
        normalized_tags = ["cleanup_candidate", *normalized_tags, *[tag for tag in inferred_tags if tag not in normalized_tags]]
    explicit_candidate = cleanup_candidate if cleanup_candidate is not None else None
    inferred_candidate = bool(normalized_scope or normalized_note or normalized_tags or inferred_tags)
    if explicit_candidate is None and not inferred_candidate:
        return {}
    markers: dict[str, Any] = {
        "cleanup_candidate": bool(explicit_candidate) if explicit_candidate is not None else True,
        "synthetic": True,
    }
    if normalized_scope:
        markers["cleanup_scope"] = normalized_scope
    elif inferred_tags:
        markers["cleanup_scope"] = "synthetic_observation"
    if normalized_note:
        markers["cleanup_note"] = normalized_note
    elif inferred_tags:
        markers["cleanup_note"] = str(save_reason or "").strip()
    if normalized_tags:
        markers["provenance_tags"] = normalized_tags
    return markers


def _normalize_provenance_tags(value: list[str] | tuple[str, ...] | None) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for item in list(value or []):
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        normalized.append(text)
    return normalized


def _normalize_hotlist_intake_items(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in list(items or []):
        if not isinstance(item, dict):
            continue
        payload = item.get("raw_payload")
        raw_payload = dict(payload) if isinstance(payload, dict) else {str(key): value for key, value in item.items() if key != "raw_payload"}
        normalized.append(
            {
                "source_platform": normalize_text(item.get("source_platform") or item.get("platform") or ""),
                "source_item_id": str(item.get("source_item_id") or item.get("id") or "").strip(),
                "title_original": normalize_text(item.get("title_original") or item.get("title") or item.get("headline") or ""),
                "url": str(item.get("url") or "").strip(),
                "publisher": str(item.get("publisher") or item.get("platform_title") or "").strip(),
                "source_rank": _normalize_hotlist_rank(item.get("source_rank") or item.get("rank")),
                "hot_score": str(item.get("hot_score") or item.get("hot") or "").strip(),
                "title_cn": normalize_text(item.get("title_cn") or item.get("title") or item.get("headline") or ""),
                "snapshot_time": str(item.get("snapshot_time") or item.get("published_at") or item.get("fetched_at") or "").strip(),
                "fetched_at": str(item.get("fetched_at") or "").strip(),
                "cleanup_scope": str(item.get("cleanup_scope") or "").strip(),
                "cleanup_note": str(item.get("cleanup_note") or "").strip(),
                "provenance_tags": _normalize_provenance_tags(item.get("provenance_tags")),
                "cleanup_candidate": item.get("cleanup_candidate"),
                "raw_payload": raw_payload,
            }
        )
    return normalized


def _preview_hotlist_intake_item(conn, *, item: dict[str, Any], index: int) -> dict[str, Any]:
    subject = _build_hotlist_intake_subject(item)
    source_platform = str(item.get("source_platform") or "")
    source_item_id = str(item.get("source_item_id") or "")
    title_original = str(item.get("title_original") or "")
    if not source_platform:
        return {"index": index, "status": "blocked", "reason": "source_platform_required", "subject": subject}
    if not source_item_id:
        return {"index": index, "status": "blocked", "reason": "source_item_id_required", "subject": subject}
    if not title_original:
        return {"index": index, "status": "blocked", "reason": "title_original_required", "subject": subject}
    existing_matches = _find_existing_hotlist_saved_matches(conn, item=item)
    if existing_matches:
        return {
            "index": index,
            "status": "blocked",
            "reason": "already_saved",
            "subject": subject,
            "existing_matches": existing_matches,
        }
    return {"index": index, "status": "ready", "subject": subject}


def _build_hotlist_intake_subject(item: dict[str, Any]) -> dict[str, Any]:
    source_platform = str(item.get("source_platform") or "")
    source_item_id = str(item.get("source_item_id") or "")
    return {
        "source_platform": source_platform,
        "source_item_id": source_item_id,
        "saved_source_item_id": f"cn_hotlist_saved:{source_platform}:{source_item_id}" if source_platform and source_item_id else "",
        "title_original": str(item.get("title_original") or ""),
        "url": str(item.get("url") or ""),
        "publisher": str(item.get("publisher") or ""),
    }


def _find_existing_hotlist_saved_matches(conn, *, item: dict[str, Any]) -> list[dict[str, Any]]:
    subject = _build_hotlist_intake_subject(item)
    saved_source_item_id = str(subject.get("saved_source_item_id") or "")
    url = str(subject.get("url") or "").strip()
    clauses = ["(source_name = ? AND source_item_id = ?)"]
    params: list[Any] = ["cn_hotlist_saved", saved_source_item_id]
    if url:
        clauses.append("(source_name = ? AND url = ?)")
        params.extend(["cn_hotlist_saved", url])
    rows = conn.execute(
        f"""
        SELECT source_item_id, url, title_original, fetched_at
        FROM world_intel_raw_items
        WHERE {" OR ".join(clauses)}
        ORDER BY fetched_at DESC, source_item_id DESC
        LIMIT 5
        """,
        tuple(params),
    ).fetchall()
    matches: list[dict[str, Any]] = []
    for row in rows:
        match_source_item_id = str(row[0] or "")
        match_url = str(row[1] or "")
        match_types: list[str] = []
        if match_source_item_id and match_source_item_id == saved_source_item_id:
            match_types.append("source_item_id")
        if url and match_url and match_url == url:
            match_types.append("url")
        matches.append(
            {
                "match_types": match_types or ["saved_item"],
                "source_item_id": match_source_item_id,
                "url": match_url,
                "title_original": str(row[2] or ""),
                "fetched_at": str(row[3] or ""),
            }
        )
    return matches


def _get_hotlist_intake_db_status(db_path: str, *, require_receipts: bool) -> dict[str, Any]:
    path = Path(db_path).expanduser()
    if not path.exists():
        return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
    required_tables = {"world_intel_raw_items"}
    if require_receipts:
        required_tables.add(_HOTLIST_INTAKE_RECEIPT_TABLE)
    try:
        with connect_world_intelligence_db(path, read_only=True) as conn:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    except sqlite3.OperationalError as exc:
        if "unable to open database file" in str(exc):
            return {"status": "unavailable", "reason": "world_intelligence_db_not_initialized"}
        raise
    existing_tables = {str(row[0] or "") for row in rows}
    missing_tables = sorted(required_tables - existing_tables)
    if missing_tables:
        return {
            "status": "degraded",
            "reason": "world_intelligence_schema_not_ready",
            "missing_tables": missing_tables,
        }
    return {"status": "ok"}


def _build_hotlist_intake_preview_unavailable(db_status: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "status": str(db_status.get("status") or "unavailable"),
        "mode": "preview",
        "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
        "summary": {"item_count": 0, "ready_count": 0, "blocked_count": 0, "db_write_count": 0},
        "items": [],
    }
    if db_status.get("missing_tables"):
        payload["missing_tables"] = list(db_status.get("missing_tables") or [])
    return payload


def _build_hotlist_intake_execute_invalid(reason: str) -> dict[str, Any]:
    return {
        "status": "invalid_input",
        "mode": "execute",
        "reason": reason,
        "summary": {"item_count": 0, "saved_count": 0, "duplicate_count": 0, "failed_count": 0},
        "receipt": {},
        "items": [],
    }


def _build_hotlist_candidate_invalid(reason: str, *, request_id: str = "", actor: str = "") -> dict[str, Any]:
    return {
        "status": "invalid_input",
        "mode": "candidate_record",
        "contract_name": RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
        "reason": reason,
        "request_id": str(request_id or "").strip(),
        "actor": str(actor or "").strip(),
        "candidate_id": "",
        "receipt": {},
        "summary": {"item_count": 0, "candidate_count": 0, "db_write_count": 0},
    }


def _build_hotlist_candidate_unavailable(db_status: dict[str, Any], *, request_id: str, actor: str) -> dict[str, Any]:
    payload = {
        "status": str(db_status.get("status") or "unavailable"),
        "mode": "candidate_record",
        "contract_name": RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME,
        "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
        "request_id": request_id,
        "actor": actor,
        "candidate_id": "",
        "receipt": {},
        "summary": {"item_count": 0, "candidate_count": 0, "db_write_count": 0},
    }
    if db_status.get("missing_tables"):
        payload["missing_tables"] = list(db_status.get("missing_tables") or [])
    return payload


def _hotlist_candidate_payload_matches(
    existing_payload: dict[str, Any],
    *,
    item: dict[str, Any],
    actor: str,
    reason: str,
) -> bool:
    if str(existing_payload.get("contract_name") or "") != RECORD_HOTLIST_CANDIDATE_CONTRACT_NAME:
        return False
    candidate = dict(existing_payload.get("candidate") or {})
    existing_item = dict(candidate.get("item") or {})
    return (
        str(existing_payload.get("actor") or "") == str(actor or "")
        and str(existing_payload.get("reason") or "") == str(reason or "")
        and str(existing_item.get("source_platform") or "") == str(item.get("source_platform") or "")
        and str(existing_item.get("source_item_id") or "") == str(item.get("source_item_id") or "")
        and str(existing_item.get("title_original") or "") == str(item.get("title_original") or "")
        and str(existing_item.get("url") or "") == str(item.get("url") or "")
    )


def _build_hotlist_intake_execute_unavailable(
    db_status: dict[str, Any],
    *,
    request_id: str,
    reviewed_by: str,
) -> dict[str, Any]:
    payload = {
        "status": str(db_status.get("status") or "unavailable"),
        "mode": "execute",
        "reason": str(db_status.get("reason") or "world_intelligence_db_not_initialized"),
        "request_id": request_id,
        "reviewed_by": reviewed_by,
        "summary": {"item_count": 0, "saved_count": 0, "duplicate_count": 0, "failed_count": 0},
        "receipt": {"request_id": request_id, "reviewed_by": reviewed_by},
        "items": [],
    }
    if db_status.get("missing_tables"):
        payload["missing_tables"] = list(db_status.get("missing_tables") or [])
    return payload


def _store_hotlist_intake_receipt(
    db_path: str,
    *,
    receipt_id: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    executed_at: str,
    status: str,
    item_count: int,
    saved_count: int,
    duplicate_count: int,
    failed_count: int,
    payload: dict[str, Any],
) -> None:
    serialized_payload = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            f"""
            INSERT INTO {_HOTLIST_INTAKE_RECEIPT_TABLE} (
                receipt_id,
                request_id,
                reviewed_by,
                reason,
                status,
                item_count,
                saved_count,
                duplicate_count,
                failed_count,
                created_at,
                payload_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt_id,
                request_id,
                reviewed_by,
                reason,
                status,
                int(item_count),
                int(saved_count),
                int(duplicate_count),
                int(failed_count),
                executed_at,
                serialized_payload,
            ),
        )
        conn.commit()


def _load_hotlist_intake_receipt(db_path: str, *, request_id: str) -> dict[str, Any] | None:
    normalized_request_id = str(request_id or "").strip()
    if not normalized_request_id:
        return None
    path = Path(db_path).expanduser()
    if not path.exists():
        return None
    try:
        with connect_world_intelligence_db(path, read_only=True) as conn:
            row = conn.execute(
                f"""
                SELECT payload_json
                FROM {_HOTLIST_INTAKE_RECEIPT_TABLE}
                WHERE request_id = ?
                """,
                (normalized_request_id,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "unable to open database file" in str(exc):
            return None
        raise
    if row is None:
        return None
    return _deserialize_hotlist_intake_receipt_payload(str(row[0] or ""))


def _deserialize_hotlist_intake_receipt_payload(raw_payload: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw_payload or "{}")
    except json.JSONDecodeError:
        return {"status": "invalid_receipt_payload", "raw_payload": raw_payload}
    return payload if isinstance(payload, dict) else {"status": "invalid_receipt_payload", "raw_payload": raw_payload}


def _load_last_success_hotlist_run_id(db_path: str) -> str:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT run_id
            FROM frontdoor_hotlist_fetch_runs
            WHERE status = 'ok'
            ORDER BY finished_at DESC, started_at DESC, run_id DESC
            LIMIT 1
            """
        ).fetchone()
    return str(row[0] or "") if row else ""


def _compute_hotlist_freshness_seconds(latest_fetched_at: str, *, now: str | None = None) -> int:
    if not latest_fetched_at:
        return -1
    try:
        anchor = parse_dt(str(now or format_dt()))
        latest = parse_dt(latest_fetched_at)
    except Exception:
        return -1
    return max(0, int((anchor - latest).total_seconds()))


def _classify_hotlist_freshness(*, freshness_seconds: int, latest_fetched_at: str) -> str:
    if not latest_fetched_at or freshness_seconds < 0:
        return "unknown"
    if freshness_seconds <= _HOTLIST_FRESH_SECONDS:
        return "fresh"
    if freshness_seconds <= _HOTLIST_LAGGING_SECONDS:
        return "lagging"
    return "stale"


def _normalize_hotlist_platform_filter(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"toutiao", "sina-news", "weibo"}:
        return normalized
    return ""


def _hotlist_platform_label(value: str) -> str:
    return {
        "toutiao": "头条",
        "sina-news": "新浪",
        "weibo": "微博",
    }.get(str(value or "").strip().lower(), "全部")


def _resolve_dailyhot_sites() -> tuple[str, ...]:
    raw_value = str(os.environ.get("WORLD_INTEL_DAILYHOT_SITES", "") or "").strip()
    if not raw_value:
        return DEFAULT_DAILYHOT_SITES
    sites = tuple(item.strip() for item in raw_value.split(",") if item.strip())
    return sites or DEFAULT_DAILYHOT_SITES


_HOTLIST_CLAMP_HOURS = 3


def _clamp_hotlist_published_at(published_at: str, fetched_at: str) -> str:
    """Clamp published_at to within ±_HOTLIST_CLAMP_HOURS of fetched_at.

    DailyHot upstream timestamps are unreliable: some sites return local-timezone
    values without offset, others return stale original-article dates. For a
    "trending snapshot" source the only trustworthy anchor is fetched_at.
    """
    try:
        pub = parse_dt(published_at)
        fetch = parse_dt(fetched_at)
        delta = abs((pub - fetch).total_seconds())
        if delta > _HOTLIST_CLAMP_HOURS * 3600:
            return fetched_at
        return published_at
    except Exception:
        return fetched_at


def _normalize_hotlist_datetime(value: Any, *, fallback: Any | None = None) -> str:
    raw = str(value or "").strip()
    if raw.isdigit():
        timestamp = int(raw)
        while timestamp > 10**11:
            timestamp = timestamp // 1000
        max_reasonable = int(datetime.now(tz=UTC).timestamp()) + (86400 * 365 * 5)
        if timestamp <= 0 or timestamp > max_reasonable:
            return format_dt(parse_dt(str(fallback or format_dt())))
        return format_dt(datetime.fromtimestamp(timestamp, tz=UTC))
    return format_dt(parse_dt(raw))


def _normalize_hotlist_rank(value: Any) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0
