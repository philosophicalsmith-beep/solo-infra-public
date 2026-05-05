"""Tests for Wave 1 semantic triage."""

import logging
from types import SimpleNamespace

from services.app.knowledge_pipeline.semantic_triage import (
    _normalize_triage_payload_for_model,
    build_structured_triage_batch_runner,
    build_structured_triage_runner,
    coerce_triage_result_output,
    hydrate_knowledge_result,
    semantic_extract_wave1_objects,
    semantic_route,
)
from services.app.knowledge_pipeline.schemas import TriageBatchResult, TriageResult


def _make_triage_result(
    *,
    route: str = "knowledge",
    primary_topic: str | None = "默认主题",
) -> TriageResult:
    return TriageResult.model_validate(
        {
            "route": route,
            "primary_topic": primary_topic,
            "object_candidates": (
                []
                if route not in {"knowledge", "review"}
                else [
                    {
                        "object_type": "topic",
                        "title": str(primary_topic or "默认主题"),
                        "canonical_text": f"主题聚合：{primary_topic or '默认主题'}",
                    }
                ]
            ),
        }
    )


def _build_batch_runner_with_stubbed_batch_result(
    monkeypatch,
    *,
    parsed: TriageBatchResult,
    localizer=None,
):
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage._call_structured_triage_model",
        lambda **_: parsed,
    )
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage._localize_knowledge_result_via_llm",
        localizer or (lambda **kwargs: kwargs["triage_result"]),
    )
    return build_structured_triage_batch_runner({"qwen_api_key": "sk-test"})


def test_semantic_route_returns_knowledge_for_model_release_note():
    route = semantic_route(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新模型，并说明了适用场景和发布时间。",
        source_type="daily_briefing_archive",
    )

    assert route == "knowledge"


def test_semantic_extract_wave1_objects_returns_candidates():
    triage = semantic_extract_wave1_objects(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新模型，影响 AI agents 领域的工作流设计和部署步骤。",
        source_type="daily_briefing_archive",
    )

    assert triage.route == "knowledge"
    assert triage.primary_topic
    assert triage.object_candidates
    assert {item.object_type for item in triage.object_candidates}.issubset(
        {"event", "topic", "claim", "procedure"}
    )


def test_semantic_extract_wave1_objects_fallback_derives_better_topic_and_claim():
    triage = semantic_extract_wave1_objects(
        title="深度分析：全球供应链重构",
        body=(
            "全球供应链正在向区域化重构，企业开始把关键产能转向东南亚，并重写库存策略。"
            "建议先盘点高依赖节点，再建立多供应商冗余，最后补运输风险预案。"
        ),
        source_type="topic_research_report",
    )

    claim = next(item for item in triage.object_candidates if item.object_type == "claim")
    procedure = next(item for item in triage.object_candidates if item.object_type == "procedure")

    assert triage.primary_topic == "全球供应链重构"
    assert "区域化重构" in claim.canonical_text
    assert "东南亚" in claim.canonical_text
    assert "盘点高依赖节点" in procedure.canonical_text
    assert "多供应商冗余" in procedure.canonical_text


def test_semantic_extract_wave1_objects_fallback_keeps_mixed_entity_topic():
    triage = semantic_extract_wave1_objects(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新模型，并说明这会影响 agent 工作流设计与部署节奏。",
        source_type="daily_briefing_archive",
    )

    assert "OpenAI" in (triage.primary_topic or "")
    claim = next(item for item in triage.object_candidates if item.object_type == "claim")
    assert "agent 工作流" in claim.canonical_text


def test_semantic_route_treats_wiki_compiled_as_knowledge():
    route = semantic_route(
        title="AI Agents Wiki",
        body="这是一份已经编译的主题页。",
        source_type="wiki_compiled",
    )

    assert route == "knowledge"


def test_semantic_route_sends_general_freshrss_knowledge_to_review():
    route = semantic_route(
        title="OpenAI 推出新的订阅方案",
        body="这条资讯主要介绍发布时间、用户覆盖范围和市场反应，属于短周期产品动态。",
        source_type="freshrss_knowledge",
    )

    assert route == "review"


