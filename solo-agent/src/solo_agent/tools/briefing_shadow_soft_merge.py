"""Same-event soft-merge helpers extracted from briefing shadow tooling."""

import re
from difflib import SequenceMatcher

from solo_agent.core.soft_merge_auto_verdict import auto_verdict_soft_merge_pair


extract_event_quality_hints = None
build_shadow_embedding_text = None
cosine_similarity = None
embed_shadow_texts = None

WORD_RE = re.compile(r"[A-Za-z0-9_]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)
VERSION_TOKEN_RE = re.compile(r"\b\d+(?:\.\d+)+\b")
SOFT_MERGE_GENERIC_WORDS = {
    "the", "and", "for", "with", "from", "after", "amid", "into", "over", "under", "about",
    "could", "what", "why", "how", "this", "that", "will", "they", "their", "his", "her", "its",
    "not", "start", "league", "world", "cup", "wins", "winning", "qualify", "record", "records",
    "report", "reports", "said", "says", "game", "games", "season", "team", "teams", "men",
    "power", "rankings", "tournament", "update", "breaking", "big", "but", "data", "efficient",
    "fine", "foundation", "graph", "graphs", "market", "follow", "framework", "lead", "language",
    "learning", "llm", "llms", "live", "man", "model", "models", "multi", "multimodal", "neural",
    "night", "out", "reinforcement", "series", "time", "today", "next", "tuning", "via", "stock",
    "shares", "company", "media", "social", "version", "2025", "2026", "wants", "your",
}
SOFT_MERGE_GENERIC_CJK = {
    "消息", "报道", "发布", "宣布", "市场", "动态", "同比", "增长", "同比增长", "利润", "净利",
    "亿元同比", "元同比增", "公司", "集团", "系列", "版本", "手机", "财报", "亿元", "收入", "归母",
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
    "apple", "disney", "google", "intel", "meta", "microsoft", "nvidia", "openai", "tesla", "trump", "uk",
}


def sync_dependencies(dependencies: dict[str, object]) -> None:
    globals().update(dependencies)


def _dependency(name: str):
    value = globals().get(name)
    if value is None:
        raise RuntimeError(f"briefing_shadow_soft_merge dependency not configured: {name}")
    return value


def _build_shadow_soft_merge_groups(
    clusters: list[dict],
    articles_by_id: dict[str, dict],
    max_cluster_size: int = 3,
    max_time_gap_hours: int = 12,
) -> tuple[list[dict], list[dict]]:
    extract_hints = _dependency("extract_event_quality_hints")

    eligible: list[dict] = []
    for cluster in clusters:
        cluster_size = int(cluster.get("cluster_size", len(cluster.get("members", []))) or 0)
        if cluster_size <= 0 or cluster_size > max_cluster_size:
            continue
        representative_article_id = str(cluster.get("representative_article_id", "")).strip()
        representative = articles_by_id.get(representative_article_id, {})
        title = str(cluster.get("title", "")).strip()
        published = int(representative.get("published", 0) or 0)
        anchor_tokens = _extract_soft_merge_anchor_tokens(title)
        if not title or not anchor_tokens:
            continue
        sources: list[str] = []
        for member in cluster.get("members", []):
            article_id = str(member.get("article_id", "")).strip()
            source = str(articles_by_id.get(article_id, {}).get("source", "")).strip()
            if source and source not in sources:
                sources.append(source)
        eligible.append(
            {
                "event_id": str(cluster.get("event_id", "")).strip(),
                "event_title": title,
                "representative_article_id": representative_article_id,
                "cluster_size": cluster_size,
                "published": published,
                "source_count": len(sources),
                "anchor_tokens": anchor_tokens,
                "normalized_title": _normalize_soft_merge_title(title),
                **extract_hints(
                    title,
                    str(representative.get("content", "") or representative.get("transcript_text", "") or ""),
                ),
            }
        )

    candidate_pairs: list[dict] = []
    near_miss_pairs: list[dict] = []
    max_time_gap = max_time_gap_hours * 3600
    for index, left in enumerate(eligible):
        for right in eligible[index + 1:]:
            time_gap = abs(int(left.get("published", 0) or 0) - int(right.get("published", 0) or 0))
            if time_gap > max_time_gap:
                continue
            shared_anchor_tokens = sorted(left["anchor_tokens"] & right["anchor_tokens"])
            distinct_shared_anchor_count = _distinct_soft_merge_anchor_count(shared_anchor_tokens)
            substantive_shared_anchor_count = _substantive_soft_merge_anchor_count(shared_anchor_tokens)
            title_similarity = _soft_merge_title_similarity(
                left["normalized_title"],
                right["normalized_title"],
            )
            shared_shadow_lexical_tokens = sorted(
                set(left.get("shadow_lexical_tokens", [])) & set(right.get("shadow_lexical_tokens", []))
            )
            shadow_lexical_overlap = _shadow_lexical_overlap(
                left.get("shadow_lexical_tokens", []),
                right.get("shadow_lexical_tokens", []),
            )
            entity_candidate_allowed, entity_gate_reason, entity_review_reason = _classify_entity_boundary_pair(
                left,
                right,
            )
            is_candidate, gate_reason = _classify_soft_merge_candidate_pair(
                title_similarity,
                distinct_shared_anchor_count,
                substantive_shared_anchor_count,
                len(shared_shadow_lexical_tokens),
                shadow_lexical_overlap,
                left,
                right,
            )
            if is_candidate and not entity_candidate_allowed:
                is_candidate = False
                gate_reason = entity_gate_reason
            shared_focus_hints = sorted(set(left.get("focus_hints", [])) & set(right.get("focus_hints", [])))[:5]
            shared_entity_hints = _shared_entity_hints(left, right)
            if not is_candidate:
                if gate_reason and _should_record_soft_merge_near_miss(
                    block_reason=gate_reason,
                    title_similarity=title_similarity,
                    distinct_shared_anchor_count=distinct_shared_anchor_count,
                    substantive_shared_anchor_count=substantive_shared_anchor_count,
                    shared_focus_hint_count=len(shared_focus_hints),
                ):
                    near_miss_pairs.append(
                        {
                            "left_event_id": left["event_id"],
                            "right_event_id": right["event_id"],
                            "pair_id": f"{left['event_id']}::{right['event_id']}",
                            "block_reason": gate_reason,
                            "title_similarity": round(title_similarity, 4),
                            "shared_anchor_tokens": shared_anchor_tokens[:5],
                            "shared_focus_hints": shared_focus_hints,
                            "shared_shadow_lexical_tokens": shared_shadow_lexical_tokens[:5],
                            "shadow_lexical_overlap": round(shadow_lexical_overlap, 4),
                            "shadow_lexical_mode": left.get("shadow_lexical_mode", "unknown"),
                            "shared_entity_hints": shared_entity_hints,
                            "left_primary_entity": left.get("primary_entity", ""),
                            "right_primary_entity": right.get("primary_entity", ""),
                            "distinct_shared_anchor_count": distinct_shared_anchor_count,
                            "substantive_shared_anchor_count": substantive_shared_anchor_count,
                        }
                    )
                continue
            candidate_pairs.append(
                {
                    "left_event_id": left["event_id"],
                    "right_event_id": right["event_id"],
                    "pair_id": f"{left['event_id']}::{right['event_id']}",
                    "title_similarity": round(title_similarity, 4),
                    "shared_anchor_tokens": shared_anchor_tokens[:5],
                    "distinct_shared_anchor_count": distinct_shared_anchor_count,
                    "substantive_shared_anchor_count": substantive_shared_anchor_count,
                    "left_action_hint": left.get("action_hint", "generic"),
                    "right_action_hint": right.get("action_hint", "generic"),
                    "left_topic_hint": left.get("topic_hint", "other"),
                    "right_topic_hint": right.get("topic_hint", "other"),
                    "left_format_hint": left.get("format_hint", "straight"),
                    "right_format_hint": right.get("format_hint", "straight"),
                    "shared_focus_hints": shared_focus_hints,
                    "shared_shadow_lexical_tokens": shared_shadow_lexical_tokens[:5],
                    "shadow_lexical_overlap": round(shadow_lexical_overlap, 4),
                    "shadow_lexical_mode": left.get("shadow_lexical_mode", "unknown"),
                    "shared_entity_hints": shared_entity_hints,
                    "left_primary_entity": left.get("primary_entity", ""),
                    "right_primary_entity": right.get("primary_entity", ""),
                    "entity_boundary_reason": entity_review_reason,
                    "left_event_title": left.get("event_title", ""),
                    "right_event_title": right.get("event_title", ""),
                    "left_entity_hints": dict(left.get("entity_hints", {}) or {}),
                    "right_entity_hints": dict(right.get("entity_hints", {}) or {}),
                    "candidate_reason": _soft_merge_candidate_reason(
                        title_similarity,
                        distinct_shared_anchor_count,
                        len(shared_shadow_lexical_tokens),
                        shadow_lexical_overlap,
                        left,
                        right,
                    ),
                }
            )

    if not candidate_pairs:
        return [], near_miss_pairs

    event_ids = [item["event_id"] for item in eligible]
    parent = {event_id: event_id for event_id in event_ids}

    def find(event_id: str) -> str:
        root = parent[event_id]
        while root != parent[root]:
            root = parent[root]
        while event_id != root:
            next_event_id = parent[event_id]
            parent[event_id] = root
            event_id = next_event_id
        return root

    def union(left_event_id: str, right_event_id: str) -> None:
        left_root = find(left_event_id)
        right_root = find(right_event_id)
        if left_root != right_root:
            parent[right_root] = left_root

    for pair in candidate_pairs:
        union(pair["left_event_id"], pair["right_event_id"])

    groups_by_root: dict[str, list[dict]] = {}
    for item in eligible:
        root = find(item["event_id"])
        groups_by_root.setdefault(root, []).append(item)

    pairs_by_root: dict[str, list[dict]] = {}
    for pair in candidate_pairs:
        root = find(pair["left_event_id"])
        pairs_by_root.setdefault(root, []).append(pair)

    groups: list[dict] = []
    for index, root in enumerate(sorted(groups_by_root), start=1):
        members = sorted(
            groups_by_root[root],
            key=lambda item: (int(item.get("published", 0) or 0), item.get("event_id", "")),
            reverse=True,
        )
        if len(members) < 2:
            continue
        pairs = pairs_by_root.get(root, [])
        max_title_similarity = max((float(pair.get("title_similarity", 0.0) or 0.0) for pair in pairs), default=0.0)
        shared_anchor_hints: list[str] = []
        for pair in pairs:
            for token in pair.get("shared_anchor_tokens", []):
                if token not in shared_anchor_hints:
                    shared_anchor_hints.append(token)
        candidate_reason = pairs[0]["candidate_reason"] if pairs else "needs_stage2_review"
        groups.append(
            {
                "group_id": f"soft-merge-{index:03d}",
                "candidate_reason": candidate_reason,
                "event_count": len(members),
                "candidate_pair_count": len(pairs),
                "max_title_similarity": round(max_title_similarity, 4),
                "shared_anchor_hints": shared_anchor_hints[:5],
                "pairs": pairs,
                "members": [
                    {
                        "event_id": member["event_id"],
                        "event_title": member["event_title"],
                        "representative_article_id": member["representative_article_id"],
                        "cluster_size": member["cluster_size"],
                        "source_count": member["source_count"],
                        "published": member["published"],
                    }
                    for member in members
                ],
            }
        )

    return groups, near_miss_pairs


def _build_shadow_soft_merge_judgements(groups: list[dict], embedding_config: dict | None = None) -> list[dict]:
    judged_groups: list[dict] = []
    for group in groups:
        pair_judgements = []
        would_merge_pair_count = 0
        keep_separate_pair_count = 0
        needs_review_pair_count = 0
        for pair in group.get("pairs", []):
            merge_decision, decision_reason = _judge_shadow_soft_merge_pair(pair)
            if merge_decision == "would_merge":
                would_merge_pair_count += 1
            elif merge_decision == "keep_separate":
                keep_separate_pair_count += 1
            else:
                needs_review_pair_count += 1
            pair_judgements.append(
                {
                    "pair_id": pair.get("pair_id", ""),
                    "left_event_id": pair.get("left_event_id", ""),
                    "right_event_id": pair.get("right_event_id", ""),
                    "merge_decision": merge_decision,
                    "decision_reason": decision_reason,
                    "title_similarity": float(pair.get("title_similarity", 0.0) or 0.0),
                    "shared_anchor_hints": list(pair.get("shared_anchor_tokens", [])),
                    "shared_focus_hints": list(pair.get("shared_focus_hints", [])),
                    "shared_shadow_lexical_tokens": list(pair.get("shared_shadow_lexical_tokens", [])),
                    "shadow_lexical_overlap": float(pair.get("shadow_lexical_overlap", 0.0) or 0.0),
                    "shadow_lexical_mode": str(pair.get("shadow_lexical_mode", "") or ""),
                    "shared_entity_hints": dict(pair.get("shared_entity_hints", {}) or {}),
                    "left_primary_entity": str(pair.get("left_primary_entity", "") or ""),
                    "right_primary_entity": str(pair.get("right_primary_entity", "") or ""),
                    "left_event_title": str(pair.get("left_event_title", "") or ""),
                    "right_event_title": str(pair.get("right_event_title", "") or ""),
                    "left_entity_hints": dict(pair.get("left_entity_hints", {}) or {}),
                    "right_entity_hints": dict(pair.get("right_entity_hints", {}) or {}),
                    "embedding_status": "not_run",
                    "embedding_model": str((embedding_config or {}).get("model", "") or ""),
                    "embedding_score": None,
                    "same_event_recommendation": "not_run",
                    "same_event_reason": "not_needed",
                }
            )

        if not pair_judgements:
            continue

        # Apply auto-verdict to remaining needs_review pairs before embedding
        for judgement in pair_judgements:
            if judgement.get("merge_decision") == "needs_review":
                verdict = auto_verdict_soft_merge_pair(judgement)
                if verdict["verdict"] != "needs_review":
                    judgement["merge_decision"] = verdict["verdict"]
                    judgement["decision_reason"] = verdict["reason"] + "_auto"

        # Recompute counts after auto-verdict
        would_merge_pair_count = sum(1 for p in pair_judgements if p.get("merge_decision") == "would_merge")
        keep_separate_pair_count = sum(1 for p in pair_judgements if p.get("merge_decision") == "keep_separate")
        needs_review_pair_count = sum(1 for p in pair_judgements if p.get("merge_decision") == "needs_review")

        _apply_shadow_embedding_recommendations(pair_judgements, embedding_config or {})
        group_decision = _soft_merge_group_decision(
            would_merge_pair_count=would_merge_pair_count,
            keep_separate_pair_count=keep_separate_pair_count,
            needs_review_pair_count=needs_review_pair_count,
        )
        judged_groups.append(
            {
                "group_id": group.get("group_id", ""),
                "group_decision": group_decision,
                "event_count": int(group.get("event_count", 0) or 0),
                "pair_count": len(pair_judgements),
                "would_merge_pair_count": would_merge_pair_count,
                "keep_separate_pair_count": keep_separate_pair_count,
                "needs_review_pair_count": needs_review_pair_count,
                "pairs": pair_judgements,
            }
        )
    return judged_groups


def _judge_shadow_soft_merge_pair(pair: dict) -> tuple[str, str]:
    title_similarity = float(pair.get("title_similarity", 0.0) or 0.0)
    distinct_shared_anchor_count = int(pair.get("distinct_shared_anchor_count", 0) or 0)
    substantive_shared_anchor_count = int(pair.get("substantive_shared_anchor_count", 0) or 0)
    left_action_hint = str(pair.get("left_action_hint", "generic") or "generic")
    right_action_hint = str(pair.get("right_action_hint", "generic") or "generic")
    left_topic_hint = str(pair.get("left_topic_hint", "other") or "other")
    right_topic_hint = str(pair.get("right_topic_hint", "other") or "other")
    left_format_hint = str(pair.get("left_format_hint", "straight") or "straight")
    right_format_hint = str(pair.get("right_format_hint", "straight") or "straight")
    shared_focus_hint_count = len(pair.get("shared_focus_hints", []))
    shared_shadow_lexical_count = len(pair.get("shared_shadow_lexical_tokens", []))
    shadow_lexical_overlap = float(pair.get("shadow_lexical_overlap", 0.0) or 0.0)
    shadow_lexical_threshold = _shadow_lexical_overlap_threshold(
        str(pair.get("shadow_lexical_mode", "") or "")
    )

    if not _soft_merge_formats_compatible(left_format_hint, right_format_hint, title_similarity):
        return "keep_separate", "format_lane_conflict"
    if not _soft_merge_topics_compatible(left_topic_hint, right_topic_hint):
        return "keep_separate", "topic_lane_conflict"
    if not _soft_merge_actions_compatible(left_action_hint, right_action_hint):
        return "keep_separate", "action_hint_conflict"
    entity_boundary_reason = str(pair.get("entity_boundary_reason", "") or "")
    if entity_boundary_reason == "entity_product_conflict":
        return "needs_review", "entity_product_conflict"
    if entity_boundary_reason == "entity_region_conflict":
        return "needs_review", "entity_region_conflict"

    if title_similarity >= 0.82:
        return "would_merge", "near_duplicate_titles"
    if title_similarity >= 0.62 and substantive_shared_anchor_count >= 2:
        return "would_merge", "strong_title_and_anchor_overlap"
    if (
        shared_focus_hint_count >= 1
        and substantive_shared_anchor_count >= 1
        and title_similarity >= 0.56
    ):
        return "would_merge", "shared_focus_with_semantic_overlap"
    if (
        shared_focus_hint_count >= 1
        and shared_shadow_lexical_count >= 3
        and shadow_lexical_overlap >= shadow_lexical_threshold
        and title_similarity >= 0.3
    ):
        return "would_merge", "shared_shadow_lexical_overlap"
    if distinct_shared_anchor_count >= 2 and substantive_shared_anchor_count >= 2 and title_similarity >= 0.35:
        return "needs_review", "shared_subject_with_diverging_titles"
    if shared_focus_hint_count >= 1 and substantive_shared_anchor_count >= 1 and title_similarity >= 0.35:
        return "needs_review", "shared_focus_with_partial_overlap"
    if substantive_shared_anchor_count >= 1 and title_similarity >= 0.58:
        return "needs_review", "partial_title_overlap"
    return "keep_separate", "weak_overlap_only"


def _soft_merge_group_decision(
    would_merge_pair_count: int,
    keep_separate_pair_count: int,
    needs_review_pair_count: int,
) -> str:
    if would_merge_pair_count > 0 and keep_separate_pair_count == 0 and needs_review_pair_count == 0:
        return "would_merge"
    if keep_separate_pair_count > 0 and would_merge_pair_count == 0 and needs_review_pair_count == 0:
        return "keep_separate"
    return "needs_review"


def _apply_shadow_embedding_recommendations(pair_judgements: list[dict], embedding_config: dict) -> None:
    build_text = _dependency("build_shadow_embedding_text")
    cosine = _dependency("cosine_similarity")
    embed = _dependency("embed_shadow_texts")

    ambiguous_pairs = [pair for pair in pair_judgements if pair.get("merge_decision") == "needs_review"]
    if not ambiguous_pairs:
        return
    model = str(embedding_config.get("model", "") or "")
    for pair in ambiguous_pairs:
        pair["embedding_model"] = model
    if not embedding_config.get("enabled", False):
        for pair in ambiguous_pairs:
            pair["embedding_status"] = "disabled"
            pair["same_event_recommendation"] = "disabled"
            pair["same_event_reason"] = "embedding_disabled"
        return
    api_key = str(embedding_config.get("api_key", "") or "").strip()
    if not api_key:
        for pair in ambiguous_pairs:
            pair["embedding_status"] = "unavailable"
            pair["same_event_recommendation"] = "unavailable"
            pair["same_event_reason"] = "embedding_api_key_missing"
        return

    texts_by_key: dict[str, str] = {}
    for pair in ambiguous_pairs[: max(1, int(embedding_config.get("max_pairs_per_run", 20) or 20))]:
        left_text = build_text(
            str(pair.get("left_event_title", "") or ""),
            pair.get("left_entity_hints", {}) or {},
        )
        right_text = build_text(
            str(pair.get("right_event_title", "") or ""),
            pair.get("right_entity_hints", {}) or {},
        )
        if left_text:
            texts_by_key[f"{pair['pair_id']}::left"] = left_text
        if right_text:
            texts_by_key[f"{pair['pair_id']}::right"] = right_text

    if not texts_by_key:
        for pair in ambiguous_pairs:
            pair["embedding_status"] = "skipped"
            pair["same_event_recommendation"] = "skipped"
            pair["same_event_reason"] = "embedding_text_empty"
        return

    try:
        ordered_keys = list(texts_by_key)
        vectors = embed(
            [texts_by_key[key] for key in ordered_keys],
            api_key=api_key,
            model=model,
            base_url=str(embedding_config.get("base_url", "") or ""),
        )
        vector_by_key = {key: vector for key, vector in zip(ordered_keys, vectors)}
    except RuntimeError as exc:
        for pair in ambiguous_pairs:
            pair["embedding_status"] = "unavailable"
            pair["same_event_recommendation"] = "unavailable"
            pair["same_event_reason"] = str(exc)
        return

    merge_threshold = float(embedding_config.get("merge_threshold", 0.82) or 0.82)
    separate_threshold = float(embedding_config.get("separate_threshold", 0.55) or 0.55)
    max_pairs_per_run = max(1, int(embedding_config.get("max_pairs_per_run", 20) or 20))
    for index, pair in enumerate(ambiguous_pairs):
        if index >= max_pairs_per_run:
            pair["embedding_status"] = "skipped"
            pair["same_event_recommendation"] = "skipped"
            pair["same_event_reason"] = "embedding_pair_budget_exhausted"
            continue
        left_vector = vector_by_key.get(f"{pair['pair_id']}::left")
        right_vector = vector_by_key.get(f"{pair['pair_id']}::right")
        if not left_vector or not right_vector:
            pair["embedding_status"] = "unavailable"
            pair["same_event_recommendation"] = "unavailable"
            pair["same_event_reason"] = "embedding_vector_missing"
            continue
        score = cosine(left_vector, right_vector)
        pair["embedding_status"] = "scored"
        pair["embedding_score"] = round(score, 4)
        if score >= merge_threshold:
            pair["same_event_recommendation"] = "same_event_yes"
            pair["same_event_reason"] = "embedding_score_high"
        elif score <= separate_threshold:
            pair["same_event_recommendation"] = "same_event_no"
            pair["same_event_reason"] = "embedding_score_low"
        else:
            pair["same_event_recommendation"] = "same_event_uncertain"
            pair["same_event_reason"] = "embedding_score_mid"


def _normalize_soft_merge_title(title: str) -> str:
    normalized = (title or "").lower()
    for source, target in SOFT_MERGE_ALIAS_MAP.items():
        normalized = normalized.replace(source, f" {target} ")
    return NON_WORD_RE.sub("", normalized)


def _extract_soft_merge_anchor_tokens(title: str) -> set[str]:
    normalized = (title or "").lower()
    for source, target in SOFT_MERGE_ALIAS_MAP.items():
        normalized = normalized.replace(source, f" {target} ")
    tokens = {
        token
        for token in WORD_RE.findall(normalized)
        if len(token) >= 3 and token not in SOFT_MERGE_GENERIC_WORDS
    }
    tokens.update(
        token
        for token in VERSION_TOKEN_RE.findall(normalized)
        if len(token) >= 3
    )
    for chunk in CJK_RE.findall(normalized):
        if len(chunk) < 2:
            continue
        if len(chunk) <= 4:
            if chunk not in SOFT_MERGE_GENERIC_CJK:
                tokens.add(chunk)
            continue
        tokens.update(
            gram
            for gram in _cjk_ngrams(chunk, 4)
            if gram not in SOFT_MERGE_GENERIC_CJK
        )
    return tokens


def _cjk_ngrams(text: str, n: int) -> set[str]:
    if len(text) < n:
        return {text} if text else set()
    return {text[index:index + n] for index in range(len(text) - n + 1)}


def _soft_merge_title_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _shadow_lexical_overlap(left: list[str], right: list[str]) -> float:
    left_set = {token for token in left if token}
    right_set = {token for token in right if token}
    if not left_set or not right_set:
        return 0.0
    shared = left_set & right_set
    if not shared:
        return 0.0
    return len(shared) / max(1, min(len(left_set), len(right_set)))


def _classify_soft_merge_candidate_pair(
    title_similarity: float,
    distinct_shared_anchor_count: int,
    substantive_shared_anchor_count: int,
    shared_shadow_lexical_count: int,
    shadow_lexical_overlap: float,
    left: dict,
    right: dict,
) -> tuple[bool, str]:
    shadow_lexical_threshold = _shadow_lexical_overlap_threshold(
        str(left.get("shadow_lexical_mode", "") or right.get("shadow_lexical_mode", "") or "")
    )
    if not _soft_merge_formats_compatible(
        left.get("format_hint", "straight"),
        right.get("format_hint", "straight"),
        title_similarity,
    ):
        return False, "format_lane_conflict"
    if not _soft_merge_topics_compatible(left.get("topic_hint", "other"), right.get("topic_hint", "other")):
        return False, "topic_lane_conflict"
    if not _soft_merge_actions_compatible(left.get("action_hint", "generic"), right.get("action_hint", "generic")):
        return False, "action_hint_conflict"
    shared_focus_hint_count = len(set(left.get("focus_hints", [])) & set(right.get("focus_hints", [])))
    if title_similarity >= 0.82:
        return True, ""
    if shared_focus_hint_count >= 1 and substantive_shared_anchor_count >= 1 and title_similarity >= 0.56:
        return True, ""
    if (
        shared_focus_hint_count >= 1
        and shared_shadow_lexical_count >= 3
        and shadow_lexical_overlap >= shadow_lexical_threshold
        and title_similarity >= 0.3
    ):
        return True, ""
    if distinct_shared_anchor_count >= 2 and substantive_shared_anchor_count >= 1:
        return True, ""
    if distinct_shared_anchor_count >= 1 and substantive_shared_anchor_count >= 1 and title_similarity >= 0.58:
        return True, ""
    if shared_focus_hint_count >= 1 or substantive_shared_anchor_count >= 1 or title_similarity >= 0.4:
        return False, "weak_overlap_only"
    return False, ""


def _classify_entity_boundary_pair(left: dict, right: dict) -> tuple[bool, str, str]:
    left_entities = left.get("entity_hints", {}) or {}
    right_entities = right.get("entity_hints", {}) or {}
    left_orgs = set(left_entities.get("orgs", []))
    right_orgs = set(right_entities.get("orgs", []))
    left_products = set(left_entities.get("products", []))
    right_products = set(right_entities.get("products", []))
    left_regions = set(left_entities.get("countries_regions", []))
    right_regions = set(right_entities.get("countries_regions", []))
    shared_primary_entity = (
        left.get("primary_entity")
        and right.get("primary_entity")
        and left.get("primary_entity") == right.get("primary_entity")
    )
    shared_orgs = left_orgs & right_orgs
    if left_orgs and right_orgs and not shared_orgs and not shared_primary_entity:
        return False, "entity_org_conflict", ""
    if shared_orgs and left_products and right_products and not (left_products & right_products):
        return True, "", "entity_product_conflict"
    if (
        left_regions
        and right_regions
        and not (left_regions & right_regions)
        and _soft_merge_topics_compatible(left.get("topic_hint", "other"), right.get("topic_hint", "other"))
        and _soft_merge_actions_compatible(left.get("action_hint", "generic"), right.get("action_hint", "generic"))
    ):
        return True, "", "entity_region_conflict"
    return True, "", ""


def _shared_entity_hints(left: dict, right: dict) -> dict[str, list[str]]:
    left_entities = left.get("entity_hints", {}) or {}
    right_entities = right.get("entity_hints", {}) or {}
    return {
        "orgs": sorted(set(left_entities.get("orgs", [])) & set(right_entities.get("orgs", []))),
        "persons": sorted(set(left_entities.get("persons", [])) & set(right_entities.get("persons", []))),
        "products": sorted(set(left_entities.get("products", [])) & set(right_entities.get("products", []))),
        "countries_regions": sorted(
            set(left_entities.get("countries_regions", [])) & set(right_entities.get("countries_regions", []))
        ),
    }


def _should_record_soft_merge_near_miss(
    block_reason: str,
    title_similarity: float,
    distinct_shared_anchor_count: int,
    substantive_shared_anchor_count: int,
    shared_focus_hint_count: int,
) -> bool:
    if block_reason == "weak_overlap_only":
        if shared_focus_hint_count >= 2 and title_similarity >= 0.3:
            return True
        if substantive_shared_anchor_count >= 2 and title_similarity >= 0.22:
            return True
        if title_similarity >= 0.58:
            return True
        return False
    if block_reason in {"topic_lane_conflict", "action_hint_conflict", "format_lane_conflict", "entity_org_conflict"}:
        if block_reason == "entity_org_conflict" and title_similarity >= 0.24 and distinct_shared_anchor_count >= 1:
            return True
        if shared_focus_hint_count >= 2 and title_similarity >= 0.3:
            return True
        if substantive_shared_anchor_count >= 2:
            return True
        if title_similarity >= 0.45:
            return True
        return False
    if shared_focus_hint_count >= 1:
        return True
    if substantive_shared_anchor_count >= 1 and title_similarity >= 0.3:
        return True
    if distinct_shared_anchor_count >= 2 and title_similarity >= 0.24:
        return True
    if title_similarity >= 0.58:
        return True
    return False


def _soft_merge_candidate_reason(
    title_similarity: float,
    distinct_shared_anchor_count: int,
    shared_shadow_lexical_count: int,
    shadow_lexical_overlap: float,
    left: dict,
    right: dict,
) -> str:
    shared_focus_hint_count = len(set(left.get("focus_hints", [])) & set(right.get("focus_hints", [])))
    shadow_lexical_threshold = _shadow_lexical_overlap_threshold(
        str(left.get("shadow_lexical_mode", "") or right.get("shadow_lexical_mode", "") or "")
    )
    if title_similarity >= 0.82:
        return "near_duplicate_titles"
    if distinct_shared_anchor_count >= 2:
        return "shared_anchor_tokens"
    if shared_shadow_lexical_count >= 3 and shadow_lexical_overlap >= shadow_lexical_threshold:
        return "shared_shadow_lexical_tokens"
    if shared_focus_hint_count >= 1:
        return "shared_focus_hints"
    return "shared_anchor_with_title_overlap"


def _shadow_lexical_overlap_threshold(shadow_lexical_mode: str) -> float:
    if shadow_lexical_mode == "cjk_bigram_fallback":
        return 0.4
    return 0.45


def _soft_merge_actions_compatible(left: str, right: str) -> bool:
    if left == "generic" or right == "generic":
        return True
    if left == right:
        return True
    compatible_groups = (
        {"launch", "pricing"},
        {"response", "partnership"},
        {"investment", "incorporation"},
    )
    return any(left in group and right in group for group in compatible_groups)


def _soft_merge_topics_compatible(left: str, right: str) -> bool:
    if left == "other" or right == "other":
        return True
    if left == right:
        return True
    neighboring_groups = (
        {"ai_tech", "consumer_device"},
        {"finance_results", "markets_capital"},
        {"policy_regulation", "geopolitics"},
    )
    return any(left in group and right in group for group in neighboring_groups)


def _soft_merge_formats_compatible(left: str, right: str, title_similarity: float) -> bool:
    if left == right:
        return True
    if "roundup" in {left, right}:
        return title_similarity >= 0.9
    return True


def _distinct_soft_merge_anchor_count(shared_anchor_tokens: list[str]) -> int:
    signals: list[str] = []
    for token in shared_anchor_tokens:
        if any(_soft_merge_anchor_tokens_should_collapse(token, existing) for existing in signals):
            continue
        signals.append(token)
    return len(signals)


def _substantive_soft_merge_anchor_count(shared_anchor_tokens: list[str]) -> int:
    substantive = [
        token
        for token in shared_anchor_tokens
        if token not in SOFT_MERGE_CONTEXT_ANCHORS and not _is_version_anchor(token)
    ]
    return _distinct_soft_merge_anchor_count(substantive)


def _soft_merge_anchor_tokens_should_collapse(left: str, right: str) -> bool:
    if left == right:
        return True
    if not (_is_soft_merge_cjk_token(left) and _is_soft_merge_cjk_token(right)):
        return False
    return _soft_merge_longest_common_substring_length(left, right) >= 3


def _is_soft_merge_cjk_token(token: str) -> bool:
    return bool(token) and bool(CJK_RE.fullmatch(token))


def _is_version_anchor(token: str) -> bool:
    return bool(token) and bool(VERSION_TOKEN_RE.fullmatch(token))


def _soft_merge_longest_common_substring_length(left: str, right: str) -> int:
    best = 0
    for left_index in range(len(left)):
        for right_index in range(len(right)):
            current = 0
            while (
                left_index + current < len(left)
                and right_index + current < len(right)
                and left[left_index + current] == right[right_index + current]
            ):
                current += 1
            if current > best:
                best = current
    return best


def _are_semantically_similar(article_a: dict, article_b: dict) -> bool:
    title_a = article_a.get("title", "")
    title_b = article_b.get("title", "")
    if not title_a or not title_b:
        return False

    title_ratio = SequenceMatcher(None, title_a, title_b).ratio()
    if title_ratio >= 0.82:
        return True

    tokens_a = _tokenize_text(f"{title_a} {article_a.get('content', '')[:200]}")
    tokens_b = _tokenize_text(f"{title_b} {article_b.get('content', '')[:200]}")
    if not tokens_a or not tokens_b:
        return False

    overlap = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    return overlap >= 0.30


def _pick_richer_text(text_a: str, text_b: str) -> str:
    return text_a if len(text_a) >= len(text_b) else text_b


def _tokenize_text(text: str) -> set[str]:
    normalized = text.lower()
    tokens = set(WORD_RE.findall(normalized))

    cjk_chars = [char for char in normalized if "\u4e00" <= char <= "\u9fff"]
    tokens.update(cjk_chars)
    tokens.update(
        "".join(cjk_chars[index:index + 2])
        for index in range(len(cjk_chars) - 1)
    )
    return {token for token in tokens if token.strip()}