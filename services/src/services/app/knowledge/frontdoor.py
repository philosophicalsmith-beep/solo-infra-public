"""Human-facing read-first frontdoor summary for Hermes knowledge workflows."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3

from services.app.knowledge.governance_status import effective_governance_status
from services.app.knowledge.material_pool_stats import (
    build_knowledge_material_pool_stats,
    empty_knowledge_material_pool_stats,
)
from services.app.knowledge.review_stats import (
    build_knowledge_review_stats,
    empty_knowledge_review_stats,
)
from services.knowledge.runtime import open_existing_knowledge_db
from services.knowledge.store_api import (
    get_registered_view,
    list_ckr_review_candidates,
    list_ckr_review_candidates_v2,
    count_ckr_review_candidates as count_review_candidates,
    list_knowledge_feedback,
    list_knowledge_objects,
    list_registered_views,
)


DEFAULT_REVIEW_QUEUE_LIMIT = 20
MAX_REVIEW_QUEUE_LIMIT = 100


def list_knowledge_review_queue(
    *,
    runtime_config: dict,
    limit: int = DEFAULT_REVIEW_QUEUE_LIMIT,
    offset: int = 0,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "under_review",
    now: datetime | None = None,
) -> dict:
    """返回可分页、可筛选的知识 review queue。

    这是 L0 只读工具，不修改任何 DB 状态，不触发 triage/write/index refresh。
    """
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""

    normalized_limit = min(max(int(limit or DEFAULT_REVIEW_QUEUE_LIMIT), 1), MAX_REVIEW_QUEUE_LIMIT)
    normalized_offset = max(int(offset or 0), 0)
    normalized_topic = str(topic_filter or "").strip()
    normalized_object_type = str(object_type_filter or "").strip()
    normalized_gov_status = str(governance_status_filter or "under_review").strip()

    base_payload = {
        "status": "ok",
        "surface": "knowledge_review_queue_list",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "limit": normalized_limit,
        "offset": normalized_offset,
        "topic_filter": normalized_topic,
        "object_type_filter": normalized_object_type,
        "governance_status_filter": normalized_gov_status,
    }

    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            **base_payload,
            "status": "degraded",
            "reason": "knowledge_base_not_initialized",
            "total_count": 0,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }

    try:
        with _open_db(normalized_db_path) as conn:
            total_count = count_review_candidates(
                conn,
                topic_filter=normalized_topic,
                object_type_filter=normalized_object_type,
                governance_status_filter=normalized_gov_status,
            )
            raw_items = list_ckr_review_candidates_v2(
                conn,
                limit=normalized_limit,
                offset=normalized_offset,
                sort="newest",
                topic_filter=normalized_topic,
                object_type_filter=normalized_object_type,
                governance_status_filter=normalized_gov_status,
            )
            items = [
                _build_review_queue_list_item(conn, item)
                for item in (raw_items or [])
            ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            **base_payload,
            "status": "degraded",
            "reason": "knowledge_schema_not_ready",
            "total_count": 0,
            "next_offset": None,
            "has_more": False,
            "items": [],
        }

    next_offset = normalized_offset + len(items) if normalized_offset + len(items) < total_count else None
    has_more = next_offset is not None
    offset_out_of_range = total_count > 0 and normalized_offset >= total_count
    last_page_offset = ((total_count - 1) // normalized_limit) * normalized_limit if total_count > 0 else 0

    return {
        **base_payload,
        "total_count": total_count,
        "next_offset": next_offset,
        "has_more": has_more,
        "pagination_state": "offset_out_of_range" if offset_out_of_range else "ok",
        "suggested_offset": 0 if offset_out_of_range else None,
        "last_page_offset": last_page_offset if offset_out_of_range else None,
        "should_reset_offset": offset_out_of_range,
        "items": items,
    }


def _build_review_queue_list_item(conn: sqlite3.Connection, item: dict) -> dict:
    knowledge_id = str(item.get("id", "") or "").strip()
    source_refs = list(item.get("source_refs", []) or [])
    canonical_text = str(item.get("canonical_text", "") or "")
    summary_excerpt = " ".join(canonical_text.split())[:280]
    return {
        "knowledge_id": knowledge_id,
        "title": str(item.get("title", "") or "").strip(),
        "object_type": str(item.get("object_type", "") or "").strip(),
        "primary_topic": str(item.get("primary_topic", "") or "").strip(),
        "governance_status": effective_governance_status(item),
        "authority_level": str(item.get("authority_level", "") or "").strip(),
        "confidence": str(item.get("confidence", "") or "").strip(),
        "updated_at": str(item.get("updated_at", "") or "").strip(),
        "source_ref_count": len(source_refs),
        "summary_excerpt": summary_excerpt,
        "index_sync_status": str(item.get("index_sync_status", "") or "").strip() or "pending",
    }


def build_knowledge_frontdoor(
    *,
    runtime_config: dict,
    limit: int = 5,
    query: str = "",
    page: int = 1,
    sort: str = "newest",
    now: datetime | None = None,
    include_summary: bool = True,
    include_review_queue: bool = True,
    include_recent_objects: bool = True,
    include_material_pool: bool = True,
    include_recommended_actions: bool = True,
) -> dict:
    """Build one human-readable knowledge frontdoor payload for Hermes."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    capture_surfaces = _build_capture_surfaces(knowledge_base_config)
    normalized_limit = max(int(limit or 5), 1)
    normalized_page = max(int(page or 1), 1)
    normalized_query = str(query or "").strip()
    normalized_sort = str(sort or "newest").strip() or "newest"
    offset = (normalized_page - 1) * normalized_limit
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""
    need_review_stats = bool(include_summary or include_review_queue or include_recent_objects)

    if not normalized_db_path or not Path(normalized_db_path).exists():
        review_stats = empty_knowledge_review_stats(now=current)
        return {
            "status": "degraded",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": (
                _build_summary(review_stats=review_stats, capture_surfaces=capture_surfaces, recent_object_count=0)
                if include_summary
                else {}
            ),
            "review_queue": (
                {"summary": _build_review_queue_summary(review_stats=review_stats), "items": []}
                if include_review_queue
                else {"summary": {}, "items": []}
            ),
            "recent_objects": (
                {"summary": _build_recent_object_summary(review_stats=review_stats), "items": []}
                if include_recent_objects
                else {"summary": {}, "items": []}
            ),
            "material_pool": empty_knowledge_material_pool_stats(now=current) if include_material_pool else {"summary": {}, "labels": {}},
            "capture_surfaces": capture_surfaces,
            "recommended_actions": (
                _build_recommended_actions(review_queue=[], recent_objects=[], capture_surfaces=capture_surfaces)
                if include_recommended_actions
                else []
            ),
        }

    try:
        with _open_db(normalized_db_path) as conn:
            review_stats = build_knowledge_review_stats(conn, now=current) if need_review_stats else empty_knowledge_review_stats(now=current)
            review_candidates = (
                list_ckr_review_candidates(
                    conn,
                    limit=normalized_limit * 4,
                    query=normalized_query,
                    offset=offset,
                    sort=normalized_sort,
                )
                if include_review_queue
                else []
            )
            recent_objects_raw = list_knowledge_objects(conn, limit=normalized_limit) if include_recent_objects else []
            review_queue = (
                _dedupe_review_queue_items([
                    _build_review_queue_item(conn, item)
                    for item in list(review_candidates or [])
                ])[:normalized_limit]
                if include_review_queue
                else []
            )
            recent_objects = (
                [
                    _build_recent_object_item(conn, item)
                    for item in list(recent_objects_raw or [])
                ]
                if include_recent_objects
                else []
            )
            material_pool = build_knowledge_material_pool_stats(conn, now=current) if include_material_pool else {"summary": {}, "labels": {}}
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        review_stats = empty_knowledge_review_stats(now=current)
        return {
            "status": "degraded",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "summary": (
                _build_summary(review_stats=review_stats, capture_surfaces=capture_surfaces, recent_object_count=0)
                if include_summary
                else {}
            ),
            "review_queue": (
                {"summary": _build_review_queue_summary(review_stats=review_stats), "items": []}
                if include_review_queue
                else {"summary": {}, "items": []}
            ),
            "recent_objects": (
                {"summary": _build_recent_object_summary(review_stats=review_stats), "items": []}
                if include_recent_objects
                else {"summary": {}, "items": []}
            ),
            "material_pool": empty_knowledge_material_pool_stats(now=current) if include_material_pool else {"summary": {}, "labels": {}},
            "capture_surfaces": capture_surfaces,
            "recommended_actions": (
                _build_recommended_actions(review_queue=[], recent_objects=[], capture_surfaces=capture_surfaces)
                if include_recommended_actions
                else []
            ),
        }

    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "summary": (
            _build_summary(
                review_stats=review_stats,
                capture_surfaces=capture_surfaces,
                recent_object_count=len(recent_objects),
            )
            if include_summary
            else {}
        ),
        "review_queue": {
            "summary": _build_review_queue_summary(
                review_stats=review_stats,
                item_count=len(review_queue),
                query=normalized_query,
                page=normalized_page,
                sort=normalized_sort,
                limit=normalized_limit,
            ),
            "items": review_queue,
        } if include_review_queue else {"summary": {}, "items": []},
        "recent_objects": {
            "summary": _build_recent_object_summary(
                review_stats=review_stats,
                item_count=len(recent_objects),
            ),
            "items": recent_objects,
        } if include_recent_objects else {"summary": {}, "items": []},
        "material_pool": material_pool,
        "capture_surfaces": capture_surfaces,
        "recommended_actions": (
            _build_recommended_actions(
                review_queue=review_queue,
                recent_objects=recent_objects,
                capture_surfaces=capture_surfaces,
            )
            if include_recommended_actions
            else []
        ),
    }


