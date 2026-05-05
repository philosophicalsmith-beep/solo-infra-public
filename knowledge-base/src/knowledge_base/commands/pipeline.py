"""Pipeline and polling command handlers."""

import json
import logging
from pathlib import Path

from knowledge_base.staging_import import parse_staging_markdown, poll_staging_import
from knowledge_base.store import get_documents_by_ids, init_vector_store, list_documents
from services.knowledge.index_api import check_vector_path_health, refresh_index
from services.knowledge.pipeline_api import (
    build_structured_triage_batch_runner,
    build_structured_triage_runner,
    enqueue_normalized_items_to_inbox,
    ingest_documents_to_ckr,
    run_inbox_extract_worker,
    run_inbox_triage_worker,
    run_inbox_write_worker,
    sync_normalized_items_to_ckr,
)
from services.knowledge.wiki_api import bridge_intelligence_wiki_to_knowledge

from .freshrss import handle_knowledge_freshrss_poll
from .telegram import handle_knowledge_telegram_poll

logger = logging.getLogger(__name__)

_knowledge_freshrss_poll_handler = None
_knowledge_telegram_poll_handler = None
_youtube_staging_poll_handler = None
_knowledge_extract_run_handler = None
_knowledge_triage_run_handler = None
_knowledge_write_run_handler = None
_knowledge_index_run_handler = None
LEGACY_SYNC_CKR_WARNING = (
    "legacy_backfill_only: direct CKR sync bypasses knowledge_inbox; "
    "use knowledge-pipeline-run / inbox workers for the main knowledge chain"
)


def _load_topic_research_status_updater():
    return None


def _maybe_sync_ckr(*, conn, config: dict, result: dict, sync_ckr: bool) -> dict:
    if not sync_ckr:
        return result
    sync_result = sync_normalized_items_to_ckr(
        conn=conn,
        normalized_items=list(result.get("normalized_items", []) or []),
        llm_extract_runner=build_structured_triage_runner(config),
        fact_db_path=config.get("fact_db_path", ""),
        topic_research_status_updater=_load_topic_research_status_updater(),
        runtime_config=config,
    )
    return {
        **result,
        "ckr_sync": {
            **sync_result,
            "legacy_backfill": True,
            "bypasses_inbox": True,
            "warning": LEGACY_SYNC_CKR_WARNING,
        },
    }


def _blocked_direct_ckr_sync(reason: str) -> dict:
    return {
        "status": "blocked",
        "reason": str(reason or "direct_ckr_sync_blocked").strip(),
        "legacy_backfill": False,
        "bypasses_inbox": False,
        "warning": "direct CKR sync is not allowed on this source; use inbox workers",
    }


def handle_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    result = poll_staging_import(
        conn=conn,
        collection=collection,
        config=config,
    )
    return _maybe_sync_ckr(conn=conn, config=config, result=result, sync_ckr=sync_ckr)


def handle_parent_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    result = poll_staging_import(
        conn=conn,
        collection=collection,
        config=config,
        inbox_path=config.get("parent_staging_inbox_path", ""),
        processed_path=config.get("parent_staging_processed_path", ""),
        failed_path=config.get("parent_staging_failed_path", ""),
        metadata_overrides={"staging_lane": "parent_staging"},
        receipts_path=config.get("parent_staging_receipts_path", ""),
    )
    return _maybe_sync_ckr(conn=conn, config=config, result=result, sync_ckr=sync_ckr)


def handle_youtube_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    result = poll_staging_import(
        conn=conn,
        collection=collection,
        config=config,
        inbox_path=config.get("youtube_staging_inbox_path", ""),
        processed_path=config.get("youtube_staging_processed_path", ""),
        failed_path=config.get("youtube_staging_failed_path", ""),
        metadata_overrides={"staging_lane": "youtube_knowledge_intake"},
        receipts_path=config.get("youtube_staging_receipts_path", ""),
    )
    ingress_report = _enqueue_imported_items_to_inbox(
        conn=conn,
        normalized_items=list(result.get("normalized_items") or []),
        source_name="youtube",
    )
    result = {**result, "ingress_report": ingress_report}
    if sync_ckr:
        return {
            **result,
            "ckr_sync": _blocked_direct_ckr_sync("youtube_staging_uses_inbox_pipeline"),
        }
    return result


