"""Transcript, evidence, and fallback heuristics for YouTube briefs."""

from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Any

from . import youtube_brief_render as _render


MAX_EVIDENCE_SNIPPETS = 3
MAX_FALLBACK_SENTENCES = 8
SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?])\s+")
LEADING_DIALOGUE_RE = re.compile(r"^(?:[-–—•]+\s*)?(?:\[[^\]]+\]\s*)?")
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}")
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
NON_TAG_CHAR_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff]+")
URL_LIKE_RE = re.compile(r"(?:https?://|www\.|[A-Za-z0-9.-]+\.(?:com|org|net|io|cn))", re.I)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
SPEC_TOKEN_RE = re.compile(r"\b[A-Z]{2,}(?:[-/][A-Z0-9]{1,})+\b|\b(?:ISO|IEC|RFC|IEEE)\s*\d+[A-Z0-9-]*\b")

LOW_SIGNAL_PATTERNS = (
    "okay",
    "yeah",
    "wow",
    "uh",
    "um",
    "hmm",
    "thank you",
    "thanks for watching",
    "subscribe",
)

TECHNICAL_SIGNAL_PATTERNS = (
    "because",
    "means",
    "works",
    "design",
    "mechanism",
    "volume",
    "proof",
    "map",
    "model",
    "system",
    "reason",
    "security",
    "antenna",
    "chip",
    "radio",
    "signal",
)

MECHANISM_SIGNAL_PATTERNS = (
    "because",
    "how",
    "why",
    "works",
    "work",
    "mechanism",
    "design",
    "process",
    "system",
    "signal",
    "antenna",
    "chip",
    "chips",
    "layered",
    "contactless",
    "communication",
    "rfid",
    "magnetic stripe",
    "encrypted",
    "security",
    "reliability",
    "enable",
    "enables",
    "allow",
    "allows",
    "exchange",
    "compares",
    "compare",
    "explains",
    "explains how",
    "energize",
    "convert",
    "create an alternating current",
    "oscillate",
)

COMMON_KEYWORD_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "into",
    "onto",
    "over",
    "under",
    "about",
    "this",
    "that",
    "these",
    "those",
    "your",
    "their",
    "there",
    "here",
    "when",
    "where",
    "which",
    "while",
    "then",
    "than",
    "have",
    "has",
    "had",
    "will",
    "would",
    "could",
    "should",
    "what",
    "why",
    "how",
    "inside",
    "every",
    "video",
    "videos",
    "secret",
    "spy",
    "tech",
    "technology",
    "hidden",
}

NARRATIVE_DRIFT_PATTERNS = (
    "we're going to",
    "we are going to",
    "in this video",
    "in this pair of videos",
    "what we're gonna do",
    "what we're going to do",
    "watch what happens",
    "put them to the test",
    "today's sponsor",
    "sponsor",
    "whenever i'm making one of these videos",
    "i want to use an example",
    "soviet",
    "embassy",
    "ambassador",
)

HARD_EXCLUDE_PATTERNS = (
    "in this pair of videos",
    "today's sponsor",
    "watch what happens",
    "we'll do",
)

EVIDENCE_NARRATIVE_NOISE_PATTERNS = (
    "he managed",
    "she suggested",
    "he suggested",
    "she managed",
    "he tried",
    "she tried",
    "couldn't get",
    "could not get",
    "wanted to create",
    "legend has it",
)

HISTORICAL_BACKGROUND_PATTERNS = (
    "first universal credit card",
    "first magnetic stripe",
    "rolled out",
    "by the end of the decade",
    "brought in",
    "wife",
    "legend has it",
    "in circulation",
    "merchants had agreed",
    "costing the banks",
)

KNOWLEDGE_POINT_NOISE_PATTERNS = (
    "our fellow writer",
    "what we're gonna do",
    "what we are going to do",
    "we're gonna show",
    "we are going to show",
    "run it through here",
    "phone beeps",
    "this process was slow",
    "allowing customers to buy",
    "slashed the time required to process transactions",
)

