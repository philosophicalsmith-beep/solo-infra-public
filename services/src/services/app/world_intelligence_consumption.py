"""Stable consumption helpers for World Intelligence read models."""

from __future__ import annotations

from typing import Any

from services.app.world_intelligence_config import ROUGH_AUTHORITY_PUBLISHERS
from services.app.world_intelligence_models import assess_title_signal, format_dt, normalize_text

WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME = "world_intelligence_attention_pack_v1"
WORLD_INTELLIGENCE_EVENT_DECISION_CARD_CONTRACT_NAME = "world_intelligence_event_decision_card_v1"
WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME = "world_intelligence_attention_policy_v1"
WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME = "world_intelligence_feedback_v1"

WORLD_INTELLIGENCE_ATTENTION_POLICY_VERSION = "world_intelligence_attention_policy_v1.0"
DEFAULT_PRIORITY_LIMIT = 5
DEFAULT_WATCH_LIMIT = 10
DEFAULT_FOLLOWUP_LIMIT = 5
DEFAULT_WEAK_SIGNAL_LIMIT = 5

_EVENT_DETAIL_CONTRACT_NAME = "world_intelligence_event_detail_v1"
_MARK_READ_CONTRACT_NAME = "world_intelligence_mark_read_v1"
_BATCH_ACTION_CONTRACT_NAME = "preview_world_intelligence_batch_actions_v1"
_GOVERNANCE_PREVIEW_CONTRACT_NAME = "preview_world_intelligence_governance_actions_v1"
_FUTURE_WRITING_CONTRACT_NAME = "future_contract:world_intelligence_writing_signal_v1"
_FUTURE_KNOWLEDGE_CONTRACT_NAME = "future_contract:world_intelligence_knowledge_candidate_v1"


def build_world_intelligence_attention_policy(
    *,
    priority_limit: int = DEFAULT_PRIORITY_LIMIT,
    watch_limit: int = DEFAULT_WATCH_LIMIT,
    followup_limit: int = DEFAULT_FOLLOWUP_LIMIT,
    weak_signal_limit: int = DEFAULT_WEAK_SIGNAL_LIMIT,
    human_reading_budget_minutes: int | None = None,
) -> dict[str, Any]:
    normalized_priority_limit = _positive_int(priority_limit, DEFAULT_PRIORITY_LIMIT)
    normalized_watch_limit = _positive_int(watch_limit, DEFAULT_WATCH_LIMIT)
    normalized_followup_limit = _positive_int(followup_limit, DEFAULT_FOLLOWUP_LIMIT)
    normalized_weak_signal_limit = _positive_int(weak_signal_limit, DEFAULT_WEAK_SIGNAL_LIMIT)
    estimated_minutes = human_reading_budget_minutes
    if estimated_minutes is None:
        estimated_minutes = (
            normalized_priority_limit * 3
            + normalized_followup_limit * 2
            + min(normalized_watch_limit, 5)
            + min(normalized_weak_signal_limit, 3)
        )
    return {
        "contract_name": WORLD_INTELLIGENCE_ATTENTION_POLICY_CONTRACT_NAME,
        "policy_version": WORLD_INTELLIGENCE_ATTENTION_POLICY_VERSION,
        "priority_limit": normalized_priority_limit,
        "watch_limit": normalized_watch_limit,
        "followup_limit": normalized_followup_limit,
        "weak_signal_limit": normalized_weak_signal_limit,
        "human_reading_budget_minutes": _positive_int(estimated_minutes, 30),
        "priority_rules": [
            "unread_or_incremental",
            "high_or_medium_importance",
            "localized_and_traceable",
            "not_dead_letter",
        ],
        "watch_rules": [
            "low_signal_but_active",
            "single_source_or_low_authority",
            "governance_issue_visible_for_operator",
        ],
        "followup_rules": [
            "already_read",
            "multiple_sources_or_timeline_updates",
            "worth_revisiting_without_interrupting_priority_queue",
        ],
        "suppress_rules": [
            "non_frontdoor_category",
            "hotlist_only_topic",
            "localization_pending",
            "low_signal_frontdoor",
            "duplicate_frontdoor",
        ],
    }


