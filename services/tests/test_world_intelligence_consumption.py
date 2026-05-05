from __future__ import annotations

from services.app.world_intelligence_consumption import (
    build_world_intel_attention_item,
    build_world_intel_event_attention_reason,
    build_world_intel_event_suggested_actions,
    build_world_intel_event_trust_summary,
    build_world_intelligence_attention_policy,
)


def test_attention_policy_exposes_budget_and_rules():
    policy = build_world_intelligence_attention_policy()

    assert policy["contract_name"] == "world_intelligence_attention_policy_v1"
    assert policy["priority_limit"] == 5
    assert policy["watch_limit"] == 10
    assert policy["followup_limit"] == 5
    assert policy["weak_signal_limit"] == 5
    assert policy["human_reading_budget_minutes"] > 0
    assert policy["policy_version"]
    assert policy["priority_rules"]
    assert policy["suppress_rules"]


def test_attention_reason_covers_priority_increment_watch_governance_and_localization():
    cases = [
        (
            {"event_id": "multi", "title_cn": "多源确认事件", "source_count": 3, "rough_authority_count": 1},
            "priority",
            "multi_source_authority",
        ),
        (
            {"event_id": "inc", "title_cn": "事件出现新进展", "frontdoor_state": "增量", "timeline_updates_count": 1},
            "followup",
            "breaking_increment",
        ),
        (
            {"event_id": "watch", "title_cn": "信号仍待确认", "source_count": 1, "suppression_reason": "low_signal_frontdoor"},
            "watch",
            "watch_low_signal",
        ),
        (
            {"event_id": "gov", "title_cn": "治理候选", "governance_state": "dead_letter"},
            "watch",
            "needs_governance",
        ),
        (
            {"event_id": "loc", "title_cn": "Translation pending", "localization_ready": False, "localization_reason": "title_pending_translation"},
            "weak_signal",
            "localization_pending",
        ),
    ]

    for event, tier, expected_code in cases:
        reason = build_world_intel_event_attention_reason(event, attention_tier=tier)
        assert reason["reason_code"] == expected_code
        assert reason["reason_label"]
        assert reason["explanation"]
        assert reason["evidence"]["attention_tier"] == tier
        assert reason["confidence"] in {"high", "medium"}


def test_trust_summary_levels_and_risk_flags():
    high = build_world_intel_event_trust_summary(
        {
            "event_id": "high",
            "title_cn": "多源权威事件",
            "source_count": 3,
            "rough_authority_count": 1,
            "sources": [{"publisher": "Reuters", "url": "https://example.com/a"}],
        }
    )
    medium = build_world_intel_event_trust_summary(
        {"event_id": "medium", "title_cn": "多源普通事件", "source_count": 2, "rough_authority_count": 0}
    )
    low = build_world_intel_event_trust_summary(
        {"event_id": "low", "title_cn": "单源事件", "source_count": 1, "rough_authority_count": 0}
    )
    risky = build_world_intel_event_trust_summary(
        {
            "event_id": "risk",
            "title_cn": "4月27日凌晨",
            "source_count": 0,
            "governance_state": "dead_letter",
            "localization_ready": False,
        }
    )

    assert high["level"] == "high"
    assert high["authority_count"] == 1
    assert medium["level"] == "medium"
    assert low["level"] == "low"
    assert risky["level"] == "unknown"
    assert {"governance_dead_letter", "localization_pending", "no_traceable_source"} <= set(risky["risk_flags"])


def test_suggested_actions_cover_l0_l1_l2_and_keep_governance_preview_only():
    normal_actions = build_world_intel_event_suggested_actions(
        {"event_id": "normal", "title_cn": "多源权威事件", "frontdoor_state": "未读", "source_count": 3, "rough_authority_count": 1}
    )
    weak_actions = build_world_intel_event_suggested_actions(
        {"event_id": "weak", "title_cn": "弱信号", "frontdoor_visibility_tier": "watch", "source_count": 1}
    )
    governance_actions = build_world_intel_event_suggested_actions(
        {"event_id": "gov", "title_cn": "待治理事件", "governance_state": "dead_letter", "source_count": 2}
    )

    assert {"L0", "L1"} <= {item["risk_tier"] for item in normal_actions}
    assert any(item["action_type"] == "mark_read" for item in normal_actions)
    assert any(item["action_type"] == "mute_event" for item in weak_actions)
    assert any(item["action_type"] == "keep_watch" for item in weak_actions)
    l2_actions = [item for item in governance_actions if item["risk_tier"] == "L2"]
    assert l2_actions
    assert all(item["action_type"] == "request_governance_preview" for item in l2_actions)
    assert all(item["requires_approval"] is True for item in l2_actions)
    assert not any(item["action_type"] == "mark_read" for item in governance_actions)


def test_attention_item_required_fields_are_stable():
    item = build_world_intel_attention_item(
        {
            "event_id": "wi-1",
            "title_cn": "开放人工智能扩大智能体部署",
            "summary_cn": "智能体协议进入更大范围部署阶段。",
            "main_category": "科技",
            "primary_geo": "world",
            "frontdoor_state": "未读",
            "source_count": 2,
            "rough_authority_count": 1,
            "sources": [{"publisher": "Reuters", "url": "https://example.com/a", "title_original": "OpenAI update"}],
        },
        attention_tier="priority",
    )

    assert {
        "event_id",
        "title",
        "summary",
        "main_category",
        "primary_geo",
        "attention_tier",
        "why_this_matters",
        "trust",
        "suggested_actions",
        "freshness",
        "source_basis",
    } <= set(item)
    assert item["why_this_matters"]["reason_code"]
    assert item["trust"]["level"] == "high"
