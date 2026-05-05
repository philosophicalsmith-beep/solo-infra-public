from __future__ import annotations

import sqlite3

from services.app.world_intelligence_freshrss_readback import (
    retry_failed_freshrss_readback,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables


def _seed_failed_readback(
    db_path: str,
    *,
    source_item_id: str = "cn-wire-1",
    article_id: str = "feed/1/item/failed-1",
) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_freshrss_consumption (
                source_name,
                source_item_id,
                story_key,
                freshrss_article_id,
                event_id,
                processor_run_id,
                mark_status,
                marked_read_at,
                last_error,
                created_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cn_wire",
                source_item_id,
                "story-key-1",
                article_id,
                "wi-event-1",
                "wi-process:seed",
                "failed",
                "",
                "marker_down",
                "2026-04-18T08:00:00Z",
                "2026-04-18T08:00:00Z",
            ),
        )
        conn.commit()


def test_retry_failed_freshrss_readback_marks_failed_rows_successfully(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_failed_readback(db_path)
    captured: list[tuple[str, str, str]] = []

    monkeypatch.setenv("FRESHRSS_BASE_URL", "https://fresh.example.com")
    monkeypatch.setenv("FRESHRSS_USER", "tester")
    monkeypatch.setenv("FRESHRSS_PASSWORD", "secret")
    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token-retry",
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.mark_article_as_read",
        lambda base_url, token, article_id: captured.append((base_url, token, article_id)),
    )

    result = retry_failed_freshrss_readback(db_path, now="2026-04-18T09:00:00Z")

    assert result == {
        "status": "ok",
        "retry_candidate_count": 1,
        "retried_count": 1,
        "marked_count": 1,
        "failed_count": 0,
    }
    assert captured == [("https://fresh.example.com", "token-retry", "feed/1/item/failed-1")]

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT mark_status, marked_read_at, last_error
            FROM world_intel_freshrss_consumption
            WHERE source_item_id = 'cn-wire-1'
            """
        ).fetchone()

    assert row == ("marked", "2026-04-18T09:00:00Z", "")


def test_retry_failed_freshrss_readback_keeps_failed_status_when_marker_still_fails(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _seed_failed_readback(db_path, source_item_id="cn-wire-2", article_id="feed/1/item/failed-2")

    monkeypatch.setenv("FRESHRSS_BASE_URL", "https://fresh.example.com")
    monkeypatch.setenv("FRESHRSS_USER", "tester")
    monkeypatch.setenv("FRESHRSS_PASSWORD", "secret")
    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.get_auth_token",
        lambda base_url, user, password: "token-retry",
    )

    def _raise_mark_failure(base_url, token, article_id):
        raise RuntimeError("marker_still_down")

    monkeypatch.setattr(
        "services.app.world_intelligence_freshrss_readback.mark_article_as_read",
        _raise_mark_failure,
    )

    result = retry_failed_freshrss_readback(db_path, now="2026-04-18T09:00:00Z")

    assert result["retry_candidate_count"] == 1
    assert result["marked_count"] == 0
    assert result["failed_count"] == 1

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT mark_status, last_error
            FROM world_intel_freshrss_consumption
            WHERE source_item_id = 'cn-wire-2'
            """
        ).fetchone()

    assert row == ("failed", "marker_still_down")
