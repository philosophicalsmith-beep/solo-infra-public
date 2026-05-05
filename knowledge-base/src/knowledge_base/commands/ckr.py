"""CKR command handlers and CKR-specific helpers."""

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
from typing import Any

from knowledge_base.store import (
    apply_ckr_review_decision,
    delete_knowledge_object,
    get_registered_view,
    list_knowledge_feedback,
    list_knowledge_objects,
    list_registered_views,
    record_knowledge_feedback,
    upsert_registered_view,
)
from services.knowledge.wiki_api import (
    build_wiki_from_ckr,
    compile_event_dossier,
    compile_period_index,
    compile_registered_view,
    compile_topic_chronicle,
    compile_wiki_from_ckr,
    refresh_stale_views,
)


def handle_ckr_list(conn, *, limit: int = 20, object_type: str | None = None, status: str | None = None) -> list[dict]:
    return list_knowledge_objects(
        conn,
        limit=max(int(limit or 20), 1),
        object_type=object_type,
        status=status,
    )


def handle_ckr_review(
    conn,
    *,
    knowledge_id: str,
    decision: str,
    reviewed_by: str,
    review_note: str = "",
) -> dict:
    return apply_ckr_review_decision(
        conn,
        knowledge_id=knowledge_id,
        decision=decision,
        reviewed_by=reviewed_by,
        review_note=review_note,
    )


def handle_ckr_feedback(
    conn,
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    source_run_id: str = "",
) -> dict:
    feedback_id = record_knowledge_feedback(
        conn,
        knowledge_id=knowledge_id,
        feedback_type=feedback_type,
        feedback_text=feedback_text,
        created_by=created_by,
        source_run_id=source_run_id,
    )
    return {
        "status": "ok",
        "feedback_id": feedback_id,
        "knowledge_id": knowledge_id,
    }


def handle_ckr_feedback_list(
    conn,
    *,
    knowledge_id: str,
    limit: int = 20,
) -> dict:
    items = list_knowledge_feedback(
        conn,
        knowledge_id=knowledge_id,
        limit=max(int(limit or 20), 1),
    )
    return {
        "knowledge_id": knowledge_id,
        "items": items,
        "summary": {
            "feedback_count": len(items),
            "limit": max(int(limit or 20), 1),
        },
    }


def handle_ckr_delete(
    conn,
    *,
    knowledge_id: str,
) -> dict:
    return delete_knowledge_object(
        conn,
        knowledge_id=knowledge_id,
    )


def handle_ckr_wiki_preview(config: dict, *, topic: str | None = None, min_authority: str | None = None) -> dict:
    return compile_wiki_from_ckr(
        db_path=config["db_path"],
        topic=topic,
        min_authority=min_authority,
    )


def handle_ckr_wiki_build(config: dict, *, topic: str | None = None, min_authority: str | None = None) -> dict:
    return build_wiki_from_ckr(
        human_notes_path=config["human_notes_path"],
        db_path=config["db_path"],
        runtime_config=config,
        topic=topic,
        min_authority=min_authority,
        require_promoted=True,
    )


def handle_ckr_event_dossier(config: dict, *, knowledge_id: str) -> dict:
    return compile_event_dossier(
        db_path=config["db_path"],
        knowledge_id=knowledge_id,
        runtime_config=config,
    )


def handle_ckr_topic_chronicle(config: dict, *, topic: str) -> dict:
    return compile_topic_chronicle(
        db_path=config["db_path"],
        topic_key=topic,
        runtime_config=config,
    )


def handle_ckr_period_index(
    config: dict,
    *,
    period: str,
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
) -> dict:
    return compile_period_index(
        db_path=config["db_path"],
        period=period,
        year=year,
        week=week,
        month=month,
        runtime_config=config,
    )


