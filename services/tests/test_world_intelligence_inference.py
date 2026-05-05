from __future__ import annotations

import logging
import time

import pytest

import services.app.world_intelligence_inference as inference_module
from services.app.world_intelligence_inference import (
    _run_inference_callable_with_hard_timeout,
    _build_default_cloud_classifier,
    _build_default_cloud_merge_classifier,
    _build_default_cloud_importance_batch,
    _build_default_local_classifier,
    _call_ollama_chat_json,
    _load_world_intelligence_inference_config,
    batch_world_intelligence_classification,
    batch_world_intelligence_importance,
    classify_world_intel_error_kind,
    default_world_intelligence_merge_decision,
    default_world_intelligence_classification,
    default_world_intelligence_importance,
    limit_merge_candidates_for_llm,
    pack_world_intel_story_contexts_by_budget,
    resolve_world_intel_retry_after_seconds,
)


def _sleep_then_return(*, delay_seconds: float, result: dict[str, object]) -> dict[str, object]:
    time.sleep(delay_seconds)
    return dict(result)


def _raise_runtime_error(*, message: str) -> dict[str, object]:
    raise RuntimeError(message)


def test_default_world_intelligence_classification_prefers_local_result_when_confident():
    result = default_world_intelligence_classification(
        event={
            "title_original": "OpenAI launches new agent tooling",
            "snippet_original": "A new agent protocol is released.",
        },
        rule_result={
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.72,
            "title_cn": "OpenAI launches new agent tooling",
            "summary_cn": "A new agent protocol is released.",
        },
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.9,
            "title_cn": "OpenAI 发布新 Agent 工具",
            "summary_cn": "OpenAI 推出面向 Agent 的新协议与工具链。",
        },
        cloud_model_fn=lambda event, candidate: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.99,
        },
    )

    assert result["main_category"] == "科技"
    assert result["classification_source"] == "local_model"
    assert result["topic_tags"] == ["AI", "平台"]
    assert result["title_cn"] == "OpenAI 发布新 Agent 工具"


def test_classify_world_intel_error_kind_marks_timeout_by_stage():
    assert classify_world_intel_error_kind(TimeoutError("Request timed out"), stage="merge") == "merge_timeout"
    assert classify_world_intel_error_kind(RuntimeError("429 too many requests"), stage="classification") == "rate_limit"
    assert classify_world_intel_error_kind(RuntimeError("random failure"), stage="classification") == "other"


def test_resolve_world_intel_retry_after_seconds_uses_stage_specific_overrides():
    retry_after = resolve_world_intel_retry_after_seconds(
        error_kind="merge_timeout",
        stage="merge",
        config={
            "retry_after_seconds": 300,
            "timeout_retry_after_seconds": 900,
            "rate_limit_retry_after_seconds": 1800,
            "merge_timeout_retry_after_seconds": 1200,
        },
    )

    assert retry_after == 1200


def test_run_inference_callable_with_hard_timeout_kills_stuck_child():
    started_at = time.perf_counter()
    with pytest.raises(TimeoutError, match="timed out"):
        _run_inference_callable_with_hard_timeout(
            _sleep_then_return,
            kwargs={
                "delay_seconds": 1.0,
                "result": {"decision": "new_thread", "target_event_id": ""},
            },
            timeout_seconds=0.2,
        )
    elapsed = time.perf_counter() - started_at
    assert elapsed < 1.0


def test_run_inference_callable_with_hard_timeout_preserves_child_error_message():
    with pytest.raises(RuntimeError, match="503 service unavailable"):
        _run_inference_callable_with_hard_timeout(
            _raise_runtime_error,
            kwargs={"message": "503 service unavailable"},
            timeout_seconds=1.0,
        )


def test_build_default_cloud_merge_classifier_uses_hard_timeout(monkeypatch):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        inference_module,
        "_call_openai_json",
        lambda **kwargs: captured.update(kwargs) or {"decision": "new_thread", "target_event_id": ""},
    )

    runner = _build_default_cloud_merge_classifier(
        {
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen",
            "cloud_timeout_seconds": 12,
        }
    )

    assert runner is not None
    result = runner(
        {"story_key": "new-story", "title_original": "新事件"},
        [{"event_id": "wi-1", "title_original": "旧事件", "merge_score": 8.0}],
    )

    assert result == {"decision": "new_thread", "target_event_id": ""}
    assert captured["hard_timeout"] is True
    assert captured["timeout_seconds"] == 12.0


def test_build_default_cloud_classifier_uses_classification_specific_model(monkeypatch):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        inference_module,
        "_call_openai_json",
        lambda **kwargs: captured.update(kwargs) or {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.9,
            "title_cn": "测试标题",
            "summary_cn": "测试摘要。",
        },
    )

    runner = _build_default_cloud_classifier(
        {
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-max-2026-01-23",
            "classification_cloud_model": "kimi-k2.5",
            "cloud_timeout_seconds": 12,
        }
    )

    assert runner is not None
    runner({"title_original": "test", "snippet_original": "snippet"}, {"main_category": "科技"})

    assert captured["model"] == "kimi-k2.5"


def test_build_default_cloud_importance_keeps_general_cloud_model(monkeypatch):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        inference_module,
        "_call_openai_json",
        lambda **kwargs: captured.update(kwargs) or {
            "importance_judgement": "medium",
            "why_included": "测试",
            "summary_cn": "测试摘要。",
        },
    )

    runner = inference_module._build_default_cloud_importance(
        {
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-max-2026-01-23",
            "classification_cloud_model": "kimi-k2.5",
            "cloud_timeout_seconds": 12,
        }
    )

    assert runner is not None
    runner({"story_key": "story-1"}, {"title_cn": "测试标题"})

    assert captured["model"] == "qwen3-max-2026-01-23"


def test_limit_merge_candidates_for_llm_keeps_strongest_candidates_first():
    limited = limit_merge_candidates_for_llm(
        [
            {"event_id": "wi-1", "merge_score": 9.1},
            {"event_id": "wi-2", "merge_score": 7.5},
            {"event_id": "wi-3", "merge_score": 8.3},
        ],
        max_candidates=2,
    )

    assert [item["event_id"] for item in limited] == ["wi-1", "wi-3"]


def test_pack_world_intel_story_contexts_by_budget_skips_over_budget_tail():
    packed = pack_world_intel_story_contexts_by_budget(
        [
            {"story_key": "s1", "group": {"source_count": 1, "sources": [{"url": "a"}]}},
            {"story_key": "s2", "group": {"source_count": 3, "sources": [{"url": "a"}, {"url": "b"}]}},
            {"story_key": "s3", "group": {"source_count": 8, "sources": [{"url": "a"}, {"url": "b"}, {"url": "c"}]}},
        ],
        max_story_budget=2,
        max_context_budget=8,
    )

    assert [item["story_key"] for item in packed] == ["s1", "s2"]


def test_pack_world_intel_story_contexts_by_budget_skips_midstream_heavy_story_and_keeps_later_light_story():
    packed = pack_world_intel_story_contexts_by_budget(
        [
            {"story_key": "s1", "group": {"source_count": 1, "sources": [{"url": "a"}]}},
            {
                "story_key": "s2",
                "group": {
                    "source_count": 5,
                    "sources": [{"url": "a"}, {"url": "b"}, {"url": "c"}],
                },
            },
            {"story_key": "s3", "group": {"source_count": 1, "sources": [{"url": "d"}]}},
        ],
        max_story_budget=3,
        max_context_budget=5,
    )

    assert [item["story_key"] for item in packed] == ["s1", "s3"]


def test_pack_world_intel_story_contexts_by_budget_uses_same_structural_cost_model_as_batch_chunking():
    packed = pack_world_intel_story_contexts_by_budget(
        [
            {
                "story_key": "s1",
                "group": {"source_count": 2, "sources": [{"url": "a"}, {"url": "b"}]},
            },
            {
                "story_key": "s2",
                "group": {"source_count": 2, "sources": [{"url": "c"}, {"url": "d"}]},
            },
            {
                "story_key": "s3",
                "group": {"source_count": 2, "sources": [{"url": "e"}, {"url": "f"}]},
            },
        ],
        max_story_budget=3,
        max_context_budget=6,
    )

    assert [item["story_key"] for item in packed] == ["s1", "s2", "s3"]


def test_default_world_intelligence_merge_decision_keeps_local_fast_path_when_disable_cloud_true():
    result = default_world_intelligence_merge_decision(
        event={
            "event_id": "wi-new",
            "story_key": "cluster:芯片|补贴|深圳|2026-04-16",
            "title_original": "Shenzhen subsidy plan targets more fabs",
            "title_cn": "[待翻译] Shenzhen subsidy plan targets more fabs",
            "main_category": "科技",
            "topic_tags": ["芯片", "产业"],
        },
        candidates=[
            {
                "event_id": "wi-chip",
                "story_key": "legacy_feed:chipmakers|subsidy|2026-04-16",
                "title_original": "China subsidy program expands for chipmakers",
                "title_cn": "中国芯片补贴主线",
                "main_category": "科技",
                "topic_tags": ["芯片", "产业"],
                "merge_score": 7.0,
                "is_near_field": True,
                "last_seen_at": "2026-04-16T08:00:00Z",
            }
        ],
        config={
            "disable_cloud": True,
            "cloud_base_url": "https://api.example.com",
            "cloud_api_key": "secret",
            "cloud_model": "qwen",
        },
        include_meta=True,
    )

    assert result == {"decision": "incremental_update", "target_event_id": "wi-chip", "attempted_cloud": False, "used_cloud": False}


