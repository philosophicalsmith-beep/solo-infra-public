"""LifeLog 习惯追踪的确定性存储层。"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from math import ceil
from pathlib import Path
import sqlite3
from uuid import uuid4

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


LIFELOG_SCHEMA_NAME = "services.lifelog.habits"
LIFELOG_SCHEMA_VERSION = 1
HABIT_FREQUENCIES = ("daily", "weekly")
HABIT_STATUSES = ("active", "paused", "archived")


def init_lifelog_tables(db_path: str) -> None:
    """初始化 LifeLog 所需的数据表。"""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, LIFELOG_SCHEMA_NAME, LIFELOG_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lifelog_habits (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                frequency TEXT NOT NULL DEFAULT 'daily',
                target_count INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'active',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                archived_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_lifelog_habits_name
            ON lifelog_habits(name)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_lifelog_habits_status_frequency
            ON lifelog_habits(status, frequency, updated_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lifelog_habit_logs (
                id TEXT PRIMARY KEY,
                habit_id TEXT NOT NULL,
                log_date TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_lifelog_habit_logs_habit_date
            ON lifelog_habit_logs(habit_id, log_date)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_lifelog_habit_logs_date
            ON lifelog_habit_logs(log_date, updated_at DESC)
            """
        )
        record_schema_version(conn, LIFELOG_SCHEMA_NAME, LIFELOG_SCHEMA_VERSION)
        conn.commit()


def create_habit(
    db_path: str,
    *,
    name: str,
    frequency: str = "daily",
    target_count: int = 1,
    status: str = "active",
    notes: str = "",
    now: datetime | None = None,
) -> dict:
    """创建一个习惯；若同名习惯已存在则直接返回已有记录。"""
    init_lifelog_tables(db_path)
    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("name 不能为空")

    normalized_frequency = _normalize_choice(frequency, HABIT_FREQUENCIES, default="daily")
    normalized_status = _normalize_choice(status, HABIT_STATUSES, default="active")
    normalized_target_count = max(int(target_count or 1), 1)
    current = _normalize_datetime(now)

    existing = _find_habit_by_name(db_path, normalized_name)
    if existing is not None:
        return existing

    habit_id = str(uuid4())
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO lifelog_habits (
                id, name, frequency, target_count, status, notes, created_at, updated_at, archived_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '')
            """,
            (
                habit_id,
                normalized_name,
                normalized_frequency,
                normalized_target_count,
                normalized_status,
                str(notes or "").strip(),
                current,
                current,
            ),
        )
        conn.commit()
    return get_habit(db_path, habit_id)


def get_habit(db_path: str, habit_id: str, *, now: datetime | None = None) -> dict:
    """读取单个习惯。"""
    init_lifelog_tables(db_path)
    normalized_habit_id = str(habit_id or "").strip()
    if not normalized_habit_id:
        raise ValueError("habit_id 不能为空")

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id,
                name,
                frequency,
                target_count,
                status,
                notes,
                created_at,
                updated_at,
                archived_at
            FROM lifelog_habits
            WHERE id = ?
            """,
            (normalized_habit_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"habit_id 不存在: {normalized_habit_id}")
        return _build_habit_snapshot(conn, row, now=now)


def list_habits(
    db_path: str,
    *,
    status: str = "active",
    limit: int = 20,
    now: datetime | None = None,
) -> list[dict]:
    """列出习惯，并附带当前连续天数与本周打卡概览。"""
    init_lifelog_tables(db_path)
    current = _resolve_datetime(now)
    normalized_status = str(status or "active").strip().lower() or "active"
    normalized_limit = max(int(limit or 20), 1)
    where_sql = ""
    parameters: list[object] = []
    if normalized_status != "all":
        where_sql = "WHERE status = ?"
        parameters.append(_normalize_choice(normalized_status, HABIT_STATUSES, default="active"))
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id,
                name,
                frequency,
                target_count,
                status,
                notes,
                created_at,
                updated_at,
                archived_at
            FROM lifelog_habits
            {where_sql}
            ORDER BY
                CASE status
                    WHEN 'active' THEN 0
                    WHEN 'paused' THEN 1
                    ELSE 2
                END,
                name ASC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
        return [_build_habit_snapshot(conn, row, now=current) for row in rows]


