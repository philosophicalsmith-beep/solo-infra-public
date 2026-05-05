"""Queue helpers for async world intelligence governance jobs."""

from __future__ import annotations

from datetime import timedelta
import json
import uuid
from typing import Any

from services.app.intelligence.ingest import connect_world_intelligence_db
from services.app.intelligence.ingest import init_world_intelligence_tables
from services.app.world_intelligence_models import format_dt
from services.app.world_intelligence_models import parse_dt


def enqueue_world_intel_governance_job(
    db_path: str,
    *,
    job_type: str,
    story_key: str = "",
    event_id: str = "",
    payload: dict[str, Any] | None = None,
    idempotency_key: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    normalized_idempotency_key = str(idempotency_key or "").strip()
    with connect_world_intelligence_db(db_path) as conn:
        if normalized_idempotency_key:
            existing = conn.execute(
                """
                SELECT job_id, job_status
                FROM world_intel_governance_jobs
                WHERE idempotency_key = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (normalized_idempotency_key,),
            ).fetchone()
            if existing is not None:
                return {
                    "status": "duplicate",
                    "job_id": str(existing[0] or ""),
                    "job_status": str(existing[1] or ""),
                }

        job_id = "wig_" + uuid.uuid4().hex[:12]
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'pending', 0, '', '', '', '', '', ?, ?, ?)
            """,
            (
                job_id,
                str(job_type or "").strip(),
                str(story_key or "").strip(),
                str(event_id or "").strip(),
                json.dumps(dict(payload or {}), ensure_ascii=False, sort_keys=True),
                normalized_idempotency_key,
                timestamp,
                timestamp,
            ),
        )
        _sync_event_governance_state(
            conn,
            event_id=str(event_id or "").strip(),
            sync_job_id=job_id,
            sync_operation="enqueue",
        )
        conn.commit()
    return {"status": "queued", "job_id": job_id}


def claim_world_intel_governance_jobs(
    db_path: str,
    *,
    job_type: str,
    worker_name: str,
    limit: int = 10,
    stale_claim_after_seconds: int = 3600,
    now: str | None = None,
) -> list[dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    claimed: list[dict[str, Any]] = []
    with connect_world_intelligence_db(db_path) as conn:
        stale_seconds = max(int(stale_claim_after_seconds or 0), 1)
        stale_before = format_dt(parse_dt(timestamp) - timedelta(seconds=stale_seconds))
        conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = 'pending',
                claimed_by = '',
                claimed_at = '',
                updated_at = ?
            WHERE job_type = ?
              AND job_status = 'claimed'
              AND claimed_at != ''
              AND claimed_at <= ?
            """,
            (timestamp, str(job_type or "").strip(), stale_before),
        )
        rows = conn.execute(
            """
            SELECT job_id, job_type, story_key, event_id, payload_json, attempt_count,
                   next_retry_at, cooldown_until, idempotency_key, created_at, updated_at
            FROM world_intel_governance_jobs
            WHERE job_type = ?
              AND job_status = 'pending'
              AND (next_retry_at = '' OR next_retry_at <= ?)
              AND (cooldown_until = '' OR cooldown_until <= ?)
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (str(job_type or "").strip(), timestamp, timestamp, max(int(limit or 0), 1)),
        ).fetchall()
        for row in rows:
            update_cursor = conn.execute(
                """
                UPDATE world_intel_governance_jobs
                SET job_status = 'claimed',
                    attempt_count = attempt_count + 1,
                    claimed_by = ?,
                    claimed_at = ?,
                    updated_at = ?
                WHERE job_id = ? AND job_status = 'pending'
                """,
                (str(worker_name or "").strip(), timestamp, timestamp, str(row[0] or "")),
            )
            if int(update_cursor.rowcount or 0) <= 0:
                continue
            try:
                payload = json.loads(row[4] or "{}")
            except (TypeError, json.JSONDecodeError):
                payload = {}
            claimed.append(
                {
                    "job_id": str(row[0] or ""),
                    "job_type": str(row[1] or ""),
                    "story_key": str(row[2] or ""),
                    "event_id": str(row[3] or ""),
                    "payload": dict(payload or {}),
                    "attempt_count": int(row[5] or 0) + 1,
                    "next_retry_at": str(row[6] or ""),
                    "cooldown_until": str(row[7] or ""),
                    "idempotency_key": str(row[8] or ""),
                    "created_at": str(row[9] or ""),
                    "updated_at": str(row[10] or ""),
                }
            )
            _sync_event_governance_state(
                conn,
                event_id=str(row[3] or "").strip(),
                sync_job_id=str(row[0] or "").strip(),
                sync_operation="claim",
            )
        conn.commit()
    return claimed


def complete_world_intel_governance_job(
    db_path: str,
    *,
    job_id: str,
    status: str = "done",
    last_error: str = "",
    next_retry_at: str = "",
    cooldown_until: str = "",
    now: str | None = None,
) -> None:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT event_id
            FROM world_intel_governance_jobs
            WHERE job_id = ?
            """,
            (str(job_id or "").strip(),),
        ).fetchone()
        conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = ?,
                last_error = ?,
                next_retry_at = ?,
                cooldown_until = ?,
                claimed_by = '',
                claimed_at = '',
                updated_at = ?
            WHERE job_id = ?
            """,
            (
                str(status or "done").strip(),
                str(last_error or "").strip(),
                str(next_retry_at or "").strip(),
                str(cooldown_until or "").strip(),
                timestamp,
                str(job_id or "").strip(),
            ),
        )
        _sync_event_governance_state(
            conn,
            event_id=str((row[0] if row else "") or "").strip(),
            sync_job_id=str(job_id or "").strip(),
            sync_operation="complete",
        )
        conn.commit()