def build_knowledge_frontdoor_bundle(
    *,
    runtime_config: dict,
    limit: int = 5,
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""
    if not normalized_db_path or not Path(normalized_db_path).exists():
        material_pool_empty = empty_knowledge_material_pool_stats(now=current)
        _attach_material_pool_hints(material_pool_empty)
        return {
            "status": "degraded",
            "surface": "knowledge_frontdoor",
            "write_mode": "read_only",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": _empty_frontdoor_summary("unavailable"),
            "pipeline_status": _empty_pipeline_status(),
            "governance_distribution": _empty_governance_distribution(),
            "processing_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "latest_knowledge_objects": [],
            "review_queue": {"summary": {}, "items": []},
            "material_pool": material_pool_empty,
            "recent_objects": {"summary": {}, "items": []},
            "search_availability": {"status": "unavailable", "reason": "knowledge_base_not_initialized"},
        }

    try:
        with _open_db(normalized_db_path) as conn:
            pipeline_status = _build_knowledge_pipeline_status(conn)
            governance_distribution = _build_knowledge_governance_distribution(conn)
            object_total_count = int(conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] or 0)
            latest_knowledge_objects = [
                {
                    "knowledge_id": str(item.get("id", "") or "").strip(),
                    "title": str(item.get("title", "") or "").strip(),
                    "governance_status": effective_governance_status(item),
                    "index_sync_status": str(item.get("index_sync_status", "") or "").strip() or "pending",
                    "updated_at": str(item.get("updated_at", "") or "").strip(),
                }
                for item in list_knowledge_objects(conn, limit=max(int(limit or 5), 1))
            ]
            review_stats = build_knowledge_review_stats(conn, now=current)
            review_candidates = list_ckr_review_candidates(
                conn,
                limit=max(int(limit or 5), 1) * 4,
                sort="priority",
            )
            review_queue = _dedupe_review_queue_items([
                _build_review_queue_item(conn, item)
                for item in list(review_candidates or [])
            ])[: max(int(limit or 5), 1)]
            recent_objects = [
                _build_recent_object_item(conn, item)
                for item in list_knowledge_objects(conn, limit=max(int(limit or 5), 1))
            ]
            material_pool = build_knowledge_material_pool_stats(conn, now=current)
            processing_backlog = _build_processing_backlog(conn)
            search_availability = _build_search_availability(conn)
            _attach_material_pool_hints(material_pool)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        material_pool_empty = empty_knowledge_material_pool_stats(now=current)
        _attach_material_pool_hints(material_pool_empty)
        return {
            "status": "degraded",
            "surface": "knowledge_frontdoor",
            "write_mode": "read_only",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "summary": _empty_frontdoor_summary("unavailable"),
            "pipeline_status": _empty_pipeline_status(),
            "governance_distribution": _empty_governance_distribution(),
            "processing_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
            "latest_knowledge_objects": [],
            "review_queue": {"summary": {}, "items": []},
            "material_pool": material_pool_empty,
            "recent_objects": {"summary": {}, "items": []},
            "search_availability": {"status": "unavailable", "reason": "knowledge_schema_not_ready"},
        }

    pipeline_status["governance"] = {"candidate_count": int(governance_distribution["candidate"])}
    pipeline_status["ko"] = {"object_count": object_total_count}
    pipeline_status["search"] = {"available": search_availability["status"] == "available"}
    summary = _build_frontdoor_summary(
        object_total_count=object_total_count,
        governance_distribution=governance_distribution,
        processing_backlog=processing_backlog,
        pipeline_status=pipeline_status,
        search_availability=search_availability,
    )
    return {
        "status": "ok",
        "surface": "knowledge_frontdoor",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "summary": summary,
        "pipeline_status": pipeline_status,
        "governance_distribution": governance_distribution,
        "processing_backlog": processing_backlog,
        "latest_knowledge_objects": latest_knowledge_objects,
        "review_queue": {
            "summary": _build_review_queue_summary(
                review_stats=review_stats,
                item_count=len(review_queue),
                limit=max(int(limit or 5), 1),
                sort="priority",
            ),
            "items": review_queue,
            "pagination_hint": {
                "review_queue_total_count": int(review_stats.get("review_under_review_total", 0)),
                "has_more": int(review_stats.get("review_under_review_total", 0)) > len(review_queue),
                "suggested_tool": "knowledge_review_queue_list",
                "suggested_usage": "使用 knowledge_review_queue_list 对 under_review 队列做分页遍历和按 topic/object_type/governance_status 筛选。",
            },
        },
        "material_pool": material_pool,
        "recent_objects": {
            "summary": _build_recent_object_summary(
                review_stats=review_stats,
                item_count=len(recent_objects),
            ),
            "items": recent_objects,
        },
        "search_availability": search_availability,
    }


