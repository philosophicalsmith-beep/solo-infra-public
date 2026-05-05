"""Lightweight embedding helper for shadow-only same_event experiments.

This module is intentionally not a relation classifier:
- it helps score "is this likely the same event?"
- it does not answer duplicate/incremental
- it must remain optional and non-blocking for the main path
"""

from __future__ import annotations

from math import sqrt

from openai import OpenAI


DEFAULT_EMBEDDING_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_EMBEDDING_MODEL = "Pro/BAAI/bge-m3"


def build_shadow_embedding_text(title: str, entity_hints: dict[str, list[str]] | None = None) -> str:
    """Build a compact embedding input from title plus normalized entities."""
    normalized_title = (title or "").strip()
    hints = entity_hints or {}
    parts = [normalized_title] if normalized_title else []
    for label in ("orgs", "persons", "products", "countries_regions"):
        values = [value for value in hints.get(label, []) if value]
        if values:
            parts.append(f"{label}: {', '.join(values)}")
    return "\n".join(parts).strip()


def embed_texts(
    texts: list[str],
    api_key: str,
    model: str = DEFAULT_EMBEDDING_MODEL,
    base_url: str = DEFAULT_EMBEDDING_BASE_URL,
) -> list[list[float]]:
    """Return embeddings for the provided texts via OpenAI-compatible API."""
    if not texts:
        return []
    try:
        client = OpenAI(api_key=api_key, base_url=base_url)
        response = client.embeddings.create(
            model=model,
            input=texts,
        )
        return [list(item.embedding) for item in response.data]
    except Exception as exc:  # pragma: no cover - exercised via patched tests.
        raise RuntimeError(f"shadow embedding 调用失败: {exc}") from exc


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Compute cosine similarity for two embedding vectors."""
    if not left or not right or len(left) != len(right):
        return 0.0
    numerator = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = sqrt(sum(float(value) * float(value) for value in left))
    right_norm = sqrt(sum(float(value) * float(value) for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)