def check_in_habit(
    db_path: str,
    *,
    habit_id: str = "",
    habit_name: str = "",
    quantity: int = 1,
    note: str = "",
    checkin_date: date | datetime | str | None = None,
    now: datetime | None = None,
) -> dict:
    """为某个习惯打卡；同一天重复打卡时会累加数量。"""
    init_lifelog_tables(db_path)
    normalized_quantity = max(int(quantity or 1), 1)
    resolved_habit = _resolve_habit(db_path, habit_id=habit_id, habit_name=habit_name, now=now)
    if resolved_habit["status"] != "active":
        raise ValueError(f"habit 当前不可打卡: {resolved_habit['status']}")

    current = _resolve_datetime(now)
    normalized_log_date = _normalize_log_date(checkin_date, current)
    updated_at = current.replace(microsecond=0).isoformat()
    existing = _get_habit_log(db_path, resolved_habit["id"], normalized_log_date)
    effective_note = str(note or "").strip()

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        if existing is None:
            conn.execute(
                """
                INSERT INTO lifelog_habit_logs (
                    id, habit_id, log_date, quantity, note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    resolved_habit["id"],
                    normalized_log_date,
                    normalized_quantity,
                    effective_note,
                    updated_at,
                    updated_at,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE lifelog_habit_logs
                SET
                    quantity = quantity + ?,
                    note = CASE
                        WHEN ? != '' THEN ?
                        ELSE note
                    END,
                    updated_at = ?
                WHERE habit_id = ? AND log_date = ?
                """,
                (
                    normalized_quantity,
                    effective_note,
                    effective_note,
                    updated_at,
                    resolved_habit["id"],
                    normalized_log_date,
                ),
            )
        conn.execute(
            """
            UPDATE lifelog_habits
            SET updated_at = ?
            WHERE id = ?
            """,
            (updated_at, resolved_habit["id"]),
        )
        conn.commit()

    log = _get_habit_log(db_path, resolved_habit["id"], normalized_log_date)
    refreshed = get_habit(db_path, resolved_habit["id"], now=current)
    completed_for_period = int(log["quantity"] or 0) >= int(refreshed["target_count"] or 1)
    return {
        "habit": refreshed,
        "log": log,
        "completed_for_period": completed_for_period,
    }


def update_habit(
    db_path: str,
    *,
    habit_id: str = "",
    habit_name: str = "",
    name: str | None = None,
    frequency: str | None = None,
    target_count: int | None = None,
    notes: str | None = None,
    status: str | None = None,
    now: datetime | None = None,
) -> dict:
    """更新 habit 元信息与状态。"""
    init_lifelog_tables(db_path)
    current = _resolve_datetime(now)
    resolved_habit = _resolve_habit(db_path, habit_id=habit_id, habit_name=habit_name, now=current)
    next_name = str(name if name is not None else resolved_habit["name"]).strip()
    if not next_name:
        raise ValueError("name 不能为空")
    existing_same_name = _find_habit_by_name(db_path, next_name, now=current)
    if existing_same_name is not None and existing_same_name["id"] != resolved_habit["id"]:
        raise ValueError(f"habit name 已存在: {next_name}")

    next_frequency = (
        _normalize_choice(frequency, HABIT_FREQUENCIES, default=resolved_habit["frequency"])
        if frequency is not None
        else resolved_habit["frequency"]
    )
    next_target_count = max(int(target_count if target_count is not None else resolved_habit["target_count"]), 1)
    next_notes = str(notes if notes is not None else resolved_habit["notes"]).strip()
    next_status = (
        _normalize_choice(status, HABIT_STATUSES, default=resolved_habit["status"])
        if status is not None
        else resolved_habit["status"]
    )
    archived_at = resolved_habit["archived_at"]
    if next_status == "archived":
        archived_at = current.isoformat()
    elif next_status in {"active", "paused"}:
        archived_at = ""

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            UPDATE lifelog_habits
            SET
                name = ?,
                frequency = ?,
                target_count = ?,
                notes = ?,
                status = ?,
                archived_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                next_name,
                next_frequency,
                next_target_count,
                next_notes,
                next_status,
                archived_at,
                current.isoformat(),
                resolved_habit["id"],
            ),
        )
        conn.commit()
    return get_habit(db_path, resolved_habit["id"], now=current)


