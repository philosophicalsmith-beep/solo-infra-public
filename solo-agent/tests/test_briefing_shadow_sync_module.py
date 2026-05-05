"""Compatibility checks for extracted shadow sync helpers."""

from types import SimpleNamespace

from solo_agent.tools import briefing_shadow
from solo_agent.tools import briefing_shadow_sync


def test_briefing_shadow_sync_module_updates_lower_modules():
    soft_merge = SimpleNamespace(sync_dependencies=lambda dependencies: setattr(soft_merge, "dependencies", dependencies))
    relation = SimpleNamespace(sync_dependencies=lambda dependencies: setattr(relation, "dependencies", dependencies))

    briefing_shadow_sync.sync_extracted_modules(
        soft_merge,
        relation,
        extract_event_quality_hints="extract",
        build_shadow_embedding_text="embed-text",
        cosine_similarity="cosine",
        embed_shadow_texts="embed",
        build_relation_llm_shadow_judgements="relation-llm",
        soft_merge_actions_compatible="actions",
        soft_merge_topics_compatible="topics",
        relation_generic_focus_hints={"focus"},
    )

    assert soft_merge.dependencies["extract_event_quality_hints"] == "extract"
    assert soft_merge.dependencies["embed_shadow_texts"] == "embed"
    assert relation.dependencies["build_relation_llm_shadow_judgements"] == "relation-llm"
    assert relation.dependencies["RELATION_GENERIC_FOCUS_HINTS"] == {"focus"}


def test_briefing_shadow_delegates_sync_shell_to_module(monkeypatch):
    captured = {}

    def fake_sync_extracted_modules(soft_merge, relation, **kwargs):
        captured["soft_merge"] = soft_merge
        captured["relation"] = relation
        captured["kwargs"] = dict(kwargs)

    monkeypatch.setattr(briefing_shadow_sync, "sync_extracted_modules", fake_sync_extracted_modules)

    briefing_shadow._sync_extracted_modules()

    assert captured["soft_merge"] is briefing_shadow._soft_merge
    assert captured["relation"] is briefing_shadow._relation
    assert captured["kwargs"]["extract_event_quality_hints"] is briefing_shadow.extract_event_quality_hints
    assert captured["kwargs"]["soft_merge_actions_compatible"] is briefing_shadow._soft_merge_actions_compatible