"""Experience memory feedback loop for scored judgments."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3
from uuid import uuid4

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


EXPERIENCE_MEMORY_SCHEMA_NAME = "services.app.experience_memory"
EXPERIENCE_MEMORY_SCHEMA_VERSION = 1
POSITIVE_SCORE_THRESHOLD = 60


def init_experience_memory_tables(db_path: str) -> None:
    """Initialize experience memory tables."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, EXPERIENCE_MEMORY_SCHEMA_NAME, EXPERIENCE_MEMORY_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS experience_memory_entries (
                id TEXT PRIMARY KEY,
                surface TEXT NOT NULL,
                item_key TEXT NOT NULL,
                score INTEGER NOT NULL DEFAULT 0,
                rationale TEXT NOT NULL DEFAULT '',
                judged_at TEXT NOT NULL,
                outcome TEXT NOT NULL DEFAULT '',
                outcome_score INTEGER,
                observed_at TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_experience_memory_surface_item
            ON experience_memory_entries(surface, item_key, status, judged_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_experience_memory_judged
            ON experience_memory_entries(status, observed_at DESC, judged_at DESC)
            """
        )
        record_schema_version(conn, EXPERIENCE_MEMORY_SCHEMA_NAME, EXPERIENCE_MEMORY_SCHEMA_VERSION)
        conn.commit()


def record_judgment(
    db_path: str,
    *,
    surface: str,
    item_key: str,
    score: int,
    rationale: str,
    judged_at: datetime | None = None,
    now: datetime | None = None,
) -> dict:
    """Record one initial scored judgment."""
    init_experience_memory_tables(db_path)
    normalized_surface = str(surface or "").strip()
    normalized_item_key = str(item_key or "").strip()
    normalized_rationale = str(rationale or "").strip()
    if not normalized_surface:
        raise ValueError("surface 不能为空")
    if not normalized_item_key:
        raise ValueError("item_key 不能为空")
    if not normalized_rationale:
        raise ValueError("rationale 不能为空")

    current = _normalize_datetime(now or judged_at)
    judgment_id = str(uuid4())
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.execute(
            """
            INSERT INTO experience_memory_entries (
                id, surface, item_key, score, rationale, judged_at,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                judgment_id,
                normalized_surface,
                normalized_item_key,
                _normalize_score(score),
                normalized_rationale,
                _normalize_datetime(judged_at or now),
                current,
                current,
            ),
        )
        conn.commit()
        return _get_entry_by_id(conn, judgment_id)


