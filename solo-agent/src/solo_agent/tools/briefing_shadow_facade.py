"""Shadow dependency synchronization and facade helpers for briefing tools."""

from solo_agent.tools import briefing_shadow as _shadow


def sync_shadow_dependencies(dependencies: dict[str, object]) -> None:
    for attribute_name, dependency in dependencies.items():
        setattr(_shadow, attribute_name, dependency)


attach_export_payloads = _shadow._attach_export_payloads
prepare_window_articles = _shadow._prepare_window_articles
select_daily_candidate_articles = _shadow._select_daily_candidate_articles
select_daily_candidate_clusters = _shadow._select_daily_candidate_clusters
order_daily_candidate_clusters = _shadow._order_daily_candidate_clusters
representative_articles_from_clusters = _shadow._representative_articles_from_clusters
cluster_member_article_ids = _shadow._cluster_member_article_ids
articles_by_id_for_clusters = _shadow._articles_by_id_for_clusters
representative_cluster_meta_by_article_id = _shadow._representative_cluster_meta_by_article_id
build_serial_batch_digest = _shadow._build_serial_batch_digest
classify_serial_handoff_overlap = _shadow._classify_serial_handoff_overlap
event_excerpt = _shadow._event_excerpt
build_daily_window_audit = _shadow._build_daily_window_audit
build_shadow_daily_batches = _shadow._build_shadow_daily_batches
build_shadow_event_settlement_plans = _shadow._build_shadow_event_settlement_plans
relation_action_bridge_requires_separation = _shadow._relation_action_bridge_requires_separation
relation_duplicate_rephrase = _shadow._relation_duplicate_rephrase
relation_duplicate_rephrase_for_current_duplicate = _shadow._relation_duplicate_rephrase_for_current_duplicate
normalize_soft_merge_title = _shadow._normalize_soft_merge_title
extract_soft_merge_anchor_tokens = _shadow._extract_soft_merge_anchor_tokens
cjk_ngrams = _shadow._cjk_ngrams
soft_merge_title_similarity = _shadow._soft_merge_title_similarity
shadow_lexical_overlap = _shadow._shadow_lexical_overlap
classify_soft_merge_candidate_pair = _shadow._classify_soft_merge_candidate_pair
classify_entity_boundary_pair = _shadow._classify_entity_boundary_pair
shared_entity_hints = _shadow._shared_entity_hints
should_record_soft_merge_near_miss = _shadow._should_record_soft_merge_near_miss
soft_merge_candidate_reason = _shadow._soft_merge_candidate_reason
soft_merge_actions_compatible = _shadow._soft_merge_actions_compatible
soft_merge_topics_compatible = _shadow._soft_merge_topics_compatible
soft_merge_formats_compatible = _shadow._soft_merge_formats_compatible
distinct_soft_merge_anchor_count = _shadow._distinct_soft_merge_anchor_count
substantive_soft_merge_anchor_count = _shadow._substantive_soft_merge_anchor_count
soft_merge_anchor_tokens_should_collapse = _shadow._soft_merge_anchor_tokens_should_collapse
is_soft_merge_cjk_token = _shadow._is_soft_merge_cjk_token
is_version_anchor = _shadow._is_version_anchor
soft_merge_longest_common_substring_length = _shadow._soft_merge_longest_common_substring_length
are_semantically_similar = _shadow._are_semantically_similar
pick_richer_text = _shadow._pick_richer_text
tokenize_text = _shadow._tokenize_text


def prepare_shadow_daily_plan(*args, **kwargs):
    return _shadow.prepare_shadow_daily_plan(*args, **kwargs)


def build_shadow_parent_commit_plan(*args, **kwargs):
    return _shadow.build_shadow_parent_commit_plan(*args, **kwargs)


def build_shadow_soft_merge_groups(*args, **kwargs):
    return _shadow._build_shadow_soft_merge_groups(*args, **kwargs)


def build_shadow_soft_merge_judgements(*args, **kwargs):
    return _shadow._build_shadow_soft_merge_judgements(*args, **kwargs)


def judge_shadow_soft_merge_pair(*args, **kwargs):
    return _shadow._judge_shadow_soft_merge_pair(*args, **kwargs)


def apply_shadow_embedding_recommendations(*args, **kwargs):
    return _shadow._apply_shadow_embedding_recommendations(*args, **kwargs)


def build_shadow_relation_judgements(*args, **kwargs):
    return _shadow._build_shadow_relation_judgements(*args, **kwargs)


def build_shadow_relation_llm_judgements(*args, **kwargs):
    return _shadow._build_shadow_relation_llm_judgements(*args, **kwargs)


