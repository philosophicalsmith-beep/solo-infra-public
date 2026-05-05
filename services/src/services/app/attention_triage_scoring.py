"""Deterministic scoring for attention triage candidates."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml


KEYWORD_MATCH_WEIGHT = 0.4
RECENCY_WEIGHT = 0.2
SOURCE_RELIABILITY_WEIGHT = 0.2
ACTIONABILITY_WEIGHT = 0.2

SOURCE_RELIABILITY_SCORES = {
    "briefing": 0.9,
    "email": 0.65,
    "telegram": 0.55,
    "manual": 0.0,
}

ACTIONABLE_KEYWORDS = (
    "发布",
    "上线",
    "截止",
    "漏洞",
    "cve",
    "修复",
    "跟进",
    "确认",
    "决定",
    "安排",
    "提醒",
    "检查",
    "处理",
    "升级",
    "deadline",
    "due",
)


def score_triage_items(items: list[dict], interests_path: str) -> list[dict]:
    """Score attention triage items against the user's interests profile."""
    profile = _load_interests_profile(interests_path)
    reference_now = _build_reference_now(items)
    scored: list[dict] = []

    for item in items:
        payload = dict(item)
        keyword_match = _score_keyword_match(payload, profile)
        recency = _score_recency(payload, reference_now)
        source_reliability = _score_source_reliability(payload)
        actionability = _score_actionability(payload)
        signal_strength = (
            keyword_match * KEYWORD_MATCH_WEIGHT
            + recency * RECENCY_WEIGHT
            + source_reliability * SOURCE_RELIABILITY_WEIGHT
            + actionability * ACTIONABILITY_WEIGHT
        )
        payload["signal_strength"] = round(min(max(signal_strength, 0.0), 1.0), 4)
        scored.append(payload)
    return scored


def auto_decide_obvious(
    items: list[dict],
    promote_threshold: float = 0.8,
    discard_threshold: float = 0.2,
) -> list[dict]:
    """Auto-decide clearly high or low scoring items."""
    decided: list[dict] = []
    normalized_promote = _clamp_score(promote_threshold)
    normalized_discard = _clamp_score(discard_threshold)

    for item in items:
        payload = dict(item)
        current_decision = str(payload.get("decision", "pending") or "pending").strip().lower()
        if current_decision not in {"pending", "promote", "park", "discard"}:
            current_decision = "pending"

        if current_decision == "pending":
            signal_strength = _clamp_score(payload.get("signal_strength", 0.0))
            if signal_strength >= normalized_promote:
                payload["decision"] = "promote"
            elif signal_strength <= normalized_discard:
                payload["decision"] = "discard"
            else:
                payload["decision"] = "pending"
        else:
            payload["decision"] = current_decision
        decided.append(payload)
    return decided


def _load_interests_profile(interests_path: str) -> dict:
    path = Path(interests_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"interests profile 不存在: {path}")
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    domains = payload.get("domains")
    if not isinstance(domains, dict):
        raise ValueError("interests profile 缺少 domains 配置")
    return payload


def _build_reference_now(items: list[dict]) -> datetime:
    timestamps = [_parse_timestamp(item.get("created_at")) for item in items]
    available = [value for value in timestamps if value is not None]
    current_utc = datetime.now(UTC).replace(tzinfo=None)
    if not available:
        return current_utc
    return max(max(available), current_utc)


def _score_keyword_match(item: dict, profile: dict) -> float:
    haystack = _compose_text(item)
    if not haystack:
        return 0.0

    best_score = 0.0
    for domain in profile.get("domains", {}).values():
        if not isinstance(domain, dict):
            continue
        domain_weight = _clamp_score(domain.get("weight", 0.0))
        keywords = domain.get("keywords") or []
        normalized_keywords = [
            str(keyword or "").strip().casefold()
            for keyword in keywords
            if str(keyword or "").strip()
        ]
        if not normalized_keywords:
            continue

        matched = [keyword for keyword in normalized_keywords if keyword in haystack]
        if not matched:
            continue

        match_ratio = len(matched) / len(normalized_keywords)
        domain_score = min(domain_weight + match_ratio * 0.35, 1.0)
        best_score = max(best_score, domain_score)
    return best_score


def _score_recency(item: dict, reference_now: datetime) -> float:
    created_at = _parse_timestamp(item.get("created_at"))
    if created_at is None:
        return 0.5

    age_days = max((reference_now - created_at).total_seconds(), 0.0) / 86400.0
    if age_days <= 1:
        return 1.0
    if age_days <= 7:
        return 0.8
    if age_days <= 30:
        return 0.45
    return 0.1


def _score_source_reliability(item: dict) -> float:
    source_type = str(item.get("source_type", "") or "").strip().lower()
    return SOURCE_RELIABILITY_SCORES.get(source_type, 0.3)


def _score_actionability(item: dict) -> float:
    haystack = _compose_text(item)
    if not haystack:
        return 0.0

    matches = [keyword for keyword in ACTIONABLE_KEYWORDS if keyword.casefold() in haystack]
    if not matches:
        return 0.0
    return min(0.4 + len(matches) * 0.25, 1.0)


def _compose_text(item: dict) -> str:
    fields = (
        item.get("title"),
        item.get("snippet"),
        item.get("summary"),
        item.get("reason"),
    )
    parts = [str(value or "").strip() for value in fields if str(value or "").strip()]
    return " ".join(parts).casefold()


def _parse_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _clamp_score(value: object) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return min(max(score, 0.0), 1.0)
