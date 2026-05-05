"""Read-only closeout bundle for the Wave 3 topic research chain."""

from __future__ import annotations

from datetime import datetime

from services.app.topic_research.storage import (
    fetch_kb_candidates,
    fetch_research_findings,
    fetch_research_history,
    fetch_research_run_detail,
    fetch_topic_watchlists,
)


def build_topic_research_closeout_bundle(
    db_path: str,
    *,
    run_id: str = "",
    watchlist_set: str = "default",
    min_task_score: int = 80,
    preview_limit: int = 5,
    history_limit: int = 5,
) -> dict:
    normalized_watchlist_set = str(watchlist_set or "default").strip() or "default"
    normalized_history_limit = max(int(history_limit or 5), 1)
    recent_runs = fetch_research_history(db_path, limit=normalized_history_limit)
    latest_manual_run = _first_or_none(
        fetch_research_history(
            db_path,
            limit=1,
            run_type="manual_topic_research",
        )
    )
    monthly_runs = fetch_research_history(
        db_path,
        limit=normalized_history_limit,
        run_type="monthly_topic_landscape",
        watchlist_set=normalized_watchlist_set,
    )
    latest_monthly_run = _first_or_none(monthly_runs)
    selected_run_id = (
        str(run_id or "").strip()
        or str((latest_monthly_run or {}).get("run_id", "") or "").strip()
        or str((latest_manual_run or {}).get("run_id", "") or "").strip()
    )
    selected_run = fetch_research_run_detail(db_path, selected_run_id) if selected_run_id else None
    selected_findings = fetch_research_findings(db_path, run_id=selected_run_id, limit=100) if selected_run_id else []
    selected_candidates = fetch_kb_candidates(db_path, run_id=selected_run_id, limit=100) if selected_run_id else []
    watchlist_items = fetch_topic_watchlists(
        db_path,
        watchlist_set=normalized_watchlist_set,
        enabled_only=True,
        limit=50,
    )
    selected_run_payload = None
    if selected_run:
        selected_run_payload = dict(selected_run)
        selected_run_payload["findings"] = list(selected_findings)
        selected_run_payload["kb_candidates"] = list(selected_candidates)

    return {
        "status": "ok",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "selected_run": selected_run_payload,
        "latest_manual_run": latest_manual_run,
        "latest_monthly_run": latest_monthly_run,
        "recent_runs": {
            "count": len(recent_runs),
            "items": list(recent_runs),
        },
        "watchlist": {
            "watchlist_set": normalized_watchlist_set,
            "count": len(watchlist_items),
            "items": list(watchlist_items),
        },
        "kb_candidates": {
            "count": len(selected_candidates),
            "status_counts": _summarize_candidate_statuses(selected_candidates),
            "items": list(selected_candidates),
        },
        "taskforge_preview": _build_taskforge_preview(
            db_path,
            run_id=selected_run_id,
            min_task_score=min_task_score,
            preview_limit=preview_limit,
        ),
        "monthly_replay": {
            "count": len(monthly_runs),
            "items": [_build_monthly_replay_item(item) for item in monthly_runs],
        },
    }


def _build_taskforge_preview(
    db_path: str,
    *,
    run_id: str,
    min_task_score: int,
    preview_limit: int,
) -> dict:
    from services.app.task_topic_research_intake import preview_topic_research_inbox_items

    normalized_run_id = str(run_id or "").strip()
    if not normalized_run_id:
        return {
            "status": "skipped",
            "mode": "preview",
            "reason": "run_id_required",
            "summary": {"selected_count": 0},
            "items": [],
        }
    payload = preview_topic_research_inbox_items(
        db_path,
        run_id=normalized_run_id,
        min_score=max(int(min_task_score or 0), 0),
        limit=max(int(preview_limit or 5), 1),
    )
    return {
        "status": "ok",
        "mode": "preview",
        **payload,
    }


def _build_monthly_replay_item(item: dict) -> dict:
    return {
        "run_id": str(item.get("run_id", "") or ""),
        "topic": str(item.get("topic", "") or ""),
        "watchlist_set": str(item.get("watchlist_set", "") or ""),
        "locale": str(item.get("locale", "") or ""),
        "window_days": int(item.get("window_days", 30) or 30),
        "status": str(item.get("status", "") or ""),
        "finding_count": int(item.get("finding_count", 0) or 0),
        "kb_candidate_count": int(item.get("kb_candidate_count", 0) or 0),
        "source_run_ids": list(item.get("source_run_ids", []) or []),
        "replay_key": _build_replay_key(item),
    }


def _build_replay_key(item: dict) -> str:
    watchlist_set = str(item.get("watchlist_set", "") or "default").strip() or "default"
    locale = str(item.get("locale", "") or "dual").strip() or "dual"
    window_days = int(item.get("window_days", 30) or 30)
    return f"{watchlist_set}:{locale}:{window_days}"


def _summarize_candidate_statuses(items: list[dict]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for item in items:
        status = str(item.get("status", "unknown") or "unknown").strip() or "unknown"
        summary[status] = int(summary.get(status, 0) or 0) + 1
    return summary


def _first_or_none(items: list[dict]) -> dict | None:
    return dict(items[0]) if items else None
