from __future__ import annotations

import json
import sqlite3

from services.app.intelligence.config import DEFAULT_RAW_ITEM_RETENTION_DAYS
from services.app.world_intelligence_ingest import (
    claim_world_intel_story_keys,
    claim_specific_world_intel_story_keys,
    connect_world_intelligence_db,
    init_world_intelligence_tables,
    list_claimable_world_intel_story_keys,
    list_world_intel_story_raw_items,
    mark_world_intel_story_failed,
    release_world_intel_story_claim,
    prune_world_intelligence_hot_storage,
    requeue_stale_world_intel_claims,
    record_world_intel_raw_items,
    upsert_world_intel_source_batch,
)


def test_record_world_intel_raw_items_persists_normalized_rows(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    inserted = record_world_intel_raw_items(
        db_path,
        run_id="wi-raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "A new agent protocol is released.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {"title": "OpenAI launches new agent tooling"},
            }
        ],
    )

    assert inserted == 1

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT run_id, source_name, title_original, publisher, raw_payload_json FROM world_intel_raw_items"
        ).fetchone()

    assert row == (
        "wi-raw-1",
        "legacy_feed",
        "OpenAI launches new agent tooling",
        "Reuters",
        json.dumps({"title": "OpenAI launches new agent tooling"}, ensure_ascii=False),
    )


def test_record_world_intel_raw_items_deduplicates_same_source_item(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    item = {
        "source_item_id": "legacy_feed-1",
        "source_type": "legacy_feed",
        "title_original": "OpenAI launches new agent tooling",
        "snippet_original": "A new agent protocol is released.",
        "url": "https://example.com/a",
        "publisher": "Reuters",
        "language": "English",
        "published_at": "2026-04-14T00:00:00Z",
        "raw_payload": {"title": "OpenAI launches new agent tooling"},
    }

    first_inserted = record_world_intel_raw_items(
        db_path,
        run_id="wi-raw-1",
        source_name="legacy_feed",
        items=[item],
    )
    second_inserted = record_world_intel_raw_items(
        db_path,
        run_id="wi-raw-2",
        source_name="legacy_feed",
        items=[item],
    )

    with sqlite3.connect(db_path) as conn:
        raw_count = conn.execute("SELECT COUNT(*) FROM world_intel_raw_items").fetchone()[0]
        run_count = conn.execute("SELECT COUNT(*) FROM world_intel_raw_fetch_runs").fetchone()[0]

    assert first_inserted == 1
    assert second_inserted == 0
    assert raw_count == 1
    assert run_count == 2


def test_init_world_intelligence_tables_enables_wal_and_busy_timeout(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with connect_world_intelligence_db(db_path) as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]

    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) >= 5000


def test_init_world_intelligence_tables_adds_localization_queue_and_review_cn_columns(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        review_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(world_intel_review_samples)").fetchall()
        }
        queue_tables = {
            str(row[0] or "")
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'world_intel_localization_tasks'"
            ).fetchall()
        }

    assert {"title_cn", "summary_cn"}.issubset(review_columns)
    assert queue_tables == {"world_intel_localization_tasks"}


def test_init_world_intelligence_tables_adds_claimable_queue_columns(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    with sqlite3.connect(db_path) as conn:
        raw_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(world_intel_raw_items)").fetchall()
        }

    assert {"next_retry_at", "last_error_kind", "last_attempted_at"}.issubset(raw_columns)


def test_requeue_stale_world_intel_claims_returns_claimed_rows_to_pending(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-1",
                "source_type": "legacy_feed",
                "title_original": "OpenAI launches new agent tooling",
                "snippet_original": "A new agent protocol is released.",
                "url": "https://example.com/a",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    claim_world_intel_story_keys(db_path, limit=1, processor_run_id="proc-1")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET claimed_at = '2026-04-14T00:00:00Z'
            WHERE source_item_id = 'legacy_feed-1'
            """
        )
        conn.commit()

    reclaimed = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T01:00:00Z",
        stale_after_minutes=30,
    )

    assert reclaimed == 1
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, claimed_by, claimed_at
            FROM world_intel_raw_items
            WHERE source_item_id = 'legacy_feed-1'
            """
        ).fetchone()
    assert row == ("pending", "", "")


