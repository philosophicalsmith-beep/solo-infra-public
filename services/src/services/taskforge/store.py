"""Deterministic task storage for TaskForge MVP.

[V4.5 Preserve]
- This file is the TaskForge business kernel state store.
- Spine seam notes: quota policy belongs to spine.quota_registry; approval protocol belongs to spine.approval_protocol.
- Do not duplicate TaskForge state semantics in CLI/runtime/control-plane shells.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from uuid import uuid4

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)


TASK_STATUSES = ("pending", "in_progress", "done", "cancelled")
TASK_PRIORITIES = ("P0", "P1", "P2", "P3")
PROJECT_STATUSES = ("active", "paused", "done", "archived")
TASK_AGENT_SKILLS = ("task-create", "task-review", "project-review", "task-execute")
INBOX_STATUSES = ("new", "accepted", "rejected")
DEFAULT_DAILY_BUDGET_MINUTES = 480  # 8小时工作日预算
DEFAULT_FOCUS_BUDGET = {
    "max_commitments": 5,
    "max_in_progress": 2,
    "max_new_starts": 2,
}
TASKFORGE_SCHEMA_NAME = "services.taskforge.store"
TASKFORGE_SCHEMA_VERSION = 1
TASKFORGE_REQUIRED_SCHEMA: dict[str, set[str]] = {
    "tasks": {
        "id",
        "title",
        "description",
        "status",
        "priority",
        "project_id",
        "parent_task_id",
        "inbox_item_id",
        "due_date",
        "source_type",
        "source_ref",
        "dedupe_key",
        "progress_note",
        "blocked_reason",
        "recurrence_rule",
        "recurrence_anchor_date",
        "recurrence_next_date",
        "recurrence_source_task_id",
        "created_at",
        "first_seen_at",
        "last_seen_at",
        "updated_at",
        "started_at",
        "completed_at",
        "tags",
        "estimated_minutes",
        "snooze_until",
    },
    "projects": {
        "id",
        "name",
        "description",
        "status",
        "priority",
        "target_date",
        "owner",
        "milestone",
        "weekly_goal",
        "next_action",
        "blocked_reason",
        "created_at",
        "updated_at",
    },
    "task_inbox_items": {
        "id",
        "title",
        "description",
        "priority",
        "source_type",
        "source_ref",
        "dedupe_key",
        "project_hint",
        "policy_action",
        "policy_reason",
        "recommended_project_id",
        "similarity_key",
        "merge_count",
        "urgency_score",
        "status",
        "accepted_task_id",
        "first_seen_at",
        "last_seen_at",
        "triaged_at",
        "created_at",
        "updated_at",
    },
    "task_events": {"id", "task_id", "event_type", "payload_json", "created_at"},
    "task_dependencies": {"task_id", "depends_on_task_id", "created_at"},
    "task_runs": {
        "run_id",
        "run_type",
        "trigger_source",
        "skill_name",
        "status",
        "summary_json",
        "created_at",
    },
    "task_run_items": {"run_id", "item_type", "item_id", "created_at"},
    "task_commitments": {
        "id",
        "scope",
        "period_key",
        "commitment_type",
        "task_id",
        "project_id",
        "status",
        "source_run_id",
        "note",
        "created_at",
        "updated_at",
    },
}
TASK_SELECT_SQL = """
    id,
    title,
    description,
    status,
    priority,
    project_id,
    parent_task_id,
    inbox_item_id,
    due_date,
    source_type,
    source_ref,
    dedupe_key,
    progress_note,
    blocked_reason,
    recurrence_rule,
    recurrence_anchor_date,
    recurrence_next_date,
    recurrence_source_task_id,
    created_at,
    first_seen_at,
    last_seen_at,
    updated_at,
    started_at,
    completed_at,
    tags,
    estimated_minutes,
    snooze_until
"""


def init_task_tables(db_path: str) -> None:
    """Initialize TaskForge tables in the shared fact database."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with sqlite3.connect(path) as conn:
            ensure_schema_versions_table(conn)
            assert_supported_schema_version(conn, TASKFORGE_SCHEMA_NAME, TASKFORGE_SCHEMA_VERSION)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    priority TEXT NOT NULL DEFAULT 'P2',
                    project_id TEXT DEFAULT '',
                    parent_task_id TEXT DEFAULT '',
                    inbox_item_id TEXT DEFAULT '',
                    due_date TEXT DEFAULT '',
                    source_type TEXT DEFAULT 'manual',
                    source_ref TEXT DEFAULT '',
                    dedupe_key TEXT DEFAULT '',
                    progress_note TEXT DEFAULT '',
                    blocked_reason TEXT DEFAULT '',
                    recurrence_rule TEXT DEFAULT '',
                    recurrence_anchor_date TEXT DEFAULT '',
                    recurrence_next_date TEXT DEFAULT '',
                    recurrence_source_task_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT DEFAULT '',
                    completed_at TEXT DEFAULT ''
                )
            """)
            ensure_table_column(conn, "tasks", "dedupe_key", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "progress_note", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "first_seen_at", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "last_seen_at", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "started_at", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "parent_task_id", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "inbox_item_id", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "blocked_reason", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "recurrence_rule", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "recurrence_anchor_date", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "recurrence_next_date", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "recurrence_source_task_id", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "tags", "TEXT DEFAULT ''")
            ensure_table_column(conn, "tasks", "estimated_minutes", "INTEGER DEFAULT 0")
            ensure_table_column(conn, "tasks", "snooze_until", "TEXT DEFAULT ''")
            conn.execute(
                """
                UPDATE tasks
                SET
                    first_seen_at = CASE
                        WHEN COALESCE(first_seen_at, '') = '' THEN created_at
                        ELSE first_seen_at
                    END,
                    last_seen_at = CASE
                        WHEN COALESCE(last_seen_at, '') = '' THEN updated_at
                        ELSE last_seen_at
                    END
                """
            )
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_status_due_priority
                ON tasks(status, due_date, priority, created_at)
            """)
            conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_dedupe_key
                ON tasks(dedupe_key)
                WHERE dedupe_key != ''
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_recurrence_next_date
                ON tasks(recurrence_next_date)
                WHERE recurrence_next_date != ''
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    priority TEXT NOT NULL DEFAULT 'P2',
                    target_date TEXT DEFAULT '',
                    owner TEXT DEFAULT '',
                    milestone TEXT DEFAULT '',
                    weekly_goal TEXT DEFAULT '',
                    next_action TEXT DEFAULT '',
                    blocked_reason TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            ensure_table_column(conn, "projects", "priority", "TEXT NOT NULL DEFAULT 'P2'")
            ensure_table_column(conn, "projects", "target_date", "TEXT DEFAULT ''")
            ensure_table_column(conn, "projects", "owner", "TEXT DEFAULT ''")
            ensure_table_column(conn, "projects", "milestone", "TEXT DEFAULT ''")
            ensure_table_column(conn, "projects", "weekly_goal", "TEXT DEFAULT ''")
            ensure_table_column(conn, "projects", "next_action", "TEXT DEFAULT ''")
            ensure_table_column(conn, "projects", "blocked_reason", "TEXT DEFAULT ''")
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_projects_status_created
                ON projects(status, created_at)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_inbox_items (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'P2',
                    source_type TEXT DEFAULT 'manual',
                    source_ref TEXT DEFAULT '',
                    dedupe_key TEXT DEFAULT '',
                    project_hint TEXT DEFAULT '',
                    policy_action TEXT DEFAULT 'hold',
                    policy_reason TEXT DEFAULT '',
                    recommended_project_id TEXT DEFAULT '',
                    similarity_key TEXT DEFAULT '',
                    merge_count INTEGER NOT NULL DEFAULT 1,
                    urgency_score INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'new',
                    accepted_task_id TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    triaged_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_task_inbox_dedupe_key
                ON task_inbox_items(dedupe_key)
                WHERE dedupe_key != ''
            """)
            ensure_table_column(conn, "task_inbox_items", "policy_action", "TEXT DEFAULT 'hold'")
            ensure_table_column(conn, "task_inbox_items", "policy_reason", "TEXT DEFAULT ''")
            ensure_table_column(conn, "task_inbox_items", "recommended_project_id", "TEXT DEFAULT ''")
            ensure_table_column(conn, "task_inbox_items", "similarity_key", "TEXT DEFAULT ''")
            ensure_table_column(conn, "task_inbox_items", "merge_count", "INTEGER NOT NULL DEFAULT 1")
            ensure_table_column(conn, "task_inbox_items", "urgency_score", "INTEGER NOT NULL DEFAULT 0")
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_inbox_status_priority
                ON task_inbox_items(status, priority, created_at)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_inbox_similarity_key
                ON task_inbox_items(similarity_key)
                WHERE similarity_key != ''
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_events (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_events_task_created
                ON task_events(task_id, created_at DESC)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_dependencies (
                    task_id TEXT NOT NULL,
                    depends_on_task_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (task_id, depends_on_task_id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_dependencies_depends_on
                ON task_dependencies(depends_on_task_id, created_at DESC)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_runs (
                    run_id TEXT PRIMARY KEY,
                    run_type TEXT NOT NULL,
                    trigger_source TEXT NOT NULL,
                    skill_name TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    summary_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_run_items (
                    run_id TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, item_type, item_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS task_commitments (
                    id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    commitment_type TEXT NOT NULL,
                    task_id TEXT DEFAULT '',
                    project_id TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'committed',
                    source_run_id TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_task_commitments_scope_period_task
                ON task_commitments(scope, period_key, commitment_type, task_id)
                WHERE task_id != ''
            """)
            record_schema_version(conn, TASKFORGE_SCHEMA_NAME, TASKFORGE_SCHEMA_VERSION)
            conn.commit()
    except sqlite3.OperationalError as exc:
        if "readonly" not in str(exc).lower():
            raise
        _assert_task_schema_available_for_readonly(path)


def _assert_task_schema_available_for_readonly(path: Path) -> None:
    """Allow read-only TaskForge surfaces when the schema already exists."""
    uri = f"file:{path.expanduser()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as conn:
            assert_supported_schema_version(conn, TASKFORGE_SCHEMA_NAME, TASKFORGE_SCHEMA_VERSION)
            for table_name, required_columns in TASKFORGE_REQUIRED_SCHEMA.items():
                rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
                if not rows:
                    raise RuntimeError(f"只读 TaskForge 数据库缺少表：{table_name}")
                existing_columns = {str(row[1]) for row in rows}
                missing_columns = sorted(required_columns - existing_columns)
                if missing_columns:
                    raise RuntimeError(
                        f"只读 TaskForge 数据库缺少字段：{table_name}.{', '.join(missing_columns)}"
                    )
    except sqlite3.Error as exc:
        raise RuntimeError(f"只读 TaskForge 数据库缺少可用 schema，无法执行 read surface：{path}") from exc


