"""Read-only aggregation for the Solo-Infra operator MVP surface."""

from __future__ import annotations

from datetime import datetime

from services.app.operator_night_closeout import execute as build_operator_night_closeout
from services.app.restore_manifest import build_restore_manifest
from services.app.task_topic_research_intake import preview_topic_research_inbox_items
from solo_agent.control_plane.read_models import (
    topic_research_history_data,
    topic_research_kb_candidates_data,
    topic_research_run_detail_data,
)

TOPIC_RESEARCH_SCAN_FLOOR = 200


def build_operator_mvp_service_bundle(
    *,
    fact_db_path: str,
    repo_root: str,
    limit: int = 5,
    now: datetime | None = None,
    night_closeout_builder=None,
    restore_manifest_builder=None,
    topic_history_handler=None,
    topic_detail_handler=None,
    topic_preview_handler=None,
    kb_candidates_handler=None,
) -> dict:
    """Build the minimum operator MVP service bundle."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_limit = max(int(limit or 5), 1)
    history_scan_limit = max(normalized_limit, TOPIC_RESEARCH_SCAN_FLOOR)
    candidate_scan_limit = max(normalized_limit * 20, TOPIC_RESEARCH_SCAN_FLOOR)
    night_closeout = (night_closeout_builder or build_operator_night_closeout)(
        fact_db_path,
        limit=normalized_limit,
        now=current,
    )
    survival_pack = (restore_manifest_builder or build_restore_manifest)(
        repo_root,
        fact_db_path=fact_db_path,
        now=current,
    )
    night_closeout["survival_pack"] = survival_pack
    night_closeout["summary"] = {
        **dict(night_closeout.get("summary", {}) or {}),
        "missing_asset_count": int(dict(survival_pack.get("summary", {}) or {}).get("missing_required", 0) or 0),
    }
    topic_history = topic_research_history_data(
        fact_db_path,
        limit=history_scan_limit,
        history_handler=topic_history_handler,
    )
    latest_run = dict((topic_history.get("items", []) or [None])[0] or {})
    latest_run_id = str(latest_run.get("run_id", "") or "").strip()
    latest_detail = (
        topic_research_run_detail_data(
            fact_db_path,
            run_id=latest_run_id,
            detail_handler=topic_detail_handler,
            kb_candidates_handler=kb_candidates_handler,
        )
        if latest_run_id
        else {"status": "not_found", "run": None}
    )
    latest_preview = (
        (topic_preview_handler or preview_topic_research_inbox_items)(
            fact_db_path,
            run_id=latest_run_id,
            limit=normalized_limit,
        )
        if latest_run_id
        else _empty_topic_research_preview()
    )
    kb_candidates = topic_research_kb_candidates_data(
        fact_db_path,
        status="candidate",
        limit=candidate_scan_limit,
        candidates_handler=kb_candidates_handler,
    )
    summary = {
        "open_count": int(dict(night_closeout.get("summary", {}) or {}).get("open_count", 0) or 0),
        "decision_count": int(dict(night_closeout.get("summary", {}) or {}).get("decision_count", 0) or 0),
        "preview_count": int(dict(night_closeout.get("summary", {}) or {}).get("preview_count", 0) or 0),
        "night_closeout_overall_status": str(dict(night_closeout.get("summary", {}) or {}).get("overall_status", "") or ""),
        "topic_run_count": int(topic_history.get("count", 0) or 0),
        "topic_run_count_may_be_truncated": int(topic_history.get("count", 0) or 0) >= history_scan_limit,
        "pending_kb_candidate_count": int(kb_candidates.get("count", 0) or 0),
        "pending_kb_candidate_count_may_be_truncated": int(kb_candidates.get("count", 0) or 0) >= candidate_scan_limit,
        "missing_asset_count": int(dict(survival_pack.get("summary", {}) or {}).get("missing_required", 0) or 0),
    }
    topic_research = {
        "history": topic_history,
        "latest_run_id": latest_run_id,
        "latest_run": dict(latest_detail.get("run", {}) or {}),
        "latest_preview": latest_preview,
    }
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "taskforge": {
            "resume_pack": dict(night_closeout.get("resume_pack", {}) or {}),
            "decision_queue": dict(night_closeout.get("decision_queue", {}) or {}),
            "action_preview": dict(night_closeout.get("action_preview", {}) or {}),
        },
        "topic_research": topic_research,
        "night_closeout": night_closeout,
        "survival_pack": survival_pack,
        "summary_scope": {
            "topic_history_scan_limit": history_scan_limit,
            "kb_candidate_scan_limit": candidate_scan_limit,
        },
        "markdown": render_operator_mvp_service_bundle(
            generated_at=current.isoformat(),
            summary=summary,
            topic_research=topic_research,
            night_closeout=night_closeout,
            survival_pack=survival_pack,
        ),
    }


def render_operator_mvp_service_bundle(
    *,
    generated_at: str,
    summary: dict,
    topic_research: dict,
    night_closeout: dict,
    survival_pack: dict,
) -> str:
    """Render a human-readable MVP bundle summary."""
    latest_preview_summary = dict(dict(topic_research.get("latest_preview", {}) or {}).get("summary", {}) or {})
    handoff = dict(dict(night_closeout.get("resume_pack", {}) or {}).get("handoff", {}) or {})
    survival_summary = dict(survival_pack.get("summary", {}) or {})
    lines = [
        "# Solo-Infra Operator MVP Bundle",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 打开任务 {summary.get('open_count', 0)}"
            f" | 决策项 {summary.get('decision_count', 0)}"
            f" | preview 动作 {summary.get('preview_count', 0)}"
            f" | night_closeout={summary.get('night_closeout_overall_status', 'unknown') or 'unknown'}"
        ),
        (
            f"- Topic Research runs {summary.get('topic_run_count', 0)}"
            f" | KB candidates {summary.get('pending_kb_candidate_count', 0)}"
            f" | 缺失资产 {summary.get('missing_asset_count', 0)}"
        ),
        (
            f"- topic_run_count_may_be_truncated={str(bool(summary.get('topic_run_count_may_be_truncated', False))).lower()}"
            f" | kb_candidate_count_may_be_truncated={str(bool(summary.get('pending_kb_candidate_count_may_be_truncated', False))).lower()}"
        ),
        "",
        "## TaskForge",
        "",
        (
            f"- 打开任务 {summary.get('open_count', 0)}"
            f" | 待决策 {summary.get('decision_count', 0)}"
            f" | preview 动作 {summary.get('preview_count', 0)}"
        ),
        f"- 风险摘要：{handoff.get('risk_headline', '') or '当前无额外风险摘要。'}",
        f"- 下一步：{handoff.get('next_step', '') or '先从 MVP bundle 顶部指标开始复核。'}",
        "",
        "## Topic Research",
        "",
        f"- latest_run_id={topic_research.get('latest_run_id', '') or 'none'}",
        f"- preview_selected={latest_preview_summary.get('selected_count', 0)} | finding_count={latest_preview_summary.get('finding_count', 0)}",
        "",
        "## Survival Pack",
        "",
        (
            f"- required={survival_summary.get('total_required', 0)}"
            f" | existing={survival_summary.get('existing_required', 0)}"
            f" | missing={survival_summary.get('missing_required', 0)}"
        ),
    ]
    return "\n".join(lines).strip()


def _empty_topic_research_preview() -> dict:
    return {
        "generated_at": "",
        "run": {},
        "summary": {
            "run_id": "",
            "topic": "",
            "locale": "",
            "finding_count": 0,
            "selected_count": 0,
            "min_score": 70,
            "candidate_accept_count": 0,
            "candidate_hold_count": 0,
            "candidate_reject_count": 0,
        },
        "items": [],
    }
