"""YouTube knowledge intake producer for V1."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import os
from pathlib import Path
import re

import httpx

from services.app import youtube_briefing as _briefing
from services.app.llm_runtime_config import resolve_llm_runtime
from services.youtube.feed import discover_recent_videos_with_audit
from services.youtube.metadata import normalize_video_metadata
from services.youtube.state import (
    begin_run,
    build_retry_report,
    build_trial_stats,
    finish_run,
    init_state_db,
    list_retry_candidates,
    mark_video_brief_config,
    mark_video_brief_started,
    mark_video_brief_result,
    mark_video_retry_attempted,
    mark_transcript_failed,
    mark_video_enriched,
    mark_video_failed,
    mark_video_short_skipped,
    mark_video_staged,
    should_skip_video,
    upsert_discovered_video,
)
from services.youtube.transcript import fetch_transcript


DEFAULT_QWEN_BASE_URL = "https://coding.dashscope.aliyuncs.com/v1"
DEFAULT_QWEN_MODEL = "qwen3-max-2026-01-23"
DEFAULT_STATE_DB_PATH = "~/.solo-infra/fact/youtube_intake.db"
DEFAULT_QWEN_TIMEOUT_SECONDS = _briefing.DEFAULT_QWEN_TIMEOUT_SECONDS
DEFAULT_MAX_CONCURRENT_VIDEOS = 2
MAX_TRANSCRIPT_CHARS = _briefing.MAX_TRANSCRIPT_CHARS
FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def execute(
    channels_config_path: str,
    staging_dir: str,
    *,
    max_videos_per_channel: int = 3,
    qwen_api_key: str | None = None,
    qwen_base_url: str | None = None,
    qwen_model: str | None = None,
    qwen_timeout_seconds: float | None = None,
    max_concurrent_videos: int | None = None,
    state_db_path: str | None = None,
) -> dict:
    """Discover videos, fetch transcripts, generate briefs, and stage them."""
    normalized_staging_dir = Path(staging_dir).expanduser()
    normalized_staging_dir.mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "inbox").mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "processed").mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "failed").mkdir(parents=True, exist_ok=True)
    state_conn = init_state_db(state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH))
    resolved_qwen_base_url = _resolve_qwen_base_url(qwen_base_url)
    resolved_qwen_model = _resolve_qwen_model(qwen_model)
    resolved_qwen_timeout_seconds = _resolve_qwen_timeout_seconds(qwen_timeout_seconds)
    resolved_max_concurrent_videos = _resolve_max_concurrent_videos(max_concurrent_videos)

    discovery = discover_recent_videos_with_audit(
        channels_config_path,
        max_videos_per_channel=max_videos_per_channel,
    )
    discovered = list(discovery.get("videos", []))
    channel_failures = list(discovery.get("channel_failures", []))
    run_id = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-youtube-knowledge-intake")
    begin_run(state_conn, run_id)
    summary = {
        "run_id": run_id,
        "discovered": len(discovered),
        "source_failed": len(channel_failures),
        "channel_count": int(discovery.get("channel_count", 0) or 0),
        "channel_failures": channel_failures,
        "qwen_base_url": resolved_qwen_base_url,
        "qwen_model": resolved_qwen_model,
        "qwen_timeout_seconds": resolved_qwen_timeout_seconds,
        "max_concurrent_videos": resolved_max_concurrent_videos,
        "enriched": 0,
        "briefed": 0,
        "staged": 0,
        "skipped": 0,
        "dismissed": 0,
        "failed": 0,
        "staging_dir": str(normalized_staging_dir),
        "files": [],
    }

    videos_to_process: list[dict] = []
    for discovered_video in discovered:
        video = normalize_video_metadata(discovered_video)
        upsert_discovered_video(state_conn, video)
        if video.get("is_short") and not video.get("allow_shorts"):
            mark_video_short_skipped(state_conn, video["video_id"])
            summary["skipped"] += 1
            summary["dismissed"] += 1
            continue
        if should_skip_video(state_conn, video["video_id"]) or _already_staged(video["video_id"], normalized_staging_dir):
            summary["skipped"] += 1
            continue
        videos_to_process.append(video)

    if videos_to_process:
        with ThreadPoolExecutor(max_workers=resolved_max_concurrent_videos) as executor:
            futures = [
                executor.submit(
                    _process_video_for_run,
                    video=dict(video),
                    run_id=run_id,
                    staging_dir=normalized_staging_dir,
                    qwen_api_key=qwen_api_key or os.getenv("QWEN_API_KEY", ""),
                    qwen_base_url=resolved_qwen_base_url,
                    qwen_model=resolved_qwen_model,
                    qwen_timeout_seconds=resolved_qwen_timeout_seconds,
                    state_db_path=state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH),
                    retry_mode=False,
                )
                for video in videos_to_process
            ]
            for future in as_completed(futures):
                result = future.result()
                summary["enriched"] += int(result.get("enriched", 0) or 0)
                summary["briefed"] += int(result.get("briefed", 0) or 0)
                summary["staged"] += int(result.get("staged", 0) or 0)
                summary["failed"] += int(result.get("failed", 0) or 0)
                file_path = str(result.get("file", "") or "")
                if file_path:
                    summary["files"].append(file_path)

    finish_run(state_conn, run_id, summary)
    state_conn.close()
    return summary


def retry_recommended_fallbacks(
    staging_dir: str,
    *,
    retry_limit: int = 5,
    qwen_api_key: str | None = None,
    qwen_base_url: str | None = None,
    qwen_model: str | None = None,
    qwen_timeout_seconds: float | None = None,
    max_concurrent_videos: int | None = None,
    state_db_path: str | None = None,
) -> dict:
    """Retry videos marked as retryable fallbacks in the local state DB."""
    normalized_staging_dir = Path(staging_dir).expanduser()
    normalized_staging_dir.mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "inbox").mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "processed").mkdir(parents=True, exist_ok=True)
    (normalized_staging_dir / "failed").mkdir(parents=True, exist_ok=True)
    state_conn = init_state_db(state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH))
    resolved_qwen_base_url = _resolve_qwen_base_url(qwen_base_url)
    resolved_qwen_model = _resolve_qwen_model(qwen_model)
    resolved_qwen_timeout_seconds = _resolve_qwen_timeout_seconds(qwen_timeout_seconds)
    resolved_max_concurrent_videos = _resolve_max_concurrent_videos(max_concurrent_videos)

    candidates = list_retry_candidates(state_conn, limit=retry_limit)
    run_id = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-youtube-retry")
    begin_run(state_conn, run_id)
    summary = {
        "run_id": run_id,
        "retry_candidates": len(candidates),
        "qwen_base_url": resolved_qwen_base_url,
        "qwen_model": resolved_qwen_model,
        "qwen_timeout_seconds": resolved_qwen_timeout_seconds,
        "max_concurrent_videos": resolved_max_concurrent_videos,
        "retried": 0,
        "restaged": 0,
        "failed": 0,
        "files": [],
    }

    retry_videos = [
        {
            "video_id": str(candidate.get("video_id", "") or ""),
            "url": str(candidate.get("url", "") or ""),
            "title": str(candidate.get("title", "") or ""),
            "channel_id": str(candidate.get("channel_id", "") or ""),
            "channel_name": str(candidate.get("channel_name", "") or ""),
            "published_at": str(candidate.get("published_at", "") or ""),
            "description": str(candidate.get("description", "") or ""),
            "topic_tags": _load_topic_tags(candidate.get("topic_tags_json", "[]")),
            "discovery_source": "retry_recommended",
        }
        for candidate in candidates
    ]

    if retry_videos:
        with ThreadPoolExecutor(max_workers=resolved_max_concurrent_videos) as executor:
            futures = [
                executor.submit(
                    _process_video_for_run,
                    video=dict(video),
                    run_id=run_id,
                    staging_dir=normalized_staging_dir,
                    qwen_api_key=qwen_api_key or os.getenv("QWEN_API_KEY", ""),
                    qwen_base_url=resolved_qwen_base_url,
                    qwen_model=resolved_qwen_model,
                    qwen_timeout_seconds=resolved_qwen_timeout_seconds,
                    state_db_path=state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH),
                    retry_mode=True,
                )
                for video in retry_videos
            ]
            for future in as_completed(futures):
                result = future.result()
                summary["retried"] += int(result.get("retried", 0) or 0)
                summary["restaged"] += int(result.get("restaged", 0) or 0)
                summary["failed"] += int(result.get("failed", 0) or 0)
                file_path = str(result.get("file", "") or "")
                if file_path:
                    summary["files"].append(file_path)

    finish_run(
        state_conn,
        run_id,
        {
            "discovered": 0,
            "source_failed": 0,
            "channel_count": 0,
            "channel_failures": [],
            "qwen_base_url": resolved_qwen_base_url,
            "qwen_model": resolved_qwen_model,
            "qwen_timeout_seconds": resolved_qwen_timeout_seconds,
            "enriched": 0,
            "briefed": summary["retried"],
            "staged": summary["restaged"],
            "dismissed": 0,
            "failed": summary["failed"],
        },
    )
    state_conn.close()
    return summary


def _process_video_for_run(
    *,
    video: dict,
    run_id: str,
    staging_dir: Path,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    qwen_timeout_seconds: float,
    state_db_path: str,
    retry_mode: bool,
) -> dict:
    """Process one video independently so single-video failures stay isolated."""
    state_conn = init_state_db(state_db_path)
    try:
        transcript = fetch_transcript(video["video_id"])
        if not transcript:
            mark_transcript_failed(state_conn, video["video_id"])
            return {
                "video_id": video["video_id"],
                "enriched": 0,
                "briefed": 0,
                "staged": 0,
                "retried": 0,
                "restaged": 0,
                "failed": 1,
                "file": "",
            }

        video["transcript_language"] = transcript["language"]
        video["transcript_text"] = transcript["text"][:MAX_TRANSCRIPT_CHARS]
        video["qwen_base_url"] = qwen_base_url
        video["qwen_model"] = qwen_model
        video["qwen_timeout_seconds"] = qwen_timeout_seconds
        mark_video_enriched(state_conn, video["video_id"])
        if retry_mode:
            mark_video_retry_attempted(state_conn, video["video_id"])
        mark_video_brief_started(state_conn, video["video_id"])
        mark_video_brief_config(
            state_conn,
            video["video_id"],
            qwen_base_url=qwen_base_url,
            qwen_model=qwen_model,
            qwen_timeout_seconds=qwen_timeout_seconds,
        )
        brief_result = generate_video_brief(
            video,
            qwen_api_key=qwen_api_key,
            qwen_base_url=qwen_base_url,
            qwen_model=qwen_model,
            timeout_seconds=qwen_timeout_seconds,
        )
        generation_mode = str(brief_result.get("generation_mode", "fallback") or "fallback")
        fallback_reason = str(brief_result.get("fallback_reason", "") or "")
        mark_video_brief_result(
            state_conn,
            video["video_id"],
            generation_mode=generation_mode,
            fallback_reason=fallback_reason,
        )

        if retry_mode:
            if generation_mode != "llm":
                return {
                    "video_id": video["video_id"],
                    "enriched": 1,
                    "briefed": 0,
                    "staged": 0,
                    "retried": 1,
                    "restaged": 0,
                    "failed": 0,
                    "file": "",
                }
            record = build_staging_record(video, brief_result, run_id)
            staged_path = stage_video_record(record, staging_dir, run_id)
            mark_video_staged(state_conn, video["video_id"], str(staged_path))
            return {
                "video_id": video["video_id"],
                "enriched": 1,
                "briefed": 0,
                "staged": 0,
                "retried": 1,
                "restaged": 1,
                "failed": 0,
                "file": str(staged_path),
            }

        record = build_staging_record(video, brief_result, run_id)
        staged_path = stage_video_record(record, staging_dir, run_id)
        mark_video_staged(state_conn, video["video_id"], str(staged_path))
        return {
            "video_id": video["video_id"],
            "enriched": 1,
            "briefed": 1,
            "staged": 1,
            "retried": 0,
            "restaged": 0,
            "failed": 0,
            "file": str(staged_path),
        }
    except Exception as exc:
        mark_video_failed(state_conn, video["video_id"], reason=f"processing_exception:{type(exc).__name__}")
        return {
            "video_id": video["video_id"],
            "enriched": 0,
            "briefed": 0,
            "staged": 0,
            "retried": 0,
            "restaged": 0,
            "failed": 1,
            "file": "",
        }
    finally:
        state_conn.close()


def get_retry_report(
    *,
    state_db_path: str | None = None,
    limit: int = 10,
) -> dict:
    """Load a lightweight retry candidate report from the local state DB."""
    state_conn = init_state_db(state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH))
    try:
        return build_retry_report(state_conn, limit=max(int(limit or 0), 1))
    finally:
        state_conn.close()


def get_trial_stats(
    *,
    state_db_path: str | None = None,
) -> dict:
    """Load aggregated YouTube trial quality stats from the local state DB."""
    state_conn = init_state_db(state_db_path or os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH))
    try:
        return build_trial_stats(state_conn)
    finally:
        state_conn.close()


def generate_video_brief(
    video: dict,
    *,
    qwen_api_key: str,
    qwen_base_url: str,
    qwen_model: str,
    timeout_seconds: float = DEFAULT_QWEN_TIMEOUT_SECONDS,
) -> dict:
    """Generate a structured video brief while preserving the module monkeypatch seam."""
    return _briefing.generate_video_brief(
        video,
        qwen_api_key=qwen_api_key,
        qwen_base_url=qwen_base_url,
        qwen_model=qwen_model,
        timeout_seconds=timeout_seconds,
        http_post=httpx.post,
    )


def build_staging_record(video: dict, brief_result: dict, run_id: str) -> dict:
    return _briefing.build_staging_record(video, brief_result, run_id)


def stage_video_record(record: dict, staging_dir: Path, run_id: str) -> Path:
    return _briefing.stage_video_record(record, staging_dir, run_id)


def render_staging_markdown(record: dict) -> str:
    return _briefing.render_staging_markdown(record)


def main() -> None:
    """CLI entrypoint for the intake producer."""
    parser = argparse.ArgumentParser(description="YouTube Knowledge Intake V1 producer")
    parser.add_argument("--channels-config", help="频道白名单 YAML 配置路径")
    parser.add_argument("--staging-dir", help="YouTube staging 根目录")
    parser.add_argument("--max-videos-per-channel", type=int, default=3, help="每个频道最多处理多少条视频")
    parser.add_argument("--state-db-path", default=os.getenv("YOUTUBE_INTAKE_DB_PATH", DEFAULT_STATE_DB_PATH), help="YouTube intake 本地状态数据库路径")
    parser.add_argument("--qwen-base-url", help="显式覆盖 YouTube intake 使用的 Qwen Base URL")
    parser.add_argument("--qwen-model", help="显式覆盖 YouTube intake 使用的 Qwen 模型")
    parser.add_argument("--qwen-timeout-seconds", type=float, help="显式覆盖 YouTube intake 使用的 Qwen 超时秒数")
    parser.add_argument("--max-concurrent-videos", type=int, help="显式覆盖 YouTube intake 的最大并发视频数")
    parser.add_argument("--retry-recommended-only", action="store_true", help="只重试 state DB 中标记为 retry_recommended 的 fallback 视频")
    parser.add_argument("--retry-limit", type=int, default=5, help="手工 retry 模式下一次最多处理多少条视频")
    parser.add_argument("--retry-report", action="store_true", help="只读输出当前 retry_recommended 样本观察报告")
    parser.add_argument("--stats-report", action="store_true", help="只读输出当前 YouTube intake 质量统计")
    parser.add_argument("--report-limit", type=int, default=10, help="retry 报告最多显示多少条样本")
    args = parser.parse_args()

    if args.retry_report:
        report = get_retry_report(state_db_path=args.state_db_path, limit=args.report_limit)
        _print_retry_report(report)
        return

    if args.stats_report:
        stats = get_trial_stats(state_db_path=args.state_db_path)
        _print_trial_stats(stats)
        return

    if args.retry_recommended_only:
        if not args.staging_dir:
            parser.error("retry 模式必须提供 --staging-dir")
        result = retry_recommended_fallbacks(
            args.staging_dir,
            retry_limit=args.retry_limit,
            qwen_base_url=args.qwen_base_url,
            qwen_model=args.qwen_model,
            qwen_timeout_seconds=args.qwen_timeout_seconds,
            max_concurrent_videos=args.max_concurrent_videos,
            state_db_path=args.state_db_path,
        )
        print(
            "[YouTube Retry] 完成 | "
            f"候选: {result['retry_candidates']} | 重试: {result['retried']} | "
            f"重新入 staging: {result['restaged']} | 失败: {result['failed']}"
        )
        return

    if not args.channels_config:
        parser.error("常规运行模式必须提供 --channels-config")
    if not args.staging_dir:
        parser.error("常规运行模式必须提供 --staging-dir")

    result = execute(
        args.channels_config,
        args.staging_dir,
        max_videos_per_channel=args.max_videos_per_channel,
        qwen_base_url=args.qwen_base_url,
        qwen_model=args.qwen_model,
        qwen_timeout_seconds=args.qwen_timeout_seconds,
        max_concurrent_videos=args.max_concurrent_videos,
        state_db_path=args.state_db_path,
    )
    print(
        "[YouTube Intake] 完成 | "
        f"发现: {result['discovered']} | staged: {result['staged']} | "
        f"跳过: {result['skipped']} | 失败: {result['failed']}"
    )


def _print_retry_report(report: dict) -> None:
    print(
        "[YouTube Retry Report] "
        f"候选: {int(report.get('retry_candidates', 0) or 0)}"
    )
    reason_counts = report.get("reason_counts", {}) or {}
    if reason_counts:
        print("原因分布:")
        for reason, count in sorted(reason_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {reason}: {count}")
    model_counts = report.get("model_counts", {}) or {}
    if model_counts:
        print("模型分布:")
        for model, count in sorted(model_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {model}: {count}")
    candidates = report.get("candidates", []) or []
    if candidates:
        print("样本:")
        for item in candidates:
            print(
                "- "
                f"{item.get('channel_name', '')} | {item.get('video_id', '')} | "
                f"{item.get('brief_fallback_reason', '')} | "
                f"retry={item.get('retry_count', 0)} | "
                f"model={item.get('qwen_model', '') or 'unknown'}"
            )


def _print_trial_stats(stats: dict) -> None:
    transcript_counts = stats.get("transcript_counts", {}) or {}
    generation_mode_counts = stats.get("generation_mode_counts", {}) or {}
    fallback_reason_counts = stats.get("fallback_reason_counts", {}) or {}
    model_counts = stats.get("model_counts", {}) or {}
    print(
        "[YouTube Trial Stats] "
        f"样本: {int(stats.get('total_videos', 0) or 0)} | "
        f"transcript_ready: {int(transcript_counts.get('ready', 0) or 0)} | "
        f"transcript_failed: {int(transcript_counts.get('failed', 0) or 0)} | "
        f"retry_recommended: {int(stats.get('retry_recommended_count', 0) or 0)}"
    )
    if generation_mode_counts:
        print("生成分布:")
        for mode, count in sorted(generation_mode_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {mode}: {count}")
    if fallback_reason_counts:
        print("回退原因分布:")
        for reason, count in sorted(fallback_reason_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {reason}: {count}")
    if model_counts:
        print("模型分布:")
        for model, count in sorted(model_counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"- {model}: {count}")
    channels = stats.get("channels", []) or []
    if channels:
        print("频道分布:")
        for item in channels[:10]:
            print(
                "- "
                f"{item.get('channel_name', '')}: total={item.get('total', 0)} | "
                f"llm={item.get('llm', 0)} | fallback={item.get('fallback', 0)} | "
                f"transcript_failed={item.get('transcript_failed', 0)}"
            )


def _already_staged(video_id: str, staging_dir: Path) -> bool:
    normalized = _sanitize(video_id)
    for lane in ("inbox", "processed", "failed"):
        lane_dir = staging_dir / lane
        if not lane_dir.exists():
            continue
        for candidate in lane_dir.glob(f"*__{normalized}.md"):
            if candidate.exists():
                return True
    return False


def _sanitize(value: str) -> str:
    sanitized = FILENAME_RE.sub("_", str(value or "")).strip("._")
    return sanitized or "video"


def _normalize_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _load_topic_tags(value: object) -> list[str]:
    if isinstance(value, list):
        return _normalize_list(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return _normalize_list(value)
        return _normalize_list(parsed)
    return []


def _resolve_qwen_base_url(explicit_base_url: str | None = None) -> str:
    resolved = resolve_llm_runtime(
        "youtube_intake",
        env=dict(os.environ),
        explicit={"base_url": explicit_base_url} if explicit_base_url is not None else None,
    )
    return str(resolved.get("base_url") or DEFAULT_QWEN_BASE_URL)


def _resolve_qwen_model(explicit_model: str | None = None) -> str:
    resolved = resolve_llm_runtime(
        "youtube_intake",
        env=dict(os.environ),
        explicit={"model": explicit_model} if explicit_model is not None else None,
    )
    return str(resolved.get("model") or DEFAULT_QWEN_MODEL)


def _resolve_max_concurrent_videos(explicit_max_concurrent_videos: int | None = None) -> int:
    if explicit_max_concurrent_videos is not None:
        return max(int(explicit_max_concurrent_videos), 1)

    raw_value = os.getenv("YOUTUBE_MAX_CONCURRENT_VIDEOS", "").strip()
    if raw_value:
        try:
            return max(int(raw_value), 1)
        except ValueError:
            pass

    return DEFAULT_MAX_CONCURRENT_VIDEOS


def _resolve_qwen_timeout_seconds(explicit_timeout: float | None = None) -> float:
    resolved = resolve_llm_runtime(
        "youtube_intake",
        env=dict(os.environ),
        explicit={"timeout_seconds": explicit_timeout} if explicit_timeout is not None else None,
    )
    return max(float(resolved.get("timeout_seconds") or DEFAULT_QWEN_TIMEOUT_SECONDS), 1.0)


if __name__ == "__main__":
    main()