def build_knowledge_views_bundle(
    *,
    runtime_config: dict,
    view_id: str = "",
    limit: int = 20,
    content_char_limit: int = 1200,
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    knowledge_base_config = dict((runtime_config or {}).get("knowledge_base", {}) or {})
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "degraded",
            "surface": "knowledge_views",
            "write_mode": "read_only",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "registered_views": [],
            "view": {},
        }
    normalized_view_id = str(view_id or "").strip()
    normalized_limit = max(int(limit or 20), 1)
    try:
        with open_existing_knowledge_db(normalized_db_path) as conn:
            if normalized_view_id:
                view = get_registered_view(conn, normalized_view_id)
                return {
                    "status": "ok" if view is not None else "missing",
                    "surface": "knowledge_views",
                    "write_mode": "read_only",
                    "generated_at": current.isoformat(),
                    "registered_views": [],
                    "view": {} if view is None else _build_knowledge_view_item(view, include_content=True, content_char_limit=content_char_limit),
                }
            views = list_registered_views(conn, limit=normalized_limit)
            return {
                "status": "ok",
                "surface": "knowledge_views",
                "write_mode": "read_only",
                "generated_at": current.isoformat(),
                "registered_views": [
                    _build_knowledge_view_item(item, include_content=False, content_char_limit=content_char_limit)
                    for item in list(views or [])
                ],
                "view": {},
            }
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "surface": "knowledge_views",
            "write_mode": "read_only",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "registered_views": [],
            "view": {},
        }


def _build_knowledge_view_item(view: dict, *, include_content: bool, content_char_limit: int) -> dict:
    output_path = str(view.get("output_path") or "").strip()
    content_summary = ""
    content_available = False
    if output_path:
        try:
            path = Path(output_path).expanduser()
            if path.exists() and path.is_file():
                content_available = True
                if include_content:
                    content_summary = " ".join(path.read_text(encoding="utf-8").split())[: max(int(content_char_limit or 1200), 1)]
        except OSError:
            content_available = False
    return {
        "view_id": str(view.get("view_id") or ""),
        "view_type": str(view.get("view_type") or ""),
        "title": _derive_view_title(view),
        "output_path": output_path,
        "last_compiled_at": str(view.get("last_compiled_at") or ""),
        "created_at": str(view.get("created_at") or ""),
        "allow_auto_refresh": bool(view.get("allow_auto_refresh")),
        "generation_params": dict(view.get("generation_params") or {}),
        "source_metadata": {
            "depends_on": list(view.get("depends_on") or []),
            "dependency_state": dict(view.get("dependency_state") or {}),
            "content_available": content_available,
        },
        **({"content_summary": content_summary} if include_content else {}),
    }


