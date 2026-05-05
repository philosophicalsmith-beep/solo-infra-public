"""TaskForge operator decision queue surface."""

from __future__ import annotations

from datetime import datetime

from services.app.operator_resume_pack import execute as build_operator_resume_pack
from services.app.task_control_remediation import execute as review_task_control_remediation
from services.app.task_schedule_suggestions import execute as build_schedule_suggestions


DECISION_PRIORITY = {
    "resume_now": 0,
    "preview_remediation": 1,
    "schedule_focus": 2,
}

URGENCY_PRIORITY = {
    "high": 0,
    "medium": 1,
    "low": 2,
}


def execute(
    db_path: str,
    *,
    limit: int = 5,
    now: datetime | None = None,
    resume_candidates: list[dict] | None = None,
    free_windows: list[dict] | None = None,
) -> dict:
    """Build one explainable operator decision queue."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    resume_pack = build_operator_resume_pack(
        db_path,
        limit=limit,
        now=current,
        resume_candidates=list(resume_candidates or []),
    )
    remediation = review_task_control_remediation(
        db_path,
        limit=limit,
        since_days=7,
        now=current,
    )
    schedule = build_schedule_suggestions(
        db_path,
        free_windows=list(free_windows or []),
        limit=limit,
        now=current,
    )
    queue = _build_decision_queue(
        resume_pack=resume_pack,
        remediation=remediation,
        schedule=schedule,
    )
    trimmed_queue = queue[:limit]
    summary = _summarize_decision_queue(queue=trimmed_queue)
    summary["read_only"] = True
    contract = {
        "read_only": True,
        "write_operations": [],
    }
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "contract": contract,
        "resume_pack": resume_pack,
        "remediation": remediation,
        "schedule": schedule,
        "decision_queue": trimmed_queue,
        "markdown": render_operator_decision_queue(
            generated_at=current.isoformat(),
            queue=trimmed_queue,
            summary=summary,
        ),
    }


def render_operator_decision_queue(
    *,
    generated_at: str,
    queue: list[dict],
    summary: dict,
) -> str:
    """Render one human-readable operator decision queue."""
    lines = [
        "# Operator Decision Queue",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 队列项 {summary['total_count']}"
            f" | 高优先级 {summary['high_priority_count']}"
            f" | resume {summary['resume_now_count']}"
        ),
        "",
        "## Decision Queue",
        "",
    ]
    if queue:
        for item in queue:
            lines.append(
                f"- [{item['urgency']}] {item['decision_type']} | {item['title']} | reasons={','.join(item['reason_codes'])}"
            )
    else:
        lines.append("- 当前没有待决策项。")
    return "\n".join(lines).strip()


def _build_decision_queue(
    *,
    resume_pack: dict,
    remediation: dict,
    schedule: dict,
) -> list[dict]:
    queue: list[dict] = []

    for item in list(resume_pack.get("resume_review", {}).get("items", []) or []):
        if item.get("decision") != "resume_now":
            continue
        queue.append(
            {
                "decision_type": "resume_now",
                "urgency": "high",
                "title": f"恢复 {item['run_id']}",
                "summary": f"resume_key={item.get('resume_key', '')}",
                "reason_codes": list(item.get("reason_codes", []) or ["eligible_resume"]),
                "source_ref": item["run_id"],
            }
        )

    for hook in list(remediation.get("hooks", []) or []):
        urgency = "high" if hook.get("severity") == "high" else "medium"
        queue.append(
            {
                "decision_type": "preview_remediation",
                "urgency": urgency,
                "title": str(hook.get("title", "") or "预览 remediation"),
                "summary": str(hook.get("command", "") or ""),
                "reason_codes": [str(hook.get("hook_id", "") or "remediation_hook")],
                "source_ref": str(hook.get("hook_id", "") or ""),
            }
        )

    for suggestion in list(schedule.get("suggestions", []) or []):
        urgency = "high" if suggestion.get("priority") in {"P0", "P1"} else "medium"
        queue.append(
            {
                "decision_type": "schedule_focus",
                "urgency": urgency,
                "title": str(suggestion.get("title", "") or "安排任务"),
                "summary": str(suggestion.get("window_label", "") or ""),
                "reason_codes": list(suggestion.get("reason_codes", []) or ["backlog_fit"]),
                "source_ref": str(suggestion.get("task_id", "") or ""),
            }
        )

    queue.sort(
        key=lambda item: (
            DECISION_PRIORITY.get(item["decision_type"], 99),
            URGENCY_PRIORITY.get(item["urgency"], 99),
            item["title"],
        )
    )
    return queue


def _summarize_decision_queue(*, queue: list[dict]) -> dict:
    return {
        "total_count": len(queue),
        "high_priority_count": len([item for item in queue if item["urgency"] == "high"]),
        "resume_now_count": len([item for item in queue if item["decision_type"] == "resume_now"]),
        "preview_count": len([item for item in queue if item["decision_type"] == "preview_remediation"]),
        "schedule_count": len([item for item in queue if item["decision_type"] == "schedule_focus"]),
    }
