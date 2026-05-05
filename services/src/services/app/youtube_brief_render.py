"""YouTube brief 的 staging/render helper。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
import re
from typing import Any


FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
FALLBACK_REASON_LABELS = {
    "missing_qwen_api_key": "缺少 Qwen API Key",
    "llm_request_timeout": "LLM 请求超时",
    "llm_connect_timeout": "LLM 连接超时",
    "llm_read_timeout": "LLM 读取超时",
    "llm_write_timeout": "LLM 写入超时",
    "llm_pool_timeout": "LLM 连接池超时",
    "llm_request_failed": "LLM 请求失败",
    "json_parse_failed": "LLM 返回无法解析为 JSON",
    "schema_missing_fields": "LLM 返回字段缺失或内容过空",
}

NormalizeList = Callable[[object], list[str]]
CoerceScore = Callable[..., int]


def build_staging_record(
    video: dict[str, Any],
    brief_result: dict[str, Any],
    run_id: str,
    *,
    normalize_list: NormalizeList,
    coerce_score: CoerceScore,
) -> dict[str, Any]:
    brief = dict(brief_result.get("brief", {}) or {})
    generation_mode = str(brief_result.get("generation_mode", "fallback") or "fallback")
    fallback_reason = str(brief_result.get("fallback_reason", "") or "")
    learning_value = coerce_score(brief.get("learning_value"), default=70)
    archive_value = coerce_score(brief.get("archive_value"), default=75)
    return {
        "video_id": video["video_id"],
        "title": brief.get("brief_title") or video.get("title", ""),
        "url": video.get("url", ""),
        "channel_name": video.get("channel_name", ""),
        "channel_id": video.get("channel_id", ""),
        "discovery_source": video.get("discovery_source", ""),
        "published_at": video.get("published_at", ""),
        "transcript_language": video.get("transcript_language", ""),
        "qwen_base_url": video.get("qwen_base_url", ""),
        "qwen_model": video.get("qwen_model", ""),
        "qwen_timeout_seconds": video.get("qwen_timeout_seconds", 0),
        "learning_value": learning_value,
        "archive_value": archive_value,
        "promotion_status": "archived" if archive_value >= 70 else "review",
        "archive_reason": "high_archive_value" if archive_value >= 70 else "needs_review",
        "topic_tags": normalize_list(brief.get("topic_tags")) or list(video.get("topic_tags", [])),
        "run_id": run_id,
        "brief_generation_mode": generation_mode,
        "brief_fallback_reason": fallback_reason,
        "summary": str(brief.get("one_paragraph_summary", "") or "").strip(),
        "core_takeaways": normalize_list(brief.get("core_takeaways")),
        "knowledge_points": normalize_list(brief.get("knowledge_points")),
        "methods_or_frameworks": normalize_list(brief.get("methods_or_frameworks")),
        "use_cases": normalize_list(brief.get("use_cases")),
        "caveats": normalize_list(brief.get("caveats")),
        "evidence_snippets": normalize_list(brief.get("evidence_snippets"))[:3],
        "event_signal_summary": str(brief.get("event_signal_summary", "") or "").strip(),
        "event_entities": normalize_list(brief.get("event_entities")),
        "time_sensitivity": str(brief.get("time_sensitivity", "") or "").strip() or "evergreen",
    }


def stage_video_record(record: dict[str, Any], staging_dir: Path, run_id: str) -> Path:
    """写入 staging inbox，保持文件命名与现有流程兼容。"""
    inbox_dir = staging_dir / "inbox"
    filename = f"{run_id}__{_sanitize(record['video_id'])}.md"
    target = inbox_dir / filename
    target.write_text(render_staging_markdown(record), encoding="utf-8")
    return target


def render_staging_markdown(record: dict[str, Any]) -> str:
    now = datetime.now().astimezone().isoformat()
    tags = ["youtube", *record.get("topic_tags", [])]
    lines = [
        "---",
        f'title: "{_escape_yaml(record.get("title", ""))}"',
        f'url: "{_escape_yaml(record.get("url", ""))}"',
        'source: "YouTube"',
        'source_type: "youtube_video_brief"',
        'source_skill: "youtube-knowledge-intake"',
        f'channel_name: "{_escape_yaml(record.get("channel_name", ""))}"',
        f'channel_id: "{_escape_yaml(record.get("channel_id", ""))}"',
        f'discovery_source: "{_escape_yaml(record.get("discovery_source", ""))}"',
        f'video_id: "{_escape_yaml(record.get("video_id", ""))}"',
        f'published_at: "{_escape_yaml(record.get("published_at", ""))}"',
        f'transcript_language: "{_escape_yaml(record.get("transcript_language", ""))}"',
        f'qwen_base_url: "{_escape_yaml(record.get("qwen_base_url", ""))}"',
        f'qwen_model: "{_escape_yaml(record.get("qwen_model", ""))}"',
        f'qwen_timeout_seconds: "{float(record.get("qwen_timeout_seconds", 0) or 0):g}"',
        f'learning_value: "{int(record.get("learning_value", 0) or 0)}"',
        f'archive_value: "{int(record.get("archive_value", 0) or 0)}"',
        f'promotion_status: "{_escape_yaml(record.get("promotion_status", ""))}"',
        f'archive_reason: "{_escape_yaml(record.get("archive_reason", ""))}"',
        f'brief_generation_mode: "{_escape_yaml(record.get("brief_generation_mode", "llm"))}"',
        f'brief_fallback_reason: "{_escape_yaml(record.get("brief_fallback_reason", ""))}"',
        f'event_signal_summary: "{_escape_yaml(record.get("event_signal_summary", ""))}"',
        f'time_sensitivity: "{_escape_yaml(record.get("time_sensitivity", "evergreen"))}"',
        f'run_id: "{_escape_yaml(record.get("run_id", ""))}"',
        "event_entities:",
    ]
    for entity in record.get("event_entities", []):
        if str(entity).strip():
            lines.append(f'  - "{_escape_yaml(str(entity))}"')
    lines.extend(
        [
        "tags:",
        ]
    )
    for tag in sorted(set(tag for tag in tags if tag)):
        lines.append(f'  - "{_escape_yaml(tag)}"')
    lines.extend(
        [
            f'staged_at: "{_escape_yaml(now)}"',
            "---",
            "",
            f"# {record.get('title', '').strip() or '未命名 YouTube 阅读稿'}",
            "",
            "## 生成状态",
            "",
            _render_generation_status(record),
            "",
            "## 事件信号",
            "",
            f'- 事件摘要：{record.get("event_signal_summary", "").strip() or "暂无明确事件锚点"}',
            f'- 时间敏感性：{record.get("time_sensitivity", "evergreen") or "evergreen"}',
            f'- 事件实体：{", ".join(item for item in record.get("event_entities", []) if str(item).strip()) or "暂无"}',
            "",
            "## 一句话总结",
            "",
            record.get("summary", "").strip() or "暂无总结",
            "",
            "## 核心结论",
            "",
            *_render_bullets(record.get("core_takeaways", [])),
            "",
            "## 关键知识点",
            "",
            *_render_numbered(record.get("knowledge_points", [])),
            "",
            "## 方法 / 框架",
            "",
            *_render_bullets(record.get("methods_or_frameworks", [])),
            "",
            "## 适用场景",
            "",
            *_render_bullets(record.get("use_cases", [])),
            "",
            "## 注意事项",
            "",
            *_render_bullets(record.get("caveats", [])),
            "",
            "## 证据片段",
            "",
            *_render_quotes(record.get("evidence_snippets", [])),
            "",
            "## 来源信息",
            "",
            f'- Channel: {record.get("channel_name", "")}',
            f'- Discovery Source: {record.get("discovery_source", "")}',
            f'- Published At: {record.get("published_at", "")}',
            f'- Video URL: {record.get("url", "")}',
            "",
        ]
    )
    return "\n".join(lines)


def render_fallback_reason_label(reason: str) -> str:
    return FALLBACK_REASON_LABELS.get(reason, "未知回退原因")


def _render_generation_status(record: dict[str, Any]) -> str:
    mode = str(record.get("brief_generation_mode", "llm") or "llm")
    qwen_model = str(record.get("qwen_model", "") or "").strip()
    qwen_timeout = float(record.get("qwen_timeout_seconds", 0) or 0)
    if mode != "fallback":
        lines = ["- 生成方式：llm"]
        if qwen_model:
            lines.append(f"- 模型：{qwen_model}")
        if qwen_timeout:
            lines.append(f"- 超时：{qwen_timeout:g}s")
        return "\n".join(lines)
    reason = str(record.get("brief_fallback_reason", "") or "")
    reason_label = render_fallback_reason_label(reason)
    lines = [
        "- 生成方式：fallback",
        f"- 回退原因：{reason_label}（{reason or 'unknown'}）",
    ]
    if qwen_model:
        lines.append(f"- 模型：{qwen_model}")
    if qwen_timeout:
        lines.append(f"- 超时：{qwen_timeout:g}s")
    return "\n".join(lines)


def _sanitize(value: str) -> str:
    sanitized = FILENAME_RE.sub("_", str(value or "")).strip("._")
    return sanitized or "video"


def _escape_yaml(value: str) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _render_bullets(items: list[str]) -> list[str]:
    values = [item for item in items if str(item).strip()]
    if not values:
        return ["- 暂无"]
    return [f"- {item.strip()}" for item in values]


def _render_numbered(items: list[str]) -> list[str]:
    values = [item for item in items if str(item).strip()]
    if not values:
        return ["1. 暂无"]
    return [f"{index}. {item.strip()}" for index, item in enumerate(values, start=1)]


def _render_quotes(items: list[str]) -> list[str]:
    values = [item for item in items if str(item).strip()]
    if not values:
        return ["> 暂无"]
    return [f"> {item.strip()}" for item in values]


__all__ = [
    "build_staging_record",
    "render_fallback_reason_label",
    "render_staging_markdown",
    "stage_video_record",
]