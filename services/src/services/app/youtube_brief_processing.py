"""YouTube brief normalization, localization, and fallback helpers."""

from __future__ import annotations

from collections.abc import Callable
import json
import re
from typing import Any

from . import youtube_brief_heuristics as _heuristics


JSON_RE = re.compile(r"\{.*\}", re.S)

HttpPost = Callable[..., Any]


def parse_json_response(content: str) -> dict[str, Any] | None:
    text = str(content or "").strip()
    if not text:
        return None

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = JSON_RE.search(text)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None


def normalize_brief(payload: dict[str, Any], video: dict[str, Any]) -> dict[str, Any]:
    transcript_text = str(video.get("transcript_text", "") or "")
    transcript_sentences = _heuristics._split_transcript_sentences(transcript_text)
    evidence_keywords = _heuristics._extract_keywords(
        " ".join(
            [
                str(video.get("title", "") or ""),
                " ".join(str(tag) for tag in video.get("topic_tags", []) if str(tag).strip()),
            ]
        )
    )
    informative_sentences = _heuristics._dedupe_sentences(_heuristics._extract_informative_sentences(video, transcript_text))
    source_text = "\n".join(
        [
            str(video.get("title", "") or ""),
            str(video.get("description", "") or ""),
            " ".join(transcript_sentences),
        ]
    ).strip()

    normalized = {
        "brief_title": str(payload.get("brief_title") or video.get("title", "")).strip(),
        "one_paragraph_summary": "",
        "core_takeaways": _heuristics.sanitize_llm_list(normalize_list(payload.get("core_takeaways"))),
        "knowledge_points": _heuristics.sanitize_llm_list(
            _heuristics._filter_unsupported_precision(
                normalize_list(payload.get("knowledge_points")),
                source_text,
            )
        ),
        "methods_or_frameworks": _heuristics.sanitize_llm_list(
            _heuristics._filter_unsupported_precision(
                normalize_list(payload.get("methods_or_frameworks")),
                source_text,
            )
        ),
        "use_cases": _heuristics.sanitize_llm_list(normalize_list(payload.get("use_cases"))),
        "caveats": _heuristics.sanitize_llm_list(normalize_list(payload.get("caveats"))),
        "evidence_snippets": _heuristics._sanitize_evidence_snippets(
            normalize_list(payload.get("evidence_snippets")),
            transcript_sentences,
            evidence_keywords,
        )[:_heuristics.MAX_EVIDENCE_SNIPPETS],
        "learning_value": coerce_score(payload.get("learning_value"), default=75),
        "archive_value": coerce_score(payload.get("archive_value"), default=80),
        "topic_tags": _heuristics._sanitize_topic_tags(normalize_list(payload.get("topic_tags"))),
    }
    normalized["one_paragraph_summary"] = _heuristics._sanitize_summary(
        str(payload.get("one_paragraph_summary") or "").strip(),
        normalized["core_takeaways"],
        informative_sentences,
        source_text,
    )

    if not normalized["knowledge_points"]:
        normalized["knowledge_points"] = _heuristics._select_knowledge_points(
            video,
            informative_sentences,
            normalized["core_takeaways"],
            normalized["one_paragraph_summary"],
        )[:5]
    if not normalized["evidence_snippets"]:
        normalized["evidence_snippets"] = informative_sentences[:_heuristics.MAX_EVIDENCE_SNIPPETS]
    normalized["event_signal_summary"] = _heuristics._sanitize_event_signal_summary(
        str(payload.get("event_signal_summary") or "").strip(),
        video,
        informative_sentences,
        normalized["knowledge_points"],
        normalized["one_paragraph_summary"],
    )
    normalized["event_entities"] = _heuristics._sanitize_event_entities(
        normalize_list(payload.get("event_entities")),
        video,
        informative_sentences,
    )
    normalized["time_sensitivity"] = _heuristics._coerce_time_sensitivity(
        payload.get("time_sensitivity"),
        video,
        informative_sentences,
        normalized["one_paragraph_summary"],
    )
    return normalized


