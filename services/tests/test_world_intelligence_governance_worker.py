from __future__ import annotations

import sqlite3

import pytest

import services.app.world_intelligence_governance_worker as governance_worker_module
from services.app.world_intelligence_duplicate_candidates import (
    list_world_intel_duplicate_candidates,
    refresh_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_governance_suggestions import (
    LLM_GENERATOR_DEFAULT,
    list_governance_suggestions,
    mark_suggestion_accepted,
)
from services.app.world_intelligence_governance_queue import (
    claim_world_intel_governance_jobs,
    complete_world_intel_governance_job,
    enqueue_world_intel_governance_job,
    fail_world_intel_governance_job,
)
from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_governance_worker import (
    build_world_intel_governance_payload,
    _load_world_intel_governance_llm_config,
    default_world_intel_governance_action_applier,
    run_world_intel_governance_worker,
    run_world_intel_duplicate_advisor_stage,
)
from services.app.world_intelligence_governance_repairs import (
    list_world_intel_dead_letter_candidates,
    repair_world_intel_dead_letter_event,
)
from services.app.world_intelligence_ingest import connect_world_intelligence_db
from services.app.world_intelligence_ingest import init_world_intelligence_tables
from services.app.world_intelligence_build import _enqueue_governance_job_best_effort
from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def test_governance_worker_skips_repeated_schema_init_when_schema_ready(tmp_path, monkeypatch):
    db_path = str(tmp_path / "world-intelligence.fact.db")
    init_calls: list[str] = []
    original_init = governance_worker_module.init_world_intelligence_tables

    def _tracking_init(path: str) -> None:
        init_calls.append(str(path))
        original_init(path)

    monkeypatch.setattr(governance_worker_module, "init_world_intelligence_tables", _tracking_init)

    first_report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {"action_type": "noop"},
        duplicate_advisor_baseline_enabled=False,
        now="2026-04-29T12:00:00Z",
    )
    second_report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {"action_type": "noop"},
        duplicate_advisor_baseline_enabled=False,
        now="2026-04-29T12:01:00Z",
    )

    assert first_report["claimed_count"] == 0
    assert second_report["claimed_count"] == 0
    assert init_calls == [db_path]


