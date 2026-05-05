"""Import and material-management command handlers."""

import hashlib
from collections import defaultdict

from knowledge_base.chunker import chunk_text
from knowledge_base.embedder import embed_texts, resolve_embedding_runtime_settings
from knowledge_base.extractor import extract_from_file, extract_from_url
from knowledge_base.human_notes import write_briefing_note, write_youtube_note
from knowledge_base.store import (
    delete_document,
    document_exists,
    get_document,
    list_all_documents,
    list_documents,
    save_document,
)
from knowledge_base.youtube_receipts import list_youtube_receipts
from knowledge_base.youtube_run_audit import build_youtube_run_audit, list_recent_youtube_run_audits

from ._youtube_common import _youtube_doc_matches

_youtube_note_handler = None


def handle_import(
    conn,
    collection,
    config: dict,
    url: str | None,
    file_path: str | None,
    tags: list[str],
) -> bool:
    if not url and not file_path:
        raise ValueError("请指定 --url 或 --file 参数")

    if url:
        extracted = extract_from_url(url)
        source_type = "url"
    else:
        normalized_file_path = str(file_path or "").strip()
        if not normalized_file_path:
            raise ValueError("请指定有效的 --file 路径")
        extracted = extract_from_file(normalized_file_path)
        source_type = "file"

    content_hash = hashlib.sha256(extracted["text"].encode("utf-8")).hexdigest()

    if url and document_exists(conn, url=url):
        print(f"[导入] URL 已存在，跳过: {url}")
        return False

    if document_exists(conn, content_hash=content_hash):
        print("[导入] 内容已存在（哈希匹配），跳过")
        return False

    chunks = chunk_text(extracted["text"])
    if not chunks:
        print("[导入] 提取内容为空，跳过")
        return False

    embedding_settings = resolve_embedding_runtime_settings(config)
    embeddings = embed_texts(
        chunks,
        api_key=embedding_settings["api_key"],
        model=embedding_settings["model"],
        base_url=embedding_settings["base_url"],
        provider=embedding_settings.get("provider"),
    )

    doc = {
        "title": extracted["title"],
        "url": extracted.get("url", ""),
        "source_type": source_type,
        "content_hash": content_hash,
        "tags": tags,
    }
    doc_id = save_document(
        conn,
        collection,
        doc,
        chunks,
        embeddings,
        archive_path=config.get("archive_documents_path", ""),
        original_content=extracted["text"],
    )

    print(f"[导入] 成功！文档 ID: {doc_id} | 标题: {extracted['title']} | 分块: {len(chunks)}")
    return True


def handle_briefing_note(
    conn,
    config: dict,
    limit: int = 20,
    run_id: str | None = None,
    min_score: int | None = None,
    promotion_status: str | None = None,
) -> dict[str, object]:
    filters = {
        "source_type": "daily_briefing_archive",
        "source_skill": "daily-briefing",
        "run_id": run_id,
        "min_score": min_score,
        "promotion_status": promotion_status,
    }
    docs = list_documents(conn, limit=limit, filters=filters)
    if not docs:
        print("[晨报笔记] 暂无可生成的晨报沉淀。")
        return {"status": "skipped", "note_path": "", "run_id": run_id or "", "count": 0}

    grouped_docs: dict[str, list[dict]] = defaultdict(list)
    for doc in docs:
        doc_run_id = (doc.get("metadata", {}) or {}).get("run_id", "unknown-run")
        grouped_docs[doc_run_id].append(doc)

    selected_run_id = run_id or next(iter(grouped_docs))
    selected_docs = grouped_docs.get(selected_run_id, [])
    note_path = write_briefing_note(
        config["human_notes_path"],
        selected_docs,
        run_id=selected_run_id,
    )
    print(f"[晨报笔记] 已生成: {note_path} | 条目: {len(selected_docs)}")
    return {
        "status": "generated",
        "note_path": note_path,
        "run_id": selected_run_id,
        "count": len(selected_docs),
    }


