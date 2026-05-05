"""TaskForge operator resume pack surface."""

from __future__ import annotations

from datetime import datetime

from services.app.resume_recovery_review import execute as review_resume_recovery
from services.app.task_control_history import execute as review_task_control_history
from services.app.taskforge_operator_review import execute as review_taskforge_operator


def execute(
    db_path: str,
    *,
    limit: int = 5,
    now: datetime | None = None,
    resume_candidates: list[dict] | None = None,
) -> dict:
    """Build one read-only operator resume pack."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    operator_review = review_taskforge_operator(
        db_path,
        limit=limit,
        since_days=7,
        now=current,
    )
    control_history = review_task_control_history(
        db_path,
        scope="all",
        limit=max(limit * 2, 10),
    )
    resume_review = review_resume_recovery(
        db_path,
        candidates=list(resume_candidates or []),
        now=current,
    )
    handoff = {
        "risk_headline": _derive_risk_headline(operator_review=operator_review, resume_review=resume_review),
        "next_step": _derive_next_step(operator_review=operator_review, resume_review=resume_review),
    }
    summary = {
        "open_count": int(operator_review.get("summary", {}).get("open_count", 0) or 0),
        "overdue_count": int(operator_review.get("summary", {}).get("overdue_count", 0) or 0),
        "ready_resume_count": int(resume_review.get("summary", {}).get("ready_count", 0) or 0),
        "cooldown_resume_count": int(resume_review.get("summary", {}).get("cooldown_count", 0) or 0),
        "trend_score": int(control_history.get("summary", {}).get("trend_score", 0) or 0),
        "read_only": True,
    }
    summary["overall_status"] = _derive_resume_pack_overall_status(summary)
    contract = {
        "read_only": True,
        "write_operations": [],
    }
    markdown = render_operator_resume_pack(
        generated_at=current.isoformat(),
        summary=summary,
        handoff=handoff,
        operator_review=operator_review,
        resume_review=resume_review,
        control_history=control_history,
    )
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "contract": contract,
        "operator_review": operator_review,
        "resume_review": resume_review,
        "control_history": control_history,
        "handoff": handoff,
        "markdown": markdown,
    }


def render_operator_resume_pack(
    *,
    generated_at: str,
    summary: dict,
    handoff: dict,
    operator_review: dict,
    resume_review: dict,
    control_history: dict,
) -> str:
    """Render one human-readable operator resume pack."""
    lines = [
        "# Operator Resume Pack",
        "",
        f"- 生成时间：{generated_at}",
        "- read_only_contract=enabled",
        (
            f"- 打开任务 {summary.get('open_count', 0)}"
            f" | 逾期 {summary.get('overdue_count', 0)}"
            f" | ready resume {summary.get('ready_resume_count', 0)}"
            f" | cooldown {summary.get('cooldown_resume_count', 0)}"
        ),
        f"- 风险摘要：{handoff.get('risk_headline', '')}",
        f"- 下一步：{handoff.get('next_step', '')}",
        "",
        "## Handoff",
        "",
        f"- 风险摘要：{handoff.get('risk_headline', '')}",
        f"- 下一步：{handoff.get('next_step', '')}",
    ]
    ready_requests = list(resume_review.get("wake_requests", []) or [])
    if ready_requests:
        lines.extend(["", "## Ready Resume", ""])
        for item in ready_requests[:5]:
            lines.append(
                f"- {item['event_ref']} | source={item['event_source']} | profile={item['wake_profile']}"
            )
    overdue_tasks = list(operator_review.get("review", {}).get("overdue_tasks", []) or [])
    if overdue_tasks:
        lines.extend(["", "## Overdue Tasks", ""])
        for item in overdue_tasks[:5]:
            lines.append(
                f"- [{item['priority']}] {item['title']} | 截止 {item.get('due_date', '') or '未设置'}"
            )
    trend = dict(control_history.get("summary", {}) or {})
    lines.extend(
        [
            "",
            "## Control Trend",
            "",
            f"- trend={trend.get('trend_status', 'unknown')} | score={trend.get('trend_score', 0)}",
        ]
    )
    return "\n".join(lines).strip()


def _derive_risk_headline(*, operator_review: dict, resume_review: dict) -> str:
    ready_resume_count = int(resume_review.get("summary", {}).get("ready_count", 0) or 0)
    overdue_count = int(operator_review.get("summary", {}).get("overdue_count", 0) or 0)
    governance_score = int(operator_review.get("summary", {}).get("governance_score", 0) or 0)
    if ready_resume_count > 0:
        return f"有 {ready_resume_count} 个恢复候选已到可续跑状态。"
    if overdue_count > 0:
        return f"当前有 {overdue_count} 个逾期任务需要先收口。"
    if governance_score < 70:
        return f"治理分数降到 {governance_score}，需要先稳住执行面。"
    return "当前没有明显阻断项，可以按默认节奏继续推进。"


def _derive_next_step(*, operator_review: dict, resume_review: dict) -> str:
    ready_requests = list(resume_review.get("wake_requests", []) or [])
    if ready_requests:
        first = ready_requests[0]
        return f"优先恢复 {first['event_ref']}，避免中断继续堆积。"
    overdue_tasks = list(operator_review.get("review", {}).get("overdue_tasks", []) or [])
    if overdue_tasks:
        return f"先处理逾期任务：{overdue_tasks[0]['title']}。"
    queue = list(operator_review.get("dashboard", {}).get("today_plan", {}).get("execution_queue", []) or [])
    if queue:
        return f"回到今日队列的首项：{queue[0]['title']}。"
    return "先复查 inbox 和 governance，再决定下一步。"


def _derive_resume_pack_overall_status(summary: dict) -> str:
    if int(summary.get("overdue_count", 0) or 0) > 0:
        return "attention_required"
    if int(summary.get("ready_resume_count", 0) or 0) > 0:
        return "actionable"
    return "ok"
