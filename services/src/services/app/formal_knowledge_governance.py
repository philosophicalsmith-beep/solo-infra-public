"""Formal knowledge governance surfaces over KB metadata."""

from __future__ import annotations

from datetime import datetime
from importlib import import_module
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from services.app.knowledge.governance_status import effective_governance_status

_KNOWLEDGE_BASE_SRC = Path(__file__).resolve().parents[4] / "knowledge-base" / "src"


def _ensure_knowledge_base_importable() -> None:
    if _KNOWLEDGE_BASE_SRC.exists():
        path_str = str(_KNOWLEDGE_BASE_SRC)
        if path_str not in sys.path:
            sys.path.insert(0, path_str)


def _load_knowledge_base_store_module():
    try:
        return import_module("knowledge_base.store")
    except ModuleNotFoundError:
        _ensure_knowledge_base_importable()
        return import_module("knowledge_base.store")


def execute(
    db_path: str,
    *,
    limit: int = 10,
    now: datetime | None = None,
) -> dict:
    """Build one read-first formal knowledge governance review payload."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {
                "candidate_count": 0,
                "pending_review_count": 0,
                "accepted_count": 0,
                "rejected_count": 0,
                "promotable_count": 0,
            },
            "items": [],
        }

    store = _load_knowledge_base_store_module()
    with _open_db(normalized_db_path) as conn:
        if hasattr(store, "list_ckr_review_candidates"):
            items = store.list_ckr_review_candidates(conn, limit=max(int(limit or 10), 1))
            if items:
                summary = {
                    "candidate_count": len(items),
                    "pending_review_count": sum(1 for item in items if _is_pending_review(item)),
                    "accepted_count": sum(1 for item in items if item.get("authority_level") == "formal"),
                    "rejected_count": sum(1 for item in items if effective_governance_status(item) == "rejected"),
                    "promotable_count": sum(1 for item in items if item.get("recommended_decision") == "promote"),
                }
                return {
                    "status": "ok",
                    "generated_at": current.isoformat(),
                    "summary": summary,
                    "items": [
                        {
                            "knowledge_id": str(item.get("id", "") or ""),
                            "title": str(item.get("title", "") or ""),
                            "object_type": str(item.get("object_type", "") or ""),
                            "authority_level": str(item.get("authority_level", "") or ""),
                            "status": str(item.get("status", "") or ""),
                            "governance_status": effective_governance_status(item),
                            "index_sync_status": str(item.get("index_sync_status", "") or "pending"),
                            "recommended_decision": str(item.get("recommended_decision", "") or ""),
                            "reviewed_by": str(item.get("reviewed_by", "") or ""),
                            "review_note": str(item.get("review_note", "") or ""),
                        }
                        for item in items
                    ],
                }

        items = store.list_formal_knowledge_candidates(conn, limit=max(int(limit or 10), 1))

    summary = {
        "candidate_count": len(items),
        "pending_review_count": sum(1 for item in items if item.get("formal_knowledge_status") == "pending_review"),
        "accepted_count": sum(1 for item in items if item.get("formal_knowledge_status") == "accepted"),
        "rejected_count": sum(1 for item in items if item.get("formal_knowledge_status") == "rejected"),
        "promotable_count": sum(1 for item in items if item.get("recommended_decision") == "accept"),
    }
    return {
        "status": "ok",
        "generated_at": current.isoformat(),
        "summary": summary,
        "items": [
            {
                "document_id": str(item.get("id", "") or ""),
                "title": str(item.get("title", "") or ""),
                "source_type": str(item.get("source_type", "") or ""),
                "authority_level": str(item.get("authority_level", "") or ""),
                "formal_knowledge_status": str(item.get("formal_knowledge_status", "") or ""),
                "promotion_status": str(dict(item.get("metadata", {}) or {}).get("promotion_status", "") or ""),
                "recommended_decision": str(item.get("recommended_decision", "") or ""),
            }
            for item in items
        ],
    }


def preview_decisions(
    db_path: str,
    *,
    decisions: list[dict],
    now: datetime | None = None,
) -> dict:
    """Preview knowledge governance decisions without writing to the DB."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "mode": "preview",
            "generated_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {
                "decision_count": 0,
                "ready_count": 0,
                "blocked_count": 0,
                "db_write_count": 0,
            },
            "items": [],
        }
    normalized_decisions = [dict(item) for item in list(decisions or []) if isinstance(item, dict)]
    if not normalized_decisions:
        return {"status": "invalid_input", "reason": "decisions_required"}
    store = _load_knowledge_base_store_module()
    try:
        with _open_db(normalized_db_path) as conn:
            items = [
                _preview_decision(conn, store=store, decision=item, index=index)
                for index, item in enumerate(normalized_decisions)
            ]
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {
            "status": "degraded",
            "mode": "preview",
            "generated_at": current.isoformat(),
            "reason": "knowledge_schema_not_ready",
            "summary": {
                "decision_count": len(normalized_decisions),
                "ready_count": 0,
                "blocked_count": len(normalized_decisions),
                "db_write_count": 0,
            },
            "items": [],
        }
    ready_count = sum(1 for item in items if item["status"] == "ready")
    blocked_count = len(items) - ready_count
    return {
        "status": "ok",
        "mode": "preview",
        "generated_at": current.isoformat(),
        "summary": {
            "decision_count": len(items),
            "ready_count": ready_count,
            "blocked_count": blocked_count,
            "db_write_count": 0,
        },
        "items": items,
    }


