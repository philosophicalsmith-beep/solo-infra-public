"""Content Workspace V1 service layer.

The service owns deterministic state for 示例账号 headline projects. It does
not generate long-form prose; Hermes consumes the draft context and writes via
the skill.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)
from services.sqlite_runtime import connect_sqlite

CONTENT_WORKSPACE_SCHEMA_NAME = "services.app.content_workspace"
CONTENT_WORKSPACE_SCHEMA_VERSION = 1
CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME = "content_headline_candidates_v1"
CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME = "content_headline_project_create_v1"
CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME = "content_headline_draft_context_v1"
CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME = "content_headline_draft_record_v1"
OPENCHRONICLE_RECENT_WORK_CASES_CONTRACT_NAME = "openchronicle_recent_work_cases_v1"

ACCOUNT_ID = "ai-butaidong"
CONTENT_TYPE = "wechat_headline_mother_draft"

PROJECT_STATUSES = frozenset({"selected", "needs_research", "ready_to_draft", "drafted"})
QUALITY_STATES = frozenset({"needs_research", "usable_with_limits", "ready_to_draft"})
SOURCE_TYPES = frozenset({"hotlist", "world_intelligence", "knowledge", "openchronicle", "content_history", "manual"})
EVIDENCE_ROLES = frozenset({"trigger", "support", "counterpoint", "example"})
CONFIDENCE_LEVELS = frozenset({"low", "medium", "high"})


def init_content_workspace_tables(db_path: str | Path) -> None:
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect_sqlite(str(path), wal=True, busy_timeout_ms=5000) as conn:
        ensure_schema_versions_table(conn)
        assert_supported_schema_version(conn, CONTENT_WORKSPACE_SCHEMA_NAME, CONTENT_WORKSPACE_SCHEMA_VERSION)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_headline_projects (
                project_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                content_type TEXT NOT NULL,
                title TEXT NOT NULL,
                core_question TEXT NOT NULL,
                target_reader TEXT NOT NULL,
                reader_pain TEXT NOT NULL,
                core_judgement TEXT NOT NULL,
                writing_angle TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('selected', 'needs_research', 'ready_to_draft', 'drafted')),
                quality_state TEXT NOT NULL CHECK (quality_state IN ('needs_research', 'usable_with_limits', 'ready_to_draft')),
                candidate_fingerprint TEXT NOT NULL,
                selected_from_signal_json TEXT NOT NULL,
                chronicle_refs_json TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                CHECK (account_id = 'ai-butaidong'),
                CHECK (content_type = 'wechat_headline_mother_draft')
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_headline_evidence (
                evidence_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                source_type TEXT NOT NULL CHECK (source_type IN ('hotlist', 'world_intelligence', 'knowledge', 'openchronicle', 'content_history', 'manual')),
                source_id TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                summary TEXT NOT NULL,
                evidence_role TEXT NOT NULL CHECK (evidence_role IN ('trigger', 'support', 'counterpoint', 'example')),
                confidence TEXT NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES content_headline_projects(project_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_headline_drafts (
                draft_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL CHECK (length(trim(body)) > 0),
                self_review_json TEXT NOT NULL,
                revision_notes TEXT NOT NULL,
                draft_fingerprint TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, version),
                FOREIGN KEY (project_id) REFERENCES content_headline_projects(project_id)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_headline_evidence_project
            ON content_headline_evidence(project_id, source_type)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_content_headline_drafts_project
            ON content_headline_drafts(project_id, version)
            """
        )
        record_schema_version(conn, CONTENT_WORKSPACE_SCHEMA_NAME, CONTENT_WORKSPACE_SCHEMA_VERSION)


def build_content_headline_candidates(db_path: str, *, limit: int = 5, focus_hint: str = "") -> dict[str, Any]:
    normalized_limit = max(1, min(6, int(limit or 5)))
    signals = _load_source_signals(db_path, focus_hint=focus_hint)
    seeds = _candidate_seed_signals(signals, normalized_limit, focus_hint=focus_hint)
    candidates = [
        _build_candidate(index=index, seed=seed, signals=signals, focus_hint=focus_hint)
        for index, seed in enumerate(seeds, start=1)
    ]
    candidates.sort(key=lambda item: float(item["score"]), reverse=True)
    if any(candidate["duplicate_risk"]["level"] != "high" for candidate in candidates):
        candidates = [candidate for candidate in candidates if candidate["duplicate_risk"]["level"] != "high"]
    return {
        "status": "ok",
        "contract_name": CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME,
        "write_mode": "read_only",
        "limit": normalized_limit,
        "focus_hint": str(focus_hint or ""),
        "count": len(candidates),
        "source_summary": {
            "hotlist": len(signals["hotlist"]),
            "world_intelligence": len(signals["world_intelligence"]),
            "knowledge": len(signals["knowledge"]),
            "openchronicle": len(signals["openchronicle"]),
            "content_history": len(signals["content_history"]),
        },
        "duplicate_index_preview": [
            candidate["duplicate_risk"]
            for candidate in sorted(candidates, key=lambda item: float(item["duplicate_risk"].get("score") or 0), reverse=True)
            if candidate["duplicate_risk"]["level"] != "low"
        ],
        "candidates": candidates[:normalized_limit],
    }


def build_openchronicle_recent_work_cases(
    db_path: str,
    *,
    limit: int = 5,
    focus_hint: str = "",
    since_days: int = 14,
) -> dict[str, Any]:
    normalized_limit = max(1, min(20, int(limit or 5)))
    normalized_since_days = max(1, min(365, int(since_days or 14)))
    cases: list[dict[str, str]] = []
    path = Path(db_path)
    if path.exists():
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            cases = _read_openchronicle_recent_work_cases(conn, limit=normalized_limit, since_days=normalized_since_days)
    if focus_hint:
        cases = _focus_sort(cases, focus_hint)
    cases = cases[:normalized_limit]
    return {
        "status": "ok",
        "contract_name": OPENCHRONICLE_RECENT_WORK_CASES_CONTRACT_NAME,
        "write_mode": "read_only",
        "input": {"limit": normalized_limit, "focus_hint": str(focus_hint or ""), "since_days": normalized_since_days},
        "count": len(cases),
        "cases": cases,
    }