def handle_ckr_view_register(
    conn,
    config: dict,
    *,
    view_type: str,
    output_path: str | None = None,
    knowledge_id: str | None = None,
    topic: str | None = None,
    period: str | None = None,
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    min_authority: str | None = None,
    view_id: str | None = None,
    allow_auto_refresh: bool = True,
    compile_now: bool = True,
) -> dict:
    generation_params = _build_view_generation_params(
        view_type=view_type,
        knowledge_id=knowledge_id,
        topic=topic,
        period=period,
        year=year,
        week=week,
        month=month,
        min_authority=min_authority,
    )
    registered = upsert_registered_view(
        conn,
        view_id=view_id,
        view_type=view_type,
        generation_params=generation_params,
        depends_on=[],
        dependency_state={},
        output_path=output_path or _default_registered_view_output_path(config, view_type=view_type, generation_params=generation_params),
        allow_auto_refresh=allow_auto_refresh,
    )
    result = {"status": "ok", "view": registered}
    if compile_now:
        result["compiled"] = compile_registered_view(
            db_path=config["db_path"],
            view_id=str(registered["view_id"]),
            runtime_config=config,
        )
        result["view"] = get_registered_view(conn, str(registered["view_id"])) or registered
    return result


def handle_ckr_view_list(
    conn,
    *,
    view_type: str | None = None,
    limit: int = 20,
) -> list[dict]:
    return list_registered_views(conn, view_type=view_type, limit=limit)


def handle_ckr_view_refresh(
    config: dict,
    *,
    view_id: str | None = None,
    all_stale: bool = False,
    limit: int | str = 50,
) -> dict:
    if str(view_id or "").strip():
        return compile_registered_view(
            db_path=config["db_path"],
            view_id=str(view_id).strip(),
            runtime_config=config,
        )
    if not all_stale:
        raise ValueError("请指定 --view-id 或 --all-stale")
    return refresh_stale_views(
        db_path=config["db_path"],
        limit=_normalize_unbounded_limit(limit, default=50),
        runtime_config=config,
    )


def handle_ckr_view_auto_register(
    conn,
    config: dict,
    *,
    topic_limit: int | str = 0,
    event_limit: int | str = 0,
    min_authority: str = "formal",
    compile_now: bool = False,
) -> dict:
    desired_specs = _build_auto_registered_view_specs(
        conn,
        config,
        topic_limit=_normalize_unbounded_limit(topic_limit, default=0),
        event_limit=_normalize_unbounded_limit(event_limit, default=0),
        min_authority=min_authority,
    )
    existing_views = list_registered_views(conn, limit=5000)
    existing_by_identity = {
        _registered_view_identity(
            str(view.get("view_type", "") or "").strip(),
            dict(view.get("generation_params") or {}),
        ): view
        for view in existing_views
    }
    registered_view_ids: list[str] = []
    compiled_view_ids: list[str] = []
    updated_existing_view_ids: list[str] = []
    skipped_existing_view_ids: list[str] = []
    errors: list[str] = []

    for spec in desired_specs:
        identity = _registered_view_identity(
            str(spec["view_type"]),
            dict(spec["generation_params"]),
        )
        existing = existing_by_identity.get(identity)
        if existing is not None:
            existing_output_path = str(existing.get("output_path", "") or "").strip()
            desired_output_path = str(spec["output_path"] or "").strip()
            if _is_auto_registered_view(existing) and existing_output_path != desired_output_path:
                updated = upsert_registered_view(
                    conn,
                    view_id=str(existing["view_id"]),
                    view_type=str(spec["view_type"]),
                    generation_params=dict(spec["generation_params"]),
                    depends_on=list(existing.get("depends_on") or []),
                    dependency_state=dict(existing.get("dependency_state") or {}),
                    output_path=desired_output_path,
                    allow_auto_refresh=bool(existing.get("allow_auto_refresh", True)),
                    last_compiled_at=str(existing.get("last_compiled_at", "") or ""),
                )
                existing_by_identity[identity] = updated
                updated_existing_view_ids.append(str(updated.get("view_id", "") or "").strip())
                continue
            skipped_existing_view_ids.append(str(existing.get("view_id", "") or "").strip())
            continue
        registered = upsert_registered_view(
            conn,
            view_id=str(spec["view_id"]),
            view_type=str(spec["view_type"]),
            generation_params=dict(spec["generation_params"]),
            depends_on=[],
            dependency_state={},
            output_path=str(spec["output_path"]),
            allow_auto_refresh=True,
        )
        existing_by_identity[identity] = registered
        registered_view_ids.append(str(registered.get("view_id", "") or "").strip())
        if not compile_now:
            continue
        compiled = compile_registered_view(
            db_path=config["db_path"],
            view_id=str(registered["view_id"]),
            runtime_config=config,
        )
        if compiled.get("status") == "ok":
            compiled_view_ids.append(str(registered["view_id"]))
        else:
            errors.append(
                f"{registered['view_id']}: {compiled.get('status', 'error')}"
            )

    return {
        "status": "partial" if errors else "ok",
        "desired": len(desired_specs),
        "registered": len(registered_view_ids),
        "registered_view_ids": registered_view_ids,
        "updated_existing": len(updated_existing_view_ids),
        "updated_existing_view_ids": updated_existing_view_ids,
        "skipped_existing": len(skipped_existing_view_ids),
        "skipped_existing_view_ids": skipped_existing_view_ids,
        "compiled": len(compiled_view_ids),
        "compiled_view_ids": compiled_view_ids,
        "errors": errors,
    }


