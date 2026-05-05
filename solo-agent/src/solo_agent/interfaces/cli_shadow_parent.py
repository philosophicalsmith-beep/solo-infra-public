"""Shadow parent summary and side-effect helpers for CLI daily runs."""

from pathlib import Path


def render_shadow_serial_summary(
    parent_run_id: str,
    summary: dict,
    batches: list[dict],
    commit_summary: dict | None = None,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
    parent_settlement_result: dict | None = None,
    parent_archive_result: dict | None = None,
) -> str:
    lines = [
        f"已完成 daily shadow 串行预演：{parent_run_id}",
        "",
        "执行摘要：",
        f"- 请求批次数：{int(summary.get('requested_batch_count', 0) or 0)}",
        f"- 实际执行批次数：{int(summary.get('executed_batch_count', 0) or 0)}",
        f"- 成功完成批次数：{int(summary.get('completed_batch_count', 0) or 0)}",
        f"- 全天窗口事件数：{int(summary.get('window_event_count', 0) or 0)}",
        f"- 计划批次数：{int(summary.get('planned_batch_count', 0) or 0)}",
        f"- 累计 token：{int(summary.get('cumulative_token_input', 0) or 0)} + {int(summary.get('cumulative_token_output', 0) or 0)}",
        f"- 停止原因：{summary.get('stopped_reason', '') or 'unknown'}",
        "",
        "批次结果：",
    ]
    for batch in batches:
        lines.append(
            "- "
            f"batch {int(batch.get('batch_index', 0) or 0)}: "
            f"run_id={batch.get('child_run_id', '')}, "
            f"event_count={int(batch.get('event_count', 0) or 0)}, "
            f"preview_item_count={int(batch.get('preview_item_count', 0) or 0)}, "
            f"handoff_item_count={int(batch.get('handoff_item_count', 0) or 0)}, "
            f"health={batch.get('health_state', 'unknown')}, "
            f"error={batch.get('error', '') or 'none'}"
        )
    if commit_summary:
        lines.extend(
            [
                "",
                "父级 commit 影子评估：",
                f"- publish_limit：{int(commit_summary.get('publish_limit', 0) or 0)}",
                f"- publish_ready：{'yes' if commit_summary.get('publish_ready') else 'no'}",
                f"- publish_health_state：{commit_summary.get('publish_health_state', '') or 'unknown'}",
                f"- planned_batch_count：{int(commit_summary.get('planned_batch_count', 0) or 0)}",
                f"- selected_batch_count：{int(commit_summary.get('selected_batch_count', 0) or 0)}",
                f"- final_event_count：{int(commit_summary.get('final_event_count', 0) or 0)}",
                f"- would_publish_count：{int(commit_summary.get('would_publish_count', 0) or 0)}",
                f"- publish_deferred_count：{int(commit_summary.get('publish_deferred_count', 0) or 0)}",
                f"- readback_ready：{'yes' if commit_summary.get('readback_ready') else 'no'}",
                f"- readback_health_state：{commit_summary.get('readback_health_state', '') or 'unknown'}",
                f"- settlement_ready：{'yes' if commit_summary.get('settlement_ready') else 'no'}",
                f"- settlement_health_state：{commit_summary.get('settlement_health_state', '') or 'unknown'}",
                f"- archive_ready：{'yes' if commit_summary.get('archive_ready') else 'no'}",
                f"- archive_health_state：{commit_summary.get('archive_health_state', '') or 'unknown'}",
                f"- published_settle_event_count：{int(commit_summary.get('published_settle_event_count', 0) or 0)}",
                f"- deferred_settle_event_count：{int(commit_summary.get('deferred_settle_event_count', 0) or 0)}",
                f"- published_readback_article_count：{int(commit_summary.get('published_readback_article_count', 0) or 0)}",
                f"- deferred_readback_article_count：{int(commit_summary.get('deferred_readback_article_count', 0) or 0)}",
                f"- published_archive_count：{int(commit_summary.get('published_archive_count', 0) or 0)}",
                f"- deferred_archive_count：{int(commit_summary.get('deferred_archive_count', 0) or 0)}",
                f"- health_state：{commit_summary.get('health_state', '') or 'unknown'}",
                f"- failure_stage：{commit_summary.get('failure_stage', '') or 'none'}",
                f"- commit_ready：{'yes' if commit_summary.get('commit_ready') else 'no'}",
            ]
        )
        for field_name in (
            "health_signals",
            "publish_blockers",
            "publish_warnings",
            "readback_blockers",
            "readback_warnings",
            "settlement_blockers",
            "settlement_warnings",
            "archive_blockers",
            "archive_warnings",
        ):
            values = list(commit_summary.get(field_name, []) or [])
            if values:
                lines.append(f"- {field_name}：{', '.join(values)}")
    if parent_publish_result:
        lines.extend(["", "父级真实发布：", f"- 状态：{parent_publish_result.get('status', 'unknown')}"])
        if parent_publish_result.get("reason"):
            lines.append(f"- 原因：{parent_publish_result['reason']}")
        if parent_publish_result.get("message"):
            lines.append(f"- 结果：{parent_publish_result['message']}")
        if parent_publish_result.get("delivery_mode"):
            lines.append(f"- 交付模式：{parent_publish_result['delivery_mode']}")
    if parent_readback_result:
        lines.extend(["", "父级真实 readback：", f"- 状态：{parent_readback_result.get('status', 'unknown')}"])
        if parent_readback_result.get("reason"):
            lines.append(f"- 原因：{parent_readback_result['reason']}")
        if parent_readback_result.get("message"):
            lines.append(f"- 结果：{parent_readback_result['message']}")
        if parent_readback_result.get("delivery_mode"):
            lines.append(f"- 交付模式：{parent_readback_result['delivery_mode']}")
        if parent_readback_result.get("read_count") is not None:
            lines.append(f"- read_count：{int(parent_readback_result.get('read_count', 0) or 0)}")
    if parent_settlement_result:
        lines.extend(["", "父级真实 settlement：", f"- 状态：{parent_settlement_result.get('status', 'unknown')}"])
        if parent_settlement_result.get("reason"):
            lines.append(f"- 原因：{parent_settlement_result['reason']}")
        if parent_settlement_result.get("message"):
            lines.append(f"- 结果：{parent_settlement_result['message']}")
        if parent_settlement_result.get("delivery_mode"):
            lines.append(f"- 交付模式：{parent_settlement_result['delivery_mode']}")
        if parent_settlement_result.get("settled_event_count") is not None:
            lines.append(f"- settled_event_count：{int(parent_settlement_result.get('settled_event_count', 0) or 0)}")
        if parent_settlement_result.get("settled_article_count") is not None:
            lines.append(f"- settled_article_count：{int(parent_settlement_result.get('settled_article_count', 0) or 0)}")
    if parent_archive_result:
        lines.extend(["", "父级真实 archive：", f"- 状态：{parent_archive_result.get('status', 'unknown')}"])
        if parent_archive_result.get("reason"):
            lines.append(f"- 原因：{parent_archive_result['reason']}")
        if parent_archive_result.get("message"):
            lines.append(f"- 结果：{parent_archive_result['message']}")
        if parent_archive_result.get("delivery_mode"):
            lines.append(f"- 交付模式：{parent_archive_result['delivery_mode']}")
        if parent_archive_result.get("exported_count") is not None:
            lines.append(f"- exported_count：{int(parent_archive_result.get('exported_count', 0) or 0)}")
        if parent_archive_result.get("staging_dir"):
            lines.append(f"- staging_dir：{parent_archive_result.get('staging_dir', '')}")
    if parent_publish_result or parent_readback_result or parent_settlement_result or parent_archive_result:
        lines.append("")
        lines.append("child batch 仍为 dry-run；本次若发生真实副作用，仅限父级 publish/readback/settlement/archive。")
    else:
        lines.append("")
        lines.append("本次为 dry-run 串行预演，未发送 Telegram，未回写已读状态。")
    return "\n".join(lines)


