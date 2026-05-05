"""Regression tests for cn_hotlist timestamp clamping.

DailyHot upstream timestamps are unreliable — some return CST without offset,
some return stale article dates. _clamp_hotlist_published_at ensures published_at
stays within ±3h of fetched_at.
"""

from services.app.world_intelligence_cn_hotlist import (
    _clamp_hotlist_published_at,
    execute_world_intelligence_cn_hotlist_collect,
    normalize_cn_hotlist_items,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def test_clamp_within_range_passes_through():
    """Timestamp 1h ahead of fetch → keep original."""
    pub = "2026-04-17T12:00:00Z"
    fetch = "2026-04-17T11:00:00Z"
    assert _clamp_hotlist_published_at(pub, fetch) == pub


def test_clamp_cst_as_utc_falls_back():
    """Timestamp 8h ahead (CST stored as UTC) → clamp to fetched_at."""
    pub = "2026-04-17T19:00:00Z"  # CST 19:00 stored as UTC
    fetch = "2026-04-17T11:00:00Z"  # actual UTC
    assert _clamp_hotlist_published_at(pub, fetch) == fetch


def test_clamp_stale_date_falls_back():
    """Timestamp 3 days old → clamp to fetched_at."""
    pub = "2026-04-14T11:38:58Z"
    fetch = "2026-04-17T09:52:58Z"
    assert _clamp_hotlist_published_at(pub, fetch) == fetch


def test_clamp_exactly_3h_passes_through():
    """Timestamp exactly 3h ahead → keep (boundary, not exceeded)."""
    pub = "2026-04-17T14:00:00Z"
    fetch = "2026-04-17T11:00:00Z"
    assert _clamp_hotlist_published_at(pub, fetch) == pub


def test_clamp_just_over_3h_falls_back():
    """Timestamp 3h01m ahead → clamp."""
    pub = "2026-04-17T14:01:00Z"
    fetch = "2026-04-17T11:00:00Z"
    assert _clamp_hotlist_published_at(pub, fetch) == fetch


def test_normalize_cn_hotlist_items_clamps_bad_timestamp():
    """End-to-end: normalize_cn_hotlist_items applies clamping."""
    fetch = "2026-04-17T11:00:00Z"
    rows = [
        {
            "url": "https://example.com/news/1",
            "title": "测试新闻标题",
            "timestamp": "1776600000",  # 2026-04-19T12:00:00Z, well beyond 3h
            "platform": "test",
        }
    ]
    result = normalize_cn_hotlist_items(rows, fetched_at=fetch)
    assert len(result) == 1
    assert result[0]["published_at"] == fetch


def test_normalize_cn_hotlist_items_keeps_good_timestamp():
    """End-to-end: normalize_cn_hotlist_items passes through reasonable timestamp."""
    fetch = "2026-04-17T11:00:00Z"
    rows = [
        {
            "url": "https://example.com/news/2",
            "title": "另一条新闻",
            "timestamp": "1776427200",  # 2026-04-17T12:00:00Z, 1h after fetch
            "platform": "test",
        }
    ]
    result = normalize_cn_hotlist_items(rows, fetched_at=fetch)
    assert len(result) == 1
    assert result[0]["published_at"] != fetch  # should keep the parsed timestamp


def test_cn_hotlist_fetch_run_uses_current_run_timestamps(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    execute_world_intelligence_cn_hotlist_collect(
        db_path,
        since_hours=24,
        now="2026-04-17T11:00:00Z",
        fixture_rows=[
            {
                "url": "https://example.com/news/3",
                "title": "热榜测试新闻",
                "timestamp": "1776427200",
                "platform": "test",
            }
        ],
    )

    import sqlite3

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT started_at, finished_at
            FROM frontdoor_hotlist_fetch_runs
            ORDER BY finished_at DESC, run_id DESC
            LIMIT 1
            """
        ).fetchone()

    assert row == ("2026-04-17T11:00:00Z", "2026-04-17T11:00:00Z")
