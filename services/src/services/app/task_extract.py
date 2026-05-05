"""Task extraction helpers for TaskForge MVP."""

from __future__ import annotations

from services.taskforge.store import create_task


EXPLICIT_ACTION_FIELDS = ("follow_up", "follow_ups", "action_hint", "action_items", "tasks")
AUTO_TASK_CATEGORIES = {"technology", "finance"}


def build_task_candidates(
    briefing_items: list[dict],
    *,
    min_score: int = 85,
    max_tasks: int = 5,
    default_priority: str = "P2",
) -> list[dict]:
    """Convert briefing items into task candidates."""
    candidates: list[dict] = []
    seen_titles: set[str] = set()
    for item in briefing_items:
        explicit_candidates = _extract_explicit_candidates(item, default_priority=default_priority)
        for candidate in explicit_candidates:
            if _append_candidate(candidates, seen_titles, candidate, max_tasks=max_tasks):
                continue
        if len(candidates) >= max_tasks:
            break
        if explicit_candidates:
            continue
        auto_candidate = _build_auto_candidate(
            item,
            min_score=min_score,
            default_priority=default_priority,
        )
        if auto_candidate is None:
            continue
        _append_candidate(candidates, seen_titles, auto_candidate, max_tasks=max_tasks)
        if len(candidates) >= max_tasks:
            break
    return candidates


def execute(
    db_path: str,
    briefing_items: list[dict],
    *,
    min_score: int = 85,
    max_tasks: int = 5,
    default_priority: str = "P2",
) -> list[dict]:
    """Extract and persist tasks from briefing items."""
    candidates = build_task_candidates(
        briefing_items,
        min_score=min_score,
        max_tasks=max_tasks,
        default_priority=default_priority,
    )
    return [
        create_task(
            db_path,
            title=candidate["title"],
            description=candidate.get("description", ""),
            priority=candidate.get("priority", default_priority),
            due_date=candidate.get("due_date"),
            source_type=candidate.get("source_type", "briefing"),
            source_ref=candidate.get("source_ref", ""),
            dedupe_key=candidate.get("dedupe_key", ""),
        )
        for candidate in candidates
    ]


def _append_candidate(
    candidates: list[dict],
    seen_titles: set[str],
    candidate: dict,
    *,
    max_tasks: int,
) -> bool:
    if len(candidates) >= max_tasks:
        return False
    title = str(candidate.get("title", "") or "").strip()
    if not title:
        return False
    dedup_key = title.casefold()
    if dedup_key in seen_titles:
        return False
    seen_titles.add(dedup_key)
    candidates.append(candidate)
    return True


def _extract_explicit_candidates(item: dict, *, default_priority: str) -> list[dict]:
    candidates: list[dict] = []
    for field in EXPLICIT_ACTION_FIELDS:
        value = item.get(field)
        if not value:
            continue
        values = value if isinstance(value, list) else [value]
        for entry in values:
            normalized = _normalize_explicit_candidate(
                entry,
                item=item,
                default_priority=default_priority,
            )
            if normalized is not None:
                candidates.append(normalized)
    return candidates


def _normalize_explicit_candidate(
    entry: object,
    *,
    item: dict,
    default_priority: str,
) -> dict | None:
    if isinstance(entry, str):
        title = entry.strip()
        if not title:
            return None
        return {
            "title": title,
            "description": _build_description(item),
            "priority": _priority_for_item(item, default_priority),
            "source_type": "briefing",
            "source_ref": _source_ref_for_item(item),
            "dedupe_key": _dedupe_key_for_item(item, title=title),
        }
    if isinstance(entry, dict):
        title = str(entry.get("title", "") or "").strip()
        if not title:
            return None
        return {
            "title": title,
            "description": str(entry.get("description", "") or "").strip() or _build_description(item),
            "priority": str(entry.get("priority", "") or _priority_for_item(item, default_priority)),
            "due_date": str(entry.get("due_date", "") or "").strip(),
            "source_type": "briefing",
            "source_ref": _source_ref_for_item(item),
            "dedupe_key": str(entry.get("dedupe_key", "") or _dedupe_key_for_item(item, title=title)),
        }
    return None


def _build_auto_candidate(item: dict, *, min_score: int, default_priority: str) -> dict | None:
    score = int(item.get("score", 0) or 0)
    category = str(item.get("ai_category", "") or "").strip().lower()
    is_urgent = bool(item.get("is_urgent", False))
    title = str(item.get("event_title") or item.get("title") or "").strip()
    if not title:
        return None
    if not is_urgent and score < min_score:
        return None
    if not is_urgent and category not in AUTO_TASK_CATEGORIES:
        return None

    prefix = "尽快跟进" if is_urgent else "调研"
    return {
        "title": f"{prefix}：{title}",
        "description": _build_description(item),
        "priority": _priority_for_item(item, default_priority),
        "source_type": "briefing",
        "source_ref": _source_ref_for_item(item),
        "dedupe_key": _dedupe_key_for_item(item, title=f"{prefix}：{title}"),
    }


def _build_description(item: dict) -> str:
    parts: list[str] = []
    summary = str(item.get("summary", "") or "").strip()
    incremental_note = str(item.get("incremental_note", "") or "").strip()
    source = str(item.get("source", "") or "").strip()
    url = str(item.get("url", "") or "").strip()
    if summary:
        parts.append(f"摘要：{summary}")
    if incremental_note:
        parts.append(f"增量：{incremental_note}")
    if source:
        parts.append(f"来源：{source}")
    if url:
        parts.append(f"链接：{url}")
    return "\n".join(parts)


def _priority_for_item(item: dict, default_priority: str) -> str:
    score = int(item.get("score", 0) or 0)
    if bool(item.get("is_urgent", False)) or score >= 95:
        return "P1"
    return default_priority


def _source_ref_for_item(item: dict) -> str:
    return str(
        item.get("event_id")
        or item.get("id")
        or item.get("url")
        or item.get("title")
        or ""
    ).strip()


def _dedupe_key_for_item(item: dict, *, title: str) -> str:
    event_id = str(item.get("event_id", "") or "").strip()
    if event_id:
        return f"briefing:event:{event_id}:{title.casefold()}"
    article_id = str(item.get("id", "") or "").strip()
    if article_id:
        return f"briefing:article:{article_id}:{title.casefold()}"
    url = str(item.get("url", "") or "").strip()
    if url:
        return f"briefing:url:{url}"
    return f"briefing:title:{title.casefold()}"
