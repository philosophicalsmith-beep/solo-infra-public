"""Minimal relation-layer LLM shadow helper."""

from __future__ import annotations

import json
import re
from typing import Any

from openai import OpenAI

from solo_agent.core.spine_quota import resolve_runtime_quota


DEFAULT_PROMPT_VERSION = "relation_shadow_v2"
DEFAULT_MAX_PAIRS_PER_RUN = 8
DEFAULT_MAX_TOKENS = 600
DEFAULT_TEMPERATURE = 0.0
DEFAULT_TIMEOUT_SECONDS = 20
VALID_LABELS = {"duplicate", "incremental", "distinct", "needs_review"}
VALID_CONFIDENCE = {"low", "medium", "high"}
JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.IGNORECASE | re.DOTALL)


def build_relation_llm_weak_signal_flags(pair: dict[str, Any]) -> list[str]:
    """提取 relation pair 中会让规则层显得不稳的弱信号。"""
    flags: list[str] = []
    left_action = str(pair.get("left_action_hint", "") or "")
    right_action = str(pair.get("right_action_hint", "") or "")
    left_topic = str(pair.get("left_topic_hint", "") or "")
    right_topic = str(pair.get("right_topic_hint", "") or "")
    left_primary = str(pair.get("left_primary_entity", "") or "")
    right_primary = str(pair.get("right_primary_entity", "") or "")
    shared_entity_hints = dict(pair.get("shared_entity_hints", {}) or {})
    substantive_shared_entity = bool(
        shared_entity_hints.get("orgs")
        or shared_entity_hints.get("persons")
        or shared_entity_hints.get("products")
    )
    region_only_context = bool(shared_entity_hints.get("countries_regions")) and not substantive_shared_entity
    new_numeric_hints = list(pair.get("new_numeric_hints", []) or [])
    new_detail_hints = list(pair.get("new_detail_hints", []) or [])
    new_focus_hints = list(pair.get("new_focus_hints", []) or [])

    if left_action == "generic" and right_action == "generic":
        flags.append("generic_action_pair")
    if left_topic == "other" and right_topic == "other":
        flags.append("generic_topic_pair")
    if not left_primary and not right_primary:
        flags.append("missing_primary_entities")
    if region_only_context:
        flags.append("region_only_shared_entity_context")
    if new_focus_hints and not new_numeric_hints and not new_detail_hints:
        flags.append("focus_only_incremental")
    return flags


def _is_weak_signal_incremental_candidate(pair: dict[str, Any]) -> bool:
    relation_reason = str(pair.get("relation_reason", "") or "")
    if relation_reason not in {"new_focus_hints", "current_cluster_incremental", "current_duplicate_with_new_focus"}:
        return False
    if list(pair.get("new_numeric_hints", []) or []):
        return False
    if list(pair.get("new_detail_hints", []) or []):
        return False
    if not list(pair.get("new_focus_hints", []) or []):
        return False
    title_similarity = float(pair.get("title_similarity", 0.0) or 0.0)
    if title_similarity >= 0.86:
        return False
    weak_signal_flags = build_relation_llm_weak_signal_flags(pair)
    return bool(weak_signal_flags)


def is_relation_llm_shadow_candidate(pair: dict[str, Any]) -> bool:
    """Return whether this relation pair is eligible for first-pass LLM shadow."""
    if str(pair.get("same_event_basis", "") or "") != "cluster_membership_shadow":
        return False

    relation_recommendation = str(pair.get("relation_recommendation", "") or "")
    relation_reason = str(pair.get("relation_reason", "") or "")
    if relation_recommendation == "needs_review" and relation_reason == "relation_boundary_uncertain":
        return True
    if relation_recommendation == "incremental" and _is_weak_signal_incremental_candidate(pair):
        return True
    return False


def is_relation_llm_full_candidate(pair: dict[str, Any]) -> bool:
    """Return whether this pair should get LLM judgement in full-cluster mode."""
    relation_recommendation = str(pair.get("relation_recommendation", "") or "")
    if not relation_recommendation:
        return False
    if relation_recommendation == "duplicate":
        title_similarity = float(pair.get("title_similarity", 0.0) or 0.0)
        if title_similarity >= 0.95:
            return False
    return True


def _select_eligible_pairs(rule_pairs: list[dict[str, Any]], *, mode: str = "shadow") -> list[dict[str, Any]]:
    if mode == "full_cluster":
        return [pair for pair in rule_pairs if is_relation_llm_full_candidate(pair)]
    return [pair for pair in rule_pairs if is_relation_llm_shadow_candidate(pair)]


