"""Execution-mode CLI helpers for briefing-style skills.

说明：
- 这里的 `daily-*` 参数当前只服务于 legacy `daily-briefing` 执行路径
- 不代表 `daily-briefing` 仍是当前正式情报主线
"""

import argparse


BRIEFING_ARGUMENTS = (
    ("--daily-batch-index", {"type": int, "help": "仅 legacy daily-briefing dry-run 使用：选择 daily shadow batch 的批次编号（从 1 开始）"}),
)


def register_arguments(parser: argparse.ArgumentParser) -> None:
    """Register briefing execution flags onto the main CLI parser."""
    for option, kwargs in BRIEFING_ARGUMENTS:
        parser.add_argument(option, **kwargs)


def inspect_execution_args(args: argparse.Namespace, *, skill: str | None) -> dict:
    """Return structured validation errors for briefing-style execution modes."""
    errors: list[dict[str, str]] = []

    def _add_error(code: str, message: str) -> None:
        errors.append({"code": code, "message": message})

    if args.daily_batch_index is not None:
        if args.daily_batch_index < 1:
            _add_error("daily_batch_index_must_start_at_one", "--daily-batch-index 必须从 1 开始")
        if not args.dry_run:
            _add_error("daily_batch_index_requires_dry_run", "--daily-batch-index 仅允许配合 --dry-run 使用")
        if skill != "daily-briefing":
            _add_error("daily_batch_index_requires_daily_briefing_skill", "--daily-batch-index 仅适用于 legacy --skill daily-briefing")

    return {"valid": not errors, "errors": errors}


def validate_execution_args(args: argparse.Namespace, *, skill: str | None) -> None:
    """Validate runtime argument combinations for briefing-style execution modes."""
    report = inspect_execution_args(args, skill=skill)
    if report["errors"]:
        raise SystemExit(report["errors"][0]["message"])