TIMELY_EVENT_PATTERNS = (
    "announce",
    "announced",
    "announcing",
    "release",
    "released",
    "launch",
    "launched",
    "update",
    "updated",
    "rollout",
    "shipping",
    "publish",
    "published",
    "response",
    "responded",
    "earnings",
    "funding",
    "acquisition",
    "lawsuit",
    "发布",
    "宣布",
    "上线",
    "更新",
    "回应",
    "财报",
    "融资",
    "收购",
)

EVERGREEN_PATTERNS = (
    "workflow",
    "tutorial",
    "guide",
    "framework",
    "how to",
    "best practice",
    "deep dive",
    "原理",
    "教程",
    "方法",
    "框架",
    "工作流",
    "实操",
)

TITLE_ENTITY_RE = re.compile(r"\b[A-Z][A-Za-z0-9.+-]*(?:\s+[A-Z][A-Za-z0-9.+-]*){0,2}\b")
CJK_ENTITY_RE = re.compile(r"[\u4e00-\u9fff]{2,12}")


def sanitize_llm_list(items: list[str], *, limit: int = 5) -> list[str]:
    cleaned: list[str] = []
    for item in items:
        normalized = re.sub(r"\s+", " ", str(item or "").strip()).strip(" -\t")
        if not normalized:
            continue
        if _is_redundant_with_existing(normalized, cleaned):
            continue
        cleaned.append(normalized)
        if len(cleaned) >= limit:
            break
    return cleaned


def _sanitize_summary(
    summary: str,
    core_takeaways: list[str],
    informative_sentences: list[str],
    source_text: str,
) -> str:
    normalized = re.sub(r"\s+", " ", str(summary or "").strip())
    if not normalized:
        return _build_conservative_summary(core_takeaways, informative_sentences)

    if _contains_unsupported_precision(normalized, str(source_text or "").lower()) or _looks_overprecise_summary(normalized):
        rebuilt = _build_conservative_summary(core_takeaways, informative_sentences)
        if rebuilt:
            return rebuilt
    return normalized


def _looks_overprecise_summary(summary: str) -> bool:
    normalized = str(summary or "").strip()
    if len(normalized) < 60:
        return False

    latin_count = len(LATIN_CHAR_RE.findall(normalized))
    detail_score = 0
    detail_score += len(re.findall(r"(?:19|20)\d{2}", normalized)) * 2
    detail_score += len(re.findall(r"\d+(?:\.\d+)?", normalized))
    detail_score += len(re.findall(r"[（(][^）)]*[A-Za-z][^）)]*[）)]", normalized)) * 2
    detail_score += len(re.findall(r"(?:[A-Z]\.){1,}|[A-Z][a-z]{2,}", normalized))
    if latin_count >= 6:
        detail_score += 1
    if latin_count >= 20:
        detail_score += 1

    threshold = 4 if len(normalized) >= 120 else 3
    return detail_score >= threshold


def _build_conservative_summary(core_takeaways: list[str], informative_sentences: list[str]) -> str:
    base_candidates = sanitize_llm_list(core_takeaways, limit=5)
    preferred_candidates = [item for item in base_candidates if not _is_history_heavy_summary_candidate(item)]
    candidates = preferred_candidates[:2] or base_candidates[:2]
    if not candidates:
        base_candidates = sanitize_llm_list(informative_sentences[:5], limit=5)
        preferred_candidates = [item for item in base_candidates if not _is_history_heavy_summary_candidate(item)]
        candidates = preferred_candidates[:2] or base_candidates[:2]
    if not candidates:
        return ""

    compressed = [_compress_summary_candidate(item) for item in candidates]
    summary = "；".join(item.rstrip("。；; ") for item in compressed if str(item or "").strip())
    summary = summary.strip("；; ")
    if not summary:
        return ""
    if not re.search(r"[。！？!?]$", summary):
        summary = f"{summary}。"
    return summary[:220]