def test_governance_worker_main_logs_sqlite_lock_observation(tmp_path, monkeypatch, caplog):
    db_path = str(tmp_path / "world-intelligence.fact.db")

    def _locked_worker(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(governance_worker_module, "run_world_intel_governance_worker", _locked_worker)

    with caplog.at_level("WARNING", logger=governance_worker_module.__name__):
        with pytest.raises(sqlite3.OperationalError):
            governance_worker_module.main(["--fact-db", db_path])

    assert "sqlite_lock_observation" in caplog.text
    assert '"worker": "world-intel-governance-worker"' in caplog.text
    assert '"stage": "governance_tick"' in caplog.text
    assert '"db_path_type": "world"' in caplog.text
    assert '"error_kind": "database_locked"' in caplog.text


def _load_job_row(db_path: str, job_id: str) -> dict[str, object] | None:
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        row = conn.execute(
            """
            SELECT job_id, job_status, attempt_count, next_retry_at, last_error
            FROM world_intel_governance_jobs
            WHERE job_id = ?
            """,
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "job_id": str(row[0] or ""),
        "job_status": str(row[1] or ""),
        "attempt_count": int(row[2] or 0),
        "next_retry_at": str(row[3] or ""),
        "last_error": str(row[4] or ""),
    }


def _seed_event(
    db_path: str,
    *,
    event_id: str,
    title_cn: str,
    event_version: int = 1,
) -> None:
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end,
                title_cn, title_original, summary_cn, main_category, topic_tags_json,
                source_count, rough_authority_count, importance_judgement, continuity_state,
                why_included, classification_confidence, merge_confidence,
                source_mix_json, rank_bucket, rank_tuple_json, read_state, attention_state,
                first_seen_at, last_seen_at, last_material_update_at, material_update_reason,
                last_read_at, read_version, active_in_window, window_bucket_day,
                window_bucket_week, window_bucket_month, created_at, primary_geo,
                event_version, merged_into_event_id, governance_state
            ) VALUES (
                ?, 'test-run', ?, '2026-04-24T10:00:00Z', '2026-04-24T11:00:00Z',
                ?, ?, '', '科技', '["AI"]',
                1, 1, 'medium', 'new',
                '', 0.9, 0.9,
                '[]', 'mid', '[]', 'unread', 'fresh',
                '2026-04-24T10:00:00Z', '2026-04-24T10:30:00Z', '2026-04-24T10:30:00Z', 'new_event',
                '', 0, 1, '2026-04-24',
                '2026-W17', '2026-04', '2026-04-24T10:00:00Z', '',
                ?, '', 'stable'
            )
            """,
            (
                event_id,
                f"story-{event_id}",
                title_cn,
                title_cn,
                event_version,
            ),
        )
        conn.commit()


def test_governance_worker_consumes_job_and_applies_phase1_action_types(tmp_path):
    db_path = str(tmp_path / "fact.db")
    action_calls: list[dict[str, object]] = []
    action_inputs = [
        (
            "merge",
            {
                "source_event_id": "wi_new",
                "target_event_id": "wi_old",
            },
        ),
        (
            "relink_as_increment",
            {
                "source_event_id": "wi_new",
                "target_event_id": "wi_old",
            },
        ),
        (
            "reclassify",
            {
                "event_id": "wi_new",
                "new_category": "科技",
            },
        ),
        (
            "canonical_title_fix",
            {
                "event_id": "wi_new",
                "canonical_title_cn": "规范标题",
            },
        ),
        (
            "noop",
            {},
        ),
    ]
    llm_outputs: list[dict[str, object]] = []

    for action_type, payload in action_inputs:
        queued = enqueue_world_intel_governance_job(
            db_path,
            job_type="event_governance",
            event_id="wi_new",
            payload={
                "reason": "ambiguous_merge",
                "candidate_event_ids": ["wi_old"],
            },
            idempotency_key=f"idem:{action_type}",
        )
        assert queued["status"] == "queued"
        llm_outputs.append({"action_type": action_type, **payload})

    def _llm_runner(_payload: dict[str, object]) -> dict[str, object]:
        return llm_outputs.pop(0)

    def _action_applier(
        _db_path: str,
        *,
        suggestion: dict[str, object],
        job: dict[str, object],
        now: str | None = None,
    ) -> dict[str, object]:
        action_calls.append(
            {
                "action_type": str(suggestion.get("action_type") or ""),
                "job_id": str(job.get("job_id") or ""),
                "now": str(now or ""),
            }
        )
        return {"ok": True}

    report = run_world_intel_governance_worker(
        db_path,
        limit=10,
        llm_runner=_llm_runner,
        action_applier=_action_applier,
        now="2026-04-24T12:00:00Z",
    )
    assert report["claimed_count"] == 5
    assert report["applied_count"] == 4
    assert report["noop_count"] == 1
    assert report["failed_count"] == 0
    assert report["unsupported_count"] == 0
    assert [item["action_type"] for item in action_calls] == [
        "merge",
        "relink_as_increment",
        "reclassify",
        "canonical_title_fix",
        "noop",
    ]


def test_governance_worker_noop_settles_provisional_event_to_stable(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_new", title_cn="待治理事件", event_version=1)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET governance_state = 'provisional'
            WHERE event_id = 'wi_new'
            """
        )
        conn.commit()

    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "post_merge_governance"},
        idempotency_key="idem:noop-settle",
    )
    assert queued["status"] == "queued"

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "noop",
            "source_event_id": "wi_new",
            "expected_source_version": 1,
            "reason": "no_change_needed",
        },
        now="2026-04-24T12:00:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        event_row = conn.execute(
            """
            SELECT governance_state, event_version
            FROM world_intel_events
            WHERE event_id = 'wi_new'
            """
        ).fetchone()
        correction_row = conn.execute(
            """
            SELECT operation_type, reason
            FROM world_intel_manual_corrections
            WHERE source_event_id = 'wi_new'
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert report["claimed_count"] == 1
    assert report["noop_count"] == 1
    assert report["failed_count"] == 0
    assert event_row == ("stable", 2)
    assert correction_row == ("noop", "no_change_needed")


def test_governance_worker_rejects_non_phase1_action_types(tmp_path):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "ambiguous_merge"},
    )
    assert queued["status"] == "queued"
    job_id = str(queued["job_id"] or "")

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {"action_type": "auto_split"},
        action_applier=lambda *_args, **_kwargs: {"ok": True},
        now="2026-04-24T12:00:00Z",
    )

    assert report["claimed_count"] == 1
    assert report["applied_count"] == 0
    assert report["failed_count"] == 1
    assert report["unsupported_count"] == 1

    job = _load_job_row(db_path, job_id)
    assert job is not None
    assert job["job_status"] == "failed"
    assert "unsupported_action_type:auto_split" in str(job["last_error"] or "")


def test_governance_worker_requeues_failed_action_with_backoff(tmp_path):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "ambiguous_merge"},
    )
    assert queued["status"] == "queued"
    job_id = str(queued["job_id"] or "")

    first_report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "merge",
            "source_event_id": "wi_new",
            "target_event_id": "wi_old",
        },
        action_applier=lambda *_args, **_kwargs: {"ok": False, "error": "precondition_failed"},
        retry_after_seconds=120,
        max_attempts=3,
        now="2026-04-24T12:00:00Z",
    )
    assert first_report["claimed_count"] == 1
    assert first_report["failed_count"] == 1
    assert first_report["retry_scheduled_count"] == 1
    assert first_report["dead_letter_count"] == 0

    first_job = _load_job_row(db_path, job_id)
    assert first_job is not None
    assert first_job["job_status"] == "pending"
    assert first_job["attempt_count"] == 1
    assert first_job["next_retry_at"] == "2026-04-24T12:02:00Z"

    second_report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {"action_type": "noop"},
        now="2026-04-24T12:01:30Z",
    )
    assert second_report["claimed_count"] == 0

    third_report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "merge",
            "source_event_id": "wi_new",
            "target_event_id": "wi_old",
        },
        action_applier=lambda *_args, **_kwargs: {"ok": False, "error": "precondition_failed"},
        retry_after_seconds=120,
        max_attempts=2,
        now="2026-04-24T12:02:00Z",
    )
    assert third_report["claimed_count"] == 1
    assert third_report["dead_letter_count"] == 1

    third_job = _load_job_row(db_path, job_id)
    assert third_job is not None
    assert third_job["job_status"] == "dead_letter"
    assert third_job["attempt_count"] == 2
    assert third_job["next_retry_at"] == ""


def test_governance_worker_relinks_to_inactive_terminal_without_dead_letter(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_increment", title_cn="战争新进展")
    _seed_event(db_path, event_id="wi_main", title_cn="战争长期主线")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET active_in_window = 0, merged_into_event_id = '' WHERE event_id = 'wi_main'"
        )
        conn.commit()
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_increment",
        payload={"reason": "ongoing_story_increment", "candidate_event_ids": ["wi_main"]},
    )
    job_id = str(queued["job_id"] or "")

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "relink_as_increment",
            "source_event_id": "wi_increment",
            "target_event_id": "wi_main",
            "reason": "持续事件新进展",
            "operator_note": "挂到长期主线",
        },
        duplicate_advisor_baseline_enabled=False,
        now="2026-04-24T12:00:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        source_row = conn.execute(
            "SELECT active_in_window, merged_into_event_id FROM world_intel_events WHERE event_id = 'wi_increment'"
        ).fetchone()
        target_row = conn.execute(
            "SELECT active_in_window FROM world_intel_events WHERE event_id = 'wi_main'"
        ).fetchone()

    assert report["applied_count"] == 1
    assert report["relink_as_increment_count"] == 1
    assert report["dead_letter_count"] == 0
    assert _load_job_row(db_path, job_id)["job_status"] == "done"
    assert source_row == (0, "wi_main")
    assert target_row == (0,)


def test_governance_worker_does_not_count_unapplied_contract_outcome_as_applied(tmp_path):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "ambiguous_merge"},
    )
    assert queued["status"] == "queued"
    job_id = str(queued["job_id"] or "")

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "merge",
            "source_event_id": "wi_new",
            "target_event_id": "wi_old",
        },
        action_applier=lambda *_args, **_kwargs: {
            "ok": True,
            "applied": False,
            "status": "conflict",
            "reason": "event_version_mismatch",
        },
        now="2026-04-24T12:00:00Z",
    )

    job = _load_job_row(db_path, job_id)
    assert report["claimed_count"] == 1
    assert report["applied_count"] == 0
    assert report["settled_not_applied_count"] == 1
    assert report["failed_count"] == 0
    assert job is not None
    assert job["job_status"] == "done"
    assert job["last_error"] == "merge_conflict"


def test_governance_queue_syncs_event_state_with_job_lifecycle(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi-sync", title_cn="治理状态同步")

    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-sync",
        payload={"reason": "post_merge_governance"},
        now="2026-04-24T12:00:00Z",
    )
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        assert conn.execute(
            "SELECT governance_state FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone() == ("provisional",)

    claimed = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name="worker-1",
        limit=1,
        now="2026-04-24T12:01:00Z",
    )
    assert [job["job_id"] for job in claimed] == [queued["job_id"]]
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        assert conn.execute(
            "SELECT governance_state FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone() == ("provisional",)

    fail_world_intel_governance_job(
        db_path,
        job_id=str(queued["job_id"] or ""),
        last_error="llm_runner_error",
        max_attempts=1,
        now="2026-04-24T12:02:00Z",
    )
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        assert conn.execute(
            "SELECT governance_state FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone() == ("dead_letter",)

    complete_world_intel_governance_job(
        db_path,
        job_id=str(queued["job_id"] or ""),
        status="done",
        now="2026-04-24T12:03:00Z",
    )
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        assert conn.execute(
            "SELECT governance_state FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone() == ("stable",)


def test_governance_queue_does_not_let_old_jobs_override_newer_manual_settlement(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi-sync", title_cn="治理状态同步")

    first = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-sync",
        payload={"reason": "post_merge_governance"},
        now="2026-04-24T12:00:00Z",
    )
    second = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-sync",
        payload={"reason": "post_merge_governance"},
        now="2026-04-24T12:01:00Z",
    )
    claimed = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name="worker-1",
        limit=2,
        now="2026-04-24T12:02:00Z",
    )
    assert {job["job_id"] for job in claimed} == {str(first["job_id"]), str(second["job_id"])}

    manual = apply_world_intel_governance_action(
        db_path,
        action_type="noop",
        source_event_id="wi-sync",
        actor="reviewer",
        idempotency_key="manual-noop",
        reason="manual_review",
        now="2026-04-24T12:05:00Z",
    )
    assert manual["status"] == "ok"

    fail_world_intel_governance_job(
        db_path,
        job_id=str(first["job_id"] or ""),
        last_error="late_failure",
        max_attempts=1,
        now="2026-04-24T12:06:00Z",
    )
    complete_world_intel_governance_job(
        db_path,
        job_id=str(second["job_id"] or ""),
        status="done",
        now="2026-04-24T12:07:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        stable_row = conn.execute(
            "SELECT governance_state, event_version FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone()
    assert stable_row == ("stable", 3)

    enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-sync",
        payload={"reason": "fresh_followup"},
        now="2026-04-24T12:08:00Z",
    )
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        reopened_row = conn.execute(
            "SELECT governance_state, event_version FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone()
    assert reopened_row == ("provisional", 4)


def test_governance_queue_reopens_event_when_manual_settlement_and_new_job_share_same_second(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi-sync", title_cn="治理状态同步")

    manual = apply_world_intel_governance_action(
        db_path,
        action_type="noop",
        source_event_id="wi-sync",
        actor="reviewer",
        idempotency_key="manual-noop-same-second",
        reason="manual_review",
        now="2026-04-24T12:05:00Z",
    )
    assert manual["status"] == "ok"

    enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi-sync",
        payload={"reason": "fresh_followup"},
        now="2026-04-24T12:05:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        reopened_row = conn.execute(
            "SELECT governance_state, event_version FROM world_intel_events WHERE event_id = 'wi-sync'"
        ).fetchone()
    assert reopened_row == ("provisional", 2)


def test_governance_claim_reclaims_stale_claimed_jobs(tmp_path):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_stale",
        payload={"reason": "ambiguous_merge"},
        now="2026-04-24T10:00:00Z",
    )
    job_id = str(queued["job_id"] or "")
    first_claim = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name="old-worker",
        limit=1,
        now="2026-04-24T10:01:00Z",
    )
    assert [job["job_id"] for job in first_claim] == [job_id]

    second_claim = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name="new-worker",
        limit=1,
        now="2026-04-24T11:02:00Z",
    )

    assert [job["job_id"] for job in second_claim] == [job_id]
    job = _load_job_row(db_path, job_id)
    assert job is not None
    assert job["job_status"] == "claimed"
    assert job["attempt_count"] == 2


def test_governance_worker_default_runner_fails_closed_when_llm_is_unconfigured(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "ambiguous_merge"},
    )
    assert queued["status"] == "queued"
    job_id = str(queued["job_id"] or "")

    for key in (
        "WORLD_INTEL_GOVERNANCE_CLOUD_BASE_URL",
        "WORLD_INTEL_GOVERNANCE_CLOUD_API_KEY",
        "WORLD_INTEL_GOVERNANCE_CLOUD_MODEL",
        "WORLD_INTEL_CLOUD_BASE_URL",
        "WORLD_INTEL_CLOUD_API_KEY",
        "WORLD_INTEL_CLOUD_MODEL",
        "QWEN_BASE_URL",
        "QWEN_API_KEY",
        "QWEN_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        retry_after_seconds=120,
        max_attempts=3,
        now="2026-04-24T12:00:00Z",
    )

    assert report["claimed_count"] == 1
    assert report["failed_count"] == 1
    assert report["retry_scheduled_count"] == 1
    assert report["noop_count"] == 0

    job = _load_job_row(db_path, job_id)
    assert job is not None
    assert job["job_status"] == "pending"
    assert job["attempt_count"] == 1
    assert "governance_llm_unconfigured" in str(job["last_error"] or "")


def test_governance_worker_triggers_memory_distillation_after_successful_action(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    queued = enqueue_world_intel_governance_job(
        db_path,
        job_type="event_governance",
        event_id="wi_new",
        payload={"reason": "ambiguous_merge", "candidate_event_ids": ["wi_old"]},
        idempotency_key="idem:memory",
    )
    assert queued["status"] == "queued"
    captured: list[dict[str, object]] = []

    def _fake_distill(_db_path: str, *, now: str | None = None) -> dict[str, object]:
        captured.append({"db_path": _db_path, "now": now or ""})
        return {"memory_written": 2}

    monkeypatch.setattr(
        "services.app.world_intelligence_governance_worker.distill_world_intel_governance_memory",
        _fake_distill,
    )

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        llm_runner=lambda _payload: {
            "action_type": "merge",
            "source_event_id": "wi_new",
            "target_event_id": "wi_old",
        },
        action_applier=lambda *_args, **_kwargs: {"ok": True},
        now="2026-04-24T12:00:00Z",
    )

    assert report["claimed_count"] == 1
    assert report["applied_count"] == 1
    assert report["memory_written"] == 2
    assert captured == [{"db_path": db_path, "now": "2026-04-24T12:00:00Z"}]


def test_list_world_intel_dead_letter_candidates_surfaces_repair_metadata(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_dead", title_cn="旧叙事")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET summary_cn = '旧摘要'
            WHERE event_id = 'wi_dead'
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (
                'upd-dead', 'wi_dead', 'story-wi_dead', 'turning_update',
                '新叙事', 'New Narrative', '新摘要已经反映最新主叙事。',
                2, '[]', '2026-04-24T12:30:00Z', 'continuing', 'conflict_drift',
                'high', '2026-04-24T12:30:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-dead', 'event_governance', 'story-wi_dead', 'wi_dead',
                '{"candidate_event_ids":["wi_main"]}', 'dead_letter',
                2, '', '', '', '', 'summary_conflict_drift', '', '2026-04-24T12:00:00Z', '2026-04-24T12:31:00Z'
            )
            """
        )
        conn.commit()

    candidates = list_world_intel_dead_letter_candidates(db_path, limit=10)

    assert len(candidates) == 1
    assert candidates[0]["event_id"] == "wi_dead"
    assert candidates[0]["recommended_repair_type"] == "refresh_summary_after_conflict_drift"
    assert "repair_world_intel_dead_letter_event" in candidates[0]["helper_call"]


