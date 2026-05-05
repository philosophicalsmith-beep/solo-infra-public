"""Tests for the operator MVP bundle surface."""

from datetime import datetime
from pathlib import Path

from services.app.topic_research.storage import persist_research_bundle
from services.taskforge.store import create_project, create_task


def test_operator_mvp_service_bundle_aggregates_taskforge_topic_research_and_survival_views(tmp_path):
    from solo_agent.control_plane.operator_mvp_bundle import build_operator_mvp_service_bundle

    db_path = str(tmp_path / "fact.db")
    repo_root = str(Path(__file__).resolve().parents[2])
    project = create_project(db_path, name="Operator MVP", priority="P1")
    create_task(
        db_path,
        title="先收口 MVP",
        project_id=project["id"],
        priority="P1",
        due_date="2026-04-10",
    )
    persist_research_bundle(
        db_path,
        {
            "run_id": "research-run-mvp-1",
            "parent_run_id": "",
            "topic": "AI infra",
            "locale": "en",
            "run_type": "manual_topic_research",
            "watchlist_set": "",
            "window_days": 30,
            "depth": "standard",
            "delivery_mode": "kb_only",
            "status": "ok",
            "summary": {},
            "report_json": {},
            "report_markdown": "# Topic Research Report: AI infra",
            "findings": [
                {
                    "finding_id": "finding-mvp-1",
                    "run_id": "research-run-mvp-1",
                    "topic": "AI infra",
                    "locale": "en",
                    "platform": "reddit",
                    "title": "AI infra demand stays strong",
                    "summary": "Operators should follow the strongest infra signals.",
                    "url": "https://example.com/mvp-1",
                    "score": 92,
                    "source": "LocalLLaMA",
                    "relevance": "high",
                    "rank_index": 1,
                }
            ],
            "kb_candidates": [
                {
                    "candidate_id": "kb-candidate-mvp-1",
                    "run_id": "research-run-mvp-1",
                    "finding_id": "finding-mvp-1",
                    "title": "AI infra demand stays strong",
                    "status": "candidate",
                    "score": 92,
                }
            ],
        },
    )

    result = build_operator_mvp_service_bundle(
        fact_db_path=db_path,
        repo_root=repo_root,
        limit=5,
        now=datetime(2026, 4, 10, 22, 0, 0),
    )

    assert result["summary"]["open_count"] >= 1
    assert result["summary"]["topic_run_count"] == 1
    assert result["summary"]["pending_kb_candidate_count"] == 1
    assert result["topic_research"]["latest_run_id"] == "research-run-mvp-1"
    assert result["topic_research"]["latest_preview"]["summary"]["selected_count"] == 1
    assert "night_closeout" in result
    assert "survival_pack" in result
    assert "# Solo-Infra Operator MVP Bundle" in result["markdown"]


def test_operator_mvp_service_bundle_handles_empty_topic_research_history(tmp_path):
    from solo_agent.control_plane.operator_mvp_bundle import build_operator_mvp_service_bundle

    db_path = str(tmp_path / "fact.db")
    repo_root = str(Path(__file__).resolve().parents[2])
    project = create_project(db_path, name="Operator MVP Empty", priority="P2")
    create_task(
        db_path,
        title="只有 taskforge",
        project_id=project["id"],
        priority="P2",
        due_date="2026-04-10",
    )

    result = build_operator_mvp_service_bundle(
        fact_db_path=db_path,
        repo_root=repo_root,
        limit=5,
        now=datetime(2026, 4, 10, 22, 0, 0),
    )

    assert result["summary"]["topic_run_count"] == 0
    assert result["topic_research"]["latest_run_id"] == ""
    assert result["topic_research"]["latest_preview"]["summary"]["selected_count"] == 0


def test_operator_mvp_service_bundle_syncs_survival_pack_and_uses_wide_topic_scan_limits():
    from solo_agent.control_plane.operator_mvp_bundle import build_operator_mvp_service_bundle

    captured: dict[str, int] = {}

    def history_handler(fact_db_path, limit=10, run_type="", locale=""):
        captured["history_limit"] = limit
        return []

    def candidate_handler(fact_db_path, run_id="", status="", limit=20):
        captured["candidate_limit"] = limit
        return []

    result = build_operator_mvp_service_bundle(
        fact_db_path="/tmp/fact.db",
        repo_root="/tmp/repo-root",
        limit=1,
        night_closeout_builder=lambda db_path, limit=5, now=None: {
            "summary": {
                "open_count": 1,
                "decision_count": 0,
                "preview_count": 0,
                "overall_status": "attention_required",
                "missing_asset_count": 99,
            },
            "resume_pack": {"handoff": {"risk_headline": "x", "next_step": "y"}},
            "decision_queue": {},
            "action_preview": {},
            "survival_pack": {"summary": {"missing_required": 99}},
        },
        restore_manifest_builder=lambda repo_root, fact_db_path="", now=None: {
            "summary": {"total_required": 8, "existing_required": 6, "missing_required": 2}
        },
        topic_history_handler=history_handler,
        kb_candidates_handler=candidate_handler,
    )

    assert result["summary"]["missing_asset_count"] == 2
    assert result["summary"]["night_closeout_overall_status"] == "attention_required"
    assert result["night_closeout"]["summary"]["missing_asset_count"] == 2
    assert result["night_closeout"]["survival_pack"]["summary"]["missing_required"] == 2
    assert captured["history_limit"] > 1
    assert captured["candidate_limit"] > 1
