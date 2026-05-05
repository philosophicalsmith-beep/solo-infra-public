"""Topic research persistence helpers for the shared fact store."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from solo_agent.core.fact_db import connect_fact_db


def record_research_run(db_path: str, run_record: dict) -> dict:
    normalized = {
        "run_id": str(run_record.get("run_id", "") or "").strip(),
        "parent_run_id": str(run_record.get("parent_run_id", "") or "").strip(),
        "topic": str(run_record.get("topic", "") or "").strip(),
        "locale": str(run_record.get("locale", "") or "").strip(),
        "run_type": str(run_record.get("run_type", "") or "").strip(),
        "watchlist_set": str(run_record.get("watchlist_set", "") or "").strip(),
        "window_days": int(run_record.get("window_days", 30) or 30),
        "depth": str(run_record.get("depth", "standard") or "standard"),
        "delivery_mode": str(run_record.get("delivery_mode", "kb_only") or "kb_only"),
        "status": str(run_record.get("status", "ok") or "ok"),
        "engine_reports_json": json.dumps(list(run_record.get("engine_reports", []) or []), ensure_ascii=False),
        "summary_json": json.dumps(dict(run_record.get("summary", {}) or {}), ensure_ascii=False),
        "report_json": json.dumps(dict(run_record.get("report_json", {}) or {}), ensure_ascii=False),
        "report_markdown": str(run_record.get("report_markdown", "") or ""),
        "finding_count": int(run_record.get("finding_count", 0) or 0),
        "kb_candidate_count": int(run_record.get("kb_candidate_count", 0) or 0),
        "published_message_count": int(run_record.get("published_message_count", 0) or 0),
        "source_run_ids_json": json.dumps(list(run_record.get("source_run_ids", []) or []), ensure_ascii=False),
    }
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        INSERT INTO research_runs (
            run_id, parent_run_id, topic, locale, run_type, watchlist_set,
            window_days, depth, delivery_mode, status, engine_reports_json,
            summary_json, report_json, report_markdown, finding_count,
            kb_candidate_count, published_message_count, source_run_ids_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            parent_run_id = excluded.parent_run_id,
            topic = excluded.topic,
            locale = excluded.locale,
            run_type = excluded.run_type,
            watchlist_set = excluded.watchlist_set,
            window_days = excluded.window_days,
            depth = excluded.depth,
            delivery_mode = excluded.delivery_mode,
            status = excluded.status,
            engine_reports_json = excluded.engine_reports_json,
            summary_json = excluded.summary_json,
            report_json = excluded.report_json,
            report_markdown = excluded.report_markdown,
            finding_count = excluded.finding_count,
            kb_candidate_count = excluded.kb_candidate_count,
            published_message_count = excluded.published_message_count,
            source_run_ids_json = excluded.source_run_ids_json,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            normalized["run_id"],
            normalized["parent_run_id"],
            normalized["topic"],
            normalized["locale"],
            normalized["run_type"],
            normalized["watchlist_set"],
            normalized["window_days"],
            normalized["depth"],
            normalized["delivery_mode"],
            normalized["status"],
            normalized["engine_reports_json"],
            normalized["summary_json"],
            normalized["report_json"],
            normalized["report_markdown"],
            normalized["finding_count"],
            normalized["kb_candidate_count"],
            normalized["published_message_count"],
            normalized["source_run_ids_json"],
        ),
    )
    conn.commit()
    conn.close()
    return get_research_run(db_path, normalized["run_id"]) or {}


def get_research_run(db_path: str, run_id: str) -> dict | None:
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM research_runs WHERE run_id = ?", (run_id,)).fetchone()
    conn.close()
    if not row:
        return None
    return _decode_research_run(dict(row))


def list_recent_research_runs(
    db_path: str,
    *,
    limit: int = 20,
    run_type: str = "",
    locale: str = "",
    watchlist_set: str = "",
    topic: str = "",
    status: str = "",
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if str(run_type or "").strip():
        clauses.append("run_type = ?")
        params.append(str(run_type or "").strip())
    if str(locale or "").strip():
        clauses.append("locale = ?")
        params.append(str(locale or "").strip())
    if str(watchlist_set or "").strip():
        clauses.append("watchlist_set = ?")
        params.append(str(watchlist_set or "").strip())
    if str(topic or "").strip():
        clauses.append("topic = ?")
        params.append(str(topic or "").strip())
    if str(status or "").strip():
        clauses.append("status = ?")
        params.append(str(status or "").strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"SELECT * FROM research_runs {where_sql} ORDER BY created_at DESC, run_id DESC LIMIT ?",
        (*params, max(int(limit or 20), 1)),
    ).fetchall()
    conn.close()
    return [_decode_research_run(dict(row)) for row in rows]


def record_research_findings(db_path: str, run_id: str, findings: list[dict]) -> int:
    normalized = [
        {
            "finding_id": str(item.get("finding_id", "") or "").strip(),
            "topic": str(item.get("topic", "") or "").strip(),
            "locale": str(item.get("locale", "") or "").strip(),
            "platform": str(item.get("platform", "") or "").strip(),
            "title": str(item.get("title", "") or "").strip(),
            "summary": str(item.get("summary", "") or "").strip(),
            "url": str(item.get("url", "") or "").strip(),
            "score": int(item.get("score", 0) or 0),
            "source": str(item.get("source", "") or "").strip(),
            "author": str(item.get("author", "") or "").strip(),
            "published_at": str(item.get("published_at", "") or "").strip(),
            "relevance": str(item.get("relevance", "") or "").strip(),
            "rank_index": int(item.get("rank_index", 0) or 0),
            "payload_json": json.dumps(dict(item), ensure_ascii=False),
        }
        for item in findings
        if str(item.get("finding_id", "") or "").strip()
    ]
    if not normalized:
        return 0
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT INTO research_findings (
            finding_id, run_id, topic, locale, platform, title, summary, url,
            score, source, author, published_at, relevance, rank_index, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(finding_id) DO UPDATE SET
            topic = excluded.topic,
            locale = excluded.locale,
            platform = excluded.platform,
            title = excluded.title,
            summary = excluded.summary,
            url = excluded.url,
            score = excluded.score,
            source = excluded.source,
            author = excluded.author,
            published_at = excluded.published_at,
            relevance = excluded.relevance,
            rank_index = excluded.rank_index,
            payload_json = excluded.payload_json
        """,
        [
            (
                item["finding_id"],
                run_id,
                item["topic"],
                item["locale"],
                item["platform"],
                item["title"],
                item["summary"],
                item["url"],
                item["score"],
                item["source"],
                item["author"],
                item["published_at"],
                item["relevance"],
                item["rank_index"],
                item["payload_json"],
            )
            for item in normalized
        ],
    )
    conn.commit()
    rowcount = len(normalized)
    conn.close()
    return rowcount


