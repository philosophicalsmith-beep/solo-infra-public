from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from services.app.world_intelligence_ingest import connect_world_intelligence_db
from services.app.world_intelligence_models import format_dt, normalize_text, parse_dt

_HOTLIST_FRESH_SECONDS = 45 * 60
_HOTLIST_LAGGING_SECONDS = 3 * 60 * 60
_HOTLIST_USABLE_RUN_STATUSES = ("ok", "partial_source", "duplicate_snapshot")
_HOTLIST_NON_ANOMALY_RUN_STATUSES = ("ok", "duplicate_snapshot")


def build_hotlist_projection(
    db_path: str,
    *,
    limit: int = 80,
    now: str | None = None,
    platform_filter: str = "",
) -> dict[str, Any]:
    if not _world_intelligence_db_exists(db_path):
        return _build_hotlist_projection_unavailable(reason="world_intelligence_db_not_initialized")
    normalized_filter = _normalize_hotlist_platform_filter(platform_filter)
    try:
        latest_run = _load_latest_success_run(db_path)
        batch_id = str(latest_run.get("batch_id") or "")
        items = _load_hotlist_batch_items(db_path, batch_id=batch_id, platform_filter=normalized_filter)
        grouped = _group_hotlist_items(items)
        display_items = [_pick_primary_hotlist_item(group) for group in grouped.values()]
        display_items = sorted(display_items, key=_hotlist_display_sort_key)[: max(int(limit or 80), 1)]
        latest_fetched_at = max((str(item.get("fetched_at") or "") for item in items), default="")
        freshness_seconds = _compute_hotlist_freshness_seconds(latest_fetched_at, now=now)
        coverage_site_count = len(
            {
                str(item.get("platform_title") or item.get("publisher") or item.get("source_name") or "").strip()
                for item in items
                if str(item.get("platform_title") or item.get("publisher") or item.get("source_name") or "").strip()
            }
        )
        duplicate_group_count = sum(1 for group in grouped.values() if len(group) > 1)
        return {
            "status": "ok",
            "summary": {
                "source_health": _hotlist_source_health(str(latest_run.get("status") or "")),
                "hotlist_count": len(display_items),
                "site_count": coverage_site_count,
                "coverage_site_count": coverage_site_count,
                "duplicate_group_count": duplicate_group_count,
                "display_item_count": len(display_items),
                "raw_item_count": len(items),
                "latest_fetched_at": latest_fetched_at,
                "freshness_seconds": freshness_seconds,
                "freshness_state": _classify_hotlist_freshness(
                    freshness_seconds=freshness_seconds,
                    latest_fetched_at=latest_fetched_at,
                ),
                "last_success_run_id": str(latest_run.get("run_id") or ""),
                "last_success_batch_id": batch_id,
                "last_success_status": str(latest_run.get("status") or ""),
                "platform_filter": normalized_filter,
                "tab_label": _hotlist_platform_label(normalized_filter),
            },
            "hotlist_items": display_items,
        }
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return _build_hotlist_projection_unavailable(reason="world_intelligence_schema_not_ready", status="degraded")


def build_hotlist_status_bundle(
    db_path: str,
    *,
    limit: int = 5,
    now: str | None = None,
    platform_filter: str = "",
    run_limit: int = 5,
) -> dict[str, Any]:
    projection = build_hotlist_projection(
        db_path,
        limit=max(int(limit or 5), 1),
        now=now,
        platform_filter=platform_filter,
    )
    if str(projection.get("status") or "ok") != "ok":
        return _build_hotlist_status_unavailable(
            status=str(projection.get("status") or "unavailable"),
            reason=str(projection.get("reason") or "world_intelligence_db_not_initialized"),
        )
    source_sites = _summarize_source_sites(list(projection.get("hotlist_items") or []))
    anomalies = _load_hotlist_anomalies(db_path, limit=run_limit)
    freshness_state = str(((projection.get("summary") or {}).get("freshness_state") or "missing"))
    if freshness_state in {"stale", "missing"}:
        anomalies.insert(
            0,
            {
                "kind": "freshness",
                "status": freshness_state,
                "reason": f"hotlist_{freshness_state}",
            },
        )
    return {
        "status": "ok",
        "surface": "hotlist_status",
        "write_mode": "read_only",
        "summary": {
            "freshness_state": freshness_state,
            "freshness_seconds": int(((projection.get("summary") or {}).get("freshness_seconds") or 0)),
            "item_count": int(((projection.get("summary") or {}).get("display_item_count") or 0)),
            "raw_item_count": int(((projection.get("summary") or {}).get("raw_item_count") or 0)),
            "source_site_count": len(source_sites),
            "anomaly_count": len(anomalies),
            "last_success_run_id": str(((projection.get("summary") or {}).get("last_success_run_id") or "")),
            "last_success_batch_id": str(((projection.get("summary") or {}).get("last_success_batch_id") or "")),
        },
        "source_sites": source_sites,
        "anomalies": anomalies[: max(int(run_limit or 5), 1)],
        "recent_samples": list(projection.get("hotlist_items") or [])[: max(int(limit or 5), 1)],
    }