def test_semantic_route_keeps_durable_freshrss_knowledge_signal():
    route = semantic_route(
        title="AI 部署工作流在多租户环境下的回滚规范",
        body="文章总结了部署步骤、回滚顺序、配额约束与审计要求，适合作为长期复用经验。",
        source_type="freshrss_knowledge",
    )

    assert route == "knowledge"


def test_semantic_route_sends_generic_research_freshrss_to_review():
    route = semantic_route(
        title="MIRROR: A Hierarchical Benchmark for Metacognitive Calibration",
        body="This paper presents a benchmark and evaluates large language models with controlled experiments across tasks.",
        source_type="freshrss_knowledge",
    )

    assert route == "review"


def test_build_structured_triage_runner_returns_none_without_llm_config():
    runner = build_structured_triage_runner({})

    assert runner is None


def test_build_structured_triage_batch_runner_returns_none_without_llm_config():
    runner = build_structured_triage_batch_runner({})

    assert runner is None


def test_semantic_extract_downgrades_generic_research_result_from_knowledge_to_review():
    result = semantic_extract_wave1_objects(
        title="MIRROR: A Hierarchical Benchmark for Metacognitive Calibration",
        body="This paper presents a benchmark and evaluates large language models with controlled experiments across tasks.",
        source_type="freshrss_knowledge",
        llm_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="metacognitive calibration",
            object_candidates=[],
        ),
    )

    assert result.route == "review"
    assert result.primary_topic == "metacognitive calibration"


def test_build_structured_triage_runner_uses_openai_structured_output(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            parsed = TriageResult.model_validate(
                {
                    "route": "knowledge",
                    "primary_topic": "ai-agents",
                    "object_candidates": [
                        {
                            "object_type": "claim",
                            "title": "OpenAI 发布新模型的结论",
                            "canonical_text": "这会影响 agent 工作流。",
                            "confidence": "high",
                            "facets": {"topics": ["ai-agents"]},
                        }
                    ],
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        _FakeOpenAI,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen-test",
        }
    )

    result = runner(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新的 agent 模型，并说明工作流影响。",
        source_type="daily_briefing_archive",
    )

    assert result.route == "knowledge"
    assert result.primary_topic == "ai-agents"
    assert result.object_candidates[0].object_type == "claim"


def test_build_structured_triage_runner_repairs_incomplete_knowledge_output(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )
            self.calls = 0

        def _parse(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                parsed = TriageResult.model_validate(
                    {
                        "route": "knowledge",
                        "primary_topic": "ai-agents",
                        "object_candidates": [],
                    }
                )
            else:
                parsed = TriageResult.model_validate(
                    {
                        "route": "knowledge",
                        "primary_topic": "ai-agents",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "ai-agents",
                                "canonical_text": "主题聚合：ai-agents",
                                "confidence": "high",
                                "facets": {"topics": ["ai-agents"]},
                            },
                            {
                                "object_type": "claim",
                                "title": "OpenAI 发布新模型的结论",
                                "canonical_text": "这会影响 agent 工作流。",
                                "confidence": "high",
                                "facets": {"topics": ["ai-agents"]},
                            },
                        ],
                    }
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    fake_client = _FakeOpenAI()
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        lambda **kwargs: fake_client,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen-test",
        }
    )

    result = runner(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新的 agent 模型，并说明工作流影响。",
        source_type="daily_briefing_archive",
    )

    assert fake_client.calls == 3
    assert result.route == "knowledge"
    assert result.primary_topic == "ai-agents"
    assert {item.object_type for item in result.object_candidates} == {"topic", "claim"}