def test_repair_world_intel_dead_letter_event_refreshes_summary_and_settles_jobs(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_dead", title_cn="旧叙事")
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET summary_cn = '旧摘要'
            WHERE event_id = 'wi_dead'
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_event_updates (
                update_id, event_id, story_key, update_kind, title_cn, title_original, summary_cn,
                source_count, sources_json, published_at, continuity_state, material_update_reason,
                importance_judgement, created_at
            ) VALUES (
                'upd-dead', 'wi_dead', 'story-wi_dead', 'turning_update',
                '新叙事', 'New Narrative', '新摘要已经反映最新主叙事。',
                2, '[]', '2026-04-24T12:30:00Z', 'continuing', 'conflict_drift',
                'high', '2026-04-24T12:30:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-dead', 'event_governance', 'story-wi_dead', 'wi_dead',
                '{"candidate_event_ids":["wi_main"]}', 'dead_letter',
                2, '', '', '', '', 'summary_conflict_drift', '', '2026-04-24T12:00:00Z', '2026-04-24T12:31:00Z'
            )
            """
        )
        conn.commit()

    result = repair_world_intel_dead_letter_event(
        db_path,
        event_id="wi_dead",
        repair_type="refresh_summary_after_conflict_drift",
        now="2026-04-24T13:00:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        event_row = conn.execute(
            "SELECT title_cn, summary_cn FROM world_intel_events WHERE event_id = 'wi_dead'"
        ).fetchone()
        job_row = conn.execute(
            "SELECT job_status, last_error FROM world_intel_governance_jobs WHERE job_id = 'wig-dead'"
        ).fetchone()

    assert result["status"] == "ok"
    assert result["settled_job_count"] == 1
    assert event_row == ("新叙事", "新摘要已经反映最新主叙事。")
    assert job_row[0] == "done"
    assert "manually_repaired:refresh_summary_after_conflict_drift" in str(job_row[1] or "")


def test_repair_world_intel_dead_letter_event_relinks_through_redirected_target(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_dead", title_cn="待修复增量", event_version=2)
    _seed_event(db_path, event_id="wi_old", title_cn="旧主事件", event_version=3)
    _seed_event(db_path, event_id="wi_active", title_cn="活跃主事件", event_version=5)
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_events
            SET active_in_window = 0,
                governance_state = 'merged',
                merged_into_event_id = 'wi_active'
            WHERE event_id = 'wi_old'
            """
        )
        conn.execute(
            """
            INSERT INTO world_intel_governance_jobs (
                job_id, job_type, story_key, event_id, payload_json, job_status,
                attempt_count, next_retry_at, cooldown_until, claimed_by, claimed_at,
                last_error, idempotency_key, created_at, updated_at
            ) VALUES (
                'wig-relink-dead', 'event_governance', 'story-wi_dead', 'wi_dead',
                '{"candidate_event_ids":["wi_old"]}', 'dead_letter',
                2, '', '', '', '', 'canonical_target_inactive_terminal', '',
                '2026-04-24T12:00:00Z', '2026-04-24T12:31:00Z'
            )
            """
        )
        conn.commit()

    result = repair_world_intel_dead_letter_event(
        db_path,
        event_id="wi_dead",
        repair_type="relink_inactive_target",
        now="2026-04-24T13:00:00Z",
    )

    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        event_row = conn.execute(
            "SELECT active_in_window, merged_into_event_id FROM world_intel_events WHERE event_id = 'wi_dead'"
        ).fetchone()
        job_row = conn.execute(
            "SELECT job_status, last_error FROM world_intel_governance_jobs WHERE job_id = 'wig-relink-dead'"
        ).fetchone()

    assert result["status"] == "ok"
    assert event_row == (0, "wi_active")
    assert job_row[0] == "done"
    assert "manually_repaired:relink_inactive_target" in str(job_row[1] or "")


