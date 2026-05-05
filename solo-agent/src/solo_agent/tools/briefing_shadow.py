"""Shadow/evaluation helpers extracted from briefing runtime."""

import re

from services.app.briefing_prepare import (
    execute as prepare_briefing_articles,
)
from services.app.archive_decider import decide_archives
from services.app.event_cluster_signals import extract_event_quality_hints
from services.telegram.renderer import render_briefing

from solo_agent.core.fact_store import (
    get_pushed_article_ids,
    get_recent_ingested_articles,
    record_ingested_articles,
)
from solo_agent.core.shadow_embedding import (
    build_shadow_embedding_text,
    cosine_similarity,
    embed_texts as embed_shadow_texts,
)
from solo_agent.core.spine_quota import resolve_runtime_quota
from solo_agent.core.relation_llm_shadow import (
    build_relation_llm_shadow_judgements,
)
from solo_agent.tools import briefing_parent_commit as _parent_commit
from solo_agent.tools import briefing_shadow_relation as _relation
from solo_agent.tools import briefing_shadow_serial_digest as _serial_digest
from solo_agent.tools import briefing_shadow_soft_merge as _soft_merge
from solo_agent.tools import briefing_shadow_sync as _sync
from solo_agent.tools import briefing_shadow_window as _window

RELATION_GENERIC_FOCUS_HINTS = _relation.RELATION_GENERIC_FOCUS_HINTS


def _update_removed_event_clustering_audit(
    audit_sink: dict | None,
    *,
    article_count: int,
    output_cluster_count: int,
) -> None:
    if audit_sink is None:
        return
    audit_sink.update(
        {
            "resolver_mode": "local_compatibility",
            "configured_mode": "legacy_event_clustering_v3_removed",
            "fallback_used": True,
            "fallback_reason": "local_compatibility_fallback",
            "article_count": int(article_count),
            "output_cluster_count": int(output_cluster_count),
            "surface_status": "compatibility_fallback",
        }
    )


