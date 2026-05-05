# -*- coding: utf-8 -*-
"""Automatic verdict rules for soft-merge needs_review pairs."""

from __future__ import annotations


def auto_verdict_soft_merge_pair(pair: dict) -> dict:
    """Apply simple auto-verdict rules to a soft-merge pair.

    Returns:
        {"verdict": "would_merge" | "keep_separate" | "needs_review", "reason": str}
    """
    embedding_score = float(pair.get("embedding_score", 0.0) or 0.0)
    shared_anchor = int(pair.get("distinct_shared_anchor_count", 0) or 0)
    title_sim = float(pair.get("title_similarity", 0.0) or 0.0)
    left_action = str(pair.get("left_action_hint", "") or "")
    right_action = str(pair.get("right_action_hint", "") or "")
    left_topic = str(pair.get("left_topic_hint", "") or "")
    right_topic = str(pair.get("right_topic_hint", "") or "")

    # Rule 1: High confidence merge
    if embedding_score >= 0.85 and shared_anchor >= 2 and title_sim >= 0.70:
        if left_action == right_action and left_topic == right_topic:
            return {"verdict": "would_merge", "reason": "high_similarity_confirmed"}

    # Rule 2: Clear separation
    if embedding_score < 0.55 and shared_anchor == 0 and title_sim < 0.50:
        return {"verdict": "keep_separate", "reason": "low_similarity_no_anchor"}

    # Rule 3: Topic/action incompatibility
    if left_topic != right_topic and left_topic != "other" and right_topic != "other":
        return {"verdict": "keep_separate", "reason": "topic_incompatible"}

    # Default: stay needs_review
    return {"verdict": "needs_review", "reason": "insufficient_auto_evidence"}
