"""Wave 1 semantic triage.

V1 keeps a deterministic local fallback so tests and local validation can run
without requiring a live model call. Runtime integrations can pass a dedicated
LLM runner later without changing the boundary.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Literal, cast

from openai import OpenAI

from services.app.openai_compat import build_openai_chat_kwargs, normalize_optional_bool
from services.app.knowledge_pipeline.schemas import (
    TriageBatchItem,
    TriageBatchResult,
    TriageCandidate,
    TriageResult,
)

logger = logging.getLogger(__name__)


class TriageContractError(ValueError):
    """Raised when an LLM triage payload cannot be normalized into schema."""


Route = Literal["knowledge", "review", "outbox", "action", "archive_only"]

ACTION_HINTS = (
    "todo",
    "待办",
    "提醒",
    "follow up",
    "跟进",
    "风险",
    "risk",
    "deadline",
    "截止",
)
OUTBOX_HINTS = (
    "digest",
    "briefing",
    "summary",
    "晨报",
    "晚报",
    "推送",
    "简报",
)
KNOWLEDGE_HINTS = (
    "发布",
    "announce",
    "模型",
    "研究",
    "workflow",
    "部署",
    "policy",
    "漏洞",
    "方法",
)
KNOWLEDGE_DURABLE_HINTS = (
    "研究",
    "paper",
    "benchmark",
    "方法",
    "workflow",
    "部署",
    "架构",
    "protocol",
    "标准",
    "规范",
    "policy",
    "regulation",
    "合规",
    "漏洞",
    "cve",
    "安全",
    "security",
    "attack",
    "hacking",
    "数据集",
    "dataset",
    "postmortem",
    "复盘",
    "白皮书",
)
KNOWLEDGE_OPERATIONAL_HINTS = (
    "workflow",
    "部署",
    "架构",
    "protocol",
    "标准",
    "规范",
    "policy",
    "regulation",
    "合规",
    "漏洞",
    "cve",
    "安全",
    "security",
    "attack",
    "hacking",
    "postmortem",
    "复盘",
    "回滚",
    "rollback",
    "runbook",
    "playbook",
    "迁移",
    "migration",
    "incident",
    "事故",
    "audit",
    "审计",
    "quota",
    "配额",
)
CONSUMER_NEWS_HINTS = (
    "售价",
    "价格",
    "元",
    "美元",
    "预售",
    "开售",
    "上市",
    "上架",
    "新款",
    "充电头",
    "充电器",
    "手机",
    "耳机",
    "平板",
    "笔记本",
    "显卡",
    "游戏",
    "电影",
    "综艺",
    "球员",
    "比赛",
    "夺冠",
    "体育",
    "娱乐",
    "跑分",
    "评测",
)
KNOWLEDGE_SOURCE_TYPES = {
    "daily_briefing_archive",
    "topic_research",
    "topic_research_report",
    "telegram_longtext",
    "telegram_note",
    "telegram_text",
    "youtube_video_brief",
    "wiki_compiled",
    "wiki_bridge",
}
TELEGRAM_TEXT_SOURCE_TYPES = frozenset({"telegram_longtext", "telegram_note", "telegram_text"})
TRIAGE_OBJECT_TYPES = frozenset({"event", "topic", "claim", "procedure"})
DOMAIN_OBJECT_TYPE_ALIASES = {
    "method": "procedure",
    "methodology": "procedure",
    "workflow": "procedure",
    "runbook": "procedure",
    "playbook": "procedure",
    "protocol": "procedure",
    "process": "procedure",
    "recipe": "procedure",
    "theoretical_result": "claim",
    "theoretical-result": "claim",
    "finding": "claim",
    "result": "claim",
    "conclusion": "claim",
    "insight": "claim",
    "risk": "claim",
    "assertion": "claim",
    "announcement": "event",
    "release": "event",
    "incident": "event",
    "milestone": "event",
    "dataset": "topic",
    "data_set": "topic",
    "model": "topic",
    "framework": "topic",
    "benchmark": "topic",
    "simulation_environment": "topic",
    "environment": "topic",
    "tool": "topic",
    "library": "topic",
    "paper": "topic",
    "concept": "topic",
}

_VALID_ROUTES: frozenset[str] = frozenset({"knowledge", "review", "outbox", "action", "archive_only"})
PRIMARY_TOPIC_MAX_CHARS = 64
PRIMARY_TOPIC_SOFT_MAX_CHARS = 50

# Maps common LLM-invented route values to canonical Route literals.
_ROUTE_REPAIR_MAP: dict[str, str] = {
    "manual_review": "review",
    "human_review": "review",
    "needs_review": "review",
    "review_required": "review",
    "uncertain": "review",
    "maybe": "review",
    "unsure": "review",
    "formal": "knowledge",
    "formal_knowledge": "knowledge",
    "knowledge_only": "knowledge",
    "promote": "knowledge",
    "skip": "archive_only",
    "ignore": "archive_only",
    "discard": "archive_only",
    "no_action": "archive_only",
    "drop": "archive_only",
    "none": "archive_only",
    "outbox_action": "outbox",
    "digest_action": "outbox",
    "todo_action": "action",
}

GENERIC_TOPIC_TERMS = {
    "深度分析",
    "分析",
    "观察",
    "快讯",
    "简报",
    "总结",
    "教程",
    "指南",
    "案例",
    "报告",
    "更新",
    "发布",
    "研究",
    "方法",
    "方法论",
}
INTERNAL_DECISION_TOPIC_PATTERNS = (
    r"\broute\s*=",
    r"\bconfidence\s*=",
    r"\broute\s*(?:为|是)",
    r"\bconfidence\s*(?:为|是)",
    r"置信度\s*(?:为|是|=)",
    r"符合.{0,20}(?:知识|稳定|信号|high|mid|low).{0,20}标准",
    r"满足知识沉淀要求",
    r"所有(?:字段|对象).{0,20}简体中文",
    r"按要求使用简体中文",
    r"输出必须严格符合",
    r"JSON schema",
    r"系统\s*prompt",
    r"prompt\s*指令",
    r"内部(?:路由|评估|决策)",
)
SUMMARY_TOPIC_PREFIXES = (
    "该研究",
    "该论文",
    "本文",
    "文章",
    "材料",
    "报告",
    "该材料",
)
STOPWORDS_EN = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "about",
    "your",
    "their",
    "have",
    "will",
    "would",
    "should",
    "could",
    "after",
    "before",
    "using",
    "use",
    "how",
    "what",
    "when",
    "where",
}
PROCEDURE_HINTS = (
    "步骤",
    "step",
    "首先",
    "然后",
    "最后",
    "建议",
    "需要",
    "可以",
    "先",
    "再",
)


def semantic_route(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None = None,
    llm_runner: Callable[..., Route] | None = None,
) -> Route:
    """快车道：只做低成本路由判断。"""
    if llm_runner is not None:
        return llm_runner(title=title, body=body, source_type=source_type, now=now)
    logger.debug("knowledge_triage_fallback mode=deterministic source_type=%s", source_type)
    return _fallback_route(title=title, body=body, source_type=source_type)


def semantic_extract_wave1_objects(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None = None,
    llm_runner: Callable[..., TriageResult] | None = None,
) -> TriageResult:
    """慢车道：为 knowledge/review 路径提取可进入治理面的 Wave 1 对象。"""
    if llm_runner is not None:
        triage_result = coerce_triage_result_output(llm_runner(title=title, body=body, source_type=source_type, now=now))
        return sanitize_triage_result_topics(
            _enforce_knowledge_signal_policy(
                triage_result=triage_result,
                title=title,
                body=body,
                source_type=source_type,
            ),
            title=title,
            body=body,
        )
    route = semantic_route(title=title, body=body, source_type=source_type, now=now)
    if route not in {"knowledge", "review"}:
        return TriageResult(route=route, primary_topic=None, object_candidates=[])
    return sanitize_triage_result_topics(
        _enforce_knowledge_signal_policy(
            triage_result=_fallback_extract(
                title=title,
                body=body,
                source_type=source_type,
                now=now,
                route=route,
            ),
            title=title,
            body=body,
            source_type=source_type,
        ),
        title=title,
        body=body,
    )


def hydrate_knowledge_result(
    *,
    triage_result: TriageResult,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None = None,
) -> tuple[TriageResult, bool]:
    """Backfill a minimal usable CKR payload when LLM returns an empty one."""
    if triage_result.route not in {"knowledge", "review"}:
        return triage_result, False

    normalized_topic = str(triage_result.primary_topic or "").strip()
    if not needs_knowledge_payload_repair(triage_result):
        return triage_result, False

    fallback = _fallback_extract(
        title=title,
        body=body,
        source_type=source_type,
        now=now,
        route=str(triage_result.route),
    )
    resolved_topic = normalized_topic or str(fallback.primary_topic or "").strip() or None
    candidates = list(triage_result.object_candidates or []) or list(fallback.object_candidates or [])
    hydrated = TriageResult(
        route=str(triage_result.route),
        primary_topic=resolved_topic,
        object_candidates=[_retarget_candidate_topic(candidate, resolved_topic) for candidate in candidates],
    )
    return hydrated, True


def needs_knowledge_payload_repair(triage_result: TriageResult) -> bool:
    if triage_result.route not in {"knowledge", "review"}:
        return False
    if not str(triage_result.primary_topic or "").strip():
        return True
    return not list(triage_result.object_candidates or [])


def build_structured_triage_runner(runtime_config: dict | None) -> Callable[..., TriageResult] | None:
    """Build an OpenAI-compatible structured-output runner for triage.

    The runner is optional by design: local tests and offline validation should
    keep working even when no live model config is present.
    """
    config = dict(runtime_config or {})
    api_key = str(config.get("qwen_api_key", "") or "").strip()
    if not api_key:
        return None

    runtime = _build_structured_triage_runtime(config)

    def _runner(*, title: str, body: str, source_type: str, now: datetime | None = None) -> TriageResult:
        feedback_context = _load_recent_feedback_examples(
            db_path=runtime["feedback_db_path"],
            limit=int(runtime["feedback_limit"]),
        )
        messages = _build_triage_messages(
            title=title,
            body=body,
            source_type=source_type,
            now=now,
            feedback_context=feedback_context,
        )
        triage_result = _call_structured_triage_model(
            model_cls=TriageResult,
            schema_name="knowledge_triage_result",
            messages=messages,
            runtime=runtime,
        )
        repaired = _repair_knowledge_result_via_llm(
            triage_result=triage_result,
            title=title,
            body=body,
            source_type=source_type,
            now=now,
            runtime=runtime,
        )
        gated = _enforce_knowledge_signal_policy(
            triage_result=repaired,
            title=title,
            body=body,
            source_type=source_type,
        )
        return sanitize_triage_result_topics(
            _localize_knowledge_result_via_llm(
                triage_result=gated,
                title=title,
                body=body,
                source_type=source_type,
                now=now,
                runtime=runtime,
            ),
            title=title,
            body=body,
        )

    return _runner


def build_structured_triage_batch_runner(
    runtime_config: dict | None,
) -> Callable[..., list[TriageResult | None]] | None:
    config = dict(runtime_config or {})
    api_key = str(config.get("qwen_api_key", "") or "").strip()
    if not api_key:
        return None

    runtime = _build_structured_triage_runtime(config)

    def _runner(
        *,
        materials: list[dict[str, str]],
        now: datetime | None = None,
    ) -> list[TriageResult | None]:
        normalized_materials = [
            {
                "title": str(item.get("title") or "").strip() or "未命名材料",
                "body": str(item.get("body") or "").strip(),
                "source_type": str(item.get("source_type") or "").strip() or "unknown",
            }
            for item in list(materials or [])
        ]
        feedback_context = _load_recent_feedback_examples(
            db_path=runtime["feedback_db_path"],
            limit=int(runtime["feedback_limit"]),
        )
        messages = _build_batch_triage_messages(
            materials=normalized_materials,
            now=now,
            feedback_context=feedback_context,
        )
        parsed = _call_structured_triage_model(
            model_cls=TriageBatchResult,
            schema_name="knowledge_triage_batch_result",
            messages=messages,
            runtime=runtime,
        )
        parsed_items = list(parsed.items or [])
        returned_indexes = [int(item.index) for item in parsed_items]
        logger.info(
            "knowledge_batch_triage_parse items_returned=%d items_expected=%d returned_indexes=%s",
            len(parsed_items),
            len(normalized_materials),
            returned_indexes,
        )
        results_by_index = _resolve_batch_results_by_index(
            parsed_items=parsed_items,
            expected_count=len(normalized_materials),
        )
        results: list[TriageResult | None] = [None] * len(normalized_materials)
        for index in range(len(normalized_materials)):
            raw_result = results_by_index.get(index)
            if raw_result is None:
                continue
            result = raw_result
            try:
                result = _enforce_knowledge_signal_policy(
                    triage_result=raw_result,
                    title=normalized_materials[index]["title"],
                    body=normalized_materials[index]["body"],
                    source_type=normalized_materials[index]["source_type"],
                )
                result = _localize_knowledge_result_via_llm(
                    triage_result=result,
                    title=normalized_materials[index]["title"],
                    body=normalized_materials[index]["body"],
                    source_type=normalized_materials[index]["source_type"],
                    now=now,
                    runtime=runtime,
                )
                result = sanitize_triage_result_topics(
                    result,
                    title=normalized_materials[index]["title"],
                    body=normalized_materials[index]["body"],
                )
            except Exception as exc:
                logger.warning(
                    "knowledge_batch_triage_localize_failed index=%d error=%s",
                    index,
                    exc,
                )
            results[index] = result
        return results

    return _runner


def _resolve_batch_results_by_index(
    *,
    parsed_items: list[TriageBatchItem],
    expected_count: int,
) -> dict[int, TriageResult]:
    direct_results: dict[int, TriageResult] = {}
    shifted_results: dict[int, TriageResult] = {}
    returned_indexes = [int(item.index) for item in parsed_items]
    for item in parsed_items:
        index = int(item.index)
        if 0 <= index < expected_count and index not in direct_results:
            direct_results[index] = item.result
        if 1 <= index <= expected_count and (index - 1) not in shifted_results:
            shifted_results[index - 1] = item.result

    direct_missing = max(expected_count - len(direct_results), 0)
    shifted_missing = max(expected_count - len(shifted_results), 0)
    if parsed_items and 0 not in returned_indexes and shifted_missing < direct_missing:
        logger.warning(
            "knowledge_batch_triage_index_shifted corrected=%d expected=%d returned_indexes=%s",
            len(shifted_results),
            expected_count,
            returned_indexes,
        )
        return shifted_results
    return direct_results


def sanitize_triage_result_topics(
    triage_result: TriageResult,
    *,
    title: str = "",
    body: str = "",
) -> TriageResult:
    """Keep primary_topic as a short public label, never model decision prose."""
    if triage_result.route not in {"knowledge", "review"}:
        return triage_result
    candidates = list(triage_result.object_candidates or [])
    primary_topic = sanitize_primary_topic(
        triage_result.primary_topic,
        candidates=candidates,
        title=title,
        body=body,
    )
    normalized_candidates = [
        _sanitize_candidate_facets(candidate, fallback_topic=primary_topic)
        for candidate in candidates
    ]
    return triage_result.model_copy(
        update={
            "primary_topic": primary_topic,
            "object_candidates": normalized_candidates,
        }
    )


def sanitize_primary_topic(
    value: Any,
    *,
    candidates: list[TriageCandidate | dict[str, Any]] | None = None,
    title: str = "",
    body: str = "",
) -> str | None:
    clean = _sanitize_topic_label(value)
    if clean:
        return clean
    for candidate in list(candidates or []):
        for raw_candidate in _candidate_topic_values(candidate, include_any_title=False):
            clean = _sanitize_topic_label(raw_candidate)
            if clean:
                return clean
    if str(title or "").strip() or str(body or "").strip():
        return _sanitize_topic_label(_derive_primary_topic(str(title or ""), str(body or ""))) or "general"
    return None


def sanitize_candidate_primary_topic(
    candidate: TriageCandidate,
    *,
    fallback_topic: str | None = None,
) -> str | None:
    for raw_candidate in _candidate_topic_values(candidate, include_any_title=True):
        clean = _sanitize_topic_label(raw_candidate)
        if clean:
            return clean
    return _sanitize_topic_label(fallback_topic)


def _sanitize_candidate_facets(
    candidate: TriageCandidate,
    *,
    fallback_topic: str | None,
) -> TriageCandidate:
    facets = dict(candidate.facets or {})
    raw_topics = facets.get("topics")
    clean_topics: list[str] = []
    if isinstance(raw_topics, list):
        for raw_topic in raw_topics:
            clean = _sanitize_topic_label(raw_topic)
            if clean and clean not in clean_topics:
                clean_topics.append(clean)
    candidate_topic = sanitize_candidate_primary_topic(candidate, fallback_topic=fallback_topic)
    if candidate_topic and candidate_topic not in clean_topics:
        clean_topics.insert(0, candidate_topic)
    if clean_topics:
        facets["topics"] = clean_topics
    elif "topics" in facets:
        facets.pop("topics", None)
    return candidate.model_copy(update={"facets": facets})


def _candidate_topic_values(
    candidate: TriageCandidate | dict[str, Any],
    *,
    include_any_title: bool,
) -> list[Any]:
    if isinstance(candidate, TriageCandidate):
        object_type = str(candidate.object_type or "").strip()
        title_value: Any = candidate.title
        facets = dict(candidate.facets or {})
    elif isinstance(candidate, dict):
        object_type = str(candidate.get("object_type") or candidate.get("type") or "").strip()
        title_value = candidate.get("title") or candidate.get("name") or candidate.get("label")
        raw_facets = candidate.get("facets")
        facets = dict(raw_facets) if isinstance(raw_facets, dict) else {}
    else:
        return []
    values: list[Any] = []
    raw_topics = facets.get("topics")
    if isinstance(raw_topics, list):
        values.extend(raw_topics)
    if object_type == "topic" or (include_any_title and object_type == "procedure"):
        values.append(title_value)
    return values


def _sanitize_topic_label(value: Any) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n-_:：,，。；;·\"'“”‘’")
    if not text:
        return None
    text = _strip_markdown_code_fence(text)
    text = text.strip(" \t\r\n-_:：,，。；;·\"'“”‘’")
    if not text or _looks_like_internal_decision_topic(text):
        return None
    if len(text) > PRIMARY_TOPIC_MAX_CHARS:
        shortened = _short_topic_prefix(text)
        if shortened and not _looks_like_internal_decision_topic(shortened):
            return shortened
        return None
    if _looks_like_summary_sentence(text):
        return None
    return text


def _looks_like_internal_decision_topic(text: str) -> bool:
    normalized = str(text or "").strip()
    if not normalized:
        return False
    return any(re.search(pattern, normalized, flags=re.IGNORECASE) for pattern in INTERNAL_DECISION_TOPIC_PATTERNS)


def _looks_like_summary_sentence(text: str) -> bool:
    normalized = str(text or "").strip()
    if len(normalized) <= PRIMARY_TOPIC_SOFT_MAX_CHARS:
        return False
    if any(normalized.startswith(prefix) for prefix in SUMMARY_TOPIC_PREFIXES):
        return True
    punctuation_count = sum(normalized.count(mark) for mark in ("，", "。", "；", ",", ";"))
    return punctuation_count >= 2


def _short_topic_prefix(text: str) -> str | None:
    first_segment = re.split(r"[。；;]|(?<=[，,])\s*", str(text or "").strip(), maxsplit=1)[0]
    first_segment = first_segment.strip(" \t\r\n-_:：,，。；;·\"'“”‘’")
    if not first_segment or len(first_segment) > PRIMARY_TOPIC_MAX_CHARS:
        return None
    if _looks_like_summary_sentence(first_segment):
        return None
    return first_segment


def _build_structured_triage_runtime(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "base_url": str(config.get("qwen_base_url", "") or "").strip() or None,
        "api_key": str(config.get("qwen_api_key", "") or "").strip(),
        "model": str(config.get("qwen_model", "") or "").strip() or "qwen3-max-2026-01-23",
        "timeout_seconds": float(config.get("qwen_timeout_seconds", 60.0) or 60.0),
        "enable_thinking": normalize_optional_bool(
            config.get("qwen_enable_thinking", os.getenv("QWEN_ENABLE_THINKING"))
        ),
        "feedback_db_path": str(config.get("db_path", "") or "").strip(),
        "feedback_limit": max(int(config.get("knowledge_feedback_context_limit", 6) or 6), 0),
    }


def _call_structured_triage_model(
    *,
    model_cls,
    schema_name: str,
    messages: list[dict[str, str]],
    runtime: dict[str, Any],
):
    client = OpenAI(
        base_url=runtime["base_url"],
        api_key=runtime["api_key"],
        timeout=float(runtime["timeout_seconds"]),
    )
    typed_messages = cast(Any, messages)
    try:
        response = client.beta.chat.completions.parse(**build_openai_chat_kwargs(
            base_url=runtime["base_url"],
            model=str(runtime["model"]),
            messages=typed_messages,
            response_format=model_cls,
            temperature=0,
            enable_thinking=runtime.get("enable_thinking"),
        ))
        message = response.choices[0].message if response.choices else None
        parsed = getattr(message, "parsed", None)
        if isinstance(parsed, model_cls):
            return parsed
        if parsed is not None:
            normalized = _normalize_triage_payload_for_model(model_cls=model_cls, payload=parsed)
            return model_cls.model_validate(normalized)
        content = getattr(message, "content", None) or "{}"
        normalized = _normalize_triage_payload_for_model(model_cls=model_cls, payload=json.loads(content))
        return model_cls.model_validate(normalized)
    except Exception:
        json_schema_response_format = cast(
            Any,
            {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": model_cls.model_json_schema(),
                    "strict": True,
                },
            },
        )
        fallback = client.chat.completions.create(**build_openai_chat_kwargs(
            base_url=runtime["base_url"],
            model=str(runtime["model"]),
            messages=typed_messages,
            response_format=json_schema_response_format,
            temperature=0,
            enable_thinking=runtime.get("enable_thinking"),
        ))
        fallback_message = fallback.choices[0].message if fallback.choices else None
        content = getattr(fallback_message, "content", None) or "{}"
        normalized = _normalize_triage_payload_for_model(model_cls=model_cls, payload=json.loads(content))
        return model_cls.model_validate(normalized)


def _build_triage_messages(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    feedback_context: list[str] | None = None,
) -> list[dict[str, str]]:
    timestamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    feedback_lines = [line.strip() for line in list(feedback_context or []) if str(line or "").strip()]
    feedback_block = ""
    if feedback_lines:
        feedback_block = (
            "最近人工反馈（优先遵守这些纠偏信号）：\n"
            + "\n".join(f"- {line}" for line in feedback_lines[:6])
            + "\n\n"
        )
    return [
        {
            "role": "system",
            "content": (
                "你是 Solo-Infra 的知识语义分诊器。"
                "你的任务是把输入材料分诊为 outbox / knowledge / review / action / archive_only 之一。"
                "其中 knowledge 表示已经足够稳定，可直接进入知识候选层；"
                "review 表示材料可能有长期价值，但当前判断仍模糊，应该进入人工审批/观察队列。"
                "输出必须严格符合 JSON schema。"
                "不要编造不存在的对象，不要省略 route 字段。"
                "正式 knowledge 只保留可复用、可迁移、可长期引用的稳定知识信号。"
                "普通新闻、消费电子上新、体育娱乐、泛资讯摘要默认不要进入 knowledge。"
                "只有当材料沉淀出方法、机制变化、政策/合规约束、漏洞/安全风险、架构/部署经验、研究结论时，才允许进入 knowledge。"
                "如果材料疑似有沉淀价值，但证据还不够硬，请优先选择 review，不要轻易丢弃。"
                "如果最近人工反馈指出某类对象应该被保留、拒绝或纠偏，应把这些反馈视为高优先级经验。"
                "如果输出 route=knowledge 或 route=review，primary_topic、title、canonical_text 必须全部使用简体中文表达。"
                ""
                "对于每个 object_candidate，必须给出 confidence 字段（low / mid / high），评估该条知识对象的置信度："
                " high = 信息充分、结论明确、无需推测（如官方技术规范、已确认研究结果、政策文件原文）；"
                " mid  = 有沉淀价值但部分需验证（如技术解读、行业分析、有一定推断的总结）；"
                " low  = 信息碎片化严重、推断成分多、来源权威性不足，但仍可能在未来补充后升值。"
                "不要所有对象都打 mid——要根据材料实际质量敢于打 high 或 low。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"{feedback_block}"
                f"captured_at: {timestamp}\n"
                f"source_type: {source_type}\n"
                f"title: {title}\n"
                f"body:\n{body}\n\n"
                "要求：\n"
                "1. route 必须是 knowledge / review / outbox / action / archive_only 之一。\n"
                "2. 如果 route=knowledge 或 route=review，primary_topic 不可为空，object_candidates 不可为空，且至少包含一个 topic 对象。\n"
                "3. object_candidates 最多输出 event/topic/claim/procedure 四类对象。\n"
                "4. 如果材料不足以产出最小治理对象集，请不要选择 knowledge/review，改选 outbox / action / archive_only。\n"
                "5. claim/procedure 应尽量提炼为高价值结论，而不是重复原文排版。\n"
                "6. 如果 route=knowledge 或 route=review，primary_topic 与所有 object_candidates.title/canonical_text 必须是简体中文。\n"
                "7. 每个 object_candidate 必须填写 confidence 字段（low/mid/high），根据材料质量如实评估，不要一律填 mid。"
            ),
        },
    ]


def _build_batch_triage_messages(
    *,
    materials: list[dict[str, str]],
    now: datetime | None,
    feedback_context: list[str] | None = None,
) -> list[dict[str, str]]:
    timestamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    feedback_lines = [line.strip() for line in list(feedback_context or []) if str(line or "").strip()]
    feedback_block = ""
    if feedback_lines:
        feedback_block = (
            "最近人工反馈（优先遵守这些纠偏信号）：\n"
            + "\n".join(f"- {line}" for line in feedback_lines[:6])
            + "\n\n"
        )
    material_lines = []
    for index, item in enumerate(list(materials or [])):
        material_lines.append(
            f"[{index}]\n"
            f"source_type: {item['source_type']}\n"
            f"title: {item['title']}\n"
            f"body:\n{item['body']}\n"
        )
    return [
        {
            "role": "system",
            "content": (
                "你是 Solo-Infra 的知识语义分诊器。"
                "你会一次处理多条材料。"
                "请对每条材料分别输出 route 与结构化对象候选。"
                "输出必须严格符合 JSON schema，并且 index 必须对应输入材料序号。"
                "不要漏掉 index，不要编造不存在的对象。"
                "正式 knowledge 只保留可复用、可迁移、可长期引用的稳定知识信号。"
                "普通新闻、消费电子上新、体育娱乐、泛资讯摘要默认不要进入 knowledge。"
                "如果材料疑似有沉淀价值但判断仍模糊，请使用 review，把它送进人工审批/观察队列。"
                "如果某条材料进入 knowledge 或 review，其 primary_topic、title、canonical_text 必须全部是简体中文。"
                ""
                "对于每个 object_candidate，必须给出 confidence 字段（low / mid / high），评估该条知识对象的置信度："
                " high = 信息充分、结论明确、无需推测（如官方技术规范、已确认研究结果、政策文件原文）；"
                " mid  = 有沉淀价值但部分需验证（如技术解读、行业分析、有一定推断的总结）；"
                " low  = 信息碎片化严重、推断成分多、来源权威性不足，但仍可能在未来补充后升值。"
                "不要所有对象都打 mid——要根据材料实际质量敢于打 high 或 low。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"{feedback_block}"
                f"captured_at: {timestamp}\n\n"
                "输入材料如下：\n"
                + "\n".join(material_lines)
                + "\n要求：\n"
                "1. 每条材料都用其 index 返回一个 result。\n"
                "2. route 必须是 knowledge / review / outbox / action / archive_only 之一。\n"
                "3. 如果 route=knowledge 或 route=review，primary_topic 不可为空，object_candidates 不可为空，且至少包含一个 topic 对象。\n"
                "4. 只有 route=knowledge 或 route=review 时，才提炼 object_candidates；如果材料不足以提炼最小对象集，就不要选 knowledge/review。\n"
                "5. primary_topic 尽量短、稳定、可复用。\n"
                "6. 如果 route=knowledge 或 route=review，primary_topic 与所有 object_candidates.title/canonical_text 必须是简体中文。\n"
                "7. 每个 object_candidate 必须填写 confidence 字段（low/mid/high），根据材料质量如实评估，不要一律填 mid。\n"
            ),
        },
    ]


def _repair_knowledge_result_via_llm(
    *,
    triage_result: TriageResult,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    runtime: dict[str, Any],
) -> TriageResult:
    if not needs_knowledge_payload_repair(triage_result):
        return triage_result

    invalid_payload = json.dumps(triage_result.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    try:
        repaired = _call_structured_triage_model(
            model_cls=TriageResult,
            schema_name="knowledge_triage_result_repair",
            messages=_build_repair_triage_messages(
                title=title,
                body=body,
                source_type=source_type,
                now=now,
                invalid_payload=invalid_payload,
            ),
            runtime=runtime,
        )
    except Exception as exc:
        logger.warning("structured triage repair failed: %s", exc)
        return triage_result

    if needs_knowledge_payload_repair(repaired):
        logger.warning("structured triage repair still incomplete for title=%s", title[:80])
    return repaired


def _build_repair_triage_messages(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    invalid_payload: str,
) -> list[dict[str, str]]:
    timestamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    return [
        {
            "role": "system",
            "content": (
                "你正在修复一条不合格的知识分诊结果。"
                "上一轮输出把 route 设成 knowledge/review，但缺少最小可用治理对象。"
                "重新判断时，只有在能给出最小对象集时才允许保持 knowledge/review。"
                "如果仍然无法提炼，请把 route 改成 outbox / action / archive_only。"
                "输出必须严格符合 JSON schema。"
                "如果保持 knowledge/review，所有 primary_topic、title、canonical_text 必须是简体中文。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"captured_at: {timestamp}\n"
                f"source_type: {source_type}\n"
                f"title: {title}\n"
                f"body:\n{body}\n\n"
                f"上一轮不合格输出：\n{invalid_payload}\n\n"
                "修复要求：\n"
                "1. 如果 route=knowledge 或 route=review，primary_topic 不可为空，object_candidates 不可为空。\n"
                "2. 如果 route=knowledge 或 route=review，至少包含一个 topic 对象，并尽量补 event / claim / procedure 中最合适的对象。\n"
                "3. object_candidates 内每个对象必须使用 object_type / title / canonical_text 这三个字段，不要用 type / content 之类的别名。\n"
                "4. 如果材料信息不足以形成最小治理对象集，就把 route 改为非 knowledge/review。\n"
                "5. 如果 route=knowledge 或 route=review，primary_topic 与所有 object_candidates.title/canonical_text 必须是简体中文。\n"
            ),
        },
    ]


def _localize_knowledge_result_via_llm(
    *,
    triage_result: TriageResult,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    runtime: dict[str, Any],
) -> TriageResult:
    if triage_result.route not in {"knowledge", "review"} or not _needs_chinese_localization(triage_result):
        return triage_result

    payload = json.dumps(triage_result.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    try:
        localized = _call_structured_triage_model(
            model_cls=TriageResult,
            schema_name="knowledge_triage_localization",
            messages=_build_localization_messages(
                title=title,
                body=body,
                source_type=source_type,
                now=now,
                current_payload=payload,
            ),
            runtime=runtime,
        )
    except Exception as exc:
        logger.warning("structured triage localization failed: %s", exc)
        return triage_result
    return localized if localized.route == triage_result.route else triage_result


def _build_localization_messages(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    current_payload: str,
) -> list[dict[str, str]]:
    timestamp = (now or datetime.now(UTC)).replace(microsecond=0).isoformat()
    return [
        {
            "role": "system",
            "content": (
                "你是 Solo-Infra 的知识本地化器。"
                "你只做一件事：保持 route 与对象语义不变，把 primary_topic、title、canonical_text 统一改写成简体中文。"
                "专有名词可以保留必要英文 token，但整体表达必须是中文。"
                "不要新增或删除对象，不要改变 object_type。"
                "输出必须严格符合 JSON schema。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"captured_at: {timestamp}\n"
                f"source_type: {source_type}\n"
                f"title: {title}\n"
                f"body:\n{body}\n\n"
                f"当前结构化结果：\n{current_payload}\n\n"
                "要求：\n"
                "1. 保持 route 不变。\n"
                "2. 保持 object_type 数量与顺序不变。\n"
                "3. 把 primary_topic、title、canonical_text 全部改写为简体中文。\n"
            ),
        },
    ]


def _normalize_triage_payload_for_model(*, model_cls, payload: Any) -> Any:
    if model_cls is TriageResult:
        return _normalize_triage_result_payload(payload)
    if model_cls is TriageBatchResult and isinstance(payload, dict):
        normalized = dict(payload)
        normalized_items: list[dict[str, Any]] = []
        for item in list(payload.get("items") or []):
            if not isinstance(item, dict):
                logger.warning(
                    "knowledge_batch_triage_item_skipped reason=non_dict_item item_type=%s",
                    type(item).__name__,
                )
                continue
            item_index = item.get("index")
            result_payload = item.get("result")
            if result_payload is None and any(
                key in item for key in ("route", "primary_topic", "object_candidates", "objects")
            ):
                result_payload = {
                    key: value
                    for key, value in item.items()
                    if key not in {"index", "item_index", "material_index", "position", "result"}
                }
            raw_result = _normalize_triage_result_payload(result_payload)
            if not isinstance(raw_result, dict):
                # Null/non-dict result — build fallback instead of silently dropping
                logger.warning(
                    "knowledge_batch_triage_item_repaired index=%s reason=invalid_result_type result_type=%s",
                    item_index,
                    type(raw_result).__name__,
                )
                raw_result = {}
            try:
                normalized_result = TriageResult.model_validate(raw_result)
            except Exception as exc:
                # Build a deterministic archive_only fallback instead of silently
                # skipping the item.  Never discard an inbox item just because the
                # LLM payload was dirty — record it for manual review.
                primary_topic = (
                    str(raw_result.get("primary_topic") or "").strip()[:120]
                    if isinstance(raw_result, dict)
                    else ""
                )
                logger.warning(
                    "knowledge_batch_triage_item_repaired index=%s reason=invalid_result_schema "
                    "fields=%s error=%.200s",
                    item_index,
                    sorted(raw_result.keys()) if isinstance(raw_result, dict) else [],
                    exc,
                )
                normalized_result = TriageResult.model_validate(
                    {
                        "route": "archive_only",
                        "primary_topic": primary_topic or None,
                        "object_candidates": [],
                    }
                )
            normalized_item = dict(item)
            normalized_item["result"] = normalized_result.model_dump(mode="json")
            normalized_items.append(normalized_item)
        normalized["items"] = normalized_items
        return normalized
    return payload


def coerce_triage_result_output(payload: Any) -> TriageResult:
    if isinstance(payload, TriageResult):
        return sanitize_triage_result_topics(payload)
    normalized_payload = payload
    if isinstance(normalized_payload, str):
        stripped = normalized_payload.strip()
        if not stripped:
            raise TriageContractError("triage payload is empty")
        # Strip markdown code fences that some LLMs wrap around JSON output
        stripped = _strip_markdown_code_fence(stripped)
        try:
            normalized_payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise TriageContractError(f"triage payload is not valid JSON: {exc}") from exc
    try:
        normalized = _normalize_triage_payload_for_model(model_cls=TriageResult, payload=normalized_payload)
        return sanitize_triage_result_topics(TriageResult.model_validate(normalized))
    except Exception as exc:
        raise TriageContractError(f"triage payload violates schema: {exc}") from exc


def _normalize_triage_result_payload(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload

    normalized = dict(payload)

    # Repair invalid route values before Pydantic validation
    raw_route = normalized.get("route")
    if raw_route is not None:
        str_route = str(raw_route or "").strip()
        if str_route not in _VALID_ROUTES:
            normalized["route"] = _repair_triage_result_route(raw_route)

    raw_candidates = normalized.get("object_candidates")
    if not isinstance(raw_candidates, list):
        # LLM sometimes returns a single dict instead of a one-element list
        if isinstance(raw_candidates, dict):
            raw_candidates = [raw_candidates]
        else:
            raw_candidates = normalized.get("objects")
            if isinstance(raw_candidates, dict):
                raw_candidates = [raw_candidates]
    normalized_candidates: list[dict[str, Any]] = []
    for candidate in list(raw_candidates or []):
        if not isinstance(candidate, dict):
            continue
        normalized_candidate = dict(candidate)
        object_type = (
            normalized_candidate.get("object_type")
            or normalized_candidate.get("type")
            or normalized_candidate.get("objectType")
        )
        title = (
            normalized_candidate.get("title")
            or normalized_candidate.get("name")
            or normalized_candidate.get("label")
        )
        canonical_text = (
            normalized_candidate.get("canonical_text")
            or normalized_candidate.get("content")
            or normalized_candidate.get("text")
            or normalized_candidate.get("body")
        )
        if object_type is not None:
            normalized_object_type, domain_type = _normalize_candidate_object_type(object_type)
            normalized_candidate["object_type"] = normalized_object_type
            if domain_type:
                facets = normalized_candidate.get("facets")
                if not isinstance(facets, dict):
                    facets = {}
                facets.setdefault("domain_type", domain_type)
                normalized_candidate["facets"] = facets
        if title is not None:
            normalized_candidate["title"] = title
        if canonical_text is not None:
            normalized_candidate["canonical_text"] = canonical_text
        normalized_candidates.append(normalized_candidate)
    if raw_candidates is not None or "objects" in normalized:
        normalized["object_candidates"] = normalized_candidates

    normalized["primary_topic"] = sanitize_primary_topic(
        normalized.get("primary_topic"),
        candidates=normalized_candidates,
    )
    return normalized


def _repair_triage_result_route(raw: Any) -> str:
    """Map an invalid/LLM-invented route value to the nearest valid Route.

    Falls back to 'archive_only' for anything unrecognised so a dirty LLM
    output never causes the item to be silently skipped.
    """
    normalized = re.sub(r"[\s/]+", "_", str(raw or "").strip().lower()).replace("-", "_")
    if normalized in _VALID_ROUTES:
        return normalized
    repaired = _ROUTE_REPAIR_MAP.get(normalized)
    if repaired:
        return repaired
    return "archive_only"


def _strip_markdown_code_fence(text: str) -> str:
    """Strip leading/trailing markdown code fences from LLM output.

    Handles both ```json ... ``` and ``` ... ``` patterns.
    """
    m = re.match(r"^```(?:json)?\s*\n?(.*?)\n?```\s*$", text.strip(), re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


def _normalize_candidate_object_type(value: Any) -> tuple[str, str]:
    raw_value = str(value or "").strip()
    normalized = re.sub(r"[\s/]+", "_", raw_value.lower()).replace("-", "_")
    if normalized in TRIAGE_OBJECT_TYPES:
        return normalized, ""
    mapped = DOMAIN_OBJECT_TYPE_ALIASES.get(normalized)
    if mapped:
        return mapped, normalized
    # Unknown type: preserve original as domain_type facet, fallback to generic "topic"
    return "topic", normalized or raw_value


def _load_recent_feedback_examples(*, db_path: str, limit: int) -> list[str]:
    normalized_path = str(db_path or "").strip()
    if not normalized_path or limit <= 0:
        return []
    path = Path(normalized_path).expanduser()
    if not path.exists():
        return []

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        review_rows = conn.execute(
            """
            SELECT object_type, title, primary_topic, status, review_note
            FROM knowledge_objects
            WHERE reviewed_at <> ''
            ORDER BY reviewed_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        feedback_rows = conn.execute(
            """
            SELECT ko.object_type, ko.title, ko.primary_topic, kf.feedback_type, kf.feedback_text
            FROM knowledge_feedback kf
            JOIN knowledge_objects ko ON ko.id = kf.knowledge_id
            ORDER BY kf.created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("failed to load knowledge feedback context from %s: %s", path, exc)
        return []
    finally:
        conn.close()

    examples: list[str] = []
    seen: set[str] = set()
    for row in review_rows:
        topic = str(row["primary_topic"] or "").strip()
        title = str(row["title"] or "").strip()
        status = str(row["status"] or "").strip()
        review_note = str(row["review_note"] or "").strip()
        summary = f"review {status}: {row['object_type']}《{title}》"
        if topic:
            summary += f" | topic={topic}"
        if review_note:
            summary += f" | note={review_note}"
        if summary not in seen:
            seen.add(summary)
            examples.append(summary)
    for row in feedback_rows:
        topic = str(row["primary_topic"] or "").strip()
        title = str(row["title"] or "").strip()
        feedback_type = str(row["feedback_type"] or "").strip()
        feedback_text = str(row["feedback_text"] or "").strip()
        summary = f"feedback {feedback_type}: {row['object_type']}《{title}》"
        if topic:
            summary += f" | topic={topic}"
        if feedback_text:
            summary += f" | detail={feedback_text}"
        if summary not in seen:
            seen.add(summary)
            examples.append(summary)
    return examples[:limit]


def _fallback_route(*, title: str, body: str, source_type: str) -> Route:
    haystack = " ".join([str(title or ""), str(body or ""), str(source_type or "")]).lower()
    if source_type in KNOWLEDGE_SOURCE_TYPES:
        return "knowledge"
    if source_type == "freshrss_knowledge":
        if any(token in haystack for token in ACTION_HINTS):
            return "action"
        if any(token in haystack for token in OUTBOX_HINTS):
            return "outbox"
        if _is_clear_news_like_knowledge(title=title, body=body):
            return "outbox"
        if _has_actionable_knowledge_signal(title=title, body=body):
            return "knowledge"
        if _has_durable_knowledge_signal(title=title, body=body):
            return "review"
        return "review"
    if any(token in haystack for token in ACTION_HINTS):
        return "action"
    if any(token in haystack for token in OUTBOX_HINTS):
        return "outbox"
    if any(token in haystack for token in KNOWLEDGE_HINTS):
        return "knowledge"
    return "archive_only"


def _enforce_knowledge_signal_policy(
    *,
    triage_result: TriageResult,
    title: str,
    body: str,
    source_type: str,
) -> TriageResult:
    if source_type in TELEGRAM_TEXT_SOURCE_TYPES and triage_result.route not in {"knowledge", "review"}:
        return TriageResult(
            route="review",
            primary_topic=triage_result.primary_topic,
            object_candidates=list(triage_result.object_candidates or []),
        )
    if triage_result.route not in {"knowledge", "review"}:
        return triage_result
    if source_type != "freshrss_knowledge":
        return triage_result
    if _has_actionable_knowledge_signal(title=title, body=body):
        return triage_result
    if _is_clear_news_like_knowledge(title=title, body=body):
        return TriageResult(route="outbox", primary_topic=None, object_candidates=[])
    if _has_durable_knowledge_signal(title=title, body=body):
        return TriageResult(
            route="review",
            primary_topic=triage_result.primary_topic,
            object_candidates=list(triage_result.object_candidates or []),
        )
    if triage_result.route == "knowledge":
        return TriageResult(
            route="review",
            primary_topic=triage_result.primary_topic,
            object_candidates=list(triage_result.object_candidates or []),
        )
    return triage_result


def _is_clear_news_like_knowledge(*, title: str, body: str) -> bool:
    haystack = " ".join([str(title or ""), str(body or "")]).lower()
    positive_hits = sum(1 for token in KNOWLEDGE_DURABLE_HINTS if token.lower() in haystack)
    negative_hits = sum(1 for token in CONSUMER_NEWS_HINTS if token.lower() in haystack)
    if re.search(r"\b\d+\s*(元|美元|usd|\$|￥)\b", title, flags=re.IGNORECASE):
        negative_hits += 2
    if re.search(r"\b(pd|usb-c|wifi|bluetooth|gaN)\b", title, flags=re.IGNORECASE):
        negative_hits += 1
    if negative_hits >= 2 and positive_hits == 0:
        return True
    return False


def _has_durable_knowledge_signal(*, title: str, body: str) -> bool:
    haystack = " ".join([str(title or ""), str(body or "")]).lower()
    durable_hits = sum(1 for token in KNOWLEDGE_DURABLE_HINTS if token.lower() in haystack)
    if durable_hits > 0:
        return True
    has_versioned_release = bool(
        re.search(r"\b[a-z][a-z0-9._-]*\s+\d+(?:\.\d+){1,3}\b", title, flags=re.IGNORECASE)
    ) or bool(re.search(r"\b\d+(?:\.\d+){1,3}\b", title))
    release_note_hints = ("release note", "changelog", "兼容性", "修复", "fix", "fixed", "compatibility", "更新日志")
    release_hits = sum(1 for token in release_note_hints if token.lower() in haystack)
    if has_versioned_release and release_hits > 0:
        return True
    analysis_hints = ("深度分析", "analysis", "拆解", "复盘", "longread", "白皮书")
    analysis_hits = sum(1 for token in analysis_hints if token.lower() in haystack)
    procedure_hits = sum(1 for token in PROCEDURE_HINTS if token.lower() in haystack)
    return analysis_hits > 0 and procedure_hits > 0


def _has_actionable_knowledge_signal(*, title: str, body: str) -> bool:
    haystack = " ".join([str(title or ""), str(body or "")]).lower()
    operational_hits = sum(1 for token in KNOWLEDGE_OPERATIONAL_HINTS if token.lower() in haystack)
    if operational_hits > 0:
        return True
    has_versioned_release = bool(
        re.search(r"\b[a-z][a-z0-9._-]*\s+\d+(?:\.\d+){1,3}\b", title, flags=re.IGNORECASE)
    ) or bool(re.search(r"\b\d+(?:\.\d+){1,3}\b", title))
    release_note_hints = ("release note", "changelog", "兼容性", "修复", "fix", "fixed", "compatibility", "更新日志")
    release_hits = sum(1 for token in release_note_hints if token.lower() in haystack)
    if has_versioned_release and release_hits > 0:
        return True
    procedure_hits = sum(1 for token in PROCEDURE_HINTS if token.lower() in haystack)
    workflow_hits = sum(
        1
        for token in ("workflow", "部署", "架构", "protocol", "规范", "policy", "回滚", "rollback", "迁移", "migration")
        if token.lower() in haystack
    )
    analysis_hints = ("深度分析", "analysis", "拆解", "复盘", "longread", "白皮书")
    analysis_hits = sum(1 for token in analysis_hints if token.lower() in haystack)
    return workflow_hits > 0 and (procedure_hits > 0 or analysis_hits > 0)


def _needs_chinese_localization(triage_result: TriageResult) -> bool:
    if triage_result.route not in {"knowledge", "review"}:
        return False
    texts = [str(triage_result.primary_topic or "").strip()]
    for candidate in list(triage_result.object_candidates or []):
        texts.append(str(candidate.title or "").strip())
        texts.append(str(candidate.canonical_text or "").strip())
    return any(_text_needs_chinese_localization(text) for text in texts)


def _text_needs_chinese_localization(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    has_cjk = any("\u3400" <= char <= "\u9fff" or "\uf900" <= char <= "\ufaff" for char in text)
    has_latin = bool(re.search(r"[A-Za-z]", text))
    return has_latin and not has_cjk


def _fallback_extract(
    *,
    title: str,
    body: str,
    source_type: str,
    now: datetime | None,
    route: Route = "knowledge",
) -> TriageResult:
    normalized_title = str(title or "").strip() or "未命名条目"
    normalized_body = str(body or "").strip()
    primary_topic = _derive_primary_topic(normalized_title, normalized_body)
    timestamp = (now or datetime.now(UTC)).date().isoformat()
    event_text = normalized_body[:240] if normalized_body else normalized_title
    claim_text = _derive_claim_text(normalized_title, normalized_body)
    procedure_text = _derive_procedure_text(normalized_title, normalized_body)

    return TriageResult(
        route=route,
        primary_topic=primary_topic,
        object_candidates=[
            TriageCandidate(
                object_type="event",
                title=normalized_title,
                canonical_text=f"{timestamp} 事件：{event_text}",
                confidence="mid",
                facets={"source_type": source_type, "topics": [primary_topic]},
            ),
            TriageCandidate(
                object_type="topic",
                title=primary_topic,
                canonical_text=f"主题聚合：{primary_topic}",
                confidence="mid",
                facets={"topics": [primary_topic]},
            ),
            TriageCandidate(
                object_type="claim",
                title=f"{normalized_title} 的结论",
                canonical_text=claim_text,
                confidence="mid",
                facets={"topics": [primary_topic], "derived_from_title": normalized_title},
            ),
            TriageCandidate(
                object_type="procedure",
                title=f"{normalized_title} 的后续方法",
                canonical_text=procedure_text,
                confidence="mid",
                facets={"topics": [primary_topic], "derived_from_title": normalized_title},
            ),
        ],
    )


def _retarget_candidate_topic(candidate: TriageCandidate, primary_topic: str | None) -> TriageCandidate:
    topic = str(primary_topic or "").strip()
    if not topic:
        return candidate
    facets = dict(candidate.facets or {})
    topics = [str(item or "").strip() for item in list(facets.get("topics") or []) if str(item or "").strip()]
    if topic not in topics:
        topics.append(topic)
    if topics:
        facets["topics"] = topics
    if candidate.object_type != "topic":
        return candidate.model_copy(update={"facets": facets})
    return candidate.model_copy(
        update={
            "title": topic,
            "canonical_text": f"主题聚合：{topic}",
            "facets": facets,
        }
    )


def _derive_primary_topic(title: str, body: str) -> str:
    candidates = _extract_topic_candidates(title=title, body=body)
    if candidates:
        return candidates[0]
    haystack = f"{title} {body}".lower()
    if "agent" in haystack:
        return "ai-agents"
    if "deploy" in haystack or "部署" in haystack:
        return "deployment"
    if "security" in haystack or "漏洞" in haystack:
        return "security"
    tokens = re.findall(r"[a-z0-9]+", haystack)
    return tokens[0] if tokens else "general"


def _derive_claim_text(title: str, body: str) -> str:
    primary_topic = _derive_primary_topic(title, body)
    sentences = _split_sentences(body)
    if not sentences and title:
        sentences = [title.strip()]
    if sentences:
        ranked = sorted(
            (
                (_score_summary_sentence(sentence, primary_topic=primary_topic), idx, sentence)
                for idx, sentence in enumerate(sentences)
                if sentence.strip()
            ),
            reverse=True,
        )
        selected = sorted(ranked[:2], key=lambda item: item[1])
        joined = "；".join(item[2].strip() for item in selected if item[2].strip())
        if joined:
            return joined[:220]
    return f"围绕「{primary_topic}」可继续沉淀稳定结论，并补充适用边界。"


def _derive_procedure_text(title: str, body: str) -> str:
    primary_topic = _derive_primary_topic(title, body)
    procedure_lines = _extract_procedure_lines(body)
    if procedure_lines:
        return "；".join(procedure_lines[:2])[:220]
    if "部署" in body or "deploy" in body.lower():
        return "先核对上下文，再进行部署验证与结果记录。"
    if "漏洞" in body or "security" in body.lower():
        return f"围绕「{primary_topic}」先确认影响范围，再补检测、修复和回滚步骤。"
    return f"围绕「{primary_topic}」先补来源校验、关键摘录和适用条件，再决定是否升级为正式知识。"


def _extract_topic_candidates(*, title: str, body: str) -> list[str]:
    scored: Counter[str] = Counter()
    title_segments = _meaningful_segments(title)
    body_segments = _meaningful_segments(body)

    for segment in title_segments:
        candidate = _clean_topic_candidate(segment)
        if candidate:
            scored[candidate] += 12

    for phrase in _keyword_phrases(f"{title}\n{body}"):
        candidate = _clean_topic_candidate(phrase)
        if not candidate:
            continue
        occurrences = _count_occurrences(candidate, title) * 3 + _count_occurrences(candidate, body)
        scored[candidate] += max(1, occurrences)
        if candidate in title_segments:
            scored[candidate] += 6
        if candidate in body_segments:
            scored[candidate] += 2
        if any(char.isdigit() for char in candidate):
            scored[candidate] += 1
        if _contains_cjk(candidate):
            scored[candidate] += min(4, len(candidate) // 2)
        elif " " in candidate or any(ch.isupper() for ch in candidate):
            scored[candidate] += min(3, len(candidate.split()))

    ranked = [
        candidate
        for candidate, score in scored.most_common()
        if score > 0 and candidate not in GENERIC_TOPIC_TERMS
    ]
    return ranked[:5]


def _meaningful_segments(text: str) -> list[str]:
    parts = re.split(r"[\n\r|｜:：/\-—()\[\]【】]+", str(text or ""))
    return [
        cleaned
        for part in parts
        if (cleaned := _clean_topic_candidate(part))
    ]


def _keyword_phrases(text: str) -> list[str]:
    phrases: list[str] = []
    raw = str(text or "")
    for match in re.findall(r"[A-Za-z][A-Za-z0-9.+_-]*(?:\s+[A-Za-z][A-Za-z0-9.+_-]*){0,3}", raw):
        phrases.append(match)
    for match in re.findall(r"[\u4e00-\u9fff]{2,16}", raw):
        phrases.append(match)
    return phrases


def _clean_topic_candidate(text: str) -> str:
    candidate = re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n-_:：,，。；;·")
    if not candidate:
        return ""
    candidate = re.sub(
        r"^(深度分析|分析|观察|快讯|简报|总结|教程|指南|案例|报告|更新|发布|研究|方法论?|一文看懂)\s*[:：\-]?\s*",
        "",
        candidate,
        flags=re.IGNORECASE,
    )
    candidate = candidate.strip(" \t\r\n-_:：,，。；;·")
    lowered = candidate.lower()
    if not candidate or lowered in STOPWORDS_EN:
        return ""
    if len(candidate) == 1:
        return ""
    return candidate[:40]


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])|\n+", str(text or ""))
    return [
        sentence.strip(" \t\r\n-")
        for part in parts
        if (sentence := part.strip())
    ]


def _score_summary_sentence(sentence: str, *, primary_topic: str) -> int:
    score = min(6, max(1, len(sentence) // 18))
    if primary_topic and primary_topic in sentence:
        score += 5
    if any(token in sentence for token in ("发布", "意味着", "说明", "显示", "建议", "需要", "影响")):
        score += 3
    if any(char.isdigit() for char in sentence):
        score += 2
    topic_tokens = [
        token for token in re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]{2,8}", primary_topic)
        if len(token) > 1
    ]
    score += sum(1 for token in topic_tokens if token in sentence)
    return score


def _extract_procedure_lines(body: str) -> list[str]:
    sentences = _split_sentences(body)
    selected: list[str] = []
    for sentence in sentences:
        normalized = sentence.lower()
        if any(hint in normalized for hint in PROCEDURE_HINTS):
            selected.append(sentence[:110])
        if len(selected) >= 2:
            break
    return selected


def _count_occurrences(needle: str, haystack: str) -> int:
    if not needle or not haystack:
        return 0
    if _contains_cjk(needle):
        return haystack.count(needle)
    return haystack.lower().count(needle.lower())


def _contains_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))