def build_relation_llm_shadow_judgements(
    rule_pairs: list[dict[str, Any]],
    llm_config: dict[str, Any] | None,
    completion_fn=None,
    *,
    mode: str = "shadow",
) -> list[dict[str, Any]] | None:
    """Return pair-level LLM shadow judgements for eligible relation pairs.

    Args:
        mode: 'shadow' (conservative) or 'full_cluster' (expanded).
    """
    config = dict(llm_config or {})
    if not config.get("enabled", False):
        return None

    eligible_pairs = _select_eligible_pairs(rule_pairs, mode=mode)
    if completion_fn is None:
        completion_fn = _complete_relation_llm_prompt
    if not eligible_pairs:
        return []

    quota_config = resolve_runtime_quota(
        "relation_llm_shadow",
        runtime_config={"relation_llm_shadow": config},
        required_keys=("max_pairs_per_run",),
    )
    max_pairs_per_run = max(
        1,
        int(
            config.get(
                "max_pairs_per_run",
                quota_config.get("max_pairs_per_run", DEFAULT_MAX_PAIRS_PER_RUN),
            )
            or quota_config.get("max_pairs_per_run", DEFAULT_MAX_PAIRS_PER_RUN)
        ),
    )
    model = str(config.get("model", "") or "")
    api_key = str(config.get("api_key", "") or "").strip()
    prompt_version = str(config.get("prompt_version", DEFAULT_PROMPT_VERSION) or DEFAULT_PROMPT_VERSION)
    config_ready = bool(api_key and model)
    rows: list[dict[str, Any]] = []

    for index, pair in enumerate(eligible_pairs):
        input_payload = build_relation_llm_input_payload(pair)
        row = _base_relation_llm_row(
            pair,
            model=model,
            prompt_version=prompt_version,
            input_payload=input_payload,
        )
        if index >= max_pairs_per_run:
            row["llm_status"] = "skipped"
            row["llm_reason"] = "llm_pair_budget_exhausted"
            rows.append(row)
            continue
        if not config_ready:
            row["llm_status"] = "unavailable"
            row["llm_reason"] = "llm_config_missing"
            rows.append(row)
            continue
        try:
            raw_response = completion_fn(input_payload, config)
            raw_content = str(raw_response.get("raw_content", "") or "")
            row["llm_model"] = str(raw_response.get("model", model) or model)
            row["response_payload"] = {
                "raw_content": raw_content,
                "model": row["llm_model"],
            }
            normalized = parse_relation_llm_output(raw_content)
            row["llm_status"] = "scored"
            row["llm_relation_recommendation"] = normalized["label"]
            row["llm_confidence"] = normalized["confidence"]
            row["llm_reason"] = normalized["reason"]
            row["llm_evidence_summary"] = normalized["evidence_summary"]
        except TimeoutError as exc:
            row["llm_status"] = "timeout"
            row["llm_reason"] = "llm_timeout"
            row["response_payload"] = _build_exception_payload(exc)
        except ValueError as exc:
            row["llm_status"] = "invalid_output"
            row["llm_reason"] = str(exc)
        except Exception as exc:
            row["llm_status"] = "unavailable"
            row["llm_reason"] = "llm_api_unavailable"
            row["response_payload"] = _build_exception_payload(exc)
        rows.append(row)
    return rows


def build_relation_llm_input_payload(pair: dict[str, Any]) -> dict[str, Any]:
    """Build the compact relation payload sent into the LLM shadow prompt."""
    weak_signal_flags = build_relation_llm_weak_signal_flags(pair)
    return {
        "representative_title": str(pair.get("representative_title", "") or ""),
        "member_title": str(pair.get("member_title", "") or ""),
        "current_member_role": str(pair.get("current_member_role", "") or ""),
        "rule_relation_recommendation": str(pair.get("relation_recommendation", "") or ""),
        "rule_relation_reason": str(pair.get("relation_reason", "") or ""),
        "title_similarity": round(float(pair.get("title_similarity", 0.0) or 0.0), 4),
        "left_action_hint": str(pair.get("left_action_hint", "") or ""),
        "right_action_hint": str(pair.get("right_action_hint", "") or ""),
        "left_topic_hint": str(pair.get("left_topic_hint", "") or ""),
        "right_topic_hint": str(pair.get("right_topic_hint", "") or ""),
        "left_primary_entity": str(pair.get("left_primary_entity", "") or ""),
        "right_primary_entity": str(pair.get("right_primary_entity", "") or ""),
        "shared_entity_hints": dict(pair.get("shared_entity_hints", {}) or {}),
        "new_numeric_hints": list(pair.get("new_numeric_hints", []) or []),
        "new_detail_hints": list(pair.get("new_detail_hints", []) or []),
        "new_focus_hints": list(pair.get("new_focus_hints", []) or []),
        "weak_signal_flags": weak_signal_flags,
    }