def _derive_view_title(view: dict) -> str:
    params = dict(view.get("generation_params") or {})
    return (
        str(params.get("title") or "").strip()
        or str(params.get("topic") or "").strip()
        or str(params.get("knowledge_id") or "").strip()
        or str(view.get("view_id") or "").strip()
    )


def build_knowledge_maintenance_candidates_bundle(
    *,
    runtime_config: dict,
    limit: int = 5,
    now: datetime | None = None,
) -> dict:
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    config = dict(runtime_config or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    raw_db_path = str(knowledge_base_config.get("db_path", "") or "").strip()
    normalized_db_path = str(Path(raw_db_path).expanduser()).strip() if raw_db_path else ""
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return _build_knowledge_maintenance_unavailable(
            status="unavailable",
            reason="knowledge_base_not_initialized",
            generated_at=current.isoformat(),
        )
    try:
        with _open_db(normalized_db_path) as conn:
            governance_distribution = _build_knowledge_governance_distribution(conn)
            review_candidates = list_ckr_review_candidates(
                conn,
                limit=max(int(limit or 5), 1) * 4,
                sort="priority",
            )
            recent_objects = list_knowledge_objects(conn, limit=max(int(limit or 5), 1) * 8)
            processing_backlog = _build_processing_backlog(conn)
            pipeline_status = _build_knowledge_pipeline_status(conn)
            search_health = _build_search_availability(conn)
            registered_views = list_registered_views(conn, limit=max(int(limit or 5), 1) * 2)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return _build_knowledge_maintenance_unavailable(
            status="degraded",
            reason="knowledge_schema_not_ready",
            generated_at=current.isoformat(),
        )
    normalized_limit = max(int(limit or 5), 1)
    governance_candidates = [
        _build_knowledge_candidate_item(item)
        for item in recent_objects
        if effective_governance_status(item) in {"candidate", "under_review"}
    ][:normalized_limit]
    promotable_candidates = [
        _build_knowledge_candidate_item(item)
        for item in review_candidates
        if str(item.get("recommended_decision") or "") == "promote"
    ][:normalized_limit]
    hold_candidates = [
        _build_knowledge_candidate_item(item)
        for item in recent_objects
        if effective_governance_status(item) in {"under_review", "held"}
        or str(item.get("recommended_decision") or "") == "review"
    ][:normalized_limit]
    reject_candidates = [
        _build_knowledge_candidate_item(item)
        for item in recent_objects
        if effective_governance_status(item) == "rejected"
    ][:normalized_limit]
    index_health = _build_knowledge_index_health(pipeline_status)
    wiki_health = _build_knowledge_wiki_health(registered_views=registered_views, pipeline_status=pipeline_status)
    recommended_actions = _build_knowledge_maintenance_recommended_actions(
        governance_candidates=governance_candidates,
        promotable_candidates=promotable_candidates,
        hold_candidates=hold_candidates,
        reject_candidates=reject_candidates,
        processing_backlog=processing_backlog,
        index_health=index_health,
        wiki_health=wiki_health,
        search_health=search_health,
    )
    return {
        "status": "ok",
        "surface": "knowledge_maintenance_candidates",
        "write_mode": "read_only",
        "generated_at": current.isoformat(),
        "summary": {
            "candidate_count": int(governance_distribution.get("candidate") or 0),
            "under_review_count": int(governance_distribution.get("under_review") or 0),
            "promotable_count": len(promotable_candidates),
            "hold_count": len(hold_candidates),
            "reject_count": int(governance_distribution.get("rejected") or 0),
            "pending_backlog_count": int(processing_backlog.get("pending_count") or 0),
            "index_pending_count": int((pipeline_status.get("index") or {}).get("pending_count") or 0),
        },
        "candidate_knowledge_objects": governance_candidates,
        "promotable_candidates": promotable_candidates,
        "hold_candidates": hold_candidates,
        "reject_candidates": reject_candidates,
        "ckr_merge_candidates": {
            "status": "hint",
            "tool_name": "ckr_merge_health_check",
            "message": "需要检查 CKR 合并候选时，请使用独立 merge health check 工具。",
        },
        "processing_backlog": processing_backlog,
        "search_health": search_health,
        "wiki_health": wiki_health,
        "index_health": index_health,
        "recommended_actions": recommended_actions,
    }


def _build_review_queue_item(conn: sqlite3.Connection, item: dict) -> dict:
    knowledge_id = str(item.get("id", "") or "").strip()
    feedback_items = list(list_knowledge_feedback(conn, knowledge_id=knowledge_id, limit=2) or []) if knowledge_id else []
    normalized_decision = str(item.get("recommended_decision", "") or "").strip() or "promote"
    governance_status = effective_governance_status(item)
    index_sync_status = str(item.get("index_sync_status", "") or "").strip() or "pending"
    summary_preview = " ".join(str(item.get("canonical_text", "") or "").split())
    return {
        "knowledge_id": knowledge_id,
        "title": str(item.get("title", "") or "").strip(),
        "object_type": str(item.get("object_type", "") or "").strip(),
        "authority_level": str(item.get("authority_level", "") or "").strip(),
        "status": str(item.get("status", "") or "").strip(),
        "governance_status": governance_status,
        "index_sync_status": index_sync_status,
        "primary_topic": str(item.get("primary_topic", "") or "").strip(),
        "updated_at": str(item.get("updated_at", "") or "").strip(),
        "summary_preview": summary_preview[:220],
        "recommended_decision": normalized_decision,
        "feedback_count": len(feedback_items),
        "feedback_preview": [
            {
                "feedback_type": str(feedback.get("feedback_type", "") or "").strip(),
                "feedback_text": str(feedback.get("feedback_text", "") or "").strip(),
                "created_by": str(feedback.get("created_by", "") or "").strip(),
                "created_at": str(feedback.get("created_at", "") or "").strip(),
            }
            for feedback in feedback_items
        ],
        "review_cli_command": (
            f"uv run kb ckr-review --knowledge-id {knowledge_id} --decision {normalized_decision} "
            "--reviewed-by <operator> --review-note \"<note>\""
        ),
        "feedback_cli_command": (
            f"uv run kb ckr-feedback --knowledge-id {knowledge_id} --feedback-type <type> "
            "--feedback-text \"<text>\" --created-by <operator>"
        ),
        "duplicate_count": 1,
        "duplicate_knowledge_ids": [knowledge_id] if knowledge_id else [],
    }


def _build_knowledge_pipeline_status(conn: sqlite3.Connection) -> dict:
    inbox_counts = conn.execute(
        """
        SELECT
            COUNT(*),
            SUM(CASE WHEN extract_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN extract_status = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN triage_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN triage_status = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN write_status = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN write_status = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN write_status = 'dead_letter' THEN 1 ELSE 0 END)
        FROM knowledge_inbox
        """
    ).fetchone()
    index_counts = conn.execute(
        """
        SELECT
            SUM(CASE WHEN COALESCE(index_sync_status, 'pending') = 'pending' THEN 1 ELSE 0 END),
            SUM(CASE WHEN COALESCE(index_sync_status, 'pending') = 'failed' THEN 1 ELSE 0 END),
            SUM(CASE WHEN COALESCE(index_sync_status, 'pending') = 'synced' THEN 1 ELSE 0 END)
        FROM knowledge_objects
        """
    ).fetchone()
    wiki_pending = conn.execute(
        """
        SELECT COUNT(*)
        FROM knowledge_inbox
        WHERE route_decision = 'wiki' AND COALESCE(write_status, 'pending') = 'pending'
        """
    ).fetchone()[0]
    return {
        "inbox": {"received_count": int((inbox_counts or [0])[0] or 0)},
        "extract": {
            "pending_count": int((inbox_counts or [0] * 8)[1] or 0),
            "failed_count": int((inbox_counts or [0] * 8)[2] or 0),
        },
        "triage": {
            "pending_count": int((inbox_counts or [0] * 8)[3] or 0),
            "failed_count": int((inbox_counts or [0] * 8)[4] or 0),
        },
        "write": {
            "pending_count": int((inbox_counts or [0] * 8)[5] or 0),
            "failed_count": int((inbox_counts or [0] * 8)[6] or 0),
            "dead_letter_count": int((inbox_counts or [0] * 8)[7] or 0),
        },
        "index": {
            "pending_count": int((index_counts or [0, 0, 0])[0] or 0),
            "failed_count": int((index_counts or [0, 0, 0])[1] or 0),
            "synced_count": int((index_counts or [0, 0, 0])[2] or 0),
        },
        "wiki": {
            "pending_count": int(wiki_pending or 0),
        },
        "ko": {"object_count": 0},
        "governance": {"candidate_count": 0},
        "search": {"available": False},
    }


def _build_knowledge_governance_distribution(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT COALESCE(governance_status, ''), COUNT(*)
        FROM knowledge_objects
        GROUP BY COALESCE(governance_status, '')
        """
    ).fetchall()
    distribution = _empty_governance_distribution()
    for status, count in rows:
        normalized = effective_governance_status({"governance_status": status})
        distribution[normalized] = distribution.get(normalized, 0) + int(count or 0)
    return distribution


def _build_search_availability(conn: sqlite3.Connection) -> dict:
    tables = {
        str(row[0] or "")
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "knowledge_objects" in tables:
        return {"status": "available"}
    return {"status": "unavailable", "reason": "knowledge_objects_missing"}


def _build_processing_backlog(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            COUNT(*),
            SUM(
                CASE
                    WHEN extract_status = 'failed'
                      OR triage_status = 'failed'
                      OR write_status IN ('failed', 'dead_letter')
                    THEN 1 ELSE 0
                END
            ),
            SUM(CASE WHEN write_status = 'dead_letter' THEN 1 ELSE 0 END)
        FROM knowledge_inbox
        WHERE extract_status <> 'done'
           OR triage_status <> 'done'
           OR write_status <> 'done'
        """
    ).fetchone()
    return {
        "pending_count": int((row or [0, 0, 0])[0] or 0),
        "failed_count": int((row or [0, 0, 0])[1] or 0),
        "dead_letter_count": int((row or [0, 0, 0])[2] or 0),
    }


def _build_frontdoor_summary(
    *,
    object_total_count: int,
    governance_distribution: dict[str, int],
    processing_backlog: dict[str, int],
    pipeline_status: dict,
    search_availability: dict,
) -> dict[str, int | str]:
    index_status = dict(pipeline_status.get("index", {}) or {})
    return {
        "object_count": int(object_total_count or 0),
        "candidate_count": int(governance_distribution.get("candidate") or 0),
        "under_review_count": int(governance_distribution.get("under_review") or 0),
        "promoted_count": int(governance_distribution.get("promoted") or 0),
        "held_count": int(governance_distribution.get("held") or 0),
        "rejected_count": int(governance_distribution.get("rejected") or 0),
        "processing_pending_count": int(processing_backlog.get("pending_count") or 0),
        "processing_failed_count": int(processing_backlog.get("failed_count") or 0),
        "dead_letter_count": int(processing_backlog.get("dead_letter_count") or 0),
        "index_pending_count": int(index_status.get("pending_count") or 0),
        "index_failed_count": int(index_status.get("failed_count") or 0),
        "index_synced_count": int(index_status.get("synced_count") or 0),
        "search_status": str(search_availability.get("status") or "unavailable"),
    }


def _empty_frontdoor_summary(search_status: str = "unavailable") -> dict[str, int | str]:
    return {
        "object_count": 0,
        "candidate_count": 0,
        "under_review_count": 0,
        "promoted_count": 0,
        "held_count": 0,
        "rejected_count": 0,
        "processing_pending_count": 0,
        "processing_failed_count": 0,
        "dead_letter_count": 0,
        "index_pending_count": 0,
        "index_failed_count": 0,
        "index_synced_count": 0,
        "search_status": search_status,
    }


def _empty_pipeline_status() -> dict:
    return {
        "inbox": {"received_count": 0},
        "extract": {"pending_count": 0, "failed_count": 0},
        "triage": {"pending_count": 0, "failed_count": 0},
        "write": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
        "index": {"pending_count": 0, "failed_count": 0, "synced_count": 0},
        "ko": {"object_count": 0},
        "governance": {"candidate_count": 0},
        "wiki": {"pending_count": 0},
        "search": {"available": False},
    }


def _empty_governance_distribution() -> dict[str, int]:
    return {
        "candidate": 0,
        "under_review": 0,
        "promoted": 0,
        "held": 0,
        "rejected": 0,
    }


def _build_recent_object_item(conn: sqlite3.Connection, item: dict) -> dict:
    knowledge_id = str(item.get("id", "") or "").strip()
    feedback_count = len(list_knowledge_feedback(conn, knowledge_id=knowledge_id, limit=1) or []) if knowledge_id else 0
    summary_preview = " ".join(str(item.get("canonical_text", "") or "").split())
    return {
        "knowledge_id": knowledge_id,
        "title": str(item.get("title", "") or "").strip(),
        "object_type": str(item.get("object_type", "") or "").strip(),
        "authority_level": str(item.get("authority_level", "") or "").strip(),
        "status": str(item.get("status", "") or "").strip(),
        "governance_status": effective_governance_status(item),
        "index_sync_status": str(item.get("index_sync_status", "") or "").strip() or "pending",
        "primary_topic": str(item.get("primary_topic", "") or "").strip(),
        "updated_at": str(item.get("updated_at", "") or "").strip(),
        "summary_preview": summary_preview[:220],
        "source_ref_count": len(list(item.get("source_refs", []) or [])),
        "feedback_count": feedback_count,
    }


def _build_knowledge_maintenance_unavailable(
    *,
    status: str,
    reason: str,
    generated_at: str,
) -> dict:
    return {
        "status": status,
        "reason": reason,
        "surface": "knowledge_maintenance_candidates",
        "write_mode": "read_only",
        "generated_at": generated_at,
        "summary": {
            "candidate_count": 0,
            "under_review_count": 0,
            "promotable_count": 0,
            "hold_count": 0,
            "reject_count": 0,
            "pending_backlog_count": 0,
            "index_pending_count": 0,
        },
        "candidate_knowledge_objects": [],
        "promotable_candidates": [],
        "hold_candidates": [],
        "reject_candidates": [],
        "ckr_merge_candidates": {
            "status": "unavailable",
            "tool_name": "ckr_merge_health_check",
            "message": "",
        },
        "processing_backlog": {"pending_count": 0, "failed_count": 0, "dead_letter_count": 0},
        "search_health": {"status": "unavailable", "reason": reason},
        "wiki_health": {"status": "unavailable", "registered_view_count": 0, "pending_count": 0},
        "index_health": {"status": "unavailable", "pending_count": 0, "failed_count": 0, "synced_count": 0},
        "recommended_actions": [],
    }


def _build_knowledge_candidate_item(item: dict) -> dict:
    return {
        "knowledge_id": str(item.get("id", "") or "").strip(),
        "title": str(item.get("title", "") or "").strip(),
        "object_type": str(item.get("object_type", "") or "").strip(),
        "authority_level": str(item.get("authority_level", "") or "").strip(),
        "governance_status": effective_governance_status(item),
        "recommended_decision": str(item.get("recommended_decision", "") or "").strip(),
        "index_sync_status": str(item.get("index_sync_status", "") or "").strip() or "pending",
        "updated_at": str(item.get("updated_at", "") or "").strip(),
    }


def _build_knowledge_index_health(pipeline_status: dict) -> dict:
    index_status = dict(pipeline_status.get("index") or {})
    failed_count = int(index_status.get("failed_count") or 0)
    pending_count = int(index_status.get("pending_count") or 0)
    synced_count = int(index_status.get("synced_count") or 0)
    if failed_count > 0:
        status = "attention"
    elif pending_count > 0:
        status = "pending"
    else:
        status = "healthy"
    return {
        "status": status,
        "pending_count": pending_count,
        "failed_count": failed_count,
        "synced_count": synced_count,
    }


def _build_knowledge_wiki_health(*, registered_views: list[dict], pipeline_status: dict) -> dict:
    pending_count = int(((pipeline_status.get("wiki") or {}).get("pending_count") or 0))
    compiled_count = sum(1 for item in registered_views if str(item.get("last_compiled_at") or "").strip())
    if pending_count > 0:
        status = "pending"
    elif registered_views:
        status = "healthy"
    else:
        status = "attention"
    return {
        "status": status,
        "registered_view_count": len(list(registered_views or [])),
        "compiled_view_count": compiled_count,
        "pending_count": pending_count,
    }


def _build_knowledge_maintenance_recommended_actions(
    *,
    governance_candidates: list[dict],
    promotable_candidates: list[dict],
    hold_candidates: list[dict],
    reject_candidates: list[dict],
    processing_backlog: dict[str, int],
    index_health: dict,
    wiki_health: dict,
    search_health: dict,
) -> list[dict]:
    actions: list[dict] = []
    if promotable_candidates:
        actions.append(
            {
                "action_name": "review_promotable_knowledge_objects",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"promotable_candidates={len(promotable_candidates)}",
            }
        )
    if hold_candidates:
        actions.append(
            {
                "action_name": "review_held_or_under_review_objects",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"hold_candidates={len(hold_candidates)}",
            }
        )
    if reject_candidates:
        actions.append(
            {
                "action_name": "inspect_rejected_candidates",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"reject_candidates={len(reject_candidates)}",
            }
        )
    if int(processing_backlog.get("pending_count") or 0) > 0:
        actions.append(
            {
                "action_name": "inspect_pipeline_backlog",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"pending_backlog_count={int(processing_backlog.get('pending_count') or 0)}",
            }
        )
    if str(index_health.get("status") or "") != "healthy":
        actions.append(
            {
                "action_name": "inspect_index_sync_health",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"index_status={str(index_health.get('status') or 'unknown')}",
            }
        )
    if str(wiki_health.get("status") or "") != "healthy":
        actions.append(
            {
                "action_name": "inspect_wiki_view_health",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"wiki_status={str(wiki_health.get('status') or 'unknown')}",
            }
        )
    if str(search_health.get("status") or "") != "available":
        actions.append(
            {
                "action_name": "inspect_search_health",
                "suggested_tool": "knowledge_maintenance_candidates_bundle",
                "reason": f"search_status={str(search_health.get('status') or 'unknown')}",
            }
        )
    return actions


def _build_summary(
    *,
    review_stats: dict,
    capture_surfaces: list[dict],
    recent_object_count: int = 0,
) -> dict:
    return {
        "pending_review_count": int(review_stats.get("review_pending_total") or 0),
        "review_queue_count": int(review_stats.get("review_pending_total") or 0),
        "recent_object_count": int(recent_object_count or 0),
        "object_total_count": int(
            review_stats.get("object_total")
            or review_stats.get("recent_object_total")
            or 0
        ),
        "formal_object_count": int(review_stats.get("formal_object_total") or 0),
        "candidate_review_count": int(review_stats.get("review_candidate_total") or 0),
        "under_review_count": int(review_stats.get("review_under_review_total") or 0),
        "merge_suggestion_total": int(review_stats.get("merge_suggestion_total") or 0),
        "capture_surface_count": len(capture_surfaces),
        "configured_capture_surface_count": sum(
            1 for item in capture_surfaces if item.get("availability") == "configured"
        ),
        "primary_capture_surface": _pick_primary_capture_surface(capture_surfaces),
        "last_computed_at": str(review_stats.get("last_computed_at") or ""),
    }


def _build_review_queue_summary(
    *,
    review_stats: dict,
    item_count: int = 0,
    query: str = "",
    page: int = 1,
    sort: str = "newest",
    limit: int = 0,
) -> dict:
    return {
        "item_count": int(item_count or 0),
        "total_pending_count": int(review_stats.get("review_pending_total") or 0),
        "candidate_count": int(review_stats.get("review_candidate_total") or 0),
        "under_review_count": int(review_stats.get("review_under_review_total") or 0),
        "query": query,
        "page": max(int(page or 1), 1),
        "sort": sort,
        "limit": max(int(limit or 0), 0),
        "last_computed_at": str(review_stats.get("last_computed_at") or ""),
    }


def _build_recent_object_summary(*, review_stats: dict, item_count: int = 0) -> dict:
    return (
        {
            "item_count": int(item_count or 0),
            "total_count": int(review_stats.get("object_total") or review_stats.get("recent_object_total") or 0),
            "formal_count": int(review_stats.get("formal_object_total") or 0),
            "last_computed_at": str(review_stats.get("last_computed_at") or ""),
        }
    )


def _dedupe_review_queue_items(items: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str], list[dict]] = {}
    ordered_keys: list[tuple[str, str]] = []
    for item in list(items or []):
        title_key = _normalize_review_title(str(item.get("title", "") or ""))
        if not title_key:
            title_key = f"knowledge_id:{str(item.get('knowledge_id', '') or '').strip()}"
        key = (
            str(item.get("object_type", "") or "").strip(),
            title_key,
        )
        if key not in grouped:
            grouped[key] = []
            ordered_keys.append(key)
        grouped[key].append(dict(item))

    deduped: list[dict] = []
    for key in ordered_keys:
        group = grouped[key]
        primary = dict(group[0])
        duplicate_ids = [
            str(item.get("knowledge_id", "") or "").strip()
            for item in group
            if str(item.get("knowledge_id", "") or "").strip()
        ]
        primary["duplicate_count"] = len(group)
        primary["duplicate_knowledge_ids"] = duplicate_ids
        deduped.append(primary)
    return deduped


