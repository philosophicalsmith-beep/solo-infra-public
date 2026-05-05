"""Deterministic trust read model for world intelligence frontdoor.

只做规则计算，不调用 LLM、不做异步治理决策。
- build_world_intel_event_trust_snapshot: 单事件 → trust_state + badges + reasons + 计数
- build_world_intel_event_trust_index: 批量返回 event_id → snapshot 字典，用于 bundle 注入

trust_state 优先级（高 → 低）：
    summary_may_lag > suspected_duplicate > needs_governance > single_source_observation > confirmed
"""

from __future__ import annotations

from datetime import datetime, timedelta
import sqlite3
from typing import Any

from services.app.intelligence.ingest import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_duplicate_candidates import (
    count_open_duplicate_candidates_by_event,
)
from services.app.world_intelligence_models import format_dt, parse_dt, utc_now


_TRUST_STATE_PRIORITY: dict[str, int] = {
    "confirmed": 0,
    "single_source_observation": 1,
    "needs_governance": 2,
    "suspected_duplicate": 3,
    "summary_may_lag": 4,
}

_BADGE_DEFS: dict[str, dict[str, str]] = {
    "multi_source_confirmed": {"label": "多源确认", "severity": "good"},
    "single_source_observation": {"label": "单源观察", "severity": "neutral"},
    "needs_governance": {"label": "待治理", "severity": "warning"},
    "suspected_duplicate": {"label": "疑似重复", "severity": "warning"},
    "summary_may_lag": {"label": "摘要可能滞后", "severity": "warning"},
    "no_traceable_source": {"label": "无可追溯来源", "severity": "warning"},
}

_PENDING_GOVERNANCE_STATUSES: tuple[str, ...] = ("pending", "claimed", "retry_waiting")
_SUMMARY_LAG_THRESHOLD_HOURS: float = 6.0


def _badge(kind: str) -> dict[str, str]:
    spec = _BADGE_DEFS[kind]
    return {"kind": kind, "label": spec["label"], "severity": spec["severity"]}


