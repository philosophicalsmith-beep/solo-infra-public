"""WealthPulse 新闻×持仓关联的确定性匹配逻辑。"""

from __future__ import annotations

import re


ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9.\-]+")


def find_holding_mentions(article_title: str, article_summary: str, holdings: list[dict]) -> list[str]:
    """检查文章标题/摘要中是否提到持仓 symbol 或名称。"""
    haystack = _normalize_text(f"{article_title} {article_summary}")
    mentions: list[str] = []
    for holding in holdings:
        symbol = str(holding.get("symbol", "") or "").strip().upper()
        if not symbol:
            continue
        if _article_mentions_holding(
            haystack=haystack,
            article_title=article_title,
            article_summary=article_summary,
            holding=holding,
        ):
            mentions.append(symbol)
    return sorted(set(mentions))


def annotate_article_holding_mentions(article: dict, holdings: list[dict]) -> dict:
    """为单篇文章补充 portfolio mention 字段。"""
    enriched = dict(article)
    mentions = find_holding_mentions(
        str(article.get("title", "") or ""),
        str(article.get("summary", "") or ""),
        holdings,
    )
    if not mentions:
        enriched["portfolio_mentions"] = []
        enriched["portfolio_mention_text"] = ""
        return enriched
    enriched["portfolio_mentions"] = mentions
    enriched["portfolio_mention_text"] = format_holding_mentions(mentions)
    return enriched


def format_holding_mentions(symbols: list[str]) -> str:
    """把 symbol 列表渲染成人类可读文本。"""
    normalized = [str(item).strip().upper() for item in symbols if str(item).strip()]
    if not normalized:
        return ""
    return f"涉及持仓: {', '.join(sorted(set(normalized)))}"


def _article_mentions_holding(*, haystack: str, article_title: str, article_summary: str, holding: dict) -> bool:
    symbol = str(holding.get("symbol", "") or "").strip().upper()
    name = str(holding.get("name", "") or "").strip()
    aliases = _normalize_aliases(holding.get("aliases", []))

    if len(symbol) > 2 and _contains_symbol(haystack, symbol):
        return True
    if name and _contains_name(haystack, name):
        return True
    for alias in aliases:
        if _contains_name(haystack, alias):
            return True

    # 给非常短的 ticker 再加一道防误判保护，只在标题中作为 token 出现时认定命中。
    if len(symbol) <= 2:
        title_haystack = _normalize_text(article_title)
        return _contains_symbol(title_haystack, symbol)
    return False


def _contains_symbol(haystack: str, symbol: str) -> bool:
    normalized_symbol = str(symbol or "").strip().upper()
    if not normalized_symbol:
        return False
    ascii_tokens = {token.upper() for token in ASCII_TOKEN_RE.findall(haystack)}
    if normalized_symbol in ascii_tokens:
        return True
    if "." in normalized_symbol:
        normalized_alt = normalized_symbol.replace(".", "")
        return normalized_alt in {token.replace(".", "").upper() for token in ascii_tokens}
    return False


def _contains_name(haystack: str, value: str) -> bool:
    normalized_value = _normalize_text(value)
    if not normalized_value:
        return False
    return normalized_value in haystack


def _normalize_aliases(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _normalize_text(value: object) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text