def test_governance_payload_extracts_candidate_event_ids_from_online_enqueue_snapshot(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_event(db_path, event_id="wi_new", title_cn="新事件")
    _seed_event(db_path, event_id="wi_old", title_cn="旧事件", event_version=3)

    _enqueue_governance_job_best_effort(
        db_path,
        story_key="story-wi-new",
        event_id="wi_new",
        event={"event_id": "wi_new", "story_key": "story-wi-new", "title_cn": "新事件"},
        candidates=[
            {
                "event_id": "wi_old",
                "title_cn": "旧事件",
            }
        ],
        reason="ambiguous_merge",
        now="2026-04-24T12:00:00Z",
    )

    from services.app.world_intelligence_governance_queue import claim_world_intel_governance_jobs
    jobs = claim_world_intel_governance_jobs(
        db_path,
        job_type="event_governance",
        worker_name="probe-worker",
        limit=1,
        now="2026-04-24T12:01:00Z",
    )
    assert len(jobs) == 1

    payload = build_world_intel_governance_payload(db_path, job=jobs[0])

    assert payload["incoming_event_id"] == "wi_new"
    assert payload["candidate_event_ids"] == ["wi_old"]
    assert [item["event_id"] for item in payload["candidate_events"]] == ["wi_old"]


def test_governance_llm_config_prefers_governance_env_over_main_env(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_CLOUD_BASE_URL", "https://main.example/v1")
    monkeypatch.setenv("WORLD_INTEL_CLOUD_API_KEY", "main-key")
    monkeypatch.setenv("WORLD_INTEL_CLOUD_MODEL", "main-model")
    monkeypatch.setenv("WORLD_INTEL_CLOUD_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("WORLD_INTEL_GOVERNANCE_CLOUD_BASE_URL", "https://governance.example/v1")
    monkeypatch.setenv("WORLD_INTEL_GOVERNANCE_CLOUD_API_KEY", "governance-key")
    monkeypatch.setenv("WORLD_INTEL_GOVERNANCE_CLOUD_MODEL", "governance-model")
    monkeypatch.setenv("WORLD_INTEL_GOVERNANCE_CLOUD_TIMEOUT_SECONDS", "90")
    monkeypatch.setenv("WORLD_INTEL_GOVERNANCE_ENABLE_THINKING", "1")

    config = _load_world_intel_governance_llm_config()

    assert config["cloud_base_url"] == "https://governance.example/v1"
    assert config["cloud_api_key"] == "governance-key"
    assert config["cloud_model"] == "governance-model"
    assert float(config["cloud_timeout_seconds"]) == 90.0
    assert float(config["timeout_seconds"]) == 90.0
    assert config["cloud_enable_thinking"] is True


def test_governance_llm_config_defaults_model_to_kimi_even_when_main_cloud_model_is_qwen(monkeypatch):
    monkeypatch.setenv("WORLD_INTEL_CLOUD_BASE_URL", "https://main.example/v1")
    monkeypatch.setenv("WORLD_INTEL_CLOUD_API_KEY", "main-key")
    monkeypatch.setenv("WORLD_INTEL_CLOUD_MODEL", "qwen3.5-plus")
    monkeypatch.delenv("WORLD_INTEL_GOVERNANCE_CLOUD_MODEL", raising=False)

    config = _load_world_intel_governance_llm_config()

    assert config["cloud_base_url"] == "https://main.example/v1"
    assert config["cloud_api_key"] == "main-key"
    assert config["cloud_model"] == "kimi-k2.5"


def test_default_action_applier_routes_merge_through_governance_contract(monkeypatch):
    captured: list[dict[str, object]] = []

    def _fake_apply(db_path: str, **kwargs):
        captured.append({"db_path": db_path, **kwargs})
        return {"status": "ok", "correction_id": "corr-1"}

    monkeypatch.setattr(
        "services.app.world_intelligence_governance_worker.apply_world_intel_governance_action",
        _fake_apply,
    )

    result = default_world_intel_governance_action_applier(
        "/tmp/fact.db",
        suggestion={
            "action_type": "merge",
            "source_event_id": "wi-new",
            "target_event_id": "wi-old",
            "expected_source_version": 2,
            "expected_target_version": 3,
            "expected_canonical_target_version": 4,
            "reason": "ambiguous_merge",
        },
        job={"job_id": "job-1", "event_id": "wi-new", "payload": {"reason": "ambiguous_merge"}},
        now="2026-04-24T12:00:00Z",
    )

    assert result["ok"] is True
    assert result["correction_id"] == "corr-1"
    assert len(captured) == 1
    assert captured[0]["action_type"] == "merge"
    assert captured[0]["source_event_id"] == "wi-new"
    assert captured[0]["target_event_id"] == "wi-old"
    assert captured[0]["expected_source_version"] == 2
    assert captured[0]["expected_target_version"] == 3
    assert captured[0]["expected_canonical_target_version"] == 4


@pytest.mark.parametrize("status", ["conflict", "cooldown", "not_found"])
def test_default_action_applier_marks_unapplied_contract_statuses_not_applied(monkeypatch, status):
    def _fake_apply(_db_path: str, **_kwargs):
        return {"status": status, "reason": f"{status}_reason"}

    monkeypatch.setattr(
        "services.app.world_intelligence_governance_worker.apply_world_intel_governance_action",
        _fake_apply,
    )

    result = default_world_intel_governance_action_applier(
        "/tmp/fact.db",
        suggestion={
            "action_type": "merge",
            "source_event_id": "wi-new",
            "target_event_id": "wi-old",
            "reason": "ambiguous_merge",
        },
        job={"job_id": "job-1", "event_id": "wi-new", "payload": {"reason": "ambiguous_merge"}},
        now="2026-04-24T12:00:00Z",
    )

    assert result["ok"] is True
    assert result["applied"] is False
    assert result["status"] == status
    assert result["reason"] == f"{status}_reason"


# ---------------------------------------------------------------------------
# Duplicate advisor stage (suggestion-only) — added by P3 LLM advisor inline.
# ---------------------------------------------------------------------------


def _seed_open_candidate_pair(db_path: str, *, suffix: str = "") -> None:
    """Seed a pair of similar events that produces an open duplicate candidate."""
    init_world_intelligence_tables(db_path)
    base = "美联储宣布加息二十五个基点市场反应平稳"
    title_a = base + suffix
    title_b = base + suffix + "详情"
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id=f"wi-a{suffix}", title_cn=title_a, main_category="财经")
        _insert_event(conn, event_id=f"wi-b{suffix}", title_cn=title_b, main_category="财经")
        _insert_source(conn, f"wi-a{suffix}", f"https://x/a{suffix}/1")
        _insert_source(conn, f"wi-a{suffix}", f"https://x/a{suffix}/2", publisher="AP")
        _insert_source(conn, f"wi-b{suffix}", f"https://x/b{suffix}/1")
        _insert_source(conn, f"wi-b{suffix}", f"https://x/b{suffix}/2", publisher="AP")
        conn.commit()
    refresh_world_intel_duplicate_candidates(
        db_path, lookback_hours=72, now="2026-04-15T10:00:00Z"
    )


def test_duplicate_advisor_runs_baseline_and_skips_llm_when_disabled(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    def _explode(_candidate):
        raise AssertionError("LLM callable must not be invoked when advisor disabled")

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_explode, advisor_enabled=False
    )

    assert report["baseline_considered"] >= 1
    assert report["baseline_written"] >= 1
    assert report["advisor_enabled"] is False
    assert report["advisor_considered"] == 0
    assert report["advisor_written"] == 0
    # Only baseline rows present in suggestions table.
    suggestions = list_governance_suggestions(db_path, subject_type="duplicate_candidate")
    assert all(s["generator"] != LLM_GENERATOR_DEFAULT for s in suggestions)


def test_duplicate_advisor_invokes_callable_and_writes_suggestion(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    seen: list[dict] = []

    def _fake(candidate):
        seen.append(dict(candidate))
        return {
            "recommended_action": "keep_observing",
            "reason": "标题非常接近，等待第三方确认。",
            "source_refs": [
                {"event_id": candidate["source_event_id"], "url": "https://x/a/1"},
            ],
            "evidence_digest": "title-near-identical",
        }

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=10
    )

    assert report["advisor_enabled"] is True
    assert report["advisor_considered"] >= 1
    assert report["advisor_written"] >= 1
    assert len(seen) >= 1
    rows = list_governance_suggestions(
        db_path, subject_type="duplicate_candidate"
    )
    llm_rows = [r for r in rows if r["generator"] == LLM_GENERATOR_DEFAULT]
    assert llm_rows, "expected llm_duplicate_advisor_v1 suggestion row"
    assert llm_rows[0]["status"] == "suggested"
    assert llm_rows[0]["recommended_action"] == "keep_observing"


def test_duplicate_advisor_merge_action_does_not_modify_candidate_or_event(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    open_before = list_world_intel_duplicate_candidates(db_path, status="open", limit=20)
    assert open_before, "fixture must produce at least one open candidate"

    def _fake_merge(candidate):
        return {
            "recommended_action": "merge",
            "reason": "completely identical",
            "source_refs": [],
        }

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake_merge, advisor_enabled=True
    )

    # Suggestion was written, but duplicate candidate stays OPEN — we never auto-merge.
    assert report["advisor_written"] >= 1
    open_after = list_world_intel_duplicate_candidates(db_path, status="open", limit=20)
    assert {c["candidate_id"] for c in open_after} == {c["candidate_id"] for c in open_before}
    # Events keep their merged_into_event_id empty.
    with connect_world_intelligence_db(db_path, read_only=True) as conn:
        rows = conn.execute(
            "SELECT event_id, merged_into_event_id, governance_state "
            "FROM world_intel_events"
        ).fetchall()
    for row in rows:
        assert (row[1] or "") == "", f"event {row[0]} got auto-merged: {row[1]}"


def test_duplicate_advisor_drops_invalid_action(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    def _fake_bad(_candidate):
        return {"recommended_action": "delete_event", "reason": "x"}

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake_bad, advisor_enabled=True
    )

    assert report["advisor_dropped"] >= 1
    assert report["advisor_written"] == 0
    rows = list_governance_suggestions(db_path, subject_type="duplicate_candidate")
    assert not any(r["generator"] == LLM_GENERATOR_DEFAULT for r in rows)


def test_duplicate_advisor_callable_exception_is_dropped_not_raised(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    def _boom(_candidate):
        raise RuntimeError("network down")

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_boom, advisor_enabled=True
    )

    assert report["advisor_considered"] >= 1
    assert report["advisor_written"] == 0
    assert report["advisor_dropped"] >= 1


def test_duplicate_advisor_skips_accepted_suggestion(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    call_count = {"n": 0}

    def _fake_observing(candidate):
        call_count["n"] += 1
        return {
            "recommended_action": "keep_observing",
            "reason": f"r-{call_count['n']}",
            "source_refs": [],
        }

    first = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake_observing, advisor_enabled=True
    )
    assert first["advisor_written"] >= 1
    rows = list_governance_suggestions(
        db_path, subject_type="duplicate_candidate"
    )
    target = next(r for r in rows if r["generator"] == LLM_GENERATOR_DEFAULT)
    accepted = mark_suggestion_accepted(db_path, target["suggestion_id"], actor="ops")
    assert accepted["status"] == "accepted"

    before_calls = call_count["n"]

    def _fake_changed(_candidate):
        # Should never be called for the accepted candidate.
        call_count["n"] += 1
        return {"recommended_action": "merge", "reason": "later"}

    second = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake_changed, advisor_enabled=True
    )

    assert second["advisor_skipped_frozen"] >= 1
    # No additional calls happened for that frozen subject.
    assert call_count["n"] == before_calls
    rows_after = list_governance_suggestions(
        db_path, subject_type="duplicate_candidate", status=None
    )
    accepted_row = next(
        r for r in rows_after if r["suggestion_id"] == target["suggestion_id"]
    )
    assert accepted_row["status"] == "accepted"
    assert accepted_row["recommended_action"] == "keep_observing"


def test_duplicate_advisor_skips_existing_same_input_hash(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    calls: list[dict] = []

    def _fake(candidate):
        calls.append(dict(candidate))
        return {
            "recommended_action": "keep_observing",
            "reason": "deterministic",
            "source_refs": [],
        }

    run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True
    )
    first_calls = len(calls)
    assert first_calls >= 1

    # Re-run with no candidate input changes — must skip via input_hash dedup.
    run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True
    )
    assert len(calls) == first_calls


