import pytest
from solo_agent.core.relation_llm_shadow import (
    is_relation_llm_full_candidate,
    is_relation_llm_shadow_candidate,
    build_relation_llm_shadow_judgements,
)


def test_full_candidate_accepts_incremental():
    pair = {"relation_recommendation": "incremental", "title_similarity": 0.7}
    assert is_relation_llm_full_candidate(pair) is True


def test_full_candidate_accepts_distinct():
    pair = {"relation_recommendation": "distinct", "title_similarity": 0.5}
    assert is_relation_llm_full_candidate(pair) is True


def test_full_candidate_accepts_needs_review():
    pair = {"relation_recommendation": "needs_review", "title_similarity": 0.6}
    assert is_relation_llm_full_candidate(pair) is True


def test_full_candidate_rejects_no_recommendation():
    pair = {"relation_recommendation": ""}
    assert is_relation_llm_full_candidate(pair) is False


def test_full_candidate_rejects_obvious_duplicate():
    pair = {"relation_recommendation": "duplicate", "title_similarity": 0.98}
    assert is_relation_llm_full_candidate(pair) is False


def test_full_candidate_accepts_low_similarity_duplicate():
    pair = {"relation_recommendation": "duplicate", "title_similarity": 0.92}
    assert is_relation_llm_full_candidate(pair) is True


def test_shadow_candidate_stricter_than_full():
    """shadow mode accepts fewer pairs than full_cluster mode."""
    pairs = [
        {"relation_recommendation": "needs_review", "relation_reason": "relation_boundary_uncertain", "same_event_basis": "cluster_membership_shadow", "title_similarity": 0.6},
        {"relation_recommendation": "incremental", "title_similarity": 0.7},
        {"relation_recommendation": "duplicate", "title_similarity": 0.99},
        {"relation_recommendation": "duplicate", "title_similarity": 0.92},
        {"relation_recommendation": "distinct", "title_similarity": 0.5},
    ]
    def fake_complete(input_payload, config):
        return {"model": "test", "raw_content": '{"label":"incremental","confidence":"medium","reason":"test","evidence_summary":[]}'}

    shadow_rows = build_relation_llm_shadow_judgements(
        pairs, {"enabled": True, "api_key": "test", "model": "test"},
        completion_fn=fake_complete,
        mode="shadow",
    )
    full_rows = build_relation_llm_shadow_judgements(
        pairs, {"enabled": True, "api_key": "test", "model": "test"},
        completion_fn=fake_complete,
        mode="full_cluster",
    )
    assert shadow_rows is not None
    assert full_rows is not None
    assert len(full_rows) >= len(shadow_rows)