def test_claim_world_intel_story_keys_only_claims_items_inside_processing_window(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-window-claim",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "old-story",
                "source_type": "legacy_feed",
                "title_original": "Older background story",
                "snippet_original": "Outside current processing window.",
                "url": "https://example.com/old",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-10T00:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "new-story",
                "source_type": "legacy_feed",
                "title_original": "Fresh current story",
                "snippet_original": "Inside current processing window.",
                "url": "https://example.com/new",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-15T08:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    # old-story 的 fetched_at 也要设为旧时间，否则 fetched_at 回退逻辑会把它捞回来
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_raw_items SET fetched_at = ? WHERE source_item_id = ?",
            ("2026-04-10T00:00:00Z", "old-story"),
        )
        conn.commit()

    claimed = claim_world_intel_story_keys(
        db_path,
        limit=4,
        processor_run_id="proc-window",
        window_start="2026-04-14T08:00:00Z",
        window_end="2026-04-15T08:30:00Z",
    )

    assert len(claimed) == 1
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_item_id, process_state
            FROM world_intel_raw_items
            ORDER BY source_item_id ASC
            """
        ).fetchall()

    assert rows == [
        ("new-story", "claimed"),
        ("old-story", "pending"),
    ]


def test_claim_world_intel_story_keys_catches_future_published_at_within_buffer(tmp_path):
    """P0 回归: legacy feed 的 published_at 可能超出 window_end（15min bucket 把 event_date
    标到未来几分钟）。claim 必须在 window_end 基础上加合理 buffer，否则：
        - count_pending 全表统计（正确）
        - claim 按窗口过滤 → 0 条
        - processor 每 tick 显示 pending 涨但 claim=0，LLM 从不被调用
    线上复现: pending=179, claim=0 持续 30+ 轮 tick。
    """
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-future-published",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "future-published",
                "source_type": "legacy_feed",
                "title_original": "Story with future published_at (legacy feed bucket)",
                "snippet_original": "legacy feed marks event_date to 15min bucket start.",
                "url": "https://example.com/future",
                "publisher": "Reuters",
                "language": "English",
                # 比 window_end 晚 6 分钟 (legacy feed 典型: window_end=11:09, published=11:15)
                "published_at": "2026-04-17T11:15:00Z",
                "raw_payload": {},
            },
        ],
    )

    claimed = claim_world_intel_story_keys(
        db_path,
        limit=4,
        processor_run_id="proc-future",
        window_start="2026-04-16T11:09:00Z",
        window_end="2026-04-17T11:09:00Z",  # published_at 超出 6 分钟
    )

    assert len(claimed) == 1, (
        "legacy feed published_at 未来 6 分钟的 item 必须能被 claim，"
        "否则 processor 永远看不到 pending 队列"
    )
    story_items = list_world_intel_story_raw_items(
        db_path,
        story_key=claimed[0],
        window_start="2026-04-16T11:09:00Z",
        window_end="2026-04-17T11:09:00Z",
    )

    assert len(story_items) == 1, (
        "claim 到的 future-published legacy feed item 必须能被后续 story 明细查询取回；"
        "否则 processor 会 claim 成功但读取为空，最终被错误标记为 processed"
    )
    assert story_items[0]["source_item_id"] == "future-published"


def test_claim_world_intel_story_keys_fetched_at_fallback(tmp_path):
    """P0: cn_wire 条目 published_at 很老但 fetched_at 在窗口内时必须被 claim。

    复现场景：cn_wire item published_at=2026-04-16（超出 24h 窗口），
    但 fetched_at=2026-04-17（刚刚抓到），应给予一次处理机会。
    """
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-fetched-fallback",
        source_name="cn_wire",
        items=[
            {
                "source_item_id": "old-pub-fresh-fetch",
                "source_type": "cn_wire",
                "title_original": "新闻标题",
                "snippet_original": "published_at 老旧但刚抓到的条目",
                "url": "https://example.com/old-pub",
                "publisher": "中新网",
                "language": "Chinese",
                "published_at": "2026-04-15T10:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "truly-old",
                "source_type": "cn_wire",
                "title_original": "旧新闻",
                "snippet_original": "真正过期的旧条目",
                "url": "https://example.com/truly-old",
                "publisher": "中新网",
                "language": "Chinese",
                "published_at": "2026-04-10T10:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    # 手动设置 fetched_at: 第一条是最近抓的，第二条也是同批次所以 fetched_at 也相近
    # 但 published_at 差异很大
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_raw_items SET fetched_at = ? WHERE source_item_id = ?",
            ("2026-04-17T08:00:00Z", "old-pub-fresh-fetch"),
        )
        conn.execute(
            "UPDATE world_intel_raw_items SET fetched_at = ? WHERE source_item_id = ?",
            ("2026-04-12T08:00:00Z", "truly-old"),
        )
        conn.commit()

    # 窗口: 2026-04-17 05:00 ~ 2026-04-18 05:00
    # old-pub-fresh-fetch: published_at=04-15 不在窗口，但 fetched_at=04-17 08:00 在窗口内
    # truly-old: published_at=04-10 不在窗口，fetched_at=04-12 也不在窗口
    claimed = claim_world_intel_story_keys(
        db_path,
        limit=10,
        processor_run_id="proc-fetched",
        window_start="2026-04-17T05:00:00Z",
        window_end="2026-04-18T05:00:00Z",
    )

    assert len(claimed) == 1, (
        "published_at 虽老但 fetched_at 在窗口内的条目必须被 claim"
    )
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT source_item_id, process_state FROM world_intel_raw_items ORDER BY source_item_id"
        ).fetchall()
    assert rows == [
        ("old-pub-fresh-fetch", "claimed"),
        ("truly-old", "pending"),
    ]


def test_failed_items_must_requeue_to_pending_before_claim(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-retryable",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "retryable-1",
                "source_type": "legacy_feed",
                "title_original": "Retryable world intel item",
                "snippet_original": "The item should be claimable after retry window.",
                "url": "https://example.com/retryable-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    story_key = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-1",
        now="2026-04-14T01:00:00Z",
    )[0]

    mark_world_intel_story_failed(
        db_path,
        story_key=story_key,
        processor_run_id="proc-1",
        error_message="Request timed out.",
        error_kind="timeout",
        retry_after_seconds=60,
        now="2026-04-14T01:00:00Z",
    )

    claimed_early = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-2",
        now="2026-04-14T01:00:30Z",
    )
    claimed_before_requeue = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-3",
        now="2026-04-14T01:01:01Z",
    )
    requeued = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T01:01:01Z",
        stale_after_minutes=30,
    )
    claimed_ready = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-3",
        now="2026-04-14T01:01:02Z",
    )

    assert claimed_early == []
    assert claimed_before_requeue == []
    assert requeued == 1
    assert claimed_ready == [story_key]

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, claimed_by, process_attempts, last_error_kind, next_retry_at
            FROM world_intel_raw_items
            WHERE source_item_id = 'retryable-1'
            """
        ).fetchone()

    assert row == ("claimed", "proc-3", 2, "timeout", "")


