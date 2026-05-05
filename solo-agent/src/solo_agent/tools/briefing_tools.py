"""Runtime-bound briefing tool implementations."""

from collections.abc import Callable
import inspect
from dataclasses import dataclass, field
import re

from services.app.briefing_prepare import (
    execute as prepare_briefing_articles,
)
from services.app.event_history import find_related_historical_events
from services.app.briefing_publish import execute as publish_briefing_message
from services.app.archive_decider import decide_archives
from services.app.event_cluster_signals import extract_event_quality_hints
from services.app.llm_runtime_config import resolve_llm_runtime
from services.app.archive_staging import export_archives
from services.app.task_extract import execute as extract_tasks_from_briefing
from services.app.weekly_stats import get_weekly_stats as _get_weekly_stats
from services.freshrss.client import get_auth_token
from services.freshrss.dedup import dedup_articles
from services.telegram.renderer import render_briefing
from services.telegram.sender import send_message as _send_telegram_message

from solo_agent.core.fact_store import (
    get_pushed_article_ids,
    get_recent_ingested_articles,
    has_published_run,
    init_fact_tables,
    mark_event_clusters_alerted,
    mark_event_clusters_pushed,
    mark_event_clusters_settled,
    mark_articles_alerted,
    mark_articles_settled,
    record_event_clusters,
    record_candidate_articles,
    record_ingested_articles,
    record_judgment_entries,
    record_archive_decisions,
    record_archive_exports,
    record_daily_window_audit,
    record_event_resolver_run_audit,
    record_publication,
    record_shadow_daily_batches,
    record_shadow_event_settlement_plans,
    record_shadow_relation_judgements,
    record_shadow_relation_llm_judgements,
    record_relation_llm_full_judgements,
    record_shadow_soft_merge_groups,
    record_shadow_soft_merge_judgements,
    record_shadow_soft_merge_near_misses,
)
from solo_agent.core.shadow_embedding import (
    build_shadow_embedding_text,
    cosine_similarity,
    embed_texts as embed_shadow_texts,
)
from solo_agent.core.spine_quota import resolve_runtime_quota
from solo_agent.core.relation_llm_shadow import DEFAULT_PROMPT_VERSION
from solo_agent.tools import briefing_runtime_daily as _runtime_daily
from solo_agent.tools import briefing_runtime_delivery as _runtime_delivery
from solo_agent.tools import briefing_runtime_detail as _runtime_detail
from solo_agent.tools import briefing_runtime_fetch as _runtime_fetch
from solo_agent.tools import briefing_runtime_merge as _runtime_merge
from solo_agent.tools import briefing_runtime_publish as _runtime_publish
from solo_agent.tools import briefing_runtime_registry as _runtime_registry
from solo_agent.tools import briefing_shadow_facade as _shadow_facade
from solo_agent.tools import knowledge_wiki_tools as _knowledge_wiki_tools
from solo_agent.tools import netweave_tools as _netweave_tools
from solo_agent.tools import topic_research_tools as _topic_research_tools
from solo_agent.tools import wealthpulse_tools as _wealthpulse_tools
from solo_agent.tools import youtube_tools as _youtube_tools
from solo_agent.tools.registry import ToolRegistry


