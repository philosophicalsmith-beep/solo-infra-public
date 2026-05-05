"""Search and QA command handlers."""

from knowledge_base.embedder import resolve_embedding_runtime_settings
from knowledge_base.qa import SearchFailureError, ask as ask_question
from knowledge_base.retriever import SearchDiagnostics, format_diagnostics_summary, search

from ._cli_shared import add_filter_arguments, add_raw_toggle_argument, build_filters as default_build_filters

_ask_handler = None
_search_handler = None


def handle_search(
    query: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    filters: dict | None = None,
    include_raw: bool = False,
) -> list[dict]:
    embedding_settings = resolve_embedding_runtime_settings(config)
    diag = SearchDiagnostics()
    results = search(
        query=query,
        conn=conn,
        collection=collection,
        api_key=embedding_settings["api_key"],
        model=embedding_settings["model"],
        base_url=embedding_settings["base_url"],
        top_k=top_k,
        filters=filters,
        include_raw=include_raw,
        diagnostics=diag,
    )

    diagnostics_line = format_diagnostics_summary(diag)
    if diagnostics_line:
        print(diagnostics_line)

    if not results:
        if diag.fts_status == "error" or diag.vector_status == "error":
            print("[搜索] 检索系统异常，未能完成搜索。请检查诊断信息。")
        else:
            print("[搜索] 未找到相关结果。请尝试换个关键词；若想把原始材料也纳入检索，请显式加 --include-raw。")
    else:
        print(f"\n{'='*60}")
        print(f"搜索结果：共 {len(results)} 条")
        print(f"{'='*60}")
        for i, result in enumerate(results, 1):
            print(f"\n--- [{i}] {result['title']} (相关度: {result['score']}) ---")
            if result.get("metadata"):
                meta = result["metadata"]
                meta_bits = []
                if meta.get("score") is not None:
                    meta_bits.append(f"归档分数: {meta['score']}")
                if meta.get("archive_reason"):
                    meta_bits.append(f"原因: {meta['archive_reason']}")
                if meta.get("run_id"):
                    meta_bits.append(f"run: {meta['run_id']}")
                if meta.get("time_sensitivity"):
                    meta_bits.append(f"时效: {meta['time_sensitivity']}")
                if meta.get("channel_name"):
                    meta_bits.append(f"频道: {meta['channel_name']}")
                if meta_bits:
                    print(" | ".join(meta_bits))
                if str(meta.get("event_signal_summary", "") or "").strip():
                    print(f"事件: {meta['event_signal_summary']}")
            preview = result["text"][:200] + "..." if len(result["text"]) > 200 else result["text"]
            print(preview)

    return results


def handle_ask(
    question: str,
    conn,
    collection,
    config: dict,
    filters: dict | None = None,
    top_k: int = 5,
    include_raw: bool = False,
) -> str:
    try:
        answer = ask_question(
            question=question,
            conn=conn,
            collection=collection,
            config=config,
            filters=filters,
            top_k=top_k,
            include_raw=include_raw,
        )
    except SearchFailureError as exc:
        print(f"\n{'='*60}")
        print(f"[问答] 检索系统故障: {exc}")
        print(f"{'='*60}")
        return str(exc)

    print(f"\n{'='*60}")
    print("AI 回答：")
    print(f"{'='*60}")
    print(answer)

    return answer


def handle_briefing_ask(
    question: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
    run_id: str | None = None,
    min_score: int | None = None,
    promotion_status: str | None = None,
    include_raw: bool = False,
) -> str:
    filters = {
        "source_type": "daily_briefing_archive",
        "source_skill": "daily-briefing",
        "run_id": run_id,
        "min_score": min_score,
        "promotion_status": promotion_status,
    }
    ask_handler = _ask_handler or handle_ask
    return ask_handler(
        question=question,
        conn=conn,
        collection=collection,
        config=config,
        filters=filters,
        top_k=top_k,
        include_raw=include_raw,
    )


def handle_youtube_ask(
    question: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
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
    include_raw: bool = False,
) -> str:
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
    ask_handler = _ask_handler or handle_ask
    return ask_handler(
        question=question,
        conn=conn,
        collection=collection,
        config=config,
        filters=filters,
        top_k=top_k,
        include_raw=include_raw,
    )


def handle_youtube_search(
    query: str,
    conn,
    collection,
    config: dict,
    top_k: int = 5,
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
    include_raw: bool = False,
) -> list[dict]:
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
    search_handler = _search_handler or handle_search
    return search_handler(
        query=query,
        conn=conn,
        collection=collection,
        config=config,
        top_k=top_k,
        filters=filters,
        include_raw=include_raw,
    )