def _compress_summary_candidate(text: str) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    if not normalized:
        return ""
    normalized = re.sub(r"[（(][^）)]*(?:[A-Za-z]|\d)[^）)]*[）)]", "", normalized)
    if "，" in normalized:
        head, tail = normalized.split("，", 1)
        tail_latin_count = len(LATIN_CHAR_RE.findall(tail))
        if (
            re.search(r"\d", tail)
            or tail_latin_count >= 4
            or any(token in tail for token in ("缩放因子", "对应", "例如", "比如", "即", "也就是"))
        ):
            normalized = head
    normalized = re.sub(r"\s+", " ", normalized).strip(" ，；;。")
    return normalized


def _is_history_heavy_summary_candidate(text: str) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return True
    lowered = normalized.lower()
    detail_score = 0
    detail_score += len(re.findall(r"(?:19|20)\d{2}", normalized)) * 2
    detail_score += len(re.findall(r"(?:[A-Z]\.){1,}|[A-Z][a-z]{2,}", normalized))
    detail_score += len(re.findall(r"\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b", normalized)) * 2
    if any(token in lowered for token in ("数学家", "作者", "论文", "逆向工程", "发表于", "提出")):
        detail_score += 2
    if any(token in lowered for token in ("de smit", "lenstra", "escher", "drosta")):
        detail_score += 1
    return detail_score >= 3


def _fallback_brief(video: dict[str, Any], reason: str) -> dict[str, Any]:
    transcript_text = str(video.get("transcript_text", "") or "").strip()
    summary_hint = _render.render_fallback_reason_label(reason)
    informative_sentences = _dedupe_sentences(_extract_informative_sentences(video, transcript_text))
    summary = " ".join(informative_sentences[:2])[:600]
    if not summary:
        title = str(video.get("title", "") or "").strip()
        description = str(video.get("description", "") or "").strip()
        base = description[:300] if description else f"该视频主题为：{title}。"
        summary = f"{base} 本文稿为 fallback brief，建议人工复核。"
    core_takeaways = informative_sentences[:3] or [summary]
    knowledge_points = _select_knowledge_points(video, informative_sentences, core_takeaways, summary)
    methods = _guess_methods(video, transcript_text)
    event_signal_summary = _sanitize_event_signal_summary(
        "",
        video,
        informative_sentences,
        knowledge_points,
        summary,
    )
    event_entities = _sanitize_event_entities([], video, informative_sentences)
    time_sensitivity = _coerce_time_sensitivity("", video, informative_sentences, summary)
    return {
        "brief_title": str(video.get("title", "") or "").strip(),
        "one_paragraph_summary": summary or "暂无可提取总结",
        "core_takeaways": core_takeaways[:3],
        "knowledge_points": knowledge_points[:5],
        "methods_or_frameworks": methods,
        "use_cases": _guess_use_cases(video),
        "caveats": [
            f"该文稿使用 fallback brief 生成（原因: {summary_hint}），请优先人工复核。",
            "fallback 产物只保证最低可读性，不代表已达到正式沉淀质量。",
        ],
        "evidence_snippets": informative_sentences[:MAX_EVIDENCE_SNIPPETS] or [summary],
        "learning_value": 70,
        "archive_value": 75,
        "topic_tags": list(video.get("topic_tags", [])),
        "event_signal_summary": event_signal_summary,
        "event_entities": event_entities,
        "time_sensitivity": time_sensitivity,
    }


def _sanitize_event_signal_summary(
    event_signal_summary: str,
    video: dict[str, Any],
    informative_sentences: list[str],
    knowledge_points: list[str],
    summary: str,
) -> str:
    normalized = re.sub(r"\s+", " ", str(event_signal_summary or "").strip())
    if normalized:
        return normalized[:180]

    summary_text = re.sub(r"\s+", " ", str(summary or "").strip())
    if summary_text:
        return summary_text[:180]

    for candidate in informative_sentences + knowledge_points:
        cleaned = re.sub(r"\s+", " ", str(candidate or "").strip())
        if cleaned:
            return cleaned[:180]

    return str(video.get("title", "") or "").strip()[:180]


