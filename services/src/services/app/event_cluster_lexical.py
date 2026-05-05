"""Lexical/token helpers extracted from event cluster signal utilities."""

from __future__ import annotations

try:
    import jieba
except ModuleNotFoundError:  # pragma: no cover - fallback covered by behavior tests.
    jieba = None
else:  # pragma: no branch - simple optional dependency initialization.
    try:
        jieba.setLogLevel(20)
    except AttributeError:
        pass


def _signals_module():
    from . import event_cluster_signals as _signals

    return _signals


def strip_title_prefixes(title: str) -> str:
    _signals = _signals_module()
    cleaned = (title or "").strip()
    while True:
        updated = _signals.LEADING_BRACKET_TAG_RE.sub("", cleaned, count=1)
        if updated != cleaned:
            cleaned = updated.strip()
            continue
        updated = _signals.LEADING_GENERIC_LABEL_RE.sub("", cleaned, count=1)
        if updated != cleaned:
            cleaned = updated.strip()
            continue
        updated = _signals.LEADING_REPORTED_PREFIX_RE.sub("", cleaned, count=1)
        if updated != cleaned:
            cleaned = updated.strip()
            continue
        return cleaned


def normalize_title(title: str) -> str:
    _signals = _signals_module()
    return _signals.NON_WORD_RE.sub("", strip_title_prefixes(title).lower())


def normalize_content(content: str) -> str:
    _signals = _signals_module()
    return _signals.NON_WORD_RE.sub("", (content or "").lower())[: _signals.CONTENT_COMPARE_LIMIT]


def cjk_ngrams(text: str, n: int) -> set[str]:
    if len(text) < n:
        return {text} if text else set()
    return {text[index:index + n] for index in range(len(text) - n + 1)}


def cjk_bigrams(text: str) -> set[str]:
    return cjk_ngrams(text, 2)


def extract_title_tokens(text: str) -> set[str]:
    _signals = _signals_module()
    normalized = strip_title_prefixes(text).lower()
    tokens = {
        token
        for token in _signals.WORD_RE.findall(normalized)
        if len(token) >= 3 and token not in _signals.GENERIC_WORD_TOKENS
    }
    for chunk in _signals.CJK_RE.findall(normalized):
        if len(chunk) < 2:
            continue
        tokens.update(
            bigram
            for bigram in cjk_bigrams(chunk)
            if bigram not in _signals.GENERIC_CJK_TOKENS
        )
    return tokens


def extract_anchor_tokens(text: str) -> set[str]:
    _signals = _signals_module()
    normalized = strip_title_prefixes(text).lower()
    tokens = {
        token
        for token in _signals.WORD_RE.findall(normalized)
        if len(token) >= 3 and token not in _signals.GENERIC_WORD_TOKENS
    }
    for chunk in _signals.CJK_RE.findall(normalized):
        if len(chunk) < 2:
            continue
        if len(chunk) <= 4:
            if chunk not in _signals.GENERIC_CJK_TOKENS:
                tokens.add(chunk)
            continue
        tokens.update(
            gram
            for gram in cjk_ngrams(chunk, 4)
            if gram not in _signals.GENERIC_CJK_TOKENS
        )
    return tokens


def extract_content_tokens(text: str) -> set[str]:
    _signals = _signals_module()
    normalized = (text or "").lower()[: _signals.CONTENT_COMPARE_LIMIT]
    tokens = {
        token
        for token in _signals.WORD_RE.findall(normalized)
        if len(token) >= 4 and token not in _signals.GENERIC_WORD_TOKENS
    }
    for chunk in _signals.CJK_RE.findall(normalized):
        if len(chunk) < 3:
            continue
        tokens.update(
            trigram
            for trigram in cjk_ngrams(chunk, 3)
            if trigram not in _signals.GENERIC_CJK_TOKENS
        )
    return tokens


def shadow_lexical_mode() -> str:
    return "jieba" if jieba is not None else "cjk_bigram_fallback"


def extract_shadow_lexical_tokens(text: str) -> set[str]:
    _signals = _signals_module()
    normalized = strip_title_prefixes(text).lower()
    tokens = {
        token
        for token in _signals.WORD_RE.findall(normalized)
        if len(token) >= 3 and not token.isdigit() and token not in _signals.SHADOW_LEXICAL_WORD_STOPWORDS
    }
    if jieba is not None:
        for token in jieba.cut(normalized, HMM=False):
            cleaned = token.strip()
            if not cleaned:
                continue
            if not _signals.CJK_RE.fullmatch(cleaned):
                continue
            if len(cleaned) < 2 or cleaned in _signals.SHADOW_LEXICAL_CJK_STOPWORDS:
                continue
            tokens.add(cleaned)
        return tokens
    for chunk in _signals.CJK_RE.findall(normalized):
        if len(chunk) < 2:
            continue
        tokens.update(
            bigram
            for bigram in cjk_bigrams(chunk)
            if bigram not in _signals.GENERIC_CJK_TOKENS
        )
    return tokens


def token_similarity(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    shared = left & right
    if not shared:
        return 0.0
    return len(shared) / max(1, min(len(left), len(right)))


def is_cjk_token(token: str) -> bool:
    _signals = _signals_module()
    return bool(token) and bool(_signals.CJK_RE.fullmatch(token))


__all__ = [
    "cjk_bigrams",
    "cjk_ngrams",
    "extract_anchor_tokens",
    "extract_content_tokens",
    "extract_shadow_lexical_tokens",
    "extract_title_tokens",
    "is_cjk_token",
    "normalize_content",
    "normalize_title",
    "shadow_lexical_mode",
    "strip_title_prefixes",
    "token_similarity",
]