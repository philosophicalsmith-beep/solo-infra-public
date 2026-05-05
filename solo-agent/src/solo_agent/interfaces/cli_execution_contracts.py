"""Execution dispatch contracts owned closer to the runtime wiring layer.

This module carries the frozen skill-resolution / run-id / execution-route contracts.
`cli_execution.py` remains as a compatibility facade for older import paths.
"""

import argparse
from datetime import datetime

from solo_agent.core.legacy_registry import (
    get_legacy_entrypoint,
    is_removed_legacy_entrypoint,
    supported_skill_names,
    unsupported_skill_error_detail,
)
import solo_agent.interfaces.cli_operations as _operations


SUPPORTED_SKILLS = supported_skill_names()


def resolve_skill(
    args: argparse.Namespace,
    *,
    matcher,
) -> str:
    """Resolve the target skill from explicit CLI args or prompt matching."""
    skill = args.skill or matcher(args.prompt)
    if skill not in SUPPORTED_SKILLS:
        _operations.raise_failure_contract(
            _operations.build_runtime_failure_contract(
                failure_type="unsupported_skill",
                error_detail=unsupported_skill_error_detail(),
            )
        )
    return skill


def build_run_id(
    skill: str,
    *,
    daily_shadow_serial_run: bool,
    now: datetime | None = None,
) -> str:
    """Build one run ID using the current execution mode suffix."""
    del daily_shadow_serial_run
    timestamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return timestamp + f"-{skill}"


def execute_skill_command(
    args: argparse.Namespace,
    *,
    skill: str,
    run_id: str,
    config: dict,
    handlers: dict[str, object],
) -> dict:
    """Dispatch either the normal agent flow or shadow serial daily flow."""
    if is_removed_legacy_entrypoint(skill):
        legacy_entrypoint = get_legacy_entrypoint(skill)
        removed_error = str((legacy_entrypoint or {}).get("removed_error") or f"{skill} 已退役。")
        raise _operations.FailureContractError(
            _operations.build_removed_entrypoint_failure_contract(
                skill=skill,
                error=removed_error,
            )
        )
    route_contract = _operations.build_execution_route_contract(
        args,
        skill=skill,
        run_id=run_id,
        config=config,
    )
    return _operations.invoke_execution_route_contract(
        route_contract,
        handlers=handlers,
    )