def handle_topic_research_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    result = poll_staging_import(
        conn=conn,
        collection=collection,
        config=config,
        inbox_path=config.get("topic_research_staging_inbox_path", ""),
        processed_path=config.get("topic_research_staging_processed_path", ""),
        failed_path=config.get("topic_research_staging_failed_path", ""),
        metadata_overrides={"staging_lane": "topic_research_staging"},
        receipts_path=config.get("topic_research_staging_receipts_path", ""),
    )
    return _maybe_sync_ckr(conn=conn, config=config, result=result, sync_ckr=sync_ckr)


def handle_wiki_staging_poll(conn, collection, config: dict, *, sync_ckr: bool = False) -> dict:
    result = poll_staging_import(
        conn=conn,
        collection=collection,
        config=config,
        inbox_path=config.get("wiki_staging_inbox_path", ""),
        processed_path=config.get("wiki_staging_processed_path", ""),
        failed_path=config.get("wiki_staging_failed_path", ""),
        metadata_overrides={"staging_lane": "wiki_staging"},
        receipts_path=config.get("wiki_staging_receipts_path", ""),
    )
    return _maybe_sync_ckr(conn=conn, config=config, result=result, sync_ckr=sync_ckr)


def _enqueue_imported_items_to_inbox(
    *,
    conn,
    normalized_items: list[dict] | None,
    source_name: str,
) -> dict:
    imported_items = [
        _prepare_imported_item_for_inbox(dict(item))
        for item in list(normalized_items or [])
        if str(item.get("status", "imported") or "imported").strip() == "imported"
    ]
    return enqueue_normalized_items_to_inbox(
        conn=conn,
        normalized_items=imported_items,
        source_name=source_name,
    )


def _prepare_imported_item_for_inbox(item: dict) -> dict:
    prepared = dict(item or {})
    document_id = str(prepared.get("document_id") or "").strip()
    if document_id:
        prepared["extract_status"] = "done"

    metadata = dict(prepared.get("metadata") or {})
    provenance = dict(prepared.get("provenance") or {})
    if document_id:
        provenance.setdefault("archived_document_id", document_id)
    if str(prepared.get("run_id") or "").strip():
        provenance.setdefault("run_id", str(prepared.get("run_id") or "").strip())
    for key in (
        "staging_lane",
        "source_skill",
        "video_id",
        "channel_name",
        "channel_id",
        "discovery_source",
        "brief_generation_mode",
        "brief_fallback_reason",
    ):
        value = metadata.get(key)
        if value not in (None, "", []):
            provenance.setdefault(key, value)
    prepared["provenance"] = provenance
    return prepared


def handle_knowledge_extract_run(conn, config: dict, *, limit: int = 20) -> dict:
    return run_inbox_extract_worker(
        conn=conn,
        runtime_config=config,
        limit=limit,
    )


def handle_knowledge_triage_run(conn, config: dict, *, limit: int = 20) -> dict:
    return run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=build_structured_triage_runner(config),
        llm_batch_runner=build_structured_triage_batch_runner(config),
        limit=limit,
        llm_batch_size=int(config.get("knowledge_triage_llm_batch_size", 8) or 8),
        retry_after_seconds=int(config.get("knowledge_triage_retry_after_seconds", 300) or 300),
        timeout_retry_after_seconds=int(config.get("knowledge_triage_timeout_retry_after_seconds", 900) or 900),
        rate_limit_retry_after_seconds=int(config.get("knowledge_triage_rate_limit_retry_after_seconds", 1800) or 1800),
        max_attempts=int(config.get("knowledge_triage_max_attempts", 8) or 8),
    )


