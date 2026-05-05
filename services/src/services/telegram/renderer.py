"""Render structured briefing data into Telegram-friendly HTML messages."""

import html
from collections import defaultdict

MAX_CHUNK = 3500
_ROLE_ORDER = {"representative": 0, "incremental": 1, "duplicate": 2}


def _escape(text: str) -> str:
    """Escape HTML entities in user-supplied text."""
    return html.escape(str(text))


def _safe_str(value: object) -> str:
    """Safely convert a possibly-None value to a stripped string."""
    return str(value).strip() if value else ""


def _score_badge(score: int) -> str:
    """Convert internal article score to a user-facing relevance badge."""
    if score >= 85:
        return "🔴 高度相关"
    if score >= 70:
        return "🟠 较相关"
    if score >= 50:
        return "🟡 一般相关"
    return "⚪ 低相关"


def _split_oversized_block(block: str, max_size: int) -> list[str]:
    """Split oversized blocks on paragraph boundaries, then hard-cut as fallback."""
    if len(block) <= max_size:
        return [block]

    segments = block.split("\n\n")
    chunks: list[str] = []
    current = ""

    for segment in segments:
        candidate = f"{current}\n\n{segment}" if current else segment
        if len(candidate) > max_size and current:
            chunks.append(current.strip())
            current = segment
        else:
            current = candidate

    if current:
        chunks.append(current.strip())

    final_chunks: list[str] = []
    for chunk in chunks:
        if len(chunk) <= max_size:
            final_chunks.append(chunk)
            continue
        for index in range(0, len(chunk), max_size):
            final_chunks.append(chunk[index:index + max_size])

    return final_chunks


def render_briefing(scored_articles: list[dict], urgent_only: bool = False) -> list[str]:
    """Render scored articles into a sequence of HTML Telegram messages.

    Returns a list of HTML strings, each guaranteed ≤ 3500 characters,
    safe for ``send_message(..., parse_mode="HTML")``.
    """
    if not scored_articles:
        return ["暂无高相关度文章。"]

    # ── Grouping ──────────────────────────────────────────────
    events: dict[str, list[dict]] = defaultdict(list)
    standalone: list[dict] = []

    for article in scored_articles:
        event_key = _safe_str(article.get("event_id") or article.get("event_title"))
        if event_key:
            events[event_key].append(article)
        else:
            standalone.append(article)

    # ── Render blocks (one per event / standalone bucket) ─────
    blocks: list[str] = []

    # Sort events: urgent first, then by max score descending
    sorted_events = sorted(
        events.items(),
        key=lambda kv: (
            any(a.get("is_urgent") for a in kv[1]),
            max((a.get("score", 0) or 0) for a in kv[1]),
            kv[0],
        ),
        reverse=True,
    )

    for _event_key, articles in sorted_events:
        articles = sorted(
            articles,
            key=lambda article: (
                _ROLE_ORDER.get(_safe_str(article.get("event_role")), 9),
                -(int(article.get("score", 0) or 0)),
            ),
        )
        event_title = _safe_str(articles[0].get("event_title")) or "未命名事件"
        has_urgent = any(a.get("is_urgent") for a in articles)

        lines: list[str] = []
        urgent_badge = " 🚨" if has_urgent and not urgent_only else ""
        lines.append(f"🔥 <b>[事件] {_escape(event_title)}</b>{urgent_badge}")
        lines.append(f"📌 <i>共发现 {len(articles)} 篇相关报道</i>")
        lines.append("")

        for article in articles:
            lines.append(_render_article_html(article, is_urgent_context=urgent_only))
            lines.append("")

        blocks.append("\n".join(lines).strip())

    if standalone:
        lines = []
        lines.append("⚡ <b>[其他高能资讯]</b>")
        lines.append("")
        for article in standalone:
            lines.append(_render_article_html(article, is_urgent_context=urgent_only))
            lines.append("")
        blocks.append("\n".join(lines).strip())

    # ── Anti-spam batching ────────────────────────────────────
    header = "🚨 <b>重要资讯</b>\n\n" if urgent_only else "🗞️ <b>过去24小时全景概览</b>\n\n"
    flat_blocks: list[str] = []
    max_block_size = MAX_CHUNK - len(header) - 10
    for block in blocks:
        flat_blocks.extend(_split_oversized_block(block, max_block_size))

    messages: list[str] = []
    current_chunk = ""

    for block in flat_blocks:
        candidate = (current_chunk + "\n\n" + block) if current_chunk else (header + block)
        if len(candidate) > MAX_CHUNK and current_chunk:
            messages.append(current_chunk.strip())
            # Subsequent cards also get a header for context
            current_chunk = header + block
        else:
            current_chunk = candidate

    if current_chunk:
        messages.append(current_chunk.strip())

    return messages


def _render_article_html(article: dict, is_urgent_context: bool) -> str:
    """Render a single article as an HTML snippet with blockquote."""
    score = int(article.get("score", 0) or 0)
    title = _escape(_safe_str(article.get("title")) or "无标题")
    source = _escape(_safe_str(article.get("source")) or "未知来源")
    summary = _escape(_safe_str(article.get("summary")))
    url = _escape(_safe_str(article.get("url")))
    incremental_note = _escape(_safe_str(article.get("incremental_note")))
    folded_count = int(article.get("folded_count") or 0)

    is_urgent = article.get("is_urgent")
    icon = "🚨" if is_urgent and not is_urgent_context else "▪️"
    badge = _score_badge(score)

    lines = [f"{icon} <b>{title}</b>  <i>{badge}</i>"]

    # Body inside blockquote
    body_lines: list[str] = []
    if summary and summary != title:
        body_lines.append(summary)

    if incremental_note:
        body_lines.append(f"<i>补充：{incremental_note}</i>")

    if folded_count > 0:
        body_lines.append(f"<i>(另有 {folded_count} 篇重复报道被折叠)</i>")

    historical = article.get("related_historical_events") or []
    if historical:
        dates = [h.get("created_at", "")[:10] for h in historical if h.get("created_at")]
        earliest = min(dates, default=None)
        if earliest:
            body_lines.append(f"<i>(追踪：自 {earliest} 开始关注，共 {len(historical)} 次)</i>")

    link_line = f"🔗 <a href=\"{url}\">{source}</a>" if url else f"📡 <i>{source}</i>"
    body_lines.append(link_line)

    lines.append("<blockquote expandable>")
    lines.append("\n".join(body_lines))
    lines.append("</blockquote>")

    return "\n".join(lines)
