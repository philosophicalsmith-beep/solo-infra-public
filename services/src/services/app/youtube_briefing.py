"""YouTube brief generation and staging helpers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from . import youtube_brief_processing as _processing
from . import youtube_brief_render as _render


DEFAULT_QWEN_TIMEOUT_SECONDS = 180.0
MAX_TRANSCRIPT_CHARS = 12000
READ_TIMEOUT_RETRY_TRANSCRIPT_CHARS = 6000

HttpPost = Callable[..., Any]


def generate_video_brief(
    video: dict[str, Any],
    *,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    timeout_seconds: float = DEFAULT_QWEN_TIMEOUT_SECONDS,
    http_post: HttpPost = httpx.post,
) -> dict[str, Any]:
    """Generate a structured video brief. Falls back to deterministic extraction."""
    transcript_text = str(video.get("transcript_text", "") or "").strip()
    if not transcript_text:
        return _fallback_result(video, "schema_missing_fields")
    if not qwen_api_key:
        return _fallback_result(video, "missing_qwen_api_key")

    try:
        return _generate_video_brief_with_llm(
            video,
            transcript_text=transcript_text[:MAX_TRANSCRIPT_CHARS],
            qwen_api_key=qwen_api_key,
            qwen_base_url=qwen_base_url,
            qwen_model=qwen_model,
            timeout_seconds=timeout_seconds,
            http_post=http_post,
        )
    except httpx.ConnectTimeout:
        return _fallback_result(video, "llm_connect_timeout")
    except httpx.ReadTimeout:
        retry_transcript_text = transcript_text[:READ_TIMEOUT_RETRY_TRANSCRIPT_CHARS].strip()
        primary_excerpt = transcript_text[:MAX_TRANSCRIPT_CHARS].strip()
        if retry_transcript_text and len(retry_transcript_text) < len(primary_excerpt):
            try:
                return _generate_video_brief_with_llm(
                    video,
                    transcript_text=retry_transcript_text,
                    qwen_api_key=qwen_api_key,
                    qwen_base_url=qwen_base_url,
                    qwen_model=qwen_model,
                    timeout_seconds=timeout_seconds,
                    http_post=http_post,
                )
            except httpx.ReadTimeout:
                return _fallback_result(video, "llm_read_timeout")
            except httpx.ConnectTimeout:
                return _fallback_result(video, "llm_connect_timeout")
            except httpx.WriteTimeout:
                return _fallback_result(video, "llm_write_timeout")
            except httpx.PoolTimeout:
                return _fallback_result(video, "llm_pool_timeout")
            except httpx.TimeoutException:
                return _fallback_result(video, "llm_request_timeout")
            except Exception:
                return _fallback_result(video, "llm_request_failed")
        return _fallback_result(video, "llm_read_timeout")
    except httpx.WriteTimeout:
        return _fallback_result(video, "llm_write_timeout")
    except httpx.PoolTimeout:
        return _fallback_result(video, "llm_pool_timeout")
    except httpx.TimeoutException:
        return _fallback_result(video, "llm_request_timeout")
    except Exception:
        return _fallback_result(video, "llm_request_failed")

    return _fallback_result(video, "llm_request_failed")


def build_staging_record(video: dict[str, Any], brief_result: dict[str, Any], run_id: str) -> dict[str, Any]:
    """Build a staged markdown record for KB ingestion."""
    return _render.build_staging_record(
        video,
        brief_result,
        run_id,
        normalize_list=_normalize_list,
        coerce_score=_coerce_score,
    )


def stage_video_record(record: dict[str, Any], staging_dir: Path, run_id: str) -> Path:
    """Write one YouTube brief record into staging inbox."""
    return _render.stage_video_record(record, staging_dir, run_id)


def render_staging_markdown(record: dict[str, Any]) -> str:
    """Render a structured staged markdown document."""
    return _render.render_staging_markdown(record)


def _generate_video_brief_with_llm(
    video: dict[str, Any],
    *,
    transcript_text: str,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    timeout_seconds: float,
    http_post: HttpPost,
) -> dict[str, Any]:
    messages = _build_brief_messages(video, transcript_text)
    response = http_post(
        f"{qwen_base_url.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {qwen_api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": qwen_model,
            "temperature": 0.2,
            "messages": messages,
        },
        timeout=timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    content = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
    parsed = _processing.parse_json_response(content)
    if not parsed:
        return _fallback_result(video, "json_parse_failed")
    normalized = _processing.normalize_brief(parsed, video)
    normalized = _processing.localize_user_facing_fields(
        normalized,
        video,
        qwen_api_key=qwen_api_key,
        qwen_base_url=qwen_base_url,
        qwen_model=qwen_model,
        timeout_seconds=timeout_seconds,
        http_post=http_post,
    )
    if _processing.missing_required_fields(normalized):
        return _fallback_result(video, "schema_missing_fields")
    return {
        "brief": normalized,
        "generation_mode": "llm",
        "fallback_reason": "",
    }


def _build_brief_messages(video: dict[str, Any], transcript_text: str) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你是 solo-infra 的 YouTube 知识摄取助手。"
                "你的任务是把长视频 transcript 压缩成可阅读知识稿。"
                "所有面向用户阅读的字段必须优先使用简体中文；必要术语可保留英文，但整体表述必须是中文。"
                "绝对不要补充 transcript、标题、描述里没有明确出现的论文、年份、网址、标准号、品牌名或精确技术细节。"
                "evidence_snippets 必须直接摘自 transcript 原句，最多只做轻微清理口语噪声，不允许转述。"
                "knowledge_points 必须保守，宁缺毋滥，只保留 transcript 明确支持的要点。"
                "只输出合法 JSON，不要输出 markdown，不要解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                "请根据以下视频信息输出 JSON，字段必须包含："
                "brief_title, one_paragraph_summary, core_takeaways, knowledge_points, "
                "methods_or_frameworks, use_cases, caveats, evidence_snippets, learning_value, archive_value, topic_tags, "
                "event_signal_summary, event_entities, time_sensitivity。"
                "其中 list 字段必须是字符串数组，分数字段必须是 0-100 整数。\n\n"
                "time_sensitivity 只能取 breaking、timely、evergreen 之一。"
                "event_entities 应优先包含视频对应的发布主体或频道主体，以及 transcript/标题/描述里明确出现的事件对象。"
                f"标题: {video.get('title', '')}\n"
                f"频道: {video.get('channel_name', '')}\n"
                f"发布时间: {video.get('published_at', '')}\n"
                f"描述: {video.get('description', '')}\n"
                f"频道主题标签: {', '.join(video.get('topic_tags', []))}\n\n"
                f"Transcript:\n{transcript_text}"
            ),
        },
    ]


def _fallback_result(video: dict[str, Any], reason: str) -> dict[str, Any]:
    return _processing.fallback_result(video, reason)


def _normalize_list(value: object) -> list[str]:
    return _processing.normalize_list(value)


def _coerce_score(value: object, *, default: int) -> int:
    return _processing.coerce_score(value, default=default)


__all__ = [
    "DEFAULT_QWEN_TIMEOUT_SECONDS",
    "MAX_TRANSCRIPT_CHARS",
    "build_staging_record",
    "generate_video_brief",
    "render_staging_markdown",
    "stage_video_record",
]