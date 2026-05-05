"""Preview-only mail triage status bundle."""

from __future__ import annotations

from datetime import UTC, datetime

from services.app.attention_triage_scoring import score_triage_items
from services.app.mail_task_bridge import (
    _build_reason,
    _build_scoring_items,
    _classify_mail_decision,
    _collapse_latest_thread_messages,
)
from services.app.mail_triage_intake import execute as load_mail_intake
import yaml


def build_mail_triage_status_bundle(
    *,
    db_path: str,
    source: str = "fixture",
    fixture_dir: str = "",
    interests_path: str = "profiles/interests.yaml",
    unread_only: bool = True,
    limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """Build a preview-only mail triage summary without writing attention items."""
    current = (now or datetime.now(UTC)).replace(microsecond=0)
    normalized_limit = max(int(limit or 20), 1)
    if source == "fixture" and not str(fixture_dir or "").strip():
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            reason="fixture_dir_not_configured",
            source=source,
        )

    try:
        intake = load_mail_intake(
            source=source,
            fixture_dir=fixture_dir,
            unread_only=unread_only,
            limit=normalized_limit * 4,
            now=current,
        )
    except FileNotFoundError:
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            reason="fixture_dir_missing",
            source=source,
        )
    except ValueError as exc:
        reason = "fixture_dir_not_configured" if "fixture_dir is required" in str(exc) else "mail_source_invalid"
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            reason=reason,
            source=source,
        )

    messages = _collapse_latest_thread_messages(
        list(intake.get("items", []) or []),
        limit=normalized_limit,
    )
    try:
        scored = score_triage_items(_build_scoring_items(messages), interests_path=interests_path) if messages else []
    except FileNotFoundError:
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            reason="interests_profile_unavailable",
            source=source,
        )
    except (ValueError, yaml.YAMLError):
        return _build_unavailable_payload(
            generated_at=current.isoformat(),
            reason="interests_profile_invalid",
            source=source,
        )

    triage_results: list[dict] = []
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

    summary = {
        "message_count": len(triage_results),
        "reply_needed_count": len([item for item in triage_results if item["triage_decision"] == "reply_needed"]),
        "park_count": len([item for item in triage_results if item["triage_decision"] == "park"]),
        "discard_count": len([item for item in triage_results if item["triage_decision"] == "discard"]),
        "written_count": 0,
    }
    return {
        "status": "ok",
        "surface": "mail_triage",
        "write_mode": "preview_only",
        "generated_at": current.isoformat(),
        "source": str(intake.get("source", source) or source),
        "summary": summary,
        "triage_results": triage_results,
        "action_candidates": action_candidates,
        "recommended_next_steps": _build_mail_triage_recommendations(summary=summary),
        "message": _build_mail_triage_message(summary=summary),
        "fact_db_path": str(db_path or ""),
    }


def _build_unavailable_payload(*, generated_at: str, reason: str, source: str) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "surface": "mail_triage",
        "write_mode": "preview_only",
        "generated_at": generated_at,
        "source": source,
        "summary": {
            "message_count": 0,
            "reply_needed_count": 0,
            "park_count": 0,
            "discard_count": 0,
            "written_count": 0,
        },
        "triage_results": [],
        "action_candidates": [],
        "recommended_next_steps": [
            {
                "tool_name": "mail_triage_status_bundle",
                "reason": reason,
            }
        ],
        "message": "Mail triage preview unavailable.",
    }


def _build_mail_triage_recommendations(*, summary: dict) -> list[dict]:
    if int(summary.get("reply_needed_count", 0) or 0) > 0:
        return [
            {
                "tool_name": "mail_triage_status_bundle",
                "reason": "reply_needed_present",
                "recommended_action": "review_attention_triage_candidates",
            }
        ]
    if int(summary.get("park_count", 0) or 0) > 0:
        return [
            {
                "tool_name": "mail_triage_status_bundle",
                "reason": "park_candidates_present",
                "recommended_action": "review_mail_park_candidates",
            }
        ]
    return [
        {
            "tool_name": "mail_triage_status_bundle",
            "reason": "mail_queue_clear",
            "recommended_action": "keep_preview_monitoring",
        }
    ]


def _build_mail_triage_message(*, summary: dict) -> str:
    return (
        f"Mail triage preview scanned {int(summary.get('message_count', 0) or 0)} thread(s); "
        f"reply_needed={int(summary.get('reply_needed_count', 0) or 0)}, "
        f"park={int(summary.get('park_count', 0) or 0)}, "
        f"discard={int(summary.get('discard_count', 0) or 0)}."
    )
