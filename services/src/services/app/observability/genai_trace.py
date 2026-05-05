"""Privacy-preserving GenAI trace and queue observability helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import sqlite3
import uuid
from typing import Any

from services.sqlite_schema import assert_supported_schema_version, ensure_schema_versions_table, record_schema_version
from services.sqlite_runtime import connect_sqlite

GENAI_TRACE_SCHEMA_NAME = "services.app.observability.genai_trace"
GENAI_TRACE_SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_observability_tables(db_path: str) -> None:
    with connect_sqlite(db_path, wal=True) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, GENAI_TRACE_SCHEMA_NAME, GENAI_TRACE_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_genai_traces (
                trace_id TEXT PRIMARY KEY,
                run_id TEXT DEFAULT '',
                lane TEXT NOT NULL,
                stage TEXT NOT NULL,
                model TEXT DEFAULT '',
                provider TEXT DEFAULT '',
                input_hash TEXT DEFAULT '',
                output_hash TEXT DEFAULT '',
                latency_ms INTEGER NOT NULL DEFAULT 0,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                error_kind TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_app_genai_traces_lane_stage
            ON app_genai_traces(lane, stage, created_at)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_queue_metrics (
                metric_id TEXT PRIMARY KEY,
                queue_name TEXT NOT NULL,
                pending_count INTEGER NOT NULL DEFAULT 0,
                claimed_count INTEGER NOT NULL DEFAULT 0,
                dead_letter_count INTEGER NOT NULL DEFAULT 0,
                oldest_pending_age_seconds INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_app_queue_metrics_queue
            ON app_queue_metrics(queue_name, created_at)
            """
        )
        record_schema_version(conn, GENAI_TRACE_SCHEMA_NAME, GENAI_TRACE_SCHEMA_VERSION)
        conn.commit()