def _normalize_review_title(value: str) -> str:
    normalized = "".join(ch.lower() for ch in str(value or "").strip() if not ch.isspace())
    return normalized


def _is_pending_review(item: dict) -> bool:
    return effective_governance_status(item) in {"candidate", "under_review"}


def _build_capture_surfaces(knowledge_base_config: dict) -> list[dict]:
    telegram_configured = bool(
        str(knowledge_base_config.get("telegram_bot_token", "") or "").strip()
        and str(knowledge_base_config.get("telegram_chat_id", "") or "").strip()
    )
    surfaces = [
        {
            "surface": "telegram_share",
            "label": "Telegram forward/share",
            "availability": "configured" if telegram_configured else "unconfigured",
            "intake_lane": "source_inbox",
            "handoff_command": "uv run kb knowledge-telegram-poll",
            "handoff_mode": "main_chain",
        },
        _build_path_surface(
            surface="daily_briefing_staging",
            label="Daily briefing staging",
            path=str(knowledge_base_config.get("staging_inbox_path", "") or "").strip(),
            legacy_backfill_command="uv run kb staging-poll --sync-ckr",
        ),
        _build_path_surface(
            surface="topic_research_staging",
            label="Topic research staging",
            path=str(knowledge_base_config.get("topic_research_staging_inbox_path", "") or "").strip(),
            legacy_backfill_command="uv run kb topic-research-staging-poll --sync-ckr",
        ),
        _build_path_surface(
            surface="wiki_staging",
            label="Wiki staging",
            path=str(knowledge_base_config.get("wiki_staging_inbox_path", "") or "").strip(),
            legacy_backfill_command="uv run kb wiki-staging-poll --sync-ckr",
        ),
        _build_path_surface(
            surface="youtube_staging",
            label="YouTube staging",
            path=str(knowledge_base_config.get("youtube_staging_inbox_path", "") or "").strip(),
            handoff_command="uv run kb knowledge-pipeline-run --source youtube",
            handoff_mode="main_chain",
        ),
    ]
    return [item for item in surfaces if str(item.get("availability", "") or "").strip()]