def register_parsers(subparsers) -> None:
    search_parser = subparsers.add_parser("search", help="语义搜索")
    search_parser.add_argument("query", type=str, help="搜索查询")
    search_parser.add_argument("--top-k", type=int, default=5, help="返回结果数量")
    add_filter_arguments(search_parser)
    add_raw_toggle_argument(search_parser)

    ask_parser = subparsers.add_parser("ask", help="RAG 问答")
    ask_parser.add_argument("question", type=str, help="你的问题")
    ask_parser.add_argument("--top-k", type=int, default=5, help="返回结果数量")
    add_filter_arguments(ask_parser)
    add_raw_toggle_argument(ask_parser)

    youtube_search_parser = subparsers.add_parser("youtube-search", help="只搜索 YouTube 知识稿")
    youtube_search_parser.add_argument("query", type=str, help="搜索查询")
    youtube_search_parser.add_argument("--top-k", type=int, default=5, help="返回结果数量")
    youtube_search_parser.add_argument("--run-id", type=str, help="只看某次 YouTube intake run")
    youtube_search_parser.add_argument("--promotion-status", type=str, help="按 archived / review 过滤")
    youtube_search_parser.add_argument("--channel-name", type=str, help="只看某个频道")
    youtube_search_parser.add_argument("--video-id", type=str, help="只看某个视频 ID")
    youtube_search_parser.add_argument("--time-sensitivity", type=str, help="按时间敏感性过滤")
    youtube_search_parser.add_argument("--event-entity", type=str, help="按事件实体过滤")
    youtube_search_parser.add_argument("--has-event-signal", action="store_true", help="只看带事件信号的知识稿")
    youtube_search_parser.add_argument("--brief-generation-mode", type=str, help="按 brief 生成模式过滤，如 llm / fallback")
    youtube_search_parser.add_argument("--brief-fallback-reason", type=str, help="只看某个 fallback 原因")
    youtube_search_parser.add_argument("--qwen-model", type=str, help="只看某个生成模型的知识稿")
    youtube_search_parser.add_argument("--min-learning-value", type=int, help="只看 learning_value 大于等于该值的知识稿")
    youtube_search_parser.add_argument("--min-archive-value", type=int, help="只看 archive_value 大于等于该值的知识稿")
    youtube_search_parser.add_argument("--tag", type=str, help="按标签过滤")
    add_raw_toggle_argument(youtube_search_parser)

    briefing_ask_parser = subparsers.add_parser("briefing-ask", help="针对晨报沉淀做复盘问答")
    briefing_ask_parser.add_argument("question", type=str, help="你的问题")
    briefing_ask_parser.add_argument("--top-k", type=int, default=5, help="返回结果数量")
    briefing_ask_parser.add_argument("--run-id", type=str, help="只看某次晨报 run 的沉淀")
    briefing_ask_parser.add_argument("--min-score", type=int, help="只看 score 大于等于该值的晨报归档")
    briefing_ask_parser.add_argument("--promotion-status", type=str, help="按 archived / promote_candidate 过滤")
    add_raw_toggle_argument(briefing_ask_parser)

    youtube_ask_parser = subparsers.add_parser("youtube-ask", help="针对 YouTube 知识稿做问答")
    youtube_ask_parser.add_argument("question", type=str, help="你的问题")
    youtube_ask_parser.add_argument("--top-k", type=int, default=5, help="返回结果数量")
    youtube_ask_parser.add_argument("--run-id", type=str, help="只看某次 YouTube intake run")
    youtube_ask_parser.add_argument("--promotion-status", type=str, help="按 archived / review 过滤")
    youtube_ask_parser.add_argument("--channel-name", type=str, help="只看某个频道")
    youtube_ask_parser.add_argument("--video-id", type=str, help="只看某个视频 ID")
    youtube_ask_parser.add_argument("--time-sensitivity", type=str, help="按时间敏感性过滤")
    youtube_ask_parser.add_argument("--event-entity", type=str, help="按事件实体过滤")
    youtube_ask_parser.add_argument("--has-event-signal", action="store_true", help="只看带事件信号的知识稿")
    youtube_ask_parser.add_argument("--brief-generation-mode", type=str, help="按 brief 生成模式过滤，如 llm / fallback")
    youtube_ask_parser.add_argument("--brief-fallback-reason", type=str, help="只看某个 fallback 原因")
    youtube_ask_parser.add_argument("--qwen-model", type=str, help="只看某个生成模型的知识稿")
    youtube_ask_parser.add_argument("--min-learning-value", type=int, help="只看 learning_value 大于等于该值的知识稿")
    youtube_ask_parser.add_argument("--min-archive-value", type=int, help="只看 archive_value 大于等于该值的知识稿")
    youtube_ask_parser.add_argument("--tag", type=str, help="按标签过滤")
    add_raw_toggle_argument(youtube_ask_parser)


def run_cli(args, *, handlers, conn, collection, config, build_filters=None) -> bool:
    build_filters_fn = build_filters or default_build_filters

    if args.command == "search":
        handlers.handle_search(
            query=args.query,
            conn=conn,
            collection=collection,
            config=config,
            top_k=args.top_k,
            filters=build_filters_fn(args),
            include_raw=args.include_raw,
        )
        return True

    if args.command == "ask":
        handlers.handle_ask(
            question=args.question,
            conn=conn,
            collection=collection,
            config=config,
            filters=build_filters_fn(args),
            top_k=args.top_k,
            include_raw=args.include_raw,
        )
        return True

    if args.command == "youtube-search":
        handlers.handle_youtube_search(
            query=args.query,
            conn=conn,
            collection=collection,
            config=config,
            top_k=args.top_k,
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
            include_raw=args.include_raw,
        )
        return True

    if args.command == "briefing-ask":
        handlers.handle_briefing_ask(
            question=args.question,
            conn=conn,
            collection=collection,
            config=config,
            top_k=args.top_k,
            run_id=args.run_id,
            min_score=args.min_score,
            promotion_status=args.promotion_status,
            include_raw=args.include_raw,
        )
        return True

    if args.command == "youtube-ask":
        handlers.handle_youtube_ask(
            question=args.question,
            conn=conn,
            collection=collection,
            config=config,
            top_k=args.top_k,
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
            include_raw=args.include_raw,
        )
        return True

    return False
