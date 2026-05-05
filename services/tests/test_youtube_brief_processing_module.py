"""Compatibility checks for the extracted YouTube brief processing helpers."""

from services.app import youtube_brief_processing, youtube_briefing


def test_youtube_brief_processing_module_exports_core_helpers():
    assert callable(youtube_brief_processing.parse_json_response)
    assert callable(youtube_brief_processing.normalize_brief)
    assert callable(youtube_brief_processing.localize_user_facing_fields)
    assert callable(youtube_brief_processing.fallback_result)
    assert callable(youtube_brief_processing.normalize_list)
    assert callable(youtube_brief_processing.coerce_score)


def test_youtube_brief_processing_module_preserves_brief_sanitization_behavior():
    payload = {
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
    }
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

    normalized = youtube_brief_processing.normalize_brief(payload, video)

    assert normalized["knowledge_points"] == ["复对数把乘法缩放转成加法平移。"]
    assert normalized["methods_or_frameworks"] == ["Mesh warp"]
    assert normalized["evidence_snippets"] == [
        "The complex logarithm turns multiplicative scaling into additive translation."
    ]


def test_youtube_briefing_delegates_missing_key_fallback_to_processing_module(monkeypatch):
    captured = {}

    def fake_fallback_result(video, reason):
        captured["video"] = video
        captured["reason"] = reason
        return {"generation_mode": "fallback", "fallback_reason": reason, "brief": {}}

    monkeypatch.setattr(youtube_brief_processing, "fallback_result", fake_fallback_result)

    result = youtube_briefing.generate_video_brief(
        {
            "title": "Test Video",
            "transcript_text": "This transcript explains a concrete method with direct evidence.",
        },
        qwen_api_key="",
        qwen_base_url="https://example.com/v1",
        qwen_model="qwen3-coder-next",
    )

    assert result["generation_mode"] == "fallback"
    assert captured["reason"] == "missing_qwen_api_key"
    assert captured["video"]["title"] == "Test Video"
