"""TaskForge governance and audit helpers."""

from __future__ import annotations

from datetime import datetime

from services.app.task_publish import write_taskforge_artifact
from services.taskforge.store import build_governance_scorecard as _store_build_governance_scorecard
from services.taskforge.store import build_governance_snapshot as _store_build_governance_snapshot
from services.taskforge.store import record_task_run


def build_governance_scorecard(governance: dict) -> dict:
    """Re-export the canonical governance scorecard builder from TaskForge store."""
    return _store_build_governance_scorecard(governance)


def build_governance_snapshot(
    db_path: str,
    *,
    since_days: int = 7,
    project_limit: int = 5,
    reference_now: datetime | None = None,
) -> dict:
    """Build a governance snapshot without recording a new run."""
    return _store_build_governance_snapshot(
        db_path,
        since_days=since_days,
        project_limit=project_limit,
        reference_now=reference_now,
    )


def execute(
    db_path: str,
    *,
    since_days: int = 7,
    run_id: str | None = None,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """Build a governance snapshot and record one governance run."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    governance = build_governance_snapshot(
        db_path,
        since_days=since_days,
        project_limit=5,
        reference_now=current,
    )
    if run_id:
        record_task_run(
            db_path,
            run_id=run_id,
            run_type="governance_audit",
            trigger_source="cli",
            status="success",
            summary={
                "since_days": since_days,
                "total_tasks": governance["total_tasks"],
                "run_count": governance["run_count"],
            },
            item_ids=[item["project"]["id"] for item in governance["project_controls"]],
            item_type="project",
            now=current,
        )
        governance["run_count"] += 1
        governance["success_run_count"] += 1
    governance["message"] = render_governance_report(governance, since_days=since_days)
    if write_artifact:
        output_path = write_taskforge_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="governance",
            stem=f"last-{since_days}d",
            content=governance["message"] + "\n",
        )
        governance["output_path"] = str(output_path)
    return governance


def render_governance_report(governance: dict, *, since_days: int) -> str:
    """Render a human-readable governance snapshot."""
    lines = [
        f"TaskForge Governance · 最近 {since_days} 天",
        "",
        (
            f"- Scorecard: 总分 {governance['governance_score']}"
            f" | Inbox {governance['inbox_discipline_score']}"
            f" | Focus {governance['execution_focus_score']}"
            f" | Clarity {governance['project_clarity_score']}"
            f" | Hygiene {governance['completion_hygiene_score']}"
        ),
        f"- 总任务: {governance['total_tasks']}",
        f"- 晨报自动任务: {governance['briefing_tasks']}",
        f"- 去重任务: {governance['deduped_tasks']}",
        f"- 委派子任务: {governance['delegated_task_count']}",
        f"- 已完成任务: {governance['done_tasks']}",
        f"- 晨报任务完成率: {governance['briefing_completion_rate']}",
        f"- 陈旧未完成任务: {governance['stale_open_tasks']}",
        f"- 收件箱: 总计 {governance['inbox_total_count']} | 待分流 {governance['inbox_new_count']} | 已接收 {governance['inbox_accepted_count']}",
        f"- 任务记忆事件: {governance['task_event_count']}",
        f"- 治理运行: {governance['run_count']} | 成功: {governance['success_run_count']} | 失败: {governance['failed_run_count']}",
    ]
    scorecard = governance.get("scorecard", {})
    if scorecard:
        lines.extend(["", "Score Breakdown："])
        for item in scorecard.values():
            lines.append(f"- {item['label']}: {item['score']} | {item['summary']}")
    if governance["project_controls"]:
        lines.extend(["", "项目风险："])
        for item in governance["project_controls"]:
            project = item["project"]
            control = item["control"]
            lines.append(
                f"- [{project['priority']}] {project['name']} | 健康度: {control['health']} | 逾期: {control['overdue_count']} | 陈旧: {control['stale_open_count']}"
            )
    return "\n".join(lines).strip()
