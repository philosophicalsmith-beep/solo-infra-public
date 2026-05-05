from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import yaml  # type: ignore[import-untyped]

from services.app.openai_compat import normalize_optional_bool


SYSTEM_ENV_FILE = Path("~/.config/solo-infra/solo-infra.env")
DEFAULT_EMBEDDING_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_EMBEDDING_MODEL = "Pro/BAAI/bge-m3"
DEFAULT_KNOWLEDGE_MODEL = "qwen3-max-2026-01-23"
DEFAULT_GOVERNANCE_MODEL = "kimi-k2.5"


_LLM_ROLE_SPECS: dict[str, dict[str, Any]] = {
    "world_intel_online": {
        "runtime_section": None,
        "runtime_aliases": {},
        "env_aliases": {
            "api_key": ("WORLD_INTEL_CLOUD_API_KEY",),
            "base_url": ("WORLD_INTEL_CLOUD_BASE_URL",),
            "model": ("WORLD_INTEL_CLOUD_MODEL",),
            "timeout_seconds": ("WORLD_INTEL_CLOUD_TIMEOUT_SECONDS",),
            "enable_thinking": ("WORLD_INTEL_CLOUD_ENABLE_THINKING", "WORLD_INTEL_ENABLE_THINKING"),
            "disabled": ("WORLD_INTEL_DISABLE_CLOUD",),
        },
        "defaults": {
            "provider": "openai-compatible",
            "api_key": "",
            "base_url": "",
            "model": "",
            "timeout_seconds": 45.0,
            "enable_thinking": None,
            "max_tokens": 0,
            "temperature": 0.0,
            "disabled": True,
        },
    },
    "world_intel_governance": {
        "runtime_section": None,
        "runtime_aliases": {},
        "env_aliases": {
            "api_key": ("WORLD_INTEL_GOVERNANCE_CLOUD_API_KEY", "WORLD_INTEL_CLOUD_API_KEY"),
            "base_url": ("WORLD_INTEL_GOVERNANCE_CLOUD_BASE_URL", "WORLD_INTEL_CLOUD_BASE_URL"),
            "model": ("WORLD_INTEL_GOVERNANCE_CLOUD_MODEL",),
            "timeout_seconds": ("WORLD_INTEL_GOVERNANCE_CLOUD_TIMEOUT_SECONDS", "WORLD_INTEL_CLOUD_TIMEOUT_SECONDS"),
            "enable_thinking": (
                "WORLD_INTEL_GOVERNANCE_CLOUD_ENABLE_THINKING",
                "WORLD_INTEL_GOVERNANCE_ENABLE_THINKING",
                "WORLD_INTEL_CLOUD_ENABLE_THINKING",
            ),
            "disabled": ("WORLD_INTEL_GOVERNANCE_DISABLE_CLOUD", "WORLD_INTEL_DISABLE_CLOUD"),
        },
        "defaults": {
            "provider": "openai-compatible",
            "api_key": "",
            "base_url": "",
            "model": DEFAULT_GOVERNANCE_MODEL,
            "timeout_seconds": 45.0,
            "enable_thinking": None,
            "max_tokens": 0,
            "temperature": 0.0,
            "disabled": False,
        },
    },
    "knowledge_default": {
        "runtime_section": "llm",
        "runtime_aliases": {
            "api_key": ("api_key",),
            "base_url": ("base_url",),
            "model": ("model",),
            "timeout_seconds": ("timeout_seconds",),
            "enable_thinking": ("enable_thinking",),
            "max_tokens": ("max_tokens",),
            "temperature": ("temperature",),
        },
        "env_aliases": {},
        "defaults": {
            "provider": "openai-compatible",
            "api_key": "",
            "base_url": "",
            "model": DEFAULT_KNOWLEDGE_MODEL,
            "timeout_seconds": 120.0,
            "enable_thinking": None,
            "max_tokens": 16384,
            "temperature": 0.3,
            "disabled": False,
        },
    },
    "knowledge_triage": {
        "inherit": "knowledge_default",
        "runtime_section": None,
        "runtime_aliases": {},
        "env_aliases": {},
        "defaults": {},
    },
    "knowledge_wiki": {
        "inherit": "knowledge_default",
        "runtime_section": "knowledge_wiki",
        "runtime_aliases": {
            "api_key": ("llm_api_key",),
            "base_url": ("llm_base_url",),
            "model": ("llm_model",),
            "timeout_seconds": ("llm_timeout_seconds",),
        },
        "env_aliases": {},
        "defaults": {
            "timeout_seconds": 45.0,
        },
    },
    "knowledge_merge_assistant": {
        "inherit": "knowledge_default",
        "runtime_section": None,
        "runtime_aliases": {},
        "env_aliases": {},
        "defaults": {
            "timeout_seconds": 60.0,
        },
    },
    "topic_research": {
        "inherit": "knowledge_default",
        "runtime_section": "topic_research",
        "runtime_aliases": {
            "api_key": ("llm_api_key",),
            "base_url": ("llm_base_url",),
            "model": ("llm_model",),
            "timeout_seconds": ("llm_timeout_seconds",),
            "max_tokens": ("llm_max_tokens",),
            "temperature": ("llm_temperature",),
        },
        "env_aliases": {},
        "defaults": {
            "timeout_seconds": 250.0,
            "max_tokens": 8192,
            "temperature": 0.2,
        },
    },
    "youtube_intake": {
        "inherit": "knowledge_default",
        "runtime_section": None,
        "runtime_aliases": {},
        "env_aliases": {
            "base_url": ("YOUTUBE_QWEN_BASE_URL",),
            "model": ("YOUTUBE_QWEN_MODEL",),
            "timeout_seconds": ("YOUTUBE_QWEN_TIMEOUT_SECONDS",),
        },
        "defaults": {
            "timeout_seconds": 180.0,
        },
    },
    "relation_llm_shadow": {
        "inherit": "knowledge_default",
        "runtime_section": "relation_llm_shadow",
        "runtime_aliases": {
            "api_key": ("api_key",),
            "base_url": ("base_url",),
            "model": ("model",),
            "timeout_seconds": ("timeout_seconds",),
            "max_tokens": ("max_tokens",),
            "temperature": ("temperature",),
        },
        "env_aliases": {
            "api_key": ("RELATION_LLM_SHADOW_API_KEY",),
            "base_url": ("RELATION_LLM_SHADOW_BASE_URL",),
            "model": ("RELATION_LLM_SHADOW_MODEL",),
        },
        "defaults": {
            "timeout_seconds": 20.0,
            "max_tokens": 600,
            "temperature": 0.0,
        },
    },
}


