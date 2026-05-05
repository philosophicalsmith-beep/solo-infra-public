"""Tests for briefing CLI execution helpers."""

import argparse
from types import SimpleNamespace

import solo_agent.interfaces.cli_briefing as cli_briefing


def _briefing_args(**overrides):
    payload = {
        "dry_run": False,
        "daily_batch_index": None,
    }
    payload.update(overrides)
    return SimpleNamespace(**payload)


def test_register_arguments_exposes_daily_batch_index_flag_only():
    parser = argparse.ArgumentParser()

    cli_briefing.register_arguments(parser)

    args = parser.parse_args(["--daily-batch-index", "2"])

    assert args.daily_batch_index == 2


def test_register_arguments_rejects_retired_shadow_serial_flags():
    parser = argparse.ArgumentParser()

    cli_briefing.register_arguments(parser)

    try:
        parser.parse_args(["--daily-shadow-serial-run"])
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("expected SystemExit")


def test_inspect_execution_args_accepts_daily_batch_index_for_daily_briefing_dry_run():
    report = cli_briefing.inspect_execution_args(
        _briefing_args(dry_run=True, daily_batch_index=2),
        skill="daily-briefing",
    )

    assert report == {"valid": True, "errors": []}


def test_validate_execution_args_rejects_daily_batch_index_without_dry_run():
    try:
        cli_briefing.validate_execution_args(
            _briefing_args(daily_batch_index=2),
            skill="daily-briefing",
        )
    except SystemExit as exc:
        assert str(exc) == "--daily-batch-index 仅允许配合 --dry-run 使用"
    else:
        raise AssertionError("expected SystemExit")


def test_inspect_execution_args_reports_structured_errors():
    report = cli_briefing.inspect_execution_args(
        _briefing_args(dry_run=False, daily_batch_index=0),
        skill="urgent-scan",
    )

    assert report == {
        "valid": False,
        "errors": [
            {
                "code": "daily_batch_index_must_start_at_one",
                "message": "--daily-batch-index 必须从 1 开始",
            },
            {
                "code": "daily_batch_index_requires_dry_run",
                "message": "--daily-batch-index 仅允许配合 --dry-run 使用",
            },
            {
                "code": "daily_batch_index_requires_daily_briefing_skill",
                "message": "--daily-batch-index 仅适用于 legacy --skill daily-briefing",
            },
        ],
    }


def test_validate_execution_args_rejects_non_positive_daily_batch_index():
    try:
        cli_briefing.validate_execution_args(
            _briefing_args(dry_run=True, daily_batch_index=0),
            skill="daily-briefing",
        )
    except SystemExit as exc:
        assert str(exc) == "--daily-batch-index 必须从 1 开始"
    else:
        raise AssertionError("expected SystemExit")
