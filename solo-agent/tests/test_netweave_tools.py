from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from services.netweave.store import create_contact, record_interaction
from solo_agent.core.skill_loader import load_skill
from solo_agent.tools.briefing_tools import BriefingRuntime


def _runtime(tmp_path) -> BriefingRuntime:
    return BriefingRuntime(
        config={"state": {"human_notes": str(tmp_path / "human" / "notes")}},
        skill_name="netweave-review",
        run_id="run-netweave-tools",
        fact_db_path=str(tmp_path / "fact.db"),
    )


def test_netweave_review_skill_declares_required_tools():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill("netweave-review", str(skills_dir))

    assert "review_relationships" in skill["tools_required"]
    assert "build_contact_brief" in skill["tools_required"]
    assert "draft_outreach_queue" in skill["tools_required"]
    assert "preview_contact_identity" in skill["tools_required"]
    assert "intake_relationship_signal" in skill["tools_required"]
    assert "list_merge_candidates" in skill["tools_required"]
    assert "confirm_contact_merge" in skill["tools_required"]
    assert "start_relationship_review_session" in skill["tools_required"]
    assert "get_relationship_review_session" in skill["tools_required"]
    assert "record_relationship_decision" in skill["tools_required"]
    assert "list_relationship_decision_queue" in skill["tools_required"]
    assert "close_relationship_review_session" in skill["tools_required"]
    assert "list_follow_up_queue" in skill["tools_required"]
    assert "record_interaction_summary" in skill["tools_required"]


def test_build_registry_exposes_netweave_review_tools(tmp_path):
    registry = _runtime(tmp_path).build_registry()

    assert registry.has_tool("review_relationships")
    assert registry.has_tool("build_contact_brief")
    assert registry.has_tool("draft_outreach_queue")
    assert registry.has_tool("preview_contact_identity")
    assert registry.has_tool("intake_relationship_signal")
    assert registry.has_tool("list_merge_candidates")
    assert registry.has_tool("confirm_contact_merge")
    assert registry.has_tool("start_relationship_review_session")
    assert registry.has_tool("get_relationship_review_session")
    assert registry.has_tool("record_relationship_decision")
    assert registry.has_tool("list_relationship_decision_queue")
    assert registry.has_tool("close_relationship_review_session")
    assert registry.has_tool("list_follow_up_queue")
    assert registry.has_tool("record_interaction_summary")