def handle_knowledge_write_run(conn, config: dict, *, limit: int = 20) -> dict:
    del config
    return run_inbox_write_worker(
        conn=conn,
        limit=limit,
    )


def handle_knowledge_index_run(conn, config: dict, *, batch_size: int = 500) -> dict:
    health = check_vector_path_health(config)
    if health.get("status") != "ok":
        logger.warning(
            "knowledge_index_run_vector_health status=%s reason=%s path=%s",
            health.get("status"),
            health.get("reason"),
            health.get("path", ""),
        )
    return refresh_index(
        conn,
        batch_size=batch_size,
        runtime_config=config,
    )


def handle_knowledge_pipeline_run(
    conn,
    collection,
    config: dict,
    *,
    source: str = "all",
    wiki_bridge_period: str = "weekly",
    wiki_bridge_year: int | None = None,
    wiki_bridge_week: int | None = None,
    wiki_bridge_month: int | None = None,
    worker_limit: int = 8,
) -> dict:
    normalized_source = str(source or "all").strip() or "all"
    source_reports: dict[str, dict] = {}

    if normalized_source in ("freshrss", "all"):
        try:
            freshrss_poll_handler = _knowledge_freshrss_poll_handler or handle_knowledge_freshrss_poll
            freshrss_result = freshrss_poll_handler(conn=conn, config=config)
            fr_items = list(freshrss_result.get("normalized_items") or [])
            fr_report = dict(freshrss_result.get("freshrss_report") or {})
            source_reports["freshrss"] = {
                "status": str(fr_report.get("status", "ok") or "ok"),
                "items": len(fr_items),
                "report": fr_report,
                "ingress_report": dict(freshrss_result.get("ingress_report") or {}),
            }
        except Exception as exc:
            source_reports["freshrss"] = {"status": "error", "items": 0, "error": str(exc)}

    if normalized_source in ("telegram", "all"):
        try:
            telegram_poll_handler = _knowledge_telegram_poll_handler or handle_knowledge_telegram_poll
            telegram_result = telegram_poll_handler(conn=conn, config=config)
            tg_items = list(telegram_result.get("normalized_items") or [])
            tg_report = dict(telegram_result.get("telegram_report") or {})
            source_reports["telegram"] = {
                "status": str(tg_report.get("status", "ok") or "ok"),
                "items": len(tg_items),
                "report": tg_report,
                "ingress_report": dict(telegram_result.get("ingress_report") or {}),
            }
        except Exception as exc:
            source_reports["telegram"] = {"status": "error", "items": 0, "error": str(exc)}

    if normalized_source in ("youtube", "all"):
        effective_collection = collection
        if effective_collection is None:
            effective_collection = init_vector_store(config["vector_store_path"])
        try:
            youtube_staging_poll_handler = _youtube_staging_poll_handler or handle_youtube_staging_poll
            youtube_result = youtube_staging_poll_handler(
                conn=conn,
                collection=effective_collection,
                config=config,
                sync_ckr=False,
            )
            ingress_report = dict((youtube_result or {}).get("ingress_report") or {})
            if not ingress_report:
                ingress_report = _enqueue_imported_items_to_inbox(
                    conn=conn,
                    normalized_items=list((youtube_result or {}).get("normalized_items") or []),
                    source_name="youtube",
                )
            source_reports["youtube"] = {
                **dict(youtube_result or {}),
                "ingress_report": ingress_report,
            }
        except Exception as exc:
            source_reports["youtube"] = {"status": "error", "imported": 0, "skipped": 0, "failed": 0, "error": str(exc)}

    if normalized_source in ("wiki_bridge", "all"):
        try:
            wb_items, wb_report = bridge_intelligence_wiki_to_knowledge(
                config["world_intelligence_db_path"],
                period=wiki_bridge_period,
                year=wiki_bridge_year,
                week=wiki_bridge_week,
                month=wiki_bridge_month,
            )
            source_reports["wiki_bridge"] = {
                "status": str(wb_report.get("status", "ok") or "ok"),
                "items": len(wb_items),
                "report": wb_report,
                "ingress_report": _enqueue_imported_items_to_inbox(
                    conn=conn,
                    normalized_items=wb_items,
                    source_name="wiki_bridge",
                ),
            }
        except Exception as exc:
            source_reports["wiki_bridge"] = {"status": "error", "items": 0, "error": str(exc)}

    extract_run_handler = _knowledge_extract_run_handler or handle_knowledge_extract_run
    triage_run_handler = _knowledge_triage_run_handler or handle_knowledge_triage_run
    write_run_handler = _knowledge_write_run_handler or handle_knowledge_write_run
    index_run_handler = _knowledge_index_run_handler or handle_knowledge_index_run
    worker_reports = {
        "extract": extract_run_handler(conn=conn, config=config, limit=worker_limit),
        "triage": triage_run_handler(conn=conn, config=config, limit=worker_limit),
        "write": write_run_handler(conn=conn, config=config, limit=worker_limit),
        "index": index_run_handler(conn=conn, config=config),
    }

    return {
        "status": "ok",
        "source": normalized_source,
        "source_reports": source_reports,
        "worker_reports": worker_reports,
    }


