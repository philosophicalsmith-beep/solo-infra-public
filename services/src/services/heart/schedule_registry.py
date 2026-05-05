"""Heart schedule registry.

把唤醒时刻表从散落的 crontab/shell 中抽成 Heart 可消费的声明式配置。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tomllib
from typing import Any

import yaml

from services.heart import gate_contract


@dataclass(frozen=True, slots=True)
class WakeSchedule:
    skill_name: str
    cron_expr: str
    wake_profile: str
    cadence_config: dict[str, Any]
    enabled: bool = True


def load_schedules(config_path: str | Path) -> list[WakeSchedule]:
    """Load one schedule registry from YAML or TOML."""
    path = Path(config_path).expanduser()
    payload = _load_config_payload(path)
    raw_schedules = _extract_schedule_items(payload)
    schedules: list[WakeSchedule] = []
    for item in raw_schedules:
        if not isinstance(item, dict):
            continue
        cadence_config, _errors = gate_contract.resolve_cadence_config(
            item.get("cadence_config"),
            max_gap_hours=int(item.get("max_gap_hours", 28) or 28),
        )
        schedules.append(
            WakeSchedule(
                skill_name=str(item.get("skill_name", "") or "").strip(),
                cron_expr=str(item.get("cron_expr", "") or "").strip(),
                wake_profile=str(item.get("wake_profile", "") or "").strip(),
                cadence_config=cadence_config,
                enabled=bool(item.get("enabled", True)),
            )
        )
    return schedules


def list_active_schedules(
    schedules: list[WakeSchedule] | None = None,
    *,
    config_path: str | Path | None = None,
) -> list[WakeSchedule]:
    """List enabled schedules only."""
    resolved_schedules = list(schedules or [])
    if not resolved_schedules and config_path is not None:
        resolved_schedules = load_schedules(config_path)
    return [schedule for schedule in resolved_schedules if schedule.enabled]


def get_next_wake(schedule: WakeSchedule, *, now: datetime | None = None) -> datetime:
    """Compute the next wake time for one cron schedule.

    当前实现支持标准 5 段 cron：
    minute hour day_of_month month day_of_week
    """
    current = _normalize_now(now)
    candidate = _ceil_to_next_minute(current)
    minute_values, hour_values, day_values, month_values, weekday_values = _parse_cron_expr(schedule.cron_expr)

    # 按分钟向前搜索，边界拉到 366 天，足够覆盖本项目的 cron 用法。
    for _ in range(366 * 24 * 60):
        cron_weekday = (candidate.weekday() + 1) % 7
        if (
            candidate.minute in minute_values
            and candidate.hour in hour_values
            and candidate.day in day_values
            and candidate.month in month_values
            and cron_weekday in weekday_values
        ):
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError(f"unable to resolve next wake for cron expression: {schedule.cron_expr}")


def build_schedule_wake_payload(
    schedule: WakeSchedule,
    *,
    wake_at: datetime | None = None,
    wake_reason: str | None = None,
    wake_priority: str | None = None,
    wake_context: dict[str, Any] | None = None,
) -> dict:
    """Build a Heart wake payload from one schedule declaration."""
    resolved_wake_at = wake_at or get_next_wake(schedule)
    merged_wake_context = {
        "skill_name": schedule.skill_name,
        "cadence_config": dict(schedule.cadence_config),
        **dict(wake_context or {}),
    }
    return gate_contract.build_wake_payload(
        wake_at=resolved_wake_at.isoformat(),
        wake_source="cron",
        wake_profile=schedule.wake_profile,
        wake_reason=wake_reason or f"scheduled:{schedule.skill_name}",
        wake_priority=wake_priority,
        wake_context=merged_wake_context,
    )


def _load_config_payload(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"schedule config not found: {path}")
    if path.suffix.lower() == ".toml":
        payload = tomllib.loads(path.read_text(encoding="utf-8"))
    elif path.suffix.lower() in {".yaml", ".yml"}:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    else:
        raise ValueError(f"unsupported schedule config format: {path.suffix}")
    if not isinstance(payload, dict):
        raise ValueError("schedule config payload must be a mapping")
    return dict(payload)


def _extract_schedule_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    heart_section = payload.get("heart")
    if isinstance(heart_section, dict) and isinstance(heart_section.get("schedules"), list):
        return list(heart_section.get("schedules") or [])
    schedules = payload.get("schedules")
    if isinstance(schedules, list):
        return list(schedules or [])
    return []


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _ceil_to_next_minute(value: datetime) -> datetime:
    if value.second == 0 and value.microsecond == 0:
        return value + timedelta(minutes=1)
    return value.replace(second=0, microsecond=0) + timedelta(minutes=1)


def _parse_cron_expr(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    parts = str(expr or "").strip().split()
    if len(parts) != 5:
        raise ValueError(f"cron expression must have 5 fields: {expr}")
    minute_expr, hour_expr, day_expr, month_expr, weekday_expr = parts
    return (
        _parse_cron_field(minute_expr, minimum=0, maximum=59),
        _parse_cron_field(hour_expr, minimum=0, maximum=23),
        _parse_cron_field(day_expr, minimum=1, maximum=31),
        _parse_cron_field(month_expr, minimum=1, maximum=12),
        _parse_cron_field(weekday_expr, minimum=0, maximum=7, normalize_weekday=True),
    )


def _parse_cron_field(
    field: str,
    *,
    minimum: int,
    maximum: int,
    normalize_weekday: bool = False,
) -> set[int]:
    normalized_field = str(field or "").strip()
    if not normalized_field:
        raise ValueError("cron field cannot be empty")

    values: set[int] = set()
    for token in normalized_field.split(","):
        values.update(
            _expand_cron_token(
                token.strip(),
                minimum=minimum,
                maximum=maximum,
                normalize_weekday=normalize_weekday,
            )
        )
    return values


def _expand_cron_token(
    token: str,
    *,
    minimum: int,
    maximum: int,
    normalize_weekday: bool,
) -> set[int]:
    if token == "*":
        return {_normalize_cron_value(value, normalize_weekday=normalize_weekday) for value in range(minimum, maximum + 1)}

    step = 1
    base = token
    if "/" in token:
        base, step_text = token.split("/", 1)
        step = int(step_text)
        if step <= 0:
            raise ValueError(f"cron step must be positive: {token}")

    if base == "*":
        start = minimum
        end = maximum
    elif "-" in base:
        start_text, end_text = base.split("-", 1)
        start = int(start_text)
        end = int(end_text)
    else:
        value = int(base)
        if not (minimum <= value <= maximum):
            raise ValueError(f"cron value out of range: {token}")
        return {_normalize_cron_value(value, normalize_weekday=normalize_weekday)}

    if start > end:
        raise ValueError(f"invalid cron range: {token}")
    if start < minimum or end > maximum:
        raise ValueError(f"cron range out of bounds: {token}")
    return {
        _normalize_cron_value(value, normalize_weekday=normalize_weekday)
        for value in range(start, end + 1, step)
    }


def _normalize_cron_value(value: int, *, normalize_weekday: bool) -> int:
    if normalize_weekday and value == 7:
        return 0
    return value


def cron_matches_now(schedule: WakeSchedule, *, now: datetime | None = None) -> bool:
    """判断当前分钟是否精确匹配 cron 表达式。

    用于外部定时器（如系统 cron 每分钟调用）判断"此刻应该触发吗"。
    """
    current = _normalize_now(now).replace(second=0, microsecond=0)
    minute_values, hour_values, day_values, month_values, weekday_values = _parse_cron_expr(schedule.cron_expr)
    cron_weekday = (current.weekday() + 1) % 7
    return (
        current.minute in minute_values
        and current.hour in hour_values
        and current.day in day_values
        and current.month in month_values
        and cron_weekday in weekday_values
    )


__all__ = [
    "WakeSchedule",
    "build_schedule_wake_payload",
    "cron_matches_now",
    "get_next_wake",
    "list_active_schedules",
    "load_schedules",
]
