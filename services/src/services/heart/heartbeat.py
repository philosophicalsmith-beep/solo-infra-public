"""心跳扫描与静默失败检测：检测追踪记录流（Cadence）。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def check_heartbeat(
    db_path: str,
    cadence_config: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """检查系统的最近成功情况与近期失败态。

    使用统一的 Heart cadence contract:
    - cadence_config: 由 build_cadence_config 构建的结构化配置
    - 如果未提供，使用默认值: max_gap_hours=28, retry_interval_min=5, retry_interval_max=60
    """
    current_time = _normalize_now(now)
    
    # 所有 cadence 入口都先走统一解析器，再进入 heartbeat 判定。
    from services.heart.gate_contract import (
        build_error_summary,
        build_trigger_info,
        default_cadence_config,
        merge_error_summaries,
        resolve_cadence_config,
    )

    default_cadence = default_cadence_config()
    cadence_config, errors = resolve_cadence_config(
        cadence_config,
        max_gap_hours=default_cadence["max_gap_hours"],
    )
    error_summary = build_error_summary()
    if errors:
        error_summary = merge_error_summaries(
            error_summary,
            build_error_summary(
                severity="warning",
                stage="heartbeat",
                messages=[f"cadence config 验证警告: {error}" for error in errors[:2]],
            ),
        )

    max_gap_hours = cadence_config["max_gap_hours"]

    latest_success_run: dict | None = None
    recent_trace_runs: list[dict] = []
    gap_hours: float | None = None
    alerts: list[str] = []

    db_file = Path(db_path).expanduser()
    if not db_file.exists():
        alerts.append("trace_db_missing")
        return _build_result(
            current_time=current_time,
            max_gap_hours=max_gap_hours,
            alerts=alerts,
            latest_success_run=latest_success_run,
            recent_daily_runs=recent_trace_runs,
            gap_hours=gap_hours,
            recent_failure_count=0,
            recent_success_count=0,
            trigger_info=build_trigger_info(),
            error_summary=merge_error_summaries(
                error_summary,
                build_error_summary(
                    severity="error",
                    stage="heartbeat",
                    messages=["未找到 trace 数据库文件"],
                ),
            ),
        )

    try:
        with sqlite3.connect(db_file) as conn:
            conn.row_factory = sqlite3.Row
            latest_success_row = conn.execute(
                """
                SELECT run_id, triggered_at, skill, trigger_source, model, error
                FROM traces
                WHERE error IS NULL
                ORDER BY triggered_at DESC
                LIMIT 1
                """
            ).fetchone()
            recent_rows = conn.execute(
                """
                SELECT run_id, triggered_at, skill, trigger_source, model, error
                FROM traces
                ORDER BY triggered_at DESC
                LIMIT 3
                """
            ).fetchall()
    except sqlite3.OperationalError as exc:
        alerts.append("trace_db_invalid")
        return _build_result(
            current_time=current_time,
            max_gap_hours=max_gap_hours,
            alerts=alerts,
            latest_success_run=latest_success_run,
            recent_daily_runs=recent_trace_runs,
            gap_hours=gap_hours,
            recent_failure_count=0,
            recent_success_count=0,
            trigger_info=build_trigger_info(),
            error_summary=merge_error_summaries(
                error_summary,
                build_error_summary(
                    severity="error",
                    stage="heartbeat",
                    messages=[f"traces 表不可用: {exc}"],
                ),
            ),
        )

    if latest_success_row is not None:
        latest_success_run = _row_to_dict(latest_success_row)
        latest_success_time = _parse_trace_time(latest_success_run["triggered_at"])
        gap_hours = round((current_time - latest_success_time).total_seconds() / 3600, 2)

    recent_trace_runs = [_row_to_dict(row) for row in recent_rows]
    recent_failure_count = sum(1 for row in recent_trace_runs if row.get("error"))
    recent_success_count = sum(1 for row in recent_trace_runs if not row.get("error"))

    if len(recent_trace_runs) == 3 and recent_failure_count == 3:
        alerts.append("trace_recent_failures")

    result = _build_result(
        current_time=current_time,
        max_gap_hours=max_gap_hours,
        alerts=alerts,
        latest_success_run=latest_success_run,
        recent_daily_runs=recent_trace_runs,
        gap_hours=gap_hours,
        recent_failure_count=recent_failure_count,
        recent_success_count=recent_success_count,
        trigger_info=build_trigger_info(),
        error_summary=error_summary,
    )
    return result


def _build_result(
    *,
    current_time: datetime,
    max_gap_hours: int,
    alerts: list[str],
    latest_success_run: dict | None,
    recent_daily_runs: list[dict],
    gap_hours: float | None,
    recent_failure_count: int,
    recent_success_count: int,
    trigger_info: dict,
    error_summary: dict,
) -> dict:
    from services.heart.gate_contract import build_health_session_report

    return build_health_session_report(
        checked_at=current_time.isoformat(),
        status="alert" if alerts else "healthy",
        alerts=alerts,
        max_gap_hours=max_gap_hours,
        gap_hours=gap_hours,
        latest_success_run=latest_success_run,
        recent_daily_runs=recent_daily_runs,
        recent_failure_count=recent_failure_count,
        recent_success_count=recent_success_count,
        trigger_info=trigger_info,
        notified=False,
        error_summary=error_summary,
    )


def _row_to_dict(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in row.keys()}


def _parse_trace_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


__all__ = ["check_heartbeat"]