WORD_RE = re.compile(r"[A-Za-z0-9_]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
VERSION_TOKEN_RE = re.compile(r"\b\d+(?:\.\d+)+\b")
SERIALIZED_TRANSCRIPT_LIMIT = 2000
SERIAL_SHADOW_EVENT_DETAIL_LIMIT = 3
SERIAL_SHADOW_ARTICLE_DETAIL_LIMIT = 2
RELATION_GENERIC_FOCUS_HINTS = {
    "latest",
    "update",
    "中国",
    "公司",
    "产品",
    "手机",
    "系列",
    "版本",
}


def _relation_llm_shadow_config(config: dict) -> dict:
    """Merge relation shadow config with explicit/env/global fallbacks."""
    shadow_config = dict(config.get("relation_llm_shadow", {}) or {})
    quota_config = resolve_runtime_quota(
        "relation_llm_shadow",
        runtime_config=config,
        required_keys=("max_pairs_per_run",),
    )
    resolved = resolve_llm_runtime("relation_llm_shadow", runtime_config=config)

    return {
        "enabled": bool(shadow_config.get("enabled", False)),
        "mode": shadow_config.get("mode", "shadow"),
        "api_key": str(resolved.get("api_key") or ""),
        "base_url": str(resolved.get("base_url") or ""),
        "model": str(resolved.get("model") or ""),
        "temperature": float(resolved.get("temperature") or 0.0),
        "max_tokens": int(resolved.get("max_tokens") or 600),
        "timeout_seconds": float(resolved.get("timeout_seconds") or 20),
        "max_pairs_per_run": int(
            shadow_config.get(
                "max_pairs_per_run",
                quota_config.get("max_pairs_per_run", 8),
            )
            or quota_config.get("max_pairs_per_run", 8)
        ),
        "prompt_version": str(shadow_config.get("prompt_version", DEFAULT_PROMPT_VERSION) or DEFAULT_PROMPT_VERSION),
    }
SOFT_MERGE_GENERIC_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "after",
    "amid",
    "into",
    "over",
    "under",
    "about",
    "could",
    "what",
    "why",
    "how",
    "this",
    "that",
    "will",
    "they",
    "their",
    "his",
    "her",
    "its",
    "not",
    "start",
    "league",
    "world",
    "cup",
    "wins",
    "winning",
    "qualify",
    "record",
    "records",
    "report",
    "reports",
    "said",
    "says",
    "game",
    "games",
    "season",
    "team",
    "teams",
    "men",
    "power",
    "rankings",
    "tournament",
    "update",
    "breaking",
    "big",
    "but",
    "data",
    "efficient",
    "fine",
    "foundation",
    "graph",
    "graphs",
    "market",
    "follow",
    "framework",
    "lead",
    "language",
    "learning",
    "llm",
    "llms",
    "live",
    "man",
    "model",
    "models",
    "multi",
    "multimodal",
    "neural",
    "night",
    "out",
    "reinforcement",
    "series",
    "time",
    "today",
    "next",
    "tuning",
    "via",
    "stock",
    "shares",
    "company",
    "media",
    "social",
    "series",
    "version",
    "2025",
    "2026",
    "wants",
    "your",
}
SOFT_MERGE_GENERIC_CJK = {
    "消息",
    "报道",
    "报道",
    "发布",
    "宣布",
    "市场",
    "动态",
    "同比",
    "增长",
    "同比增长",
    "利润",
    "净利",
    "亿元同比",
    "元同比增",
    "公司",
    "集团",
    "系列",
    "版本",
    "手机",
    "财报",
    "亿元",
    "收入",
    "归母",
    "净利",
}
SOFT_MERGE_ALIAS_MAP = {
    "苹果": "apple",
    "英国": "uk",
    "迪士尼": "disney",
    "谷歌": "google",
    "微软": "microsoft",
    "特斯拉": "tesla",
    "英伟达": "nvidia",
    "英特尔": "intel",
}
SOFT_MERGE_CONTEXT_ANCHORS = {
    "apple",
    "disney",
    "google",
    "intel",
    "meta",
    "microsoft",
    "nvidia",
    "openai",
    "tesla",
    "trump",
    "uk",
}