def test_failed_story_retries_until_dead_letter_without_duplicate_claims(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-retry-cycle",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "retry-cycle-1",
                "source_type": "legacy_feed",
                "title_original": "Retry cycle world intel item",
                "snippet_original": "The item should retry once then dead-letter.",
                "url": "https://example.com/retry-cycle-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )

    first_claim = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-1",
        now="2026-04-14T01:00:00Z",
        max_process_attempts=2,
    )
    duplicate_claim = claim_specific_world_intel_story_keys(
        db_path,
        story_keys=first_claim,
        processor_run_id="proc-2",
        now="2026-04-14T01:00:01Z",
        max_process_attempts=2,
    )
    first_failure = mark_world_intel_story_failed(
        db_path,
        story_key=first_claim[0],
        processor_run_id="proc-1",
        error_message="transient timeout",
        error_kind="timeout",
        retry_after_seconds=60,
        max_process_attempts=2,
        now="2026-04-14T01:00:02Z",
    )
    early_requeue = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T01:00:30Z",
        stale_after_minutes=30,
        max_process_attempts=2,
    )
    ready_requeue = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T01:01:03Z",
        stale_after_minutes=30,
        max_process_attempts=2,
    )
    second_claim = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-3",
        now="2026-04-14T01:01:04Z",
        max_process_attempts=2,
    )
    final_failure = mark_world_intel_story_failed(
        db_path,
        story_key=first_claim[0],
        processor_run_id="proc-3",
        error_message="transient timeout again",
        error_kind="timeout",
        retry_after_seconds=60,
        max_process_attempts=2,
        now="2026-04-14T01:01:05Z",
    )
    final_claim = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-4",
        now="2026-04-14T01:02:10Z",
        max_process_attempts=2,
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, process_attempts, claimed_by, next_retry_at, last_error_kind
            FROM world_intel_raw_items
            WHERE source_item_id = 'retry-cycle-1'
            """
        ).fetchone()

    assert first_claim
    assert duplicate_claim == []
    assert first_failure["status"] == "failed"
    assert early_requeue == 0
    assert ready_requeue == 1
    assert second_claim == first_claim
    assert final_failure["status"] == "dead_letter"
    assert final_claim == []
    assert row == ("dead_letter", 2, "", "", "timeout")


def test_list_claimable_world_intel_story_keys_does_not_mutate_queue_state(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-preview",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "preview-1",
                "source_type": "legacy_feed",
                "title_original": "Preview claimable story one",
                "snippet_original": "Should be visible to preview without being claimed.",
                "url": "https://example.com/preview-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "preview-2",
                "source_type": "legacy_feed",
                "title_original": "Preview claimable story two",
                "snippet_original": "Should stay pending after preview.",
                "url": "https://example.com/preview-2",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T02:00:00Z",
                "raw_payload": {},
            },
        ],
    )

    claimable = list_claimable_world_intel_story_keys(
        db_path,
        limit=2,
        processor_run_id="proc-preview",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T03:00:00Z",
        now="2026-04-18T03:00:00Z",
    )

    assert len(claimable) == 2
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_item_id, process_state, claimed_by
            FROM world_intel_raw_items
            ORDER BY source_item_id ASC
            """
        ).fetchall()

    assert rows == [
        ("preview-1", "pending", ""),
        ("preview-2", "pending", ""),
    ]