def _sanitize_event_entities(
    event_entities: list[str],
    video: dict[str, Any],
    informative_sentences: list[str],
) -> list[str]:
    cleaned = sanitize_llm_list(list(event_entities or []), limit=5)
    if cleaned:
        return cleaned

    collected: list[str] = []
    title = str(video.get("title", "") or "").strip()
    channel_name = str(video.get("channel_name", "") or "").strip()
    tag_candidates = [str(tag).strip() for tag in video.get("topic_tags", []) if str(tag).strip()]
    for candidate in [channel_name] + _extract_title_entities(title) + tag_candidates:
        if _is_redundant_with_existing(candidate, collected):
            continue
        collected.append(candidate)
        if len(collected) >= 5:
            return collected

    for sentence in informative_sentences[:4]:
        for candidate in _extract_title_entities(sentence):
            if _is_redundant_with_existing(candidate, collected):
                continue
            collected.append(candidate)
            if len(collected) >= 5:
                return collected
    return collected


def _extract_title_entities(text: str) -> list[str]:
    values: list[str] = []
    for match in TITLE_ENTITY_RE.findall(str(text or "")):
        normalized = match.strip(" -:,.。；;")
        if len(normalized) < 3:
            continue
        if normalized.lower() in COMMON_KEYWORD_STOPWORDS:
            continue
        if _is_redundant_with_existing(normalized, values):
            continue
        values.append(normalized)
    for match in CJK_ENTITY_RE.findall(str(text or "")):
        normalized = match.strip()
        if len(normalized) < 2:
            continue
        if normalized in values:
            continue
        if normalized in {"视频", "方法", "更新", "发布", "能力", "工作流", "模型"}:
            continue
        values.append(normalized)
    return values[:5]


def _coerce_time_sensitivity(
    value: object,
    video: dict[str, Any],
    informative_sentences: list[str],
    summary: str,
) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"breaking", "timely", "evergreen"}:
        return normalized

    combined = "\n".join(
        [
            str(video.get("title", "") or ""),
            str(summary or ""),
            " ".join(informative_sentences[:3]),
            " ".join(str(tag) for tag in video.get("topic_tags", []) if str(tag).strip()),
        ]
    ).lower()

    if any(pattern in combined for pattern in EVERGREEN_PATTERNS):
        return "evergreen"
    if any(pattern in combined for pattern in TIMELY_EVENT_PATTERNS):
        return "timely"
    if any(tag in combined for tag in ("official", "model_release", "research", "news")):
        return "timely"
    return "evergreen"


def _guess_methods(video: dict[str, Any], transcript_text: str) -> list[str]:
    combined = f"{video.get('title', '')}\n{transcript_text}".lower()
    methods: list[str] = []
    if "framework" in combined or "框架" in combined:
        methods.append("视频中包含可复用框架")
    if "step" in combined or "步骤" in combined:
        methods.append("视频中包含分步骤方法")
    if "workflow" in combined or "工作流" in combined:
        methods.append("视频中包含工作流实践")
    if "how " in combined or "how to" in combined or "原理" in combined or "mechanism" in combined:
        methods.append("视频中包含原理解释与推导线索")
    return methods or ["建议围绕标题主题与 transcript 关键句人工复核"]


def _guess_use_cases(video: dict[str, Any]) -> list[str]:
    tags = [str(tag).strip() for tag in video.get("topic_tags", []) if str(tag).strip()]
    if tags:
        return [f"适用于 {tag} 相关主题学习" for tag in tags[:3]]
    return ["适合作为后续知识沉淀候选"]


