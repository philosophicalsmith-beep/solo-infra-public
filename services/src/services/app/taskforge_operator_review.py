"""TaskForge local operator closeout surface."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.task_dashboard import execute as build_task_dashboard
from services.app.task_review import execute as build_task_review


def execute(
    db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    now: datetime | None = None,
    output_path: str = "",
) -> dict:
    """Build one read-only TaskForge operator closeout bundle."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    dashboard = build_task_dashboard(
        db_path,
        limit=limit,
        since_days=since_days,
        now=current,
    )
    review = build_task_review(
        db_path,
        limit=limit,
        include_done=True,
        due_soon_days=min(max(int(since_days or 7), 1), 7),
        now=current,
    )
    governance = dict(dashboard.get("governance", {}) or {})
    recent_runs = build_recent_runs_summary(dashboard=dashboard)
    summary = {
        "open_count": int(review.get("summary", {}).get("open_count", 0) or 0),
        "overdue_count": int(review.get("summary", {}).get("overdue_count", 0) or 0),
        "inbox_new_count": int(review.get("inbox_summary", {}).get("new_count", 0) or 0),
        "governance_score": int(governance.get("governance_score", 0) or 0),
        "queue_count": len(dashboard.get("today_plan", {}).get("execution_queue", []) or []),
        "drift_alert_count": len(dashboard.get("drift_alerts", []) or []),
    }
    payload: dict[str, object] = {
        "generated_at": current.isoformat(),
        "summary": summary,
        "contract": {
            "read_only": True,
            "fact_db_access": "read_only",
            "write_operations": [],
        },
        "readiness": {
            "status": "ready",
            "checks": [
                "summary_present",
                "dashboard_present",
                "review_present",
                "governance_present",
                "recent_runs_present",
                "fact_db_read_only",
            ],
        },
        "dashboard": dashboard,
        "review": review,
        "governance": governance,
        "recent_runs": recent_runs,
    }
    markdown = render_taskforge_operator_review(payload=payload)
    payload["markdown"] = markdown
    payload["artifact"] = _write_optional_artifact(markdown, output_path)
    return payload


def build_recent_runs_summary(*, dashboard: dict) -> dict:
    """Expose the latest autopilot and control history in one compact shape."""
    autopilot = dict(dashboard.get("autopilot_history", {}).get("summary", {}) or {})
    control = dict(dashboard.get("control_history", {}).get("summary", {}) or {})
    return {
        "autopilot": {
            "run_count": int(autopilot.get("run_count", 0) or 0),
            "daily_run_count": int(autopilot.get("daily_run_count", 0) or 0),
            "weekly_run_count": int(autopilot.get("weekly_run_count", 0) or 0),
            "latest_daily_run_at": str(autopilot.get("latest_daily_run_at", "") or ""),
            "latest_weekly_run_at": str(autopilot.get("latest_weekly_run_at", "") or ""),
        },
        "control": {
            "run_count": int(control.get("run_count", 0) or 0),
            "dashboard_run_count": int(control.get("dashboard_run_count", 0) or 0),
            "project_feedback_apply_count": int(control.get("project_feedback_apply_count", 0) or 0),
            "inbox_batch_apply_count": int(control.get("inbox_batch_apply_count", 0) or 0),
            "trend_status": str(control.get("trend_status", "") or ""),
            "trend_score": int(control.get("trend_score", 0) or 0),
            "latest_dashboard_run_at": str(control.get("latest_dashboard_run_at", "") or ""),
        },
    }


def render_taskforge_operator_review(*, payload: dict) -> str:
    """Render one explainable operator closeout summary."""
    summary = dict(payload.get("summary", {}) or {})
    recent_runs = dict(payload.get("recent_runs", {}) or {})
    autopilot = dict(recent_runs.get("autopilot", {}) or {})
    control = dict(recent_runs.get("control", {}) or {})
    review = dict(payload.get("review", {}) or {})
    dashboard = dict(payload.get("dashboard", {}) or {})

    lines = [
        "# TaskForge Operator Closeout",
        "",
        f"- 生成时间：{payload.get('generated_at', '')}",
        (
            f"- 打开任务 {summary.get('open_count', 0)}"
            f" | 逾期 {summary.get('overdue_count', 0)}"
            f" | Inbox 待分流 {summary.get('inbox_new_count', 0)}"
        ),
        (
            f"- 治理分数 {summary.get('governance_score', 0)}"
            f" | 今日队列 {summary.get('queue_count', 0)}"
            f" | Drift Alerts {summary.get('drift_alert_count', 0)}"
        ),
        (
            f"- 最近 autopilot：共 {autopilot.get('run_count', 0)} 次"
            f" | Daily {autopilot.get('latest_daily_run_at', '') or '无'}"
            f" | Weekly {autopilot.get('latest_weekly_run_at', '') or '无'}"
        ),
        (
            f"- 最近 control：共 {control.get('run_count', 0)} 次"
            f" | dashboard {control.get('dashboard_run_count', 0)}"
            f" | trend {control.get('trend_status', '') or 'unknown'}"
            f" ({control.get('trend_score', 0)})"
        ),
    ]
    overdue_tasks = list(review.get("overdue_tasks", []) or [])
    if overdue_tasks:
        lines.extend(["", "## Overdue", ""])
        for item in overdue_tasks[:5]:
            lines.append(f"- [{item['priority']}] {item['title']} | 截止 {item.get('due_date', '') or '未设置'}")
    drift_alerts = list(dashboard.get("drift_alerts", []) or [])
    if drift_alerts:
        lines.extend(["", "## Drift Alerts", ""])
        for item in drift_alerts[:5]:
            lines.append(f"- [{item['severity']}] {item['code']} | {item['message']}")
    actions = list(dashboard.get("control_actions", {}).get("actions", []) or [])
    if actions:
        lines.extend(["", "## Action Board", ""])
        for item in actions[:5]:
            lines.append(f"- [{item['priority']}] {item['title']} | {item['command']}")
    return "\n".join(lines).strip()


def _write_optional_artifact(markdown: str, output_path: str) -> dict | None:
    normalized_output_path = str(output_path or "").strip()
    if not normalized_output_path:
        return None
    path = Path(normalized_output_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    return {"output_path": str(path)}