def fail_world_intel_governance_job(
    db_path: str,
    *,
    job_id: str,
    last_error: str,
    retry_after_seconds: int = 0,
    max_attempts: int = 5,
    now: str | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    timestamp = format_dt(now)
    normalized_job_id = str(job_id or "").strip()
    if not normalized_job_id:
        return {"status": "missing_job"}

    with connect_world_intelligence_db(db_path) as conn:
        row = conn.execute(
            """
            SELECT attempt_count, event_id
            FROM world_intel_governance_jobs
            WHERE job_id = ?
            """,
            (normalized_job_id,),
        ).fetchone()
        if row is None:
            return {"status": "missing_job"}

        attempt_count = int(row[0] or 0)
        event_id = str(row[1] or "").strip()
        if attempt_count >= max(int(max_attempts or 0), 1):
            next_status = "dead_letter"
            next_retry_at = ""
        else:
            next_status = "pending"
            backoff_seconds = max(int(retry_after_seconds or 0), 0)
            next_retry_at = (
                format_dt(parse_dt(timestamp) + timedelta(seconds=backoff_seconds))
                if backoff_seconds > 0 else ""
            )
        conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = ?,
                last_error = ?,
                next_retry_at = ?,
                claimed_by = '',
                claimed_at = '',
                updated_at = ?
            WHERE job_id = ?
            """,
            (
                next_status,
                str(last_error or "").strip(),
                next_retry_at,
                timestamp,
                normalized_job_id,
            ),
        )
        _sync_event_governance_state(
            conn,
            event_id=event_id,
            sync_job_id=normalized_job_id,
            sync_operation="fail",
        )
        conn.commit()
    return {
        "status": next_status,
        "job_id": normalized_job_id,
        "attempt_count": attempt_count,
        "next_retry_at": next_retry_at,
    }


def _sync_event_governance_state(
    conn,
    *,
    event_id: str,
    sync_job_id: str = "",
    sync_operation: str = "",
) -> None:
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return
    normalized_job_id = str(sync_job_id or "").strip()
    if normalized_job_id and _job_is_superseded_by_manual_correction(
        conn,
        event_id=normalized_event_id,
        job_id=normalized_job_id,
    ):
        return
    event_row = conn.execute(
        """
        SELECT COALESCE(governance_state, 'stable')
        FROM world_intel_events
        WHERE event_id = ?
        """,
        (normalized_event_id,),
    ).fetchone()
    if event_row is None:
        return
    current_state = str(event_row[0] or "stable")
    if current_state == "merged":
        return
    correction_cutoff = _latest_manual_settlement_created_at(conn, event_id=normalized_event_id)
    if correction_cutoff:
        params: tuple[str, ...]
        if normalized_job_id and str(sync_operation or "").strip() == "enqueue":
            query = """
            SELECT
                SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
            FROM world_intel_governance_jobs
            WHERE event_id = ?
              AND (created_at > ? OR job_id = ?)
            """
            params = (normalized_event_id, correction_cutoff, normalized_job_id)
        else:
            query = """
            SELECT
                SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
            FROM world_intel_governance_jobs
            WHERE event_id = ?
              AND created_at > ?
            """
            params = (normalized_event_id, correction_cutoff)
        counts = conn.execute(
            query,
            params,
        ).fetchone()
    else:
        counts = conn.execute(
            """
            SELECT
                SUM(CASE WHEN job_status = 'pending' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'claimed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN job_status = 'dead_letter' THEN 1 ELSE 0 END)
            FROM world_intel_governance_jobs
            WHERE event_id = ?
            """,
            (normalized_event_id,),
        ).fetchone()
    pending_count = int((counts[0] if counts else 0) or 0)
    claimed_count = int((counts[1] if counts else 0) or 0)
    dead_letter_count = int((counts[2] if counts else 0) or 0)
    next_state = (
        "dead_letter"
        if dead_letter_count > 0
        else "provisional"
        if pending_count > 0 or claimed_count > 0
        else "stable"
    )
    if next_state == current_state:
        return
    conn.execute(
        """
        UPDATE world_intel_events
        SET governance_state = ?,
            event_version = CASE
                WHEN COALESCE(governance_state, 'stable') <> ? THEN COALESCE(event_version, 1) + 1
                ELSE COALESCE(event_version, 1)
            END
        WHERE event_id = ?
        """,
        (
            next_state,
            next_state,
            normalized_event_id,
        ),
    )


def _job_is_superseded_by_manual_correction(conn, *, event_id: str, job_id: str) -> bool:
    normalized_event_id = str(event_id or "").strip()
    normalized_job_id = str(job_id or "").strip()
    if not normalized_event_id or not normalized_job_id:
        return False
    row = conn.execute(
        """
        SELECT created_at
        FROM world_intel_governance_jobs
        WHERE job_id = ?
        LIMIT 1
        """,
        (normalized_job_id,),
    ).fetchone()
    if row is None:
        return False
    job_created_at = str(row[0] or "").strip()
    if not job_created_at:
        return False
    correction_row = conn.execute(
        """
        SELECT 1
        FROM world_intel_manual_corrections
        WHERE COALESCE(superseded_by_correction_id, '') = ''
          AND created_at > ?
          AND (
                source_event_id = ?
             OR target_event_id = ?
          )
        LIMIT 1
        """,
        (
            job_created_at,
            normalized_event_id,
            normalized_event_id,
        ),
    ).fetchone()
    return correction_row is not None


def _latest_manual_settlement_created_at(conn, *, event_id: str) -> str:
    normalized_event_id = str(event_id or "").strip()
    if not normalized_event_id:
        return ""
    row = conn.execute(
        """
        SELECT created_at
        FROM world_intel_manual_corrections
        WHERE COALESCE(superseded_by_correction_id, '') = ''
          AND (
                source_event_id = ?
             OR target_event_id = ?
          )
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (
            normalized_event_id,
            normalized_event_id,
        ),
    ).fetchone()
    return str(row[0] or "").strip() if row is not None else ""