def test_duplicate_advisor_limit_caps_candidates_per_run(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path, suffix="-1")
    _seed_open_candidate_pair(db_path, suffix="-2")
    _seed_open_candidate_pair(db_path, suffix="-3")
    open_now = list_world_intel_duplicate_candidates(db_path, status="open", limit=50)
    assert len(open_now) >= 3

    seen: list[str] = []

    def _fake(candidate):
        seen.append(str(candidate.get("candidate_id") or ""))
        return {"recommended_action": "keep_observing", "reason": "ok"}

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=2
    )
    assert report["advisor_considered"] == 2
    assert len(seen) == 2


def test_duplicate_advisor_baseline_remains_when_advisor_disabled(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=None, advisor_enabled=False
    )
    assert report["baseline_written"] >= 1
    assert report["advisor_written"] == 0


def test_governance_worker_runs_advisor_stage_at_end(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    seen: list[dict] = []

    def _fake(candidate):
        seen.append(dict(candidate))
        return {"recommended_action": "keep_observing", "reason": "via worker"}

    # No queued jobs — worker runs advisor stage anyway.
    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        duplicate_advisor_enabled=True,
        duplicate_advisor_callable=_fake,
        duplicate_advisor_limit=5,
        now="2026-04-24T12:00:00Z",
    )

    assert report["claimed_count"] == 0
    assert "duplicate_advisor" in report
    advisor = report["duplicate_advisor"]
    assert advisor["advisor_enabled"] is True
    assert advisor["advisor_written"] >= 1
    assert advisor["baseline_written"] >= 1
    assert seen, "worker should have invoked the advisor callable"