_EMBEDDING_ROLE_SPECS: dict[str, dict[str, Any]] = {
    "world_intel_online": {
        "runtime_section": "embedding",
        "runtime_aliases": {
            "api_key": ("api_key",),
            "base_url": ("base_url",),
            "model": ("model",),
            "provider": ("provider",),
        },
        "env_aliases": {
            "api_key": ("WORLD_INTEL_EMBEDDING_API_KEY",),
            "base_url": ("WORLD_INTEL_EMBEDDING_BASE_URL",),
            "model": ("WORLD_INTEL_EMBEDDING_MODEL",),
        },
        "defaults": {
            "provider": "siliconflow",
            "api_key": "",
            "base_url": DEFAULT_EMBEDDING_BASE_URL,
            "model": DEFAULT_EMBEDDING_MODEL,
            "timeout_seconds": 6.0,
        },
    },
    "knowledge_default": {
        "runtime_section": "embedding",
        "runtime_aliases": {
            "api_key": ("api_key",),
            "base_url": ("base_url",),
            "model": ("model",),
            "provider": ("provider",),
        },
        "env_aliases": {},
        "defaults": {
            "provider": "siliconflow",
            "api_key": "",
            "base_url": DEFAULT_EMBEDDING_BASE_URL,
            "model": DEFAULT_EMBEDDING_MODEL,
            "timeout_seconds": 30.0,
        },
    },
}