def localize_user_facing_fields(
    brief: dict[str, Any],
    video: dict[str, Any],
    *,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    timeout_seconds: float,
    http_post: HttpPost,
) -> dict[str, Any]:
    localized = dict(brief)
    title = str(localized.get("brief_title", "") or "").strip()
    summary = str(localized.get("one_paragraph_summary", "") or "").strip()
    event_signal_summary = str(localized.get("event_signal_summary", "") or "").strip()

    needs_title = _needs_chinese_localization(title)
    needs_summary = _needs_chinese_localization(summary)
    needs_event_signal = _needs_chinese_localization(event_signal_summary)
    if not needs_title and not needs_summary and not needs_event_signal:
        return localized

    translated = _translate_brief_fields_to_chinese(
        {
            "brief_title": title,
            "one_paragraph_summary": summary,
            "event_signal_summary": event_signal_summary,
        },
        video,
        qwen_api_key=qwen_api_key,
        qwen_base_url=qwen_base_url,
        qwen_model=qwen_model,
        timeout_seconds=timeout_seconds,
        http_post=http_post,
    )
    if not translated:
        return localized

    translated_title = str(translated.get("brief_title", "") or "").strip()
    translated_summary = str(translated.get("one_paragraph_summary", "") or "").strip()
    translated_event_signal = str(translated.get("event_signal_summary", "") or "").strip()
    if needs_title and translated_title:
        localized["brief_title"] = translated_title
    if needs_summary and translated_summary:
        localized["one_paragraph_summary"] = translated_summary
    if needs_event_signal and translated_event_signal:
        localized["event_signal_summary"] = translated_event_signal
    return localized


def fallback_result(video: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "brief": _heuristics._fallback_brief(video, reason),
        "generation_mode": "fallback",
        "fallback_reason": reason,
    }


def missing_required_fields(brief: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if not str(brief.get("one_paragraph_summary", "") or "").strip():
        missing.append("one_paragraph_summary")
    if not normalize_list(brief.get("core_takeaways")):
        missing.append("core_takeaways")
    if not normalize_list(brief.get("knowledge_points")):
        missing.append("knowledge_points")
    if not normalize_list(brief.get("evidence_snippets")):
        missing.append("evidence_snippets")
    return missing


def normalize_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def coerce_score(value: object, *, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(parsed, 100))


def sanitize_llm_list(items: list[str], *, limit: int = 5) -> list[str]:
    return _heuristics.sanitize_llm_list(items, limit=limit)


def _translate_brief_fields_to_chinese(
    fields: dict[str, str],
    video: dict[str, Any],
    *,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    timeout_seconds: float,
    http_post: HttpPost,
) -> dict[str, str] | None:
    if not qwen_api_key:
        return None

    messages = [
        {
            "role": "system",
            "content": (
                "你是 solo-infra 的 YouTube 阅读稿中文化助手。"
                "请把用户字段翻成简体中文，保持事实完全不变。"
                "不要补充 transcript、标题、描述中没有出现的新信息。"
                "必要术语可保留英文，但整体必须是自然、克制、可读的中文。"
                "只输出合法 JSON，不要输出 markdown，不要解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                "请只翻译以下字段，并输出 JSON，字段必须包含：brief_title, one_paragraph_summary, event_signal_summary。\n\n"
                f"原标题: {video.get('title', '')}\n"
                f"频道: {video.get('channel_name', '')}\n"
                f"brief_title: {fields.get('brief_title', '')}\n"
                f"one_paragraph_summary: {fields.get('one_paragraph_summary', '')}\n"
                f"event_signal_summary: {fields.get('event_signal_summary', '')}"
            ),
        },
    ]

    try:
        response = http_post(
            f"{qwen_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {qwen_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": qwen_model,
                "temperature": 0.0,
                "messages": messages,
            },
            timeout=min(max(float(timeout_seconds), 1.0), 20.0),
        )
        response.raise_for_status()
        payload = response.json()
        content = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = parse_json_response(content)
        if not parsed:
            return None
        return {
            "brief_title": str(parsed.get("brief_title", "") or "").strip(),
            "one_paragraph_summary": str(parsed.get("one_paragraph_summary", "") or "").strip(),
            "event_signal_summary": str(parsed.get("event_signal_summary", "") or "").strip(),
        }
    except Exception:
        return None


def _needs_chinese_localization(text: str) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return False
    cjk_count = len(_heuristics.CJK_CHAR_RE.findall(normalized))
    latin_count = len(_heuristics.LATIN_CHAR_RE.findall(normalized))
    if latin_count < 8:
        return False
    if cjk_count >= max(4, latin_count * 0.35):
        return False
    return True


def __getattr__(name: str) -> Any:
    return getattr(_heuristics, name)


__all__ = [
    "coerce_score",
    "fallback_result",
    "localize_user_facing_fields",
    "missing_required_fields",
    "normalize_brief",
    "normalize_list",
    "parse_json_response",
    "sanitize_llm_list",
]