def test_default_world_intelligence_classification_escalates_to_cloud_when_local_confidence_low():
    result = default_world_intelligence_classification(
        event={
            "title_original": "Rare Direct Talks Between Israel and Lebanon Focus on Hezbollah",
            "snippet_original": "A new diplomatic opening emerges alongside security concerns.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.55,
            "title_cn": "Rare Direct Talks Between Israel and Lebanon Focus on Hezbollah",
            "summary_cn": "A new diplomatic opening emerges alongside security concerns.",
        },
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.64,
            "title_cn": "以色列与黎巴嫩罕见直接会谈",
            "summary_cn": "围绕真主党议题出现新的外交窗口。",
        },
        cloud_model_fn=lambda event, candidate: {
            "main_category": "军事",
            "topic_tags": ["冲突", "停火"],
            "classification_confidence": 0.91,
            "title_cn": "以黎围绕真主党问题举行罕见直接会谈",
            "summary_cn": "事件兼具安全与外交属性，但主线更接近军事安全态势变化。",
        },
    )

    assert result["main_category"] == "军事"
    assert result["classification_source"] == "cloud_model"
    assert result["classification_confidence"] == 0.91


def test_default_world_intelligence_classification_falls_back_to_cloud_when_local_runner_times_out():
    result = default_world_intelligence_classification(
        event={
            "title_original": "European leaders discuss emergency energy measures",
            "snippet_original": "Markets and security officials are watching the talks closely.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.55,
            "title_cn": "European leaders discuss emergency energy measures",
            "summary_cn": "Markets and security officials are watching the talks closely.",
        },
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
        },
        local_model_fn=lambda event, candidate: (_ for _ in ()).throw(TimeoutError("local_timeout")),
        cloud_model_fn=lambda event, candidate: {
            "main_category": "经济",
            "topic_tags": ["能源", "市场"],
            "classification_confidence": 0.9,
            "title_cn": "欧洲领导人讨论紧急能源措施",
            "summary_cn": "会谈同时牵动能源价格与区域安全预期。",
        },
    )

    assert result["main_category"] == "经济"
    assert result["classification_source"] == "cloud_model"
    assert result["classification_confidence"] == 0.9


def test_default_world_intelligence_classification_repairs_english_title_and_summary():
    result = default_world_intelligence_classification(
        event={
            "title_original": "Cuba confirms recent talks with visiting US delegation",
            "snippet_original": "Cuban officials confirmed recent talks with a visiting US delegation in Havana.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.55,
            "title_cn": "Cuba confirms recent talks with visiting US delegation",
            "summary_cn": "Cuban officials confirmed recent talks with a visiting US delegation in Havana.",
        },
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
        },
        local_model_fn=lambda event, candidate: {},
        cloud_model_fn=lambda event, candidate: {
            "main_category": "国际",
            "topic_tags": ["外交", "美古关系"],
            "classification_confidence": 0.91,
            "title_cn": "Cuba confirms recent talks with visiting US delegation",
            "summary_cn": "Cuban officials confirmed recent talks with a visiting US delegation in Havana.",
        },
        localization_repair_fn=lambda event, candidate: {
            "title_cn": "古巴证实近期接待美国代表团",
            "summary_cn": "古巴官员证实，哈瓦那近期曾与到访的美国代表团举行会谈。",
        },
    )

    assert result["title_cn"] == "古巴证实近期接待美国代表团"
    assert result["summary_cn"] == "古巴官员证实，哈瓦那近期曾与到访的美国代表团举行会谈。"
    assert result["classification_confidence"] == 0.91
    assert result["localization_repaired"] is True


