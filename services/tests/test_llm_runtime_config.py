from __future__ import annotations

import os

import pytest

from services.app.llm_runtime_config import (
    resolve_embedding_runtime,
    resolve_llm_runtime,
    resolve_world_intel_runtime,
)


def test_world_intel_online_defaults_to_disabled_llm_and_siliconflow_embedding():
    runtime = resolve_world_intel_runtime(
        env={
            "QWEN_API_KEY": "shared-key",
            "QWEN_BASE_URL": "https://shared.example/v1",
            "QWEN_MODEL": "qwen3-coder-next",
            "SILICONFLOW_API_KEY": "embed-key",
        },
        project_root=os.getcwd(),
    )

    assert runtime["llm"]["disabled"] is True
    assert runtime["llm"]["model"] == ""
    assert runtime["llm"]["base_url"] == "https://shared.example/v1"
    assert runtime["embedding"]["provider"] == "siliconflow"
    assert runtime["embedding"]["api_key"] == "embed-key"
    assert runtime["embedding"]["base_url"] == "https://api.siliconflow.cn/v1"
    assert runtime["embedding"]["model"] == "Pro/BAAI/bge-m3"


def test_world_intel_governance_defaults_to_kimi_with_shared_credentials():
    runtime = resolve_llm_runtime(
        "world_intel_governance",
        env={
            "QWEN_API_KEY": "shared-key",
            "QWEN_BASE_URL": "https://shared.example/v1",
            "QWEN_MODEL": "qwen3-coder-next",
        },
        project_root=os.getcwd(),
    )

    assert runtime["disabled"] is False
    assert runtime["api_key"] == "shared-key"
    assert runtime["base_url"] == "https://shared.example/v1"
    assert runtime["model"] == "kimi-k2.5"


def test_knowledge_role_defaults_to_qwen3_max_even_when_generic_qwen_model_is_legacy_value():
    runtime = resolve_llm_runtime(
        "knowledge_triage",
        env={
            "QWEN_API_KEY": "shared-key",
            "QWEN_BASE_URL": "https://shared.example/v1",
            "QWEN_MODEL": "qwen3-coder-next",
        },
        project_root=os.getcwd(),
    )

    assert runtime["api_key"] == "shared-key"
    assert runtime["base_url"] == "https://shared.example/v1"
    assert runtime["model"] == "qwen3-max-2026-01-23"


def test_relation_shadow_prefers_explicit_then_env_then_knowledge_default():
    explicit = resolve_llm_runtime(
        "relation_llm_shadow",
        runtime_config={
            "relation_llm_shadow": {
                "api_key": "shadow-config-key",
                "base_url": "https://shadow-config.example/v1",
                "model": "shadow-config-model",
            }
        },
        env={
            "RELATION_LLM_SHADOW_API_KEY": "shadow-env-key",
            "RELATION_LLM_SHADOW_BASE_URL": "https://shadow-env.example/v1",
            "RELATION_LLM_SHADOW_MODEL": "shadow-env-model",
            "QWEN_API_KEY": "shared-key",
            "QWEN_BASE_URL": "https://shared.example/v1",
            "QWEN_MODEL": "qwen3-coder-next",
        },
        project_root=os.getcwd(),
    )
    fallback = resolve_llm_runtime(
        "relation_llm_shadow",
        env={
            "QWEN_API_KEY": "shared-key",
            "QWEN_BASE_URL": "https://shared.example/v1",
            "QWEN_MODEL": "qwen3-coder-next",
        },
        project_root=os.getcwd(),
    )

    assert explicit["api_key"] == "shadow-config-key"
    assert explicit["base_url"] == "https://shadow-config.example/v1"
    assert explicit["model"] == "shadow-config-model"
    assert fallback["api_key"] == "shared-key"
    assert fallback["base_url"] == "https://shared.example/v1"
    assert fallback["model"] == "qwen3-max-2026-01-23"


def test_embedding_runtime_prefers_specific_env_then_shared_siliconflow_fallback():
    runtime = resolve_embedding_runtime(
        "world_intel_online",
        env={
            "SILICONFLOW_API_KEY": "shared-embed-key",
            "WORLD_INTEL_EMBEDDING_MODEL": "custom-bge",
        },
        project_root=os.getcwd(),
    )

    assert runtime["api_key"] == "shared-embed-key"
    assert runtime["base_url"] == "https://api.siliconflow.cn/v1"
    assert runtime["model"] == "custom-bge"


def test_removed_event_clustering_v3_runtime_roles_raise_key_error():
    with pytest.raises(KeyError, match="unknown llm runtime role: event_clustering_v3"):
        resolve_llm_runtime("event_clustering_v3", env={}, project_root=os.getcwd())

    with pytest.raises(KeyError, match="unknown embedding runtime role: event_clustering_v3"):
        resolve_embedding_runtime("event_clustering_v3", env={}, project_root=os.getcwd())
