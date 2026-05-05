"""Project bootstrap helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import create_task, get_project, update_project


def execute(
    db_path: str,
    *,
    project_id: str,
    goal: str = "",
    now: datetime | None = None,
) -> dict:
    """Bootstrap one project with milestone, next action, and starter tasks."""
    project = get_project(db_path, project_id)
    if project is None:
        raise KeyError(f"项目不存在: {project_id}")
    bootstrap = build_project_bootstrap(project=project, goal=goal)
    updated_project = update_project(
        db_path,
        project_id,
        milestone=project.get("milestone") or bootstrap["milestone"],
        weekly_goal=project.get("weekly_goal") or bootstrap["weekly_goal"],
        next_action=project.get("next_action") or bootstrap["next_action"],
        now=now,
    )
    tasks: list[dict] = []
    for index, item in enumerate(bootstrap["starter_tasks"], start=1):
        tasks.append(
            create_task(
                db_path,
                title=item["title"],
                description=item["description"],
                priority=item["priority"],
                project_id=project_id,
                due_date=item.get("due_date") or None,
                source_type="project_bootstrap",
                source_ref=project_id,
                dedupe_key=f"project-bootstrap:{project_id}:{index}",
                now=now,
            )
        )
    return {
        "project": updated_project,
        "bootstrap": bootstrap,
        "tasks": tasks,
        "message": render_project_bootstrap(updated_project, bootstrap=bootstrap, tasks=tasks),
    }


def build_project_bootstrap(*, project: dict, goal: str = "") -> dict:
    """Build one deterministic bootstrap plan for a project."""
    normalized_goal = str(goal or "").strip() or str(project.get("description", "") or "").strip() or project["name"]
    target_date = str(project.get("target_date", "") or "")
    return {
        "milestone": f"形成 {project['name']} 的第一个可运行闭环",
        "weekly_goal": f"把“{normalized_goal}”压缩成 3 个可执行推进项",
        "next_action": f"先明确 {project['name']} 的第一条交付路径",
        "starter_tasks": [
            {
                "title": f"定义 {project['name']} 的完成标准",
                "description": f"把目标“{normalized_goal}”压缩成验收标准、输入输出和边界。",
                "priority": project.get("priority", "P2") or "P2",
                "due_date": target_date,
            },
            {
                "title": f"搭建 {project['name']} 的第一条执行主链",
                "description": "先打通最小主链，避免一开始就铺太大。",
                "priority": project.get("priority", "P2") or "P2",
                "due_date": target_date,
            },
            {
                "title": f"验证并记录 {project['name']} 的运行方式",
                "description": "补测试、产物或 runbook，确保后续可以稳定推进。",
                "priority": "P2",
                "due_date": target_date,
            },
        ],
    }


def render_project_bootstrap(project: dict, *, bootstrap: dict, tasks: list[dict]) -> str:
    """Render one project bootstrap summary."""
    lines = [
        f"Project Bootstrap · {project['name']}",
        "",
        f"- 里程碑：{bootstrap['milestone']}",
        f"- 本周目标：{bootstrap['weekly_goal']}",
        f"- 下一步：{bootstrap['next_action']}",
        "",
        "## Starter Tasks",
        "",
    ]
    for item in tasks:
        line = f"- [{item['priority']}] {item['title']}"
        if item.get("due_date"):
            line += f" | 截止: {item['due_date']}"
        lines.append(line)
    return "\n".join(lines).strip()
