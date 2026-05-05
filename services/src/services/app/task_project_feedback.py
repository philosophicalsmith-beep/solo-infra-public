"""Project control feedback helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.app.task_governance import build_governance_snapshot
from services.taskforge.store import record_task_run, update_project


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    limit: int = 5,
    apply_updates: bool = False,
    now: datetime | None = None,
) -> dict:
    """Build project feedback suggestions and optionally write them back."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    run_id = f"{current.strftime('%Y%m%d-%H%M%S')}-project-feedback-{'apply' if apply_updates else 'preview'}"
    governance = build_governance_snapshot(db_path, since_days=since_days, project_limit=max(limit, 5))
    items: list[dict] = []
    for entry in governance.get("project_controls", [])[: max(int(limit), 1)]:
        project = dict(entry.get("project", {}) or {})
        control = dict(entry.get("control", {}) or {})
        if control.get("health") not in {"blocked", "at_risk", "stalled", "idle"} and control.get("has_next_action"):
            continue
        candidate_next_action = _derive_candidate_next_action(control=control)
        candidate_weekly_goal = _derive_candidate_weekly_goal(project=project, control=control)
        should_write_next_action = not str(project.get("next_action", "") or "").strip() and bool(candidate_next_action)
        should_write_weekly_goal = not str(project.get("weekly_goal", "") or "").strip() and bool(candidate_weekly_goal)
        should_write_blocked_reason = (
            control.get("health") == "blocked"
            and not str(project.get("blocked_reason", "") or "").strip()
            and bool(control.get("blocked_reason"))
        )
        updated_project = None
        if apply_updates and (should_write_next_action or should_write_weekly_goal or should_write_blocked_reason):
            updated_project = update_project(
                db_path,
                project["id"],
                next_action=candidate_next_action if should_write_next_action else None,
                weekly_goal=candidate_weekly_goal if should_write_weekly_goal else None,
                blocked_reason=str(control.get("blocked_reason", "") or "") if should_write_blocked_reason else None,
            )
        items.append(
            {
                "project": project,
                "control": control,
                "candidate_next_action": candidate_next_action,
                "candidate_weekly_goal": candidate_weekly_goal,
                "write_recommendation": {
                    "next_action": should_write_next_action,
                    "weekly_goal": should_write_weekly_goal,
                    "blocked_reason": should_write_blocked_reason,
                },
                "applied": updated_project is not None,
                "updated_project": updated_project,
            }
        )
    result = {
        "generated_at": current.isoformat(),
        "run_id": run_id,
        "since_days": max(int(since_days), 1),
        "apply_updates": bool(apply_updates),
        "governance_score": governance["governance_score"],
        "items": items,
        "updated_count": len([item for item in items if item["applied"]]),
        "message": render_project_feedback(
            since_days=max(int(since_days), 1),
            apply_updates=bool(apply_updates),
            governance_score=governance["governance_score"],
            items=items,
        ),
    }
    if apply_updates:
        result["run_record"] = record_task_run(
            db_path,
            run_id=run_id,
            run_type="project_feedback_apply",
            trigger_source="cli",
            status="success",
            summary={
                "since_days": max(int(since_days), 1),
                "project_count": len(items),
                "updated_count": result["updated_count"],
                "governance_score": governance["governance_score"],
            },
            item_ids=[item["project"]["id"] for item in items],
            item_type="project",
            now=current,
        )
    return result


def render_project_feedback(*, since_days: int, apply_updates: bool, governance_score: int, items: list[dict]) -> str:
    """Render one project feedback snapshot."""
    lines = [
        f"# TaskForge Project Feedback · 最近 {since_days} 天",
        "",
        f"- Governance 分数：{governance_score}",
        f"- 模式：{'apply' if apply_updates else 'preview'}",
        f"- 候选项目：{len(items)}",
    ]
    if items:
        lines.extend(["", "## Feedback", ""])
        for item in items:
            project = item["updated_project"] or item["project"]
            control = item["control"]
            writes = item["write_recommendation"]
            lines.append(
                f"- [{project['priority']}] {project['name']} | health={control['health']} | applied={item['applied']} | write next_action={writes['next_action']} weekly_goal={writes['weekly_goal']} blocked_reason={writes['blocked_reason']}"
            )
            if item.get("candidate_next_action"):
                lines.append(f"next_action 候选: {item['candidate_next_action']}")
    return "\n".join(lines).strip()


def _derive_candidate_next_action(*, control: dict) -> str:
    health = str(control.get("health", "") or "")
    compiled = str(control.get("next_action", "") or "").strip()
    if compiled:
        return compiled
    if health == "blocked":
        return "先清理 blocker 和依赖，再恢复主线推进"
    if health == "at_risk":
        return "先处理逾期任务，并压缩今天的收口队列"
    if health == "stalled":
        return "先启动一条可执行 next action，避免项目继续停滞"
    if health == "idle":
        return "先补一条 starter task，重新建立推进节奏"
    return ""


def _derive_candidate_weekly_goal(*, project: dict, control: dict) -> str:
    if str(project.get("weekly_goal", "") or "").strip():
        return str(project.get("weekly_goal", "") or "").strip()
    if control.get("health") == "blocked":
        return "恢复项目可执行状态"
    if control.get("health") == "at_risk":
        return "收口逾期任务并恢复节奏"
    if control.get("health") in {"stalled", "idle"}:
        return "重新建立明确 next action"
    return ""
