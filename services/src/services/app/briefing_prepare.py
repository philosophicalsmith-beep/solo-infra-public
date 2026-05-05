"""Prepare articles for the daily briefing agent workflow."""

from services.freshrss.client import fetch_articles, get_auth_token
from services.freshrss.dedup import dedup_articles
from services.youtube.detector import extract_video_id, is_youtube_url
from services.youtube.transcript import fetch_transcript


MAX_TRANSCRIPT_LENGTH = 2000


def execute(
    freshrss_url: str,
    freshrss_user: str,
    freshrss_api_password: str,
    since_hours: int = 24,
    limit: int = 250,
    max_articles: int = 50,
    dedup_title_threshold: float = 0.8,
    already_pushed_ids: set[str] | None = None,
    return_snapshot: bool = False,
) -> list[dict] | dict:
    """Fetch, deduplicate, enrich, and cap articles for agent evaluation."""
    token = get_auth_token(freshrss_url, freshrss_user, freshrss_api_password)
    raw_articles = fetch_articles(
        freshrss_url,
        token,
        since_hours=since_hours,
        limit=limit,
    )
    articles = [dict(article) for article in raw_articles]
    if already_pushed_ids:
        articles = [
            article
            for article in articles
            if article.get("id") not in already_pushed_ids
        ]

    capped = prepare_snapshot_candidates(
        articles=articles,
        max_articles=max_articles,
        dedup_title_threshold=dedup_title_threshold,
    )

    if return_snapshot:
        return {
            "snapshot_articles": [dict(article) for article in raw_articles],
            "candidate_articles": capped,
        }

    return capped


def prepare_snapshot_candidates(
    articles: list[dict],
    max_articles: int = 50,
    dedup_title_threshold: float = 0.8,
) -> list[dict]:
    """Apply the deterministic candidate selection pipeline to a local article snapshot."""
    normalized_max_articles = _coerce_positive_int(max_articles, field_name="max_articles")
    prepared_articles = [dict(article) for article in articles]
    prepared_articles = dedup_articles(prepared_articles, title_threshold=dedup_title_threshold)
    prepared_articles = sorted(
        prepared_articles,
        key=lambda article: int(article.get("published", 0)),
        reverse=True,
    )
    capped = prepared_articles[:normalized_max_articles]
    _enrich_youtube_articles(capped)
    return capped


def _enrich_youtube_articles(articles: list[dict]) -> None:
    for article in articles:
        url = article.get("url", "")
        if not is_youtube_url(url):
            continue
        video_id = extract_video_id(url)
        if not video_id:
            continue
        transcript = fetch_transcript(video_id)
        if not transcript:
            continue
        article["is_youtube"] = True
        article["transcript_language"] = transcript["language"]
        article["transcript_text"] = transcript["text"][:MAX_TRANSCRIPT_LENGTH]


def _coerce_positive_int(value: int, *, field_name: str) -> int:
    try:
        normalized_value = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} 必须是正整数") from exc
    if normalized_value <= 0:
        raise ValueError(f"{field_name} 必须是正整数")
    return normalized_value
