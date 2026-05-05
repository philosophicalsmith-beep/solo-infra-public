"""Read-model helpers for knowledge approval summary stats (3.3 extended)."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

from services.app.knowledge.governance_status import effective_governance_status

_GOV_NON_REVIEW = frozenset({"promoted", "held", "rejected"})


def empty_knowledge_review_stats(*, now: datetime | None = None) -> dict:
    current = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    today_str = current.date().isoformat()
    return {
        # legacy fields
        "review_pending_total": 0,
        "review_under_review_total": 0,
        "review_candidate_total": 0,
        "object_total": 0,
        "recent_object_total": 0,
        "formal_object_total": 0,
        "merge_suggestion_total": 0,
        "last_computed_at": current.isoformat(),
        # 3.3 governance breakdown
        "promoted_total": 0,
        "rejected_total": 0,
        "held_total": 0,
        "avg_candidate_age_hours": 0.0,
        # 3.3 daily activity
        "today_date": today_str,
        "today_auto_promoted": 0,
        "today_manual_promoted": 0,
        "today_auto_held": 0,
        "today_manual_held": 0,
    }


def _is_auto_applied(row: dict) -> bool:
    note = str(row.get("review_note") or "").strip()
    return note.startswith("B1 policy auto-applied")


def _is_today(ts: str | None, now: datetime) -> bool:
    """Check if ISO timestamp falls on the same UTC date as now."""
    if not ts or not ts.strip():
        return False
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        utc_date = dt.astimezone(timezone.utc).date()
        now_date = now.astimezone(timezone.utc).date()
        return utc_date == now_date
    except (ValueError, TypeError):
        return False


def build_knowledge_review_stats(
    conn: sqlite3.Connection,
    *,
    now: datetime | None = None,
) -> dict:
    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects' LIMIT 1"
    ).fetchone()
    if table_row is None:
        return empty_knowledge_review_stats(now=now)

    current = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    has_review_cols = any(
        row[1] in ("reviewed_by", "review_note")
        for row in conn.execute("PRAGMA table_info(knowledge_objects)").fetchall()
    )
    has_reviewed_at = any(
        row[1] == "reviewed_at"
        for row in conn.execute("PRAGMA table_info(knowledge_objects)").fetchall()
    )
    has_created_at = any(
        row[1] == "created_at"
        for row in conn.execute("PRAGMA table_info(knowledge_objects)").fetchall()
    )

    col_extra = ""
    if has_review_cols:
        col_extra += ", reviewed_by, review_note"
    if has_reviewed_at:
        col_extra += ", reviewed_at"

    rows = conn.execute(
        f"""
        SELECT governance_status, status, authority_level, created_at, updated_at{col_extra}
        FROM knowledge_objects
        """
    ).fetchall()

    stats = empty_knowledge_review_stats(now=current)
    candidate_total = 0
    under_review_total = 0
    object_total = 0
    formal_object_total = 0
    promoted_total = 0
    rejected_total = 0
    held_total = 0
    candidate_age_sum_h = 0.0
    candidate_count = 0
    today_auto_promoted = 0
    today_manual_promoted = 0
    today_auto_held = 0
    today_manual_held = 0

    for row in rows:
        item = dict(row)
        object_total += 1
        authority_level = str(item.get("authority_level") or "").strip()
        gs = effective_governance_status(item)

        if gs == "promoted":
            promoted_total += 1
        elif gs == "held":
            held_total += 1
        elif gs == "rejected":
            rejected_total += 1

        if authority_level == "formal":
            formal_object_total += 1
            continue

        if gs == "candidate":
            candidate_total += 1
        elif gs == "under_review":
            under_review_total += 1

        # Candidate age (only for governance_status=candidate KOs)
        if gs == "candidate" and has_created_at:
            created_str = str(item.get("created_at") or "").strip()
            if created_str:
                try:
                    created = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                    candidate_age_sum_h += (current - created).total_seconds() / 3600.0
                    candidate_count += 1
                except (ValueError, TypeError):
                    pass

    # Daily activity — use reviewed_at as primary date. Only fallback to
    # updated_at when the whole table lacks the reviewed_at column; empty values
    # on individual legacy rows should NOT be counted by their updated_at.
    if has_review_cols:
        for row in rows:
            item = dict(row)
            gs = effective_governance_status(item)
            if has_reviewed_at:
                action_ts = str(item.get("reviewed_at") or "").strip()
            else:
                action_ts = str(item.get("updated_at") or "").strip()
            if not _is_today(action_ts, current):
                continue
            auto = _is_auto_applied(item)
            if gs == "promoted":
                if auto:
                    today_auto_promoted += 1
                else:
                    today_manual_promoted += 1
            elif gs == "held":
                if auto:
                    today_auto_held += 1
                else:
                    today_manual_held += 1

    stats.update(
        {
            "review_pending_total": candidate_total + under_review_total,
            "review_under_review_total": under_review_total,
            "review_candidate_total": candidate_total,
            "object_total": object_total,
            "recent_object_total": object_total,
            "formal_object_total": formal_object_total,
            "promoted_total": promoted_total,
            "rejected_total": rejected_total,
            "held_total": held_total,
            "avg_candidate_age_hours": round(candidate_age_sum_h / candidate_count, 1) if candidate_count > 0 else 0.0,
            "today_auto_promoted": today_auto_promoted,
            "today_manual_promoted": today_manual_promoted,
            "today_auto_held": today_auto_held,
            "today_manual_held": today_manual_held,
        }
    )
    return stats
