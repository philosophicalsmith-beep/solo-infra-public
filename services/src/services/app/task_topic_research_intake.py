"""Topic Research -> TaskForge inbox intake helpers."""

from __future__ import annotations

from datetime import datetime

from services.app.task_cross_source_intake import build_cross_source_payload
from services.app.topic_research.storage import fetch_research_findings, fetch_research_run_detail
from services.taskforge.store import create_inbox_item, list_projects, normalize_similarity_key


def preview_topic_research_inbox_items(
    db_path: str,
    *,
    run_id: str,
    min_score: int = 70,
    limit: int = 10,
) -> dict:
    """Build a no-write preview for one topic research run."""
    run_detail = _require_run_detail(db_path, run_id)
    projects = list_projects(db_path, limit=20, include_archived=False)
    findings = _load_candidate_findings(
        db_path,
        run_id=run_id,
        min_score=min_score,
        limit=limit,
    )
    items = [_build_preview_item(projects=projects, finding=finding, run_detail=run_detail) for finding in findings]
    return {
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "run": run_detail,
        "summary": {
            "run_id": run_id,
            "topic": run_detail.get("topic", ""),
            "locale": run_detail.get("locale", ""),
            "finding_count": int(run_detail.get("finding_count", 0) or 0),
            "selected_count": len(items),
            "min_score": max(int(min_score or 0), 0),
            "candidate_accept_count": len([item for item in items if item["inbox_payload"]["policy_action"] == "accept"]),
            "candidate_hold_count": len([item for item in items if item["inbox_payload"]["policy_action"] == "hold"]),
            "candidate_reject_count": len([item for item in items if item["inbox_payload"]["policy_action"] == "reject"]),
        },
        "items": items,
    }


def ingest_from_topic_research_run(
    db_path: str,
    *,
    run_id: str,
    min_score: int = 70,
    limit: int = 10,
) -> dict:
    """Create TaskForge inbox items from one topic research run."""
    preview = preview_topic_research_inbox_items(
        db_path,
        run_id=run_id,
        min_score=min_score,
        limit=limit,
    )
    created_items = [
        create_inbox_item(
            db_path,
            **item["inbox_payload"],
        )
        for item in preview["items"]
    ]
    return {
        "generated_at": preview["generated_at"],
        "run": preview["run"],
        "summary": {
            **preview["summary"],
            "created_count": len(created_items),
        },
        "items": created_items,
    }


def _load_candidate_findings(
    db_path: str,
    *,
    run_id: str,
    min_score: int,
    limit: int,
) -> list[dict]:
    selected: list[dict] = []
    findings = fetch_research_findings(
        db_path,
        run_id=run_id,
        limit=max(int(limit or 10) * 4, 50),
    )
    for finding in findings:
        if int(finding.get("score", 0) or 0) < max(int(min_score or 0), 0):
            continue
        selected.append(finding)
        if len(selected) >= max(int(limit or 10), 1):
            break
    return selected


def _build_preview_item(*, projects: list[dict], finding: dict, run_detail: dict) -> dict:
    inbox_payload = build_cross_source_payload(
        projects=projects,
        item=_build_topic_research_item(finding=finding, run_detail=run_detail),
        default_priority=_priority_for_finding(int(finding.get("score", 0) or 0)),
    )
    return {
        "finding": finding,
        "inbox_payload": inbox_payload,
    }


def _build_topic_research_item(*, finding: dict, run_detail: dict) -> dict:
    score = int(finding.get("score", 0) or 0)
    topic = str(finding.get("topic", "") or run_detail.get("topic", "") or "").strip()
    locale = str(finding.get("locale", "") or run_detail.get("locale", "") or "").strip()
    platform = str(finding.get("platform", "") or "").strip()
    title = str(finding.get("title", "") or "").strip()
    summary = str(finding.get("summary", "") or "").strip()
    url = str(finding.get("url", "") or "").strip()
    source = str(finding.get("source", "") or "").strip()
    relevance = str(finding.get("relevance", "") or "").strip() or _relevance_for_score(score)
    follow_up_title = f"跟进研究信号：{title or topic or '未命名发现'}"
    description_lines = [
        f"来自 Topic Research：主题={topic or '未命名主题'} | 语言={locale or 'unknown'} | 平台={platform or 'unknown'} | 分数={score}",
        f"来源={source or 'unknown'} | relevance={relevance} | run_id={run_detail.get('run_id', '')}",
    ]
    if summary:
        description_lines.append(f"摘要：{summary}")
    if url:
        description_lines.append(f"链接：{url}")
    return {
        "title": follow_up_title,
        "description": "\n".join(description_lines).strip(),
        "priority": _priority_for_finding(score),
        "source_type": "topic_research",
        "source_ref": f"{run_detail.get('run_id', '')}:{finding.get('finding_id', '')}".strip(":"),
        "dedupe_key": _dedupe_key_for_finding(finding),
        "project_hint": topic,
        "urgency_score": score,
        "risk_tags": ["research", relevance],
    }


def _priority_for_finding(score: int) -> str:
    if score >= 90:
        return "P1"
    if score >= 75:
        return "P2"
    return "P3"


def _relevance_for_score(score: int) -> str:
    if score >= 85:
        return "high"
    if score >= 70:
        return "medium"
    if score >= 50:
        return "watch"
    return "low"


def _dedupe_key_for_finding(finding: dict) -> str:
    url = str(finding.get("url", "") or "").strip()
    if url:
        return f"topic-research:url:{url.casefold()}"
    topic = str(finding.get("topic", "") or "").strip()
    title = str(finding.get("title", "") or "").strip()
    locale = str(finding.get("locale", "") or "").strip()
    similarity_key = normalize_similarity_key(f"{topic} {title}")
    return f"topic-research:title:{locale}:{similarity_key}"


def _require_run_detail(db_path: str, run_id: str) -> dict:
    normalized_run_id = str(run_id or "").strip()
    if not normalized_run_id:
        raise ValueError("run_id 不能为空")
    run_detail = fetch_research_run_detail(db_path, normalized_run_id)
    if not run_detail:
        raise KeyError(f"topic research run 不存在: {normalized_run_id}")
    return run_detail