def _build_view_generation_params(
    *,
    view_type: str,
    knowledge_id: str | None = None,
    topic: str | None = None,
    period: str | None = None,
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    min_authority: str | None = None,
) -> dict:
    normalized_type = str(view_type or "").strip()
    if normalized_type == "event_dossier":
        if not str(knowledge_id or "").strip():
            raise ValueError("event_dossier 需要 --knowledge-id")
        return {"knowledge_id": str(knowledge_id).strip()}
    if normalized_type == "topic_chronicle":
        if not str(topic or "").strip():
            raise ValueError("topic_chronicle 需要 --topic")
        return {"topic": str(topic).strip()}
    if normalized_type == "topic_wiki":
        if not str(topic or "").strip():
            raise ValueError("topic_wiki 需要 --topic")
        topic_wiki_payload: dict[str, Any] = {"topic": str(topic).strip()}
        if str(min_authority or "").strip():
            topic_wiki_payload["min_authority"] = str(min_authority).strip()
        return topic_wiki_payload
    if normalized_type == "filtered_period_view":
        if not str(topic or "").strip():
            raise ValueError("filtered_period_view 需要 --topic")
        filtered_period_payload: dict[str, Any] = {
            "topic": str(topic).strip(),
            "period": str(period or "weekly").strip(),
            "year": year,
            "week": week,
            "month": month,
        }
        if str(min_authority or "").strip():
            filtered_period_payload["min_authority"] = str(min_authority).strip()
        return filtered_period_payload
    if normalized_type == "period_index":
        return {
            "period": str(period or "weekly").strip(),
            "year": year,
            "week": week,
            "month": month,
        }
    raise ValueError(f"unsupported view_type: {normalized_type}")


def _default_registered_view_output_path(config: dict, *, view_type: str, generation_params: dict) -> str:
    base_dir = _knowledge_views_base_dir(config, auto=False)
    if view_type == "event_dossier":
        return str(
            base_dir
            / "event-dossiers"
            / f"{_safe_view_path_segment(str(generation_params['knowledge_id']))}.md"
        )
    if view_type == "topic_chronicle":
        return str(
            base_dir
            / "topic-chronicles"
            / f"{_safe_view_path_segment(str(generation_params['topic']))}.md"
        )
    if view_type == "topic_wiki":
        return str(
            base_dir
            / "topic-wiki"
            / f"{_safe_view_path_segment(str(generation_params['topic']))}.md"
        )
    if view_type == "filtered_period_view":
        period_value = str(generation_params.get("period", "weekly") or "weekly").strip()
        suffix = generation_params.get("week") or generation_params.get("month") or "current"
        label = f"{period_value}-{generation_params.get('year') or 'current'}-{suffix}"
        return str(
            base_dir
            / "filtered-period"
            / _safe_view_path_segment(str(generation_params["topic"]))
            / f"{label}.md"
        )
    period_value = str(generation_params.get("period", "weekly") or "weekly").strip()
    suffix = generation_params.get("week") or generation_params.get("month") or "current"
    label = f"{period_value}-{generation_params.get('year') or 'current'}-{suffix}"
    return str(base_dir / "period-index" / f"{label}.md")