def test_netweave_tools_can_run_intake_merge_and_review_loop(tmp_path):
    runtime = _runtime(tmp_path)
    db_path = runtime.fact_db_path
    mentor = create_contact(
        db_path,
        full_name="陈老师",
        relationship_type="mentor",
        importance="high",
        maintenance_interval_days=10,
        primary_channel="wechat",
        relationship_goal="保持季度同步",
        now=datetime(2026, 3, 1, 8, 0, 0),
    )
    founder = create_contact(
        db_path,
        full_name="吴总",
        relationship_type="partner",
        importance="high",
        maintenance_interval_days=30,
        primary_channel="email",
        relationship_goal="推进合作排期",
        now=datetime(2026, 3, 15, 8, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=mentor["id"],
        channel="wechat",
        summary="汇报了当前项目进展",
        occurred_at=datetime(2026, 3, 20, 20, 0, 0),
    )
    record_interaction(
        db_path,
        contact_id=founder["id"],
        channel="email",
        summary="说好本周给合作排期反馈",
        follow_up_date="2026-04-02",
        occurred_at=datetime(2026, 4, 1, 20, 0, 0),
    )
    duplicate_founder = create_contact(
        db_path,
        full_name="吴总",
        nickname="吴老板",
        relationship_type="partner",
        importance="medium",
        primary_channel="wechat",
        relationship_goal="推进合作排期",
        now=datetime(2026, 4, 2, 8, 0, 0),
    )

    registry = runtime.build_registry()
    review_output_path = tmp_path / "artifacts" / "netweave-operator-review.md"

    review_payload = json.loads(
        registry.call(
            "review_relationships",
            limit=5,
            due_within_days=7,
            now="2026-04-03T09:00:00",
            output_path=str(review_output_path),
        )
    )
    brief_payload = json.loads(
        registry.call(
            "build_contact_brief",
            contact_id=founder["id"],
            history_limit=5,
            now="2026-04-03T09:00:00",
        )
    )
    outreach_payload = json.loads(
        registry.call(
            "draft_outreach_queue",
            due_within_days=7,
            limit=5,
            now="2026-04-03T09:00:00",
        )
    )
    identity_payload = json.loads(
        registry.call(
            "preview_contact_identity",
            full_name="吴总",
            primary_channel="wechat",
        )
    )
    intake_payload = json.loads(
        registry.call(
            "intake_relationship_signal",
            full_name="吴总",
            channel="wechat",
            summary="补充了本周合作排期的新进展",
            follow_up_date="2026-04-06",
            occurred_at="2026-04-03T08:30:00",
            importance="high",
        )
    )
    merge_candidates_payload = json.loads(
        registry.call(
            "list_merge_candidates",
            limit=5,
        )
    )
    merge_payload = json.loads(
        registry.call(
            "confirm_contact_merge",
            source_contact_id=duplicate_founder["id"],
            target_contact_id=founder["id"],
            now="2026-04-03T08:45:00",
        )
    )
    session_payload = json.loads(
        registry.call(
            "start_relationship_review_session",
            limit=5,
            due_within_days=7,
            now="2026-04-03T09:00:00",
        )
    )
    loaded_session_payload = json.loads(
        registry.call(
            "get_relationship_review_session",
            session_id=session_payload["session"]["id"],
        )
    )
    decision_payload = json.loads(
        registry.call(
            "record_relationship_decision",
            session_id=session_payload["session"]["id"],
            contact_id=founder["id"],
            decision="now",
            note="今天补发合作排期跟进",
            now="2026-04-03T09:10:00",
        )
    )
    decision_queue_payload = json.loads(
        registry.call(
            "list_relationship_decision_queue",
            session_id=session_payload["session"]["id"],
            now="2026-04-03T09:20:00",
        )
    )
    record_payload = json.loads(
        registry.call(
            "record_interaction_summary",
            contact_id=founder["id"],
            channel="email",
            summary="确认下周一跟进合作排期",
            follow_up_date="2026-04-05",
            occurred_at="2026-04-03T12:00:00",
        )
    )
    queue_payload = json.loads(
        registry.call(
            "list_follow_up_queue",
            due_within_days=7,
            limit=5,
            now="2026-04-06T09:00:00",
        )
    )
    closeout_payload = json.loads(
        registry.call(
            "close_relationship_review_session",
            session_id=session_payload["session"]["id"],
            now="2026-04-03T09:30:00",
        )
    )

    assert review_payload["review"]["summary"]["total_contacts"] == 3
    assert review_payload["review"]["summary"]["critical_contacts"] >= 1
    assert review_payload["review"]["health_queue"][0]["contact_id"] == founder["id"]
    assert review_payload["review"]["top_contact_briefs"][0]["contact"]["id"] == founder["id"]
    assert "# NetWeave Operator Review" in review_payload["markdown"]
    assert review_payload["artifact"]["output_path"] == str(review_output_path)
    assert review_output_path.exists()

    assert brief_payload["brief"]["contact"]["id"] == founder["id"]
    assert brief_payload["brief"]["latest_follow_up"]["follow_up_status"] == "overdue"
    assert "吴总" in brief_payload["markdown"]

    assert outreach_payload["queue"]["summary"]["queue_count"] >= 1
    assert outreach_payload["queue"]["items"][0]["contact_id"] == founder["id"]
    assert outreach_payload["queue"]["items"][0]["draft_message"] != ""
    assert "# NetWeave Outreach Queue" in outreach_payload["markdown"]

    assert identity_payload["preview"]["resolution"] == "matched_existing"
    assert identity_payload["preview"]["resolved_contact"]["id"] == duplicate_founder["id"]
    assert intake_payload["contact"]["id"] == duplicate_founder["id"]
    assert intake_payload["interaction"]["follow_up_date"] == "2026-04-06"
    assert merge_candidates_payload["summary"]["candidate_count"] >= 1
    assert merge_payload["merge"]["target_contact"]["id"] == founder["id"]
    assert merge_payload["merge"]["source_contact"]["id"] == duplicate_founder["id"]
    assert "# NetWeave Contact Merge" in merge_payload["markdown"]

    assert session_payload["session"]["status"] == "open"
    assert founder["id"] in {
        item["contact_id"] for item in session_payload["session"]["queue_snapshot"]
    }
    assert loaded_session_payload["session"]["id"] == session_payload["session"]["id"]

    assert decision_payload["decision"]["decision"] == "now"
    assert decision_payload["decision"]["contact_id"] == founder["id"]
    assert decision_queue_payload["queue"]["buckets"]["now"][0]["contact"]["id"] == founder["id"]
    assert "# NetWeave Decision Queue" in decision_queue_payload["markdown"]

    assert record_payload["interaction"]["contact_id"] == founder["id"]
    assert record_payload["interaction"]["follow_up_date"] == "2026-04-05"
    assert record_payload["contact"]["full_name"] == "吴总"

    assert queue_payload["summary"]["queue_count"] == 1
    assert queue_payload["items"][0]["contact_id"] == founder["id"]
    assert queue_payload["items"][0]["follow_up_status"] == "overdue"

    assert closeout_payload["closeout"]["session"]["status"] == "closed"
    assert closeout_payload["closeout"]["summary"]["total_decisions"] == 1
    assert "# NetWeave Review Closeout" in closeout_payload["markdown"]