def create_task(
    db_path: str,
    *,
    title: str,
    description: str = "",
    status: str = "pending",
    priority: str = "P2",
    project_id: str = "",
    parent_task_id: str = "",
    inbox_item_id: str = "",
    due_date: str | None = None,
    source_type: str = "manual",
    source_ref: str = "",
    dedupe_key: str = "",
    blocked_reason: str = "",
    recurrence_rule: str = "",
    recurrence_anchor_date: str | None = None,
    recurrence_source_task_id: str = "",
    tags: str = "",
    estimated_minutes: int = 0,
    snooze_until: str = "",
    task_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Persist a task and return the stored row."""
    normalized_title = str(title or "").strip()
    if not normalized_title:
        raise ValueError("任务标题不能为空")

    normalized_status = _normalize_status(status)
    normalized_priority = _normalize_priority(priority)
    normalized_due_date = _normalize_due_date(due_date)
    current_time = _normalize_timestamp(now)
    normalized_dedupe_key = _normalize_dedupe_key(dedupe_key)
    normalized_blocked_reason = str(blocked_reason or "").strip()
    normalized_recurrence_rule = _normalize_recurrence_rule(recurrence_rule)
    normalized_recurrence_anchor_date = _resolve_recurrence_anchor_date(
        recurrence_anchor_date,
        due_date=normalized_due_date,
        now=now,
    )
    normalized_recurrence_next_date = _derive_recurrence_next_date(
        normalized_recurrence_rule,
        anchor_date=normalized_recurrence_anchor_date,
    )
    # 标签/预估/暂缓 标准化
    normalized_tags = ",".join(t.strip() for t in str(tags or "").split(",") if t.strip())
    normalized_estimated_minutes = max(int(estimated_minutes or 0), 0)
    normalized_snooze_until = str(snooze_until or "").strip()

    init_task_tables(db_path)
    if normalized_dedupe_key:
        existing = find_task_by_dedupe_key(db_path, normalized_dedupe_key)
        if existing is not None:
            return refresh_task(
                db_path,
                existing["id"],
                title=normalized_title,
                description=str(description or "").strip(),
                priority=normalized_priority,
                due_date=normalized_due_date,
                project_id=str(project_id or "").strip(),
                source_type=str(source_type or "manual").strip() or "manual",
                source_ref=str(source_ref or "").strip(),
                progress_note="",
                blocked_reason=normalized_blocked_reason,
                tags=normalized_tags,
                estimated_minutes=normalized_estimated_minutes,
                snooze_until=normalized_snooze_until,
                now=now,
            )

    resolved_task_id = str(task_id or _build_task_id(current_time))
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO tasks (
                id,
                title,
                description,
                status,
                priority,
                project_id,
                parent_task_id,
                inbox_item_id,
                due_date,
                source_type,
                source_ref,
                dedupe_key,
                progress_note,
                blocked_reason,
                recurrence_rule,
                recurrence_anchor_date,
                recurrence_next_date,
                recurrence_source_task_id,
                tags,
                estimated_minutes,
                snooze_until,
                created_at,
                first_seen_at,
                last_seen_at,
                updated_at,
                started_at,
                completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resolved_task_id,
                normalized_title,
                str(description or "").strip(),
                normalized_status,
                normalized_priority,
                str(project_id or "").strip(),
                str(parent_task_id or "").strip(),
                str(inbox_item_id or "").strip(),
                normalized_due_date,
                str(source_type or "manual").strip() or "manual",
                str(source_ref or "").strip(),
                normalized_dedupe_key,
                "",
                normalized_blocked_reason,
                normalized_recurrence_rule,
                normalized_recurrence_anchor_date,
                normalized_recurrence_next_date,
                str(recurrence_source_task_id or "").strip(),
                normalized_tags,
                normalized_estimated_minutes,
                normalized_snooze_until,
                current_time,
                current_time,
                current_time,
                current_time,
                current_time if normalized_status == "in_progress" else "",
                current_time if normalized_status == "done" else "",
            ),
        )
        conn.commit()
    stored = get_task(db_path, resolved_task_id)
    if stored is None:
        raise RuntimeError(f"任务创建后读取失败: {resolved_task_id}")
    append_task_event(
        db_path,
        task_id=resolved_task_id,
        event_type="task_created",
        payload={
            "status": normalized_status,
            "priority": normalized_priority,
            "project_id": str(project_id or "").strip(),
            "parent_task_id": str(parent_task_id or "").strip(),
            "inbox_item_id": str(inbox_item_id or "").strip(),
            "source_type": str(source_type or "manual").strip() or "manual",
            "blocked_reason": normalized_blocked_reason,
            "recurrence_rule": normalized_recurrence_rule,
            "recurrence_next_date": normalized_recurrence_next_date,
            "tags": normalized_tags,
            "estimated_minutes": normalized_estimated_minutes,
        },
        now=now,
    )
    return stored


def get_task(db_path: str, task_id: str) -> dict | None:
    """Load one task by ID."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                {task_columns}
            FROM tasks
            WHERE id = ?
            """.format(task_columns=TASK_SELECT_SQL),
            (task_id,),
        ).fetchone()
    return _row_to_task(row) if row else None


def list_tasks(
    db_path: str,
    *,
    status: str | None = None,
    limit: int = 20,
    include_done: bool = False,
    overdue_only: bool = False,
    project_id: str | None = None,
    parent_task_id: str | None = None,
    keyword: str | None = None,
    tag: str | None = None,
) -> list[dict]:
    """List tasks ordered by execution priority."""
    init_task_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []

    if status:
        clauses.append("status = ?")
        values.append(_normalize_status(status))
    elif not include_done:
        clauses.append("status NOT IN ('done', 'cancelled')")

    if overdue_only:
        clauses.append("COALESCE(due_date, '') <> ''")
        clauses.append("due_date < date('now')")
        clauses.append("status NOT IN ('done', 'cancelled')")
    if project_id:
        clauses.append("project_id = ?")
        values.append(str(project_id).strip())
    if parent_task_id:
        clauses.append("parent_task_id = ?")
        values.append(str(parent_task_id).strip())
    # 关键词搜索：匹配标题或描述
    if keyword:
        clauses.append("(title LIKE ? OR description LIKE ?)")
        pattern = f"%{keyword}%"
        values.extend([pattern, pattern])
    # 标签过滤：逗号分隔字段子串匹配
    if tag:
        clauses.append("(',' || tags || ',') LIKE ?")
        values.append(f"%,{tag.strip()},%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit), 1))
    order_sql = _build_order_sql(status)

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                {TASK_SELECT_SQL}
            FROM tasks
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ?
            """,
            values,
        ).fetchall()
    return [_row_to_task(row) for row in rows]


def summarize_tasks(db_path: str, *, due_soon_days: int = 3) -> dict:
    """Return lightweight counts for task review and reminders."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_count,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS in_progress_count,
                SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_count,
                SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_count,
                SUM(CASE WHEN status NOT IN ('done', 'cancelled') THEN 1 ELSE 0 END) AS open_count,
                SUM(CASE WHEN COALESCE(dedupe_key, '') != '' THEN 1 ELSE 0 END) AS deduped_task_count,
                SUM(CASE WHEN COALESCE(blocked_reason, '') != '' THEN 1 ELSE 0 END) AS blocked_count,
                SUM(CASE WHEN COALESCE(recurrence_rule, '') != '' AND status NOT IN ('done', 'cancelled') THEN 1 ELSE 0 END) AS recurring_open_count,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND COALESCE(due_date, '') <> ''
                         AND due_date < date('now')
                        THEN 1 ELSE 0
                    END
                ) AS overdue_count,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND due_date = date('now')
                        THEN 1 ELSE 0
                    END
                ) AS due_today_count,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND COALESCE(due_date, '') <> ''
                         AND due_date > date('now')
                         AND due_date <= date('now', ?)
                        THEN 1 ELSE 0
                    END
                ) AS due_soon_count,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND priority IN ('P0', 'P1')
                        THEN 1 ELSE 0
                    END
                ) AS high_priority_open_count
            FROM tasks
            """,
            (f"+{max(int(due_soon_days), 0)} days",),
        ).fetchone()
    assert row is not None
    return {
        "total_count": int(row["total_count"] or 0),
        "pending_count": int(row["pending_count"] or 0),
        "in_progress_count": int(row["in_progress_count"] or 0),
        "done_count": int(row["done_count"] or 0),
        "cancelled_count": int(row["cancelled_count"] or 0),
        "open_count": int(row["open_count"] or 0),
        "deduped_task_count": int(row["deduped_task_count"] or 0),
        "blocked_count": int(row["blocked_count"] or 0),
        "recurring_open_count": int(row["recurring_open_count"] or 0),
        "overdue_count": int(row["overdue_count"] or 0),
        "due_today_count": int(row["due_today_count"] or 0),
        "due_soon_count": int(row["due_soon_count"] or 0),
        "high_priority_open_count": int(row["high_priority_open_count"] or 0),
        "due_soon_days": max(int(due_soon_days), 0),
    }


def summarize_task_window(
    db_path: str,
    *,
    since_days: int,
    reference_now: datetime | None = None,
) -> dict:
    """Return time-windowed task aggregates (created/completed/cancelled within the window).

    This is the only kernel function that accepts a ``since_days`` parameter,
    because weekly/monthly reviews need created_at / completed_at cutoffs that
    ``summarize_tasks()`` (current-state only) does not support.
    """
    init_task_tables(db_path)
    resolved_now = (reference_now or datetime.now()).replace(microsecond=0)
    cutoff_at = (resolved_now - timedelta(days=max(int(since_days), 1))).isoformat(sep=" ")
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN datetime(created_at) >= datetime(?) THEN 1 ELSE 0 END) AS created_count,
                SUM(CASE WHEN COALESCE(completed_at, '') <> '' AND datetime(completed_at) >= datetime(?) THEN 1 ELSE 0 END) AS completed_count,
                SUM(
                    CASE
                        WHEN status = 'cancelled'
                         AND datetime(updated_at) >= datetime(?)
                        THEN 1 ELSE 0
                    END
                ) AS cancelled_count,
                SUM(CASE WHEN source_type = 'briefing' THEN 1 ELSE 0 END) AS briefing_task_count,
                SUM(CASE WHEN source_type = 'briefing' AND status = 'done' THEN 1 ELSE 0 END) AS briefing_done_count
            FROM tasks
            """,
            (cutoff_at, cutoff_at, cutoff_at),
        ).fetchone()
    assert row is not None
    return {
        "created_count": int(row["created_count"] or 0),
        "completed_count": int(row["completed_count"] or 0),
        "cancelled_count": int(row["cancelled_count"] or 0),
        "briefing_task_count": int(row["briefing_task_count"] or 0),
        "briefing_done_count": int(row["briefing_done_count"] or 0),
    }


def list_tasks_done_since(
    db_path: str,
    *,
    since_days: int,
    limit: int = 10,
    reference_now: datetime | None = None,
) -> list[dict]:
    """List recently completed tasks ordered by completion time, with a time cutoff.

    ``summarize_tasks()`` has no time window and ``list_tasks(status='done')``
    returns all done tasks; this function fills the gap for review/reporting.
    """
    init_task_tables(db_path)
    resolved_now = (reference_now or datetime.now()).replace(microsecond=0)
    cutoff_at = (resolved_now - timedelta(days=max(int(since_days), 1))).isoformat(sep=" ")
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                {task_columns}
            FROM tasks
            WHERE status = 'done'
              AND COALESCE(completed_at, '') <> ''
              AND datetime(completed_at) >= datetime(?)
            ORDER BY completed_at DESC, id DESC
            LIMIT ?
            """.format(task_columns=TASK_SELECT_SQL),
            (cutoff_at, max(int(limit), 1)),
        ).fetchall()
    return [_row_to_task(row) for row in rows]