def _build_path_surface(
    *,
    surface: str,
    label: str,
    path: str,
    handoff_command: str = "",
    handoff_mode: str = "legacy_backfill_only",
    legacy_backfill_command: str = "",
) -> dict:
    normalized_path = str(path or "").strip()
    result = {
        "surface": surface,
        "label": label,
        "availability": "configured" if normalized_path else "unconfigured",
        "path": normalized_path,
        "intake_lane": "source_inbox",
        "handoff_command": str(handoff_command or "").strip(),
        "handoff_mode": str(handoff_mode or "legacy_backfill_only").strip(),
    }
    if legacy_backfill_command:
        result["legacy_backfill_command"] = str(legacy_backfill_command or "").strip()
        result["legacy_backfill_warning"] = (
            "legacy_backfill_only: direct CKR sync bypasses knowledge_inbox; do not use as main-chain handoff"
        )
    return result


def _pick_primary_capture_surface(capture_surfaces: list[dict]) -> str:
    preferred_order = (
        "telegram_share",
        "daily_briefing_staging",
        "topic_research_staging",
        "wiki_staging",
        "youtube_staging",
    )
    configured = {
        str(item.get("surface", "") or "").strip(): item
        for item in capture_surfaces
        if item.get("availability") == "configured"
        and str(item.get("handoff_mode", "main_chain") or "").strip() == "main_chain"
        and str(item.get("handoff_command", "") or "").strip()
    }
    for surface in preferred_order:
        if surface in configured:
            return surface
    return ""


