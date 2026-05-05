# -*- coding: utf-8 -*-
"""Identifies template-based news articles for special routing.

Templates are structural patterns like "东拟减持X%公司股份" where the variable part
(company name, percentage) changes but the skeleton is identical.
"""

from __future__ import annotations

import re


def _c(pattern: str) -> re.Pattern:
    """Compile a regex with explicit Unicode support for Windows."""
    return re.compile(pattern)


TEMPLATE_PATTERNS = [
    # Share reduction announcements
    _c(r"\u80a1\u4e1c\u62df\u51cf\u6301\u4e0d?\u8d85?\d*%?\u516c\u53f8?\u80a1\u4efd"),
    _c(r"\u80a1\u4e1c\u62df\u51cf\u6301\u80a1\u4efd"),
    _c(r"\u7279\u5b9a\u80a1\u4e1c\u62df\u51cf\u6301\u4e0d?\u8d85?\d*%\u80a1\u4efd"),
    # Financial results templates
    _c(r"\d{4}\u5e74.*\u8425[收\u4e1a][^同]*\u540c\u6bd4.*\u589e\u957f"),
    _c(r"\d{4}\u5e74.*\u51c0\u5229\u6da6.*\u540c\u6bd4.*\u589e\u957f"),
    _c(r"\d{4}\u5e74.*\u5f52\u6bcd\u51c0\u5229\u6da6.*\u4ebf"),
    # IPO / listing
    _c(r".*\u5411\u6e2f\u4ea4\u6240[提\u63d0]\u4ea4.*\u4e0a\u5e02\u7533\u8bf7"),
    _c(r".*\u5411\u6e2f\u4ea4\u6240\u9012\u4ea4.*\u4e0a\u5e02\u7533\u8bf7"),
    # Capital increase
    _c(r".*\u6ce8\u518c\u8d44\u672c\u589e\u81f3.*\u4ebf\u5143"),
]


def classify_template(title: str) -> dict:
    """Classify an article title for template patterns.

    Returns:
        {"is_template": bool, "template_family": str}
    """
    normalized = (title or "").strip()
    if not normalized:
        return {"is_template": False, "template_family": ""}
    for pattern in TEMPLATE_PATTERNS:
        if pattern.search(normalized):
            return {"is_template": True, "template_family": pattern.pattern[:50]}
    return {"is_template": False, "template_family": ""}


def is_template_news(title: str) -> bool:
    """Quick boolean check."""
    return classify_template(title)["is_template"]
