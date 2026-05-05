"""Inference routing helpers based on task complexity."""

from __future__ import annotations


ROUTING_TABLE = {
    "light": {"model": "qwen-turbo", "max_tokens": 2000, "description": "简单查询、格式转换、模板填充"},
    "medium": {"model": "qwen-plus", "max_tokens": 4000, "description": "摘要、评分、分类"},
    "heavy": {"model": "qwen-max", "max_tokens": 8000, "description": "复杂推理、多步规划、代码生成"},
}

HEAVY_KEYWORDS = (
    "complex",
    "reasoning",
    "debug",
    "architecture",
    "migration",
    "rollback",
    "code",
    "复杂",
    "推理",
    "调试",
    "架构",
    "迁移",
    "回滚",
    "代码",
    "规划",
)

MEDIUM_KEYWORDS = (
    "summary",
    "summarize",
    "classify",
    "classification",
    "score",
    "analysis",
    "摘要",
    "总结",
    "分类",
    "评分",
    "分析",
)


def estimate_complexity(task_description: str, tool_count: int = 0, context_length: int = 0) -> str:
    """Estimate task complexity as light, medium, or heavy."""
    description = _normalize_text(task_description)
    tools = max(int(tool_count or 0), 0)
    context = max(int(context_length or 0), 0)

    score = 0
    score += min(_keyword_hits(description, HEAVY_KEYWORDS), 3)
    if _keyword_hits(description, MEDIUM_KEYWORDS) and score < 3:
        score += 1
    if len(description) >= 120:
        score += 1
    if tools >= 4:
        score += 2
    elif tools >= 2:
        score += 1
    if context >= 6000:
        score += 3
    elif context >= 1500:
        score += 1

    if score >= 3:
        return "heavy"
    if score >= 1:
        return "medium"
    return "light"


def select_model(complexity: str, routing_table: dict | None = None) -> dict:
    """Select one model configuration for a complexity tier."""
    table = routing_table or ROUTING_TABLE
    normalized_complexity = str(complexity or "").strip().lower()
    if normalized_complexity not in table:
        raise ValueError(f"Unsupported complexity: {complexity}")
    selected = dict(table[normalized_complexity])
    return {
        "model": str(selected.get("model", "") or ""),
        "max_tokens": int(selected.get("max_tokens", 0) or 0),
        "description": str(selected.get("description", "") or ""),
    }


def route_inference(
    task_description: str,
    tool_count: int = 0,
    context_length: int = 0,
    routing_table: dict | None = None,
) -> dict:
    """Estimate complexity and return the selected model configuration."""
    complexity = estimate_complexity(
        task_description,
        tool_count=tool_count,
        context_length=context_length,
    )
    selection = select_model(complexity, routing_table=routing_table)
    return {
        "complexity": complexity,
        "model": selection["model"],
        "max_tokens": selection["max_tokens"],
    }


def _normalize_text(value: str) -> str:
    return str(value or "").strip().lower()


def _keyword_hits(text: str, keywords: tuple[str, ...]) -> int:
    if not text:
        return 0
    return sum(1 for keyword in keywords if keyword in text)
