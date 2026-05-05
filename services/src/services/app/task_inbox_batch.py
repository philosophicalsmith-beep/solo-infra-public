"""Batch inbox triage helpers for TaskForge."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.store import accept_inbox_item, list_inbox_items, record_task_run, reject_inbox_item


def execute(
    db_path: str,
    *,
    limit: int = 20,
    accept_threshold: int = 85,
    apply_changes: bool = False,
    now: datetime | None = None,
) -> dict:
    """Preview or apply one policy-driven inbox batch triage pass."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    run_id = f"{current.strftime('%Y%m%d-%H%M%S')}-inbox-batch-{'apply' if apply_changes else 'preview'}"
    items = list_inbox_items(db_path, status="new", limit=max(limit, 1))
    decisions: list[dict] = []
    candidate_accept_count = 0
    candidate_reject_count = 0
    candidate_hold_count = 0
    accepted_count = 0
    rejected_count = 0
    held_count = 0
    for item in items:
        decision = decide_inbox_batch_action(item=item, accept_threshold=accept_threshold)
        result = None
        if decision["action"] == "accept":
            candidate_accept_count += 1
        elif decision["action"] == "reject":
            candidate_reject_count += 1
        else:
            candidate_hold_count += 1
        if apply_changes and decision["action"] == "accept":
            result = accept_inbox_item(db_path, item["id"], project_id=decision["project_id"])
            accepted_count += 1
        elif apply_changes and decision["action"] == "reject":
            result = reject_inbox_item(db_path, item["id"])
            rejected_count += 1
        else:
            held_count += 1
        decisions.append(
            {
                "inbox_item": item,
                "decision": decision,
                "result": result,
            }
        )
    summary = {
        "total_count": len(decisions),
        "candidate_accept_count": candidate_accept_count,
        "candidate_reject_count": candidate_reject_count,
        "candidate_hold_count": candidate_hold_count,
        "accepted_count": accepted_count,
        "rejected_count": rejected_count,
        "held_count": held_count,
        "apply_changes": bool(apply_changes),
        "accept_threshold": int(accept_threshold),
    }
    result = {
        "generated_at": current.isoformat(),
        "run_id": run_id,
        "summary": summary,
        "decisions": decisions,
        "message": render_inbox_batch(summary=summary, decisions=decisions),
    }
    if apply_changes:
        result["run_record"] = record_task_run(
            db_path,
            run_id=run_id,
            run_type="inbox_batch_apply",
            trigger_source="cli",
            status="success",
            summary=summary,
            item_ids=[item["inbox_item"]["id"] for item in decisions],
            item_type="inbox",
            now=current,
        )
    return result


def decide_inbox_batch_action(*, item: dict, accept_threshold: int) -> dict:
    """Return one deterministic batch triage decision."""
    policy_action = str(item.get("policy_action", "hold") or "hold")
    urgency_score = int(item.get("urgency_score", 0) or 0)
    if policy_action == "accept" and urgency_score >= max(int(accept_threshold), 0):
        return {
            "action": "accept",
            "reason": f"policy=accept 且 urgency_score={urgency_score} >= {accept_threshold}",
            "project_id": str(item.get("recommended_project_id", "") or ""),
        }
    if policy_action == "reject":
        return {
            "action": "reject",
            "reason": "policy=reject，按批量规则直接拒绝",
            "project_id": "",
        }
    return {
        "action": "hold",
        "reason": f"保留人工 triage，policy={policy_action} urgency_score={urgency_score}",
        "project_id": "",
    }


def render_inbox_batch(*, summary: dict, decisions: list[dict]) -> str:
    """Render one inbox batch triage snapshot."""
    lines = [
        "# TaskForge Inbox Batch",
        "",
        (
            f"- total {summary['total_count']}"
            f" | candidate accept {summary['candidate_accept_count']}"
            f" | candidate reject {summary['candidate_reject_count']}"
            f" | candidate hold {summary['candidate_hold_count']}"
        ),
        (
            f"- mode {'apply' if summary['apply_changes'] else 'preview'}"
            f" | applied accept {summary['accepted_count']}"
            f" | applied reject {summary['rejected_count']}"
            f" | applied hold {summary['held_count']}"
            f" | accept_threshold {summary['accept_threshold']}"
        ),
    ]
    if decisions:
        lines.extend(["", "## Decisions", ""])
        for item in decisions[:10]:
            inbox_item = item["inbox_item"]
            decision = item["decision"]
            lines.append(
                f"- [{inbox_item['priority']}] {inbox_item['title']} | action={decision['action']} | {decision['reason']}"
            )
    return "\n".join(lines).strip()
