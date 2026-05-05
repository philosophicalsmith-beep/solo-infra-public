"""Spine S3 Quota Registry。

统一承接跨运行面的预算字段，避免 quota 继续散落在各自模块里。

设计目标：
1. 统一 schema：`max_daily_resolver_articles` / `max_pairs_per_run` /
   `max_cumulative_tokens` / `max_tool_calls`
2. 允许 domain 保留扩展字段，但扩展字段必须收纳到 `extensions`
3. 支持两层解析：优先读取 `config.yaml`，缺失时回退到硬编码默认值
4. 保持 services 侧零 Agent 依赖；若仓库根存在 `solo-agent/config.yaml`，
   可以只读消费，但不要求调用方必须依赖它
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, TypedDict

import yaml


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[4] / "solo-agent" / "config.yaml"
SUPPORTED_QUOTA_KEYS = frozenset(
    {
        "max_daily_resolver_articles",
        "max_pairs_per_run",
        "max_cumulative_tokens",
        "max_tool_calls",
    }
)


class QuotaConfig(TypedDict):
    domain: str
    max_daily_resolver_articles: int | None
    max_pairs_per_run: int | None
    max_cumulative_tokens: int | None
    max_tool_calls: int | None
    extensions: dict[str, Any]
    config_source: str


_QUOTA_DOMAIN_SPECS: dict[str, dict[str, Any]] = {
    "daily_briefing_dry_run": {
        "config_section": "agent",
        "aliases": ("cli_shadow_serial", "catalog", "control_plane_catalog"),
        "defaults": {
            "max_daily_resolver_articles": None,
            "max_pairs_per_run": None,
            "max_cumulative_tokens": 400000,
            "max_tool_calls": 14,
        },
        "config_fields": {
            "max_cumulative_tokens": "token_budget",
            "max_tool_calls": "shadow_serial_max_rounds",
        },
        "extensions": {
            "execution_mode": "dry_run",
            "default_max_batches": 2,
            "minimum_max_batches": 1,
            "full_window_requires_serial_mode": True,
            "supports_max_cumulative_tokens": True,
        },
    },
    "relation_llm_shadow": {
        "config_section": "relation_llm_shadow",
        "aliases": ("briefing_shadow",),
        "defaults": {
            "max_daily_resolver_articles": None,
            "max_pairs_per_run": 8,
            "max_cumulative_tokens": 600,
            "max_tool_calls": None,
        },
        "config_fields": {
            "max_pairs_per_run": "max_pairs_per_run",
            "max_cumulative_tokens": "max_tokens",
        },
        "extensions": {
            "mode": "shadow",
            "timeout_seconds": 20,
            "prompt_version": "relation_shadow_v2",
        },
    },
    "event_resolver": {
        "config_section": "event_resolver",
        "aliases": (),
        "defaults": {
            "max_daily_resolver_articles": 0,
            "max_pairs_per_run": 16,
            "max_cumulative_tokens": 400,
            "max_tool_calls": None,
        },
        "config_fields": {
            "max_daily_resolver_articles": "max_daily_resolver_articles",
            "max_pairs_per_run": "max_pairs_per_run",
            "max_cumulative_tokens": "max_tokens",
        },
        "extensions": {
            "mode": "deterministic",
            "max_candidates_per_article": 3,
            "min_candidate_similarity": 0.18,
            "timeout_seconds": 20,
            "prompt_version": "event_resolver_v1",
        },
    },
    "embedding_shadow": {
        "config_section": "embedding",
        "aliases": ("embedding",),
        "defaults": {
            "max_daily_resolver_articles": None,
            "max_pairs_per_run": 8,
            "max_cumulative_tokens": None,
            "max_tool_calls": None,
        },
        "config_fields": {
            "max_pairs_per_run": "max_pairs_per_run",
        },
        "extensions": {
            "merge_threshold": 0.82,
            "separate_threshold": 0.55,
        },
    },
}

_DOMAIN_ALIAS_MAP = {
    alias: canonical_domain
    for canonical_domain, spec in _QUOTA_DOMAIN_SPECS.items()
    for alias in spec.get("aliases", ())
}


def load_quota_config_file(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load one runtime config YAML for quota resolution.

    返回空 dict 表示“没有可用配置”，调用方会自然回退到默认值。
    """
    path = Path(config_path).expanduser() if config_path is not None else DEFAULT_CONFIG_PATH
    if not path.exists():
        return {}
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        return {}
    return dict(payload)


def resolve_quota_config(
    domain: str,
    *,
    config: dict[str, Any] | None = None,
    config_path: str | Path | None = None,
) -> QuotaConfig:
    """Resolve one authoritative quota config by domain."""
    canonical_domain = _canonicalize_domain(domain)
    spec = _QUOTA_DOMAIN_SPECS.get(canonical_domain)
    if spec is None:
        raise KeyError(f"unknown quota domain: {domain}")

    payload = dict(config or {}) if config is not None else load_quota_config_file(config_path)
    config_section = payload.get(spec["config_section"], {})
    if not isinstance(config_section, dict):
        config_section = {}

    resolved: QuotaConfig = {
        "domain": canonical_domain,
        "max_daily_resolver_articles": None,
        "max_pairs_per_run": None,
        "max_cumulative_tokens": None,
        "max_tool_calls": None,
        "extensions": {},
        "config_source": str(Path(config_path).expanduser()) if config_path is not None else (
            str(DEFAULT_CONFIG_PATH) if DEFAULT_CONFIG_PATH.exists() else "defaults"
        ),
    }

    defaults = dict(spec.get("defaults", {}) or {})
    config_fields = dict(spec.get("config_fields", {}) or {})
    for quota_key in SUPPORTED_QUOTA_KEYS:
        raw_value = config_section.get(config_fields.get(quota_key, ""), defaults.get(quota_key))
        resolved[quota_key] = _coerce_optional_int(raw_value)

    extensions = dict(spec.get("extensions", {}) or {})
    for extension_key, default_value in extensions.items():
        raw_value = config_section.get(extension_key, default_value)
        resolved["extensions"][extension_key] = raw_value

    if not payload:
        resolved["config_source"] = "defaults"

    return resolved


def get_quota(
    domain: str,
    key: str,
    *,
    config: dict[str, Any] | None = None,
    config_path: str | Path | None = None,
) -> Any:
    """Fetch one quota value or extension value from the authoritative registry."""
    resolved = resolve_quota_config(domain, config=config, config_path=config_path)
    if key in SUPPORTED_QUOTA_KEYS:
        return resolved[key]
    return resolved["extensions"].get(key)


def _canonicalize_domain(domain: str) -> str:
    normalized = str(domain or "").strip()
    return _DOMAIN_ALIAS_MAP.get(normalized, normalized)


def _coerce_optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


__all__ = [
    "DEFAULT_CONFIG_PATH",
    "QuotaConfig",
    "SUPPORTED_QUOTA_KEYS",
    "get_quota",
    "load_quota_config_file",
    "resolve_quota_config",
]
