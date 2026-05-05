"""Publish a rendered briefing and mark source articles as read."""

from services.freshrss.marker import mark_articles_as_read
from services.telegram.renderer import render_briefing
from services.telegram.sender import send_message


def execute(
    scored_articles: list[dict],
    bot_token: str,
    chat_id: str,
    freshrss_url: str,
    freshrss_token: str,
    urgent_only: bool = False,
    readback_article_ids: list[str] | None = None,
) -> dict:
    messages = render_briefing(scored_articles, urgent_only=urgent_only)
    for message in messages:
        send_message(bot_token, chat_id, message, parse_mode="HTML")

    article_ids = [article.get("id") for article in scored_articles if article.get("id")]
    read_article_ids = list(readback_article_ids or [])
    read_count = 0
    if read_article_ids:
        read_count = mark_articles_as_read(freshrss_url, freshrss_token, read_article_ids)
    return {
        "message": "\n---\n".join(messages),
        "messages": messages,
        "read_count": read_count,
        "article_ids": article_ids,
        "read_article_ids": read_article_ids,
    }