def test_default_world_intelligence_classification_skips_cloud_when_disable_cloud_is_enabled():
    calls = {"cloud": 0}

    result = default_world_intelligence_classification(
        event={
            "title_original": "European leaders discuss emergency energy measures",
            "snippet_original": "Markets and security officials are watching the talks closely.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.55,
            "title_cn": "European leaders discuss emergency energy measures",
            "summary_cn": "Markets and security officials are watching the talks closely.",
        },
        config={
            "disable_cloud": True,
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": "军事",
            "topic_tags": ["冲突"],
            "classification_confidence": 0.64,
            "title_cn": "欧洲领导人紧急讨论能源与安全措施",
            "summary_cn": "能源与安全议题同时升温。",
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("cloud", calls["cloud"] + 1) or {
            "main_category": "经济",
            "topic_tags": ["能源"],
            "classification_confidence": 0.91,
        },
    )

    assert result["main_category"] == "军事"
    assert result["classification_source"] == "local_model"
    assert result["title_cn"] == "欧洲领导人紧急讨论能源与安全措施"
    assert calls == {"cloud": 0}


def test_default_world_intelligence_classification_logs_warning_when_local_runner_fails(caplog):
    with caplog.at_level(logging.WARNING):
        default_world_intelligence_classification(
            event={
                "title_original": "European leaders discuss emergency energy measures",
                "snippet_original": "Markets and security officials are watching the talks closely.",
            },
            rule_result={
                "main_category": "国际",
                "topic_tags": ["外交"],
                "classification_confidence": 0.55,
                "title_cn": "European leaders discuss emergency energy measures",
                "summary_cn": "Markets and security officials are watching the talks closely.",
            },
            config={
                "cloud_escalation_threshold": 0.82,
                "embedding_base_url": "",
                "embedding_api_key": "",
                "cloud_base_url": "",
                "cloud_api_key": "",
            },
            local_model_fn=lambda event, candidate: (_ for _ in ()).throw(TimeoutError("local_timeout")),
        )

    assert "world_intel_inference_failed" in caplog.text
    assert "stage=classification" in caplog.text


def test_default_world_intelligence_classification_can_use_embedding_vote_when_rules_are_weak():
    result = default_world_intelligence_classification(
        event={
            "title_original": "Nvidia-backed robotics startup expands warehouse deployment",
            "snippet_original": "The rollout signals a larger automation push in logistics.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.55,
            "title_cn": "Nvidia-backed robotics startup expands warehouse deployment",
            "summary_cn": "The rollout signals a larger automation push in logistics.",
        },
        config={
            "embedding_min_confidence": 0.7,
            "local_base_url": "",
            "local_api_key": "",
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
        embedding_vote_fn=lambda event: {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.79,
        },
    )

    assert result["main_category"] == "科技"
    assert result["classification_source"] == "embedding_vote"
    assert result["topic_tags"] == ["机器人"]


def test_default_world_intelligence_classification_skips_cloud_when_embedding_vote_is_already_confident():
    calls = {"cloud": 0}

    result = default_world_intelligence_classification(
        event={
            "title_original": "Nvidia-backed robotics startup expands warehouse deployment",
            "snippet_original": "The rollout signals a larger automation push in logistics.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.55,
            "title_cn": "Nvidia-backed robotics startup expands warehouse deployment",
            "summary_cn": "The rollout signals a larger automation push in logistics.",
        },
        config={
            "embedding_min_confidence": 0.7,
            "cloud_escalation_threshold": 0.82,
            "local_base_url": "",
            "local_api_key": "",
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
        embedding_vote_fn=lambda event: {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.91,
            "title_cn": "英伟达支持的机器人初创公司扩展仓库部署",
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("cloud", calls["cloud"] + 1) or {},
    )

    assert result["main_category"] == "科技"
    assert result["classification_source"] == "embedding_vote"
    assert result["classification_confidence"] == 0.91
    assert calls == {"cloud": 0}


def test_default_world_intelligence_classification_skips_embedding_when_local_is_already_confident():
    calls = {"embedding": 0, "cloud": 0}

    result = default_world_intelligence_classification(
        event={
            "title_original": "OpenAI launches new agent tooling",
            "snippet_original": "A new agent protocol is released.",
        },
        rule_result={
            "main_category": "科技",
            "topic_tags": ["AI"],
            "classification_confidence": 0.62,
            "title_cn": "OpenAI launches new agent tooling",
            "summary_cn": "A new agent protocol is released.",
        },
        config={
            "embedding_min_confidence": 0.7,
            "cloud_escalation_threshold": 0.82,
            "embedding_vote_mode": "always",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
            "classification_confidence": 0.9,
            "title_cn": "OpenAI 发布新 Agent 工具",
            "summary_cn": "OpenAI 推出面向 Agent 的新协议与工具链。",
        },
        embedding_vote_fn=lambda event: calls.__setitem__("embedding", calls["embedding"] + 1) or {
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.93,
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("cloud", calls["cloud"] + 1) or {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.99,
        },
    )

    assert result["main_category"] == "科技"
    assert result["classification_source"] == "local_model"
    assert result["classification_confidence"] == 0.9
    assert calls == {"embedding": 0, "cloud": 0}


def test_default_world_intelligence_classification_tries_embedding_after_local_when_local_is_still_weak():
    calls: list[str] = []

    result = default_world_intelligence_classification(
        event={
            "title_original": "Warehouse robotics startup expands deployment",
            "snippet_original": "The rollout signals a larger automation push in logistics.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.55,
            "title_cn": "Warehouse robotics startup expands deployment",
            "summary_cn": "The rollout signals a larger automation push in logistics.",
        },
        config={
            "embedding_min_confidence": 0.7,
            "cloud_escalation_threshold": 0.82,
            "embedding_vote_mode": "always",
        },
        local_model_fn=lambda event, candidate: calls.append("local") or {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.68,
            "title_cn": "仓储机器人初创公司扩大部署",
            "summary_cn": "自动化物流部署继续扩张。",
        },
        embedding_vote_fn=lambda event: calls.append("embedding") or {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.79,
        },
        cloud_model_fn=lambda event, candidate: calls.append("cloud") or {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.99,
        },
    )

    assert result["main_category"] == "国际"
    assert result["classification_source"] == "cloud_model"
    assert result["classification_confidence"] == 0.99
    assert calls == ["local", "embedding", "cloud"]


def test_default_world_intelligence_classification_auto_disables_embedding_on_same_ollama_root():
    calls: list[str] = []

    result = default_world_intelligence_classification(
        event={
            "title_original": "Warehouse robotics startup expands deployment",
            "snippet_original": "The rollout signals a larger automation push in logistics.",
        },
        rule_result={
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.55,
            "title_cn": "Warehouse robotics startup expands deployment",
            "summary_cn": "The rollout signals a larger automation push in logistics.",
        },
        config={
            "local_base_url": "http://127.0.0.1:11434/v1",
            "local_api_key": "ollama",
            "local_model": "qwen3.5:2b",
            "embedding_base_url": "http://127.0.0.1:11434/v1/",
            "embedding_api_key": "ollama",
            "embedding_model": "bge-m3",
            "embedding_vote_mode": "auto",
            "cloud_escalation_threshold": 0.82,
        },
        local_model_fn=lambda event, candidate: calls.append("local") or {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.68,
            "title_cn": "仓储机器人初创公司扩大部署",
            "summary_cn": "自动化物流部署继续扩张。",
        },
        embedding_vote_fn=lambda event: calls.append("embedding") or {
            "main_category": "科技",
            "topic_tags": ["机器人"],
            "classification_confidence": 0.79,
        },
        cloud_model_fn=lambda event, candidate: calls.append("cloud") or {
            "main_category": "国际",
            "topic_tags": ["外交"],
            "classification_confidence": 0.99,
        },
    )

    assert result["main_category"] == "国际"
    assert result["classification_source"] == "cloud_model"
    assert result["classification_confidence"] == 0.99
    assert calls == ["local", "cloud"]


def test_default_world_intelligence_importance_uses_cloud_judge_for_multi_source_event():
    result = default_world_intelligence_importance(
        group={
            "title_original": "Federal Reserve signals delayed rate cuts",
            "snippet_original": "Markets reprice expectations after the latest remarks.",
            "source_count": 4,
            "sources": [{"publisher": "Reuters"}, {"publisher": "BBC"}],
        },
        rule_result={
            "importance_judgement": "medium",
            "why_included": "过去24小时内出现多源重复，具备进入主图价值",
            "summary_cn": "市场重新评估降息路径。",
        },
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
        cloud_model_fn=lambda group, candidate: {
            "importance_judgement": "high",
            "why_included": "美联储路径变化会直接影响全球定价与风险偏好。",
            "summary_cn": "美联储推迟降息预期，带动全球市场重新定价。",
        },
    )

    assert result["importance_judgement"] == "high"
    assert result["importance_source"] == "cloud_model"
    assert "重新定价" in result["summary_cn"]


def test_default_world_intelligence_importance_uses_cloud_for_single_source_authority_event():
    result = default_world_intelligence_importance(
        group={
            "title_original": "Federal Reserve warns of renewed inflation pressure",
            "snippet_original": "Reuters reports policymakers may delay rate cuts after fresh inflation data.",
            "source_count": 1,
            "sources": [{"publisher": "Reuters", "url": "https://example.com/reuters-fed"}],
        },
        rule_result={
            "importance_judgement": "medium",
            "why_included": "单一权威来源已给出具有全球定价影响的宏观信号",
            "summary_cn": "权威媒体披露美联储对通胀风险的最新判断。",
        },
        config={
            "importance_cloud_min_sources": 2,
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
        cloud_model_fn=lambda group, candidate: {
            "importance_judgement": "high",
            "why_included": "美联储路径变化会直接影响全球利率与风险资产定价。",
            "summary_cn": "美联储警告通胀压力回升，全球降息预期再度后移。",
        },
    )

    assert result["importance_judgement"] == "high"
    assert result["importance_source"] == "cloud_model"
    assert "通胀压力回升" in result["summary_cn"]


def test_batch_world_intelligence_classification_uses_single_cloud_batch_for_multiple_events():
    calls = {"batch": 0, "single": 0}

    results = batch_world_intelligence_classification(
        items=[
            {
                "event": {
                    "story_key": "story-1",
                    "title_original": "OpenAI launches new agent tooling",
                    "snippet_original": "Protocol enters product phase.",
                },
                "rule_result": {
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "classification_confidence": 0.55,
                    "title_cn": "OpenAI launches new agent tooling",
                    "summary_cn": "Protocol enters product phase.",
                },
            },
            {
                "event": {
                    "story_key": "story-2",
                    "title_original": "Missile defense drill widens in region",
                    "snippet_original": "Security officials watch the escalation.",
                },
                "rule_result": {
                    "main_category": "国际",
                    "topic_tags": ["国际"],
                    "classification_confidence": 0.55,
                    "title_cn": "Missile defense drill widens in region",
                    "summary_cn": "Security officials watch the escalation.",
                },
            },
            {
                "event": {
                    "story_key": "story-3",
                    "title_original": "Markets await inflation data",
                    "snippet_original": "Investors reprice rate expectations.",
                },
                "rule_result": {
                    "main_category": "经济",
                    "topic_tags": ["通胀"],
                    "classification_confidence": 0.83,
                    "title_cn": "市场等待通胀数据",
                    "summary_cn": "投资者重新评估利率路径。",
                },
            },
        ],
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": candidate["main_category"],
            "topic_tags": candidate["topic_tags"],
            "classification_confidence": 0.61,
            "title_cn": candidate["title_cn"],
            "summary_cn": candidate["summary_cn"],
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=lambda payloads: calls.__setitem__("batch", calls["batch"] + 1) or [
            {
                "item_id": str(payloads[0]["item_id"]),
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "classification_confidence": 0.91,
                "title_cn": "OpenAI 发布新 Agent 工具",
                "summary_cn": "OpenAI 将 Agent 协议推进到产品化阶段。",
            },
            {
                "item_id": str(payloads[1]["item_id"]),
                "main_category": "军事冲突",
                "topic_tags": ["导弹防御"],
                "classification_confidence": 0.9,
                "title_cn": "地区导弹防御演习扩大",
                "summary_cn": "演习升级引发周边安全部门关注。",
            },
        ],
    )

    assert [item["classification_source"] for item in results] == ["cloud_model", "cloud_model", "rules"]
    assert results[0]["title_cn"] == "OpenAI 发布新 Agent 工具"
    assert results[1]["main_category"] == "军事"
    assert results[1]["topic_tags"][0] == "军事"
    assert results[2]["title_cn"] == "市场等待通胀数据"
    assert calls == {"batch": 1, "single": 0}


def test_batch_world_intelligence_classification_repairs_untranslated_items_after_batch():
    results = batch_world_intelligence_classification(
        items=[
            {
                "event": {
                    "story_key": "story-1",
                    "title_original": "China bets on RISC-V in global AI race",
                    "snippet_original": "China is expanding its RISC-V ecosystem as part of the AI hardware push.",
                },
                "rule_result": {
                    "main_category": "科技",
                    "topic_tags": ["芯片"],
                    "classification_confidence": 0.55,
                    "title_cn": "China bets on RISC-V in global AI race",
                    "summary_cn": "China is expanding its RISC-V ecosystem as part of the AI hardware push.",
                },
            },
            {
                "event": {
                    "story_key": "story-2",
                    "title_original": "Markets await inflation data",
                    "snippet_original": "Investors reprice rate expectations.",
                },
                "rule_result": {
                    "main_category": "经济",
                    "topic_tags": ["通胀"],
                    "classification_confidence": 0.83,
                    "title_cn": "市场等待通胀数据",
                    "summary_cn": "投资者重新评估利率路径。",
                },
            },
        ],
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        local_model_fn=lambda event, candidate: {},
        cloud_batch_model_fn=lambda items: [
            {
                "item_id": "story-1",
                "main_category": "科技",
                "topic_tags": ["芯片", "AI"],
                "classification_confidence": 0.92,
                "title_cn": "China bets on RISC-V in global AI race",
                "summary_cn": "China is expanding its RISC-V ecosystem as part of the AI hardware push.",
            }
        ],
        cloud_model_fn=lambda event, candidate: {},
        localization_repair_fn=lambda event, candidate: {
            "title_cn": "中国加码 RISC-V 抢占全球 AI 芯片赛道",
            "summary_cn": "中国正完善 RISC-V 生态，希望借此提升 AI 硬件自主能力。",
        }
        if str(event.get("story_key") or "") == "story-1"
        else {},
    )

    assert results[0]["title_cn"] == "中国加码 RISC-V 抢占全球 AI 芯片赛道"
    assert results[0]["summary_cn"] == "中国正完善 RISC-V 生态，希望借此提升 AI 硬件自主能力。"
    assert results[0]["classification_confidence"] == 0.92
    assert results[1]["title_cn"] == "市场等待通胀数据"


def test_batch_world_intelligence_classification_shrinks_failed_batch_before_falling_back_to_single():
    calls = {"batch": [], "single": 0}

    def _batch_runner(payloads):
        calls["batch"].append(len(payloads))
        if len(payloads) > 1:
            raise ValueError("json_parse_exhausted")
        only = payloads[0]
        return [
            {
                "item_id": str(only["item_id"]),
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.9,
                "title_cn": "OpenAI 发布多代理工作流",
                "summary_cn": "OpenAI 发布了新的多代理工作流方案。",
            }
        ]

    results = batch_world_intelligence_classification(
        items=[
            {
                "event": {
                    "story_key": "story-1",
                    "title_original": "OpenAI launches multi-agent workflow",
                    "snippet_original": "The workflow supports orchestration across tools.",
                },
                "rule_result": {
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "classification_confidence": 0.55,
                    "title_cn": "OpenAI launches multi-agent workflow",
                    "summary_cn": "The workflow supports orchestration across tools.",
                },
            },
            {
                "event": {
                    "story_key": "story-2",
                    "title_original": "Anthropic publishes agent safety guidance",
                    "snippet_original": "The guidance covers risk controls and deployment discipline.",
                },
                "rule_result": {
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "classification_confidence": 0.55,
                    "title_cn": "Anthropic publishes agent safety guidance",
                    "summary_cn": "The guidance covers risk controls and deployment discipline.",
                },
            },
        ],
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": candidate["main_category"],
            "topic_tags": candidate["topic_tags"],
            "classification_confidence": 0.61,
            "title_cn": candidate["title_cn"],
            "summary_cn": candidate["summary_cn"],
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=_batch_runner,
    )

    assert [item["classification_source"] for item in results] == ["cloud_model", "cloud_model"]
    assert calls["single"] == 0
    assert calls["batch"][0] == 2
    assert calls["batch"][-2:] == [1, 1]


def test_batch_world_intelligence_classification_retries_sparse_batch_results_before_single_fallback():
    calls = {"batch": [], "single": 0}

    def _batch_runner(payloads):
        calls["batch"].append(len(payloads))
        if len(payloads) == 2:
            return [
                {
                    "item_id": str(payloads[0]["item_id"]),
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "classification_confidence": 0.88,
                    "title_cn": "OpenAI 发布推理代理工具",
                    "summary_cn": "OpenAI 发布了新的推理代理工具。",
                }
            ]
        only = payloads[0]
        return [
            {
                "item_id": str(only["item_id"]),
                "main_category": "政治",
                "topic_tags": ["监管"],
                "classification_confidence": 0.9,
                "title_cn": "欧盟发布人工智能监管指引",
                "summary_cn": "欧盟发布了新的 AI 监管指引。",
            }
        ]

    results = batch_world_intelligence_classification(
        items=[
            {
                "event": {
                    "story_key": "story-1",
                    "title_original": "OpenAI launches reasoning agents",
                    "snippet_original": "The tooling expands orchestration support.",
                },
                "rule_result": {
                    "main_category": "科技",
                    "topic_tags": ["AI"],
                    "classification_confidence": 0.55,
                    "title_cn": "OpenAI launches reasoning agents",
                    "summary_cn": "The tooling expands orchestration support.",
                },
            },
            {
                "event": {
                    "story_key": "story-2",
                    "title_original": "EU issues new AI compliance guidance",
                    "snippet_original": "The guidance tightens obligations for frontier labs.",
                },
                "rule_result": {
                    "main_category": "国际",
                    "topic_tags": ["国际"],
                    "classification_confidence": 0.55,
                    "title_cn": "EU issues new AI compliance guidance",
                    "summary_cn": "The guidance tightens obligations for frontier labs.",
                },
            },
        ],
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": candidate["main_category"],
            "topic_tags": candidate["topic_tags"],
            "classification_confidence": 0.61,
            "title_cn": candidate["title_cn"],
            "summary_cn": candidate["summary_cn"],
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=_batch_runner,
    )

    assert [item["classification_source"] for item in results] == ["cloud_model", "cloud_model"]
    assert results[1]["main_category"] == "政治"
    assert calls == {"batch": [2, 1], "single": 0}


def test_batch_world_intelligence_classification_retries_text_rate_limit_errors_before_success():
    calls = {"batch": 0, "single": 0}

    def _batch_runner(payloads):
        calls["batch"] += 1
        if calls["batch"] == 1:
            raise RuntimeError("Error code: 429 - concurrency allocated quota exceeded")
        return [
            {
                "item_id": str(item["item_id"]),
                "main_category": "社会",
                "topic_tags": ["公共安全"],
                "classification_confidence": 0.9,
                "title_cn": "多地发布暴雨预警",
                "summary_cn": "多地进入防汛状态。",
            }
            for item in payloads
        ]

    results = batch_world_intelligence_classification(
        items=[
            {
                "event": {
                    "story_key": "story-1",
                    "title_original": "Heavy rain alerts spread across regions",
                    "snippet_original": "Local governments issue flood warnings.",
                },
                "rule_result": {
                    "main_category": "社会",
                    "topic_tags": ["天气"],
                    "classification_confidence": 0.55,
                    "title_cn": "Heavy rain alerts spread across regions",
                    "summary_cn": "Local governments issue flood warnings.",
                },
            },
            {
                "event": {
                    "story_key": "story-2",
                    "title_original": "Emergency teams prepare for river surge",
                    "snippet_original": "Authorities expand flood response.",
                },
                "rule_result": {
                    "main_category": "社会",
                    "topic_tags": ["应急"],
                    "classification_confidence": 0.55,
                    "title_cn": "Emergency teams prepare for river surge",
                    "summary_cn": "Authorities expand flood response.",
                },
            },
        ],
        config={
            "cloud_escalation_threshold": 0.82,
            "embedding_base_url": "",
            "embedding_api_key": "",
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        local_model_fn=lambda event, candidate: {
            "main_category": candidate["main_category"],
            "topic_tags": candidate["topic_tags"],
            "classification_confidence": 0.61,
            "title_cn": candidate["title_cn"],
            "summary_cn": candidate["summary_cn"],
        },
        cloud_model_fn=lambda event, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=_batch_runner,
    )

    assert [item["classification_source"] for item in results] == ["cloud_model", "cloud_model"]
    assert calls == {"batch": 2, "single": 0}


def test_batch_world_intelligence_importance_uses_single_cloud_batch_for_multiple_groups():
    calls = {"batch": 0, "single": 0}

    results = batch_world_intelligence_importance(
        items=[
            {
                "group": {
                    "story_key": "story-1",
                    "title_original": "Federal Reserve signals delayed rate cuts",
                    "snippet_original": "Markets reprice expectations after remarks.",
                    "source_count": 4,
                    "sources": [{"publisher": "Reuters"}, {"publisher": "BBC"}],
                },
                "rule_result": {
                    "importance_judgement": "medium",
                    "why_included": "多源覆盖",
                    "summary_cn": "市场重新评估降息路径。",
                },
            },
            {
                "group": {
                    "story_key": "story-2",
                    "title_original": "Federal Reserve warns of renewed inflation pressure",
                    "snippet_original": "Reuters reports policymakers may delay rate cuts.",
                    "source_count": 1,
                    "sources": [{"publisher": "Reuters", "url": "https://example.com/reuters-fed"}],
                },
                "rule_result": {
                    "importance_judgement": "medium",
                    "why_included": "单一权威宏观信号",
                    "summary_cn": "权威媒体披露美联储最新判断。",
                },
            },
            {
                "group": {
                    "story_key": "story-3",
                    "title_original": "Local festival opens downtown",
                    "snippet_original": "Crowds gather for the opening ceremony.",
                    "source_count": 1,
                    "sources": [{"publisher": "Metro News"}],
                },
                "rule_result": {
                    "importance_judgement": "low",
                    "why_included": "信号偏弱",
                    "summary_cn": "地方节庆新闻。",
                },
            },
        ],
        config={
            "importance_cloud_min_sources": 2,
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
        },
        cloud_model_fn=lambda group, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=lambda payloads: calls.__setitem__("batch", calls["batch"] + 1) or [
            {
                "item_id": str(payloads[0]["item_id"]),
                "importance_judgement": "high",
                "why_included": "美联储路径变化直接影响全球风险定价。",
                "summary_cn": "美联储推迟降息预期，全球市场重新定价。",
            },
            {
                "item_id": str(payloads[1]["item_id"]),
                "importance_judgement": "high",
                "why_included": "单一权威来源触发全球利率预期调整。",
                "summary_cn": "美联储警告通胀压力回升，降息预期后移。",
            },
        ],
    )

    assert [item["importance_source"] for item in results] == ["cloud_model", "cloud_model", "rules"]
    assert results[0]["importance_judgement"] == "high"
    assert "通胀压力回升" in results[1]["summary_cn"]
    assert results[2]["importance_judgement"] == "low"
    assert calls == {"batch": 1, "single": 0}


def test_batch_world_intelligence_importance_recursively_splits_partial_batch_results():
    calls = {"batch": [], "single": 0}

    def _batch_runner(payloads):
        calls["batch"].append(len(payloads))
        if len(payloads) == 2:
            return [
                {
                    "item_id": str(payloads[0]["item_id"]),
                    "importance_judgement": "high",
                    "why_included": "第一条已成功判高重要。",
                    "summary_cn": "第一条完成重要性升级。",
                }
            ]
        if len(payloads) == 1:
            return [
                {
                    "item_id": str(payloads[0]["item_id"]),
                    "importance_judgement": "high",
                    "why_included": "第二条经缩批后成功判高重要。",
                    "summary_cn": "第二条完成重要性升级。",
                }
            ]
        return []

    results = batch_world_intelligence_importance(
        items=[
            {
                "group": {
                    "story_key": "story-1",
                    "title_original": "Federal Reserve signals delayed rate cuts",
                    "snippet_original": "Markets reprice expectations after remarks.",
                    "source_count": 4,
                    "sources": [{"publisher": "Reuters"}, {"publisher": "BBC"}],
                },
                "rule_result": {
                    "importance_judgement": "medium",
                    "why_included": "多源覆盖",
                    "summary_cn": "市场重新评估降息路径。",
                },
            },
            {
                "group": {
                    "story_key": "story-2",
                    "title_original": "Federal Reserve warns of renewed inflation pressure",
                    "snippet_original": "Reuters reports policymakers may delay rate cuts.",
                    "source_count": 3,
                    "sources": [{"publisher": "Reuters"}, {"publisher": "AP"}],
                },
                "rule_result": {
                    "importance_judgement": "medium",
                    "why_included": "权威媒体持续跟进",
                    "summary_cn": "美联储线索继续升温。",
                },
            },
        ],
        config={
            "importance_cloud_min_sources": 2,
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
            "importance_cloud_batch_size": 2,
        },
        cloud_model_fn=lambda group, candidate: calls.__setitem__("single", calls["single"] + 1) or {},
        cloud_batch_model_fn=_batch_runner,
    )

    assert [item["importance_source"] for item in results] == ["cloud_model", "cloud_model"]
    assert calls == {"batch": [2, 1], "single": 0}


def test_default_world_intelligence_merge_decision_escalates_ambiguous_cjk_overlap_to_cloud():
    calls: list[str] = []

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "new-story",
            "title_original": "美联储维持利率不变",
            "main_category": "经济",
            "topic_tags": ["利率"],
        },
        candidates=[
            {
                "event_id": "wi-1",
                "story_key": "old-story",
                "title_original": "美联储会议聚焦利率路径",
                "main_category": "经济",
                "topic_tags": ["利率"],
                "merge_score": 7.0,
                "last_seen_at": "2026-04-15T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
        cloud_model_fn=lambda event, candidates: calls.append(str(candidates[0].get("event_id") or "")) or {
            "decision": "new_thread",
            "target_event_id": "",
        },
    )

    assert result == {"decision": "new_thread", "target_event_id": ""}
    assert calls == ["wi-1"]


def test_default_world_intelligence_merge_decision_falls_back_to_new_thread_when_cloud_review_times_out(monkeypatch):
    monkeypatch.setattr(inference_module, "_LLM_MAX_RETRIES", 0)

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "trump|policy|government",
            "title_original": "特朗普政府游说盟友加入反伊联盟",
            "title_cn": "特朗普政府游说盟友加入反伊联盟",
            "main_category": "国际",
            "topic_tags": ["外交"],
        },
        candidates=[
            {
                "event_id": "wi-trump-iran",
                "story_key": "trump|policy|government",
                "title_original": "特朗普称美伊和平进程取得进展",
                "title_cn": "特朗普称美伊和平进程取得进展",
                "main_category": "政治",
                "topic_tags": ["美国内政"],
                "merge_score": 8.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "https://api.example.com",
            "cloud_api_key": "secret",
            "cloud_model": "qwen",
        },
        cloud_model_fn=lambda event, candidates: (_ for _ in ()).throw(TimeoutError("Request timed out")),
        include_meta=True,
    )

    assert result == {
        "decision": "new_thread",
        "target_event_id": "",
        "attempted_cloud": True,
        "used_cloud": False,
        "cloud_error_kind": "merge_timeout",
        "queue_for_cloud_retry": True,
    }


def test_default_world_intelligence_merge_decision_falls_back_when_cloud_review_is_required_but_disabled():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "trump|policy|government",
            "title_original": "特朗普政府游说盟友加入反伊联盟",
            "title_cn": "特朗普政府游说盟友加入反伊联盟",
            "main_category": "国际",
            "topic_tags": ["外交"],
        },
        candidates=[
            {
                "event_id": "wi-trump-iran",
                "story_key": "trump|policy|government",
                "title_original": "特朗普称美伊和平进程取得进展",
                "title_cn": "特朗普称美伊和平进程取得进展",
                "main_category": "政治",
                "topic_tags": ["美国内政"],
                "merge_score": 8.0,
                "last_seen_at": "2026-04-15T08:00:00Z",
            }
        ],
        config={
            "disable_cloud": True,
            "fail_closed_on_cloud_required": True,
            "cloud_unavailable_error_kind": "merge_timeout",
        },
        include_meta=True,
    )

    assert result == {
        "decision": "new_thread",
        "target_event_id": "",
        "attempted_cloud": False,
        "used_cloud": False,
        "cloud_error_kind": "merge_timeout",
        "queue_for_cloud_retry": True,
    }


def test_default_world_intelligence_merge_decision_links_alias_story_continuation_without_cloud():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "incoming-openai-enterprise-rollout",
            "title_original": "OpenAI broadens enterprise rollout across banks",
            "title_cn": "OpenAI 扩大企业部署到银行场景",
            "main_category": "科技",
            "topic_tags": ["AI", "平台"],
        },
        candidates=[
            {
                "event_id": "wi-openai",
                "story_key": "canonical-openai-agent-rollout",
                "title_original": "OpenAI launches new agent tooling",
                "title_cn": "OpenAI 推出新智能体工具",
                "main_category": "科技",
                "topic_tags": ["AI", "平台"],
                "merge_score": 7.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
                "alias_story_hit": True,
                "alias_title_hit": False,
                "is_near_field": True,
            }
        ],
        config={
            "cloud_base_url": "https://api.example.com",
            "cloud_api_key": "secret",
            "cloud_model": "qwen",
        },
        cloud_model_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("cloud should not be called")),
        include_meta=True,
    )

    assert result == {
        "decision": "incremental_update",
        "target_event_id": "wi-openai",
        "attempted_cloud": False,
        "used_cloud": False,
    }


def test_default_world_intelligence_merge_decision_rejects_cloud_merge_when_titles_have_no_overlap():
    """P0 回归: 云端 LLM 返回 merge 决策，但合并目标与当前事件的标题关键词零重叠、
    且 story_key 完全不同时，必须降级为 new_thread，防止 LLM 基于宽泛语义（例如
    "都与特朗普相关"）把不同主题的事件串线。

    线上案例: wi_37b9abed8973 把"特朗普称伊朗交出浓缩铀"与"澳洲高官否认争端"、
    "中国卫星监视美军基地"等 5 个不同 story_key 的 cn_wire 条目强行合并。
    """
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "trump-iran-uranium",
            "title_original": "特朗普称伊朗同意交出浓缩铀 美伊周末或再次面谈",
            "title_cn": "特朗普称伊朗同意交出浓缩铀 美伊周末或再次面谈",
            "main_category": "国际",
            "topic_tags": ["美伊", "谈判"],
        },
        candidates=[
            {
                "event_id": "wi-trump-aus",
                "story_key": "trump-australia-dispute",
                "title_original": "屡被特朗普批评 澳洲高官否认与特朗普有争端",
                "title_cn": "屡被特朗普批评 澳洲高官否认与特朗普有争端",
                "main_category": "国际",
                "topic_tags": ["澳洲", "外交"],
                # retrieval 分低 (跨主题 candidate 只凭人名共享被召回)
                "merge_score": 3.5,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        # 云端 LLM 错误地判定为 merge（模拟线上的 LLM 过度泛化）
        cloud_model_fn=lambda event, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi-trump-aus",
        },
    )

    # 安全网应当拦截这次错误合并
    assert result["decision"] == "new_thread", (
        f"跨主题串线未被拦截: {result}. 当事件与候选 story_key 完全不同且"
        f"标题核心关键词（浓缩铀/谈判 vs 澳洲/争端）无实质重叠时，不应合并。"
    )


