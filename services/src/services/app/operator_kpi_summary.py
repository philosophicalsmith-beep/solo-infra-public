"""Unified operator KPI cockpit."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sqlite3

from services.app.taskforge_operator_review import execute as build_taskforge_operator_review
from services.app.wealthpulse_review import execute as build_wealthpulse_review
from services.heart.gate_contract import default_cadence_config
from services.heart.heartbeat import check_heartbeat


STATUS_ORDER = {"healthy": 0, "watch": 1, "alert": 2}


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    limit: int = 5,
    account: str = "",
    max_gap_hours: int = 28,
    now: datetime | None = None,
) -> dict:
    """Aggregate health, cost, backlog, and retry pressure into one cockpit payload."""
    current = _normalize_now(now)
    normalized_since_days = max(int(since_days or 7), 1)
    normalized_limit = max(int(limit or 5), 1)
    normalized_account = str(account or "").strip()
    normalized_max_gap_hours = max(int(max_gap_hours or 28), 1)

    health = check_heartbeat(
        db_path,
        cadence_config=default_cadence_config(max_gap_hours=normalized_max_gap_hours),
        now=current,
    )
    taskforge = build_taskforge_operator_review(
        db_path,
        limit=normalized_limit,
        since_days=normalized_since_days,
        now=current,
    )
    wealthpulse = build_wealthpulse_review(
        db_path,
        since_days=normalized_since_days,
        account=normalized_account,
        write_artifact=False,
        now=current,
    )
    cost_summary = _summarize_trace_cost_window(
        db_path,
        since_days=normalized_since_days,
        current=current,
    )
    backlog = _build_backlog_panel(db_path=db_path, taskforge=taskforge, current=current)
    quality = _build_quality_panel(taskforge=taskforge, wealthpulse=wealthpulse, cost_summary=cost_summary)
    cost = _build_cost_panel(cost_summary)
    retry_pressure = _build_retry_pressure_panel(health=health, cost_summary=cost_summary)
    summary = _build_summary(
        health=health,
        quality=quality,
        cost=cost,
        backlog=backlog,
        retry_pressure=retry_pressure,
    )
    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "scope": {
            "since_days": normalized_since_days,
            "limit": normalized_limit,
            "account": normalized_account,
            "max_gap_hours": normalized_max_gap_hours,
        },
        "summary": summary,
        "health": health,
        "quality": quality,
        "cost": cost,
        "backlog": backlog,
        "retry_pressure": retry_pressure,
        "wealthpulse": wealthpulse,
        "operator_cues": _build_operator_cues(
            health=health,
            quality=quality,
            cost=cost,
            backlog=backlog,
            retry_pressure=retry_pressure,
        ),
    }


def _build_backlog_panel(*, db_path: str, taskforge: dict, current: datetime) -> dict:
    summary = dict(taskforge.get("summary", {}) or {})
    review = dict(taskforge.get("review", {}) or {})
    open_count = int(summary.get("open_count", 0) or 0)
    overdue_count = max(
        int(summary.get("overdue_count", 0) or 0),
        len(list(review.get("overdue_tasks", []) or [])),
        _count_overdue_tasks(db_path, current=current),
    )
    inbox_new_count = int(summary.get("inbox_new_count", 0) or 0)
    queue_count = int(summary.get("queue_count", 0) or 0)
    drift_alert_count = int(summary.get("drift_alert_count", 0) or 0)
    status = "healthy"
    if overdue_count > 0 or inbox_new_count >= 3 or drift_alert_count >= 2 or (open_count > 0 and inbox_new_count > 0):
        status = "alert"
    elif open_count > 0 or queue_count > 0 or inbox_new_count > 0:
        status = "watch"
    return {
        "status": status,
        "summary": {
            "open_count": open_count,
            "overdue_count": overdue_count,
            "inbox_new_count": inbox_new_count,
            "queue_count": queue_count,
            "drift_alert_count": drift_alert_count,
            "governance_score": int(summary.get("governance_score", 0) or 0),
        },
        "recent_runs": dict(taskforge.get("recent_runs", {}) or {}),
    }


def _build_quality_panel(*, taskforge: dict, wealthpulse: dict, cost_summary: dict) -> dict:
    taskforge_summary = dict(taskforge.get("summary", {}) or {})
    wealth_summary = dict(wealthpulse.get("summary", {}) or {})
    governance_score = int(taskforge_summary.get("governance_score", 0) or 0)
    drift_alert_count = int(taskforge_summary.get("drift_alert_count", 0) or 0)
    open_decision_count = int(wealth_summary.get("open_decision_count", 0) or 0)
    run_count = int(cost_summary.get("run_count", 0) or 0)
    success_run_count = int(cost_summary.get("success_run_count", 0) or 0)
    success_rate = round(success_run_count / run_count, 4) if run_count else 0.0

    status = "healthy"
    if governance_score < 70 or drift_alert_count >= 2 or (run_count >= 2 and success_rate < 0.5):
        status = "alert"
    elif governance_score < 85 or drift_alert_count > 0 or open_decision_count > 0:
        status = "watch"
    return {
        "status": status,
        "summary": {
            "governance_score": governance_score,
            "drift_alert_count": drift_alert_count,
            "wealth_open_decision_count": open_decision_count,
            "wealth_activity_count": int(wealth_summary.get("transaction_count", 0) or 0)
            + int(wealth_summary.get("decision_count", 0) or 0),
            "recent_success_rate": success_rate,
        },
    }


def _build_cost_panel(cost_summary: dict) -> dict:
    total_token_io = int(cost_summary.get("total_token_io", 0) or 0)
    avg_duration_ms = int(cost_summary.get("avg_duration_ms", 0) or 0)
    status = "healthy"
    if total_token_io >= 5000 or avg_duration_ms >= 120000:
        status = "alert"
    elif total_token_io >= 1000 or avg_duration_ms >= 60000:
        status = "watch"
    return {
        "status": status,
        "summary": cost_summary,
    }


def _build_retry_pressure_panel(*, health: dict, cost_summary: dict) -> dict:
    recent_failure_count = int(health.get("recent_failure_count", 0) or 0)
    incomplete_run_count = int(cost_summary.get("incomplete_run_count", 0) or 0)
    failure_run_count = int(cost_summary.get("failure_run_count", 0) or 0)
    alert_codes = list(health.get("alerts", []) or [])
    status = "healthy"
    if recent_failure_count >= 2 or incomplete_run_count >= 2 or "trace_recent_failures" in alert_codes:
        status = "alert"
    elif recent_failure_count >= 1 or failure_run_count >= 1 or incomplete_run_count >= 1:
        status = "watch"
    return {
        "status": status,
        "summary": {
            "recent_failure_count": recent_failure_count,
            "failure_run_count": failure_run_count,
            "incomplete_run_count": incomplete_run_count,
            "latest_incomplete_run_id": str(cost_summary.get("latest_incomplete_run_id", "") or ""),
            "latest_failure_run_id": str(cost_summary.get("latest_failure_run_id", "") or ""),
            "level": status,
        },
    }


def _build_summary(*, health: dict, quality: dict, cost: dict, backlog: dict, retry_pressure: dict) -> dict:
    health_status = _normalize_status(health.get("status"))
    quality_status = _normalize_status(quality.get("status"))
    cost_status = _normalize_status(cost.get("status"))
    backlog_status = _normalize_status(backlog.get("status"))
    retry_status = _normalize_status(retry_pressure.get("status"))
    overall_status = max(
        (health_status, quality_status, cost_status, backlog_status, retry_status),
        key=lambda item: STATUS_ORDER[item],
    )
    return {
        "overall_status": overall_status,
        "health_status": health_status,
        "quality_status": quality_status,
        "cost_status": cost_status,
        "backlog_status": backlog_status,
        "retry_pressure_status": retry_status,
    }


def _build_operator_cues(*, health: dict, quality: dict, cost: dict, backlog: dict, retry_pressure: dict) -> list[dict]:
    cues: list[dict] = []
    if _normalize_status(backlog.get("status")) != "healthy":
        backlog_summary = dict(backlog.get("summary", {}) or {})
        cues.append(
            {
                "area": "backlog",
                "status": backlog.get("status"),
                "reason": (
                    f"overdue={backlog_summary.get('overdue_count', 0)}"
                    f", inbox_new={backlog_summary.get('inbox_new_count', 0)}"
                ),
            }
        )
    if _normalize_status(retry_pressure.get("status")) != "healthy":
        retry_summary = dict(retry_pressure.get("summary", {}) or {})
        cues.append(
            {
                "area": "retry_pressure",
                "status": retry_pressure.get("status"),
                "reason": (
                    f"failures={retry_summary.get('failure_run_count', 0)}"
                    f", incomplete={retry_summary.get('incomplete_run_count', 0)}"
                ),
            }
        )
    if _normalize_status(health.get("status")) != "healthy":
        cues.append(
            {
                "area": "health",
                "status": health.get("status"),
                "reason": ",".join(list(health.get("alerts", []) or [])[:3]) or "heartbeat_alert",
            }
        )
    if _normalize_status(quality.get("status")) != "healthy":
        quality_summary = dict(quality.get("summary", {}) or {})
        cues.append(
            {
                "area": "quality",
                "status": quality.get("status"),
                "reason": (
                    f"governance={quality_summary.get('governance_score', 0)}"
                    f", drift_alerts={quality_summary.get('drift_alert_count', 0)}"
                ),
            }
        )
    if _normalize_status(cost.get("status")) != "healthy":
        cost_summary = dict(cost.get("summary", {}) or {})
        cues.append(
            {
                "area": "cost",
                "status": cost.get("status"),
                "reason": (
                    f"token_io={cost_summary.get('total_token_io', 0)}"
                    f", avg_duration_ms={cost_summary.get('avg_duration_ms', 0)}"
                ),
            }
        )
    return cues


def _summarize_trace_cost_window(db_path: str, *, since_days: int, current: datetime) -> dict:
    db_file = Path(db_path).expanduser()
    if not db_file.exists():
        return _empty_cost_summary()

    cutoff = current - timedelta(days=since_days)
    try:
        with sqlite3.connect(db_file) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT run_id, triggered_at, skill, token_input, token_output, duration_ms, status, error
                FROM traces
                ORDER BY triggered_at DESC
                """
            ).fetchall()
    except sqlite3.OperationalError:
        return _empty_cost_summary()

    items: list[dict[str, int | str]] = []
    for row in rows:
        triggered_at = str(row["triggered_at"] or "")
        if not triggered_at:
            continue
        parsed = datetime.fromisoformat(triggered_at)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        if parsed < cutoff:
            continue
        items.append(
            {
                "run_id": str(row["run_id"] or ""),
                "skill": str(row["skill"] or ""),
                "token_input": int(row["token_input"] or 0),
                "token_output": int(row["token_output"] or 0),
                "duration_ms": int(row["duration_ms"] or 0),
                "status": str(row["status"] or "completed"),
                "error": str(row["error"] or ""),
                "triggered_at": triggered_at,
            }
        )

    if not items:
        return _empty_cost_summary()

    run_count = len(items)
    success_run_count = len([item for item in items if not item["error"] and item["status"] != "incomplete"])
    failure_items = [item for item in items if item["error"]]
    incomplete_items = [item for item in items if item["status"] == "incomplete"]
    total_token_input = sum(int(item["token_input"]) for item in items)
    total_token_output = sum(int(item["token_output"]) for item in items)
    return {
        "run_count": run_count,
        "success_run_count": success_run_count,
        "failure_run_count": len(failure_items),
        "incomplete_run_count": len(incomplete_items),
        "total_token_input": total_token_input,
        "total_token_output": total_token_output,
        "total_token_io": total_token_input + total_token_output,
        "avg_duration_ms": int(sum(int(item["duration_ms"]) for item in items) / run_count),
        "latest_triggered_at": items[0]["triggered_at"],
        "latest_failure_run_id": failure_items[0]["run_id"] if failure_items else "",
        "latest_incomplete_run_id": incomplete_items[0]["run_id"] if incomplete_items else "",
    }


