"""Content Workspace V1 control-plane catalog metadata."""

from __future__ import annotations

CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME = "content_headline_candidates_v1"
CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME = "content_headline_project_create_v1"
CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME = "content_headline_draft_context_v1"
CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME = "content_headline_draft_record_v1"

CONTENT_WORKSPACE_SHARED_READ_MODEL_CONTRACTS = {
    CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME: {
        "contract_name": CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
        "payload_modes": ["content_headline_candidates"],
        "required_inputs": ["limit", "focus_hint"],
        "input_examples": [{"limit": 5, "focus_hint": "AI 工具"}],
        "required_fields": ["status", "contract_name", "write_mode", "count", "source_summary", "candidates"],
        "item_required_fields": [
            "candidate_id",
            "title",
            "core_question",
            "target_reader",
            "reader_pain",
            "core_judgement",
            "why_now",
            "writing_angle",
            "evidence_refs",
            "chronicle_refs",
            "fresh_cases",
            "counterpoints",
            "duplicate_risk",
            "quality_flags",
            "score",
        ],
        "source_types": ["hotlist", "world_intelligence", "knowledge", "openchronicle", "content_history", "manual"],
        "non_goals": ["draft_body_generation", "external_publish", "second_content_agent"],
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME: {
        "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
        "payload_modes": ["content_headline_draft_context"],
        "required_inputs": ["project_id"],
        "input_examples": [{"project_id": "chp_abc123"}],
        "required_fields": [
            "status",
            "contract_name",
            "project",
            "article_brief",
            "material_brief",
            "chronicle_brief",
            "style_constraints",
            "draft_workflow",
            "self_review_checklist",
            "must_not_do",
            "quality_bar",
            "response_guidance",
        ],
        "forbidden_fields": ["body", "draft_body", "article_text", "rendered_html"],
        "blocked_reasons": ["project_not_found", "project_not_ready", "missing_core_question", "missing_evidence", "missing_counterpoint"],
        "blocked_context_policy": (
            "blocked context must not include body/draft_body and should not be followed by "
            "content_headline_draft_record unless the user explicitly asks to record a test/risk draft"
        ),
        "openchronicle_policy": "missing_chronicle_case_may_degrade_to_usable_with_limits_but_must_not_fake_first_person_case",
        "shared_consumers": ["control_plane", "external_client", "hermes", "ai-butaidong-headline"],
    },
}

CONTENT_WORKSPACE_APPEND_ONLY_WRITE_CONTRACTS = {
    CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME: {
        "contract_name": CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
        "execution_mode": "append_only_local_write",
        "operator_tool_access": "append_only_write",
        "risk_level": "L1",
        "side_effect_scope": "content_headline_project_local_write",
        "required_inputs": ["request_id", "candidate", "created_by", "reason"],
        "input_examples": [
            {
                "request_id": "content-headline-create-20260503-120000",
                "candidate": {"candidate_id": "cwh_abc", "title": "选题"},
                "created_by": "hermes",
                "reason": "用户确认这个选题",
            }
        ],
        "idempotency": "same_request_id_same_candidate_fingerprint_replays_original_project",
        "conflict_reason": "request_id_conflict",
        "summary_fields": ["status", "project_id", "project_status", "quality_state", "next_actions", "receipt"],
        "receipt_contract": "content_headline_project_create_receipt_v1",
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
    CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME: {
        "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
        "execution_mode": "append_only_local_write",
        "operator_tool_access": "append_only_write",
        "risk_level": "L1",
        "side_effect_scope": "content_headline_draft_version_local_write",
        "required_inputs": ["request_id", "project_id", "title", "body", "self_review", "revision_notes", "created_by", "reason"],
        "optional_inputs": ["quality_override_reason"],
        "input_examples": [
            {
                "request_id": "content-headline-draft-20260503-121000",
                "project_id": "chp_abc123",
                "title": "母稿标题",
                "body": "母稿正文",
                "self_review": {"has_core_question": True},
                "revision_notes": "第一版",
                "created_by": "hermes",
                "reason": "用户确认保存母稿",
                "quality_override_reason": "",
            }
        ],
        "idempotency": "same_request_id_same_draft_fingerprint_replays_original_draft",
        "conflict_reason": "request_id_conflict",
        "workflow_precondition": (
            "normal authoring flow must call content_headline_draft_context first; if that context is blocked, "
            "content_headline_draft_record returns blocked unless quality_override_reason is explicitly provided"
        ),
        "quality_gate": {
            "blocked_project_statuses": ["needs_research"],
            "blocked_duplicate_risk": ["high"],
            "override_field": "quality_override_reason",
            "override_marks": ["draft_quality_state=risk_override", "requires_review=true"],
        },
        "summary_fields": ["status", "project_id", "draft_id", "version", "receipt"],
        "receipt_contract": "content_headline_draft_record_receipt_v1",
        "shared_consumers": ["control_plane", "external_client", "hermes"],
    },
}

CONTENT_WORKSPACE_TOOL_SPECS = (
    {
        "name": "content_headline_candidates",
        "category": "content_creation",
        "risk": "low",
        "risk_level": "L0",
        "description": "聚合热点、情报、知识、OpenChronicle 和内容历史，返回 示例账号长文渠道头条候选。",
        "contract": CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
    },
    {
        "name": "content_headline_project_create",
        "category": "content_creation",
        "risk": "medium",
        "risk_level": "L1",
        "description": "把已确认候选固化为 Content Workspace 头条项目，并保存证据和质量状态。",
        "write_contract": CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
        "tool_access": "append_only_write",
    },
    {
        "name": "content_headline_draft_context",
        "category": "content_creation",
        "risk": "low",
        "risk_level": "L0",
        "description": "按 project_id 生成唯一写作上下文，不直接生成正文。",
        "contract": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
    },
    {
        "name": "content_headline_draft_record",
        "category": "content_creation",
        "risk": "medium",
        "risk_level": "L1",
        "description": "保存 示例账号头条母稿版本、自审和 revision notes，并推进项目到 drafted。",
        "write_contract": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
        "tool_access": "append_only_write",
    },
)


__all__ = [
    "CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME",
    "CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME",
    "CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME",
    "CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME",
    "CONTENT_WORKSPACE_APPEND_ONLY_WRITE_CONTRACTS",
    "CONTENT_WORKSPACE_SHARED_READ_MODEL_CONTRACTS",
    "CONTENT_WORKSPACE_TOOL_SPECS",
]