def extract_relation_quality_hints(*args, **kwargs):
    return _shadow._extract_relation_quality_hints(*args, **kwargs)


def judge_shadow_relation_pair(*args, **kwargs):
    return _shadow._judge_shadow_relation_pair(*args, **kwargs)


_SHADOW_EXPORTS = {
    "_attach_export_payloads": attach_export_payloads,
    "_prepare_window_articles": prepare_window_articles,
    "_select_daily_candidate_articles": select_daily_candidate_articles,
    "_select_daily_candidate_clusters": select_daily_candidate_clusters,
    "_order_daily_candidate_clusters": order_daily_candidate_clusters,
    "_representative_articles_from_clusters": representative_articles_from_clusters,
    "_cluster_member_article_ids": cluster_member_article_ids,
    "_articles_by_id_for_clusters": articles_by_id_for_clusters,
    "_representative_cluster_meta_by_article_id": representative_cluster_meta_by_article_id,
    "_build_serial_batch_digest": build_serial_batch_digest,
    "_classify_serial_handoff_overlap": classify_serial_handoff_overlap,
    "_event_excerpt": event_excerpt,
    "_build_daily_window_audit": build_daily_window_audit,
    "_build_shadow_daily_batches": build_shadow_daily_batches,
    "_build_shadow_event_settlement_plans": build_shadow_event_settlement_plans,
    "_relation_action_bridge_requires_separation": relation_action_bridge_requires_separation,
    "_relation_duplicate_rephrase": relation_duplicate_rephrase,
    "_relation_duplicate_rephrase_for_current_duplicate": relation_duplicate_rephrase_for_current_duplicate,
    "_normalize_soft_merge_title": normalize_soft_merge_title,
    "_extract_soft_merge_anchor_tokens": extract_soft_merge_anchor_tokens,
    "_cjk_ngrams": cjk_ngrams,
    "_soft_merge_title_similarity": soft_merge_title_similarity,
    "_shadow_lexical_overlap": shadow_lexical_overlap,
    "_classify_soft_merge_candidate_pair": classify_soft_merge_candidate_pair,
    "_classify_entity_boundary_pair": classify_entity_boundary_pair,
    "_shared_entity_hints": shared_entity_hints,
    "_should_record_soft_merge_near_miss": should_record_soft_merge_near_miss,
    "_soft_merge_candidate_reason": soft_merge_candidate_reason,
    "_soft_merge_actions_compatible": soft_merge_actions_compatible,
    "_soft_merge_topics_compatible": soft_merge_topics_compatible,
    "_soft_merge_formats_compatible": soft_merge_formats_compatible,
    "_distinct_soft_merge_anchor_count": distinct_soft_merge_anchor_count,
    "_substantive_soft_merge_anchor_count": substantive_soft_merge_anchor_count,
    "_soft_merge_anchor_tokens_should_collapse": soft_merge_anchor_tokens_should_collapse,
    "_is_soft_merge_cjk_token": is_soft_merge_cjk_token,
    "_is_version_anchor": is_version_anchor,
    "_soft_merge_longest_common_substring_length": soft_merge_longest_common_substring_length,
    "_are_semantically_similar": are_semantically_similar,
    "_pick_richer_text": pick_richer_text,
    "_tokenize_text": tokenize_text,
}

_SYNCED_FACADE_CALLS = {
    "prepare_shadow_daily_plan": prepare_shadow_daily_plan,
    "build_shadow_parent_commit_plan": build_shadow_parent_commit_plan,
    "_build_shadow_soft_merge_groups": build_shadow_soft_merge_groups,
    "_build_shadow_soft_merge_judgements": build_shadow_soft_merge_judgements,
    "_judge_shadow_soft_merge_pair": judge_shadow_soft_merge_pair,
    "_apply_shadow_embedding_recommendations": apply_shadow_embedding_recommendations,
    "_build_shadow_relation_judgements": build_shadow_relation_judgements,
    "_build_shadow_relation_llm_judgements": build_shadow_relation_llm_judgements,
    "_extract_relation_quality_hints": extract_relation_quality_hints,
    "_judge_shadow_relation_pair": judge_shadow_relation_pair,
}


def resolve_export(name: str):
    try:
        return _SHADOW_EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"Unknown shadow facade export: {name}") from exc


def call_with_dependencies(name: str, dependencies: dict[str, object], *args, **kwargs):
    sync_shadow_dependencies(dependencies)
    try:
        callback = _SYNCED_FACADE_CALLS[name]
    except KeyError as exc:
        raise AttributeError(f"Unknown synced shadow facade call: {name}") from exc
    return callback(*args, **kwargs)
