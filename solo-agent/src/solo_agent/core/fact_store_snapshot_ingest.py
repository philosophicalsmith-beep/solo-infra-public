"""Snapshot ingestion and article-level audit helpers for fact_store."""

import json
from pathlib import Path
import sqlite3
import time

from solo_agent.core.fact_db import connect_fact_db


SNAPSHOT_EVENT_SUMMARY_SQL = """
    SELECT
        run_id,
        skill,
        MAX(created_at) AS latest_at,
        SUM(CASE WHEN event_type = 'fetched' THEN 1 ELSE 0 END) AS fetched_count,
        SUM(CASE WHEN event_type = 'candidate' THEN 1 ELSE 0 END) AS candidate_count,
        SUM(CASE WHEN event_type = 'alerted' THEN 1 ELSE 0 END) AS alerted_count,
        SUM(CASE WHEN event_type = 'settled' THEN 1 ELSE 0 END) AS settled_count,
        SUM(CASE WHEN event_type = 'pushed' THEN 1 ELSE 0 END) AS pushed_count
    FROM ingested_article_events
"""


def has_published_run(db_path: str, run_id: str) -> bool:
    """Return whether this run_id has already published."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    row = conn.execute(
        "SELECT 1 FROM published_runs WHERE run_id = ? LIMIT 1",
        (run_id,),
    ).fetchone()
    conn.close()
    return row is not None


def record_publication(db_path: str, run_id: str, skill: str, article_ids: list[str]) -> None:
    """Persist successful publication state and article push marks."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        "INSERT OR REPLACE INTO published_runs (run_id, skill) VALUES (?, ?)",
        (run_id, skill),
    )
    conn.executemany(
        """
        INSERT OR REPLACE INTO pushed_articles (article_id, run_id)
        VALUES (?, ?)
        """,
        [(article_id, run_id) for article_id in article_ids],
    )
    conn.executemany(
        """
        UPDATE ingested_articles
        SET pushed_at = CURRENT_TIMESTAMP
        WHERE article_id = ?
        """,
        [(article_id,) for article_id in article_ids],
    )
    _record_ingested_events(conn, run_id, skill, article_ids, "pushed")
    conn.commit()
    conn.close()


def record_ingested_articles(db_path: str, run_id: str, skill: str, articles: list[dict]) -> None:
    """Persist a shadow snapshot of fetched articles for future daily settlement."""
    normalized_articles = [
        article for article in articles
        if str(article.get("id", "")).strip()
    ]
    if not normalized_articles:
        return

    conn = connect_fact_db(str(Path(db_path).expanduser()))
    existing_payloads = _load_existing_ingested_payloads(
        conn,
        [str(article.get("id", "")).strip() for article in normalized_articles],
    )
    conn.executemany(
        """
        INSERT INTO ingested_articles (
            article_id, title, url, source, published, payload_json,
            first_seen_run_id, first_seen_skill, last_seen_run_id, last_seen_skill
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(article_id) DO UPDATE SET
            title = excluded.title,
            url = excluded.url,
            source = excluded.source,
            published = excluded.published,
            payload_json = excluded.payload_json,
            last_seen_run_id = excluded.last_seen_run_id,
            last_seen_skill = excluded.last_seen_skill,
            last_seen_at = CURRENT_TIMESTAMP
        """,
        [
            (
                str(article.get("id", "")).strip(),
                article.get("title", ""),
                article.get("url", ""),
                article.get("source", ""),
                int(article.get("published", 0) or 0),
                json.dumps(
                    _merge_preserved_payload_fields(
                        dict(article),
                        existing_payloads.get(str(article.get("id", "")).strip(), {}),
                    ),
                    ensure_ascii=False,
                ),
                run_id,
                skill,
                run_id,
                skill,
            )
            for article in normalized_articles
        ],
    )
    _record_ingested_events(
        conn,
        run_id,
        skill,
        [str(article.get("id", "")).strip() for article in normalized_articles],
        "fetched",
    )
    conn.commit()
    conn.close()