def _tokenize_compatibility_cluster_text(title: str, content: str = "") -> set[str]:
    text = f"{title} {content}".lower()
    words = re.findall(r"[a-z0-9]+", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return set(words + cjk)


def _build_local_compatibility_clusters(articles: list[dict]) -> list[dict]:
    normalized = [dict(article) for article in articles if str(article.get("id", "")).strip()]
    if not normalized:
        return []

    raw_clusters: list[list[dict]] = []
    for article in normalized:
        article_tokens = _tokenize_compatibility_cluster_text(
            str(article.get("title", "") or ""),
            str(article.get("content", "") or ""),
        )
        matched_cluster: list[dict] | None = None
        for cluster in raw_clusters:
            representative = cluster[0]
            representative_tokens = _tokenize_compatibility_cluster_text(
                str(representative.get("title", "") or ""),
                str(representative.get("content", "") or ""),
            )
            overlap = len(article_tokens & representative_tokens)
            union = max(1, len(article_tokens | representative_tokens))
            if overlap >= 4 or (overlap / union) >= 0.28:
                matched_cluster = cluster
                break
        if matched_cluster is None:
            raw_clusters.append([article])
        else:
            matched_cluster.append(article)

    payload: list[dict] = []
    for index, cluster in enumerate(raw_clusters, start=1):
        ordered = sorted(
            cluster,
            key=lambda item: (
                -int(item.get("published", 0) or 0),
                str(item.get("id", "") or ""),
            ),
        )
        representative = ordered[0]
        members = []
        for member_index, article in enumerate(ordered):
            members.append(
                {
                    "article_id": str(article.get("id", "") or ""),
                    "title": str(article.get("title", "") or ""),
                    "published": int(article.get("published", 0) or 0),
                    "role": "representative" if member_index == 0 else "incremental",
                    "title_similarity": 1.0 if member_index == 0 else 0.8,
                    "judgment_reason": "",
                    "confidence": 1.0 if member_index == 0 else 0.8,
                }
            )
        payload.append(
            {
                "event_id": f"compat-event-{index:03d}",
                "title": str(representative.get("title", "") or ""),
                "representative_article_id": str(representative.get("id", "") or ""),
                "cluster_size": len(ordered),
                "duplicate_count": 0,
                "incremental_count": max(0, len(ordered) - 1),
                "members": members,
            }
        )
    return payload


def build_shadow_event_clusters(
    articles: list[dict],
    fact_db_path: str,
    runtime_config: dict | None = None,
    *,
    audit_sink: dict | None = None,
) -> list[dict]:
    del fact_db_path
    del runtime_config
    normalized_articles = [
        dict(article)
        for article in articles
        if str(article.get("id", "")).strip()
    ]
    clusters = _build_local_compatibility_clusters(normalized_articles)
    _update_removed_event_clustering_audit(
        audit_sink,
        article_count=len(normalized_articles),
        output_cluster_count=len(clusters),
    )
    return clusters

def _sync_window_article_prelabels(
    fact_db_path: str,
    runtime_config: dict | None,
    since_hours: int,
    window_articles: list[dict],
    scope_articles: list[dict] | None = None,
) -> tuple[list[dict], dict[str, object]]:
    del fact_db_path
    del runtime_config
    del since_hours
    del scope_articles
    audit = {
        "prelabel_enabled": False,
        "prelabel_model": "",
        "prelabel_pending_count": 0,
        "prelabel_updated_count": 0,
        "prelabel_surface_status": "removed",
        "prelabel_reason": "legacy_surface_removed",
    }
    return list(window_articles), audit


def _sync_extracted_modules() -> None:
    _sync.sync_extracted_modules(
        _soft_merge,
        _relation,
        extract_event_quality_hints=extract_event_quality_hints,
        build_shadow_embedding_text=build_shadow_embedding_text,
        cosine_similarity=cosine_similarity,
        embed_shadow_texts=embed_shadow_texts,
        build_relation_llm_shadow_judgements=build_relation_llm_shadow_judgements,
        soft_merge_actions_compatible=_soft_merge_actions_compatible,
        soft_merge_topics_compatible=_soft_merge_topics_compatible,
        relation_generic_focus_hints=RELATION_GENERIC_FOCUS_HINTS,
    )


_normalize_soft_merge_title = _soft_merge._normalize_soft_merge_title
_extract_soft_merge_anchor_tokens = _soft_merge._extract_soft_merge_anchor_tokens
_cjk_ngrams = _soft_merge._cjk_ngrams
_soft_merge_title_similarity = _soft_merge._soft_merge_title_similarity
_shadow_lexical_overlap = _soft_merge._shadow_lexical_overlap
_classify_soft_merge_candidate_pair = _soft_merge._classify_soft_merge_candidate_pair
_classify_entity_boundary_pair = _soft_merge._classify_entity_boundary_pair
_shared_entity_hints = _soft_merge._shared_entity_hints
_should_record_soft_merge_near_miss = _soft_merge._should_record_soft_merge_near_miss
_soft_merge_candidate_reason = _soft_merge._soft_merge_candidate_reason
_soft_merge_actions_compatible = _soft_merge._soft_merge_actions_compatible
_soft_merge_topics_compatible = _soft_merge._soft_merge_topics_compatible
_soft_merge_formats_compatible = _soft_merge._soft_merge_formats_compatible
_distinct_soft_merge_anchor_count = _soft_merge._distinct_soft_merge_anchor_count
_substantive_soft_merge_anchor_count = _soft_merge._substantive_soft_merge_anchor_count
_soft_merge_anchor_tokens_should_collapse = _soft_merge._soft_merge_anchor_tokens_should_collapse
_is_soft_merge_cjk_token = _soft_merge._is_soft_merge_cjk_token
_is_version_anchor = _soft_merge._is_version_anchor
_soft_merge_longest_common_substring_length = _soft_merge._soft_merge_longest_common_substring_length
_are_semantically_similar = _soft_merge._are_semantically_similar
_pick_richer_text = _soft_merge._pick_richer_text
_tokenize_text = _soft_merge._tokenize_text
_relation_action_bridge_requires_separation = _relation._relation_action_bridge_requires_separation
_relation_duplicate_rephrase = _relation._relation_duplicate_rephrase
_relation_duplicate_rephrase_for_current_duplicate = _relation._relation_duplicate_rephrase_for_current_duplicate

def _attach_export_payloads(exports: list[dict], records: list[dict]) -> list[dict]:
    return _window._attach_export_payloads(exports, records)


def _prepare_window_articles(articles: list[dict], dedup_title_threshold: float) -> list[dict]:
    return _window._prepare_window_articles(articles, dedup_title_threshold)


def _select_daily_candidate_articles(
    window_articles: list[dict],
    max_articles: int,
) -> list[dict]:
    return _window._select_daily_candidate_articles(window_articles, max_articles)


def _select_daily_candidate_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    max_events: int,
) -> list[dict]:
    return _window._select_daily_candidate_clusters(
        clusters,
        articles_by_id,
        max_events,
        order_daily_candidate_clusters=_order_daily_candidate_clusters,
    )