def _extract_informative_sentences(video: dict[str, Any], transcript_text: str) -> list[str]:
    cleaned_text = _normalize_transcript_for_fallback(transcript_text)
    if not cleaned_text:
        return []

    raw_sentences = [
        LEADING_DIALOGUE_RE.sub("", item.strip()).strip(' "\'')
        for item in SENTENCE_SPLIT_RE.split(cleaned_text)
        if item.strip()
    ]
    if not raw_sentences:
        return []

    keywords = _extract_keywords(
        " ".join(
            [
                str(video.get("title", "") or ""),
                " ".join(str(tag) for tag in video.get("topic_tags", []) if str(tag).strip()),
            ]
        )
    )
    scored: list[tuple[int, int, float, int, str]] = []
    for index, sentence in enumerate(raw_sentences):
        score, topic_hits, mechanism_hits = _score_fallback_sentence(sentence, keywords)
        if score <= 0:
            continue
        topic_priority = 1 if topic_hits > 0 else 0
        mechanism_priority = 1 if mechanism_hits > 0 else 0
        scored.append((mechanism_priority, topic_priority, score, index, sentence))

    if not scored:
        return raw_sentences[:MAX_FALLBACK_SENTENCES]

    selected = sorted(scored, key=lambda item: (-item[0], -item[2], -item[1], item[3]))[:MAX_FALLBACK_SENTENCES]
    return [sentence for _, _, _, _, sentence in selected]


def _select_knowledge_points(
    video: dict[str, Any],
    informative_sentences: list[str],
    core_takeaways: list[str],
    summary: str,
) -> list[str]:
    if not informative_sentences:
        return [summary]

    primary_candidates = informative_sentences[3:] or informative_sentences

    keywords = _extract_keywords(
        " ".join(
            [
                str(video.get("title", "") or ""),
                " ".join(str(tag) for tag in video.get("topic_tags", []) if str(tag).strip()),
            ]
        )
    )

    def _bucket(sentences: list[str]) -> tuple[list[str], list[str], list[str]]:
        strict_matches: list[str] = []
        relaxed_matches: list[str] = []
        non_noise_matches: list[str] = []
        for sentence in sentences:
            lowered = sentence.lower()
            if any(pattern in lowered for pattern in KNOWLEDGE_POINT_NOISE_PATTERNS):
                continue
            if _is_redundant_with_existing(sentence, core_takeaways):
                continue
            score, _, mechanism_hits = _score_fallback_sentence(sentence, keywords)
            if score <= 0:
                continue
            non_noise_matches.append(sentence)
            if mechanism_hits >= 2 or (mechanism_hits >= 1 and score >= 5.0):
                strict_matches.append(sentence)
                continue
            if mechanism_hits >= 1 or score >= 4.5:
                relaxed_matches.append(sentence)
        return strict_matches, relaxed_matches, non_noise_matches

    primary_strict, primary_relaxed, primary_non_noise = _bucket(primary_candidates)
    full_strict, full_relaxed, full_non_noise = _bucket(informative_sentences)

    selected: list[str] = []
    for sentence in primary_strict + primary_relaxed + full_strict + full_relaxed + primary_non_noise + full_non_noise:
        if sentence in selected:
            continue
        selected.append(sentence)
        if len(selected) >= 5:
            break

    if selected:
        return selected

    return []


def _is_redundant_with_existing(candidate: str, existing_sentences: list[str]) -> bool:
    normalized_candidate = candidate.strip().lower()
    if not normalized_candidate:
        return True

    candidate_tokens = _sentence_similarity_tokens(candidate)
    for existing in existing_sentences:
        normalized_existing = str(existing or "").strip().lower()
        if not normalized_existing:
            continue
        if normalized_candidate == normalized_existing:
            return True
        existing_tokens = _sentence_similarity_tokens(existing)
        if not candidate_tokens or not existing_tokens:
            continue
        overlap = len(candidate_tokens & existing_tokens) / min(len(candidate_tokens), len(existing_tokens))
        if overlap >= 0.7:
            return True
    return False


def _dedupe_sentences(sentences: list[str]) -> list[str]:
    unique_sentences: list[str] = []
    for sentence in sentences:
        if _is_redundant_with_existing(sentence, unique_sentences):
            continue
        unique_sentences.append(sentence)
    return unique_sentences


def _sentence_similarity_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in TOKEN_RE.findall(str(text or "").lower()):
        token = match.strip()
        if len(token) < 3:
            continue
        if token in COMMON_KEYWORD_STOPWORDS:
            continue
        tokens.add(token)
    return tokens


