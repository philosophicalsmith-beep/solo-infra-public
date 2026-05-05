"""relation shadow 规则与判定 helper。"""

from services.app.event_cluster_signals import extract_event_quality_hints as _default_extract_event_quality_hints

from solo_agent.core.relation_llm_shadow import (
    build_relation_llm_shadow_judgements as _default_build_relation_llm_shadow_judgements,
)
from solo_agent.tools import briefing_shadow_soft_merge as _soft_merge

extract_event_quality_hints = _default_extract_event_quality_hints
build_relation_llm_shadow_judgements = _default_build_relation_llm_shadow_judgements
soft_merge_actions_compatible = _soft_merge._soft_merge_actions_compatible
soft_merge_topics_compatible = _soft_merge._soft_merge_topics_compatible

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


def sync_dependencies(dependencies: dict[str, object]) -> None:
    """允许上层 façade 在运行时覆盖依赖，保持 monkeypatch 接缝稳定。"""
    globals().update(dependencies)


def _dependency(name: str):
    value = globals().get(name)
    if value is None:
        raise RuntimeError(f"briefing_shadow_relation dependency not configured: {name}")
    return value


def _build_shadow_relation_judgements(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    *,
    mode: str = "shadow",
) -> list[dict]:
    """基于同事件簇成员生成 relation shadow pair。"""
    pairs: list[dict] = []
    for cluster in clusters:
        event_id = str(cluster.get("event_id", "") or "")
        representative_article_id = str(cluster.get("representative_article_id", "") or "")
        representative_article = articles_by_id.get(representative_article_id, {})
        if not event_id or not representative_article_id or not representative_article:
            continue
        representative_title = str(representative_article.get("title", "") or "")
        representative_content = str(
            representative_article.get("content", "") or representative_article.get("transcript_text", "") or ""
        )
        representative_hints = _extract_relation_quality_hints(representative_title, representative_content)
        for member in cluster.get("members", []):
            member_article_id = str(member.get("article_id", "") or "")
            current_member_role = str(member.get("role", "") or "")
            if current_member_role == "representative" or not member_article_id or member_article_id == representative_article_id:
                continue
            member_article = articles_by_id.get(member_article_id, {})
            if not member_article:
                continue
            member_title = str(member_article.get("title", "") or "")
            member_content = str(member_article.get("content", "") or member_article.get("transcript_text", "") or "")
            member_hints = _extract_relation_quality_hints(member_title, member_content)
            relation_recommendation, relation_reason, relation_details = _judge_shadow_relation_pair(
                representative_hints=representative_hints,
                member_hints=member_hints,
                title_similarity=float(member.get("title_similarity", 0.0) or 0.0),
                current_member_role=current_member_role,
            )
            pairs.append(
                {
                    "event_id": event_id,
                    "pair_id": f"{event_id}::{representative_article_id}::{member_article_id}",
                    "representative_article_id": representative_article_id,
                    "member_article_id": member_article_id,
                    "representative_title": representative_title,
                    "member_title": member_title,
                    "current_member_role": current_member_role,
                    "same_event_basis": "cluster_membership_shadow",
                    "relation_recommendation": relation_recommendation,
                    "relation_reason": relation_reason,
                    "title_similarity": float(member.get("title_similarity", 0.0) or 0.0),
                    "left_action_hint": str(representative_hints.get("action_hint", "") or ""),
                    "right_action_hint": str(member_hints.get("action_hint", "") or ""),
                    "left_topic_hint": str(representative_hints.get("topic_hint", "") or ""),
                    "right_topic_hint": str(member_hints.get("topic_hint", "") or ""),
                    "left_primary_entity": str(representative_hints.get("primary_entity", "") or ""),
                    "right_primary_entity": str(member_hints.get("primary_entity", "") or ""),
                    **relation_details,
                }
            )
    if mode == "full_cluster":
        for pair in pairs:
            pair["_mode"] = "full_cluster"
    return pairs


def _build_shadow_relation_llm_judgements(
    relation_pairs: list[dict],
    relation_llm_config: dict | None = None,
) -> list[dict] | None:
    """为 relation boundary pair 生成窄范围 LLM shadow 建议。"""
    relation_builder = _dependency("build_relation_llm_shadow_judgements")
    config = dict(relation_llm_config or {})
    mode = config.pop("mode", "shadow")
    return relation_builder(
        relation_pairs,
        config,
        mode=mode,
    )


def _extract_relation_quality_hints(title: str, content: str = "") -> dict:
    """relation shadow 更看重标题边界，因此优先保留 title-only 的实体与主题提示。"""
    extract_hints = _dependency("extract_event_quality_hints")
    title_only_hints = extract_hints(title)
    full_hints = extract_hints(title, content)
    full_hints["action_hint"] = title_only_hints.get("action_hint", "")
    full_hints["topic_hint"] = title_only_hints.get("topic_hint", "")
    full_hints["entity_hints"] = title_only_hints.get("entity_hints", {})
    full_hints["primary_entity"] = title_only_hints.get("primary_entity", "")
    full_hints["focus_hints"] = title_only_hints.get("focus_hints", [])
    full_hints["shadow_lexical_tokens"] = title_only_hints.get("shadow_lexical_tokens", [])
    return full_hints