def create_project(
    db_path: str,
    *,
    name: str,
    description: str = "",
    status: str = "active",
    priority: str = "P2",
    target_date: str | None = None,
    owner: str = "",
    milestone: str = "",
    weekly_goal: str = "",
    next_action: str = "",
    blocked_reason: str = "",
    project_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Persist a project and return the stored row."""
    init_task_tables(db_path)
    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("项目名称不能为空")
    normalized_status = _normalize_project_status(status)
    normalized_priority = _normalize_priority(priority)
    normalized_target_date = _normalize_due_date(target_date)
    current_time = _normalize_timestamp(now)
    resolved_project_id = str(project_id or _build_project_id(current_time))

    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (
                id, name, description, status, priority, target_date,
                owner, milestone, weekly_goal, next_action, blocked_reason,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resolved_project_id,
                normalized_name,
                str(description or "").strip(),
                normalized_status,
                normalized_priority,
                normalized_target_date,
                str(owner or "").strip(),
                str(milestone or "").strip(),
                str(weekly_goal or "").strip(),
                str(next_action or "").strip(),
                str(blocked_reason or "").strip(),
                current_time,
                current_time,
            ),
        )
        conn.commit()
    project = get_project(db_path, resolved_project_id)
    if project is None:
        raise RuntimeError(f"项目创建后读取失败: {resolved_project_id}")
    return project


def update_project(
    db_path: str,
    project_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    target_date: str | None = None,
    owner: str | None = None,
    milestone: str | None = None,
    weekly_goal: str | None = None,
    next_action: str | None = None,
    blocked_reason: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Update project operating-system fields."""
    current = get_project(db_path, project_id)
    if current is None:
        raise KeyError(f"项目不存在: {project_id}")

    assignments: list[str] = []
    values: list[object] = []
    if name is not None:
        normalized_name = str(name or "").strip()
        if not normalized_name:
            raise ValueError("项目名称不能为空")
        assignments.append("name = ?")
        values.append(normalized_name)
    if description is not None:
        assignments.append("description = ?")
        values.append(str(description or "").strip())
    if status is not None:
        assignments.append("status = ?")
        values.append(_normalize_project_status(status))
    if priority is not None:
        assignments.append("priority = ?")
        values.append(_normalize_priority(priority))
    if target_date is not None:
        assignments.append("target_date = ?")
        values.append(_normalize_due_date(target_date))
    if owner is not None:
        assignments.append("owner = ?")
        values.append(str(owner or "").strip())
    if milestone is not None:
        assignments.append("milestone = ?")
        values.append(str(milestone or "").strip())
    if weekly_goal is not None:
        assignments.append("weekly_goal = ?")
        values.append(str(weekly_goal or "").strip())
    if next_action is not None:
        assignments.append("next_action = ?")
        values.append(str(next_action or "").strip())
    if blocked_reason is not None:
        assignments.append("blocked_reason = ?")
        values.append(str(blocked_reason or "").strip())
    if not assignments:
        return current

    assignments.append("updated_at = ?")
    values.append(_normalize_timestamp(now))
    values.append(project_id)
    with _connect(db_path) as conn:
        conn.execute(
            f"UPDATE projects SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        conn.commit()
    updated = get_project(db_path, project_id)
    if updated is None:
        raise RuntimeError(f"项目更新后读取失败: {project_id}")
    return updated


def get_project(db_path: str, project_id: str) -> dict | None:
    """Load one project by ID."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                id, name, description, status, priority, target_date,
                owner, milestone, weekly_goal, next_action, blocked_reason,
                created_at, updated_at
            FROM projects
            WHERE id = ?
            """,
            (project_id,),
        ).fetchone()
    return _row_to_project(row) if row else None


def list_projects(
    db_path: str,
    *,
    status: str | None = None,
    limit: int = 20,
    include_archived: bool = False,
) -> list[dict]:
    """List projects with lightweight task counts."""
    init_task_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    if status:
        clauses.append("p.status = ?")
        values.append(_normalize_project_status(status))
    elif not include_archived:
        clauses.append("p.status != 'archived'")
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit), 1))

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                p.id,
                p.name,
                p.description,
                p.status,
                p.priority,
                p.target_date,
                p.owner,
                p.milestone,
                p.weekly_goal,
                p.next_action,
                p.blocked_reason,
                p.created_at,
                p.updated_at,
                COUNT(t.id) AS task_count,
                SUM(CASE WHEN t.status NOT IN ('done', 'cancelled') THEN 1 ELSE 0 END) AS open_task_count,
                SUM(CASE WHEN t.status = 'done' THEN 1 ELSE 0 END) AS done_task_count
            FROM projects p
            LEFT JOIN tasks t ON t.project_id = p.id
            {where_sql}
            GROUP BY
                p.id, p.name, p.description, p.status, p.priority, p.target_date,
                p.owner, p.milestone, p.weekly_goal, p.next_action, p.blocked_reason,
                p.created_at, p.updated_at
            ORDER BY
                CASE p.status
                    WHEN 'active' THEN 0
                    WHEN 'paused' THEN 1
                    WHEN 'done' THEN 2
                    ELSE 3
                END,
                CASE p.priority
                    WHEN 'P0' THEN 0
                    WHEN 'P1' THEN 1
                    WHEN 'P2' THEN 2
                    ELSE 3
                END,
                p.updated_at DESC
            LIMIT ?
            """,
            values,
        ).fetchall()
    return [_row_to_project(row) for row in rows]


def summarize_project(
    db_path: str,
    project_id: str,
    *,
    limit: int = 5,
    reference_now: datetime | None = None,
) -> dict:
    """Return one project's task summary and focus items."""
    project = get_project(db_path, project_id)
    if project is None:
        raise KeyError(f"项目不存在: {project_id}")
    current = (reference_now or datetime.now().astimezone()).replace(microsecond=0)
    focus_tasks = list_tasks(
        db_path,
        project_id=project_id,
        limit=limit,
        include_done=False,
    )
    recent_done = list_tasks(
        db_path,
        project_id=project_id,
        status="done",
        limit=limit,
        include_done=True,
    )
    with _connect(db_path) as conn:
        overdue_rows = conn.execute(
            """
            SELECT
                {task_columns}
            FROM tasks
            WHERE project_id = ?
              AND status NOT IN ('done', 'cancelled')
              AND COALESCE(due_date, '') <> ''
              AND due_date < ?
            ORDER BY due_date ASC, priority ASC, updated_at DESC
            LIMIT ?
            """.format(task_columns=TASK_SELECT_SQL),
            (project_id, current.date().isoformat(), max(int(limit), 1)),
        ).fetchall()
    overdue_tasks = [_row_to_task(row) for row in overdue_rows]
    counts = {
        "task_count": 0,
        "open_task_count": 0,
        "in_progress_count": 0,
        "done_task_count": 0,
        "overdue_count": len(overdue_tasks),
    }
    with _connect(db_path) as conn:
        stale_cutoff = (current - timedelta(days=7)).isoformat(sep=" ")
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS task_count,
                SUM(CASE WHEN status NOT IN ('done', 'cancelled') THEN 1 ELSE 0 END) AS open_task_count,
                SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) AS in_progress_count,
                SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_task_count,
                SUM(CASE WHEN status NOT IN ('done', 'cancelled') AND COALESCE(blocked_reason, '') != '' THEN 1 ELSE 0 END) AS blocked_task_count,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND datetime(updated_at) < datetime(?)
                        THEN 1 ELSE 0
                    END
                ) AS stale_open_count
            FROM tasks
            WHERE project_id = ?
            """,
            (stale_cutoff, project_id),
        ).fetchone()
    assert row is not None
    counts.update(
        {
            "task_count": int(row["task_count"] or 0),
            "open_task_count": int(row["open_task_count"] or 0),
            "in_progress_count": int(row["in_progress_count"] or 0),
            "done_task_count": int(row["done_task_count"] or 0),
            "blocked_task_count": int(row["blocked_task_count"] or 0),
            "stale_open_count": int(row["stale_open_count"] or 0),
        }
    )
    return {
        "project": project,
        "summary": counts,
        "focus_tasks": focus_tasks,
        "overdue_tasks": overdue_tasks,
        "recent_done": recent_done,
    }


def find_task_by_dedupe_key(db_path: str, dedupe_key: str) -> dict | None:
    """Find a task by dedupe key."""
    normalized = _normalize_dedupe_key(dedupe_key)
    if not normalized:
        return None
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                {task_columns}
            FROM tasks
            WHERE dedupe_key = ?
            """.format(task_columns=TASK_SELECT_SQL),
            (normalized,),
        ).fetchone()
    return _row_to_task(row) if row else None


def refresh_task(
    db_path: str,
    task_id: str,
    *,
    title: str,
    description: str,
    priority: str,
    due_date: str,
    project_id: str,
    source_type: str,
    source_ref: str,
    progress_note: str = "",
    blocked_reason: str = "",
    tags: str = "",
    estimated_minutes: int = 0,
    snooze_until: str = "",
    now: datetime | None = None,
) -> dict:
    """Refresh a deduped task with the latest appearance metadata."""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    current_time = _normalize_timestamp(now)
    normalized_tags = ",".join(t.strip() for t in str(tags or "").split(",") if t.strip())
    normalized_estimated = max(int(estimated_minutes or 0), 0)
    normalized_snooze = str(snooze_until or "").strip()
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE tasks
            SET
                title = ?,
                description = CASE WHEN description = '' THEN ? ELSE description END,
                priority = CASE
                    WHEN priority = 'P0' THEN priority
                    WHEN ? = 'P0' THEN 'P0'
                    WHEN priority = 'P1' THEN priority
                    WHEN ? = 'P1' THEN 'P1'
                    ELSE priority
                END,
                project_id = CASE WHEN project_id = '' THEN ? ELSE project_id END,
                due_date = CASE WHEN due_date = '' THEN ? ELSE due_date END,
                source_type = ?,
                source_ref = ?,
                progress_note = CASE WHEN ? != '' THEN ? ELSE progress_note END,
                blocked_reason = CASE WHEN ? != '' THEN ? ELSE blocked_reason END,
                tags = CASE WHEN ? != '' THEN ? ELSE tags END,
                estimated_minutes = CASE WHEN ? > 0 THEN ? ELSE estimated_minutes END,
                snooze_until = CASE WHEN ? != '' THEN ? ELSE snooze_until END,
                last_seen_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                title,
                description,
                priority,
                priority,
                project_id,
                due_date,
                source_type,
                source_ref,
                progress_note,
                progress_note,
                blocked_reason,
                blocked_reason,
                normalized_tags,
                normalized_tags,
                normalized_estimated,
                normalized_estimated,
                normalized_snooze,
                normalized_snooze,
                current_time,
                current_time,
                task_id,
            ),
        )
        conn.commit()
    refreshed = get_task(db_path, task_id)
    if refreshed is None:
        raise RuntimeError(f"任务刷新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_refreshed",
        payload={
            "title": title,
            "priority": priority,
            "project_id": project_id,
            "source_type": source_type,
            "source_ref": source_ref,
        },
        now=now,
    )
    return refreshed


def update_task_status(
    db_path: str,
    task_id: str,
    *,
    status: str,
    now: datetime | None = None,
) -> dict:
    """Update one task status and return the stored row."""
    normalized_status = _normalize_status(status)
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    _validate_transition(current["status"], normalized_status)

    current_time = _normalize_timestamp(now)
    completed_at = current.get("completed_at", "")
    started_at = current.get("started_at", "")
    if normalized_status == "done":
        completed_at = completed_at or current_time
        started_at = started_at or current_time
    elif normalized_status == "in_progress":
        started_at = started_at or current_time
    elif normalized_status != "done":
        completed_at = ""
        if normalized_status == "pending":
            started_at = ""

    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE tasks
            SET status = ?, updated_at = ?, started_at = ?, completed_at = ?
            WHERE id = ?
            """,
            (normalized_status, current_time, started_at, completed_at, task_id),
        )
        conn.commit()

    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_status_changed",
        payload={"from_status": current["status"], "to_status": normalized_status},
        now=now,
    )
    if normalized_status == "done" and updated.get("recurrence_rule"):
        materialize_recurring_task(db_path, task_id, now=now)
    return updated


def start_task(db_path: str, task_id: str, *, now: datetime | None = None) -> dict:
    """Transition a task into in_progress."""
    return update_task_status(db_path, task_id, status="in_progress", now=now)


def complete_task(db_path: str, task_id: str, *, now: datetime | None = None) -> dict:
    """Mark a task as done and attach completion feedback."""
    result = update_task_status(db_path, task_id, status="done", now=now)
    # 完成时记录反馈快照到事件日志
    feedback = build_completion_feedback(db_path, now=now)
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="completion_feedback_snapshot",
        payload=feedback,
        now=now,
    )
    result["completion_feedback"] = feedback
    return result


def cancel_task(db_path: str, task_id: str, *, now: datetime | None = None) -> dict:
    """Cancel a task."""
    return update_task_status(db_path, task_id, status="cancelled", now=now)


def reopen_task(db_path: str, task_id: str, *, now: datetime | None = None) -> dict:
    """Reopen a previously done/cancelled task."""
    return update_task_status(db_path, task_id, status="pending", now=now)


def set_task_progress_note(
    db_path: str,
    task_id: str,
    *,
    note: str,
    now: datetime | None = None,
) -> dict:
    """Attach one lightweight progress note to a task."""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    current_time = _normalize_timestamp(now)
    normalized_note = str(note or "").strip()
    if not normalized_note:
        raise ValueError("任务备注不能为空")
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE tasks
            SET progress_note = ?, updated_at = ?
            WHERE id = ?
            """,
            (normalized_note, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务备注更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_noted",
        payload={"note": normalized_note},
        now=now,
    )
    return updated


def set_task_blocked_reason(
    db_path: str,
    task_id: str,
    *,
    blocked_reason: str,
    now: datetime | None = None,
) -> dict:
    """Set or clear one task's blocked reason."""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    current_time = _normalize_timestamp(now)
    normalized_reason = str(blocked_reason or "").strip()
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE tasks
            SET blocked_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (normalized_reason, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务阻塞原因更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_blocked_reason_updated",
        payload={"blocked_reason": normalized_reason},
        now=now,
    )
    return updated


def update_task_tags(
    db_path: str,
    task_id: str,
    *,
    tags: str,
    now: datetime | None = None,
) -> dict:
    """设置任务标签（逗号分隔）。"""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    current_time = _normalize_timestamp(now)
    normalized_tags = ",".join(t.strip() for t in str(tags or "").split(",") if t.strip())
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET tags = ?, updated_at = ? WHERE id = ?",
            (normalized_tags, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务标签更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_tags_updated",
        payload={"tags": normalized_tags},
        now=now,
    )
    return updated


def update_task_priority(
    db_path: str,
    task_id: str,
    *,
    priority: str,
    now: datetime | None = None,
) -> dict:
    """设置任务优先级。"""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    normalized_priority = _normalize_priority(priority)
    current_time = _normalize_timestamp(now)
    old_priority = current["priority"]
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET priority = ?, updated_at = ? WHERE id = ?",
            (normalized_priority, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务优先级更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_priority_updated",
        payload={"old_priority": old_priority, "new_priority": normalized_priority},
        now=now,
    )
    return updated


def snooze_task(
    db_path: str,
    task_id: str,
    *,
    snooze_until: str,
    now: datetime | None = None,
) -> dict:
    """暂缓一个任务到指定日期（ISO 格式）。"""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    normalized = str(snooze_until or "").strip()
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET snooze_until = ?, updated_at = ? WHERE id = ?",
            (normalized, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务暂缓更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_snoozed",
        payload={"snooze_until": normalized},
        now=now,
    )
    return updated


def update_task_estimated_minutes(
    db_path: str,
    task_id: str,
    *,
    minutes: int,
    now: datetime | None = None,
) -> dict:
    """设置任务预估分钟数。"""
    current = get_task(db_path, task_id)
    if current is None:
        raise KeyError(f"任务不存在: {task_id}")
    normalized_minutes = max(int(minutes or 0), 0)
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET estimated_minutes = ?, updated_at = ? WHERE id = ?",
            (normalized_minutes, current_time, task_id),
        )
        conn.commit()
    updated = get_task(db_path, task_id)
    if updated is None:
        raise RuntimeError(f"任务预估时间更新后读取失败: {task_id}")
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_estimate_updated",
        payload={"estimated_minutes": normalized_minutes},
        now=now,
    )
    return updated