def record_genai_trace(
    db_path: str,
    *,
    lane: str,
    stage: str,
    run_id: str = "",
    model: str = "",
    provider: str = "",
    input_text: str = "",
    output_text: str = "",
    latency_ms: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    status: str = "ok",
    error_kind: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    init_observability_tables(db_path)
    timestamp = str(now or _now_iso())
    trace_id = "gt_" + uuid.uuid4().hex[:12]
    input_hash = _hash_text(input_text)
    output_hash = _hash_text(output_text)
    normalized_status = _normalize_status(status)
    with connect_sqlite(db_path, wal=True) as conn:
        conn.execute(
            """
            INSERT INTO app_genai_traces (
                trace_id, run_id, lane, stage, model, provider,
                input_hash, output_hash, latency_ms, prompt_tokens,
                completion_tokens, status, error_kind, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                str(run_id or ""),
                str(lane or "").strip(),
                str(stage or "").strip(),
                str(model or "").strip(),
                str(provider or "").strip(),
                input_hash,
                output_hash,
                max(int(latency_ms or 0), 0),
                max(int(prompt_tokens or 0), 0),
                max(int(completion_tokens or 0), 0),
                normalized_status,
                str(error_kind or "").strip(),
                timestamp,
            ),
        )
        conn.commit()
    return {
        "status": "ok",
        "trace_id": trace_id,
        "input_hash": input_hash,
        "output_hash": output_hash,
        "recorded_status": normalized_status,
    }


def record_queue_metric_snapshot(
    db_path: str,
    *,
    queue_name: str,
    pending_count: int,
    claimed_count: int = 0,
    dead_letter_count: int = 0,
    oldest_pending_age_seconds: int = 0,
    now: str | None = None,
) -> dict[str, Any]:
    init_observability_tables(db_path)
    timestamp = str(now or _now_iso())
    metric_id = "qm_" + uuid.uuid4().hex[:12]
    with connect_sqlite(db_path, wal=True) as conn:
        conn.execute(
            """
            INSERT INTO app_queue_metrics (
                metric_id, queue_name, pending_count, claimed_count,
                dead_letter_count, oldest_pending_age_seconds, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                metric_id,
                str(queue_name or "").strip(),
                max(int(pending_count or 0), 0),
                max(int(claimed_count or 0), 0),
                max(int(dead_letter_count or 0), 0),
                max(int(oldest_pending_age_seconds or 0), 0),
                timestamp,
            ),
        )
        conn.commit()
    return {"status": "ok", "metric_id": metric_id}


def build_observability_snapshot(db_path: str) -> dict[str, Any]:
    init_observability_tables(db_path)
    with connect_sqlite(db_path, row_factory=True, readonly=True) as conn:
        trace_rows = conn.execute(
            """
            SELECT lane, stage, status, latency_ms, prompt_tokens, completion_tokens
            FROM app_genai_traces
            ORDER BY created_at ASC
            """
        ).fetchall()
        queue_rows = _load_latest_queue_rows(conn)
    lanes: dict[str, Any] = {}
    for row in trace_rows:
        lane = str(row["lane"] or "unknown")
        stage = str(row["stage"] or "unknown")
        stage_payload = lanes.setdefault(lane, {"stages": {}})["stages"].setdefault(stage, _empty_stage())
        _add_trace_to_stage(stage_payload, row)
    for lane_payload in lanes.values():
        for stage_payload in lane_payload["stages"].values():
            count = int(stage_payload["trace_count"] or 0)
            stage_payload["avg_latency_ms"] = 0 if count == 0 else round(stage_payload.pop("_latency_total_ms") / count)
            stage_payload["avg_prompt_tokens"] = 0 if count == 0 else round(stage_payload.pop("_prompt_total") / count)
            stage_payload["avg_completion_tokens"] = 0 if count == 0 else round(stage_payload.pop("_completion_total") / count)
    return {
        "status": "ok",
        "lanes": lanes,
        "queues": queue_rows,
    }


def _load_latest_queue_rows(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT q.queue_name, q.pending_count, q.claimed_count, q.dead_letter_count,
               q.oldest_pending_age_seconds, q.created_at
        FROM app_queue_metrics AS q
        JOIN (
            SELECT queue_name, MAX(created_at) AS max_created_at
            FROM app_queue_metrics
            GROUP BY queue_name
        ) AS latest
          ON latest.queue_name = q.queue_name
         AND latest.max_created_at = q.created_at
        ORDER BY q.queue_name ASC
        """
    ).fetchall()
    return {
        str(row["queue_name"] or ""): {
            "pending_count": int(row["pending_count"] or 0),
            "claimed_count": int(row["claimed_count"] or 0),
            "dead_letter_count": int(row["dead_letter_count"] or 0),
            "oldest_pending_age_seconds": int(row["oldest_pending_age_seconds"] or 0),
            "created_at": str(row["created_at"] or ""),
        }
        for row in rows
    }


def _empty_stage() -> dict[str, Any]:
    return {
        "trace_count": 0,
        "ok_count": 0,
        "error_count": 0,
        "timeout_count": 0,
        "fallback_count": 0,
        "_latency_total_ms": 0,
        "_prompt_total": 0,
        "_completion_total": 0,
    }


def _add_trace_to_stage(stage_payload: dict[str, Any], row: sqlite3.Row) -> None:
    status = _normalize_status(row["status"])
    stage_payload["trace_count"] += 1
    if status == "ok":
        stage_payload["ok_count"] += 1
    elif status == "timeout":
        stage_payload["timeout_count"] += 1
    elif status == "fallback":
        stage_payload["fallback_count"] += 1
    else:
        stage_payload["error_count"] += 1
    stage_payload["_latency_total_ms"] += int(row["latency_ms"] or 0)
    stage_payload["_prompt_total"] += int(row["prompt_tokens"] or 0)
    stage_payload["_completion_total"] += int(row["completion_tokens"] or 0)


def _hash_text(value: str) -> str:
    text = str(value or "")
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _normalize_status(value: Any) -> str:
    status = str(value or "ok").strip().lower()
    return status if status in {"ok", "error", "timeout", "fallback"} else "error"
