from __future__ import annotations

from solo_agent.control_plane.catalog import build_shared_contract_payload, build_tool_catalog, build_write_contract_payload
from solo_agent.control_plane.read_models import (
    content_headline_candidates_data,
    content_headline_draft_context_data,
    content_headline_draft_record_data,
    content_headline_project_create_data,
)
from solo_agent.control_plane.server import create_control_plane_server
from services.app.content_workspace import build_content_headline_draft_context, create_content_headline_project
from test_control_plane_server import FakeFastMCP


def test_content_workspace_contracts_are_cataloged_for_hermes():
    candidates = build_shared_contract_payload("content_headline_candidates_v1")
    draft_context = build_shared_contract_payload("content_headline_draft_context_v1")
    project_create = build_write_contract_payload("content_headline_project_create_v1")
    draft_record = build_write_contract_payload("content_headline_draft_record_v1")

    assert "core_question" in candidates["item_required_fields"]
    assert "chronicle_refs" in candidates["item_required_fields"]
    assert "fresh_cases" in candidates["item_required_fields"]
    assert "body" in draft_context["forbidden_fields"]
    assert project_create["side_effect_scope"] == "content_headline_project_local_write"
    assert draft_record["side_effect_scope"] == "content_headline_draft_version_local_write"

    catalog = build_tool_catalog()
    tools = {tool["name"]: tool for tool in catalog["tools"]}
    assert tools["content_headline_candidates"]["risk_level"] == "L0"
    assert tools["content_headline_draft_context"]["risk_level"] == "L0"
    assert tools["content_headline_project_create"]["risk_level"] == "L1"
    assert tools["content_headline_draft_record"]["risk_level"] == "L1"
    assert tools["content_headline_project_create"]["operator_surface"]["tool_access"] == "append_only_write"
    assert "content_headline_candidates" in catalog["client_contract"]["parameterized_read_tools"]
    assert "content_headline_draft_context" in catalog["client_contract"]["parameterized_read_tools"]
    assert "content_headline_project_create" in catalog["client_contract"]["write_governance_tools"]
    assert "content_headline_draft_record" in catalog["client_contract"]["write_governance_tools"]

    hermes = build_tool_catalog(capability_profile="hermes_operator", cockpit_name="hermes")
    hermes_tools = {tool["name"] for tool in hermes["tools"]}
    assert {
        "content_headline_candidates",
        "content_headline_draft_context",
        "content_headline_project_create",
        "content_headline_draft_record",
    } <= hermes_tools


def test_content_workspace_read_models_wrap_service_contracts():
    runtime_config = {"state": {"fact_db": "/tmp/fact.db"}}
    candidate_payload = {"candidate_id": "c1", "title": "选题"}
    candidates = content_headline_candidates_data(
        runtime_config=runtime_config,
        limit=3,
        focus_hint="AI",
        candidates_handler=lambda fact_db_path, limit=5, focus_hint="": {
            "status": "ok",
            "contract_name": "content_headline_candidates_v1",
            "count": 1,
            "candidates": [candidate_payload],
            "fact_db_path": fact_db_path,
            "limit": limit,
            "focus_hint": focus_hint,
        },
    )
    project = content_headline_project_create_data(
        runtime_config=runtime_config,
        request_id="content-headline-create-20260503-130000",
        candidate=candidate_payload,
        created_by="hermes",
        reason="测试",
        create_handler=lambda fact_db_path, request_id, candidate, created_by, reason: {
            "status": "ok",
            "contract_name": "content_headline_project_create_v1",
            "project_id": "chp-1",
            "project_status": "ready_to_draft",
            "quality_state": "ready_to_draft",
            "receipt": {"request_id": request_id, "project_id": "chp-1"},
        },
    )
    context = content_headline_draft_context_data(
        runtime_config=runtime_config,
        project_id="chp-1",
        context_handler=lambda fact_db_path, project_id: {
            "status": "ok",
            "contract_name": "content_headline_draft_context_v1",
            "project": {"project_id": project_id},
            "article_brief": {},
            "must_not_do": [],
        },
    )
    draft = content_headline_draft_record_data(
        runtime_config=runtime_config,
        request_id="content-headline-draft-20260503-130500",
        project_id="chp-1",
        title="母稿",
        body="正文",
        self_review={"ok": True},
        revision_notes="第一版",
        created_by="hermes",
        reason="用户确认保存母稿",
        record_handler=lambda fact_db_path, request_id, project_id, title, body, self_review, revision_notes, created_by, reason: {
            "status": "ok",
            "contract_name": "content_headline_draft_record_v1",
            "project_id": project_id,
            "draft_id": "chd-1",
            "version": 1,
            "receipt": {"request_id": request_id, "project_id": project_id, "reason": reason},
        },
    )

    assert candidates["shared_contract"]["contract_name"] == "content_headline_candidates_v1"
    assert candidates["operator_surface"]["tool_name"] == "content_headline_candidates"
    assert project["operator_surface"]["tool_access"] == "append_only_write"
    assert context["shared_contract"]["contract_name"] == "content_headline_draft_context_v1"
    assert draft["operator_surface"]["tool_access"] == "append_only_write"


def test_content_workspace_tools_are_registered_on_server(tmp_path):
    fact_db_path = str(tmp_path / "fact.db")
    server = create_control_plane_server(
        fact_db_path=fact_db_path,
        fastmcp_cls=FakeFastMCP,
        runtime_config={"state": {"fact_db": fact_db_path}},
    )

    assert {
        "content_headline_candidates",
        "content_headline_project_create",
        "content_headline_draft_context",
        "content_headline_draft_record",
    } <= set(server.tools)

    payload = server.tools["content_headline_candidates"]["func"](limit=1, focus_hint="AI")
    assert payload["shared_contract"]["contract_name"] == "content_headline_candidates_v1"


def test_blocked_content_headline_draft_context_does_not_return_body(tmp_path):
    db_path = str(tmp_path / "content_workspace.db")
    project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260504-010000",
        created_by="hermes",
        reason="测试 blocked draft context",
        candidate={
            "title": "AI 不是万能外包",
            "core_question": "为什么老板不能把判断外包给 AI？",
            "target_reader": "中小企业老板",
            "reader_pain": "怕被 AI 概念带偏",
            "core_judgement": "AI 只能放大已有判断，不能替你做战略选择。",
            "writing_angle": "从一次失败的自动化项目讲起",
            "evidence_refs": [
                {
                    "source_type": "world_intelligence",
                    "source_id": "wi-1",
                    "title": "AI 落地争议",
                    "summary": "企业落地 AI 时仍需要人判断。",
                    "evidence_role": "support",
                }
            ],
            "counterpoints": [{"title": "反例", "summary": "局部流程可以自动化。"}],
            "duplicate_risk": {"level": "medium"},
        },
    )

    context = build_content_headline_draft_context(db_path, project_id=project["project_id"])

    assert context["status"] == "blocked"
    assert context["draft_available"] is False
    assert context["forbidden_fields"] == ["body", "draft_body", "article_text", "rendered_html"]
    assert "content_headline_draft_record" in context["response_guidance"]["draft_record_boundary"]
    assert "body" not in context
    assert "draft_body" not in context
    assert "article_text" not in context
