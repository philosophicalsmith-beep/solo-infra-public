"""Parent commit plan helpers for shadow daily briefing runs."""


def build_shadow_parent_commit_plan(
    precomputed_daily_plan: dict,
    batch_outputs: list[dict],
    archival_config: dict | None,
    child_batches: list[dict] | None = None,
    requested_batch_count: int | None = None,
    publish_config: dict | None = None,
    handlers: dict[str, object] | None = None,
) -> dict:
    """Aggregate child batch previews into one shadow parent commit plan."""
    helper_handlers = handlers or {}
    ordered_clusters = list(precomputed_daily_plan.get("ordered_clusters", []))
    planned_batch_count = len(precomputed_daily_plan.get("batches", []) or [])
    articles_by_id = {
        str(article_id): dict(article)
        for article_id, article in (precomputed_daily_plan.get("articles_by_id", {}) or {}).items()
    }
    batch_size = max(
        1,
        max(
            (int(batch.get("event_count", 0) or 0) for batch in precomputed_daily_plan.get("batches", [])),
            default=0,
        ),
    )

    flattened_candidates = []
    selected_batch_indices: list[int] = []
    for batch in batch_outputs:
        batch_index = int(batch.get("batch_index", 0) or 0)
        if batch_index <= 0:
            continue
        selected_batch_indices.append(batch_index)
        for article in batch.get("scored_articles", []) or []:
            if not isinstance(article, dict):
                continue
            candidate = dict(article)
            candidate["_source_batch_index"] = batch_index
            flattened_candidates.append(candidate)

    selected_batch_count = len(sorted(set(selected_batch_indices)))
    unprocessed_batch_count = max(0, planned_batch_count - selected_batch_count)
    deduped_articles = _dedupe_parent_commit_articles(flattened_candidates)
    executed_clusters = _clusters_for_selected_batches(
        ordered_clusters=ordered_clusters,
        batch_size=batch_size,
        batch_indices=selected_batch_indices,
    )
    executed_representatives = helper_handlers["representative_articles_from_clusters"](
        executed_clusters,
        articles_by_id=articles_by_id,
    )
    settlement_plans = helper_handlers["build_shadow_event_settlement_plans"](
        scored_articles=deduped_articles,
        clusters=executed_clusters,
    )
    archive_result = helper_handlers["decide_archives"](
        scored_articles=deduped_articles,
        articles_by_id=articles_by_id,
        candidate_article_ids=[str(article.get("id", "")).strip() for article in executed_representatives],
        archival_config=archival_config,
    )
    settlement_by_event = {
        str(plan.get("event_id", "")).strip(): dict(plan)
        for plan in settlement_plans
        if str(plan.get("event_id", "")).strip()
    }
    archive_by_article = {
        str(item.get("article_id", "")).strip(): dict(item)
        for item in archive_result.get("decisions", [])
        if str(item.get("article_id", "")).strip()
    }

    items: list[dict] = []
    for rank, article in enumerate(deduped_articles, start=1):
        event_id = str(article.get("event_id", "") or "").strip()
        article_id = str(article.get("id", "") or "").strip()
        settlement_plan = settlement_by_event.get(event_id, {})
        archive_decision = archive_by_article.get(article_id, {})
        planned_readback_article_ids = [
            str(member.get("article_id", "") or "").strip()
            for member in settlement_plan.get("members", []) or []
            if member.get("would_readback") and str(member.get("article_id", "") or "").strip()
        ]
        items.append(
            {
                "event_id": event_id,
                "selected_rank": rank,
                "source_batch_index": int(article.get("_source_batch_index", 0) or 0),
                "representative_article_id": article_id,
                "event_title": str(article.get("event_title") or article.get("title") or "").strip(),
                "score": _score_article(article),
                "ai_category": str(article.get("ai_category", "") or "").strip(),
                "folded_count": int(article.get("folded_count", 0) or 0),
                "selection_reason": "best_score_for_event",
                "settlement_decision": str(settlement_plan.get("settlement_decision", "") or ""),
                "readback_mode": str(settlement_plan.get("readback_mode", "") or ""),
                "planned_readback_article_count": int(settlement_plan.get("planned_readback_article_count", 0) or 0),
                "planned_readback_article_ids": planned_readback_article_ids,
                "held_incremental_count": int(settlement_plan.get("held_incremental_count", 0) or 0),
                "archive_decision": str(archive_decision.get("decision", "") or ""),
                "archive_reason": str(archive_decision.get("archive_reason", "") or ""),
                "summary": str(article.get("summary", "") or "").strip(),
            }
        )

    batch_watch_count = sum(1 for batch in child_batches or [] if str(batch.get("health_state", "") or "") == "watch")
    batch_attention_count = sum(
        1 for batch in child_batches or [] if str(batch.get("health_state", "") or "") == "attention_required"
    )
    batch_error_count = sum(1 for batch in child_batches or [] if str(batch.get("error", "") or "").strip())
    raw_publish_limit = (publish_config or {}).get("max_publish_events")
    if raw_publish_limit in (None, ""):
        raw_publish_limit = (publish_config or {}).get("publish_limit", 10)
    publish_limit = _coerce_nonnegative_int(raw_publish_limit, default=10)
    min_publish_batches = max(1, int((publish_config or {}).get("min_publish_batches", 1) or 1))
    min_publish_coverage_ratio = float((publish_config or {}).get("min_publish_coverage_ratio", 0.0) or 0.0)
    normalized_requested_batch_count = max(0, int(requested_batch_count or 0))
    publish_gate_batch_target_count = planned_batch_count
    if normalized_requested_batch_count > 0:
        publish_gate_batch_target_count = min(planned_batch_count, normalized_requested_batch_count)
    max_readback_articles = max(1, int((publish_config or {}).get("max_readback_articles", 20) or 20))
    max_archive_exports = _coerce_nonnegative_int(
        (publish_config or {}).get("max_archive_exports", publish_limit),
        default=publish_limit,
    )
    published_articles = deduped_articles[:publish_limit] if publish_limit > 0 else list(deduped_articles)
    published_event_ids = {
        str(article.get("event_id", "") or "").strip()
        for article in published_articles
        if str(article.get("event_id", "") or "").strip()
    }
    published_article_ids = {
        str(article.get("id", "") or "").strip()
        for article in published_articles
        if str(article.get("id", "") or "").strip()
    }
    published_rank_by_key = {
        (str(article.get("event_id", "") or "").strip() or str(article.get("id", "") or "").strip()): index
        for index, article in enumerate(published_articles, start=1)
    }
    for item in items:
        item_event_id = str(item.get("event_id", "") or "").strip()
        item_article_id = str(item.get("representative_article_id", "") or "").strip()
        publish_key = item_event_id or item_article_id
        publish_selected = item_event_id in published_event_ids or item_article_id in published_article_ids
        item["publish_selected"] = publish_selected
        item["publish_rank"] = int(published_rank_by_key.get(publish_key, 0) or 0)
        item["publish_excluded_reason"] = "" if publish_selected or publish_limit <= 0 else "outside_parent_publish_limit"

    would_publish_count = len(published_articles)
    publish_deferred_count = max(0, len(deduped_articles) - would_publish_count)
    _preview_result = helper_handlers["render_briefing"](published_articles, urgent_only=False) if published_articles else []
    publish_preview_text = "\n\n".join(_preview_result) if isinstance(_preview_result, list) else (_preview_result or "")
    would_readback_article_count = sum(int(item.get("planned_readback_article_count", 0) or 0) for item in items)
    published_readback_article_count = sum(
        int(item.get("planned_readback_article_count", 0) or 0)
        for item in items
        if item.get("publish_selected") and item.get("settlement_decision") == "would_settle"
    )
    published_incremental_hold_count = sum(
        int(item.get("held_incremental_count", 0) or 0)
        for item in items
        if item.get("publish_selected") and item.get("settlement_decision") == "would_settle"
    )
    deferred_readback_article_count = sum(
        int(item.get("planned_readback_article_count", 0) or 0)
        for item in items
        if not item.get("publish_selected") and item.get("settlement_decision") == "would_settle"
    )
    published_settle_event_count = sum(
        1 for item in items if item.get("publish_selected") and item.get("settlement_decision") == "would_settle"
    )
    deferred_settle_event_count = sum(
        1 for item in items if not item.get("publish_selected") and item.get("settlement_decision") == "would_settle"
    )
    published_archive_count = sum(
        1
        for item in items
        if item.get("publish_selected") and item.get("archive_decision") in {"archived", "promote_candidate"}
    )
    deferred_archive_count = sum(
        1
        for item in items
        if not item.get("publish_selected") and item.get("archive_decision") in {"archived", "promote_candidate"}
    )
    publish_coverage_ratio = round(selected_batch_count / planned_batch_count, 4) if planned_batch_count else 0.0
    publish_gate_coverage_ratio = (
        round(selected_batch_count / publish_gate_batch_target_count, 4) if publish_gate_batch_target_count else 0.0
    )
    publish_blockers: list[str] = []
    publish_warnings: list[str] = []
    readback_blockers: list[str] = []
    readback_warnings: list[str] = []
    settlement_blockers: list[str] = []
    settlement_warnings: list[str] = []
    archive_blockers: list[str] = []
    archive_warnings: list[str] = []
    if selected_batch_count < min_publish_batches:
        publish_blockers.append("publish_batches_below_minimum")
    if publish_gate_coverage_ratio < min_publish_coverage_ratio:
        publish_blockers.append("publish_coverage_ratio_below_minimum")
    if batch_error_count > 0:
        publish_blockers.append("child_batch_error")
    if batch_attention_count > 0:
        publish_blockers.append("child_batch_attention_required")
    if not published_articles:
        publish_blockers.append("empty_parent_output")
    if batch_watch_count > 0:
        publish_warnings.append("child_batch_watch_present")
    if publish_deferred_count > 0:
        publish_warnings.append("publish_selection_clipped")
    if batch_error_count > 0:
        readback_blockers.append("child_batch_error")
    if batch_attention_count > 0:
        readback_blockers.append("child_batch_attention_required")
    if not published_articles:
        readback_blockers.append("empty_published_selection")
    if published_readback_article_count > max_readback_articles:
        readback_blockers.append("published_readback_fanout_large")
    if batch_watch_count > 0:
        readback_warnings.append("child_batch_watch_present")
    if published_incremental_hold_count > 0:
        readback_warnings.append("published_incremental_held")
    if publish_deferred_count > 0:
        readback_warnings.append("deferred_events_not_readback")
    if batch_error_count > 0:
        settlement_blockers.append("child_batch_error")
    if batch_attention_count > 0:
        settlement_blockers.append("child_batch_attention_required")
    if not published_articles:
        settlement_blockers.append("empty_published_selection")
    if published_settle_event_count <= 0:
        settlement_blockers.append("empty_published_settlement")
    if published_readback_article_count > max_readback_articles:
        settlement_blockers.append("published_readback_fanout_large")
    if batch_watch_count > 0:
        settlement_warnings.append("child_batch_watch_present")
    if published_incremental_hold_count > 0:
        settlement_warnings.append("published_incremental_held")
    if deferred_settle_event_count > 0:
        settlement_warnings.append("deferred_events_not_settled")
    if batch_error_count > 0:
        archive_blockers.append("child_batch_error")
    if batch_attention_count > 0:
        archive_blockers.append("child_batch_attention_required")
    if not published_articles:
        archive_blockers.append("empty_published_selection")
    if published_archive_count <= 0:
        archive_blockers.append("empty_published_archive_set")
    if max_archive_exports > 0 and published_archive_count > max_archive_exports:
        archive_blockers.append("published_archive_fanout_large")
    if batch_watch_count > 0:
        archive_warnings.append("child_batch_watch_present")
    if published_incremental_hold_count > 0:
        archive_warnings.append("published_incremental_held")
    if deferred_archive_count > 0:
        archive_warnings.append("deferred_events_not_archived")

    health_signals: list[str] = []
    if unprocessed_batch_count > 0:
        health_signals.append("incomplete_batch_coverage")
    if batch_error_count > 0:
        health_signals.append("child_batch_error")
    if batch_attention_count > 0:
        health_signals.append("child_batch_attention_required")
    if batch_watch_count > 0:
        health_signals.append("child_batch_watch_present")
    if not deduped_articles:
        health_signals.append("empty_parent_output")
    if publish_deferred_count > 0:
        health_signals.append("publish_selection_clipped")
    if would_publish_count >= 15:
        health_signals.append("publish_fanout_large")
    if would_readback_article_count >= 25:
        health_signals.append("readback_fanout_large")

    hard_failure_stage = ""
    if batch_error_count > 0:
        hard_failure_stage = "prepare_batches"
    elif batch_attention_count > 0:
        hard_failure_stage = "batch_health_gate"
    elif unprocessed_batch_count > 0:
        hard_failure_stage = "batch_coverage_gate"
    elif not deduped_articles:
        hard_failure_stage = "aggregate_parent_output"

    health_state = "attention_required" if hard_failure_stage else ("watch" if health_signals else "stable")
    publish_health_state = "attention_required" if publish_blockers else ("watch" if publish_warnings else "stable")
    readback_health_state = "attention_required" if readback_blockers else ("watch" if readback_warnings else "stable")
    settlement_health_state = "attention_required" if settlement_blockers else ("watch" if settlement_warnings else "stable")
    archive_health_state = "attention_required" if archive_blockers else ("watch" if archive_warnings else "stable")
    published_archive_records = _select_published_archive_records(
        archive_exports=archive_result.get("exports", []),
        published_article_ids=published_article_ids,
    )

    return {
        "summary": {
            "publish_preview_text": publish_preview_text,
            "publish_ready": not publish_blockers,
            "publish_health_state": publish_health_state,
            "publish_blockers": publish_blockers,
            "publish_warnings": publish_warnings,
            "readback_ready": not readback_blockers,
            "readback_health_state": readback_health_state,
            "readback_blockers": readback_blockers,
            "readback_warnings": readback_warnings,
            "settlement_ready": not settlement_blockers,
            "settlement_health_state": settlement_health_state,
            "settlement_blockers": settlement_blockers,
            "settlement_warnings": settlement_warnings,
            "publish_limit": publish_limit,
            "min_publish_batches": min_publish_batches,
            "min_publish_coverage_ratio": min_publish_coverage_ratio,
            "requested_batch_count": normalized_requested_batch_count,
            "publish_gate_batch_target_count": publish_gate_batch_target_count,
            "max_readback_articles": max_readback_articles,
            "max_archive_exports": max_archive_exports,
            "publish_coverage_ratio": publish_coverage_ratio,
            "publish_gate_coverage_ratio": publish_gate_coverage_ratio,
            "planned_batch_count": planned_batch_count,
            "selected_batch_count": selected_batch_count,
            "unprocessed_batch_count": unprocessed_batch_count,
            "processed_event_count": len(executed_clusters),
            "final_candidate_count": len(flattened_candidates),
            "final_event_count": len(deduped_articles),
            "would_publish_count": would_publish_count,
            "publish_deferred_count": publish_deferred_count,
            "would_settle_event_count": sum(1 for item in items if item.get("settlement_decision") == "would_settle"),
            "published_settle_event_count": published_settle_event_count,
            "deferred_settle_event_count": deferred_settle_event_count,
            "would_readback_article_count": would_readback_article_count,
            "published_readback_article_count": published_readback_article_count,
            "published_incremental_hold_count": published_incremental_hold_count,
            "deferred_readback_article_count": deferred_readback_article_count,
            "would_archive_count": sum(1 for item in items if item.get("archive_decision") in {"archived", "promote_candidate"}),
            "archive_ready": not archive_blockers,
            "archive_health_state": archive_health_state,
            "archive_blockers": archive_blockers,
            "archive_warnings": archive_warnings,
            "published_archive_count": published_archive_count,
            "deferred_archive_count": deferred_archive_count,
            "batch_watch_count": batch_watch_count,
            "batch_attention_count": batch_attention_count,
            "batch_error_count": batch_error_count,
            "commit_ready": not hard_failure_stage,
            "health_state": health_state,
            "health_signals": health_signals,
            "failure_stage": hard_failure_stage,
            "publish_applied": False,
            "publish_delivery_mode": "",
            "publish_applied_at": "",
            "publish_error": "",
            "readback_applied": False,
            "readback_delivery_mode": "",
            "readback_applied_at": "",
            "readback_error": "",
            "settlement_applied": False,
            "settlement_delivery_mode": "",
            "settlement_applied_at": "",
            "settlement_error": "",
            "archive_applied": False,
            "archive_delivery_mode": "",
            "archive_applied_at": "",
            "archive_error": "",
            "commit_status": "planned",
        },
        "items": items,
        "published_articles": published_articles,
        "published_archive_records": published_archive_records,
    }


