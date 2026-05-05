from __future__ import annotations


def test_genai_trace_records_hashes_without_raw_payloads(tmp_path):
    from services.app.observability.genai_trace import build_observability_snapshot, record_genai_trace

    db_path = str(tmp_path / "fact.db")
    first = record_genai_trace(
        db_path,
        run_id="run-1",
        lane="world_intelligence",
        stage="merge",
        model="kimi-k2.5",
        provider="moonshot",
        input_text="sensitive prompt body",
        output_text="structured output body",
        latency_ms=1200,
        prompt_tokens=100,
        completion_tokens=40,
        status="ok",
        now="2026-04-25T00:00:00Z",
    )
    record_genai_trace(
        db_path,
        run_id="run-1",
        lane="world_intelligence",
        stage="merge",
        model="kimi-k2.5",
        provider="moonshot",
        input_text="another sensitive prompt",
        output_text="timeout",
        latency_ms=45000,
        status="timeout",
        error_kind="merge_timeout",
        now="2026-04-25T00:01:00Z",
    )

    assert first["status"] == "ok"
    assert first["input_hash"]
    assert first["output_hash"]
    assert "sensitive" not in str(first)

    snapshot = build_observability_snapshot(db_path)
    stage = snapshot["lanes"]["world_intelligence"]["stages"]["merge"]
    assert stage["trace_count"] == 2
    assert stage["ok_count"] == 1
    assert stage["timeout_count"] == 1
    assert stage["avg_latency_ms"] == 23100


def test_queue_metric_snapshot_reports_latest_queue_health(tmp_path):
    from services.app.observability.genai_trace import build_observability_snapshot, record_queue_metric_snapshot

    db_path = str(tmp_path / "fact.db")
    record_queue_metric_snapshot(
        db_path,
        queue_name="world_intel_governance_jobs",
        pending_count=7,
        claimed_count=2,
        dead_letter_count=1,
        oldest_pending_age_seconds=3600,
        now="2026-04-25T00:00:00Z",
    )
    record_queue_metric_snapshot(
        db_path,
        queue_name="world_intel_governance_jobs",
        pending_count=3,
        claimed_count=1,
        dead_letter_count=0,
        oldest_pending_age_seconds=900,
        now="2026-04-25T00:05:00Z",
    )

    snapshot = build_observability_snapshot(db_path)

    assert snapshot["queues"]["world_intel_governance_jobs"]["pending_count"] == 3
    assert snapshot["queues"]["world_intel_governance_jobs"]["oldest_pending_age_seconds"] == 900