def add_task_dependency(
    db_path: str,
    task_id: str,
    depends_on_task_id: str,
    *,
    now: datetime | None = None,
) -> dict:
    """Add one dependency edge between two tasks."""
    task = get_task(db_path, task_id)
    if task is None:
        raise KeyError(f"任务不存在: {task_id}")
    dependency = get_task(db_path, depends_on_task_id)
    if dependency is None:
        raise KeyError(f"依赖任务不存在: {depends_on_task_id}")
    if task_id == depends_on_task_id:
        raise ValueError("任务不能依赖自己")
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id, created_at)
            VALUES (?, ?, ?)
            """,
            (task_id, depends_on_task_id, current_time),
        )
        conn.commit()
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_dependency_added",
        payload={"depends_on_task_id": depends_on_task_id},
        now=now,
    )
    return {
        "task": get_task(db_path, task_id),
        "depends_on_task": dependency,
    }


def list_task_dependencies(
    db_path: str,
    task_id: str,
    *,
    include_resolved: bool = True,
    limit: int = 20,
) -> list[dict]:
    """List dependency tasks for one task."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT depends_on_task_id, created_at
            FROM task_dependencies
            WHERE task_id = ?
            ORDER BY created_at ASC, depends_on_task_id ASC
            LIMIT ?
            """,
            (task_id, max(int(limit), 1)),
        ).fetchall()
    items: list[dict] = []
    for row in rows:
        dependency_task = get_task(db_path, row["depends_on_task_id"])
        if dependency_task is None:
            continue
        if not include_resolved and dependency_task["status"] in {"done", "cancelled"}:
            continue
        items.append(
            {
                "task_id": task_id,
                "depends_on_task_id": row["depends_on_task_id"],
                "created_at": row["created_at"],
                "task": dependency_task,
            }
        )
    return items


def summarize_task_blockers(db_path: str, task_id: str) -> dict:
    """Summarize blocker state from explicit reason and dependency graph."""
    task = get_task(db_path, task_id)
    if task is None:
        raise KeyError(f"任务不存在: {task_id}")
    open_dependencies = list_task_dependencies(db_path, task_id, include_resolved=False, limit=50)
    blocked_reason = str(task.get("blocked_reason", "") or "").strip()
    return {
        "task_id": task_id,
        "blocked_reason": blocked_reason,
        "dependency_count": len(open_dependencies),
        "dependency_titles": [item["task"]["title"] for item in open_dependencies],
        "open_dependencies": open_dependencies,
        "is_blocked": bool(blocked_reason or open_dependencies),
    }


def materialize_recurring_task(
    db_path: str,
    task_id: str,
    *,
    now: datetime | None = None,
) -> dict | None:
    """Create the next recurring task instance once the current one completes."""
    task = get_task(db_path, task_id)
    if task is None:
        raise KeyError(f"任务不存在: {task_id}")
    recurrence_rule = _normalize_recurrence_rule(task.get("recurrence_rule", ""))
    if not recurrence_rule:
        return None
    next_date = str(task.get("recurrence_next_date", "") or "")
    if not next_date:
        next_date = _derive_recurrence_next_date(
            recurrence_rule,
            anchor_date=_resolve_recurrence_anchor_date(
                task.get("recurrence_anchor_date"),
                due_date=task.get("due_date", ""),
                now=now,
            ),
        )
    if not next_date:
        return None
    next_task = create_task(
        db_path,
        title=task["title"],
        description=task.get("description", ""),
        priority=task.get("priority", "P2"),
        project_id=task.get("project_id", ""),
        due_date=next_date,
        source_type="recurring",
        source_ref=task["id"],
        dedupe_key=f"recurring:{task['id']}:{next_date}",
        recurrence_rule=recurrence_rule,
        recurrence_anchor_date=next_date,
        recurrence_source_task_id=task["id"],
        now=now,
    )
    append_task_event(
        db_path,
        task_id=task_id,
        event_type="task_recurred",
        payload={"next_task_id": next_task["id"], "next_due_date": next_date},
        now=now,
    )
    return next_task


def record_task_commitments(
    db_path: str,
    *,
    scope: str,
    period_key: str,
    task_ids: list[str],
    commitment_type: str = "plan",
    source_run_id: str = "",
    note: str = "",
    now: datetime | None = None,
) -> dict:
    """Record one commitment ledger snapshot."""
    init_task_tables(db_path)
    current_time = _normalize_timestamp(now)
    normalized_scope = str(scope or "").strip() or "daily"
    normalized_period_key = str(period_key or "").strip()
    if not normalized_period_key:
        raise ValueError("commitment period_key 不能为空")
    normalized_type = str(commitment_type or "").strip() or "plan"
    normalized_task_ids = [str(task_id or "").strip() for task_id in task_ids if str(task_id or "").strip()]
    rows: list[tuple[object, ...]] = []
    for task_id in normalized_task_ids:
        task = get_task(db_path, task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        rows.append(
            (
                _build_commitment_id(normalized_scope, normalized_period_key, normalized_type, task_id),
                normalized_scope,
                normalized_period_key,
                normalized_type,
                task_id,
                str(task.get("project_id", "") or ""),
                "committed",
                str(source_run_id or "").strip(),
                str(note or "").strip(),
                current_time,
                current_time,
            )
        )
    with _connect(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO task_commitments (
                id, scope, period_key, commitment_type, task_id, project_id,
                status, source_run_id, note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    return {
        "scope": normalized_scope,
        "period_key": normalized_period_key,
        "commitment_type": normalized_type,
        "task_count": len(rows),
        "task_ids": normalized_task_ids,
    }


def list_task_commitments(
    db_path: str,
    *,
    scope: str | None = None,
    period_key: str | None = None,
    commitment_type: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """List task commitment ledger rows."""
    init_task_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    if scope:
        clauses.append("scope = ?")
        values.append(str(scope).strip())
    if period_key:
        clauses.append("period_key = ?")
        values.append(str(period_key).strip())
    if commitment_type:
        clauses.append("commitment_type = ?")
        values.append(str(commitment_type).strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit), 1))
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                id, scope, period_key, commitment_type, task_id, project_id,
                status, source_run_id, note, created_at, updated_at
            FROM task_commitments
            {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            values,
        ).fetchall()
    items: list[dict] = []
    for row in rows:
        task = get_task(db_path, row["task_id"]) if row["task_id"] else None
        items.append(
            {
                "id": row["id"],
                "scope": row["scope"],
                "period_key": row["period_key"],
                "commitment_type": row["commitment_type"],
                "task_id": row["task_id"],
                "project_id": row["project_id"],
                "status": row["status"],
                "source_run_id": row["source_run_id"],
                "note": row["note"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "task": task,
            }
        )
    return items


def summarize_commitments(
    db_path: str,
    *,
    scope: str,
    period_key: str,
    reference_now: datetime | None = None,
) -> dict:
    """Summarize one commitment period against current task outcomes."""
    items = list_task_commitments(db_path, scope=scope, period_key=period_key, limit=200)
    completed_count = 0
    dropped_count = 0
    rolled_over_count = 0
    open_items: list[dict] = []
    is_closed = _is_commitment_period_closed(scope=scope, period_key=period_key, reference_now=reference_now)
    for item in items:
        task = item.get("task")
        if task is None:
            dropped_count += 1
            continue
        if task["status"] == "done":
            completed_count += 1
        elif task["status"] == "cancelled":
            dropped_count += 1
        elif is_closed:
            rolled_over_count += 1
            open_items.append(item)
        else:
            open_items.append(item)
    total_count = len(items)
    return {
        "scope": scope,
        "period_key": period_key,
        "total_count": total_count,
        "completed_count": completed_count,
        "dropped_count": dropped_count,
        "rolled_over_count": rolled_over_count,
        "open_count": len(open_items),
        "completion_rate": 0.0 if total_count == 0 else round(completed_count / total_count, 3),
        "items": items,
        "open_items": open_items,
        "is_closed": is_closed,
    }


def create_subtask(
    db_path: str,
    parent_task_id: str,
    *,
    title: str,
    description: str = "",
    priority: str | None = None,
    due_date: str | None = None,
    source_type: str = "delegated",
    source_ref: str = "",
    dedupe_key: str = "",
    now: datetime | None = None,
) -> dict:
    """Create one child task inheriting project context from the parent task."""
    parent = get_task(db_path, parent_task_id)
    if parent is None:
        raise KeyError(f"父任务不存在: {parent_task_id}")
    subtask = create_task(
        db_path,
        title=title,
        description=description,
        priority=priority or parent["priority"],
        project_id=parent.get("project_id", ""),
        parent_task_id=parent_task_id,
        due_date=due_date,
        source_type=source_type,
        source_ref=source_ref or parent_task_id,
        dedupe_key=dedupe_key,
        now=now,
    )
    append_task_event(
        db_path,
        task_id=parent_task_id,
        event_type="task_delegated",
        payload={"subtask_id": subtask["id"], "subtask_title": subtask["title"]},
        now=now,
    )
    return subtask


def get_inbox_item(db_path: str, inbox_id: str) -> dict | None:
    """Load one inbox item by ID."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                id, title, description, priority, source_type, source_ref, dedupe_key,
                project_hint, policy_action, policy_reason, recommended_project_id,
                similarity_key, merge_count, urgency_score,
                status, accepted_task_id, first_seen_at, last_seen_at,
                triaged_at, created_at, updated_at
            FROM task_inbox_items
            WHERE id = ?
            """,
            (inbox_id,),
        ).fetchone()
    return _row_to_inbox_item(row) if row else None


def list_inbox_items(
    db_path: str,
    *,
    status: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """List inbox items ordered for triage."""
    init_task_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    if status:
        clauses.append("status = ?")
        values.append(_normalize_inbox_status(status))
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit), 1))
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                id, title, description, priority, source_type, source_ref, dedupe_key,
                project_hint, policy_action, policy_reason, recommended_project_id,
                similarity_key, merge_count, urgency_score,
                status, accepted_task_id, first_seen_at, last_seen_at,
                triaged_at, created_at, updated_at
            FROM task_inbox_items
            {where_sql}
            ORDER BY
                CASE status
                    WHEN 'new' THEN 0
                    WHEN 'accepted' THEN 1
                    ELSE 2
                END,
                CASE policy_action
                    WHEN 'accept' THEN 0
                    WHEN 'hold' THEN 1
                    ELSE 2
                END,
                urgency_score DESC,
                CASE priority
                    WHEN 'P0' THEN 0
                    WHEN 'P1' THEN 1
                    WHEN 'P2' THEN 2
                    ELSE 3
                END,
                updated_at DESC
            LIMIT ?
            """,
            values,
        ).fetchall()
    return [_row_to_inbox_item(row) for row in rows]


def summarize_inbox(db_path: str) -> dict:
    """Return lightweight inbox counts."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_count,
                SUM(CASE WHEN status = 'new' THEN 1 ELSE 0 END) AS new_count,
                SUM(CASE WHEN status = 'accepted' THEN 1 ELSE 0 END) AS accepted_count,
                SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) AS rejected_count,
                SUM(CASE WHEN status = 'new' AND priority IN ('P0', 'P1') THEN 1 ELSE 0 END) AS high_priority_new_count,
                SUM(CASE WHEN status = 'new' AND policy_action = 'accept' THEN 1 ELSE 0 END) AS recommended_accept_count,
                SUM(CASE WHEN status = 'new' AND policy_action = 'reject' THEN 1 ELSE 0 END) AS recommended_reject_count,
                SUM(COALESCE(merge_count, 1) - 1) AS merged_duplicate_count
            FROM task_inbox_items
            """
        ).fetchone()
    assert row is not None
    return {
        "total_count": int(row["total_count"] or 0),
        "new_count": int(row["new_count"] or 0),
        "accepted_count": int(row["accepted_count"] or 0),
        "rejected_count": int(row["rejected_count"] or 0),
        "high_priority_new_count": int(row["high_priority_new_count"] or 0),
        "recommended_accept_count": int(row["recommended_accept_count"] or 0),
        "recommended_reject_count": int(row["recommended_reject_count"] or 0),
        "merged_duplicate_count": int(row["merged_duplicate_count"] or 0),
    }


