"""Tests for YouTube knowledge intake staging."""

import json
import sqlite3
import threading
import time
from unittest.mock import MagicMock

import httpx

from services.app.youtube_knowledge_intake import (
    execute,
    generate_video_brief,
    main,
    retry_recommended_fallbacks,
    render_staging_markdown,
    _resolve_max_concurrent_videos,
    _resolve_qwen_base_url,
    _resolve_qwen_model,
    _resolve_qwen_timeout_seconds,
)


def test_render_staging_markdown_contains_youtube_frontmatter():
    record = {
        "video_id": "abc123",
        "title": "Agent 工作流方法",
        "url": "https://www.youtube.com/watch?v=abc123",
        "channel_name": "Example Creator",
        "channel_id": "UC_TEST",
        "discovery_source": "channel_videos_page",
        "published_at": "2026-03-27T10:00:00+08:00",
        "transcript_language": "英文",
        "learning_value": 88,
        "archive_value": 91,
        "promotion_status": "archived",
        "archive_reason": "high_archive_value",
        "brief_generation_mode": "llm",
        "brief_fallback_reason": "",
        "topic_tags": ["agent", "workflow"],
        "run_id": "20260327-100000-youtube-knowledge-intake",
        "summary": "这是一段视频摘要。",
        "core_takeaways": ["结论 1"],
        "knowledge_points": ["知识点 1"],
        "methods_or_frameworks": ["方法 1"],
        "use_cases": ["场景 1"],
        "caveats": ["注意 1"],
        "evidence_snippets": ["证据 1"],
    }

    markdown = render_staging_markdown(record)

    assert 'source_type: "youtube_video_brief"' in markdown
    assert 'source_skill: "youtube-knowledge-intake"' in markdown
    assert 'video_id: "abc123"' in markdown
    assert 'discovery_source: "channel_videos_page"' in markdown
    assert 'brief_generation_mode: "llm"' in markdown
    assert 'qwen_model: ""' in markdown
    assert "## 关键知识点" in markdown
    assert "- Discovery Source: channel_videos_page" in markdown


def test_render_staging_markdown_includes_event_signal_fields():
    record = {
        "video_id": "event123",
        "title": "OpenAI 发布新模型能力更新",
        "url": "https://www.youtube.com/watch?v=event123",
        "channel_name": "OpenAI",
        "channel_id": "UC_OPENAI",
        "discovery_source": "channel_videos_page",
        "published_at": "2026-04-02T10:00:00+08:00",
        "transcript_language": "英文",
        "learning_value": 90,
        "archive_value": 94,
        "promotion_status": "archived",
        "archive_reason": "high_archive_value",
        "brief_generation_mode": "llm",
        "brief_fallback_reason": "",
        "topic_tags": ["ai", "model_release"],
        "run_id": "20260402-100000-youtube-knowledge-intake",
        "summary": "这段视频概述了 OpenAI 新模型能力更新。",
        "core_takeaways": ["OpenAI 更新了模型能力边界。"],
        "knowledge_points": ["新模型能力覆盖更长上下文。"],
        "methods_or_frameworks": ["能力演示"],
        "use_cases": ["模型评估"],
        "caveats": ["仍需关注公开信息与实际可用性的差异。"],
        "evidence_snippets": ["We are expanding the model context window."],
        "event_signal_summary": "OpenAI 公布了新模型能力更新与发布时间窗口。",
        "event_entities": ["OpenAI", "model context window"],
        "time_sensitivity": "timely",
    }

    markdown = render_staging_markdown(record)

    assert 'event_signal_summary: "OpenAI 公布了新模型能力更新与发布时间窗口。"' in markdown
    assert 'time_sensitivity: "timely"' in markdown
    assert 'event_entities:' in markdown
    assert '  - "OpenAI"' in markdown
    assert "## 事件信号" in markdown
    assert "- 时间敏感性：timely" in markdown


def test_generate_video_brief_request_failure_returns_auditable_fallback(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "- Okay.\n"
            "- Wow.\n"
            "Modern credit cards often contain layered chips and antennas that enable contactless communication over short distances.\n"
            "The video explains how payment terminals energize the card and exchange encrypted information without a battery.\n"
            "It also compares magnetic stripes, chip cards, and RFID designs in terms of security and reliability.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    assert result["generation_mode"] == "fallback"
    assert result["fallback_reason"] == "llm_request_failed"
    assert result["brief"]["core_takeaways"]
    assert "Okay" not in result["brief"]["core_takeaways"][0]
    assert "contactless communication" in result["brief"]["one_paragraph_summary"]


def test_generate_video_brief_timeout_returns_read_timeout_fallback(monkeypatch):
    video = {
        "title": "Timeout Example",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "Video description",
        "topic_tags": ["systems"],
        "transcript_text": "This transcript explains how the system works and why the design matters.",
    }

    def fake_post(*args, **kwargs):
        raise httpx.ReadTimeout("request timed out")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
        timeout_seconds=3.0,
    )

    assert result["generation_mode"] == "fallback"
    assert result["fallback_reason"] == "llm_read_timeout"
    assert result["brief"]["core_takeaways"]


def test_generate_video_brief_retries_with_shorter_transcript_after_read_timeout(monkeypatch):
    video = {
        "title": "Long Transcript Example",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "Video description",
        "topic_tags": ["systems"],
        "transcript_text": " ".join(["This transcript explains how the system works in detail."] * 300),
    }
    calls: list[int] = []

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "系统工作机制",
                            "one_paragraph_summary": "该视频解释了系统如何工作。",
                            "core_takeaways": ["系统通过分层结构协同工作。"],
                            "knowledge_points": ["系统通过分层结构协同工作。"],
                            "methods_or_frameworks": ["分层结构"],
                            "use_cases": ["用于理解系统设计。"],
                            "caveats": ["需要关注组件间依赖。"],
                            "evidence_snippets": [
                                "This transcript explains how the system works in detail."
                            ],
                            "learning_value": 88,
                            "archive_value": 84,
                            "topic_tags": ["systems"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        transcript_length = len(kwargs["json"]["messages"][1]["content"])
        calls.append(transcript_length)
        if len(calls) == 1:
            raise httpx.ReadTimeout("request timed out")
        return response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
        timeout_seconds=3.0,
    )

    assert result["generation_mode"] == "llm"
    assert calls[1] < calls[0]
    assert result["brief"]["one_paragraph_summary"] == "该视频解释了系统如何工作。"


