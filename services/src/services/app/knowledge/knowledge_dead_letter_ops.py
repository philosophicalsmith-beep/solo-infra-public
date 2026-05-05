"""知识层 dead letter 运维工具：单条 rescue（重置回 pending）和 ignore（人工决策跳过）。

设计原则：
- rescue: 将指定 stage 的 dead_letter item 重置回 pending，让正常 processor 重新处理。
- ignore: 在 provenance 里打上 ignored=True 标记，不改 status，供运维工具过滤。
- 两个操作均幂等，通过 request_id 实现（同 request_id 第二次调用返回 idempotent_replay=True）。
- 操作前验证 db_path 存在，失败时返回 status="error"，不抛异常。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from knowledge_base.store_inbox import (
    ignore_knowledge_inbox_dead_letter,
    rescue_knowledge_inbox_dead_letter,
)
from services.sqlite_runtime import connect_sqlite

DEFAULT_BUSY_TIMEOUT_MS = 5000


def _open_knowledge_db_rw(db_path: str) -> sqlite3.Connection:
    """打开 knowledge db 读写连接（带 row_factory，用于 store_inbox 函数）。"""
    return connect_sqlite(
        str(Path(db_path).expanduser()),
        row_factory=True,
        busy_timeout_ms=DEFAULT_BUSY_TIMEOUT_MS,
    )


def _validate_db_path(db_path: str) -> str | None:
    """返回错误描述字符串；若 db_path 合法且文件存在则返回 None。"""
    normalized = str(db_path or "").strip()
    if not normalized:
        return "db_path is required"
    expanded = str(Path(normalized).expanduser())
    if not Path(expanded).exists():
        return f"knowledge db not found: {expanded}"
    return None


def rescue_knowledge_dead_letter(
    db_path: str,
    *,
    inbox_id: str,
    stage: str,
    request_id: str,
    dry_run: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """将单条 knowledge_inbox dead letter item 重置回 pending，触发重试。

    封装 store_inbox.rescue_knowledge_inbox_dead_letter，提供 db_path 级别接口。

    Args:
        db_path: knowledge_base.db 文件路径（允许 ~ 展开）。
        inbox_id: knowledge_inbox.id。
        stage: "extract" | "triage" | "write"。
        request_id: 幂等键，建议格式 "hermes-kb-rescue-YYYYMMDD-HHMMSS"。
        dry_run: 若为 True，完整检查可重试性但不写 DB。
        now: 可选的当前时间（ISO 格式），默认为系统时间。

    Returns:
        {
            "status": "ok" | "error",
            "inbox_id": "...",
            "request_id": "...",
            "idempotent_replay": bool,
            "dry_run": bool,
            "rescue_result": "success" | "no_op" | "non_retryable" | "error",
            "non_retryable_reason": "...",
            "stage": "...",
            "error": "...",
        }
    """
    db_err = _validate_db_path(db_path)
    if db_err:
        return {
            "status": "error",
            "inbox_id": str(inbox_id or ""),
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "error",
            "non_retryable_reason": "",
            "stage": str(stage or ""),
            "error": db_err,
        }

    try:
        with _open_knowledge_db_rw(db_path) as conn:
            return rescue_knowledge_inbox_dead_letter(
                conn,
                inbox_id=inbox_id,
                stage=stage,
                request_id=request_id,
                dry_run=dry_run,
                now=now,
            )
    except sqlite3.OperationalError as exc:
        return {
            "status": "error",
            "inbox_id": str(inbox_id or ""),
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "error",
            "non_retryable_reason": "",
            "stage": str(stage or ""),
            "error": f"db error: {exc}",
        }


def ignore_knowledge_dead_letter(
    db_path: str,
    *,
    inbox_id: str,
    reason: str,
    request_id: str,
    now: str | None = None,
) -> dict[str, Any]:
    """将单条 knowledge_inbox dead letter item 标记为人工忽略（不改 status）。

    封装 store_inbox.ignore_knowledge_inbox_dead_letter，提供 db_path 级别接口。

    Args:
        db_path: knowledge_base.db 文件路径（允许 ~ 展开）。
        inbox_id: knowledge_inbox.id。
        reason: 人工忽略原因，例如 "reuters_paywall_structural" / "wechat_verify_expected"。
        request_id: 幂等键，建议格式 "hermes-kb-ignore-YYYYMMDD-HHMMSS"。
        now: 可选的当前时间（ISO 格式），默认为系统时间。

    Returns:
        {
            "status": "ok" | "error",
            "inbox_id": "...",
            "request_id": "...",
            "idempotent_replay": bool,
            "ignore_result": "success" | "no_op" | "error",
            "error": "...",
        }
    """
    db_err = _validate_db_path(db_path)
    if db_err:
        return {
            "status": "error",
            "inbox_id": str(inbox_id or ""),
            "request_id": request_id,
            "idempotent_replay": False,
            "ignore_result": "error",
            "error": db_err,
        }

    try:
        with _open_knowledge_db_rw(db_path) as conn:
            return ignore_knowledge_inbox_dead_letter(
                conn,
                inbox_id=inbox_id,
                reason=reason,
                request_id=request_id,
                now=now,
            )
    except sqlite3.OperationalError as exc:
        return {
            "status": "error",
            "inbox_id": str(inbox_id or ""),
            "request_id": request_id,
            "idempotent_replay": False,
            "ignore_result": "error",
            "error": f"db error: {exc}",
        }


def preview_knowledge_dead_letter_actions(
    db_path: str,
    *,
    actions: list[dict],
    actor: str,
    reason: str,
) -> dict[str, Any]:
    """预览批量 dead letter 操作（retry/dismiss），不写库。"""
    normalized_actions = list(actions or [])
    if not normalized_actions:
        return {"status": "invalid_input", "reason": "actions_required", "mode": "preview", "items": []}
    db_err = _validate_db_path(db_path)
    if db_err:
        return {"status": "error", "reason": db_err, "mode": "preview", "items": []}
    items = []
    for idx, action in enumerate(normalized_actions):
        action_type = str(action.get("action_type") or "").strip()
        if action_type not in {"retry", "dismiss"}:
            items.append({"index": idx, "action_type": action_type, "status": "blocked", "reason": "unsupported_action_type", "inbox_id": ""})
            continue
        stage = str(action.get("stage") or "extract").strip()
        raw_inbox_ids = list(action.get("inbox_ids") or [])
        if not raw_inbox_ids and action.get("inbox_id"):
            raw_inbox_ids = [str(action.get("inbox_id")).strip()]
        inbox_ids = [str(i).strip() for i in raw_inbox_ids if str(i).strip()]
        if not inbox_ids:
            items.append({"index": idx, "action_type": action_type, "status": "blocked", "reason": "inbox_id_required", "inbox_id": ""})
            continue
        batch_limit = max(int(action.get("limit") or len(inbox_ids)), 1)
        bounded_ids = inbox_ids[:batch_limit]
        trimmed = len(inbox_ids) > batch_limit
        for sub_idx, inbox_id in enumerate(bounded_ids):
            items.append({
                "index": idx,
                "sub_index": sub_idx,
                "action_type": action_type,
                "status": "ready",
                "inbox_id": inbox_id,
                "stage": stage,
                "truncated": trimmed,
            })
    ready_count = sum(1 for item in items if item["status"] == "ready")
    blocked_count = len(items) - ready_count
    return {
        "status": "ok",
        "mode": "preview",
        "write_mode": "read_only",
        "summary": {"action_count": len(items), "ready_count": ready_count, "blocked_count": blocked_count},
        "items": items,
    }


def execute_approved_knowledge_dead_letter_actions(
    db_path: str,
    *,
    request_id: str,
    reviewed_by: str,
    reason: str,
    actions: list[dict],
) -> dict[str, Any]:
    """执行批量 dead letter 操作并写入 receipt。"""
    import json as _json
    from datetime import datetime as _datetime
    from services.app.world_intelligence_models import stable_source_item_id

    normalized_request_id = str(request_id or "").strip()
    normalized_reviewed_by = str(reviewed_by or "").strip()
    normalized_reason = str(reason or "").strip()
    if not normalized_request_id:
        return {"status": "invalid_input", "reason": "request_id_required"}
    if not normalized_reviewed_by:
        return {"status": "invalid_input", "reason": "reviewed_by_required"}
    if not normalized_reason:
        return {"status": "invalid_input", "reason": "reason_required"}

    preview = preview_knowledge_dead_letter_actions(db_path, actions=actions, actor=normalized_reviewed_by, reason=normalized_reason)
    if preview["status"] != "ok":
        return preview

    db_err = _validate_db_path(db_path)
    if db_err:
        return {"status": "error", "reason": db_err, "mode": "execute", "items": []}

    now = _datetime.now().astimezone().isoformat()

    existing_receipt = _load_dead_letter_receipt_by_request_id(db_path, normalized_request_id)
    if existing_receipt:
        return {
            "status": "ok",
            "mode": "execute",
            "idempotent_replay": True,
            "receipt": existing_receipt,
            "items": [],
        }

    results = []
    success_count = 0
    failed_count = 0
    for item in preview["items"]:
        if item["status"] != "ready":
            results.append({**item, "status": "skipped", "reason": item["reason"]})
            continue
        action_type = item["action_type"]
        inbox_id = item["inbox_id"]
        sub_index = int(item.get("sub_index") or 0)
        sub_request_id = f"{normalized_request_id}-{item['index']}-{sub_index}"
        if action_type == "retry":
            stage = str(item.get("stage") or "extract").strip()
            result = rescue_knowledge_dead_letter(
                db_path,
                inbox_id=inbox_id,
                stage=stage,
                request_id=sub_request_id,
                dry_run=False,
                now=now,
            )
        else:
            result = ignore_knowledge_dead_letter(
                db_path,
                inbox_id=inbox_id,
                reason=normalized_reason,
                request_id=sub_request_id,
                now=now,
            )
        if result.get("status") == "ok":
            success_count += 1
            results.append({**item, "status": "applied", "result": result})
        else:
            failed_count += 1
            results.append({**item, "status": "failed", "reason": result.get("error") or "unknown_error", "result": result})

    overall = "ok" if failed_count == 0 else "partial"
    receipt_id = stable_source_item_id("kb-dead-letter-receipt", normalized_request_id, "", "")
    receipt_payload = {
        "receipt_id": receipt_id,
        "request_id": normalized_request_id,
        "reviewed_by": normalized_reviewed_by,
        "reason": normalized_reason,
        "executed_at": now,
        "status": overall,
        "success_count": success_count,
        "failed_count": failed_count,
    }
    with _open_knowledge_db_rw(db_path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO knowledge_dead_letter_action_receipts
            (receipt_id, request_id, reviewed_by, reason, executed_at, status, success_count, failed_count, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt_id,
                normalized_request_id,
                normalized_reviewed_by,
                normalized_reason,
                now,
                overall,
                success_count,
                failed_count,
                _json.dumps(receipt_payload, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()

    return {
        "status": overall,
        "mode": "execute",
        "receipt": receipt_payload,
        "items": results,
    }


def inspect_knowledge_dead_letter_action_receipts(
    db_path: str,
    *,
    request_id: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """读取知识死信批量操作 receipt。"""
    import json as _json
    normalized_request_id = str(request_id or "").strip()
    db_err = _validate_db_path(db_path)
    if db_err:
        return {"status": "degraded", "reason": db_err, "count": 0, "items": []}
    try:
        with _open_knowledge_db_rw(db_path) as conn:
            if normalized_request_id:
                rows = conn.execute(
                    "SELECT * FROM knowledge_dead_letter_action_receipts WHERE request_id = ? ORDER BY created_at DESC LIMIT ?",
                    (normalized_request_id, max(int(limit or 20), 1)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM knowledge_dead_letter_action_receipts ORDER BY created_at DESC LIMIT ?",
                    (max(int(limit or 20), 1),),
                ).fetchall()
    except Exception:
        return {"status": "error", "reason": "receipt_query_failed", "count": 0, "items": []}
    items = []
    for row in rows:
        try:
            payload = _json.loads(str(row[8] or "{}"))
        except (_json.JSONDecodeError, TypeError):
            payload = {}
        items.append({
            "receipt_id": str(row[0] or ""),
            "request_id": str(row[1] or ""),
            "reviewed_by": str(row[2] or ""),
            "reason": str(row[3] or ""),
            "executed_at": str(row[4] or ""),
            "status": str(row[5] or ""),
            "success_count": int(row[6] or 0),
            "failed_count": int(row[7] or 0),
            "payload": payload,
            "created_at": str(row[9] or ""),
        })
    return {"status": "ok", "count": len(items), "items": items}


def _load_dead_letter_receipt_by_request_id(db_path: str, request_id: str) -> dict | None:
    """按 request_id 检查是否已有死信批量操作 receipt。"""
    import json as _json
    db_err = _validate_db_path(db_path)
    if db_err:
        return None
    try:
        with _open_knowledge_db_rw(db_path) as conn:
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_dead_letter_action_receipts'")
            if cursor.fetchone() is None:
                return None
            row = conn.execute(
                "SELECT * FROM knowledge_dead_letter_action_receipts WHERE request_id = ? ORDER BY created_at DESC LIMIT 1",
                (request_id,),
            ).fetchone()
    except Exception:
        return None
    if row is None:
        return None
    try:
        payload = _json.loads(str(row[8] or "{}"))
    except (_json.JSONDecodeError, TypeError):
        payload = {}
    return {
        "receipt_id": str(row[0] or ""),
        "request_id": str(row[1] or ""),
        "reviewed_by": str(row[2] or ""),
        "reason": str(row[3] or ""),
        "executed_at": str(row[4] or ""),
        "status": str(row[5] or ""),
        "success_count": int(row[6] or 0),
        "failed_count": int(row[7] or 0),
        "payload": payload,
        "created_at": str(row[9] or ""),
    }
