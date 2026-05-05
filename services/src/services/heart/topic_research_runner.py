"""Topic Research Heart runner: 驱动月度主题研究并按需推送 Telegram。

用法:
    python -m services.heart.topic_research_runner [--dry-run] [--config path/to/yaml]
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

from services.app.topic_research import execute_monthly_topic_landscape
from services.heart.schedule_registry import WakeSchedule, cron_matches_now, list_active_schedules
from services.runtime_config import load_runtime_config

logger = logging.getLogger(__name__)

SUPPORTED_SKILLS = {"monthly-topic-landscape"}
DEFAULT_SCHEDULE_CONFIG = str(Path(__file__).parent / "topic_research_schedules.yaml")


def dispatch_schedule(
    schedule: WakeSchedule,
    *,
    runtime_config: dict | None = None,
    dry_run: bool = False,
) -> dict:
    """把一个 Topic Research 月度 schedule 分发为实际执行。"""
    if schedule.skill_name not in SUPPORTED_SKILLS:
        return {"skill_name": schedule.skill_name, "status": "skipped", "reason": "未知技能"}

    params = _resolve_monthly_schedule_params(schedule)
    if dry_run:
        logger.info("Dry run: %s → %s", schedule.skill_name, params)
        return {
            "skill_name": schedule.skill_name,
            "status": "dry_run",
            "params": params,
        }

    config = runtime_config or load_runtime_config()
    result = execute_monthly_topic_landscape(
        runtime_config=config,
        watchlist_set=params["watchlist_set"],
        locale=params["locale"],
        window_days=params["window_days"],
        depth=params["depth"],
        delivery_mode=params["delivery_mode"],
        publish_report=params["publish_report"],
    )
    run = dict(result.get("run") or {})
    return {
        "skill_name": schedule.skill_name,
        "status": str(result.get("status", "") or "ok"),
        "watchlist_set": params["watchlist_set"],
        "run_id": str(run.get("run_id", "") or ""),
        "published_message_count": int(run.get("published_message_count", 0) or 0),
    }


def run_due_schedules(
    *,
    schedules: list[WakeSchedule] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    runtime_config: dict | None = None,
) -> list[dict]:
    """检查并执行所有当前分钟到点的 Topic Research schedule。"""
    active = list_active_schedules(
        schedules=schedules,
        config_path=None if schedules is not None else DEFAULT_SCHEDULE_CONFIG,
    )
    current = now or datetime.now().astimezone()
    results: list[dict] = []
    for schedule in active:
        try:
            if cron_matches_now(schedule, now=current):
                results.append(
                    dispatch_schedule(
                        schedule,
                        runtime_config=runtime_config,
                        dry_run=dry_run,
                    )
                )
        except Exception:
            logger.exception("Topic Research 调度执行失败: %s", schedule.skill_name)
            results.append(
                {
                    "skill_name": schedule.skill_name,
                    "status": "error",
                }
            )
    return results


def _resolve_monthly_schedule_params(schedule: WakeSchedule) -> dict:
    cadence_config = dict(schedule.cadence_config or {})
    return {
        "watchlist_set": str(cadence_config.get("watchlist_set", "default") or "default").strip() or "default",
        "locale": str(cadence_config.get("locale", "dual") or "dual").strip() or "dual",
        "window_days": max(int(cadence_config.get("window_days", 30) or 30), 1),
        "depth": str(cadence_config.get("depth", "standard") or "standard").strip() or "standard",
        "delivery_mode": str(cadence_config.get("delivery_mode", "telegram_and_kb") or "telegram_and_kb").strip()
        or "telegram_and_kb",
        "publish_report": bool(cadence_config.get("publish_report", True)),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    dry = "--dry-run" in sys.argv
    results = run_due_schedules(dry_run=dry)
    for result in results:
        print(f"  {result['skill_name']}: {result['status']}")
