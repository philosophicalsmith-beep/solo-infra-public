"""Shared CLI argument helpers for run_kb command modules."""


def add_filter_arguments(subparser) -> None:
    """为 list/search 共享的元数据过滤参数。"""
    subparser.add_argument("--source-type", type=str, help="按 source_type 过滤")
    subparser.add_argument("--source-skill", type=str, help="按 source_skill 过滤")
    subparser.add_argument("--archive-reason", type=str, help="按 archive_reason 过滤")
    subparser.add_argument("--promotion-status", type=str, help="按 promotion_status 过滤")
    subparser.add_argument("--run-id", type=str, help="按 run_id 过滤")
    subparser.add_argument("--min-score", type=int, help="只看 score 大于等于该值的归档")
    subparser.add_argument("--tag", type=str, help="按标签过滤")
    subparser.add_argument("--ai-category", type=str, help="按 ai_category 过滤")
    subparser.add_argument("--briefing-only", action="store_true", help="只查询晨报沉淀资产")
    subparser.add_argument("--youtube-only", action="store_true", help="只查询 YouTube 知识稿")
    subparser.add_argument("--channel-name", type=str, help="按频道名称过滤")
    subparser.add_argument("--video-id", type=str, help="按 YouTube video_id 过滤")
    subparser.add_argument("--time-sensitivity", type=str, help="按时间敏感性过滤，如 timely / evergreen")
    subparser.add_argument("--event-entity", type=str, help="按事件实体过滤")
    subparser.add_argument("--has-event-signal", action="store_true", help="只看带事件信号摘要或实体的文档")
    subparser.add_argument("--brief-generation-mode", type=str, help="按 brief 生成模式过滤，如 llm / fallback")
    subparser.add_argument("--brief-fallback-reason", type=str, help="按 brief fallback 原因过滤")
    subparser.add_argument("--qwen-model", type=str, help="按生成模型过滤")
    subparser.add_argument("--min-learning-value", type=int, help="只看 learning_value 大于等于该值的文档")
    subparser.add_argument("--min-archive-value", type=int, help="只看 archive_value 大于等于该值的文档")


def add_raw_toggle_argument(subparser) -> None:
    subparser.add_argument(
        "--include-raw",
        action="store_true",
        help="显式把未晋升 CKR 的原始材料也纳入检索；默认只返回 CKR 正式知识",
    )


def build_filters(args) -> dict:
    filters = {
        "source_type": getattr(args, "source_type", None),
        "source_skill": getattr(args, "source_skill", None),
        "archive_reason": getattr(args, "archive_reason", None),
        "promotion_status": getattr(args, "promotion_status", None),
        "run_id": getattr(args, "run_id", None),
        "min_score": getattr(args, "min_score", None),
        "tag": getattr(args, "tag", None),
        "ai_category": getattr(args, "ai_category", None),
        "channel_name": getattr(args, "channel_name", None),
        "video_id": getattr(args, "video_id", None),
        "time_sensitivity": getattr(args, "time_sensitivity", None),
        "event_entity": getattr(args, "event_entity", None),
        "has_event_signal": getattr(args, "has_event_signal", None),
        "brief_generation_mode": getattr(args, "brief_generation_mode", None),
        "brief_fallback_reason": getattr(args, "brief_fallback_reason", None),
        "qwen_model": getattr(args, "qwen_model", None),
        "min_learning_value": getattr(args, "min_learning_value", None),
        "min_archive_value": getattr(args, "min_archive_value", None),
    }
    if getattr(args, "briefing_only", False):
        filters["source_type"] = filters["source_type"] or "daily_briefing_archive"
        filters["source_skill"] = filters["source_skill"] or "daily-briefing"
    if getattr(args, "youtube_only", False):
        filters["source_type"] = filters["source_type"] or "youtube_video_brief"
        filters["source_skill"] = filters["source_skill"] or "youtube-knowledge-intake"
    return filters