def test_governance_worker_advisor_disabled_does_not_call_llm(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    def _explode(_candidate):
        raise AssertionError("must not be called when advisor disabled")

    report = run_world_intel_governance_worker(
        db_path,
        limit=1,
        duplicate_advisor_enabled=False,
        duplicate_advisor_callable=_explode,
        now="2026-04-24T12:00:00Z",
    )

    advisor = report["duplicate_advisor"]
    assert advisor["advisor_enabled"] is False
    assert advisor["advisor_considered"] == 0
    assert advisor["baseline_written"] >= 1


def test_advisor_stage_respects_env_flag_when_enabled_arg_omitted(tmp_path, monkeypatch):
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    monkeypatch.setenv("WORLD_INTEL_LLM_ADVISOR_ENABLED", "1")
    monkeypatch.setenv("WORLD_INTEL_LLM_ADVISOR_LIMIT", "1")

    seen: list[dict] = []

    def _fake(candidate):
        seen.append(dict(candidate))
        return {"recommended_action": "keep_observing", "reason": "env-on"}

    report = run_world_intel_duplicate_advisor_stage(db_path, llm_callable=_fake)
    assert report["advisor_enabled"] is True
    assert report["advisor_considered"] == 1
    assert len(seen) == 1


# ---------------------------------------------------------------------------
# Hardening: deterministic dedup, source_ref allowlist, geo/time evidence.
# ---------------------------------------------------------------------------


def test_advisor_dedup_skips_same_candidate_when_llm_returned_evidence_digest(tmp_path):
    """
    Regression: pre-LLM dedup hash must match record input_hash even when the
    LLM returns its own evidence_digest. The LLM-side digest must be ignored;
    only the deterministic worker-side digest contributes to input_hash.
    """
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)

    calls: list[dict] = []

    def _fake(candidate):
        calls.append(dict(candidate))
        return {
            "recommended_action": "keep_observing",
            "reason": "borderline",
            # LLM volunteers an unstable digest — must not influence input_hash.
            "evidence_digest": f"random-{len(calls)}",
        }

    first = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=10
    )
    second = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=10
    )

    assert first["advisor_written"] >= 1
    # Second pass must skip everything the first pass wrote — the deterministic
    # digest gives identical input_hash, so dedup hits.
    assert second["advisor_written"] == 0
    assert second["advisor_skipped_existing"] >= first["advisor_written"]
    # And we must not have re-asked the LLM the second time.
    assert len(calls) == first["advisor_written"]


