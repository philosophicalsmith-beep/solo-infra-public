"""YouTube transcript helpers."""

from youtube_transcript_api import YouTubeTranscriptApi


def fetch_transcript(video_id: str) -> dict | None:
    """Fetch a video transcript, preferring Chinese then English then Japanese."""
    api = YouTubeTranscriptApi()
    priorities = [
        (["zh-Hans", "zh", "zh-CN", "zh-TW"], "中文"),
        (["en", "en-US", "en-GB"], "英文"),
        (["ja"], "日文"),
    ]

    for languages, label in priorities:
        try:
            snippets = api.fetch(video_id, languages=languages)
            text = _snippets_to_text(snippets)
            if text:
                return {"text": text, "language": label}
        except Exception:
            continue

    try:
        transcript_list = api.list(video_id)
        for transcript in transcript_list:
            try:
                text = _snippets_to_text(transcript.fetch())
                if text:
                    return {"text": text, "language": f"{transcript.language}(回退)"}
            except Exception:
                continue
    except Exception:
        return None

    return None


def _snippets_to_text(snippets) -> str:
    texts: list[str] = []
    for snippet in snippets:
        if hasattr(snippet, "text"):
            texts.append(snippet.text)
        elif isinstance(snippet, dict) and "text" in snippet:
            texts.append(snippet["text"])
    return " ".join(texts).strip()