def _build_recommended_actions(*, review_queue: list[dict], recent_objects: list[dict], capture_surfaces: list[dict]) -> list[dict]:
    actions: list[dict] = []
    if review_queue:
        actions.append(
            {
                "surface": "review_queue",
                "tool_name": "command_center_bundle",
                "section": "knowledge_frontdoor.review_queue",
                "reason": f"{len(review_queue)} 条知识待人工判断",
            }
        )
    if capture_surfaces:
        primary_capture = _pick_primary_capture_surface(capture_surfaces)
        if primary_capture:
            actions.append(
                {
                    "surface": "capture_surfaces",
                    "tool_name": "command_center_bundle",
                    "section": "knowledge_frontdoor.capture_surfaces",
                    "reason": f"默认 capture 入口是 {primary_capture}",
                }
            )
    if recent_objects:
        actions.append(
            {
                "surface": "recent_objects",
                "tool_name": "private_knowledge_base_search",
                "section": "knowledge_frontdoor.recent_objects",
                "reason": "先查最近沉淀，再决定是否继续治理",
            }
        )
    return actions[:3]


def _attach_material_pool_hints(material_pool: dict) -> None:
    summary = dict(material_pool.get("summary") or {})
    has_routine = int(summary.get("routine_dead_letter") or 0) > 0
    has_interactive = int(summary.get("interactive_dead_letter") or 0) > 0
    has_longform = int(summary.get("longform_dead_letter") or 0) > 0
    total_dead = (
        int(summary.get("routine_dead_letter") or 0)
        + int(summary.get("interactive_dead_letter") or 0)
        + int(summary.get("longform_dead_letter") or 0)
    )
    if total_dead > 0:
        hint_parts = []
        if has_routine:
            hint_parts.append(f"routine_dead_letter={summary['routine_dead_letter']}")
        if has_interactive:
            hint_parts.append(f"interactive_dead_letter={summary['interactive_dead_letter']}")
        if has_longform:
            hint_parts.append(f"longform_dead_letter={summary['longform_dead_letter']}")
        material_pool["dead_letter_hint"] = {
            "suggested_tool": "knowledge_material_pool_dead_letters",
            "suggested_usage": f"使用 knowledge_material_pool_dead_letters 逐条查看死信原因 ({', '.join(hint_parts)})，默认列出 routine lane，可通过 lane_filter=all 查看所有。",
        }


def _open_db(db_path: str) -> sqlite3.Connection:
    return open_existing_knowledge_db(db_path)
