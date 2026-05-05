"""Administrative and list-oriented command handlers."""

from knowledge_base.store import list_documents
from knowledge_base.vector_repair import repair_stored_vectors

from ._youtube_common import _youtube_doc_matches
from ._cli_shared import add_filter_arguments


def _print_documents(title: str, docs: list[dict]) -> None:
    print(f"\n{'='*60}")
    print(f"{title}（共 {len(docs)} 篇）")
    print(f"{'='*60}")
    for i, doc in enumerate(docs, 1):
        _print_document(i, doc)


def _print_document(index: int, doc: dict) -> None:
    source = doc.get("url", "") or doc.get("source_type", "")
    tags = doc.get("tags", [])
    tags_str = f" [{', '.join(tags)}]" if tags else ""
    print(f"  {index}. {doc['title']}{tags_str}")
    print(f"     来源: {source} | 分块: {doc['chunk_count']} | 时间: {doc['created_at'][:10]}")
    metadata = doc.get("metadata", {})
    meta_bits = []
    if metadata.get("score") is not None:
        meta_bits.append(f"归档分数: {metadata['score']}")
    if metadata.get("archive_reason"):
        meta_bits.append(f"原因: {metadata['archive_reason']}")
    if metadata.get("promotion_status"):
        meta_bits.append(f"状态: {metadata['promotion_status']}")
    if metadata.get("run_id"):
        meta_bits.append(f"run: {metadata['run_id']}")
    if metadata.get("channel_name"):
        meta_bits.append(f"频道: {metadata['channel_name']}")
    if metadata.get("discovery_source"):
        meta_bits.append(f"发现: {metadata['discovery_source']}")
    if metadata.get("learning_value") not in (None, ""):
        meta_bits.append(f"学习值: {metadata['learning_value']}")
    if metadata.get("archive_value") not in (None, ""):
        meta_bits.append(f"归档值: {metadata['archive_value']}")
    if metadata.get("qwen_model"):
        meta_bits.append(f"模型: {metadata['qwen_model']}")
    if metadata.get("qwen_timeout_seconds") not in (None, ""):
        meta_bits.append(f"超时: {metadata['qwen_timeout_seconds']}s")
    if metadata.get("brief_generation_mode"):
        meta_bits.append(f"生成: {metadata['brief_generation_mode']}")
    if metadata.get("brief_fallback_reason"):
        meta_bits.append(f"回退: {metadata['brief_fallback_reason']}")
    if metadata.get("time_sensitivity"):
        meta_bits.append(f"时效: {metadata['time_sensitivity']}")
    if meta_bits:
        print(f"     {' | '.join(meta_bits)}")
    event_signal_summary = str(metadata.get("event_signal_summary", "") or "").strip()
    if event_signal_summary:
        print(f"     事件: {event_signal_summary}")
    event_entities = metadata.get("event_entities") or []
    if isinstance(event_entities, str):
        event_entities = [event_entities]
    event_entities = [str(item).strip() for item in event_entities if str(item).strip()]
    if event_entities:
        print(f"     实体: {', '.join(event_entities)}")


def handle_list(conn, limit: int = 20, filters: dict | None = None) -> list[dict]:
    docs = list_documents(conn, limit=limit, filters=filters)

    if not docs:
        print("[列表] 知识库为空，请先导入文档。")
    else:
        _print_documents("最近导入的文档", docs)

    return docs


def handle_briefing_list(
    conn,
    limit: int = 20,
    min_score: int | None = None,
    run_id: str | None = None,
    promotion_status: str | None = None,
) -> list[dict]:
    filters = {
        "source_type": "daily_briefing_archive",
        "source_skill": "daily-briefing",
        "min_score": min_score,
        "run_id": run_id,
        "promotion_status": promotion_status,
    }
    docs = list_documents(conn, limit=limit, filters=filters)

    if not docs:
        print("[晨报归档] 暂无匹配结果。")
        return docs

    print(f"\n{'='*60}")
    print(f"最近晨报沉淀（共 {len(docs)} 篇）")
    print(f"{'='*60}")
    current_run_id = None
    index = 1
    for doc in docs:
        metadata = doc.get("metadata", {})
        doc_run_id = metadata.get("run_id", "unknown-run")
        if doc_run_id != current_run_id:
            current_run_id = doc_run_id
            print(f"\n[{current_run_id}]")
        _print_document(index, doc)
        index += 1

    return docs


def handle_youtube_list(
    conn,
    limit: int = 20,
    run_id: str | None = None,
    promotion_status: str | None = None,
    channel_name: str | None = None,
    video_id: str | None = None,
    discovery_source: str | None = None,
    time_sensitivity: str | None = None,
    event_entity: str | None = None,
    has_event_signal: bool = False,
    min_learning_value: int | None = None,
    min_archive_value: int | None = None,
    qwen_model: str | None = None,
    brief_generation_mode: str | None = None,
    brief_fallback_reason: str | None = None,
    fallback_only: bool = False,
    tag: str | None = None,
) -> list[dict]:
    filters = {
        "source_type": "youtube_video_brief",
        "source_skill": "youtube-knowledge-intake",
        "run_id": run_id,
        "promotion_status": promotion_status,
        "tag": tag,
    }
    scan_limit = max(limit * 5, 50)
    docs = list_documents(conn, limit=scan_limit, filters=filters)
    filtered_docs = [
        doc
        for doc in docs
        if _youtube_doc_matches(
            doc,
            channel_name=channel_name,
            video_id=video_id,
            discovery_source=discovery_source,
            time_sensitivity=time_sensitivity,
            event_entity=event_entity,
            has_event_signal=has_event_signal,
            min_learning_value=min_learning_value,
            min_archive_value=min_archive_value,
            qwen_model=qwen_model,
            brief_generation_mode=brief_generation_mode,
            brief_fallback_reason=brief_fallback_reason,
            fallback_only=fallback_only,
        )
    ][:limit]

    if not filtered_docs:
        print("[YouTube 列表] 暂无匹配结果。")
        return filtered_docs

    _print_documents("最近 YouTube 知识稿", filtered_docs)
    return filtered_docs


