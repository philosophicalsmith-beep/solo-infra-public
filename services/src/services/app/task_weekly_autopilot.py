"""Weekly autopilot bundle for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.app.task_commitments import record_weekly_commitments, summarize_weekly_commitments
from services.app.task_governance import execute as run_task_governance
from services.app.task_publish import write_taskforge_artifact
from services.app.task_weekly_review import execute as generate_weekly_review
from services.taskforge.store import record_task_run
from services.taskforge.store import list_tasks


def execute(
    db_path: str,
    *,
    limit: int = 5,
    since_days: int = 7,
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """Run the weekly TaskForge operating loop as one bundle."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    run_id = f"{current.strftime('%Y%m%d-%H%M%S')}-weekly-autopilot"
    open_focus_tasks = list_tasks(db_path, include_done=False, limit=limit)
    weekly_commitment_record = record_weekly_commitments(
        db_path,
        task_ids=[item["id"] for item in open_focus_tasks],
        source_run_id=run_id,
        now=current,
    )
    weekly_review = generate_weekly_review(
        db_path,
        human_notes_path=human_notes_path,
        since_days=since_days,
        now=current,
    )
    governance = run_task_governance(
        db_path,
        since_days=since_days,
        run_id=f"{run_id}-governance",
        human_notes_path=human_notes_path,
        write_artifact=write_artifact,
    )
    weekly_commitments = summarize_weekly_commitments(db_path, now=current)
    message = render_weekly_autopilot(
        generated_at=current.isoformat(),
        weekly_review=weekly_review,
        governance=governance,
        weekly_commitments=weekly_commitments,
        open_focus_tasks=open_focus_tasks,
    )
    result = {
        "run_id": run_id,
        "generated_at": current.isoformat(),
        "weekly_review": weekly_review,
        "governance": governance,
        "weekly_commitment_record": weekly_commitment_record,
        "weekly_commitments": weekly_commitments,
        "open_focus_tasks": open_focus_tasks,
        "message": message,
    }
    if write_artifact:
        output_path = write_taskforge_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="autopilot-weekly",
            stem=weekly_review["period_label"],
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    result["run_record"] = record_task_run(
        db_path,
        run_id=run_id,
        run_type="weekly_autopilot",
        trigger_source="cli",
        status="success",
        summary={
            "period_label": weekly_review["period_label"],
            "commitment_count": weekly_commitments["total_count"],
            "completed_count": weekly_commitments["completed_count"],
            "rolled_over_count": weekly_commitments["rolled_over_count"],
            "governance_score": governance["governance_score"],
            "focus_count": len(open_focus_tasks),
            "output_path": result.get("output_path", ""),
        },
        item_ids=[item["id"] for item in open_focus_tasks],
        item_type="task",
        now=current,
    )
    return result


def render_weekly_autopilot(
    *,
    generated_at: str,
    weekly_review: dict,
    governance: dict,
    weekly_commitments: dict,
    open_focus_tasks: list[dict],
) -> str:
    """Render one weekly autopilot bundle."""
    lines = [
        "# TaskForge Weekly Autopilot",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- Weekly Review 周期 {weekly_review['period_label']}"
            f" | 承诺 {weekly_commitments['total_count']}"
            f" | 已完成 {weekly_commitments['completed_count']}"
            f" | 滚入下周 {weekly_commitments['rolled_over_count']}"
        ),
        (
            f"- Governance 总分 {governance['governance_score']}"
            f" | Inbox {governance['inbox_discipline_score']}"
            f" | Focus {governance['execution_focus_score']}"
        ),
    ]
    if open_focus_tasks:
        lines.extend(["", "## Next Focus", ""])
        for item in open_focus_tasks[:5]:
            line = f"- [{item['priority']}] {item['title']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    return "\n".join(lines).strip()