def test_generate_video_brief_fallback_prioritizes_topic_sentences_over_storytelling(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "Then in 1952, they detected a radio signal coming from the ambassador's office.\n"
            "An operator at the nearby British embassy was monitoring Soviet radio channels when he heard people speaking, not Russian, but English.\n"
            "Modern credit cards often contain layered chips and antennas that enable contactless communication over short distances.\n"
            "The video explains how payment terminals energize the card and exchange encrypted information without a battery.\n"
            "It also compares magnetic stripes, chip cards, and RFID designs in terms of security and reliability.\n"
            "In this pair of videos, we're going to uncover all of the credit card's hidden features and put them to the test.\n"
            "So these new cards seem to solve the problem, speed and security, and that's what today's sponsor Saily is all about.\n"
            "So whenever the Soviets wanted to listen to a conversation, they blasted radio waves from outside, likely from a van or a nearby building.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    summary = result["brief"]["one_paragraph_summary"]
    takeaways = " ".join(result["brief"]["core_takeaways"])
    assert result["generation_mode"] == "fallback"
    assert "credit cards" in summary or "payment terminals" in summary
    assert "embassy" not in summary.lower()
    assert "soviet" not in takeaways.lower()
    assert "sponsor" not in takeaways.lower()
    assert "pair of videos" not in takeaways.lower()
    assert "credit cards" in takeaways.lower() or "chip cards" in takeaways.lower()


def test_generate_video_brief_fallback_prioritizes_mechanism_over_history(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "Modern credit cards often contain layered chips and antennas that enable contactless communication over short distances.\n"
            "The video explains how payment terminals energize the card and exchange encrypted information without a battery.\n"
            "It also compares magnetic stripes, chip cards, and RFID designs in terms of security and reliability.\n"
            "This was the first universal credit card.\n"
            "By the late '60s, credit card fraud was costing the banks $100 million a year, around a billion in today's money.\n"
            "Then in the early 1960s, they wanted to create a more secure ID card for CIA officials, and to do that, they brought in IBM engineer Forrest Parry.\n"
            "The first magnetic stripe credit cards were rolled out in 1970.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    summary = result["brief"]["one_paragraph_summary"].lower()
    takeaways = " ".join(result["brief"]["core_takeaways"]).lower()
    assert result["generation_mode"] == "fallback"
    assert "contactless communication" in summary
    assert (
        "payment terminals energize the card" in summary
        or "exchange encrypted information" in summary
        or "magnetic stripes, chip cards, and rfid designs" in summary
        or "security and reliability" in summary
    )
    assert "first universal credit card" not in summary
    assert "late '60s" not in takeaways
    assert "rolled out in 1970" not in takeaways


def test_generate_video_brief_fallback_prefers_high_signal_mechanism_over_topic_matched_history(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "This was the first universal credit card.\n"
            "By the late '60s, credit card fraud was costing the banks $100 million a year, around a billion in today's money.\n"
            "That's because as the radio waves hit the antenna, their electric field tugs on the electrons inside, causing them to oscillate and create an alternating current inside the antenna, which in turn re-radiates a signal out.\n"
            "At most frequencies, that signal is very weak, but around 900 megahertz, each push from the radio waves lines up almost perfectly with how the electrons oscillate.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    summary = result["brief"]["one_paragraph_summary"].lower()
    assert result["generation_mode"] == "fallback"
    assert "alternating current" in summary or "electrons inside" in summary
    assert "first universal credit card" not in summary


def test_generate_video_brief_fallback_denoises_low_density_knowledge_points(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "That's because as the radio waves hit the antenna, their electric field tugs on the electrons inside, causing them to oscillate and create an alternating current inside the antenna, which in turn re-radiates a signal out.\n"
            "To see how it works, we're gonna simulate sending some radio waves at the bug and monitor any signal we get back.\n"
            "At most frequencies, that signal is very weak, but around 900 megahertz, each push from the radio waves lines up almost perfectly with how the electrons oscillate.\n"
            "So what's very interesting about magnetic stripes, and this is an old card from our fellow writer, Casper, and what we're gonna do is we're gonna show that if you get a little bit of iron filings on the back of this card, we're just gonna run it through here.\n"
            "(phone beeps) - [Henry] Right, with the antenna, it works now.\n"
            "This process was slow and all the information was clearly visible on the cards.\n"
            "It also compares magnetic stripes, chip cards, and RFID designs in terms of security and reliability.\n"
            "The video explains how payment terminals energize the card and exchange encrypted information without a battery.\n"
            "Allowing customers to buy all kinds of expensive items on credit.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    knowledge_points = " ".join(result["brief"]["knowledge_points"]).lower()
    assert result["generation_mode"] == "fallback"
    assert (
        "security and reliability" in knowledge_points
        or "payment terminals energize the card" in knowledge_points
        or "radio waves" in knowledge_points
        or "electrons oscillate" in knowledge_points
        or "how it works" in knowledge_points
    )
    assert "our fellow writer" not in knowledge_points
    assert "phone beeps" not in knowledge_points
    assert "this process was slow" not in knowledge_points
    assert "allowing customers to buy" not in knowledge_points


def test_generate_video_brief_fallback_avoids_repeating_core_takeaways_in_knowledge_points(monkeypatch):
    video = {
        "title": "The Secret Spy Tech Inside Every Credit Card",
        "channel_name": "Veritasium",
        "published_at": "2026-03-27T01:47:09+08:00",
        "description": "A video about the technology inside credit cards.",
        "topic_tags": ["science", "thinking"],
        "transcript_text": (
            "That's because as the radio waves hit the antenna, their electric field tugs on the electrons inside, causing them to oscillate and create an alternating current inside the antenna, which in turn re-radiates a signal out.\n"
            "To see how it works, we're gonna simulate sending some radio waves at the bug and monitor any signal we get back.\n"
            "At most frequencies, that signal is very weak, but around 900 megahertz, each push from the radio waves lines up almost perfectly with how the electrons oscillate.\n"
            "That's because as the radio waves hit the antenna, their electric field tugs on the electrons inside, causing them to oscillate and create an alternating current inside the antenna, which in turn re-radiates a signal out.\n"
            "At most frequencies, that signal is very weak, but around 900 megahertz, each push from the radio waves lines up almost perfectly with how the electrons oscillate.\n"
        ),
    }

    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    takeaways = " ".join(result["brief"]["core_takeaways"]).lower()
    knowledge_points = " ".join(result["brief"]["knowledge_points"]).lower()
    assert result["generation_mode"] == "fallback"
    assert "alternating current" in takeaways
    assert "alternating current" not in knowledge_points
    assert "900 megahertz" not in knowledge_points


def test_generate_video_brief_invalid_json_records_reason(monkeypatch):
    video = {
        "title": "Test Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "Video description",
        "topic_tags": ["agent"],
        "transcript_text": "This transcript explains a concrete method. It has enough detail to review manually.",
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "not-json-response",
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3.5-plus",
    )

    assert result["generation_mode"] == "fallback"
    assert result["fallback_reason"] == "json_parse_failed"


def test_generate_video_brief_prompt_requests_chinese_and_conservative_grounding(monkeypatch):
    video = {
        "title": "Test Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "Video description",
        "topic_tags": ["agent"],
        "transcript_text": "This transcript explains a concrete method with direct evidence.",
    }
    captured = {}

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"brief_title":"测试标题","one_paragraph_summary":"中文总结","core_takeaways":["结论"],'
                        '"knowledge_points":["知识点"],"methods_or_frameworks":["方法"],"use_cases":["场景"],'
                        '"caveats":["注意"],"evidence_snippets":["This transcript explains a concrete method with direct evidence."],'
                        '"learning_value":88,"archive_value":90,"topic_tags":["agent"]}'
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        captured["json"] = kwargs["json"]
        return response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    system_prompt = captured["json"]["messages"][0]["content"]
    assert "简体中文" in system_prompt
    assert "不要补充 transcript、标题、描述里没有明确出现" in system_prompt
    assert "evidence_snippets 必须直接摘自 transcript 原句" in system_prompt
    assert result["generation_mode"] == "llm"


def test_generate_video_brief_prompt_requests_source_org_in_event_entities(monkeypatch):
    video = {
        "title": "Introducing Claude Code",
        "channel_name": "Anthropic",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A launch video for Claude Code.",
        "topic_tags": ["ai", "official", "model_release"],
        "transcript_text": "Today we are introducing Claude Code for developers.",
    }
    captured_calls = []

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"brief_title":"Claude Code 发布","one_paragraph_summary":"中文总结","core_takeaways":["结论"],'
                        '"knowledge_points":["知识点"],"methods_or_frameworks":["方法"],"use_cases":["场景"],'
                        '"caveats":["注意"],"evidence_snippets":["Today we are introducing Claude Code for developers."],'
                        '"learning_value":88,"archive_value":90,"topic_tags":["ai"],'
                        '"event_signal_summary":"Anthropic 发布 Claude Code。","event_entities":["Anthropic","Claude Code"],'
                        '"time_sensitivity":"timely"}'
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        captured_calls.append(kwargs["json"])
        return response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    primary_request = next(
        payload for payload in captured_calls if "Transcript:" in payload["messages"][1]["content"]
    )
    user_prompt = primary_request["messages"][1]["content"]
    assert "event_entities 应优先包含视频对应的发布主体或频道主体" in user_prompt


def test_generate_video_brief_localizes_english_title_and_summary(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math"],
        "transcript_text": "The complex logarithm turns multiplicative scaling into additive translation.",
    }
    calls = {"count": 0}

    first_response = MagicMock()
    first_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "Complex Logarithms and Image Warping",
                            "one_paragraph_summary": "This video explains how the complex logarithm turns multiplicative scaling into additive translation.",
                            "core_takeaways": ["复对数把乘法缩放转成加法平移。"],
                            "knowledge_points": ["复对数把乘法缩放转成加法平移。"],
                            "methods_or_frameworks": ["Mesh warp"],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation."
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": ["math"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    first_response.raise_for_status.return_value = None

    second_response = MagicMock()
    second_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "复对数与图像形变解析",
                            "one_paragraph_summary": "该视频解释了复对数如何把乘法缩放转换成加法平移。",
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    second_response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return first_response
        return second_response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert calls["count"] == 2
    assert result["generation_mode"] == "llm"
    assert result["brief"]["brief_title"] == "复对数与图像形变解析"
    assert result["brief"]["one_paragraph_summary"] == "复对数把乘法缩放转成加法平移。"


def test_generate_video_brief_skips_localization_when_output_is_already_chinese(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math"],
        "transcript_text": "The complex logarithm turns multiplicative scaling into additive translation.",
    }
    calls = {"count": 0}

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "复对数与图像形变解析",
                            "one_paragraph_summary": "该视频解释了复对数如何把乘法缩放转换成加法平移。",
                            "core_takeaways": ["复对数把乘法缩放转成加法平移。"],
                            "knowledge_points": ["复对数把乘法缩放转成加法平移。"],
                            "methods_or_frameworks": ["Mesh warp"],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation."
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": ["math"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        calls["count"] += 1
        return response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert calls["count"] == 1
    assert result["generation_mode"] == "llm"
    assert result["brief"]["brief_title"] == "复对数与图像形变解析"


def test_generate_video_brief_rewrites_overprecise_summary_from_takeaways(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math"],
        "transcript_text": (
            "The complex logarithm turns multiplicative scaling into additive translation. "
            "A mesh warp maps the original image onto a carefully constructed curved grid. "
            "The video explains how this resolves the infinite zoom into a finite loop."
        ),
    }
    calls = {"count": 0}

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "对数映射与埃舍尔的《画廊》",
                            "one_paragraph_summary": "本视频探讨了M.C. Escher 1956年版画《画廊》中自相似循环结构，并说明其缩放因子为256，以及如何通过对数映射与扭曲网格重建该图像。",
                            "core_takeaways": [
                                "该视频解释了对数映射如何把自相似缩放结构转成更容易分析的形式。",
                                "扭曲网格是把自相似图像重建为环形结构的关键工具。",
                            ],
                            "knowledge_points": ["复对数能把缩放关系转换成更容易处理的形式。"],
                            "methods_or_frameworks": ["Mesh warp"],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation."
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": ["math"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None

    def fake_post(*args, **kwargs):
        calls["count"] += 1
        return response

    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", fake_post)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert calls["count"] == 1
    assert result["generation_mode"] == "llm"
    assert result["brief"]["one_paragraph_summary"] == (
        "该视频解释了对数映射如何把自相似缩放结构转成更容易分析的形式；"
        "扭曲网格是把自相似图像重建为环形结构的关键工具。"
    )


def test_generate_video_brief_summary_prefers_mechanism_over_author_history(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math"],
        "transcript_text": (
            "The complex logarithm turns multiplicative scaling into additive translation. "
            "A mesh warp maps the original image onto a carefully constructed curved grid. "
            "The video explains how this resolves the infinite zoom into a finite loop."
        ),
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "对数映射与埃舍尔的《画廊》",
                            "one_paragraph_summary": "Escher的《画廊》通过视觉循环实现了无限嵌套的Drosta效应；数学家De Smit与Lenstra在2003年逆向工程出该图像的直立版。",
                            "core_takeaways": [
                                "Escher的《画廊》通过视觉循环实现了无限嵌套的Drosta效应，其核心是将缩放关系分布到环形路径上。",
                                "数学家De Smit与Lenstra在2003年逆向工程出该图像的直立版，并形式化解释了其结构。",
                                "对图像进行对数变换，可以把缩放关系转成更容易处理的平移结构。",
                                "扭曲网格是把自相似图像重建为环形结构的关键工具。",
                            ],
                            "knowledge_points": ["复对数能把缩放关系转换成更容易处理的形式。"],
                            "methods_or_frameworks": ["Mesh warp"],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation."
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": ["math"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert result["generation_mode"] == "llm"
    assert "De Smit" not in result["brief"]["one_paragraph_summary"]
    assert "2003" not in result["brief"]["one_paragraph_summary"]
    assert result["brief"]["one_paragraph_summary"] == (
        "对图像进行对数变换，可以把缩放关系转成更容易处理的平移结构；"
        "扭曲网格是把自相似图像重建为环形结构的关键工具。"
    )


def test_generate_video_brief_normalizes_topic_tags_to_stable_style(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math", "visualization"],
        "transcript_text": "The complex logarithm turns multiplicative scaling into additive translation.",
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "图像的对数变换与埃舍尔《画廊》",
                            "one_paragraph_summary": "该视频解释了对数映射如何帮助理解图像中的自相似结构。",
                            "core_takeaways": ["对数映射可以线性化缩放关系。"],
                            "knowledge_points": ["对数映射可以线性化缩放关系。"],
                            "methods_or_frameworks": ["Mesh warp"],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation."
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": [
                                "Drosta effect",
                                "M.C. Escher",
                                "complex analysis",
                                "Complex Analysis",
                                "image warping",
                                "复分析",
                            ],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert result["generation_mode"] == "llm"
    assert result["brief"]["topic_tags"] == [
        "drosta_effect",
        "m_c_escher",
        "complex_analysis",
        "image_warping",
        "复分析",
    ]


def test_generate_video_brief_filters_unsupported_precision_and_grounds_evidence(monkeypatch):
    video = {
        "title": "Escher Math Video",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about complex logarithms and image warping.",
        "topic_tags": ["math"],
        "transcript_text": (
            "The complex logarithm turns multiplicative scaling into additive translation. "
            "A mesh warp maps the original image onto a carefully constructed curved grid. "
            "The video explains how this resolves the infinite zoom into a finite loop."
        ),
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "图像对数变换的数学解析",
                            "one_paragraph_summary": "该视频解释了复对数如何把缩放转换成平移。",
                            "core_takeaways": [
                                "复对数把乘法缩放转成加法平移。",
                                "网格形变可将原始图像映射到曲线网格。",
                            ],
                            "knowledge_points": [
                                "复对数把乘法缩放转成加法平移。",
                                "de Smit and Lenstra 2003 论文给出了 256 的精确缩放因子。",
                            ],
                            "methods_or_frameworks": [
                                "Mesh warp",
                                "mathvisuals.org 提供了可交互演示。",
                            ],
                            "use_cases": ["用于数学可视化。"],
                            "caveats": ["需要小心处理分支切口。"],
                            "evidence_snippets": [
                                "The complex logarithm turns multiplicative scaling into additive translation.",
                                "Interactive demo at mathvisuals.org shows the result.",
                            ],
                            "learning_value": 90,
                            "archive_value": 92,
                            "topic_tags": ["math", "visualization"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    brief = result["brief"]
    assert result["generation_mode"] == "llm"
    assert brief["knowledge_points"] == ["复对数把乘法缩放转成加法平移。"]
    assert brief["methods_or_frameworks"] == ["Mesh warp"]
    assert brief["evidence_snippets"] == [
        "The complex logarithm turns multiplicative scaling into additive translation."
    ]


def test_generate_video_brief_filters_low_signal_evidence_snippets(monkeypatch):
    video = {
        "title": "Credit Card Tech",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about card technology.",
        "topic_tags": ["science", "security"],
        "transcript_text": (
            "That's the antenna. "
            "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back. "
            "So as people in the room speak, the sound vibrates the diaphragm, and that changes the capacitance between the two plates, which in turn alters the resonant frequency. "
            "It is similar."
        ),
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "信用卡中的被动谐振原理",
                            "one_paragraph_summary": "该视频解释了被动谐振结构如何回传信号。",
                            "core_takeaways": ["被动器件可通过外部无线电信号激活。"],
                            "knowledge_points": ["被动器件可通过外部无线电信号激活。"],
                            "methods_or_frameworks": ["Resonant RF coupling"],
                            "use_cases": ["用于理解接触式与非接触式卡片技术。"],
                            "caveats": ["需要注意外部激励频率。"],
                            "evidence_snippets": [
                                "That's the antenna.",
                                "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back.",
                                "It is similar.",
                            ],
                            "learning_value": 88,
                            "archive_value": 86,
                            "topic_tags": ["security"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert result["generation_mode"] == "llm"
    assert result["brief"]["evidence_snippets"] == [
        "At first, nothing much happens, but then around 900 megahertz, we get a strong signal back."
    ]


def test_generate_video_brief_filters_narrative_story_evidence(monkeypatch):
    video = {
        "title": "Credit Card Story",
        "channel_name": "Creator",
        "published_at": "2026-03-27T10:00:00+08:00",
        "description": "A video about magnetic stripe history and signal mechanisms.",
        "topic_tags": ["security"],
        "transcript_text": (
            "He managed that part easily enough, but no matter what he tried, he couldn't get the tape to stick to the cards. "
            "So as people in the room speak, the sound vibrates the diaphragm, and that changes the capacitance between the two plates, which in turn alters the resonant frequency."
        ),
    }

    response = MagicMock()
    response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "brief_title": "信用卡中的被动信号机制",
                            "one_paragraph_summary": "该视频解释了被动结构如何通过振膜变化调制信号。",
                            "core_takeaways": ["振膜振动会改变电容，从而改变谐振频率。"],
                            "knowledge_points": ["振膜振动会改变电容，从而改变谐振频率。"],
                            "methods_or_frameworks": ["Resonant RF coupling"],
                            "use_cases": ["用于理解被动信号传输。"],
                            "caveats": ["注意区分机制解释与历史故事。"],
                            "evidence_snippets": [
                                "He managed that part easily enough, but no matter what he tried, he couldn't get the tape to stick to the cards.",
                                "So as people in the room speak, the sound vibrates the diaphragm, and that changes the capacitance between the two plates, which in turn alters the resonant frequency.",
                            ],
                            "learning_value": 86,
                            "archive_value": 84,
                            "topic_tags": ["security"],
                        },
                        ensure_ascii=False,
                    )
                }
            }
        ]
    }
    response.raise_for_status.return_value = None
    monkeypatch.setattr("services.app.youtube_knowledge_intake.httpx.post", lambda *args, **kwargs: response)

    result = generate_video_brief(
        video,
        qwen_api_key="sk-test",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert result["generation_mode"] == "llm"
    assert result["brief"]["evidence_snippets"] == [
        "So as people in the room speak, the sound vibrates the diaphragm, and that changes the capacitance between the two plates, which in turn alters the resonant frequency."
    ]


def test_execute_discovers_transcribes_and_stages(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": [
                {
                    "video_id": "abc123",
                    "url": "https://www.youtube.com/watch?v=abc123",
                    "title": "Agent Workflow",
                    "channel_name": "Creator",
                    "channel_id": "UC_TEST",
                    "published_at": "2026-03-27T10:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["agent"],
                    "allow_shorts": False,
                }
            ],
            "channel_failures": [],
            "channel_count": 1,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {"language": "英文", "text": "First sentence. Second sentence. Third sentence. Fourth sentence."},
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.generate_video_brief",
        lambda *args, **kwargs: {
            "brief": {
                "brief_title": "Agent Workflow 阅读稿",
                "one_paragraph_summary": "摘要",
                "core_takeaways": ["结论"],
                "knowledge_points": ["知识点"],
                "methods_or_frameworks": ["方法"],
                "use_cases": ["场景"],
                "caveats": ["注意事项"],
                "evidence_snippets": ["证据"],
                "learning_value": 88,
                "archive_value": 92,
                "topic_tags": ["agent"],
            },
            "generation_mode": "llm",
            "fallback_reason": "",
        },
    )

    result = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))

    inbox_files = list((staging_dir / "inbox").glob("*.md"))
    assert result["discovered"] == 1
    assert result["source_failed"] == 0
    assert result["enriched"] == 1
    assert result["briefed"] == 1
    assert result["staged"] == 1
    assert len(inbox_files) == 1
    markdown = inbox_files[0].read_text(encoding="utf-8")
    assert "youtube_video_brief" in markdown
    assert 'brief_generation_mode: "llm"' in markdown

    conn = sqlite3.connect(state_db_path)
    row = conn.execute(
        "SELECT archive_status, transcript_status, brief_status, brief_generation_mode, brief_fallback_reason FROM youtube_videos WHERE video_id = ?",
        ("abc123",),
    ).fetchone()
    assert row == ("staged", "ready", "ready", "llm", "")
    run_row = conn.execute(
        """
        SELECT channel_count, discovered_count, source_failed_count, source_failures_json,
               enriched_count, briefed_count, staged_count, status
        FROM youtube_runs
        """
    ).fetchone()
    assert run_row[0] == 1
    assert run_row[1] == 1
    assert run_row[2] == 0
    assert json.loads(run_row[3]) == []
    assert run_row[4:] == (1, 1, 1, "completed")
    conn.close()


def test_execute_processes_videos_with_limited_concurrency(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": [
                {
                    "video_id": "vid1",
                    "url": "https://www.youtube.com/watch?v=vid1",
                    "title": "Video 1",
                    "channel_name": "Creator",
                    "channel_id": "UC_TEST",
                    "published_at": "2026-03-27T10:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["agent"],
                    "allow_shorts": False,
                },
                {
                    "video_id": "vid2",
                    "url": "https://www.youtube.com/watch?v=vid2",
                    "title": "Video 2",
                    "channel_name": "Creator",
                    "channel_id": "UC_TEST",
                    "published_at": "2026-03-27T11:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["agent"],
                    "allow_shorts": False,
                },
            ],
            "channel_failures": [],
            "channel_count": 1,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {"language": "英文", "text": f"Transcript for {video_id}. Enough detail for processing."},
    )

    active_calls = 0
    peak_calls = 0
    lock = threading.Lock()
    barrier = threading.Barrier(2, timeout=1.0)

    def fake_generate(video, **kwargs):
        nonlocal active_calls, peak_calls
        with lock:
            active_calls += 1
            peak_calls = max(peak_calls, active_calls)
        try:
            barrier.wait()
            time.sleep(0.02)
            return {
                "brief": {
                    "brief_title": f"{video['title']} 阅读稿",
                    "one_paragraph_summary": "摘要",
                    "core_takeaways": ["结论"],
                    "knowledge_points": ["知识点"],
                    "methods_or_frameworks": ["方法"],
                    "use_cases": ["场景"],
                    "caveats": ["注意事项"],
                    "evidence_snippets": ["证据"],
                    "learning_value": 88,
                    "archive_value": 92,
                    "topic_tags": ["agent"],
                },
                "generation_mode": "llm",
                "fallback_reason": "",
            }
        finally:
            with lock:
                active_calls -= 1

    monkeypatch.setattr("services.app.youtube_knowledge_intake.generate_video_brief", fake_generate)

    result = execute(
        str(config_path),
        str(staging_dir),
        state_db_path=str(state_db_path),
        max_concurrent_videos=2,
    )

    assert result["staged"] == 2
    assert peak_calls >= 2
    assert len(list((staging_dir / "inbox").glob("*.md"))) == 2


