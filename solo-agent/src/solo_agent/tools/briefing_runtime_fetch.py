"""Non-daily article fetch helpers for BriefingRuntime."""

import inspect
import json


def get_non_daily_articles(
    runtime: object,
    hours: int = 24,
    limit: int = 250,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    effective_hours = 2 if runtime.skill_name == "urgent-scan" and hours == 24 else hours
    fetch_limit = max(limit, int(runtime.config["prefilter"].get("fetch_limit", limit) or limit))
    already_pushed = (
        runtime_handlers["get_pushed_article_ids"](
            runtime.fact_db_path,
            recent_days=runtime.config["prefilter"].get("pushed_history_days", 7),
        )
        if runtime.config["prefilter"].get("skip_already_pushed", True)
        else set()
    )
    prepared = runtime_handlers["prepare_briefing_articles"](
        freshrss_url=runtime.config["freshrss"]["url"],
        freshrss_user=runtime.config["freshrss"]["user"],
        freshrss_api_password=runtime.config["freshrss"]["api_password"],
        since_hours=effective_hours,
        limit=fetch_limit,
        max_articles=runtime.config["prefilter"]["max_articles"],
        dedup_title_threshold=runtime.config["prefilter"]["dedup_title_threshold"],
        already_pushed_ids=already_pushed,
        return_snapshot=True,
    )
    if isinstance(prepared, dict):
        snapshot_articles = prepared.get("snapshot_articles", [])
        articles = prepared.get("candidate_articles", [])
    else:
        snapshot_articles = prepared
        articles = prepared

    runtime_handlers["record_ingested_articles"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        snapshot_articles,
    )
    runtime.articles_by_id = {
        article["id"]: dict(article)
        for article in articles
        if article.get("id")
    }
    resolver_audit: dict[str, object] = {}
    resolve_shadow_event_clusters = runtime_handlers.get("resolve_shadow_event_clusters")
    if callable(resolve_shadow_event_clusters):
        resolver_kwargs = {
            "fallback_cluster_builder": runtime_handlers.get("build_shadow_event_clusters"),
        }
        if _supports_audit_sink(resolve_shadow_event_clusters):
            resolver_kwargs["audit_sink"] = resolver_audit
        runtime.shadow_event_clusters = resolve_shadow_event_clusters(
            articles,
            runtime.config,
            **resolver_kwargs,
        )
    else:
        fallback_cluster_builder = runtime_handlers.get("build_shadow_event_clusters")
        runtime.shadow_event_clusters = fallback_cluster_builder(articles) if callable(fallback_cluster_builder) else []
    runtime.event_resolver_audit = dict(resolver_audit)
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
    representative_articles = runtime_handlers["representative_articles_from_clusters"](
        runtime.shadow_event_clusters,
        articles_by_id=runtime.articles_by_id,
    )
    serialized_articles = representative_articles or articles
    runtime.active_article_ids = [
        str(article.get("id", "")).strip()
        for article in serialized_articles
        if str(article.get("id", "")).strip()
    ]
    runtime.candidate_article_ids = runtime_handlers["cluster_member_article_ids"](runtime.shadow_event_clusters)
    if not runtime.candidate_article_ids:
        runtime.candidate_article_ids = list(runtime.active_article_ids)
    runtime_handlers["record_candidate_articles"](
        runtime.fact_db_path,
        runtime.run_id,
        runtime.skill_name,
        runtime.candidate_article_ids,
    )
    return json.dumps(
        runtime_handlers["serialize_article_summaries"](
            serialized_articles,
            cluster_meta_by_article_id=runtime_handlers["representative_cluster_meta_by_article_id"](
                runtime.shadow_event_clusters,
                runtime.articles_by_id,
            ),
        ),
        ensure_ascii=False,
    )


def _supports_audit_sink(callback: object) -> bool:
    try:
        return "audit_sink" in inspect.signature(callback).parameters
    except (TypeError, ValueError):
        return False