def _knowledge_views_base_dir(config: dict, *, auto: bool) -> Path:
    configured_views_path = str(config.get("registered_views_path", "") or "").strip()
    if configured_views_path:
        base_dir = Path(configured_views_path).expanduser()
        return base_dir / "auto" if auto else base_dir

    human_notes = Path(
        str(
            config.get("human_notes_path", "~/.solo-infra/human/notes")
            or "~/.solo-infra/human/notes"
        )
    ).expanduser()
    human_root = human_notes.parent if human_notes.name == "notes" else human_notes
    base_dir = human_root / "knowledge-views"
    return base_dir / "auto" if auto else base_dir


def _default_auto_registered_view_output_path(
    config: dict,
    *,
    view_type: str,
    generation_params: dict,
) -> str:
    base_dir = _knowledge_views_base_dir(config, auto=True)
    if view_type == "event_dossier":
        return str(
            base_dir
            / "event-dossiers"
            / f"{_safe_view_path_segment(str(generation_params['knowledge_id']))}.md"
        )
    if view_type == "topic_chronicle":
        return str(
            base_dir
            / "topic-chronicles"
            / f"{_safe_view_path_segment(str(generation_params['topic']))}.md"
        )
    if view_type == "topic_wiki":
        return str(
            base_dir
            / "topic-wiki"
            / f"{_safe_view_path_segment(str(generation_params['topic']))}.md"
        )
    if view_type == "filtered_period_view":
        period_value = str(generation_params.get("period", "weekly") or "weekly").strip()
        suffix = generation_params.get("week") or generation_params.get("month") or "current"
        label = f"{period_value}-{generation_params.get('year') or 'current'}-{suffix}"
        return str(
            base_dir
            / "filtered-period"
            / _safe_view_path_segment(str(generation_params["topic"]))
            / f"{label}.md"
        )
    period_value = str(generation_params.get("period", "weekly") or "weekly").strip()
    suffix = generation_params.get("week") or generation_params.get("month") or "current"
    label = f"{period_value}-{generation_params.get('year') or 'current'}-{suffix}"
    return str(base_dir / "period-index" / f"{label}.md")


def _build_auto_registered_view_specs(
    conn,
    config: dict,
    *,
    topic_limit: int | str,
    event_limit: int | str,
    min_authority: str,
) -> list[dict[str, Any]]:
    current = datetime.now(UTC)
    current_iso = current.isocalendar()
    specs = [
        _auto_registered_view_spec(
            config,
            view_type="period_index",
            generation_params={
                "period": "weekly",
                "year": int(current_iso.year),
                "week": int(current_iso.week),
                "month": None,
            },
        ),
        _auto_registered_view_spec(
            config,
            view_type="period_index",
            generation_params={
                "period": "monthly",
                "year": int(current.year),
                "week": None,
                "month": int(current.month),
            },
        ),
        _auto_registered_view_spec(
            config,
            view_type="period_index",
            generation_params={
                "period": "yearly",
                "year": int(current.year),
                "week": None,
                "month": None,
            },
        ),
    ]
    for topic in _select_auto_view_topics(
        conn,
        limit=topic_limit,
        min_authority=min_authority,
    ):
        specs.extend(
            [
                _auto_registered_view_spec(
                    config,
                    view_type="topic_chronicle",
                    generation_params={"topic": topic},
                ),
                _auto_registered_view_spec(
                    config,
                    view_type="topic_wiki",
                    generation_params={
                        "topic": topic,
                        "min_authority": str(min_authority or "").strip() or "formal",
                    },
                ),
                _auto_registered_view_spec(
                    config,
                    view_type="filtered_period_view",
                    generation_params={
                        "topic": topic,
                        "period": "monthly",
                        "year": int(current.year),
                        "week": None,
                        "month": int(current.month),
                        "min_authority": str(min_authority or "").strip() or "formal",
                    },
                ),
            ]
        )
    for knowledge_id in _select_auto_view_event_ids(
        conn,
        limit=event_limit,
        min_authority=min_authority,
    ):
        specs.append(
            _auto_registered_view_spec(
                config,
                view_type="event_dossier",
                generation_params={"knowledge_id": knowledge_id},
            )
        )
    deduped: dict[str, dict[str, Any]] = {}
    for spec in specs:
        deduped[
            _registered_view_identity(
                str(spec["view_type"]),
                dict(spec["generation_params"]),
            )
        ] = spec
    return list(deduped.values())


