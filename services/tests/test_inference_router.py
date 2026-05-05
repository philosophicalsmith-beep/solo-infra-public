"""Tests for inference routing based on task complexity."""

from __future__ import annotations

from services.app.inference_router import estimate_complexity, route_inference, select_model


def test_simple_query_routes_to_light():
    routed = route_inference(
        "把下面这段文本转成 JSON。",
        tool_count=0,
        context_length=200,
    )

    assert routed == {
        "complexity": "light",
        "model": "qwen-turbo",
        "max_tokens": 2000,
    }


def test_complex_reasoning_routes_to_heavy():
    routed = route_inference(
        "请做复杂推理，完成多步规划，并生成对应的迁移代码和回滚方案。",
        tool_count=1,
        context_length=1200,
    )

    assert routed["complexity"] == "heavy"
    assert routed["model"] == "qwen-max"
    assert routed["max_tokens"] == 8000


def test_medium_task_routes_correctly():
    complexity = estimate_complexity(
        "总结 12 篇文章并按主题分类，输出一个简洁摘要。",
        tool_count=1,
        context_length=1800,
    )

    selected = select_model(complexity)

    assert complexity == "medium"
    assert selected == {
        "model": "qwen-plus",
        "max_tokens": 4000,
        "description": "摘要、评分、分类",
    }


def test_custom_routing_table():
    routed = route_inference(
        "把这段模板变量填完整。",
        routing_table={
            "light": {"model": "mini", "max_tokens": 512, "description": "quick"},
            "medium": {"model": "mid", "max_tokens": 2048, "description": "normal"},
            "heavy": {"model": "max", "max_tokens": 4096, "description": "deep"},
        },
    )

    assert routed == {
        "complexity": "light",
        "model": "mini",
        "max_tokens": 512,
    }


def test_high_tool_count_bumps_complexity():
    complexity = estimate_complexity(
        "查询今天的任务状态。",
        tool_count=4,
        context_length=200,
    )

    assert complexity == "medium"


def test_long_context_bumps_complexity():
    complexity = estimate_complexity(
        "整理这段信息。",
        tool_count=0,
        context_length=6500,
    )

    assert complexity == "heavy"