def test_default_world_intelligence_merge_decision_skips_cloud_for_low_evidence_two_token_overlap():
    calls = {"count": 0}

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "israel-economy-pressure",
            "title_original": "Can Israel's economy sustain conflicts on multiple fronts?",
            "title_cn": "以色列经济能否承受多线冲突压力？",
            "main_category": "国际",
            "topic_tags": ["中东"],
        },
        candidates=[
            {
                "event_id": "wi-israel-economy",
                "story_key": "israel-wartime-pressure",
                "title_original": "Israel warns economy faces mounting wartime pressure",
                "title_cn": "以色列警告战时经济压力加剧",
                "main_category": "国际",
                "topic_tags": ["经济"],
                "merge_score": 5.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=lambda event, candidates: calls.__setitem__("count", calls["count"] + 1) or {
            "decision": "incremental_update",
            "target_event_id": "wi-israel-economy",
        },
    )

    assert result == {"decision": "new_thread", "target_event_id": ""}
    assert calls == {"count": 0}


def test_default_world_intelligence_merge_decision_skips_cloud_for_low_signal_same_category_new_thread():
    calls = {"count": 0}

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "fed-liquidity-ops",
            "title_original": "美联储讨论短期流动性安排",
            "title_cn": "美联储讨论短期流动性安排",
            "main_category": "经济",
            "topic_tags": ["流动性"],
        },
        candidates=[
            {
                "event_id": "wi-bond-auction",
                "story_key": "treasury-auction-demand",
                "title_original": "美国国债拍卖需求回升",
                "title_cn": "美国国债拍卖需求回升",
                "main_category": "经济",
                "topic_tags": ["国债"],
                "merge_score": 3.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=lambda event, candidates: calls.__setitem__("count", calls["count"] + 1) or {
            "decision": "incremental_update",
            "target_event_id": "wi-bond-auction",
        },
    )

    assert result == {"decision": "new_thread", "target_event_id": ""}
    assert calls == {"count": 0}


def test_default_world_intelligence_merge_decision_accepts_cloud_merge_with_title_overlap():
    """反向测试: 云端判 merge 且标题核心关键词有重叠时，不应被安全网误杀。"""
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "neshen-21-eva-3",
            "title_original": "神舟二十一号乘组完成第三次出舱任务",
            "title_cn": "神舟二十一号乘组完成第三次出舱任务",
            "main_category": "科技",
            "topic_tags": ["航天"],
        },
        candidates=[
            {
                "event_id": "wi-neshen-eva",
                "story_key": "neshen-eva-prior",
                "title_original": "神舟二十一号航天员完成第三次出舱活动",
                "title_cn": "神舟二十一号航天员完成第三次出舱活动",
                "main_category": "科技",
                "topic_tags": ["航天"],
                "merge_score": 6.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=lambda event, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi-neshen-eva",
        },
    )

    assert result["decision"] == "incremental_update"
    assert result["target_event_id"] == "wi-neshen-eva"


