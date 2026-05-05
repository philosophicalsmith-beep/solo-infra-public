"""Curated intel-feed source for world intelligence.

`cn_wire` is the historical internal source name.
The current business meaning is the FreshRSS-backed "情报源订阅" main feed,
which may contain both Chinese and global sources.
"""

from __future__ import annotations

import os
from typing import Any

from services.app.world_intelligence_freshrss_adapter import (
    fetch_freshrss_intel_items,
    resolve_freshrss_config,
)
from services.app.world_intelligence_ingest import (
    compute_window,
    get_world_intel_source_batch,
    get_world_intel_source_state,
    latest_world_intel_fetch_finished_at,
    persist_world_intel_fetch_run,
    record_world_intel_raw_items,
    set_world_intel_source_state,
    upsert_world_intel_source_batch,
)
from services.app.world_intelligence_models import (
    canonical_domain,
    format_dt,
    normalize_text,
    parse_dt,
    stable_source_item_id,
)
from services.app.world_intelligence_sources import (
    load_world_intelligence_fixture_rows,
    normalize_cluster_hints,
    stable_world_intelligence_batch_id,
)

DEFAULT_CN_WIRE_MIN_INTERVAL_SECONDS = 120


def normalize_cn_wire_items(
    rows: list[dict[str, Any]],
    *,
    fetched_at: str | None = None,
) -> list[dict[str, Any]]:
    """Normalize generic cn_wire rows (fixture/legacy) to WI raw_item format."""
    effective_fetched_at = str(fetched_at or format_dt())
    normalized: list[dict[str, Any]] = []
    for row in list(rows or []):
        url = str(row.get("url") or "").strip()
        title = normalize_text(row.get("title") or row.get("headline"))
        if not url or not title:
            continue
        published_at = format_dt(
            parse_dt(
                str(
                    row.get("published_at")
                    or row.get("datetime")
                    or effective_fetched_at
                )
            )
        )
        cluster_hints = normalize_cluster_hints(
            row.get("cluster_hints") or row.get("topic_tags") or row.get("keywords"),
            title=title,
        )
        raw_payload = dict(row)
        if cluster_hints:
            raw_payload["cluster_hints"] = cluster_hints
        normalized.append(
            {
                "source_item_id": str(
                    row.get("id")
                    or stable_source_item_id("cn_wire", url, title, published_at)
                ),
                "source_type": "cn_wire",
                "title_original": title,
                "snippet_original": normalize_text(
                    row.get("snippet") or row.get("summary") or row.get("content")
                ),
                "url": url,
                "publisher": normalize_text(
                    row.get("publisher")
                    or row.get("source")
                    or canonical_domain(url)
                ),
                "language": normalize_text(row.get("language") or "zh"),
                "published_at": published_at,
                "fetched_at": effective_fetched_at,
                "raw_payload": raw_payload,
            }
        )
    return normalized


def _resolve_min_interval_seconds() -> int:
    try:
        return max(
            0,
            int(
                os.environ.get(
                    "WORLD_INTEL_CN_WIRE_MIN_INTERVAL_SECONDS",
                    str(DEFAULT_CN_WIRE_MIN_INTERVAL_SECONDS),
                )
                or DEFAULT_CN_WIRE_MIN_INTERVAL_SECONDS
            ),
        )
    except ValueError:
        return DEFAULT_CN_WIRE_MIN_INTERVAL_SECONDS


def execute_world_intelligence_cn_wire_collect(
    db_path: str,
    *,
    since_hours: int = 24,
    now=None,
    fixture_rows: list[dict[str, Any]] | None = None,
    fixture_path: str | None = None,
    http_post=None,
    http_get=None,
) -> dict[str, Any]:
    """Collect cn_wire items. Provider: fixture (test) or freshrss (production)."""
    window_start, window_end = compute_window(since_hours=since_hours, now=now)
    run_id = f"wi-cn-wire:{window_end}"
    provider = (
        str(os.environ.get("WORLD_INTEL_CN_WIRE_PROVIDER", "fixture") or "fixture")
        .strip()
        .lower()
    )

    # --- Fixture path (testing / dev) ---
    rows = list(
        fixture_rows
        or load_world_intelligence_fixture_rows(
            env_key="WORLD_INTEL_CN_WIRE_FIXTURE", fixture_path=fixture_path
        )
    )
    if rows:
        provider = "fixture"

    # --- FreshRSS path (production) ---
    if not rows and provider == "freshrss":
        return _collect_freshrss(
            db_path,
            run_id=run_id,
            since_hours=since_hours,
            window_start=window_start,
            window_end=window_end,
            now=now,
        )

    # --- Fixture / fallback ---
    api_reports: list[dict[str, Any]] = []
    if not rows:
        return {
            "status": "skipped",
            "source": "cn_wire",
            "reason": "fixture_not_configured",
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [{"mode": "fixture", "status": "skipped", "reason": "fixture_not_configured"}],
        }

    items = normalize_cn_wire_items(rows, fetched_at=format_dt(now))
    return _record_items(
        db_path,
        run_id=run_id,
        items=items,
        mode="fixture",
        api_reports=api_reports,
        window_start=window_start,
        window_end=window_end,
        now=now,
    )


