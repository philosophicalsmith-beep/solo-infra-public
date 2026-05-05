"""Auto-remediation preview helpers for TaskForge control signals."""

from __future__ import annotations

from datetime import datetime

from services.app.task_autopilot_history import execute as review_autopilot_history
from services.app.task_control_actions import execute as review_task_control_actions
from services.app.task_control_history import execute as review_task_control_history
from services.app.task_governance import build_governance_snapshot
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_scheduler import execute as build_today_plan


def execute(
    db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Build preview-only remediation hooks for high-confidence control issues."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    autopilot_history = review_autopilot_history(db_path, scope="all", limit=max(limit * 2, 10))
    control_history = review_task_control_history(db_path, scope="all", limit=max(limit * 2, 10))
    governance = build_governance_snapshot(db_path, since_days=since_days, project_limit=max(limit, 5))
    today_plan = build_today_plan(db_path, limit=limit, write_artifact=False, now=current)
    project_feedback = review_project_feedback(db_path, since_days=since_days, limit=limit, apply_updates=False, now=current)
    inbox_batch_preview = run_inbox_batch(db_path, limit=limit, accept_threshold=85, apply_changes=False, now=current)
    control_actions = review_task_control_actions(db_path, limit=limit, since_days=since_days, now=current)
    hooks = build_remediation_hooks(
        autopilot_history=autopilot_history,
        control_history=control_history,
        governance=governance,
        today_plan=today_plan,
        project_feedback=project_feedback,
        inbox_batch_preview=inbox_batch_preview,
        control_actions=control_actions,
    )
    return {
        "generated_at": current.isoformat(),
        "hooks": hooks,
        "summary": summarize_remediation_hooks(hooks=hooks),
        "message": render_remediation_hooks(hooks=hooks),
    }


def build_remediation_hooks(
    *,
    autopilot_history: dict,
    control_history: dict,
    governance: dict,
    today_plan: dict,
    project_feedback: dict,
    inbox_batch_preview: dict,
    control_actions: dict,
) -> list[dict]:
    """Build preview hooks from current control signals."""
    hooks: list[dict] = []
    if int(governance.get("governance_score", 0) or 0) < 70:
        hooks.append(
            _build_hook(
                hook_id="preview-project-feedback",
                severity="high",
                title="预览 project feedback remediation",
                command="uv run solo-agent --task-project-feedback",
                preview={
                    "project_count": len(project_feedback.get("items", [])),
                    "candidate_write_count": len([item for item in project_feedback.get("items", []) if any(item["write_recommendation"].values())]),
                },
            )
        )
    if int(today_plan.get("overload", {}).get("queue_overflow", 0) or 0) > 0:
        hooks.append(
            _build_hook(
                hook_id="preview-queue-compression",
                severity="high",
                title="预览 queue compression remediation",
                command="uv run solo-agent --task-plan-today",
                preview={
                    "queue_count": len(today_plan.get("execution_queue", [])),
                    "queue_overflow": int(today_plan.get("overload", {}).get("queue_overflow", 0) or 0),
                    "blocked_count": len(today_plan.get("blocked_tasks", [])),
                },
            )
        )
    if int(inbox_batch_preview.get("summary", {}).get("candidate_accept_count", 0) or 0) > 0 or int(inbox_batch_preview.get("summary", {}).get("candidate_reject_count", 0) or 0) > 0:
        hooks.append(
            _build_hook(
                hook_id="preview-inbox-batch",
                severity="medium",
                title="预览 inbox batch remediation",
                command="uv run solo-agent --task-inbox-batch",
                preview=inbox_batch_preview["summary"],
            )
        )
    if not str(autopilot_history.get("summary", {}).get("latest_daily_run_at", "") or ""):
        hooks.append(
            _build_hook(
                hook_id="review-daily-autopilot-gap",
                severity="medium",
                title="复查 daily autopilot 缺口",
                command="uv run solo-agent --task-autopilot-history --task-autopilot-scope daily",
                preview={"latest_daily_run_at": ""},
            )
        )
    if control_history.get("summary", {}).get("trend_status") == "deteriorating":
        hooks.append(
            _build_hook(
                hook_id="review-control-trend",
                severity="high",
                title="复查 control history 恶化趋势",
                command="uv run solo-agent --task-control-history",
                preview={
                    "trend_score": control_history["summary"].get("trend_score", 0),
                    "action_count": control_actions["summary"].get("total_count", 0),
                },
            )
        )
    return hooks


def summarize_remediation_hooks(*, hooks: list[dict]) -> dict:
    return {
        "total_count": len(hooks),
        "high_count": len([item for item in hooks if item["severity"] == "high"]),
        "medium_count": len([item for item in hooks if item["severity"] == "medium"]),
    }


def render_remediation_hooks(*, hooks: list[dict]) -> str:
    lines = [
        "# TaskForge Control Remediation",
        "",
        f"- hook 数 {len(hooks)}",
    ]
    if hooks:
        lines.extend(["", "## Hooks", ""])
        for item in hooks:
            lines.append(f"- [{item['severity']}] {item['title']} | cmd: {item['command']}")
    else:
        lines.extend(["", "## Hooks", "", "- 当前没有需要自动预览的 remediation hook。"])
    return "\n".join(lines).strip()


def _build_hook(*, hook_id: str, severity: str, title: str, command: str, preview: dict) -> dict:
    return {
        "hook_id": hook_id,
        "severity": severity,
        "title": title,
        "command": command,
        "preview": preview,
    }
