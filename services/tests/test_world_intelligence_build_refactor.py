from __future__ import annotations

from services.app.intelligence.build import (
    _prepare_default_classification_map,
    _prepare_default_importance_map,
)


def test_refactor_stage_modules_are_importable():
    from services.app.intelligence import (
        build_classification,
        build_deadline,
        build_events,
        build_localization,
        build_merge,
        build_runtime,
        build_storage,
    )

    assert callable(build_events.build_world_intel_events)
    assert callable(build_merge.retrieve_merge_candidates)
    assert callable(build_classification._prepare_default_classification_map)
    assert callable(build_deadline._processing_soft_deadline_guard)
    assert callable(build_localization.process_due_world_intel_localization_tasks)
    assert callable(build_storage.persist_world_intel_processing_run)
    assert callable(build_runtime._resolve_story_limit)


def test_prepare_default_maps_keep_build_module_batch_hooks(monkeypatch):
    classification_calls: list[dict[str, object]] = []
    importance_calls: list[dict[str, object]] = []

    def _fake_batch_classification(*, items, config=None, **kwargs):
        classification_calls.append(
            {
                "items": list(items),
                "config": dict(config or {}),
            }
        )
        return [
            {
                "main_category": "科技",
                "topic_tags": ["AI"],
                "classification_confidence": 0.95,
                "title_cn": "测试标题",
                "summary_cn": "测试摘要",
                "classification_source": "cloud_model",
            }
            for _ in items
        ]

    def _fake_batch_importance(*, items, **kwargs):
        importance_calls.append({"items": list(items)})
        return [
            {
                "importance_judgement": "medium",
                "why_included": "测试原因",
                "summary_cn": "测试摘要",
                "importance_source": "cloud_model",
            }
            for _ in items
        ]

    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_classification",
        _fake_batch_classification,
    )
    monkeypatch.setattr(
        "services.app.world_intelligence_build.batch_world_intelligence_importance",
        _fake_batch_importance,
    )

    story_contexts = [
        {
            "story_key": "story-1",
            "group": {
                "title_original": "OpenAI ships new model",
                "snippet_original": "The release expands enterprise usage.",
                "source_count": 2,
                "sources": [
                    {"publisher": "Example", "url": "https://example.com/a"},
                    {"publisher": "Example 2", "url": "https://example.com/b"},
                ],
            },
        }
    ]

    classifications, classification_stats = _prepare_default_classification_map(
        story_contexts=story_contexts,
        classification_story_budget=1,
        governance_memory=[{"memory_id": "m1", "summary_text": "prefer enterprise framing"}],
    )
    importance, importance_stats = _prepare_default_importance_map(
        story_contexts=story_contexts,
        classifications_by_story=classifications,
        importance_story_budget=1,
    )

    assert classification_stats["attempted_count"] == 1
    assert importance_stats["attempted_count"] == 1
    assert classifications["story-1"]["classification_source"] == "cloud_model"
    assert importance["story-1"]["importance_source"] == "cloud_model"
    assert classification_calls[0]["config"] == {
        "governance_memory": [{"memory_id": "m1", "summary_text": "prefer enterprise framing"}]
    }
    assert len(importance_calls[0]["items"]) == 1
