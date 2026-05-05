"""Resume recovery review surface."""

from __future__ import annotations

from datetime import datetime

from services.spine.resume_policy import (
    build_resume_wake_request,
    classify_resume_candidates,
    scan_resume_candidates,
)


def execute(
    db_path: str,
    *,
    candidates: list[dict],
    cooldown_minutes: int = 30,
    max_retry_count: int = 3,
    now: datetime | None = None,
) -> dict:
    """Review resume candidates and build Heart-facing wake requests."""
    _ = db_path
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    scanned = scan_resume_candidates(candidates)
    items = classify_resume_candidates(
        scanned,
        now=current,
        cooldown_minutes=cooldown_minutes,
        max_retry_count=max_retry_count,
    )
    wake_requests = [
        build_resume_wake_request(item, now=current)
        for item in items
        if item["decision"] == "resume_now"
    ]
    summary = {
        "total_candidates": len(items),
        "ready_count": len([item for item in items if item["decision"] == "resume_now"]),
        "cooldown_count": len([item for item in items if item["decision"] == "cooldown"]),
        "manual_review_count": len([item for item in items if item["decision"] == "manual_review"]),
    }
    message = render_resume_recovery_review(
        generated_at=current.isoformat(),
        items=items,
        wake_requests=wake_requests,
        summary=summary,
    )
    return {
        "generated_at": current.isoformat(),
        "items": items,
        "wake_requests": wake_requests,
        "summary": summary,
        "message": message,
    }


def render_resume_recovery_review(
    *,
    generated_at: str,
    items: list[dict],
    wake_requests: list[dict],
    summary: dict,
) -> str:
    """Render one human-readable resume recovery review."""
    lines = [
        "# Resume Recovery Review",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 候选数：{summary['total_candidates']}"
            f" | ready={summary['ready_count']}"
            f" | cooldown={summary['cooldown_count']}"
            f" | manual_review={summary['manual_review_count']}"
        ),
        "",
        "## Candidates",
        "",
    ]
    if items:
        for item in items:
            lines.append(
                f"- {item['run_id']} | key={item['resume_key']} | decision={item['decision']} | reasons={','.join(item['reason_codes'])}"
            )
    else:
        lines.append("- 当前没有需要恢复评审的候选项。")

    lines.extend(["", "## Wake Requests", ""])
    if wake_requests:
        for item in wake_requests:
            lines.append(
                f"- {item['event_ref']} | source={item['event_source']} | profile={item['wake_profile']}"
            )
    else:
        lines.append("- 当前没有 ready 的恢复唤醒请求。")
    return "\n".join(lines).strip()