def build_world_intel_event_attention_reason(
    event: dict[str, Any],
    *,
    attention_tier: str | None = None,
) -> dict[str, Any]:
    tier = str(attention_tier or event.get("attention_tier") or event.get("frontdoor_visibility_tier") or "").strip()
    source_count = int(event.get("source_count") or event.get("stored_source_count") or 0)
    authority_count = int(event.get("rough_authority_count") or 0)
    timeline_updates_count = int(event.get("timeline_updates_count") or len(event.get("timeline_updates") or event.get("recent_updates") or []))
    frontdoor_state = str(event.get("frontdoor_state") or "")
    governance_state = str(event.get("governance_state") or "")
    suppression_reason = str(event.get("suppression_reason") or "")
    localization_ready = bool(event.get("localization_ready", True))
    title_signal_level = str(event.get("title_signal_level") or assess_title_signal(_event_title(event)).get("level") or "")
    importance = str(event.get("importance_judgement") or "low")

    if not localization_ready or str(event.get("localization_reason") or "") in {"title_pending_translation", "summary_pending_translation"}:
        reason_code = "localization_pending"
        reason_label = "本地化未就绪"
        explanation = "中文标题或摘要未就绪，暂不进入主阅读队列。"
        confidence = "high"
    elif governance_state == "dead_letter" or suppression_reason == "governance_dead_letter":
        reason_code = "needs_governance"
        reason_label = "等待治理"
        explanation = "事件可能存在合并、拆分或归类问题，先交给治理队列判断。"
        confidence = "high"
    elif frontdoor_state == "增量" or timeline_updates_count > 0:
        reason_code = "breaking_increment"
        reason_label = "已有事件的新进展"
        explanation = "这是已跟踪事件的新进展，需要判断是否继续跟进。"
        confidence = "high" if timeline_updates_count > 0 else "medium"
    elif source_count >= 2 and authority_count >= 1:
        reason_code = "multi_source_authority"
        reason_label = "多源权威确认"
        explanation = "多家来源确认，且包含权威来源。"
        confidence = "high"
    elif suppression_reason or tier in {"watch", "weak_signal", "weak_signals"} or title_signal_level in {"weak", "reject"}:
        reason_code = "watch_low_signal"
        reason_label = "低信号观察"
        explanation = "信号偏弱，先放入观察队列或弱信号参考，不打断主阅读。"
        confidence = "medium"
    elif importance in {"high", "critical"}:
        reason_code = "importance_judgement"
        reason_label = "重要性判断"
        explanation = "事件被判定为高重要度，适合进入优先阅读。"
        confidence = "medium"
    else:
        reason_code = "routine_watch"
        reason_label = "常规观察"
        explanation = "事件有一定信息量，但还不足以打断主阅读队列。"
        confidence = "medium"

    return {
        "reason_code": reason_code,
        "reason_label": reason_label,
        "explanation": explanation,
        "evidence": {
            "attention_tier": tier,
            "importance_judgement": importance,
            "source_count": source_count,
            "rough_authority_count": authority_count,
            "timeline_updates_count": timeline_updates_count,
            "frontdoor_state": frontdoor_state,
            "governance_state": governance_state,
            "primary_geo": str(event.get("primary_geo") or ""),
            "main_category": str(event.get("main_category") or ""),
            "trust_state": str((event.get("trust_snapshot") or {}).get("trust_state") or event.get("trust_state") or ""),
            "suppression_reason": suppression_reason,
            "localization_ready": localization_ready,
            "localization_reason": str(event.get("localization_reason") or ""),
            "title_signal_level": title_signal_level,
        },
        "confidence": confidence,
    }


