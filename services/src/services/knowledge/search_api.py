"""Thin services-owned facade over knowledge-base retriever search."""

from __future__ import annotations

from importlib import import_module


def search(*args, **kwargs):
    return import_module("knowledge_base.retriever").search(*args, **kwargs)