def build_world_intel_event_trust_snapshot(
    db_path: str,
    event_id: str,
    *,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    init_world_intelligence_tables(db_path)
    index = build_world_intel_event_trust_index(db_path, event_ids=[event_id], now=now)
    snapshot = index.get(str(event_id))
    if snapshot is None:
        # 事件不存在时返回一个最小占位，用于上层兜底
        return {
            "event_id": str(event_id),
            "trust_state": "needs_governance",
            "badges": [_badge("needs_governance")],
            "reasons": ["event_not_found"],
            "source_count": 0,
            "unresolved_duplicate_count": 0,
            "pending_governance_job_count": 0,
            "computed_at": format_dt(utc_now(now)),
        }
    return snapshot


def build_world_intel_event_trust_index(
    db_path: str,
    *,
    event_ids: list[str] | None = None,
    now: datetime | str | None = None,
) -> dict[str, dict[str, Any]]:
    init_world_intelligence_tables(db_path)
    now_dt = utc_now(now)
    now_text = format_dt(now_dt)

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        events = _load_events(conn, event_ids)
        if not events:
            return {}
        ids = [str(row["event_id"]) for row in events]
        governance_counts = _load_pending_governance_counts(conn, ids)
        latest_source_published = _load_latest_source_published(conn, ids)
        actual_source_counts = _load_actual_source_counts(conn, ids)
        # 只用 sources 表的真实行数，确保与 “摘要依据来源” section 同源。
        source_counts = {eid: int(actual_source_counts.get(eid, 0)) for eid in ids}
    duplicate_counts = count_open_duplicate_candidates_by_event(db_path, ids)

    snapshots: dict[str, dict[str, Any]] = {}
    for event in events:
        event_id_str = str(event["event_id"])
        snapshot = _build_snapshot(
            event=event,
            now_dt=now_dt,
            now_text=now_text,
            pending_governance_count=int(governance_counts.get(event_id_str, 0)),
            unresolved_duplicate_count=int(duplicate_counts.get(event_id_str, 0)),
            latest_source_published_at=latest_source_published.get(event_id_str),
            source_count=source_counts.get(event_id_str, 0),
        )
        snapshots[event_id_str] = snapshot
    return snapshots


def compute_world_intel_event_trust_snapshot_inline(
    *,
    event: dict[str, Any],
    pending_governance_count: int,
    unresolved_duplicate_count: int,
    latest_source_published_at: str | None,
    source_count: int,
    now: datetime | str | None = None,
) -> dict[str, Any]:
    """Compute snapshot from already-loaded inputs (no DB I/O).

    Useful when the caller is already in the middle of a batched DB load
    (e.g. bundle building) and wants to avoid re-querying sources / jobs.
    """
    now_dt = utc_now(now)
    return _build_snapshot(
        event=event,
        now_dt=now_dt,
        now_text=format_dt(now_dt),
        pending_governance_count=int(pending_governance_count or 0),
        unresolved_duplicate_count=int(unresolved_duplicate_count or 0),
        latest_source_published_at=latest_source_published_at,
        source_count=int(source_count or 0),
    )


def _build_snapshot(
    *,
    event: dict[str, Any],
    now_dt: datetime,
    now_text: str,
    pending_governance_count: int,
    unresolved_duplicate_count: int,
    latest_source_published_at: str | None,
    source_count: int,
) -> dict[str, Any]:
    badges: list[dict[str, str]] = []
    reasons: list[str] = []
    candidate_states: list[str] = []

    if source_count >= 2:
        badges.append(_badge("multi_source_confirmed"))
        reasons.append(f"source_count={source_count}")
        candidate_states.append("confirmed")
    else:
        badges.append(_badge("single_source_observation"))
        reasons.append(f"source_count={source_count}")
        candidate_states.append("single_source_observation")

    governance_state = str(event.get("governance_state") or "stable").strip()
    is_provisional = governance_state in {"provisional", "dead_letter"}
    if is_provisional or pending_governance_count > 0:
        badges.append(_badge("needs_governance"))
        if is_provisional:
            reasons.append(f"governance_state={governance_state}")
        if pending_governance_count > 0:
            reasons.append(f"pending_governance_jobs={pending_governance_count}")
        candidate_states.append("needs_governance")

    if unresolved_duplicate_count > 0:
        badges.append(_badge("suspected_duplicate"))
        reasons.append(f"open_duplicate_candidates={unresolved_duplicate_count}")
        candidate_states.append("suspected_duplicate")

    summary_lag, summary_lag_reason = _detect_summary_lag(
        event=event,
        now_dt=now_dt,
        latest_source_published_at=latest_source_published_at,
        source_count=source_count,
    )
    if summary_lag:
        badges.append(_badge("summary_may_lag"))
        reasons.append(summary_lag_reason)
        candidate_states.append("summary_may_lag")

    if source_count <= 0:
        badges.append(_badge("no_traceable_source"))
        reasons.append("no_traceable_source")

    trust_state = max(candidate_states, key=lambda s: _TRUST_STATE_PRIORITY.get(s, -1))

    return {
        "event_id": str(event["event_id"]),
        "trust_state": trust_state,
        "badges": badges,
        "reasons": reasons,
        "source_count": int(source_count),
        "unresolved_duplicate_count": int(unresolved_duplicate_count),
        "pending_governance_job_count": int(pending_governance_count),
        "governance_state": governance_state,
        "latest_source_published_at": latest_source_published_at,
        "last_material_update_at": event.get("last_material_update_at") or "",
        "computed_at": now_text,
    }


def _detect_summary_lag(
    *,
    event: dict[str, Any],
    now_dt: datetime,
    latest_source_published_at: str | None,
    source_count: int,
) -> tuple[bool, str]:
    if source_count <= 0:
        return True, "no_traceable_source"

    last_material = str(event.get("last_material_update_at") or "").strip()
    if not last_material:
        return False, ""
    try:
        last_material_dt = parse_dt(last_material)
    except Exception:
        return False, ""

    latest_source_text = str(latest_source_published_at or "").strip()
    if not latest_source_text:
        return False, ""
    try:
        latest_source_dt = parse_dt(latest_source_text)
    except Exception:
        return False, ""

    if latest_source_dt - last_material_dt > timedelta(hours=_SUMMARY_LAG_THRESHOLD_HOURS):
        delta_hours = (latest_source_dt - last_material_dt).total_seconds() / 3600.0
        return True, f"summary_lag_hours={delta_hours:.1f}"
    return False, ""


def _load_events(
    conn: sqlite3.Connection,
    event_ids: list[str] | None,
) -> list[dict[str, Any]]:
    if event_ids is not None:
        normalized = [str(eid).strip() for eid in event_ids if str(eid).strip()]
        if not normalized:
            return []
        placeholders = ",".join("?" for _ in normalized)
        rows = conn.execute(
            f"""
            SELECT
                event_id, source_count,
                COALESCE(governance_state, 'stable') AS governance_state,
                COALESCE(last_material_update_at, '') AS last_material_update_at,
                COALESCE(merged_into_event_id, '') AS merged_into_event_id
            FROM world_intel_events
            WHERE event_id IN ({placeholders})
            """,
            tuple(normalized),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT
                event_id, source_count,
                COALESCE(governance_state, 'stable') AS governance_state,
                COALESCE(last_material_update_at, '') AS last_material_update_at,
                COALESCE(merged_into_event_id, '') AS merged_into_event_id
            FROM world_intel_events
            WHERE active_in_window = 1
            """
        ).fetchall()
    return [
        {
            "event_id": row[0],
            "source_count": int(row[1] or 0),
            "governance_state": row[2],
            "last_material_update_at": row[3],
            "merged_into_event_id": row[4],
        }
        for row in rows
    ]


def _load_pending_governance_counts(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, int]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    status_placeholders = ",".join("?" for _ in _PENDING_GOVERNANCE_STATUSES)
    rows = conn.execute(
        f"""
        SELECT event_id, COUNT(*)
        FROM world_intel_governance_jobs
        WHERE event_id IN ({placeholders})
          AND job_status IN ({status_placeholders})
        GROUP BY event_id
        """,
        tuple(event_ids) + tuple(_PENDING_GOVERNANCE_STATUSES),
    ).fetchall()
    counts = {str(eid): 0 for eid in event_ids}
    for row in rows:
        eid = str(row[0] or "")
        if eid in counts:
            counts[eid] = int(row[1] or 0)
    return counts


def _load_latest_source_published(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, str]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, MAX(COALESCE(NULLIF(published_at, ''), ''))
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        GROUP BY event_id
        """,
        tuple(event_ids),
    ).fetchall()
    return {str(row[0] or ""): str(row[1] or "") for row in rows if str(row[0] or "")}


def _load_actual_source_counts(
    conn: sqlite3.Connection,
    event_ids: list[str],
) -> dict[str, int]:
    if not event_ids:
        return {}
    placeholders = ",".join("?" for _ in event_ids)
    rows = conn.execute(
        f"""
        SELECT event_id, COUNT(*)
        FROM world_intel_event_sources
        WHERE event_id IN ({placeholders})
        GROUP BY event_id
        """,
        tuple(event_ids),
    ).fetchall()
    return {str(row[0] or ""): int(row[1] or 0) for row in rows if str(row[0] or "")}