def _order_daily_candidate_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    return _window._order_daily_candidate_clusters(clusters, articles_by_id)


def _representative_articles_from_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    return _window._representative_articles_from_clusters(clusters, articles_by_id)


def _cluster_member_article_ids(clusters: list[dict]) -> list[str]:
    return _window._cluster_member_article_ids(clusters)


def _articles_by_id_for_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> dict[str, dict]:
    return _window._articles_by_id_for_clusters(clusters, articles_by_id)


def _representative_cluster_meta_by_article_id(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    include_serial_digest: bool = False,
    serial_handoff_history: list[dict] | None = None,
) -> dict[str, dict]:
    return _window._representative_cluster_meta_by_article_id(
        clusters,
        articles_by_id,
        include_serial_digest=include_serial_digest,
        serial_handoff_history=serial_handoff_history,
        build_serial_batch_digest=_build_serial_batch_digest,
    )


def _build_serial_batch_digest(
    cluster: dict,
    representative: dict,
    has_alerted_member: bool,
    source_count: int,
    serial_handoff_history: list[dict],
) -> dict:
    return _serial_digest._build_serial_batch_digest(
        cluster,
        representative,
        has_alerted_member,
        source_count,
        serial_handoff_history,
        classify_serial_handoff_overlap=_classify_serial_handoff_overlap,
        event_excerpt=_event_excerpt,
    )


def _classify_serial_handoff_overlap(
    event_title: str,
    serial_handoff_history: list[dict],
) -> tuple[str, list[str]]:
    return _serial_digest._classify_serial_handoff_overlap(
        event_title,
        serial_handoff_history,
        normalize_soft_merge_title=_normalize_soft_merge_title,
        extract_soft_merge_anchor_tokens=_extract_soft_merge_anchor_tokens,
        distinct_soft_merge_anchor_count=_distinct_soft_merge_anchor_count,
        substantive_soft_merge_anchor_count=_substantive_soft_merge_anchor_count,
        soft_merge_title_similarity=_soft_merge_title_similarity,
    )


def _event_excerpt(article: dict) -> str:
    return _serial_digest._event_excerpt(article)


def _build_daily_window_audit(
    window_articles: list[dict],
    deduped_window_articles: list[dict],
    full_window_clusters: list[dict],
    candidate_articles: list[dict],
    max_article_budget: int,
    selected_batch_index: int = 1,
) -> dict:
    return _window._build_daily_window_audit(
        window_articles,
        deduped_window_articles,
        full_window_clusters,
        candidate_articles,
        max_article_budget,
        selected_batch_index=selected_batch_index,
    )


def _build_shadow_daily_batches(
    full_window_clusters: list[dict],
    articles_by_id: dict[str, dict],
    batch_size: int,
) -> list[dict]:
    return _window._build_shadow_daily_batches(
        full_window_clusters,
        articles_by_id,
        batch_size,
        order_daily_candidate_clusters=_order_daily_candidate_clusters,
    )