def handle_repair_vectors(
    conn,
    collection,
    config: dict,
    doc_id: str | None = None,
    limit: int = 20,
    dry_run: bool = False,
) -> dict:
    return repair_stored_vectors(
        conn=conn,
        collection=collection,
        config=config,
        doc_id=doc_id,
        limit=limit,
        dry_run=dry_run,
    )


def register_parsers(subparsers) -> None:
    list_parser = subparsers.add_parser("list", help="列出最近导入的文档")
    list_parser.add_argument("--limit", type=int, default=20, help="最大显示数量")
    add_filter_arguments(list_parser)

    briefing_list_parser = subparsers.add_parser("briefing-list", help="列出最近晨报沉淀的文档")
    briefing_list_parser.add_argument("--limit", type=int, default=20, help="最大显示数量")
    briefing_list_parser.add_argument("--min-score", type=int, help="只看 score 大于等于该值的晨报归档")
    briefing_list_parser.add_argument("--run-id", type=str, help="只看某次晨报 run 的沉淀")
    briefing_list_parser.add_argument("--promotion-status", type=str, help="按 archived / promote_candidate 过滤")

    youtube_list_parser = subparsers.add_parser("youtube-list", help="列出最近导入的 YouTube 知识稿")
    youtube_list_parser.add_argument("--limit", type=int, default=20, help="最大显示数量")
    youtube_list_parser.add_argument("--run-id", type=str, help="只看某次 YouTube intake run")
    youtube_list_parser.add_argument("--promotion-status", type=str, help="按 archived / review 过滤")
    youtube_list_parser.add_argument("--channel-name", type=str, help="只看某个频道")
    youtube_list_parser.add_argument("--video-id", type=str, help="只看某个视频 ID")
    youtube_list_parser.add_argument("--discovery-source", type=str, help="按发现来源过滤，如 atom_feed / channel_videos_page")
    youtube_list_parser.add_argument("--time-sensitivity", type=str, help="按时间敏感性过滤，如 timely / evergreen")
    youtube_list_parser.add_argument("--event-entity", type=str, help="按事件实体过滤")
    youtube_list_parser.add_argument("--has-event-signal", action="store_true", help="只看带事件信号的知识稿")
    youtube_list_parser.add_argument("--min-learning-value", type=int, help="只看 learning_value 大于等于该值的知识稿")
    youtube_list_parser.add_argument("--min-archive-value", type=int, help="只看 archive_value 大于等于该值的知识稿")
    youtube_list_parser.add_argument("--qwen-model", type=str, help="只看某个生成模型的知识稿")
    youtube_list_parser.add_argument("--brief-generation-mode", type=str, help="按 brief 生成模式过滤，如 llm / fallback")
    youtube_list_parser.add_argument("--brief-fallback-reason", type=str, help="只看某个 fallback 原因")
    youtube_list_parser.add_argument("--fallback-only", action="store_true", help="只看 fallback 生成的知识稿")
    youtube_list_parser.add_argument("--tag", type=str, help="按标签过滤")

    repair_parser = subparsers.add_parser("repair-vectors", help="修复缺失或不完整的向量索引")
    repair_parser.add_argument("--doc-id", type=str, help="只修复指定文档 ID")
    repair_parser.add_argument("--limit", type=int, default=20, help="最多处理多少个缺向量文档")
    repair_parser.add_argument("--dry-run", action="store_true", help="只检查，不实际重建")


def run_cli(args, *, handlers, conn, collection, config, build_filters) -> bool:
    if args.command == "list":
        handlers.handle_list(conn=conn, limit=args.limit, filters=build_filters(args))
        return True

    if args.command == "briefing-list":
        handlers.handle_briefing_list(
            conn=conn,
            limit=args.limit,
            min_score=args.min_score,
            run_id=args.run_id,
            promotion_status=args.promotion_status,
        )
        return True

    if args.command == "youtube-list":
        handlers.handle_youtube_list(
            conn=conn,
            limit=args.limit,
            run_id=args.run_id,
            promotion_status=args.promotion_status,
            channel_name=args.channel_name,
            video_id=args.video_id,
            discovery_source=args.discovery_source,
            time_sensitivity=args.time_sensitivity,
            event_entity=args.event_entity,
            has_event_signal=args.has_event_signal,
            min_learning_value=args.min_learning_value,
            min_archive_value=args.min_archive_value,
            qwen_model=args.qwen_model,
            brief_generation_mode=args.brief_generation_mode,
            brief_fallback_reason=args.brief_fallback_reason,
            fallback_only=args.fallback_only,
            tag=args.tag,
        )
        return True

    if args.command == "repair-vectors":
        result = handlers.handle_repair_vectors(
            conn=conn,
            collection=collection,
            config=config,
            doc_id=args.doc_id,
            limit=args.limit,
            dry_run=args.dry_run,
        )
        print(
            "[Repair] 本次修复 | "
            f"扫描: {result['scanned']} | 修复: {result['repaired']} | "
            f"跳过: {result['skipped']} | 失败: {result['failed']}"
        )
        return True

    return False