def _load_ckr_backfill_documents(
    *,
    conn,
    archive_documents_path: str,
    source_type: str | None,
    run_id: str | None,
    limit: int,
    document_ids: list[str] | None,
) -> list[dict]:
    if document_ids:
        docs = list(get_documents_by_ids(conn, list(document_ids or [])).values())
    else:
        filters = {
            "source_type": source_type,
            "run_id": run_id,
        }
        docs = list_documents(conn, limit=max(int(limit or 20), 1), filters=filters)

    payloads: list[dict] = []
    archive_root = Path(str(archive_documents_path or "")).expanduser()
    for doc in docs:
        body = _load_archived_document_body(archive_root, str(doc.get("id", "") or ""))
        if not body:
            continue
        payloads.append(
            {
                "document_id": str(doc.get("id", "") or ""),
                "title": str(doc.get("title", "") or ""),
                "content": body,
                "source_type": str(doc.get("source_type", "") or ""),
                "run_id": str((doc.get("metadata", {}) or {}).get("run_id", "") or ""),
                "metadata": dict(doc.get("metadata", {}) or {}),
            }
        )
    return payloads


def _load_archived_document_body(archive_root: Path, doc_id: str) -> str:
    if not archive_root.exists() or not doc_id:
        return ""
    matches = sorted(archive_root.glob(f"**/{doc_id}.md"))
    if not matches:
        return ""
    _, body = parse_staging_markdown(matches[0])
    return body


def handle_ckr_sync(
    *,
    conn,
    config: dict,
    source_type: str | None = None,
    run_id: str | None = None,
    limit: int = 20,
    document_ids: list[str] | None = None,
) -> dict:
    documents = _load_ckr_backfill_documents(
        conn=conn,
        archive_documents_path=config.get("archive_documents_path", ""),
        source_type=source_type,
        run_id=run_id,
        limit=limit,
        document_ids=document_ids,
    )
    return ingest_documents_to_ckr(
        conn=conn,
        documents=documents,
        llm_extract_runner=build_structured_triage_runner(config),
        fact_db_path=config.get("fact_db_path", ""),
        topic_research_status_updater=_load_topic_research_status_updater(),
        runtime_config=config,
    )


