"""TaskForge operator night closeout surface."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.app.operator_action_preview import execute as build_operator_action_preview
from services.app.operator_decision_queue import execute as build_operator_decision_queue
from services.app.operator_resume_pack import execute as build_operator_resume_pack
from services.app.restore_manifest import build_restore_manifest


def execute(
    db_path: str,
    *,
    limit: int = 5,
    now: datetime | None = None,
    resume_candidates: list[dict] | None = None,
    free_windows: list[dict] | None = None,
) -> dict:
    """Build one operator-facing night closeout bundle."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    resume_pack = build_operator_resume_pack(
        db_path,
        limit=limit,
        now=current,
        resume_candidates=list(resume_candidates or []),
    )
    decision_queue = build_operator_decision_queue(
        db_path,
        limit=limit,
        now=current,
        resume_candidates=list(resume_candidates or []),
        free_windows=list(free_windows or []),
    )
    action_preview = build_operator_action_preview(
        db_path,
        limit=limit,
        now=current,
    )
    survival_pack = build_restore_manifest(
        str(Path.cwd()),
        fact_db_path=db_path,
        human_notes_path="",
        now=current,
    )
    summary = {
        "open_count": int(resume_pack.get("summary", {}).get("open_count", 0) or 0),
        "decision_count": len(decision_queue.get("decision_queue", []) or []),
        "preview_count": len(action_preview.get("candidate_actions", []) or []),
        "missing_asset_count": int(survival_pack.get("summary", {}).get("missing_required", 0) or 0),
        "read_only": True,
    }
    summary["overall_status"] = _derive_night_closeout_overall_status(summary=summary, resume_pack=resume_pack)
    contract = {
        "read_only": True,
        "write_operations": [],
    }
    markdown = render_operator_night_closeout(
        generated_at=current.isoformat(),
        summary=summary,
        resume_pack=resume_pack,
        decision_queue=decision_queue,
        action_preview=action_preview,
        survival_pack=survival_pack,
    )
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "contract": contract,
        "resume_pack": resume_pack,
        "decision_queue": decision_queue,
        "action_preview": action_preview,
        "survival_pack": survival_pack,
        "markdown": markdown,
    }


def render_operator_night_closeout(
    *,
    generated_at: str,
    summary: dict,
    resume_pack: dict,
    decision_queue: dict,
    action_preview: dict,
    survival_pack: dict,
) -> str:
    """Render one human-readable night closeout handoff."""
    first_step = _derive_tomorrow_first_step(
        resume_pack=resume_pack,
        decision_queue=decision_queue,
    )
    lines = [
        "# Operator Night Closeout",
        "",
        f"- 生成时间：{generated_at}",
        "- read_only_contract=enabled",
        (
            f"- 打开任务 {summary['open_count']}"
            f" | 决策项 {summary['decision_count']}"
            f" | preview 动作 {summary['preview_count']}"
        ),
        f"- 生存包缺失资产 {summary['missing_asset_count']}",
        "",
        "## Tonight Status",
        "",
        f"- 风险摘要：{resume_pack.get('handoff', {}).get('risk_headline', '')}",
        f"- 下一步：{resume_pack.get('handoff', {}).get('next_step', '')}",
        "",
        "## Tomorrow First Step",
        "",
        f"- {first_step}",
        "",
        "## Decision Queue Top",
        "",
    ]
    queue = list(decision_queue.get("decision_queue", []) or [])
    if queue:
        top = queue[0]
        lines.append(
            f"- [{top['urgency']}] {top['decision_type']} | {top['title']} | reasons={','.join(top['reason_codes'])}"
        )
    else:
        lines.append("- 当前没有待决策项。")

    lines.extend(["", "## Preview Actions", ""])
    preview_actions = list(action_preview.get("candidate_actions", []) or [])
    if preview_actions:
        top_preview = preview_actions[0]
        lines.append(
            f"- [{top_preview['severity']}] {top_preview['title']} | reasons={','.join(top_preview['reason_codes'])}"
        )
    else:
        lines.append("- 当前没有需要预览的动作。")

    lines.extend(["", "## Survival Pack", ""])
    survival_summary = dict(survival_pack.get("summary", {}) or {})
    lines.append(
        f"- required={survival_summary.get('total_required', 0)} | missing={survival_summary.get('missing_required', 0)}"
    )
    return "\n".join(lines).strip()


def _derive_tomorrow_first_step(*, resume_pack: dict, decision_queue: dict) -> str:
    queue = list(decision_queue.get("decision_queue", []) or [])
    if queue:
        first = queue[0]
        return f"先执行 {first['title']}。"
    next_step = str(resume_pack.get("handoff", {}).get("next_step", "") or "").strip()
    if next_step:
        return next_step
    return "先复核今日 closeout，再开始明早主线。"


def _derive_night_closeout_overall_status(*, summary: dict, resume_pack: dict) -> str:
    if int(summary.get("missing_asset_count", 0) or 0) > 0:
        return "attention_required"
    if int(summary.get("decision_count", 0) or 0) > 0 or int(summary.get("preview_count", 0) or 0) > 0:
        return "actionable"
    resume_status = str(dict(resume_pack.get("summary", {}) or {}).get("overall_status", "") or "").strip()
    if resume_status:
        return resume_status
    return "ok"