def build_world_intel_event_trust_summary(event: dict[str, Any]) -> dict[str, Any]:
    source_basis = build_world_intel_event_source_basis(event)
    source_count = int(event.get("source_count") or len(source_basis) or event.get("stored_source_count") or 0)
    authority_count = int(event.get("rough_authority_count") or _count_authority_sources(source_basis))
    governance_state = str(event.get("governance_state") or "")
    title_signal = str(event.get("title_signal_level") or assess_title_signal(_event_title(event)).get("level") or "")
    localization_ready = bool(event.get("localization_ready", True))

    risk_flags: list[str] = []
    if governance_state in {"dead_letter", "provisional"}:
        risk_flags.append(f"governance_{governance_state}")
    if not localization_ready or str(event.get("localization_reason") or "") in {"title_pending_translation", "summary_pending_translation"}:
        risk_flags.append("localization_pending")
    if title_signal in {"weak", "reject"}:
        risk_flags.append(f"title_{title_signal}")
    if source_count <= 0:
        risk_flags.append("no_traceable_source")
    trust_snapshot = dict(event.get("trust_snapshot") or {})
    for reason in list(trust_snapshot.get("reasons") or []):
        reason_text = str(reason or "")
        if reason_text in {"no_traceable_source", "event_not_found"} and reason_text not in risk_flags:
            risk_flags.append(reason_text)
    if "llm_only" in str(event.get("why_included") or "").lower():
        risk_flags.append("llm_only_inference")

    if source_count >= 2 and authority_count >= 1:
        level = "high"
        label = "高可信"
        reason = "多源确认，且包含权威来源。"
    elif source_count >= 2:
        level = "medium"
        label = "中等可信"
        reason = "已有多个独立来源，但暂未识别权威来源。"
    elif source_count == 1:
        level = "low"
        label = "低可信"
        reason = "当前只有单一可追溯来源。"
    else:
        level = "unknown"
        label = "可信度未知"
        reason = "缺少可追溯来源，不能把推断当作事实。"

    badges = [
        {
            "kind": "multi_source" if source_count >= 2 else "single_source" if source_count == 1 else "no_traceable_source",
            "label": "多源" if source_count >= 2 else "单源" if source_count == 1 else "无可追溯来源",
            "severity": "good" if source_count >= 2 else "neutral" if source_count == 1 else "warning",
        }
    ]
    if authority_count > 0:
        badges.append({"kind": "authority_source", "label": "含权威来源", "severity": "good"})
    for flag in risk_flags:
        badges.append({"kind": flag, "label": _risk_flag_label(flag), "severity": "warning"})

    return {
        "level": level,
        "label": label,
        "reason": reason,
        "badges": badges,
        "source_count": source_count,
        "authority_count": authority_count,
        "source_basis": source_basis,
        "risk_flags": risk_flags,
        "trust_state": str(trust_snapshot.get("trust_state") or event.get("trust_state") or ""),
    }


def build_world_intel_event_suggested_actions(event: dict[str, Any]) -> list[dict[str, Any]]:
    event_id = str(event.get("event_id") or "")
    frontdoor_state = str(event.get("frontdoor_state") or "")
    governance_state = str(event.get("governance_state") or "")
    suppression_reason = str(event.get("suppression_reason") or "")
    trust = build_world_intel_event_trust_summary(event)
    weak_signal = bool(suppression_reason) or trust["level"] in {"low", "unknown"} or str(event.get("frontdoor_visibility_tier") or "") == "watch"
    actions = [
        _action(
            "inspect_event_detail",
            "查看事件详情",
            "L0",
            _EVENT_DETAIL_CONTRACT_NAME,
            False,
            "先查看完整事件上下文和时间线。",
            {"event_id": event_id},
        ),
        _action(
            "open_source_basis",
            "打开来源依据",
            "L0",
            WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
            False,
            "核对来源列表和摘要依据。",
            {"event_id": event_id, "source_count": trust["source_count"]},
        ),
    ]
    if governance_state in {"dead_letter", "provisional"}:
        actions.append(
            _action(
                "request_governance_preview",
                "预览治理动作",
                "L2",
                _GOVERNANCE_PREVIEW_CONTRACT_NAME,
                True,
                "治理类修改只能进入 preview / approval，不能由建议直接执行。",
                {"event_id": event_id, "governance_state": governance_state},
            )
        )
        return actions

    if frontdoor_state in {"未读", "增量"} and not weak_signal:
        actions.append(
            _action(
                "mark_read",
                "标记已读",
                "L1",
                _MARK_READ_CONTRACT_NAME,
                False,
                "阅读后可关闭该事件的当前注意力。",
                {"event_id": event_id},
            )
        )
    if weak_signal:
        actions.append(
            _action(
                "mute_event",
                "降低打扰",
                "L1",
                WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
                False,
                "低信号事件默认适合静音或保留观察，而不是推入优先队列。",
                {"event_id": event_id, "feedback_type": "mute_event"},
            )
        )
        actions.append(
            _action(
                "keep_watch",
                "保留观察",
                "L0",
                WORLD_INTELLIGENCE_ATTENTION_PACK_CONTRACT_NAME,
                False,
                "继续观察，不立即处置。",
                {"event_id": event_id},
            )
        )
    else:
        actions.append(
            _action(
                "follow_event",
                "持续关注",
                "L1",
                WORLD_INTELLIGENCE_FEEDBACK_CONTRACT_NAME,
                False,
                "把事件作为后续追踪线索记录下来。",
                {"event_id": event_id, "feedback_type": "follow_event"},
            )
        )
    actions.append(
        _action(
            "promote_to_knowledge_candidate",
            "标为知识候选",
            "L1",
            _FUTURE_KNOWLEDGE_CONTRACT_NAME,
            False,
            "本轮只记录候选判断，不直接写知识层。",
            {"event_id": event_id, "feedback_type": "promote_to_knowledge_candidate"},
        )
    )
    actions.append(
        _action(
            "use_for_writing",
            "标为写作素材",
            "L1",
            _FUTURE_WRITING_CONTRACT_NAME,
            False,
            "本轮只给写作信号，不调用创作系统。",
            {"event_id": event_id, "feedback_type": "use_for_writing"},
        )
    )
    if suppression_reason == "duplicate_frontdoor":
        actions.append(
            _action(
                "request_governance_preview",
                "预览重复治理",
                "L2",
                _GOVERNANCE_PREVIEW_CONTRACT_NAME,
                True,
                "疑似重复需要治理 preview，不能自动合并。",
                {"event_id": event_id, "duplicate_of_event_id": str(event.get("duplicate_of_event_id") or "")},
            )
        )
    return actions