def test_build_structured_triage_runner_normalizes_legacy_candidate_keys(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )
            self.calls = 0

        def _parse(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                parsed = TriageResult.model_validate(
                    {
                        "route": "knowledge",
                        "primary_topic": "Wine 11.7",
                        "object_candidates": [],
                    }
                )
            else:
                parsed = {
                    "route": "knowledge",
                    "primary_topic": "这是一个过长但会被 topic 候选覆盖的主题描述" * 10,
                    "object_candidates": [
                        {
                            "type": "topic",
                            "title": "Wine 11.7",
                            "content": "主题聚合：Wine 11.7",
                        },
                        {
                            "type": "claim",
                            "title": "Wine 11.7 的结论",
                            "content": "Wine 11.7 修复了多项兼容性问题。",
                        },
                    ],
                }
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    fake_client = _FakeOpenAI()
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        lambda **kwargs: fake_client,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen-test",
        }
    )

    result = runner(
        title="Wine 11.7 发布",
        body="Wine 11.7 修复了多项兼容性问题。",
        source_type="freshrss_knowledge",
    )

    assert result.route == "knowledge"
    assert result.primary_topic == "Wine 11.7"
    assert [item.object_type for item in result.object_candidates] == ["topic", "claim"]
    assert result.object_candidates[0].canonical_text == "主题聚合：Wine 11.7"


def test_triage_output_normalizes_domain_object_types_into_supported_schema():
    result = coerce_triage_result_output(
        {
            "route": "knowledge",
            "primary_topic": "MIRROR benchmark",
            "object_candidates": [
                {
                    "object_type": "dataset",
                    "title": "MIRROR 数据集",
                    "canonical_text": "MIRROR 是用于元认知校准研究的数据集。",
                    "facets": {"topics": ["MIRROR"]},
                },
                {
                    "object_type": "method",
                    "title": "层级评估方法",
                    "canonical_text": "论文使用层级任务评估模型校准能力。",
                },
                {
                    "object_type": "theoretical_result",
                    "title": "模型校准结论",
                    "canonical_text": "实验显示大模型在多类任务中存在校准偏差。",
                },
            ],
        }
    )

    assert [item.object_type for item in result.object_candidates] == ["topic", "procedure", "claim"]
    assert result.object_candidates[0].facets["domain_type"] == "dataset"
    assert result.object_candidates[1].facets["domain_type"] == "method"
    assert result.object_candidates[2].facets["domain_type"] == "theoretical_result"


def test_triage_output_replaces_leaky_primary_topic_with_topic_candidate():
    result = coerce_triage_result_output(
        TriageResult.model_validate(
            {
                "route": "knowledge",
                "primary_topic": (
                    "所有字段按要求使用简体中文，满足知识沉淀要求。"
                    "因此 route=knowledge，confidence=high。"
                ),
                "object_candidates": [
                    {
                        "object_type": "topic",
                        "title": "垃圾DNA假说",
                        "canonical_text": "主题聚合：垃圾DNA假说",
                        "confidence": "high",
                    },
                    {
                        "object_type": "claim",
                        "title": "垃圾DNA假说的研究结论",
                        "canonical_text": "相关研究重新讨论非编码 DNA 的功能解释。",
                        "confidence": "high",
                    },
                ],
            }
        )
    )

    assert result.primary_topic == "垃圾DNA假说"
    assert result.object_candidates[0].facets["topics"] == ["垃圾DNA假说"]


def test_batch_triage_output_normalizes_domain_object_types_before_validation():
    normalized = _normalize_triage_payload_for_model(
        model_cls=TriageBatchResult,
        payload={
            "items": [
                {
                    "index": 0,
                    "result": {
                        "route": "knowledge",
                        "primary_topic": "Agent framework",
                        "object_candidates": [
                            {
                                "object_type": "framework",
                                "title": "Agent 框架",
                                "canonical_text": "该材料介绍 Agent 框架的组成。",
                            }
                        ],
                    },
                }
            ]
        },
    )
    parsed = TriageBatchResult.model_validate(normalized)

    candidate = parsed.items[0].result.object_candidates[0]
    assert candidate.object_type == "topic"
    assert candidate.facets["domain_type"] == "framework"