def test_advisor_filters_fabricated_source_refs(tmp_path):
    """LLM-returned source_refs must be filtered to the candidate's allowlist:
    only event_ids in {source_event_id, target_event_id} or urls present in
    the evidence sources are kept; everything else is dropped."""
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    candidates = list_world_intel_duplicate_candidates(db_path, status="open", limit=1)
    assert candidates, "fixture should produce at least one open candidate"
    cand = candidates[0]
    legit_event_id = cand["source_event_id"]
    legit_url = "https://x/a/1"  # seeded in _seed_open_candidate_pair

    def _fake(candidate):
        return {
            "recommended_action": "keep_observing",
            "reason": "ok",
            "source_refs": [
                {"event_id": legit_event_id, "note": "kept-by-event"},
                {"url": legit_url, "note": "kept-by-url"},
                {"event_id": "wi-does-not-exist", "note": "fabricated-event"},
                {"url": "https://evil.example/fake", "note": "fabricated-url"},
                "not-a-dict",
                {"note": "no-anchors"},
            ],
        }

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=1
    )
    assert report["advisor_written"] == 1
    rows = list_governance_suggestions(db_path, subject_type="duplicate_candidate")
    llm_rows = [r for r in rows if r["generator"] == LLM_GENERATOR_DEFAULT]
    assert len(llm_rows) == 1
    refs = llm_rows[0].get("source_refs") or []
    notes = {r.get("note") for r in refs if isinstance(r, dict)}
    assert notes == {"kept-by-event", "kept-by-url"}, notes
    # Fabricated refs must be absent.
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        assert ref.get("event_id", "") != "wi-does-not-exist"
        assert ref.get("url", "") != "https://evil.example/fake"


def test_advisor_evidence_payload_includes_geo_and_time_fields(tmp_path):
    """Worker must surface primary_geo, first_seen_at, last_seen_at,
    last_material_update_at, window_start, window_end on each event evidence
    block so the LLM can reason about location and time window."""
    from services.app.world_intelligence_governance_worker import (
        _build_advisor_evidence_bundle,
    )

    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    # Stamp deterministic geo / time fields on the seeded events.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE world_intel_events SET primary_geo = ?, first_seen_at = ?, "
            "last_seen_at = ?, last_material_update_at = ?, window_start = ?, "
            "window_end = ? WHERE event_id = ?",
            (
                "US",
                "2026-04-15T08:00:00Z",
                "2026-04-15T09:30:00Z",
                "2026-04-15T09:30:00Z",
                "2026-04-15T00:00:00Z",
                "2026-04-15T12:00:00Z",
                "wi-a",
            ),
        )
        conn.execute(
            "UPDATE world_intel_events SET primary_geo = ?, first_seen_at = ?, "
            "last_seen_at = ?, last_material_update_at = ?, window_start = ?, "
            "window_end = ? WHERE event_id = ?",
            (
                "US",
                "2026-04-15T08:30:00Z",
                "2026-04-15T09:45:00Z",
                "2026-04-15T09:45:00Z",
                "2026-04-15T00:00:00Z",
                "2026-04-15T12:00:00Z",
                "wi-b",
            ),
        )
        conn.commit()

    candidates = list_world_intel_duplicate_candidates(db_path, status="open", limit=1)
    assert candidates
    bundle = _build_advisor_evidence_bundle(db_path, candidates[0])

    for key in ("source_evidence", "target_evidence"):
        evidence = bundle[key]
        assert evidence["primary_geo"] == "US"
        assert evidence["first_seen_at"].startswith("2026-04-15T08")
        assert evidence["last_seen_at"].startswith("2026-04-15T09")
        assert evidence["last_material_update_at"].startswith("2026-04-15T09")
        assert evidence["window_start"] == "2026-04-15T00:00:00Z"
        assert evidence["window_end"] == "2026-04-15T12:00:00Z"
        assert isinstance(evidence["sources"], list) and evidence["sources"]
    # Digest must be deterministic and stable across calls (no randomness, no
    # current-time injection).
    bundle2 = _build_advisor_evidence_bundle(db_path, candidates[0])
    assert bundle2["evidence_digest"] == bundle["evidence_digest"]
    assert len(bundle["evidence_digest"]) == 64  # sha256 hex


