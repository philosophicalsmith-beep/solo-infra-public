"""Tests for governance suggestion advisory layer (P3)."""

from __future__ import annotations

import sqlite3

from services.app.world_intelligence_duplicate_candidates import (
    refresh_world_intel_duplicate_candidates,
)
from services.app.world_intelligence_governance_suggestions import (
    BASELINE_GENERATOR,
    LLM_GENERATOR_DEFAULT,
    generate_baseline_duplicate_suggestions,
    generate_llm_duplicate_suggestion,
    list_governance_suggestions,
    mark_suggestion_accepted,
    mark_suggestion_rejected,
    record_governance_suggestion,
)
from services.app.world_intelligence_ingest import init_world_intelligence_tables

# Reuse fixtures from the duplicate candidate test module.
from test_world_intelligence_duplicate_candidates import (  # type: ignore
    _insert_event,
    _insert_source,
)


def _seed_pair(db_path, *, score_target_high: bool):
    init_world_intelligence_tables(db_path)
    title = (
        "美联储宣布加息二十五个基点市场反应平稳"
        if score_target_high
        else "全球气候峰会今日开幕讨论减排议题"
    )
    other_title = title + ("详情" if score_target_high else "（不同视角）")
    with sqlite3.connect(db_path) as conn:
        _insert_event(conn, event_id="wi-pa", title_cn=title, main_category="财经")
        _insert_event(conn, event_id="wi-pb", title_cn=other_title, main_category="财经")
        _insert_source(conn, "wi-pa", "https://x/a")
        _insert_source(conn, "wi-pa", "https://x/a2", publisher="AP")
        _insert_source(conn, "wi-pb", "https://x/b")
        _insert_source(conn, "wi-pb", "https://x/b2", publisher="AP")
        conn.commit()
    refresh_world_intel_duplicate_candidates(db_path, lookback_hours=72,
                                             now="2026-04-15T10:00:00Z")


def test_record_is_idempotent_on_same_input(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    payload = {"candidate_id": "cand-1", "score": 0.91}
    s1 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-1",
        recommended_action="merge", reason="r1", generator="g1",
        input_payload=payload,
    )
    s2 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-1",
        recommended_action="merge", reason="r1", generator="g1",
        input_payload=payload,
    )
    assert s1["suggestion_id"] == s2["suggestion_id"]
    rows = list_governance_suggestions(db_path, subject_id="cand-1", status=None)
    assert len(rows) == 1


def test_baseline_threshold_emits_correct_action(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_pair(db_path, score_target_high=True)
    report = generate_baseline_duplicate_suggestions(db_path)
    assert report["written"] >= 1
    rows = list_governance_suggestions(db_path)
    actions = {r["recommended_action"] for r in rows}
    # high-similarity pair → at least one merge or keep_observing suggestion
    assert actions.issubset({"merge", "keep_observing"})
    # all rows should carry baseline generator name
    assert all(r["generator"] == BASELINE_GENERATOR for r in rows)


def test_baseline_skips_when_no_open_candidates(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    report = generate_baseline_duplicate_suggestions(db_path)
    assert report == {"written": 0, "skipped": 0, "considered": 0}


def test_mark_accepted_and_rejected_writes_audit(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    sug = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-x",
        recommended_action="merge", reason="r", generator="g",
        input_payload={"x": 1},
    )
    mark_suggestion_accepted(db_path, sug["suggestion_id"], actor="alice", note="ok")
    rows = list_governance_suggestions(db_path, status="accepted")
    assert rows and rows[0]["operator_action"]["last_action"]["actor"] == "alice"

    sug2 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-y",
        recommended_action="dismiss", reason="r", generator="g",
        input_payload={"y": 1},
    )
    mark_suggestion_rejected(db_path, sug2["suggestion_id"], actor="bob")
    rows = list_governance_suggestions(db_path, status="rejected")
    assert rows and rows[0]["operator_action"]["last_action"]["action"] == "rejected"


def test_llm_callable_none_is_no_op(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    out = generate_llm_duplicate_suggestion(
        db_path, {"candidate_id": "c1", "score": 0.9}, llm_callable=None
    )
    assert out is None
    assert list_governance_suggestions(db_path, status=None) == []


def test_llm_callable_writes_with_advertised_generator(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    def fake_llm(payload):
        return {
            "recommended_action": "keep_observing",
            "reason": "stub LLM thinks pair is borderline",
            "source_refs": [{"kind": "event", "event_id": "wi-pa"}],
        }

    out = generate_llm_duplicate_suggestion(
        db_path,
        {"candidate_id": "c-llm", "score": 0.8},
        llm_callable=fake_llm,
        model_version="stub-2026-04",
    )
    assert out is not None
    assert out["generator"] == LLM_GENERATOR_DEFAULT
    assert out["model_version"] == "stub-2026-04"
    rows = list_governance_suggestions(db_path)
    assert any(r["generator"] == LLM_GENERATOR_DEFAULT for r in rows)


def test_llm_callable_invalid_action_drops(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    def bad_llm(payload):
        return {"recommended_action": "delete_database", "reason": "evil"}

    out = generate_llm_duplicate_suggestion(
        db_path, {"candidate_id": "c-bad", "score": 0.9}, llm_callable=bad_llm
    )
    assert out is None
    assert list_governance_suggestions(db_path, status=None) == []


def test_llm_callable_exception_is_swallowed(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    def boom(payload):
        raise RuntimeError("LLM crashed")

    out = generate_llm_duplicate_suggestion(
        db_path, {"candidate_id": "c-boom", "score": 0.9}, llm_callable=boom
    )
    assert out is None


def test_record_does_not_overwrite_accepted_or_rejected(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    payload = {"candidate_id": "cand-frozen", "score": 0.9}
    s1 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-frozen",
        recommended_action="merge", reason="原始建议", generator="g1",
        input_payload=payload,
    )
    mark_suggestion_accepted(db_path, s1["suggestion_id"], actor="alice")
    # Re-run with the same input but different action/reason — must be ignored.
    s2 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-frozen",
        recommended_action="dismiss", reason="篡改建议", generator="g1",
        input_payload=payload,
    )
    assert s2["recommended_action"] == "merge"
    assert s2["reason"] == "原始建议"
    assert s2["status"] == "accepted"
    assert s2["output_hash"] == s1["output_hash"]

    # Same for rejected.
    s3 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-rej",
        recommended_action="keep_observing", reason="原始", generator="g1",
        input_payload={"x": 1},
    )
    mark_suggestion_rejected(db_path, s3["suggestion_id"], actor="bob")
    s4 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-rej",
        recommended_action="merge", reason="新原因", generator="g1",
        input_payload={"x": 1},
    )
    assert s4["recommended_action"] == "keep_observing"
    assert s4["reason"] == "原始"
    assert s4["status"] == "rejected"


def test_record_still_updates_when_status_is_suggested(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    payload = {"candidate_id": "cand-mut", "score": 0.9}
    s1 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-mut",
        recommended_action="merge", reason="r1", generator="g1",
        input_payload=payload,
    )
    s2 = record_governance_suggestion(
        db_path, subject_type="duplicate_candidate", subject_id="cand-mut",
        recommended_action="keep_observing", reason="r2", generator="g1",
        input_payload=payload,
    )
    assert s2["recommended_action"] == "keep_observing"
    assert s2["reason"] == "r2"
    assert s2["suggestion_id"] == s1["suggestion_id"]