def build_hotlist_radar_pack(
    db_path: str,
    *,
    limit: int = 20,
    now: str | None = None,
    platform_filter: str = "",
) -> dict[str, Any]:
    projection = build_hotlist_projection(
        db_path,
        limit=max(int(limit or 20), 1),
        now=now,
        platform_filter=platform_filter,
    )
    generated_at = str(now or format_dt())
    summary = dict(projection.get("summary") or {})
    freshness_state = str(summary.get("freshness_state") or "missing")
    items = list(projection.get("hotlist_items") or [])
    radar_items = [_build_hotlist_radar_item(item, freshness_state=freshness_state) for item in items]
    repeated_topics = [item for item in radar_items if int(item.get("source_basis", {}).get("duplicate_count") or 0) > 1]
    cross_platform_items = [item for item in radar_items if int(item.get("platform_spread", {}).get("count") or 0) > 1]
    weak_items = [item for item in radar_items if int(item.get("platform_spread", {}).get("count") or 0) <= 1]
    status = str(projection.get("status") or "ok")
    if status == "ok" and not radar_items:
        status = "empty"
    return {
        "status": status,
        "contract_name": "hotlist_radar_pack_v1",
        "surface": "hotlist_radar",
        "write_mode": "read_only",
        "generated_at": generated_at,
        "freshness": {
            "state": freshness_state,
            "seconds": int(summary.get("freshness_seconds") or 0),
            "latest_fetched_at": str(summary.get("latest_fetched_at") or ""),
        },
        "platform_coverage": {
            "platform_filter": str(summary.get("platform_filter") or ""),
            "tab_label": str(summary.get("tab_label") or ""),
            "source_site_count": int(summary.get("coverage_site_count") or 0),
            "raw_item_count": int(summary.get("raw_item_count") or 0),
            "display_item_count": int(summary.get("display_item_count") or 0),
            "duplicate_group_count": int(summary.get("duplicate_group_count") or 0),
        },
        "radar_items": radar_items,
        "repeated_topics": repeated_topics,
        "rising_or_cross_platform_items": cross_platform_items,
        "weak_or_single_platform_items": weak_items,
        "suggested_actions": ["read", "preview_hotlist_intake"] if radar_items else ["read"],
        "consumption_semantics": {
            "purpose": "instant_topic_radar_only",
            "risk_level": "L0",
            "safe_actions": ["read", "preview_hotlist_intake"],
            "non_goals": ["writing_decision", "long_term_attention_decision", "wiki_generation", "ckr_persistence"],
        },
    }