def create_content_headline_project(
    db_path: str,
    *,
    request_id: str,
    candidate: dict[str, Any],
    created_by: str,
    reason: str,
) -> dict[str, Any]:
    request_id = str(request_id or "").strip()
    created_by = str(created_by or "").strip()
    if not request_id:
        return _invalid("request_id_required", contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME)
    if not created_by:
        return _invalid("created_by_required", contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME)
    if not isinstance(candidate, dict) or not candidate:
        return _invalid("candidate_required", contract_name=CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME)

    init_content_workspace_tables(db_path)
    fingerprint = _fingerprint(candidate)
    project_id = f"chp_{_short_hash(request_id)}"
    now = _now()
    quality_state = _candidate_quality_state(candidate)
    project_status = "needs_research" if quality_state == "needs_research" else "ready_to_draft"

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT project_id, candidate_fingerprint, status, quality_state, selected_from_signal_json
            FROM content_headline_projects
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
        if row:
            if str(row[1]) != fingerprint:
                return {
                    "status": "conflict",
                    "contract_name": CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
                    "reason": "request_id_conflict",
                    "project_id": str(row[0]),
                    "existing_candidate_fingerprint": str(row[1]),
                    "candidate_fingerprint": fingerprint,
                }
            return {
                "status": "ok",
                "contract_name": CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
                "idempotent_replay": True,
                "project_id": str(row[0]),
                "project_status": str(row[2]),
                "quality_state": str(row[3]),
                "next_actions": _project_next_actions(str(row[2]), str(row[3])),
                "receipt": _project_receipt(project_id=str(row[0]), request_id=request_id, reason=reason, actor=created_by, created_at=now),
            }

        conn.execute(
            """
            INSERT INTO content_headline_projects (
                project_id, account_id, content_type, title, core_question, target_reader,
                reader_pain, core_judgement, writing_angle, status, quality_state,
                candidate_fingerprint, selected_from_signal_json, chronicle_refs_json,
                created_by, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                ACCOUNT_ID,
                CONTENT_TYPE,
                _required_text(candidate, "title"),
                _required_text(candidate, "core_question"),
                _required_text(candidate, "target_reader"),
                _required_text(candidate, "reader_pain"),
                _required_text(candidate, "core_judgement"),
                _required_text(candidate, "writing_angle"),
                project_status,
                quality_state,
                fingerprint,
                _json_dumps(candidate),
                _json_dumps(candidate.get("chronicle_refs") or []),
                created_by,
                now,
                now,
            ),
        )
        for evidence in _project_evidence(candidate):
            conn.execute(
                """
                INSERT INTO content_headline_evidence (
                    evidence_id, project_id, source_type, source_id, title, url, summary,
                    evidence_role, confidence, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"che_{_short_hash(project_id + ':' + evidence['source_type'] + ':' + evidence['source_id'] + ':' + evidence['evidence_role'])}",
                    project_id,
                    evidence["source_type"],
                    evidence["source_id"],
                    evidence["title"],
                    evidence["url"],
                    evidence["summary"],
                    evidence["evidence_role"],
                    evidence["confidence"],
                    now,
                ),
            )

    return {
        "status": "ok",
        "contract_name": CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME,
        "idempotent_replay": False,
        "project_id": project_id,
        "project_status": project_status,
        "quality_state": quality_state,
        "next_actions": _project_next_actions(project_status, quality_state),
        "receipt": _project_receipt(project_id=project_id, request_id=request_id, reason=reason, actor=created_by, created_at=now),
    }