def list_habit_logs(
    db_path: str,
    *,
    habit_id: str = "",
    habit_name: str = "",
    limit: int = 30,
) -> list[dict]:
    """列出某个 habit 的打卡记录。"""
    init_lifelog_tables(db_path)
    resolved_habit = _resolve_habit(db_path, habit_id=habit_id, habit_name=habit_name)
    normalized_limit = max(int(limit or 30), 1)
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, habit_id, log_date, quantity, note, created_at, updated_at
            FROM lifelog_habit_logs
            WHERE habit_id = ?
            ORDER BY log_date DESC, updated_at DESC
            LIMIT ?
            """,
            (resolved_habit["id"], normalized_limit),
        ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "habit_id": str(row["habit_id"]),
            "log_date": str(row["log_date"]),
            "quantity": int(row["quantity"] or 0),
            "note": str(row["note"] or ""),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }
        for row in rows
    ]


def summarize_weekly_habits(
    db_path: str,
    *,
    since_days: int = 7,
    now: datetime | None = None,
    limit: int = 10,
) -> dict:
    """汇总本周习惯打卡情况。"""
    current = _resolve_datetime(now)
    normalized_days = max(int(since_days or 7), 1)
    window_start = current.date() - timedelta(days=normalized_days - 1)
    return summarize_habits_window(
        db_path,
        start_date=window_start,
        end_date=current.date(),
        now=current,
        limit=limit,
    )


def summarize_habits_window(
    db_path: str,
    *,
    start_date: date | datetime | str,
    end_date: date | datetime | str,
    now: datetime | None = None,
    limit: int = 10,
) -> dict:
    """汇总任意时间窗口内的习惯完成情况。"""
    init_lifelog_tables(db_path)
    current = _resolve_datetime(now)
    normalized_limit = max(int(limit or 10), 1)
    window_start = _coerce_date(start_date)
    window_end = _coerce_date(end_date)
    if window_end < window_start:
        raise ValueError("end_date 不能早于 start_date")

    habits = list_habits(db_path, status="active", limit=max(normalized_limit * 5, 20), now=current)

    items: list[dict] = []
    total_checkins = 0
    completion_ratio_total = 0.0
    best_streak_days = 0

    for habit in habits:
        actual_quantity = _sum_habit_quantity_in_window(
            db_path,
            habit_id=habit["id"],
            start_date=window_start,
            end_date=window_end,
        )
        expected_quantity = _expected_quantity_for_window(habit, window_start=window_start, end_date=window_end)
        completion_ratio = min(actual_quantity / expected_quantity, 1.0) if expected_quantity > 0 else 0.0
        best_streak_days = max(best_streak_days, int(habit["current_streak"] or 0))
        total_checkins += actual_quantity
        completion_ratio_total += completion_ratio
        items.append(
            {
                "habit_id": habit["id"],
                "name": habit["name"],
                "frequency": habit["frequency"],
                "target_count": habit["target_count"],
                "actual_quantity": actual_quantity,
                "expected_quantity": expected_quantity,
                "completion_ratio": round(completion_ratio, 3),
                "current_streak": habit["current_streak"],
                "checked_current_period": habit["checked_current_period"],
            }
        )

    items.sort(
        key=lambda item: (
            -float(item["completion_ratio"]),
            -int(item["current_streak"]),
            item["name"],
        )
    )
    completion_rate = round(completion_ratio_total / len(habits), 3) if habits else 0.0
    return {
        "available": True,
        "window": {
            "start_date": window_start.isoformat(),
            "end_date": window_end.isoformat(),
        },
        "summary": {
            "active_habit_count": len(habits),
            "total_checkins": total_checkins,
            "completion_rate": completion_rate,
            "best_streak_days": best_streak_days,
            "checked_habit_count": sum(1 for item in items if int(item["actual_quantity"]) > 0),
        },
        "items": items[:normalized_limit],
    }


def _build_habit_snapshot(conn: sqlite3.Connection, row: sqlite3.Row, *, now: datetime | None = None) -> dict:
    current = _resolve_datetime(now)
    habit = {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "frequency": str(row["frequency"]),
        "target_count": int(row["target_count"] or 1),
        "status": str(row["status"]),
        "notes": str(row["notes"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "archived_at": str(row["archived_at"] or ""),
    }
    log_rows = conn.execute(
        """
        SELECT log_date, quantity
        FROM lifelog_habit_logs
        WHERE habit_id = ?
        ORDER BY log_date DESC
        """,
        (habit["id"],),
    ).fetchall()
    quantity_by_date = {str(item[0]): int(item[1] or 0) for item in log_rows}
    habit["checked_today"] = quantity_by_date.get(current.date().isoformat(), 0) > 0
    habit["checked_current_period"] = _checked_current_period(
        frequency=habit["frequency"],
        quantity_by_date=quantity_by_date,
        as_of=current.date(),
    )
    habit["current_streak"] = _compute_streak(
        frequency=habit["frequency"],
        target_count=habit["target_count"],
        quantity_by_date=quantity_by_date,
        as_of=current.date(),
    )
    habit["weekly_checkins"] = sum(
        quantity
        for log_date, quantity in quantity_by_date.items()
        if _parse_iso_date(log_date) >= current.date() - timedelta(days=6)
    )
    habit["last_checkin_at"] = next(iter(quantity_by_date), "") if quantity_by_date else ""
    return habit


def _resolve_habit(
    db_path: str,
    *,
    habit_id: str,
    habit_name: str,
    now: datetime | None = None,
) -> dict:
    normalized_habit_id = str(habit_id or "").strip()
    normalized_habit_name = str(habit_name or "").strip()
    if normalized_habit_id:
        return get_habit(db_path, normalized_habit_id, now=now)
    if normalized_habit_name:
        resolved = _find_habit_by_name(db_path, normalized_habit_name, now=now)
        if resolved is None:
            raise ValueError(f"habit_name 不存在: {normalized_habit_name}")
        return resolved
    raise ValueError("habit_id 或 habit_name 至少提供一个")


def _find_habit_by_name(db_path: str, name: str, *, now: datetime | None = None) -> dict | None:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id,
                name,
                frequency,
                target_count,
                status,
                notes,
                created_at,
                updated_at,
                archived_at
            FROM lifelog_habits
            WHERE name = ?
            """,
            (name,),
        ).fetchone()
        if row is None:
            return None
        return _build_habit_snapshot(conn, row, now=now)


