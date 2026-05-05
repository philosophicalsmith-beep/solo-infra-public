"""Daily execution scheduler for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.app.task_commitments import record_today_plan_commitments, summarize_today_commitments
from services.app.task_publish import write_taskforge_artifact
from services.taskforge.store import build_today_plan_snapshot as _store_build_today_plan_snapshot


def execute(
    db_path: str,
    *,
    limit: int = 5,
    human_notes_path: str = "",
    write_artifact: bool = False,
    focus_budget: dict | None = None,
    record_commitments: bool = False,
    source_run_id: str = "",
    now: datetime | None = None,
) -> dict:
    """Build a deterministic today plan."""
    current_time = (now or datetime.now().astimezone()).replace(microsecond=0)
    snapshot = _store_build_today_plan_snapshot(
        db_path,
        limit=limit,
        focus_budget=focus_budget,
        now=current_time,
    )
    message = render_today_plan(
        generated_at=snapshot["generated_at"],
        inbox_triage=snapshot["inbox_triage"],
        continue_now=snapshot["continue_now"],
        finish_today=snapshot["finish_today"],
        start_today=snapshot["start_today"],
        stretch=snapshot["stretch"],
        blocked_tasks=snapshot["blocked_tasks"],
        project_watch=snapshot["project_watch"],
        execution_queue=snapshot["execution_queue"],
        focus_budget=snapshot["focus_budget"],
        overload=snapshot["overload"],
        commitment_summary=snapshot["commitment_summary"],
    )
    result = {
        **snapshot,
        "message": message,
    }
    if record_commitments:
        result["commitment_record"] = record_today_plan_commitments(
            db_path,
            execution_queue=snapshot["execution_queue"],
            source_run_id=source_run_id,
            note="task_scheduler",
            now=current_time,
        )
        result["commitment_summary"] = summarize_today_commitments(db_path, now=current_time)
    if write_artifact:
        stem = current_time.strftime("%Y%m%d")
        output_path = write_taskforge_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            artifact_type="plans",
            stem=stem,
            content=message + "\n",
        )
        result["output_path"] = str(output_path)
    return result


def render_today_plan(
    *,
    generated_at: str,
    inbox_triage: list[dict],
    continue_now: list[dict],
    finish_today: list[dict],
    start_today: list[dict],
    stretch: list[dict],
    blocked_tasks: list[dict],
    project_watch: list[dict],
    execution_queue: list[dict],
    focus_budget: dict,
    overload: dict,
    commitment_summary: dict,
) -> str:
    """Render a human-readable today plan."""
    lines = [
        "# TaskForge Today Plan",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 预算：承诺 {focus_budget['max_commitments']} 项"
            f" | 并行进行中 {focus_budget['max_in_progress']} 项"
            f" | 新开工 {focus_budget['max_new_starts']} 项"
        ),
        (
            f"- Commitment Ledger：总计 {commitment_summary.get('total_count', 0)}"
            f" | 已完成 {commitment_summary.get('completed_count', 0)}"
            f" | 滚入下期 {commitment_summary.get('rolled_over_count', 0)}"
        ),
    ]
    if any(int(value or 0) > 0 for value in overload.values()):
        lines.append(
            f"- 超载：进行中溢出 {overload['in_progress_overflow']} | 新开工溢出 {overload['new_start_overflow']} | 队列溢出 {overload['queue_overflow']} | 阻塞 {overload['blocked_count']}"
        )
    if execution_queue:
        lines.extend(["", "## Execution Queue", ""])
        for item in execution_queue:
            line = f"- #{item['slot']} [{item['priority']}] {item['title']} | lane: {item['lane']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    if inbox_triage:
        lines.extend(["", "## Inbox Triage", ""])
        for item in inbox_triage:
            lines.append(f"- [{item['priority']}] {item['title']}")
    if continue_now:
        lines.extend(["", "## Continue Now", ""])
        for item in continue_now:
            lines.append(f"- [{item['priority']}] {item['title']}")
    if finish_today:
        lines.extend(["", "## Finish Today", ""])
        for item in finish_today:
            line = f"- [{item['priority']}] {item['title']}"
            if item.get("due_date"):
                line += f" | 截止: {item['due_date']}"
            lines.append(line)
    if start_today:
        lines.extend(["", "## Start Today", ""])
        for item in start_today:
            lines.append(f"- [{item['priority']}] {item['title']}")
    if stretch:
        lines.extend(["", "## Stretch", ""])
        for item in stretch:
            lines.append(f"- [{item['priority']}] {item['title']}")
    if blocked_tasks:
        lines.extend(["", "## Blocked", ""])
        for item in blocked_tasks:
            blocker_summary = item.get("blocker_summary", {})
            reason = blocker_summary.get("blocked_reason") or ", ".join(blocker_summary.get("dependency_titles", [])[:2]) or "存在阻塞"
            lines.append(f"- [{item['priority']}] {item['title']} | {reason}")
    if project_watch:
        lines.extend(["", "## Project Watch", ""])
        for item in project_watch:
            lines.append(
                f"- [{item['project']['priority']}] {item['project']['name']} | 健康度: {item['control']['health']}"
            )
    return "\n".join(lines).strip()