def test_build_structured_triage_runner_passes_disable_thinking_to_siliconflow(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.last_parse_kwargs = None
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            self.last_parse_kwargs = kwargs
            parsed = TriageResult.model_validate(
                {
                    "route": "knowledge",
                    "primary_topic": "ai-agents",
                    "summary": "ok",
                    "reason": "ok",
                    "object_candidates": [],
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    fake_client = _FakeOpenAI()
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        lambda **kwargs: fake_client,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://api.siliconflow.cn/v1",
            "qwen_model": "Qwen/Qwen3.5-27B",
            "qwen_enable_thinking": False,
        }
    )

    result = runner(
        title="OpenAI 发布新模型",
        body="OpenAI 发布了新的 agent 模型，并说明工作流影响。",
        source_type="daily_briefing_archive",
    )

    assert result.route == "knowledge"
    assert fake_client.last_parse_kwargs["extra_body"] == {"enable_thinking": False}


def test_build_structured_triage_batch_runner_uses_openai_structured_output(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            parsed = {
                "items": [
                    {
                        "index": 0,
                        "result": {
                            "route": "knowledge",
                            "primary_topic": "ai-agents",
                            "object_candidates": [],
                        },
                    },
                    {
                        "index": 1,
                        "result": {
                            "route": "archive_only",
                            "primary_topic": None,
                            "object_candidates": [],
                        },
                    },
                ]
            }
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        _FakeOpenAI,
    )

    runner = build_structured_triage_batch_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen-test",
        }
    )

    results = runner(
        materials=[
            {
                "title": "OpenAI 发布新模型",
                "body": "OpenAI 发布了新的 agent 模型，并说明工作流影响。",
                "source_type": "daily_briefing_archive",
            },
            {
                "title": "临时备忘",
                "body": "记一个小想法。",
                "source_type": "scratchpad_note",
            },
        ]
    )

    assert [item.route for item in results] == ["knowledge", "archive_only"]
    assert results[0].primary_topic == "ai-agents"


def test_build_structured_triage_batch_runner_auto_corrects_one_based_indexes(
    monkeypatch,
    caplog,
):
    runner = _build_batch_runner_with_stubbed_batch_result(
        monkeypatch,
        parsed=TriageBatchResult.model_validate(
            {
                "items": [
                    {"index": 1, "result": _make_triage_result(primary_topic="主题 A")},
                    {"index": 2, "result": _make_triage_result(primary_topic="主题 B")},
                    {"index": 3, "result": _make_triage_result(primary_topic="主题 C")},
                ]
            }
        ),
    )

    with caplog.at_level(logging.INFO):
        results = runner(
            materials=[
                {"title": "A", "body": "alpha", "source_type": "topic_research_report"},
                {"title": "B", "body": "beta", "source_type": "topic_research_report"},
                {"title": "C", "body": "gamma", "source_type": "topic_research_report"},
            ]
        )

    assert [item.primary_topic if item is not None else None for item in results] == [
        "主题 A",
        "主题 B",
        "主题 C",
    ]
    assert "knowledge_batch_triage_parse" in caplog.text
    assert "knowledge_batch_triage_index_shifted" in caplog.text


def test_build_structured_triage_batch_runner_preserves_missing_indexes_as_none(monkeypatch):
    runner = _build_batch_runner_with_stubbed_batch_result(
        monkeypatch,
        parsed=TriageBatchResult.model_validate(
            {
                "items": [
                    {"index": 0, "result": _make_triage_result(primary_topic="第 0 条")},
                    {"index": 2, "result": _make_triage_result(primary_topic="第 2 条")},
                ]
            }
        ),
    )

    results = runner(
        materials=[
            {"title": "A", "body": "alpha", "source_type": "topic_research_report"},
            {"title": "B", "body": "beta", "source_type": "topic_research_report"},
            {"title": "C", "body": "gamma", "source_type": "topic_research_report"},
        ]
    )

    assert [item.primary_topic if item is not None else None for item in results] == [
        "第 0 条",
        None,
        "第 2 条",
    ]


