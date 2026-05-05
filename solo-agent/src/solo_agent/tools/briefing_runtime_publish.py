"""Daily publish side-effect helpers for BriefingRuntime."""


def apply_daily_publish_side_effects(
    runtime: object,
    normalized_run_id: str,
    scored_articles: list[dict],
    result: dict,
    handlers: dict[str, object] | None = None,
) -> dict:
    runtime_handlers = dict(handlers or {})

    runtime_handlers["mark_articles_settled"](
        runtime.fact_db_path,
        normalized_run_id,
        runtime.skill_name,
        runtime.candidate_article_ids,
    )
    runtime_handlers["mark_event_clusters_settled"](
        runtime.fact_db_path,
        normalized_run_id,
    )
    settlement_plans = runtime_handlers["build_shadow_event_settlement_plans"](
        scored_articles=scored_articles,
        clusters=runtime.shadow_event_clusters,
    )
    runtime_handlers["record_shadow_event_settlement_plans"](
        runtime.fact_db_path,
        normalized_run_id,
        runtime.skill_name,
        settlement_plans,
    )

    taskforge_summary = {"created_count": 0}
    taskforge_config = dict(runtime.config.get("taskforge", {}) or {})
    if taskforge_config.get("enabled", False) and taskforge_config.get("auto_extract_from_briefing", False):
        created_tasks = runtime_handlers["extract_tasks_from_briefing"](
            runtime.fact_db_path,
            scored_articles,
            min_score=int(taskforge_config.get("auto_extract_min_score", 85) or 85),
            max_tasks=int(taskforge_config.get("auto_extract_max_tasks", 5) or 5),
            default_priority=str(taskforge_config.get("default_priority", "P2") or "P2"),
        )
        taskforge_summary["created_count"] = len(created_tasks)

    # 判断回溯：score >= 80 的文章写入 judgment_log
    from datetime import datetime, timedelta

    high_score_entries = [
        {
            "entity_type": "article",
            "entity_id": str(article.get("id", "")),
            "judgment": "important",
            "score": float(article.get("score", 0)),
            "review_after": (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for article in scored_articles
        if float(article.get("score", 0) or 0) >= 80
    ]
    if high_score_entries:
        handler = runtime_handlers.get("record_judgment_entries")
        if handler:
            handler(runtime.fact_db_path, high_score_entries)

    archive_summary = {"decision_count": 0, "exported_count": 0, "failed_exports": 0}
    if not runtime.config.get("archival", {}).get("enabled", False):
        return {
            **archive_summary,
            "task_created_count": taskforge_summary["created_count"],
        }

    archive_result = runtime_handlers["decide_archives"](
        scored_articles=scored_articles,
        articles_by_id=runtime.articles_by_id,
        candidate_article_ids=runtime.candidate_article_ids,
        archival_config=runtime.config.get("archival", {}),
    )
    runtime_handlers["record_archive_decisions"](
        runtime.fact_db_path,
        normalized_run_id,
        archive_result["decisions"],
    )
    exports = []
    staging_dir = runtime.config.get("archival", {}).get("staging_dir", "")
    if staging_dir and archive_result["exports"]:
        exports = runtime_handlers["export_archives"](
            run_id=normalized_run_id,
            records=archive_result["exports"],
            staging_dir=staging_dir,
        )
        exports = runtime_handlers["attach_export_payloads"](exports, archive_result["exports"])
        runtime_handlers["record_archive_exports"](runtime.fact_db_path, normalized_run_id, exports)
    return {
        "decision_count": len(archive_result["decisions"]),
        "exported_count": sum(1 for item in exports if item["status"] == "exported"),
        "failed_exports": sum(1 for item in exports if item["status"] != "exported"),
        "task_created_count": taskforge_summary["created_count"],
    }
