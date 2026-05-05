"""Tests for narrow relation-layer LLM shadow helpers."""

from solo_agent.core.relation_llm_shadow import (
    build_relation_llm_input_payload,
    build_relation_llm_messages,
    build_relation_llm_shadow_judgements,
    is_relation_llm_shadow_candidate,
    parse_relation_llm_output,
)


def _rule_pair(**overrides):
    payload = {
        "event_id": "event-001",
        "pair_id": "event-001::a1::a2",
        "representative_article_id": "a1",
        "member_article_id": "a2",
        "representative_title": "OpenAI 发布 Sora",
        "member_title": "OpenAI 向更多用户开放 Sora",
        "current_member_role": "incremental",
        "same_event_basis": "cluster_membership_shadow",
        "relation_recommendation": "needs_review",
        "relation_reason": "relation_boundary_uncertain",
        "title_similarity": 0.76,
        "left_action_hint": "launch",
        "right_action_hint": "launch",
        "left_topic_hint": "ai_tech",
        "right_topic_hint": "ai_tech",
        "left_primary_entity": "openai",
        "right_primary_entity": "openai",
        "shared_entity_hints": {"orgs": ["openai"]},
        "new_numeric_hints": [],
        "new_detail_hints": ["开放"],
        "new_focus_hints": ["更多用户"],
    }
    payload.update(overrides)
    return payload


def test_is_relation_llm_shadow_candidate_is_narrow():
    assert is_relation_llm_shadow_candidate(_rule_pair()) is True
    assert is_relation_llm_shadow_candidate(_rule_pair(relation_recommendation="incremental")) is False
    assert is_relation_llm_shadow_candidate(_rule_pair(relation_reason="new_detail_hints")) is False
    assert is_relation_llm_shadow_candidate(_rule_pair(same_event_basis="same_event_embedding_shadow")) is False


def test_is_relation_llm_shadow_candidate_accepts_weak_signal_incremental_pair():
    assert is_relation_llm_shadow_candidate(
        _rule_pair(
            relation_recommendation="incremental",
            relation_reason="new_focus_hints",
            left_action_hint="generic",
            right_action_hint="generic",
            left_topic_hint="other",
            right_topic_hint="other",
            left_primary_entity="",
            right_primary_entity="",
            shared_entity_hints={"orgs": [], "persons": [], "products": [], "countries_regions": ["uk"]},
            new_detail_hints=[],
            new_numeric_hints=[],
            new_focus_hints=["更多用户", "访问范围"],
            title_similarity=0.74,
        )
    ) is True


def test_build_relation_llm_input_payload_exposes_weak_signal_flags():
    payload = build_relation_llm_input_payload(
        _rule_pair(
            relation_recommendation="incremental",
            relation_reason="new_focus_hints",
            left_action_hint="generic",
            right_action_hint="generic",
            left_topic_hint="other",
            right_topic_hint="other",
            left_primary_entity="",
            right_primary_entity="",
            shared_entity_hints={"orgs": [], "persons": [], "products": [], "countries_regions": ["uk"]},
            new_detail_hints=[],
            new_numeric_hints=[],
            new_focus_hints=["更多用户", "访问范围"],
            title_similarity=0.74,
        )
    )

    assert set(payload["weak_signal_flags"]) == {
        "generic_action_pair",
        "generic_topic_pair",
        "missing_primary_entities",
        "region_only_shared_entity_context",
        "focus_only_incremental",
    }


def test_parse_relation_llm_output_accepts_fenced_json():
    parsed = parse_relation_llm_output(
        """```json
        {"label":"incremental","confidence":"high","reason":"新增了开放范围。","evidence_summary":["new_progress_detail"]}
        ```"""
    )

    assert parsed["label"] == "incremental"
    assert parsed["confidence"] == "high"
    assert parsed["evidence_summary"] == ["new_progress_detail"]


def test_build_relation_llm_messages_adds_grounding_constraints():
    messages = build_relation_llm_messages(
        build_relation_llm_input_payload(_rule_pair()),
        prompt_version="relation_shadow_v2",
    )

    assert len(messages) == 2
    assert "严禁脑补输入外事实" in messages[0]["content"]
    assert '"prompt_version": "relation_shadow_v2"' in messages[1]["content"]
    assert "不得改写、替换或脑补输入中的人名、队名、地名、赛事名、机构名" in messages[1]["content"]
    assert "如果 left_primary_entity 或 right_primary_entity 为空，就按未知处理" in messages[1]["content"]