def build_relation_llm_messages(input_payload: dict[str, Any], prompt_version: str = DEFAULT_PROMPT_VERSION) -> list[dict[str, str]]:
    """Build a compact JSON-only prompt for relation shadow classification."""
    requirements = [
        "只能输出一个 JSON 对象，不要输出额外文字",
        "label 只能是 duplicate / incremental / distinct / needs_review",
        "confidence 只能是 low / medium / high",
        "reason 用简短中文解释",
        "evidence_summary 必须是字符串数组",
        "如果证据不足，不要硬判，返回 needs_review",
        "禁止把标题里的实体改写成别的实体，也禁止根据常识补全标题未写出的事实",
    ]
    decision_checklist = [
        "先比对两条标题和 hints 是否真的描述同一阶段、同一进展或同一结果。",
        "若只有泛化词或信息不够支撑稳定裁决，优先返回 needs_review。",
        "只有输入里明确出现了不同阶段、不同焦点或不同结果，才判 distinct。",
    ]
    instructions = {
        "prompt_version": prompt_version,
        "task": "你在 relation 层判断同一 shadow event cluster 内两篇文章的关系，不判断 same_event。",
        "labels": {
            "duplicate": "基本只是重述，没有实质新信息",
            "incremental": "同一事件的新进展、新事实或实质补充",
            "distinct": "虽然当前在同一 shadow event cluster 中，但语义上更像不同事件",
            "needs_review": "证据不足，不能稳定裁决",
        },
        "grounding_rules": [
            "只能依据 pair 字段里的标题和 hints 判断，不得使用输入之外的常识、背景知识或猜测。",
            "不得改写、替换或脑补输入中的人名、队名、地名、赛事名、机构名；如果无法从输入稳定确认，就返回 needs_review。",
            "reason 和 evidence_summary 只能复述或概括 pair 中已经出现的信息，不得引入新实体、新结果、新时间点、新因果。",
            "如果 left_primary_entity 或 right_primary_entity 为空，就按未知处理，不能自行补全。",
        ],
        "requirements": requirements,
        "decision_checklist": decision_checklist,
        "pair": input_payload,
    }
    system_content = "你是新闻事件 relation shadow 裁决器。你必须严格输出 JSON，只能依据提供的 pair 字段判断，严禁脑补输入外事实。"
    if prompt_version == "relation_shadow_v3":
        requirements.append("如果 primary_entity 缺失、action/topic 只有 generic/other，且没有新的 numeric/detail 证据，不要硬判 distinct 或 incremental，优先返回 needs_review")
        decision_checklist.append("如果 pair 主要依赖 generic/other hints、空 primary_entity 或只有标题字面差异，视为弱证据并优先 needs_review。")
        instructions["weak_signal_policy"] = [
            "当 left_action_hint/right_action_hint 主要是 generic，或 left_topic_hint/right_topic_hint 主要是 other 时，默认证据较弱。",
            "当 left_primary_entity 或 right_primary_entity 为空时，不要自行补全实体边界。",
            "当 new_numeric_hints 和 new_detail_hints 都为空，且只有 new_focus_hints 或标题措辞差异时，优先返回 needs_review。",
            "只有输入里出现明确的新事实、明确的阶段差异或明确的结果差异，才允许给 distinct / incremental。",
        ]
        system_content = "你是新闻事件 relation shadow 裁决器。你必须严格输出 JSON，只能依据提供的 pair 字段判断，严禁脑补输入外事实；遇到弱证据时必须保守，优先返回 needs_review。"
    return [
        {
            "role": "system",
            "content": system_content,
        },
        {
            "role": "user",
            "content": json.dumps(instructions, ensure_ascii=False, indent=2),
        },
    ]


def parse_relation_llm_output(raw_content: str) -> dict[str, Any]:
    """Parse and validate one relation LLM shadow response."""
    parsed = _extract_json_payload(raw_content)
    label = str(parsed.get("label", "") or "").strip()
    confidence = str(parsed.get("confidence", "") or "").strip()
    reason = str(parsed.get("reason", "") or "").strip()
    evidence_summary = parsed.get("evidence_summary", [])
    if isinstance(evidence_summary, str):
        evidence_summary = [evidence_summary]
    if not isinstance(evidence_summary, list):
        raise ValueError("llm_invalid_output")
    evidence_summary = [str(item).strip() for item in evidence_summary if str(item).strip()]
    if label not in VALID_LABELS:
        raise ValueError("llm_invalid_output")
    if confidence not in VALID_CONFIDENCE:
        raise ValueError("llm_invalid_output")
    if not reason:
        raise ValueError("llm_invalid_output")
    return {
        "label": label,
        "confidence": confidence,
        "reason": reason,
        "evidence_summary": evidence_summary,
    }


