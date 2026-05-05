"""Mail triage bridge into attention surfaces."""

from __future__ import annotations

from datetime import datetime

from services.app.attention_triage_scoring import score_triage_items
from services.app.mail_triage_intake import execute as load_mail_intake
from services.taskforge.attention_triage import record_triage_item


REPLY_KEYWORDS = (
    "need to",
    "reply",
    "deadline",
    "due",
    "confirm",
    "follow up",
    "需要",
    "确认",
    "截止",
    "安排",
    "回复",
)


def execute(
    db_path: str,
    *,
    source: str = "fixture",
    fixture_dir: str = "",
    interests_path: str = "profiles/interests.yaml",
    unread_only: bool = True,
    limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """Bridge normalized mail intake into attention triage candidates."""
    current = (now or datetime.now()).replace(microsecond=0)
    intake = load_mail_intake(
        source=source,
        fixture_dir=fixture_dir,
        unread_only=unread_only,
        limit=limit * 4,
        now=current,
    )
    messages = _collapse_latest_thread_messages(intake.get("items", []), limit=max(int(limit or 20), 1))
    scored = score_triage_items(_build_scoring_items(messages), interests_path=interests_path) if messages else []

    triage_results: list[dict] = []
    written_items: list[dict] = []
    action_candidates: list[dict] = []
    for message, scored_item in zip(messages, scored, strict=False):
        triage_decision = _classify_mail_decision(message=message, signal_strength=float(scored_item["signal_strength"]))
        payload = {
            "sender": message["sender"],
            "subject": message["subject"],
            "summary": message["summary"],
            "received_at": message["received_at"],
            "thread_id": message["thread_id"],
            "signal_strength": float(scored_item["signal_strength"]),
            "triage_decision": triage_decision,
            "reason": _build_reason(message=message, triage_decision=triage_decision),
        }
        triage_results.append(payload)
        if triage_decision == "reply_needed":
            written = record_triage_item(
                db_path,
                source_type="email",
                title=message["subject"],
                snippet=message["summary"],
                source_ref=message["thread_id"],
                signal_strength=payload["signal_strength"],
                metadata={
                    "sender": message["sender"],
                    "received_at": message["received_at"],
                    "triage_decision": triage_decision,
                },
                now=current,
            )
            written_items.append(written)
        if triage_decision != "discard":
            action_candidates.append(
                {
                    "title": f"邮件跟进：{message['subject']}",
                    "recommended_action": triage_decision,
                    "target_surface": "attention_triage" if triage_decision == "reply_needed" else "mail_park",
                    "reason": payload["reason"],
                    "thread_id": message["thread_id"],
                }
            )

    return {
        "generated_at": current.isoformat(),
        "source": source,
        "summary": {
            "message_count": len(triage_results),
            "reply_needed_count": len([item for item in triage_results if item["triage_decision"] == "reply_needed"]),
            "park_count": len([item for item in triage_results if item["triage_decision"] == "park"]),
            "discard_count": len([item for item in triage_results if item["triage_decision"] == "discard"]),
            "written_count": len(written_items),
        },
        "triage_results": triage_results,
        "written_items": written_items,
        "action_candidates": action_candidates,
    }


def _collapse_latest_thread_messages(items: list[dict], *, limit: int) -> list[dict]:
    latest_by_thread: dict[str, dict] = {}
    for item in items:
        thread_id = str(item.get("thread_id", "") or "").strip() or f"thread::{item.get('subject', '')}"
        current = latest_by_thread.get(thread_id)
        if current is None or str(item.get("received_at", "") or "") > str(current.get("received_at", "") or ""):
            latest_by_thread[thread_id] = dict(item)
    collapsed = sorted(
        latest_by_thread.values(),
        key=lambda item: str(item.get("received_at", "") or ""),
        reverse=True,
    )
    return collapsed[:limit]


def _build_scoring_items(messages: list[dict]) -> list[dict]:
    return [
        {
            "title": item["subject"],
            "snippet": item["summary"],
            "source_type": "email",
            "created_at": item["received_at"],
        }
        for item in messages
    ]


def _classify_mail_decision(*, message: dict, signal_strength: float) -> str:
    if signal_strength >= 0.55 and _looks_reply_needed(message):
        return "reply_needed"
    if signal_strength >= 0.35:
        return "park"
    return "discard"


def _looks_reply_needed(message: dict) -> bool:
    haystack = f"{message.get('subject', '')} {message.get('summary', '')}".casefold()
    return any(keyword.casefold() in haystack for keyword in REPLY_KEYWORDS)


def _build_reason(*, message: dict, triage_decision: str) -> str:
    if triage_decision == "reply_needed":
        return "命中高相关关键词，且邮件正文包含明确后续动作。"
    if triage_decision == "park":
        return "与当前关注域相关，但不满足立即回复阈值，先挂起。"
    return "低相关或低行动性，直接丢弃。"
