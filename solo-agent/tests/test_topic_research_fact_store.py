"""Topic research fact store tests."""

from solo_agent.core.fact_store import (
    get_research_run,
    init_fact_tables,
    list_recent_research_runs,
    list_research_findings,
    list_research_kb_candidates,
    list_research_topic_watchlists,
    record_research_findings,
    record_research_kb_candidates,
    record_research_run,
    upsert_research_topic_watchlist,
)


def test_topic_research_fact_store_roundtrip(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_fact_tables(db_path)

    record_research_run(
        db_path,
        {
            "run_id": "research-run-1",
            "topic": "AI infra",
            "locale": "dual",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {"finding_count": 1},
            "report_json": {"topic": "AI infra"},
            "engine_reports": [],
            "source_run_ids": [],
            "finding_count": 1,
            "kb_candidate_count": 1,
        },
    )
    record_research_findings(
        db_path,
        "research-run-1",
        [
            {
                "finding_id": "finding-1",
                "topic": "AI infra",
                "locale": "dual",
                "platform": "reddit",
                "title": "Signal",
                "summary": "Summary",
                "url": "https://example.com/1",
                "score": 90,
                "source": "reddit",
            }
        ],
    )
    record_research_kb_candidates(
        db_path,
        "research-run-1",
        [
            {
                "candidate_id": "candidate-1",
                "finding_id": "finding-1",
                "topic": "AI infra",
                "locale": "dual",
                "title": "Signal",
                "summary": "Summary",
                "url": "https://example.com/1",
                "status": "candidate",
                "payload": {"score": 90},
            }
        ],
    )
    upsert_research_topic_watchlist(
        db_path,
        watchlist_set="default",
        topic="AI infra",
        locales=["dual"],
    )

    run = get_research_run(db_path, "research-run-1")
    assert run is not None
    assert run["topic"] == "AI infra"
    assert list_recent_research_runs(db_path, limit=5)[0]["run_id"] == "research-run-1"
    assert list_research_findings(db_path, run_id="research-run-1", limit=5)[0]["finding_id"] == "finding-1"
    assert list_research_kb_candidates(db_path, run_id="research-run-1", limit=5)[0]["candidate_id"] == "candidate-1"
    assert list_research_topic_watchlists(db_path, watchlist_set="default", limit=5)[0]["topic"] == "AI infra"
