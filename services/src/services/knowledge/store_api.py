"""Thin services-owned facade over knowledge-base store primitives."""

from __future__ import annotations

from importlib import import_module
from typing import Any


def _store_module():
    return import_module("knowledge_base.store")


def init_db(db_path: str):
    return _store_module().init_db(db_path)


def enqueue_knowledge_inbox_item(conn, item: dict[str, Any]) -> dict[str, Any]:
    return _store_module().enqueue_knowledge_inbox_item(conn, item)


def claim_knowledge_inbox_items(
    conn,
    *,
    stage: str,
    worker_name: str,
    limit: int,
    allowed_lanes: list[str] | tuple[str, ...] | None = None,
    extra_where_sql: str | None = None,
    extra_params: list[Any] | tuple[Any, ...] | None = None,
    max_attempts: int = 0,
):
    return _store_module().claim_knowledge_inbox_items(
        conn,
        stage=stage,
        worker_name=worker_name,
        limit=limit,
        allowed_lanes=allowed_lanes,
        extra_where_sql=extra_where_sql,
        extra_params=extra_params,
        max_attempts=max_attempts,
    )


def mark_knowledge_inbox_extract_done(
    conn,
    *,
    inbox_id: str,
    document_id: str,
    raw_content: str,
    title: str,
    url: str,
    provenance_updates: dict[str, Any] | None = None,
) -> None:
    return _store_module().mark_knowledge_inbox_extract_done(
        conn,
        inbox_id=inbox_id,
        document_id=document_id,
        raw_content=raw_content,
        title=title,
        url=url,
        provenance_updates=provenance_updates,
    )


def mark_knowledge_inbox_triage_done(
    conn,
    *,
    inbox_id: str,
    route_decision: str,
    triage_payload: dict[str, Any],
) -> None:
    return _store_module().mark_knowledge_inbox_triage_done(
        conn,
        inbox_id=inbox_id,
        route_decision=route_decision,
        triage_payload=triage_payload,
    )


def mark_knowledge_inbox_write_done(conn, *, inbox_id: str) -> None:
    return _store_module().mark_knowledge_inbox_write_done(conn, inbox_id=inbox_id)


def mark_knowledge_inbox_failed(
    conn,
    *,
    inbox_id: str,
    stage: str,
    error_message: str,
    retry_after_seconds: int,
    max_attempts: int,
    error_kind: str | None = None,
    provenance_updates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _store_module().mark_knowledge_inbox_failed(
        conn,
        inbox_id=inbox_id,
        stage=stage,
        error_message=error_message,
        retry_after_seconds=retry_after_seconds,
        max_attempts=max_attempts,
        error_kind=error_kind,
        provenance_updates=provenance_updates,
    )


def get_registered_view(conn, view_id: str):
    return _store_module().get_registered_view(conn, view_id)


def list_registered_views(conn, *, limit: int = 50):
    return _store_module().list_registered_views(conn, limit=limit)


def update_registered_view_state(
    conn,
    *,
    view_id: str,
    depends_on: list[str],
    dependency_state: dict[str, Any],
    last_compiled_at: str,
) -> None:
    return _store_module().update_registered_view_state(
        conn,
        view_id=view_id,
        depends_on=depends_on,
        dependency_state=dependency_state,
        last_compiled_at=last_compiled_at,
    )


def list_ckr_review_candidates(conn, *, limit: int, query: str = "", offset: int = 0, sort: str = "newest"):
    return _store_module().list_ckr_review_candidates(conn, limit=limit, query=query, offset=offset, sort=sort)


def list_ckr_review_candidates_v2(
    conn,
    *,
    limit: int = 20,
    offset: int = 0,
    sort: str = "newest",
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
):
    return _store_module().list_ckr_review_candidates_v2(
        conn,
        limit=limit,
        offset=offset,
        sort=sort,
        topic_filter=topic_filter,
        object_type_filter=object_type_filter,
        governance_status_filter=governance_status_filter,
    )


def count_ckr_review_candidates(
    conn,
    *,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
) -> int:
    return _store_module().count_ckr_review_candidates(
        conn,
        topic_filter=topic_filter,
        object_type_filter=object_type_filter,
        governance_status_filter=governance_status_filter,
    )


def list_knowledge_objects(conn, *, limit: int):
    return _store_module().list_knowledge_objects(conn, limit=limit)


def list_knowledge_object_lightweight(
    conn,
    *,
    topic_filter: str = "",
    object_type_filter: str = "",
    governance_status_filter: str = "",
    authority_filter: str = "",
    updated_before: str = "",
    updated_after: str = "",
    limit: int = 100,
    offset: int = 0,
):
    return _store_module().list_knowledge_object_lightweight(
        conn,
        topic_filter=topic_filter,
        object_type_filter=object_type_filter,
        governance_status_filter=governance_status_filter,
        authority_filter=authority_filter,
        updated_before=updated_before,
        updated_after=updated_after,
        limit=limit,
        offset=offset,
    )


def list_knowledge_feedback(conn, *, knowledge_id: str, limit: int, source_run_id: str = ""):
    return _store_module().list_knowledge_feedback(conn, knowledge_id=knowledge_id, limit=limit, source_run_id=source_run_id)


def record_knowledge_feedback(
    conn,
    *,
    knowledge_id: str,
    feedback_type: str,
    feedback_text: str,
    created_by: str,
    source_run_id: str | None = None,
    now=None,
):
    return _store_module().record_knowledge_feedback(
        conn,
        knowledge_id=knowledge_id,
        feedback_type=feedback_type,
        feedback_text=feedback_text,
        created_by=created_by,
        source_run_id=source_run_id,
        now=now,
    )


def list_knowledge_inbox_dead_letters(
    conn,
    *,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
    limit: int = 50,
    offset: int = 0,
):
    return _store_module().list_knowledge_inbox_dead_letters(
        conn,
        lane_filter=lane_filter,
        failure_stage_filter=failure_stage_filter,
        limit=limit,
        offset=offset,
    )


def count_knowledge_inbox_dead_letters(
    conn,
    *,
    lane_filter: str = "routine",
    failure_stage_filter: str = "",
) -> int:
    return _store_module().count_knowledge_inbox_dead_letters(
        conn,
        lane_filter=lane_filter,
        failure_stage_filter=failure_stage_filter,
    )


def get_knowledge_object(conn, knowledge_id: str):
    return _store_module().get_knowledge_object(conn, knowledge_id)


def upsert_knowledge_object(conn, **kwargs):
    return _store_module().upsert_knowledge_object(conn, **kwargs)


def get_knowledge_inbox_item(conn, inbox_id: str):
    return _store_module().get_knowledge_inbox_item(conn, inbox_id)


def patch_knowledge_inbox_provenance(
    conn,
    *,
    inbox_id: str,
    provenance_updates: dict[str, Any],
) -> bool:
    return _store_module().patch_knowledge_inbox_provenance(
        conn,
        inbox_id=inbox_id,
        provenance_updates=provenance_updates,
    )
