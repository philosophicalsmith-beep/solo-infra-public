# -*- coding: utf-8 -*-
"""Identifies template-based news articles for special clustering handling."""

from __future__ import annotations

import re

TEMPLATE_PATTERNS = [
    re.compile(r"股东拟减持不?超?\d*%?公司?股份"),
    re.compile(r"特定股东拟减持不?超?\d*%股份"),
    re.compile(r"\d{4}年.*营[业收].*同比.*增长"),
    re.compile(r"\d{4}年.*净利润.*同比.*增长"),
    re.compile(r"\d{4}年.*归母净利润.*亿"),
    re.compile(r"\d{4}年报.*营[业收].*同比"),
    re.compile(r".*向港交所提交.*上市申请"),
    re.compile(r".*向港交所递交.*上市申请"),
    re.compile(r".*注册资本增至.*亿元"),
]


def is_template_news(title: str) -> bool:
    """Quick boolean check for template-pattern news."""
    normalized = (title or "").strip()
    if not normalized:
        return False
    return any(p.search(normalized) for p in TEMPLATE_PATTERNS)