def maybe_apply_parent_publish(
    *,
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_publish: bool = False,
    handlers: dict[str, object],
) -> dict | None:
    if not apply_parent_publish:
        return None

    commit_summary = dict(commit_plan.get("summary", {}) or {})
    if not commit_summary.get("publish_ready"):
        return {
            "status": "blocked",
            "reason": "publish_not_ready",
            "message": ",".join(commit_summary.get("publish_blockers", [])),
        }

    published_articles = list(commit_plan.get("published_articles", []) or [])
    if not published_articles:
        return {
            "status": "blocked",
            "reason": "empty_parent_output",
            "message": "父级单条发布没有可发送内容",
        }

    try:
        handlers["send_message"](
            config["telegram"]["bot_token"],
            config["telegram"]["chat_id"],
            str(commit_summary.get("publish_preview_text", "") or ""),
        )
    except Exception as exc:
        handlers["mark_shadow_daily_commit_publish_result"](
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="telegram_only",
            error=str(exc),
            commit_status="publish_failed",
        )
        return {
            "status": "failed",
            "reason": "telegram_send_failed",
            "message": str(exc),
            "delivery_mode": "telegram_only",
        }

    handlers["mark_shadow_daily_commit_publish_result"](
        fact_db_path,
        parent_run_id,
        applied=True,
        delivery_mode="telegram_only",
        error="",
        commit_status="published_telegram_only",
    )
    return {
        "status": "applied",
        "reason": "",
        "message": "已真实发送父级单条 Telegram；readback/archive 继续保持 shadow。",
        "delivery_mode": "telegram_only",
        "article_count": len(published_articles),
    }