def _collect_freshrss(
    db_path: str,
    *,
    run_id: str,
    since_hours: int,
    window_start: str,
    window_end: str,
    now=None,
) -> dict[str, Any]:
    """FreshRSS provider for cn_wire: fetch from [情报源] category."""
    min_interval = _resolve_min_interval_seconds()
    latest_finished_at = latest_world_intel_fetch_finished_at(
        db_path, source_name="cn_wire"
    )
    if latest_finished_at and (
        parse_dt(window_end) - parse_dt(latest_finished_at)
    ).total_seconds() < min_interval:
        api_reports = [
            {
                "status": "skipped_interval",
                "item_count": 0,
                "msg": f"cn_wire freshrss throttled for {min_interval}s",
            }
        ]
        persist_world_intel_fetch_run(
            db_path,
            run_id=run_id,
            source_name="cn_wire",
            query_text="freshrss",
            status="skipped_interval",
            item_count=0,
            finished_at=window_end,
            raw_metadata={"mode": "freshrss", "api_reports": api_reports},
        )
        return {
            "status": "skipped",
            "source": "cn_wire",
            "reason": "freshrss_config_missing",
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [{"mode": "freshrss", "api_reports": api_reports}],
        }

    config = resolve_freshrss_config()
    if not config["base_url"] or not config["user"] or not config["password"]:
        return {
            "status": "skipped",
            "source": "cn_wire",
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [
                {"mode": "freshrss", "error": "FRESHRSS_BASE_URL/USER/PASSWORD not set"}
            ],
        }

    cursor_item_id = str(
        get_world_intel_source_state(
            db_path,
            source_name="cn_wire",
            state_key="freshrss_last_cursor",
        )
        or ""
    ).strip()
    items, report = fetch_freshrss_intel_items(
        base_url=config["base_url"],
        user=config["user"],
        password=config["password"],
        since_hours=since_hours,
        category_label=config["category_label"],
        now=now,
        cursor_item_id=cursor_item_id,
    )

    if not items:
        fetch_status = "degraded_source" if report.get("status") != "ok" else "skipped"
        persist_world_intel_fetch_run(
            db_path,
            run_id=run_id,
            source_name="cn_wire",
            query_text="freshrss",
            status=fetch_status,
            item_count=0,
            finished_at=window_end,
            raw_metadata={"mode": "freshrss", "report": report},
        )
        return {
            "status": fetch_status,
            "source": "cn_wire",
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": 0,
            "inserted_raw_count": 0,
            "query_results": [{"mode": "freshrss", "report": report}],
        }

    result = _record_items(
        db_path,
        run_id=run_id,
        items=items,
        mode="freshrss",
        api_reports=[report],
        window_start=window_start,
        window_end=window_end,
        now=now,
    )
    next_cursor_id = str(report.get("next_cursor_id") or "").strip()
    if report.get("cursor_advance_safe") and next_cursor_id:
        set_world_intel_source_state(
            db_path,
            source_name="cn_wire",
            state_key="freshrss_last_cursor",
            value=next_cursor_id,
            now=now,
        )
    return result


def _record_items(
    db_path: str,
    *,
    run_id: str,
    items: list[dict[str, Any]],
    mode: str,
    api_reports: list[dict[str, Any]],
    window_start: str,
    window_end: str,
    now=None,
) -> dict[str, Any]:
    """Deduplicate-check, persist raw items, update source batch."""
    batch_id = stable_world_intelligence_batch_id(
        "cn_wire", items, fallback_time=window_end
    )
    existing = get_world_intel_source_batch(
        db_path, source_name="cn_wire", batch_id=batch_id
    )
    if existing and str(existing.get("status") or "") == "imported":
        return {
            "status": "duplicate",
            "source": "cn_wire",
            "batch_id": batch_id,
            "window_start": window_start,
            "window_end": window_end,
            "raw_item_count": int(existing.get("raw_item_count") or 0),
            "inserted_raw_count": 0,
            "query_results": [
                {
                    "batch_id": batch_id,
                    "raw_item_count": int(existing.get("raw_item_count") or 0),
                    "inserted_raw_count": 0,
                    "mode": mode,
                    "status": "duplicate",
                    "api_reports": api_reports,
                }
            ],
        }

    upsert_world_intel_source_batch(
        db_path,
        source_name="cn_wire",
        batch_id=batch_id,
        status="discovered",
        metadata={"window_start": window_start, "window_end": window_end},
    )
    inserted_raw_count = record_world_intel_raw_items(
        db_path,
        run_id=f"wi-cn-wire:{batch_id}",
        source_name="cn_wire",
        items=items,
        batch_id=batch_id,
        query_text=mode,
        status="ok",
        raw_metadata={
            "mode": mode,
            "window_start": window_start,
            "window_end": window_end,
            "api_reports": api_reports,
        },
    )
    upsert_world_intel_source_batch(
        db_path,
        source_name="cn_wire",
        batch_id=batch_id,
        status="imported",
        raw_item_count=len(items),
        inserted_raw_count=inserted_raw_count,
        metadata={
            "mode": mode,
            "window_start": window_start,
            "window_end": window_end,
            "api_reports": api_reports,
        },
    )
    return {
        "status": "ok",
        "source": "cn_wire",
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
                "api_reports": api_reports,
            }
        ],
    }