def test_build_relation_llm_messages_v3_adds_weak_signal_policy():
    messages = build_relation_llm_messages(
        build_relation_llm_input_payload(_rule_pair(right_primary_entity="", left_action_hint="generic", right_action_hint="generic")),
        prompt_version="relation_shadow_v3",
    )

    assert "遇到弱证据时必须保守，优先返回 needs_review" in messages[0]["content"]
    assert '"weak_signal_policy"' in messages[1]["content"]
    assert "优先返回 needs_review" in messages[1]["content"]


def test_build_relation_llm_shadow_judgements_scores_and_degrades():
    config = {
        "enabled": True,
        "api_key": "sk-test",
        "model": "qwen-test",
        "base_url": "http://llm.local",
        "max_pairs_per_run": 2,
        "prompt_version": "relation_shadow_v2",
    }

    responses = iter(
        [
            {
                "raw_content": '{"label":"duplicate","confidence":"medium","reason":"只是重述。","evidence_summary":["near_duplicate_rephrase"]}',
                "model": "qwen-test",
            },
            {
                "raw_content": '{"label":"bad","confidence":"medium","reason":"坏输出","evidence_summary":[]}',
                "model": "qwen-test",
            },
        ]
    )

    rows = build_relation_llm_shadow_judgements(
        [
            _rule_pair(pair_id="pair-1"),
            _rule_pair(pair_id="pair-2"),
            _rule_pair(pair_id="pair-3"),
        ],
        config,
        completion_fn=lambda payload, runtime_config: next(responses),
    )

    assert rows is not None
    assert [row["pair_id"] for row in rows] == ["pair-1", "pair-2", "pair-3"]
    assert rows[0]["llm_status"] == "scored"
    assert rows[0]["llm_relation_recommendation"] == "duplicate"
    assert rows[1]["llm_status"] == "invalid_output"
    assert rows[1]["llm_relation_recommendation"] == "needs_review"
    assert rows[2]["llm_status"] == "skipped"
    assert rows[2]["llm_reason"] == "llm_pair_budget_exhausted"


def test_build_relation_llm_shadow_judgements_consumes_spine_quota(monkeypatch):
    monkeypatch.setattr(
        __import__("solo_agent.core.relation_llm_shadow", fromlist=["resolve_runtime_quota"]),
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_pairs_per_run": 1},
    )

    rows = build_relation_llm_shadow_judgements(
        [
            _rule_pair(pair_id="pair-1"),
            _rule_pair(pair_id="pair-2"),
        ],
        {
            "enabled": True,
            "api_key": "sk-test",
            "model": "qwen-test",
            "base_url": "http://llm.local",
        },
        completion_fn=lambda payload, runtime_config: {
            "raw_content": '{"label":"duplicate","confidence":"medium","reason":"只是重述。","evidence_summary":["near_duplicate_rephrase"]}',
            "model": "qwen-test",
        },
    )

    assert rows is not None
    assert rows[0]["llm_status"] == "scored"
    assert rows[1]["llm_status"] == "skipped"
    assert rows[1]["llm_reason"] == "llm_pair_budget_exhausted"


def test_build_relation_llm_shadow_judgements_returns_none_when_disabled():
    rows = build_relation_llm_shadow_judgements(
        [_rule_pair()],
        {"enabled": False},
    )

    assert rows is None


def test_build_relation_llm_shadow_judgements_records_upstream_exception_payload():
    rows = build_relation_llm_shadow_judgements(
        [_rule_pair()],
        {
            "enabled": True,
            "api_key": "sk-test",
            "model": "qwen-test",
            "base_url": "http://llm.local",
        },
        completion_fn=lambda payload, runtime_config: (_ for _ in ()).throw(RuntimeError("gateway 502 bad gateway")),
    )

    assert rows is not None
    assert rows[0]["llm_status"] == "unavailable"
    assert rows[0]["llm_reason"] == "llm_api_unavailable"
    assert rows[0]["response_payload"] == {
        "error_type": "RuntimeError",
        "error_message": "gateway 502 bad gateway",
    }