def maybe_apply_parent_readback(
    *,
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_readback: bool = False,
    parent_publish_result: dict | None = None,
    handlers: dict[str, object],
) -> dict | None:
    if not apply_parent_readback:
        return None

    if not parent_publish_result or parent_publish_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_publish_not_applied",
            "message": "父级 Telegram 未真实发送，当前不允许执行 readback。",
        }

    commit_summary = dict(commit_plan.get("summary", {}) or {})
    if not commit_summary.get("readback_ready"):
        return {
            "status": "blocked",
            "reason": "readback_not_ready",
            "message": ",".join(commit_summary.get("readback_blockers", [])),
        }

    readback_article_ids: list[str] = []
    for item in commit_plan.get("items", []) or []:
        if not item.get("publish_selected"):
            continue
        if item.get("settlement_decision") != "would_settle":
            continue
        for article_id in item.get("planned_readback_article_ids", []) or []:
            normalized = str(article_id or "").strip()
            if normalized:
                readback_article_ids.append(normalized)
    deduped_readback_ids = list(dict.fromkeys(readback_article_ids))
    if not deduped_readback_ids:
        return {
            "status": "blocked",
            "reason": "empty_published_readback_set",
            "message": "父级已发布事件没有可执行的 readback 文章。",
        }

    try:
        token = handlers["get_auth_token"](
            config["freshrss"]["url"],
            config["freshrss"]["user"],
            config["freshrss"]["api_password"],
        )
        read_count = handlers["mark_articles_as_read"](
            config["freshrss"]["url"],
            token,
            deduped_readback_ids,
        )
    except Exception as exc:
        handlers["mark_shadow_daily_commit_readback_result"](
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="published_events_only",
            error=str(exc),
            commit_status="parent_readback_failed",
        )
        return {
            "status": "failed",
            "reason": "freshrss_readback_failed",
            "message": str(exc),
            "delivery_mode": "published_events_only",
        }

    handlers["mark_shadow_daily_commit_readback_result"](
        fact_db_path,
        parent_run_id,
        applied=True,
        delivery_mode="published_events_only",
        error="",
        commit_status="published_and_readback_applied",
    )
    return {
        "status": "applied",
        "reason": "",
        "message": "已对 parent publish-selected 事件执行真实 readback；deferred 事件继续保持 shadow。",
        "delivery_mode": "published_events_only",
        "read_count": read_count,
        "article_count": len(deduped_readback_ids),
    }


