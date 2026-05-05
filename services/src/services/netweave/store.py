"""NetWeave 关系管理的确定性存储层。

今晚先落 MVP：
1. 联系人基础信息
2. 互动记录
3. 基于维护周期的到期/逾期关系摘要

这里刻意不做完整 CRM，不做复杂标签系统，不做外部 Contacts 同步。
先把 shared fact DB 里的最小闭环搭起来，后面再往外扩。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)


NETWEAVE_SCHEMA_NAME = "services.netweave.store"
NETWEAVE_SCHEMA_VERSION = 3
CONTACT_IMPORTANCE_LEVELS = ("high", "medium", "low")
CONTACT_STATUS_LEVELS = ("active", "paused", "archived")
INTERACTION_SENTIMENT_LEVELS = ("positive", "neutral", "negative")
REVIEW_SESSION_STATUS_LEVELS = ("open", "closed")
RELATIONSHIP_DECISION_LEVELS = ("now", "this_week", "watch", "pause", "archive_candidate")


def init_netweave_tables(db_path: str) -> None:
    """初始化 NetWeave 所需的数据表。"""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, NETWEAVE_SCHEMA_NAME, NETWEAVE_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS netweave_contacts (
                id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                nickname TEXT DEFAULT '',
                relationship_type TEXT NOT NULL DEFAULT 'friend',
                importance TEXT NOT NULL DEFAULT 'medium',
                status TEXT NOT NULL DEFAULT 'active',
                primary_channel TEXT DEFAULT '',
                relationship_goal TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                dedupe_key TEXT DEFAULT '',
                maintenance_interval_days INTEGER NOT NULL DEFAULT 30,
                interaction_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_interaction_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_contacts_status_importance
            ON netweave_contacts(status, importance, updated_at DESC)
            """
        )
        ensure_table_column(conn, "netweave_contacts", "dedupe_key", "TEXT DEFAULT ''")
        ensure_table_column(conn, "netweave_contacts", "merged_into_contact_id", "TEXT DEFAULT ''")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_contacts_dedupe_key
            ON netweave_contacts(dedupe_key)
            """
        )
        conn.execute(
            """
            UPDATE netweave_contacts
            SET dedupe_key = CASE
                WHEN COALESCE(TRIM(primary_channel), '') = '' THEN LOWER(TRIM(full_name))
                ELSE LOWER(TRIM(full_name)) || '|' || LOWER(TRIM(primary_channel))
            END
            WHERE COALESCE(dedupe_key, '') = ''
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS netweave_interactions (
                id TEXT PRIMARY KEY,
                contact_id TEXT NOT NULL,
                channel TEXT DEFAULT '',
                summary TEXT NOT NULL,
                sentiment TEXT NOT NULL DEFAULT 'neutral',
                follow_up_date TEXT DEFAULT '',
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_interactions_contact_occurred
            ON netweave_interactions(contact_id, occurred_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS netweave_contact_aliases (
                id TEXT PRIMARY KEY,
                contact_id TEXT NOT NULL,
                alias_type TEXT NOT NULL,
                alias_value TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_netweave_contact_aliases_unique
            ON netweave_contact_aliases(contact_id, alias_type, alias_value)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_contact_aliases_alias
            ON netweave_contact_aliases(alias_value, alias_type)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS netweave_review_sessions (
                id TEXT PRIMARY KEY,
                review_type TEXT NOT NULL DEFAULT 'operator_review',
                status TEXT NOT NULL DEFAULT 'open',
                summary_json TEXT NOT NULL DEFAULT '{}',
                queue_snapshot_json TEXT NOT NULL DEFAULT '[]',
                review_markdown TEXT NOT NULL DEFAULT '',
                opened_at TEXT NOT NULL,
                closed_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_review_sessions_status_opened
            ON netweave_review_sessions(status, opened_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS netweave_review_decisions (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                contact_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_review_decisions_session_created
            ON netweave_review_decisions(session_id, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_netweave_review_decisions_session_contact_created
            ON netweave_review_decisions(session_id, contact_id, created_at DESC)
            """
        )
        record_schema_version(conn, NETWEAVE_SCHEMA_NAME, NETWEAVE_SCHEMA_VERSION)
        conn.commit()


def create_contact(
    db_path: str,
    *,
    full_name: str,
    nickname: str = "",
    relationship_type: str = "friend",
    importance: str = "medium",
    status: str = "active",
    primary_channel: str = "",
    relationship_goal: str = "",
    notes: str = "",
    maintenance_interval_days: int = 30,
    now: datetime | None = None,
) -> dict:
    """创建一个联系人。"""
    init_netweave_tables(db_path)
    current = _normalize_datetime(now)
    normalized_full_name = str(full_name or "").strip()
    if not normalized_full_name:
        raise ValueError("full_name 不能为空")

    normalized_importance = _normalize_choice(importance, CONTACT_IMPORTANCE_LEVELS, default="medium")
    normalized_status = _normalize_choice(status, CONTACT_STATUS_LEVELS, default="active")
    normalized_primary_channel = str(primary_channel or "").strip()
    dedupe_key = _build_contact_dedupe_key(
        full_name=normalized_full_name,
        primary_channel=normalized_primary_channel,
    )

    existing = _find_contact_by_dedupe_key(db_path, dedupe_key)
    if existing is not None:
        return update_contact(
            db_path,
            contact_id=existing["id"],
            nickname=nickname if nickname and not existing["nickname"] else None,
            relationship_type=relationship_type if relationship_type and existing["relationship_type"] == "friend" else None,
            importance=_choose_higher_importance(existing["importance"], normalized_importance),
            status=normalized_status if existing["status"] != "archived" else existing["status"],
            primary_channel=normalized_primary_channel if normalized_primary_channel and not existing["primary_channel"] else None,
            relationship_goal=relationship_goal if relationship_goal and not existing["relationship_goal"] else None,
            notes=notes if notes and not existing["notes"] else None,
            maintenance_interval_days=min(int(existing["maintenance_interval_days"] or 30), max(int(maintenance_interval_days or 30), 1)),
            now=now,
        )

    contact_id = str(uuid4())

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO netweave_contacts (
                id, full_name, nickname, relationship_type, importance, status,
                primary_channel, relationship_goal, notes, dedupe_key, merged_into_contact_id, maintenance_interval_days,
                interaction_count, created_at, updated_at, last_interaction_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 0, ?, ?, '')
            """,
            (
                contact_id,
                normalized_full_name,
                str(nickname or "").strip(),
                str(relationship_type or "friend").strip() or "friend",
                normalized_importance,
                normalized_status,
                normalized_primary_channel,
                str(relationship_goal or "").strip(),
                str(notes or "").strip(),
                dedupe_key,
                max(int(maintenance_interval_days or 30), 1),
                current,
                current,
            ),
        )
        conn.commit()
    return get_contact(db_path, contact_id)


def get_contact(db_path: str, contact_id: str) -> dict:
    """读取单个联系人。"""
    init_netweave_tables(db_path)
    normalized_contact_id = str(contact_id or "").strip()
    if not normalized_contact_id:
        raise ValueError("contact_id 不能为空")

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id,
                full_name,
                nickname,
                relationship_type,
                importance,
                status,
                primary_channel,
                relationship_goal,
                notes,
                dedupe_key,
                merged_into_contact_id,
                maintenance_interval_days,
                interaction_count,
                created_at,
                updated_at,
                last_interaction_at
            FROM netweave_contacts
            WHERE id = ?
            """,
            (normalized_contact_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"contact_id 不存在: {normalized_contact_id}")
    return _contact_row_to_dict(row)


def update_contact(
    db_path: str,
    *,
    contact_id: str,
    full_name: str | None = None,
    nickname: str | None = None,
    relationship_type: str | None = None,
    importance: str | None = None,
    status: str | None = None,
    primary_channel: str | None = None,
    relationship_goal: str | None = None,
    notes: str | None = None,
    maintenance_interval_days: int | None = None,
    now: datetime | None = None,
) -> dict:
    """更新联系人基础信息。"""
    contact = get_contact(db_path, contact_id)
    current = _normalize_datetime(now)

    updated_full_name = str(full_name).strip() if full_name is not None else contact["full_name"]
    if not updated_full_name:
        raise ValueError("full_name 不能为空")

    updated_importance = (
        _normalize_choice(importance, CONTACT_IMPORTANCE_LEVELS, default=contact["importance"])
        if importance is not None
        else contact["importance"]
    )
    updated_status = (
        _normalize_choice(status, CONTACT_STATUS_LEVELS, default=contact["status"])
        if status is not None
        else contact["status"]
    )
    updated_primary_channel = str(primary_channel).strip() if primary_channel is not None else contact["primary_channel"]
    updated_interval = (
        max(int(maintenance_interval_days or contact["maintenance_interval_days"]), 1)
        if maintenance_interval_days is not None
        else int(contact["maintenance_interval_days"] or 30)
    )
    updated_dedupe_key = _build_contact_dedupe_key(
        full_name=updated_full_name,
        primary_channel=updated_primary_channel,
    )

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            UPDATE netweave_contacts
            SET full_name = ?,
                nickname = ?,
                relationship_type = ?,
                importance = ?,
                status = ?,
                primary_channel = ?,
                relationship_goal = ?,
                notes = ?,
                dedupe_key = ?,
                maintenance_interval_days = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                updated_full_name,
                str(nickname).strip() if nickname is not None else contact["nickname"],
                str(relationship_type).strip() if relationship_type is not None else contact["relationship_type"],
                updated_importance,
                updated_status,
                updated_primary_channel,
                str(relationship_goal).strip() if relationship_goal is not None else contact["relationship_goal"],
                str(notes).strip() if notes is not None else contact["notes"],
                updated_dedupe_key,
                updated_interval,
                current,
                contact["id"],
            ),
        )
        conn.commit()
    return get_contact(db_path, contact["id"])


def archive_contact(db_path: str, *, contact_id: str, now: datetime | None = None) -> dict:
    """把联系人标记为 archived。"""
    return update_contact(
        db_path,
        contact_id=contact_id,
        status="archived",
        now=now,
    )


def list_contacts(db_path: str, *, status: str = "active", limit: int = 20) -> list[dict]:
    """列出联系人。"""
    init_netweave_tables(db_path)
    normalized_limit = max(int(limit or 20), 1)
    normalized_status = str(status or "active").strip().lower() or "active"
    where_sql = ""
    parameters: list[object] = []
    if normalized_status != "all":
        where_sql = "WHERE status = ?"
        parameters.append(_normalize_choice(normalized_status, CONTACT_STATUS_LEVELS, default="active"))
    parameters.append(normalized_limit)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id,
                full_name,
                nickname,
                relationship_type,
                importance,
                status,
                primary_channel,
                relationship_goal,
                notes,
                dedupe_key,
                merged_into_contact_id,
                maintenance_interval_days,
                interaction_count,
                created_at,
                updated_at,
                last_interaction_at
            FROM netweave_contacts
            {where_sql}
            ORDER BY
                CASE importance
                    WHEN 'high' THEN 0
                    WHEN 'medium' THEN 1
                    ELSE 2
                END,
                COALESCE(NULLIF(last_interaction_at, ''), updated_at) ASC,
                full_name ASC
            LIMIT ?
            """,
            tuple(parameters),
        ).fetchall()
    return [_contact_row_to_dict(row) for row in rows]


def record_interaction(
    db_path: str,
    *,
    contact_id: str,
    channel: str,
    summary: str,
    sentiment: str = "neutral",
    follow_up_date: str = "",
    occurred_at: datetime | None = None,
) -> dict:
    """记录一次互动，并回写联系人的最近互动时间与次数。"""
    init_netweave_tables(db_path)
    contact = get_contact(db_path, contact_id)
    current = _normalize_datetime(occurred_at)
    interaction_id = str(uuid4())
    normalized_summary = str(summary or "").strip()
    if not normalized_summary:
        raise ValueError("summary 不能为空")

    normalized_sentiment = _normalize_choice(sentiment, INTERACTION_SENTIMENT_LEVELS, default="neutral")
    normalized_follow_up_date = str(follow_up_date or "").strip()
    if normalized_follow_up_date:
        date.fromisoformat(normalized_follow_up_date)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO netweave_interactions (
                id, contact_id, channel, summary, sentiment, follow_up_date, occurred_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                interaction_id,
                contact["id"],
                str(channel or "").strip(),
                normalized_summary,
                normalized_sentiment,
                normalized_follow_up_date,
                current,
                current,
            ),
        )
        conn.execute(
            """
            UPDATE netweave_contacts
            SET interaction_count = interaction_count + 1,
                last_interaction_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (current, current, contact["id"]),
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, contact_id, channel, summary, sentiment, follow_up_date, occurred_at, created_at
            FROM netweave_interactions
            WHERE id = ?
            """,
            (interaction_id,),
        ).fetchone()
    return _interaction_row_to_dict(row)


def list_interactions(db_path: str, *, contact_id: str, limit: int = 20) -> list[dict]:
    """读取某个联系人的互动历史。"""
    init_netweave_tables(db_path)
    normalized_contact_id = str(contact_id or "").strip()
    if not normalized_contact_id:
        raise ValueError("contact_id 不能为空")
    normalized_limit = max(int(limit or 20), 1)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, contact_id, channel, summary, sentiment, follow_up_date, occurred_at, created_at
            FROM netweave_interactions
            WHERE contact_id = ?
            ORDER BY occurred_at DESC, created_at DESC
            LIMIT ?
            """,
            (normalized_contact_id, normalized_limit),
        ).fetchall()
    return [_interaction_row_to_dict(row) for row in rows]


def list_follow_up_queue(
    db_path: str,
    *,
    now: datetime | None = None,
    due_within_days: int = 7,
    limit: int = 20,
) -> list[dict]:
    """返回联系人 follow-up queue，只保留每个联系人的最新待跟进项。"""
    init_netweave_tables(db_path)
    today = (now or datetime.now()).date()
    normalized_limit = max(int(limit or 20), 1)
    normalized_due_window = max(int(due_within_days or 7), 0)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT
                i.id,
                i.contact_id,
                i.channel,
                i.summary,
                i.sentiment,
                i.follow_up_date,
                i.occurred_at,
                c.full_name,
                c.nickname,
                c.relationship_type,
                c.importance,
                c.primary_channel,
                c.relationship_goal
            FROM netweave_interactions AS i
            INNER JOIN netweave_contacts AS c
                ON c.id = i.contact_id
            INNER JOIN (
                SELECT contact_id, MAX(occurred_at) AS latest_occurred_at
                FROM netweave_interactions
                WHERE follow_up_date != ''
                GROUP BY contact_id
            ) AS latest
                ON latest.contact_id = i.contact_id
               AND latest.latest_occurred_at = i.occurred_at
            WHERE c.status = 'active'
              AND i.follow_up_date != ''
            ORDER BY i.follow_up_date ASC, i.occurred_at DESC
            """
        ).fetchall()

    items: list[dict] = []
    for row in rows:
        follow_up_date = date.fromisoformat(str(row["follow_up_date"] or ""))
        days_until_due = (follow_up_date - today).days
        if days_until_due < 0:
            follow_up_status = "overdue"
        elif days_until_due <= normalized_due_window:
            follow_up_status = "due"
        else:
            continue
        items.append(
            {
                "interaction_id": str(row["id"] or ""),
                "contact_id": str(row["contact_id"] or ""),
                "full_name": str(row["full_name"] or ""),
                "nickname": str(row["nickname"] or ""),
                "relationship_type": str(row["relationship_type"] or ""),
                "importance": str(row["importance"] or ""),
                "channel": str(row["channel"] or ""),
                "primary_channel": str(row["primary_channel"] or ""),
                "relationship_goal": str(row["relationship_goal"] or ""),
                "summary": str(row["summary"] or ""),
                "sentiment": str(row["sentiment"] or ""),
                "follow_up_date": str(row["follow_up_date"] or ""),
                "occurred_at": str(row["occurred_at"] or ""),
                "days_until_due": days_until_due,
                "follow_up_status": follow_up_status,
            }
        )
    items.sort(key=_follow_up_sort_key)
    return items[:normalized_limit]


def summarize_maintenance_due(
    db_path: str,
    *,
    now: datetime | None = None,
    due_within_days: int = 7,
    limit: int = 20,
) -> dict:
    """汇总哪些关系已经逾期或即将到期需要维护。"""
    current = (now or datetime.now()).replace(microsecond=0)
    normalized_due_window = max(int(due_within_days or 7), 0)
    contacts = list_contacts(db_path, status="active", limit=max(int(limit or 20) * 10, 50))

    items: list[dict] = []
    for contact in contacts:
        maintenance_item = _build_maintenance_item(
            contact=contact,
            today=current.date(),
            due_within_days=normalized_due_window,
        )
        if maintenance_item is None:
            continue
        items.append(maintenance_item)

    items.sort(key=_maintenance_sort_key)
    trimmed_items = items[: max(int(limit or 20), 1)]
    return {
        "generated_at": current.isoformat(),
        "summary": {
            "contact_count": len(contacts),
            "due_count": len(items),
            "overdue_count": sum(1 for item in items if item["maintenance_status"] == "overdue"),
        },
        "items": trimmed_items,
    }


def list_relationship_health_queue(
    db_path: str,
    *,
    now: datetime | None = None,
    limit: int = 20,
) -> list[dict]:
    """Return an explainable relationship health queue for active contacts."""
    current = (now or datetime.now()).replace(microsecond=0)
    contacts = list_contacts(db_path, status="active", limit=max(int(limit or 20) * 10, 50))
    items = [
        _build_relationship_health_item(db_path=db_path, contact=contact, now=current)
        for contact in contacts
    ]
    items.sort(key=_relationship_health_sort_key)
    return items[: max(int(limit or 20), 1)]


def build_contact_brief(
    db_path: str,
    *,
    contact_id: str,
    now: datetime | None = None,
    history_limit: int = 5,
) -> dict:
    """Build a single contact operating brief."""
    current = (now or datetime.now()).replace(microsecond=0)
    contact = get_contact(db_path, contact_id)
    recent_interactions = list_interactions(db_path, contact_id=contact["id"], limit=max(int(history_limit or 5), 1))
    health_item = _build_relationship_health_item(db_path=db_path, contact=contact, now=current)
    latest_follow_up = dict(health_item.get("latest_follow_up") or {})
    return {
        "generated_at": current.isoformat(),
        "contact": contact,
        "health": health_item,
        "latest_follow_up": latest_follow_up,
        "recent_interactions": recent_interactions,
        "recommended_next_step": str(health_item.get("recommended_next_step", "") or ""),
    }


def create_relationship_review_session(
    db_path: str,
    *,
    review_type: str = "operator_review",
    summary: dict | None = None,
    queue_snapshot: list[dict] | None = None,
    review_markdown: str = "",
    now: datetime | None = None,
) -> dict:
    """Persist one review session snapshot."""
    init_netweave_tables(db_path)
    session_id = str(uuid4())
    current = _normalize_datetime(now)
    normalized_review_type = str(review_type or "operator_review").strip() or "operator_review"

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO netweave_review_sessions (
                id, review_type, status, summary_json, queue_snapshot_json, review_markdown, opened_at, closed_at
            ) VALUES (?, ?, 'open', ?, ?, ?, ?, '')
            """,
            (
                session_id,
                normalized_review_type,
                _dump_json(summary or {}),
                _dump_json(queue_snapshot or []),
                str(review_markdown or "").strip(),
                current,
            ),
        )
        conn.commit()
    return get_relationship_review_session(db_path, session_id)


def get_relationship_review_session(db_path: str, session_id: str) -> dict:
    """Load one persisted review session."""
    init_netweave_tables(db_path)
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise ValueError("session_id 不能为空")

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id,
                review_type,
                status,
                summary_json,
                queue_snapshot_json,
                review_markdown,
                opened_at,
                closed_at
            FROM netweave_review_sessions
            WHERE id = ?
            """,
            (normalized_session_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"session_id 不存在: {normalized_session_id}")
    session = _review_session_row_to_dict(row)
    session["decisions"] = list_relationship_decisions(db_path, session_id=normalized_session_id)
    return session


def record_relationship_decision(
    db_path: str,
    *,
    session_id: str,
    contact_id: str,
    decision: str,
    note: str = "",
    now: datetime | None = None,
) -> dict:
    """Record one structured relationship decision under a review session."""
    init_netweave_tables(db_path)
    session = get_relationship_review_session(db_path, session_id)
    if session["status"] == "closed":
        raise ValueError(f"review session 已关闭: {session['id']}")
    contact = get_contact(db_path, contact_id)
    decision_id = str(uuid4())
    current = _normalize_datetime(now)
    normalized_decision = _normalize_choice(decision, RELATIONSHIP_DECISION_LEVELS, default="watch")

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO netweave_review_decisions (
                id, session_id, contact_id, decision, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                session["id"],
                contact["id"],
                normalized_decision,
                str(note or "").strip(),
                current,
            ),
        )
        conn.commit()
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, session_id, contact_id, decision, note, created_at
            FROM netweave_review_decisions
            WHERE id = ?
            """,
            (decision_id,),
        ).fetchone()
    return _review_decision_row_to_dict(row)


def list_relationship_decisions(
    db_path: str,
    *,
    session_id: str,
    limit: int = 100,
) -> list[dict]:
    """Return the latest decision for each contact in one review session."""
    init_netweave_tables(db_path)
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise ValueError("session_id 不能为空")
    normalized_limit = max(int(limit or 100), 1)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, session_id, contact_id, decision, note, created_at
            FROM netweave_review_decisions
            WHERE session_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (normalized_session_id,),
        ).fetchall()

    latest_by_contact: dict[str, dict] = {}
    for row in rows:
        item = _review_decision_row_to_dict(row)
        latest_by_contact.setdefault(item["contact_id"], item)
        if len(latest_by_contact) >= normalized_limit:
            break
    return list(latest_by_contact.values())


def close_relationship_review_session(
    db_path: str,
    *,
    session_id: str,
    now: datetime | None = None,
) -> dict:
    """Close one review session."""
    init_netweave_tables(db_path)
    session = get_relationship_review_session(db_path, session_id)
    if session["status"] == "closed":
        return session
    current = _normalize_datetime(now)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            UPDATE netweave_review_sessions
            SET status = 'closed',
                closed_at = ?
            WHERE id = ?
            """,
            (current, session["id"]),
        )
        conn.commit()
    return get_relationship_review_session(db_path, session["id"])


def preview_contact_identity(
    db_path: str,
    *,
    full_name: str,
    primary_channel: str = "",
    nickname: str = "",
    limit: int = 5,
) -> dict:
    """Preview whether one incoming relationship signal matches an existing contact."""
    init_netweave_tables(db_path)
    normalized_full_name = str(full_name or "").strip()
    if not normalized_full_name:
        raise ValueError("full_name 不能为空")
    normalized_primary_channel = str(primary_channel or "").strip()
    normalized_nickname = str(nickname or "").strip()
    dedupe_key = _build_contact_dedupe_key(
        full_name=normalized_full_name,
        primary_channel=normalized_primary_channel,
    )

    exact_match = _find_active_contact_by_dedupe_key(db_path, dedupe_key)
    alias_match = None if exact_match is not None else _find_active_contact_by_aliases(
        db_path,
        values=[dedupe_key, normalized_full_name, normalized_nickname],
    )
    same_name_contacts = _list_active_contacts_by_full_name(db_path, normalized_full_name)

    if exact_match is not None:
        resolution = "matched_existing"
        resolved_contact = exact_match
    elif alias_match is not None:
        resolution = "matched_alias"
        resolved_contact = alias_match
    elif len(same_name_contacts) == 1:
        resolution = "matched_name_unique"
        resolved_contact = same_name_contacts[0]
    elif len(same_name_contacts) > 1:
        resolution = "ambiguous_same_name"
        resolved_contact = {}
    else:
        resolution = "create_new"
        resolved_contact = {}

    merge_candidates = [
        candidate
        for candidate in list_contact_merge_candidates(db_path, limit=max(int(limit or 5) * 5, 10))
        if normalized_full_name in {item["full_name"] for item in candidate.get("contacts", [])}
        or (
            resolved_contact
            and any(item["id"] == resolved_contact["id"] for item in candidate.get("contacts", []))
        )
    ][: max(int(limit or 5), 1)]

    return {
        "input": {
            "full_name": normalized_full_name,
            "primary_channel": normalized_primary_channel,
            "nickname": normalized_nickname,
            "dedupe_key": dedupe_key,
        },
        "resolution": resolution,
        "resolved_contact": resolved_contact,
        "exact_match": exact_match or {},
        "merge_candidates": merge_candidates,
    }


def list_contact_merge_candidates(
    db_path: str,
    *,
    limit: int = 20,
) -> list[dict]:
    """Return deterministic contact pairs that look like duplicates."""
    contacts = list_contacts(db_path, status="active", limit=max(int(limit or 20) * 10, 50))
    pair_map: dict[tuple[str, str], dict] = {}

    def register_pair(left: dict, right: dict, reason_code: str) -> None:
        pair_key = tuple(sorted((left["id"], right["id"])))
        if pair_key not in pair_map:
            ordered = sorted((left, right), key=_contact_merge_priority_key)
            pair_map[pair_key] = {
                "contacts": ordered,
                "reason_codes": [],
                "recommended_primary_contact_id": ordered[0]["id"],
            }
        if reason_code not in pair_map[pair_key]["reason_codes"]:
            pair_map[pair_key]["reason_codes"].append(reason_code)

    for index, contact in enumerate(contacts):
        for other in contacts[index + 1 :]:
            if _normalize_identity_value(contact["full_name"]) == _normalize_identity_value(other["full_name"]):
                register_pair(contact, other, "same_full_name")
            if (
                str(contact.get("nickname", "") or "").strip()
                and _normalize_identity_value(contact["nickname"]) == _normalize_identity_value(other["full_name"])
                and _normalize_identity_value(contact.get("primary_channel", "")) == _normalize_identity_value(other.get("primary_channel", ""))
            ):
                register_pair(contact, other, "same_nickname_and_channel")
            if (
                str(other.get("nickname", "") or "").strip()
                and _normalize_identity_value(other["nickname"]) == _normalize_identity_value(contact["full_name"])
                and _normalize_identity_value(contact.get("primary_channel", "")) == _normalize_identity_value(other.get("primary_channel", ""))
            ):
                register_pair(contact, other, "same_nickname_and_channel")

    alias_contacts = _list_alias_backed_merge_candidates(db_path)
    for left, right in alias_contacts:
        register_pair(left, right, "alias_matches_name")

    items = list(pair_map.values())
    items.sort(
        key=lambda item: (
            _contact_merge_priority_key(item["contacts"][0]),
            _contact_merge_priority_key(item["contacts"][1]),
        )
    )
    return items[: max(int(limit or 20), 1)]


def confirm_contact_merge(
    db_path: str,
    *,
    source_contact_id: str,
    target_contact_id: str,
    now: datetime | None = None,
) -> dict:
    """Merge one duplicate contact into another while preserving history."""
    init_netweave_tables(db_path)
    source = get_contact(db_path, source_contact_id)
    target = get_contact(db_path, target_contact_id)
    if source["id"] == target["id"]:
        raise ValueError("source_contact_id 和 target_contact_id 不能相同")
    current = _normalize_datetime(now)

    source_interactions = list_interactions(db_path, contact_id=source["id"], limit=1000)
    target_interactions = list_interactions(db_path, contact_id=target["id"], limit=1000)
    merged_last_interaction_at = max(
        [item["occurred_at"] for item in source_interactions + target_interactions if item.get("occurred_at")],
        default="",
    )
    merged_interaction_count = len(source_interactions) + len(target_interactions)
    merged_importance = _choose_higher_importance(target["importance"], source["importance"])
    merged_notes = _merge_contact_notes(target["notes"], source["notes"], source["full_name"])
    merged_goal = target["relationship_goal"] or source["relationship_goal"]
    merged_nickname = target["nickname"] or source["nickname"]
    merged_primary_channel = target["primary_channel"] or source["primary_channel"]
    merged_interval = min(
        max(int(target["maintenance_interval_days"] or 30), 1),
        max(int(source["maintenance_interval_days"] or 30), 1),
    )
    merged_dedupe_key = _build_contact_dedupe_key(
        full_name=target["full_name"],
        primary_channel=merged_primary_channel,
    )

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            "UPDATE netweave_interactions SET contact_id = ? WHERE contact_id = ?",
            (target["id"], source["id"]),
        )
        conn.execute(
            "UPDATE netweave_review_decisions SET contact_id = ? WHERE contact_id = ?",
            (target["id"], source["id"]),
        )
        conn.row_factory = sqlite3.Row
        session_rows = conn.execute(
            """
            SELECT id, queue_snapshot_json
            FROM netweave_review_sessions
            WHERE queue_snapshot_json LIKE ?
            """,
            (f"%{source['id']}%",),
        ).fetchall()
        for row in session_rows:
            queue_snapshot = _load_json(str(row["queue_snapshot_json"] or "[]"), default=[])
            rewritten_snapshot = []
            for item in list(queue_snapshot):
                rewritten_item = dict(item)
                if rewritten_item.get("contact_id") == source["id"]:
                    rewritten_item["contact_id"] = target["id"]
                    rewritten_item["full_name"] = target["full_name"]
                rewritten_snapshot.append(rewritten_item)
            conn.execute(
                """
                UPDATE netweave_review_sessions
                SET queue_snapshot_json = ?
                WHERE id = ?
                """,
                (_dump_json(rewritten_snapshot), str(row["id"] or "")),
            )

        conn.execute(
            """
            UPDATE netweave_contacts
            SET nickname = ?,
                importance = ?,
                primary_channel = ?,
                relationship_goal = ?,
                notes = ?,
                dedupe_key = ?,
                maintenance_interval_days = ?,
                interaction_count = ?,
                last_interaction_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                merged_nickname,
                merged_importance,
                merged_primary_channel,
                merged_goal,
                merged_notes,
                merged_dedupe_key,
                merged_interval,
                merged_interaction_count,
                merged_last_interaction_at,
                current,
                target["id"],
            ),
        )
        conn.execute(
            """
            UPDATE netweave_contacts
            SET status = 'archived',
                merged_into_contact_id = ?,
                interaction_count = 0,
                last_interaction_at = '',
                updated_at = ?
            WHERE id = ?
            """,
            (target["id"], current, source["id"]),
        )
        _insert_contact_alias(conn, contact_id=target["id"], alias_type="full_name", alias_value=source["full_name"], created_at=current)
        _insert_contact_alias(conn, contact_id=target["id"], alias_type="nickname", alias_value=source["nickname"], created_at=current)
        _insert_contact_alias(conn, contact_id=target["id"], alias_type="dedupe_key", alias_value=source["dedupe_key"], created_at=current)
        _insert_contact_alias(
            conn,
            contact_id=target["id"],
            alias_type="full_name",
            alias_value=source["full_name"],
            created_at=current,
        )
        conn.commit()

    return {
        "target_contact": get_contact(db_path, target["id"]),
        "source_contact": get_contact(db_path, source["id"]),
        "moved_interaction_count": len(source_interactions),
    }


def _build_maintenance_item(*, contact: dict, today: date, due_within_days: int) -> dict | None:
    """把联系人转换成维护提醒项。"""
    last_touch_text = str(contact.get("last_interaction_at", "") or "")
    anchor_text = last_touch_text or str(contact.get("created_at", "") or "")
    anchor_date = datetime.fromisoformat(anchor_text).date()
    due_date = anchor_date + timedelta(days=max(int(contact.get("maintenance_interval_days", 30) or 30), 1))
    delta_days = (due_date - today).days

    if delta_days < 0:
        maintenance_status = "overdue"
    elif delta_days <= due_within_days:
        maintenance_status = "due"
    else:
        return None

    return {
        "contact_id": contact["id"],
        "full_name": contact["full_name"],
        "nickname": contact["nickname"],
        "relationship_type": contact["relationship_type"],
        "importance": contact["importance"],
        "primary_channel": contact["primary_channel"],
        "relationship_goal": contact["relationship_goal"],
        "interaction_count": int(contact.get("interaction_count", 0) or 0),
        "last_interaction_at": last_touch_text,
        "due_date": due_date.isoformat(),
        "days_until_due": delta_days,
        "maintenance_status": maintenance_status,
    }


def _build_relationship_health_item(*, db_path: str, contact: dict, now: datetime) -> dict:
    maintenance_item = _build_maintenance_item(
        contact=contact,
        today=now.date(),
        due_within_days=3650,
    )
    latest_follow_up = _find_latest_follow_up(
        db_path,
        contact_id=str(contact.get("id", "") or ""),
        today=now.date(),
    )
    score, reasons = _calculate_relationship_health_score(
        contact=contact,
        maintenance_item=maintenance_item,
        latest_follow_up=latest_follow_up,
        today=now.date(),
    )
    return {
        "contact_id": contact["id"],
        "full_name": contact["full_name"],
        "nickname": contact["nickname"],
        "relationship_type": contact["relationship_type"],
        "importance": contact["importance"],
        "primary_channel": contact["primary_channel"],
        "relationship_goal": contact["relationship_goal"],
        "last_interaction_at": contact["last_interaction_at"],
        "interaction_count": int(contact.get("interaction_count", 0) or 0),
        "maintenance_status": "" if maintenance_item is None else maintenance_item["maintenance_status"],
        "maintenance_due_date": "" if maintenance_item is None else maintenance_item["due_date"],
        "days_until_maintenance_due": None if maintenance_item is None else int(maintenance_item["days_until_due"]),
        "latest_follow_up": latest_follow_up,
        "relationship_health_score": score,
        "relationship_health_level": _score_to_health_level(score),
        "reasons": reasons,
        "recommended_next_step": _build_recommended_next_step(
            contact=contact,
            maintenance_item=maintenance_item,
            latest_follow_up=latest_follow_up,
        ),
    }


def _find_latest_follow_up(db_path: str, *, contact_id: str, today: date) -> dict:
    interactions = list_interactions(db_path, contact_id=contact_id, limit=20)
    for interaction in interactions:
        follow_up_date = str(interaction.get("follow_up_date", "") or "").strip()
        if not follow_up_date:
            continue
        delta_days = (date.fromisoformat(follow_up_date) - today).days
        if delta_days < 0:
            follow_up_status = "overdue"
        elif delta_days == 0:
            follow_up_status = "due"
        else:
            follow_up_status = "scheduled"
        return {
            **interaction,
            "days_until_due": delta_days,
            "follow_up_status": follow_up_status,
        }
    return {}


def _calculate_relationship_health_score(
    *,
    contact: dict,
    maintenance_item: dict | None,
    latest_follow_up: dict,
    today: date,
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []

    importance = str(contact.get("importance", "") or "")
    importance_bonus = {"high": 40, "medium": 20, "low": 10}.get(importance, 10)
    score += importance_bonus
    reasons.append(f"importance_{importance or 'unknown'}")

    if maintenance_item is not None:
        maintenance_status = str(maintenance_item.get("maintenance_status", "") or "")
        if maintenance_status == "overdue":
            score += 25
            reasons.append("maintenance_overdue")
        elif maintenance_status == "due":
            score += 10
            reasons.append("maintenance_due")

    follow_up_status = str(latest_follow_up.get("follow_up_status", "") or "")
    if follow_up_status == "overdue":
        score += 35
        reasons.append("follow_up_overdue")
    elif follow_up_status == "due":
        score += 20
        reasons.append("follow_up_due")
    elif follow_up_status == "scheduled":
        reasons.append("follow_up_scheduled")

    last_interaction_at = str(contact.get("last_interaction_at", "") or "").strip()
    anchor_text = last_interaction_at or str(contact.get("created_at", "") or "")
    if anchor_text:
        stale_days = (today - datetime.fromisoformat(anchor_text).date()).days
        interval = max(int(contact.get("maintenance_interval_days", 30) or 30), 1)
        if stale_days > interval * 2:
            score += 20
            reasons.append(f"interaction_stale_{stale_days}d")
        elif stale_days > interval:
            score += 10
            reasons.append(f"interaction_cooling_{stale_days}d")
    else:
        score += 10
        reasons.append("history_empty")

    latest_sentiment = str(latest_follow_up.get("sentiment", "") or "")
    if latest_sentiment == "negative":
        score += 15
        reasons.append("negative_recent_sentiment")

    return score, reasons


def _score_to_health_level(score: int) -> str:
    if score >= 70:
        return "critical"
    if score >= 35:
        return "watch"
    return "healthy"


def _build_recommended_next_step(*, contact: dict, maintenance_item: dict | None, latest_follow_up: dict) -> str:
    channel = str(contact.get("primary_channel", "") or latest_follow_up.get("channel", "") or "").strip()
    goal = str(contact.get("relationship_goal", "") or "").strip()
    follow_up_status = str(latest_follow_up.get("follow_up_status", "") or "")
    maintenance_status = "" if maintenance_item is None else str(maintenance_item.get("maintenance_status", "") or "")

    if follow_up_status == "overdue":
        prefix = "今天补发一条"
    elif follow_up_status == "due":
        prefix = "今天安排一条"
    elif maintenance_status == "overdue":
        prefix = "优先恢复一条"
    elif maintenance_status == "due":
        prefix = "本周补一条"
    else:
        prefix = "保持轻量连接，准备下一次"

    if channel:
        action = f"{prefix}{channel}沟通"
    else:
        action = f"{prefix}简短问候"

    summary = str(latest_follow_up.get("summary", "") or "").strip()
    if summary:
        action += f"，先接住“{summary}”这条线"
    elif goal:
        action += f"，围绕“{goal}”推进"
    return action


def _maintenance_sort_key(item: dict) -> tuple[object, ...]:
    """逾期优先，其次高重要联系人优先。"""
    status_rank = {"overdue": 0, "due": 1}
    importance_rank = {"high": 0, "medium": 1, "low": 2}
    return (
        status_rank.get(str(item.get("maintenance_status", "") or ""), 9),
        int(item.get("days_until_due", 9999) or 9999),
        importance_rank.get(str(item.get("importance", "") or ""), 9),
        str(item.get("full_name", "") or ""),
    )


def _follow_up_sort_key(item: dict) -> tuple[object, ...]:
    """follow-up queue 排序：逾期优先，其次高重要联系人优先。"""
    status_rank = {"overdue": 0, "due": 1}
    importance_rank = {"high": 0, "medium": 1, "low": 2}
    return (
        status_rank.get(str(item.get("follow_up_status", "") or ""), 9),
        int(item.get("days_until_due", 9999) or 9999),
        importance_rank.get(str(item.get("importance", "") or ""), 9),
        str(item.get("full_name", "") or ""),
    )


def _relationship_health_sort_key(item: dict) -> tuple[object, ...]:
    importance_rank = {"high": 0, "medium": 1, "low": 2}
    latest_follow_up = dict(item.get("latest_follow_up") or {})
    follow_up_status = str(latest_follow_up.get("follow_up_status", "") or "")
    maintenance_status = str(item.get("maintenance_status", "") or "")
    return (
        _relationship_action_priority(follow_up_status, maintenance_status),
        -int(item.get("relationship_health_score", 0) or 0),
        importance_rank.get(str(item.get("importance", "") or ""), 9),
        str(item.get("full_name", "") or ""),
    )


def _relationship_action_priority(follow_up_status: str, maintenance_status: str) -> int:
    if follow_up_status == "overdue":
        return 0
    if follow_up_status == "due":
        return 1
    if maintenance_status == "overdue":
        return 2
    if maintenance_status == "due":
        return 3
    return 4


def _contact_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "full_name": str(row["full_name"] or ""),
        "nickname": str(row["nickname"] or ""),
        "relationship_type": str(row["relationship_type"] or ""),
        "importance": str(row["importance"] or ""),
        "status": str(row["status"] or ""),
        "primary_channel": str(row["primary_channel"] or ""),
        "relationship_goal": str(row["relationship_goal"] or ""),
        "notes": str(row["notes"] or ""),
        "dedupe_key": str(row["dedupe_key"] or ""),
        "merged_into_contact_id": str(row["merged_into_contact_id"] or ""),
        "maintenance_interval_days": int(row["maintenance_interval_days"] or 0),
        "interaction_count": int(row["interaction_count"] or 0),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "last_interaction_at": str(row["last_interaction_at"] or ""),
    }


def _interaction_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "contact_id": str(row["contact_id"] or ""),
        "channel": str(row["channel"] or ""),
        "summary": str(row["summary"] or ""),
        "sentiment": str(row["sentiment"] or ""),
        "follow_up_date": str(row["follow_up_date"] or ""),
        "occurred_at": str(row["occurred_at"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def _review_session_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "review_type": str(row["review_type"] or ""),
        "status": str(row["status"] or ""),
        "summary": _load_json(str(row["summary_json"] or "{}"), default={}),
        "queue_snapshot": _load_json(str(row["queue_snapshot_json"] or "[]"), default=[]),
        "review_markdown": str(row["review_markdown"] or ""),
        "opened_at": str(row["opened_at"] or ""),
        "closed_at": str(row["closed_at"] or ""),
    }


def _review_decision_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": str(row["id"] or ""),
        "session_id": str(row["session_id"] or ""),
        "contact_id": str(row["contact_id"] or ""),
        "decision": str(row["decision"] or ""),
        "note": str(row["note"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def _normalize_datetime(value: datetime | None) -> str:
    normalized = (value or datetime.now()).replace(microsecond=0)
    return normalized.isoformat()


def _normalize_choice(value: str, allowed: tuple[str, ...], *, default: str) -> str:
    normalized = str(value or default).strip().lower() or default
    if normalized not in allowed:
        return default
    return normalized


def _build_contact_dedupe_key(*, full_name: str, primary_channel: str) -> str:
    normalized_name = str(full_name or "").strip().lower()
    normalized_channel = str(primary_channel or "").strip().lower()
    if not normalized_channel:
        return normalized_name
    return f"{normalized_name}|{normalized_channel}"


def _find_contact_by_dedupe_key(db_path: str, dedupe_key: str) -> dict | None:
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                id,
                full_name,
                nickname,
                relationship_type,
                importance,
                status,
                primary_channel,
                relationship_goal,
                notes,
                dedupe_key,
                merged_into_contact_id,
                maintenance_interval_days,
                interaction_count,
                created_at,
                updated_at,
                last_interaction_at
            FROM netweave_contacts
            WHERE dedupe_key = ?
            LIMIT 1
            """,
            (dedupe_key,),
        ).fetchone()
    if row is None:
        return None
    return _contact_row_to_dict(row)


