"""Tests for Spine quota registry."""

from __future__ import annotations

from services.spine.quota_registry import get_quota, resolve_quota_config


def test_resolve_quota_config_falls_back_to_defaults_without_config_file():
    result = resolve_quota_config("event_resolver", config={})

    assert result == {
        "domain": "event_resolver",
        "max_daily_resolver_articles": 0,
        "max_pairs_per_run": 16,
        "max_cumulative_tokens": 400,
        "max_tool_calls": None,
        "extensions": {
            "mode": "deterministic",
            "max_candidates_per_article": 3,
            "min_candidate_similarity": 0.18,
            "timeout_seconds": 20,
            "prompt_version": "event_resolver_v1",
        },
        "config_source": "defaults",
    }


def test_resolve_quota_config_reads_yaml_override_and_domain_alias(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
relation_llm_shadow:
  max_pairs_per_run: 24
  max_tokens: 900
  timeout_seconds: 35
agent:
  token_budget: 123456
  shadow_serial_max_rounds: 22
""".strip(),
        encoding="utf-8",
    )

    shadow_result = resolve_quota_config("briefing_shadow", config_path=config_path)
    serial_result = resolve_quota_config("cli_shadow_serial", config_path=config_path)

    assert shadow_result["domain"] == "relation_llm_shadow"
    assert shadow_result["max_pairs_per_run"] == 24
    assert shadow_result["max_cumulative_tokens"] == 900
    assert shadow_result["extensions"]["timeout_seconds"] == 35
    assert serial_result["domain"] == "daily_briefing_dry_run"
    assert serial_result["max_cumulative_tokens"] == 123456
    assert serial_result["max_tool_calls"] == 22


def test_get_quota_can_read_standard_and_extension_keys():
    config = {
        "agent": {
            "token_budget": 8888,
            "shadow_serial_max_rounds": 9,
        }
    }

    assert get_quota("daily_briefing_dry_run", "max_cumulative_tokens", config=config) == 8888
    assert get_quota("catalog", "default_max_batches", config=config) == 2
