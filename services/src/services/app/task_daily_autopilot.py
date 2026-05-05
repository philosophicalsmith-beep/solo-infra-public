"""Daily autopilot bundle for TaskForge.

This module **orchestrates** deterministic reads + writes for the daily loop.
Side effects (artifact writing, run recording) stay here — the pure
read-model modules (`task_review`, `task_dashboard`, etc.) must not mutate.
"""

from __future__ import annotations

from datetime import datetime

from services.app.task_inbox import execute as review_inbox
from services.app.task_publish import write_taskforge_artifact
from services.app.task_reminders import apply_priority_escalation, execute as build_task_reminders
from services.app.task_review import execute as review_tasks
from services.app.task_scheduler import execute as build_today_plan
from services.taskforge.store import build_completion_feedback, record_task_run


def execute(
    db_path: str,
    *,
    limit: int = 5,
    due_soon_days: int = 3,
    stale_days: int = 5,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """Run the daily TaskForge operating loop as one bundle."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    run_id = f"{current.strftime('%Y%m%d-%H%M%S')}-daily-autopilot"
    inbox = review_inbox(db_path, limit=limit)
    reminders = build_task_reminders(
        db_path,
        due_soon_days=due_soon_days,
        stale_days=stale_days,
        limit=limit,
        human_notes_path=human_notes_path,
        write_artifact=write_artifact,
        now=current,
    )
    today_plan = build_today_plan(
        db_path,
        limit=limit,
        human_notes_path=human_notes_path,
        write_artifact=write_artifact,
        record_commitments=True,
        source_run_id=run_id,
        now=current,
    )
    review = review_tasks(
        db_path,
        limit=limit,
        include_done=True,
        due_soon_days=due_soon_days,
    )
    # 自动优先级升级 + 停滞任务建议
    escalation = apply_priority_escalation(db_path, now=current)
    # 完成反馈统计
    completion_feedback = build_completion_feedback(db_path, now=current)
    message = render_daily_autopilot(
        generated_at=current.isoformat(),
        inbox=inbox,
        reminders=reminders,
        today_plan=today_plan,
        review=review,
        escalation=escalation,
        completion_feedback=completion_feedback,
    )
    result = {
        "run_id": run_id,
        "generated_at": current.isoformat(),
        "inbox": inbox,
        "reminders": reminders,
        "today_plan": today_plan,
        "review": review,
        "escalation": escalation,
        "completion_feedback": completion_feedback,
        "message": message,
    }
    if write_artifact:
        output_path = write_taskforge_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="autopilot-daily",
            stem=current.strftime("%Y%m%d"),
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    result["run_record"] = record_task_run(
        db_path,
        run_id=run_id,
        run_type="daily_autopilot",
        trigger_source="cli",
        status="success",
        summary={
            "inbox_new_count": inbox["summary"]["new_count"],
            "reminder_count": len(reminders["reminders"]),
            "escalation_count": len(reminders["escalations"]),
            "queue_count": len(today_plan["execution_queue"]),
            "blocked_count": len(today_plan.get("blocked_tasks", [])),
            "commitment_count": today_plan["commitment_summary"].get("total_count", 0),
            "review_open_count": review["summary"]["open_count"],
            "output_path": result.get("output_path", ""),
        },
        item_ids=[item["id"] for item in today_plan.get("execution_queue", [])],
        item_type="task",
        now=current,
    )
    return result


def render_daily_autopilot(
    *,
    generated_at: str,
    inbox: dict,
    reminders: dict,
    today_plan: dict,
    review: dict,
    escalation: dict | None = None,
    completion_feedback: dict | None = None,
) -> str:
    """Render one daily autopilot bundle."""
    lines = [
        "# TaskForge Daily Autopilot",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- Inbox 待分流 {inbox['summary']['new_count']}"
            f" | Reminder {len(reminders['reminders'])}"
            f" | Escalation {len(reminders['escalations'])}"
        ),
        (
            f"- Today Plan 队列 {len(today_plan['execution_queue'])}"
            f" | Blocked {len(today_plan.get('blocked_tasks', []))}"
            f" | Daily Commitment {today_plan['commitment_summary'].get('total_count', 0)}"
        ),
        (
            f"- Review 打开 {review['summary']['open_count']}"
            f" | 逾期 {review['summary']['overdue_count']}"
            f" | 高优先级 {review['summary']['high_priority_open_count']}"
        ),
    ]
    if inbox.get("items"):
        lines.extend(["", "## Inbox", ""])
        for item in inbox["items"][:3]:
            lines.append(f"- [{item['priority']}] {item['title']} | 建议: {item.get('policy_action', '')}")
    if reminders.get("escalations"):
        lines.extend(["", "## Escalations", ""])
        for item in reminders["escalations"][:3]:
            lines.append(f"- [{item['severity']}] {item['title']} | {item['reason']}")
    if today_plan.get("execution_queue"):
        lines.extend(["", "## Execution Queue", ""])
        for item in today_plan["execution_queue"][:5]:
            lines.append(f"- #{item['slot']} [{item['priority']}] {item['title']} | lane: {item['lane']} | score: {item['queue_score']}")
    # 工时预算
    workload = today_plan.get("workload")
    if workload:
        budget_label = "超预算" if workload["over_budget"] else "可控"
        lines.extend(["", "## 工时预算", ""])
        lines.append(f"- 今日预估 {workload['total_estimated_minutes']} 分钟 / 预算 {workload['budget_minutes']} 分钟 | {budget_label}")
    # 自动升级
    if escalation and escalation.get("auto_escalated"):
        lines.extend(["", "## 自动升级", ""])
        for item in escalation["auto_escalated"][:5]:
            lines.append(f"- {item['title']} | {item['old_priority']}→{item['new_priority']} | {item['reason']}")
    # 停滞建议
    if escalation and escalation.get("stale_recommendations"):
        lines.extend(["", "## 停滞建议", ""])
        for item in escalation["stale_recommendations"][:3]:
            lines.append(f"- {item['title']} | 停滞 {item['days_stale']} 天 | {item['recommendation']}")
    # 完成反馈
    if completion_feedback:
        lines.extend(["", "## 完成反馈", ""])
        lines.append(f"- 本周完成 {completion_feedback['this_week_completed']} 个 | 上周 {completion_feedback['last_week_completed']} 个 | {completion_feedback['trend']}")
        lines.append(f"- 连续完成 {completion_feedback['streak_days']} 天 | 本周投入 {completion_feedback['this_week_minutes']} 分钟")
    return "\n".join(lines).strip()


def notify_completion_feedback(
    *,
    feedback: dict,
    bot_token: str,
    chat_id: str,
) -> None:
    """完成反馈推送到 Telegram。"""
    if not feedback or not feedback.get("this_week_completed"):
        return
    message = (
        f"TaskForge 完成反馈\n"
        f"本周完成 {feedback['this_week_completed']} 个任务 ({feedback['trend']})\n"
        f"连续完成 {feedback['streak_days']} 天\n"
        f"本周投入 {feedback['this_week_minutes']} 分钟"
    )
    from services.telegram.sender import send_message
    send_message(bot_token, chat_id, message)
