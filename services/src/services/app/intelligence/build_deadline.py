"""World intelligence deadline and retry helpers grouped by stage."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
import json
import os
import signal
import time
from typing import Any

from services.app.intelligence.inference import resolve_world_intel_retry_after_seconds
from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
    release_world_intel_story_claim,
)
from services.app.world_intelligence_models import format_dt, parse_dt

class WorldIntelSoftDeadlineReached(RuntimeError):
    def __init__(self, phase_name: str):
        self.phase_name = str(phase_name or "story_process")
        super().__init__(f"soft_deadline_reached:{self.phase_name}")

def _resolve_recent_merge_cloud_circuit(
    db_path: str,
    *,
    now: str,
    error_kind: str = "merge_timeout",
) -> str | None:
    cooldown_seconds = resolve_world_intel_retry_after_seconds(
        error_kind=error_kind,
        stage="merge",
    )
    cutoff = format_dt(parse_dt(str(now or format_dt())) - timedelta(seconds=max(int(cooldown_seconds or 0), 1)))
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT summary_json
            FROM world_intel_runs
            WHERE run_id LIKE 'wi-process:%'
              AND created_at >= ?
            ORDER BY created_at DESC
            LIMIT 6
            """,
            (cutoff,),
        ).fetchall()
    for row in rows:
        summary = json.loads(row[0] or "{}")
        if int(summary.get("merge_cloud_timeout_count") or 0) > 0:
            return str(summary.get("merge_cloud_error_kind") or error_kind)
    return None

def _resolve_processing_soft_deadline_seconds() -> int | None:
    raw_soft = str(os.getenv("WORLD_INTEL_PROCESS_SOFT_DEADLINE_SECONDS", "") or "").strip()
    if raw_soft:
        try:
            resolved_soft = int(raw_soft)
        except ValueError:
            resolved_soft = 0
        if resolved_soft <= 0:
            return None
        return resolved_soft
    raw_timeout = str(os.getenv("WORLD_INTEL_PROCESS_TIMEOUT_SECONDS", "") or "").strip()
    if not raw_timeout:
        return None
    try:
        timeout_seconds = int(raw_timeout)
    except ValueError:
        return None
    if timeout_seconds <= 0:
        return None
    safety_buffer = min(30, max(10, timeout_seconds // 10))
    if timeout_seconds <= safety_buffer:
        return max(1, timeout_seconds - 1)
    return max(1, timeout_seconds - safety_buffer)

def _soft_deadline_reached(
    *,
    total_started_at: float,
    soft_deadline_seconds: int | None,
) -> bool:
    if soft_deadline_seconds is None or int(soft_deadline_seconds) <= 0:
        return False
    return (time.perf_counter() - total_started_at) >= float(soft_deadline_seconds)

def _remaining_soft_deadline_seconds(
    *,
    total_started_at: float,
    soft_deadline_seconds: int | None,
) -> int | None:
    if soft_deadline_seconds is None or int(soft_deadline_seconds) <= 0:
        return None
    remaining = int(float(soft_deadline_seconds) - (time.perf_counter() - total_started_at))
    return max(0, remaining)

def _resolve_cloud_timeout_cap_seconds() -> float:
    raw = str(os.getenv("WORLD_INTEL_CLOUD_TIMEOUT_SECONDS", "") or "").strip()
    if not raw:
        return 45.0
    try:
        return max(1.0, float(raw))
    except ValueError:
        return 45.0

def _resolve_merge_cloud_timeout_seconds(
    *,
    total_started_at: float,
    soft_deadline_seconds: int | None,
    reserve_seconds: int = 15,
) -> float | None:
    from services.app.intelligence import build as build_facade

    remaining = build_facade._remaining_soft_deadline_seconds(
        total_started_at=total_started_at,
        soft_deadline_seconds=soft_deadline_seconds,
    )
    if remaining is None:
        return None
    timeout_budget = float(remaining - max(1, int(reserve_seconds)))
    if timeout_budget <= 0:
        return None
    return min(build_facade._resolve_cloud_timeout_cap_seconds(), max(1.0, timeout_budget))

@contextmanager
def _processing_soft_deadline_guard(
    *,
    total_started_at: float,
    soft_deadline_seconds: int | None,
    phase_name: str,
    reserve_seconds: int = 15,
) -> Any:
    from services.app.intelligence import build as build_facade

    remaining = build_facade._remaining_soft_deadline_seconds(
        total_started_at=total_started_at,
        soft_deadline_seconds=soft_deadline_seconds,
    )
    if remaining is None:
        yield
        return
    reserve = max(1, int(reserve_seconds))
    if remaining <= reserve:
        raise WorldIntelSoftDeadlineReached(phase_name)
    if not (hasattr(signal, "setitimer") and hasattr(signal, "ITIMER_REAL") and hasattr(signal, "SIGALRM")):
        yield
        return
    previous_handler = signal.getsignal(signal.SIGALRM)
    timeout_seconds = max(1, remaining - reserve)

    def _handle_alarm(signum, frame):  # pragma: no cover
        raise WorldIntelSoftDeadlineReached(phase_name)

    signal.signal(signal.SIGALRM, _handle_alarm)
    signal.setitimer(signal.ITIMER_REAL, float(timeout_seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous_handler)

def _release_deferred_story_claims(
    db_path: str,
    *,
    story_contexts: list[dict[str, Any]],
    processor_run_id: str,
    now: str | None = None,
) -> int:
    released_count = 0
    seen_story_keys: set[str] = set()
    for story_context in list(story_contexts or []):
        claimed_story_key = str(story_context.get("claimed_story_key") or story_context.get("story_key") or "").strip()
        if not claimed_story_key or claimed_story_key in seen_story_keys:
            continue
        seen_story_keys.add(claimed_story_key)
        payload = release_world_intel_story_claim(
            db_path,
            story_key=claimed_story_key,
            processor_run_id=processor_run_id,
            now=now,
            reason="soft_deadline_requeued",
            error_kind="processor_deadline",
        )
        released_count += int(bool(payload.get("released")))
    return released_count
