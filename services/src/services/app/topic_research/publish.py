"""Topic research delivery helpers."""

from __future__ import annotations

import re

from services.telegram.sender import send_message

MAX_TOPIC_RESEARCH_CHUNK = 3500
_LOCALE_LABELS = {
    "cn": "中文互联网",
    "en": "英文互联网",
    "dual": "中英文双语",
}
_STATUS_LABELS = {
    "ok": "完成",
    "partial": "部分完成",
    "error": "失败",
    "skipped": "跳过",
}


def render_topic_research_message(run_detail: dict) -> str:
    messages = render_topic_research_messages(run_detail)
    if messages:
        return messages[0]
    raise ValueError("Topic Research 缺少 report_markdown；LLM 报告未生成，请先修复 LLM 配置或重新运行。")


def render_topic_research_messages(run_detail: dict) -> list[str]:
    report_markdown = str(run_detail.get("report_markdown", "") or "").strip()
    if not report_markdown:
        raise ValueError("Topic Research 缺少 report_markdown；LLM 报告未生成，请先修复 LLM 配置或重新运行。")

    header = _build_topic_research_header(run_detail)
    title, sections = _parse_markdown_sections(report_markdown)
    if title:
        header = f"{header}\n📝 标题：{title}"

    blocks: list[str] = []
    for heading, body in sections:
        if not body.strip():
            continue
        blocks.append(f"【{heading}】\n{body.strip()}")

    if not blocks:
        cleaned = _clean_markdown_text(report_markdown)
        blocks = [cleaned] if cleaned else []

    return _batch_topic_research_messages(header=header, blocks=blocks)


def publish_topic_research_report(
    *,
    bot_token: str,
    chat_id: str,
    run_detail: dict,
) -> dict:
    messages = render_topic_research_messages(run_detail)
    for message in messages:
        send_message(bot_token, chat_id, message)
    return {
        "status": "published",
        "message_length": sum(len(message) for message in messages),
        "message_count": len(messages),
        "chat_id": chat_id,
    }


def _build_topic_research_header(run_detail: dict) -> str:
    run_type = str(run_detail.get("run_type", "") or "").strip()
    is_monthly = run_type == "monthly_topic_landscape"
    lead = "🗓️ 月度主题研究" if is_monthly else "🧭 专题研究"
    topic = str(run_detail.get("topic", "") or "").strip() or "未命名主题"
    locale = _LOCALE_LABELS.get(str(run_detail.get("locale", "") or "").strip(), str(run_detail.get("locale", "") or "").strip() or "未知")
    window_days = int(run_detail.get("window_days", 30) or 30)
    depth = str(run_detail.get("depth", "") or "standard").strip() or "standard"
    finding_count = int(run_detail.get("finding_count", 0) or 0)
    status = _STATUS_LABELS.get(str(run_detail.get("status", "") or "").strip(), str(run_detail.get("status", "") or "").strip() or "未知")
    run_id = str(run_detail.get("run_id", "") or "").strip()

    lines = [
        lead,
        f"🏷️ 主题：{topic}",
        f"🌐 范围：{locale}",
        f"🕒 窗口：近 {window_days} 天 | 深度：{depth}",
        f"📊 信号：{finding_count} | 状态：{status}",
    ]
    watchlist_set = str(run_detail.get("watchlist_set", "") or "").strip()
    if is_monthly and watchlist_set:
        lines.append(f"📚 Watchlist：{watchlist_set}")
    if run_id:
        lines.append(f"🆔 Run ID：{run_id}")
    return "\n".join(lines)


def _parse_markdown_sections(report_markdown: str) -> tuple[str, list[tuple[str, str]]]:
    title = ""
    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []

    for raw_line in report_markdown.splitlines():
        line = raw_line.rstrip()
        if line.startswith("# "):
            title = _clean_markdown_inline(line[2:].strip())
            continue
        if line.startswith("## "):
            if current_heading:
                sections.append((current_heading, _clean_markdown_text("\n".join(current_lines)).strip()))
            current_heading = _clean_markdown_inline(line[3:].strip())
            current_lines = []
            continue
        current_lines.append(line)

    if current_heading:
        sections.append((current_heading, _clean_markdown_text("\n".join(current_lines)).strip()))

    return title, sections


def _clean_markdown_text(text: str) -> str:
    cleaned_lines: list[str] = []
    blank_pending = False
    for raw_line in str(text or "").splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            if cleaned_lines:
                blank_pending = True
            continue
        normalized = _clean_markdown_inline(line.strip())
        if normalized.startswith("- "):
            normalized = f"• {normalized[2:].strip()}"
        if blank_pending and cleaned_lines:
            cleaned_lines.append("")
        blank_pending = False
        cleaned_lines.append(normalized)
    return "\n".join(cleaned_lines).strip()


def _clean_markdown_inline(text: str) -> str:
    normalized = str(text or "")
    normalized = re.sub(r"`([^`]*)`", r"\1", normalized)
    normalized = normalized.replace("**", "").replace("__", "")
    normalized = normalized.replace("### ", "").replace("## ", "").replace("# ", "")
    normalized = normalized.replace("\\_", "_")
    return normalized.strip()


def _batch_topic_research_messages(*, header: str, blocks: list[str]) -> list[str]:
    if not blocks:
        return [header]

    messages: list[str] = []
    current = ""
    max_block_size = MAX_TOPIC_RESEARCH_CHUNK - len(header) - 10
    flat_blocks: list[str] = []
    for block in blocks:
        flat_blocks.extend(_split_oversized_block(block, max_block_size))

    for block in flat_blocks:
        candidate = f"{current}\n\n{block}" if current else f"{header}\n\n{block}"
        if len(candidate) > MAX_TOPIC_RESEARCH_CHUNK and current:
            messages.append(current.strip())
            current = f"{header}\n\n{block}"
        else:
            current = candidate

    if current:
        messages.append(current.strip())
    return messages


def _split_oversized_block(block: str, max_size: int) -> list[str]:
    if len(block) <= max_size:
        return [block]

    paragraphs = block.split("\n\n")
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) > max_size and current:
            chunks.append(current.strip())
            current = paragraph
        else:
            current = candidate
    if current:
        chunks.append(current.strip())

    final_chunks: list[str] = []
    for chunk in chunks:
        if len(chunk) <= max_size:
            final_chunks.append(chunk)
            continue
        lines = chunk.splitlines()
        line_current = ""
        for line in lines:
            candidate = f"{line_current}\n{line}" if line_current else line
            if len(candidate) > max_size and line_current:
                final_chunks.append(line_current.strip())
                line_current = line
            else:
                line_current = candidate
        if line_current:
            if len(line_current) <= max_size:
                final_chunks.append(line_current.strip())
            else:
                for index in range(0, len(line_current), max_size):
                    final_chunks.append(line_current[index:index + max_size].strip())
    return [chunk for chunk in final_chunks if chunk]