def resolve_world_intel_runtime(
    *,
    runtime_config: dict[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    project_root: str | Path | None = None,
    explicit: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    return {
        "llm": resolve_llm_runtime(
            "world_intel_online",
            runtime_config=runtime_config,
            env=env,
            project_root=project_root,
            explicit=explicit,
        ),
        "embedding": resolve_embedding_runtime(
            "world_intel_online",
            runtime_config=runtime_config,
            env=env,
            project_root=project_root,
        ),
    }


def resolve_llm_runtime(
    role: str,
    *,
    runtime_config: dict[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    project_root: str | Path | None = None,
    explicit: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    spec = _resolved_llm_spec(role)
    selected_env, yaml_payload = _load_sources(project_root=project_root, env=env)
    explicit_map = dict(explicit or {})
    runtime_section = _runtime_section_config(runtime_config, str(spec.get("runtime_section") or ""))
    yaml_section = _yaml_section_config(yaml_payload, str(spec.get("runtime_section") or ""))
    generic_runtime = dict((runtime_config or {}).get("llm", {}) or {})

    api_key = _first_text(
        explicit_map.get("api_key"),
        _runtime_alias_value(runtime_section, spec, "api_key"),
        _env_value(selected_env, spec, "api_key"),
        _flat_runtime_value(runtime_config, "qwen_api_key"),
        generic_runtime.get("api_key"),
        _env_text(selected_env, "QWEN_API_KEY", "OPENAI_API_KEY"),
        _yaml_alias_value(yaml_section, spec, "api_key"),
        dict(spec["defaults"]).get("api_key"),
    )
    base_url = _first_text(
        explicit_map.get("base_url"),
        _runtime_alias_value(runtime_section, spec, "base_url"),
        _env_value(selected_env, spec, "base_url"),
        _flat_runtime_value(runtime_config, "qwen_base_url"),
        generic_runtime.get("base_url"),
        _env_text(selected_env, "QWEN_BASE_URL", "OPENAI_BASE_URL"),
        _yaml_alias_value(yaml_section, spec, "base_url"),
        _yaml_section_config(yaml_payload, "llm").get("base_url"),
        dict(spec["defaults"]).get("base_url"),
    )
    model = _first_text(
        explicit_map.get("model"),
        _runtime_alias_value(runtime_section, spec, "model"),
        _env_value(selected_env, spec, "model"),
        _flat_runtime_value(runtime_config, "qwen_model"),
        _yaml_alias_value(yaml_section, spec, "model"),
        dict(spec["defaults"]).get("model"),
    )
    timeout_seconds = _first_float(
        explicit_map.get("timeout_seconds"),
        _runtime_alias_value(runtime_section, spec, "timeout_seconds"),
        _env_value(selected_env, spec, "timeout_seconds"),
        _flat_runtime_value(runtime_config, "qwen_timeout_seconds"),
        generic_runtime.get("timeout_seconds"),
        _env_text(selected_env, "QWEN_TIMEOUT_SECONDS"),
        _yaml_alias_value(yaml_section, spec, "timeout_seconds"),
        _yaml_section_config(yaml_payload, "llm").get("timeout_seconds"),
        dict(spec["defaults"]).get("timeout_seconds"),
    )
    enable_thinking = _first_optional_bool(
        explicit_map.get("enable_thinking"),
        _runtime_alias_value(runtime_section, spec, "enable_thinking"),
        _env_value(selected_env, spec, "enable_thinking"),
        _flat_runtime_value(runtime_config, "qwen_enable_thinking"),
        generic_runtime.get("enable_thinking"),
        _env_text(selected_env, "QWEN_ENABLE_THINKING"),
        _yaml_alias_value(yaml_section, spec, "enable_thinking"),
        _yaml_section_config(yaml_payload, "llm").get("enable_thinking"),
        dict(spec["defaults"]).get("enable_thinking"),
    )
    max_tokens = _first_int(
        explicit_map.get("max_tokens"),
        _runtime_alias_value(runtime_section, spec, "max_tokens"),
        generic_runtime.get("max_tokens"),
        _yaml_alias_value(yaml_section, spec, "max_tokens"),
        _yaml_section_config(yaml_payload, "llm").get("max_tokens"),
        dict(spec["defaults"]).get("max_tokens"),
    )
    temperature = _first_float(
        explicit_map.get("temperature"),
        _runtime_alias_value(runtime_section, spec, "temperature"),
        generic_runtime.get("temperature"),
        _yaml_alias_value(yaml_section, spec, "temperature"),
        _yaml_section_config(yaml_payload, "llm").get("temperature"),
        dict(spec["defaults"]).get("temperature"),
    )
    disabled = _first_bool(
        explicit_map.get("disabled"),
        _runtime_alias_value(runtime_section, spec, "disabled"),
        _env_value(selected_env, spec, "disabled"),
        dict(spec["defaults"]).get("disabled"),
    )

    return {
        "provider": str(explicit_map.get("provider") or dict(spec["defaults"]).get("provider") or "openai-compatible"),
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
        "timeout_seconds": timeout_seconds,
        "enable_thinking": enable_thinking,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "disabled": disabled,
    }


def resolve_embedding_runtime(
    role: str,
    *,
    runtime_config: dict[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    project_root: str | Path | None = None,
    explicit: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    spec = _resolved_embedding_spec(role)
    selected_env, yaml_payload = _load_sources(project_root=project_root, env=env)
    explicit_map = dict(explicit or {})
    runtime_section = _runtime_section_config(runtime_config, str(spec.get("runtime_section") or ""))
    yaml_section = _yaml_section_config(yaml_payload, str(spec.get("runtime_section") or ""))

    api_key = _first_text(
        explicit_map.get("api_key"),
        _runtime_alias_value(runtime_section, spec, "api_key"),
        _env_value(selected_env, spec, "api_key"),
        _flat_runtime_value(runtime_config, "embedding_api_key"),
        _flat_runtime_value(runtime_config, "siliconflow_api_key"),
        _env_text(selected_env, "EMBEDDING_API_KEY", "SILICONFLOW_API_KEY"),
        _yaml_alias_value(yaml_section, spec, "api_key"),
        dict(spec["defaults"]).get("api_key"),
    )
    base_url = _first_text(
        explicit_map.get("base_url"),
        _runtime_alias_value(runtime_section, spec, "base_url"),
        _env_value(selected_env, spec, "base_url"),
        _flat_runtime_value(runtime_config, "embedding_base_url"),
        _env_text(selected_env, "EMBEDDING_BASE_URL", "SILICONFLOW_BASE_URL"),
        _yaml_alias_value(yaml_section, spec, "base_url"),
        _yaml_section_config(yaml_payload, "embedding").get("base_url"),
        dict(spec["defaults"]).get("base_url"),
    )
    model = _first_text(
        explicit_map.get("model"),
        _runtime_alias_value(runtime_section, spec, "model"),
        _env_value(selected_env, spec, "model"),
        _flat_runtime_value(runtime_config, "embedding_model"),
        _env_text(selected_env, "EMBEDDING_MODEL", "SILICONFLOW_EMBEDDING_MODEL"),
        _yaml_alias_value(yaml_section, spec, "model"),
        _yaml_section_config(yaml_payload, "embedding").get("model"),
        dict(spec["defaults"]).get("model"),
    )
    provider = _first_text(
        explicit_map.get("provider"),
        _runtime_alias_value(runtime_section, spec, "provider"),
        _flat_runtime_value(runtime_config, "embedding_provider"),
        _env_text(selected_env, "EMBEDDING_PROVIDER"),
        _yaml_alias_value(yaml_section, spec, "provider"),
        _yaml_section_config(yaml_payload, "embedding").get("provider"),
        dict(spec["defaults"]).get("provider"),
    )
    timeout_seconds = _first_float(
        explicit_map.get("timeout_seconds"),
        _runtime_alias_value(runtime_section, spec, "timeout_seconds"),
        dict(spec["defaults"]).get("timeout_seconds"),
    )
    return {
        "provider": provider or "siliconflow",
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
        "timeout_seconds": timeout_seconds,
    }


def _resolved_llm_spec(role: str) -> dict[str, Any]:
    if role not in _LLM_ROLE_SPECS:
        raise KeyError(f"unknown llm runtime role: {role}")
    spec = dict(_LLM_ROLE_SPECS[role])
    inherited = str(spec.get("inherit") or "").strip()
    if not inherited:
        spec["defaults"] = dict(spec.get("defaults") or {})
        return spec
    parent = _resolved_llm_spec(inherited)
    merged = dict(parent)
    merged.update({key: value for key, value in spec.items() if key != "defaults"})
    merged["defaults"] = dict(parent.get("defaults") or {}) | dict(spec.get("defaults") or {})
    return merged


def _resolved_embedding_spec(role: str) -> dict[str, Any]:
    if role not in _EMBEDDING_ROLE_SPECS:
        raise KeyError(f"unknown embedding runtime role: {role}")
    spec = dict(_EMBEDDING_ROLE_SPECS[role])
    inherited = str(spec.get("inherit") or "").strip()
    if not inherited:
        spec["defaults"] = dict(spec.get("defaults") or {})
        return spec
    parent = _resolved_embedding_spec(inherited)
    merged = dict(parent)
    merged.update({key: value for key, value in spec.items() if key != "defaults"})
    merged["defaults"] = dict(parent.get("defaults") or {}) | dict(spec.get("defaults") or {})
    return merged


def _candidate_project_roots(project_root: str | Path | None) -> list[Path]:
    if project_root:
        return [Path(project_root).expanduser()]
    current_root = Path(__file__).resolve().parents[4]
    roots = [current_root]
    if current_root.parent.name == ".worktrees":
        shared_root = current_root.parent.parent
        if shared_root not in roots:
            roots.append(shared_root)
    return roots


def _load_sources(
    *,
    project_root: str | Path | None,
    env: Mapping[str, str] | None,
) -> tuple[dict[str, str], dict[str, Any]]:
    selected_env = dict(os.environ if env is None else env)
    project_roots = _candidate_project_roots(project_root)
    if env is None:
        explicit_env = _env_text(selected_env, "SOLO_INFRA_ENV_FILE", "ENV_FILE")
        if explicit_env:
            _merge_env_file(selected_env, Path(explicit_env).expanduser())
        elif SYSTEM_ENV_FILE.exists():
            _merge_env_file(selected_env, SYSTEM_ENV_FILE)
        for root in project_roots:
            _merge_env_file(selected_env, root / "knowledge-base" / ".env")
            _merge_env_file(selected_env, root / "solo-agent" / ".env")
    return selected_env, _load_solo_agent_yaml(project_roots)


def _runtime_section_config(runtime_config: dict[str, Any] | None, section: str) -> dict[str, Any]:
    if not runtime_config or not section:
        return {}
    return dict(runtime_config.get(section, {}) or {})


def _yaml_section_config(yaml_payload: dict[str, Any], section: str) -> dict[str, Any]:
    if not section:
        return {}
    return dict(yaml_payload.get(section, {}) or {})


def _runtime_alias_value(section: dict[str, Any], spec: dict[str, Any], field: str) -> Any:
    aliases = tuple(dict(spec.get("runtime_aliases") or {}).get(field, ()) or ())
    for alias in aliases:
        value = section.get(alias)
        if value not in (None, ""):
            return value
    return None


def _yaml_alias_value(section: dict[str, Any], spec: dict[str, Any], field: str) -> Any:
    aliases = tuple(dict(spec.get("runtime_aliases") or {}).get(field, ()) or ())
    for alias in aliases:
        value = section.get(alias)
        if value not in (None, ""):
            return value
    return None


def _env_value(env: dict[str, str], spec: dict[str, Any], field: str) -> str:
    aliases = tuple(dict(spec.get("env_aliases") or {}).get(field, ()) or ())
    return _env_text(env, *aliases)


def _flat_runtime_value(runtime_config: dict[str, Any] | None, key: str) -> Any:
    if not runtime_config:
        return None
    value = runtime_config.get(key)
    if value not in (None, ""):
        return value
    return None


def _env_text(env: Mapping[str, str], *names: str) -> str:
    for name in names:
        if not name:
            continue
        value = str(env.get(name, "") or "").strip()
        if value:
            return value
    return ""


def _merge_env_file(env: dict[str, str], path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        normalized_key = key.strip()
        if not normalized_key:
            continue
        normalized_value = value.strip().strip("'").strip('"')
        env.setdefault(normalized_key, normalized_value)


def _load_solo_agent_yaml(project_roots: list[Path]) -> dict[str, Any]:
    for root in project_roots:
        config_path = root / "solo-agent" / "config.yaml"
        if not config_path.exists():
            continue
        payload = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if isinstance(payload, dict):
            return dict(payload)
    return {}


def _first_text(*candidates: Any) -> str:
    for candidate in candidates:
        value = str(candidate or "").strip()
        if value:
            return value
    return ""


def _first_float(*candidates: Any) -> float:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        try:
            return float(candidate)
        except (TypeError, ValueError):
            continue
    return 0.0


def _first_int(*candidates: Any) -> int:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        try:
            return int(candidate)
        except (TypeError, ValueError):
            continue
    return 0


def _first_optional_bool(*candidates: Any) -> bool | None:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        normalized = normalize_optional_bool(candidate)
        if normalized is not None:
            return normalized
    return None


def _first_bool(*candidates: Any) -> bool:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        normalized = normalize_optional_bool(candidate)
        if normalized is not None:
            return normalized
        if isinstance(candidate, bool):
            return candidate
    return False
