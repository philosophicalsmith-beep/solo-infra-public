"""Services-owned facade for FreshRSS knowledge ingress helpers."""

from __future__ import annotations

from importlib import import_module


def fetch_freshrss_knowledge_items(*args, **kwargs):
    return import_module("services.app.knowledge_freshrss_adapter").fetch_freshrss_knowledge_items(*args, **kwargs)


def resolve_knowledge_freshrss_config(*args, **kwargs):
    return import_module("services.app.knowledge_freshrss_adapter").resolve_knowledge_freshrss_config(*args, **kwargs)


__all__ = ["fetch_freshrss_knowledge_items", "resolve_knowledge_freshrss_config"]