@dataclass
class BriefingRuntime:
    config: dict
    skill_name: str
    run_id: str
    fact_db_path: str
    dry_run: bool = False
    daily_batch_index: int | None = None
    precomputed_daily_plan: dict | None = None
    serial_handoff_history: list[dict] = field(default_factory=list)
    articles_by_id: dict[str, dict] = field(default_factory=dict)
    active_article_ids: list[str] = field(default_factory=list)
    candidate_article_ids: list[str] = field(default_factory=list)
    shadow_event_clusters: list[dict] = field(default_factory=list)
    event_resolver_audit: dict[str, object] = field(default_factory=dict)
    serial_event_cluster_detail_calls: int = 0
    serial_article_detail_calls: int = 0

    def __post_init__(self) -> None:
        init_fact_tables(self.fact_db_path)

    def build_registry(self) -> ToolRegistry:
        """Build a registry with runtime-bound briefing tools."""
        if self.skill_name in {"topic-research", "monthly-topic-landscape"}:
            return _topic_research_tools.build_registry(self)
        if self.skill_name == "knowledge-wiki-compile":
            return _knowledge_wiki_tools.build_registry(self)
        if self.skill_name == "youtube-knowledge-intake":
            return _youtube_tools.build_registry(self)
        if self.skill_name == "portfolio-check":
            return _wealthpulse_tools.build_registry(self)
        if self.skill_name == "netweave-review":
            return _netweave_tools.build_registry(self)
        return _runtime_registry.build_registry(
            self,
            handlers={
                "serial_shadow_event_detail_limit": SERIAL_SHADOW_EVENT_DETAIL_LIMIT,
                "serial_shadow_article_detail_limit": SERIAL_SHADOW_ARTICLE_DETAIL_LIMIT,
                "get_daily_shadow_articles": _runtime_daily.get_daily_shadow_articles,
                "get_non_daily_articles": _runtime_fetch.get_non_daily_articles,
                "daily_shadow_handlers": {
                    "prepare_shadow_daily_plan": prepare_shadow_daily_plan,
                    "record_ingested_articles": record_ingested_articles,
                    "representative_articles_from_clusters": _shadow_dependency("_representative_articles_from_clusters"),
                    "cluster_member_article_ids": _shadow_dependency("_cluster_member_article_ids"),
                    "build_daily_window_audit": _shadow_dependency("_build_daily_window_audit"),
                    "record_daily_window_audit": record_daily_window_audit,
                    "record_shadow_daily_batches": record_shadow_daily_batches,
                    "articles_by_id_for_clusters": _shadow_dependency("_articles_by_id_for_clusters"),
                    "record_candidate_articles": record_candidate_articles,
                    "record_event_clusters": record_event_clusters,
                    "record_event_resolver_run_audit": record_event_resolver_run_audit,
                    "build_shadow_soft_merge_groups": _build_shadow_soft_merge_groups,
                    "record_shadow_soft_merge_groups": record_shadow_soft_merge_groups,
                    "record_shadow_soft_merge_near_misses": record_shadow_soft_merge_near_misses,
                    "build_shadow_soft_merge_judgements": _build_shadow_soft_merge_judgements,
                    "record_shadow_soft_merge_judgements": record_shadow_soft_merge_judgements,
                    "build_shadow_relation_judgements": _build_shadow_relation_judgements,
                    "record_shadow_relation_judgements": record_shadow_relation_judgements,
                    "relation_llm_shadow_config": _relation_llm_shadow_config,
                    "build_shadow_relation_llm_judgements": _build_shadow_relation_llm_judgements,
                    "record_shadow_relation_llm_judgements": record_shadow_relation_llm_judgements,
                    "record_relation_llm_full_judgements": record_relation_llm_full_judgements,
                    "representative_cluster_meta_by_article_id": _shadow_dependency("_representative_cluster_meta_by_article_id"),
                    "serialize_article_summaries": _serialize_article_summaries,
                },
                "non_daily_handlers": {
                    "get_pushed_article_ids": get_pushed_article_ids,
                    "prepare_briefing_articles": prepare_briefing_articles,
                    "record_ingested_articles": record_ingested_articles,
                    "record_candidate_articles": record_candidate_articles,
                    "build_shadow_event_clusters": lambda articles: build_shadow_event_clusters(
                        articles,
                        fact_db_path=self.fact_db_path,
                        runtime_config=self.config,
                    ),
                    "resolve_shadow_event_clusters": lambda articles, runtime_config, fallback_cluster_builder=None, completion_fn=None, audit_sink=None: resolve_shadow_event_clusters(
                        articles,
                        runtime_config,
                        fallback_cluster_builder=fallback_cluster_builder,
                        completion_fn=completion_fn,
                        audit_sink=audit_sink,
                        fact_db_path=self.fact_db_path,
                    ),
                    "representative_articles_from_clusters": _shadow_dependency("_representative_articles_from_clusters"),
                    "representative_cluster_meta_by_article_id": _shadow_dependency("_representative_cluster_meta_by_article_id"),
                    "cluster_member_article_ids": _shadow_dependency("_cluster_member_article_ids"),
                    "record_event_clusters": record_event_clusters,
                    "record_event_resolver_run_audit": record_event_resolver_run_audit,
                    "serialize_article_summaries": _serialize_article_summaries,
                },
                "get_event_clusters": _runtime_merge.get_event_clusters,
                "serialize_event_cluster_summaries": _serialize_event_cluster_summaries,
                "get_event_cluster_detail": _runtime_detail.get_event_cluster_detail,
                "serialize_event_cluster_detail": _serialize_event_cluster_detail,
                "get_article_detail": _runtime_detail.get_article_detail,
                "serialize_article_detail": _serialize_article_detail,
                "merge_similar_articles": _runtime_merge.merge_similar_articles,
                "parse_article_ids": _parse_article_ids,
                "merge_articles": _merge_articles,
                "serialize_article_summaries": _serialize_article_summaries,
                "publish_scored_articles": _runtime_delivery.publish_scored_articles,
                "has_published_run": has_published_run,
                "parse_scored_articles": _parse_scored_articles,
                "render_briefing": render_briefing,
                "get_auth_token": get_auth_token,
                "publish_briefing_message": publish_briefing_message,
                "record_publication": record_publication,
                "mark_event_clusters_pushed": mark_event_clusters_pushed,
                "mark_articles_alerted": mark_articles_alerted,
                "mark_event_clusters_alerted": mark_event_clusters_alerted,
                "apply_daily_publish_side_effects": lambda runtime, normalized_run_id, scored_articles, result: _runtime_publish.apply_daily_publish_side_effects(
                    runtime,
                    normalized_run_id=normalized_run_id,
                    scored_articles=scored_articles,
                    result=result,
                    handlers={
                        "mark_articles_settled": mark_articles_settled,
                        "mark_event_clusters_settled": mark_event_clusters_settled,
                        "build_shadow_event_settlement_plans": _shadow_dependency("_build_shadow_event_settlement_plans"),
                        "record_shadow_event_settlement_plans": record_shadow_event_settlement_plans,
                        "decide_archives": decide_archives,
                        "record_archive_decisions": record_archive_decisions,
                        "export_archives": export_archives,
                        "attach_export_payloads": _shadow_dependency("_attach_export_payloads"),
                        "record_archive_exports": record_archive_exports,
                        "extract_tasks_from_briefing": extract_tasks_from_briefing,
                        "record_judgment_entries": record_judgment_entries,
                    },
                ),
                # --- 周报 handlers ---
                "get_weekly_stats": _get_weekly_stats,
                "send_message": _send_telegram_message,
                # --- 事件追踪 handlers ---
                "find_related_historical_events": find_related_historical_events,
            },
        )


