"""Deterministic post-publish archival decisions for daily briefing."""

from __future__ import annotations

from dataclasses import dataclass
import re


WORD_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]+")


@dataclass
class ArchiveDecision:
    """Decision for one original candidate article."""

    article_id: str
    decision: str
    archive_reason: str
    score: int
    ai_category: str
    representative_id: str | None = None


def decide_archives(
    scored_articles: list[dict],
    articles_by_id: dict[str, dict],
    candidate_article_ids: list[str],
    archival_config: dict | None,
) -> dict:
    """Classify daily-briefing candidates into dismissed/archived/promote_candidate."""
    config = archival_config or {}
    auto_threshold = int(config.get("score_auto_archive", 80))
    core_threshold = int(config.get("score_core_domain_archive", 70))
    promote_threshold = int(config.get("score_promote_candidate", 90))

    decisions: list[ArchiveDecision] = []
    exports: list[dict] = []
    covered_ids: set[str] = set()

    for article in scored_articles:
        article_id = str(article.get("id", "")).strip()
        if not article_id or article_id not in articles_by_id:
            continue

        source_article = articles_by_id[article_id]
        merged_ids = _merged_ids(article, source_article)
        covered_ids.update(merged_ids)

        score = _score(article)
        category = str(article.get("ai_category", "")).strip()
        is_core = _is_core_domain(category, config)
        is_blocked = _is_non_archive_category(category, config)

        if is_blocked:
            decision = "dismissed"
            reason = "non_archive_category"
        elif score >= promote_threshold and is_core:
            decision = "promote_candidate"
            reason = _archive_reason(score, merged_ids, high_score=True)
        elif score >= auto_threshold:
            decision = "archived"
            reason = _archive_reason(score, merged_ids, high_score=True)
        elif score >= core_threshold and is_core:
            decision = "archived"
            reason = _archive_reason(score, merged_ids, high_score=False)
        else:
            decision = "dismissed"
            reason = "score_below_archive_threshold"

        decisions.append(
            ArchiveDecision(
                article_id=article_id,
                decision=decision,
                archive_reason=reason,
                score=score,
                ai_category=category,
            )
        )

        for merged_id in merged_ids:
            if merged_id == article_id:
                continue
            decisions.append(
                ArchiveDecision(
                    article_id=merged_id,
                    decision="dismissed",
                    archive_reason="merged_into_representative",
                    score=score,
                    ai_category=category,
                    representative_id=article_id,
                )
            )

        if decision in {"archived", "promote_candidate"}:
            exports.append(
                {
                    "article_id": article_id,
                    "title": article.get("title") or source_article.get("title", ""),
                    "url": article.get("url") or source_article.get("url", ""),
                    "source": article.get("source") or source_article.get("source", ""),
                    "published_at": str(article.get("published") or source_article.get("published", "")),
                    "score": score,
                    "ai_category": category,
                    "summary": str(article.get("summary", "")).strip(),
                    "content": source_article.get("content", ""),
                    "tags": _build_tags(category),
                    "archive_reason": reason,
                    "promotion_status": decision,
                    "merged_ids": merged_ids,
                }
            )

    for candidate_id in candidate_article_ids:
        if candidate_id in covered_ids:
            continue
        candidate = articles_by_id.get(candidate_id, {})
        decisions.append(
            ArchiveDecision(
                article_id=candidate_id,
                decision="dismissed",
                archive_reason="not_selected_for_briefing",
                score=0,
                ai_category=str(candidate.get("category", "")).strip(),
            )
        )

    return {
        "decisions": [
            {
                "article_id": item.article_id,
                "decision": item.decision,
                "archive_reason": item.archive_reason,
                "score": item.score,
                "ai_category": item.ai_category,
                "representative_id": item.representative_id,
            }
            for item in decisions
        ],
        "exports": exports,
    }


def _score(article: dict) -> int:
    try:
        return int(article.get("score", 0))
    except (TypeError, ValueError):
        return 0


def _merged_ids(scored_article: dict, source_article: dict) -> list[str]:
    merged_ids = (
        scored_article.get("merged_ids")
        or source_article.get("merged_ids")
        or [scored_article.get("id") or source_article.get("id")]
    )
    return [str(item) for item in merged_ids if str(item).strip()]


def _is_core_domain(category: str, config: dict) -> bool:
    normalized = _normalize(category)
    keywords = [_normalize(item) for item in config.get("core_domain_keywords", [])]
    return any(keyword and keyword in normalized for keyword in keywords)


def _is_non_archive_category(category: str, config: dict) -> bool:
    normalized = _normalize(category)
    keywords = [_normalize(item) for item in config.get("non_archive_keywords", [])]
    return any(keyword and keyword in normalized for keyword in keywords)


def _archive_reason(score: int, merged_ids: list[str], high_score: bool) -> str:
    if len(merged_ids) > 1:
        return "best_of_event_cluster"
    if high_score:
        return "high_score"
    return "core_domain_signal"


def _build_tags(category: str) -> list[str]:
    normalized = _normalize(category)
    tags: list[str] = []
    if any(keyword in normalized for keyword in ("ai", "agent", "llm", "人工智能")):
        tags.extend(["ai"])
    if any(keyword in normalized for keyword in ("infra", "基础设施")):
        tags.extend(["infra"])
    if "知识" in normalized:
        tags.extend(["knowledge"])
    if any(keyword in normalized for keyword in ("金融", "finance")):
        tags.extend(["finance"])
    if any(keyword in normalized for keyword in ("世界", "宏观", "地缘")):
        tags.extend(["world"])
    if any(keyword in normalized for keyword in ("安全", "security")):
        tags.extend(["security"])
    if any(keyword in normalized for keyword in ("科技", "tech")):
        tags.extend(["tech"])
    if not tags and category.strip():
        words = WORD_RE.findall(category)
        if words:
            tags.append(words[0].lower())
    tags.append("daily-briefing")
    return sorted(set(tags))


def _normalize(value: str) -> str:
    return str(value or "").strip().lower()