def maybe_apply_parent_settlement(
    *,
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    child_batches: list[dict],
    apply_parent_settlement: bool = False,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
    handlers: dict[str, object],
) -> dict | None:
    if not apply_parent_settlement:
        return None

    if not parent_publish_result or parent_publish_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_publish_not_applied",
            "message": "父级 Telegram 未真实发送，当前不允许执行 settlement。",
        }
    if not parent_readback_result or parent_readback_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_readback_not_applied",
            "message": "父级 readback 未真实执行，当前不允许执行 settlement。",
        }

    commit_summary = dict(commit_plan.get("summary", {}) or {})
    if not commit_summary.get("settlement_ready"):
        return {
            "status": "blocked",
            "reason": "settlement_not_ready",
            "message": ",".join(commit_summary.get("settlement_blockers", [])),
        }

    child_run_by_batch = {
        int(batch.get("batch_index", 0) or 0): str(batch.get("child_run_id", "") or "").strip()
        for batch in child_batches
        if int(batch.get("batch_index", 0) or 0) > 0 and str(batch.get("child_run_id", "") or "").strip()
    }
    settlement_article_ids: list[str] = []
    settlement_by_child_run: dict[str, list[str]] = {}
    settled_event_count = 0
    for item in commit_plan.get("items", []) or []:
        if not item.get("publish_selected"):
            continue
        if item.get("settlement_decision") != "would_settle":
            continue
        settled_event_count += 1
        article_ids = [
            str(article_id or "").strip()
            for article_id in item.get("planned_readback_article_ids", []) or []
            if str(article_id or "").strip()
        ]
        if not article_ids:
            continue
        settlement_article_ids.extend(article_ids)
        child_run_id = child_run_by_batch.get(int(item.get("source_batch_index", 0) or 0), "")
        if child_run_id:
            settlement_by_child_run.setdefault(child_run_id, []).extend(article_ids)

    deduped_article_ids = list(dict.fromkeys(settlement_article_ids))
    if not deduped_article_ids:
        return {
            "status": "blocked",
            "reason": "empty_published_settlement",
            "message": "父级已发布事件没有可执行的 settlement 文章。",
        }

    try:
        handlers["mark_articles_settled"](
            fact_db_path,
            parent_run_id,
            "daily-briefing",
            deduped_article_ids,
        )
        for child_run_id, article_ids in settlement_by_child_run.items():
            handlers["mark_event_clusters_settled_for_articles"](
                fact_db_path,
                child_run_id,
                list(dict.fromkeys(article_ids)),
            )
    except Exception as exc:
        handlers["mark_shadow_daily_commit_settlement_result"](
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="published_events_only",
            error=str(exc),
            commit_status="parent_settlement_failed",
        )
        return {
            "status": "failed",
            "reason": "parent_settlement_failed",
            "message": str(exc),
            "delivery_mode": "published_events_only",
        }

    handlers["mark_shadow_daily_commit_settlement_result"](
        fact_db_path,
        parent_run_id,
        applied=True,
        delivery_mode="published_events_only",
        error="",
        commit_status="published_readback_and_settlement_applied",
    )
    return {
        "status": "applied",
        "reason": "",
        "message": "已对 parent publish-selected 事件执行真实 settlement；deferred 事件继续保持 shadow。",
        "delivery_mode": "published_events_only",
        "settled_event_count": settled_event_count,
        "settled_article_count": len(deduped_article_ids),
    }


