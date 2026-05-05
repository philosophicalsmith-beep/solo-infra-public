"""YouTube staging receipts 的只读读取工具。"""

from __future__ import annotations

import json
from pathlib import Path


def list_youtube_receipts(receipts_path: str, run_id: str | None = None, limit: int = 20) -> dict:
    """读取 YouTube staging import receipts，并返回稳定汇总。"""
    receipt_dir = Path(receipts_path).expanduser()
    normalized_limit = max(1, int(limit or 20))
    normalized_run_id = str(run_id or "").strip()

    if not receipt_dir.exists() or not receipt_dir.is_dir():
        return _empty_receipt_payload()

    receipt_files = sorted(receipt_dir.glob("*.json"), reverse=True)
    receipts: list[dict] = []
    for receipt_file in receipt_files:
        if normalized_run_id and receipt_file.stem != normalized_run_id:
            continue
        payload = json.loads(receipt_file.read_text(encoding="utf-8"))
        receipts.append(
            {
                "run_id": str(payload.get("run_id", receipt_file.stem) or receipt_file.stem),
                "imported": int(payload.get("imported", 0) or 0),
                "skipped": int(payload.get("skipped", 0) or 0),
                "failed": int(payload.get("failed", 0) or 0),
                "file_count": int(payload.get("file_count", 0) or 0),
                "files": list(payload.get("files", []) or []),
                "receipt_path": str(receipt_file),
            }
        )
        if len(receipts) >= normalized_limit:
            break

    if not receipts:
        return _empty_receipt_payload()

    return {
        "receipt_count": len(receipts),
        "receipts": receipts,
        "summary": {
            "imported": sum(item.get("imported", 0) for item in receipts),
            "skipped": sum(item.get("skipped", 0) for item in receipts),
            "failed": sum(item.get("failed", 0) for item in receipts),
        },
    }


def _empty_receipt_payload() -> dict:
    return {
        "receipt_count": 0,
        "receipts": [],
        "summary": {"imported": 0, "skipped": 0, "failed": 0},
    }