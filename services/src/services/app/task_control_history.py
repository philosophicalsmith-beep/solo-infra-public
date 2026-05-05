"""Control-plane run history helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import list_task_runs, build_run_delta as _build_run_delta


CONTROL_HISTORY_SCOPES = {
    "autopilot": ("daily_autopilot", "weekly_autopilot"),
    "dashboard": ("task_dashboard",),
    "project-feedback": ("project_feedback_preview", "project_feedback_apply"),
    "inbox-batch": ("inbox_batch_preview", "inbox_batch_apply"),
}


def execute(
    db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
) -> dict:
    """Return TaskForge control-plane run history."""
    normalized_scope = _normalize_scope(scope)
    runs = list_control_runs(db_path, scope=normalized_scope, limit=limit)
    summary = summarize_control_history(runs=runs)
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "scope": normalized_scope,
        "summary": summary,
        "runs": runs,
    }


def list_control_runs(
    db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
) -> list[dict]:
    """List control-plane runs across selected categories."""
    run_types = _resolve_run_types(scope)
    items: list[dict] = []
    for run_type in run_types:
        items.extend(list_task_runs(db_path, run_type=run_type, limit=max(limit, 1)))
    items.sort(key=lambda item: (str(item.get("created_at", "") or ""), str(item.get("run_id", "") or "")), reverse=True)
    return items[: max(int(limit), 1)]


def summarize_control_history(*, runs: list[dict]) -> dict:
    """Build one compact control-plane summary."""
    dashboard_runs = [item for item in runs if item.get("run_type") == "task_dashboard"]
    project_feedback_apply_runs = [item for item in runs if item.get("run_type") == "project_feedback_apply"]
    inbox_batch_apply_runs = [item for item in runs if item.get("run_type") == "inbox_batch_apply"]
    autopilot_runs = [item for item in runs if item.get("run_type") in CONTROL_HISTORY_SCOPES["autopilot"]]
    dashboard_delta = _build_run_delta(
        latest=dashboard_runs[0] if dashboard_runs else None,
        previous=dashboard_runs[1] if len(dashboard_runs) > 1 else None,
        fields=("governance_score", "queue_count", "alert_count", "feedback_count"),
    )
    return {
        "run_count": len(runs),
        "dashboard_run_count": len(dashboard_runs),
        "project_feedback_apply_count": len(project_feedback_apply_runs),
        "inbox_batch_apply_count": len(inbox_batch_apply_runs),
        "autopilot_run_count": len(autopilot_runs),
        "latest_dashboard_run_at": dashboard_runs[0]["created_at"] if dashboard_runs else "",
        "latest_feedback_apply_at": project_feedback_apply_runs[0]["created_at"] if project_feedback_apply_runs else "",
        "latest_inbox_batch_apply_at": inbox_batch_apply_runs[0]["created_at"] if inbox_batch_apply_runs else "",
        "dashboard_delta": dashboard_delta,
        **_build_trend_summary(
            dashboard_delta=dashboard_delta,
            project_feedback_apply_count=len(project_feedback_apply_runs),
            inbox_batch_apply_count=len(inbox_batch_apply_runs),
        ),
    }


def render_control_history(*, scope: str, summary: dict, runs: list[dict]) -> str:
    """Render one control-plane history snapshot."""
    lines = [
        f"# TaskForge Control History · scope={scope}",
        "",
        (
            f"- 总运行 {summary['run_count']}"
            f" | dashboard {summary['dashboard_run_count']}"
            f" | feedback apply {summary['project_feedback_apply_count']}"
            f" | inbox batch apply {summary['inbox_batch_apply_count']}"
            f" | autopilot {summary['autopilot_run_count']}"
        ),
    ]
    if summary.get("latest_dashboard_run_at"):
        lines.append(
            f"- 最近 dashboard {summary['latest_dashboard_run_at']} | 最近 feedback apply {summary.get('latest_feedback_apply_at', '') or '无'} | 最近 inbox batch apply {summary.get('latest_inbox_batch_apply_at', '') or '无'}"
        )
    if summary.get("dashboard_delta", {}).get("status") == "ok":
        lines.append(
            f"- Dashboard delta: governance {summary['dashboard_delta']['changes'].get('governance_score', 0)} | queue {summary['dashboard_delta']['changes'].get('queue_count', 0)} | alerts {summary['dashboard_delta']['changes'].get('alert_count', 0)} | feedback {summary['dashboard_delta']['changes'].get('feedback_count', 0)}"
        )
    if summary.get("trend_status"):
        lines.append(
            f"- Trend: {summary['trend_status']} | score {summary['trend_score']} | governance {summary['trend_breakdown'].get('governance_component', 0)} | queue {summary['trend_breakdown'].get('queue_component', 0)} | alerts {summary['trend_breakdown'].get('alert_component', 0)}"
        )
    if runs:
        lines.extend(["", "## Recent Runs", ""])
        for item in runs[:10]:
            lines.append(f"- {item['created_at']} | {item['run_type']} | status={item['status']}")
    return "\n".join(lines).strip()


def _normalize_scope(scope: str) -> str:
    normalized = str(scope or "all").strip().lower()
    if normalized not in {"all", *CONTROL_HISTORY_SCOPES.keys()}:
        raise ValueError(f"不支持的 control history scope: {scope}")
    return normalized


def _resolve_run_types(scope: str) -> tuple[str, ...]:
    if scope == "all":
        return tuple(run_type for values in CONTROL_HISTORY_SCOPES.values() for run_type in values)
    return CONTROL_HISTORY_SCOPES[scope]




def _build_trend_summary(*, dashboard_delta: dict, project_feedback_apply_count: int, inbox_batch_apply_count: int) -> dict:
    if dashboard_delta.get("status") != "ok":
        return {
            "trend_score": 50,
            "trend_status": "insufficient_history",
            "trend_breakdown": {},
        }
    changes = dict(dashboard_delta.get("changes", {}) or {})
    governance_component = _clamp(int(changes.get("governance_score", 0) or 0) * 2, -20, 20)
    queue_component = _clamp(-int(changes.get("queue_count", 0) or 0) * 5, -15, 15)
    alert_component = _clamp(-int(changes.get("alert_count", 0) or 0) * 10, -20, 20)
    feedback_component = _clamp(-int(changes.get("feedback_count", 0) or 0) * 5, -10, 10)
    execution_bonus = (5 if int(project_feedback_apply_count or 0) > 0 else 0) + (5 if int(inbox_batch_apply_count or 0) > 0 else 0)
    score = _clamp(50 + governance_component + queue_component + alert_component + feedback_component + execution_bonus, 0, 100)
    status = "steady"
    if score >= 60:
        status = "improving"
    elif score <= 40:
        status = "deteriorating"
    return {
        "trend_score": score,
        "trend_status": status,
        "trend_breakdown": {
            "governance_component": governance_component,
            "queue_component": queue_component,
            "alert_component": alert_component,
            "feedback_component": feedback_component,
            "execution_bonus": execution_bonus,
        },
    }


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(int(value), maximum))
