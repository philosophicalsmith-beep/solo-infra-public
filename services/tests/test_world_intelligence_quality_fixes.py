"""Tests for data quality fixes."""

import json
import pytest

from services.app.world_intelligence_inference import (
    _extract_json_object,
    _parse_json_safe,
)


# ── _extract_json_object ──────────────────────────────────────────────────

class TestExtractJsonObject:
    def test_simple(self):
        assert _extract_json_object('{"a": 1}') == '{"a": 1}'

    def test_nested_braces(self):
        raw = '{"outer": {"inner": [1,2]}}'
        assert json.loads(_extract_json_object(raw)) == {"outer": {"inner": [1, 2]}}

    def test_markdown_fence(self):
        raw = '```json\n{"key": "val"}\n```'
        assert json.loads(_extract_json_object(raw)) == {"key": "val"}

    def test_leading_text(self):
        raw = 'Here is the result: {"title": "test"} done.'
        assert json.loads(_extract_json_object(raw)) == {"title": "test"}

    def test_string_with_braces(self):
        raw = '{"note": "use {curly} braces"}'
        result = json.loads(_extract_json_object(raw))
        assert result["note"] == "use {curly} braces"

    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="llm_json_not_found"):
            _extract_json_object("no json here")

    def test_unclosed_brace_auto_closes(self):
        """Truncated JSON from LLM is auto-closed instead of raising."""
        result = json.loads(_extract_json_object('{"key": "val"'))
        assert result["key"] == "val"

    def test_escaped_quote_in_string(self):
        raw = r'{"msg": "he said \"hello\""}'
        result = json.loads(_extract_json_object(raw))
        assert "hello" in result["msg"]

    def test_multiple_objects_returns_first(self):
        raw = '{"a": 1} {"b": 2}'
        assert json.loads(_extract_json_object(raw)) == {"a": 1}


# ── _parse_json_safe ─────────────────────────────────────────────────────

class TestParseJsonSafe:
    def test_clean_json(self):
        assert _parse_json_safe('{"k": "v"}') == {"k": "v"}

    def test_control_characters(self):
        raw = '{"title": "line1\nline2"}'
        result = _parse_json_safe(raw)
        assert "line1" in result["title"]

    def test_trailing_comma(self):
        raw = '{"a": 1, "b": 2,}'
        result = _parse_json_safe(raw)
        assert result == {"a": 1, "b": 2}

    def test_trailing_comma_in_array(self):
        raw = '{"items": [1, 2, 3,]}'
        result = _parse_json_safe(raw)
        assert result["items"] == [1, 2, 3]

    def test_invalid_json_raises_to_trigger_upstream_retry(self):
        """P3 回归: 耗尽所有 repair 尝试后必须 raise，不能返回 {}。

        理由: 上层 _safe_call_classifier 已用 _RETRIABLE_PARSE_ERRORS (含 ValueError/
        JSONDecodeError) 实现 2 次重试。如果这里软降级为 {}，runner 每次只调用 1 次，
        重试机制失效，一次 LLM 吐烂 JSON 本可以重试 2 次的机会全部丢失。
        同时静默降级会把真实的 LLM 结构化输出不稳问题藏起来，让 journalctl 看不到趋势。
        """
        with pytest.raises((ValueError, json.JSONDecodeError)):
            _parse_json_safe("not json at all")

    def test_control_char_sanitization(self):
        """Control characters (0x00-0x1F) stripped before parsing."""
        raw = '{"title": "test\x02value"}'
        result = _parse_json_safe(raw)
        assert result["title"] == "testvalue"

    def test_auto_close_incomplete_braces(self):
        """Incomplete JSON auto-closed by counting open braces."""
        raw = '{"a": 1, "b": {"c": 2}'
        result = _parse_json_safe(raw)
        assert result["a"] == 1

    def test_repairs_unescaped_inner_quotes_in_string_values(self):
        raw = (
            '{"title_cn": "皮马县警长部门因"Nancy 已被找到"误传引发民愤", '
            '"summary_cn": "警方更新"Nancy 已被找到"后引发公众混乱"}'
        )
        result = _parse_json_safe(raw)
        assert "Nancy 已被找到" in result["title_cn"]
        assert "公众混乱" in result["summary_cn"]

    def test_auto_close_incomplete_batch_results_array(self):
        raw = '{"results": [{"item_id": "story-1", "main_category": "社会"}'
        result = _parse_json_safe(raw)
        assert result["results"][0]["item_id"] == "story-1"
