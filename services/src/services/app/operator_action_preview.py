"""TaskForge operator action preview surface."""

from __future__ import annotations

from datetime import datetime

from services.app.task_control_remediation import execute as review_task_control_remediation
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_scheduler import execute as build_today_plan


def execute(
    db_path: str,
    *,
    limit: int = 5,
    now: datetime | None = None,
) -> dict:
    """Collect preview-only operator actions from existing TaskForge surfaces."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    remediation = review_task_control_remediation(
        db_path,
        limit=limit,
        since_days=7,
        now=current,
    )
    project_feedback = review_project_feedback(
        db_path,
        since_days=7,
        limit=limit,
        apply_updates=False,
        now=current,
    )
    inbox_batch = run_inbox_batch(
        db_path,
        limit=limit,
        accept_threshold=85,
        apply_changes=False,
        now=current,
    )
    today_plan = build_today_plan(
        db_path,
        limit=limit,
        write_artifact=False,
        now=current,
    )
    candidate_actions = _collect_candidate_actions(
        remediation=remediation,
        project_feedback=project_feedback,
        inbox_batch=inbox_batch,
        today_plan=today_plan,
    )
    trimmed_actions = candidate_actions[:limit]
    summary = {
        "total_count": len(trimmed_actions),
        "high_count": len([item for item in trimmed_actions if item["severity"] == "high"]),
        "medium_count": len([item for item in trimmed_actions if item["severity"] == "medium"]),
        "read_only": True,
    }
    contract = {
        "read_only": True,
        "write_operations": [],
    }
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "contract": contract,
        "candidate_actions": trimmed_actions,
        "remediation": remediation,
        "project_feedback": project_feedback,
        "inbox_batch": inbox_batch,
        "today_plan": today_plan,
        "markdown": render_operator_action_preview(
            generated_at=current.isoformat(),
            candidate_actions=trimmed_actions,
            summary=summary,
        ),
    }


def render_operator_action_preview(
    *,
    generated_at: str,
    candidate_actions: list[dict],
    summary: dict,
) -> str:
    """Render one human-readable operator action preview."""
    lines = [
        "# Operator Action Preview",
        "",
        f"- 生成时间：{generated_at}",
        "- read_only_contract=enabled",
        f"- 候选动作 {summary['total_count']} | high {summary['high_count']} | medium {summary['medium_count']}",
        "",
        "## Candidate Actions",
        "",
    ]
    if candidate_actions:
        for item in candidate_actions:
            lines.append(
                f"- [{item['severity']}] {item['title']} | mode={item['mode']} | reasons={','.join(item['reason_codes'])}"
            )
    else:
        lines.append("- 当前没有可预览动作。")
    return "\n".join(lines).strip()


def _collect_candidate_actions(
    *,
    remediation: dict,
    project_feedback: dict,
    inbox_batch: dict,
    today_plan: dict,
) -> list[dict]:
    actions: list[dict] = []

    for hook in list(remediation.get("hooks", []) or []):
        actions.append(
            {
                "mode": "preview",
                "severity": str(hook.get("severity", "") or "medium"),
                "title": str(hook.get("title", "") or "预览 remediation"),
                "reason_codes": [str(hook.get("hook_id", "") or "remediation_hook")],
                "source_ref": str(hook.get("hook_id", "") or ""),
            }
        )

    for item in list(project_feedback.get("items", []) or []):
        writes = dict(item.get("write_recommendation", {}) or {})
        reason_codes = [key for key, enabled in writes.items() if enabled]
        if not reason_codes:
            continue
        project = dict(item.get("project", {}) or {})
        control = dict(item.get("control", {}) or {})
        actions.append(
            {
                "mode": "preview",
                "severity": "high" if control.get("health") in {"blocked", "at_risk"} else "medium",
                "title": f"预览项目反馈：{project.get('name', '')}",
                "reason_codes": reason_codes,
                "source_ref": str(project.get("id", "") or ""),
            }
        )

    for item in list(inbox_batch.get("decisions", []) or []):
        decision = dict(item.get("decision", {}) or {})
        inbox_item = dict(item.get("inbox_item", {}) or {})
        action = str(decision.get("action", "") or "hold")
        if action == "hold":
            continue
        actions.append(
            {
                "mode": "preview",
                "severity": "high" if action == "accept" else "medium",
                "title": f"预览 inbox {action}：{inbox_item.get('title', '')}",
                "reason_codes": [action, "inbox_policy"],
                "source_ref": str(inbox_item.get("id", "") or ""),
            }
        )

    overload = dict(today_plan.get("overload", {}) or {})
    queue_overflow = int(overload.get("queue_overflow", 0) or 0)
    if queue_overflow > 0:
        actions.append(
            {
                "mode": "preview",
                "severity": "high",
                "title": "预览队列压缩",
                "reason_codes": ["queue_overflow"],
                "source_ref": "today_plan",
            }
        )

    actions.sort(key=lambda item: (0 if item["severity"] == "high" else 1, item["title"]))
    return actions
