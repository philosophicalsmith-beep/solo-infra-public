"""TaskForge Heart runner: 读取 schedule_registry 并分发 CLI 命令。

用法:
    python -m services.heart.taskforge_runner [--dry-run] [--config path/to/yaml]
"""

from __future__ import annotations

import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from services.heart.schedule_registry import (
    WakeSchedule,
    cron_matches_now,
    list_active_schedules,
)

logger = logging.getLogger(__name__)

# 技能名到 CLI 参数的映射
SKILL_TO_CLI_ARGS: dict[str, list[str]] = {
    "taskforge-daily-autopilot": ["--task-daily-autopilot", "--task-daily-autopilot-notify"],
    "taskforge-weekly-autopilot": ["--task-weekly-autopilot", "--task-weekly-autopilot-notify"],
    "taskforge-reminders": ["--task-reminders", "--task-reminders-notify"],
}

DEFAULT_SCHEDULE_CONFIG = str(
    Path(__file__).parent / "taskforge_schedules.yaml"
)


def dispatch_schedule(
    schedule: WakeSchedule,
    *,
    cli_entrypoint: str = "solo-agent",
    dry_run: bool = False,
) -> dict:
    """把一个 WakeSchedule 分发为 CLI 命令执行。"""
    cli_args = SKILL_TO_CLI_ARGS.get(schedule.skill_name, [])
    if not cli_args:
        return {"skill_name": schedule.skill_name, "status": "skipped", "reason": "未知技能"}

    command = [cli_entrypoint] + cli_args
    if dry_run:
        logger.info("Dry run: %s → %s", schedule.skill_name, command)
        return {"skill_name": schedule.skill_name, "status": "dry_run", "command": command}

    logger.info("执行: %s → %s", schedule.skill_name, command)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
        return {
            "skill_name": schedule.skill_name,
            "status": "success" if result.returncode == 0 else "failed",
            "returncode": result.returncode,
            "command": command,
        }
    except subprocess.TimeoutExpired:
        return {
            "skill_name": schedule.skill_name,
            "status": "timeout",
            "command": command,
        }


def run_due_schedules(
    *,
    config_path: str | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    cli_entrypoint: str = "solo-agent",
) -> list[dict]:
    """检查并执行所有当前时刻匹配 cron 表达式的 schedule。

    设计意图：由外部定时器（系统 cron / launchd）每分钟调用一次。
    本函数判断每个 schedule 的 cron 表达式是否精确匹配当前分钟，
    匹配则分发执行。
    """
    resolved_config = config_path or DEFAULT_SCHEDULE_CONFIG
    schedules = list_active_schedules(config_path=resolved_config)
    current = now or datetime.now().astimezone()
    results: list[dict] = []
    for schedule in schedules:
        try:
            if cron_matches_now(schedule, now=current):
                result = dispatch_schedule(
                    schedule,
                    cli_entrypoint=cli_entrypoint,
                    dry_run=dry_run,
                )
                results.append(result)
        except Exception:
            logger.exception("调度检查失败: %s", schedule.skill_name)
            results.append({
                "skill_name": schedule.skill_name,
                "status": "error",
            })
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    dry = "--dry-run" in sys.argv
    config = None
    for i, arg in enumerate(sys.argv):
        if arg == "--config" and i + 1 < len(sys.argv):
            config = sys.argv[i + 1]
    results = run_due_schedules(dry_run=dry, config_path=config)
    for r in results:
        print(f"  {r['skill_name']}: {r['status']}")