def test_execute_skips_already_staged_video_from_state_db(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": [
                {
                    "video_id": "abc123",
                    "url": "https://www.youtube.com/watch?v=abc123",
                    "title": "Agent Workflow",
                    "channel_name": "Creator",
                    "channel_id": "UC_TEST",
                    "published_at": "2026-03-27T10:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["agent"],
                    "allow_shorts": False,
                }
            ],
            "channel_failures": [],
            "channel_count": 1,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {"language": "英文", "text": "First sentence. Second sentence. Third sentence. Fourth sentence."},
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.generate_video_brief",
        lambda *args, **kwargs: {
            "brief": {
                "brief_title": "Agent Workflow 阅读稿",
                "one_paragraph_summary": "摘要",
                "core_takeaways": ["结论"],
                "knowledge_points": ["知识点"],
                "methods_or_frameworks": ["方法"],
                "use_cases": ["场景"],
                "caveats": ["注意事项"],
                "evidence_snippets": ["证据"],
                "learning_value": 88,
                "archive_value": 92,
                "topic_tags": ["agent"],
            },
            "generation_mode": "llm",
            "fallback_reason": "",
        },
    )

    first = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))
    second = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))

    assert first["staged"] == 1
    assert second["staged"] == 0
    assert second["skipped"] == 1