def _auto_registered_view_spec(
    config: dict,
    *,
    view_type: str,
    generation_params: dict[str, Any],
) -> dict[str, Any]:
    return {
        "view_id": _auto_registered_view_id(view_type, generation_params),
        "view_type": str(view_type),
        "generation_params": dict(generation_params),
        "output_path": _default_auto_registered_view_output_path(
            config,
            view_type=str(view_type),
            generation_params=dict(generation_params),
        ),
    }


def _auto_registered_view_id(view_type: str, generation_params: dict[str, Any]) -> str:
    payload = _registered_view_identity(view_type, generation_params)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"auto-view-{digest}"


def _registered_view_identity(view_type: str, generation_params: dict[str, Any]) -> str:
    return (
        f"{str(view_type or '').strip()}::"
        f"{json.dumps(dict(generation_params or {}), ensure_ascii=False, sort_keys=True)}"
    )


def _is_auto_registered_view(view: dict[str, Any]) -> bool:
    view_id = str(view.get("view_id", "") or "").strip()
    output_path = str(view.get("output_path", "") or "").strip()
    return view_id.startswith("auto-view-") or "/knowledge-views/auto/" in output_path


def _safe_view_path_segment(value: str, *, max_length: int = 80) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "unnamed"
    normalized: list[str] = []
    last_dash = False
    for char in raw.lower():
        if char.isalnum() or char in {"_", "."}:
            normalized.append(char)
            last_dash = False
            continue
        if char == "-":
            normalized.append(char)
            last_dash = False
            continue
        if not last_dash:
            normalized.append("-")
            last_dash = True
    slug = "".join(normalized).strip("-_.")
    if not slug:
        slug = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    if len(slug) > max(16, int(max_length or 80)):
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        head = slug[: max_length - 9].rstrip("-_.")
        slug = f"{head}-{digest}"
    return slug


def _select_auto_view_topics(conn, *, limit: int, min_authority: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT primary_topic, authority_level, updated_at
        FROM knowledge_objects
        WHERE TRIM(primary_topic) != ''
          AND status != 'rejected'
        """
    ).fetchall()
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        topic = str(row["primary_topic"] or "").strip()
        if not topic:
            continue
        if not _authority_meets_minimum(
            str(row["authority_level"] or "").strip(),
            min_authority=min_authority,
        ):
            continue
        bucket = summary.setdefault(
            topic,
            {"object_count": 0, "latest_updated_at": datetime.min.replace(tzinfo=UTC)},
        )
        bucket["object_count"] += 1
        updated_at = _parse_iso_datetime(str(row["updated_at"] or ""))
        if updated_at > bucket["latest_updated_at"]:
            bucket["latest_updated_at"] = updated_at
    ranked = sorted(
        summary.items(),
        key=lambda item: (
            item[1]["latest_updated_at"],
            int(item[1]["object_count"]),
            item[0],
        ),
        reverse=True,
    )
    normalized_limit = _normalize_unbounded_limit(limit, default=0)
    if normalized_limit <= 0:
        return [topic for topic, _meta in ranked]
    return [topic for topic, _meta in ranked[:normalized_limit]]


def _select_auto_view_event_ids(conn, *, limit: int, min_authority: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT id, authority_level, updated_at
        FROM knowledge_objects
        WHERE object_type = 'event'
          AND status != 'rejected'
        """
    ).fetchall()
    ranked = [
        (
            str(row["id"] or "").strip(),
            _parse_iso_datetime(str(row["updated_at"] or "")),
        )
        for row in rows
        if str(row["id"] or "").strip()
        and _authority_meets_minimum(
            str(row["authority_level"] or "").strip(),
            min_authority=min_authority,
        )
    ]
    ranked.sort(key=lambda item: (item[1], item[0]), reverse=True)
    normalized_limit = _normalize_unbounded_limit(limit, default=0)
    if normalized_limit <= 0:
        return [knowledge_id for knowledge_id, _updated_at in ranked]
    return [knowledge_id for knowledge_id, _updated_at in ranked[:normalized_limit]]