def test_list_claimable_world_intel_story_keys_prioritizes_authoritative_multi_source_backlog(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-priority",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "old-local",
                "source_type": "legacy_feed",
                "title_original": "Local festival opens downtown",
                "snippet_original": "A low-impact local item arrived first.",
                "url": "https://example.com/local-festival",
                "publisher": "Local Blog",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "priority-reuters",
                "source_type": "legacy_feed",
                "title_original": "Central bank emergency meeting rattles markets",
                "snippet_original": "Reuters reports a global market signal.",
                "url": "https://www.reuters.com/markets/central-bank-emergency",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T02:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "priority-bbc",
                "source_type": "legacy_feed",
                "title_original": "Central bank emergency meeting rattles markets",
                "snippet_original": "BBC reports the same global market signal.",
                "url": "https://www.bbc.com/news/business-central-bank",
                "publisher": "BBC",
                "language": "English",
                "published_at": "2026-04-18T02:05:00Z",
                "raw_payload": {},
            },
        ],
    )

    claimable = list_claimable_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-priority",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T03:00:00Z",
        now="2026-04-18T03:00:00Z",
    )

    assert claimable == ["bank|central|emergency|meeting"]


def test_claim_specific_world_intel_story_keys_only_claims_selected_story_keys(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-claim-specific",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "specific-1",
                "source_type": "legacy_feed",
                "title_original": "Specific claim story one",
                "snippet_original": "Should be claimed explicitly.",
                "url": "https://example.com/specific-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            },
            {
                "source_item_id": "specific-2",
                "source_type": "legacy_feed",
                "title_original": "Specific claim story two",
                "snippet_original": "Should remain pending when not selected.",
                "url": "https://example.com/specific-2",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T02:00:00Z",
                "raw_payload": {},
            },
        ],
    )
    claimable = list_claimable_world_intel_story_keys(
        db_path,
        limit=2,
        processor_run_id="proc-preview",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T03:00:00Z",
        now="2026-04-18T03:00:00Z",
    )

    claimed = claim_specific_world_intel_story_keys(
        db_path,
        story_keys=claimable[:1],
        processor_run_id="proc-claim-specific",
        now="2026-04-18T03:00:00Z",
    )

    assert claimed == claimable[:1]
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT source_item_id, process_state, claimed_by, processor_run_id
            FROM world_intel_raw_items
            ORDER BY source_item_id ASC
            """
        ).fetchall()

    assert rows == [
        ("specific-1", "claimed", "proc-claim-specific", "proc-claim-specific"),
        ("specific-2", "pending", "", ""),
    ]


def test_release_world_intel_story_claim_restores_pending_without_consuming_attempt(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-release-claim",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "release-1",
                "source_type": "legacy_feed",
                "title_original": "Release claim story",
                "snippet_original": "Should go back to pending without burning an attempt.",
                "url": "https://example.com/release-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    claimable = list_claimable_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-release-preview",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T03:00:00Z",
        now="2026-04-18T03:00:00Z",
    )
    claim_specific_world_intel_story_keys(
        db_path,
        story_keys=claimable,
        processor_run_id="proc-release",
        now="2026-04-18T03:00:00Z",
    )

    payload = release_world_intel_story_claim(
        db_path,
        story_key=claimable[0],
        processor_run_id="proc-release",
        now="2026-04-18T03:01:00Z",
        reason="soft_deadline_requeued",
        error_kind="processor_deadline",
    )

    assert payload["status"] == "pending"

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, process_attempts, claimed_by, processor_run_id, last_error, last_error_kind
            FROM world_intel_raw_items
            WHERE source_item_id = 'release-1'
            """
        ).fetchone()

    assert row == ("pending", 0, "", "", "soft_deadline_requeued", "processor_deadline")