def test_advisor_sanitizes_mixed_legal_illegal_fields_in_refs(tmp_path):
    """Field-level sanitize: a ref with legal event_id + fabricated url must
    survive with the url scrubbed (not be kept verbatim, not be dropped wholesale).
    Symmetrically for legal url + fabricated event_id."""
    db_path = str(tmp_path / "fact.db")
    _seed_open_candidate_pair(db_path)
    candidates = list_world_intel_duplicate_candidates(db_path, status="open", limit=1)
    assert candidates
    cand = candidates[0]
    legit_event_id = cand["source_event_id"]
    legit_url = "https://x/a/1"  # seeded in _seed_open_candidate_pair

    def _fake(candidate):
        return {
            "recommended_action": "keep_observing",
            "reason": "ok",
            "source_refs": [
                {
                    "event_id": legit_event_id,
                    "url": "https://evil.example/fake",
                    "note": "mix-eid-ok-url-bad",
                },
                {
                    "event_id": "wi-does-not-exist",
                    "url": legit_url,
                    "note": "mix-eid-bad-url-ok",
                },
                {
                    "event_id": "wi-does-not-exist",
                    "url": "https://evil.example/also-fake",
                    "note": "both-bad",
                },
            ],
        }

    report = run_world_intel_duplicate_advisor_stage(
        db_path, llm_callable=_fake, advisor_enabled=True, advisor_limit=1
    )
    assert report["advisor_written"] == 1
    rows = list_governance_suggestions(db_path, subject_type="duplicate_candidate")
    llm_rows = [r for r in rows if r["generator"] == LLM_GENERATOR_DEFAULT]
    refs = llm_rows[0].get("source_refs") or []
    by_note = {r.get("note"): r for r in refs if isinstance(r, dict)}
    assert "both-bad" not in by_note, "both-illegal ref must be dropped"
    assert "mix-eid-ok-url-bad" in by_note
    assert "mix-eid-bad-url-ok" in by_note
    survivor_a = by_note["mix-eid-ok-url-bad"]
    assert survivor_a["event_id"] == legit_event_id
    assert survivor_a["url"] == "", f"fabricated url must be scrubbed, got {survivor_a['url']!r}"
    survivor_b = by_note["mix-eid-bad-url-ok"]
    assert survivor_b["url"] == legit_url
    assert survivor_b["event_id"] == "", f"fabricated event_id must be scrubbed, got {survivor_b['event_id']!r}"


# ---------------------------------------------------------------------------
# 新增测试：观测指标 — dead_letter_reason_topk / relink_as_increment_count
# ---------------------------------------------------------------------------

def test_governance_worker_report_contains_dead_letter_reason_topk(tmp_path):
    """worker report 应包含 dead_letter_reason_topk 字段。"""
    db_path = str(tmp_path / "topk.db")
    init_world_intelligence_tables(db_path)
    from services.app.world_intelligence_ingest import connect_world_intelligence_db
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
                attention_state, first_seen_at, last_seen_at, last_material_update_at,
                material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, created_at,
                primary_geo, event_version, merged_into_event_id, governance_state
            ) VALUES (
                'wi-dlr', 'test', 'test', '2026-04-30T00:00:00Z', '2026-04-30T08:00:00Z',
                'test', 'test', '', '国际', '[]', 1, 1, 'low', 'new', '', 0.5, 0.5,
                '[]', 'low', '[]', 'unread', 'fresh', '2026-04-30T00:00:00Z',
                '2026-04-30T00:00:00Z', '2026-04-30T00:00:00Z', '', '', 0, 1,
                '2026-04-30', '2026-W18', '2026-04', '2026-04-30T00:00:00Z', '',
                1, '', 'stable'
            )
            """,
        )
        conn.commit()

    from services.app.world_intelligence_governance_worker import run_world_intel_governance_worker
    report = run_world_intel_governance_worker(
        db_path, limit=5,
        llm_runner=lambda _payload: {"action_type": "noop"},
        duplicate_advisor_baseline_enabled=False,
        now="2026-04-30T12:00:00Z",
    )
    assert "dead_letter_reason_topk" in report, f"report 应包含 dead_letter_reason_topk: {report}"
    assert isinstance(report["dead_letter_reason_topk"], dict)


def test_governance_worker_report_contains_relink_as_increment_count(tmp_path):
    """worker report 应包含 relink_as_increment_count 字段。"""
    db_path = str(tmp_path / "relink.db")
    init_world_intelligence_tables(db_path)
    from services.app.world_intelligence_ingest import connect_world_intelligence_db
    with connect_world_intelligence_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO world_intel_events (
                event_id, run_id, story_key, window_start, window_end, title_cn, title_original,
                summary_cn, main_category, topic_tags_json, source_count, rough_authority_count,
                importance_judgement, continuity_state, why_included, classification_confidence,
                merge_confidence, source_mix_json, rank_bucket, rank_tuple_json, read_state,
                attention_state, first_seen_at, last_seen_at, last_material_update_at,
                material_update_reason, last_read_at, read_version, active_in_window,
                window_bucket_day, window_bucket_week, window_bucket_month, created_at,
                primary_geo, event_version, merged_into_event_id, governance_state
            ) VALUES (
                'wi-rl', 'test', 'test', '2026-04-30T00:00:00Z', '2026-04-30T08:00:00Z',
                'test', 'test', '', '国际', '[]', 1, 1, 'low', 'new', '', 0.5, 0.5,
                '[]', 'low', '[]', 'unread', 'fresh', '2026-04-30T00:00:00Z',
                '2026-04-30T00:00:00Z', '2026-04-30T00:00:00Z', '', '', 0, 1,
                '2026-04-30', '2026-W18', '2026-04', '2026-04-30T00:00:00Z', '',
                1, '', 'stable'
            )
            """,
        )
        conn.commit()

    from services.app.world_intelligence_governance_worker import run_world_intel_governance_worker
    report = run_world_intel_governance_worker(
        db_path, limit=5,
        llm_runner=lambda _payload: {"action_type": "noop"},
        duplicate_advisor_baseline_enabled=False,
        now="2026-04-30T12:00:00Z",
    )
    assert "relink_as_increment_count" in report, f"report 应包含 relink_as_increment_count: {report}"
    assert isinstance(report["relink_as_increment_count"], int)