def maybe_apply_parent_archive(
    *,
    fact_db_path: str,
    parent_run_id: str,
    commit_plan: dict,
    config: dict,
    apply_parent_archive: bool = False,
    parent_publish_result: dict | None = None,
    parent_readback_result: dict | None = None,
    parent_settlement_result: dict | None = None,
    handlers: dict[str, object],
) -> dict | None:
    if not apply_parent_archive:
        return None

    if not parent_publish_result or parent_publish_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_publish_not_applied",
            "message": "父级 Telegram 未真实发送，当前不允许执行 archive export。",
        }
    if not parent_readback_result or parent_readback_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_readback_not_applied",
            "message": "父级 readback 未真实执行，当前不允许执行 archive export。",
        }
    if not parent_settlement_result or parent_settlement_result.get("status") != "applied":
        return {
            "status": "blocked",
            "reason": "parent_settlement_not_applied",
            "message": "父级 settlement 未真实执行，当前不允许执行 archive export。",
        }

    commit_summary = dict(commit_plan.get("summary", {}) or {})
    if not commit_summary.get("archive_ready"):
        return {
            "status": "blocked",
            "reason": "archive_not_ready",
            "message": ",".join(commit_summary.get("archive_blockers", [])),
        }

    staging_dir = str(config.get("daily_commit", {}).get("parent_archive_staging_dir", "") or "").strip()
    if not staging_dir:
        return {
            "status": "blocked",
            "reason": "missing_parent_archive_staging_dir",
            "message": "daily_commit.parent_archive_staging_dir 未配置，当前不允许执行父级 archive export。",
        }

    archive_records = list(commit_plan.get("published_archive_records", []) or [])
    if not archive_records:
        return {
            "status": "blocked",
            "reason": "empty_published_archive_set",
            "message": "父级已发布事件没有可导出的 archive 记录。",
        }

    Path(staging_dir).expanduser().mkdir(parents=True, exist_ok=True)

    try:
        export_results = handlers["export_archives"](
            run_id=parent_run_id,
            records=archive_records,
            staging_dir=staging_dir,
        )
        export_results = handlers["attach_replay_context"](
            [{"article_id": item.get("article_id", ""), "payload": item} for item in archive_records],
            export_results,
        )
        handlers["record_archive_exports"](fact_db_path, parent_run_id, export_results)
    except Exception as exc:
        handlers["mark_shadow_daily_commit_archive_result"](
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="published_events_only_parent_staging",
            error=str(exc),
            commit_status="parent_archive_failed",
        )
        return {
            "status": "failed",
            "reason": "parent_archive_export_failed",
            "message": str(exc),
            "delivery_mode": "published_events_only_parent_staging",
            "staging_dir": staging_dir,
        }

    failed_exports = [item for item in export_results if item.get("status") != "exported"]
    if failed_exports:
        error_message = "; ".join(
            f"{item.get('article_id', '')}:{item.get('error_message', '')}"
            for item in failed_exports
        )
        handlers["mark_shadow_daily_commit_archive_result"](
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="published_events_only_parent_staging",
            error=error_message,
            commit_status="parent_archive_failed",
        )
        return {
            "status": "failed",
            "reason": "partial_archive_export_failure",
            "message": error_message,
            "delivery_mode": "published_events_only_parent_staging",
            "staging_dir": staging_dir,
            "exported_count": sum(1 for item in export_results if item.get("status") == "exported"),
        }

    handlers["mark_shadow_daily_commit_archive_result"](
        fact_db_path,
        parent_run_id,
        applied=True,
        delivery_mode="published_events_only_parent_staging",
        error="",
        commit_status="archive_applied_shadow_kb_pending",
    )
    return {
        "status": "applied",
        "reason": "",
        "message": "已将 parent publish-selected 归档导出到独立 staging 目录；生产 KB 仍未切换。",
        "delivery_mode": "published_events_only_parent_staging",
        "exported_count": len(export_results),
        "staging_dir": staging_dir,
    }