def _base_relation_llm_row(
    pair: dict[str, Any],
    *,
    model: str,
    prompt_version: str,
    input_payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "event_id": str(pair.get("event_id", "") or ""),
        "pair_id": str(pair.get("pair_id", "") or ""),
        "representative_article_id": str(pair.get("representative_article_id", "") or ""),
        "member_article_id": str(pair.get("member_article_id", "") or ""),
        "representative_title": str(pair.get("representative_title", "") or ""),
        "member_title": str(pair.get("member_title", "") or ""),
        "current_member_role": str(pair.get("current_member_role", "") or ""),
        "same_event_basis": str(pair.get("same_event_basis", "") or ""),
        "rule_relation_recommendation": str(pair.get("relation_recommendation", "") or ""),
        "rule_relation_reason": str(pair.get("relation_reason", "") or ""),
        "title_similarity": float(pair.get("title_similarity", 0.0) or 0.0),
        "left_action_hint": str(pair.get("left_action_hint", "") or ""),
        "right_action_hint": str(pair.get("right_action_hint", "") or ""),
        "left_topic_hint": str(pair.get("left_topic_hint", "") or ""),
        "right_topic_hint": str(pair.get("right_topic_hint", "") or ""),
        "left_primary_entity": str(pair.get("left_primary_entity", "") or ""),
        "right_primary_entity": str(pair.get("right_primary_entity", "") or ""),
        "shared_entity_hints": dict(pair.get("shared_entity_hints", {}) or {}),
        "new_numeric_hints": list(pair.get("new_numeric_hints", []) or []),
        "new_detail_hints": list(pair.get("new_detail_hints", []) or []),
        "new_focus_hints": list(pair.get("new_focus_hints", []) or []),
        "llm_status": "queued",
        "llm_model": model,
        "llm_prompt_version": prompt_version,
        "llm_relation_recommendation": "needs_review",
        "llm_confidence": "low",
        "llm_reason": "",
        "llm_evidence_summary": [],
        "trace_run_id": "",
        "input_payload": input_payload,
        "response_payload": {},
    }


def _complete_relation_llm_prompt(input_payload: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    client = OpenAI(
        api_key=str(config.get("api_key", "") or ""),
        base_url=str(config.get("base_url", "") or "") or None,
    )
    response = client.chat.completions.create(
        model=str(config.get("model", "") or ""),
        messages=build_relation_llm_messages(
            input_payload,
            prompt_version=str(config.get("prompt_version", DEFAULT_PROMPT_VERSION) or DEFAULT_PROMPT_VERSION),
        ),
        temperature=float(config.get("temperature", DEFAULT_TEMPERATURE) or DEFAULT_TEMPERATURE),
        max_tokens=int(config.get("max_tokens", DEFAULT_MAX_TOKENS) or DEFAULT_MAX_TOKENS),
        timeout=float(config.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS) or DEFAULT_TIMEOUT_SECONDS),
    )
    message = response.choices[0].message if response.choices else None
    return {
        "model": str(getattr(response, "model", "") or config.get("model", "") or ""),
        "raw_content": _message_content_to_text(getattr(message, "content", "")),
    }


def _extract_json_payload(raw_content: str) -> dict[str, Any]:
    text = str(raw_content or "").strip()
    if not text:
        raise ValueError("llm_invalid_output")
    fenced_match = JSON_BLOCK_RE.search(text)
    if fenced_match:
        text = fenced_match.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end >= start:
            text = text[start : end + 1]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("llm_invalid_output") from exc
    if not isinstance(payload, dict):
        raise ValueError("llm_invalid_output")
    return payload


def _build_exception_payload(exc: Exception) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "error_type": type(exc).__name__,
        "error_message": str(exc),
    }
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        payload["status_code"] = status_code
    error_code = getattr(exc, "code", None)
    if error_code not in (None, ""):
        payload["error_code"] = str(error_code)
    body = getattr(exc, "body", None)
    if body not in (None, ""):
        try:
            json.dumps(body, ensure_ascii=False)
            payload["error_body"] = body
        except TypeError:
            payload["error_body"] = str(body)
    return payload


def _message_content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict):
                text = item.get("text")
                if text:
                    parts.append(str(text))
                    continue
                inner_text = item.get("content")
                if inner_text:
                    parts.append(str(inner_text))
                    continue
                continue
            text = getattr(item, "text", None)
            if text:
                parts.append(str(text))
        return "\n".join(part for part in parts if part).strip()
    return str(content or "")