def create_inbox_item(
    db_path: str,
    *,
    title: str,
    description: str = "",
    priority: str = "P2",
    source_type: str = "manual",
    source_ref: str = "",
    dedupe_key: str = "",
    project_hint: str = "",
    policy_action: str = "hold",
    policy_reason: str = "",
    recommended_project_id: str = "",
    similarity_key: str = "",
    urgency_score: int = 0,
    inbox_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Create or refresh one inbox item."""
    normalized_title = str(title or "").strip()
    if not normalized_title:
        raise ValueError("收件箱标题不能为空")
    normalized_priority = _normalize_priority(priority)
    normalized_dedupe_key = _normalize_dedupe_key(dedupe_key)
    normalized_similarity_key = normalize_similarity_key(similarity_key or normalized_title)
    current_time = _normalize_timestamp(now)
    init_task_tables(db_path)
    if normalized_dedupe_key:
        existing = _find_inbox_item_by_dedupe_key(db_path, normalized_dedupe_key)
        if existing is not None:
            with _connect(db_path) as conn:
                conn.execute(
                    """
                    UPDATE task_inbox_items
                    SET
                        title = ?,
                        description = CASE WHEN description = '' THEN ? ELSE description END,
                        priority = CASE
                            WHEN priority = 'P0' THEN priority
                            WHEN ? = 'P0' THEN 'P0'
                            WHEN priority = 'P1' THEN priority
                            WHEN ? = 'P1' THEN 'P1'
                            ELSE priority
                        END,
                        source_type = ?,
                        source_ref = ?,
                        project_hint = CASE WHEN project_hint = '' THEN ? ELSE project_hint END,
                        policy_action = ?,
                        policy_reason = CASE WHEN ? != '' THEN ? ELSE policy_reason END,
                        recommended_project_id = CASE WHEN recommended_project_id = '' THEN ? ELSE recommended_project_id END,
                        similarity_key = CASE WHEN similarity_key = '' THEN ? ELSE similarity_key END,
                        merge_count = COALESCE(merge_count, 1) + 1,
                        urgency_score = CASE WHEN ? > urgency_score THEN ? ELSE urgency_score END,
                        last_seen_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        normalized_title,
                        str(description or "").strip(),
                        normalized_priority,
                        normalized_priority,
                        str(source_type or "manual").strip() or "manual",
                        str(source_ref or "").strip(),
                        str(project_hint or "").strip(),
                        str(policy_action or "hold").strip() or "hold",
                        str(policy_reason or "").strip(),
                        str(policy_reason or "").strip(),
                        str(recommended_project_id or "").strip(),
                        normalized_similarity_key,
                        max(int(urgency_score), 0),
                        max(int(urgency_score), 0),
                        current_time,
                        current_time,
                        existing["id"],
                    ),
                )
                conn.commit()
            refreshed = get_inbox_item(db_path, existing["id"])
            if refreshed is None:
                raise RuntimeError(f"收件箱刷新后读取失败: {existing['id']}")
            return refreshed

    if normalized_similarity_key:
        similar = _find_inbox_item_by_similarity_key(db_path, normalized_similarity_key)
        if similar is not None and similar.get("status") == "new":
            with _connect(db_path) as conn:
                conn.execute(
                    """
                    UPDATE task_inbox_items
                    SET
                        description = CASE WHEN description = '' THEN ? ELSE description END,
                        priority = CASE
                            WHEN priority = 'P0' THEN priority
                            WHEN ? = 'P0' THEN 'P0'
                            WHEN priority = 'P1' THEN priority
                            WHEN ? = 'P1' THEN 'P1'
                            ELSE priority
                        END,
                        project_hint = CASE WHEN project_hint = '' THEN ? ELSE project_hint END,
                        policy_action = ?,
                        policy_reason = CASE WHEN ? != '' THEN ? ELSE policy_reason END,
                        recommended_project_id = CASE WHEN recommended_project_id = '' THEN ? ELSE recommended_project_id END,
                        merge_count = COALESCE(merge_count, 1) + 1,
                        urgency_score = CASE WHEN ? > urgency_score THEN ? ELSE urgency_score END,
                        last_seen_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(description or "").strip(),
                        normalized_priority,
                        normalized_priority,
                        str(project_hint or "").strip(),
                        str(policy_action or "hold").strip() or "hold",
                        str(policy_reason or "").strip(),
                        str(policy_reason or "").strip(),
                        str(recommended_project_id or "").strip(),
                        max(int(urgency_score), 0),
                        max(int(urgency_score), 0),
                        current_time,
                        current_time,
                        similar["id"],
                    ),
                )
                conn.commit()
            merged = get_inbox_item(db_path, similar["id"])
            if merged is None:
                raise RuntimeError(f"收件箱相似项合并后读取失败: {similar['id']}")
            return merged

    resolved_inbox_id = str(inbox_id or _build_inbox_id(current_time))
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO task_inbox_items (
                id, title, description, priority, source_type, source_ref, dedupe_key,
                project_hint, policy_action, policy_reason, recommended_project_id,
                similarity_key, merge_count, urgency_score,
                status, accepted_task_id, first_seen_at, last_seen_at,
                triaged_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resolved_inbox_id,
                normalized_title,
                str(description or "").strip(),
                normalized_priority,
                str(source_type or "manual").strip() or "manual",
                str(source_ref or "").strip(),
                normalized_dedupe_key,
                str(project_hint or "").strip(),
                str(policy_action or "hold").strip() or "hold",
                str(policy_reason or "").strip(),
                str(recommended_project_id or "").strip(),
                normalized_similarity_key,
                1,
                max(int(urgency_score), 0),
                "new",
                "",
                current_time,
                current_time,
                "",
                current_time,
                current_time,
            ),
        )
        conn.commit()
    created = get_inbox_item(db_path, resolved_inbox_id)
    if created is None:
        raise RuntimeError(f"收件箱创建后读取失败: {resolved_inbox_id}")
    return created


def accept_inbox_item(
    db_path: str,
    inbox_id: str,
    *,
    project_id: str = "",
    due_date: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Accept an inbox item into one task."""
    item = get_inbox_item(db_path, inbox_id)
    if item is None:
        raise KeyError(f"收件箱条目不存在: {inbox_id}")
    if item["status"] == "rejected":
        raise ValueError(f"收件箱条目已拒绝: {inbox_id}")
    if item["status"] == "accepted" and item.get("accepted_task_id"):
        task = get_task(db_path, item["accepted_task_id"])
        return {"inbox_item": item, "task": task}

    task = create_task(
        db_path,
        title=item["title"],
        description=item.get("description", ""),
        priority=item.get("priority", "P2"),
        project_id=str(project_id or "").strip(),
        inbox_item_id=inbox_id,
        due_date=due_date,
        source_type=item.get("source_type", "inbox") or "inbox",
        source_ref=item.get("source_ref", "") or inbox_id,
        dedupe_key=item.get("dedupe_key", ""),
        now=now,
    )
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE task_inbox_items
            SET status = 'accepted', accepted_task_id = ?, triaged_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (task["id"], current_time, current_time, inbox_id),
        )
        conn.commit()
    append_task_event(
        db_path,
        task_id=task["id"],
        event_type="inbox_accepted",
        payload={"inbox_item_id": inbox_id},
        now=now,
    )
    accepted_item = get_inbox_item(db_path, inbox_id)
    if accepted_item is None:
        raise RuntimeError(f"收件箱接收后读取失败: {inbox_id}")
    return {"inbox_item": accepted_item, "task": task}


def reject_inbox_item(db_path: str, inbox_id: str, *, now: datetime | None = None) -> dict:
    """Reject one inbox item."""
    item = get_inbox_item(db_path, inbox_id)
    if item is None:
        raise KeyError(f"收件箱条目不存在: {inbox_id}")
    if item["status"] == "accepted":
        raise ValueError(f"收件箱条目已接收，不能拒绝: {inbox_id}")
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE task_inbox_items
            SET status = 'rejected', triaged_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (current_time, current_time, inbox_id),
        )
        conn.commit()
    rejected = get_inbox_item(db_path, inbox_id)
    if rejected is None:
        raise RuntimeError(f"收件箱拒绝后读取失败: {inbox_id}")
    return rejected


def append_task_event(
    db_path: str,
    *,
    task_id: str,
    event_type: str,
    payload: dict | None = None,
    event_id: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Append one task event to the task memory timeline."""
    current_time = _normalize_timestamp(now)
    resolved_event_id = str(event_id or _build_event_id(current_time))
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO task_events (id, task_id, event_type, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                resolved_event_id,
                str(task_id).strip(),
                str(event_type or "").strip(),
                _json_dumps(payload or {}),
                current_time,
            ),
        )
        conn.commit()
    return {
        "id": resolved_event_id,
        "task_id": str(task_id).strip(),
        "event_type": str(event_type or "").strip(),
        "payload": dict(payload or {}),
        "created_at": current_time,
    }


def list_task_events(
    db_path: str,
    task_id: str,
    *,
    limit: int = 20,
) -> list[dict]:
    """List recent task events for one task."""
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, task_id, event_type, payload_json, created_at
            FROM task_events
            WHERE task_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (task_id, max(int(limit), 1)),
        ).fetchall()
    return [_row_to_task_event(row) for row in rows]


def record_task_run(
    db_path: str,
    *,
    run_id: str,
    run_type: str,
    trigger_source: str,
    skill_name: str = "",
    status: str,
    summary: dict | None = None,
    item_ids: list[str] | None = None,
    item_type: str = "task",
    now: datetime | None = None,
) -> dict:
    """Record one task-oriented execution for governance."""
    init_task_tables(db_path)
    current_time = _normalize_timestamp(now)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO task_runs (
                run_id, run_type, trigger_source, skill_name, status, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                str(run_type or "").strip(),
                str(trigger_source or "").strip(),
                str(skill_name or "").strip(),
                str(status or "").strip(),
                _json_dumps(summary or {}),
                current_time,
            ),
        )
        normalized_ids = [
            (run_id, item_type, str(item_id).strip(), current_time)
            for item_id in (item_ids or [])
            if str(item_id).strip()
        ]
        if normalized_ids:
            conn.executemany(
                """
                INSERT OR REPLACE INTO task_run_items (run_id, item_type, item_id, created_at)
                VALUES (?, ?, ?, ?)
                """,
                normalized_ids,
            )
        conn.commit()
    return {
        "run_id": run_id,
        "run_type": run_type,
        "status": status,
        "item_count": len(item_ids or []),
    }


def list_task_runs(
    db_path: str,
    *,
    run_type: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """List recorded TaskForge runs with parsed summaries."""
    init_task_tables(db_path)
    clauses: list[str] = []
    values: list[object] = []
    if run_type:
        clauses.append("run_type = ?")
        values.append(str(run_type).strip())
    if status:
        clauses.append("status = ?")
        values.append(str(status).strip())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(max(int(limit), 1))
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT
                run_id,
                run_type,
                trigger_source,
                skill_name,
                status,
                summary_json,
                created_at
            FROM task_runs
            {where_sql}
            ORDER BY created_at DESC, run_id DESC
            LIMIT ?
            """,
            values,
        ).fetchall()
    return [_row_to_task_run(row) for row in rows]