def test_release_world_intel_story_claim_with_retry_after_delays_reclaim(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-release-claim-retry",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "release-retry-1",
                "source_type": "legacy_feed",
                "title_original": "Release claim story with retry",
                "snippet_original": "Should wait before becoming claimable again.",
                "url": "https://example.com/release-retry-1",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-18T01:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    claimable = list_claimable_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-release-retry-preview",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T03:00:00Z",
        now="2026-04-18T03:00:00Z",
    )
    claim_specific_world_intel_story_keys(
        db_path,
        story_keys=claimable,
        processor_run_id="proc-release-retry",
        now="2026-04-18T03:00:00Z",
    )

    payload = release_world_intel_story_claim(
        db_path,
        story_key=claimable[0],
        processor_run_id="proc-release-retry",
        now="2026-04-18T03:01:00Z",
        reason="merge_cloud_retry_queued",
        error_kind="merge_timeout",
        retry_after_seconds=300,
    )

    assert payload["status"] == "pending"
    assert payload["next_retry_at"] == "2026-04-18T03:06:00Z"
    assert (
        list_claimable_world_intel_story_keys(
            db_path,
            limit=1,
            processor_run_id="proc-release-retry-preview-early",
            window_start="2026-04-18T00:00:00Z",
            window_end="2026-04-18T04:00:00Z",
            now="2026-04-18T03:02:00Z",
        )
        == []
    )
    assert list_claimable_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-release-retry-preview-late",
        window_start="2026-04-18T00:00:00Z",
        window_end="2026-04-18T04:00:00Z",
        now="2026-04-18T03:06:00Z",
    ) == claimable