def _empty_cost_summary() -> dict:
    return {
        "run_count": 0,
        "success_run_count": 0,
        "failure_run_count": 0,
        "incomplete_run_count": 0,
        "total_token_input": 0,
        "total_token_output": 0,
        "total_token_io": 0,
        "avg_duration_ms": 0,
        "latest_triggered_at": "",
        "latest_failure_run_id": "",
        "latest_incomplete_run_id": "",
    }


def _count_overdue_tasks(db_path: str, *, current: datetime) -> int:
    db_file = Path(db_path).expanduser()
    if not db_file.exists():
        return 0
    try:
        with sqlite3.connect(db_file) as conn:
            row = conn.execute(
                """
                SELECT COUNT(*)
                FROM tasks
                WHERE COALESCE(due_date, '') != ''
                  AND due_date <= ?
                  AND status NOT IN ('done', 'cancelled')
                """,
                (current.date().isoformat(),),
            ).fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0] or 0) if row else 0


def _normalize_now(now: datetime | None) -> datetime:
    current = now or datetime.now().astimezone()
    if current.tzinfo is not None:
        current = current.astimezone().replace(tzinfo=None)
    return current.replace(microsecond=0)


def _normalize_status(value: object) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in STATUS_ORDER:
        return normalized
    if normalized in {"ok", "stable"}:
        return "healthy"
    return "alert"