def test_default_world_intelligence_merge_decision_accepts_cloud_merge_with_tail_cjk_title_overlap():
    calls = {"count": 0}

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "green-finance-new",
            "title_original": "",
            "title_cn": "中国央行发布绿色金融支持工具实施细则征求意见稿",
            "main_category": "经济",
            "topic_tags": [],
            "source_count": 1,
            "importance_judgement": "medium",
        },
        candidates=[
            {
                "event_id": "wi-green-finance",
                "story_key": "green-finance-prior",
                "title_original": "",
                "title_cn": "专家解读绿色金融支持工具实施细则影响",
                "main_category": "经济",
                "topic_tags": [],
                "merge_score": 7.0,
                "source_count": 1,
                "importance_judgement": "medium",
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=lambda event, candidates: calls.__setitem__("count", calls["count"] + 1) or {
            "decision": "incremental_update",
            "target_event_id": "wi-green-finance",
        },
    )

    assert result["decision"] == "incremental_update"
    assert result["target_event_id"] == "wi-green-finance"
    assert calls == {"count": 1}


def test_default_world_intelligence_merge_decision_promotes_conflict_escalation_to_turning_update():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "war-thread-next",
            "title_original": "美伊战争爆发",
            "summary_cn": "冲突已从威慑升级为实战。",
            "main_category": "军事冲突",
            "topic_tags": ["中东", "战争"],
        },
        candidates=[
            {
                "event_id": "wi-war",
                "story_key": "war-thread-prev",
                "title_original": "特朗普称战争迫近",
                "summary_cn": "双方军事对抗持续升温。",
                "main_category": "军事冲突",
                "topic_tags": ["中东", "战争"],
                "merge_score": 7.0,
                "last_seen_at": "2026-04-15T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
    )

    assert result == {"decision": "turning_update", "target_event_id": "wi-war"}


def test_default_world_intelligence_merge_decision_keeps_incremental_when_no_turning_signal():
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "war-thread-next",
            "title_original": "特朗普称战争迫近",
            "summary_cn": "双方继续高压对峙。",
            "main_category": "军事冲突",
            "topic_tags": ["中东", "战争"],
        },
        candidates=[
            {
                "event_id": "wi-war",
                "story_key": "war-thread-prev",
                "title_original": "美伊紧张局势升级",
                "summary_cn": "双方继续高压对峙。",
                "main_category": "军事冲突",
                "topic_tags": ["中东", "战争"],
                "merge_score": 7.0,
                "last_seen_at": "2026-04-15T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
        },
    )

    assert result == {"decision": "incremental_update", "target_event_id": "wi-war"}


