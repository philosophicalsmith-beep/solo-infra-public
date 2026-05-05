"""Schema initialization helpers for the shared fact store."""

from pathlib import Path

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_table_column,
    ensure_schema_versions_table,
    record_schema_version,
)
from solo_agent.core.fact_db import connect_fact_db


FACT_STORE_SCHEMA_NAME = "solo_agent.fact_store"
FACT_STORE_SCHEMA_VERSION = 5


def init_fact_tables(db_path: str) -> None:
    """Initialize fact tables inside the shared fact database."""
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = connect_fact_db(str(path), busy_timeout_ms=5000)
    ensure_schema_versions_table(conn)
    assert_supported_schema_version(conn, FACT_STORE_SCHEMA_NAME, FACT_STORE_SCHEMA_VERSION)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS published_runs (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pushed_articles (
            article_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            pushed_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ingested_articles (
            article_id TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            url TEXT DEFAULT '',
            source TEXT DEFAULT '',
            published INTEGER DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            first_seen_run_id TEXT DEFAULT '',
            first_seen_skill TEXT DEFAULT '',
            last_seen_run_id TEXT DEFAULT '',
            last_seen_skill TEXT DEFAULT '',
            first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
            alerted_at TEXT DEFAULT '',
            settled_at TEXT DEFAULT '',
            pushed_at TEXT DEFAULT ''
        )
    """)
    ensure_table_column(conn, "ingested_articles", "payload_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "ingested_articles", "first_seen_run_id", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "first_seen_skill", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "last_seen_run_id", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "last_seen_skill", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "first_seen_at", "TEXT DEFAULT CURRENT_TIMESTAMP")
    ensure_table_column(conn, "ingested_articles", "last_seen_at", "TEXT DEFAULT CURRENT_TIMESTAMP")
    ensure_table_column(conn, "ingested_articles", "alerted_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "settled_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "ingested_articles", "pushed_at", "TEXT DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS archive_decisions (
            run_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            archive_reason TEXT NOT NULL,
            score INTEGER DEFAULT 0,
            ai_category TEXT DEFAULT '',
            representative_id TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, article_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS archive_exports (
            run_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            staging_path TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT DEFAULT '{}',
            error_message TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, article_id, staging_path)
        )
    """)
    ensure_table_column(conn, "archive_exports", "payload_json", "TEXT DEFAULT '{}'")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS research_runs (
            run_id TEXT PRIMARY KEY,
            parent_run_id TEXT DEFAULT '',
            topic TEXT NOT NULL,
            locale TEXT NOT NULL,
            run_type TEXT NOT NULL,
            watchlist_set TEXT DEFAULT '',
            window_days INTEGER DEFAULT 30,
            depth TEXT DEFAULT 'standard',
            delivery_mode TEXT DEFAULT 'kb_only',
            status TEXT DEFAULT 'ok',
            engine_reports_json TEXT DEFAULT '[]',
            summary_json TEXT DEFAULT '{}',
            report_json TEXT DEFAULT '{}',
            report_markdown TEXT DEFAULT '',
            finding_count INTEGER DEFAULT 0,
            kb_candidate_count INTEGER DEFAULT 0,
            published_message_count INTEGER DEFAULT 0,
            source_run_ids_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_runs_run_type_created_at "
        "ON research_runs (run_type, created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_runs_topic_locale "
        "ON research_runs (topic, locale, created_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS research_findings (
            finding_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            topic TEXT NOT NULL,
            locale TEXT NOT NULL,
            platform TEXT DEFAULT '',
            title TEXT DEFAULT '',
            summary TEXT DEFAULT '',
            url TEXT DEFAULT '',
            score INTEGER DEFAULT 0,
            source TEXT DEFAULT '',
            author TEXT DEFAULT '',
            published_at TEXT DEFAULT '',
            relevance TEXT DEFAULT '',
            rank_index INTEGER DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_findings_run_score "
        "ON research_findings (run_id, score DESC, rank_index ASC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_findings_topic_locale "
        "ON research_findings (topic, locale, created_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS research_topic_watchlists (
            watchlist_set TEXT NOT NULL,
            topic TEXT NOT NULL,
            locales_json TEXT DEFAULT '[\"dual\"]',
            enabled INTEGER DEFAULT 1,
            notes TEXT DEFAULT '',
            metadata_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (watchlist_set, topic)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_topic_watchlists_enabled "
        "ON research_topic_watchlists (watchlist_set, enabled, updated_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS research_kb_candidates (
            candidate_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            finding_id TEXT DEFAULT '',
            topic TEXT NOT NULL,
            locale TEXT NOT NULL,
            title TEXT DEFAULT '',
            summary TEXT DEFAULT '',
            url TEXT DEFAULT '',
            status TEXT DEFAULT 'candidate',
            staging_path TEXT DEFAULT '',
            payload_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_research_kb_candidates_run_status "
        "ON research_kb_candidates (run_id, status, created_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS control_plane_write_audit_events (
            event_id TEXT PRIMARY KEY,
            lane TEXT NOT NULL,
            parent_run_id TEXT DEFAULT '',
            request_id TEXT DEFAULT '',
            lease_id TEXT DEFAULT '',
            execution_id TEXT DEFAULT '',
            event_type TEXT NOT NULL,
            record_status TEXT DEFAULT '',
            payload_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_control_plane_write_audit_events_lane_created_at "
        "ON control_plane_write_audit_events (lane, created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_control_plane_write_audit_events_parent_run_id "
        "ON control_plane_write_audit_events (parent_run_id, created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_control_plane_write_audit_events_request_id "
        "ON control_plane_write_audit_events (request_id, created_at DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ingested_article_events (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            article_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, article_id, event_type)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS event_clusters (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            event_id TEXT NOT NULL,
            title TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            event_lifecycle TEXT DEFAULT '',
            reused_existing_event INTEGER DEFAULT 0,
            cluster_size INTEGER DEFAULT 0,
            duplicate_count INTEGER DEFAULT 0,
            incremental_count INTEGER DEFAULT 0,
            new_member_count INTEGER DEFAULT 0,
            new_duplicate_member_count INTEGER DEFAULT 0,
            new_incremental_member_count INTEGER DEFAULT 0,
            alerted_at TEXT DEFAULT '',
            settled_at TEXT DEFAULT '',
            pushed_at TEXT DEFAULT '',
            pushed_article_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, event_id)
        )
    """)
    ensure_table_column(conn, "event_clusters", "event_lifecycle", "TEXT DEFAULT ''")
    ensure_table_column(conn, "event_clusters", "reused_existing_event", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "event_clusters", "new_member_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "event_clusters", "new_duplicate_member_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "event_clusters", "new_incremental_member_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "event_clusters", "alerted_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "event_clusters", "settled_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "event_clusters", "pushed_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "event_clusters", "pushed_article_count", "INTEGER DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS event_cluster_members (
            run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            role TEXT NOT NULL,
            title TEXT DEFAULT '',
            published INTEGER DEFAULT 0,
            title_similarity REAL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, event_id, article_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS event_cluster_run_audits (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            audit_json TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, skill)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_event_settlement_plans (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_title TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            cluster_size INTEGER DEFAULT 0,
            settlement_decision TEXT NOT NULL,
            decision_reason TEXT DEFAULT '',
            readback_mode TEXT DEFAULT '',
            planned_readback_article_count INTEGER DEFAULT 0,
            held_incremental_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, event_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_event_settlement_members (
            run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            member_role TEXT NOT NULL,
            title TEXT DEFAULT '',
            published INTEGER DEFAULT 0,
            would_settle INTEGER DEFAULT 0,
            would_readback INTEGER DEFAULT 0,
            decision_reason TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, event_id, article_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_window_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            selected_batch_index INTEGER DEFAULT 1,
            window_article_count INTEGER DEFAULT 0,
            deduped_window_article_count INTEGER DEFAULT 0,
            candidate_article_count INTEGER DEFAULT 0,
            window_event_count INTEGER DEFAULT 0,
            candidate_event_count INTEGER DEFAULT 0,
            events_outside_candidate_count INTEGER DEFAULT 0,
            alerted_unsettled_article_count INTEGER DEFAULT 0,
            alerted_unsettled_event_count INTEGER DEFAULT 0,
            alerted_candidate_event_count INTEGER DEFAULT 0,
            alerted_outside_candidate_event_count INTEGER DEFAULT 0,
            max_article_budget INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ensure_table_column(conn, "daily_window_audits", "selected_batch_index", "INTEGER DEFAULT 1")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_window_events (
            run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_title TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            cluster_size INTEGER DEFAULT 0,
            has_alerted_member INTEGER DEFAULT 0,
            in_candidate_set INTEGER DEFAULT 0,
            excluded_reason TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, event_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_batch_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            selected_batch_index INTEGER DEFAULT 1,
            window_event_count INTEGER DEFAULT 0,
            batch_size INTEGER DEFAULT 0,
            planned_batch_count INTEGER DEFAULT 0,
            current_batch_event_count INTEGER DEFAULT 0,
            deferred_event_count INTEGER DEFAULT 0,
            alerted_event_count INTEGER DEFAULT 0,
            current_batch_alerted_event_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ensure_table_column(conn, "shadow_daily_batch_audits", "selected_batch_index", "INTEGER DEFAULT 1")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_batches (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            batch_index INTEGER NOT NULL,
            event_count INTEGER DEFAULT 0,
            alerted_event_count INTEGER DEFAULT 0,
            first_published INTEGER DEFAULT 0,
            last_published INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, batch_index)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_batch_events (
            run_id TEXT NOT NULL,
            batch_index INTEGER NOT NULL,
            batch_position INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            event_title TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            cluster_size INTEGER DEFAULT 0,
            has_alerted_member INTEGER DEFAULT 0,
            published INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, batch_index, event_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_serial_runs (
            parent_run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            requested_batch_count INTEGER DEFAULT 0,
            executed_batch_count INTEGER DEFAULT 0,
            completed_batch_count INTEGER DEFAULT 0,
            window_event_count INTEGER DEFAULT 0,
            planned_batch_count INTEGER DEFAULT 0,
            cumulative_token_input INTEGER DEFAULT 0,
            cumulative_token_output INTEGER DEFAULT 0,
            stopped_reason TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_serial_batches (
            parent_run_id TEXT NOT NULL,
            batch_index INTEGER NOT NULL,
            child_run_id TEXT NOT NULL,
            event_count INTEGER DEFAULT 0,
            preview_item_count INTEGER DEFAULT 0,
            handoff_item_count INTEGER DEFAULT 0,
            health_state TEXT DEFAULT '',
            token_input INTEGER DEFAULT 0,
            token_output INTEGER DEFAULT 0,
            handoff_summary_json TEXT DEFAULT '{}',
            result_summary TEXT DEFAULT '',
            error TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (parent_run_id, batch_index)
        )
    """)
    ensure_table_column(conn, "shadow_daily_serial_batches", "handoff_item_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_serial_batches", "handoff_summary_json", "TEXT DEFAULT '{}'")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_commit_runs (
            parent_run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            publish_preview_text TEXT DEFAULT '',
            publish_ready INTEGER DEFAULT 0,
            publish_health_state TEXT DEFAULT '',
            publish_blockers_json TEXT DEFAULT '[]',
            publish_warnings_json TEXT DEFAULT '[]',
            readback_ready INTEGER DEFAULT 0,
            readback_health_state TEXT DEFAULT '',
            readback_blockers_json TEXT DEFAULT '[]',
            readback_warnings_json TEXT DEFAULT '[]',
            settlement_ready INTEGER DEFAULT 0,
            settlement_health_state TEXT DEFAULT '',
            settlement_blockers_json TEXT DEFAULT '[]',
            settlement_warnings_json TEXT DEFAULT '[]',
            archive_ready INTEGER DEFAULT 0,
            archive_health_state TEXT DEFAULT '',
            archive_blockers_json TEXT DEFAULT '[]',
            archive_warnings_json TEXT DEFAULT '[]',
            publish_limit INTEGER DEFAULT 0,
            planned_batch_count INTEGER DEFAULT 0,
            selected_batch_count INTEGER DEFAULT 0,
            unprocessed_batch_count INTEGER DEFAULT 0,
            processed_event_count INTEGER DEFAULT 0,
            final_candidate_count INTEGER DEFAULT 0,
            final_event_count INTEGER DEFAULT 0,
            would_publish_count INTEGER DEFAULT 0,
            publish_deferred_count INTEGER DEFAULT 0,
            would_settle_event_count INTEGER DEFAULT 0,
            published_settle_event_count INTEGER DEFAULT 0,
            deferred_settle_event_count INTEGER DEFAULT 0,
            would_readback_article_count INTEGER DEFAULT 0,
            published_readback_article_count INTEGER DEFAULT 0,
            published_incremental_hold_count INTEGER DEFAULT 0,
            deferred_readback_article_count INTEGER DEFAULT 0,
            would_archive_count INTEGER DEFAULT 0,
            published_archive_count INTEGER DEFAULT 0,
            deferred_archive_count INTEGER DEFAULT 0,
            batch_watch_count INTEGER DEFAULT 0,
            batch_attention_count INTEGER DEFAULT 0,
            batch_error_count INTEGER DEFAULT 0,
            commit_ready INTEGER DEFAULT 0,
            health_state TEXT DEFAULT '',
            health_signals_json TEXT DEFAULT '[]',
            failure_stage TEXT DEFAULT '',
            publish_applied INTEGER DEFAULT 0,
            publish_delivery_mode TEXT DEFAULT '',
            publish_applied_at TEXT DEFAULT '',
            publish_error TEXT DEFAULT '',
            readback_applied INTEGER DEFAULT 0,
            readback_delivery_mode TEXT DEFAULT '',
            readback_applied_at TEXT DEFAULT '',
            readback_error TEXT DEFAULT '',
            settlement_applied INTEGER DEFAULT 0,
            settlement_delivery_mode TEXT DEFAULT '',
            settlement_applied_at TEXT DEFAULT '',
            settlement_error TEXT DEFAULT '',
            archive_applied INTEGER DEFAULT 0,
            archive_delivery_mode TEXT DEFAULT '',
            archive_applied_at TEXT DEFAULT '',
            archive_error TEXT DEFAULT '',
            kb_reconciled INTEGER DEFAULT 0,
            kb_delivery_mode TEXT DEFAULT '',
            kb_reconciled_at TEXT DEFAULT '',
            kb_error TEXT DEFAULT '',
            kb_receipt_path TEXT DEFAULT '',
            kb_imported_count INTEGER DEFAULT 0,
            kb_skipped_count INTEGER DEFAULT 0,
            kb_failed_count INTEGER DEFAULT 0,
            commit_status TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_preview_text", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_ready", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_health_state", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_blockers_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_warnings_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_ready", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_health_state", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_blockers_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_warnings_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_ready", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_health_state", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_blockers_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_warnings_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_ready", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_health_state", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_blockers_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_warnings_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_limit", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "planned_batch_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "unprocessed_batch_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_deferred_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "published_settle_event_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "deferred_settle_event_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "published_readback_article_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "published_incremental_hold_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "deferred_readback_article_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "published_archive_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "deferred_archive_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "batch_watch_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "batch_attention_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "batch_error_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "commit_ready", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "health_state", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "health_signals_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_daily_commit_runs", "failure_stage", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_applied", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_delivery_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_applied_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "publish_error", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_applied", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_delivery_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_applied_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "readback_error", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_applied", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_delivery_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_applied_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "settlement_error", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_applied", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_delivery_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_applied_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "archive_error", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_reconciled", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_delivery_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_reconciled_at", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_error", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_receipt_path", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_imported_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_skipped_count", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_runs", "kb_failed_count", "INTEGER DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_daily_commit_items (
            parent_run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            selected_rank INTEGER DEFAULT 0,
            publish_rank INTEGER DEFAULT 0,
            source_batch_index INTEGER DEFAULT 0,
            representative_article_id TEXT DEFAULT '',
            event_title TEXT DEFAULT '',
            score INTEGER DEFAULT 0,
            ai_category TEXT DEFAULT '',
            folded_count INTEGER DEFAULT 0,
            selection_reason TEXT DEFAULT '',
            publish_selected INTEGER DEFAULT 0,
            publish_excluded_reason TEXT DEFAULT '',
            settlement_decision TEXT DEFAULT '',
            readback_mode TEXT DEFAULT '',
            planned_readback_article_count INTEGER DEFAULT 0,
            held_incremental_count INTEGER DEFAULT 0,
            archive_decision TEXT DEFAULT '',
            archive_reason TEXT DEFAULT '',
            summary_text TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (parent_run_id, event_id)
        )
    """)
    ensure_table_column(conn, "shadow_daily_commit_items", "publish_rank", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_items", "publish_selected", "INTEGER DEFAULT 0")
    ensure_table_column(conn, "shadow_daily_commit_items", "publish_excluded_reason", "TEXT DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            candidate_group_count INTEGER DEFAULT 0,
            candidate_event_count INTEGER DEFAULT 0,
            candidate_pair_count INTEGER DEFAULT 0,
            largest_group_size INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_groups (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            group_id TEXT NOT NULL,
            candidate_reason TEXT DEFAULT '',
            event_count INTEGER DEFAULT 0,
            candidate_pair_count INTEGER DEFAULT 0,
            max_title_similarity REAL DEFAULT 0,
            shared_anchor_hints_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, group_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_group_members (
            run_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_title TEXT DEFAULT '',
            representative_article_id TEXT DEFAULT '',
            cluster_size INTEGER DEFAULT 0,
            source_count INTEGER DEFAULT 0,
            published INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, group_id, event_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_judgement_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            judged_group_count INTEGER DEFAULT 0,
            judged_event_count INTEGER DEFAULT 0,
            judged_pair_count INTEGER DEFAULT 0,
            would_merge_pair_count INTEGER DEFAULT 0,
            keep_separate_pair_count INTEGER DEFAULT 0,
            needs_review_pair_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_judgement_groups (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            group_id TEXT NOT NULL,
            group_decision TEXT DEFAULT '',
            event_count INTEGER DEFAULT 0,
            pair_count INTEGER DEFAULT 0,
            would_merge_pair_count INTEGER DEFAULT 0,
            keep_separate_pair_count INTEGER DEFAULT 0,
            needs_review_pair_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, group_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_judgement_pairs (
            run_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            pair_id TEXT NOT NULL,
            left_event_id TEXT NOT NULL,
            right_event_id TEXT NOT NULL,
            merge_decision TEXT DEFAULT '',
            decision_reason TEXT DEFAULT '',
            title_similarity REAL DEFAULT 0,
            shared_anchor_hints_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, group_id, pair_id)
        )
    """)
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "shared_shadow_lexical_tokens_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "shadow_lexical_overlap", "REAL DEFAULT 0")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "shadow_lexical_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "shared_entity_hints_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "left_primary_entity", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "right_primary_entity", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "embedding_status", "TEXT DEFAULT 'not_run'")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "embedding_model", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "embedding_score", "REAL")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "embedding_recommendation", "TEXT DEFAULT 'not_run'")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "embedding_reason", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "same_event_recommendation", "TEXT DEFAULT 'not_run'")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "same_event_reason", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "left_event_title", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_judgement_pairs", "right_event_title", "TEXT DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_near_miss_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            blocked_pair_count INTEGER DEFAULT 0,
            topic_conflict_count INTEGER DEFAULT 0,
            action_conflict_count INTEGER DEFAULT 0,
            weak_signal_count INTEGER DEFAULT 0,
            largest_title_similarity REAL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_soft_merge_near_miss_pairs (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            pair_id TEXT NOT NULL,
            left_event_id TEXT NOT NULL,
            right_event_id TEXT NOT NULL,
            block_reason TEXT DEFAULT '',
            title_similarity REAL DEFAULT 0,
            distinct_shared_anchor_count INTEGER DEFAULT 0,
            substantive_shared_anchor_count INTEGER DEFAULT 0,
            shared_anchor_hints_json TEXT DEFAULT '[]',
            shared_focus_hints_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, pair_id)
        )
    """)
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "shared_shadow_lexical_tokens_json", "TEXT DEFAULT '[]'")
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "shadow_lexical_overlap", "REAL DEFAULT 0")
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "shadow_lexical_mode", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "shared_entity_hints_json", "TEXT DEFAULT '{}'")
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "left_primary_entity", "TEXT DEFAULT ''")
    ensure_table_column(conn, "shadow_soft_merge_near_miss_pairs", "right_primary_entity", "TEXT DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_relation_judgement_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            judged_event_count INTEGER DEFAULT 0,
            judged_pair_count INTEGER DEFAULT 0,
            duplicate_pair_count INTEGER DEFAULT 0,
            incremental_pair_count INTEGER DEFAULT 0,
            distinct_pair_count INTEGER DEFAULT 0,
            needs_review_pair_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_relation_judgement_pairs (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            event_id TEXT NOT NULL,
            pair_id TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            member_article_id TEXT NOT NULL,
            representative_title TEXT DEFAULT '',
            member_title TEXT DEFAULT '',
            current_member_role TEXT DEFAULT '',
            same_event_basis TEXT DEFAULT '',
            relation_recommendation TEXT DEFAULT '',
            relation_reason TEXT DEFAULT '',
            title_similarity REAL DEFAULT 0,
            left_action_hint TEXT DEFAULT '',
            right_action_hint TEXT DEFAULT '',
            left_topic_hint TEXT DEFAULT '',
            right_topic_hint TEXT DEFAULT '',
            left_primary_entity TEXT DEFAULT '',
            right_primary_entity TEXT DEFAULT '',
            shared_entity_hints_json TEXT DEFAULT '{}',
            new_numeric_hints_json TEXT DEFAULT '[]',
            new_detail_hints_json TEXT DEFAULT '[]',
            new_focus_hints_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, pair_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_relation_llm_judgement_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            eligible_pair_count INTEGER DEFAULT 0,
            attempted_pair_count INTEGER DEFAULT 0,
            scored_pair_count INTEGER DEFAULT 0,
            duplicate_pair_count INTEGER DEFAULT 0,
            incremental_pair_count INTEGER DEFAULT 0,
            distinct_pair_count INTEGER DEFAULT 0,
            needs_review_pair_count INTEGER DEFAULT 0,
            timeout_pair_count INTEGER DEFAULT 0,
            unavailable_pair_count INTEGER DEFAULT 0,
            invalid_output_pair_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ensure_table_column(conn, "shadow_relation_llm_judgement_audits", "skipped_pair_count", "INTEGER DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_relation_llm_judgement_pairs (
            run_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            event_id TEXT NOT NULL,
            pair_id TEXT NOT NULL,
            representative_article_id TEXT NOT NULL,
            member_article_id TEXT NOT NULL,
            representative_title TEXT DEFAULT '',
            member_title TEXT DEFAULT '',
            current_member_role TEXT DEFAULT '',
            same_event_basis TEXT DEFAULT '',
            rule_relation_recommendation TEXT DEFAULT '',
            rule_relation_reason TEXT DEFAULT '',
            title_similarity REAL DEFAULT 0,
            left_action_hint TEXT DEFAULT '',
            right_action_hint TEXT DEFAULT '',
            left_topic_hint TEXT DEFAULT '',
            right_topic_hint TEXT DEFAULT '',
            left_primary_entity TEXT DEFAULT '',
            right_primary_entity TEXT DEFAULT '',
            shared_entity_hints_json TEXT DEFAULT '{}',
            new_numeric_hints_json TEXT DEFAULT '[]',
            new_detail_hints_json TEXT DEFAULT '[]',
            new_focus_hints_json TEXT DEFAULT '[]',
            llm_status TEXT DEFAULT 'not_run',
            llm_model TEXT DEFAULT '',
            llm_prompt_version TEXT DEFAULT '',
            llm_relation_recommendation TEXT DEFAULT 'needs_review',
            llm_confidence TEXT DEFAULT 'low',
            llm_reason TEXT DEFAULT '',
            llm_evidence_summary_json TEXT DEFAULT '[]',
            trace_run_id TEXT DEFAULT '',
            input_payload_json TEXT DEFAULT '{}',
            response_json TEXT DEFAULT '{}',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (run_id, pair_id)
        )
    """)
    ensure_table_column(conn, "shadow_relation_llm_judgement_pairs", "judge_mode", "TEXT DEFAULT 'shadow'")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS relation_llm_full_judgement_audits (
            run_id TEXT PRIMARY KEY,
            skill TEXT NOT NULL,
            eligible_pair_count INTEGER DEFAULT 0,
            attempted_pair_count INTEGER DEFAULT 0,
            scored_pair_count INTEGER DEFAULT 0,
            duplicate_pair_count INTEGER DEFAULT 0,
            incremental_pair_count INTEGER DEFAULT 0,
            distinct_pair_count INTEGER DEFAULT 0,
            needs_review_pair_count INTEGER DEFAULT 0,
            timeout_pair_count INTEGER DEFAULT 0,
            unavailable_pair_count INTEGER DEFAULT 0,
            invalid_output_pair_count INTEGER DEFAULT 0,
            skipped_pair_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    ### §5.6 判断回溯（§5.7 judgment_log）

    conn.execute("""
        CREATE TABLE IF NOT EXISTS judgment_log (
            id            INTEGER PRIMARY KEY,
            entity_type   TEXT NOT NULL,
            entity_id     TEXT NOT NULL,
            judgment      TEXT NOT NULL,
            score         REAL,
            review_after  TEXT NOT NULL,
            review_result TEXT,
            review_note   TEXT,
            status        TEXT DEFAULT 'pending',
            created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
            reviewed_at   TEXT,
            UNIQUE(entity_type, entity_id)
        )
    """)
    ensure_table_column(conn, "judgment_log", "review_after", "TEXT NOT NULL")
    ensure_table_column(conn, "judgment_log", "review_result", "TEXT")
    ensure_table_column(conn, "judgment_log", "review_note", "TEXT")
    ensure_table_column(conn, "judgment_log", "status", "TEXT DEFAULT 'pending'")
    ensure_table_column(conn, "judgment_log", "reviewed_at", "TEXT")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS v3_events (
            event_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            first_seen_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'active',
            representative_id TEXT DEFAULT '',
            member_count INTEGER DEFAULT 0,
            topic TEXT DEFAULT '',
            key_entities_json TEXT DEFAULT '[]',
            metadata_json TEXT DEFAULT '{}'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS v3_event_members (
            event_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            role TEXT NOT NULL,
            similarity REAL DEFAULT 0,
            judgment TEXT DEFAULT '',
            judgment_reason TEXT DEFAULT '',
            confidence REAL DEFAULT 0,
            added_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (event_id, article_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS v3_article_embeddings (
            article_id TEXT PRIMARY KEY,
            embedding_json TEXT NOT NULL,
            model TEXT DEFAULT 'bge-m3',
            computed_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_v3_events_status "
        "ON v3_events (status, last_updated_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_v3_event_members_article "
        "ON v3_event_members (article_id)"
    )

    record_schema_version(conn, FACT_STORE_SCHEMA_NAME, FACT_STORE_SCHEMA_VERSION)
    conn.commit()
    conn.close()