def summarize_task_governance(
    db_path: str,
    *,
    since_days: int = 7,
    reference_now: datetime | None = None,
) -> dict:
    """Summarize TaskForge governance metrics."""
    init_task_tables(db_path)
    current = (reference_now or datetime.now().astimezone()).replace(microsecond=0)
    governance_cutoff = (current - timedelta(days=max(int(since_days), 1))).isoformat(sep=" ")
    stale_cutoff = (current - timedelta(days=7)).isoformat(sep=" ")
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_tasks,
                SUM(CASE WHEN source_type = 'briefing' THEN 1 ELSE 0 END) AS briefing_tasks,
                SUM(CASE WHEN COALESCE(dedupe_key, '') != '' THEN 1 ELSE 0 END) AS deduped_tasks,
                SUM(CASE WHEN COALESCE(parent_task_id, '') != '' THEN 1 ELSE 0 END) AS delegated_task_count,
                SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_tasks,
                SUM(CASE WHEN source_type = 'briefing' AND status = 'done' THEN 1 ELSE 0 END) AS completed_briefing_tasks,
                SUM(
                    CASE
                        WHEN status NOT IN ('done', 'cancelled')
                         AND datetime(updated_at) < datetime(?)
                        THEN 1 ELSE 0
                    END
                ) AS stale_open_tasks
            FROM tasks
            """,
            (stale_cutoff,),
        ).fetchone()
        run_row = conn.execute(
            """
            SELECT
                COUNT(*) AS run_count,
                SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS success_run_count,
                SUM(CASE WHEN status != 'success' THEN 1 ELSE 0 END) AS failed_run_count
            FROM task_runs
            WHERE datetime(created_at) >= datetime(?)
            """,
            (governance_cutoff,),
        ).fetchone()
        inbox_row = conn.execute(
            """
            SELECT
                COUNT(*) AS inbox_total_count,
                SUM(CASE WHEN status = 'new' THEN 1 ELSE 0 END) AS inbox_new_count,
                SUM(CASE WHEN status = 'accepted' THEN 1 ELSE 0 END) AS inbox_accepted_count,
                SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) AS inbox_rejected_count
            FROM task_inbox_items
            """
        ).fetchone()
        event_row = conn.execute(
            """
            SELECT COUNT(*) AS task_event_count
            FROM task_events
            WHERE datetime(created_at) >= datetime(?)
            """,
            (governance_cutoff,),
        ).fetchone()
        project_rows = conn.execute(
            """
            SELECT
                id,
                name,
                status,
                priority,
                target_date,
                owner,
                milestone,
                weekly_goal,
                next_action,
                blocked_reason,
                updated_at
            FROM projects
            WHERE status IN ('active', 'paused')
            ORDER BY updated_at ASC
            LIMIT 5
            """
        ).fetchall()
    assert row is not None
    assert run_row is not None
    assert inbox_row is not None
    assert event_row is not None
    briefing_tasks = int(row["briefing_tasks"] or 0)
    completed_briefing_tasks = int(row["completed_briefing_tasks"] or 0)
    completion_rate = 0.0 if briefing_tasks == 0 else round(completed_briefing_tasks / briefing_tasks, 3)
    return {
        "total_tasks": int(row["total_tasks"] or 0),
        "briefing_tasks": briefing_tasks,
        "deduped_tasks": int(row["deduped_tasks"] or 0),
        "delegated_task_count": int(row["delegated_task_count"] or 0),
        "done_tasks": int(row["done_tasks"] or 0),
        "completed_briefing_tasks": completed_briefing_tasks,
        "briefing_completion_rate": completion_rate,
        "stale_open_tasks": int(row["stale_open_tasks"] or 0),
        "run_count": int(run_row["run_count"] or 0),
        "success_run_count": int(run_row["success_run_count"] or 0),
        "failed_run_count": int(run_row["failed_run_count"] or 0),
        "inbox_total_count": int(inbox_row["inbox_total_count"] or 0),
        "inbox_new_count": int(inbox_row["inbox_new_count"] or 0),
        "inbox_accepted_count": int(inbox_row["inbox_accepted_count"] or 0),
        "inbox_rejected_count": int(inbox_row["inbox_rejected_count"] or 0),
        "task_event_count": int(event_row["task_event_count"] or 0),
        "stale_projects": [dict(item) for item in project_rows],
    }


def build_governance_scorecard(governance: dict) -> dict:
    """Build a deterministic TaskForge governance scorecard."""
    inbox_discipline = _score_inbox_discipline(governance)
    execution_focus = _score_execution_focus(governance)
    project_clarity = _score_project_clarity(governance)
    completion_hygiene = _score_completion_hygiene(governance)
    overall = round(
        (
            inbox_discipline["score"]
            + execution_focus["score"]
            + project_clarity["score"]
            + completion_hygiene["score"]
        )
        / 4
    )
    return {
        "governance_score": overall,
        "inbox_discipline_score": inbox_discipline["score"],
        "execution_focus_score": execution_focus["score"],
        "project_clarity_score": project_clarity["score"],
        "completion_hygiene_score": completion_hygiene["score"],
        "scorecard": {
            "inbox_discipline": inbox_discipline,
            "execution_focus": execution_focus,
            "project_clarity": project_clarity,
            "completion_hygiene": completion_hygiene,
        },
    }


def build_governance_snapshot(
    db_path: str,
    *,
    since_days: int = 7,
    project_limit: int = 5,
    reference_now: datetime | None = None,
) -> dict:
    """Return the canonical governance snapshot contract for TaskForge."""
    governance = summarize_task_governance(db_path, since_days=since_days, reference_now=reference_now)
    governance["project_controls"] = list_project_controls(db_path, limit=project_limit, reference_now=reference_now)
    governance.update(build_governance_scorecard(governance))
    return governance


def build_completion_feedback(
    db_path: str,
    *,
    now: datetime | None = None,
) -> dict:
    """计算完成反馈统计：本周完成数、连续完成天数、与上周对比。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    current_date = current.date()
    # 本周完成数（周一起算）
    week_start = current_date - timedelta(days=current_date.weekday())
    last_week_start = week_start - timedelta(days=7)
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        this_week = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status='done' AND completed_at >= ?",
            (week_start.isoformat(),),
        ).fetchone()[0]
        last_week = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE status='done' AND completed_at >= ? AND completed_at < ?",
            (last_week_start.isoformat(), week_start.isoformat()),
        ).fetchone()[0]
        # 连续完成天数（从今天往回数，每天至少完成 1 个任务）
        streak = 0
        for offset in range(30):
            check_date = (current_date - timedelta(days=offset)).isoformat()
            next_date = (current_date - timedelta(days=offset - 1)).isoformat()
            day_count = conn.execute(
                "SELECT COUNT(*) FROM tasks WHERE status='done' AND completed_at >= ? AND completed_at < ?",
                (check_date, next_date),
            ).fetchone()[0]
            if day_count > 0:
                streak += 1
            else:
                break
        # 本周完成任务的总预估时间
        total_minutes = conn.execute(
            "SELECT COALESCE(SUM(estimated_minutes), 0) FROM tasks WHERE status='done' AND completed_at >= ?",
            (week_start.isoformat(),),
        ).fetchone()[0]
    delta = this_week - last_week
    trend = "上升" if delta > 0 else ("下降" if delta < 0 else "持平")
    return {
        "generated_at": current.isoformat(),
        "this_week_completed": this_week,
        "last_week_completed": last_week,
        "week_delta": delta,
        "trend": trend,
        "streak_days": streak,
        "this_week_minutes": total_minutes,
    }


def build_today_plan_snapshot(
    db_path: str,
    *,
    limit: int = 5,
    focus_budget: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Return the canonical planning snapshot for today's TaskForge execution."""
    current_time = (now or datetime.now().astimezone()).replace(microsecond=0)
    budget = {**DEFAULT_FOCUS_BUDGET, **dict(focus_budget or {})}
    inbox_triage = list_inbox_items(db_path, status="new", limit=limit)
    open_tasks = list_tasks(db_path, limit=max(limit * 4, 12), include_done=False)
    # 过滤已暂缓(snooze)的任务——暂缓期内不出现在 Today Plan
    today_iso = current_time.date().isoformat()
    open_tasks = [
        t for t in open_tasks
        if not (t.get("snooze_until") and t["snooze_until"] > today_iso)
    ]
    blocked_tasks: list[dict] = []
    runnable_tasks: list[dict] = []
    for task in open_tasks:
        blocker_summary = summarize_task_blockers(db_path, task["id"])
        task_with_blockers = {**task, "blocker_summary": blocker_summary}
        if blocker_summary["is_blocked"]:
            blocked_tasks.append(task_with_blockers)
        else:
            runnable_tasks.append(task_with_blockers)

    all_in_progress = [item for item in runnable_tasks if item["status"] == "in_progress"]
    continue_now = all_in_progress[: int(budget["max_in_progress"])]
    finish_today: list[dict] = []
    start_today: list[dict] = []
    stretch: list[dict] = []
    today = current_time.date().isoformat()
    selected_ids = {item["id"] for item in continue_now}

    for task in runnable_tasks:
        if task["id"] in selected_ids:
            continue
        if task.get("due_date") and task["due_date"] <= today:
            finish_today.append(task)
            selected_ids.add(task["id"])
            continue
        if task["priority"] in {"P0", "P1"} and len(start_today) < int(budget["max_new_starts"]):
            start_today.append(task)
            selected_ids.add(task["id"])
            continue
        if len(stretch) < limit:
            stretch.append(task)

    project_controls = list_project_controls(db_path, limit=20)
    execution_queue = compress_execution_queue(
        continue_now=continue_now,
        finish_today=finish_today,
        start_today=start_today,
        stretch=stretch,
        project_controls=project_controls,
        generated_at=current_time.isoformat(),
        max_commitments=int(budget["max_commitments"]),
    )
    period_key = current_time.date().isoformat()
    commitment_summary = summarize_commitments(
        db_path,
        scope="daily",
        period_key=period_key,
        reference_now=current_time,
    )
    overload = {
        "in_progress_overflow": max(len(all_in_progress) - int(budget["max_in_progress"]), 0),
        "new_start_overflow": max(len([item for item in runnable_tasks if item["priority"] in {"P0", "P1"}]) - int(budget["max_new_starts"]), 0),
        "queue_overflow": max((len(continue_now) + len(finish_today) + len(start_today)) - int(budget["max_commitments"]), 0),
        "blocked_count": len(blocked_tasks),
    }
    # 工时预算计算
    total_estimated = sum(
        item.get("estimated_minutes", 0) or 0
        for item in (continue_now + finish_today + start_today)
    )
    workload = {
        "total_estimated_minutes": total_estimated,
        "budget_minutes": DEFAULT_DAILY_BUDGET_MINUTES,
        "remaining_minutes": max(DEFAULT_DAILY_BUDGET_MINUTES - total_estimated, 0),
        "over_budget": total_estimated > DEFAULT_DAILY_BUDGET_MINUTES,
    }
    return {
        "generated_at": current_time.isoformat(),
        "inbox_triage": inbox_triage,
        "continue_now": continue_now,
        "finish_today": finish_today[:limit],
        "start_today": start_today[:limit],
        "stretch": stretch[:limit],
        "blocked_tasks": blocked_tasks[:limit],
        "project_watch": project_controls[:3],
        "execution_queue": execution_queue,
        "focus_budget": budget,
        "overload": overload,
        "workload": workload,
        "commitment_summary": commitment_summary,
    }


def summarize_infostream_window(
    db_path: str,
    *,
    since_days: int = 0,
    start_date: date | None = None,
    end_date: date | None = None,
    reference_now: datetime | None = None,
) -> dict:
    """Return InfoStream time-windowed aggregates (traces + archive_decisions).

    Two calling conventions:

    1. **Sliding window** (default): pass ``since_days`` (and optionally
       ``reference_now``) to query ``[reference_now - since_days, reference_now)``.
       Used by ``task_weekly_review`` and ``lifelog_weekly_review``.

    2. **Explicit date range**: pass ``start_date`` + ``end_date`` to query
       ``[start_date, end_date)``  (end is exclusive).
       Used by ``lifelog_monthly_review``.

    When either table does not exist yet the function returns zeroed counters for
    that table instead of raising, mirroring the defensive behaviour that
    consumers previously implemented inline.
    """
    # Resolve time window boundaries
    if start_date is not None and end_date is not None:
        # Explicit date range: [start, end)
        start_utc = start_date.isoformat()
        end_utc = (end_date + __import__("datetime").timedelta(days=1)).isoformat()
    else:
        # Sliding window
        now_dt = reference_now or datetime.now().astimezone()
        cutoff_dt = now_dt.replace(microsecond=0) - __import__("datetime").timedelta(days=max(int(since_days), 1))
        start_utc = cutoff_dt.astimezone(__import__("datetime").timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
        # No upper bound needed — use a far-future ceiling
        end_utc = "9999-12-31T23:59:59"

    # Query traces table independently
    trace_defaults = {"daily_success_count": 0, "urgent_success_count": 0, "failed_run_count": 0, "token_input_total": 0, "token_output_total": 0}
    try:
        with _connect(db_path) as conn:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN skill = 'daily-briefing' AND error IS NULL THEN 1 ELSE 0 END) AS daily_success_count,
                    SUM(CASE WHEN skill = 'urgent-scan' AND error IS NULL THEN 1 ELSE 0 END) AS urgent_success_count,
                    SUM(CASE WHEN error IS NOT NULL THEN 1 ELSE 0 END) AS failed_run_count,
                    SUM(COALESCE(token_input, 0)) AS token_input_total,
                    SUM(COALESCE(token_output, 0)) AS token_output_total
                FROM traces
                WHERE STRFTIME('%Y-%m-%d %H:%M:%S', triggered_at) >= ?
                  AND STRFTIME('%Y-%m-%d %H:%M:%S', triggered_at) < ?
                  AND skill IN ('daily-briefing', 'urgent-scan')
                """,
                (start_utc, end_utc),
            ).fetchone()
            trace_result = {
                "daily_success_count": int(dict(row).get("daily_success_count") or 0),
                "urgent_success_count": int(dict(row).get("urgent_success_count") or 0),
                "failed_run_count": int(dict(row).get("failed_run_count") or 0),
                "token_input_total": int(dict(row).get("token_input_total") or 0),
                "token_output_total": int(dict(row).get("token_output_total") or 0),
            }
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        trace_result = dict(trace_defaults)

    # Query archive_decisions table independently
    try:
        with _connect(db_path) as conn:
            archive_row = conn.execute(
                """
                SELECT COUNT(*) AS archive_decision_count
                FROM archive_decisions
                WHERE STRFTIME('%Y-%m-%d %H:%M:%S', created_at) >= ?
                  AND STRFTIME('%Y-%m-%d %H:%M:%S', created_at) < ?
                """,
                (start_utc, end_utc),
            ).fetchone()
            archive_count = int(dict(archive_row).get("archive_decision_count") or 0)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        archive_count = 0

    return {**trace_result, "archive_decision_count": archive_count}


def summarize_task_window_bounded(
    db_path: str,
    *,
    start_date: date,
    end_date: date,
) -> dict:
    """Return TaskForge time-windowed aggregates with explicit [start, end) date range.

    Designed for monthly reviews that need a fixed calendar window rather than a
    sliding ``since_days`` offset.  Returns zeroed counters when the tasks table
    does not exist yet.

    Returns:
        {created_count, completed_count, open_count, high_priority_open_count, overdue_count}

        - ``created_count``: tasks created within [start, end)
        - ``completed_count``: tasks completed within [start, end)
        - ``open_count``: non-done/cancelled tasks that existed before end_date
        - ``high_priority_open_count``: P0/P1 among open_count
        - ``overdue_count``: tasks whose due_date <= end_date (regardless of status)
    """
    start_text = start_date.isoformat()
    end_text = (end_date + __import__("datetime").timedelta(days=1)).isoformat()
    snapshot_day = end_date.isoformat()
    defaults = {
        "created_count": 0,
        "completed_count": 0,
        "open_count": 0,
        "high_priority_open_count": 0,
        "overdue_count": 0,
    }
    try:
        init_task_tables(db_path)
        with _connect(db_path) as conn:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN datetime(created_at) >= datetime(?) AND datetime(created_at) < datetime(?) THEN 1 ELSE 0 END) AS created_count,
                    SUM(CASE WHEN COALESCE(completed_at, '') != '' AND datetime(completed_at) >= datetime(?) AND datetime(completed_at) < datetime(?) THEN 1 ELSE 0 END) AS completed_count,
                    SUM(
                        CASE
                            WHEN status NOT IN ('done', 'cancelled')
                             AND datetime(created_at) < datetime(?)
                            THEN 1 ELSE 0
                        END
                    ) AS open_count,
                    SUM(
                        CASE
                            WHEN status NOT IN ('done', 'cancelled')
                             AND priority IN ('P0', 'P1')
                             AND datetime(created_at) < datetime(?)
                            THEN 1 ELSE 0
                        END
                    ) AS high_priority_open_count,
                    SUM(
                        CASE
                            WHEN COALESCE(due_date, '') != ''
                             AND due_date <= ?
                            THEN 1 ELSE 0
                        END
                    ) AS overdue_count
                FROM tasks
                """,
                (start_text, end_text, start_text, end_text, end_text, end_text, snapshot_day),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return dict(defaults)
    return {
        "created_count": int(dict(row).get("created_count") or 0),
        "completed_count": int(dict(row).get("completed_count") or 0),
        "open_count": int(dict(row).get("open_count") or 0),
        "high_priority_open_count": int(dict(row).get("high_priority_open_count") or 0),
        "overdue_count": int(dict(row).get("overdue_count") or 0),
    }


def build_run_delta(*, latest: dict | None, previous: dict | None, fields: tuple[str, ...]) -> dict:
    """Compute numeric delta between two consecutive task-run summaries.

    This is a pure utility that multiple TaskForge consumers (autopilot history,
    control history) previously re-implemented identically.  Centralising it
    here prevents drift between dashboard / weekly-review / autopilot views.
    """
    if latest is None or previous is None:
        return {"status": "insufficient_history", "changes": {}}
    latest_summary = dict(latest.get("summary", {}) or {})
    previous_summary = dict(previous.get("summary", {}) or {})
    return {
        "status": "ok",
        "changes": {
            field: int(latest_summary.get(field, 0) or 0) - int(previous_summary.get(field, 0) or 0)
            for field in fields
        },
    }


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(db_path).expanduser())
    conn.row_factory = sqlite3.Row
    return conn