def test_build_structured_triage_batch_runner_preserves_result_when_localize_fails(
    monkeypatch,
    caplog,
):
    runner = _build_batch_runner_with_stubbed_batch_result(
        monkeypatch,
        parsed=TriageBatchResult.model_validate(
            {
                "items": [
                    {"index": 0, "result": _make_triage_result(primary_topic="保留主题")},
                ]
            }
        ),
        localizer=lambda **_: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    with caplog.at_level(logging.WARNING):
        results = runner(
            materials=[
                {"title": "A", "body": "alpha", "source_type": "topic_research_report"},
            ]
        )

    assert results[0] is not None
    assert results[0].primary_topic == "保留主题"
    assert "knowledge_batch_triage_localize_failed" in caplog.text


def test_build_structured_triage_batch_runner_accepts_flat_result_items(monkeypatch, caplog):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            parsed = {
                "items": [
                    {
                        "index": 0,
                        "route": "knowledge",
                        "primary_topic": "全球供应链重构",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "全球供应链重构",
                                "canonical_text": "主题聚合：全球供应链重构",
                            }
                        ],
                    },
                    {
                        "index": 1,
                        "route": "archive_only",
                        "primary_topic": None,
                        "object_candidates": [],
                    },
                ]
            }
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        _FakeOpenAI,
    )

    runner = build_structured_triage_batch_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
        }
    )

    with caplog.at_level(logging.WARNING):
        results = runner(
            materials=[
                {
                    "title": "供应链材料",
                    "body": "全球供应链正在重构。",
                    "source_type": "topic_research_report",
                },
                {
                    "title": "短消息",
                    "body": "普通短消息。",
                    "source_type": "scratchpad_note",
                },
            ]
        )

    assert [item.route if item is not None else None for item in results] == ["knowledge", "archive_only"]
    assert results[0].primary_topic == "全球供应链重构"
    assert "knowledge_batch_triage_item_skipped" not in caplog.text


def test_build_structured_triage_batch_runner_skips_null_result_items(monkeypatch, caplog):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            parsed = {
                "items": [
                    {
                        "index": 0,
                        "result": None,
                    },
                    {
                        "index": 1,
                        "result": {
                            "route": "knowledge",
                            "primary_topic": "稳定输出",
                            "object_candidates": [
                                {
                                    "object_type": "topic",
                                    "title": "稳定输出",
                                    "canonical_text": "主题聚合：稳定输出",
                                }
                            ],
                        },
                    },
                ]
            }
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        _FakeOpenAI,
    )

    runner = build_structured_triage_batch_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
        }
    )

    with caplog.at_level(logging.WARNING):
        results = runner(
            materials=[
                {
                    "title": "坏条目",
                    "body": "模型把 result 置成了 null。",
                    "source_type": "scratchpad_note",
                },
                {
                    "title": "稳定输出",
                    "body": "这条材料仍然有正常 triage 结果。",
                    "source_type": "topic_research_report",
                },
            ]
        )

    assert results[0] is not None
    assert results[0].route == "archive_only"  # null result repaired to archive_only fallback
    assert results[1] is not None
    assert results[1].route == "knowledge"
    assert results[1].primary_topic == "稳定输出"
    assert "knowledge_batch_triage_item_repaired" in caplog.text


