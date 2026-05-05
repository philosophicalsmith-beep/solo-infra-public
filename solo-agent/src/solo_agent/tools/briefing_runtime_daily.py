"""Daily shadow article helpers for BriefingRuntime."""

import json


def get_daily_shadow_articles(
    runtime: object,
    hours: int = 24,
    limit: int = 250,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    plan = runtime.precomputed_daily_plan or runtime_handlers["prepare_shadow_daily_plan"](
        config=runtime.config,
        fact_db_path=runtime.fact_db_path,
        run_id=runtime.run_id,
        since_hours=hours,
        limit=limit,
    )
    snapshot_articles = list(plan.get("snapshot_articles", []))
    window_articles = list(plan.get("window_articles", []))
    deduped_window_articles = list(plan.get("deduped_window_articles", []))
    full_window_clusters = list(plan.get("full_window_clusters", []))
    articles_by_id = {
        str(article_id): dict(article)
        for article_id, article in (plan.get("articles_by_id", {}) or {}).items()
    }
    ordered_clusters = list(plan.get("ordered_clusters", full_window_clusters))
    runtime.event_resolver_audit = dict(plan.get("event_resolver_audit", {}) or {})

    runtime_handlers["record_ingested_articles"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        snapshot_articles,
    )

    selected_batch_index = max(1, int(runtime.daily_batch_index or 1))
    batch_size = int(runtime.config["prefilter"]["max_articles"] or 0)
    batch_count = max(1, (len(ordered_clusters) + batch_size - 1) // batch_size) if batch_size > 0 else 1
    if batch_size <= 0:
        selected_clusters = []
    else:
        batch_start = (selected_batch_index - 1) * batch_size
        if selected_batch_index > batch_count and ordered_clusters:
            raise ValueError(f"daily_batch_index={selected_batch_index} 超出可用批次数 {batch_count}")
        selected_clusters = ordered_clusters[batch_start:batch_start + batch_size]

    articles = runtime_handlers["representative_articles_from_clusters"](
        selected_clusters,
        articles_by_id=articles_by_id,
    )
    runtime_handlers["record_daily_window_audit"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        runtime_handlers["build_daily_window_audit"](
            window_articles=window_articles,
            deduped_window_articles=deduped_window_articles,
            full_window_clusters=full_window_clusters,
            candidate_articles=articles,
            max_article_budget=runtime.config["prefilter"]["max_articles"],
            selected_batch_index=selected_batch_index,
        ),
    )
    runtime_handlers["record_shadow_daily_batches"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        list(plan.get("batches", [])),
        batch_size=runtime.config["prefilter"]["max_articles"],
        selected_batch_index=selected_batch_index,
    )

    runtime.shadow_event_clusters = selected_clusters
    runtime.articles_by_id = runtime_handlers["articles_by_id_for_clusters"](
        selected_clusters,
        articles_by_id={
            article_id: dict(article)
            for article_id, article in articles_by_id.items()
        },
    )
    runtime.active_article_ids = [article["id"] for article in articles if article.get("id")]
    runtime.candidate_article_ids = runtime_handlers["cluster_member_article_ids"](selected_clusters)
    if not runtime.candidate_article_ids:
        runtime.candidate_article_ids = list(runtime.active_article_ids)
    runtime_handlers["record_candidate_articles"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        runtime.candidate_article_ids,
    )
    runtime_handlers["record_event_clusters"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        runtime.shadow_event_clusters,
    )
    record_event_resolver_run_audit = runtime_handlers.get("record_event_resolver_run_audit")
    if callable(record_event_resolver_run_audit) and runtime.event_resolver_audit:
        record_event_resolver_run_audit(
            runtime.fact_db_path,
            runtime.run_id,
            runtime.skill_name,
            runtime.event_resolver_audit,
        )

    soft_merge_groups, soft_merge_near_misses = runtime_handlers["build_shadow_soft_merge_groups"](
        selected_clusters,
        runtime.articles_by_id,
    )
    runtime_handlers["record_shadow_soft_merge_groups"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        soft_merge_groups,
    )
    runtime_handlers["record_shadow_soft_merge_near_misses"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        soft_merge_near_misses,
    )
    runtime_handlers["record_shadow_soft_merge_judgements"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        runtime_handlers["build_shadow_soft_merge_judgements"](
            soft_merge_groups,
            embedding_config=runtime.config.get("embedding", {}),
        ),
    )

    relation_pairs = runtime_handlers["build_shadow_relation_judgements"](
        selected_clusters,
        runtime.articles_by_id,
    )
    runtime_handlers["record_shadow_relation_judgements"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        relation_pairs,
    )
    relation_llm_config = runtime_handlers["relation_llm_shadow_config"](runtime.config)
    relation_llm_pairs = runtime_handlers["build_shadow_relation_llm_judgements"](
        relation_pairs,
        relation_llm_config=relation_llm_config,
    )
    if relation_llm_pairs is not None:
        judge_mode = relation_llm_config.get("mode", "shadow")
        if judge_mode == "full_cluster":
            runtime_handlers["record_relation_llm_full_judgements"](
                runtime.fact_db_path,
                runtime.run_id,
                runtime.skill_name,
                relation_llm_pairs,
            )
        else:
            runtime_handlers["record_shadow_relation_llm_judgements"](
                runtime.fact_db_path,
                runtime.run_id,
                runtime.skill_name,
                relation_llm_pairs,
            )

    return json.dumps(
        runtime_handlers["serialize_article_summaries"](
            articles,
            cluster_meta_by_article_id=runtime_handlers["representative_cluster_meta_by_article_id"](
                selected_clusters,
                runtime.articles_by_id,
                include_serial_digest=bool(runtime.precomputed_daily_plan and runtime.dry_run),
                serial_handoff_history=runtime.serial_handoff_history,
            ),
        ),
        ensure_ascii=False,
    )
