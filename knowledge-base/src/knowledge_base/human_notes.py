"""Human-readable note generation for briefing archives and YouTube notes."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path


def render_briefing_note(docs: list[dict], run_id: str, generated_at: datetime | None = None) -> str:
    """Render a human-readable markdown note for one briefing run."""
    generated_at = generated_at or datetime.now().astimezone()
    normalized_docs = sorted(
        docs,
        key=lambda doc: int((doc.get("metadata", {}) or {}).get("score", 0) or 0),
        reverse=True,
    )
    tags = Counter()
    categories = Counter()
    scores: list[int] = []

    for doc in normalized_docs:
        metadata = doc.get("metadata", {}) or {}
        tags.update(doc.get("tags", []) or [])
        if metadata.get("ai_category"):
            categories.update([str(metadata["ai_category"])])
        try:
            scores.append(int(metadata.get("score", 0) or 0))
        except (TypeError, ValueError):
            pass

    average_score = round(sum(scores) / len(scores), 1) if scores else 0
    top_tags = ", ".join(tag for tag, _ in tags.most_common(5)) or "无"
    top_categories = ", ".join(name for name, _ in categories.most_common(5)) or "无"

    lines = [
        f"# 晨报沉淀笔记 - {run_id}",
        "",
        f"- 生成时间：{generated_at.isoformat()}",
        f"- 晨报 run_id：`{run_id}`",
        f"- 沉淀文章数：{len(normalized_docs)}",
        f"- 平均归档分数：{average_score}",
        f"- 高频标签：{top_tags}",
        f"- 高频分类：{top_categories}",
        "",
        "## 沉淀条目",
        "",
    ]

    for index, doc in enumerate(normalized_docs, 1):
        metadata = doc.get("metadata", {}) or {}
        lines.extend(
            [
                f"### {index}. {doc.get('title', '无标题')}",
                "",
                f"- 归档分数：{metadata.get('score', 'N/A')}",
                f"- 归档原因：{metadata.get('archive_reason', 'N/A')}",
                f"- 提升状态：{metadata.get('promotion_status', 'archived')}",
                f"- AI 分类：{metadata.get('ai_category', 'N/A')}",
                f"- 标签：{', '.join(doc.get('tags', []) or []) or '无'}",
                f"- 来源：{doc.get('url', '') or doc.get('source_type', '')}",
                "",
            ]
        )

    return "\n".join(lines).strip() + "\n"


def write_briefing_note(
    human_notes_path: str,
    docs: list[dict],
    run_id: str,
    generated_at: datetime | None = None,
) -> str:
    """Write a rendered briefing note to the human notes directory."""
    generated_at = generated_at or datetime.now().astimezone()
    base_dir = Path(human_notes_path).expanduser()
    target_dir = base_dir / "briefings" / generated_at.strftime("%Y") / generated_at.strftime("%m")
    target_dir.mkdir(parents=True, exist_ok=True)
    note_path = target_dir / f"briefing-{run_id}.md"
    note_path.write_text(
        render_briefing_note(docs, run_id=run_id, generated_at=generated_at),
        encoding="utf-8",
    )
    return str(note_path)


def render_youtube_note(docs: list[dict], run_id: str, generated_at: datetime | None = None) -> str:
    """Render a human-readable markdown note for one YouTube intake run."""
    generated_at = generated_at or datetime.now().astimezone()
    normalized_docs = sorted(
        docs,
        key=lambda doc: (
            _coerce_int((doc.get("metadata", {}) or {}).get("learning_value")),
            _coerce_int((doc.get("metadata", {}) or {}).get("archive_value")),
            str(doc.get("created_at", "") or ""),
        ),
        reverse=True,
    )
    tags = Counter()
    channels = Counter()
    time_sensitivity = Counter()
    entities = Counter()
    learning_values: list[int] = []
    archive_values: list[int] = []
    eventful_count = 0

    for doc in normalized_docs:
        metadata = doc.get("metadata", {}) or {}
        tags.update(doc.get("tags", []) or [])
        if metadata.get("channel_name"):
            channels.update([str(metadata["channel_name"])])
        if metadata.get("time_sensitivity"):
            time_sensitivity.update([str(metadata["time_sensitivity"])])

        doc_entities = metadata.get("event_entities") or []
        if isinstance(doc_entities, str):
            doc_entities = [doc_entities]
        entities.update(str(item).strip() for item in doc_entities if str(item).strip())

        learning_value = _coerce_int(metadata.get("learning_value"))
        archive_value = _coerce_int(metadata.get("archive_value"))
        if learning_value:
            learning_values.append(learning_value)
        if archive_value:
            archive_values.append(archive_value)

        if str(metadata.get("event_signal_summary", "") or "").strip() or entities:
            eventful_count += 1

    average_learning_value = round(sum(learning_values) / len(learning_values), 1) if learning_values else 0
    average_archive_value = round(sum(archive_values) / len(archive_values), 1) if archive_values else 0
    top_tags = ", ".join(tag for tag, _ in tags.most_common(5)) or "无"
    top_channels = ", ".join(name for name, _ in channels.most_common(5)) or "无"
    top_time_sensitivity = ", ".join(name for name, _ in time_sensitivity.most_common(5)) or "无"
    top_entities = ", ".join(name for name, _ in entities.most_common(8)) or "无"

    lines = [
        f"# YouTube 知识稿笔记 - {run_id}",
        "",
        f"- 生成时间：{generated_at.isoformat()}",
        f"- YouTube run_id：`{run_id}`",
        f"- 知识稿条目数：{len(normalized_docs)}",
        f"- 带事件信号条目数：{eventful_count}",
        f"- 平均学习值：{average_learning_value}",
        f"- 平均归档值：{average_archive_value}",
        f"- 高频频道：{top_channels}",
        f"- 高频时效：{top_time_sensitivity}",
        f"- 高频标签：{top_tags}",
        f"- 高频实体：{top_entities}",
        "",
        "## 知识稿条目",
        "",
    ]

    for index, doc in enumerate(normalized_docs, 1):
        metadata = doc.get("metadata", {}) or {}
        event_entities = metadata.get("event_entities") or []
        if isinstance(event_entities, str):
            event_entities = [event_entities]
        event_entities = [str(item).strip() for item in event_entities if str(item).strip()]
        lines.extend(
            [
                f"### {index}. {doc.get('title', '无标题')}",
                "",
                f"- 频道：{metadata.get('channel_name', 'N/A')}",
                f"- 时效：{metadata.get('time_sensitivity', 'N/A')}",
                f"- 学习值：{metadata.get('learning_value', 'N/A')}",
                f"- 归档值：{metadata.get('archive_value', 'N/A')}",
                f"- 生成方式：{metadata.get('brief_generation_mode', 'N/A')}",
                f"- 回退原因：{metadata.get('brief_fallback_reason', '无') or '无'}",
                f"- 标签：{', '.join(doc.get('tags', []) or []) or '无'}",
                f"- 来源：{doc.get('url', '') or doc.get('source_type', '')}",
            ]
        )
        if str(metadata.get("event_signal_summary", "") or "").strip():
            lines.append(f"- 事件摘要：{metadata['event_signal_summary']}")
        if event_entities:
            lines.append(f"- 事件实体：{', '.join(event_entities)}")
        lines.extend(["", ""])

    return "\n".join(lines).strip() + "\n"


def write_youtube_note(
    human_notes_path: str,
    docs: list[dict],
    run_id: str,
    generated_at: datetime | None = None,
) -> str:
    """Write a rendered YouTube note to the human notes directory."""
    generated_at = generated_at or datetime.now().astimezone()
    base_dir = Path(human_notes_path).expanduser()
    target_dir = base_dir / "youtube" / generated_at.strftime("%Y") / generated_at.strftime("%m")
    target_dir.mkdir(parents=True, exist_ok=True)
    note_path = target_dir / f"youtube-{run_id}.md"
    note_path.write_text(
        render_youtube_note(docs, run_id=run_id, generated_at=generated_at),
        encoding="utf-8",
    )
    return str(note_path)


def _coerce_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
