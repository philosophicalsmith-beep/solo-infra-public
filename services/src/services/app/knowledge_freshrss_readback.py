"""FreshRSS readback for durably consumed knowledge inbox items."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from services.app.knowledge_freshrss_adapter import resolve_knowledge_freshrss_config
from services.freshrss.client import get_auth_token
from services.freshrss.marker import mark_article_as_read


def mark_consumed_knowledge_freshrss_items_read(
    *,
    conn,
    inbox_items: list[dict[str, Any]],
    stage: str,
    worker_name: str,
    route_decision: str | None = None,
    now=None,
) -> dict[str, int]:
    candidates = _build_candidates(
        inbox_items=inbox_items,
        route_decision=route_decision,
        stage=stage,
        worker_name=worker_name,
    )
    if not candidates:
        return {"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0}

    config = resolve_knowledge_freshrss_config()
    timestamp = _format_dt(now)
    if not config["base_url"] or not config["user"] or not config["password"]:
        for candidate in candidates:
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="skipped_config",
                marked_read_at="",
                last_error="FRESHRSS_BASE_URL/USER/PASSWORD not set",
                now=timestamp,
            )
        return {
            "candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": 0,
            "skipped_count": len(candidates),
        }

    try:
        token = get_auth_token(config["base_url"], config["user"], config["password"])
    except Exception as exc:  # noqa: BLE001
        error_text = str(exc)
        for candidate in candidates:
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="failed",
                marked_read_at="",
                last_error=error_text,
                now=timestamp,
            )
        return {
            "candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
            "skipped_count": 0,
        }

    marked_count = 0
    failed_count = 0
    skipped_count = 0
    for candidate in candidates:
        existing = _load_consumption_audit(conn=conn, source_item_id=candidate["source_item_id"])
        if str(existing.get("mark_status") or "") == "marked":
            skipped_count += 1
            continue
        try:
            mark_article_as_read(config["base_url"], token, candidate["article_id"])
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="marked",
                marked_read_at=timestamp,
                last_error="",
                now=timestamp,
            )
            marked_count += 1
        except Exception as exc:  # noqa: BLE001
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="failed",
                marked_read_at="",
                last_error=str(exc),
                now=timestamp,
            )
            failed_count += 1
    return {
        "candidate_count": len(candidates),
        "marked_count": marked_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
    }


def retry_failed_knowledge_freshrss_readback(
    *,
    conn,
    limit: int = 50,
    now=None,
) -> dict[str, int | str]:
    candidates = list_failed_knowledge_freshrss_readback(conn, limit=max(1, int(limit)))
    if not candidates:
        return {
            "status": "ok",
            "retry_candidate_count": 0,
            "marked_count": 0,
            "failed_count": 0,
        }

    config = resolve_knowledge_freshrss_config()
    timestamp = _format_dt(now)
    if not config["base_url"] or not config["user"] or not config["password"]:
        for candidate in candidates:
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="failed",
                marked_read_at="",
                last_error="FRESHRSS_BASE_URL/USER/PASSWORD not set",
                now=timestamp,
            )
        return {
            "status": "ok",
            "retry_candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
        }

    try:
        token = get_auth_token(config["base_url"], config["user"], config["password"])
    except Exception as exc:  # noqa: BLE001
        error_text = str(exc)
        for candidate in candidates:
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="failed",
                marked_read_at="",
                last_error=error_text,
                now=timestamp,
            )
        return {
            "status": "ok",
            "retry_candidate_count": len(candidates),
            "marked_count": 0,
            "failed_count": len(candidates),
        }

    marked_count = 0
    failed_count = 0
    for candidate in candidates:
        try:
            mark_article_as_read(config["base_url"], token, str(candidate.get("article_id") or ""))
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="marked",
                marked_read_at=timestamp,
                last_error="",
                now=timestamp,
            )
            marked_count += 1
        except Exception as exc:  # noqa: BLE001
            _upsert_consumption_audit(
                conn=conn,
                candidate=candidate,
                mark_status="failed",
                marked_read_at="",
                last_error=str(exc),
                now=timestamp,
            )
            failed_count += 1
    return {
        "status": "ok",
        "retry_candidate_count": len(candidates),
        "marked_count": marked_count,
        "failed_count": failed_count,
    }


def list_failed_knowledge_freshrss_readback(conn, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT source_item_id, inbox_id, article_id, source_type, title, url, route_decision,
               stage, worker_name, mark_status, marked_read_at, last_error, created_at, updated_at
        FROM knowledge_freshrss_consumption
        WHERE mark_status = 'failed'
        ORDER BY updated_at ASC
        LIMIT ?
        """,
        (max(1, int(limit)),),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def _build_candidates(
    *,
    inbox_items: list[dict[str, Any]],
    route_decision: str | None,
    stage: str,
    worker_name: str,
) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    for item in list(inbox_items or []):
        if str(item.get("source_type") or "").strip() != "freshrss_knowledge":
            continue
        provenance = dict(item.get("provenance") or {})
        raw_payload = dict(item.get("raw_payload") or {})
        article_id = str(
            provenance.get("freshrss_id")
            or raw_payload.get("freshrss_id")
            or item.get("source_item_id")
            or ""
        ).strip()
        source_item_id = str(item.get("source_item_id") or article_id).strip()
        if not article_id or not source_item_id:
            continue
        candidates.append(
            {
                "source_item_id": source_item_id,
                "inbox_id": str(item.get("id") or "").strip(),
                "article_id": article_id,
                "source_type": "freshrss_knowledge",
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or provenance.get("url") or raw_payload.get("url") or "").strip(),
                "route_decision": str(route_decision or item.get("route_decision") or "archive_only").strip() or "archive_only",
                "stage": str(stage or "").strip(),
                "worker_name": str(worker_name or "").strip(),
            }
        )
    return candidates


