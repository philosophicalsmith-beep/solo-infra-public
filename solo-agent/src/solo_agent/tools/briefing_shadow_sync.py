"""Synchronization helpers for extracted shadow lower modules."""

from __future__ import annotations


def sync_extracted_modules(
    soft_merge_module,
    relation_module,
    *,
    extract_event_quality_hints,
    build_shadow_embedding_text,
    cosine_similarity,
    embed_shadow_texts,
    build_relation_llm_shadow_judgements,
    soft_merge_actions_compatible,
    soft_merge_topics_compatible,
    relation_generic_focus_hints,
) -> None:
    soft_merge_module.sync_dependencies(
        {
            "extract_event_quality_hints": extract_event_quality_hints,
            "build_shadow_embedding_text": build_shadow_embedding_text,
            "cosine_similarity": cosine_similarity,
            "embed_shadow_texts": embed_shadow_texts,
        }
    )
    relation_module.sync_dependencies(
        {
            "extract_event_quality_hints": extract_event_quality_hints,
            "build_relation_llm_shadow_judgements": build_relation_llm_shadow_judgements,
            "soft_merge_actions_compatible": soft_merge_actions_compatible,
            "soft_merge_topics_compatible": soft_merge_topics_compatible,
            "RELATION_GENERIC_FOCUS_HINTS": relation_generic_focus_hints,
        }
    )