def _dump_json(value: dict | list) -> str:
    return json.dumps(value, ensure_ascii=False)


def _load_json(value: str, *, default: dict | list) -> dict | list:
    normalized = str(value or "").strip()
    if not normalized:
        return default
    loaded = json.loads(normalized)
    if isinstance(default, dict) and isinstance(loaded, dict):
        return loaded
    if isinstance(default, list) and isinstance(loaded, list):
        return loaded
    return default


def _normalize_identity_value(value: str) -> str:
    return str(value or "").strip().lower()


def _find_active_contact_by_dedupe_key(db_path: str, dedupe_key: str) -> dict | None:
    normalized_key = _normalize_identity_value(dedupe_key)
    if not normalized_key:
        return None
    for contact in list_contacts(db_path, status="active", limit=500):
        if _normalize_identity_value(contact.get("dedupe_key", "")) == normalized_key:
            return contact
    return None


def _find_active_contact_by_aliases(db_path: str, *, values: list[str]) -> dict | None:
    normalized_values = [_normalize_identity_value(value) for value in values if _normalize_identity_value(value)]
    if not normalized_values:
        return None
    placeholders = ", ".join("?" for _ in normalized_values)
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                c.id,
                c.full_name,
                c.nickname,
                c.relationship_type,
                c.importance,
                c.status,
                c.primary_channel,
                c.relationship_goal,
                c.notes,
                c.dedupe_key,
                c.merged_into_contact_id,
                c.maintenance_interval_days,
                c.interaction_count,
                c.created_at,
                c.updated_at,
                c.last_interaction_at
            FROM netweave_contact_aliases AS a
            INNER JOIN netweave_contacts AS c
                ON c.id = a.contact_id
            WHERE c.status = 'active'
              AND LOWER(TRIM(a.alias_value)) IN ({placeholders})
            ORDER BY
                CASE c.importance
                    WHEN 'high' THEN 0
                    WHEN 'medium' THEN 1
                    ELSE 2
                END,
                c.interaction_count DESC,
                c.created_at ASC
            LIMIT 1
            """,
            tuple(normalized_values),
        ).fetchall()
    if not rows:
        return None
    return _contact_row_to_dict(rows[0])


def _list_active_contacts_by_full_name(db_path: str, full_name: str) -> list[dict]:
    normalized_name = _normalize_identity_value(full_name)
    return [
        contact
        for contact in list_contacts(db_path, status="active", limit=500)
        if _normalize_identity_value(contact.get("full_name", "")) == normalized_name
    ]


def _list_alias_backed_merge_candidates(db_path: str) -> list[tuple[dict, dict]]:
    contacts = {contact["id"]: contact for contact in list_contacts(db_path, status="active", limit=500)}
    if not contacts:
        return []
    results: list[tuple[dict, dict]] = []
    seen: set[tuple[str, str]] = set()
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT contact_id, alias_value
            FROM netweave_contact_aliases
            """
        ).fetchall()
    normalized_name_map = {
        _normalize_identity_value(contact["full_name"]): contact
        for contact in contacts.values()
    }
    for row in rows:
        contact = contacts.get(str(row["contact_id"] or ""))
        other = normalized_name_map.get(_normalize_identity_value(str(row["alias_value"] or "")))
        if contact is None or other is None or contact["id"] == other["id"]:
            continue
        pair_key = tuple(sorted((contact["id"], other["id"])))
        if pair_key in seen:
            continue
        seen.add(pair_key)
        results.append((contact, other))
    return results