def _load_consumption_audit(*, conn, source_item_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT source_item_id, inbox_id, article_id, source_type, title, url, route_decision,
               stage, worker_name, mark_status, marked_read_at, last_error, created_at, updated_at
        FROM knowledge_freshrss_consumption
        WHERE source_item_id = ?
        """,
        (str(source_item_id or "").strip(),),
    ).fetchone()
    return _row_to_dict(row) if row is not None else {}


def _upsert_consumption_audit(
    *,
    conn,
    candidate: dict[str, Any],
    mark_status: str,
    marked_read_at: str,
    last_error: str,
    now: str,
) -> None:
    conn.execute(
        """
        INSERT INTO knowledge_freshrss_consumption (
            source_item_id, inbox_id, article_id, source_type, title, url, route_decision,
            stage, worker_name, mark_status, marked_read_at, last_error, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_item_id) DO UPDATE SET
            inbox_id = excluded.inbox_id,
            article_id = excluded.article_id,
            source_type = excluded.source_type,
            title = excluded.title,
            url = excluded.url,
            route_decision = excluded.route_decision,
            stage = excluded.stage,
            worker_name = excluded.worker_name,
            mark_status = excluded.mark_status,
            marked_read_at = excluded.marked_read_at,
            last_error = excluded.last_error,
            updated_at = excluded.updated_at
        """,
        (
            str(candidate.get("source_item_id") or "").strip(),
            str(candidate.get("inbox_id") or "").strip(),
            str(candidate.get("article_id") or "").strip(),
            str(candidate.get("source_type") or "").strip(),
            str(candidate.get("title") or "").strip(),
            str(candidate.get("url") or "").strip(),
            str(candidate.get("route_decision") or "").strip(),
            str(candidate.get("stage") or "").strip(),
            str(candidate.get("worker_name") or "").strip(),
            str(mark_status or "").strip(),
            str(marked_read_at or "").strip(),
            str(last_error or "").strip(),
            now,
            now,
        ),
    )
    conn.commit()


def _row_to_dict(row) -> dict[str, Any]:
    if row is None:
        return {}
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    keys = (
        "source_item_id",
        "inbox_id",
        "article_id",
        "source_type",
        "title",
        "url",
        "route_decision",
        "stage",
        "worker_name",
        "mark_status",
        "marked_read_at",
        "last_error",
        "created_at",
        "updated_at",
    )
    return dict(zip(keys, row, strict=False))


def _format_dt(now=None) -> str:
    if now is None:
        return datetime.now().astimezone().isoformat()
    if isinstance(now, str):
        return now
    if hasattr(now, "isoformat"):
        return now.isoformat()
    return str(now)