def test_execute_continues_when_one_channel_feed_fails(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": [
                {
                    "video_id": "ok123",
                    "url": "https://www.youtube.com/watch?v=ok123",
                    "title": "Healthy Video",
                    "channel_name": "Healthy Channel",
                    "channel_id": "UC_OK",
                    "published_at": "2026-03-27T10:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["agent"],
                    "allow_shorts": False,
                }
            ],
            "channel_failures": [
                {
                    "channel_name": "Broken Channel",
                    "channel_id": "UC_BAD",
                    "feed_url": "https://example.com/bad",
                    "error_type": "HTTPStatusError",
                    "error_message": "404 Not Found",
                }
            ],
            "channel_count": 2,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {"language": "英文", "text": "First sentence. Second sentence. Third sentence. Fourth sentence."},
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.generate_video_brief",
        lambda *args, **kwargs: {
            "brief": {
                "brief_title": "Healthy Video 阅读稿",
                "one_paragraph_summary": "摘要",
                "core_takeaways": ["结论"],
                "knowledge_points": ["知识点"],
                "methods_or_frameworks": ["方法"],
                "use_cases": ["场景"],
                "caveats": ["注意事项"],
                "evidence_snippets": ["证据"],
                "learning_value": 88,
                "archive_value": 92,
                "topic_tags": ["agent"],
            },
            "generation_mode": "llm",
            "fallback_reason": "",
        },
    )

    result = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))

    assert result["channel_count"] == 2
    assert result["source_failed"] == 1
    assert result["discovered"] == 1
    assert result["staged"] == 1
    assert result["channel_failures"][0]["channel_name"] == "Broken Channel"
    conn = sqlite3.connect(state_db_path)
    run_row = conn.execute(
        """
        SELECT channel_count, source_failed_count, source_failures_json
        FROM youtube_runs
        """
    ).fetchone()
    assert run_row[0] == 2
    assert run_row[1] == 1
    assert json.loads(run_row[2]) == [
        {
            "channel_name": "Broken Channel",
            "channel_id": "UC_BAD",
            "feed_url": "https://example.com/bad",
            "error_type": "HTTPStatusError",
            "error_message": "404 Not Found",
        }
    ]
    conn.close()