def test_build_structured_triage_runner_includes_recent_feedback_context(
    tmp_path,
    monkeypatch,
):
    from knowledge_base.store import (
        apply_ckr_review_decision,
        init_db,
        record_knowledge_feedback,
        upsert_knowledge_object,
    )

    db_path = str(tmp_path / "kb.db")
    conn = init_db(db_path)
    object_id = upsert_knowledge_object(
        conn,
        object_type="claim",
        title="供应链重构结论",
        canonical_text="关键产能正在转向东南亚。",
        authority_level="compiled",
        primary_topic="全球供应链重构",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    record_knowledge_feedback(
        conn,
        knowledge_id=object_id,
        feedback_type="wrong_summary",
        feedback_text="要把东南亚迁移和库存策略一起写进去。",
        created_by="human",
    )
    apply_ckr_review_decision(
        conn,
        knowledge_id=object_id,
        decision="promote",
        reviewed_by="operator",
        review_note="这种结构化结论应该保留。",
    )
    conn.close()

    captured: dict[str, object] = {}

    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )

        def _parse(self, **kwargs):
            captured.setdefault("messages", kwargs["messages"])
            parsed = TriageResult.model_validate(
                {
                    "route": "knowledge",
                    "primary_topic": "全球供应链重构",
                    "object_candidates": [],
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        _FakeOpenAI,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "db_path": db_path,
        }
    )

    runner(
        title="深度分析：全球供应链重构",
        body="企业开始把关键产能转向东南亚。",
        source_type="topic_research_report",
    )

    user_content = next(
        message["content"]
        for message in list(captured["messages"] or [])
        if message["role"] == "user"
    )
    assert "最近人工反馈" in user_content
    assert "feedback wrong_summary" in user_content
    assert "东南亚迁移和库存策略" in user_content
    assert "review promoted" in user_content


def test_hydrate_knowledge_result_backfills_empty_object_candidates():
    hydrated, used_fallback = hydrate_knowledge_result(
        triage_result=TriageResult(route="knowledge", primary_topic="ai-agents", object_candidates=[]),
        title="OpenAI 发布新的 agent workflow 方法",
        body="这份材料介绍新的 agent workflow 方法与部署经验。",
        source_type="topic_research_report",
    )

    assert used_fallback is True
    assert hydrated.route == "knowledge"
    assert hydrated.primary_topic == "ai-agents"
    assert hydrated.object_candidates
    assert any(item.object_type == "topic" and item.title == "ai-agents" for item in hydrated.object_candidates)


def test_hydrate_knowledge_result_keeps_non_ckr_route_untouched():
    original = TriageResult(route="archive_only", primary_topic=None, object_candidates=[])
    hydrated, used_fallback = hydrate_knowledge_result(
        triage_result=original,
        title="临时备忘",
        body="记一个小想法。",
        source_type="scratchpad_note",
    )

    assert used_fallback is False
    assert hydrated == original


def test_hydrate_knowledge_result_backfills_review_candidates():
    hydrated, used_fallback = hydrate_knowledge_result(
        triage_result=TriageResult(route="review", primary_topic="OpenAI 订阅方案", object_candidates=[]),
        title="OpenAI 推出新的订阅方案",
        body="这条资讯主要介绍发布时间、用户覆盖范围和市场反应，属于短周期产品动态。",
        source_type="freshrss_knowledge",
    )

    assert used_fallback is True
    assert hydrated.route == "review"
    assert hydrated.primary_topic == "OpenAI 订阅方案"
    assert {item.object_type for item in hydrated.object_candidates} >= {"event", "topic"}


def test_semantic_extract_wave1_objects_demotes_consumer_news_from_freshrss_knowledge():
    triage = semantic_extract_wave1_objects(
        title="绿联推出新款 45W 氮化镓单 USB-C 接口充电头：支持 PD 3.2 AVS，79 元",
        body="这是一条典型消费电子上新资讯，包含售价、接口、上市节奏与购买信息。",
        source_type="freshrss_knowledge",
        llm_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="45W charger",
            object_candidates=[],
        ),
    )

    assert triage.route == "outbox"
    assert triage.primary_topic is None
    assert triage.object_candidates == []


def test_semantic_extract_wave1_objects_routes_general_news_without_durable_signal_to_review():
    triage = semantic_extract_wave1_objects(
        title="OpenAI 推出新的订阅方案",
        body="这条资讯主要介绍发布时间、用户覆盖范围和市场反应，属于短周期产品动态。",
        source_type="freshrss_knowledge",
        llm_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="OpenAI 订阅方案",
            object_candidates=[],
        ),
    )

    assert triage.route == "review"
    assert triage.primary_topic == "OpenAI 订阅方案"


