"""Task triage tool helpers that stitch TT-01~04 into one surface."""

from __future__ import annotations

from datetime import datetime

from services.app.attention_triage_scoring import auto_decide_obvious, score_triage_items
from services.app.briefing_action_extract import bridge_to_triage, extract_action_candidates
from services.app.task_reminders import format_overdue_telegram, get_overdue_summary
from services.taskforge.attention_triage import decide_triage_item, get_pending_triage, list_triage_items
from services.taskforge.store import create_task, get_task


def run_attention_triage(
    db_path: str,
    interests_path: str,
    briefing_items: list[dict] | None = None,
    now: datetime | None = None,
) -> dict:
    """Run the attention triage workflow across extraction, scoring, and decisions."""
    candidates = extract_action_candidates(briefing_items or [])
    written = bridge_to_triage(db_path, candidates, now=now)
    pending_items = get_pending_triage(db_path, limit=500)
    scored_items = score_triage_items(pending_items, interests_path) if pending_items else []
    auto_decided = auto_decide_obvious(scored_items)

    promoted_items: list[dict] = []
    discarded_items: list[dict] = []
    for item in auto_decided:
        if item["decision"] == "promote":
            promoted_items.append(_promote_triage_item(db_path, item, now=now))
            continue
        if item["decision"] == "discard":
            discarded_items.append(decide_triage_item(db_path, item["id"], "discard", now=now))

    pending_after = get_pending_triage(db_path, limit=500)
    return {
        "candidate_count": len(candidates),
        "written_count": len(written),
        "reviewed_count": len(pending_items),
        "summary": {
            "promoted": len(promoted_items),
            "discarded": len(discarded_items),
            "pending": len(pending_after),
        },
        "promoted_items": promoted_items,
        "discarded_items": discarded_items,
        "pending_items": pending_after,
        "overdue_report": get_overdue_report(db_path, now=now),
    }


def review_pending_triage(db_path: str, limit: int = 20) -> list[dict]:
    """Return the newest pending triage items for manual review."""
    return get_pending_triage(db_path, limit=max(int(limit or 20), 1))


def decide_triage_batch(
    db_path: str,
    decisions: list[dict],
    now: datetime | None = None,
) -> dict:
    """Apply a batch of triage decisions, creating tasks when promote is chosen."""
    updated_items: list[dict] = []
    decision_counts: dict[str, int] = {}

    for entry in decisions:
        item_id = int(entry.get("item_id", 0) or 0)
        decision = str(entry.get("decision", "") or "").strip().lower()
        if decision == "promote":
            triage_item = _get_triage_item(db_path, item_id)
            updated = _promote_triage_item(
                db_path,
                triage_item,
                promoted_task_id=str(entry.get("promoted_task_id", "") or "").strip() or None,
                now=now,
            )
        else:
            updated = decide_triage_item(
                db_path,
                item_id,
                decision,
                promoted_task_id=str(entry.get("promoted_task_id", "") or "").strip() or None,
                now=now,
            )
        updated_items.append(updated)
        decision_counts[updated["decision"]] = decision_counts.get(updated["decision"], 0) + 1

    return {
        "updated_count": len(updated_items),
        "decision_counts": decision_counts,
        "items": updated_items,
    }


def get_overdue_report(db_path: str, now: datetime | None = None) -> dict:
    """Return overdue summary plus a Telegram-ready digest."""
    summary = get_overdue_summary(db_path, now=now)
    return {
        "summary": summary,
        "message": format_overdue_telegram(summary),
    }


def _promote_triage_item(
    db_path: str,
    item: dict,
    promoted_task_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    normalized_task_id = str(promoted_task_id or item.get("promoted_task_id") or "").strip()
    task = get_task(db_path, normalized_task_id) if normalized_task_id else None
    if task is None:
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        priority = str(metadata.get("suggested_priority", "") or "").strip() or _infer_priority(item)
        task = create_task(
            db_path,
            title=str(item.get("title", "") or "").strip(),
            description=str(item.get("snippet", "") or "").strip(),
            priority=priority,
            source_type="attention_triage",
            source_ref=f"triage:{item['id']}",
            dedupe_key=f"attention-triage:{item['id']}",
            now=now,
        )

    return decide_triage_item(
        db_path,
        int(item["id"]),
        "promote",
        promoted_task_id=task["id"],
        now=now,
    )


def _get_triage_item(db_path: str, item_id: int) -> dict:
    for item in list_triage_items(db_path, limit=10_000):
        if int(item["id"]) == int(item_id):
            return item
    raise ValueError(f"triage item 不存在: {item_id}")


def _infer_priority(item: dict) -> str:
    signal_strength = float(item.get("signal_strength", 0.0) or 0.0)
    if signal_strength >= 0.9:
        return "P1"
    return "P2"