def _score_article(article: dict) -> int:
    try:
        return int(article.get("score", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _coerce_nonnegative_int(value: object, *, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _dedupe_parent_commit_articles(scored_articles: list[dict]) -> list[dict]:
    selected_by_event: dict[str, dict] = {}
    for article in scored_articles:
        event_id = str(article.get("event_id", "") or "").strip()
        article_id = str(article.get("id", "") or "").strip()
        key = event_id or article_id
        if not key:
            continue
        existing = selected_by_event.get(key)
        if existing is None:
            selected_by_event[key] = dict(article)
            continue
        candidate_score = _score_article(article)
        existing_score = _score_article(existing)
        candidate_batch_index = int(article.get("_source_batch_index", 0) or 0)
        existing_batch_index = int(existing.get("_source_batch_index", 0) or 0)
        if candidate_score > existing_score or (
            candidate_score == existing_score and candidate_batch_index < existing_batch_index
        ):
            merged = dict(article)
        else:
            merged = dict(existing)
        merged["folded_count"] = max(
            int(existing.get("folded_count", 0) or 0),
            int(article.get("folded_count", 0) or 0),
        )
        selected_by_event[key] = merged

    return sorted(
        selected_by_event.values(),
        key=lambda item: (
            -int(bool(item.get("is_urgent"))),
            -_score_article(item),
            int(item.get("_source_batch_index", 0) or 0),
            -int(item.get("published", 0) or 0),
            str(item.get("event_id", "") or item.get("id", "") or "").strip(),
            str(item.get("id", "") or "").strip(),
        ),
    )


def _select_published_archive_records(
    archive_exports: list[dict],
    published_article_ids: set[str],
) -> list[dict]:
    selected: list[dict] = []
    for record in archive_exports:
        article_id = str(record.get("article_id", "") or "").strip()
        if not article_id or article_id not in published_article_ids:
            continue
        selected.append(dict(record))
    return selected


def _clusters_for_selected_batches(
    ordered_clusters: list[dict],
    batch_size: int,
    batch_indices: list[int],
) -> list[dict]:
    selected: list[dict] = []
    for batch_index in sorted(set(batch_indices)):
        if batch_index <= 0:
            continue
        batch_start = (batch_index - 1) * batch_size
        selected.extend(ordered_clusters[batch_start:batch_start + batch_size])
    return selected