def execute_approved_decisions(
    db_path: str,
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    decisions: list[dict],
    now: datetime | None = None,
) -> dict:
    """Execute approved knowledge governance decisions and persist receipts."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    normalized_decisions = [dict(item) for item in list(decisions or []) if isinstance(item, dict)]
    if not normalized_request_id:
        return {"status": "invalid_input", "reason": "request_id_required"}
    if not normalized_reviewed_by:
        return {"status": "invalid_input", "reason": "reviewed_by_required"}
    if not normalized_reason:
        return {"status": "invalid_input", "reason": "reason_required"}
    if not normalized_decisions:
        return {"status": "invalid_input", "reason": "decisions_required"}
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "mode": "execute",
            "applied_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {"decision_count": 0, "success_count": 0, "failed_count": 0},
            "items": [],
        }
    decision_fingerprint = _compute_decision_fingerprint(
        decisions=normalized_decisions,
        reason=normalized_reason,
        reviewed_by=normalized_reviewed_by,
    )
    requested_knowledge_ids = _extract_requested_knowledge_ids(normalized_decisions)
    existing = _load_receipt(normalized_db_path, request_id=normalized_request_id)
    if existing is not None:
        stored_fingerprint = str((existing.get("receipt") or {}).get("decision_fingerprint") or "")
        if stored_fingerprint and stored_fingerprint == decision_fingerprint:
            return {
                **existing,
                "idempotent_replay": True,
                "diagnostics": {
                    "normalized_request_id": normalized_request_id,
                    "decision_fingerprint": decision_fingerprint,
                    "decision_count": len(normalized_decisions),
                    "requested_knowledge_ids": requested_knowledge_ids,
                },
            }
        return {
            "status": "request_id_conflict",
            "mode": "execute",
            "request_id": normalized_request_id,
            "reason": "request_fingerprint_mismatch",
            "detail": (
                "同一 request_id 但 decisions/reason/reviewed_by 与已存储 receipt 不匹配。"
                "请使用新 request_id 或先确认已存储 decision 的内容。"
            ),
            "diagnostics": {
                "normalized_request_id": normalized_request_id,
                "decision_fingerprint": decision_fingerprint,
                "stored_fingerprint": stored_fingerprint,
                "decision_count": len(normalized_decisions),
                "requested_knowledge_ids": requested_knowledge_ids,
            },
            "stored_receipt": existing,
        }
    preview = preview_decisions(
        normalized_db_path,
        decisions=normalized_decisions,
        now=current,
    )
    if str(preview.get("status") or "") != "ok":
        return preview
    store = _load_knowledge_base_store_module()
    conn = store.init_db(normalized_db_path) if hasattr(store, "init_db") else _open_db(normalized_db_path)
    receipt_id = f"knowledge-governance:{normalized_request_id}"
    results: list[dict] = []
    success_count = 0
    failed_count = 0
    try:
        for index, preview_item in enumerate(list(preview.get("items") or [])):
            decision = normalized_decisions[index]
            if preview_item["status"] != "ready":
                failed_count += 1
                results.append(
                    {
                        "index": index,
                        "decision": str(decision.get("decision") or "").strip(),
                        "status": "failed",
                        "reason": str(preview_item.get("reason") or "preview_blocked"),
                        "subject": dict(preview_item.get("subject") or {}),
                    }
                )
                continue
            try:
                applied = _apply_decision(
                    conn,
                    store=store,
                    decision=decision,
                    reviewed_by=normalized_reviewed_by,
                    now=current,
                )
            except (LookupError, ValueError, sqlite3.Error) as exc:
                failed_count += 1
                results.append(
                    {
                        "index": index,
                        "decision": str(decision.get("decision") or "").strip(),
                        "status": "failed",
                        "reason": str(exc),
                        "subject": dict(preview_item.get("subject") or {}),
                    }
                )
                continue
            success_count += 1
            results.append(
                {
                    "index": index,
                    "decision": str(decision.get("decision") or "").strip(),
                    "status": "applied",
                    "subject": dict(preview_item.get("subject") or {}),
                    "result": applied,
                }
            )
        status = "ok" if failed_count == 0 else "partial"
        payload = {
            "status": status,
            "mode": "execute",
            "request_id": normalized_request_id,
            "reviewed_by": normalized_reviewed_by,
            "reason": normalized_reason,
            "applied_at": current.isoformat(),
            "summary": {
                "decision_count": len(normalized_decisions),
                "success_count": success_count,
                "failed_count": failed_count,
            },
            "receipt": {
                "receipt_id": receipt_id,
                "request_id": normalized_request_id,
                "reviewed_by": normalized_reviewed_by,
                "reason": normalized_reason,
                "applied_at": current.isoformat(),
                "status": status,
                "decision_fingerprint": decision_fingerprint,
                "requested_knowledge_ids": requested_knowledge_ids,
            },
            "items": results,
            "diagnostics": {
                "normalized_request_id": normalized_request_id,
                "decision_fingerprint": decision_fingerprint,
                "decision_count": len(normalized_decisions),
                "requested_knowledge_ids": requested_knowledge_ids,
            },
        }
        _store_receipt(
            conn,
            receipt_id=receipt_id,
            request_id=normalized_request_id,
            reviewed_by=normalized_reviewed_by,
            reason=normalized_reason,
            applied_at=current.isoformat(),
            status=status,
            payload=payload,
            decision_fingerprint=decision_fingerprint,
            requested_knowledge_ids=requested_knowledge_ids,
        )
    finally:
        conn.close()
    return payload


def inspect_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 10,
) -> dict:
    """Read persisted knowledge governance receipts."""
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {"status": "unavailable", "reason": "knowledge_base_not_initialized", "count": 0, "items": []}
    normalized_request_id = str(request_id or "").strip()
    normalized_limit = max(int(limit or 10), 1)
    try:
        with _open_db(normalized_db_path) as conn:
            if normalized_request_id:
                row = conn.execute(
                    """
                    SELECT payload_json
                    FROM knowledge_governance_receipts
                    WHERE request_id = ?
                    LIMIT 1
                    """,
                    (normalized_request_id,),
                ).fetchone()
                return {
                    "status": "ok",
                    "count": 0 if row is None else 1,
                    "items": [] if row is None else [_deserialize_receipt(str(row[0] or ""))],
                }
            rows = conn.execute(
                """
                SELECT payload_json
                FROM knowledge_governance_receipts
                ORDER BY created_at DESC, receipt_id DESC
                LIMIT ?
                """,
                (normalized_limit,),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return {"status": "degraded", "reason": "knowledge_governance_receipts_not_ready", "count": 0, "items": []}
    items = [_deserialize_receipt(str(row[0] or "")) for row in rows]
    return {"status": "ok", "count": len(items), "items": items}


def apply_decisions(
    db_path: str,
    *,
    decisions: list[dict],
    reviewed_by: str,
    now: datetime | None = None,
) -> dict:
    """Apply bounded formal knowledge governance decisions."""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    normalized_db_path = str(Path(str(db_path or "")).expanduser())
    if not normalized_db_path or not Path(normalized_db_path).exists():
        return {
            "status": "unavailable",
            "applied_at": current.isoformat(),
            "reason": "knowledge_base_not_initialized",
            "summary": {
                "applied_count": 0,
                "accepted_count": 0,
                "rejected_count": 0,
            },
            "items": [],
        }

    store = _load_knowledge_base_store_module()
    with _open_db(normalized_db_path) as conn:
        results: list[dict] = []
        for item in list(decisions or []):
            if not str(item.get("knowledge_id", "") or "").strip() and not str(item.get("document_id", "") or "").strip():
                continue
            results.append(
                _apply_decision(
                    conn,
                    store=store,
                    decision=item,
                    reviewed_by=reviewed_by,
                    now=current,
                )
            )

    summary = {
        "applied_count": len(results),
        "accepted_count": sum(
            1
            for item in results
            if item.get("formal_knowledge_status") == "accepted" or item.get("authority_level") == "formal"
        ),
        "rejected_count": sum(
            1
            for item in results
            if item.get("formal_knowledge_status") == "rejected" or item.get("status") == "rejected"
        ),
    }
    return {
        "status": "ok",
        "applied_at": current.isoformat(),
        "summary": summary,
        "items": [
            {
                "knowledge_id": str(item.get("id", "") or ""),
                "document_id": str(item.get("id", "") or ""),
                "authority_level": str(item.get("authority_level", "") or ""),
                "formal_knowledge_status": str(item.get("formal_knowledge_status", "") or ""),
                "status": str(item.get("status", "") or ""),
                "governance_status": str(item.get("governance_status", "") or ""),
                "index_sync_status": str(item.get("index_sync_status", "") or ""),
            }
            for item in results
        ],
    }


def _open_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _preview_decision(conn: sqlite3.Connection, *, store, decision: dict, index: int) -> dict:
    knowledge_id = str(decision.get("knowledge_id", "") or "").strip()
    document_id = str(decision.get("document_id", "") or "").strip()
    normalized_decision = str(decision.get("decision", "") or "").strip().lower()
    if knowledge_id:
        if normalized_decision not in {"promote", "reject", "hold", "review"}:
            return _blocked_decision_preview(index=index, decision=normalized_decision, reason="invalid_ckr_decision")
        current = store.get_knowledge_object(conn, knowledge_id) if hasattr(store, "get_knowledge_object") else None
        if current is None:
            return _blocked_decision_preview(index=index, decision=normalized_decision, reason="knowledge_not_found")
        governance_status = effective_governance_status(current)
        if governance_status not in {"candidate", "under_review", "held"}:
            reason = "already_promoted" if governance_status == "promoted" else "knowledge_not_reviewable"
            return _blocked_decision_preview(
                index=index,
                decision=normalized_decision,
                reason=reason,
                subject={"knowledge_id": knowledge_id, "governance_status": governance_status},
            )
        return {
            "index": index,
            "decision": normalized_decision,
            "status": "ready",
            "subject": {
                "knowledge_id": knowledge_id,
                "title": str(current.get("title", "") or ""),
                "object_type": str(current.get("object_type", "") or ""),
                "authority_level": str(current.get("authority_level", "") or ""),
                "governance_status": governance_status,
                "current_status": str(current.get("status", "") or ""),
                "index_sync_status": str(current.get("index_sync_status", "") or ""),
            },
        }
    if not document_id:
        return _blocked_decision_preview(index=index, decision=normalized_decision, reason="knowledge_id_or_document_id_required")
    if normalized_decision not in {"accept", "reject"}:
        return _blocked_decision_preview(index=index, decision=normalized_decision, reason="invalid_formal_decision")
    current = store.get_document(conn, document_id) if hasattr(store, "get_document") else None
    if current is None:
        return _blocked_decision_preview(index=index, decision=normalized_decision, reason="document_not_found")
    formal_status = store.derive_formal_knowledge_status(current) if hasattr(store, "derive_formal_knowledge_status") else ""
    if str(formal_status or "") != "pending_review":
        return _blocked_decision_preview(index=index, decision=normalized_decision, reason="document_not_reviewable")
    return {
        "index": index,
        "decision": normalized_decision,
        "status": "ready",
        "subject": {
            "document_id": document_id,
            "title": str(current.get("title", "") or ""),
            "source_type": str(current.get("source_type", "") or ""),
            "authority_level": str(current.get("authority_level", "") or ""),
            "formal_knowledge_status": str(formal_status or ""),
        },
    }


def _blocked_decision_preview(*, index: int, decision: str, reason: str, subject: dict | None = None) -> dict:
    return {
        "index": index,
        "decision": decision,
        "status": "blocked",
        "reason": reason,
        "status_not_reviewable": dict(subject or {}).get("governance_status", "") if reason in {"already_promoted", "knowledge_not_reviewable"} else "",
        "subject": dict(subject or {}),
    }


def _apply_decision(
    conn: sqlite3.Connection,
    *,
    store,
    decision: dict,
    reviewed_by: str,
    now: datetime,
) -> dict:
    knowledge_id = str(decision.get("knowledge_id", "") or "").strip()
    review_note = str(decision.get("review_note", "") or "")
    normalized_decision = str(decision.get("decision", "") or "").strip().lower()
    if knowledge_id:
        if not hasattr(store, "apply_ckr_review_decision"):
            raise ValueError("ckr_review_api_unavailable")
        return store.apply_ckr_review_decision(
            conn,
            knowledge_id=knowledge_id,
            decision=normalized_decision,
            reviewed_by=reviewed_by,
            review_note=review_note,
            now=now,
        )
    document_id = str(decision.get("document_id", "") or "").strip()
    if not document_id:
        raise ValueError("knowledge_id_or_document_id_required")
    if not hasattr(store, "apply_formal_knowledge_decision"):
        raise ValueError("formal_governance_api_unavailable")
    return store.apply_formal_knowledge_decision(
        conn,
        document_id=document_id,
        decision=normalized_decision,
        reviewed_by=reviewed_by,
        review_note=review_note,
        now=now,
    )


def _store_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_id: str,
    request_id: str,
    reviewed_by: str,
    reason: str,
    applied_at: str,
    status: str,
    payload: dict,
    decision_fingerprint: str = "",
    requested_knowledge_ids: list[str] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO knowledge_governance_receipts (
            receipt_id, request_id, reviewed_by, reason, status,
            decision_count, success_count, failed_count, created_at, payload_json,
            decision_fingerprint, requested_knowledge_ids
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            request_id,
            reviewed_by,
            reason,
            status,
            int((payload.get("summary") or {}).get("decision_count") or 0),
            int((payload.get("summary") or {}).get("success_count") or 0),
            int((payload.get("summary") or {}).get("failed_count") or 0),
            applied_at,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            str(decision_fingerprint or ""),
            json.dumps(list(requested_knowledge_ids or []), ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()


def _load_receipt(db_path: str, *, request_id: str) -> dict | None:
    try:
        with _open_db(db_path) as conn:
            row = conn.execute(
                """
                SELECT payload_json
                FROM knowledge_governance_receipts
                WHERE request_id = ?
                LIMIT 1
                """,
                (request_id,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None
    if row is None:
        return None
    return _deserialize_receipt(str(row[0] or ""))


def _deserialize_receipt(raw_payload: str) -> dict:
    payload = json.loads(str(raw_payload or "{}") or "{}")
    return dict(payload) if isinstance(payload, dict) else {}


def _compute_decision_fingerprint(
    *,
    decisions: list[dict],
    reason: str,
    reviewed_by: str,
) -> str:
    knowledge_ids = sorted(
        str(d.get("knowledge_id", "") or d.get("document_id", "") or "").strip()
        for d in decisions
    )
    material = {
        "knowledge_ids": knowledge_ids,
        "decisions": sorted(
            [dict(d) for d in decisions],
            key=lambda d: json.dumps(d, ensure_ascii=False, sort_keys=True),
        ),
        "reason": str(reason or "").strip(),
        "reviewed_by": str(reviewed_by or "").strip(),
    }
    return hashlib.sha256(
        json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _extract_requested_knowledge_ids(decisions: list[dict]) -> list[str]:
    ids: list[str] = []
    for d in decisions:
        kid = str(d.get("knowledge_id", "") or d.get("document_id", "") or "").strip()
        if kid:
            ids.append(kid)
    return sorted(ids)


def _is_pending_review(item: dict) -> bool:
    return effective_governance_status(item) in {"candidate", "under_review"}