def _parse_article_ids(article_ids: str) -> list[str]:
    return _runtime_merge.parse_article_ids(article_ids)


def _parse_scored_articles(payload: str) -> list[dict]:
    return _runtime_merge.parse_scored_articles(payload)


def _serialize_article_summaries(
    articles: list[dict],
    cluster_meta_by_article_id: dict[str, dict] | None = None,
) -> list[dict]:
    return _runtime_merge.serialize_article_summaries(
        articles,
        cluster_meta_by_article_id=cluster_meta_by_article_id,
    )


def _serialize_article_detail(article: dict) -> dict:
    return _runtime_detail.serialize_article_detail(
        article,
        transcript_limit=SERIALIZED_TRANSCRIPT_LIMIT,
    )


def _serialize_event_cluster_summaries(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
) -> list[dict]:
    return _runtime_merge.serialize_event_cluster_summaries(clusters, articles_by_id)


def _serialize_event_cluster_detail(cluster: dict, articles_by_id: dict[str, dict]) -> dict:
    return _runtime_detail.serialize_event_cluster_detail(cluster, articles_by_id)


def _merge_articles(articles: list[dict]) -> list[dict]:
    return _runtime_merge.merge_articles(
        articles,
        are_semantically_similar=_shadow_dependency("_are_semantically_similar"),
        pick_richer_text=_shadow_dependency("_pick_richer_text"),
    )


