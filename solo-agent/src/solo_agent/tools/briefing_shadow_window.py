"""Window and selection helpers for shadow daily planning."""

from __future__ import annotations

import re
from typing import Callable

from services.freshrss.dedup import dedup_articles


_OBVIOUS_PROMO_MARKERS = (
    "限时优惠",
    "限时折扣",
    "优惠券",
    "折扣码",
    "促销",
    "秒杀",
    "抢购",
    "返现",
    "领券",
)
_OBVIOUS_PROMO_REGEXES = (
    re.compile(r"\bcoupon\s+code\b", re.IGNORECASE),
    re.compile(r"\bpromo\s+code\b", re.IGNORECASE),
    re.compile(r"\bdiscount\s+code\b", re.IGNORECASE),
    re.compile(r"\bcashback\b", re.IGNORECASE),
    re.compile(r"\bdeal\s+alert\b", re.IGNORECASE),
    re.compile(r"\bblack\s+friday\s+(?:deal|deals|discount|discounts|sale|sales|offer|offers)\b", re.IGNORECASE),
    re.compile(r"\bcyber\s+monday\s+(?:deal|deals|discount|discounts|sale|sales|offer|offers)\b", re.IGNORECASE),
)


def _attach_export_payloads(exports: list[dict], records: list[dict]) -> list[dict]:
    records_by_id = {
        str(record.get("article_id", "")).strip(): dict(record)
        for record in records
        if str(record.get("article_id", "")).strip()
    }
    enriched: list[dict] = []
    for item in exports:
        article_id = str(item.get("article_id", "")).strip()
        enriched_item = dict(item)
        enriched_item["payload"] = records_by_id.get(article_id, {})
        enriched.append(enriched_item)
    return enriched


def _prepare_window_articles(articles: list[dict], dedup_title_threshold: float) -> list[dict]:
    prepared_articles = [dict(article) for article in articles if not _looks_like_obvious_promo(article)]
    prepared_articles = dedup_articles(prepared_articles, title_threshold=dedup_title_threshold)
    return sorted(
        prepared_articles,
        key=lambda article: int(article.get("published", 0) or 0),
        reverse=True,
    )


def _looks_like_obvious_promo(article: dict) -> bool:
    text = " ".join(
        str(article.get(field_name, "") or "").strip()
        for field_name in ("title", "source")
    ).lower()
    if not text:
        return False
    if any(marker in text for marker in _OBVIOUS_PROMO_MARKERS):
        return True
    return any(pattern.search(text) for pattern in _OBVIOUS_PROMO_REGEXES)


def _select_daily_candidate_articles(
    window_articles: list[dict],
    max_articles: int,
) -> list[dict]:
    if max_articles <= 0:
        return []

    alerted_articles = [
        dict(article)
        for article in window_articles
        if str(article.get("alerted_at", "")).strip()
    ]
    non_alerted_articles = [
        dict(article)
        for article in window_articles
        if not str(article.get("alerted_at", "")).strip()
    ]

    selected: list[dict] = []
    seen_ids: set[str] = set()
    for article in alerted_articles + non_alerted_articles:
        article_id = str(article.get("id", "")).strip()
        if not article_id or article_id in seen_ids:
            continue
        selected.append(article)
        seen_ids.add(article_id)
        if len(selected) >= max_articles:
            break
    return selected


def _select_daily_candidate_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    max_events: int,
    *,
    order_daily_candidate_clusters: Callable[[list[dict], dict[str, dict]], list[dict]],
) -> list[dict]:
    if max_events <= 0:
        return []

    ordered = order_daily_candidate_clusters(clusters, articles_by_id)
    return ordered[:max_events]


def _order_daily_candidate_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    if not clusters:
        return []

    alerted_clusters: list[dict] = []
    normal_clusters: list[dict] = []
    for cluster in clusters:
        member_ids = [
            str(member.get("article_id", "")).strip()
            for member in cluster.get("members", [])
            if str(member.get("article_id", "")).strip()
        ]
        has_alerted_member = any(
            str(articles_by_id.get(article_id, {}).get("alerted_at", "")).strip()
            for article_id in member_ids
        )
        target = alerted_clusters if has_alerted_member else normal_clusters
        target.append(cluster)

    def sort_key(cluster: dict) -> tuple[int, int, str]:
        representative_article_id = str(cluster.get("representative_article_id", "")).strip()
        representative = articles_by_id.get(representative_article_id, {})
        return (
            -int(representative.get("published", 0) or 0),
            -int(cluster.get("cluster_size", 0) or 0),
            representative_article_id,
        )

    alerted_clusters.sort(key=sort_key)
    normal_clusters.sort(key=sort_key)
    return alerted_clusters + normal_clusters


