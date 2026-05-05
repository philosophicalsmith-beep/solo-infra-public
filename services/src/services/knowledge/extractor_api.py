"""Thin services-owned facade over knowledge-base extractors."""

from __future__ import annotations

from importlib import import_module


def extract_from_url(url: str) -> dict:
    return import_module("knowledge_base.extractor").extract_from_url(url)