def test_execute_records_fallback_audit_in_markdown_and_state_db(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": [
                {
                    "video_id": "fallback123",
                    "url": "https://www.youtube.com/watch?v=fallback123",
                    "title": "Fallback Example",
                    "channel_name": "Creator",
                    "channel_id": "UC_TEST",
                    "published_at": "2026-03-27T10:00:00+08:00",
                    "description": "Video description",
                    "topic_tags": ["science"],
                    "allow_shorts": False,
                }
            ],
            "channel_failures": [],
            "channel_count": 1,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {"language": "英文", "text": "A detailed explanation of how the system works. It includes enough detail for review."},
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.generate_video_brief",
        lambda *args, **kwargs: {
            "brief": {
                "brief_title": "Fallback Example",
                "one_paragraph_summary": "这是回退后生成的可审阅摘要。",
                "core_takeaways": ["结论 1"],
                "knowledge_points": ["知识点 1"],
                "methods_or_frameworks": ["方法 1"],
                "use_cases": ["场景 1"],
                "caveats": ["该文稿使用 fallback brief 生成。"],
                "evidence_snippets": ["证据 1"],
                "learning_value": 70,
                "archive_value": 75,
                "topic_tags": ["science"],
            },
            "generation_mode": "fallback",
            "fallback_reason": "json_parse_failed",
        },
    )

    result = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))

    assert result["staged"] == 1
    staged_markdown = next((staging_dir / "inbox").glob("*.md")).read_text(encoding="utf-8")
    assert 'brief_generation_mode: "fallback"' in staged_markdown
    assert 'brief_fallback_reason: "json_parse_failed"' in staged_markdown
    assert "## 生成状态" in staged_markdown

    conn = sqlite3.connect(state_db_path)
    row = conn.execute(
        "SELECT brief_status, brief_generation_mode, brief_fallback_reason FROM youtube_videos WHERE video_id = ?",
        ("fallback123",),
    ).fetchone()
    assert row == ("fallback", "fallback", "json_parse_failed")
    conn.close()