def prepare_shadow_daily_plan(
    config: dict,
    fact_db_path: str,
    run_id: str,
    since_hours: int = 24,
    limit: int = 250,
) -> dict:
    """Prepare one reusable full-window daily plan for serial shadow execution."""
    fetch_limit = max(limit, int(config["prefilter"].get("fetch_limit", limit) or limit))
    already_pushed = (
        get_pushed_article_ids(
            fact_db_path,
            recent_days=config["prefilter"].get("pushed_history_days", 7),
        )
        if config["prefilter"].get("skip_already_pushed", True)
        else set()
    )
    prepared = prepare_briefing_articles(
        freshrss_url=config["freshrss"]["url"],
        freshrss_user=config["freshrss"]["user"],
        freshrss_api_password=config["freshrss"]["api_password"],
        since_hours=since_hours,
        limit=fetch_limit,
        max_articles=config["prefilter"]["max_articles"],
        dedup_title_threshold=config["prefilter"]["dedup_title_threshold"],
        already_pushed_ids=already_pushed,
        return_snapshot=True,
    )
    if isinstance(prepared, dict):
        snapshot_articles = list(prepared.get("snapshot_articles", []))
        candidate_articles = list(prepared.get("candidate_articles", []))
    else:
        snapshot_articles = list(prepared)
        candidate_articles = list(prepared)

    record_ingested_articles(
        fact_db_path,
        run_id,
        "daily-briefing",
        snapshot_articles,
    )
    window_articles = get_recent_ingested_articles(
        fact_db_path,
        since_hours=since_hours,
        unsettled_only=True,
    )
    prelabel_scope_article_ids: set[str] = set()
    prelabel_scope_bucket_count = 0
    window_articles, prelabel_audit = _sync_window_article_prelabels(
        fact_db_path,
        config,
        since_hours,
        window_articles,
    )
    deduped_window_articles = _prepare_window_articles(
        window_articles,
        dedup_title_threshold=config["prefilter"]["dedup_title_threshold"],
    )
    resolver_audit: dict[str, object] = dict(prelabel_audit)
    resolver_source_articles = list(deduped_window_articles)
    resolver_recall_strategy = "full_window"
    resolver_recall_bucket_count = 0
    resolver_article_budget = _get_max_daily_resolver_articles(config)
    effective_article_budget = 0
    if prelabel_scope_article_ids and len(prelabel_scope_article_ids) < len(deduped_window_articles):
        resolver_source_articles = [
            dict(article)
            for article in deduped_window_articles
            if str(article.get("id", "")).strip() in prelabel_scope_article_ids
        ]
        resolver_recall_strategy = "prelabel_scope"
        resolver_recall_bucket_count = int(prelabel_scope_bucket_count or 0)
        effective_article_budget = len(resolver_source_articles)
    if resolver_article_budget > 0:
        resolver_source_articles, resolver_recall_bucket_count = _select_daily_resolver_budget_articles(
            resolver_source_articles,
            resolver_article_budget,
        )
        resolver_recall_strategy = "diversified_round_robin"
        effective_article_budget = len(resolver_source_articles)
    excluded_article_count = max(0, len(deduped_window_articles) - len(resolver_source_articles))
    full_window_clusters = build_shadow_event_clusters(
        resolver_source_articles,
        fact_db_path,
        runtime_config=config,
        audit_sink=resolver_audit,
    )
    if "resolver_mode" not in resolver_audit:
        _update_removed_event_clustering_audit(
            resolver_audit,
            article_count=len(resolver_source_articles),
            output_cluster_count=len(full_window_clusters),
        )
    resolver_audit["article_budget"] = int(resolver_article_budget or 0)
    resolver_audit["effective_article_budget"] = int(effective_article_budget or 0)
    resolver_audit["excluded_article_count"] = int(excluded_article_count or 0)
    resolver_audit["source_article_count"] = len(deduped_window_articles)
    resolver_audit["article_recall_strategy"] = resolver_recall_strategy
    resolver_audit["article_recall_bucket_count"] = int(resolver_recall_bucket_count or 0)
    articles_by_id = {
        str(article.get("id", "")).strip(): dict(article)
        for article in deduped_window_articles
        if str(article.get("id", "")).strip()
    }
    ordered_clusters = _order_daily_candidate_clusters(full_window_clusters, articles_by_id)
    batches = _build_shadow_daily_batches(
        full_window_clusters=full_window_clusters,
        articles_by_id=articles_by_id,
        batch_size=config["prefilter"]["max_articles"],
    )
    return {
        "snapshot_articles": snapshot_articles,
        "candidate_articles": candidate_articles,
        "window_articles": window_articles,
        "deduped_window_articles": deduped_window_articles,
        "full_window_clusters": full_window_clusters,
        "ordered_clusters": ordered_clusters,
        "articles_by_id": articles_by_id,
        "batches": batches,
        "event_resolver_audit": dict(resolver_audit),
    }


def _get_max_daily_resolver_articles(config: dict | None) -> int:
    quota_config = resolve_runtime_quota(
        "briefing_shadow",
        runtime_config=config,
        aliases=("event_resolver",),
        required_keys=("max_daily_resolver_articles",),
    )
    resolver_config = dict((config or {}).get("event_resolver", {}) or {})
    raw_value = quota_config.get("max_daily_resolver_articles")
    if raw_value in (None, ""):
        raw_value = resolver_config.get("max_daily_resolver_articles", 0)
    if raw_value in (None, ""):
        return 0
    try:
        return max(0, int(raw_value))
    except (TypeError, ValueError):
        return 0