def _contact_merge_priority_key(contact: dict) -> tuple[object, ...]:
    importance_rank = {"high": 0, "medium": 1, "low": 2}
    return (
        importance_rank.get(str(contact.get("importance", "") or ""), 9),
        -int(contact.get("interaction_count", 0) or 0),
        str(contact.get("created_at", "") or ""),
        str(contact.get("id", "") or ""),
    )


def _merge_contact_notes(target_notes: str, source_notes: str, source_name: str) -> str:
    normalized_target = str(target_notes or "").strip()
    normalized_source = str(source_notes or "").strip()
    if normalized_target and normalized_source:
        return f"{normalized_target}\n\n[merged from {source_name}] {normalized_source}"
    if normalized_target:
        return normalized_target
    if normalized_source:
        return f"[merged from {source_name}] {normalized_source}"
    return ""


def _insert_contact_alias(
    conn: sqlite3.Connection,
    *,
    contact_id: str,
    alias_type: str,
    alias_value: str,
    created_at: str,
) -> None:
    normalized_alias = str(alias_value or "").strip()
    if not normalized_alias:
        return
    conn.execute(
        """
        INSERT OR IGNORE INTO netweave_contact_aliases (
            id, contact_id, alias_type, alias_value, created_at
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(uuid4()),
            contact_id,
            str(alias_type or "").strip() or "full_name",
            normalized_alias,
            created_at,
        ),
    )


def _choose_higher_importance(current: str, incoming: str) -> str:
    priority = {"high": 0, "medium": 1, "low": 2}
    current_normalized = _normalize_choice(current, CONTACT_IMPORTANCE_LEVELS, default="medium")
    incoming_normalized = _normalize_choice(incoming, CONTACT_IMPORTANCE_LEVELS, default="medium")
    if priority[incoming_normalized] < priority[current_normalized]:
        return incoming_normalized
    return current_normalized