def test_load_world_intelligence_inference_config_uses_shared_env_and_does_not_enable_retired_local_defaults(tmp_path):
    project_root = tmp_path / "repo"
    knowledge_base_dir = project_root / "knowledge-base"
    solo_agent_dir = project_root / "solo-agent"
    knowledge_base_dir.mkdir(parents=True)
    solo_agent_dir.mkdir(parents=True)

    (knowledge_base_dir / ".env").write_text(
        "\n".join(
            [
                "QWEN_API_KEY=sk-qwen",
                "QWEN_BASE_URL=https://coding.example.com/v1",
                "QWEN_MODEL=qwen3.5-plus",
                "EMBEDDING_MODEL=bge-m3:latest",
                "EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1",
            ]
        ),
        encoding="utf-8",
    )
    (solo_agent_dir / "config.yaml").write_text("", encoding="utf-8")

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={},
    )

    assert config["cloud_api_key"] == "sk-qwen"
    assert config["cloud_base_url"] == "https://coding.example.com/v1"
    assert config["cloud_model"] == ""
    assert config["disable_cloud"] is True
    assert config["local_base_url"] == ""
    assert config["local_api_key"] == ""
    assert config["local_model"] == ""
    assert config["embedding_base_url"] == "https://api.siliconflow.cn/v1"
    assert config["embedding_api_key"] == ""
    assert config["embedding_model"] == "bge-m3:latest"


def test_load_world_intelligence_inference_config_keeps_local_runtime_empty_by_default(tmp_path):
    project_root = tmp_path / "repo"
    solo_agent_dir = project_root / "solo-agent"
    solo_agent_dir.mkdir(parents=True)

    (solo_agent_dir / "config.yaml").write_text("", encoding="utf-8")

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={},
    )

    assert config["local_base_url"] == ""
    assert config["local_api_key"] == ""
    assert config["local_model"] == ""
    assert config["embedding_vote_mode"] == "auto"
    assert config["local_timeout_seconds"] == 45.0
    assert config["cloud_timeout_seconds"] == 45.0


def test_load_world_intelligence_inference_config_can_disable_cloud_via_env(tmp_path):
    project_root = tmp_path / "repo"
    solo_agent_dir = project_root / "solo-agent"
    solo_agent_dir.mkdir(parents=True)

    (solo_agent_dir / "config.yaml").write_text(
        "\n".join(
            [
                "llm:",
                "  model: \"qwen3.5-plus\"",
                "  base_url: \"https://coding.dashscope.aliyuncs.com/v1\"",
            ]
        ),
        encoding="utf-8",
    )

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={
            "WORLD_INTEL_DISABLE_CLOUD": "1",
            "QWEN_API_KEY": "sk-qwen",
            "QWEN_BASE_URL": "https://coding.dashscope.aliyuncs.com/v1",
        },
    )

    assert config["disable_cloud"] is True
    assert config["cloud_api_key"] == ""
    assert config["cloud_base_url"] == ""
    assert config["cloud_model"] == ""