def summarize_project_control(
    db_path: str,
    *,
    project_id: str,
    limit: int = 5,
    reference_now: datetime | None = None,
) -> dict:
    """Return project-level control signals (health, lifecycle, next_action).

    Designed for cockpit/operator consumers that need a deterministic derivation
    of project health without re-implementing the health/lifecycle/next_action
    rules inline.  Uses the same semantics previously held in
    ``services.app.project_review.build_project_control``.
    """
    from services.app.task_next_action import (
        compile_project_next_action,
        derive_project_lifecycle,
    )

    review = summarize_project(db_path, project_id, limit=limit, reference_now=reference_now)
    summary = dict(review.get("summary", {}) or {})
    focus_tasks = list(review.get("focus_tasks", []) or [])
    overdue_tasks = list(review.get("overdue_tasks", []) or [])
    project = dict(review.get("project", {}) or {})

    has_next_action = bool(focus_tasks)
    health = "on_track"
    if overdue_tasks:
        health = "at_risk"
    elif project.get("blocked_reason"):
        health = "blocked"
    elif int(summary.get("blocked_task_count", 0) or 0) > 0:
        health = "blocked"
    elif summary.get("stale_open_count", 0):
        health = "stalled"
    elif not has_next_action and summary.get("open_task_count", 0) == 0 and project.get("status") == "active":
        health = "idle"

    return {
        "health": health,
        "lifecycle_stage": derive_project_lifecycle(project=project, summary=summary, focus_tasks=focus_tasks),
        "has_next_action": has_next_action,
        "overdue_count": len(overdue_tasks),
        "stale_open_count": int(summary.get("stale_open_count", 0) or 0),
        "focus_count": len(focus_tasks),
        "blocked_task_count": int(summary.get("blocked_task_count", 0) or 0),
        "blocked_reason": str(project.get("blocked_reason", "") or ""),
        "next_action": compile_project_next_action(
            project=project,
            summary=summary,
            focus_tasks=focus_tasks,
            overdue_tasks=overdue_tasks,
        ),
    }


def list_project_controls(
    db_path: str,
    *,
    limit: int = 5,
    reference_now: datetime | None = None,
) -> list[dict]:
    """Return lightweight control summaries for multiple projects.

    Batch variant of ``summarize_project_control``.  For each project, calls
    ``summarize_project`` + ``summarize_project_control`` internally so consumers
    don't need to orchestrate the N+1 query themselves.
    """
    projects = list_projects(db_path, limit=limit)
    controls: list[dict] = []
    for project in projects:
        review = summarize_project(db_path, project["id"], limit=3, reference_now=reference_now)
        controls.append(
            {
                "project": review["project"],
                "control": summarize_project_control(
                    db_path,
                    project_id=project["id"],
                    limit=3,
                    reference_now=reference_now,
                ),
            }
        )
    return controls


def summarize_execution_classification(
    db_path: str,
    *,
    limit: int = 5,
    reference_now: datetime,
    due_soon_days: int = 3,
) -> dict:
    """Classify open tasks into execution categories: must-do / should-progress / can-defer.

    Replaces the consumer-side ``build_daily_execution_loop`` that previously
    hard-coded ``datetime.now().date()`` and could not be tested with a fixed
    clock.  All date comparisons now use ``reference_now`` passed by the caller.

    Returns:
        {must_do_today, should_progress_this_week, can_defer, must_do_count}
    """
    focus_tasks = list_tasks(db_path, limit=limit, include_done=False)
    overdue_tasks = list_tasks(db_path, limit=limit, overdue_only=True)
    task_summary = summarize_tasks(db_path)

    today = reference_now.date()
    must_do_ids: set[str] = set()
    must_do_today: list[dict] = []
    should_progress: list[dict] = []
    can_defer: list[dict] = []

    for task in focus_tasks:
        task_id = str(task.get("id", "") or "")
        due_date = str(task.get("due_date", "") or "")
        priority = str(task.get("priority", "") or "")
        status = str(task.get("status", "") or "")
        if task_id and any(task_id == item.get("id") for item in overdue_tasks):
            must_do_ids.add(task_id)
            must_do_today.append(task)
            continue
        if due_date and due_date <= today.isoformat():
            must_do_ids.add(task_id)
            must_do_today.append(task)
            continue
        if priority in {"P0", "P1"} or status == "in_progress":
            should_progress.append(task)
            continue
        can_defer.append(task)

    # Only promote tasks to should_progress when there are high-priority open tasks,
    # matching the original consumer-side fallback in task_review.py:191.
    if focus_tasks and not should_progress and task_summary.get("high_priority_open_count", 0) > 0:
        should_progress = focus_tasks[: min(3, len(focus_tasks))]

    return {
        "must_do_today": must_do_today[:3],
        "should_progress_this_week": should_progress[:5],
        "can_defer": can_defer[:5],
        "must_do_count": len(must_do_today),
    }


def summarize_taskforge_weekly(
    db_path: str,
    *,
    since_days: int = 7,
    reference_now: datetime,
    focus_limit: int = 5,
    done_limit: int = 5,
) -> dict:
    """Unified TaskForge weekly summary for consumer-side weekly reviews.

    Combines time-window aggregates (created/completed/cancelled in window)
    with current-state snapshot (open/high-priority/overdue counts) and
    lightweight focus/done task lists.  Replaces the duplicated
    ``_summarize_taskforge`` in ``task_weekly_review.py`` and
    ``_safe_taskforge`` in ``lifelog_weekly_review.py``.

    Returns zeroed counters when the tasks table does not exist yet.
    """
    try:
        window = summarize_task_window(
            db_path,
            since_days=since_days,
            reference_now=reference_now,
        )
        task_summary = summarize_tasks(db_path)
        focus_tasks = list_tasks(db_path, include_done=False, limit=focus_limit)
        recent_done = list_tasks_done_since(
            db_path,
            since_days=since_days,
            limit=done_limit,
            reference_now=reference_now,
        )
    except Exception:
        # Graceful fallback when tables are missing
        return {
            "created_count": 0,
            "completed_count": 0,
            "cancelled_count": 0,
            "open_count": 0,
            "high_priority_open_count": 0,
            "overdue_open_count": 0,
            "briefing_task_count": 0,
            "briefing_done_count": 0,
            "briefing_completion_rate": 0.0,
            "focus_tasks": [],
            "recent_done": [],
        }

    briefing_task_count = window.get("briefing_task_count", 0)
    briefing_done_count = window.get("briefing_done_count", 0)
    briefing_completion_rate = (
        0.0 if briefing_task_count == 0 else round(briefing_done_count / briefing_task_count, 3)
    )

    return {
        "created_count": window["created_count"],
        "completed_count": window["completed_count"],
        "cancelled_count": window["cancelled_count"],
        "open_count": task_summary["open_count"],
        "high_priority_open_count": task_summary["high_priority_open_count"],
        "overdue_open_count": task_summary["overdue_count"],
        "briefing_task_count": briefing_task_count,
        "briefing_done_count": briefing_done_count,
        "briefing_completion_rate": briefing_completion_rate,
        "focus_tasks": [
            {
                "id": t["id"],
                "title": t["title"],
                "priority": t["priority"],
                "due_date": t["due_date"],
                "project_id": t["project_id"],
            }
            for t in focus_tasks
        ],
        "recent_done": [
            {
                "id": t["id"],
                "title": t["title"],
                "completed_at": t.get("completed_at", ""),
            }
            for t in recent_done
        ],
    }


def compress_execution_queue(
    *,
    continue_now: list[dict],
    finish_today: list[dict],
    start_today: list[dict],
    stretch: list[dict],
    project_controls: list[dict],
    generated_at: str,
    max_commitments: int,
) -> list[dict]:
    """Compress planner outputs into one scored execution queue."""
    project_by_id = {
        str(item["project"]["id"]): item["control"]
        for item in project_controls
        if str(item.get("project", {}).get("id", "") or "")
    }
    candidates: list[dict] = []
    for lane_name, items in (
        ("continue", continue_now),
        ("finish", finish_today),
        ("start", start_today),
        ("stretch", stretch),
    ):
        for item in items:
            score = _score_task_for_queue(
                item=item,
                lane_name=lane_name,
                generated_at=generated_at,
                project_control=project_by_id.get(str(item.get("project_id", "") or "")),
            )
            candidates.append(
                {
                    "lane": lane_name,
                    "id": item["id"],
                    "title": item["title"],
                    "priority": item["priority"],
                    "status": item["status"],
                    "due_date": item.get("due_date", ""),
                    "queue_score": score,
                }
            )
    ordered = sorted(
        candidates,
        key=lambda item: (
            -int(item["queue_score"]),
            0 if item.get("due_date") else 1,
            str(item.get("due_date", "") or ""),
            str(item.get("title", "") or ""),
        ),
    )[: max(int(max_commitments), 1)]
    return [
        {
            "slot": index + 1,
            **item,
        }
        for index, item in enumerate(ordered)
    ]


def _score_task_for_queue(*, item: dict, lane_name: str, generated_at: str, project_control: dict | None) -> int:
    lane_base = {"continue": 120, "finish": 110, "start": 90, "stretch": 60}.get(lane_name, 50)
    priority_bonus = {"P0": 40, "P1": 30, "P2": 15, "P3": 5}.get(str(item.get("priority", "") or ""), 0)
    score = lane_base + priority_bonus
    due_date_text = str(item.get("due_date", "") or "")
    if due_date_text:
        due_date = datetime.fromisoformat(f"{due_date_text}T00:00:00").date()
        current_date = datetime.fromisoformat(generated_at).date()
        delta = (due_date - current_date).days
        if delta < 0:
            score += 50
        elif delta == 0:
            score += 40
        elif delta <= 2:
            score += 20
    updated_text = str(item.get("updated_at", "") or "")
    if updated_text:
        updated_at = _normalize_comparable_datetime(datetime.fromisoformat(updated_text))
        generated = _normalize_comparable_datetime(datetime.fromisoformat(generated_at))
        if updated_at <= generated - __import__("datetime").timedelta(days=7):
            score += 20
        elif updated_at <= generated - __import__("datetime").timedelta(days=3):
            score += 10
    if project_control:
        health_bonus = {
            "blocked": 25,
            "at_risk": 20,
            "stalled": 15,
            "executing": 10,
        }.get(str(project_control.get("lifecycle_stage", "") or ""), 0)
        health_bonus += {
            "blocked": 20,
            "at_risk": 15,
            "stalled": 10,
        }.get(str(project_control.get("health", "") or ""), 0)
        score += health_bonus
    return int(score)


