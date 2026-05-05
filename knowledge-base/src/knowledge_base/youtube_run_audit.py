"""YouTube intake run 的只读对账工具。"""

from __future__ import annotations

from knowledge_base.youtube_receipts import list_youtube_receipts


def build_youtube_run_audit(
    receipts_path: str,
    run_id: str,
    current_documents: list[dict],
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    """对账某次 YouTube intake run 的 receipt 与当前 KB 文档。"""
    normalized_run_id = str(run_id or "").strip()
    docs = list(current_documents or [])
    receipt_result = list_youtube_receipts(receipts_path, run_id=normalized_run_id, limit=1)
    receipts = list(receipt_result.get("receipts", []) or [])

    if not receipts:
        guidance = _build_operator_guidance(status="missing_receipt", receipt=None, drift=None)
        return {
            "run_id": normalized_run_id,
            "status": "missing_receipt",
            "receipt": None,
            "current_doc_count": len(docs),
            "documents": docs,
            "drift_status": "unknown",
            "drift": None,
            "summary": {"imported": 0, "skipped": 0, "failed": 0, "current_docs": len(docs)},
            **guidance,
        }

    receipt = receipts[0]
    expected_current_docs = int(receipt.get("imported", 0) or 0)
    actual_current_docs = len(docs)
    missing_docs = max(0, expected_current_docs - actual_current_docs)
    extra_docs = max(0, actual_current_docs - expected_current_docs)
    drift_status = "in_sync" if missing_docs == 0 and extra_docs == 0 else "drifted"

    result = {
        "run_id": normalized_run_id,
        "status": "ok",
        "receipt": receipt,
        "current_doc_count": actual_current_docs,
        "documents": docs,
        "drift_status": drift_status,
        "drift": {
            "expected_current_docs": expected_current_docs,
            "actual_current_docs": actual_current_docs,
            "missing_docs": missing_docs,
            "extra_docs": extra_docs,
        },
        "summary": {
            "imported": int(receipt.get("imported", 0) or 0),
            "skipped": int(receipt.get("skipped", 0) or 0),
            "failed": int(receipt.get("failed", 0) or 0),
            "current_docs": actual_current_docs,
        },
    }
    result.update(_build_operator_guidance(status="ok", receipt=receipt, drift=result["drift"]))

    if include_documents:
        normalized_limit = max(1, int(document_limit or 20))
        preview_docs = [_summarize_document(item) for item in docs[:normalized_limit]]
        result["documents"] = preview_docs
        result["document_count"] = actual_current_docs
        result["document_preview_count"] = len(preview_docs)

    return result


def list_recent_youtube_run_audits(
    receipts_path: str,
    current_documents: list[dict],
    limit: int = 10,
    drift_only: bool = False,
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    """汇总最近 YouTube intake runs 的对账结果。"""
    receipt_result = list_youtube_receipts(receipts_path, limit=limit)
    grouped_documents = _group_documents_by_run_id(current_documents)
    runs: list[dict] = []
    for receipt in receipt_result.get("receipts", []) or []:
        audit = build_youtube_run_audit(
            receipts_path=receipts_path,
            run_id=str(receipt.get("run_id", "") or ""),
            current_documents=grouped_documents.get(str(receipt.get("run_id", "") or ""), []),
            include_documents=include_documents,
            document_limit=document_limit,
        )
        if drift_only and audit.get("drift_status") != "drifted":
            continue
        runs.append(audit)

    return {
        "run_count": len(runs),
        "runs": runs,
        "summary": {
            "in_sync": sum(1 for item in runs if item.get("drift_status") == "in_sync"),
            "drifted": sum(1 for item in runs if item.get("drift_status") == "drifted"),
            "missing_receipt": sum(1 for item in runs if item.get("status") == "missing_receipt"),
        },
    }


def _group_documents_by_run_id(documents: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for doc in documents or []:
        metadata = doc.get("metadata", {}) or {}
        run_id = str(metadata.get("run_id", "") or "").strip()
        if not run_id:
            continue
        grouped.setdefault(run_id, []).append(doc)
    return grouped


def _summarize_document(doc: dict) -> dict:
    metadata = doc.get("metadata", {}) or {}
    return {
        "id": str(doc.get("id", "") or ""),
        "title": str(doc.get("title", "") or ""),
        "created_at": str(doc.get("created_at", "") or ""),
        "channel_name": str(metadata.get("channel_name", "") or ""),
    }


def _build_operator_guidance(status: str, receipt: dict | None, drift: dict | None) -> dict:
    normalized_status = str(status or "").strip()
    if normalized_status == "missing_receipt":
        return {
            "severity": "critical",
            "primary_issue": "missing_receipt",
            "priority_score": 500,
            "remediation_hints": [
                "missing_receipt: 未找到该 run 的 receipt，先检查 receipts 目录是否保留该 run，或确认 youtube-staging-poll 是否已执行。",
            ],
        }

    receipt_payload = receipt or {}
    drift_payload = drift or {}
    failed = int(receipt_payload.get("failed", 0) or 0)
    skipped = int(receipt_payload.get("skipped", 0) or 0)
    missing_docs = int(drift_payload.get("missing_docs", 0) or 0)
    extra_docs = int(drift_payload.get("extra_docs", 0) or 0)

    severity = "ok"
    primary_issue = "in_sync"
    priority_score = 0
    remediation_hints: list[str] = []

    if failed > 0:
        severity = "warning"
        primary_issue = "receipt_failures"
        priority_score += 30 + failed * 5
        remediation_hints.append(
            "receipt_has_failures: 先检查该 run 的 failed 文件，确认 staging Markdown 是否生成成功。"
        )

    if missing_docs > 0:
        severity = "critical"
        primary_issue = "missing_docs"
        priority_score += 100 + missing_docs * 10
        remediation_hints.append(
            "kb_missing_docs: receipt 显示已 imported 的文档多于当前 KB 文档数，优先重跑 youtube-staging-poll 或检查文档是否被删除。"
        )

    if extra_docs > 0:
        if severity != "critical":
            severity = "warning"
            if primary_issue in {"in_sync", "receipt_failures"}:
                primary_issue = "extra_docs"
        priority_score += 40 + extra_docs * 5
        remediation_hints.append(
            "kb_extra_docs: 当前 KB 文档多于 receipt 记录的 imported 数，检查是否重复导入或 run_id 污染。"
        )

    if skipped > 0 and not remediation_hints:
        primary_issue = "skipped_files"
        priority_score += 5
        remediation_hints.append(
            "receipt_has_skips: 该 run 含 skipped 文件；如果预期应全部入库，请回看 receipt 明细确认跳过原因。"
        )

    return {
        "severity": severity,
        "primary_issue": primary_issue,
        "priority_score": priority_score,
        "remediation_hints": remediation_hints,
    }