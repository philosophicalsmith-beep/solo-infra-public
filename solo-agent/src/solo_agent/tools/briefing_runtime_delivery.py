"""Publish shell helpers for BriefingRuntime."""

import json


def publish_scored_articles(
    runtime: object,
    scored_articles_json: str,
    requested_run_id: str,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    normalized_run_id = runtime.run_id
    if runtime_handlers["has_published_run"](runtime.fact_db_path, normalized_run_id):
        return json.dumps(
            {"status": "skipped", "reason": "duplicate_run", "run_id": normalized_run_id},
            ensure_ascii=False,
        )

    scored_articles = runtime_handlers["parse_scored_articles"](scored_articles_json)
    if runtime.skill_name == "urgent-scan":
        scored_articles = [article for article in scored_articles if article.get("is_urgent")]
    if not scored_articles:
        return json.dumps(
            {"status": "skipped", "reason": "empty_output", "run_id": normalized_run_id},
            ensure_ascii=False,
        )

    if runtime.dry_run:
        preview_messages = runtime_handlers["render_briefing"](
            scored_articles,
            urgent_only=runtime.skill_name == "urgent-scan",
        )
        preview = "\n\n".join(preview_messages) if isinstance(preview_messages, list) else preview_messages
        return json.dumps(
            {
                "status": "dry_run",
                "delivery_mode": "preview_only",
                "run_id": normalized_run_id,
                "article_count": len(scored_articles),
                "telegram_sent": False,
                "readback_applied": False,
                "side_effects_applied": False,
                "message": "dry-run 仅生成预览，未发送 Telegram，未回写已读。",
                "preview": preview,
                "requested_run_id": requested_run_id,
            },
            ensure_ascii=False,
        )

    token = runtime_handlers["get_auth_token"](
        runtime.config["freshrss"]["url"],
        runtime.config["freshrss"]["user"],
        runtime.config["freshrss"]["api_password"],
    )
    readback_article_ids = (
        list(runtime.candidate_article_ids)
        if runtime.skill_name == "daily-briefing"
        else None
    )
    result = runtime_handlers["publish_briefing_message"](
        scored_articles=scored_articles,
        bot_token=runtime.config["telegram"]["bot_token"],
        chat_id=runtime.config["telegram"]["chat_id"],
        freshrss_url=runtime.config["freshrss"]["url"],
        freshrss_token=token,
        urgent_only=runtime.skill_name == "urgent-scan",
        readback_article_ids=readback_article_ids,
    )
    runtime_handlers["record_publication"](
        runtime.fact_db_path,
        normalized_run_id,
        runtime.skill_name,
        result["article_ids"],
    )
    runtime_handlers["mark_event_clusters_pushed"](
        runtime.fact_db_path,
        normalized_run_id,
        result["article_ids"],
    )

    archive_summary = {"decision_count": 0, "exported_count": 0, "failed_exports": 0}
    if runtime.skill_name == "urgent-scan":
        runtime_handlers["mark_articles_alerted"](
            runtime.fact_db_path,
            normalized_run_id,
            runtime.skill_name,
            result["article_ids"],
        )
        runtime_handlers["mark_event_clusters_alerted"](
            runtime.fact_db_path,
            normalized_run_id,
            result["article_ids"],
        )
    elif runtime.skill_name == "daily-briefing":
        archive_summary = runtime_handlers["apply_daily_publish_side_effects"](
            runtime,
            normalized_run_id=normalized_run_id,
            scored_articles=scored_articles,
            result=result,
        )

    return json.dumps(
        {
            "status": "published",
            "run_id": normalized_run_id,
            "article_count": len(result["article_ids"]),
            "read_count": result["read_count"],
            "read_article_count": len(result.get("read_article_ids", [])),
            "requested_run_id": requested_run_id,
            "archive_summary": archive_summary,
        },
        ensure_ascii=False,
    )
