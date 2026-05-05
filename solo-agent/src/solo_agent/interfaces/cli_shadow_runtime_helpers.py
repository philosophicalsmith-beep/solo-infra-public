"""Helper functions for CLI shadow serial runtime flows."""

import json


def extract_preview_item_count(tool_calls: list[dict]) -> int:
    for tool_call in reversed(tool_calls):
        if tool_call.get("tool") != "publish_briefing":
            continue
        try:
            payload = json.loads(tool_call.get("result", "{}") or "{}")
        except json.JSONDecodeError:
            return 0
        return int(payload.get("article_count", 0) or 0)
    return 0


def extract_handoff_summary(tool_calls: list[dict]) -> dict:
    scored_articles = _extract_publish_scored_articles_payload(tool_calls)
    if not scored_articles:
        return {"item_count": 0, "items": []}

    items: list[dict] = []
    for article in scored_articles[:5]:
        title = str(article.get("event_title") or article.get("title") or "").strip()
        summary = str(article.get("summary", "") or "").strip()
        if not title:
            continue
        items.append(
            {
                "event_id": str(article.get("event_id", "") or "").strip(),
                "title": title,
                "ai_category": str(article.get("ai_category", "") or "").strip(),
                "summary": summary[:120],
                "folded_count": int(article.get("folded_count", 0) or 0),
            }
        )
    return {
        "item_count": len(items),
        "items": items,
    }


def extract_scored_articles(tool_calls: list[dict]) -> list[dict]:
    return [dict(item) for item in _extract_publish_scored_articles_payload(tool_calls)]


def compose_shadow_serial_prompt(prompt: str | None, handoff_history: list[dict]) -> str | None:
    if not handoff_history:
        return prompt

    recent_summaries = handoff_history[-2:]
    lines = [
        prompt or "请执行 legacy skill：daily-briefing",
        "",
        "前序批次交接摘要：",
        "以下事件已在更早批次预演过。默认不要重复输出同一事件；只有在当前批次出现明确新增进展时，才补充为增量。",
    ]
    for summary_index, handoff in enumerate(recent_summaries, start=1):
        lines.append(f"批次摘要 {summary_index}:")
        for item in handoff.get("items", []):
            title = str(item.get("title", "")).strip()
            category = str(item.get("ai_category", "")).strip()
            folded_count = int(item.get("folded_count", 0) or 0)
            summary_text = str(item.get("summary", "")).strip()
            line = f"- {title}"
            if category:
                line += f" [{category}]"
            if folded_count > 0:
                line += f" (folded={folded_count})"
            if summary_text:
                line += f": {summary_text}"
            lines.append(line)
    return "\n".join(lines)


def _extract_publish_scored_articles_payload(tool_calls: list[dict]) -> list[dict]:
    for tool_call in reversed(tool_calls):
        if tool_call.get("tool") != "publish_briefing":
            continue
        try:
            scored_articles = json.loads(tool_call.get("args", {}).get("scored_articles_json", "[]") or "[]")
        except json.JSONDecodeError:
            return []
        if isinstance(scored_articles, dict):
            scored_articles = scored_articles.get("articles", [])
        if not isinstance(scored_articles, list):
            return []
        return [item for item in scored_articles if isinstance(item, dict)]
    return []