def _representative_articles_from_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    representatives: list[dict] = []
    for cluster in clusters:
        representative_article_id = str(cluster.get("representative_article_id", "")).strip()
        article = articles_by_id.get(representative_article_id)
        if article:
            representatives.append(dict(article))
    return representatives


def _cluster_member_article_ids(clusters: list[dict]) -> list[str]:
    seen_ids: set[str] = set()
    ordered_ids: list[str] = []
    for cluster in clusters:
        for member in cluster.get("members", []):
            article_id = str(member.get("article_id", "")).strip()
            if not article_id or article_id in seen_ids:
                continue
            seen_ids.add(article_id)
            ordered_ids.append(article_id)
    return ordered_ids


def _articles_by_id_for_clusters(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> dict[str, dict]:
    selected: dict[str, dict] = {}
    for cluster in clusters:
        for member in cluster.get("members", []):
            article_id = str(member.get("article_id", "")).strip()
            article = articles_by_id.get(article_id)
            if article:
                selected[article_id] = dict(article)
    return selected


def _representative_cluster_meta_by_article_id(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    include_serial_digest: bool = False,
    serial_handoff_history: list[dict] | None = None,
    *,
    build_serial_batch_digest: Callable[..., dict] | None = None,
) -> dict[str, dict]:
    meta_by_id: dict[str, dict] = {}
    for cluster in clusters:
        representative_article_id = str(cluster.get("representative_article_id", "")).strip()
        if not representative_article_id:
            continue
        representative = articles_by_id.get(representative_article_id, {})
        sources: list[str] = []
        has_alerted_member = False
        for member in cluster.get("members", []):
            article_id = str(member.get("article_id", "")).strip()
            member_article = articles_by_id.get(article_id, {})
            source = str(member_article.get("source", "")).strip()
            if source and source not in sources:
                sources.append(source)
            if str(member_article.get("alerted_at", "")).strip():
                has_alerted_member = True
        item = {
            "event_id": str(cluster.get("event_id", "")).strip(),
            "event_title": cluster.get("title", ""),
            "event_lifecycle": str(cluster.get("event_lifecycle", "")).strip(),
            "event_lifecycle_label": _event_lifecycle_label(cluster),
            "event_cluster_size": int(cluster.get("cluster_size", 0) or 0),
            "event_duplicate_count": int(cluster.get("duplicate_count", 0) or 0),
            "event_incremental_count": int(cluster.get("incremental_count", 0) or 0),
            "event_new_member_count": int(cluster.get("new_member_count", 0) or 0),
            "event_new_duplicate_count": int(cluster.get("new_duplicate_member_count", 0) or 0),
            "event_new_incremental_count": int(cluster.get("new_incremental_member_count", 0) or 0),
            "event_source_count": len(sources),
            "event_sources": sources[:3],
            "incremental_note": _event_incremental_note(cluster),
        }
        if include_serial_digest and build_serial_batch_digest is not None:
            item.update(
                build_serial_batch_digest(
                    cluster=cluster,
                    representative=representative,
                    has_alerted_member=has_alerted_member,
                    source_count=len(sources),
                    serial_handoff_history=serial_handoff_history or [],
                )
            )
        meta_by_id[representative_article_id] = item
    return meta_by_id


def _event_lifecycle_label(cluster: dict) -> str:
    lifecycle = str(cluster.get("event_lifecycle", "")).strip()
    if lifecycle == "new_event":
        return "新事件"
    if lifecycle == "updated_event":
        return "事件更新"
    return ""


def _event_incremental_note(cluster: dict) -> str:
    lifecycle = str(cluster.get("event_lifecycle", "")).strip()
    new_incremental_count = int(cluster.get("new_incremental_member_count", 0) or 0)
    new_duplicate_count = int(cluster.get("new_duplicate_member_count", 0) or 0)
    cluster_size = int(cluster.get("cluster_size", 0) or 0)

    if lifecycle == "updated_event":
        if new_incremental_count > 0 and new_duplicate_count > 0:
            return f"本轮新增 {new_incremental_count} 条进展，并补入 {new_duplicate_count} 条同题报道"
        if new_incremental_count > 0:
            return f"本轮新增 {new_incremental_count} 条进展"
        if new_duplicate_count > 0:
            return f"本轮补入 {new_duplicate_count} 条同题报道"
        return "本轮补入新报道"

    merged_count = max(cluster_size - 1, 0)
    if lifecycle == "new_event" and merged_count > 0:
        return f"首次成簇，已归并 {merged_count} 条相关报道"
    return ""


def _build_daily_window_audit(
    window_articles: list[dict],
    deduped_window_articles: list[dict],
    full_window_clusters: list[dict],
    candidate_articles: list[dict],
    max_article_budget: int,
    selected_batch_index: int = 1,
) -> dict:
    articles_by_id = {
        str(article.get("id", "")).strip(): article
        for article in deduped_window_articles
        if str(article.get("id", "")).strip()
    }
    candidate_ids = {
        str(article.get("id", "")).strip()
        for article in candidate_articles
        if str(article.get("id", "")).strip()
    }
    alerted_unsettled_article_count = sum(
        1
        for article in window_articles
        if str(article.get("alerted_at", "")).strip()
    )

    events: list[dict] = []
    candidate_event_count = 0
    alerted_unsettled_event_count = 0
    alerted_candidate_event_count = 0

    for cluster in full_window_clusters:
        member_ids = {
            str(member.get("article_id", "")).strip()
            for member in cluster.get("members", [])
            if str(member.get("article_id", "")).strip()
        }
        has_alerted_member = any(
            str(articles_by_id.get(article_id, {}).get("alerted_at", "")).strip()
            for article_id in member_ids
        )
        in_candidate_set = bool(member_ids & candidate_ids)
        if in_candidate_set:
            candidate_event_count += 1
        if has_alerted_member:
            alerted_unsettled_event_count += 1
            if in_candidate_set:
                alerted_candidate_event_count += 1
        events.append(
            {
                "event_id": str(cluster.get("event_id", "")).strip(),
                "event_title": cluster.get("title", ""),
                "representative_article_id": cluster.get("representative_article_id", ""),
                "cluster_size": int(cluster.get("cluster_size", len(cluster.get("members", []))) or 0),
                "has_alerted_member": has_alerted_member,
                "in_candidate_set": in_candidate_set,
                "excluded_reason": "" if in_candidate_set else "outside_article_budget",
            }
        )

    return {
        "selected_batch_index": selected_batch_index,
        "window_article_count": len(window_articles),
        "deduped_window_article_count": len(deduped_window_articles),
        "candidate_article_count": len(candidate_articles),
        "window_event_count": len(full_window_clusters),
        "candidate_event_count": candidate_event_count,
        "events_outside_candidate_count": max(0, len(full_window_clusters) - candidate_event_count),
        "alerted_unsettled_article_count": alerted_unsettled_article_count,
        "alerted_unsettled_event_count": alerted_unsettled_event_count,
        "alerted_candidate_event_count": alerted_candidate_event_count,
        "alerted_outside_candidate_event_count": max(
            0,
            alerted_unsettled_event_count - alerted_candidate_event_count,
        ),
        "max_article_budget": max_article_budget,
        "events": events,
    }


def _build_shadow_daily_batches(
    full_window_clusters: list[dict],
    articles_by_id: dict[str, dict],
    batch_size: int,
    *,
    order_daily_candidate_clusters: Callable[[list[dict], dict[str, dict]], list[dict]],
) -> list[dict]:
    if batch_size <= 0:
        return []

    ordered_clusters = order_daily_candidate_clusters(full_window_clusters, articles_by_id)
    batches: list[dict] = []
    for batch_index, start in enumerate(range(0, len(ordered_clusters), batch_size), start=1):
        batch_clusters = ordered_clusters[start:start + batch_size]
        if not batch_clusters:
            continue
        events: list[dict] = []
        alerted_event_count = 0
        published_values: list[int] = []
        for batch_position, cluster in enumerate(batch_clusters, start=1):
            representative_article_id = str(cluster.get("representative_article_id", "")).strip()
            representative = articles_by_id.get(representative_article_id, {})
            published = int(representative.get("published", 0) or 0)
            member_ids = [
                str(member.get("article_id", "")).strip()
                for member in cluster.get("members", [])
                if str(member.get("article_id", "")).strip()
            ]
            has_alerted_member = any(
                str(articles_by_id.get(article_id, {}).get("alerted_at", "")).strip()
                for article_id in member_ids
            )
            if has_alerted_member:
                alerted_event_count += 1
            published_values.append(published)
            events.append(
                {
                    "batch_position": batch_position,
                    "event_id": str(cluster.get("event_id", "")).strip(),
                    "event_title": cluster.get("title", ""),
                    "representative_article_id": representative_article_id,
                    "cluster_size": int(cluster.get("cluster_size", len(cluster.get("members", []))) or 0),
                    "has_alerted_member": has_alerted_member,
                    "published": published,
                }
            )
        batches.append(
            {
                "batch_index": batch_index,
                "event_count": len(events),
                "alerted_event_count": alerted_event_count,
                "first_published": max(published_values) if published_values else 0,
                "last_published": min(published_values) if published_values else 0,
                "events": events,
            }
        )
    return batches