def _print_topic_research_backwrite(backwrite: dict | None) -> None:
    payload = dict(backwrite or {})
    if not payload:
        return
    print(
        "[Topic Research Backwrite] "
        f"status={payload.get('status', 'unknown')} | "
        f"items={int(payload.get('topic_research_item_count', 0) or 0)} | "
        f"candidates={int(payload.get('candidate_count', 0) or 0)} | "
        f"updated={int(payload.get('updated_count', 0) or 0)} | "
        f"missing_updater={int(payload.get('skipped_missing_updater_count', 0) or 0)} | "
        f"missing_fact_db={int(payload.get('skipped_missing_fact_db_count', 0) or 0)} | "
        f"missing_candidate_id={int(payload.get('skipped_missing_candidate_id_count', 0) or 0)}"
    )


def register_parsers(subparsers) -> None:
    staging_poll_parser = subparsers.add_parser("staging-poll", help="LEGACY/backfill：拉取旧 NAS staging 归档并导入")
    staging_poll_parser.add_argument("--sync-ckr", action="store_true", help="LEGACY/backfill only：直接 CKR 回填，会绕过 knowledge_inbox；主链不要使用")
    youtube_staging_poll_parser = subparsers.add_parser("youtube-staging-poll", help="显式导入 YouTube Knowledge Intake staging 中的知识稿")
    youtube_staging_poll_parser.add_argument("--sync-ckr", action="store_true", help="已停用：YouTube 主链只进入 knowledge_inbox，不直接 CKR")
    topic_research_staging_poll_parser = subparsers.add_parser("topic-research-staging-poll", help="显式导入 topic research staging 中的知识稿")
    topic_research_staging_poll_parser.add_argument("--sync-ckr", action="store_true", help="LEGACY/backfill only：直接 CKR 回填，会绕过 knowledge_inbox；主链不要使用")
    wiki_staging_poll_parser = subparsers.add_parser("wiki-staging-poll", help="显式导入 wiki staging 中的知识稿")
    wiki_staging_poll_parser.add_argument("--sync-ckr", action="store_true", help="LEGACY/backfill only：直接 CKR 回填，会绕过 knowledge_inbox；主链不要使用")
    parent_staging_poll_parser = subparsers.add_parser("parent-staging-poll", help="显式导入 parent staging 中的父级晨报归档")
    parent_staging_poll_parser.add_argument("--sync-ckr", action="store_true", help="LEGACY/backfill only：直接 CKR 回填，会绕过 knowledge_inbox；主链不要使用")
    ckr_sync_parser = subparsers.add_parser("ckr-sync", help="LEGACY/backfill：按 archive 正文直接回填 CKR")
    ckr_sync_parser.add_argument("--document-id", action="append", dest="document_ids", help="指定文档 ID，可重复传入")
    ckr_sync_parser.add_argument("--source-type", type=str, help="按 source_type 过滤")
    ckr_sync_parser.add_argument("--run-id", type=str, help="按 run_id 过滤")
    ckr_sync_parser.add_argument("--limit", type=int, default=20, help="最多回填多少条")

    extract_parser = subparsers.add_parser("knowledge-extract-run", help="消费 knowledge_inbox extract backlog，补 documents")
    extract_parser.add_argument("--limit", type=int, default=20)
    extract_parser.add_argument("--json", action="store_true")
    triage_parser = subparsers.add_parser("knowledge-triage-run", help="消费 knowledge_inbox triage backlog，生成 route 与对象候选")
    triage_parser.add_argument("--limit", type=int, default=20)
    triage_parser.add_argument("--json", action="store_true")
    write_parser = subparsers.add_parser("knowledge-write-run", help="消费 knowledge_inbox write backlog，写入 CKR 并标 dirty")
    write_parser.add_argument("--limit", type=int, default=20)
    write_parser.add_argument("--json", action="store_true")
    index_parser = subparsers.add_parser("knowledge-index-run", help="消费 knowledge_index_dirty，独立刷新机器索引")
    index_parser.add_argument("--batch-size", type=int, default=500)
    index_parser.add_argument("--json", action="store_true")
    kpl_parser = subparsers.add_parser("knowledge-pipeline-run", help="运行知识摄取兼容壳（先收件，再顺序 drain extract/triage/write/index）")
    kpl_parser.add_argument("--source", choices=("freshrss", "telegram", "youtube", "wiki_bridge", "all"), default="all", help="指定来源（默认 all，仅包含已实装来源）")
    kpl_parser.add_argument("--wiki-bridge-period", choices=("weekly", "monthly"), default="weekly", help="wiki_bridge 周期")
    kpl_parser.add_argument("--wiki-bridge-year", type=int, help="wiki_bridge 年份")
    kpl_parser.add_argument("--wiki-bridge-week", type=int, help="wiki_bridge ISO 周")
    kpl_parser.add_argument("--wiki-bridge-month", type=int, help="wiki_bridge 月份")
    kpl_parser.add_argument("--worker-limit", type=int, default=8, help="每个 worker 单轮最多 claim 多少条 inbox item")


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    del build_filters
    if args.command == "staging-poll":
        result = handlers.handle_staging_poll(conn=conn, collection=collection, config=config, sync_ckr=args.sync_ckr)
        print("[Staging] 本次导入 | " f"导入: {result['imported']} | 跳过: {result['skipped']} | 失败: {result['failed']}")
        _print_topic_research_backwrite((result.get("ckr_sync") or {}).get("topic_research_backwrite"))
        return True
    if args.command == "youtube-staging-poll":
        result = handlers.handle_youtube_staging_poll(conn=conn, collection=collection, config=config, sync_ckr=args.sync_ckr)
        print("[YouTube Staging] 本次导入 | " f"导入: {result['imported']} | 跳过: {result['skipped']} | 失败: {result['failed']} | " f"回执: {result.get('receipt_count', 0)}")
        _print_topic_research_backwrite((result.get("ckr_sync") or {}).get("topic_research_backwrite"))
        return True
    if args.command == "topic-research-staging-poll":
        result = handlers.handle_topic_research_staging_poll(conn=conn, collection=collection, config=config, sync_ckr=args.sync_ckr)
        print("[Topic Research Staging] 本次导入 | " f"导入: {result['imported']} | 跳过: {result['skipped']} | 失败: {result['failed']} | " f"回执: {result.get('receipt_count', 0)}")
        _print_topic_research_backwrite((result.get("ckr_sync") or {}).get("topic_research_backwrite"))
        return True
    if args.command == "wiki-staging-poll":
        result = handlers.handle_wiki_staging_poll(conn=conn, collection=collection, config=config, sync_ckr=args.sync_ckr)
        print("[Wiki Staging] 本次导入 | " f"导入: {result['imported']} | 跳过: {result['skipped']} | 失败: {result['failed']} | " f"回执: {result.get('receipt_count', 0)}")
        _print_topic_research_backwrite((result.get("ckr_sync") or {}).get("topic_research_backwrite"))
        return True
    if args.command == "parent-staging-poll":
        result = handlers.handle_parent_staging_poll(conn=conn, collection=collection, config=config, sync_ckr=args.sync_ckr)
        print("[Parent Staging] 本次导入 | " f"导入: {result['imported']} | 跳过: {result['skipped']} | 失败: {result['failed']} | " f"回执: {result.get('receipt_count', 0)}")
        _print_topic_research_backwrite((result.get("ckr_sync") or {}).get("topic_research_backwrite"))
        return True
    if args.command == "ckr-sync":
        result = handlers.handle_ckr_sync(conn=conn, config=config, source_type=args.source_type, run_id=args.run_id, limit=args.limit, document_ids=args.document_ids)
        print("[CKR Sync] " f"文档: {result['ingested_documents']} | 写入对象: {result['written_objects']} | 关系: {result['relation_count']}")
        _print_topic_research_backwrite(result.get("topic_research_backwrite"))
        return True
    if args.command == "knowledge-extract-run":
        result = handlers.handle_knowledge_extract_run(conn=conn, config=config, limit=args.limit)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f"[Knowledge Extract] claimed={result.get('claimed', 0)} | " f"done={result.get('done', 0)} | " f"failed={result.get('failed', 0)} | " f"dead_letter={result.get('dead_letter', 0)} | " f"duplicates={result.get('duplicates', 0)}")
        return True
    if args.command == "knowledge-triage-run":
        result = handlers.handle_knowledge_triage_run(conn=conn, config=config, limit=args.limit)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            routes = dict(result.get("routes") or {})
            warnings = ",".join(str(item or "").strip() for item in list(result.get("warnings") or []) if str(item or "").strip()) or "none"
            print(f"[Knowledge Triage] claimed={result.get('claimed', 0)} | " f"done={result.get('done', 0)} | " f"failed={result.get('failed', 0)} | " f"dead_letter={result.get('dead_letter', 0)} | " f"knowledge={routes.get('knowledge', 0)} | " f"archive_only={routes.get('archive_only', 0)} | " f"mode={result.get('triage_mode', 'unknown')} | " f"warnings={warnings}")
        return True
    if args.command == "knowledge-write-run":
        result = handlers.handle_knowledge_write_run(conn=conn, config=config, limit=args.limit)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(f"[Knowledge Write] claimed={result.get('claimed', 0)} | " f"done={result.get('done', 0)} | " f"failed={result.get('failed', 0)} | " f"dead_letter={result.get('dead_letter', 0)} | " f"objects={result.get('objects_written', 0)} | " f"relations={result.get('relations_written', 0)} | " f"dirty_marked={result.get('dirty_marked', 0)}")
        return True
    if args.command == "knowledge-index-run":
        result = handlers.handle_knowledge_index_run(conn=conn, config=config, batch_size=args.batch_size)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            vector_reason = str(result.get("vector_reason", "") or "").strip()
            vector_suffix = f" | vector_reason={vector_reason}" if vector_reason else ""
            print(f"[Knowledge Index] dirty={result.get('dirty_count', 0)} | " f"fts_synced={result.get('fts_synced', 0)} | " f"vector_synced={result.get('vector_synced', 0)} | " f"flags_cleared={result.get('flags_cleared', 0)}" f"{vector_suffix}")
        return True
    if args.command == "knowledge-pipeline-run":
        result = handlers.handle_knowledge_pipeline_run(
            conn=conn,
            collection=collection,
            config=config,
            source=getattr(args, "source", "all"),
            wiki_bridge_period=getattr(args, "wiki_bridge_period", "weekly"),
            wiki_bridge_year=getattr(args, "wiki_bridge_year", None),
            wiki_bridge_week=getattr(args, "wiki_bridge_week", None),
            wiki_bridge_month=getattr(args, "wiki_bridge_month", None),
            worker_limit=getattr(args, "worker_limit", int(config.get("knowledge_pipeline_worker_limit", 8) or 8)),
        )
        source_reports = dict(result.get("source_reports") or {})
        freshrss_report = dict(source_reports.get("freshrss") or {})
        if freshrss_report:
            if freshrss_report.get("status") == "error":
                print(f"[FreshRSS 知识源] 抓取失败: {freshrss_report.get('error', '')}")
            else:
                print(f"[FreshRSS 知识源] 抓取 {freshrss_report.get('items', 0)} 条 " f"(status={(freshrss_report.get('report') or {}).get('status', '?')})")
                ingress_report = dict(freshrss_report.get("ingress_report") or {})
                print(f"[FreshRSS Inbox] received={ingress_report.get('received', 0)} | " f"duplicate={ingress_report.get('duplicate', 0)} | " f"errors={len(ingress_report.get('errors', []))}")
        telegram_report = dict(source_reports.get("telegram") or {})
        if telegram_report:
            if telegram_report.get("status") == "error":
                print(f"[Telegram 知识入口] 抓取失败: {telegram_report.get('error', '')}")
            else:
                tg_report = dict(telegram_report.get("report") or {})
                print(f"[Telegram 知识入口] 抓取 {telegram_report.get('items', 0)} 条 " f"(url:{tg_report.get('url_items',0)} " f"长文:{tg_report.get('longtext_items',0)} " f"随笔:{tg_report.get('note_items',0)})")
                ingress_report = dict(telegram_report.get("ingress_report") or {})
                print(f"[Telegram Inbox] received={ingress_report.get('received', 0)} | " f"duplicate={ingress_report.get('duplicate', 0)} | " f"errors={len(ingress_report.get('errors', []))}")
        youtube_report = dict(source_reports.get("youtube") or {})
        if youtube_report:
            if youtube_report.get("status") == "error":
                print(f"[YouTube Staging] 导入失败: {youtube_report.get('error', '')}")
            else:
                ingress_report = dict(youtube_report.get("ingress_report") or {})
                print("[YouTube Staging] 本次导入 | " f"导入: {youtube_report.get('imported', 0)} | " f"跳过: {youtube_report.get('skipped', 0)} | " f"失败: {youtube_report.get('failed', 0)} | " f"回执: {youtube_report.get('receipt_count', 0)}")
                print(f"[YouTube Inbox] received={ingress_report.get('received', 0)} | " f"duplicate={ingress_report.get('duplicate', 0)} | " f"errors={len(ingress_report.get('errors', []))}")
        wiki_bridge_report = dict(source_reports.get("wiki_bridge") or {})
        if wiki_bridge_report:
            if wiki_bridge_report.get("status") == "error":
                print(f"[Wiki Bridge] 抓取失败: {wiki_bridge_report.get('error', '')}")
            else:
                wb_report = dict(wiki_bridge_report.get("report") or {})
                ingress_report = dict(wiki_bridge_report.get("ingress_report") or {})
                print(f"[Wiki Bridge] 抓取 {wiki_bridge_report.get('items', 0)} 条 " f"(period={wb_report.get('period')} key={wb_report.get('period_key')} " f"skip_low={wb_report.get('skipped_low_importance', 0)})")
                print(f"[Wiki Bridge Inbox] received={ingress_report.get('received', 0)} | " f"duplicate={ingress_report.get('duplicate', 0)} | " f"errors={len(ingress_report.get('errors', []))}")
        worker_reports = dict(result.get("worker_reports") or {})
        extract_report = dict(worker_reports.get("extract") or {})
        triage_report = dict(worker_reports.get("triage") or {})
        write_report = dict(worker_reports.get("write") or {})
        index_report = dict(worker_reports.get("index") or {})
        if any(worker_reports.values()):
            triage_warnings = ",".join(str(item or "").strip() for item in list(triage_report.get("warnings") or []) if str(item or "").strip()) or "none"
            vector_reason = str(index_report.get("vector_reason", "") or "").strip()
            vector_suffix = f" | vector_reason={vector_reason}" if vector_reason else ""
            print(f"[Knowledge Pipeline Compat] extract_done={extract_report.get('done', 0)} | " f"triage_done={triage_report.get('done', 0)} | " f"triage_mode={triage_report.get('triage_mode', 'unknown')} | " f"triage_warnings={triage_warnings} | " f"write_done={write_report.get('done', 0)} | " f"index_dirty={index_report.get('dirty_count', 0)} | " f"flags_cleared={index_report.get('flags_cleared', 0)}" f"{vector_suffix}")
        elif not youtube_report or not any(int(youtube_report.get(key, 0) or 0) for key in ("imported", "skipped", "failed", "receipt_count")):
            print("[Knowledge Pipeline] 所有已接入来源均无新内容")
        return True
    return False