def test_semantic_extract_wave1_objects_keeps_durable_ai_security_signal_for_knowledge():
    triage = semantic_extract_wave1_objects(
        title="Anthropic's Mythos AI model sparks fears of turbocharged hacking",
        body="文章讨论模型能力边界、安全风险、攻击面扩大与企业防护建议。",
        source_type="freshrss_knowledge",
        llm_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="AI 安全风险",
            object_candidates=[],
        ),
    )

    assert triage.route == "knowledge"
    assert triage.primary_topic == "AI 安全风险"


def test_build_structured_triage_runner_localizes_knowledge_result_to_chinese(monkeypatch):
    class _FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.beta = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        parse=self._parse,
                    )
                )
            )
            self.calls = 0

        def _parse(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                parsed = TriageResult.model_validate(
                    {
                        "route": "knowledge",
                        "primary_topic": "AI safety guidance",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "AI safety guidance",
                                "canonical_text": "Topic aggregate: AI safety guidance",
                                "confidence": "high",
                                "facets": {"topics": ["AI safety guidance"]},
                            },
                            {
                                "object_type": "claim",
                                "title": "Mythos increases hacking risk",
                                "canonical_text": "The model may accelerate offensive security workflows.",
                                "confidence": "high",
                                "facets": {"topics": ["AI safety guidance"]},
                            },
                        ],
                    }
                )
            else:
                parsed = TriageResult.model_validate(
                    {
                        "route": "knowledge",
                        "primary_topic": "AI 安全指引",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "AI 安全指引",
                                "canonical_text": "主题聚合：AI 安全指引",
                                "confidence": "high",
                                "facets": {"topics": ["AI 安全指引"]},
                            },
                            {
                                "object_type": "claim",
                                "title": "Mythos 可能放大黑客风险",
                                "canonical_text": "该模型可能加速攻击型安全工作流，需要补充更强的防护约束。",
                                "confidence": "high",
                                "facets": {"topics": ["AI 安全指引"]},
                            },
                        ],
                    }
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed))]
            )

    fake_client = _FakeOpenAI()
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage.OpenAI",
        lambda **kwargs: fake_client,
    )

    runner = build_structured_triage_runner(
        {
            "qwen_api_key": "sk-test",
            "qwen_base_url": "https://example.com/v1",
            "qwen_model": "qwen-test",
        }
    )

    result = runner(
        title="Anthropic's Mythos AI model sparks fears of turbocharged hacking",
        body="The article covers risk boundaries, attack acceleration and defensive guidance.",
        source_type="freshrss_knowledge",
    )

    assert fake_client.calls == 2
    assert result.primary_topic == "AI 安全指引"
    assert all("主题聚合" in item.canonical_text or "防护" in item.canonical_text for item in result.object_candidates)


# ---------------------------------------------------------------------------
# P1-1: schema repair / fallback tests
# ---------------------------------------------------------------------------

def test_normalize_completely_unknown_object_type_falls_back_to_topic():
    """Unknown object_type not in aliases should become 'topic' with domain_type facet."""
    result = coerce_triage_result_output(
        {
            "route": "knowledge",
            "primary_topic": "量子网络",
            "object_candidates": [
                {
                    "object_type": "quantum_entanglement_node",
                    "title": "量子纠缠节点",
                    "canonical_text": "量子纠缠节点是量子网络的基础单元。",
                }
            ],
        }
    )

    candidate = result.object_candidates[0]
    assert candidate.object_type == "topic"
    assert candidate.facets.get("domain_type") == "quantum_entanglement_node"


def test_normalize_invalid_route_manual_review_maps_to_review():
    result = coerce_triage_result_output(
        {
            "route": "manual_review",
            "primary_topic": "测试主题",
            "object_candidates": [],
        }
    )

    assert result.route == "review"


def test_normalize_invalid_route_unknown_falls_back_to_archive_only():
    result = coerce_triage_result_output(
        {
            "route": "unsupported_route_xyz",
            "primary_topic": "测试主题",
            "object_candidates": [],
        }
    )

    assert result.route == "archive_only"


