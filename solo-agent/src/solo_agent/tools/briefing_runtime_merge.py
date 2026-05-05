"""Merge, parse, and summary serialization helpers for BriefingRuntime."""

import json
import re


GREADER_ID_RE = re.compile(r"tag:google\.com,2005:reader/item/[A-Za-z0-9]+")


def parse_article_ids(article_ids: str) -> list[str]:
    try:
        parsed = json.loads(article_ids)
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except json.JSONDecodeError:
        pass
    matched_ids = GREADER_ID_RE.findall(article_ids)
    if matched_ids:
        return matched_ids
    return [item.strip() for item in article_ids.split(",") if item.strip()]


def parse_scored_articles(payload: str) -> list[dict]:
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("publish_briefing 需要合法 JSON") from exc

    if isinstance(parsed, dict):
        parsed = parsed.get("articles", [])
    if not isinstance(parsed, list):
        raise ValueError("publish_briefing 需要文章数组")

    return [article for article in parsed if isinstance(article, dict)]


def serialize_article_summaries(
    articles: list[dict],
    cluster_meta_by_article_id: dict[str, dict] | None = None,
) -> list[dict]:
    serialized = []
    for article in articles:
        item = {
            "id": article.get("id", ""),
            "title": article.get("title", ""),
            "url": article.get("url", ""),
            "source": article.get("source", ""),
            "published": article.get("published", 0),
        }
        article_id = str(article.get("id", "")).strip()
        cluster_meta = (cluster_meta_by_article_id or {}).get(article_id, {})
        if cluster_meta:
            item.update(cluster_meta)
        if article.get("is_youtube"):
            item["is_youtube"] = True
            item["transcript_language"] = article.get("transcript_language", "")
        if article.get("merged_ids"):
            item["merged_ids"] = article.get("merged_ids", [])
        serialized.append(item)
    return serialized


def serialize_event_cluster_summaries(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    serialized = []
    for cluster in clusters:
        representative_article_id = str(cluster.get("representative_article_id", "")).strip()
        representative = articles_by_id.get(representative_article_id, {})
        sources: list[str] = []
        for member in cluster.get("members", []):
            article_id = str(member.get("article_id", "")).strip()
            source = str(articles_by_id.get(article_id, {}).get("source", "")).strip()
            if source and source not in sources:
                sources.append(source)
        serialized.append(
            {
                "event_id": cluster.get("event_id", ""),
                "title": cluster.get("title", ""),
                "event_lifecycle": cluster.get("event_lifecycle", ""),
                "representative_article_id": representative_article_id,
                "representative_title": representative.get("title", "") or cluster.get("title", ""),
                "representative_source": representative.get("source", ""),
                "representative_published": representative.get("published", 0),
                "cluster_size": cluster.get("cluster_size", 0),
                "duplicate_count": cluster.get("duplicate_count", 0),
                "incremental_count": cluster.get("incremental_count", 0),
                "new_member_count": cluster.get("new_member_count", 0),
                "new_duplicate_member_count": cluster.get("new_duplicate_member_count", 0),
                "new_incremental_member_count": cluster.get("new_incremental_member_count", 0),
                "source_count": len(sources),
                "sources": sources[:5],
            }
        )
    return serialized


def merge_articles(
    articles: list[dict],
    *,
    are_semantically_similar,
    pick_richer_text,
) -> list[dict]:
    if not articles:
        return []

    remaining = sorted(
        (dict(article) for article in articles),
        key=lambda article: len(article.get("content", "")),
        reverse=True,
    )
    merged: list[dict] = []

    while remaining:
        primary = remaining.pop(0)
        primary.setdefault("merged_ids", [primary.get("id")])
        kept: list[dict] = []
        for candidate in remaining:
            if are_semantically_similar(primary, candidate):
                primary["merged_ids"].append(candidate.get("id"))
                primary["content"] = pick_richer_text(
                    primary.get("content", ""),
                    candidate.get("content", ""),
                )
            else:
                kept.append(candidate)
        remaining = kept
        merged.append(primary)

    return merged


def get_event_clusters(
    runtime: object,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    return json.dumps(
        runtime_handlers["serialize_event_cluster_summaries"](
            runtime.shadow_event_clusters,
            runtime.articles_by_id,
        ),
        ensure_ascii=False,
    )


def merge_similar_articles(
    runtime: object,
    article_ids: str,
    handlers: dict[str, object] | None = None,
) -> str:
    runtime_handlers = dict(handlers or {})
    ids = runtime_handlers["parse_article_ids"](article_ids)
    selected = [
        runtime.articles_by_id[article_id]
        for article_id in ids
        if article_id in runtime.articles_by_id
    ]
    if len(selected) < 2:
        raise ValueError("merge_similar_articles 至少需要 2 篇有效文章")

    merged = runtime_handlers["merge_articles"](selected)
    if not merged:
        raise ValueError("merge_similar_articles 没有可合并的文章")

    for article in merged:
        runtime.articles_by_id[article["id"]] = article

    merged_ids = {article["id"] for article in merged}
    runtime.active_article_ids = [
        current_article_id
        for current_article_id in runtime.active_article_ids
        if current_article_id not in ids or current_article_id in merged_ids
    ]
    for article in merged:
        if article["id"] not in runtime.active_article_ids:
            runtime.active_article_ids.append(article["id"])

    return json.dumps(
        runtime_handlers["serialize_article_summaries"](merged),
        ensure_ascii=False,
    )
