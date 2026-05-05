"""Bridge briefing output into attention triage candidates."""

from __future__ import annotations

from datetime import datetime

from services.taskforge.attention_triage import (
    init_attention_triage_tables,
    list_triage_items,
    record_triage_item,
)


MAX_CANDIDATES = 10
CATEGORY_KEYWORDS = ("action", "decision", "deadline")
TITLE_TRIGGER_WORDS = ("发布", "上线", "截止", "漏洞", "cve")
HIGH_URGENCY_TRIGGER_WORDS = ("截止", "漏洞", "cve")
URGENCY_SIGNAL_STRENGTH = {
    "high": 0.9,
    "medium": 0.6,
    "low": 0.3,
}


def extract_action_candidates(briefing_items: list[dict]) -> list[dict]:
    """Extract action candidates from briefing items."""
    candidates: list[dict] = []
    seen_keys: set[str] = set()

    for item in briefing_items:
        if len(candidates) >= MAX_CANDIDATES:
            break
        candidate = _extract_one_candidate(item)
        if candidate is None:
            continue
        dedupe_key = _candidate_dedupe_key(candidate)
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        candidates.append(candidate)
    return candidates


def bridge_to_triage(
    db_path: str,
    candidates: list[dict],
    now: datetime | None = None,
) -> list[dict]:
    """Persist briefing action candidates into the triage store."""
    init_attention_triage_tables(db_path)
    written: list[dict] = []
    cached_by_source_ref: dict[str, dict] = {}

    for candidate in candidates:
        normalized = _normalize_candidate(candidate)
        source_ref = normalized["source_ref"]
        if source_ref:
            existing = cached_by_source_ref.get(source_ref) or _find_existing_briefing_triage(db_path, source_ref)
            if existing is not None:
                cached_by_source_ref[source_ref] = existing
                written.append(existing)
                continue

        recorded = record_triage_item(
            db_path,
            source_type="briefing",
            title=normalized["title"],
            snippet=normalized["reason"],
            source_ref=source_ref,
            signal_strength=URGENCY_SIGNAL_STRENGTH[normalized["urgency"]],
            metadata={
                "reason": normalized["reason"],
                "urgency": normalized["urgency"],
                "suggested_priority": normalized["suggested_priority"],
            },
            now=now,
        )
        if source_ref:
            cached_by_source_ref[source_ref] = recorded
        written.append(recorded)
    return written


def _extract_one_candidate(item: dict) -> dict | None:
    title = str(item.get("event_title") or item.get("title") or "").strip()
    if not title:
        return None

    score = _normalize_score(item.get("score", 0))
    category_value = _normalize_category(item.get("category") or item.get("ai_category"))
    trigger_word = _find_title_trigger(title)

    reason = ""
    urgency = "medium"
    if score >= 8 and any(keyword in category_value for keyword in CATEGORY_KEYWORDS):
        matched = next(keyword for keyword in CATEGORY_KEYWORDS if keyword in category_value)
        reason = f"分数 {score:g} 且分类包含 {matched} 关键词"
    elif trigger_word:
        reason = f"标题命中触发词：{trigger_word}"
        if trigger_word in HIGH_URGENCY_TRIGGER_WORDS:
            urgency = "high"
    else:
        return None

    if score >= 9.5:
        urgency = "high"

    return {
        "title": title,
        "reason": reason,
        "urgency": urgency,
        "source_ref": _source_ref_for_item(item),
        "suggested_priority": "P1" if urgency == "high" else "P2",
    }


def _normalize_candidate(candidate: dict) -> dict:
    title = str(candidate.get("title", "") or "").strip()
    if not title:
        raise ValueError("candidate title 不能为空")

    urgency = str(candidate.get("urgency", "medium") or "medium").strip().lower()
    if urgency not in URGENCY_SIGNAL_STRENGTH:
        urgency = "medium"

    suggested_priority = str(candidate.get("suggested_priority", "") or "").strip() or (
        "P1" if urgency == "high" else "P2"
    )
    return {
        "title": title,
        "reason": str(candidate.get("reason", "") or "").strip(),
        "urgency": urgency,
        "source_ref": str(candidate.get("source_ref", "") or "").strip(),
        "suggested_priority": suggested_priority,
    }


def _candidate_dedupe_key(candidate: dict) -> str:
    source_ref = str(candidate.get("source_ref", "") or "").strip()
    if source_ref:
        return f"source_ref:{source_ref}"
    return f"title:{str(candidate.get('title', '') or '').strip().casefold()}"


def _normalize_score(value: object) -> float:
    try:
        score = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if score > 10:
        return score / 10.0
    return score


def _normalize_category(value: object) -> str:
    if isinstance(value, (list, tuple, set)):
        text = " ".join(str(item or "").strip().lower() for item in value if str(item or "").strip())
    else:
        text = str(value or "").strip().lower()
    return text


def _find_title_trigger(title: str) -> str:
    lowered = title.casefold()
    matches: list[tuple[int, str]] = []
    for word in TITLE_TRIGGER_WORDS:
        index = lowered.find(word.casefold())
        if index >= 0:
            matches.append((index, word))
    if not matches:
        return ""
    matches.sort(key=lambda item: item[0])
    return matches[0][1]


def _source_ref_for_item(item: dict) -> str:
    return str(
        item.get("event_id")
        or item.get("id")
        or item.get("url")
        or item.get("title")
        or ""
    ).strip()


def _find_existing_briefing_triage(db_path: str, source_ref: str) -> dict | None:
    for item in list_triage_items(db_path, source_type="briefing", limit=10_000):
        if item["source_ref"] == source_ref:
            return item
    return None