def list_research_findings(
    db_path: str,
    *,
    run_id: str = "",
    topic: str = "",
    locale: str = "",
    limit: int = 50,
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if str(run_id or "").strip():
        clauses.append("run_id = ?")
        params.append(str(run_id or "").strip())
    if str(topic or "").strip():
        clauses.append("topic = ?")
        params.append(str(topic or "").strip())
    if str(locale or "").strip():
        clauses.append("locale = ?")
        params.append(str(locale or "").strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"SELECT * FROM research_findings {where_sql} ORDER BY score DESC, rank_index ASC, created_at DESC LIMIT ?",
        (*params, max(int(limit or 50), 1)),
    ).fetchall()
    conn.close()
    return [_decode_finding(dict(row)) for row in rows]


def upsert_research_topic_watchlist(
    db_path: str,
    *,
    watchlist_set: str,
    topic: str,
    locales: list[str] | None = None,
    notes: str = "",
    enabled: bool = True,
    metadata: dict | None = None,
) -> dict:
    normalized_watchlist_set = str(watchlist_set or "default").strip() or "default"
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        raise ValueError("topic 不能为空")
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.execute(
        """
        INSERT INTO research_topic_watchlists (
            watchlist_set, topic, locales_json, enabled, notes, metadata_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(watchlist_set, topic) DO UPDATE SET
            locales_json = excluded.locales_json,
            enabled = excluded.enabled,
            notes = excluded.notes,
            metadata_json = excluded.metadata_json,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            normalized_watchlist_set,
            normalized_topic,
            json.dumps(list(locales or ["dual"]), ensure_ascii=False),
            1 if enabled else 0,
            str(notes or ""),
            json.dumps(dict(metadata or {}), ensure_ascii=False),
        ),
    )
    conn.commit()
    conn.close()
    items = list_research_topic_watchlists(
        db_path,
        watchlist_set=normalized_watchlist_set,
        enabled_only=False,
        limit=200,
    )
    for item in items:
        if item["topic"] == normalized_topic:
            return item
    return {}


def list_research_topic_watchlists(
    db_path: str,
    *,
    watchlist_set: str = "",
    enabled_only: bool = False,
    limit: int = 50,
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if str(watchlist_set or "").strip():
        clauses.append("watchlist_set = ?")
        params.append(str(watchlist_set or "").strip())
    if enabled_only:
        clauses.append("enabled = 1")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"SELECT * FROM research_topic_watchlists {where_sql} ORDER BY updated_at DESC, topic ASC LIMIT ?",
        (*params, max(int(limit or 50), 1)),
    ).fetchall()
    conn.close()
    return [_decode_watchlist(dict(row)) for row in rows]


def record_research_kb_candidates(db_path: str, run_id: str, candidates: list[dict]) -> int:
    normalized = [
        {
            "candidate_id": str(item.get("candidate_id", "") or "").strip(),
            "finding_id": str(item.get("finding_id", "") or "").strip(),
            "topic": str(item.get("topic", "") or "").strip(),
            "locale": str(item.get("locale", "") or "").strip(),
            "title": str(item.get("title", "") or "").strip(),
            "summary": str(item.get("summary", "") or "").strip(),
            "url": str(item.get("url", "") or "").strip(),
            "status": str(item.get("status", "candidate") or "candidate"),
            "staging_path": str(item.get("staging_path", "") or ""),
            "payload_json": json.dumps(dict(item.get("payload", {}) or {}), ensure_ascii=False),
        }
        for item in candidates
        if str(item.get("candidate_id", "") or "").strip()
    ]
    if not normalized:
        return 0
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        INSERT INTO research_kb_candidates (
            candidate_id, run_id, finding_id, topic, locale, title, summary, url,
            status, staging_path, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(candidate_id) DO UPDATE SET
            finding_id = excluded.finding_id,
            topic = excluded.topic,
            locale = excluded.locale,
            title = excluded.title,
            summary = excluded.summary,
            url = excluded.url,
            status = excluded.status,
            staging_path = excluded.staging_path,
            payload_json = excluded.payload_json,
            updated_at = CURRENT_TIMESTAMP
        """,
        [
            (
                item["candidate_id"],
                run_id,
                item["finding_id"],
                item["topic"],
                item["locale"],
                item["title"],
                item["summary"],
                item["url"],
                item["status"],
                item["staging_path"],
                item["payload_json"],
            )
            for item in normalized
        ],
    )
    conn.commit()
    rowcount = len(normalized)
    conn.close()
    return rowcount


def list_research_kb_candidates(
    db_path: str,
    *,
    run_id: str = "",
    status: str = "",
    limit: int = 50,
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if str(run_id or "").strip():
        clauses.append("run_id = ?")
        params.append(str(run_id or "").strip())
    if str(status or "").strip():
        clauses.append("status = ?")
        params.append(str(status or "").strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        f"SELECT * FROM research_kb_candidates {where_sql} ORDER BY created_at DESC, candidate_id DESC LIMIT ?",
        (*params, max(int(limit or 50), 1)),
    ).fetchall()
    conn.close()
    return [_decode_kb_candidate(dict(row)) for row in rows]


def mark_research_kb_candidates_status(
    db_path: str,
    *,
    candidate_ids: list[str],
    status: str,
    staging_path: str = "",
) -> int:
    normalized_ids = [str(candidate_id or "").strip() for candidate_id in list(candidate_ids or []) if str(candidate_id or "").strip()]
    if not normalized_ids:
        return 0
    conn = connect_fact_db(str(Path(db_path).expanduser()))
    conn.executemany(
        """
        UPDATE research_kb_candidates
        SET status = ?, staging_path = CASE WHEN ? != '' THEN ? ELSE staging_path END, updated_at = CURRENT_TIMESTAMP
        WHERE candidate_id = ?
        """,
        [(str(status or "").strip(), str(staging_path or "").strip(), str(staging_path or "").strip(), candidate_id) for candidate_id in normalized_ids],
    )
    conn.commit()
    count = conn.total_changes
    conn.close()
    return int(count or 0)


def _decode_research_run(row: dict) -> dict:
    return {
        **row,
        "window_days": int(row.get("window_days", 30) or 30),
        "finding_count": int(row.get("finding_count", 0) or 0),
        "kb_candidate_count": int(row.get("kb_candidate_count", 0) or 0),
        "published_message_count": int(row.get("published_message_count", 0) or 0),
        "engine_reports": _json_loads(row.get("engine_reports_json"), []),
        "summary": _json_loads(row.get("summary_json"), {}),
        "report_json": _json_loads(row.get("report_json"), {}),
        "source_run_ids": _json_loads(row.get("source_run_ids_json"), []),
    }


def _decode_finding(row: dict) -> dict:
    payload = _json_loads(row.get("payload_json"), {})
    payload.setdefault("finding_id", row.get("finding_id", ""))
    payload.setdefault("run_id", row.get("run_id", ""))
    payload.setdefault("topic", row.get("topic", ""))
    payload.setdefault("locale", row.get("locale", ""))
    payload.setdefault("platform", row.get("platform", ""))
    payload.setdefault("title", row.get("title", ""))
    payload.setdefault("summary", row.get("summary", ""))
    payload.setdefault("url", row.get("url", ""))
    payload.setdefault("score", int(row.get("score", 0) or 0))
    payload.setdefault("source", row.get("source", ""))
    payload.setdefault("author", row.get("author", ""))
    payload.setdefault("published_at", row.get("published_at", ""))
    payload.setdefault("relevance", row.get("relevance", ""))
    payload.setdefault("rank_index", int(row.get("rank_index", 0) or 0))
    return payload


def _decode_watchlist(row: dict) -> dict:
    return {
        **row,
        "enabled": bool(int(row.get("enabled", 0) or 0)),
        "locales": _json_loads(row.get("locales_json"), ["dual"]),
        "metadata": _json_loads(row.get("metadata_json"), {}),
    }


def _decode_kb_candidate(row: dict) -> dict:
    return {
        **row,
        "payload": _json_loads(row.get("payload_json"), {}),
    }


def _json_loads(value: str | None, default):
    try:
        return json.loads(value) if value else default
    except json.JSONDecodeError:
        return default