def _select_daily_resolver_budget_articles(
    articles: list[dict],
    max_article_budget: int,
) -> tuple[list[dict], int]:
    budget = max(0, int(max_article_budget or 0))
    if budget <= 0:
        return list(articles), 0
    if len(articles) <= budget:
        return list(articles), _count_distinct_resolver_recall_buckets(articles)

    bucketed_articles: dict[str, list[dict]] = {}
    ordered_bucket_keys: list[str] = []
    for article in articles:
        bucket_key = _build_daily_resolver_recall_bucket(article)
        if bucket_key not in bucketed_articles:
            bucketed_articles[bucket_key] = []
            ordered_bucket_keys.append(bucket_key)
        bucketed_articles[bucket_key].append(article)

    if len(ordered_bucket_keys) <= 1:
        return list(articles[:budget]), len(ordered_bucket_keys)

    selected_article_ids: set[str] = set()
    while len(selected_article_ids) < budget:
        progressed = False
        for bucket_key in ordered_bucket_keys:
            queue = bucketed_articles[bucket_key]
            if not queue:
                continue
            article = queue.pop(0)
            article_id = str(article.get("id", "") or "").strip()
            if not article_id or article_id in selected_article_ids:
                continue
            selected_article_ids.add(article_id)
            progressed = True
            if len(selected_article_ids) >= budget:
                break
        if not progressed:
            break

    selected_articles = [
        dict(article)
        for article in articles
        if str(article.get("id", "") or "").strip() in selected_article_ids
    ]
    return selected_articles, len(ordered_bucket_keys)


def _count_distinct_resolver_recall_buckets(articles: list[dict]) -> int:
    return len({_build_daily_resolver_recall_bucket(article) for article in articles})


def _build_daily_resolver_recall_bucket(article: dict) -> str:
    hints = extract_event_quality_hints(
        str(article.get("title", "") or ""),
        str(article.get("content", "") or ""),
    )
    entity_hints = dict(hints.get("entity_hints", {}) or {})
    for entity_group in ("orgs", "products", "people", "locations"):
        values = sorted(
            {
                str(value or "").strip().lower()
                for value in (entity_hints.get(entity_group, []) or [])
                if str(value or "").strip()
            }
        )
        if values:
            return f"{entity_group}:{values[0]}"

    focus_hints = sorted(
        {
            str(value or "").strip().lower()
            for value in (hints.get("focus_hints", []) or [])
            if str(value or "").strip()
        }
    )
    if focus_hints:
        return f"focus:{focus_hints[0]}"

    topic_hint = str(hints.get("topic_hint", "") or "").strip().lower()
    if topic_hint:
        return f"topic:{topic_hint}"

    title = str(article.get("title", "") or "").strip().lower()
    if title:
        return f"title:{title[:48]}"
    return "unknown"


def build_shadow_parent_commit_plan(
    precomputed_daily_plan: dict,
    batch_outputs: list[dict],
    archival_config: dict | None,
    child_batches: list[dict] | None = None,
    requested_batch_count: int | None = None,
    publish_config: dict | None = None,
) -> dict:
    return _parent_commit.build_shadow_parent_commit_plan(
        precomputed_daily_plan=precomputed_daily_plan,
        batch_outputs=batch_outputs,
        archival_config=archival_config,
        child_batches=child_batches,
        requested_batch_count=requested_batch_count,
        publish_config=publish_config,
        handlers={
            "representative_articles_from_clusters": _representative_articles_from_clusters,
            "build_shadow_event_settlement_plans": _build_shadow_event_settlement_plans,
            "decide_archives": decide_archives,
            "render_briefing": render_briefing,
        },
    )