def _normalize_transcript_for_fallback(transcript_text: str) -> str:
    lines: list[str] = []
    for raw_line in str(transcript_text or "").splitlines():
        line = LEADING_DIALOGUE_RE.sub("", raw_line.strip())
        if not line:
            continue
        line = re.sub(r"\s+", " ", line)
        lines.append(line)
    normalized = " ".join(lines)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _score_fallback_sentence(sentence: str, keywords: set[str]) -> tuple[float, int, int]:
    text = sentence.strip()
    lowered = text.lower()
    if len(text) < 40:
        return 0.0, 0, 0
    if sum(char.isalnum() for char in text) < 20:
        return 0.0, 0, 0
    if any(pattern in lowered for pattern in LOW_SIGNAL_PATTERNS):
        return 0.0, 0, 0
    if any(pattern in lowered for pattern in HARD_EXCLUDE_PATTERNS):
        return 0.0, 0, 0

    topic_hits = sum(1 for keyword in keywords if keyword in lowered)
    technical_hits = sum(1 for token in TECHNICAL_SIGNAL_PATTERNS if token in lowered)
    mechanism_hits = sum(1 for token in MECHANISM_SIGNAL_PATTERNS if token in lowered)
    historical_hits = sum(1 for token in HISTORICAL_BACKGROUND_PATTERNS if token in lowered)
    numeric_hit = bool(re.search(r"\d", text))
    if topic_hits == 0 and technical_hits == 0 and mechanism_hits == 0 and not numeric_hit:
        return 0.0, 0, 0

    score = min(len(text) / 120.0, 2.5)
    if topic_hits:
        score += min(topic_hits, 3) * 1.8
    if numeric_hit:
        score += 0.4
    if technical_hits:
        score += min(technical_hits, 3) * 0.7
    if mechanism_hits:
        score += min(mechanism_hits, 4) * 1.1
    if topic_hits == 0:
        score -= 0.9
    if any(pattern in lowered for pattern in NARRATIVE_DRIFT_PATTERNS):
        score -= 1.4
    if historical_hits:
        score -= min(historical_hits, 2) * 1.0
    if re.search(r"\b(?:in|by|around)\s+(?:19|20)\d{2}\b", lowered):
        score -= 1.2
    if re.search(r"\b(?:late|early)\s+'?\d{2}s\b", lowered):
        score -= 1.2
    if mechanism_hits == 0 and numeric_hit and topic_hits > 0:
        score -= 0.6
    if text.endswith("?"):
        score -= 0.5
    if score <= 0:
        return 0.0, topic_hits, mechanism_hits
    return score, topic_hits, mechanism_hits


def _extract_keywords(text: str) -> set[str]:
    keywords: set[str] = set()
    for match in TOKEN_RE.findall(str(text or "").lower()):
        token = match.strip()
        if len(token) < 3:
            continue
        if token in COMMON_KEYWORD_STOPWORDS:
            continue
        keywords.add(token)
    return keywords


