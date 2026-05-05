"""Write archival candidates into NAS staging markdown files."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re


FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def export_archives(run_id: str, records: list[dict], staging_dir: str) -> list[dict]:
    """Export archival records into the staging inbox as markdown files."""
    base_dir = Path(staging_dir).expanduser()
    if not staging_dir or not base_dir.exists() or not base_dir.is_dir():
        return [
            {
                "article_id": str(record.get("article_id", "")).strip(),
                "staging_path": str(base_dir / "inbox" / f"{run_id}__{_sanitize(str(record.get('article_id', '')).strip())}.md"),
                "status": "failed",
                "error_message": f"staging 根目录不存在: {base_dir}",
            }
            for record in records
        ]

    inbox_dir = base_dir / "inbox"
    processed_dir = base_dir / "processed"
    failed_dir = base_dir / "failed"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    failed_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    for record in records:
        article_id = str(record.get("article_id", "")).strip()
        filename = f"{run_id}__{_sanitize(article_id)}.md"
        target = inbox_dir / filename
        try:
            target.write_text(_render_markdown(record, run_id), encoding="utf-8")
            results.append(
                {
                    "article_id": article_id,
                    "staging_path": str(target),
                    "status": "exported",
                    "error_message": "",
                }
            )
        except Exception as exc:  # pragma: no cover - filesystem failures are hard to reproduce deterministically
            results.append(
                {
                    "article_id": article_id,
                    "staging_path": str(target),
                    "status": "failed",
                    "error_message": str(exc),
                }
            )
    return results


def _render_markdown(record: dict, run_id: str) -> str:
    now = datetime.now().astimezone().isoformat()
    tags = record.get("tags", [])
    merged_ids = record.get("merged_ids", [])
    lines = [
        "---",
        f"title: {_yaml_scalar(record.get('title', ''))}",
        f"url: {_yaml_scalar(record.get('url', ''))}",
        f"source: {_yaml_scalar(record.get('source', ''))}",
        f"published_at: {_yaml_scalar(record.get('published_at', ''))}",
        f"score: {int(record.get('score', 0))}",
        f"ai_category: {_yaml_scalar(record.get('ai_category', ''))}",
        "tags:",
    ]
    for tag in tags:
        lines.append(f"  - {_yaml_scalar(tag)}")
    lines.extend(
        [
            "merged_ids:",
        ]
    )
    for item in merged_ids:
        lines.append(f"  - {_yaml_scalar(item)}")
    lines.extend(
        [
            "source_skill: daily-briefing",
            f"run_id: {_yaml_scalar(run_id)}",
            f"archive_reason: {_yaml_scalar(record.get('archive_reason', ''))}",
            f"promotion_status: {_yaml_scalar(record.get('promotion_status', 'archived'))}",
            f"staged_at: {_yaml_scalar(now)}",
            "---",
            "",
            f"# {record.get('title', '').strip() or '无标题'}",
            "",
            "## AI 摘要",
            "",
            record.get("summary", "").strip() or "无摘要",
            "",
            "## 原文",
            "",
            record.get("content", "").strip() or "无正文",
            "",
        ]
    )
    return "\n".join(lines)


def _sanitize(value: str) -> str:
    sanitized = FILENAME_RE.sub("_", value).strip("._")
    return sanitized or "article"


def _yaml_scalar(value: str) -> str:
    text = str(value or "")
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'
