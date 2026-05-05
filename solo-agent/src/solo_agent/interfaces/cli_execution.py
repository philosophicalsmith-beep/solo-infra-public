"""Execution dispatch helpers for skill-running CLI paths.

This module is part of the legacy runtime freeze zone.
It may route execution modes, but it must not accumulate new business semantics.
"""

from solo_agent.interfaces import cli_execution_contracts as _contracts


SUPPORTED_SKILLS = _contracts.SUPPORTED_SKILLS
_operations = _contracts._operations


# [KEEP-FROZEN] CLI 参数归一化 façade：兼容旧 import path，真实 owner 已前移到 contracts 模块。
def resolve_skill(args, *, matcher) -> str:
    return _contracts.resolve_skill(args, matcher=matcher)


# [KEEP-FROZEN] 运行编号 façade：兼容旧 import path，真实 owner 已前移到 contracts 模块。
def build_run_id(skill: str, *, daily_shadow_serial_run: bool, now=None) -> str:
    return _contracts.build_run_id(
        skill,
        daily_shadow_serial_run=daily_shadow_serial_run,
        now=now,
    )


# [KEEP-FROZEN] 终局薄壳：兼容旧 import path，真实 owner 已前移到 contracts 模块。
def execute_skill_command(args, *, skill: str, run_id: str, config: dict, handlers: dict[str, object]) -> dict:
    return _contracts.execute_skill_command(
        args,
        skill=skill,
        run_id=run_id,
        config=config,
        handlers=handlers,
    )
