"""TaskForge unified inbox helpers."""

from __future__ import annotations

from datetime import datetime

from services.app.task_extract import build_task_candidates
from services.taskforge.store import list_projects
from services.taskforge.store import (
    accept_inbox_item,
    create_inbox_item,
    list_inbox_items,
    normalize_similarity_key,
    reject_inbox_item,
    summarize_inbox,
)


def ingest_briefing_items(
    db_path: str,
    briefing_items: list[dict],
    *,
    min_score: int = 85,
    max_items: int = 5,
    default_priority: str = "P2",
) -> list[dict]:
    """Convert briefing candidates into inbox items."""
    projects = list_projects(db_path, limit=20, include_archived=False)
    candidates = build_task_candidates(
        briefing_items,
        min_score=min_score,
        max_tasks=max_items,
        default_priority=default_priority,
    )
    return [
        create_inbox_item(db_path, **build_inbox_payload(item=item, default_priority=default_priority, projects=projects))
        for item in candidates
    ]


def execute(
    db_path: str,
    *,
    limit: int = 10,
) -> dict:
    """Build one inbox triage snapshot."""
    summary = summarize_inbox(db_path)
    items = list_inbox_items(db_path, limit=limit)
    message = render_inbox_review(summary=summary, items=items)
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "summary": summary,
        "items": items,
        "message": message,
    }


def triage_inbox_item(
    db_path: str,
    inbox_id: str,
    *,
    accept: bool,
    project_id: str = "",
) -> dict:
    """Accept or reject one inbox item."""
    if accept:
        return accept_inbox_item(db_path, inbox_id, project_id=project_id)
    return {"inbox_item": reject_inbox_item(db_path, inbox_id)}


def render_inbox_review(*, summary: dict, items: list[dict]) -> str:
    """Render a human-readable inbox triage view."""
    lines = [
        "TaskForge Inbox",
        "",
        f"总条目 {summary['total_count']} | 待分流 {summary['new_count']} | 已接收 {summary['accepted_count']} | 已拒绝 {summary['rejected_count']}",
        (
            f"高优先级待分流 {summary['high_priority_new_count']} 个"
            f" | 推荐接收 {summary['recommended_accept_count']} 个"
            f" | 推荐拒绝 {summary['recommended_reject_count']} 个"
            f" | 合并重复 {summary['merged_duplicate_count']} 个"
        ),
    ]
    if items:
        lines.extend(["", "待处理条目："])
        for item in items:
            line = f"- [{item['priority']}] {item['title']} | 状态: {item['status']}"
            if item.get("policy_action"):
                line += f" | 建议: {item['policy_action']}"
            if item.get("policy_reason"):
                line += f" | 原因: {item['policy_reason']}"
            if item.get("project_hint"):
                line += f" | 项目提示: {item['project_hint']}"
            lines.append(line)
    return "\n".join(lines).strip()


def build_inbox_payload(*, item: dict, default_priority: str, projects: list[dict]) -> dict:
    """Build one inbox payload with triage policy and merge metadata."""
    policy = evaluate_inbox_policy(item=item, projects=projects, default_priority=default_priority)
    return {
        "title": item["title"],
        "description": item.get("description", ""),
        "priority": item.get("priority", default_priority),
        "source_type": item.get("source_type", "briefing"),
        "source_ref": item.get("source_ref", ""),
        "dedupe_key": item.get("dedupe_key", ""),
        "project_hint": policy["project_hint"],
        "policy_action": policy["policy_action"],
        "policy_reason": policy["policy_reason"],
        "recommended_project_id": policy["recommended_project_id"],
        "similarity_key": policy["similarity_key"],
        "urgency_score": policy["urgency_score"],
    }


def evaluate_inbox_policy(*, item: dict, projects: list[dict], default_priority: str) -> dict:
    """Recommend accept/hold/reject and a likely target project."""
    title = str(item.get("title", "") or "").strip()
    description = str(item.get("description", "") or "").strip()
    priority = str(item.get("priority", default_priority) or default_priority).strip()
    source_type = str(item.get("source_type", "briefing") or "briefing").strip()
    text = f"{title} {description}".casefold()
    recommended_project = _match_project(text=text, projects=projects)
    urgency_score = _compute_urgency_score(priority=priority, source_type=source_type, text=text)

    if any(keyword in text for keyword in ("广告", "促销", "优惠", "sports", "体育")):
        action = "reject"
        reason = "疑似低价值噪音"
    elif priority in {"P0", "P1"} or recommended_project is not None or source_type in {"briefing", "taskforge_agent"}:
        action = "accept"
        reason = "高信号或已有明确落点"
    else:
        action = "hold"
        reason = "信息存在，但缺少明确项目归属"

    return {
        "policy_action": action,
        "policy_reason": reason,
        "recommended_project_id": "" if recommended_project is None else recommended_project["id"],
        "project_hint": "" if recommended_project is None else recommended_project["name"],
        "similarity_key": normalize_similarity_key(title),
        "urgency_score": urgency_score,
    }


def _match_project(*, text: str, projects: list[dict]) -> dict | None:
    for project in projects:
        haystacks = [
            str(project.get("name", "") or "").casefold(),
            str(project.get("milestone", "") or "").casefold(),
            str(project.get("weekly_goal", "") or "").casefold(),
            str(project.get("next_action", "") or "").casefold(),
        ]
        if any(chunk and chunk in text for chunk in haystacks):
            return project
    return projects[0] if len(projects) == 1 else None




def _compute_urgency_score(*, priority: str, source_type: str, text: str) -> int:
    score = {"P0": 100, "P1": 85, "P2": 60, "P3": 35}.get(priority, 50)
    if source_type == "briefing":
        score += 10
    if "紧急" in text or "立刻" in text:
        score += 10
    return min(score, 100)
