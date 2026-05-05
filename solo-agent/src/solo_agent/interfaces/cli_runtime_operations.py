"""Runtime maintenance helpers for CLI post-audit operations."""

import json
from pathlib import Path

from solo_agent.core.fact_store import (
    get_shadow_daily_commit_run_audit,
    mark_shadow_daily_commit_kb_result,
)


def reconcile_parent_kb(
    fact_db_path: str,
    parent_run_id: str,
    config: dict,
    handlers: dict[str, object] | None = None,
) -> dict:
    runtime_handlers = dict(handlers or {})
    get_commit_run_audit = runtime_handlers.get(
        "get_shadow_daily_commit_run_audit",
        get_shadow_daily_commit_run_audit,
    )
    mark_commit_kb_result = runtime_handlers.get(
        "mark_shadow_daily_commit_kb_result",
        mark_shadow_daily_commit_kb_result,
    )

    commit_run = get_commit_run_audit(fact_db_path, parent_run_id)
    if not commit_run:
        return {
            "status": "blocked",
            "reason": "parent_run_not_found",
            "run_id": parent_run_id,
        }

    if not commit_run.get("archive_applied"):
        return {
            "status": "blocked",
            "reason": "parent_archive_not_applied",
            "run_id": parent_run_id,
            "commit_status": commit_run.get("commit_status", ""),
        }

    receipts_dir = (
        config.get("daily_commit", {}).get("parent_archive_receipts_dir")
        or str(Path(config.get("daily_commit", {}).get("parent_archive_staging_dir", "")).expanduser() / "receipts")
    )
    receipt = _load_parent_kb_receipt(receipts_dir, parent_run_id)
    if not receipt:
        return {
            "status": "blocked",
            "reason": "parent_kb_receipt_missing",
            "run_id": parent_run_id,
            "receipts_dir": receipts_dir,
        }

    expected_count = int(commit_run.get("published_archive_count", 0) or 0)
    imported_count = int(receipt.get("imported", 0) or 0)
    skipped_count = int(receipt.get("skipped", 0) or 0)
    failed_count = int(receipt.get("failed", 0) or 0)
    delivered_count = imported_count + skipped_count

    if str(receipt.get("run_id", "") or "") != parent_run_id:
        mark_commit_kb_result(
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="parent_staging_receipt",
            receipt_path=str(receipt.get("receipt_path", "") or ""),
            imported_count=imported_count,
            skipped_count=skipped_count,
            failed_count=failed_count,
            error="receipt_run_id_mismatch",
            commit_status="parent_kb_reconcile_failed",
        )
        return {
            "status": "failed",
            "reason": "receipt_run_id_mismatch",
            "run_id": parent_run_id,
            "receipt": receipt,
        }

    if failed_count > 0:
        mark_commit_kb_result(
            fact_db_path,
            parent_run_id,
            applied=False,
            delivery_mode="parent_staging_receipt",
            receipt_path=str(receipt.get("receipt_path", "") or ""),
            imported_count=imported_count,
            skipped_count=skipped_count,
            failed_count=failed_count,
            error="parent_kb_import_failed",
            commit_status="parent_kb_reconcile_failed",
        )
        return {
            "status": "failed",
            "reason": "parent_kb_import_failed",
            "run_id": parent_run_id,
            "expected_count": expected_count,
            "receipt": receipt,
        }

    if delivered_count < expected_count:
        return {
            "status": "blocked",
            "reason": "parent_kb_receipt_incomplete",
            "run_id": parent_run_id,
            "expected_count": expected_count,
            "delivered_count": delivered_count,
            "receipt": receipt,
        }

    mark_commit_kb_result(
        fact_db_path,
        parent_run_id,
        applied=True,
        delivery_mode="parent_staging_receipt",
        receipt_path=str(receipt.get("receipt_path", "") or ""),
        imported_count=imported_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        error="",
        commit_status="full_commit_completed_parent_staging",
    )
    return {
        "status": "applied",
        "reason": "",
        "run_id": parent_run_id,
        "delivery_mode": "parent_staging_receipt",
        "expected_count": expected_count,
        "receipt": receipt,
        "commit_status": "full_commit_completed_parent_staging",
    }


def _load_parent_kb_receipt(receipts_dir: str, parent_run_id: str) -> dict | None:
    receipt_path = Path(receipts_dir).expanduser() / f"{parent_run_id}.json"
    if not receipt_path.exists():
        return None
    try:
        payload = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    payload["receipt_path"] = str(receipt_path)
    return payload
