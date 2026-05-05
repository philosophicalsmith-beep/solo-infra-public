from __future__ import annotations

from services.app.world_intelligence_backlog_health import build_world_intelligence_backlog_health
from services.app.world_intelligence_governance_queue import enqueue_world_intel_governance_job
from services.app.world_intelligence_ingest import connect_world_intelligence_db, init_world_intelligence_tables


def test_world_intelligence_backlog_health_identifies_governance_bottleneck(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    for index in range(3):
        enqueue_world_intel_governance_job(
            db_path,
            job_type="event_governance",
            event_id=f"wi-{index}",
            payload={"reason": "test"},
            idempotency_key=f"job-{index}",
            now=f"2026-04-24T11:0{index}:00Z",
        )
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = 'done', updated_at = '2026-04-24T11:59:00Z'
            WHERE job_id = (
                SELECT job_id FROM world_intel_governance_jobs ORDER BY created_at LIMIT 1
            )
            """
        )
        conn.commit()

    health = build_world_intelligence_backlog_health(
        db_path,
        now="2026-04-24T12:00:00Z",
    )

    assert health["status"] == "attention"
    assert health["bottleneck_stage"] == "governance"
    assert health["queues"]["governance"]["pending_count"] == 2
    assert health["queues"]["governance"]["throughput_last_15m"] == 1


def test_world_intelligence_backlog_health_marks_dead_letter_as_blocked(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-dead",
        payload={"reason": "test"},
        idempotency_key="job-dead",
        now="2026-04-24T11:00:00Z",
    )
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_governance_jobs
            SET job_status = 'dead_letter',
                last_error = 'target inactive',
                updated_at = '2026-04-24T11:30:00Z'
            WHERE job_id = ?
            """,
            (queued["job_id"],),
        )
        conn.commit()

    health = build_world_intelligence_backlog_health(
        db_path,
        now="2026-04-24T12:00:00Z",
    )

    assert health["status"] == "blocked"
    assert health["queues"]["governance"]["dead_letter_count"] == 1
    assert health["bottleneck_stage"] == "governance"


def test_world_intelligence_backlog_health_exposes_observation_windows(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_raw_items (
                source_name, source_item_id, run_id, batch_id, source_type, url, domain,
                story_key, title_original, snippet_original, publisher, language,
                published_at, fetched_at, process_state, process_attempts, claimed_at,
                claimed_by, processed_at, processor_run_id, last_error, raw_payload_json
            ) VALUES (
                'freshrss', 'raw-1', 'run-1', '', 'rss', 'https://example.com/1', 'example.com',
                'story-1', 'title', '', 'Example', 'en',
                '2026-04-24T11:40:00Z', '2026-04-24T11:40:00Z', 'processed', 1, '',
                '', '2026-04-24T11:52:00Z', 'processor-1', '', '{}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_freshrss_consumption (
                source_name, source_item_id, story_key, freshrss_article_id, event_id,
                processor_run_id, mark_status, marked_read_at, last_error, created_at, updated_at
            ) VALUES (
                'freshrss', 'raw-1', 'story-1', 'article-1', 'wi-1',
                'processor-1', 'marked', '2026-04-24T11:55:00Z', '',
                '2026-04-24T11:55:00Z', '2026-04-24T11:55:00Z'
            )
            """
        )
        conn.commit()

    health = build_world_intelligence_backlog_health(
        db_path,
        now="2026-04-24T12:00:00Z",
    )

    assert health["observation_windows"]["last_15m"]["raw_processed_count"] == 1
    assert health["observation_windows"]["last_15m"]["readback_marked_count"] == 1
    assert health["observation_windows"]["last_30m"]["raw_processed_count"] == 1
    assert health["observation_policy"]["cadence"] == ["T0", "T+15m", "T+30m"]