def test_normalize_single_dict_object_candidates_wrapped_to_list():
    """LLM returned a single candidate dict instead of a one-element list."""
    result = coerce_triage_result_output(
        {
            "route": "knowledge",
            "primary_topic": "AI 安全",
            "object_candidates": {
                "object_type": "topic",
                "title": "AI 安全",
                "canonical_text": "AI 安全指的是确保人工智能系统的安全性。",
            },
        }
    )

    assert len(result.object_candidates) == 1
    assert result.object_candidates[0].object_type == "topic"
    assert result.object_candidates[0].title == "AI 安全"


def test_coerce_strips_markdown_json_code_fence():
    """LLM wraps output in ```json ... ``` fences — should be stripped before parse."""
    fenced = '```json\n{"route": "archive_only", "primary_topic": "test", "object_candidates": []}\n```'
    result = coerce_triage_result_output(fenced)

    assert result.route == "archive_only"
    assert result.primary_topic == "test"


def test_coerce_strips_plain_markdown_code_fence():
    """LLM wraps output in ``` ... ``` without language tag."""
    fenced = '```\n{"route": "review", "primary_topic": "foo", "object_candidates": []}\n```'
    result = coerce_triage_result_output(fenced)

    assert result.route == "review"


def test_batch_normalize_invalid_result_schema_produces_archive_fallback_not_skip():
    """Batch items with invalid schema must produce archive_only fallback, never be skipped."""
    normalized = _normalize_triage_payload_for_model(
        model_cls=TriageBatchResult,
        payload={
            "items": [
                {
                    "index": 0,
                    "result": {
                        "route": "completely_invalid_route_that_will_fail",
                        "primary_topic": "正常项",
                        "object_candidates": [],
                    },
                },
                {
                    "index": 1,
                    "result": None,
                },
                {
                    "index": 2,
                    "result": {
                        "route": "knowledge",
                        "primary_topic": "有效项",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "有效主题",
                                "canonical_text": "有效内容",
                            }
                        ],
                    },
                },
            ]
        },
    )
    parsed = TriageBatchResult.model_validate(normalized)

    assert len(parsed.items) == 3
    # Item 0: route repair maps invalid → archive_only
    assert parsed.items[0].result.route == "archive_only"
    # Item 1: null result → archive_only fallback
    assert parsed.items[1].result.route == "archive_only"
    # Item 2: valid item unchanged
    assert parsed.items[2].result.route == "knowledge"
    assert parsed.items[2].result.primary_topic == "有效项"


def test_batch_normalize_partial_candidates_valid_kept_invalid_type_repaired():
    """Unknown object_types within batch candidates are mapped to topic, not dropped."""
    normalized = _normalize_triage_payload_for_model(
        model_cls=TriageBatchResult,
        payload={
            "items": [
                {
                    "index": 0,
                    "result": {
                        "route": "knowledge",
                        "primary_topic": "混合类型",
                        "object_candidates": [
                            {
                                "object_type": "topic",
                                "title": "正常主题",
                                "canonical_text": "正常内容",
                            },
                            {
                                "object_type": "totally_unknown_type",
                                "title": "未知类型",
                                "canonical_text": "未知类型内容",
                            },
                        ],
                    },
                }
            ]
        },
    )
    parsed = TriageBatchResult.model_validate(normalized)

    candidates = parsed.items[0].result.object_candidates
    assert len(candidates) == 2
    assert candidates[0].object_type == "topic"
    assert candidates[1].object_type == "topic"
    assert candidates[1].facets.get("domain_type") == "totally_unknown_type"


def test_batch_normalize_invalid_schema_logs_warning(caplog):
    """schema repair logs a warning with index and fields, not full content body."""
    import logging

    with caplog.at_level(logging.WARNING, logger="services.app.knowledge_pipeline.semantic_triage"):
        _normalize_triage_payload_for_model(
            model_cls=TriageBatchResult,
            payload={
                "items": [
                    {
                        "index": 7,
                        "result": None,
                    }
                ]
            },
        )

    warning_msgs = [r.message for r in caplog.records if "repaired" in r.message]
    assert warning_msgs, "expected a repair warning"
    assert "7" in warning_msgs[0]
