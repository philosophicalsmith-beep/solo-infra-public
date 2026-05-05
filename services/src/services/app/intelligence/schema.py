"""World Intelligence SQLite schema owner."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)
from services.sqlite_runtime import connect_sqlite

WORLD_INTEL_SCHEMA_NAME = "services.app.world_intelligence_ingest"
WORLD_INTEL_SCHEMA_VERSION = 11
WORLD_INTEL_SQLITE_BUSY_TIMEOUT_MS = 5000

# Process-level cache: skip redundant DDL after first successful init per db_path.
_SCHEMA_INIT_DONE: set[str] = set()


def configure_world_intelligence_connection(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(f"PRAGMA busy_timeout={int(WORLD_INTEL_SQLITE_BUSY_TIMEOUT_MS)}")
    return conn


def connect_world_intelligence_db(db_path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    path = Path(db_path).expanduser()
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect_sqlite(
        str(path),
        wal=not read_only,
        busy_timeout_ms=WORLD_INTEL_SQLITE_BUSY_TIMEOUT_MS,
        readonly=read_only,
    )
    if read_only:
        return conn
    return configure_world_intelligence_connection(conn)


def init_world_intelligence_tables(db_path: str, *, force: bool = False) -> None:
    resolved = str(Path(db_path).expanduser().resolve())
    if not force and resolved in _SCHEMA_INIT_DONE:
        return
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect_world_intelligence_db(path) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, WORLD_INTEL_SCHEMA_NAME, WORLD_INTEL_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_raw_fetch_runs (
                run_id TEXT PRIMARY KEY,
                source_name TEXT NOT NULL,
                query_text TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ok',
                item_count INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                raw_metadata_json TEXT DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_source_batches (
                source_name TEXT NOT NULL,
                batch_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'discovered',
                discovered_at TEXT NOT NULL,
                import_started_at TEXT DEFAULT '',
                import_finished_at TEXT DEFAULT '',
                raw_item_count INTEGER NOT NULL DEFAULT 0,
                inserted_raw_count INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT DEFAULT '{}',
                last_error TEXT DEFAULT '',
                PRIMARY KEY (source_name, batch_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_raw_items (
                source_name TEXT NOT NULL,
                source_item_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                batch_id TEXT DEFAULT '',
                source_type TEXT NOT NULL,
                url TEXT NOT NULL,
                domain TEXT DEFAULT '',
                story_key TEXT DEFAULT '',
                title_original TEXT NOT NULL,
                snippet_original TEXT DEFAULT '',
                publisher TEXT DEFAULT '',
                language TEXT DEFAULT '',
                published_at TEXT DEFAULT '',
                fetched_at TEXT NOT NULL,
                process_state TEXT NOT NULL DEFAULT 'pending',
                process_attempts INTEGER NOT NULL DEFAULT 0,
                claimed_at TEXT DEFAULT '',
                claimed_by TEXT DEFAULT '',
                processed_at TEXT DEFAULT '',
                processor_run_id TEXT DEFAULT '',
                last_error TEXT DEFAULT '',
                raw_payload_json TEXT DEFAULT '{}',
                PRIMARY KEY (source_name, source_item_id)
            )
            """
        )
        ensure_table_column(conn, "world_intel_raw_items", "batch_id", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "story_key", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "process_state", "TEXT NOT NULL DEFAULT 'pending'")
        ensure_table_column(conn, "world_intel_raw_items", "process_attempts", "INTEGER NOT NULL DEFAULT 0")
        ensure_table_column(conn, "world_intel_raw_items", "claimed_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "claimed_by", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "processed_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "processor_run_id", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "last_error", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "next_retry_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "last_error_kind", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_raw_items", "last_attempted_at", "TEXT DEFAULT ''")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_runs (
                run_id TEXT PRIMARY KEY,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL,
                raw_item_count INTEGER NOT NULL DEFAULT 0,
                event_count INTEGER NOT NULL DEFAULT 0,
                review_count INTEGER NOT NULL DEFAULT 0,
                source_health TEXT NOT NULL DEFAULT 'healthy',
                status TEXT NOT NULL DEFAULT 'ok',
                summary_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_source_state (
                source_name TEXT NOT NULL,
                state_key TEXT NOT NULL,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (source_name, state_key)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                story_key TEXT NOT NULL,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL,
                title_cn TEXT NOT NULL,
                title_original TEXT NOT NULL,
                summary_cn TEXT DEFAULT '',
                main_category TEXT NOT NULL,
                topic_tags_json TEXT DEFAULT '[]',
                source_count INTEGER NOT NULL DEFAULT 0,
                rough_authority_count INTEGER NOT NULL DEFAULT 0,
                importance_judgement TEXT NOT NULL DEFAULT 'low',
                continuity_state TEXT NOT NULL DEFAULT 'new',
                why_included TEXT DEFAULT '',
                classification_confidence REAL NOT NULL DEFAULT 0,
                merge_confidence REAL NOT NULL DEFAULT 0,
                source_mix_json TEXT DEFAULT '[]',
                rank_bucket TEXT NOT NULL DEFAULT 'low',
                rank_tuple_json TEXT DEFAULT '[]',
                read_state TEXT NOT NULL DEFAULT 'unread',
                attention_state TEXT NOT NULL DEFAULT 'fresh',
                first_seen_at TEXT DEFAULT '',
                last_seen_at TEXT DEFAULT '',
                last_material_update_at TEXT DEFAULT '',
                material_update_reason TEXT DEFAULT '',
                last_read_at TEXT DEFAULT '',
                read_version INTEGER NOT NULL DEFAULT 0,
                active_in_window INTEGER NOT NULL DEFAULT 1,
                window_bucket_day TEXT DEFAULT '',
                window_bucket_week TEXT DEFAULT '',
                window_bucket_month TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS frontdoor_hotlist_fetch_runs (
                run_id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                source_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ok',
                item_count INTEGER NOT NULL DEFAULT 0,
                inserted_count INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                metadata_json TEXT DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS frontdoor_hotlist_items (
                source_name TEXT NOT NULL,
                source_item_id TEXT NOT NULL,
                batch_id TEXT NOT NULL DEFAULT '',
                title_original TEXT NOT NULL,
                publisher TEXT DEFAULT '',
                url TEXT NOT NULL,
                published_at TEXT DEFAULT '',
                fetched_at TEXT NOT NULL,
                platform_title TEXT DEFAULT '',
                hotlist_type TEXT DEFAULT '',
                rank INTEGER NOT NULL DEFAULT 0,
                hot_score TEXT DEFAULT '',
                raw_payload_json TEXT DEFAULT '{}',
                PRIMARY KEY (source_name, source_item_id)
            )
            """
        )
        ensure_table_column(conn, "world_intel_events", "read_state", "TEXT NOT NULL DEFAULT 'unread'")
        ensure_table_column(conn, "world_intel_events", "attention_state", "TEXT NOT NULL DEFAULT 'fresh'")
        ensure_table_column(conn, "world_intel_events", "first_seen_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "last_seen_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "last_material_update_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "material_update_reason", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "last_read_at", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "read_version", "INTEGER NOT NULL DEFAULT 0")
        ensure_table_column(conn, "world_intel_events", "active_in_window", "INTEGER NOT NULL DEFAULT 1")
        ensure_table_column(conn, "world_intel_events", "window_bucket_day", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "window_bucket_week", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "window_bucket_month", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "event_version", "INTEGER NOT NULL DEFAULT 1")
        ensure_table_column(conn, "world_intel_events", "merged_into_event_id", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_events", "governance_state", "TEXT DEFAULT 'stable'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_event_sources (
                event_id TEXT NOT NULL,
                publisher TEXT DEFAULT '',
                url TEXT NOT NULL,
                source_type TEXT DEFAULT '',
                published_at TEXT DEFAULT '',
                title_original TEXT DEFAULT '',
                PRIMARY KEY (event_id, url)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_event_updates (
                update_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                story_key TEXT NOT NULL,
                update_kind TEXT NOT NULL,
                title_cn TEXT NOT NULL,
                title_original TEXT NOT NULL,
                summary_cn TEXT DEFAULT '',
                source_count INTEGER NOT NULL DEFAULT 0,
                sources_json TEXT DEFAULT '[]',
                published_at TEXT DEFAULT '',
                continuity_state TEXT DEFAULT '',
                material_update_reason TEXT DEFAULT '',
                importance_judgement TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_thread_memory (
                event_id TEXT PRIMARY KEY,
                canonical_story_key TEXT NOT NULL DEFAULT '',
                title_cn TEXT NOT NULL DEFAULT '',
                title_original TEXT NOT NULL DEFAULT '',
                summary_cn TEXT DEFAULT '',
                normalized_title TEXT DEFAULT '',
                main_category TEXT DEFAULT '',
                topic_tags_json TEXT DEFAULT '[]',
                alias_story_keys_json TEXT DEFAULT '[]',
                alias_titles_json TEXT DEFAULT '[]',
                recent_titles_json TEXT DEFAULT '[]',
                recall_text TEXT DEFAULT '',
                continuity_state TEXT DEFAULT '',
                importance_judgement TEXT NOT NULL DEFAULT 'low',
                first_seen_at TEXT DEFAULT '',
                last_seen_at TEXT DEFAULT '',
                last_material_update_at TEXT DEFAULT '',
                active_in_window INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_thread_aliases (
                event_id TEXT NOT NULL,
                alias_kind TEXT NOT NULL,
                alias_value TEXT NOT NULL,
                normalized_value TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                hit_count INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (event_id, alias_kind, normalized_value)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_review_samples (
                sample_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                story_key TEXT NOT NULL,
                title_original TEXT NOT NULL,
                title_cn TEXT NOT NULL DEFAULT '',
                summary_cn TEXT DEFAULT '',
                proposed_main_category TEXT DEFAULT '',
                proposed_topic_tags_json TEXT DEFAULT '[]',
                classification_confidence REAL NOT NULL DEFAULT 0,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        ensure_table_column(conn, "world_intel_review_samples", "title_cn", "TEXT NOT NULL DEFAULT ''")
        ensure_table_column(conn, "world_intel_review_samples", "summary_cn", "TEXT DEFAULT ''")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_localization_tasks (
                task_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                story_key TEXT NOT NULL,
                title_original TEXT NOT NULL DEFAULT '',
                title_cn TEXT NOT NULL DEFAULT '',
                summary_cn TEXT DEFAULT '',
                target_kind TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                event_payload_json TEXT DEFAULT '{}',
                review_payload_json TEXT DEFAULT '{}',
                update_payload_json TEXT DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'pending',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                next_retry_at TEXT DEFAULT '',
                last_attempt_at TEXT DEFAULT '',
                last_error TEXT DEFAULT '',
                resolved_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_localization_tasks_status
            ON world_intel_localization_tasks(status, next_retry_at, updated_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_raw_items_published_at
            ON world_intel_raw_items(published_at, fetched_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_raw_items_process_state
            ON world_intel_raw_items(process_state, published_at, fetched_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_raw_items_story_key
            ON world_intel_raw_items(story_key, published_at, fetched_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_source_batches_status
            ON world_intel_source_batches(source_name, status, discovered_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_frontdoor_hotlist_items_fetched_at
            ON frontdoor_hotlist_items(fetched_at, publisher, rank)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_events_window
            ON world_intel_events(window_end, main_category)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_events_bucket_week
            ON world_intel_events(window_bucket_week)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_events_bucket_month
            ON world_intel_events(window_bucket_month)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_event_updates_event
            ON world_intel_event_updates(event_id, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_event_updates_story
            ON world_intel_event_updates(story_key, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_thread_memory_last_seen
            ON world_intel_thread_memory(last_seen_at DESC, main_category)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_thread_memory_active
            ON world_intel_thread_memory(active_in_window, last_seen_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_thread_aliases_lookup
            ON world_intel_thread_aliases(alias_kind, normalized_value, last_seen_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_review_samples_run
            ON world_intel_review_samples(run_id)
            """
        )
        # Phase 3: Geo tag tables
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_event_geo (
                event_id TEXT NOT NULL,
                geo_tag TEXT NOT NULL,
                PRIMARY KEY (event_id, geo_tag)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_event_geo_tag
            ON world_intel_event_geo(geo_tag)
            """
        )
        ensure_table_column(conn, "world_intel_events", "primary_geo", "TEXT DEFAULT ''")
        # Phase 4: Manual corrections logging
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_manual_corrections (
                correction_id TEXT PRIMARY KEY,
                operation_type TEXT NOT NULL,
                source_event_id TEXT NOT NULL,
                target_event_id TEXT DEFAULT '',
                source_title TEXT DEFAULT '',
                target_title TEXT DEFAULT '',
                source_story_key TEXT DEFAULT '',
                target_story_key TEXT DEFAULT '',
                operator TEXT DEFAULT 'web_user',
                created_at TEXT NOT NULL
            )
            """
        )
        ensure_table_column(conn, "world_intel_manual_corrections", "reason", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_manual_corrections", "candidate_snapshot_json", "TEXT DEFAULT '{}'")
        ensure_table_column(conn, "world_intel_manual_corrections", "before_state_json", "TEXT DEFAULT '{}'")
        ensure_table_column(conn, "world_intel_manual_corrections", "after_state_json", "TEXT DEFAULT '{}'")
        ensure_table_column(conn, "world_intel_manual_corrections", "superseded_by_correction_id", "TEXT DEFAULT ''")
        ensure_table_column(conn, "world_intel_manual_corrections", "idempotency_key", "TEXT DEFAULT ''")
        conn.execute(
            """
            WITH ranked AS (
                SELECT correction_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY idempotency_key
                           ORDER BY created_at DESC, correction_id DESC
                       ) AS rn
                FROM world_intel_manual_corrections
                WHERE COALESCE(idempotency_key, '') <> ''
            )
            UPDATE world_intel_manual_corrections
            SET idempotency_key = ''
            WHERE correction_id IN (
                SELECT correction_id
                FROM ranked
                WHERE rn > 1
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_manual_corrections_idempotency
            ON world_intel_manual_corrections(idempotency_key, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_world_intel_manual_corrections_idempotency_unique
            ON world_intel_manual_corrections(idempotency_key)
            WHERE COALESCE(idempotency_key, '') <> ''
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_batch_action_receipts (
                receipt_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                reviewed_by TEXT NOT NULL,
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ok',
                action_count INTEGER NOT NULL DEFAULT 0,
                success_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_governance_action_receipts (
                receipt_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                reviewed_by TEXT NOT NULL,
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ok',
                action_count INTEGER NOT NULL DEFAULT 0,
                success_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_action_receipts_created_at
            ON world_intel_governance_action_receipts(created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_batch_action_receipts_created_at
            ON world_intel_batch_action_receipts(created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_hotlist_intake_receipts (
                receipt_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                reviewed_by TEXT NOT NULL,
                reason TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ok',
                item_count INTEGER NOT NULL DEFAULT 0,
                saved_count INTEGER NOT NULL DEFAULT 0,
                duplicate_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_hotlist_intake_receipts_created_at
            ON world_intel_hotlist_intake_receipts(created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_feedback_receipts (
                receipt_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                feedback_type TEXT NOT NULL,
                reason TEXT DEFAULT '',
                actor TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_feedback_receipts_request
            ON world_intel_feedback_receipts(request_id, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_feedback_receipts_event
            ON world_intel_feedback_receipts(event_id, created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_governance_jobs (
                job_id TEXT PRIMARY KEY,
                job_type TEXT NOT NULL,
                story_key TEXT DEFAULT '',
                event_id TEXT DEFAULT '',
                payload_json TEXT DEFAULT '{}',
                job_status TEXT NOT NULL DEFAULT 'pending',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                next_retry_at TEXT DEFAULT '',
                cooldown_until TEXT DEFAULT '',
                claimed_by TEXT DEFAULT '',
                claimed_at TEXT DEFAULT '',
                last_error TEXT DEFAULT '',
                idempotency_key TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_jobs_status
            ON world_intel_governance_jobs(job_type, job_status, next_retry_at, cooldown_until, created_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_jobs_idempotency
            ON world_intel_governance_jobs(idempotency_key)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_governance_memory (
                memory_id TEXT PRIMARY KEY,
                memory_kind TEXT NOT NULL,
                scope_key TEXT DEFAULT '',
                summary_text TEXT NOT NULL,
                source_correction_ids_json TEXT DEFAULT '[]',
                confidence TEXT DEFAULT 'mid',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_memory_status
            ON world_intel_governance_memory(status, memory_kind, updated_at)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_freshrss_consumption (
                source_name TEXT NOT NULL,
                source_item_id TEXT NOT NULL,
                story_key TEXT DEFAULT '',
                freshrss_article_id TEXT NOT NULL,
                event_id TEXT DEFAULT '',
                processor_run_id TEXT DEFAULT '',
                mark_status TEXT NOT NULL DEFAULT 'pending',
                marked_read_at TEXT DEFAULT '',
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (source_name, source_item_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_freshrss_consumption_status
            ON world_intel_freshrss_consumption(mark_status, updated_at)
            """
        )
        # Entity graph tables
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_entities (
                entity_id TEXT PRIMARY KEY,
                name_canonical TEXT NOT NULL,
                entity_type TEXT NOT NULL DEFAULT 'unknown',
                aliases_json TEXT DEFAULT '[]',
                first_seen_at TEXT DEFAULT '',
                last_seen_at TEXT DEFAULT '',
                mention_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_entities_name
            ON world_intel_entities(name_canonical)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_entity_links (
                entity_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                mention_role TEXT NOT NULL DEFAULT 'mention',
                created_at TEXT NOT NULL,
                PRIMARY KEY (entity_id, event_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_entity_links_event
            ON world_intel_entity_links(event_id)
            """
        )
        # Trust read model: deterministic duplicate candidate queue.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_duplicate_candidates (
                candidate_id TEXT PRIMARY KEY,
                source_event_id TEXT NOT NULL,
                target_event_id TEXT NOT NULL,
                score REAL NOT NULL DEFAULT 0,
                reason_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_duplicate_candidates_status
            ON world_intel_duplicate_candidates(status, score, updated_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_duplicate_candidates_source
            ON world_intel_duplicate_candidates(source_event_id, status)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_duplicate_candidates_target
            ON world_intel_duplicate_candidates(target_event_id, status)
            """
        )
        # Governance suggestion advisory layer (P3): suggestion-only, never auto-executes.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS world_intel_governance_suggestions (
                suggestion_id TEXT PRIMARY KEY,
                subject_type TEXT NOT NULL,
                subject_id TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'suggested',
                generator TEXT NOT NULL,
                model_version TEXT NOT NULL DEFAULT '',
                input_hash TEXT NOT NULL,
                output_hash TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                operator_action_json TEXT NOT NULL DEFAULT '{}',
                UNIQUE (generator, subject_id, input_hash)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_suggestions_subject
            ON world_intel_governance_suggestions(subject_type, subject_id, status, updated_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_world_intel_governance_suggestions_status
            ON world_intel_governance_suggestions(status, created_at)
            """
        )
        record_schema_version(conn, WORLD_INTEL_SCHEMA_NAME, WORLD_INTEL_SCHEMA_VERSION)
        conn.commit()
    _SCHEMA_INIT_DONE.add(resolved)