def test_list_world_intel_story_raw_items_fetched_at_fallback(tmp_path):
    """P0 补全: claim 到的条目在 list_world_intel_story_raw_items 中也必须返回。

    如果 list_world_intel_story_raw_items 仅按 published_at 窗口过滤，
    那么 claimed 条目会在后续读取时变成空集合，最终被静默标记为 processed 而丢弃。
    """
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-list-fallback",
        source_name="cn_wire",
        items=[
            {
                "source_item_id": "old-pub-fresh-fetch-list",
                "source_type": "cn_wire",
                "title_original": "旧发布时间但刚抓到的新闻",
                "snippet_original": "应该被 list 返回",
                "url": "https://example.com/old-pub-list",
                "publisher": "中新网",
                "language": "Chinese",
                "published_at": "2026-04-15T10:00:00Z",
                "raw_payload": {},
            },
        ],
    )
    # 设置 fetched_at 在窗口内
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_raw_items SET fetched_at = ? WHERE source_item_id = ?",
            ("2026-04-17T08:00:00Z", "old-pub-fresh-fetch-list"),
        )
        story_key = conn.execute(
            "SELECT story_key FROM world_intel_raw_items WHERE source_item_id = ?",
            ("old-pub-fresh-fetch-list",),
        ).fetchone()[0]
        conn.commit()

    # 窗口: 2026-04-17 05:00 ~ 2026-04-18 05:00
    # published_at=04-15 不在窗口, 但 fetched_at=04-17 08:00 在窗口内
    story_items = list_world_intel_story_raw_items(
        db_path,
        story_key=story_key,
        window_start="2026-04-17T05:00:00Z",
        window_end="2026-04-18T05:00:00Z",
    )
    assert len(story_items) == 1, (
        "published_at 虽老但 fetched_at 在窗口内的条目必须被 list_world_intel_story_raw_items 返回，"
        "否则 claim 到的条目会在读取时变成空集合被丢弃"
    )
    assert story_items[0]["source_item_id"] == "old-pub-fresh-fetch-list"