def test_load_world_intelligence_inference_config_does_not_inherit_generic_embedding_defaults(tmp_path):
    project_root = tmp_path / "repo"
    knowledge_base_dir = project_root / "knowledge-base"
    solo_agent_dir = project_root / "solo-agent"
    knowledge_base_dir.mkdir(parents=True)
    solo_agent_dir.mkdir(parents=True)

    (knowledge_base_dir / ".env").write_text(
        "\n".join(
            [
                "EMBEDDING_MODEL=Pro/BAAI/bge-m3",
                "EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1",
            ]
        ),
        encoding="utf-8",
    )
    (solo_agent_dir / "config.yaml").write_text(
        "\n".join(
            [
                "embedding:",
                "  model: \"Pro/BAAI/bge-m3\"",
            ]
        ),
        encoding="utf-8",
    )

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={},
    )

    assert config["embedding_base_url"] == "https://api.siliconflow.cn/v1"
    assert config["embedding_model"] == "Pro/BAAI/bge-m3"


def test_load_world_intelligence_inference_config_caches_identical_lookups(tmp_path, monkeypatch):
    project_root = tmp_path / "repo"
    knowledge_base_dir = project_root / "knowledge-base"
    solo_agent_dir = project_root / "solo-agent"
    knowledge_base_dir.mkdir(parents=True)
    solo_agent_dir.mkdir(parents=True)
    (knowledge_base_dir / ".env").write_text("QWEN_API_KEY=sk-qwen\n", encoding="utf-8")
    (solo_agent_dir / "config.yaml").write_text("", encoding="utf-8")

    import services.app.world_intelligence_inference as inference_module

    inference_module._WORLD_INTEL_CONFIG_CACHE.clear()
    merge_env_calls = {"count": 0}
    original_merge_env_file = inference_module._merge_env_file

    def _counting_merge_env_file(env, path):
        merge_env_calls["count"] += 1
        return original_merge_env_file(env, path)

    monkeypatch.setattr(inference_module, "_merge_env_file", _counting_merge_env_file)

    first = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={"WORLD_INTEL_CLOUD_MODEL": "qwen3.5-plus"},
    )
    second = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={"WORLD_INTEL_CLOUD_MODEL": "qwen3.5-plus"},
    )

    assert first["cloud_model"] == second["cloud_model"] == "qwen3.5-plus"
    assert merge_env_calls == {"count": 1}


def test_load_world_intelligence_inference_config_defaults_classification_model_to_kimi(tmp_path):
    project_root = tmp_path / "repo"
    solo_agent_dir = project_root / "solo-agent"
    solo_agent_dir.mkdir(parents=True)
    (solo_agent_dir / "config.yaml").write_text("", encoding="utf-8")

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={
            "WORLD_INTEL_CLOUD_API_KEY": "secret",
            "WORLD_INTEL_CLOUD_BASE_URL": "https://coding.dashscope.aliyuncs.com/v1",
            "WORLD_INTEL_CLOUD_MODEL": "qwen3-max-2026-01-23",
        },
    )

    assert config["cloud_model"] == "qwen3-max-2026-01-23"
    assert config["classification_cloud_model"] == "kimi-k2.5"


def test_load_world_intelligence_inference_config_reads_enable_thinking_flags(tmp_path):
    project_root = tmp_path / "repo"
    solo_agent_dir = project_root / "solo-agent"
    solo_agent_dir.mkdir(parents=True)
    (solo_agent_dir / "config.yaml").write_text("", encoding="utf-8")

    config = _load_world_intelligence_inference_config(
        project_root=str(project_root),
        env={
            "QWEN_ENABLE_THINKING": "false",
            "WORLD_INTEL_LOCAL_ENABLE_THINKING": "false",
            "WORLD_INTEL_CLOUD_ENABLE_THINKING": "true",
        },
    )

    assert config["local_enable_thinking"] is False
    assert config["cloud_enable_thinking"] is True


def test_call_ollama_chat_json_uses_raw_api_and_think_false():
    captured = {}

    class DummyResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "message": {
                    "content": '{"main_category":"科技","topic_tags":["AI"],"classification_confidence":0.9,"title_cn":"本地标题","summary_cn":"本地摘要"}'
                }
            }

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return DummyResponse()

    result = _call_ollama_chat_json(
        base_url="http://127.0.0.1:11434/v1/",
        model="qwen3.5:2b",
        system_prompt="system",
        user_payload={"event": {"title_original": "OpenAI launches new agent tooling"}},
        timeout_seconds=6,
        http_post=fake_post,
    )

    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["json"]["think"] is False
    assert captured["json"]["stream"] is False
    assert captured["json"]["format"] == "json"
    assert captured["json"]["model"] == "qwen3.5:2b"
    assert result["main_category"] == "科技"


def test_build_default_local_classifier_prompt_demands_human_chinese_headline(monkeypatch):
    captured = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return {
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.9,
            "title_cn": "示例标题",
            "summary_cn": "示例摘要",
        }

    monkeypatch.setattr("services.app.world_intelligence_inference._call_ollama_chat_json", fake_call)

    runner = _build_default_local_classifier(
        {
            "local_base_url": "http://127.0.0.1:11434/v1",
            "local_api_key": "ollama",
            "local_model": "qwen3.5:2b",
            "local_timeout_seconds": 6,
            "timeout_seconds": 6,
        }
    )

    runner(
        {"title_original": "days as military blocks iranian ports", "snippet_original": "Ports remain blocked."},
        {"main_category": "国际", "classification_confidence": 0.55},
    )

    assert "自然、完整、像新闻标题的中文短标题" in captured["system_prompt"]
    assert "不能照抄英文原题" in captured["system_prompt"]


def test_build_default_cloud_classifier_prompt_demands_human_chinese_headline(monkeypatch):
    captured = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return {
            "main_category": "国际",
            "topic_tags": ["国际"],
            "classification_confidence": 0.92,
            "title_cn": "示例标题",
            "summary_cn": "示例摘要",
        }

    monkeypatch.setattr("services.app.world_intelligence_inference._call_openai_json", fake_call)

    runner = _build_default_cloud_classifier(
        {
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
            "cloud_timeout_seconds": 8,
            "timeout_seconds": 8,
        }
    )

    runner(
        {"title_original": "middle east article", "snippet_original": "The report concerns Iran and regional politics."},
        {"main_category": "国际", "classification_confidence": 0.55},
    )

    assert "优先把 title_cn 写成可直接展示的人类可读中文标题" in captured["system_prompt"]
    assert "不要输出 article、archives、live updates" in captured["system_prompt"]


def test_build_default_cloud_importance_batch_compacts_group_payload_for_model_stability(monkeypatch):
    captured = {}

    def fake_call(**kwargs):
        captured.update(kwargs)
        return {
            "results": [
                {
                    "item_id": "probe-1",
                    "importance_judgement": "medium",
                    "why_included": "多源重复覆盖。",
                    "summary_cn": "示例摘要。",
                }
            ]
        }

    monkeypatch.setattr("services.app.world_intelligence_inference._call_openai_json", fake_call)

    runner = _build_default_cloud_importance_batch(
        {
            "cloud_base_url": "https://example.com/v1",
            "cloud_api_key": "secret",
            "cloud_model": "qwen3-coder-next",
            "cloud_timeout_seconds": 8,
            "timeout_seconds": 8,
            "cloud_enable_thinking": False,
        }
    )

    runner(
        [
            {
                "item_id": "probe-1",
                "group": {
                    "title_original": "US warns buyers over Iranian oil sanctions",
                    "snippet_original": "US officials warn Asian buyers of Iranian oil after new sanctions measures.",
                    "source_count": 3,
                    "sources": [
                        {
                            "publisher": "Reuters",
                            "url": "https://www.reuters.com/world/middle-east/example",
                            "title_original": "US warns buyers over Iranian oil sanctions",
                        },
                        {
                            "publisher": "BBC",
                            "url": "https://www.bbc.com/news/example",
                            "title_original": "Iran oil buyers face new US warning",
                        },
                    ],
                },
                "candidate": {
                    "importance_judgement": "medium",
                    "why_included": "多源覆盖",
                    "summary_cn": "原始摘要",
                },
            }
        ]
    )

    payload_group = captured["user_payload"]["items"][0]["group"]
    assert "sources" not in payload_group
    assert payload_group["source_publishers"] == ["Reuters", "BBC"]
    assert payload_group["sample_titles"] == [
        "US warns buyers over Iranian oil sanctions",
        "Iran oil buyers face new US warning",
    ]
    assert payload_group["rough_authority_count"] == 2
    assert captured["enable_thinking"] is False


def test_merge_classification_result_caps_confidence_when_title_cn_is_english():
    """English-only title_cn should be capped to 0.5 to force cloud escalation."""
    from services.app.world_intelligence_inference import _merge_classification_result

    candidate = {
        "main_category": "国际",
        "topic_tags": [],
        "classification_confidence": 0.55,
        "title_cn": "A protest erupts in Paris",
        "summary_cn": "",
    }
    update = {
        "main_category": "国际",
        "topic_tags": ["抗议"],
        "classification_confidence": 0.88,
        "title_cn": "A protest erupts in Paris",  # still English
    }
    result = _merge_classification_result(candidate, update, source="local_llm")
    assert result["classification_confidence"] == 0.5