def test_execute_marks_brief_in_progress_and_continues_after_timeout_fallback(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    config_path = tmp_path / "youtube_channels.yaml"
    state_db_path = tmp_path / "youtube_intake.db"
    config_path.write_text("channels: []\n", encoding="utf-8")

    discovered_videos = [
        {
            "video_id": "timeout123",
            "url": "https://www.youtube.com/watch?v=timeout123",
            "title": "Timeout Example",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "2026-03-27T10:00:00+08:00",
            "description": "Video description",
            "topic_tags": ["systems"],
            "allow_shorts": False,
        },
        {
            "video_id": "ok456",
            "url": "https://www.youtube.com/watch?v=ok456",
            "title": "Normal Example",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "2026-03-27T11:00:00+08:00",
            "description": "Video description",
            "topic_tags": ["systems"],
            "allow_shorts": False,
        },
    ]
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.discover_recent_videos_with_audit",
        lambda *args, **kwargs: {
            "videos": discovered_videos,
            "channel_failures": [],
            "channel_count": 1,
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {
            "language": "英文",
            "text": "This transcript explains how the system works. It includes enough detail to review manually.",
        },
    )

    seen_generation_states: list[tuple[str, str, str, str]] = []

    def fake_generate(video, **kwargs):
        conn = sqlite3.connect(state_db_path)
        row = conn.execute(
            "SELECT transcript_status, brief_status, brief_generation_mode, last_error FROM youtube_videos WHERE video_id = ?",
            (video["video_id"],),
        ).fetchone()
        conn.close()
        seen_generation_states.append((video["video_id"], *row))
        if video["video_id"] == "timeout123":
            return {
                "brief": {
                    "brief_title": "Timeout Example",
                    "one_paragraph_summary": "这是超时后回退生成的摘要。",
                    "core_takeaways": ["结论 1"],
                    "knowledge_points": ["知识点 1"],
                    "methods_or_frameworks": ["方法 1"],
                    "use_cases": ["场景 1"],
                    "caveats": ["该文稿使用 fallback brief 生成。"],
                    "evidence_snippets": ["证据 1"],
                    "learning_value": 70,
                    "archive_value": 75,
                    "topic_tags": ["systems"],
                },
                "generation_mode": "fallback",
                "fallback_reason": "llm_request_timeout",
            }
        return {
            "brief": {
                "brief_title": "Normal Example",
                "one_paragraph_summary": "这是正常生成的摘要。",
                "core_takeaways": ["结论 A"],
                "knowledge_points": ["知识点 A"],
                "methods_or_frameworks": ["方法 A"],
                "use_cases": ["场景 A"],
                "caveats": ["注意事项 A"],
                "evidence_snippets": ["证据 A"],
                "learning_value": 88,
                "archive_value": 90,
                "topic_tags": ["systems"],
            },
            "generation_mode": "llm",
            "fallback_reason": "",
        }

    monkeypatch.setattr("services.app.youtube_knowledge_intake.generate_video_brief", fake_generate)

    result = execute(str(config_path), str(staging_dir), state_db_path=str(state_db_path))

    assert result["staged"] == 2
    assert sorted(seen_generation_states) == sorted([
        ("timeout123", "ready", "generating", "llm_pending", "llm_request_in_progress"),
        ("ok456", "ready", "generating", "llm_pending", "llm_request_in_progress"),
    ])

    conn = sqlite3.connect(state_db_path)
    rows = conn.execute(
        "SELECT video_id, brief_status, brief_generation_mode, brief_fallback_reason, qwen_model, qwen_timeout_seconds, archive_status, brief_started_at, last_error FROM youtube_videos ORDER BY video_id"
    ).fetchall()
    conn.close()

    assert rows == [
        ("ok456", "ready", "llm", "", "qwen3-max-2026-01-23", 180.0, "staged", rows[0][7], ""),
        ("timeout123", "fallback", "fallback", "llm_request_timeout", "qwen3-max-2026-01-23", 180.0, "staged", rows[1][7], "llm_request_timeout"),
    ]
    assert rows[0][7]
    assert rows[1][7]


def test_retry_recommended_fallbacks_restages_successful_retry(tmp_path, monkeypatch):
    staging_dir = tmp_path / "staging"
    state_db_path = tmp_path / "youtube_intake.db"

    conn = sqlite3.connect(state_db_path)
    conn.close()

    from services.youtube.state import init_state_db, upsert_discovered_video, mark_video_enriched, mark_video_brief_result, mark_video_staged

    state_conn = init_state_db(str(state_db_path))
    upsert_discovered_video(
        state_conn,
        {
            "video_id": "retry123",
            "url": "https://www.youtube.com/watch?v=retry123",
            "title": "Retry Example",
            "channel_name": "Creator",
            "channel_id": "UC_TEST",
            "published_at": "2026-03-27T10:00:00+08:00",
            "description": "Video description",
            "topic_tags": ["systems"],
            "duration_seconds": 600,
            "is_short": False,
        },
    )
    mark_video_enriched(state_conn, "retry123")
    mark_video_brief_result(
        state_conn,
        "retry123",
        generation_mode="fallback",
        fallback_reason="llm_read_timeout",
    )
    mark_video_staged(state_conn, "retry123", "/tmp/old.md")
    state_conn.close()

    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.fetch_transcript",
        lambda video_id: {
            "language": "英文",
            "text": "This transcript explains how the system works. It includes enough detail to review manually.",
        },
    )
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.generate_video_brief",
        lambda *args, **kwargs: {
            "brief": {
                "brief_title": "Retry Example",
                "one_paragraph_summary": "这是重试后成功生成的摘要。",
                "core_takeaways": ["结论 A"],
                "knowledge_points": ["知识点 A"],
                "methods_or_frameworks": ["方法 A"],
                "use_cases": ["场景 A"],
                "caveats": ["注意事项 A"],
                "evidence_snippets": ["证据 A"],
                "learning_value": 88,
                "archive_value": 90,
                "topic_tags": ["systems"],
            },
            "generation_mode": "llm",
            "fallback_reason": "",
        },
    )

    result = retry_recommended_fallbacks(
        str(staging_dir),
        retry_limit=5,
        state_db_path=str(state_db_path),
    )

    assert result["retry_candidates"] == 1
    assert result["retried"] == 1
    assert result["restaged"] == 1
    staged_markdown = next((staging_dir / "inbox").glob("*.md")).read_text(encoding="utf-8")
    assert "这是重试后成功生成的摘要。" in staged_markdown

    conn = sqlite3.connect(state_db_path)
    row = conn.execute(
        "SELECT brief_status, brief_generation_mode, brief_fallback_reason, retry_recommended, retry_reason, retry_count FROM youtube_videos WHERE video_id = ?",
        ("retry123",),
    ).fetchone()
    conn.close()
    assert row == ("ready", "llm", "", 0, "", 1)


