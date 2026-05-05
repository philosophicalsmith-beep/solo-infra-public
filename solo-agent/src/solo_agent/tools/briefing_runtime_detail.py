"""Detail and budget helpers for BriefingRuntime read tools."""

import json


def get_event_cluster_detail(
    runtime: object,
    event_id: str,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    event_detail_limit = int(runtime_handlers.get("event_detail_limit", 6) or 6)
    serialize_event_cluster_detail = runtime_handlers.get(
        "serialize_event_cluster_detail",
        _serialize_event_cluster_detail,
    )

    if _is_shadow_serial_daily(runtime):
        if runtime.serial_event_cluster_detail_calls >= event_detail_limit:
            return json.dumps(
                {
                    "budget_exhausted": True,
                    "message": "shadow serial 模式下 get_event_cluster_detail 已达到本批预算，请停止继续展开明细，并立即基于现有摘要调用 publish_briefing，或明确本批无输出。",
                },
                ensure_ascii=False,
            )

    normalized_event_id = event_id.strip()
    cluster = next(
        (
            item
            for item in runtime.shadow_event_clusters
            if str(item.get("event_id", "")).strip() == normalized_event_id
        ),
        None,
    )
    if not cluster:
        raise ValueError(f"未找到事件：{event_id}")

    if _is_shadow_serial_daily(runtime):
        runtime.serial_event_cluster_detail_calls += 1

    return json.dumps(
        serialize_event_cluster_detail(cluster, runtime.articles_by_id),
        ensure_ascii=False,
    )


def get_article_detail(
    runtime: object,
    article_id: str,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    article_detail_limit = int(runtime_handlers.get("article_detail_limit", 5) or 5)
    serialize_article_detail = runtime_handlers.get(
        "serialize_article_detail",
        _serialize_article_detail,
    )

    if _is_shadow_serial_daily(runtime):
        if runtime.serial_article_detail_calls >= article_detail_limit:
            return json.dumps(
                {
                    "budget_exhausted": True,
                    "message": "shadow serial 模式下 get_article_detail 已达到本批预算，请停止继续展开正文，并立即基于现有摘要调用 publish_briefing，或明确本批无输出。",
                },
                ensure_ascii=False,
            )

    if article_id not in runtime.articles_by_id:
        raise ValueError(f"未找到文章：{article_id}")

    if _is_shadow_serial_daily(runtime):
        runtime.serial_article_detail_calls += 1

    return json.dumps(
        serialize_article_detail(runtime.articles_by_id[article_id]),
        ensure_ascii=False,
    )


def serialize_article_detail(article: dict, transcript_limit: int = 2000) -> dict:
    detail = {
        "id": article.get("id", ""),
        "title": article.get("title", ""),
        "content": article.get("content", ""),
        "url": article.get("url", ""),
        "source": article.get("source", ""),
        "published": article.get("published", 0),
    }
    if article.get("is_youtube"):
        detail["is_youtube"] = True
        detail["transcript_language"] = article.get("transcript_language", "")
        detail["transcript_text"] = article.get("transcript_text", "")[:transcript_limit]
    if article.get("merged_ids"):
        detail["merged_ids"] = article.get("merged_ids", [])
    return detail


def serialize_event_cluster_detail(cluster: dict, articles_by_id: dict[str, dict]) -> dict:
    representative_article_id = str(cluster.get("representative_article_id", "")).strip()
    representative = articles_by_id.get(representative_article_id, {})
    return {
        "event_id": cluster.get("event_id", ""),
        "title": cluster.get("title", ""),
        "representative_article_id": representative_article_id,
        "representative_title": representative.get("title", "") or cluster.get("title", ""),
        "representative_source": representative.get("source", ""),
        "representative_published": representative.get("published", 0),
        "cluster_size": cluster.get("cluster_size", 0),
        "duplicate_count": cluster.get("duplicate_count", 0),
        "incremental_count": cluster.get("incremental_count", 0),
        "members": [
            {
                "article_id": member.get("article_id", ""),
                "role": member.get("role", ""),
                "title": member.get("title", ""),
                "source": articles_by_id.get(str(member.get("article_id", "")).strip(), {}).get("source", ""),
                "published": articles_by_id.get(
                    str(member.get("article_id", "")).strip(),
                    {},
                ).get("published", member.get("published", 0)),
            }
            for member in cluster.get("members", [])
        ],
    }


def _is_shadow_serial_daily(runtime: object) -> bool:
    return bool(runtime.precomputed_daily_plan and runtime.skill_name == "daily-briefing" and runtime.dry_run)


def _serialize_article_detail(article: dict) -> dict:
    return serialize_article_detail(article)


def _serialize_event_cluster_detail(cluster: dict, articles_by_id: dict[str, dict]) -> dict:
    return serialize_event_cluster_detail(cluster, articles_by_id)