def _judge_shadow_relation_pair(
    representative_hints: dict,
    member_hints: dict,
    title_similarity: float,
    current_member_role: str,
) -> tuple[str, str, dict]:
    """仅根据 relation 线索给出 shadow recommendation，不直接修改生产角色。"""
    actions_compatible = _dependency("soft_merge_actions_compatible")
    topics_compatible = _dependency("soft_merge_topics_compatible")
    generic_focus_hints = set(_dependency("RELATION_GENERIC_FOCUS_HINTS"))

    rep_action = str(representative_hints.get("action_hint", "") or "")
    member_action = str(member_hints.get("action_hint", "") or "")
    rep_topic = str(representative_hints.get("topic_hint", "") or "")
    member_topic = str(member_hints.get("topic_hint", "") or "")
    rep_entities = dict(representative_hints.get("entity_hints", {}) or {})
    member_entities = dict(member_hints.get("entity_hints", {}) or {})
    shared_entity_hints = {
        key: sorted(set(rep_entities.get(key, [])) & set(member_entities.get(key, [])))
        for key in ("orgs", "persons", "products", "countries_regions")
    }
    new_numeric_hints = sorted(set(member_hints.get("numeric_hints", [])) - set(representative_hints.get("numeric_hints", [])))
    new_detail_hints = sorted(set(member_hints.get("detail_hints", [])) - set(representative_hints.get("detail_hints", [])))
    shared_focus_hints = sorted(
        set(member_hints.get("focus_hints", [])) & set(representative_hints.get("focus_hints", [])) - generic_focus_hints
    )
    new_focus_hints = sorted(
        set(member_hints.get("focus_hints", [])) - set(representative_hints.get("focus_hints", [])) - generic_focus_hints
    )
    details = {
        "shared_entity_hints": shared_entity_hints,
        "shared_focus_hints": shared_focus_hints,
        "new_numeric_hints": new_numeric_hints,
        "new_detail_hints": new_detail_hints,
        "new_focus_hints": new_focus_hints,
    }
    if not actions_compatible(rep_action, member_action):
        return "distinct", "relation_action_conflict", details
    if not topics_compatible(rep_topic, member_topic):
        return "distinct", "relation_topic_conflict", details
    if _relation_action_bridge_requires_separation(
        rep_action=rep_action,
        member_action=member_action,
        shared_entity_hints=shared_entity_hints,
        new_focus_hints=new_focus_hints,
        new_detail_hints=new_detail_hints,
        title_similarity=title_similarity,
    ):
        return "distinct", "relation_action_bridge_conflict", details
    rep_primary = str(representative_hints.get("primary_entity", "") or "")
    member_primary = str(member_hints.get("primary_entity", "") or "")
    if rep_primary and member_primary and rep_primary != member_primary and not any(shared_entity_hints.values()):
        return "distinct", "relation_entity_conflict", details
    if _relation_duplicate_rephrase(
        title_similarity=title_similarity,
        new_numeric_hints=new_numeric_hints,
        new_detail_hints=new_detail_hints,
        new_focus_hints=new_focus_hints,
    ):
        return "duplicate", "weak_focus_drift_duplicate", details
    if _relation_duplicate_rephrase_for_current_duplicate(
        title_similarity=title_similarity,
        current_member_role=current_member_role,
        shared_entity_hints=shared_entity_hints,
        shared_focus_hints=shared_focus_hints,
        new_numeric_hints=new_numeric_hints,
        new_detail_hints=new_detail_hints,
        new_focus_hints=new_focus_hints,
    ):
        return "duplicate", "shared_entity_rephrase_duplicate", details
    if new_numeric_hints:
        return "incremental", "new_numeric_hints", details
    if new_detail_hints:
        return "incremental", "new_detail_hints", details
    if new_focus_hints and title_similarity >= 0.72:
        return "incremental", "new_focus_hints", details
    if title_similarity >= 0.94 and not new_numeric_hints and not new_detail_hints and not new_focus_hints:
        return "duplicate", "near_duplicate_titles", details
    if current_member_role == "incremental" and title_similarity >= 0.68:
        return "incremental", "current_cluster_incremental", details
    if current_member_role == "duplicate" and shared_focus_hints and len(new_focus_hints) >= 2 and title_similarity >= 0.58:
        return "incremental", "current_duplicate_with_new_focus", details
    if current_member_role == "duplicate" and title_similarity >= 0.78:
        return "duplicate", "current_cluster_duplicate", details
    return "needs_review", "relation_boundary_uncertain", details


def _relation_action_bridge_requires_separation(
    *,
    rep_action: str,
    member_action: str,
    shared_entity_hints: dict,
    new_focus_hints: list[str],
    new_detail_hints: list[str],
    title_similarity: float,
) -> bool:
    if {rep_action, member_action} != {"pricing", "launch"}:
        return False
    shared_orgs = set(shared_entity_hints.get("orgs", []))
    shared_products = set(shared_entity_hints.get("products", []))
    if not (shared_orgs or shared_products):
        return False
    if new_detail_hints:
        return False
    if title_similarity < 0.85:
        return False
    return len(new_focus_hints) >= 3


def _relation_duplicate_rephrase(
    *,
    title_similarity: float,
    new_numeric_hints: list[str],
    new_detail_hints: list[str],
    new_focus_hints: list[str],
) -> bool:
    if new_numeric_hints or new_detail_hints:
        return False
    if len(new_focus_hints) > 1:
        return False
    return title_similarity >= 0.9


def _relation_duplicate_rephrase_for_current_duplicate(
    *,
    title_similarity: float,
    current_member_role: str,
    shared_entity_hints: dict,
    shared_focus_hints: list[str],
    new_numeric_hints: list[str],
    new_detail_hints: list[str],
    new_focus_hints: list[str],
) -> bool:
    if current_member_role != "duplicate":
        return False
    if new_numeric_hints or new_detail_hints:
        return False
    if title_similarity < 0.92:
        return False
    if len(shared_focus_hints) < 3:
        return False
    if len(new_focus_hints) > 5:
        return False
    substantive_shared_entity = bool(
        shared_entity_hints.get("orgs")
        or shared_entity_hints.get("persons")
        or shared_entity_hints.get("products")
    )
    return substantive_shared_entity
