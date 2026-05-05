"""Tests for CLI shadow serial runtime helper extraction."""

import solo_agent.interfaces.cli_shadow_runtime_helpers as cli_shadow_runtime_helpers


def test_extract_preview_handoff_and_scored_articles_from_publish_call():
    tool_calls = [
        {
            "tool": "publish_briefing",
            "args": {
                "scored_articles_json": (
                    '{"articles":['
                    '{"event_id":"event-1","title":"苹果英国年龄验证","summary":"iOS 新规落地","ai_category":"科技","folded_count":1},'
                    '{"event_id":"event-2","event_title":"Anthropic 新模型","summary":"Claude 新版本曝光","ai_category":"AI","folded_count":0}'
                    ']}'
                ),
            },
            "result": '{"status":"dry_run","article_count":7}',
        }
    ]

    assert cli_shadow_runtime_helpers.extract_preview_item_count(tool_calls) == 7
    assert cli_shadow_runtime_helpers.extract_scored_articles(tool_calls) == [
        {
            "event_id": "event-1",
            "title": "苹果英国年龄验证",
            "summary": "iOS 新规落地",
            "ai_category": "科技",
            "folded_count": 1,
        },
        {
            "event_id": "event-2",
            "event_title": "Anthropic 新模型",
            "summary": "Claude 新版本曝光",
            "ai_category": "AI",
            "folded_count": 0,
        },
    ]
    assert cli_shadow_runtime_helpers.extract_handoff_summary(tool_calls) == {
        "item_count": 2,
        "items": [
            {
                "event_id": "event-1",
                "title": "苹果英国年龄验证",
                "ai_category": "科技",
                "summary": "iOS 新规落地",
                "folded_count": 1,
            },
            {
                "event_id": "event-2",
                "title": "Anthropic 新模型",
                "ai_category": "AI",
                "summary": "Claude 新版本曝光",
                "folded_count": 0,
            },
        ],
    }


def test_shadow_runtime_helpers_fallback_on_invalid_payload_and_compose_prompt():
    tool_calls = [
        {
            "tool": "publish_briefing",
            "args": {"scored_articles_json": "{not-json}"},
            "result": "{not-json}",
        }
    ]

    assert cli_shadow_runtime_helpers.extract_preview_item_count(tool_calls) == 0
    assert cli_shadow_runtime_helpers.extract_scored_articles(tool_calls) == []
    assert cli_shadow_runtime_helpers.extract_handoff_summary(tool_calls) == {
        "item_count": 0,
        "items": [],
    }
    assert cli_shadow_runtime_helpers.compose_shadow_serial_prompt(
        "请执行 skill：daily-briefing",
        [{"items": [{"title": "苹果英国年龄验证", "ai_category": "科技", "folded_count": 1, "summary": "iOS 新规落地"}]}],
    ) == (
        "请执行 skill：daily-briefing\n\n"
        "前序批次交接摘要：\n"
        "以下事件已在更早批次预演过。默认不要重复输出同一事件；只有在当前批次出现明确新增进展时，才补充为增量。\n"
        "批次摘要 1:\n"
        "- 苹果英国年龄验证 [科技] (folded=1): iOS 新规落地"
    )


def test_shadow_runtime_helpers_use_legacy_default_prompt_when_missing_user_prompt():
    assert cli_shadow_runtime_helpers.compose_shadow_serial_prompt(
        None,
        [{"items": [{"title": "Anthropic 新模型", "ai_category": "AI", "folded_count": 0, "summary": "Claude 新版本曝光"}]}],
    ) == (
        "请执行 legacy skill：daily-briefing\n\n"
        "前序批次交接摘要：\n"
        "以下事件已在更早批次预演过。默认不要重复输出同一事件；只有在当前批次出现明确新增进展时，才补充为增量。\n"
        "批次摘要 1:\n"
        "- Anthropic 新模型 [AI]: Claude 新版本曝光"
    )