def build_world_intel_attention_item(event: dict[str, Any], *, attention_tier: str) -> dict[str, Any]:
    normalized_event = dict(event)
    normalized_event["attention_tier"] = attention_tier
    trust = build_world_intel_event_trust_summary(normalized_event)
    return {
        "event_id": str(normalized_event.get("event_id") or ""),
        "title": _event_title(normalized_event),
        "summary": _event_summary(normalized_event),
        "main_category": str(normalized_event.get("main_category") or ""),
        "primary_geo": str(normalized_event.get("primary_geo") or ""),
        "attention_tier": attention_tier,
        "why_this_matters": build_world_intel_event_attention_reason(normalized_event, attention_tier=attention_tier),
        "trust": trust,
        "suggested_actions": build_world_intel_event_suggested_actions(normalized_event),
        "freshness": build_world_intel_event_freshness(normalized_event),
        "source_basis": trust["source_basis"],
    }


def build_world_intel_compact_attention_item(event: dict[str, Any], *, attention_tier: str) -> dict[str, Any]:
    normalized_event = dict(event)
    normalized_event["attention_tier"] = attention_tier
    return {
        "event_id": str(normalized_event.get("event_id") or ""),
        "title": _event_title(normalized_event),
        "summary": _event_summary(normalized_event),
        "main_category": str(normalized_event.get("main_category") or ""),
        "importance_judgement": str(normalized_event.get("importance_judgement") or ""),
        "frontdoor_state": str(normalized_event.get("frontdoor_state") or ""),
        "attention_tier": attention_tier,
    }


def build_world_intel_event_freshness(event: dict[str, Any]) -> dict[str, Any]:
    timeline_updates_count = int(event.get("timeline_updates_count") or len(event.get("timeline_updates") or event.get("recent_updates") or []))
    return {
        "frontdoor_state": str(event.get("frontdoor_state") or ""),
        "first_seen_at": str(event.get("first_seen_at") or ""),
        "last_seen_at": str(event.get("last_seen_at") or ""),
        "last_material_update_at": str(event.get("last_material_update_at") or ""),
        "material_update_reason": str(event.get("material_update_reason") or ""),
        "timeline_updates_count": timeline_updates_count,
        "is_incremental": str(event.get("frontdoor_state") or "") == "增量" or timeline_updates_count > 0,
    }


