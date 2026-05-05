"""Serial digest helpers for shadow daily batching."""

from __future__ import annotations

import re
from typing import Callable


def _build_serial_batch_digest(
    cluster: dict,
    representative: dict,
    has_alerted_member: bool,
    source_count: int,
    serial_handoff_history: list[dict],
    *,
    classify_serial_handoff_overlap: Callable[[str, list[dict]], tuple[str, list[str]]],
    event_excerpt: Callable[[dict], str],
) -> dict:
    cluster_size = int(cluster.get("cluster_size", 0) or 0)
    duplicate_count = int(cluster.get("duplicate_count", 0) or 0)
    incremental_count = int(cluster.get("incremental_count", 0) or 0)
    priority_hint = "fresh_single_event"
    decision_hint = "优先基于当前摘要直接取舍，通常无需展开明细。"
    if has_alerted_member:
        priority_hint = "alerted_backlog"
        decision_hint = "该事件白天已预警，夜间应优先结算，避免漏账。"
    elif incremental_count > 0:
        priority_hint = "incremental_followup"
        decision_hint = "该事件已有增量报道，先判断是否值得作为后续进展补充。"
    elif cluster_size >= 2 or duplicate_count > 0 or source_count >= 2:
        priority_hint = "multi_source_consensus"
        decision_hint = "该事件已被多源聚合，通常可直接按事件取舍，无需重看成员。"

    handoff_status, handoff_titles = classify_serial_handoff_overlap(
        event_title=str(cluster.get("title", "") or representative.get("title", "")).strip(),
        serial_handoff_history=serial_handoff_history,
    )
    if handoff_status == "possible_follow_up":
        decision_hint = "疑似与前序批次事件连续相关；默认避免重复，只有存在新增进展时再补充。"
    elif handoff_status == "avoid_repeat":
        decision_hint = "疑似与前序批次高度重叠；默认不要重复输出，除非能明确说明新增变化。"

    coverage_hint = f"{cluster_size}篇/{source_count}源"
    if duplicate_count or incremental_count:
        coverage_hint += f"，dup={duplicate_count}，inc={incremental_count}"

    digest = {
        "event_priority_hint": priority_hint,
        "event_decision_hint": decision_hint,
        "event_coverage_hint": coverage_hint,
        "event_handoff_status": handoff_status,
        "event_representative_excerpt": event_excerpt(representative),
    }
    if handoff_titles:
        digest["event_handoff_titles"] = handoff_titles
    return digest


def _classify_serial_handoff_overlap(
    event_title: str,
    serial_handoff_history: list[dict],
    *,
    normalize_soft_merge_title: Callable[[str], str],
    extract_soft_merge_anchor_tokens: Callable[[str], set[str]],
    distinct_soft_merge_anchor_count: Callable[[list[str]], int],
    substantive_soft_merge_anchor_count: Callable[[list[str]], int],
    soft_merge_title_similarity: Callable[[str, str], float],
) -> tuple[str, list[str]]:
    normalized_title = normalize_soft_merge_title(event_title)
    current_tokens = extract_soft_merge_anchor_tokens(event_title)
    avoid_repeat_titles: list[str] = []
    follow_up_titles: list[str] = []
    for handoff in serial_handoff_history:
        for item in handoff.get("items", []):
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            shared_anchor_tokens = sorted(current_tokens & extract_soft_merge_anchor_tokens(title))
            distinct_shared_anchor_count = distinct_soft_merge_anchor_count(shared_anchor_tokens)
            substantive_shared_anchor_count = substantive_soft_merge_anchor_count(shared_anchor_tokens)
            title_similarity = soft_merge_title_similarity(
                normalized_title,
                normalize_soft_merge_title(title),
            )
            if title_similarity >= 0.82:
                if title not in avoid_repeat_titles:
                    avoid_repeat_titles.append(title)
                continue
            if distinct_shared_anchor_count >= 2 and substantive_shared_anchor_count >= 1:
                if title not in follow_up_titles:
                    follow_up_titles.append(title)
                continue
            if substantive_shared_anchor_count >= 1 and title_similarity >= 0.58:
                if title not in follow_up_titles:
                    follow_up_titles.append(title)
    if avoid_repeat_titles:
        return "avoid_repeat", avoid_repeat_titles[:2]
    if follow_up_titles:
        return "possible_follow_up", follow_up_titles[:2]
    return "new_event", []


def _event_excerpt(article: dict) -> str:
    content = re.sub(r"\s+", " ", str(article.get("content", "") or "")).strip()
    if content:
        return content[:80]
    title = str(article.get("title", "") or "").strip()
    return title[:80]