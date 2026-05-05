"""Compatibility checks for extracted YouTube brief heuristic helpers."""

from services.app import youtube_brief_heuristics, youtube_brief_processing


def test_youtube_brief_heuristics_module_exports_core_helpers():
    assert callable(youtube_brief_heuristics._extract_informative_sentences)
    assert callable(youtube_brief_heuristics._sanitize_evidence_snippets)
    assert callable(youtube_brief_heuristics._select_knowledge_points)
    assert callable(youtube_brief_heuristics._fallback_brief)


def test_youtube_brief_heuristics_module_preserves_evidence_filtering_behavior():
    video = {
        "title": "Credit Card Tech",
        "description": "A video about card technology.",
        "topic_tags": ["science", "security"],
        "transcript_text": (
            "That's the antenna. "
            "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back. "
            "So as people in the room speak, the sound vibrates the diaphragm, and that changes the capacitance "
            "between the two plates, which in turn alters the resonant frequency. "
            "It is similar."
        ),
    }

    sentences = youtube_brief_heuristics._split_transcript_sentences(video["transcript_text"])
    keywords = youtube_brief_heuristics._extract_keywords("Credit Card Tech science security")
    evidence = youtube_brief_heuristics._sanitize_evidence_snippets(
        [
            "That's the antenna.",
            "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back.",
            "It is similar.",
        ],
        sentences,
        keywords,
    )

    assert evidence == [
        "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back."
    ]


def test_youtube_brief_processing_delegates_heuristic_helpers_to_module(monkeypatch):
    captured = {}

    def fake_extract_informative_sentences(video, transcript_text):
        captured["video"] = video
        captured["transcript_text"] = transcript_text
        return ["A grounded transcript sentence."]

    def fake_sanitize_evidence_snippets(candidates, transcript_sentences, keywords):
        captured["candidates"] = list(candidates)
        captured["transcript_sentences"] = list(transcript_sentences)
        captured["keywords"] = set(keywords)
        return ["Grounded evidence."]

    def fake_select_knowledge_points(video, informative_sentences, core_takeaways, summary):
        captured["knowledge_video"] = video
        captured["informative_sentences"] = list(informative_sentences)
        captured["core_takeaways"] = list(core_takeaways)
        captured["summary"] = summary
        return ["Recovered knowledge point"]

    monkeypatch.setattr(youtube_brief_heuristics, "_extract_informative_sentences", fake_extract_informative_sentences)
    monkeypatch.setattr(youtube_brief_heuristics, "_sanitize_evidence_snippets", fake_sanitize_evidence_snippets)
    monkeypatch.setattr(youtube_brief_heuristics, "_select_knowledge_points", fake_select_knowledge_points)

    normalized = youtube_brief_processing.normalize_brief(
        {
            "brief_title": "Recovered brief",
            "one_paragraph_summary": "",
            "core_takeaways": ["Core takeaway"],
            "knowledge_points": [],
            "methods_or_frameworks": [],
            "use_cases": [],
            "caveats": [],
            "evidence_snippets": ["Draft evidence"],
            "learning_value": 70,
            "archive_value": 75,
            "topic_tags": ["security"],
        },
        {
            "title": "Recovered brief",
            "description": "Testing delegation into heuristic helpers.",
            "topic_tags": ["security"],
            "transcript_text": "A grounded transcript sentence.",
        },
    )

    assert normalized["knowledge_points"] == ["Recovered knowledge point"]
    assert normalized["evidence_snippets"] == ["Grounded evidence."]
    assert captured["transcript_text"] == "A grounded transcript sentence."
    assert captured["transcript_sentences"] == ["A grounded transcript sentence."]
    assert "security" in captured["keywords"]


def test_fallback_brief_includes_channel_name_in_event_entities_for_official_videos():
    video = {
        "title": "Introducing Claude Code",
        "channel_name": "Anthropic",
        "description": "A launch video for Claude Code.",
        "topic_tags": ["ai", "official", "model_release"],
        "transcript_text": "Today we are introducing Claude Code for developers.",
    }

    brief = youtube_brief_heuristics._fallback_brief(video, "llm_read_timeout")

    assert "Anthropic" in brief["event_entities"]