def test_prune_world_intelligence_hot_storage_removes_old_raw_and_inactive_events(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_raw_items (
                source_name, source_item_id, run_id, batch_id, source_type, url, domain, story_key,
                title_original, snippet_original, publisher, language, published_at, fetched_at,
                process_state, process_attempts, claimed_at, claimed_by, processed_at, processor_run_id,
                last_error, raw_payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy_feed",
                "raw-old",
                "raw-run-old",
                "20260301000000",
                "legacy_feed",
                "https://example.com/raw-old",
                "example.com",
                "example.com:raw|old",
                "Old raw item",
                "",
                "Reuters",
                "English",
                "2026-03-01T00:00:00Z",
                "2026-03-01T00:05:00Z",
                "processed",
                1,
                "",
                "",
                "2026-03-01T00:10:00Z",
                "proc-old",
                "",
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json,
                read_state, attention_state, first_seen_at, last_seen_at, last_material_update_at,
                material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "wi_old",
                "run-old",
                "example.com:old|event",
                "2026-03-01T00:00:00Z",
                "2026-03-01T01:00:00Z",
                "旧事件",
                "Old event",
                "旧事件摘要",
                "国际",
                "[]",
                1,
                0,
                "low",
                "new",
                "",
                0.9,
                0.8,
                '["legacy_feed"]',
                "low",
                "[1,1,0,1]",
                "read",
                "settled",
                "2026-03-01T01:00:00Z",
                "2026-03-01T01:00:00Z",
                "2026-03-01T01:00:00Z",
                "archived",
                "2026-03-01T02:00:00Z",
                1,
                0,
                "2026-03-01",
                "2026-W09",
                "2026-03",
                "2026-03-01T01:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_sources (
                event_id, publisher, url, source_type, published_at, title_original
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "wi_old",
                "Reuters",
                "https://example.com/old-event",
                "legacy_feed",
                "2026-03-01T01:00:00Z",
                "Old event",
            ),
        )
        conn.commit()

    report = prune_world_intelligence_hot_storage(
        db_path,
        now="2026-04-15T00:00:00Z",
        raw_retention_days=3,
        inactive_event_retention_days=30,
    )

    assert report == {
        "raw_items_deleted": 1,
        "events_deleted": 1,
        "event_updates_deleted": 0,
        "event_sources_deleted": 1,
    }
    with sqlite3.connect(db_path) as conn:
        raw_count = conn.execute("SELECT COUNT(*) FROM world_intel_raw_items").fetchone()[0]
        event_count = conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()[0]
        source_count = conn.execute("SELECT COUNT(*) FROM world_intel_event_sources").fetchone()[0]
    assert raw_count == 0
    assert event_count == 0
    assert source_count == 0


def test_default_raw_item_retention_days_matches_short_lived_hotlist_policy():
    assert DEFAULT_RAW_ITEM_RETENTION_DAYS == 2


