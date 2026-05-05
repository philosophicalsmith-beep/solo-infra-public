"""Tests for CLI prompt runtime helpers."""

import solo_agent.interfaces.cli_prompt_runtime as cli_prompt_runtime


def test_build_agent_user_input_returns_default_prompt_for_normal_run():
    user_input = cli_prompt_runtime.build_agent_user_input(
        skill_name="daily-briefing",
        prompt=None,
        dry_run=False,
    )

    assert user_input == "请执行 skill：daily-briefing"


def test_build_agent_user_input_adds_dry_run_guardrail():
    user_input = cli_prompt_runtime.build_agent_user_input(
        skill_name="daily-briefing",
        prompt=None,
        dry_run=True,
        daily_batch_index=2,
    )

    assert "当前运行模式为 dry-run" in user_input
    assert "shadow batch 2" in user_input
    assert "严禁声称已发送 Telegram" in user_input


def test_build_agent_user_input_adds_serial_hint_for_precomputed_plan():
    user_input = cli_prompt_runtime.build_agent_user_input(
        skill_name="daily-briefing",
        prompt=None,
        dry_run=True,
        daily_batch_index=2,
        precomputed_daily_plan={"batches": []},
    )

    assert "通常无需再调用 get_event_clusters" in user_input
    assert "按需调用 get_event_cluster_detail" in user_input
    assert "严禁为遍历候选而批量展开事件成员" in user_input
    assert "正文详情查看预算同样有限" in user_input
    assert "你当前处理的是后续批次" in user_input
    assert "默认不要调用 detail 工具" in user_input


def test_build_agent_user_input_skips_serial_hint_for_other_skill():
    user_input = cli_prompt_runtime.build_agent_user_input(
        skill_name="urgent-scan",
        prompt="执行 urgent-scan",
        dry_run=True,
        daily_batch_index=2,
        precomputed_daily_plan={"batches": []},
    )

    assert user_input.startswith("执行 urgent-scan\n当前运行模式为 dry-run")
    assert "get_event_clusters" not in user_input