def record_candidate_articles(db_path: str, run_id: str, skill: str, article_ids: list[str]) -> None:
    """Persist which articles became candidates in one run."""
    normalized_ids = [
        str(article_id).strip()
        for article_id in article_ids
        if str(article_id).strip()
    ]
    if not normalized_ids:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    _record_ingested_events(conn, run_id, skill, normalized_ids, "candidate")
    conn.commit()
    conn.close()


def mark_articles_alerted(db_path: str, run_id: str, skill: str, article_ids: list[str]) -> None:
    """Mark alerted articles without settling the whole snapshot."""
    _mark_ingested_articles_timestamp(db_path, run_id, skill, article_ids, "alerted_at", "alerted")


def mark_articles_settled(db_path: str, run_id: str, skill: str, article_ids: list[str]) -> None:
    """Mark daily-settled articles after successful settlement run."""
    _mark_ingested_articles_timestamp(db_path, run_id, skill, article_ids, "settled_at", "settled")


def get_pushed_article_ids(db_path: str, recent_days: int | None = None) -> set[str]:
    """Return article IDs pushed recently by solo-agent."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    if recent_days is None:
        rows = conn.execute("SELECT article_id FROM pushed_articles").fetchall()
    else:
        rows = conn.execute(
            """
            SELECT article_id
            FROM pushed_articles
            WHERE pushed_at >= datetime('now', ?)
            """,
            (f"-{recent_days} days",),
        ).fetchall()
    conn.close()
    return {row[0] for row in rows}


def get_ingested_article(db_path: str, article_id: str) -> dict | None:
    """Return one ingested article snapshot row for tests and debugging."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM ingested_articles WHERE article_id = ?",
        (article_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    item = dict(row)
    payload_json = item.get("payload_json", "{}")
    try:
        item["payload"] = json.loads(payload_json) if payload_json else {}
    except json.JSONDecodeError:
        item["payload"] = {}
    item.pop("payload_json", None)
    return item


def get_recent_ingested_articles(
    db_path: str,
    since_hours: int,
    unsettled_only: bool = False,
) -> list[dict]:
    """Return recent ingested article payloads from the local shadow snapshot."""
    cutoff = int(time.time()) - (since_hours * 3600)
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    if unsettled_only:
        rows = conn.execute(
            """
            SELECT *
            FROM ingested_articles
            WHERE published >= ? AND (settled_at = '' OR settled_at IS NULL)
            ORDER BY published DESC
            """,
            (cutoff,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT *
            FROM ingested_articles
            WHERE published >= ?
            ORDER BY published DESC
            """,
            (cutoff,),
        ).fetchall()
    conn.close()

    articles: list[dict] = []
    for row in rows:
        payload_json = row["payload_json"] if "payload_json" in row.keys() else "{}"
        try:
            payload = json.loads(payload_json) if payload_json else {}
        except json.JSONDecodeError:
            payload = {}
        if payload:
            payload["alerted_at"] = row["alerted_at"]
            payload["settled_at"] = row["settled_at"]
            payload["pushed_at"] = row["pushed_at"]
            articles.append(payload)
    return articles


def list_recent_snapshot_runs(db_path: str, limit: int = 10) -> list[dict]:
    """Return recent run-level snapshot audit summaries."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = _list_snapshot_event_summaries(conn, limit)
    conn.close()
    return [dict(row) for row in rows]


def get_snapshot_run_audit(db_path: str, run_id: str) -> dict | None:
    """Return one run's snapshot audit summary."""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = _get_snapshot_event_summary(conn, run_id)
    conn.close()
    if not row:
        return None
    return dict(row)


def list_alerted_unsettled_articles(
    db_path: str,
    since_hours: int = 48,
    limit: int = 50,
) -> list[dict]:
    """Return articles that were alerted but have not yet been settled by daily."""
    cutoff = int(time.time()) - (since_hours * 3600)
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            article_id,
            title,
            url,
            source,
            published,
            first_seen_run_id,
            last_seen_run_id,
            alerted_at,
            settled_at,
            pushed_at
        FROM ingested_articles
        WHERE published >= ?
          AND alerted_at != ''
          AND (settled_at = '' OR settled_at IS NULL)
        ORDER BY published DESC
        LIMIT ?
        """,
        (cutoff, limit),
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def _list_snapshot_event_summaries(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        f"""
        {SNAPSHOT_EVENT_SUMMARY_SQL}
        GROUP BY run_id, skill
        ORDER BY latest_at DESC, run_id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _get_snapshot_event_summary(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute(
        f"""
        {SNAPSHOT_EVENT_SUMMARY_SQL}
        WHERE run_id = ?
        GROUP BY run_id, skill
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()


def _mark_ingested_articles_timestamp(
    db_path: str,
    run_id: str,
    skill: str,
    article_ids: list[str],
    column_name: str,
    event_type: str,
) -> None:
    normalized_ids = [
        str(article_id).strip()
        for article_id in article_ids
        if str(article_id).strip()
    ]
    if not normalized_ids:
        return
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        f"UPDATE ingested_articles SET {column_name} = CURRENT_TIMESTAMP WHERE article_id = ?",
        [(article_id,) for article_id in normalized_ids],
    )
    _record_ingested_events(conn, run_id, skill, normalized_ids, event_type)
    conn.commit()
    conn.close()


def _load_existing_ingested_payloads(
    conn: sqlite3.Connection,
    article_ids: list[str],
) -> dict[str, dict]:
    """读取已有 payload_json，供保留增强字段或回写预标注。"""

    normalized_ids = [article_id for article_id in article_ids if article_id]
    if not normalized_ids:
        return {}
    placeholders = ",".join("?" for _ in normalized_ids)
    rows = conn.execute(
        f"""
        SELECT article_id, payload_json
        FROM ingested_articles
        WHERE article_id IN ({placeholders})
        """,
        normalized_ids,
    ).fetchall()
    payloads: dict[str, dict] = {}
    for article_id, payload_json in rows:
        payloads[str(article_id)] = _load_payload_dict(payload_json)
    return payloads


def _merge_preserved_payload_fields(article: dict, existing_payload: dict) -> dict:
    """保留 payload_json 中的 AI 增强字段，避免重复抓取时被覆盖。"""

    merged = dict(article)
    existing_v3_payload = existing_payload.get("event_clustering_v3", {})
    if isinstance(existing_v3_payload, dict) and existing_v3_payload:
        current_v3_payload = merged.get("event_clustering_v3", {})
        if not isinstance(current_v3_payload, dict):
            current_v3_payload = {}
        merged["event_clustering_v3"] = dict(existing_v3_payload) | dict(current_v3_payload)
    return merged


def _load_payload_dict(payload_json: object) -> dict:
    """安全解析 payload_json。"""

    if isinstance(payload_json, dict):
        return dict(payload_json)
    if isinstance(payload_json, str):
        try:
            payload = json.loads(payload_json) if payload_json else {}
        except json.JSONDecodeError:
            payload = {}
        return payload if isinstance(payload, dict) else {}
    return {}


def _record_ingested_events(
    conn: sqlite3.Connection,
    run_id: str,
    skill: str,
    article_ids: list[str],
    event_type: str,
) -> None:
    normalized_ids = [
        str(article_id).strip()
        for article_id in article_ids
        if str(article_id).strip()
    ]
    if not normalized_ids:
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO ingested_article_events (run_id, skill, article_id, event_type)
        VALUES (?, ?, ?, ?)
        """,
        [(run_id, skill, article_id, event_type) for article_id in normalized_ids],
    )