def test_upsert_world_intel_source_batch_preserves_nonzero_inserted_count(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    upsert_world_intel_source_batch(
        db_path,
        source_name="legacy_feed",
        batch_id="20260415133000",
        status="imported",
        raw_item_count=1334,
        inserted_raw_count=1334,
        metadata={"requested_batch_id": "20260415133000"},
    )
    upsert_world_intel_source_batch(
        db_path,
        source_name="legacy_feed",
        batch_id="20260415133000",
        status="imported",
        raw_item_count=1334,
        inserted_raw_count=0,
        metadata={"requested_batch_id": "20260415134500"},
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT status, raw_item_count, inserted_raw_count
            FROM world_intel_source_batches
            WHERE source_name = 'legacy_feed' AND batch_id = '20260415133000'
            """
        ).fetchone()

    assert row == ("imported", 1334, 1334)


# --- P1-2: failed 条目自动重试测试 ---

def test_requeue_stale_claims_also_retries_failed_items(tmp_path):
    """failed 条目如果重试次数未达上限，应回收为 pending。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-fail-1",
                "source_type": "legacy_feed",
                "title_original": "Failed event recovery test",
                "snippet_original": "",
                "url": "https://example.com/fail",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    # 手动设置为 failed 状态，process_attempts=1
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_state = 'failed',
                process_attempts = 1,
                claimed_at = '2026-04-14T00:00:00Z',
                last_error = 'test_error'
            WHERE source_item_id = 'legacy_feed-fail-1'
            """
        )
        conn.commit()

    reclaimed = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T02:00:00Z",
        stale_after_minutes=30,
    )

    assert reclaimed >= 1
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE source_item_id = 'legacy_feed-fail-1'"
        ).fetchone()
    assert row[0] == "pending"


def test_requeue_stale_claims_does_not_retry_failed_inside_backoff_window(tmp_path):
    """failed 条目在退避窗口内（claimed_at 还不够老）不应回收。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-recent-fail",
                "source_type": "legacy_feed",
                "title_original": "Recently failed item",
                "snippet_original": "",
                "url": "https://example.com/recent-fail",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    # failed 10分钟前，退避窗口 30 分钟还没到
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_state = 'failed',
                process_attempts = 1,
                claimed_at = '2026-04-14T01:50:00Z',
                last_error = 'transient_error'
            WHERE source_item_id = 'legacy_feed-recent-fail'
            """
        )
        conn.commit()

    reclaimed = requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T02:00:00Z",
        stale_after_minutes=30,
    )

    assert reclaimed == 0
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE source_item_id = 'legacy_feed-recent-fail'"
        ).fetchone()
    # 退避窗口内应保持 failed
    assert row[0] == "failed"


def test_requeue_stale_claims_does_not_retry_exhausted_items(tmp_path):
    """重试次数达上限的 failed 条目不应回收。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-1",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-exhaust-1",
                "source_type": "legacy_feed",
                "title_original": "Exhausted retry test",
                "snippet_original": "",
                "url": "https://example.com/exhaust",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    # process_attempts=3（已达上限）
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_state = 'failed',
                process_attempts = 3,
                claimed_at = '2026-04-14T00:00:00Z',
                last_error = 'repeated_error'
            WHERE source_item_id = 'legacy_feed-exhaust-1'
            """
        )
        conn.commit()

    requeue_stale_world_intel_claims(
        db_path,
        now="2026-04-14T02:00:00Z",
        stale_after_minutes=30,
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE source_item_id = 'legacy_feed-exhaust-1'"
        ).fetchone()
    # 应仍为 failed
    assert row[0] == "failed"


def test_mark_world_intel_story_failed_marks_dead_letter_when_attempts_exhausted(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    record_world_intel_raw_items(
        db_path,
        run_id="raw-dead-letter",
        source_name="legacy_feed",
        items=[
            {
                "source_item_id": "legacy_feed-dead-letter-1",
                "source_type": "legacy_feed",
                "title_original": "Dead letter candidate",
                "snippet_original": "",
                "url": "https://example.com/dead-letter",
                "publisher": "Reuters",
                "language": "English",
                "published_at": "2026-04-14T00:00:00Z",
                "raw_payload": {},
            }
        ],
    )
    story_key = claim_world_intel_story_keys(
        db_path,
        limit=1,
        processor_run_id="proc-dead-letter",
        now="2026-04-14T01:00:00Z",
    )[0]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_attempts = 3
            WHERE source_item_id = 'legacy_feed-dead-letter-1'
            """
        )
        conn.commit()

    mark_world_intel_story_failed(
        db_path,
        story_key=story_key,
        processor_run_id="proc-dead-letter",
        error_message="classification retries exhausted",
        error_kind="classification_timeout",
        retry_after_seconds=120,
        max_process_attempts=3,
        now="2026-04-14T01:05:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT process_state, last_error_kind, next_retry_at, claimed_by
            FROM world_intel_raw_items
            WHERE source_item_id = 'legacy_feed-dead-letter-1'
            """
        ).fetchone()

    assert row == ("dead_letter", "classification_timeout", "", "")


# --- read_only connection ---

def test_connect_world_intelligence_db_read_only(tmp_path):
    """read_only=True should open the DB in read-only mode.
    Write attempts should raise OperationalError."""
    import sqlite3
    from services.app.world_intelligence_ingest import (
        connect_world_intelligence_db,
        init_world_intelligence_tables,
    )

    db_path = str(tmp_path / "test.db")
    init_world_intelligence_tables(db_path, force=True)

    ro_conn = connect_world_intelligence_db(db_path, read_only=True)
    try:
        # Read should work
        rows = ro_conn.execute("SELECT COUNT(*) FROM world_intel_events").fetchone()
        assert rows[0] == 0

        # Write should fail
        try:
            ro_conn.execute("INSERT INTO world_intel_events (event_id) VALUES ('test')")
            assert False, "Write on read-only connection should raise"
        except sqlite3.OperationalError:
            pass  # expected
    finally:
        ro_conn.close()