def _load_latest_success_run(db_path: str) -> dict[str, str]:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT run_id, batch_id, status
            FROM frontdoor_hotlist_fetch_runs
            WHERE status IN (?, ?, ?)
            ORDER BY finished_at DESC, started_at DESC, run_id DESC
            LIMIT 1
            """,
            _HOTLIST_USABLE_RUN_STATUSES,
        ).fetchone()
    if row is None:
        return {"run_id": "", "batch_id": "", "status": ""}
    return {"run_id": str(row[0] or ""), "batch_id": str(row[1] or ""), "status": str(row[2] or "")}


def _load_hotlist_anomalies(db_path: str, *, limit: int) -> list[dict[str, Any]]:
    rows: list[tuple[Any, ...]]
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            """
            SELECT run_id, source_name, status, started_at, finished_at, metadata_json
            FROM frontdoor_hotlist_fetch_runs
            WHERE status NOT IN (?, ?)
            ORDER BY finished_at DESC, started_at DESC, run_id DESC
            LIMIT ?
            """,
            (*_HOTLIST_NON_ANOMALY_RUN_STATUSES, max(int(limit or 5), 1)),
        ).fetchall()
    anomalies: list[dict[str, Any]] = []
    for row in rows:
        metadata = _json_loads_safe(str(row[5] or ""))
        anomalies.append(
            {
                "kind": "fetch_run",
                "run_id": str(row[0] or ""),
                "source_name": str(row[1] or ""),
                "status": str(row[2] or ""),
                "started_at": str(row[3] or ""),
                "finished_at": str(row[4] or ""),
                "reason": str(metadata.get("error") or metadata.get("reason") or "run_not_ok"),
            }
        )
    return anomalies


def _world_intelligence_db_exists(db_path: str) -> bool:
    return bool(str(db_path or "").strip()) and Path(db_path).expanduser().exists()


def _empty_hotlist_summary() -> dict[str, Any]:
    return {
        "source_health": "unavailable",
        "hotlist_count": 0,
        "site_count": 0,
        "coverage_site_count": 0,
        "duplicate_group_count": 0,
        "display_item_count": 0,
        "raw_item_count": 0,
        "latest_fetched_at": "",
        "freshness_seconds": 0,
        "freshness_state": "missing",
        "last_success_run_id": "",
        "last_success_batch_id": "",
        "last_success_status": "",
        "platform_filter": "",
        "tab_label": _hotlist_platform_label(""),
    }


def _build_hotlist_projection_unavailable(*, reason: str, status: str = "unavailable") -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "summary": _empty_hotlist_summary(),
        "hotlist_items": [],
    }


def _build_hotlist_status_unavailable(*, status: str, reason: str) -> dict[str, Any]:
    summary = _empty_hotlist_summary()
    return {
        "status": status,
        "reason": reason,
        "surface": "hotlist_status",
        "write_mode": "read_only",
        "summary": {
            "freshness_state": str(summary["freshness_state"]),
            "freshness_seconds": int(summary["freshness_seconds"]),
            "item_count": int(summary["display_item_count"]),
            "raw_item_count": int(summary["raw_item_count"]),
            "source_site_count": 0,
            "anomaly_count": 1,
            "last_success_run_id": "",
            "last_success_batch_id": "",
        },
        "source_sites": [],
        "anomalies": [{"kind": "availability", "status": status, "reason": reason}],
        "recent_samples": [],
    }


def _load_hotlist_batch_items(
    db_path: str,
    *,
    batch_id: str,
    platform_filter: str,
) -> list[dict[str, Any]]:
    if not str(batch_id or "").strip():
        return []
    query = """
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
        WHERE batch_id = ?
    """
    params: list[Any] = [str(batch_id or "").strip()]
    if platform_filter:
        query += """
          AND lower(
                COALESCE(
                    json_extract(raw_payload_json, '$.platform'),
                    platform_title,
                    publisher,
                    source_name
                )
              ) = ?
        """
        params.append(str(platform_filter or "").strip().lower())
    query += " ORDER BY rank ASC, fetched_at DESC, published_at DESC, source_item_id ASC"
    items: list[dict[str, Any]] = []
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        for row in conn.execute(query, params).fetchall():
            raw_payload = _json_loads_safe(str(row[12] or ""))
            items.append(
                {
                    "source_name": str(row[0] or ""),
            "source_item_id": str(row[1] or ""),
                    "batch_id": str(row[2] or ""),
                    "title_original": str(row[3] or ""),
                    "publisher": str(row[4] or ""),
                    "url": str(row[5] or ""),
                    "published_at": str(row[6] or ""),
                    "fetched_at": str(row[7] or ""),
                    "platform_title": str(row[8] or ""),
                    "hotlist_type": str(row[9] or ""),
                    "rank": int(row[10] or 0),
                    "hot_score": str(row[11] or ""),
                    "raw_payload": raw_payload,
                }
            )
    return items


def _group_hotlist_items(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in list(items or []):
        normalized_title = normalize_text(item.get("title_original") or item.get("source_item_id") or "")
        key = normalized_title or str(item.get("source_item_id") or "")
        grouped.setdefault(key, []).append(dict(item))
    return grouped


def _summarize_source_sites(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counters: dict[str, int] = {}
    for item in list(items or []):
        site_name = str(item.get("platform_title") or item.get("publisher") or item.get("source_name") or "").strip()
        if not site_name:
            continue
        counters[site_name] = counters.get(site_name, 0) + 1
    return [
        {"site_name": site_name, "item_count": counters[site_name]}
        for site_name in sorted(counters)
    ]


def _pick_primary_hotlist_item(group: list[dict[str, Any]]) -> dict[str, Any]:
    ranked = sorted([dict(item) for item in list(group or [])], key=_hotlist_display_sort_key)
    primary = dict(ranked[0] if ranked else {})
    duplicate_items = ranked[1:]
    platforms = sorted(
        {
            _hotlist_item_platform(item)
            for item in ranked
            if _hotlist_item_platform(item)
        }
    )
    duplicate_group_key = normalize_text(primary.get("title_original") or primary.get("source_item_id") or "")
    primary["duplicate_count"] = len(ranked)
    primary["duplicate_group_key"] = duplicate_group_key
    primary["platform_spread"] = {"count": len(platforms), "platforms": platforms}
    primary["duplicate_items"] = duplicate_items
    primary["duplicate_sources"] = [
        {
            "publisher": str(item.get("publisher") or item.get("platform_title") or ""),
            "url": str(item.get("url") or ""),
            "rank": int(item.get("rank") or 0),
        }
        for item in duplicate_items
    ]
    return primary


def _build_hotlist_radar_item(item: dict[str, Any], *, freshness_state: str) -> dict[str, Any]:
    platform = _hotlist_item_platform(item)
    duplicate_group_key = str(item.get("duplicate_group_key") or normalize_text(item.get("title_original") or ""))
    platform_spread = dict(item.get("platform_spread") or {"count": 1 if platform else 0, "platforms": [platform] if platform else []})
    return {
        "title": str(item.get("title_original") or ""),
        "platform": platform,
        "publisher": str(item.get("publisher") or item.get("platform_title") or ""),
        "rank": int(item.get("rank") or 0),
        "hot_score": str(item.get("hot_score") or ""),
        "url": str(item.get("url") or ""),
        "snapshot_time": str(item.get("fetched_at") or item.get("published_at") or ""),
        "freshness_state": freshness_state,
        "duplicate_group_key": duplicate_group_key,
        "platform_spread": platform_spread,
        "source_basis": {
            "source_name": str(item.get("source_name") or ""),
            "source_item_id": str(item.get("source_item_id") or ""),
            "batch_id": str(item.get("batch_id") or ""),
            "duplicate_count": int(item.get("duplicate_count") or 0),
            "duplicate_sources": list(item.get("duplicate_sources") or []),
        },
        "safe_actions": ["read", "preview_hotlist_intake"],
    }


def _hotlist_item_platform(item: dict[str, Any]) -> str:
    raw_payload = item.get("raw_payload") if isinstance(item.get("raw_payload"), dict) else {}
    return str(
        (raw_payload or {}).get("platform")
        or item.get("platform_title")
        or item.get("publisher")
        or item.get("source_name")
        or ""
    ).strip()


def _hotlist_source_health(status: str) -> str:
    normalized = str(status or "").strip()
    if normalized == "partial_source":
        return "degraded"
    if normalized in {"ok", "duplicate_snapshot"}:
        return "healthy"
    return "unavailable"


def _hotlist_display_sort_key(item: dict[str, Any]) -> tuple[int, str, str]:
    rank = int(item.get("rank") or 0)
    normalized_rank = rank if rank > 0 else 10**6
    return (normalized_rank, str(item.get("fetched_at") or ""), str(item.get("source_item_id") or ""))


def _json_loads_safe(raw_value: str) -> dict[str, Any]:
    stripped = str(raw_value or "").strip()
    if not stripped:
        return {}
    try:
        loaded = json.loads(stripped)
    except json.JSONDecodeError:
        return {}
    return dict(loaded) if isinstance(loaded, dict) else {}


def _compute_hotlist_freshness_seconds(latest_fetched_at: str, *, now: str | None = None) -> int:
    if not str(latest_fetched_at or "").strip():
        return _HOTLIST_LAGGING_SECONDS + 1
    latest_dt = parse_dt(str(latest_fetched_at or ""))
    now_dt = parse_dt(str(now or format_dt()))
    delta = now_dt - latest_dt
    return max(int(delta.total_seconds()), 0)


def _classify_hotlist_freshness(*, freshness_seconds: int, latest_fetched_at: str) -> str:
    if not str(latest_fetched_at or "").strip():
        return "missing"
    if freshness_seconds <= _HOTLIST_FRESH_SECONDS:
        return "fresh"
    if freshness_seconds <= _HOTLIST_LAGGING_SECONDS:
        return "lagging"
    return "stale"


def _normalize_hotlist_platform_filter(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"cn", "china", "all", "latest"}:
        return ""
    return normalized


def _hotlist_platform_label(value: str) -> str:
    normalized = _normalize_hotlist_platform_filter(value)
    if not normalized:
        return "中国热榜"
    mapping = {
        "thepaper": "澎湃",
        "qq-news": "腾讯新闻",
        "sina-news": "新浪新闻",
        "netease-news": "网易新闻",
        "toutiao": "头条",
        "baidu": "百度",
        "weibo": "微博",
        "zhihu": "知乎",
    }
    return mapping.get(normalized, normalized)
