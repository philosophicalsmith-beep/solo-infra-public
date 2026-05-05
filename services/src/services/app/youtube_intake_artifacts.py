"""Markdown renderers for YouTube intake and retry reviews."""

from __future__ import annotations

from pathlib import Path


def render_youtube_intake_review(review: dict) -> str:
    """Render a human-readable Markdown review for YouTube intake runs."""
    summary = dict(review.get("summary", {}) or {})
    latest_runs = list(review.get("latest_runs", []) or [])
    recent_video_outcomes = list(review.get("recent_video_outcomes", []) or [])

    lines = [
        "# YouTube Intake Review",
        "",
        f"- Generated At: {str(review.get('generated_at', '') or 'unknown')}",
        "",
        "## Summary",
        "",
        f"- 总运行数：{int(summary.get('total_runs', 0) or 0)}",
        f"- 已完成运行：{int(summary.get('completed_runs', 0) or 0)}",
        f"- 失败运行：{int(summary.get('failed_runs', 0) or 0)}",
        f"- 建议重试视频：{int(summary.get('retry_recommended_videos', 0) or 0)}",
        f"- fallback 视频：{int(summary.get('fallback_videos', 0) or 0)}",
        f"- staged 视频：{int(summary.get('staged_videos', 0) or 0)}",
        f"- failed 视频：{int(summary.get('failed_videos', 0) or 0)}",
        "",
        "## Latest Runs",
        "",
    ]

    if latest_runs:
        for run in latest_runs:
            lines.append(
                "- "
                f"{str(run.get('run_id', '') or 'unknown')} | "
                f"status={str(run.get('status', '') or 'unknown')} | "
                f"discovered={int(run.get('discovered_count', 0) or 0)} | "
                f"staged={int(run.get('staged_count', 0) or 0)} | "
                f"failed={int(run.get('failed_count', 0) or 0)} | "
                f"source_failed={int(run.get('source_failed_count', 0) or 0)}"
            )
    else:
        lines.append("- 暂无 intake run。")

    lines.extend(["", "## Recent Video Outcomes", ""])
    if recent_video_outcomes:
        for item in recent_video_outcomes:
            retry_reason = str(item.get("retry_reason", "") or item.get("brief_fallback_reason", "") or "").strip()
            line = (
                "- "
                f"[{str(item.get('outcome', '') or 'unknown')}] "
                f"{str(item.get('title', '') or 'Untitled')} | "
                f"channel={str(item.get('channel_name', '') or 'unknown')} | "
                f"video_id={str(item.get('video_id', '') or 'unknown')} | "
                f"generation_mode={str(item.get('brief_generation_mode', '') or 'unknown')}"
            )
            if retry_reason:
                line += f" | retry_reason={retry_reason}"
            if int(item.get("retry_recommended", 0) or 0) == 1:
                line += " | retry=yes"
            lines.append(line)
    else:
        lines.append("- 暂无最近视频结果。")

    return "\n".join(lines).strip() + "\n"


def render_youtube_retry_review(review: dict) -> str:
    """Render a human-readable Markdown review for retryable fallback videos."""
    summary = dict(review.get("summary", {}) or {})
    reason_counts = dict(summary.get("reason_counts", {}) or {})
    model_counts = dict(summary.get("model_counts", {}) or {})
    retry_candidates = int(summary.get("retry_candidates", 0) or 0)
    candidates = list(review.get("candidates", []) or [])
    audit_samples = list(review.get("audit_samples", []) or [])

    lines = [
        "# YouTube Retry Review",
        "",
        f"- Generated At: {str(review.get('generated_at', '') or 'unknown')}",
        "",
        "## Retry Pressure",
        "",
        f"- 待重试候选：{retry_candidates}",
        "",
        "### Retry Reasons",
        "",
    ]

    if reason_counts:
        for reason, count in sorted(reason_counts.items(), key=lambda item: (-int(item[1] or 0), item[0])):
            lines.append(f"- {reason}: {int(count or 0)}")
    else:
        lines.append("- 暂无 retry reason。")

    lines.extend(["", "### Models", ""])
    if model_counts:
        for model, count in sorted(model_counts.items(), key=lambda item: (-int(item[1] or 0), item[0])):
            lines.append(f"- {model}: {int(count or 0)}")
    else:
        lines.append("- 暂无模型分布。")

    lines.extend(["", "## Candidates", ""])
    if candidates:
        for item in candidates:
            lines.append(
                "- "
                f"{str(item.get('title', '') or 'Untitled')} | "
                f"video_id={str(item.get('video_id', '') or 'unknown')} | "
                f"channel={str(item.get('channel_name', '') or 'unknown')} | "
                f"generation_mode={str(item.get('brief_generation_mode', '') or 'unknown')} | "
                f"retry_reason={str(item.get('retry_reason', '') or item.get('brief_fallback_reason', '') or 'unknown')} | "
                f"retry_count={int(item.get('retry_count', 0) or 0)}"
            )
    else:
        lines.append("- 当前没有待重试候选。")

    lines.extend(["", "## Audit Samples", ""])
    if audit_samples:
        for item in audit_samples:
            retry_flag = "yes" if int(item.get("retry_recommended", 0) or 0) == 1 else "no"
            lines.append(
                "- "
                f"{str(item.get('title', '') or 'Untitled')} | "
                f"video_id={str(item.get('video_id', '') or 'unknown')} | "
                f"generation_mode={str(item.get('brief_generation_mode', '') or 'unknown')} | "
                f"fallback_reason={str(item.get('brief_fallback_reason', '') or item.get('retry_reason', '') or 'unknown')} | "
                f"retry={retry_flag}"
            )
    else:
        lines.append("- 暂无 fallback 审计样本。")

    return "\n".join(lines).strip() + "\n"


def write_youtube_intake_artifact(review: dict, output_path: str) -> dict:
    """Write a YouTube review artifact to a stable Markdown path."""
    artifact_path = Path(output_path).expanduser()
    artifact_path.parent.mkdir(parents=True, exist_ok=True)

    if _looks_like_retry_review(review):
        artifact_type = "youtube_retry_review"
        markdown = render_youtube_retry_review(review)
    else:
        artifact_type = "youtube_intake_review"
        markdown = render_youtube_intake_review(review)

    artifact_path.write_text(markdown, encoding="utf-8")
    return {
        "artifact_type": artifact_type,
        "output_path": str(artifact_path),
        "markdown": markdown,
    }


def _looks_like_retry_review(review: dict) -> bool:
    if str(review.get("review_type", "") or "") == "youtube_retry_review":
        return True
    summary = dict(review.get("summary", {}) or {})
    return any(
        key in review or key in summary
        for key in ("candidates", "audit_samples", "reason_counts", "model_counts", "retry_candidates")
    )