def build_world_intel_event_source_basis(event: dict[str, Any], *, limit: int = 8) -> list[dict[str, Any]]:
    basis: list[dict[str, Any]] = []
    for index, source in enumerate(list(event.get("summary_source_basis") or event.get("sources") or [])[:limit], start=1):
        basis.append(
            {
                "index": index,
                "publisher": str(source.get("publisher") or ""),
                "url": str(source.get("url") or ""),
                "source_type": str(source.get("source_type") or ""),
                "published_at": str(source.get("published_at") or ""),
                "title": str(source.get("title_original") or source.get("title_cn") or source.get("title") or ""),
                "is_authority": str(source.get("publisher") or "") in ROUGH_AUTHORITY_PUBLISHERS,
            }
        )
    return basis


def build_world_intel_event_current_state(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "frontdoor_state": str(event.get("frontdoor_state") or ""),
        "attention_state": str(event.get("attention_state") or ""),
        "read_state": str(event.get("read_state") or ""),
        "continuity_state": str(event.get("continuity_state") or ""),
        "importance_judgement": str(event.get("importance_judgement") or ""),
        "governance_state": str(event.get("governance_state") or ""),
        "event_version": int(event.get("event_version") or 1),
    }


def build_world_intel_event_knowledge_candidate(event: dict[str, Any]) -> dict[str, Any]:
    trust = build_world_intel_event_trust_summary(event)
    importance = str(event.get("importance_judgement") or "")
    eligible = trust["level"] in {"high", "medium"} and importance in {"high", "critical", "medium"}
    if eligible and str(event.get("continuity_state") or "") == "continuing":
        lane = "topic_chronicle"
        reason = "事件持续更新且有足够来源，可作为主题编年线索。"
    elif eligible:
        lane = "event_dossier"
        reason = "事件重要且来源基础足够，可作为事件档案候选。"
    else:
        lane = "ignore"
        reason = "当前可信度或重要度不足，先不写入知识层。"
    return {"eligible": eligible, "reason": reason, "suggested_lane": lane}


def build_world_intel_event_writing_signal(event: dict[str, Any]) -> dict[str, Any]:
    trust = build_world_intel_event_trust_summary(event)
    freshness = build_world_intel_event_freshness(event)
    eligible = trust["level"] in {"high", "medium"} and (
        bool(freshness["is_incremental"]) or str(event.get("importance_judgement") or "") in {"high", "critical"}
    )
    return {
        "eligible": eligible,
        "angle_hint": _writing_angle_hint(event) if eligible else "",
        "freshness": freshness,
        "required_context": ["source_basis", "timeline_digest"] if eligible else [],
    }


def _action(
    action_type: str,
    label: str,
    risk_tier: str,
    contract_name: str,
    requires_approval: bool,
    reason: str,
    input_hint: dict[str, Any],
) -> dict[str, Any]:
    return {
        "action_type": action_type,
        "label": label,
        "risk_tier": risk_tier,
        "contract_name": contract_name,
        "requires_approval": requires_approval,
        "reason": reason,
        "input_hint": input_hint,
    }


def _event_title(event: dict[str, Any]) -> str:
    return normalize_text(
        str(event.get("current_theme_title") or event.get("title_cn") or event.get("title_original") or event.get("event_id") or "")
    )


def _event_summary(event: dict[str, Any]) -> str:
    return normalize_text(str(event.get("event_overview") or event.get("summary_cn") or ""))


def _count_authority_sources(source_basis: list[dict[str, Any]]) -> int:
    return sum(1 for source in source_basis if bool(source.get("is_authority")))


def _positive_int(value: int | None, default: int) -> int:
    try:
        normalized = int(value or default)
    except (TypeError, ValueError):
        return int(default)
    return normalized if normalized > 0 else int(default)


def _risk_flag_label(flag: str) -> str:
    labels = {
        "governance_dead_letter": "治理死信",
        "governance_provisional": "治理待确认",
        "localization_pending": "中文信息未就绪",
        "title_weak": "标题偏弱",
        "title_reject": "标题不可用",
        "no_traceable_source": "无可追溯来源",
        "event_not_found": "事件不存在",
        "llm_only_inference": "仅为模型推断",
    }
    return labels.get(flag, flag)


def _writing_angle_hint(event: dict[str, Any]) -> str:
    category = str(event.get("main_category") or "")
    if category:
        return f"{category}事件的新进展与影响"
    return "事件新进展与影响"


def generated_at_text(now=None) -> str:
    return format_dt(now)