def _get_habit_log(db_path: str, habit_id: str, log_date: str) -> dict | None:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, habit_id, log_date, quantity, note, created_at, updated_at
            FROM lifelog_habit_logs
            WHERE habit_id = ? AND log_date = ?
            """,
            (habit_id, log_date),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": str(row["id"]),
        "habit_id": str(row["habit_id"]),
        "log_date": str(row["log_date"]),
        "quantity": int(row["quantity"] or 0),
        "note": str(row["note"] or ""),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _sum_habit_quantity_in_window(
    db_path: str,
    *,
    habit_id: str,
    start_date: date,
    end_date: date,
) -> int:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(quantity), 0)
            FROM lifelog_habit_logs
            WHERE habit_id = ? AND log_date BETWEEN ? AND ?
            """,
            (habit_id, start_date.isoformat(), end_date.isoformat()),
        ).fetchone()
    return int((row or [0])[0] or 0)


def _expected_quantity_for_window(habit: dict, *, window_start: date, end_date: date) -> int:
    created_date = _parse_datetime(habit["created_at"]).date()
    effective_start = max(window_start, created_date)
    if effective_start > end_date:
        return 0
    active_days = (end_date - effective_start).days + 1
    if habit["frequency"] == "weekly":
        return max(ceil(active_days / 7), 1) * int(habit["target_count"])
    return active_days * int(habit["target_count"])


def _checked_current_period(*, frequency: str, quantity_by_date: dict[str, int], as_of: date) -> bool:
    if frequency == "weekly":
        current_week = as_of.isocalendar()[:2]
        return any(_parse_iso_date(item).isocalendar()[:2] == current_week for item in quantity_by_date)
    return quantity_by_date.get(as_of.isoformat(), 0) > 0


def _compute_streak(*, frequency: str, target_count: int, quantity_by_date: dict[str, int], as_of: date) -> int:
    if not quantity_by_date:
        return 0
    if frequency == "weekly":
        weekly_totals: dict[tuple[int, int], int] = defaultdict(int)
        for log_date, quantity in quantity_by_date.items():
            iso = _parse_iso_date(log_date).isocalendar()
            weekly_totals[(iso.year, iso.week)] += int(quantity or 0)
        current_week = (as_of.isocalendar().year, as_of.isocalendar().week)
        cursor = current_week if weekly_totals.get(current_week, 0) >= target_count else _previous_iso_week(*current_week)
        streak = 0
        while weekly_totals.get(cursor, 0) >= target_count:
            streak += 1
            cursor = _previous_iso_week(*cursor)
        return streak

    cursor = as_of if quantity_by_date.get(as_of.isoformat(), 0) >= target_count else as_of - timedelta(days=1)
    streak = 0
    while quantity_by_date.get(cursor.isoformat(), 0) >= target_count:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _previous_iso_week(year: int, week: int) -> tuple[int, int]:
    first_day = date.fromisocalendar(year, week, 1) - timedelta(days=7)
    iso = first_day.isocalendar()
    return (iso.year, iso.week)


def _normalize_choice(value: str, choices: tuple[str, ...], *, default: str) -> str:
    normalized = str(value or default).strip().lower() or default
    if normalized not in choices:
        raise ValueError(f"invalid choice: {value}")
    return normalized


def _normalize_datetime(value: datetime | None) -> str:
    return _resolve_datetime(value).replace(microsecond=0).isoformat()


def _resolve_datetime(value: datetime | None) -> datetime:
    return (value or datetime.now().astimezone()).replace(microsecond=0)


def _normalize_log_date(value: date | datetime | str | None, current: datetime) -> str:
    if value is None:
        return current.date().isoformat()
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not text:
        return current.date().isoformat()
    return date.fromisoformat(text).isoformat()


def _coerce_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value or "").strip())


def _parse_datetime(value: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime(1970, 1, 1)
    return datetime.fromisoformat(text)


def _parse_iso_date(value: str) -> date:
    return date.fromisoformat(str(value or "").strip())