def _build_shadow_event_settlement_plans(scored_articles: list[dict], clusters: list[dict]) -> list[dict]:
    selected_article_ids = {
        str(article.get("id", "")).strip()
        for article in scored_articles
        if str(article.get("id", "")).strip()
    }
    selected_event_ids = {
        str(article.get("event_id", "")).strip()
        for article in scored_articles
        if str(article.get("event_id", "")).strip()
    }

    plans: list[dict] = []
    for cluster in clusters:
        event_id = str(cluster.get("event_id", "")).strip()
        if not event_id:
            continue
        members = cluster.get("members", [])
        member_ids = {
            str(member.get("article_id", "")).strip()
            for member in members
            if str(member.get("article_id", "")).strip()
        }
        would_settle = event_id in selected_event_ids or bool(selected_article_ids & member_ids)
        member_plans: list[dict] = []
        readback_count = 0
        held_incremental_count = 0

        for member in members:
            member_role = str(member.get("role", "")).strip()
            would_readback = False
            if would_settle and member_role != "incremental":
                would_readback = True
                decision_reason = "follows_event_settlement"
                readback_count += 1
            elif would_settle and member_role == "incremental":
                decision_reason = "incremental_held_for_future_daily"
                held_incremental_count += 1
            else:
                decision_reason = "event_not_selected_for_settlement"

            member_plans.append(
                {
                    "article_id": str(member.get("article_id", "")).strip(),
                    "member_role": member_role,
                    "title": member.get("title", ""),
                    "published": int(member.get("published", 0) or 0),
                    "would_settle": would_settle,
                    "would_readback": would_readback,
                    "decision_reason": decision_reason,
                }
            )

        if not would_settle:
            readback_mode = "none"
            decision_reason = "not_selected_for_daily_output"
        elif held_incremental_count > 0:
            readback_mode = "representative+duplicate"
            decision_reason = "selected_for_daily_output_incrementals_held"
        else:
            readback_mode = "all_settled_members"
            decision_reason = "selected_for_daily_output"

        plans.append(
            {
                "event_id": event_id,
                "event_title": cluster.get("title", ""),
                "representative_article_id": cluster.get("representative_article_id", ""),
                "cluster_size": int(cluster.get("cluster_size", len(members)) or 0),
                "settlement_decision": "would_settle" if would_settle else "would_skip",
                "decision_reason": decision_reason,
                "readback_mode": readback_mode,
                "planned_readback_article_count": readback_count,
                "held_incremental_count": held_incremental_count,
                "members": member_plans,
            }
        )

    return plans


def _build_shadow_soft_merge_groups(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    max_cluster_size: int = 3,
    max_time_gap_hours: int = 12,
) -> tuple[list[dict], list[dict]]:
    _sync_extracted_modules()
    return _soft_merge._build_shadow_soft_merge_groups(
        clusters,
        articles_by_id,
        max_cluster_size=max_cluster_size,
        max_time_gap_hours=max_time_gap_hours,
    )


def _build_shadow_soft_merge_judgements(groups: list[dict], embedding_config: dict | None = None) -> list[dict]:
    _sync_extracted_modules()
    return _soft_merge._build_shadow_soft_merge_judgements(groups, embedding_config=embedding_config)


def _judge_shadow_soft_merge_pair(pair: dict) -> tuple[str, str]:
    return _soft_merge._judge_shadow_soft_merge_pair(pair)


def _apply_shadow_embedding_recommendations(pair_judgements: list[dict], embedding_config: dict) -> None:
    _sync_extracted_modules()
    return _soft_merge._apply_shadow_embedding_recommendations(pair_judgements, embedding_config)


def _build_shadow_relation_judgements(clusters: list[dict], articles_by_id: dict[str, dict], *, mode: str = "shadow") -> list[dict]:
    _sync_extracted_modules()
    return _relation._build_shadow_relation_judgements(clusters, articles_by_id, mode=mode)


def _build_shadow_relation_llm_judgements(
    relation_pairs: list[dict],
    relation_llm_config: dict | None = None,
) -> list[dict] | None:
    _sync_extracted_modules()
    return _relation._build_shadow_relation_llm_judgements(
        relation_pairs,
        relation_llm_config=relation_llm_config,
    )


def _extract_relation_quality_hints(title: str, content: str = "") -> dict:
    _sync_extracted_modules()
    return _relation._extract_relation_quality_hints(title, content)


def _judge_shadow_relation_pair(
    representative_hints: dict,
    member_hints: dict,
    title_similarity: float,
    current_member_role: str,
) -> tuple[str, str, dict]:
    _sync_extracted_modules()
    return _relation._judge_shadow_relation_pair(
        representative_hints=representative_hints,
        member_hints=member_hints,
        title_similarity=title_similarity,
        current_member_role=current_member_role,
    )
