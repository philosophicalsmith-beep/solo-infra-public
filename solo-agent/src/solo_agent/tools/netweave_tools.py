"""Agent-facing NetWeave tool runtime."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from services.app.netweave_contact_brief import execute as build_netweave_contact_brief
from services.app.netweave_contact_merge import execute as build_netweave_contact_merge
from services.app.netweave_decision_queue import execute as build_netweave_decision_queue
from services.app.netweave_followups import execute as build_follow_up_queue
from services.app.netweave_identity_preview import execute as build_netweave_identity_preview
from services.app.netweave_intake import execute as build_netweave_intake
from services.app.netweave_operator_review import execute as build_netweave_operator_review
from services.app.netweave_operator_review import render_netweave_operator_review
from services.app.netweave_merge_review import execute as build_netweave_merge_review
from services.app.netweave_outreach_queue import execute as build_netweave_outreach_queue
from services.app.netweave_review_closeout import execute as build_netweave_review_closeout
from services.app.netweave_review_session import execute as build_netweave_review_session
from services.netweave.store import get_contact, get_relationship_review_session, record_interaction
from services.netweave.store import record_relationship_decision as persist_relationship_decision
from solo_agent.tools.registry import ToolRegistry


def build_registry(runtime) -> ToolRegistry:
    registry = ToolRegistry()

    @registry.register(name="review_relationships", description="查看 NetWeave operator review，并可选写入 Markdown 审计文件", kind="read")
    def review_relationships(
        limit: int = 10,
        due_within_days: int = 7,
        output_path: str = "",
        now: str = "",
    ) -> str:
        review = build_netweave_operator_review(
            runtime.fact_db_path,
            limit=max(int(limit or 10), 1),
            due_within_days=max(int(due_within_days or 7), 1),
            now=_parse_datetime(now),
        )
        markdown = render_netweave_operator_review(review)
        artifact = _write_optional_artifact(markdown, output_path)
        return json.dumps(
            {
                "status": "ok",
                "review": review,
                "markdown": markdown,
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    @registry.register(name="build_contact_brief", description="查看单个 NetWeave 联系人的关系简报", kind="read")
    def build_contact_brief(
        contact_id: str,
        history_limit: int = 5,
        now: str = "",
    ) -> str:
        brief = build_netweave_contact_brief(
            runtime.fact_db_path,
            contact_id=str(contact_id or "").strip(),
            history_limit=max(int(history_limit or 5), 1),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "brief": brief,
                "markdown": brief["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="draft_outreach_queue", description="查看 NetWeave 触达草案队列", kind="read")
    def draft_outreach_queue(
        due_within_days: int = 7,
        limit: int = 10,
        now: str = "",
    ) -> str:
        queue = build_netweave_outreach_queue(
            runtime.fact_db_path,
            due_within_days=max(int(due_within_days or 7), 1),
            limit=max(int(limit or 10), 1),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "queue": queue,
                "markdown": queue["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="preview_contact_identity", description="预览一条关系信号会命中哪个联系人身份", kind="read")
    def preview_contact_identity(
        full_name: str,
        primary_channel: str = "",
        nickname: str = "",
        now: str = "",
    ) -> str:
        preview = build_netweave_identity_preview(
            runtime.fact_db_path,
            full_name=str(full_name or "").strip(),
            primary_channel=str(primary_channel or "").strip(),
            nickname=str(nickname or "").strip(),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "preview": preview["preview"],
                "markdown": preview["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="intake_relationship_signal", description="把一条原始关系信号 intake 到 NetWeave", kind="write")
    def intake_relationship_signal(
        full_name: str,
        summary: str,
        channel: str = "",
        follow_up_date: str = "",
        occurred_at: str = "",
        relationship_type: str = "friend",
        importance: str = "medium",
        primary_channel: str = "",
        relationship_goal: str = "",
        nickname: str = "",
        notes: str = "",
    ) -> str:
        intake = build_netweave_intake(
            runtime.fact_db_path,
            full_name=str(full_name or "").strip(),
            summary=str(summary or "").strip(),
            channel=str(channel or "").strip(),
            follow_up_date=str(follow_up_date or "").strip(),
            occurred_at=_parse_datetime(occurred_at),
            relationship_type=str(relationship_type or "friend").strip() or "friend",
            importance=str(importance or "medium").strip() or "medium",
            primary_channel=str(primary_channel or "").strip(),
            relationship_goal=str(relationship_goal or "").strip(),
            nickname=str(nickname or "").strip(),
            notes=str(notes or "").strip(),
        )
        return json.dumps(
            {
                "status": "ok",
                "identity_preview": intake["identity_preview"],
                "contact": intake["contact"],
                "interaction": intake["interaction"],
                "markdown": intake["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="list_merge_candidates", description="查看 NetWeave 联系人重复合并候选", kind="read")
    def list_merge_candidates(limit: int = 10, now: str = "") -> str:
        review = build_netweave_merge_review(
            runtime.fact_db_path,
            limit=max(int(limit or 10), 1),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "summary": review["summary"],
                "items": review["items"],
                "markdown": review["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="confirm_contact_merge", description="确认合并一对 NetWeave 重复联系人", kind="write")
    def confirm_contact_merge(
        source_contact_id: str,
        target_contact_id: str,
        now: str = "",
    ) -> str:
        merge = build_netweave_contact_merge(
            runtime.fact_db_path,
            source_contact_id=str(source_contact_id or "").strip(),
            target_contact_id=str(target_contact_id or "").strip(),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "merge": merge["merge"],
                "markdown": merge["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="start_relationship_review_session", description="创建一条 NetWeave review session 快照", kind="write")
    def start_relationship_review_session(
        limit: int = 10,
        due_within_days: int = 7,
        output_path: str = "",
        now: str = "",
    ) -> str:
        session_payload = build_netweave_review_session(
            runtime.fact_db_path,
            limit=max(int(limit or 10), 1),
            due_within_days=max(int(due_within_days or 7), 1),
            now=_parse_datetime(now),
        )
        artifact = _write_optional_artifact(session_payload["markdown"], output_path)
        return json.dumps(
            {
                "status": "ok",
                "session": session_payload["session"],
                "review": session_payload["review"],
                "markdown": session_payload["markdown"],
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    @registry.register(name="get_relationship_review_session", description="读取一条 NetWeave review session", kind="read")
    def get_relationship_review_session_tool(session_id: str) -> str:
        session = get_relationship_review_session(
            runtime.fact_db_path,
            str(session_id or "").strip(),
        )
        return json.dumps({"status": "ok", "session": session}, ensure_ascii=False)

    @registry.register(name="record_relationship_decision", description="为一个 NetWeave review session 记录结构化决策", kind="write")
    def record_relationship_decision(
        session_id: str,
        contact_id: str,
        decision: str,
        note: str = "",
        now: str = "",
    ) -> str:
        persisted = persist_relationship_decision(
            runtime.fact_db_path,
            session_id=str(session_id or "").strip(),
            contact_id=str(contact_id or "").strip(),
            decision=str(decision or "").strip(),
            note=str(note or "").strip(),
            now=_parse_datetime(now),
        )
        session = get_relationship_review_session(
            runtime.fact_db_path,
            str(session_id or "").strip(),
        )
        return json.dumps(
            {
                "status": "ok",
                "decision": persisted,
                "session": session,
            },
            ensure_ascii=False,
        )

    @registry.register(name="list_relationship_decision_queue", description="查看 NetWeave review session 的结构化决策队列", kind="read")
    def list_relationship_decision_queue(
        session_id: str,
        now: str = "",
    ) -> str:
        queue = build_netweave_decision_queue(
            runtime.fact_db_path,
            session_id=str(session_id or "").strip(),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "queue": queue,
                "markdown": queue["markdown"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="close_relationship_review_session", description="关闭一条 NetWeave review session 并生成 closeout", kind="write")
    def close_relationship_review_session(
        session_id: str,
        output_path: str = "",
        now: str = "",
    ) -> str:
        closeout = build_netweave_review_closeout(
            runtime.fact_db_path,
            session_id=str(session_id or "").strip(),
            now=_parse_datetime(now),
        )
        artifact = _write_optional_artifact(closeout["markdown"], output_path)
        return json.dumps(
            {
                "status": "ok",
                "closeout": closeout,
                "markdown": closeout["markdown"],
                "artifact": artifact,
            },
            ensure_ascii=False,
        )

    @registry.register(name="list_follow_up_queue", description="查看 NetWeave 跟进队列", kind="read")
    def list_follow_up_queue(
        due_within_days: int = 7,
        limit: int = 10,
        now: str = "",
    ) -> str:
        queue = build_follow_up_queue(
            runtime.fact_db_path,
            due_within_days=max(int(due_within_days or 7), 1),
            limit=max(int(limit or 10), 1),
            now=_parse_datetime(now),
        )
        return json.dumps(
            {
                "status": "ok",
                "summary": queue["summary"],
                "items": queue["items"],
                "message": queue["message"],
            },
            ensure_ascii=False,
        )

    @registry.register(name="record_interaction_summary", description="记录一次 NetWeave 互动摘要与后续跟进日期", kind="write")
    def record_interaction_summary(
        contact_id: str,
        summary: str,
        channel: str = "",
        sentiment: str = "neutral",
        follow_up_date: str = "",
        occurred_at: str = "",
    ) -> str:
        interaction = record_interaction(
            runtime.fact_db_path,
            contact_id=str(contact_id or "").strip(),
            channel=str(channel or "").strip(),
            summary=str(summary or "").strip(),
            sentiment=str(sentiment or "neutral").strip() or "neutral",
            follow_up_date=str(follow_up_date or "").strip(),
            occurred_at=_parse_datetime(occurred_at),
        )
        contact = get_contact(runtime.fact_db_path, interaction["contact_id"])
        return json.dumps(
            {
                "status": "ok",
                "interaction": interaction,
                "contact": contact,
            },
            ensure_ascii=False,
        )

    return registry


def _parse_datetime(value: str) -> datetime | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    return datetime.fromisoformat(normalized)


def _write_optional_artifact(markdown: str, output_path: str) -> dict | None:
    normalized_output_path = str(output_path or "").strip()
    if not normalized_output_path:
        return None
    path = Path(normalized_output_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    return {"output_path": str(path)}
