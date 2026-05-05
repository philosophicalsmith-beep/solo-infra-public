"""Classification helpers for world intelligence V1."""

from __future__ import annotations

from typing import Any

from services.app.world_intelligence_config import CATEGORY_KEYWORDS, MAIN_CATEGORIES, TAG_KEYWORDS
from services.app.world_intelligence_inference import default_world_intelligence_classification
from services.app.world_intelligence_models import normalize_text, normalize_title


_CANONICAL_CATEGORY_ALIASES = {
    # 中文别名
    "事故": "社会",
    "灾害": "社会",
    "公共卫生": "社会",
    "公共安全": "社会",
    "法律": "政治",
    "司法": "政治",
    "政策": "政治",
    "军事冲突": "军事",
    "财经": "经济",
    "国际政治": "国际",
    "文化娱乐": "文化",
    # 英文别名 — LLM 可能返回英文类别
    "politics": "政治",
    "political": "政治",
    "government": "政治",
    "international": "国际",
    "foreign affairs": "国际",
    "diplomacy": "国际",
    "military": "军事",
    "defense": "军事",
    "defence": "军事",
    "conflict": "军事",
    "war": "军事",
    "economy": "经济",
    "economics": "经济",
    "economic": "经济",
    "finance": "经济",
    "financial": "经济",
    "business": "经济",
    "market": "经济",
    "technology": "科技",
    "tech": "科技",
    "science": "科技",
    "society": "社会",
    "social": "社会",
    "health": "社会",
    "public safety": "社会",
    "crime": "社会",
    "disaster": "社会",
    "culture": "文化",
    "cultural": "文化",
    "entertainment": "娱乐",
    "showbiz": "娱乐",
    "celebrity": "娱乐",
    "sports": "体育",
    "sport": "体育",
    "athletics": "体育",
    "law": "政治",
}


def normalize_world_intel_main_category(value: Any) -> str:
    return _normalize_main_category(value)


def classify_world_intel_event(event: dict[str, Any], *, classify_fn=None) -> dict[str, Any]:
    if classify_fn is not None:
        result = dict(classify_fn(event))
        return _normalize_classification_result(event, result, source="model")
    rule_result = _classify_with_rules(event)
    inferred = default_world_intelligence_classification(
        event=event,
        rule_result=rule_result,
    )
    return _normalize_classification_result(event, inferred, source=str(inferred.get("classification_source") or "rules"))


def classify_world_intel_event_rules_only(event: dict[str, Any]) -> dict[str, Any]:
    rule_result = _classify_with_rules(event)
    return _normalize_classification_result(event, rule_result, source="rules")


def _classify_with_rules(event: dict[str, Any]) -> dict[str, Any]:
    text = " ".join(
        [
            normalize_title(event.get("title_original")),
            normalize_title(event.get("snippet_original")),
        ]
    )
    best_category = MAIN_CATEGORIES[0]
    best_score = 0
    second_score = 0
    for category in MAIN_CATEGORIES:
        score = sum(1 for keyword in CATEGORY_KEYWORDS.get(category, ()) if keyword in text)
        if score > best_score:
            second_score = best_score
            best_category = category
            best_score = score
        elif score > second_score:
            second_score = score
    tags = [tag for tag, keywords in TAG_KEYWORDS.items() if any(keyword in text for keyword in keywords)]
    # 分差 ≤ 1 → 分类模糊，低置信度以触发 LLM 升级
    if best_score <= 1 or (best_score - second_score) <= 1:
        confidence = 0.45
    elif best_score >= 3:
        confidence = 0.82
    else:
        confidence = 0.72
    return _normalize_classification_result(
        event,
        {
            "main_category": best_category,
            "topic_tags": tags[:3] or [best_category],
            "classification_confidence": confidence,
        },
        source="rules",
    )


def _normalize_classification_result(event: dict[str, Any], result: dict[str, Any], *, source: str) -> dict[str, Any]:
    raw_category = normalize_text(result.get("main_category"))
    normalized_category = _normalize_main_category(result.get("main_category"))
    tags = [normalize_text(item) for item in list(result.get("topic_tags") or []) if normalize_text(item)]
    if raw_category != normalized_category and normalized_category not in tags:
        tags = [normalized_category] + tags
    if not tags:
        tags = [normalized_category]
    title_cn = normalize_text(result.get("title_cn") or event.get("title_original"))
    return {
        "main_category": normalized_category,
        "topic_tags": tags[:3],
        "classification_confidence": float(result.get("classification_confidence") or 0),
        "classification_source": str(result.get("classification_source") or source),
        "title_cn": title_cn,
        "summary_cn": normalize_text(result.get("summary_cn") or event.get("snippet_original") or event.get("title_original")),
    }


def _normalize_main_category(value: Any) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return "国际"
    if normalized in MAIN_CATEGORIES:
        return normalized
    alias = _CANONICAL_CATEGORY_ALIASES.get(normalized) or _CANONICAL_CATEGORY_ALIASES.get(normalized.lower())
    if alias:
        return alias
    return "国际"