def build_content_headline_draft_context(db_path: str, *, project_id: str) -> dict[str, Any]:
    project_id = str(project_id or "").strip()
    if not project_id:
        return {"status": "missing_input", "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME, "reason": "project_id_required"}
    if not _db_has_table(db_path, "content_headline_projects"):
        return {"status": "not_found", "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME, "project_id": project_id}

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        project_row = conn.execute(
            "SELECT * FROM content_headline_projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if not project_row:
            return {"status": "not_found", "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME, "project_id": project_id}
        evidence_rows = conn.execute(
            "SELECT * FROM content_headline_evidence WHERE project_id = ? ORDER BY created_at, evidence_id",
            (project_id,),
        ).fetchall()

    project = _row_to_dict(project_row)
    candidate = _json_loads(project["selected_from_signal_json"], {})
    evidence = [_row_to_dict(row) for row in evidence_rows]
    missing = _draft_context_missing_requirements(project, candidate, evidence)
    project_summary = {
        "project_id": project["project_id"],
        "account_id": project["account_id"],
        "content_type": project["content_type"],
        "status": project["status"],
        "quality_state": project["quality_state"],
        "title": project["title"],
        "core_question": project["core_question"],
        "target_reader": project["target_reader"],
        "reader_pain": project["reader_pain"],
        "core_judgement": project["core_judgement"],
        "writing_angle": project["writing_angle"],
    }
    if str(project["status"]) not in {"ready_to_draft", "drafted"} or missing:
        return {
            "status": "blocked",
            "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
            "write_mode": "read_only",
            "project": project_summary,
            "quality_state": project["quality_state"],
            "draft_available": False,
            "missing_requirements": missing or ["project_status"],
            "reason": "draft_context_requirements_not_met",
            "forbidden_fields": ["body", "draft_body", "article_text", "rendered_html"],
            "response_guidance": {
                "normal_flow": "先补齐 draft_context 缺失材料，再重新调用 content_headline_draft_context。",
                "draft_record_boundary": (
                    "draft_context blocked 时不应继续调用 content_headline_draft_record；"
                    "除非用户明确要求记录测试草稿或风险草稿。"
                ),
            },
        }

    chronicle_refs = [item for item in evidence if item["source_type"] == "openchronicle"]
    missing_chronicle = not chronicle_refs
    must_not_do = [
        "不要凭空补充事实、数据、引文或外部链接。",
        "不要绕过 content_headline_draft_record 保存母稿版本。",
    ]
    if missing_chronicle:
        must_not_do.append("缺少 OpenChronicle 一手案例时，正文只能写成观察/判断，不得冒充亲历案例。")
    openchronicle_mcp_guidance = _openchronicle_mcp_guidance(project_summary, candidate, missing_chronicle=missing_chronicle)

    return {
        "status": "ok",
        "contract_name": CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME,
        "write_mode": "read_only",
        "draft_available": True,
        "project": project_summary,
        "article_brief": {
            "title_candidate": project["title"],
            "core_question": project["core_question"],
            "target_reader": project["target_reader"],
            "reader_pain": project["reader_pain"],
            "core_judgement": project["core_judgement"],
            "writing_angle": project["writing_angle"],
        },
        "material_brief": {
            "evidence_refs": [item for item in evidence if item["evidence_role"] in {"trigger", "support"}],
            "counterpoints": list(candidate.get("counterpoints") or []),
            "duplicate_risk": dict(candidate.get("duplicate_risk") or {}),
        },
        "chronicle_brief": {
            "chronicle_refs": chronicle_refs,
            "fresh_cases": list(candidate.get("fresh_cases") or []),
            "realness_state": "usable_with_limits" if missing_chronicle else "grounded",
        },
        "openchronicle_mcp_guidance": openchronicle_mcp_guidance,
        "style_constraints": [
            "写给 示例账号 长文渠道头条读者。",
            "标题必须是判断句，不写空泛口号。",
            "正文优先解释一个具体问题，不做材料堆砌。",
        ],
        "draft_workflow": [
            "先用 core_question 锁定文章问题。",
            "用 evidence_refs 写外部变化和长期判断。",
            "缺少 OpenChronicle 一手案例时，Hermes 应先调用 OpenChronicle MCP 检索近期工作现场；查不到时只能写观察。",
            "有 OpenChronicle 案例时再转成现场故事；没有时只写观察。",
            "输出 title、body、self_review、revision_notes、quality_flags。",
        ],
        "self_review_checklist": [
            "是否回答了 core_question",
            "是否明确 target_reader 和 reader_pain",
            "是否引用至少两条证据",
            "是否处理 counterpoints",
            "是否避免伪造亲历案例",
        ],
        "must_not_do": must_not_do,
        "quality_bar": {
            "minimum_state": project["quality_state"],
            "requires_core_question": True,
            "requires_target_reader": True,
            "requires_two_evidence_refs": True,
            "requires_counterpoint": True,
            "requires_no_fake_first_person_case": True,
            "openchronicle_mcp_required_for_personal_case": missing_chronicle,
        },
        "response_guidance": {
            "normal_flow": "基于本 context 起草；展示草稿并等用户确认后，才调用 content_headline_draft_record 保存。",
            "draft_record_boundary": "content_headline_draft_record 是 append-only 写入，必须带 request_id、created_by、reason 和用户确认。",
        },
    }


def record_content_headline_draft(
    db_path: str,
    *,
    request_id: str,
    project_id: str,
    title: str,
    body: str,
    self_review: dict[str, Any],
    revision_notes: str,
    created_by: str,
    reason: str,
    quality_override_reason: str = "",
) -> dict[str, Any]:
    request_id = str(request_id or "").strip()
    project_id = str(project_id or "").strip()
    created_by = str(created_by or "").strip()
    reason = str(reason or "").strip()
    if not request_id:
        return _invalid("request_id_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)
    if not project_id:
        return _invalid("project_id_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)
    if not str(body or "").strip():
        return _invalid("body_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)
    if not created_by:
        return _invalid("created_by_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)
    if not reason:
        return _invalid("reason_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)
    if not isinstance(self_review, dict) or not self_review:
        return _invalid("self_review_required", contract_name=CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME)

    init_content_workspace_tables(db_path)
    normalized_quality_override_reason = str(quality_override_reason or "").strip()
    self_review_payload = dict(self_review)
    if normalized_quality_override_reason:
        self_review_payload["content_workspace_quality_gate"] = {
            "draft_quality_state": "risk_override",
            "quality_override_reason": normalized_quality_override_reason,
            "requires_review": True,
        }
    draft_payload = {
        "project_id": project_id,
        "title": str(title or "").strip(),
        "body": str(body or "").strip(),
        "self_review": self_review_payload,
        "revision_notes": str(revision_notes or ""),
        "created_by": created_by,
        "quality_override_reason": normalized_quality_override_reason,
    }
    fingerprint = _fingerprint(draft_payload)
    draft_id = f"chd_{_short_hash(request_id)}"
    now = _now()
    with sqlite3.connect(db_path) as conn:
        project_row = conn.execute(
            """
            SELECT status, quality_state, selected_from_signal_json
            FROM content_headline_projects
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()
        if not project_row:
            return {"status": "not_found", "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME, "project_id": project_id}
        existing = conn.execute(
            "SELECT draft_id, draft_fingerprint, version FROM content_headline_drafts WHERE draft_id = ?",
            (draft_id,),
        ).fetchone()
        if existing:
            if str(existing[1]) != fingerprint:
                return {
                    "status": "conflict",
                    "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
                    "reason": "request_id_conflict",
                    "draft_id": str(existing[0]),
                    "existing_draft_fingerprint": str(existing[1]),
                    "draft_fingerprint": fingerprint,
                }
            return {
                "status": "ok",
                "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
                "idempotent_replay": True,
                "project_id": project_id,
                "draft_id": str(existing[0]),
                "version": int(existing[2]),
                "draft_quality_state": "risk_override" if normalized_quality_override_reason else "ready_to_review",
                "quality_override_reason": normalized_quality_override_reason,
                "receipt": _draft_receipt(
                    project_id=project_id,
                    draft_id=str(existing[0]),
                    request_id=request_id,
                    version=int(existing[2]),
                    actor=created_by,
                    reason=reason,
                    created_at=now,
                    draft_quality_state="risk_override" if normalized_quality_override_reason else "ready_to_review",
                    quality_override_reason=normalized_quality_override_reason,
                ),
            }
        gate_block = _draft_record_quality_gate(
            project_status=str(project_row[0] or ""),
            quality_state=str(project_row[1] or ""),
            candidate=_json_loads(str(project_row[2] or "{}"), {}),
        )
        if gate_block and not normalized_quality_override_reason:
            return {
                "status": "blocked",
                "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
                "reason": gate_block["reason"],
                "quality_gate": gate_block,
                "draft_recorded": False,
                "project_id": project_id,
                "draft_id": "",
                "next_suggested_action": gate_block["next_suggested_action"],
                "receipt": {},
            }
        version = int(
            conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM content_headline_drafts WHERE project_id = ?",
                (project_id,),
            ).fetchone()[0]
        )
        conn.execute(
            """
            INSERT INTO content_headline_drafts (
                draft_id, project_id, version, title, body, self_review_json,
                revision_notes, draft_fingerprint, created_by, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_id,
                project_id,
                version,
                str(title or "").strip(),
                str(body or "").strip(),
                _json_dumps(self_review_payload),
                str(revision_notes or ""),
                fingerprint,
                created_by,
                now,
            ),
        )
        conn.execute(
            "UPDATE content_headline_projects SET status = 'drafted', updated_at = ? WHERE project_id = ?",
            (now, project_id),
        )

    return {
        "status": "ok",
        "contract_name": CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME,
        "idempotent_replay": False,
        "project_id": project_id,
        "draft_id": draft_id,
        "version": version,
        "draft_quality_state": "risk_override" if normalized_quality_override_reason else "ready_to_review",
        "quality_override_reason": normalized_quality_override_reason,
        "receipt": _draft_receipt(
            project_id=project_id,
            draft_id=draft_id,
            request_id=request_id,
            version=version,
            actor=created_by,
            reason=reason,
            created_at=now,
            draft_quality_state="risk_override" if normalized_quality_override_reason else "ready_to_review",
            quality_override_reason=normalized_quality_override_reason,
        ),
    }


def _load_source_signals(db_path: str, *, focus_hint: str) -> dict[str, list[dict[str, Any]]]:
    signals: dict[str, list[dict[str, Any]]] = {
        "hotlist": [],
        "world_intelligence": [],
        "knowledge": [],
        "openchronicle": [],
        "content_history": [],
    }
    path = Path(db_path)
    if not path.exists():
        return signals
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        signals["hotlist"] = _read_hotlist_signals(conn)
        signals["world_intelligence"] = _read_world_intel_signals(conn)
        signals["knowledge"] = _read_knowledge_signals(conn)
        signals["openchronicle"] = _read_openchronicle_signals(conn)
        signals["content_history"] = _read_content_history_signals(conn)
    if focus_hint:
        for key, rows in signals.items():
            signals[key] = _focus_sort(rows, focus_hint)
    return signals


def _read_hotlist_signals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _conn_has_table(conn, "frontdoor_hotlist_items"):
        return []
    columns = _columns(conn, "frontdoor_hotlist_items")
    title_col = _first_column(columns, ("title", "title_original", "headline"))
    if not title_col:
        return []
    select_cols = _select_exprs(
        columns,
        id=("source_item_id", "id"),
        title=(title_col,),
        summary=("snippet", "snippet_original", "summary", "description"),
        url=("url",),
        source=("publisher", "platform_title", "platform"),
        sort=("fetched_at", "published_at", "created_at"),
    )
    return _read_signal_rows(
        conn,
        table="frontdoor_hotlist_items",
        select_cols=select_cols,
        source_type="hotlist",
        role="trigger",
        limit=12,
        order_col=_first_column(columns, ("fetched_at", "published_at", "created_at", "rank")),
    )


def _read_world_intel_signals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _conn_has_table(conn, "world_intel_events"):
        return []
    columns = _columns(conn, "world_intel_events")
    title_col = _first_column(columns, ("title_cn", "title", "title_original"))
    if not title_col:
        return []
    select_cols = _select_exprs(
        columns,
        id=("event_id", "id"),
        title=(title_col,),
        summary=("summary_cn", "summary", "why_included", "localized_summary"),
        url=("url",),
        source=("main_category", "primary_geo", "importance_judgement"),
        sort=("window_end", "last_seen_at", "created_at"),
    )
    return _read_signal_rows(
        conn,
        table="world_intel_events",
        select_cols=select_cols,
        source_type="world_intelligence",
        role="support",
        limit=12,
        order_col=_first_column(columns, ("window_end", "last_seen_at", "created_at")),
    )


def _read_knowledge_signals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _conn_has_table(conn, "knowledge_objects"):
        return []
    columns = _columns(conn, "knowledge_objects")
    title_col = _first_column(columns, ("title", "canonical_title", "name"))
    if not title_col:
        return []
    select_cols = _select_exprs(
        columns,
        id=("id", "object_id"),
        title=(title_col,),
        summary=("summary", "canonical_text", "description"),
        url=("url", "source_url"),
        source=("object_type", "type"),
        sort=("updated_at", "created_at"),
    )
    return _read_signal_rows(
        conn,
        table="knowledge_objects",
        select_cols=select_cols,
        source_type="knowledge",
        role="support",
        limit=12,
        order_col=_first_column(columns, ("updated_at", "created_at")),
    )


def _read_openchronicle_signals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    read_model_rows = _read_openchronicle_recent_work_cases(conn, limit=10, since_days=30)
    if read_model_rows:
        return [
            {
                "source_type": "openchronicle",
                "source_id": row["entry_id"],
                "title": row["title"],
                "summary": f"{row['summary']} 写作价值：{row['writing_value']}".strip(),
                "url": row["ref_url"],
                "source_label": row["project"],
                "sort_value": row["timestamp"],
                "evidence_role": "example",
                "confidence": "high",
                "case_type": row["case_type"],
                "writing_value": row["writing_value"],
            }
            for row in read_model_rows
        ]
    for table in ("openchronicle_entries", "openchronicle_events", "openchronicle_memories"):
        if not _conn_has_table(conn, table):
            continue
        columns = _columns(conn, table)
        title_col = _first_column(columns, ("title", "headline", "summary"))
        id_col = _first_column(columns, ("entry_id", "id", "memory_id", "event_id"))
        if not title_col or not id_col:
            continue
        select_cols = _select_exprs(
            columns,
            id=(id_col,),
            title=(title_col,),
            summary=("summary", "content", "visible_text", "description"),
            url=("url",),
            source=("app_name", "project", "source"),
            sort=("captured_at", "created_at", "timestamp"),
        )
        rows = _read_signal_rows(
            conn,
            table=table,
            select_cols=select_cols,
            source_type="openchronicle",
            role="example",
            limit=10,
            order_col=_first_column(columns, ("captured_at", "created_at", "timestamp")),
        )
        for row in rows:
            row["url"] = f"openchronicle://entry/{row['source_id']}"
        return rows
    return []


def _read_openchronicle_recent_work_cases(conn: sqlite3.Connection, *, limit: int, since_days: int) -> list[dict[str, str]]:
    if not _conn_has_table(conn, "openchronicle_recent_work_cases"):
        return []
    columns = _columns(conn, "openchronicle_recent_work_cases")
    required = {"entry_id", "title", "summary", "timestamp", "case_type", "writing_value"}
    if not required <= columns:
        return []
    since = datetime.now(UTC).replace(microsecond=0)
    since_threshold = since.timestamp() - max(1, int(since_days)) * 86400
    rows = conn.execute(
        """
        SELECT entry_id, title, summary,
               COALESCE(project, '') AS project,
               timestamp,
               COALESCE(ref_url, '') AS ref_url,
               case_type,
               writing_value
        FROM openchronicle_recent_work_cases
        WHERE TRIM(COALESCE(title, '')) != ''
          AND TRIM(COALESCE(summary, '')) != ''
          AND TRIM(COALESCE(writing_value, '')) != ''
        ORDER BY timestamp DESC
        LIMIT ?
        """,
        (max(1, min(50, int(limit) * 3)),),
    ).fetchall()
    cases: list[dict[str, str]] = []
    for row in rows:
        item = _row_to_dict(row)
        timestamp = _clean_text(item.get("timestamp"))
        parsed = _parse_iso_timestamp(timestamp)
        if parsed is not None and parsed.timestamp() < since_threshold:
            continue
        entry_id = _clean_text(item.get("entry_id"))
        if not entry_id:
            continue
        ref_url = _clean_text(item.get("ref_url")) or f"openchronicle://entry/{entry_id}"
        cases.append(
            {
                "entry_id": entry_id,
                "title": _clean_text(item.get("title")),
                "summary": _clean_text(item.get("summary")),
                "project": _clean_text(item.get("project")),
                "timestamp": timestamp,
                "ref_url": ref_url,
                "case_type": _clean_text(item.get("case_type")),
                "writing_value": _clean_text(item.get("writing_value")),
            }
        )
        if len(cases) >= limit:
            break
    return cases


def _read_content_history_signals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if _conn_has_table(conn, "content_history"):
        columns = _columns(conn, "content_history")
        title_col = _first_column(columns, ("title", "headline"))
        if title_col:
            rows.extend(
                _read_signal_rows(
                    conn,
                    table="content_history",
                    select_cols=_select_exprs(
                        columns,
                        id=("content_id", "id"),
                        title=(title_col,),
                        summary=("summary", "body", "description"),
                        url=("url",),
                        source=("channel", "account_id"),
                        sort=("published_at", "created_at"),
                    ),
                    source_type="content_history",
                    role="counterpoint",
                    limit=20,
                    order_col=_first_column(columns, ("published_at", "created_at")),
                )
            )
    if _conn_has_table(conn, "content_headline_projects"):
        rows.extend(_read_content_headline_project_history(conn))
    return rows


def _read_content_headline_project_history(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    columns = _columns(conn, "content_headline_projects")
    required = {"project_id", "title", "core_judgement", "writing_angle", "status", "created_at"}
    if not required <= columns:
        return []
    db_rows = conn.execute(
        """
        SELECT project_id, title, core_judgement, writing_angle, account_id, created_at
        FROM content_headline_projects
        WHERE status = 'drafted'
        ORDER BY created_at DESC
        LIMIT 30
        """
    ).fetchall()
    history: list[dict[str, Any]] = []
    for row in db_rows:
        item = _row_to_dict(row)
        history.append(
            {
                "source_type": "content_history",
                "source_id": str(item.get("project_id") or ""),
                "title": _clean_text(item.get("title")),
                "summary": _clean_text(item.get("core_judgement")),
                "url": f"content-workspace://project/{item.get('project_id')}",
                "source_label": _clean_text(item.get("account_id")),
                "sort_value": _clean_text(item.get("created_at")),
                "evidence_role": "counterpoint",
                "confidence": "high",
                "core_judgement": _clean_text(item.get("core_judgement")),
                "writing_angle": _clean_text(item.get("writing_angle")),
            }
        )
    return history


def _read_signal_rows(
    conn: sqlite3.Connection,
    *,
    table: str,
    select_cols: dict[str, str],
    source_type: str,
    role: str,
    limit: int,
    order_col: str | None,
) -> list[dict[str, Any]]:
    order_sql = f"ORDER BY {order_col} DESC" if order_col else ""
    sql = (
        "SELECT "
        f"{select_cols['id']} AS source_id, {select_cols['title']} AS title, "
        f"{select_cols['summary']} AS summary, {select_cols['url']} AS url, "
        f"{select_cols['source']} AS source_label, {select_cols['sort']} AS sort_value "
        f"FROM {table} WHERE TRIM(COALESCE({select_cols['title']}, '')) != '' {order_sql} LIMIT ?"
    )
    rows = conn.execute(sql, (int(limit),)).fetchall()
    signals: list[dict[str, Any]] = []
    for row in rows:
        item = _row_to_dict(row)
        source_id = str(item.get("source_id") or "").strip()
        title = _clean_text(item.get("title"))
        if not source_id:
            source_id = _short_hash(source_type + ":" + title)
        signals.append(
            {
                "source_type": source_type,
                "source_id": source_id,
                "title": title,
                "summary": _clean_text(item.get("summary")),
                "url": _clean_text(item.get("url")) or f"{source_type}://entry/{source_id}",
                "source_label": _clean_text(item.get("source_label")),
                "sort_value": _clean_text(item.get("sort_value")),
                "evidence_role": role,
                "confidence": "high" if source_type in {"knowledge", "openchronicle"} else "medium",
            }
        )
    return signals


def _candidate_seed_signals(signals: dict[str, list[dict[str, Any]]], limit: int, *, focus_hint: str) -> list[dict[str, Any]]:
    source_rows = signals
    if focus_hint:
        focused = {
            key: [row for row in rows if _matches_focus(row, focus_hint)]
            for key, rows in signals.items()
            if key != "content_history"
        }
        if any(focused.values()):
            source_rows = {**signals, **focused}
    seeds = source_rows["hotlist"][:2] + source_rows["world_intelligence"][:2] + source_rows["knowledge"][:1] + source_rows["openchronicle"][:1]
    if not seeds:
        seeds = [
            {
                "source_type": "manual",
                "source_id": "manual-empty-sources",
                "title": "最近的 AI 工作流变化还需要补充材料",
                "summary": "当前数据库缺少热点、情报、知识和 OpenChronicle 材料。",
                "url": "manual://content-workspace/empty",
                "evidence_role": "trigger",
                "confidence": "low",
            }
        ]
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for seed in seeds:
        key = _normalized_similarity_key(str(seed.get("title") or ""))
        if key and key in seen:
            continue
        seen.add(key)
        deduped.append(seed)
    return deduped[:limit]


def _build_candidate(
    *,
    index: int,
    seed: dict[str, Any],
    signals: dict[str, list[dict[str, Any]]],
    focus_hint: str,
) -> dict[str, Any]:
    title = _candidate_title(seed, focus_hint)
    evidence_refs = _candidate_evidence(seed, signals)
    chronicle_refs = [_evidence_ref(item, role="example") for item in signals["openchronicle"][:2]]
    fresh_cases = [
        {
            "source_type": "openchronicle",
            "source_id": item["source_id"],
            "title": item["title"],
            "case_summary": item["summary"] or item["title"],
            "url": item["url"],
        }
        for item in signals["openchronicle"][:2]
    ]
    counterpoints = _candidate_counterpoints(signals)
    focus = str(focus_hint or "AI 工具和普通创作者").strip()
    core_question = f"{focus}读者现在该如何判断：{_plain_topic(seed)}？"
    target_reader = "正在使用 AI 工具做内容、研究或个人项目的普通创作者"
    reader_pain = "他们看到很多工具和案例，但不知道哪些变化真的值得投入，哪些只是热闹。"
    core_judgement = f"{_plain_topic(seed)}的关键不在于追热点，而在于把问题、证据和个人现场先固定下来。"
    writing_angle = "从一个近期信号切入，解释它背后的判断标准，再用知识层证据和 OpenChronicle 现场案例落到普通人的行动选择。"
    duplicate_risk = _duplicate_risk(
        title,
        signals["content_history"],
        core_judgement=core_judgement,
        writing_angle=writing_angle,
    )
    quality_flags = _quality_flags(
        evidence_refs,
        chronicle_refs,
        counterpoints,
        duplicate_risk,
        core_question=core_question,
        target_reader=target_reader,
        reader_pain=reader_pain,
        core_judgement=core_judgement,
        writing_angle=writing_angle,
    )
    score = _candidate_score(
        evidence_refs,
        chronicle_refs,
        counterpoints,
        duplicate_risk,
        quality_flags,
        core_question=core_question,
        target_reader=target_reader,
        reader_pain=reader_pain,
    )
    return {
        "candidate_id": f"cwh_{_short_hash(title + ':' + str(index))}",
        "title": title,
        "core_question": core_question,
        "target_reader": target_reader,
        "reader_pain": reader_pain,
        "core_judgement": core_judgement,
        "why_now": _why_now(seed, signals),
        "writing_angle": writing_angle,
        "evidence_refs": evidence_refs,
        "chronicle_refs": chronicle_refs,
        "fresh_cases": fresh_cases,
        "counterpoints": counterpoints,
        "duplicate_risk": duplicate_risk,
        "quality_flags": quality_flags,
        "score": score,
    }


def _candidate_evidence(seed: dict[str, Any], signals: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    ordered: list[dict[str, Any]] = [seed]
    ordered.extend(signals["hotlist"][:3])
    ordered.extend(signals["world_intelligence"][:3])
    ordered.extend(signals["knowledge"][:3])
    refs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in ordered:
        source_type = str(item.get("source_type") or "")
        source_id = str(item.get("source_id") or "")
        if source_type == "openchronicle":
            continue
        key = (source_type, source_id)
        if key in seen:
            continue
        seen.add(key)
        role = "trigger" if source_type == "hotlist" else "support"
        refs.append(_evidence_ref(item, role=role))
        if len(refs) >= 5:
            break
    return refs


def _project_evidence(candidate: dict[str, Any]) -> list[dict[str, str]]:
    rows_by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    for ref in list(candidate.get("evidence_refs") or []):
        normalized = _normalize_evidence_ref(ref, fallback_role=str(ref.get("evidence_role") or "support"))
        rows_by_key[(normalized["source_type"], normalized["source_id"], normalized["evidence_role"])] = normalized
    for ref in list(candidate.get("chronicle_refs") or []):
        normalized = _normalize_evidence_ref(ref, fallback_role="example")
        rows_by_key[(normalized["source_type"], normalized["source_id"], normalized["evidence_role"])] = normalized
    for ref in list(candidate.get("fresh_cases") or []):
        normalized = _normalize_evidence_ref(ref, fallback_role="example")
        normalized["summary"] = str(ref.get("case_summary") or normalized["summary"])
        rows_by_key[(normalized["source_type"], normalized["source_id"], normalized["evidence_role"])] = normalized
    return list(rows_by_key.values())


def _normalize_evidence_ref(ref: dict[str, Any], *, fallback_role: str) -> dict[str, str]:
    source_type = str(ref.get("source_type") or "manual").strip()
    if source_type not in SOURCE_TYPES:
        source_type = "manual"
    source_id = str(ref.get("source_id") or ref.get("id") or _short_hash(_json_dumps(ref))).strip()
    url = str(ref.get("url") or "").strip()
    if not url:
        url = f"{source_type}://entry/{source_id}"
    role = str(ref.get("evidence_role") or fallback_role or "support").strip()
    if role not in EVIDENCE_ROLES:
        role = "support"
    confidence = str(ref.get("confidence") or "medium").strip()
    if confidence not in CONFIDENCE_LEVELS:
        confidence = "medium"
    return {
        "source_type": source_type,
        "source_id": source_id,
        "title": _clean_text(ref.get("title")) or source_id,
        "url": url,
        "summary": _clean_text(ref.get("summary") or ref.get("case_summary")) or _clean_text(ref.get("title")) or source_id,
        "evidence_role": role,
        "confidence": confidence,
    }


def _evidence_ref(item: dict[str, Any], *, role: str) -> dict[str, str]:
    return {
        "source_type": str(item.get("source_type") or "manual"),
        "source_id": str(item.get("source_id") or ""),
        "title": _clean_text(item.get("title")),
        "url": _clean_text(item.get("url")),
        "summary": _clean_text(item.get("summary")) or _clean_text(item.get("title")),
        "evidence_role": role,
        "confidence": str(item.get("confidence") or "medium"),
    }


def _candidate_counterpoints(signals: dict[str, list[dict[str, Any]]]) -> list[dict[str, str]]:
    counterpoints = [
        {
            "source_type": "manual",
            "source_id": "content-workspace-default-counterpoint",
            "title": "反面风险：热点不等于值得写",
            "summary": "如果缺少读者痛点、证据链和反面讨论，这个题容易写成泛泛观点综述。",
            "url": "manual://content-workspace/default-counterpoint",
            "evidence_role": "counterpoint",
            "confidence": "medium",
        }
    ]
    for item in signals["knowledge"][:1]:
        counterpoints.append(
            {
                "source_type": "knowledge",
                "source_id": item["source_id"],
                "title": f"反面校验：{item['title']}",
                "summary": item["summary"] or "用知识层材料检查这个选题是否过度简化。",
                "url": item["url"],
                "evidence_role": "counterpoint",
                "confidence": "medium",
            }
        )
    return counterpoints[:2]


def _candidate_quality_state(candidate: dict[str, Any]) -> str:
    missing = _candidate_missing_requirements(candidate)
    if missing:
        return "needs_research"
    if not list(candidate.get("chronicle_refs") or []) and not list(candidate.get("fresh_cases") or []):
        return "usable_with_limits"
    return "ready_to_draft"


def _candidate_missing_requirements(candidate: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for key in ("core_question", "target_reader", "reader_pain", "core_judgement", "writing_angle"):
        if not str(candidate.get(key) or "").strip():
            missing.append(key)
    if len(list(candidate.get("evidence_refs") or [])) < 2:
        missing.append("evidence_refs")
    if not list(candidate.get("counterpoints") or []):
        missing.append("counterpoints")
    duplicate = dict(candidate.get("duplicate_risk") or {})
    if duplicate.get("level") == "high":
        missing.append("duplicate_risk")
    return missing


def _draft_record_quality_gate(*, project_status: str, quality_state: str, candidate: dict[str, Any]) -> dict[str, Any]:
    duplicate_risk = dict(candidate.get("duplicate_risk") or {})
    if str(duplicate_risk.get("level") or "").strip().lower() == "high":
        return {
            "status": "blocked",
            "reason": "duplicate_risk_high",
            "draft_recorded": False,
            "next_suggested_action": "draft_context",
        }
    if str(project_status or "").strip() == "needs_research" or str(quality_state or "").strip() == "needs_research":
        return {
            "status": "blocked",
            "reason": "needs_research",
            "draft_recorded": False,
            "next_suggested_action": "enrich_research",
        }
    if str(project_status or "").strip() not in {"ready_to_draft", "drafted"}:
        return {
            "status": "blocked",
            "reason": "quality_gate_blocked",
            "draft_recorded": False,
            "next_suggested_action": "draft_context",
        }
    return {}


def _draft_context_missing_requirements(project: dict[str, Any], candidate: dict[str, Any], evidence: list[dict[str, Any]]) -> list[str]:
    missing: list[str] = []
    for key in ("core_question", "target_reader", "reader_pain", "core_judgement", "writing_angle"):
        if not str(project.get(key) or "").strip():
            missing.append(key)
    non_chronicle_evidence = [row for row in evidence if row["source_type"] != "openchronicle" and row["evidence_role"] in {"trigger", "support"}]
    if len(non_chronicle_evidence) < 2:
        missing.append("evidence_refs")
    if not list(candidate.get("counterpoints") or []):
        missing.append("counterpoints")
    duplicate = dict(candidate.get("duplicate_risk") or {})
    if duplicate.get("level") == "high":
        missing.append("duplicate_risk")
    return missing


def _quality_flags(
    evidence_refs: list[dict[str, str]],
    chronicle_refs: list[dict[str, str]],
    counterpoints: list[dict[str, str]],
    duplicate_risk: dict[str, Any],
    *,
    core_question: str,
    target_reader: str,
    reader_pain: str,
    core_judgement: str,
    writing_angle: str,
) -> list[str]:
    flags: list[str] = []
    for key, value in (
        ("missing_core_question", core_question),
        ("missing_target_reader", target_reader),
        ("missing_reader_pain", reader_pain),
        ("missing_core_judgement", core_judgement),
        ("missing_writing_angle", writing_angle),
    ):
        if not str(value or "").strip():
            flags.append(key)
    if len(evidence_refs) < 2:
        flags.append("needs_research")
    if not chronicle_refs:
        flags.append("missing_chronicle_case")
    if not counterpoints:
        flags.append("missing_counterpoint")
    if duplicate_risk.get("level") == "high":
        flags.append("duplicate_risk_high")
    return flags


def _candidate_score(
    evidence_refs: list[dict[str, str]],
    chronicle_refs: list[dict[str, str]],
    counterpoints: list[dict[str, str]],
    duplicate_risk: dict[str, Any],
    quality_flags: list[str],
    *,
    core_question: str,
    target_reader: str,
    reader_pain: str,
) -> float:
    score = 35.0
    if str(core_question or "").strip():
        score += 12
    if str(target_reader or "").strip():
        score += 8
    if str(reader_pain or "").strip():
        score += 8
    score += min(len(evidence_refs), 5) * 9
    score += min(len(chronicle_refs), 2) * 12
    score += min(len(counterpoints), 2) * 7
    if duplicate_risk.get("level") == "medium":
        score -= 14
    if duplicate_risk.get("level") == "high":
        score -= 40
    score -= len([flag for flag in quality_flags if flag != "missing_chronicle_case"]) * 12
    if "missing_chronicle_case" in quality_flags:
        score -= 18
        score = min(score, 82.0)
    if "needs_research" in quality_flags:
        score = min(score, 55.0)
    return round(max(0.0, min(100.0, score)), 2)


def _duplicate_risk(
    title: str,
    history: list[dict[str, Any]],
    *,
    core_judgement: str = "",
    writing_angle: str = "",
) -> dict[str, Any]:
    current_fields = {
        "title": title,
        "core_judgement": core_judgement,
        "writing_angle": writing_angle,
    }
    best: tuple[float, dict[str, Any] | None, list[str]] = (0.0, None, [])
    for item in history:
        matched_fields: list[str] = []
        field_scores: list[float] = []
        for field, current_value in current_fields.items():
            previous_value = str(item.get(field) or "")
            if field == "core_judgement" and not previous_value:
                previous_value = str(item.get("summary") or "")
            score = _similarity_score(str(current_value or ""), str(previous_value or ""))
            if score >= 0.25:
                field_scores.append(score)
                matched_fields.append(field)
        if not field_scores:
            continue
        weighted = max(field_scores)
        if "core_judgement" in matched_fields:
            weighted = max(weighted, 0.55)
        if "writing_angle" in matched_fields and _similarity_score(writing_angle, str(item.get("writing_angle") or "")) >= 0.45:
            weighted = max(weighted, 0.5)
        if weighted > best[0]:
            best = (weighted, item, matched_fields)
    level = "low"
    if best[0] >= 0.45:
        level = "high"
    elif best[0] >= 0.25:
        level = "medium"
    nearest = best[1] or {}
    return {
        "level": level,
        "score": round(best[0], 3),
        "nearest_title": str(nearest.get("title") or ""),
        "nearest_source_id": str(nearest.get("source_id") or ""),
        "matched_fields": best[2],
        "reason": _duplicate_reason(level, best[2]),
        "alternative_angles": _alternative_angles(title, core_judgement, writing_angle),
    }


def _similarity_score(left: str, right: str) -> float:
    left_tokens = set(_tokens(left))
    right_tokens = set(_tokens(right))
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / max(1, len(left_tokens | right_tokens))


def _duplicate_reason(level: str, matched_fields: list[str]) -> str:
    if level == "low":
        return "未发现与历史稿的明显近似重复。"
    fields = "、".join(matched_fields) or "标题"
    if level == "high":
        return f"与历史稿的{fields}高度接近，继续写会重复表达，应先换切口或补新证据。"
    return f"与历史稿的{fields}有部分重叠，写作时需要明确新角度。"


def _alternative_angles(title: str, core_judgement: str, writing_angle: str) -> list[str]:
    topic = _plain_topic({"title": title})
    suggestions = [
        f"把问题从“{topic}是否重要”换成“普通创作者如何判断投入成本”。",
        "只写最近一次 OpenChronicle 工作现场里的具体决策，不重复旧稿的大判断。",
        "把核心判断改成反例复盘：什么情况下这个方法不成立。",
    ]
    if core_judgement and writing_angle:
        suggestions.append("沿用旧判断时必须新增不同读者、不同场景或新的反面证据。")
    return suggestions[:3]


def _candidate_title(seed: dict[str, Any], focus_hint: str) -> str:
    topic = _plain_topic(seed)
    if focus_hint:
        return f"{focus_hint}真正该写的不是工具，而是{topic}"
    return f"{topic}背后的真正问题"


def _plain_topic(seed: dict[str, Any]) -> str:
    title = str(seed.get("title") or "这个变化").strip()
    title = re.sub(r"\s+", " ", title)
    return title[:48]


def _why_now(seed: dict[str, Any], signals: dict[str, list[dict[str, Any]]]) -> str:
    parts = []
    if seed.get("source_type") == "hotlist":
        parts.append("热点层已经出现即时讨论。")
    if signals["world_intelligence"]:
        parts.append("情报层有外部事件变化可支撑判断。")
    if signals["knowledge"]:
        parts.append("知识层已有可复用观点和背景。")
    if signals["openchronicle"]:
        parts.append("OpenChronicle 有近期工作现场可转成真实案例。")
    return "".join(parts) or "当前材料不足，只适合作为待研究选题。"


def _project_next_actions(project_status: str, quality_state: str) -> list[str]:
    if project_status == "needs_research":
        return ["补充至少两条证据", "补一条反面风险", "再调用 content_headline_draft_context 检查是否可写"]
    if quality_state == "usable_with_limits":
        return [
            "先调用 OpenChronicle MCP 检索近期工作案例，并按 fresh_cases/chronicle_refs 口径补齐候选或重建项目",
            "调用 content_headline_draft_context",
            "查不到一手案例时只能写观察判断，不得伪造亲历",
        ]
    return ["调用 content_headline_draft_context", "交给 ai-butaidong-headline skill 生成母稿", "调用 content_headline_draft_record 保存版本"]


def _openchronicle_mcp_guidance(project: dict[str, Any], candidate: dict[str, Any], *, missing_chronicle: bool) -> dict[str, Any]:
    search_text = " ".join(
        part
        for part in (
            str(project.get("core_question") or ""),
            str(project.get("core_judgement") or ""),
            str(project.get("writing_angle") or ""),
            str(candidate.get("title") or project.get("title") or ""),
        )
        if part
    )
    return {
        "should_search": bool(missing_chronicle),
        "reason": "missing_openchronicle_case" if missing_chronicle else "openchronicle_case_present",
        "owner": "hermes_skill_workflow",
        "suggested_tools": ["recent_activity", "search", "search_captures", "read_recent_capture"],
        "search_queries": _openchronicle_search_queries(project, candidate, search_text),
        "case_contract": {
            "chronicle_refs": ["source_type", "source_id", "title", "url", "summary", "evidence_role", "confidence"],
            "fresh_cases": ["source_type", "source_id", "title", "case_summary", "url", "case_type", "writing_value"],
        },
        "fallback_if_empty": "只能写成观察/判断，不得冒充第一人称亲历或工作现场。",
    }


def _openchronicle_search_queries(project: dict[str, Any], candidate: dict[str, Any], search_text: str) -> list[str]:
    values = [
        str(project.get("core_question") or ""),
        str(project.get("core_judgement") or ""),
        str(candidate.get("title") or project.get("title") or ""),
        search_text,
    ]
    queries: list[str] = []
    for value in values:
        tokens = _tokens(value)
        if not tokens:
            continue
        query = " ".join(tokens[:8])
        if query and query not in queries:
            queries.append(query)
    return queries[:3]


def _project_receipt(*, project_id: str, request_id: str, reason: str, actor: str, created_at: str) -> dict[str, Any]:
    return {
        "receipt_id": f"cwpr_{_short_hash(request_id + ':' + project_id)}",
        "request_id": request_id,
        "project_id": project_id,
        "action": "content_headline_project_create",
        "risk_level": "L1",
        "actor": actor,
        "reason": str(reason or ""),
        "created_at": created_at,
    }


def _draft_receipt(
    *,
    project_id: str,
    draft_id: str,
    request_id: str,
    version: int,
    actor: str,
    reason: str,
    created_at: str,
    draft_quality_state: str = "ready_to_review",
    quality_override_reason: str = "",
) -> dict[str, Any]:
    receipt = {
        "receipt_id": f"cwdr_{_short_hash(request_id + ':' + draft_id)}",
        "request_id": request_id,
        "project_id": project_id,
        "draft_id": draft_id,
        "version": version,
        "action": "content_headline_draft_record",
        "risk_level": "L1",
        "actor": actor,
        "reason": str(reason or ""),
        "created_at": created_at,
        "draft_quality_state": draft_quality_state,
    }
    if str(quality_override_reason or "").strip():
        receipt["quality_override_reason"] = str(quality_override_reason or "").strip()
    return receipt


def _db_has_table(db_path: str, table: str) -> bool:
    path = Path(db_path)
    if not path.exists():
        return False
    with sqlite3.connect(db_path) as conn:
        return _conn_has_table(conn, table)


def _conn_has_table(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1", (table,)).fetchone() is not None


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _first_column(columns: set[str], candidates: Iterable[str]) -> str | None:
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def _select_exprs(
    columns: set[str],
    *,
    id: tuple[str, ...],
    title: tuple[str, ...],
    summary: tuple[str, ...],
    url: tuple[str, ...],
    source: tuple[str, ...],
    sort: tuple[str, ...],
) -> dict[str, str]:
    return {
        "id": _first_column(columns, id) or "''",
        "title": _first_column(columns, title) or "''",
        "summary": _first_column(columns, summary) or "''",
        "url": _first_column(columns, url) or "''",
        "source": _first_column(columns, source) or "''",
        "sort": _first_column(columns, sort) or "''",
    }


def _focus_sort(rows: list[dict[str, Any]], focus_hint: str) -> list[dict[str, Any]]:
    focus_tokens = set(_tokens(focus_hint))
    if not focus_tokens:
        return rows
    return sorted(
        rows,
        key=lambda row: len(focus_tokens & set(_tokens(str(row.get("title") or "") + " " + str(row.get("summary") or "")))),
        reverse=True,
    )


def _matches_focus(row: dict[str, Any], focus_hint: str) -> bool:
    focus_tokens = set(_tokens(focus_hint))
    if not focus_tokens:
        return True
    text = str(row.get("title") or "") + " " + str(row.get("summary") or "")
    row_tokens = set(_tokens(text))
    return bool(focus_tokens & row_tokens)


def _parse_iso_timestamp(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return {key: row[key] for key in row.keys()}
    return dict(row)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]{1,2}", text.lower())


def _normalized_similarity_key(text: str) -> str:
    return " ".join(_tokens(text)[:16])


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _required_text(payload: dict[str, Any], key: str) -> str:
    value = _clean_text(payload.get(key))
    return value or f"missing_{key}"


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _json_loads(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_json_dumps(value).encode("utf-8")).hexdigest()


def _short_hash(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _invalid(reason: str, *, contract_name: str) -> dict[str, Any]:
    return {"status": "invalid", "contract_name": contract_name, "reason": reason}


__all__ = [
    "CONTENT_HEADLINE_CANDIDATES_CONTRACT_NAME",
    "CONTENT_HEADLINE_DRAFT_CONTEXT_CONTRACT_NAME",
    "CONTENT_HEADLINE_DRAFT_RECORD_CONTRACT_NAME",
    "CONTENT_HEADLINE_PROJECT_CREATE_CONTRACT_NAME",
    "CONTENT_WORKSPACE_SCHEMA_NAME",
    "CONTENT_WORKSPACE_SCHEMA_VERSION",
    "OPENCHRONICLE_RECENT_WORK_CASES_CONTRACT_NAME",
    "build_content_headline_candidates",
    "build_content_headline_draft_context",
    "build_openchronicle_recent_work_cases",
    "create_content_headline_project",
    "init_content_workspace_tables",
    "record_content_headline_draft",
]