def _shadow_dependency(name: str) -> Callable[..., object]:
    if name in globals():
        return globals()[name]
    return _shadow_facade.resolve_export(name)


def _supports_kwarg(callback: Callable[..., object], kwarg: str) -> bool:
    try:
        return str(kwarg) in inspect.signature(callback).parameters
    except (TypeError, ValueError):
        return False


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


def _resolve_runtime_event_clusters(
    articles: list[dict],
    runtime_config: dict | None,
    *,
    fact_db_path: str,
    fallback_cluster_builder=None,
    completion_fn=None,
    audit_sink: dict | None = None,
) -> list[dict]:
    del runtime_config
    del fact_db_path
    del fallback_cluster_builder
    del completion_fn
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


def build_shadow_event_clusters(
    articles: list[dict],
    fact_db_path: str = ":memory:",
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


def resolve_shadow_event_clusters(
    articles: list[dict],
    runtime_config: dict | None,
    *,
    fallback_cluster_builder=None,
    completion_fn=None,
    audit_sink: dict | None = None,
    fact_db_path: str = ":memory:",
) -> list[dict]:
    return _resolve_runtime_event_clusters(
        articles,
        runtime_config,
        fact_db_path=fact_db_path,
        fallback_cluster_builder=fallback_cluster_builder,
        completion_fn=completion_fn,
        audit_sink=audit_sink,
    )


def _shadow_dependencies() -> dict[str, object]:
    return {
        "prepare_briefing_articles": prepare_briefing_articles,
        "decide_archives": decide_archives,
        "build_shadow_event_clusters": build_shadow_event_clusters,
        "extract_event_quality_hints": extract_event_quality_hints,
        "dedup_articles": dedup_articles,
        "_prepare_window_articles": _shadow_dependency("_prepare_window_articles"),
        "render_briefing": render_briefing,
        "get_pushed_article_ids": get_pushed_article_ids,
        "get_recent_ingested_articles": get_recent_ingested_articles,
        "record_ingested_articles": record_ingested_articles,
        "build_shadow_embedding_text": build_shadow_embedding_text,
        "cosine_similarity": cosine_similarity,
        "embed_shadow_texts": embed_shadow_texts,
    }


def _call_shadow_facade(name: str, *args, **kwargs):
    return _shadow_facade.call_with_dependencies(
        name,
        _shadow_dependencies(),
        *args,
        **kwargs,
    )


def __getattr__(name: str):
    return _shadow_facade.resolve_export(name)


def prepare_shadow_daily_plan(*args, **kwargs):
    return _call_shadow_facade("prepare_shadow_daily_plan", *args, **kwargs)


def build_shadow_parent_commit_plan(*args, **kwargs):
    return _call_shadow_facade("build_shadow_parent_commit_plan", *args, **kwargs)


def _build_shadow_soft_merge_groups(*args, **kwargs):
    return _call_shadow_facade("_build_shadow_soft_merge_groups", *args, **kwargs)


def _build_shadow_soft_merge_judgements(*args, **kwargs):
    return _call_shadow_facade("_build_shadow_soft_merge_judgements", *args, **kwargs)


def _judge_shadow_soft_merge_pair(*args, **kwargs):
    return _call_shadow_facade("_judge_shadow_soft_merge_pair", *args, **kwargs)


def _apply_shadow_embedding_recommendations(*args, **kwargs):
    return _call_shadow_facade("_apply_shadow_embedding_recommendations", *args, **kwargs)


def _build_shadow_relation_judgements(*args, **kwargs):
    return _call_shadow_facade("_build_shadow_relation_judgements", *args, **kwargs)


def _build_shadow_relation_llm_judgements(*args, **kwargs):
    return _call_shadow_facade("_build_shadow_relation_llm_judgements", *args, **kwargs)


def _extract_relation_quality_hints(*args, **kwargs):
    return _call_shadow_facade("_extract_relation_quality_hints", *args, **kwargs)


def _judge_shadow_relation_pair(*args, **kwargs):
    return _call_shadow_facade("_judge_shadow_relation_pair", *args, **kwargs)
