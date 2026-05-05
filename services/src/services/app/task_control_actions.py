"""Control action board helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.app.task_autopilot_history import execute as review_autopilot_history
from services.app.task_control_history import execute as review_task_control_history
from services.app.task_governance import build_governance_snapshot
from services.app.task_inbox_batch import execute as run_inbox_batch
from services.app.task_project_feedback import execute as review_project_feedback
from services.app.task_scheduler import execute as build_today_plan


# ---------------------------------------------------------------------------
# Execute
# ---------------------------------------------------------------------------


def execute(
    db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    now: datetime | None = None,
) -> dict:
    """Build one prioritized TaskForge action board."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    autopilot_history = review_autopilot_history(db_path, scope="all", limit=max(limit * 2, 10))
    control_history = review_task_control_history(db_path, scope="all", limit=max(limit * 2, 10))
    governance = build_governance_snapshot(db_path, since_days=since_days, project_limit=max(limit, 5))
    today_plan = build_today_plan(db_path, limit=limit, write_artifact=False, now=current)
    project_feedback = review_project_feedback(db_path, since_days=since_days, limit=limit, apply_updates=False, now=current)
    inbox_batch_preview = run_inbox_batch(db_path, limit=limit, accept_threshold=85, apply_changes=False, now=current)
    actions = build_control_actions(
        autopilot_history=autopilot_history,
        control_history=control_history,
        governance=governance,
        today_plan=today_plan,
        project_feedback=project_feedback,
        inbox_batch_preview=inbox_batch_preview,
        reference_now=current,
    )
    message = render_control_actions(actions=actions)
    return {
        "generated_at": current.isoformat(),
        "autopilot_history": autopilot_history,
        "control_history": control_history,
        "governance": governance,
        "today_plan": today_plan,
        "project_feedback": project_feedback,
        "inbox_batch_preview": inbox_batch_preview,
        "actions": actions,
        "summary": summarize_control_actions(actions=actions),
        "message": message,
    }


def build_control_actions(
    *,
    autopilot_history: dict,
    control_history: dict,
    governance: dict,
    today_plan: dict,
    project_feedback: dict,
    inbox_batch_preview: dict,
    reference_now: datetime,
) -> list[dict]:
    """Derive one prioritized set of next actions from control signals."""
    actions: list[dict] = []
    if int(governance.get("governance_score", 0) or 0) < 70:
        actions.append(
            _build_action(
                action_id="governance-recovery",
                priority="P0",
                title="先恢复 governance score",
                rationale=f"当前 governance score={governance.get('governance_score', 0)}，已经低于控制线。",
                command="uv run solo-agent --task-project-feedback --task-project-feedback-apply",
                source="governance",
            )
        )
    if int(today_plan.get("overload", {}).get("queue_overflow", 0) or 0) > 0:
        actions.append(
            _build_action(
                action_id="queue-compression",
                priority="P0",
                title="先压缩 Today Plan 队列",
                rationale="execution queue 已超载，继续加任务会恶化控制面。",
                command="uv run solo-agent --task-plan-today --task-plan-commit",
                source="today_plan",
            )
        )
    candidate_accept_count = int(inbox_batch_preview.get("summary", {}).get("candidate_accept_count", 0) or 0)
    candidate_reject_count = int(inbox_batch_preview.get("summary", {}).get("candidate_reject_count", 0) or 0)
    if candidate_accept_count > 0 or candidate_reject_count > 0:
        actions.append(
            _build_action(
                action_id="apply-inbox-batch",
                priority="P1",
                title="执行一轮 Inbox batch triage",
                rationale=(
                    f"当前可自动 accept {candidate_accept_count} 条"
                    f"，reject {candidate_reject_count} 条。"
                ),
                command="uv run solo-agent --task-inbox-batch --task-inbox-batch-apply",
                source="inbox_batch",
            )
        )
    if int(project_feedback.get("updated_count", 0) or 0) == 0 and project_feedback.get("items"):
        candidates = len([item for item in project_feedback["items"] if any(item["write_recommendation"].values())])
        if candidates > 0:
            actions.append(
                _build_action(
                    action_id="apply-project-feedback",
                    priority="P1",
                    title="把 project feedback 回写到项目操作系统",
                    rationale=f"当前还有 {candidates} 个项目存在可回写的 next action / weekly goal / blocked reason。",
                    command="uv run solo-agent --task-project-feedback --task-project-feedback-apply",
                    source="project_feedback",
                )
            )
    if _should_run_daily_autopilot(autopilot_history=autopilot_history, reference_now=reference_now):
        actions.append(
            _build_action(
                action_id="run-daily-autopilot",
                priority="P1",
                title="补跑 daily autopilot",
                rationale="daily autopilot 已经陈旧，控制面缺少最新日级 bundle。",
                command="uv run solo-agent --task-daily-autopilot",
                source="autopilot",
            )
        )
    dashboard_delta = control_history.get("summary", {}).get("dashboard_delta", {})
    if dashboard_delta.get("status") == "ok" and int(dashboard_delta.get("changes", {}).get("alert_count", 0) or 0) > 0:
        actions.append(
            _build_action(
                action_id="review-dashboard-delta",
                priority="P2",
                title="复查最近 dashboard delta",
                rationale="最近一次 dashboard alert 数量上升，说明控制面正在恶化。",
                command="uv run solo-agent --task-control-history --task-control-scope dashboard",
                source="control_history",
            )
        )
    return sorted(actions, key=lambda item: (_priority_rank(item["priority"]), item["action_id"]))


def summarize_control_actions(*, actions: list[dict]) -> dict:
    """Summarize action board priorities."""
    return {
        "total_count": len(actions),
        "p0_count": len([item for item in actions if item["priority"] == "P0"]),
        "p1_count": len([item for item in actions if item["priority"] == "P1"]),
        "p2_count": len([item for item in actions if item["priority"] == "P2"]),
    }


def render_control_actions(*, actions: list[dict]) -> str:
    """Render one control action board."""
    lines = [
        "# TaskForge Control Actions",
        "",
        f"- 动作数 {len(actions)}",
    ]
    if actions:
        lines.extend(["", "## Actions", ""])
        for item in actions:
            lines.append(f"- [{item['priority']}] {item['title']} | {item['rationale']} | cmd: {item['command']}")
    else:
        lines.extend(["", "## Actions", "", "- 当前没有需要立刻执行的控制面动作。"])
    return "\n".join(lines).strip()


def _build_action(*, action_id: str, priority: str, title: str, rationale: str, command: str, source: str) -> dict:
    return {
        "action_id": action_id,
        "priority": priority,
        "title": title,
        "rationale": rationale,
        "command": command,
        "source": source,
    }


def _priority_rank(priority: str) -> int:
    return {"P0": 0, "P1": 1, "P2": 2, "P3": 3}.get(str(priority or "P3"), 9)


def _should_run_daily_autopilot(*, autopilot_history: dict, reference_now: datetime) -> bool:
    latest_daily = str(autopilot_history.get("summary", {}).get("latest_daily_run_at", "") or "")
    if not latest_daily:
        return True
    return (reference_now - datetime.fromisoformat(latest_daily)).days >= 1