def record_outcome(
    db_path: str,
    *,
    surface: str,
    item_key: str,
    outcome: str,
    outcome_score: int,
    observed_at: datetime | None = None,
    now: datetime | None = None,
) -> dict:
    """Attach one outcome to the latest unresolved judgment."""
    init_experience_memory_tables(db_path)
    normalized_surface = str(surface or "").strip()
    normalized_item_key = str(item_key or "").strip()
    normalized_outcome = str(outcome or "").strip()
    if not normalized_surface:
        raise ValueError("surface 不能为空")
    if not normalized_item_key:
        raise ValueError("item_key 不能为空")
    if not normalized_outcome:
        raise ValueError("outcome 不能为空")

    current = _normalize_datetime(now or observed_at)
    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id
            FROM experience_memory_entries
            WHERE surface = ? AND item_key = ? AND status = 'pending'
            ORDER BY judged_at DESC, created_at DESC, id DESC
            LIMIT 1
            """,
            (normalized_surface, normalized_item_key),
        ).fetchone()
        if row is None:
            raise ValueError("未找到待回测 judgment")

        conn.execute(
            """
            UPDATE experience_memory_entries
            SET outcome = ?, outcome_score = ?, observed_at = ?, status = 'resolved', updated_at = ?
            WHERE id = ?
            """,
            (
                normalized_outcome,
                _normalize_score(outcome_score),
                _normalize_datetime(observed_at or now),
                current,
                str(row["id"] or ""),
            ),
        )
        conn.commit()
        return _get_entry_by_id(conn, str(row["id"] or ""))


def summarize_backtest(
    db_path: str,
    *,
    surface: str = "",
    limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """Summarize judgment accuracy and pending backlog."""
    init_experience_memory_tables(db_path)
    normalized_surface = str(surface or "").strip()
    current = (now or datetime.now()).replace(microsecond=0).isoformat()
    params: tuple[object, ...] = ()
    where_clause = ""
    if normalized_surface:
        where_clause = "WHERE surface = ?"
        params = (normalized_surface,)

    with sqlite3.connect(Path(db_path).expanduser()) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                id, surface, item_key, score, rationale, judged_at,
                outcome, outcome_score, observed_at, status, created_at, updated_at
            FROM experience_memory_entries
            {where_clause}
            ORDER BY
                CASE WHEN status = 'resolved' THEN 0 ELSE 1 END,
                CASE
                    WHEN observed_at != '' THEN observed_at
                    ELSE judged_at
                END DESC,
                judged_at DESC,
                id DESC
            LIMIT ?
            """,
            (*params, max(int(limit or 20), 1)),
        ).fetchall()
        all_rows = conn.execute(
            f"""
            SELECT
                id, surface, item_key, score, rationale, judged_at,
                outcome, outcome_score, observed_at, status, created_at, updated_at
            FROM experience_memory_entries
            {where_clause}
            """,
            params,
        ).fetchall()

    items = [_entry_row_to_dict(row) for row in rows]
    all_items = [_entry_row_to_dict(row) for row in all_rows]
    resolved_items = [item for item in all_items if item["status"] == "resolved"]
    pending_items = [item for item in all_items if item["status"] == "pending"]
    hit_count = len([item for item in resolved_items if item["verdict"] == "hit"])
    miss_count = len([item for item in resolved_items if item["verdict"] == "miss"])
    accuracy = round(hit_count / len(resolved_items), 4) if resolved_items else 0.0
    mean_absolute_error = (
        round(sum(abs(item["score"] - item["outcome_score"]) for item in resolved_items) / len(resolved_items), 4)
        if resolved_items
        else 0.0
    )

    breakdown: dict[str, dict] = {}
    for item in all_items:
        surface_bucket = breakdown.setdefault(
            item["surface"],
            {
                "surface": item["surface"],
                "judgment_count": 0,
                "resolved_count": 0,
                "pending_count": 0,
                "hit_count": 0,
                "miss_count": 0,
            },
        )
        surface_bucket["judgment_count"] += 1
        if item["status"] == "resolved":
            surface_bucket["resolved_count"] += 1
            if item["verdict"] == "hit":
                surface_bucket["hit_count"] += 1
            elif item["verdict"] == "miss":
                surface_bucket["miss_count"] += 1
        else:
            surface_bucket["pending_count"] += 1

    surface_breakdown = sorted(
        breakdown.values(),
        key=lambda item: (-item["resolved_count"], -item["judgment_count"], item["surface"]),
    )
    return {
        "generated_at": current,
        "surface": normalized_surface,
        "summary": {
            "judgment_count": len(all_items),
            "resolved_count": len(resolved_items),
            "pending_count": len(pending_items),
            "hit_count": hit_count,
            "miss_count": miss_count,
            "accuracy": accuracy,
            "mean_absolute_error": mean_absolute_error,
        },
        "items": items,
        "surface_breakdown": surface_breakdown,
    }


def _get_entry_by_id(conn: sqlite3.Connection, entry_id: str) -> dict:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT
            id, surface, item_key, score, rationale, judged_at,
            outcome, outcome_score, observed_at, status, created_at, updated_at
        FROM experience_memory_entries
        WHERE id = ?
        """,
        (entry_id,),
    ).fetchone()
    if row is None:
        raise ValueError("experience memory entry 不存在")
    return _entry_row_to_dict(row)


def _entry_row_to_dict(row: sqlite3.Row) -> dict:
    score = int(row["score"] or 0)
    outcome_score = int(row["outcome_score"] or 0) if row["outcome_score"] is not None else 0
    status = str(row["status"] or "pending")
    verdict = ""
    if status == "resolved":
        verdict = _classify_verdict(score=score, outcome_score=outcome_score)
    return {
        "id": str(row["id"] or ""),
        "surface": str(row["surface"] or ""),
        "item_key": str(row["item_key"] or ""),
        "score": score,
        "rationale": str(row["rationale"] or ""),
        "judged_at": str(row["judged_at"] or ""),
        "outcome": str(row["outcome"] or ""),
        "outcome_score": outcome_score,
        "observed_at": str(row["observed_at"] or ""),
        "status": status,
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "judgment_id": str(row["id"] or ""),
        "verdict": verdict,
    }


def _classify_verdict(*, score: int, outcome_score: int) -> str:
    predicted_positive = score >= POSITIVE_SCORE_THRESHOLD
    observed_positive = outcome_score >= POSITIVE_SCORE_THRESHOLD
    return "hit" if predicted_positive == observed_positive else "miss"


def _normalize_datetime(value: datetime | None) -> str:
    return (value or datetime.now()).replace(microsecond=0).isoformat()


def _normalize_score(value: int) -> int:
    return max(0, min(int(value or 0), 100))
