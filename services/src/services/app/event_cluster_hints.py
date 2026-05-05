"""Compatibility facade for extracted event cluster signal helpers."""

from __future__ import annotations

from . import event_cluster_signals as _signals


CONTENT_COMPARE_LIMIT = _signals.CONTENT_COMPARE_LIMIT
CLUSTER_MATCH_THRESHOLD = _signals.CLUSTER_MATCH_THRESHOLD
FINANCE_GENERIC_FOCUS_HINTS = _signals.FINANCE_GENERIC_FOCUS_HINTS
INCREMENTAL_GENERIC_FOCUS_HINTS = _signals.INCREMENTAL_GENERIC_FOCUS_HINTS
WEAK_ENGLISH_CONTENT_CONTEXT_TOKENS = _signals.WEAK_ENGLISH_CONTENT_CONTEXT_TOKENS
GENERIC_LOW_SIGNAL_SHARED_ANCHORS = _signals.GENERIC_LOW_SIGNAL_SHARED_ANCHORS
LOCATION_CONTEXT_ANCHORS = _signals.LOCATION_CONTEXT_ANCHORS
CONSUMER_DEVICE_GENERIC_TOKENS = _signals.CONSUMER_DEVICE_GENERIC_TOKENS

_strip_title_prefixes = _signals._strip_title_prefixes
_extract_model_hints = _signals._extract_model_hints
_extract_shadow_lexical_tokens = _signals._extract_shadow_lexical_tokens
_token_similarity = _signals._token_similarity
_anchor_tokens_should_collapse = _signals._anchor_tokens_should_collapse
_is_cjk_token = _signals._is_cjk_token
_has_substantive_cjk_content_overlap = _signals._has_substantive_cjk_content_overlap


def _prepare_article(article: dict) -> dict:
    return _signals._prepare_article(article)


def extract_event_quality_hints(title: str, content: str = "") -> dict:
    return _signals.extract_event_quality_hints(title, content)


def _extract_entity_hints(title: str, content: str = "") -> dict[str, list[str]]:
    return _signals._extract_entity_hints(title, content)


def _primary_entity_from_hints(entity_hints: dict[str, list[str]]) -> str:
    return _signals._primary_entity_from_hints(entity_hints)


def __getattr__(name: str):
    return getattr(_signals, name)


__all__ = [
    "CLUSTER_MATCH_THRESHOLD",
    "CONTENT_COMPARE_LIMIT",
    "CONSUMER_DEVICE_GENERIC_TOKENS",
    "FINANCE_GENERIC_FOCUS_HINTS",
    "GENERIC_LOW_SIGNAL_SHARED_ANCHORS",
    "INCREMENTAL_GENERIC_FOCUS_HINTS",
    "LOCATION_CONTEXT_ANCHORS",
    "WEAK_ENGLISH_CONTENT_CONTEXT_TOKENS",
    "extract_event_quality_hints",
]