def _normalize_unbounded_limit(value: int | str | None, *, default: int) -> int:
    raw = str(value if value is not None else "").strip().lower()
    if raw in {"", "none"}:
        return int(default)
    if raw in {"0", "all", "unbounded", "full"}:
        return 0
    return max(int(raw), 1)


def _authority_meets_minimum(authority_level: str, *, min_authority: str) -> bool:
    return _authority_rank(authority_level) >= _authority_rank(min_authority)


def _authority_rank(authority_level: str) -> int:
    return {
        "raw": 0,
        "compiled": 10,
        "formal": 20,
        "promoted": 20,
    }.get(str(authority_level or "").strip(), 0)


def _parse_iso_datetime(value: str) -> datetime:
    normalized = str(value or "").strip()
    if not normalized:
        return datetime.min.replace(tzinfo=UTC)
    try:
        return datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)


def register_parsers(subparsers) -> None:
    ckr_list_parser = subparsers.add_parser("ckr-list", help="查看 CKR 对象")
    ckr_list_parser.add_argument("--object-type", type=str, help="按 object_type 过滤")
    ckr_list_parser.add_argument("--status", type=str, help="按 status 过滤")
    ckr_list_parser.add_argument("--limit", type=int, default=20, help="最多输出多少条")
    ckr_review_parser = subparsers.add_parser("ckr-review", help="应用 CKR 审阅决策")
    ckr_review_parser.add_argument("--knowledge-id", required=True, help="知识对象 ID")
    ckr_review_parser.add_argument("--decision", choices=("promote", "reject"), required=True, help="审阅决策")
    ckr_review_parser.add_argument("--reviewed-by", required=True, help="审阅人")
    ckr_review_parser.add_argument("--review-note", default="", help="审阅备注")
    ckr_feedback_parser = subparsers.add_parser("ckr-feedback", help="登记 CKR feedback")
    ckr_feedback_parser.add_argument("--knowledge-id", required=True, help="知识对象 ID")
    ckr_feedback_parser.add_argument("--feedback-type", required=True, help="反馈类型")
    ckr_feedback_parser.add_argument("--feedback-text", required=True, help="反馈内容")
    ckr_feedback_parser.add_argument("--created-by", required=True, help="创建人")
    ckr_feedback_parser.add_argument("--source-run-id", default="", help="关联 run_id")
    ckr_feedback_list_parser = subparsers.add_parser("ckr-feedback-list", help="查看某条 CKR 的 feedback ledger")
    ckr_feedback_list_parser.add_argument("--knowledge-id", required=True, help="知识对象 ID")
    ckr_feedback_list_parser.add_argument("--limit", type=int, default=20, help="最多输出多少条")
    ckr_delete_parser = subparsers.add_parser("ckr-delete", help="删除单条 CKR 对象及其关系/反馈")
    ckr_delete_parser.add_argument("--knowledge-id", required=True, help="知识对象 ID")
    ckr_wiki_preview_parser = subparsers.add_parser("ckr-wiki-preview", help="预览 CKR 驱动的人类阅读视图")
    ckr_wiki_preview_parser.add_argument("--topic", type=str, help="只预览某个 topic")
    ckr_wiki_preview_parser.add_argument("--min-authority", type=str, help="只看某个 authority 及以上")
    ckr_wiki_build_parser = subparsers.add_parser("ckr-wiki-build", help="把 CKR 物化为 wiki 人类阅读视图")
    ckr_wiki_build_parser.add_argument("--topic", type=str, help="只生成某个 topic")
    ckr_wiki_build_parser.add_argument("--min-authority", type=str, help="只看某个 authority 及以上")
    ckr_event_dossier_parser = subparsers.add_parser("ckr-event-dossier", help="编译单个 event 的 dossier 视图")
    ckr_event_dossier_parser.add_argument("--knowledge-id", required=True, help="event 类型知识对象 ID")
    ckr_topic_chronicle_parser = subparsers.add_parser("ckr-topic-chronicle", help="编译单个 topic 的 chronicle 视图")
    ckr_topic_chronicle_parser.add_argument("--topic", required=True, help="topic key")
    ckr_period_index_parser = subparsers.add_parser("ckr-period-index", help="编译周期知识索引页")
    ckr_period_index_parser.add_argument("--period", choices=("weekly", "monthly", "yearly"), default="weekly")
    ckr_period_index_parser.add_argument("--year", type=int, help="年份")
    ckr_period_index_parser.add_argument("--week", type=int, help="ISO 周")
    ckr_period_index_parser.add_argument("--month", type=int, help="月份")
    ckr_view_register_parser = subparsers.add_parser("ckr-view-register", help="注册并编译一个持久知识视图")
    ckr_view_register_parser.add_argument("--view-id")
    ckr_view_register_parser.add_argument("--view-type", required=True, choices=("event_dossier", "topic_chronicle", "period_index", "topic_wiki", "filtered_period_view"))
    ckr_view_register_parser.add_argument("--output-path")
    ckr_view_register_parser.add_argument("--knowledge-id")
    ckr_view_register_parser.add_argument("--topic")
    ckr_view_register_parser.add_argument("--period", choices=("weekly", "monthly", "yearly"), default="weekly")
    ckr_view_register_parser.add_argument("--year", type=int)
    ckr_view_register_parser.add_argument("--week", type=int)
    ckr_view_register_parser.add_argument("--month", type=int)
    ckr_view_register_parser.add_argument("--min-authority", type=str)
    ckr_view_register_parser.add_argument("--disable-auto-refresh", action="store_true")
    ckr_view_register_parser.add_argument("--no-compile", action="store_true")
    ckr_view_list_parser = subparsers.add_parser("ckr-view-list", help="查看已注册的持久知识视图")
    ckr_view_list_parser.add_argument("--view-type")
    ckr_view_list_parser.add_argument("--limit", type=int, default=20)
    ckr_view_refresh_parser = subparsers.add_parser("ckr-view-refresh", help="刷新单个视图或批量刷新陈旧视图")
    ckr_view_refresh_parser.add_argument("--view-id")
    ckr_view_refresh_parser.add_argument("--all-stale", action="store_true")
    ckr_view_refresh_parser.add_argument("--limit", type=str, default="50")
    ckr_view_auto_register_parser = subparsers.add_parser("ckr-view-auto-register", help="自动注册默认知识产品视图")
    ckr_view_auto_register_parser.add_argument("--topic-limit", type=str, default="0")
    ckr_view_auto_register_parser.add_argument("--event-limit", type=str, default="0")
    ckr_view_auto_register_parser.add_argument("--min-authority", type=str, default="formal")
    ckr_view_auto_register_parser.add_argument("--compile-now", action="store_true")


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    del collection, build_filters
    if args.command == "ckr-list":
        result = handlers.handle_ckr_list(conn=conn, limit=args.limit, object_type=args.object_type, status=args.status)
        for item in result:
            print(f"- {item['id']} | {item['object_type']} | authority={item['authority_level']} | status={item['status']} | {item['title']}")
        return True
    if args.command == "ckr-review":
        result = handlers.handle_ckr_review(conn, knowledge_id=args.knowledge_id, decision=args.decision, reviewed_by=args.reviewed_by, review_note=args.review_note)
        print(f"[CKR Review] {result['id']} | authority={result['authority_level']} | status={result['status']}")
        return True
    if args.command == "ckr-feedback":
        result = handlers.handle_ckr_feedback(conn, knowledge_id=args.knowledge_id, feedback_type=args.feedback_type, feedback_text=args.feedback_text, created_by=args.created_by, source_run_id=args.source_run_id)
        print(f"[CKR Feedback] 已记录: {result['feedback_id']} -> {result['knowledge_id']}")
        return True
    if args.command == "ckr-feedback-list":
        result = handlers.handle_ckr_feedback_list(conn, knowledge_id=args.knowledge_id, limit=args.limit)
        print(f"[CKR Feedback List] {result['knowledge_id']} | 条目: {result['summary']['feedback_count']}")
        for item in result["items"]:
            print(f"- {item['id']} | {item['feedback_type']} | by={item['created_by']} | " f"run={item.get('source_run_id', '')} | {item['created_at']}")
            print(f"  {item['feedback_text']}")
        return True
    if args.command == "ckr-delete":
        result = handlers.handle_ckr_delete(conn, knowledge_id=args.knowledge_id)
        print(f"[CKR Delete] {result['knowledge_id']} | deleted={'yes' if result['deleted'] else 'no'}")
        return True
    if args.command == "ckr-wiki-preview":
        result = handlers.handle_ckr_wiki_preview(config, topic=args.topic, min_authority=args.min_authority)
        print(f"[CKR Wiki] 页面数: {result['compiled_pages']}")
        return True
    if args.command == "ckr-wiki-build":
        result = handlers.handle_ckr_wiki_build(config, topic=args.topic, min_authority=args.min_authority)
        print(f"[CKR Wiki Build] 页面: {result['written_page_count']} | " f"wiki_dir: {result['wiki_dir']}")
        return True
    if args.command == "ckr-event-dossier":
        result = handlers.handle_ckr_event_dossier(config, knowledge_id=args.knowledge_id)
        if result.get("status") != "ok":
            raise ValueError(f"event dossier not found: {args.knowledge_id}")
        print(result["content"])
        return True
    if args.command == "ckr-topic-chronicle":
        result = handlers.handle_ckr_topic_chronicle(config, topic=args.topic)
        if result.get("status") != "ok":
            raise ValueError(f"topic chronicle not found: {args.topic}")
        print(result["content"])
        return True
    if args.command == "ckr-period-index":
        result = handlers.handle_ckr_period_index(config, period=args.period, year=args.year, week=args.week, month=args.month)
        print(result["content"])
        return True
    if args.command == "ckr-view-register":
        result = handlers.handle_ckr_view_register(conn, config, view_type=args.view_type, output_path=args.output_path, knowledge_id=args.knowledge_id, topic=args.topic, period=args.period, year=args.year, week=args.week, month=args.month, min_authority=args.min_authority, view_id=args.view_id, allow_auto_refresh=not args.disable_auto_refresh, compile_now=not args.no_compile)
        print(f"[CKR View Register] {result['view']['view_id']} | type={result['view']['view_type']} | " f"path={result['view']['output_path']}")
        if result.get("compiled"):
            print(f"[CKR View Compile] status={result['compiled']['status']} | " f"output={result['compiled'].get('output_path', '')}")
        return True
    if args.command == "ckr-view-list":
        result = handlers.handle_ckr_view_list(conn, view_type=args.view_type, limit=args.limit)
        for item in result:
            print(f"- {item['view_id']} | {item['view_type']} | auto={'yes' if item['allow_auto_refresh'] else 'no'} | " f"compiled={item.get('last_compiled_at', '') or '-'} | {item['output_path']}")
        return True
    if args.command == "ckr-view-refresh":
        result = handlers.handle_ckr_view_refresh(config, view_id=args.view_id, all_stale=args.all_stale, limit=args.limit)
        if str(args.view_id or "").strip():
            print(f"[CKR View Refresh] {result.get('view_id', '')} | status={result.get('status', '?')} | " f"output={result.get('output_path', '')}")
        else:
            print(f"[CKR View Refresh] scanned={result['scanned']} | refreshed={result['refreshed']} | " f"skipped={result['skipped']}")
        return True
    if args.command == "ckr-view-auto-register":
        result = handlers.handle_ckr_view_auto_register(conn, config, topic_limit=args.topic_limit, event_limit=args.event_limit, min_authority=args.min_authority, compile_now=args.compile_now)
        print(f"[CKR View Auto Register] desired={result['desired']} | " f"registered={result['registered']} | updated_existing={result['updated_existing']} | " f"skipped_existing={result['skipped_existing']} | " f"compiled={result['compiled']}")
        return True
    return False