def _normalize_comparable_datetime(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _score_inbox_discipline(governance: dict) -> dict:
    total = int(governance.get("inbox_total_count", 0) or 0)
    new_count = int(governance.get("inbox_new_count", 0) or 0)
    triaged_count = int(governance.get("inbox_accepted_count", 0) or 0) + int(governance.get("inbox_rejected_count", 0) or 0)
    if total <= 0:
        score = 100
        summary = "当前没有待治理 Inbox 积压。"
    else:
        triage_rate = triaged_count / max(total, 1)
        score = _clamp_score(round(40 + (triage_rate * 60) - min(new_count * 6, 30)))
        summary = f"已 triage {triaged_count}/{total}，仍有 {new_count} 条待分流。"
    return {"label": "Inbox Discipline", "score": score, "summary": summary}


def _score_execution_focus(governance: dict) -> dict:
    total_tasks = int(governance.get("total_tasks", 0) or 0)
    done_tasks = int(governance.get("done_tasks", 0) or 0)
    stale_open_tasks = int(governance.get("stale_open_tasks", 0) or 0)
    open_tasks = max(total_tasks - done_tasks, 0)
    weekly_capacity = int(DEFAULT_FOCUS_BUDGET["max_commitments"])
    overflow = max(open_tasks - weekly_capacity, 0)
    stale_ratio = stale_open_tasks / max(open_tasks, 1)
    score = _clamp_score(round(100 - (stale_ratio * 60) - (overflow * 5)))
    summary = f"未完成 {open_tasks} 项，陈旧 {stale_open_tasks} 项，超出建议容量 {overflow} 项。"
    return {"label": "Execution Focus", "score": score, "summary": summary}


def _score_project_clarity(governance: dict) -> dict:
    project_controls = list(governance.get("project_controls", []) or [])
    if not project_controls:
        return {"label": "Project Clarity", "score": 100, "summary": "当前没有活跃项目，项目层无额外负担。"}
    clear_count = sum(1 for item in project_controls if item.get("control", {}).get("next_action"))
    blocked_count = sum(1 for item in project_controls if item.get("control", {}).get("health") == "blocked")
    stalled_count = sum(
        1
        for item in project_controls
        if item.get("control", {}).get("health") in {"stalled", "idle"}
    )
    total = len(project_controls)
    score = _clamp_score(round(50 + (clear_count / total) * 50 - (blocked_count * 10) - (stalled_count * 5)))
    summary = f"{clear_count}/{total} 个项目有明确 next action，blocked {blocked_count}，stalled/idle {stalled_count}。"
    return {"label": "Project Clarity", "score": score, "summary": summary}


def _score_completion_hygiene(governance: dict) -> dict:
    total_tasks = int(governance.get("total_tasks", 0) or 0)
    done_tasks = int(governance.get("done_tasks", 0) or 0)
    cancelled_count = int(governance.get("inbox_rejected_count", 0) or 0)
    briefing_completion_rate = float(governance.get("briefing_completion_rate", 0.0) or 0.0)
    if total_tasks <= 0:
        return {"label": "Completion Hygiene", "score": 100, "summary": "当前没有任务存量，完成面干净。"}
    done_ratio = done_tasks / total_tasks
    cancel_ratio = cancelled_count / total_tasks
    score = _clamp_score(round(40 + (done_ratio * 40) + (briefing_completion_rate * 20) - (cancel_ratio * 20)))
    summary = f"完成 {done_tasks}/{total_tasks}，晨报闭环率 {briefing_completion_rate}，拒绝 Inbox 占比 {round(cancel_ratio, 3)}。"
    return {"label": "Completion Hygiene", "score": score, "summary": summary}


def _clamp_score(value: int) -> int:
    return max(0, min(int(value), 100))


def _build_task_id(now_text: str) -> str:
    return f"task-{now_text[:10].replace('-', '')}-{uuid4().hex[:8]}"


def _build_project_id(now_text: str) -> str:
    return f"project-{now_text[:10].replace('-', '')}-{uuid4().hex[:8]}"


def _build_inbox_id(now_text: str) -> str:
    return f"inbox-{now_text[:10].replace('-', '')}-{uuid4().hex[:8]}"


def _build_event_id(now_text: str) -> str:
    return f"event-{now_text[:10].replace('-', '')}-{uuid4().hex[:8]}"


def _normalize_status(status: str) -> str:
    normalized = str(status or "").strip()
    if normalized not in TASK_STATUSES:
        raise ValueError(f"不支持的任务状态: {status}")
    return normalized


def _normalize_priority(priority: str) -> str:
    normalized = str(priority or "").strip().upper()
    if normalized not in TASK_PRIORITIES:
        raise ValueError(f"不支持的任务优先级: {priority}")
    return normalized


def _normalize_project_status(status: str) -> str:
    normalized = str(status or "").strip()
    if normalized not in PROJECT_STATUSES:
        raise ValueError(f"不支持的项目状态: {status}")
    return normalized


def _normalize_inbox_status(status: str) -> str:
    normalized = str(status or "").strip()
    if normalized not in INBOX_STATUSES:
        raise ValueError(f"不支持的收件箱状态: {status}")
    return normalized


def _normalize_dedupe_key(value: str | None) -> str:
    return str(value or "").strip()


def normalize_similarity_key(value: str | None) -> str:
    text = str(value or "").strip().casefold()
    if not text:
        return ""
    for prefix in ("调研：", "尽快跟进：", "跟进：", "处理："):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    return "".join(char for char in text if char.isalnum())


def _validate_transition(current_status: str, next_status: str) -> None:
    allowed = {
        "pending": {"pending", "in_progress", "done", "cancelled"},
        "in_progress": {"in_progress", "done", "cancelled", "pending"},
        "done": {"done", "pending"},
        "cancelled": {"cancelled", "pending"},
    }
    if next_status not in allowed.get(current_status, {current_status}):
        raise ValueError(f"非法状态流转: {current_status} -> {next_status}")


def _json_dumps(payload: dict) -> str:
    import json
    return json.dumps(payload, ensure_ascii=False)


def _json_loads(payload_text: str | None) -> dict:
    import json
    if not payload_text:
        return {}
    return json.loads(payload_text)


def _normalize_due_date(value: str | None) -> str:
    if value is None or str(value).strip() == "":
        return ""
    normalized = str(value).strip()
    try:
        date.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"无效的截止日期: {value}") from exc
    return normalized


def _normalize_recurrence_rule(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return ""
    if normalized not in {"daily", "weekly", "monthly"}:
        raise ValueError(f"不支持的 recurrence_rule: {value}")
    return normalized


def _resolve_recurrence_anchor_date(value: str | None, *, due_date: str, now: datetime | None) -> str:
    candidate = _normalize_due_date(value)
    if candidate:
        return candidate
    if due_date:
        return due_date
    return (now or datetime.now().astimezone()).date().isoformat()


def _derive_recurrence_next_date(recurrence_rule: str, *, anchor_date: str) -> str:
    if not recurrence_rule:
        return ""
    current = date.fromisoformat(anchor_date)
    if recurrence_rule == "daily":
        return date.fromordinal(current.toordinal() + 1).isoformat()
    if recurrence_rule == "weekly":
        return date.fromordinal(current.toordinal() + 7).isoformat()
    year = current.year + (1 if current.month == 12 else 0)
    month = 1 if current.month == 12 else current.month + 1
    day = min(current.day, _days_in_month(year, month))
    return date(year, month, day).isoformat()


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    if month == 1:
        next_month = date(year, month + 1, 1)
    elif month < 12:
        next_month = date(year, month + 1, 1)
    else:
        next_month = date(year + 1, 1, 1)
    current = date(year, month, 1)
    return next_month.toordinal() - current.toordinal()


def _normalize_timestamp(now: datetime | None) -> str:
    return (now or datetime.now().astimezone()).replace(microsecond=0).isoformat()


def _build_order_sql(status: str | None) -> str:
    if status == "done":
        return "completed_at DESC, updated_at DESC, created_at DESC"
    if status == "cancelled":
        return "updated_at DESC, created_at DESC"
    return """
        CASE status
            WHEN 'in_progress' THEN 0
            WHEN 'pending' THEN 1
            WHEN 'done' THEN 2
            ELSE 3
        END,
        CASE
            WHEN COALESCE(due_date, '') = '' THEN 1
            ELSE 0
        END,
        due_date ASC,
        CASE priority
            WHEN 'P0' THEN 0
            WHEN 'P1' THEN 1
            WHEN 'P2' THEN 2
            ELSE 3
        END,
        created_at DESC
    """


def _row_to_task(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
        "priority": row["priority"],
        "project_id": row["project_id"],
        "parent_task_id": row["parent_task_id"],
        "inbox_item_id": row["inbox_item_id"],
        "due_date": row["due_date"],
        "source_type": row["source_type"],
        "source_ref": row["source_ref"],
        "dedupe_key": row["dedupe_key"],
        "progress_note": row["progress_note"],
        "blocked_reason": row["blocked_reason"],
        "recurrence_rule": row["recurrence_rule"],
        "recurrence_anchor_date": row["recurrence_anchor_date"],
        "recurrence_next_date": row["recurrence_next_date"],
        "recurrence_source_task_id": row["recurrence_source_task_id"],
        "created_at": row["created_at"],
        "first_seen_at": row["first_seen_at"],
        "last_seen_at": row["last_seen_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "tags": row["tags"],
        "estimated_minutes": row["estimated_minutes"],
        "snooze_until": row["snooze_until"],
    }


def _build_commitment_id(scope: str, period_key: str, commitment_type: str, task_id: str) -> str:
    return f"commitment:{scope}:{period_key}:{commitment_type}:{task_id}"


def _is_commitment_period_closed(*, scope: str, period_key: str, reference_now: datetime | None) -> bool:
    current_date = (reference_now or datetime.now().astimezone()).date()
    if scope == "daily":
        return date.fromisoformat(period_key) < current_date
    if scope == "weekly":
        year_text, week_text = period_key.split("-W", maxsplit=1)
        return date.fromisocalendar(int(year_text), int(week_text), 7) < current_date
    return False


def _row_to_project(row: sqlite3.Row) -> dict:
    item = {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "status": row["status"],
        "priority": row["priority"],
        "target_date": row["target_date"],
        "owner": row["owner"],
        "milestone": row["milestone"],
        "weekly_goal": row["weekly_goal"],
        "next_action": row["next_action"],
        "blocked_reason": row["blocked_reason"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if "task_count" in row.keys():
        item["task_count"] = int(row["task_count"] or 0)
    if "open_task_count" in row.keys():
        item["open_task_count"] = int(row["open_task_count"] or 0)
    if "done_task_count" in row.keys():
        item["done_task_count"] = int(row["done_task_count"] or 0)
    return item


def _find_inbox_item_by_dedupe_key(db_path: str, dedupe_key: str) -> dict | None:
    normalized = _normalize_dedupe_key(dedupe_key)
    if not normalized:
        return None
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                id, title, description, priority, source_type, source_ref, dedupe_key,
                project_hint, policy_action, policy_reason, recommended_project_id,
                similarity_key, merge_count, urgency_score,
                status, accepted_task_id, first_seen_at, last_seen_at,
                triaged_at, created_at, updated_at
            FROM task_inbox_items
            WHERE dedupe_key = ?
            """,
            (normalized,),
        ).fetchone()
    return _row_to_inbox_item(row) if row else None


def _find_inbox_item_by_similarity_key(db_path: str, similarity_key: str) -> dict | None:
    normalized = normalize_similarity_key(similarity_key)
    if not normalized:
        return None
    init_task_tables(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                id, title, description, priority, source_type, source_ref, dedupe_key,
                project_hint, policy_action, policy_reason, recommended_project_id,
                similarity_key, merge_count, urgency_score,
                status, accepted_task_id, first_seen_at, last_seen_at,
                triaged_at, created_at, updated_at
            FROM task_inbox_items
            WHERE similarity_key = ?
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (normalized,),
        ).fetchone()
    return _row_to_inbox_item(row) if row else None


def _row_to_inbox_item(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "priority": row["priority"],
        "source_type": row["source_type"],
        "source_ref": row["source_ref"],
        "dedupe_key": row["dedupe_key"],
        "project_hint": row["project_hint"],
        "policy_action": row["policy_action"],
        "policy_reason": row["policy_reason"],
        "recommended_project_id": row["recommended_project_id"],
        "similarity_key": row["similarity_key"],
        "merge_count": int(row["merge_count"] or 0),
        "urgency_score": int(row["urgency_score"] or 0),
        "status": row["status"],
        "accepted_task_id": row["accepted_task_id"],
        "first_seen_at": row["first_seen_at"],
        "last_seen_at": row["last_seen_at"],
        "triaged_at": row["triaged_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_task_event(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "event_type": row["event_type"],
        "payload": _json_loads(row["payload_json"]),
        "created_at": row["created_at"],
    }


def _row_to_task_run(row: sqlite3.Row) -> dict:
    return {
        "run_id": row["run_id"],
        "run_type": row["run_type"],
        "trigger_source": row["trigger_source"],
        "skill_name": row["skill_name"],
        "status": row["status"],
        "summary": _json_loads(row["summary_json"]),
        "created_at": row["created_at"],
    }