def handle_youtube_note(
    conn,
    config: dict,
    limit: int = 20,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    qwen_model: str | None = None,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    tag: str | None = None,
) -> dict:
    filters = {
        "source_type": "youtube_video_brief",
        "source_skill": "youtube-knowledge-intake",
        "run_id": run_id,
        "promotion_status": promotion_status,
        "tag": tag,
        "channel_name": channel_name,
        "video_id": video_id,
        "time_sensitivity": time_sensitivity,
        "event_entity": event_entity,
        "has_event_signal": has_event_signal,
        "brief_generation_mode": brief_generation_mode,
        "brief_fallback_reason": brief_fallback_reason,
        "qwen_model": qwen_model,
        "min_learning_value": min_learning_value,
        "min_archive_value": min_archive_value,
    }
    docs = list_documents(conn, limit=limit, filters=filters)
    if not docs:
        print("[YouTube 笔记] 暂无可生成的 YouTube 知识稿。")
        return {"status": "skipped", "note_path": "", "run_id": run_id or "", "count": 0}

    grouped_docs: dict[str, list[dict]] = defaultdict(list)
    for doc in docs:
        doc_run_id = (doc.get("metadata", {}) or {}).get("run_id", "unknown-run")
        grouped_docs[doc_run_id].append(doc)

    selected_run_id = run_id or next(iter(grouped_docs))
    selected_docs = grouped_docs.get(selected_run_id, [])
    note_path = write_youtube_note(
        config["human_notes_path"],
        selected_docs,
        run_id=selected_run_id,
    )
    print(f"[YouTube 笔记] 已生成: {note_path} | 条目: {len(selected_docs)}")
    return {
        "status": "generated",
        "note_path": note_path,
        "run_id": selected_run_id,
        "count": len(selected_docs),
    }


def handle_youtube_receipts(
    config: dict,
    run_id: str | None = None,
    limit: int = 20,
) -> dict:
    result = list_youtube_receipts(
        config.get("youtube_staging_receipts_path", ""),
        run_id=run_id,
        limit=limit,
    )
    if result["receipt_count"] == 0:
        print("[YouTube 回执] 暂无导入回执。")
        return result

    summary = result.get("summary", {})
    print(
        "[YouTube 回执] "
        f"receipt_count={result['receipt_count']} "
        f"imported={summary.get('imported', 0)} "
        f"skipped={summary.get('skipped', 0)} "
        f"failed={summary.get('failed', 0)}"
    )
    for item in result.get("receipts", []):
        print(
            "- "
            f"run_id={item.get('run_id', '')} "
            f"imported={item.get('imported', 0)} "
            f"skipped={item.get('skipped', 0)} "
            f"failed={item.get('failed', 0)}"
        )
    return result