def test_qwen_resolution_prefers_youtube_specific_env(monkeypatch):
    monkeypatch.setenv("QWEN_BASE_URL", "https://generic.example/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen-generic")
    monkeypatch.setenv("QWEN_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("YOUTUBE_QWEN_BASE_URL", "https://youtube.example/v1")
    monkeypatch.setenv("YOUTUBE_QWEN_MODEL", "qwen-youtube")
    monkeypatch.setenv("YOUTUBE_QWEN_TIMEOUT_SECONDS", "120")

    assert _resolve_qwen_base_url() == "https://youtube.example/v1"
    assert _resolve_qwen_model() == "qwen-youtube"
    assert _resolve_qwen_timeout_seconds() == 120.0


def test_qwen_resolution_prefers_explicit_over_youtube_env(monkeypatch):
    monkeypatch.setenv("QWEN_BASE_URL", "https://generic.example/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen-generic")
    monkeypatch.setenv("QWEN_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("YOUTUBE_QWEN_BASE_URL", "https://youtube.example/v1")
    monkeypatch.setenv("YOUTUBE_QWEN_MODEL", "qwen-youtube")
    monkeypatch.setenv("YOUTUBE_QWEN_TIMEOUT_SECONDS", "120")

    assert _resolve_qwen_base_url("https://cli.example/v1") == "https://cli.example/v1"
    assert _resolve_qwen_model("qwen-cli") == "qwen-cli"
    assert _resolve_qwen_timeout_seconds(240) == 240.0


def test_qwen_resolution_falls_back_to_generic_env_and_defaults(monkeypatch):
    monkeypatch.delenv("YOUTUBE_QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("YOUTUBE_QWEN_MODEL", raising=False)
    monkeypatch.delenv("YOUTUBE_QWEN_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("QWEN_BASE_URL", "https://generic.example/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen-generic")
    monkeypatch.setenv("QWEN_TIMEOUT_SECONDS", "not-a-number")

    assert _resolve_qwen_base_url() == "https://generic.example/v1"
    assert _resolve_qwen_model() == "qwen3-max-2026-01-23"
    assert _resolve_qwen_timeout_seconds() == 180.0

    monkeypatch.delenv("QWEN_BASE_URL", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    monkeypatch.delenv("QWEN_TIMEOUT_SECONDS", raising=False)

    assert _resolve_qwen_base_url() == "https://coding.dashscope.aliyuncs.com/v1"
    assert _resolve_qwen_model() == "qwen3-max-2026-01-23"
    assert _resolve_qwen_timeout_seconds() == 180.0


def test_max_concurrent_resolution_prefers_env_and_defaults(monkeypatch):
    monkeypatch.delenv("YOUTUBE_MAX_CONCURRENT_VIDEOS", raising=False)
    assert _resolve_max_concurrent_videos() == 2

    monkeypatch.setenv("YOUTUBE_MAX_CONCURRENT_VIDEOS", "3")
    assert _resolve_max_concurrent_videos() == 3
    assert _resolve_max_concurrent_videos(5) == 5


def test_main_passes_explicit_qwen_overrides_to_execute(monkeypatch, tmp_path, capsys):
    captured: dict[str, object] = {}

    def fake_execute(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"discovered": 0, "staged": 0, "skipped": 0, "failed": 0}

    monkeypatch.setattr("services.app.youtube_knowledge_intake.execute", fake_execute)
    monkeypatch.setattr(
        "sys.argv",
        [
            "youtube_knowledge_intake",
            "--channels-config",
            str(tmp_path / "channels.yaml"),
            "--staging-dir",
            str(tmp_path / "staging"),
            "--qwen-base-url",
            "https://cli.example/v1",
            "--qwen-model",
            "qwen-cli",
            "--qwen-timeout-seconds",
            "120",
            "--max-concurrent-videos",
            "3",
        ],
    )

    main()

    assert captured["kwargs"]["qwen_base_url"] == "https://cli.example/v1"
    assert captured["kwargs"]["qwen_model"] == "qwen-cli"
    assert captured["kwargs"]["qwen_timeout_seconds"] == 120.0
    assert captured["kwargs"]["max_concurrent_videos"] == 3
    assert "[YouTube Intake] 完成" in capsys.readouterr().out


def test_main_passes_explicit_qwen_overrides_to_retry_mode(monkeypatch, tmp_path, capsys):
    captured: dict[str, object] = {}

    def fake_retry(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return {"retry_candidates": 0, "retried": 0, "restaged": 0, "failed": 0}

    monkeypatch.setattr("services.app.youtube_knowledge_intake.retry_recommended_fallbacks", fake_retry)
    monkeypatch.setattr(
        "sys.argv",
        [
            "youtube_knowledge_intake",
            "--staging-dir",
            str(tmp_path / "staging"),
            "--retry-recommended-only",
            "--qwen-base-url",
            "https://cli.example/v1",
            "--qwen-model",
            "qwen-cli",
            "--qwen-timeout-seconds",
            "120",
            "--max-concurrent-videos",
            "3",
        ],
    )

    main()

    assert captured["kwargs"]["qwen_base_url"] == "https://cli.example/v1"
    assert captured["kwargs"]["qwen_model"] == "qwen-cli"
    assert captured["kwargs"]["qwen_timeout_seconds"] == 120.0
    assert captured["kwargs"]["max_concurrent_videos"] == 3
    assert "[YouTube Retry] 完成" in capsys.readouterr().out


def test_main_outputs_retry_report_without_staging_dir(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.get_retry_report",
        lambda **kwargs: {
            "retry_candidates": 2,
            "reason_counts": {"llm_read_timeout": 2},
            "model_counts": {"qwen3-coder-next": 2},
            "candidates": [
                {
                    "channel_name": "Creator",
                    "video_id": "abc123",
                    "brief_fallback_reason": "llm_read_timeout",
                    "retry_count": 1,
                    "qwen_model": "qwen3-coder-next",
                }
            ],
        },
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "youtube_knowledge_intake",
            "--state-db-path",
            str(tmp_path / "youtube.db"),
            "--retry-report",
        ],
    )

    main()

    output = capsys.readouterr().out
    assert "[YouTube Retry Report]" in output
    assert "llm_read_timeout" in output
    assert "qwen3-coder-next" in output


def test_main_outputs_trial_stats_without_staging_dir(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "services.app.youtube_knowledge_intake.get_trial_stats",
        lambda **kwargs: {
            "total_videos": 3,
            "transcript_counts": {"ready": 3, "failed": 0, "unknown": 0},
            "generation_mode_counts": {"llm": 2, "fallback": 1},
            "fallback_reason_counts": {"llm_read_timeout": 1},
            "model_counts": {"qwen3-coder-next": 2, "qwen3.5-plus": 1},
            "retry_recommended_count": 1,
            "channels": [
                {"channel_name": "Creator", "total": 3, "llm": 2, "fallback": 1, "transcript_failed": 0}
            ],
        },
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "youtube_knowledge_intake",
            "--state-db-path",
            str(tmp_path / "youtube.db"),
            "--stats-report",
        ],
    )

    main()

    output = capsys.readouterr().out
    assert "[YouTube Trial Stats]" in output
    assert "fallback: 1" in output
    assert "qwen3-coder-next" in output