def _sanitize_topic_tags(tags: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen_canonical: set[str] = set()
    for tag in tags:
        normalized = _canonicalize_topic_tag(tag)
        if not normalized:
            continue
        if len(normalized) > 40:
            continue
        canonical_key = normalized.lower()
        if canonical_key in seen_canonical:
            continue
        if _is_redundant_with_existing(normalized, cleaned):
            continue
        seen_canonical.add(canonical_key)
        cleaned.append(normalized)
        if len(cleaned) >= 10:
            break
    return cleaned


def _canonicalize_topic_tag(tag: object) -> str:
    normalized = re.sub(r"\s+", " ", str(tag or "").strip()).strip(" -\t")
    if not normalized:
        return ""
    if CJK_CHAR_RE.search(normalized):
        normalized = NON_TAG_CHAR_RE.sub("_", normalized)
        normalized = re.sub(r"_+", "_", normalized).strip("_")
        return normalized
    lowered = normalized.lower()
    lowered = NON_TAG_CHAR_RE.sub("_", lowered)
    lowered = re.sub(r"_+", "_", lowered).strip("_")
    return lowered


def _split_transcript_sentences(transcript_text: str) -> list[str]:
    normalized = _normalize_transcript_for_fallback(transcript_text)
    if not normalized:
        return []
    sentences = [
        LEADING_DIALOGUE_RE.sub("", item.strip()).strip(' "\'')
        for item in SENTENCE_SPLIT_RE.split(normalized)
        if item.strip()
    ]
    return [sentence for sentence in sentences if sentence]


def _sanitize_evidence_snippets(
    candidates: list[str],
    transcript_sentences: list[str],
    keywords: set[str],
) -> list[str]:
    grounded: list[str] = []
    for candidate in candidates:
        matched = _match_transcript_sentence(candidate, transcript_sentences)
        if not matched:
            continue
        if not _is_high_signal_evidence_sentence(matched, keywords):
            continue
        if _is_redundant_with_existing(matched, grounded):
            continue
        grounded.append(matched)
        if len(grounded) >= MAX_EVIDENCE_SNIPPETS:
            break
    return grounded


def _match_transcript_sentence(candidate: str, transcript_sentences: list[str]) -> str:
    normalized_candidate = re.sub(r"\s+", " ", str(candidate or "").strip()).strip(' "\'')
    if not normalized_candidate:
        return ""

    lowered_candidate = normalized_candidate.lower()
    candidate_tokens = _sentence_similarity_tokens(normalized_candidate)
    best_match = ""
    best_score = 0.0

    for sentence in transcript_sentences:
        lowered_sentence = sentence.lower()
        if lowered_candidate in lowered_sentence or lowered_sentence in lowered_candidate:
            score = 1.0
        else:
            sentence_tokens = _sentence_similarity_tokens(sentence)
            if not candidate_tokens or not sentence_tokens:
                continue
            overlap = len(candidate_tokens & sentence_tokens) / max(min(len(candidate_tokens), len(sentence_tokens)), 1)
            similarity = SequenceMatcher(None, lowered_candidate, lowered_sentence).ratio()
            score = max(overlap, similarity)
        if score > best_score:
            best_score = score
            best_match = sentence

    return best_match if best_score >= 0.58 else ""


def _is_high_signal_evidence_sentence(sentence: str, keywords: set[str]) -> bool:
    normalized = re.sub(r"\s+", " ", str(sentence or "").strip())
    if not normalized:
        return False
    lowered = normalized.lower()
    if len(normalized) < 35:
        return False
    if sum(char.isalnum() for char in normalized) < 20:
        return False
    if any(pattern in lowered for pattern in LOW_SIGNAL_PATTERNS):
        return False
    if any(pattern in lowered for pattern in HARD_EXCLUDE_PATTERNS):
        return False
    if any(pattern in lowered for pattern in EVIDENCE_NARRATIVE_NOISE_PATTERNS):
        return False
    token_count = len(_sentence_similarity_tokens(normalized))
    if token_count < 5:
        return False
    return True


def _filter_unsupported_precision(items: list[str], source_text: str) -> list[str]:
    source_lower = str(source_text or "").lower()
    filtered: list[str] = []
    for item in items:
        normalized = re.sub(r"\s+", " ", str(item or "").strip())
        if not normalized:
            continue
        if _contains_unsupported_precision(normalized, source_lower):
            continue
        filtered.append(normalized)
    return filtered


def _contains_unsupported_precision(text: str, source_lower: str) -> bool:
    if URL_LIKE_RE.search(text):
        return True

    for year in YEAR_RE.findall(text):
        if year.lower() not in source_lower:
            return True

    for token in SPEC_TOKEN_RE.findall(text):
        normalized_token = str(token).lower().strip()
        if normalized_token and normalized_token not in source_lower:
            return True

    capitalized_tokens = re.findall(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){1,}\b", text)
    for token in capitalized_tokens:
        if token.lower() not in source_lower:
            return True

    return False