def test_merge_classification_result_preserves_confidence_when_title_cn_is_chinese():
    """Chinese title_cn should not be capped."""
    from services.app.world_intelligence_inference import _merge_classification_result

    candidate = {
        "main_category": "国际",
        "topic_tags": [],
        "classification_confidence": 0.55,
        "title_cn": "",
        "summary_cn": "",
    }
    update = {
        "main_category": "国际",
        "topic_tags": ["抗议"],
        "classification_confidence": 0.88,
        "title_cn": "巴黎爆发抗议活动",
    }
    result = _merge_classification_result(candidate, update, source="local_llm")
    assert result["classification_confidence"] == 0.88


def test_merge_classification_result_caps_confidence_for_short_title():
    """P1 regression: title_cn shorter than 6 chars caps confidence to 0.4."""
    from services.app.world_intelligence_inference import _merge_classification_result

    candidate = {
        "main_category": "经济",
        "topic_tags": [],
        "classification_confidence": 0.6,
        "title_cn": "",
        "summary_cn": "",
    }
    update = {
        "main_category": "经济",
        "topic_tags": ["油价"],
        "classification_confidence": 0.9,
        "title_cn": "油价知",  # 3 chars — truncated fragment
    }
    result = _merge_classification_result(candidate, update, source="local_llm")
    assert result["classification_confidence"] == 0.4


def test_default_world_intelligence_merge_decision_merges_locally_without_cloud():
    """P0 regression: cloud unavailable lowers threshold, allowing local merge at score >= 5."""
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "econ-new",
            "title_original": "美联储维持利率不变",
            "main_category": "经济",
            "topic_tags": ["利率", "美联储"],
        },
        candidates=[
            {
                "event_id": "wi-econ",
                "story_key": "econ-old",
                "title_original": "美联储会议聚焦利率路径",
                "main_category": "经济",
                "topic_tags": ["利率", "美联储"],
                "merge_score": 5.5,
                "last_seen_at": "2026-04-15T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
            "cloud_model": "",
        },
    )
    assert result["decision"] in ("incremental_update", "duplicate_update")
    assert result["target_event_id"] == "wi-econ"


def test_default_world_intelligence_merge_decision_uses_topic_overlap_when_cloud_unavailable():
    result = default_world_intelligence_merge_decision(
        event={
            "event_id": "wi-new",
            "story_key": "cluster:芯片|补贴|深圳|2026-04-16",
            "title_original": "Shenzhen subsidy plan targets more fabs",
            "title_cn": "[待翻译] Shenzhen subsidy plan targets more fabs",
            "main_category": "科技",
            "topic_tags": ["芯片", "产业"],
        },
        candidates=[
            {
                "event_id": "wi-chip",
                "story_key": "legacy_feed:chipmakers|subsidy|2026-04-16",
                "title_original": "China subsidy program expands for chipmakers",
                "title_cn": "中国芯片补贴主线",
                "main_category": "科技",
                "topic_tags": ["芯片", "产业"],
                "merge_score": 7.0,
                "is_near_field": True,
                "last_seen_at": "2026-04-16T08:00:00Z",
            }
        ],
        config={
            "cloud_base_url": "",
            "cloud_api_key": "",
            "cloud_model": "",
        },
    )

    assert result == {"decision": "incremental_update", "target_event_id": "wi-chip"}


# --- Regression: exact_story category mismatch forces cloud escalation ---

def test_exact_story_different_category_escalates_to_cloud():
    """Regression: exact story_key but different category → local merge blocked,
    must escalate to cloud for review. Prevents person-name collision merges.
    Example: "特朗普政府游说盟友(国际)" ← "特朗普称美伊和平(政治)" same story_key."""
    cloud_calls = []

    def mock_cloud(event, candidates):
        cloud_calls.append(1)
        return {"decision": "new_thread", "target_event_id": ""}

    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "trump|policy|government",
            "title_original": "特朗普政府游说盟友加入反伊联盟",
            "title_cn": "特朗普政府游说盟友加入反伊联盟",
            "main_category": "国际",
            "topic_tags": ["外交"],
        },
        candidates=[
            {
                "event_id": "wi-trump-iran",
                "story_key": "trump|policy|government",
                "title_original": "特朗普称美伊和平进程取得进展",
                "title_cn": "特朗普称美伊和平进程取得进展",
                "main_category": "政治",
                "topic_tags": ["美国内政"],
                "merge_score": 8.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=mock_cloud,
    )
    # Cloud should have been called
    assert len(cloud_calls) == 1, "exact_story + category mismatch should escalate to cloud"
    assert result["decision"] == "new_thread"


def test_exact_story_same_category_merges_locally():
    """Positive test: exact story_key + same category + high overlap → local merge allowed."""
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "iran|sanctions|oil",
            "title_original": "伊朗石油制裁升级 出口量大幅下降",
            "title_cn": "伊朗石油制裁升级 出口量大幅下降",
            "main_category": "国际",
            "topic_tags": ["制裁"],
        },
        candidates=[
            {
                "event_id": "wi-iran-sanction",
                "story_key": "iran|sanctions|oil",
                "title_original": "伊朗石油制裁升级 多国停止进口",
                "title_cn": "伊朗石油制裁升级 多国停止进口",
                "main_category": "国际",
                "topic_tags": ["制裁", "石油"],
                "merge_score": 8.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "", "cloud_api_key": "", "cloud_model": ""},
    )
    assert result["decision"] != "new_thread", "same story_key + same category + high overlap should merge"


def test_merge_guard_fires_on_exact_story_with_zero_overlap():
    """Regression: merge guard must also fire when story_keys match exactly but
    titles have zero real overlap. Cloud LLM says merge → guard should block it."""
    result = default_world_intelligence_merge_decision(
        event={
            "story_key": "australia|profit|stock",
            "title_original": "Australian stocks see profit taking ahead of earnings season",
            "title_cn": "澳洲股市因财报季前获利了结出现回调",
            "main_category": "经济",
            "topic_tags": ["股市"],
        },
        candidates=[
            {
                "event_id": "wi-aus-acquisition",
                "story_key": "australia|profit|stock",
                "title_original": "Australian mining company enters acquisition phase for lithium assets",
                "title_cn": "澳洲矿业公司进入锂矿资产收购阶段",
                "main_category": "经济",
                "topic_tags": ["矿业", "收购"],
                "merge_score": 4.0,
                "last_seen_at": "2026-04-17T08:00:00Z",
            }
        ],
        config={"cloud_base_url": "https://api.example.com", "cloud_api_key": "secret"},
        cloud_model_fn=lambda event, candidates: {
            "decision": "incremental_update",
            "target_event_id": "wi-aus-acquisition",
        },
    )
    assert result["decision"] == "new_thread", (
        "exact_story but zero title overlap: merge guard should block cloud merge"
    )


# ---------------------------------------------------------------------------
# Corrections prompt suffix tests
# ---------------------------------------------------------------------------


class TestBuildCorrectionsPromptSuffix:
    def test_empty_corrections(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        assert _build_corrections_prompt_suffix({}) == ""
        assert _build_corrections_prompt_suffix({"corrections": []}) == ""

    def test_prefers_governance_memory_over_raw_corrections(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix

        suffix = _build_corrections_prompt_suffix(
            {
                "governance_memory": [
                    {
                        "memory_kind": "merge_preference",
                        "summary_text": "涉及 OpenAI 财报时优先拆开公司级事件。",
                    }
                ],
                "corrections": [
                    {"operation_type": "merge", "source_title": "事件A", "target_title": "事件B"},
                ],
            }
        )

        assert "OpenAI 财报" in suffix
        assert "事件A" not in suffix

    def test_merge_correction(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        config = {"corrections": [
            {"operation_type": "merge", "source_title": "事件A", "target_title": "事件B"},
        ]}
        suffix = _build_corrections_prompt_suffix(config)
        assert "合并" in suffix
        assert "事件A" in suffix
        assert "事件B" in suffix

    def test_split_correction(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        config = {"corrections": [
            {"operation_type": "split", "source_title": "复合事件", "target_title": ""},
        ]}
        suffix = _build_corrections_prompt_suffix(config)
        assert "拆分" in suffix
        assert "复合事件" in suffix

    def test_relink_correction(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        config = {"corrections": [
            {"operation_type": "relink", "source_title": "增量A", "target_title": "主事件B"},
        ]}
        suffix = _build_corrections_prompt_suffix(config)
        assert "增量进展" in suffix

    def test_reclassify_correction(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        config = {"corrections": [
            {"operation_type": "reclassify", "source_title": "测试事件", "target_title": "category: 国际→政治"},
        ]}
        suffix = _build_corrections_prompt_suffix(config)
        assert "重分类" in suffix
        assert "测试事件" in suffix

    def test_max_five_corrections(self):
        from services.app.world_intelligence_inference import _build_corrections_prompt_suffix
        config = {"corrections": [
            {"operation_type": "merge", "source_title": f"事件{i}", "target_title": f"目标{i}"}
            for i in range(10)
        ]}
        suffix = _build_corrections_prompt_suffix(config)
        # Should only include first 5
        assert "事件4" in suffix
        assert "事件5" not in suffix
