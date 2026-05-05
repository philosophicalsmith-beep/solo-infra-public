"""Thin services-owned facade over knowledge-base config loading."""

from __future__ import annotations

from importlib import import_module
from typing import Any


def load_config() -> dict[str, Any]:
    return dict(import_module("knowledge_base.config").load_config() or {})

