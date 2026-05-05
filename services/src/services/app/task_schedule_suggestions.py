"""Calendar-based scheduling suggestions for TaskForge."""

from __future__ import annotations

from datetime import datetime, timedelta

from services.taskforge.store import list_tasks, summarize_task_blockers


DEFAULT_ESTIMATED_MINUTES = 30

PRIORITY_SCORES = {
    "P0": 120,
    "P1": 90,
    "P2": 50,
    "P3": 20,
}


def execute(
    db_path: str,
    *,
    free_windows: list[dict],
    limit: int = 5,
    tasks: list[dict] | None = None,
    now: datetime | None = None,
) -> dict:
    """Suggest task placements based on free calendar windows."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    candidates = _load_candidates(
        db_path,
        tasks=tasks,
        today_iso=current.date().isoformat(),
        limit=max(limit * 4, 20),
    )
    mutable_windows = _normalize_windows(free_windows)
    suggestions: list[dict] = []
    unscheduled: list[dict] = []

    for candidate in candidates[: max(limit * 3, limit)]:
        matched_window = _find_fit_window(mutable_windows, required_minutes=candidate["estimated_minutes"])
        if matched_window is None:
            unscheduled.append(
                {
                    "task_id": candidate["id"],
                    "title": candidate["title"],
                    "priority": candidate["priority"],
                    "due_date": candidate["due_date"],
                    "estimated_minutes": candidate["estimated_minutes"],
                    "reason_code": "no_fit_window",
                    "reason": "没有足够长的空档可以容纳该任务。",
                }
            )
            continue
        scheduled_start = matched_window["start_at"]
        scheduled_end = scheduled_start + timedelta(minutes=candidate["estimated_minutes"])
        suggestions.append(
            {
                "task_id": candidate["id"],
                "title": candidate["title"],
                "priority": candidate["priority"],
                "due_date": candidate["due_date"],
                "estimated_minutes": candidate["estimated_minutes"],
                "window_label": matched_window["label"],
                "suggested_start_at": scheduled_start.isoformat(),
                "suggested_end_at": scheduled_end.isoformat(),
                "reason_codes": candidate["reason_codes"],
                "reason": _build_reason(candidate["reason_codes"], due_date=candidate["due_date"]),
                "score": candidate["score"],
            }
        )
        matched_window["start_at"] = scheduled_end
        matched_window["duration_minutes"] = int((matched_window["end_at"] - matched_window["start_at"]).total_seconds() // 60)

    summary = {
        "window_count": len(mutable_windows),
        "candidate_count": len(candidates),
        "scheduled_count": len(suggestions),
        "unscheduled_count": len(unscheduled),
    }
    markdown = render_schedule_suggestions(
        generated_at=current.isoformat(),
        suggestions=suggestions[:limit],
        unscheduled=unscheduled[:limit],
        summary=summary,
    )
    return {
        "generated_at": current.isoformat(),
        "summary": summary,
        "suggestions": suggestions[:limit],
        "unscheduled": unscheduled[:limit],
        "markdown": markdown,
        "message": _build_message(summary),
    }


def render_schedule_suggestions(
    *,
    generated_at: str,
    suggestions: list[dict],
    unscheduled: list[dict],
    summary: dict,
) -> str:
    """Render a human-readable schedule suggestion report."""
    lines = [
        "# Task Schedule Suggestions",
        "",
        f"- 生成时间：{generated_at}",
        (
            f"- 候选任务：{summary['candidate_count']}"
            f" | 已排入：{summary['scheduled_count']}"
            f" | 未排入：{summary['unscheduled_count']}"
        ),
        "",
        "## Schedule Suggestions",
        "",
    ]
    if suggestions:
        for item in suggestions:
            line = (
                f"- [{item['priority']}] {item['title']} | {item['window_label']}"
                f" | {item['suggested_start_at']} -> {item['suggested_end_at']}"
                f" | 预计 {item['estimated_minutes']} 分钟"
            )
            if item.get("due_date"):
                line += f" | 截止 {item['due_date']}"
            line += f" | {item['reason']}"
            lines.append(line)
    else:
        lines.append("- 当前没有可落入空档的任务建议。")

    lines.extend(["", "## Unscheduled", ""])
    if unscheduled:
        for item in unscheduled:
            line = f"- [{item['priority']}] {item['title']} | 预计 {item['estimated_minutes']} 分钟 | {item['reason']}"
            if item.get("due_date"):
                line += f" | 截止 {item['due_date']}"
            lines.append(line)
    else:
        lines.append("- 当前没有未排入的候选任务。")
    return "\n".join(lines).strip() + "\n"


def _load_candidates(
    db_path: str,
    *,
    tasks: list[dict] | None,
    today_iso: str,
    limit: int,
) -> list[dict]:
    source_tasks = tasks if tasks is not None else list_tasks(db_path, include_done=False, limit=limit)
    candidates: list[dict] = []
    for task in source_tasks:
        if task.get("status") in {"done", "cancelled"}:
            continue
        if task.get("snooze_until") and str(task["snooze_until"]) > today_iso:
            continue
        blocker_summary = summarize_task_blockers(db_path, task["id"])
        if blocker_summary["is_blocked"]:
            continue
        estimated_minutes = max(int(task.get("estimated_minutes") or 0), 0) or DEFAULT_ESTIMATED_MINUTES
        score, reason_codes = _score_task(task, today_iso=today_iso)
        candidates.append(
            {
                **task,
                "estimated_minutes": estimated_minutes,
                "score": score,
                "reason_codes": reason_codes,
            }
        )
    candidates.sort(
        key=lambda item: (
            -item["score"],
            0 if item.get("due_date") else 1,
            str(item.get("due_date", "") or ""),
            str(item.get("title", "") or ""),
        )
    )
    return candidates


def _score_task(task: dict, *, today_iso: str) -> tuple[int, list[str]]:
    score = PRIORITY_SCORES.get(str(task.get("priority", "") or "P2"), 20)
    reason_codes: list[str] = []
    priority = str(task.get("priority", "") or "P2")
    if priority in {"P0", "P1"}:
        reason_codes.append("priority_boost")
    due_date = str(task.get("due_date", "") or "")
    if due_date:
        if due_date <= today_iso:
            score += 140
            reason_codes.append("due_today")
        else:
            due_gap = (datetime.fromisoformat(due_date).date() - datetime.fromisoformat(today_iso).date()).days
            if due_gap <= 2:
                score += 90
                reason_codes.append("due_soon")
            elif due_gap <= 7:
                score += 40
                reason_codes.append("due_this_week")
    if str(task.get("status", "") or "") == "in_progress":
        score += 20
        reason_codes.append("already_started")
    if not reason_codes:
        reason_codes.append("backlog_fit")
    return score, reason_codes


def _normalize_windows(free_windows: list[dict]) -> list[dict]:
    windows: list[dict] = []
    for raw in free_windows:
        start_at = datetime.fromisoformat(str(raw["start_at"]))
        end_at = datetime.fromisoformat(str(raw["end_at"]))
        if end_at <= start_at:
            continue
        duration_minutes = int((end_at - start_at).total_seconds() // 60)
        if duration_minutes <= 0:
            continue
        windows.append(
            {
                "start_at": start_at,
                "end_at": end_at,
                "duration_minutes": duration_minutes,
                "label": str(raw.get("label", "") or f"{start_at.strftime('%H:%M')} - {end_at.strftime('%H:%M')}"),
            }
        )
    windows.sort(key=lambda item: item["start_at"])
    return windows


def _find_fit_window(windows: list[dict], *, required_minutes: int) -> dict | None:
    for window in windows:
        if window["duration_minutes"] >= required_minutes:
            return window
    return None


def _build_reason(reason_codes: list[str], *, due_date: str) -> str:
    parts: list[str] = []
    if "due_today" in reason_codes:
        parts.append("今天或已经到期，应该优先占住最近空档")
    elif "due_soon" in reason_codes:
        parts.append("截止日很近，建议提前锁定时间")
    elif "due_this_week" in reason_codes:
        parts.append("本周内到期，适合尽早安排")
    if "priority_boost" in reason_codes:
        parts.append("优先级高")
    if "already_started" in reason_codes:
        parts.append("已在进行中，切换成本更低")
    if not parts:
        parts.append("可作为补位任务填入当前空档")
    if due_date and "due_today" not in reason_codes:
        parts.append(f"截止 {due_date}")
    return "，".join(parts) + "。"


def _build_message(summary: dict) -> str:
    if summary["scheduled_count"] == 0:
        return "当前没有可落入空档的任务建议。"
    if summary["unscheduled_count"] > 0:
        return f"已给出 {summary['scheduled_count']} 条排程建议，仍有 {summary['unscheduled_count']} 个任务缺少足够长的空档。"
    return f"已给出 {summary['scheduled_count']} 条排程建议，可直接用于 TaskForge 今日排程。"
