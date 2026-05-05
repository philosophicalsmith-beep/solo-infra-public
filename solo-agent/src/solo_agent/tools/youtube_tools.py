"""Agent-facing YouTube intake runtime."""

from __future__ import annotations

import json
import os
from pathlib import Path

from services.app.youtube_intake_artifacts import (
    render_youtube_intake_review,
    render_youtube_retry_review,
    write_youtube_intake_artifact,
)
from services.app.youtube_intake_review import build_youtube_intake_review
from services.app.youtube_knowledge_intake import (
    DEFAULT_STATE_DB_PATH,
    execute,
    retry_recommended_fallbacks,
)
from services.app.youtube_retry_review import build_retry_review
from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime) -> ToolRegistry:
    registry = ToolRegistry()

    @registry.register(name="run_youtube_intake", description="执行一次 YouTube intake，或按 retry 队列重试 fallback 视频", kind="write")
    def run_youtube_intake(
        channels_config_path: str = "",
        staging_dir: str = "",
        max_videos_per_channel: int = 3,
        retry_recommended_only: bool = False,
        retry_limit: int = 5,
        state_db_path: str = "",
        qwen_base_url: str = "",
        qwen_model: str = "",
        qwen_timeout_seconds: float = 0,
        max_concurrent_videos: int = 0,
    ) -> str:
        resolved_staging_dir = _resolve_staging_dir(runtime, staging_dir)
        resolved_state_db_path = _resolve_state_db_path(runtime, state_db_path)
        resolved_qwen_base_url = _resolve_qwen_base_url(runtime, qwen_base_url)
        resolved_qwen_model = _resolve_qwen_model(runtime, qwen_model)
        resolved_qwen_timeout_seconds = qwen_timeout_seconds if qwen_timeout_seconds > 0 else None
        resolved_max_concurrent_videos = max_concurrent_videos if max_concurrent_videos > 0 else None

        if retry_recommended_only:
            result = retry_recommended_fallbacks(
                resolved_staging_dir,
                retry_limit=max(int(retry_limit or 0), 1),
                qwen_base_url=resolved_qwen_base_url,
                qwen_model=resolved_qwen_model,
                qwen_timeout_seconds=resolved_qwen_timeout_seconds,
                max_concurrent_videos=resolved_max_concurrent_videos,
                state_db_path=resolved_state_db_path,
            )
            return json.dumps(result, ensure_ascii=False)

        resolved_channels_config_path = _resolve_channels_config_path(runtime, channels_config_path)
        result = execute(
            resolved_channels_config_path,
            resolved_staging_dir,
            max_videos_per_channel=max(int(max_videos_per_channel or 0), 1),
            qwen_base_url=resolved_qwen_base_url,
            qwen_model=resolved_qwen_model,
            qwen_timeout_seconds=resolved_qwen_timeout_seconds,
            max_concurrent_videos=resolved_max_concurrent_videos,
            state_db_path=resolved_state_db_path,
        )
        return json.dumps(result, ensure_ascii=False)

    @registry.register(name="review_youtube_intake", description="查看 YouTube intake 最近运行、视频结果，并可选写入 Markdown 审计文件", kind="read")
    def review_youtube_intake(db_path: str = "", limit: int = 5, output_path: str = "") -> str:
        resolved_db_path = _resolve_state_db_path(runtime, db_path)
        review = build_youtube_intake_review(resolved_db_path, limit=max(int(limit or 0), 1))
        markdown = render_youtube_intake_review(review)
        artifact = _write_optional_artifact(review, output_path)
        return json.dumps(
            {
                "status": "ok",
                "review": review,
                "markdown": markdown,
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    @registry.register(name="review_youtube_retry_queue", description="查看 YouTube fallback retry 队列，并可选写入 Markdown 审计文件", kind="read")
    def review_youtube_retry_queue(db_path: str = "", limit: int = 5, output_path: str = "") -> str:
        resolved_db_path = _resolve_state_db_path(runtime, db_path)
        review = build_retry_review(resolved_db_path, limit=max(int(limit or 0), 1))
        markdown = render_youtube_retry_review(review)
        artifact = _write_optional_artifact(review, output_path)
        return json.dumps(
            {
                "status": "ok",
                "review": review,
                "markdown": markdown,
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    return registry


def _resolve_channels_config_path(runtime, provided_path: str) -> str:
    resolved = str(provided_path or ((runtime.config.get("youtube") or {}).get("channels_config_path", "")) or "").strip()
    if resolved:
        return resolved
    env_value = str(os.getenv("YOUTUBE_CHANNELS_CONFIG", "") or "").strip()
    if env_value:
        return env_value
    raise ValueError("缺少 YouTube channels 配置路径：请提供 channels_config_path 或配置 youtube.channels_config_path。")


def _resolve_staging_dir(runtime, provided_path: str) -> str:
    resolved = str(provided_path or ((runtime.config.get("youtube") or {}).get("staging_dir", "")) or "").strip()
    if resolved:
        return str(Path(resolved).expanduser())

    env_value = str(os.getenv("YOUTUBE_STAGING_DIR", "") or "").strip()
    if env_value:
        return str(Path(env_value).expanduser())

    solo_archive_path = str(os.getenv("SOLO_ARCHIVE_PATH", "") or "").strip()
    if solo_archive_path:
        return str(Path(solo_archive_path).expanduser() / "knowledge" / "staging" / "youtube-knowledge-intake")

    raise ValueError("缺少 YouTube staging 目录：请提供 staging_dir 或配置 youtube.staging_dir。")


def _resolve_state_db_path(runtime, provided_path: str) -> str:
    resolved = str(provided_path or ((runtime.config.get("youtube") or {}).get("state_db_path", "")) or "").strip()
    if resolved:
        return str(Path(resolved).expanduser())
    env_value = str(os.getenv("YOUTUBE_INTAKE_DB_PATH", "") or "").strip()
    if env_value:
        return str(Path(env_value).expanduser())
    return str(Path(DEFAULT_STATE_DB_PATH).expanduser())


def _resolve_qwen_base_url(runtime, provided_value: str) -> str | None:
    resolved = str(provided_value or ((runtime.config.get("youtube") or {}).get("qwen_base_url", "")) or "").strip()
    if resolved:
        return resolved
    llm_value = str(((runtime.config.get("llm") or {}).get("base_url", "")) or "").strip()
    return llm_value or None


def _resolve_qwen_model(runtime, provided_value: str) -> str | None:
    resolved = str(provided_value or ((runtime.config.get("youtube") or {}).get("qwen_model", "")) or "").strip()
    if resolved:
        return resolved
    llm_value = str(((runtime.config.get("llm") or {}).get("model", "")) or "").strip()
    return llm_value or None


def _write_optional_artifact(review: dict, output_path: str) -> dict | None:
    normalized_output_path = str(output_path or "").strip()
    if not normalized_output_path:
        return None
    return write_youtube_intake_artifact(review, normalized_output_path)
