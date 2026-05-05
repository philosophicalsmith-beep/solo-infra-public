"""Autopilot run history helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import list_task_runs, build_run_delta as _build_run_delta


AUTOPILOT_RUN_TYPES = {
    "daily": "daily_autopilot",
    "weekly": "weekly_autopilot",
}


def execute(
    db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
) -> dict:
    """Return autopilot run history and a lightweight summary."""
    runs = list_autopilot_runs(db_path, scope=scope, limit=limit)
    summary = summarize_autopilot_history(runs=runs)
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "scope": _normalize_scope(scope),
        "summary": summary,
        "runs": runs,
        "message": render_autopilot_history(scope=_normalize_scope(scope), summary=summary, runs=runs),
    }


def list_autopilot_runs(
    db_path: str,
    *,
    scope: str = "all",
    limit: int = 20,
) -> list[dict]:
    """List daily / weekly autopilot runs from the shared task run ledger."""
    normalized_scope = _normalize_scope(scope)
    run_types = _resolve_run_types(normalized_scope)
    items: list[dict] = []
    for run_type in run_types:
        items.extend(list_task_runs(db_path, run_type=run_type, limit=max(limit, 1)))
    items.sort(key=lambda item: (str(item.get("created_at", "") or ""), str(item.get("run_id", "") or "")), reverse=True)
    return items[: max(int(limit), 1)]


def summarize_autopilot_history(*, runs: list[dict]) -> dict:
    """Build one compact autopilot summary from recorded runs."""
    daily_runs = [item for item in runs if item.get("run_type") == AUTOPILOT_RUN_TYPES["daily"]]
    weekly_runs = [item for item in runs if item.get("run_type") == AUTOPILOT_RUN_TYPES["weekly"]]
    total_commitment_count = sum(int(item.get("summary", {}).get("commitment_count", 0) or 0) for item in runs)
    total_queue_count = sum(int(item.get("summary", {}).get("queue_count", 0) or 0) for item in daily_runs)
    total_governance_score = sum(int(item.get("summary", {}).get("governance_score", 0) or 0) for item in weekly_runs)
    return {
        "run_count": len(runs),
        "daily_run_count": len(daily_runs),
        "weekly_run_count": len(weekly_runs),
        "success_run_count": len([item for item in runs if item.get("status") == "success"]),
        "latest_daily_run_at": daily_runs[0]["created_at"] if daily_runs else "",
        "latest_weekly_run_at": weekly_runs[0]["created_at"] if weekly_runs else "",
        "latest_governance_score": int(weekly_runs[0].get("summary", {}).get("governance_score", 0) or 0) if weekly_runs else 0,
        "avg_commitment_count": 0 if not runs else round(total_commitment_count / len(runs), 2),
        "avg_queue_count": 0 if not daily_runs else round(total_queue_count / len(daily_runs), 2),
        "avg_weekly_governance_score": 0 if not weekly_runs else round(total_governance_score / len(weekly_runs), 2),
        "daily_delta": _build_run_delta(latest=daily_runs[0] if daily_runs else None, previous=daily_runs[1] if len(daily_runs) > 1 else None, fields=("queue_count", "blocked_count", "commitment_count")),
        "weekly_delta": _build_run_delta(latest=weekly_runs[0] if weekly_runs else None, previous=weekly_runs[1] if len(weekly_runs) > 1 else None, fields=("governance_score", "commitment_count", "rolled_over_count")),
    }


def render_autopilot_history(*, scope: str, summary: dict, runs: list[dict]) -> str:
    """Render one autopilot history snapshot."""
    lines = [
        f"# TaskForge Autopilot History · scope={scope}",
        "",
        (
            f"- 总运行 {summary['run_count']}"
            f" | Daily {summary['daily_run_count']}"
            f" | Weekly {summary['weekly_run_count']}"
            f" | 成功 {summary['success_run_count']}"
        ),
        (
            f"- 平均 commitments {summary['avg_commitment_count']}"
            f" | 平均 daily queue {summary['avg_queue_count']}"
            f" | 平均 weekly governance {summary['avg_weekly_governance_score']}"
        ),
    ]
    if summary.get("latest_daily_run_at") or summary.get("latest_weekly_run_at"):
        lines.append(
            f"- 最近 Daily {summary.get('latest_daily_run_at', '') or '无'} | 最近 Weekly {summary.get('latest_weekly_run_at', '') or '无'}"
        )
    if summary.get("daily_delta", {}).get("status") == "ok":
        lines.append(
            f"- Daily delta: queue {summary['daily_delta']['changes'].get('queue_count', 0)} | blocked {summary['daily_delta']['changes'].get('blocked_count', 0)} | commitments {summary['daily_delta']['changes'].get('commitment_count', 0)}"
        )
    if summary.get("weekly_delta", {}).get("status") == "ok":
        lines.append(
            f"- Weekly delta: governance {summary['weekly_delta']['changes'].get('governance_score', 0)} | commitments {summary['weekly_delta']['changes'].get('commitment_count', 0)} | rolled_over {summary['weekly_delta']['changes'].get('rolled_over_count', 0)}"
        )
    if runs:
        lines.extend(["", "## Recent Runs", ""])
        for item in runs[:10]:
            summary_payload = dict(item.get("summary", {}) or {})
            lines.append(
                f"- {item['created_at']} | {item['run_type']} | status={item['status']} | commitments={summary_payload.get('commitment_count', 0)} | queue={summary_payload.get('queue_count', 0)} | governance={summary_payload.get('governance_score', 0)}"
            )
    return "\n".join(lines).strip()


def _normalize_scope(scope: str) -> str:
    normalized = str(scope or "all").strip().lower()
    if normalized not in {"all", "daily", "weekly"}:
        raise ValueError(f"不支持的 autopilot scope: {scope}")
    return normalized


def _resolve_run_types(scope: str) -> list[str]:
    if scope == "daily":
        return [AUTOPILOT_RUN_TYPES["daily"]]
    if scope == "weekly":
        return [AUTOPILOT_RUN_TYPES["weekly"]]
    return [AUTOPILOT_RUN_TYPES["daily"], AUTOPILOT_RUN_TYPES["weekly"]]


