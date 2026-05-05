"""P1-3: stale processing reclaim + dead-letter escalation tests."""

from __future__ import annotations

from knowledge_base.store import (
    claim_knowledge_inbox_items,
    enqueue_knowledge_inbox_item,
    init_db,
    mark_knowledge_inbox_failed,
    requeue_stale_knowledge_inbox_claims,
)


def _make_item(conn, *, idx: int, lane: str = "routine") -> dict:
    item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "rss",
            "source_item_id": f"item-{idx}",
            "title": f"材料 {idx}",
            "raw_content": "内容",
            "lane": lane,
            "created_at": f"2026-04-24T10:00:0{idx}+00:00",
            "updated_at": f"2026-04-24T10:00:0{idx}+00:00",
        },
    )
    conn.commit()
    return item


def _force_processing(conn, *, inbox_id: str, stage: str, claimed_at: str) -> None:
    col = f"{stage}_status"
    conn.execute(
        f"""
        UPDATE knowledge_inbox
        SET {col} = 'processing',
            claimed_by = 'test-worker',
            claimed_at = ?,
            attempt_count = 1
        WHERE id = ?
        """,
        (claimed_at, inbox_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# stale TTL reclaim
# ---------------------------------------------------------------------------

def test_stale_processing_is_reclaimed_to_pending(tmp_path):
    db_path = str(tmp_path / "k.db")
    conn = init_db(db_path)
    try:
        item = _make_item(conn, idx=0)
        iid = item["inbox_id"]
        _force_processing(conn, inbox_id=iid, stage="extract", claimed_at="2026-04-24T08:00:00+00:00")

        reclaimed = requeue_stale_knowledge_inbox_claims(
            conn,
            stage="extract",
            now="2026-04-24T10:00:00+00:00",
            stale_after_minutes=30,
        )

        row = conn.execute(
            "SELECT extract_status, last_error FROM knowledge_inbox WHERE id = ?",
            (iid,),
        ).fetchone()
    finally:
        conn.close()

    assert reclaimed == 1
    assert row["extract_status"] == "pending"
    assert row["last_error"] == "stale_claim_requeued"


def test_item_not_reclaimed_before_ttl(tmp_path):
    db_path = str(tmp_path / "k.db")
    conn = init_db(db_path)
    try:
        item = _make_item(conn, idx=1)
        iid = item["inbox_id"]
        # claimed_at only 5 minutes ago — within 30 min TTL
        _force_processing(conn, inbox_id=iid, stage="extract", claimed_at="2026-04-24T09:55:00+00:00")

        reclaimed = requeue_stale_knowledge_inbox_claims(
            conn,
            stage="extract",
            now="2026-04-24T10:00:00+00:00",
            stale_after_minutes=30,
        )

        row = conn.execute(
            "SELECT extract_status FROM knowledge_inbox WHERE id = ?",
            (iid,),
        ).fetchone()
    finally:
        conn.close()

    assert reclaimed == 0
    assert row["extract_status"] == "processing"


def test_stale_processing_dead_lettered_when_attempts_exhausted(tmp_path):
    db_path = str(tmp_path / "k.db")
    conn = init_db(db_path)
    try:
        item = _make_item(conn, idx=2)
        iid = item["inbox_id"]
        # Manually set attempt_count >= max_attempts
        conn.execute(
            """
            UPDATE knowledge_inbox
            SET extract_status = 'processing',
                claimed_by = 'test-worker',
                claimed_at = '2026-04-24T08:00:00+00:00',
                attempt_count = 3
            WHERE id = ?
            """,
            (iid,),
        )
        conn.commit()

        reclaimed = requeue_stale_knowledge_inbox_claims(
            conn,
            stage="extract",
            now="2026-04-24T10:00:00+00:00",
            stale_after_minutes=30,
            max_attempts=3,
        )

        row = conn.execute(
            "SELECT extract_status, last_error FROM knowledge_inbox WHERE id = ?",
            (iid,),
        ).fetchone()
    finally:
        conn.close()

    assert reclaimed == 1
    assert row["extract_status"] == "dead_letter"
    assert row["last_error"] == "stale_claim_dead_lettered"


def test_stale_processing_below_max_attempts_goes_to_pending(tmp_path):
    db_path = str(tmp_path / "k.db")
    conn = init_db(db_path)
    try:
        item = _make_item(conn, idx=3)
        iid = item["inbox_id"]
        conn.execute(
            """
            UPDATE knowledge_inbox
            SET extract_status = 'processing',
                claimed_by = 'test-worker',
                claimed_at = '2026-04-24T08:00:00+00:00',
                attempt_count = 1
            WHERE id = ?
            """,
            (iid,),
        )
        conn.commit()

        requeue_stale_knowledge_inbox_claims(
            conn,
            stage="extract",
            now="2026-04-24T10:00:00+00:00",
            stale_after_minutes=30,
            max_attempts=3,
        )

        row = conn.execute(
            "SELECT extract_status, last_error FROM knowledge_inbox WHERE id = ?",
            (iid,),
        ).fetchone()
    finally:
        conn.close()

    assert row["extract_status"] == "pending"
    assert row["last_error"] == "stale_claim_requeued"


def test_interactive_lane_not_starved_by_routine_lane(tmp_path):
    """Interactive-lane items must be claimable even when routine-lane slots are taken."""
    db_path = str(tmp_path / "k.db")
    conn = init_db(db_path)
    try:
        # Insert several routine items (already processing — hold claim slots)
        for idx in range(4):
            item = _make_item(conn, idx=idx, lane="routine")
            conn.execute(
                """
                UPDATE knowledge_inbox
                SET extract_status = 'processing',
                    claimed_by = 'routine-worker',
                    claimed_at = '2026-04-24T09:59:00+00:00'
                WHERE id = ?
                """,
                (item["inbox_id"],),
            )
        conn.commit()

        # Insert one interactive item in pending state
        interactive_item = _make_item(conn, idx=99, lane="interactive")
        conn.commit()

        # Claim with a high limit — should still return the interactive item
        claimed = claim_knowledge_inbox_items(
            conn,
            stage="extract",
            worker_name="test-worker",
            limit=10,
        )
    finally:
        conn.close()

    interactive_ids = [
        c["id"]
        for c in claimed
        if c.get("lane") == "interactive" or c.get("id") == interactive_item["inbox_id"]
    ]
    assert interactive_ids, "interactive item must be claimable when routine items are processing"
