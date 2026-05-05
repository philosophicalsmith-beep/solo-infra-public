"""Tests for schema init dedup, LLM retry robustness, and budget/story_limit config."""

from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch

import httpx

from services.app.world_intelligence_ingest import (
    _SCHEMA_INIT_DONE,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_inference import (
    _safe_call_classifier,
    _safe_call_embedding_vote,
    _LLM_MAX_RETRIES,
    _load_world_intelligence_inference_config,
)
from services.app.world_intelligence_build import (
    _resolve_backlog_story_limit,
    _resolve_model_inference_budget,
    _resolve_story_limit,
)
from services.app.world_intelligence_config import (
    DEFAULT_MODEL_INFERENCE_EVENT_BUDGET,
    DEFAULT_REMOTE_BACKLOG_STORY_LIMIT,
    DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET,
    DEFAULT_REMOTE_STORY_LIMIT,
    DEFAULT_UNLIMITED_BUDGET_STORY_LIMIT,
)


# -- Schema init dedup -------------------------------------------------------

def test_schema_init_runs_ddl_only_once_per_path(tmp_path):
    db_path = str(tmp_path / "fact.db")
    resolved = str((tmp_path / "fact.db").resolve())
    _SCHEMA_INIT_DONE.discard(resolved)

    init_world_intelligence_tables(db_path)
    assert resolved in _SCHEMA_INIT_DONE

    # Patch connect to detect if DDL would run again
    with patch(
        "services.app.world_intelligence_ingest.connect_world_intelligence_db"
    ) as mock_connect:
        init_world_intelligence_tables(db_path)
        mock_connect.assert_not_called()

    _SCHEMA_INIT_DONE.discard(resolved)


def test_schema_init_force_reruns_ddl(tmp_path):
    db_path = str(tmp_path / "fact.db")
    resolved = str((tmp_path / "fact.db").resolve())
    _SCHEMA_INIT_DONE.discard(resolved)

    init_world_intelligence_tables(db_path)

    # force=True should re-run DDL even if cached
    init_world_intelligence_tables(db_path, force=True)
    assert resolved in _SCHEMA_INIT_DONE

    _SCHEMA_INIT_DONE.discard(resolved)


# -- LLM retry logic ---------------------------------------------------------

def test_safe_call_classifier_retries_on_transient_error():
    runner = MagicMock(side_effect=[
        httpx.ConnectError("connection refused"),
        {"main_category": "科技", "classification_confidence": 0.9},
    ])
    with patch("services.app.world_intelligence_inference._LLM_RETRY_BASE_SECONDS", 0.01):
        result = _safe_call_classifier(runner, {"title": "test"}, {"main_category": "科技"})

    assert result is not None
    assert result["main_category"] == "科技"
    assert runner.call_count == 2


def test_safe_call_classifier_gives_up_after_max_retries():
    runner = MagicMock(side_effect=httpx.TimeoutException("timeout"))
    with patch("services.app.world_intelligence_inference._LLM_RETRY_BASE_SECONDS", 0.01):
        result = _safe_call_classifier(runner, {"title": "test"}, {"main_category": "科技"})

    assert result is None
    assert runner.call_count == _LLM_MAX_RETRIES + 1


def test_safe_call_classifier_retries_on_value_error():
    """ValueError (JSON parse) is now retriable — exhausts all retries."""
    runner = MagicMock(side_effect=ValueError("bad json"))
    result = _safe_call_classifier(runner, {"title": "test"}, {"main_category": "科技"})

    assert result is None
    assert runner.call_count == 3  # retries exhausted


def test_safe_call_embedding_vote_retries_on_connect_error():
    runner = MagicMock(side_effect=[
        ConnectionError("reset"),
        {"classification_confidence": 0.85, "main_category": "军事"},
    ])
    with patch("services.app.world_intelligence_inference._LLM_RETRY_BASE_SECONDS", 0.01):
        result = _safe_call_embedding_vote(runner, {"title": "test"})

    assert result is not None
    assert result["main_category"] == "军事"
    assert runner.call_count == 2


# -- Budget / story_limit config ---------------------------------------------

def test_budget_default():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("WORLD_INTEL_MODEL_EVENT_BUDGET", None)
        assert _resolve_model_inference_budget() == DEFAULT_MODEL_INFERENCE_EVENT_BUDGET


def test_budget_explicit_number():
    with patch.dict(os.environ, {"WORLD_INTEL_MODEL_EVENT_BUDGET": "64"}):
        assert _resolve_model_inference_budget() == 64


def test_budget_unlimited_minus_one():
    with patch.dict(os.environ, {"WORLD_INTEL_MODEL_EVENT_BUDGET": "-1"}):
        assert _resolve_model_inference_budget() is None


def test_budget_unlimited_keyword():
    with patch.dict(os.environ, {"WORLD_INTEL_MODEL_EVENT_BUDGET": "unlimited"}):
        assert _resolve_model_inference_budget() is None


def test_budget_invalid_falls_back_to_default():
    with patch.dict(os.environ, {"WORLD_INTEL_MODEL_EVENT_BUDGET": "abc"}):
        assert _resolve_model_inference_budget() == DEFAULT_MODEL_INFERENCE_EVENT_BUDGET


def test_story_limit_env():
    with patch.dict(os.environ, {"WORLD_INTEL_STORY_LIMIT": "256"}):
        assert _resolve_story_limit() == 256


def test_story_limit_not_set():
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("WORLD_INTEL_STORY_LIMIT", None)
        assert _resolve_story_limit() is None


def test_remote_cloud_runtime_caps_batch_and_budget_settings():
    with patch.dict(
        os.environ,
        {
            "WORLD_INTEL_CLOUD_BASE_URL": "https://api.siliconflow.cn/v1",
            "WORLD_INTEL_CLOUD_BATCH_SIZE": "16",
            "WORLD_INTEL_IMPORTANCE_CLOUD_BATCH_SIZE": "12",
            "WORLD_INTEL_MODEL_EVENT_BUDGET": "-1",
            "WORLD_INTEL_STORY_LIMIT": "128",
            "WORLD_INTEL_BACKLOG_STORY_LIMIT": "96",
        },
        clear=False,
    ):
        config = _load_world_intelligence_inference_config(env=dict(os.environ))
        assert config["cloud_batch_size"] == 8
        assert config["importance_cloud_batch_size"] == 4
        assert _resolve_model_inference_budget() == DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET
        assert _resolve_story_limit() == DEFAULT_REMOTE_STORY_LIMIT
        assert _resolve_backlog_story_limit() == DEFAULT_REMOTE_BACKLOG_STORY_LIMIT


def test_local_cloud_runtime_keeps_explicit_unlimited_budget():
    with patch.dict(
        os.environ,
        {
            "WORLD_INTEL_CLOUD_BASE_URL": "http://127.0.0.1:11434/v1",
            "WORLD_INTEL_CLOUD_BATCH_SIZE": "16",
            "WORLD_INTEL_IMPORTANCE_CLOUD_BATCH_SIZE": "12",
            "WORLD_INTEL_MODEL_EVENT_BUDGET": "-1",
            "WORLD_INTEL_STORY_LIMIT": "128",
            "WORLD_INTEL_BACKLOG_STORY_LIMIT": "96",
        },
        clear=False,
    ):
        config = _load_world_intelligence_inference_config(env=dict(os.environ))
        assert config["cloud_batch_size"] == 16
        assert config["importance_cloud_batch_size"] == 12
        assert _resolve_model_inference_budget() is None
        assert _resolve_story_limit() == 128
        assert _resolve_backlog_story_limit() == 96