def handle_youtube_run_audit(
    conn,
    config: dict,
    run_id: str,
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    documents = list_all_documents(
        conn,
        filters={
            "source_type": "youtube_video_brief",
            "run_id": run_id,
        },
    )
    result = build_youtube_run_audit(
        receipts_path=config.get("youtube_staging_receipts_path", ""),
        run_id=run_id,
        current_documents=documents,
        include_documents=include_documents,
        document_limit=document_limit,
    )
    if result["status"] == "missing_receipt":
        print(f"[YouTube Run Audit] run_id={run_id} 未找到对应回执。")
        return result

    drift = result.get("drift", {})
    print(
        "[YouTube Run Audit] "
        f"run_id={result['run_id']} "
        f"imported={result['summary'].get('imported', 0)} "
        f"current_docs={result.get('current_doc_count', 0)} "
        f"drift_status={result.get('drift_status', 'unknown')}"
    )
    print(
        "- "
        f"missing_docs={drift.get('missing_docs', 0)} "
        f"extra_docs={drift.get('extra_docs', 0)}"
    )
    print(
        "- "
        f"severity={result.get('severity', 'unknown')} "
        f"primary_issue={result.get('primary_issue', 'unknown')}"
    )
    for hint in result.get("remediation_hints", []):
        print(f"  · hint={hint}")
    if include_documents and result.get("documents"):
        for item in result.get("documents", []):
            print(
                "  · "
                f"doc_id={item.get('id', '')} "
                f"title={item.get('title', '')}"
            )
    return result


def handle_youtube_run_history(
    conn,
    config: dict,
    limit: int = 10,
    drift_only: bool = False,
    include_documents: bool = False,
    document_limit: int = 20,
) -> dict:
    documents = list_all_documents(
        conn,
        filters={
            "source_type": "youtube_video_brief",
        },
    )
    result = list_recent_youtube_run_audits(
        receipts_path=config.get("youtube_staging_receipts_path", ""),
        current_documents=documents,
        limit=limit,
        drift_only=drift_only,
        include_documents=include_documents,
        document_limit=document_limit,
    )
    summary = result.get("summary", {})
    print(
        "[YouTube Run History] "
        f"run_count={result.get('run_count', 0)} "
        f"in_sync={summary.get('in_sync', 0)} "
        f"drifted={summary.get('drifted', 0)}"
    )
    for item in result.get("runs", []):
        print(
            "- "
            f"run_id={item.get('run_id', '')} "
            f"drift_status={item.get('drift_status', 'unknown')} "
            f"imported={item.get('summary', {}).get('imported', 0)} "
            f"current_docs={item.get('summary', {}).get('current_docs', 0)}"
        )
    return result


def handle_youtube_ops_review(
    conn,
    config: dict,
    run_id: str | None = None,
    limit: int = 10,
    document_limit: int = 5,
    write_note: bool = False,
) -> dict:
    documents = list_all_documents(
        conn,
        filters={
            "source_type": "youtube_video_brief",
        },
    )
    history = list_recent_youtube_run_audits(
        receipts_path=config.get("youtube_staging_receipts_path", ""),
        current_documents=documents,
        limit=limit,
    )

    runs = list(history.get("runs", []) or [])
    focus_run_id = str(run_id or "").strip()
    focus_reason = "no_recent_runs"
    if focus_run_id:
        focus_reason = "explicit_run_id"
    elif runs:
        drifted_runs = [item for item in runs if item.get("drift_status") == "drifted"]
        if drifted_runs:
            selected_run = max(drifted_runs, key=_youtube_ops_review_priority_key)
            focus_run_id = str(selected_run.get("run_id", "") or "")
            focus_reason = "highest_priority_drift"
        else:
            focus_run_id = str((runs[0]).get("run_id", "") or "")
            focus_reason = "latest_run"

    focus_audit = None
    note_result = None
    if focus_run_id:
        grouped_documents = [
            doc for doc in documents
            if str((doc.get("metadata", {}) or {}).get("run_id", "") or "") == focus_run_id
        ]
        focus_audit = build_youtube_run_audit(
            receipts_path=config.get("youtube_staging_receipts_path", ""),
            run_id=focus_run_id,
            current_documents=grouped_documents,
            include_documents=True,
            document_limit=document_limit,
        )
        if write_note:
            note_handler = _youtube_note_handler or handle_youtube_note
            note_result = note_handler(
                conn=conn,
                config=config,
                limit=max(10, document_limit),
                run_id=focus_run_id,
            )

    print(
        "[YouTube Ops Review] "
        f"run_count={history.get('run_count', 0)} "
        f"focus_run_id={focus_run_id or 'none'} "
        f"focus_reason={focus_reason}"
    )
    summary = history.get("summary", {})
    print(
        "- "
        f"in_sync={summary.get('in_sync', 0)} "
        f"drifted={summary.get('drifted', 0)} "
        f"missing_receipt={summary.get('missing_receipt', 0)}"
    )
    if focus_audit:
        print(
            "- "
            f"focus_reason={focus_reason} "
            f"focus_drift_status={focus_audit.get('drift_status', 'unknown')} "
            f"severity={focus_audit.get('severity', 'unknown')} "
            f"imported={focus_audit.get('summary', {}).get('imported', 0)} "
            f"current_docs={focus_audit.get('summary', {}).get('current_docs', 0)}"
        )
        for hint in focus_audit.get("remediation_hints", []):
            print(f"  · hint={hint}")
    if note_result and note_result.get("note_path"):
        print(f"- note_path={note_result.get('note_path', '')}")

    return {
        "focus_run_id": focus_run_id,
        "focus_reason": focus_reason,
        "history": history,
        "focus_audit": focus_audit,
        "note": note_result,
    }


def _youtube_ops_review_priority_key(run: dict) -> tuple[int, int, int, int]:
    severity_rank = {
        "critical": 3,
        "warning": 2,
        "notice": 1,
        "ok": 1,
        "unknown": 0,
    }
    drift = run.get("drift", {}) or {}
    summary = run.get("summary", {}) or {}
    priority_score = run.get("priority_score")
    if priority_score is None and str(run.get("drift_status", "") or "") == "drifted":
        priority_score = 1
    return (
        int(priority_score or 0),
        severity_rank.get(str(run.get("severity", "unknown") or "unknown"), 0),
        int(drift.get("missing_docs", 0) or 0) + int(drift.get("extra_docs", 0) or 0),
        int(summary.get("imported", 0) or 0),
    )


def handle_youtube_delete(
    conn,
    collection,
    config: dict,
    *,
    doc_id: str | None = None,
    run_id: str | None = None,
    channel_name: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    limit: int = 20,
    dry_run: bool = False,
    delete_archive: bool = False,
) -> dict:
    if not any([doc_id, run_id, channel_name, brief_generation_mode, brief_fallback_reason]):
        raise ValueError("youtube-delete 至少需要一个选择条件，例如 --doc-id 或 --run-id")

    matched_docs: list[dict] = []

    if doc_id:
        doc = get_document(conn, doc_id)
        if doc and doc.get("source_type") == "youtube_video_brief":
            matched_docs = [doc]
        matched_total = len(matched_docs)
    else:
        filters = {
            "source_type": "youtube_video_brief",
            "source_skill": "youtube-knowledge-intake",
            "run_id": run_id,
        }
        docs = list_all_documents(conn, filters=filters)
        all_matched_docs = [
            doc
            for doc in docs
            if _youtube_doc_matches(
                doc,
                channel_name=channel_name,
                discovery_source=None,
                min_learning_value=None,
                min_archive_value=None,
                qwen_model=None,
                brief_generation_mode=brief_generation_mode,
                brief_fallback_reason=brief_fallback_reason,
                fallback_only=False,
            )
        ]
        matched_total = len(all_matched_docs)
        matched_docs = all_matched_docs[:limit]
    if doc_id:
        matched_total = len(matched_docs)

    truncated = matched_total > len(matched_docs)

    if dry_run:
        return {
            "matched": len(matched_docs),
            "matched_total": matched_total,
            "truncated": truncated,
            "deleted": 0,
            "archive_deleted": 0,
            "doc_ids": [doc.get("id", "") for doc in matched_docs],
        }

    deleted = 0
    archive_deleted = 0
    doc_ids: list[str] = []
    for doc in matched_docs:
        result = delete_document(
            conn,
            collection,
            doc["id"],
            archive_path=config.get("archive_documents_path", ""),
            delete_archive=delete_archive,
        )
        if result.get("deleted"):
            deleted += 1
            doc_ids.append(doc["id"])
        if result.get("archive_deleted"):
            archive_deleted += 1

    return {
        "matched": len(matched_docs),
        "matched_total": matched_total,
        "truncated": truncated,
        "deleted": deleted,
        "archive_deleted": archive_deleted,
        "doc_ids": doc_ids,
    }


def register_parsers(subparsers) -> None:
    import_parser = subparsers.add_parser("import", help="导入文档")
    import_parser.add_argument("--url", type=str, help="从 URL 导入")
    import_parser.add_argument("--file", type=str, dest="file_path", help="从本地文件导入")
    import_parser.add_argument("--tags", type=str, default="", help="标签，逗号分隔（如 python,架构）")

    youtube_note_parser = subparsers.add_parser("youtube-note", help="生成 YouTube 知识稿的人类可读 Markdown 笔记")
    youtube_note_parser.add_argument("--limit", type=int, default=20, help="最大使用文档数量")
    youtube_note_parser.add_argument("--run-id", type=str, help="只为某次 YouTube intake run 生成笔记")
    youtube_note_parser.add_argument("--promotion-status", type=str, help="按 archived / review 过滤")
    youtube_note_parser.add_argument("--channel-name", type=str, help="只看某个频道")
    youtube_note_parser.add_argument("--video-id", type=str, help="只看某个视频 ID")
    youtube_note_parser.add_argument("--time-sensitivity", type=str, help="按时间敏感性过滤")
    youtube_note_parser.add_argument("--event-entity", type=str, help="按事件实体过滤")
    youtube_note_parser.add_argument("--has-event-signal", action="store_true", help="只看带事件信号的知识稿")
    youtube_note_parser.add_argument("--brief-generation-mode", type=str, help="按 brief 生成模式过滤，如 llm / fallback")
    youtube_note_parser.add_argument("--brief-fallback-reason", type=str, help="只看某个 fallback 原因")
    youtube_note_parser.add_argument("--qwen-model", type=str, help="只看某个生成模型的知识稿")
    youtube_note_parser.add_argument("--min-learning-value", type=int, help="只看 learning_value 大于等于该值的知识稿")
    youtube_note_parser.add_argument("--min-archive-value", type=int, help="只看 archive_value 大于等于该值的知识稿")
    youtube_note_parser.add_argument("--tag", type=str, help="按标签过滤")

    youtube_receipts_parser = subparsers.add_parser("youtube-receipts", help="查看 YouTube staging import receipts")
    youtube_receipts_parser.add_argument("--run-id", type=str, help="只看某次 YouTube intake run 的回执")
    youtube_receipts_parser.add_argument("--limit", type=int, default=20, help="最多读取多少条回执")

    youtube_run_audit_parser = subparsers.add_parser("youtube-run-audit", help="对账某次 YouTube intake run 的 receipt 与当前 KB 文档")
    youtube_run_audit_parser.add_argument("--run-id", type=str, required=True, help="要对账的 YouTube intake run_id")
    youtube_run_audit_parser.add_argument("--show-documents", action="store_true", help="输出命中的当前 KB 文档预览")
    youtube_run_audit_parser.add_argument("--document-limit", type=int, default=20, help="文档预览最多输出多少条")

    youtube_run_history_parser = subparsers.add_parser("youtube-run-history", help="汇总最近 YouTube intake runs 的 receipt 与当前 KB 对账状态")
    youtube_run_history_parser.add_argument("--limit", type=int, default=10, help="最多查看多少个最近 runs")
    youtube_run_history_parser.add_argument("--drift-only", action="store_true", help="只显示 drifted 的 runs")
    youtube_run_history_parser.add_argument("--show-documents", action="store_true", help="输出每个 run 的当前 KB 文档预览")
    youtube_run_history_parser.add_argument("--document-limit", type=int, default=5, help="每个 run 最多输出多少条文档预览")

    youtube_ops_review_parser = subparsers.add_parser("youtube-ops-review", help="单入口巡检最近 YouTube runs，并自动聚焦重点 run")
    youtube_ops_review_parser.add_argument("--run-id", type=str, help="显式指定要下钻的 run_id")
    youtube_ops_review_parser.add_argument("--limit", type=int, default=10, help="最多查看多少个最近 runs")
    youtube_ops_review_parser.add_argument("--document-limit", type=int, default=5, help="focus run 最多输出多少条文档预览")
    youtube_ops_review_parser.add_argument("--write-note", action="store_true", help="同时为 focus run 生成人类可读笔记")

    youtube_delete_parser = subparsers.add_parser("youtube-delete", help="清理已导入的 YouTube 知识稿（默认不删 archive）")
    youtube_delete_parser.add_argument("--doc-id", type=str, help="删除指定文档 ID")
    youtube_delete_parser.add_argument("--run-id", type=str, help="删除某次 YouTube intake run 导入的知识稿")
    youtube_delete_parser.add_argument("--channel-name", type=str, help="只删某个频道的知识稿")
    youtube_delete_parser.add_argument("--brief-generation-mode", type=str, help="按生成模式过滤，如 llm / fallback")
    youtube_delete_parser.add_argument("--brief-fallback-reason", type=str, help="只删某个 fallback 原因")
    youtube_delete_parser.add_argument("--limit", type=int, default=20, help="最多处理多少篇")
    youtube_delete_parser.add_argument("--dry-run", action="store_true", help="只预览命中结果，不实际删除")
    youtube_delete_parser.add_argument("--delete-archive", action="store_true", help="同时删除 archive 文档文件，风险更高")

    briefing_note_parser = subparsers.add_parser("briefing-note", help="生成晨报沉淀的人类可读 Markdown 笔记")
    briefing_note_parser.add_argument("--limit", type=int, default=20, help="最大使用文档数量")
    briefing_note_parser.add_argument("--run-id", type=str, help="只为某次晨报 run 生成笔记")
    briefing_note_parser.add_argument("--min-score", type=int, help="只纳入 score 大于等于该值的晨报归档")
    briefing_note_parser.add_argument("--promotion-status", type=str, help="按 archived / promote_candidate 过滤")


def run_cli(args, *, handlers, conn, collection, config, build_filters=None) -> bool:
    del build_filters

    if args.command == "import":
        tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
        handlers.handle_import(
            conn=conn,
            collection=collection,
            config=config,
            url=args.url,
            file_path=args.file_path,
            tags=tags,
        )
        return True

    if args.command == "briefing-note":
        handlers.handle_briefing_note(
            conn=conn,
            config=config,
            limit=args.limit,
            run_id=args.run_id,
            min_score=args.min_score,
            promotion_status=args.promotion_status,
        )
        return True

    if args.command == "youtube-note":
        handlers.handle_youtube_note(
            conn=conn,
            config=config,
            limit=args.limit,
            run_id=args.run_id,
            promotion_status=args.promotion_status,
            channel_name=args.channel_name,
            video_id=args.video_id,
            time_sensitivity=args.time_sensitivity,
            event_entity=args.event_entity,
            has_event_signal=args.has_event_signal,
            brief_generation_mode=args.brief_generation_mode,
            brief_fallback_reason=args.brief_fallback_reason,
            qwen_model=args.qwen_model,
            min_learning_value=args.min_learning_value,
            min_archive_value=args.min_archive_value,
            tag=args.tag,
        )
        return True

    if args.command == "youtube-receipts":
        handlers.handle_youtube_receipts(
            config=config,
            run_id=args.run_id,
            limit=args.limit,
        )
        return True

    if args.command == "youtube-run-audit":
        handlers.handle_youtube_run_audit(
            conn=conn,
            config=config,
            run_id=args.run_id,
            include_documents=args.show_documents,
            document_limit=args.document_limit,
        )
        return True

    if args.command == "youtube-run-history":
        handlers.handle_youtube_run_history(
            conn=conn,
            config=config,
            limit=args.limit,
            drift_only=args.drift_only,
            include_documents=args.show_documents,
            document_limit=args.document_limit,
        )
        return True

    if args.command == "youtube-ops-review":
        handlers.handle_youtube_ops_review(
            conn=conn,
            config=config,
            run_id=args.run_id,
            limit=args.limit,
            document_limit=args.document_limit,
            write_note=args.write_note,
        )
        return True

    if args.command == "youtube-delete":
        result = handlers.handle_youtube_delete(
            conn=conn,
            collection=collection,
            config=config,
            doc_id=args.doc_id,
            run_id=args.run_id,
            channel_name=args.channel_name,
            brief_generation_mode=args.brief_generation_mode,
            brief_fallback_reason=args.brief_fallback_reason,
            limit=args.limit,
            dry_run=args.dry_run,
            delete_archive=args.delete_archive,
        )
        print(
            "[YouTube Delete] "
            f"本次处理: {result['matched']} | 总命中: {result.get('matched_total', result['matched'])} | "
            f"截断: {'yes' if result.get('truncated') else 'no'} | 删除: {result['deleted']} | "
            f"archive 删除: {result['archive_deleted']}"
        )
        return True

    return False
