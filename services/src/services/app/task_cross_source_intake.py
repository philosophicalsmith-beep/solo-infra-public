"""Cross-source intake helpers for TaskForge inbox."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.task_inbox import build_inbox_payload
from services.app.task_governance import execute as run_task_governance
from services.app.task_review import execute as review_tasks
from services.taskforge.store import create_inbox_item, list_projects, list_tasks


def ingest_from_task_review(
    db_path: str,
    *,
    limit: int = 5,
) -> list[dict]:
    """Project task review conclusions back into inbox items."""
    review = review_tasks(db_path, limit=limit, include_done=False)
    projects = list_projects(db_path, limit=20, include_archived=False)
    items: list[dict] = []
    for task in review.get("overdue_tasks", [])[:limit]:
        payload = build_cross_source_payload(
            projects=projects,
            item={
                "title": f"清理逾期任务：{task['title']}",
                "description": "来自 task review 的逾期清理建议",
                "priority": "P1",
                "source_type": "task_review",
                "source_ref": task["id"],
                "dedupe_key": f"task-review:overdue:{task['id']}",
                "project_hint": "",
                "recommended_project_id": task.get("project_id", ""),
                "urgency_score": 95,
                "risk_tags": ["overdue", "review"],
            },
            default_priority="P1",
        )
        items.append(
            create_inbox_item(
                db_path,
                **payload,
            )
        )
    return items


def ingest_from_governance(
    db_path: str,
    *,
    limit: int = 5,
) -> list[dict]:
    """Project governance risks back into inbox items."""
    governance = run_task_governance(db_path, since_days=7)
    projects = list_projects(db_path, limit=20, include_archived=False)
    items: list[dict] = []
    for project_control in governance.get("project_controls", [])[:limit]:
        control = project_control["control"]
        if control.get("health") not in {"blocked", "at_risk", "stalled"}:
            continue
        project = project_control["project"]
        payload = build_cross_source_payload(
            projects=projects,
            item={
                "title": f"治理项目风险：{project['name']}",
                "description": f"健康度 {control['health']}，建议动作：{control.get('next_action', '')}",
                "priority": project.get("priority", "P2") or "P2",
                "source_type": "task_governance",
                "source_ref": project["id"],
                "dedupe_key": f"task-governance:project:{project['id']}:{control['health']}",
                "project_hint": project["name"],
                "recommended_project_id": project["id"],
                "urgency_score": 90,
                "risk_tags": [str(control.get("health", "") or ""), "governance"],
            },
            default_priority=project.get("priority", "P2") or "P2",
        )
        items.append(
            create_inbox_item(
                db_path,
                **payload,
            )
        )
    return items


def ingest_from_note_lines(
    db_path: str,
    note_path: str,
    *,
    default_priority: str = "P2",
    limit: int = 20,
) -> list[dict]:
    """Turn note lines into inbox items."""
    lines = Path(note_path).expanduser().read_text(encoding="utf-8").splitlines()
    projects = list_projects(db_path, limit=20, include_archived=False)
    items: list[dict] = []
    for index, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        payload = build_cross_source_payload(
            projects=projects,
            item={
                "title": line,
                "description": "来自 notes intake",
                "priority": default_priority,
                "source_type": "notes",
                "source_ref": f"{note_path}:{index}",
                "dedupe_key": f"notes:{note_path}:{index}:{line}",
                "project_hint": "",
                "urgency_score": 55,
                "risk_tags": ["notes"],
            },
            default_priority=default_priority,
        )
        items.append(
            create_inbox_item(
                db_path,
                **payload,
            )
        )
        if len(items) >= max(int(limit), 1):
            break
    return items


def summarize_cross_source_intake(db_path: str) -> dict:
    """Return lightweight intake summary."""
    open_tasks = list_tasks(db_path, include_done=False, limit=20)
    projects = list_projects(db_path, limit=20, include_archived=False)
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "open_task_count": len(open_tasks),
        "high_priority_open_count": len([item for item in open_tasks if item["priority"] in {"P0", "P1"}]),
        "project_count": len(projects),
    }


def build_cross_source_payload(*, projects: list[dict], item: dict, default_priority: str) -> dict:
    """Build one explainable inbox payload for cross-source intake."""
    source_type = str(item.get("source_type", "manual") or "manual")
    base = build_inbox_payload(item=item, default_priority=default_priority, projects=projects)
    risk_tags = [str(tag or "").strip() for tag in item.get("risk_tags", []) if str(tag or "").strip()]
    source_bonus = {"task_review": 20, "task_governance": 25, "topic_research": 10, "notes": 0}.get(source_type, 0)
    risk_bonus = 10 * len(risk_tags[:2])
    explicit_urgency = int(item.get("urgency_score", 0) or 0)
    urgency_score = min(max(base["urgency_score"], explicit_urgency) + source_bonus + risk_bonus, 100)
    action = base["policy_action"]
    if source_type in {"task_review", "task_governance"} and urgency_score >= 80:
        action = "accept"
    reason_parts = [f"source={source_type}", f"score={urgency_score}"]
    if risk_tags:
        reason_parts.append(f"signals={','.join(risk_tags)}")
    if base.get("policy_reason"):
        reason_parts.append(base["policy_reason"])
    return {
        "title": item["title"],
        "description": item.get("description", ""),
        "priority": item.get("priority", default_priority),
        "source_type": source_type,
        "source_ref": item.get("source_ref", ""),
        "dedupe_key": item.get("dedupe_key", ""),
        "project_hint": item.get("project_hint") or base.get("project_hint", ""),
        "policy_action": action,
        "policy_reason": " | ".join(reason_parts),
        "recommended_project_id": item.get("recommended_project_id") or base.get("recommended_project_id", ""),
        "similarity_key": base["similarity_key"],
        "urgency_score": urgency_score,
    }
