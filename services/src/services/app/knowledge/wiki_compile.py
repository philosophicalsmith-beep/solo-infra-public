"""Knowledge Wiki 编译器。

职责：
- 从 knowledge-base 归档文档与 human raw 目录读取候选材料
- 用结构化 LLM 生成主题页编译计划与页面语义块
- 以稳定 Markdown 模板写入 human/knowledge-wiki/wiki/
- 执行基础 lint，暴露 orphan / broken link / 缺节标题等问题
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any
import uuid

from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from services.app.llm_runtime_config import resolve_llm_runtime
from services.app.openai_compat import build_openai_chat_kwargs, normalize_optional_bool
from services.sqlite_runtime import connect_sqlite


DEFAULT_KNOWLEDGE_BASE_DB_PATH = "~/.solo-infra/knowledge_base.db"
DEFAULT_SOURCE_TYPES = ("daily_briefing_archive",)
DEFAULT_MAX_SOURCE_BODY_CHARS = 2400
MAX_WIKI_SLUG_BYTES = 120
SLUG_RE = re.compile(r"[^a-z0-9\u3400-\u9fff\-]+")
WIKI_LINK_RE = re.compile(r"\[\[([a-z0-9\u3400-\u9fff][a-z0-9\u3400-\u9fff\-]*)\]\]")


def _open_readonly_knowledge_db(db_path: str | Path) -> sqlite3.Connection:
    return connect_sqlite(
        str(Path(db_path).expanduser()),
        row_factory=True,
        readonly=True,
        busy_timeout_ms=5000,
    )


@dataclass(frozen=True)
class _WorkspaceConfig:
    human_root: Path
    workspace_root: Path
    raw_dir: Path
    wiki_dir: Path
    outputs_dir: Path
    staging_dir: Path
    claude_path: Path
    index_path: Path
    kb_db_path: Path
    archive_documents_path: Path | None
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: float
    source_types: tuple[str, ...]


class KnowledgeSource(BaseModel):
    doc_id: str
    title: str
    source_type: str
    created_at: str
    url: str = ""
    tags: list[str] = Field(default_factory=list)
    summary: str = ""
    content: str = ""
    origin_path: str = ""


class TopicPagePlan(BaseModel):
    slug: str = Field(min_length=1)
    title: str = Field(min_length=1)
    why_update: str = Field(min_length=1)
    document_ids: list[str] = Field(default_factory=list)


class CompilePlan(BaseModel):
    pages: list[TopicPagePlan] = Field(default_factory=list)


class TopicPagePayload(BaseModel):
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    overview: str = Field(min_length=1)
    key_concepts: list[str] = Field(default_factory=list)
    core_claims: list[str] = Field(default_factory=list)
    evidence_chain: list[str] = Field(default_factory=list)
    counterpoints: list[str] = Field(default_factory=list)
    related_topics: list[str] = Field(default_factory=list)
    current_understanding: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    source_threads: list[str] = Field(default_factory=list)
    related_pages: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _LlmRuntime:
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: float


class RelatedKnowledgeItem(BaseModel):
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    summary: str = ""
    authority_level: str = ""
    status: str = ""


class EventDossierNarrative(BaseModel):
    overview: str = Field(min_length=1)
    current_status: list[str] = Field(default_factory=list)
    feedback_watchpoints: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class EventDossierPayload(BaseModel):
    knowledge_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    topic_slug: str = ""
    authority_level: str = ""
    confidence: str = ""
    status: str = ""
    overview: str = Field(min_length=1)
    canonical_text: str = ""
    current_status: list[str] = Field(default_factory=list)
    key_claims: list[RelatedKnowledgeItem] = Field(default_factory=list)
    operating_procedures: list[RelatedKnowledgeItem] = Field(default_factory=list)
    source_threads: list[str] = Field(default_factory=list)
    feedback_watchpoints: list[str] = Field(default_factory=list)
    feedback_ledger: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class TopicChronicleDateSection(BaseModel):
    date: str = Field(min_length=1)
    items: list[str] = Field(default_factory=list)


class TopicChronicleNarrative(BaseModel):
    overview: str = Field(min_length=1)
    active_threads: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class TopicChroniclePayload(BaseModel):
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    topic_slug: str = Field(min_length=1)
    overview: str = Field(min_length=1)
    active_threads: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    timeline_sections: list[TopicChronicleDateSection] = Field(default_factory=list)


class PeriodSectionItem(BaseModel):
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    authority_level: str = ""
    summary: str = ""


class PeriodSection(BaseModel):
    object_type: str = Field(min_length=1)
    heading: str = Field(min_length=1)
    items: list[PeriodSectionItem] = Field(default_factory=list)


class PeriodIndexNarrative(BaseModel):
    summary: str = Field(min_length=1)
    main_threads: list[str] = Field(default_factory=list)
    watchpoints: list[str] = Field(default_factory=list)


class PeriodIndexPayload(BaseModel):
    title: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    period: str = Field(min_length=1)
    topic_slug: str = ""
    prev_slug: str = Field(min_length=1)
    next_slug: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    main_threads: list[str] = Field(default_factory=list)
    watchpoints: list[str] = Field(default_factory=list)
    sections: list[PeriodSection] = Field(default_factory=list)
    object_count: int = 0
    min_authority: str = "any"


def preview_sources(
    runtime_config: dict | None,
    *,
    human_notes_path: str,
    window_days: int = 7,
    limit: int = 12,
    source_types: list[str] | None = None,
    now: datetime | None = None,
) -> dict:
    """预览本次可能进入 wiki 编译的候选来源。"""

    config = _resolve_workspace_config(
        runtime_config,
        human_notes_path=human_notes_path,
        source_types=source_types,
    )
    sources = _load_sources(
        config,
        window_days=window_days,
        limit=limit,
        now=now,
    )
    return {
        "status": "ok",
        "window_days": int(window_days),
        "source_count": len(sources),
        "source_types": list(config.source_types),
        "workspace_root": str(config.workspace_root),
        "wiki_dir": str(config.wiki_dir),
        "raw_dir": str(config.raw_dir),
        "sources": [
            {
                "doc_id": source.doc_id,
                "title": source.title,
                "source_type": source.source_type,
                "created_at": source.created_at,
                "url": source.url,
                "tags": list(source.tags),
                "origin_path": source.origin_path,
            }
            for source in sources
        ],
    }


def lint_workspace(
    *,
    human_notes_path: str,
    runtime_config: dict | None = None,
) -> dict:
    """检查 knowledge wiki 目录的基础健康度。"""

    config = _resolve_workspace_config(runtime_config, human_notes_path=human_notes_path, source_types=None)
    _ensure_workspace_layout(config)
    return _lint_existing_workspace(config)


def execute(
    runtime_config: dict | None,
    *,
    human_notes_path: str,
    window_days: int = 7,
    limit: int = 12,
    topic_limit: int = 6,
    source_types: list[str] | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
    llm_runner=None,
) -> dict:
    """执行一次 knowledge wiki 编译。"""

    current = now or datetime.now(UTC)
    config = _resolve_workspace_config(
        runtime_config,
        human_notes_path=human_notes_path,
        source_types=source_types,
    )
    _ensure_workspace_layout(config)
    sources = _load_sources(config, window_days=window_days, limit=limit, now=current)
    if not sources:
        lint_result = _lint_existing_workspace(config)
        return {
            "status": "skipped",
            "reason": "no_sources",
            "window_days": int(window_days),
            "source_count": 0,
            "page_count": 0,
            "workspace_root": str(config.workspace_root),
            "wiki_dir": str(config.wiki_dir),
            "lint": lint_result,
        }

    existing_pages = _load_existing_pages(config.wiki_dir)
    compile_plan = _build_compile_plan(
        config,
        sources=sources,
        existing_pages=existing_pages,
        topic_limit=topic_limit,
        llm_runner=llm_runner,
    )
    planned_pages = compile_plan.pages[: max(1, int(topic_limit or 0))]
    generated_pages: dict[str, str] = {}
    page_summaries: list[dict] = []
    for page_plan in planned_pages:
        page_sources = [source for source in sources if source.doc_id in set(page_plan.document_ids)]
        if not page_sources:
            continue
        payload = _build_topic_page(
            config,
            page_plan=page_plan,
            sources=page_sources,
            existing_markdown=existing_pages.get(page_plan.slug, ""),
            llm_runner=llm_runner,
        )
        markdown = _render_topic_page(payload)
        generated_pages[payload.slug] = markdown
        page_summaries.append(
            {
                "slug": payload.slug,
                "title": payload.title,
                "document_ids": list(page_plan.document_ids),
                "source_count": len(page_sources),
            }
        )

    index_markdown = _render_index_page(generated_pages=generated_pages, existing_pages=existing_pages)
    lint_result = _lint_workspace_content(config, generated_pages=generated_pages, index_markdown=index_markdown)

    run_id = f"{current.strftime('%Y%m%d-%H%M%S')}-knowledge-wiki"
    output_path = config.outputs_dir / "runs" / f"{run_id}.json"
    compiled_artifacts: list[dict] = []
    if not dry_run:
        for slug, markdown in generated_pages.items():
            (config.wiki_dir / f"{slug}.md").write_text(markdown, encoding="utf-8")
        config.index_path.write_text(index_markdown, encoding="utf-8")
        compiled_artifacts = _stage_compiled_pages(
            config,
            run_id=run_id,
            generated_pages=generated_pages,
            page_summaries=page_summaries,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "generated_at": current.isoformat(),
                    "window_days": int(window_days),
                    "source_types": list(config.source_types),
                    "sources": [source.model_dump() for source in sources],
                    "pages": page_summaries,
                    "compiled_artifacts": compiled_artifacts,
                    "lint": lint_result,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    return {
        "status": "ok",
        "run_id": run_id,
        "dry_run": bool(dry_run),
        "window_days": int(window_days),
        "source_count": len(sources),
        "page_count": len(generated_pages),
        "workspace_root": str(config.workspace_root),
        "wiki_dir": str(config.wiki_dir),
        "index_path": str(config.index_path),
        "output_path": "" if dry_run else str(output_path),
        "pages": page_summaries,
        "staging_export_count": len(compiled_artifacts),
        "compiled_artifacts": compiled_artifacts,
        "lint": lint_result,
    }


def compile_wiki_from_ckr(
    *,
    db_path: str,
    topic: str | None = None,
    min_authority: str | None = None,
    require_promoted: bool = False,
) -> dict:
    """从 CKR 读取 Topic / Claim / Procedure，生成最小 wiki 页预览。

    require_promoted=True 时仅渲染 governance_status=promoted 的 KO，用于主 wiki 默认面。
    """
    conn = _open_readonly_knowledge_db(db_path)
    try:
        table_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects'"
        ).fetchone()
        if table_row is None:
            return {"status": "skipped", "reason": "knowledge_objects_missing", "compiled_pages": 0, "pages": []}

        has_gov_col = any(
            row[1] == "governance_status"
            for row in conn.execute("PRAGMA table_info(knowledge_objects)").fetchall()
        )
        gov_col = "governance_status" if has_gov_col else "'' AS governance_status"

        params: list[str] = ["topic", "event", "claim", "procedure"]
        query = f"""
            SELECT id, object_type, title, canonical_text, authority_level, confidence, primary_topic, source_refs_json, status, {gov_col}, updated_at
            FROM knowledge_objects
            WHERE object_type IN (?, ?, ?, ?)
        """
        if str(topic or "").strip():
            query += " AND primary_topic = ?"
            params.append(str(topic).strip())
        query += " ORDER BY updated_at DESC"
        rows = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    normalized_min_authority = str(min_authority or "").strip()
    filtered_rows = [
        row
        for row in rows
        if str(row["status"] or "").strip() != "rejected"
        if not require_promoted or str(row["governance_status"] or "").strip() == "promoted"
        if _authority_rank(str(row["authority_level"] or "").strip()) >= _authority_rank(normalized_min_authority)
    ]

    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in filtered_rows:
        group_key = str(row["primary_topic"] or "").strip() or _sanitize_slug(str(row["title"] or "")) or "general"
        grouped.setdefault(group_key, []).append(row)

    pages: list[dict] = []
    for group_key, items in grouped.items():
        pages.append(_build_ckr_wiki_page(topic_key=group_key, rows=items))

    return {
        "status": "ok",
        "compiled_pages": len(pages),
        "pages": pages,
    }


def build_wiki_from_ckr(
    *,
    human_notes_path: str,
    db_path: str,
    runtime_config: dict | None = None,
    topic: str | None = None,
    min_authority: str | None = None,
    require_promoted: bool = False,
) -> dict:
    """从 CKR 生成实际的人类阅读工作区文件。"""
    config = _resolve_workspace_config(runtime_config, human_notes_path=human_notes_path, source_types=None)
    _ensure_workspace_layout(config)
    compiled = compile_wiki_from_ckr(
        db_path=db_path,
        topic=topic,
        min_authority=min_authority,
        require_promoted=require_promoted,
    )
    if compiled.get("status") != "ok":
        return {
            **compiled,
            "wiki_dir": str(config.wiki_dir),
            "index_path": str(config.index_path),
            "written_page_count": 0,
            "written_files": [],
        }

    existing_pages = _load_existing_pages(config.wiki_dir)
    generated_pages = {
        str(page.get("slug", "") or ""): str(page.get("content", "") or "")
        for page in compiled.get("pages", [])
        if str(page.get("slug", "") or "").strip()
    }
    written_files: list[str] = []
    for slug, markdown in generated_pages.items():
        page_path = config.wiki_dir / f"{slug}.md"
        page_path.write_text(markdown, encoding="utf-8")
        written_files.append(str(page_path))

    index_markdown = _render_index_page(generated_pages=generated_pages, existing_pages=existing_pages)
    config.index_path.write_text(index_markdown, encoding="utf-8")
    lint = _lint_workspace_content(config, generated_pages=generated_pages, index_markdown=index_markdown)
    return {
        "status": "ok",
        "wiki_dir": str(config.wiki_dir),
        "index_path": str(config.index_path),
        "written_page_count": len(generated_pages),
        "written_files": written_files,
        "compiled_pages": len(compiled.get("pages", [])),
        "pages": compiled.get("pages", []),
        "lint": lint,
    }


def compile_topic_wiki(
    *,
    db_path: str,
    topic_key: str,
    min_authority: str | None = None,
    require_promoted: bool = False,
) -> dict:
    compiled = compile_wiki_from_ckr(
        db_path=db_path,
        topic=topic_key,
        min_authority=min_authority,
        require_promoted=require_promoted,
    )
    if compiled.get("status") != "ok":
        return {"status": "missing", "topic_key": str(topic_key or "").strip()}
    pages = list(compiled.get("pages", []) or [])
    if not pages:
        return {"status": "missing", "topic_key": str(topic_key or "").strip()}
    page = dict(pages[0])
    items = list(page.get("items", []) or [])
    return {
        "status": "ok",
        "topic_key": str(topic_key or "").strip(),
        "slug": str(page.get("slug", "") or ""),
        "title": str(page.get("title", "") or ""),
        "content": str(page.get("content", "") or ""),
        "object_count": len(items),
        "dependency_ids": [str(item.get("id", "") or "").strip() for item in items if str(item.get("id", "") or "").strip()],
    }


def compile_event_dossier(
    *,
    db_path: str,
    knowledge_id: str,
    runtime_config: dict | None = None,
    llm_runner=None,
) -> dict:
    """Compile one CKR event into a persistent dossier-style markdown view."""
    conn = _open_readonly_knowledge_db(db_path)
    try:
        event_row = conn.execute(
            """
            SELECT *
            FROM knowledge_objects
            WHERE id = ?
              AND object_type = 'event'
            """,
            (str(knowledge_id or "").strip(),),
        ).fetchone()
        if event_row is None:
            return {"status": "missing", "knowledge_id": str(knowledge_id or "").strip()}

        topic_row = conn.execute(
            """
            SELECT k.*
            FROM knowledge_relations AS r
            JOIN knowledge_objects AS k
              ON k.id = r.object_id
            WHERE r.subject_id = ?
              AND r.relation_type = 'belongs_to'
              AND k.object_type = 'topic'
            LIMIT 1
            """,
            (str(knowledge_id or "").strip(),),
        ).fetchone()
        claim_rows = conn.execute(
            """
            SELECT k.*
            FROM knowledge_relations AS r
            JOIN knowledge_objects AS k
              ON k.id = r.subject_id
            WHERE r.object_id = ?
              AND r.relation_type = 'derived_from'
              AND k.object_type = 'claim'
            ORDER BY k.updated_at DESC
            """,
            (str(knowledge_id or "").strip(),),
        ).fetchall()
        procedure_rows = conn.execute(
            """
            SELECT k.*
            FROM knowledge_relations AS r
            JOIN knowledge_objects AS k
              ON k.id = r.subject_id
            WHERE r.object_id = ?
              AND r.relation_type = 'derived_from'
              AND k.object_type = 'procedure'
            ORDER BY k.updated_at DESC
            """,
            (str(knowledge_id or "").strip(),),
        ).fetchall()
        feedback_rows = conn.execute(
            """
            SELECT feedback_type, feedback_text, created_by, created_at
            FROM knowledge_feedback
            WHERE knowledge_id = ?
            ORDER BY created_at DESC
            """,
            (str(knowledge_id or "").strip(),),
        ).fetchall()
    finally:
        conn.close()

    event_slug = _sanitize_slug(str(event_row["title"] or event_row["id"] or "event")) or _sanitize_slug(str(event_row["id"] or "event")) or "event"
    source_refs = _safe_json_array(event_row["source_refs_json"])
    topic_slug = _sanitize_slug(
        str(
            (topic_row["primary_topic"] if topic_row else "")
            or (topic_row["title"] if topic_row else "")
            or event_row["primary_topic"]
            or ""
        )
    )
    payload = _build_event_dossier_payload(
        event_row=event_row,
        topic_row=topic_row,
        claim_rows=claim_rows,
        procedure_rows=procedure_rows,
        feedback_rows=feedback_rows,
        source_refs=source_refs,
        event_slug=event_slug,
        topic_slug=topic_slug,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
    )
    markdown = _render_event_dossier_page(payload)
    return {
        "status": "ok",
        "knowledge_id": str(event_row["id"] or ""),
        "slug": event_slug,
        "title": str(event_row["title"] or ""),
        "topic_slug": topic_slug,
        "content": markdown,
        "claim_count": len(payload.key_claims),
        "procedure_count": len(payload.operating_procedures),
        "dependency_ids": [
            *([str(topic_row["id"] or "").strip()] if topic_row is not None and str(topic_row["id"] or "").strip() else []),
            str(event_row["id"] or "").strip(),
            *[str(row["id"] or "").strip() for row in claim_rows if str(row["id"] or "").strip()],
            *[str(row["id"] or "").strip() for row in procedure_rows if str(row["id"] or "").strip()],
        ],
    }


def compile_topic_chronicle(
    *,
    db_path: str,
    topic_key: str,
    runtime_config: dict | None = None,
    llm_runner=None,
) -> dict:
    """Compile a topic chronicle page ordered by CKR update timeline."""
    conn = _open_readonly_knowledge_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, object_type, title, canonical_text, authority_level, status, updated_at
            FROM knowledge_objects
            WHERE primary_topic = ?
              AND status != 'rejected'
            ORDER BY updated_at ASC, object_type ASC
            """,
            (str(topic_key or "").strip(),),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return {"status": "missing", "topic_key": str(topic_key or "").strip()}

    topic_title = str(topic_key or "").strip()
    for row in rows:
        if str(row["object_type"] or "").strip() == "topic":
            topic_title = str(row["title"] or topic_title).strip() or topic_title
            break
    dated_rows: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        date_key = _parse_iso_datetime(str(row["updated_at"] or "")).date().isoformat()
        dated_rows.setdefault(date_key, []).append(row)

    sorted_dates = sorted(dated_rows)
    topic_base_slug = _sanitize_slug(topic_key) or _compose_slug("topic", topic_title) or "chronicle"
    slug = _compose_slug("topic-chronicle", topic_base_slug) or "topic-chronicle"
    payload = _build_topic_chronicle_payload(
        topic_key=str(topic_key or "").strip(),
        topic_title=topic_title,
        slug=slug,
        dated_rows=dated_rows,
        sorted_dates=sorted_dates,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
    )
    return {
        "status": "ok",
        "topic_key": str(topic_key or "").strip(),
        "slug": slug,
        "title": topic_title,
        "content": _render_topic_chronicle_page(payload),
        "object_count": len(rows),
        "dependency_ids": [str(row["id"] or "").strip() for row in rows if str(row["id"] or "").strip()],
    }


def compile_period_index(
    *,
    db_path: str,
    period: str = "weekly",
    year: int | None = None,
    week: int | None = None,
    month: int | None = None,
    topic_key: str | None = None,
    min_authority: str | None = None,
    now: datetime | None = None,
    runtime_config: dict | None = None,
    llm_runner=None,
) -> dict:
    """Compile a weekly/monthly/yearly CKR period index page."""
    current = now or datetime.now(UTC)
    normalized_period = str(period or "weekly").strip().lower()
    if normalized_period not in {"weekly", "monthly", "yearly"}:
        raise ValueError("period must be weekly, monthly, or yearly")

    conn = _open_readonly_knowledge_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, object_type, title, canonical_text, authority_level, status, updated_at, primary_topic
            FROM knowledge_objects
            WHERE status != 'rejected'
            ORDER BY updated_at DESC
            """
        ).fetchall()
    finally:
        conn.close()

    effective_year = int(year or (current.isocalendar().year if normalized_period == "weekly" else current.year))
    effective_week = int(week or current.isocalendar().week) if normalized_period == "weekly" else None
    effective_month = int(month or current.month) if normalized_period == "monthly" else None
    normalized_topic_key = str(topic_key or "").strip()
    normalized_min_authority = str(min_authority or "").strip()

    filtered_rows: list[sqlite3.Row] = []
    for row in rows:
        dt = _parse_iso_datetime(str(row["updated_at"] or ""))
        if normalized_topic_key and str(row["primary_topic"] or "").strip() != normalized_topic_key:
            continue
        if _authority_rank(str(row["authority_level"] or "").strip()) < _authority_rank(normalized_min_authority):
            continue
        if normalized_period == "weekly":
            iso = dt.isocalendar()
            if iso.year == effective_year and iso.week == effective_week:
                filtered_rows.append(row)
        elif normalized_period == "monthly":
            if dt.year == effective_year and dt.month == effective_month:
                filtered_rows.append(row)
        else:
            if dt.year == effective_year:
                filtered_rows.append(row)

    topic_slug = _sanitize_slug(normalized_topic_key)
    topic_title = normalized_topic_key
    for row in filtered_rows:
        if str(row["object_type"] or "").strip() == "topic":
            topic_title = str(row["title"] or normalized_topic_key).strip() or normalized_topic_key
            break

    title_suffix = "知识视图" if (normalized_topic_key or normalized_min_authority) else "知识索引"

    if normalized_period == "weekly":
        base_slug = f"{effective_year}-w{effective_week:02d}"
        slug = _compose_slug("knowledge", topic_slug, base_slug) if topic_slug else _compose_slug("knowledge", base_slug)
        title = f"{effective_year}年第{effective_week}周{title_suffix}"
        prev_year, prev_week = _adjacent_iso_week(effective_year, effective_week, -1)
        next_year, next_week = _adjacent_iso_week(effective_year, effective_week, 1)
        prev_base_slug = f"{prev_year}-w{prev_week:02d}"
        next_base_slug = f"{next_year}-w{next_week:02d}"
    elif normalized_period == "monthly":
        base_slug = f"{effective_year}-{effective_month:02d}"
        slug = _compose_slug("knowledge", topic_slug, base_slug) if topic_slug else _compose_slug("knowledge", base_slug)
        title = f"{effective_year}年{effective_month}月{title_suffix}"
        prev_year, prev_month = (effective_year, effective_month - 1) if effective_month > 1 else (effective_year - 1, 12)
        next_year, next_month = (effective_year, effective_month + 1) if effective_month < 12 else (effective_year + 1, 1)
        prev_base_slug = f"{prev_year}-{prev_month:02d}"
        next_base_slug = f"{next_year}-{next_month:02d}"
    else:
        base_slug = f"{effective_year}"
        slug = _compose_slug("knowledge", topic_slug, base_slug) if topic_slug else _compose_slug("knowledge", base_slug)
        title = f"{effective_year}年{title_suffix}"
        prev_base_slug = f"{effective_year - 1}"
        next_base_slug = f"{effective_year + 1}"

    if normalized_topic_key:
        title = f"{title} · {topic_title}"
    prev_slug = _compose_slug("knowledge", topic_slug, prev_base_slug) if topic_slug else _compose_slug("knowledge", prev_base_slug)
    next_slug = _compose_slug("knowledge", topic_slug, next_base_slug) if topic_slug else _compose_slug("knowledge", next_base_slug)

    grouped: dict[str, list[sqlite3.Row]] = {"topic": [], "claim": [], "event": [], "procedure": []}
    for row in filtered_rows:
        grouped.setdefault(str(row["object_type"] or "").strip(), []).append(row)

    payload = _build_period_index_payload(
        title=title,
        slug=slug,
        period=normalized_period,
        topic_slug=topic_slug,
        prev_slug=prev_slug,
        next_slug=next_slug,
        grouped=grouped,
        filtered_rows=filtered_rows,
        normalized_min_authority=normalized_min_authority,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
    )

    return {
        "status": "ok",
        "period": normalized_period,
        "slug": slug,
        "title": title,
        "content": _render_period_index_page(payload),
        "object_count": len(filtered_rows),
        "topic_key": normalized_topic_key,
        "dependency_ids": [str(row["id"] or "").strip() for row in filtered_rows if str(row["id"] or "").strip()],
    }


def _build_event_dossier_payload(
    *,
    event_row: sqlite3.Row,
    topic_row: sqlite3.Row | None,
    claim_rows: list[sqlite3.Row],
    procedure_rows: list[sqlite3.Row],
    feedback_rows: list[sqlite3.Row],
    source_refs: list,
    event_slug: str,
    topic_slug: str,
    runtime_config: dict | None,
    llm_runner,
) -> EventDossierPayload:
    claim_items = [_row_to_related_knowledge_item(row) for row in claim_rows]
    procedure_items = [_row_to_related_knowledge_item(row) for row in procedure_rows]
    source_threads = _build_source_thread_lines(source_refs)
    feedback_ledger = _build_feedback_ledger_lines(feedback_rows)
    fallback = EventDossierNarrative(
        overview=str(event_row["canonical_text"] or "").strip() or "暂无正文。",
        current_status=_build_event_current_status(
            event_row=event_row,
            topic_slug=topic_slug,
            claim_count=len(claim_items),
            procedure_count=len(procedure_items),
        ),
        feedback_watchpoints=_build_event_feedback_watchpoints(feedback_rows),
        open_questions=_build_event_open_questions(
            claim_count=len(claim_items),
            procedure_count=len(procedure_items),
            feedback_count=len(feedback_rows),
        ),
    )
    narrative = _maybe_run_structured_view_llm(
        response_model=EventDossierNarrative,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
        messages=[
            {"role": "system", "content": _event_dossier_system_prompt()},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "event": _row_to_view_fact(event_row),
                        "topic": _row_to_view_fact(topic_row),
                        "claims": [_row_to_view_fact(row) for row in claim_rows],
                        "procedures": [_row_to_view_fact(row) for row in procedure_rows],
                        "source_threads": source_threads,
                        "feedback_ledger": feedback_ledger,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            },
        ],
        fallback=fallback,
    )
    return EventDossierPayload(
        knowledge_id=str(event_row["id"] or ""),
        title=str(event_row["title"] or ""),
        slug=event_slug,
        topic_slug=topic_slug,
        authority_level=str(event_row["authority_level"] or ""),
        confidence=str(event_row["confidence"] or ""),
        status=str(event_row["status"] or ""),
        overview=narrative.overview.strip(),
        canonical_text=str(event_row["canonical_text"] or "").strip(),
        current_status=_clean_lines(narrative.current_status) or fallback.current_status,
        key_claims=claim_items,
        operating_procedures=procedure_items,
        source_threads=source_threads or ["暂无来源线索。"],
        feedback_watchpoints=_clean_lines(narrative.feedback_watchpoints) or fallback.feedback_watchpoints,
        feedback_ledger=feedback_ledger or ["暂无反馈记录。"],
        open_questions=_clean_lines(narrative.open_questions) or fallback.open_questions,
    )


def _build_topic_chronicle_payload(
    *,
    topic_key: str,
    topic_title: str,
    slug: str,
    dated_rows: dict[str, list[sqlite3.Row]],
    sorted_dates: list[str],
    runtime_config: dict | None,
    llm_runner,
) -> TopicChroniclePayload:
    timeline_sections = [
        TopicChronicleDateSection(
            date=date_key,
            items=[
                _build_timeline_line(row)
                for row in dated_rows[date_key]
            ],
        )
        for date_key in sorted_dates
    ]
    all_rows = [row for date_key in sorted_dates for row in dated_rows[date_key]]
    fallback = TopicChronicleNarrative(
        overview=f"本页按时间展开主题「{topic_title}」在 CKR 中的对象演化，便于回看事件、结论与做法如何逐步收敛。",
        active_threads=_build_topic_active_threads(all_rows),
        open_questions=_build_topic_open_questions(all_rows),
    )
    narrative = _maybe_run_structured_view_llm(
        response_model=TopicChronicleNarrative,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
        messages=[
            {"role": "system", "content": _topic_chronicle_system_prompt()},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "topic": topic_key,
                        "topic_title": topic_title,
                        "time_span": {"start": sorted_dates[0], "end": sorted_dates[-1]},
                        "timeline_sections": [section.model_dump() for section in timeline_sections],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            },
        ],
        fallback=fallback,
    )
    return TopicChroniclePayload(
        title=topic_title,
        slug=slug,
        topic_slug=_sanitize_slug(topic_key) or slug,
        overview=narrative.overview.strip(),
        active_threads=_clean_lines(narrative.active_threads) or fallback.active_threads,
        open_questions=_clean_lines(narrative.open_questions) or fallback.open_questions,
        timeline_sections=timeline_sections,
    )


def _build_period_index_payload(
    *,
    title: str,
    slug: str,
    period: str,
    topic_slug: str,
    prev_slug: str,
    next_slug: str,
    grouped: dict[str, list[sqlite3.Row]],
    filtered_rows: list[sqlite3.Row],
    normalized_min_authority: str,
    runtime_config: dict | None,
    llm_runner,
) -> PeriodIndexPayload:
    sections = [
        PeriodSection(
            object_type=object_type,
            heading=heading,
            items=[_row_to_period_section_item(row) for row in grouped.get(object_type, [])],
        )
        for object_type, heading in (
            ("topic", "Topics"),
            ("claim", "Claims"),
            ("event", "Events"),
            ("procedure", "Procedures"),
        )
    ]
    fallback = PeriodIndexNarrative(
        summary=_build_period_summary(title=title, topic_slug=topic_slug, grouped=grouped, object_count=len(filtered_rows), min_authority=normalized_min_authority),
        main_threads=_build_period_main_threads(grouped),
        watchpoints=_build_period_watchpoints(grouped),
    )
    narrative = _maybe_run_structured_view_llm(
        response_model=PeriodIndexNarrative,
        runtime_config=runtime_config,
        llm_runner=llm_runner,
        messages=[
            {"role": "system", "content": _period_index_system_prompt()},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "title": title,
                        "period": period,
                        "topic_slug": topic_slug,
                        "min_authority": normalized_min_authority or "any",
                        "counts": {section.object_type: len(section.items) for section in sections},
                        "sections": [section.model_dump() for section in sections],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            },
        ],
        fallback=fallback,
    )
    return PeriodIndexPayload(
        title=title,
        slug=slug,
        period=period,
        topic_slug=topic_slug,
        prev_slug=prev_slug,
        next_slug=next_slug,
        summary=narrative.summary.strip(),
        main_threads=_clean_lines(narrative.main_threads) or fallback.main_threads,
        watchpoints=_clean_lines(narrative.watchpoints) or fallback.watchpoints,
        sections=sections,
        object_count=len(filtered_rows),
        min_authority=normalized_min_authority or "any",
    )


def _maybe_run_structured_view_llm(*, response_model: type[BaseModel], runtime_config: dict | None, llm_runner, messages: list[dict[str, str]], fallback):
    runtime = _resolve_view_llm_runtime(runtime_config)
    if llm_runner is None and not runtime.llm_api_key:
        return fallback
    try:
        return _run_structured_llm(
            runtime,
            response_model=response_model,
            messages=messages,
            llm_runner=llm_runner,
        )
    except Exception:
        return fallback


def _resolve_view_llm_runtime(runtime_config: dict | None) -> _LlmRuntime:
    resolved = resolve_llm_runtime("knowledge_wiki", runtime_config=runtime_config)
    return _LlmRuntime(
        llm_base_url=str(resolved.get("base_url") or ""),
        llm_api_key=str(resolved.get("api_key") or ""),
        llm_model=str(resolved.get("model") or "qwen3-max-2026-01-23"),
        llm_timeout_seconds=float(resolved.get("timeout_seconds") or 3.0),
    )


def _row_to_view_fact(row: sqlite3.Row | None) -> dict:
    if row is None:
        return {}
    return {
        "id": str(row["id"] or ""),
        "object_type": str(row["object_type"] or ""),
        "title": str(row["title"] or ""),
        "canonical_text": str(row["canonical_text"] or ""),
        "authority_level": str(row["authority_level"] or ""),
        "confidence": str(row["confidence"] or ""),
        "status": str(row["status"] or ""),
        "primary_topic": str(row["primary_topic"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "source_refs": _safe_json_array(row["source_refs_json"]) if "source_refs_json" in row.keys() else [],
    }


def _row_to_related_knowledge_item(row: sqlite3.Row) -> RelatedKnowledgeItem:
    title = str(row["title"] or row["id"] or "").strip()
    return RelatedKnowledgeItem(
        title=title,
        slug=_sanitize_slug(title) or _sanitize_slug(str(row["id"] or "")) or str(row["id"] or ""),
        summary=str(row["canonical_text"] or "").strip(),
        authority_level=str(row["authority_level"] or ""),
        status=str(row["status"] or ""),
    )


def _row_to_period_section_item(row: sqlite3.Row) -> PeriodSectionItem:
    title = str(row["title"] or row["id"] or "").strip()
    return PeriodSectionItem(
        title=title,
        slug=_sanitize_slug(title) or _sanitize_slug(str(row["id"] or "")) or str(row["id"] or ""),
        authority_level=str(row["authority_level"] or ""),
        summary=str(row["canonical_text"] or "").strip()[:120],
    )


def _build_source_thread_lines(source_refs: list) -> list[str]:
    lines: list[str] = []
    for item in source_refs:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("document_id", "") or "").strip()
        source_type = str(item.get("source_type", "") or "").strip()
        url = str(item.get("url", "") or "").strip()
        ref_label = " | ".join(part for part in [doc_id, source_type, url] if part)
        lines.append(ref_label or json.dumps(item, ensure_ascii=False))
    return lines


def _build_feedback_ledger_lines(feedback_rows: list[sqlite3.Row]) -> list[str]:
    return [
        f"[{str(row['created_at'] or '')[:19]}] {row['feedback_type']} / {row['created_by']}: {row['feedback_text']}"
        for row in feedback_rows
    ]


def _build_event_current_status(*, event_row: sqlite3.Row, topic_slug: str, claim_count: int, procedure_count: int) -> list[str]:
    status_lines = [
        f"authority=`{str(event_row['authority_level'] or '').strip() or 'unknown'}`，status=`{str(event_row['status'] or '').strip() or 'unknown'}`。",
        f"关联 topic：{'[[' + topic_slug + ']]' if topic_slug else '未绑定主题'}。",
        f"当前已沉淀 claim {claim_count} 条，procedure {procedure_count} 条。",
    ]
    return status_lines


def _build_event_feedback_watchpoints(feedback_rows: list[sqlite3.Row]) -> list[str]:
    if not feedback_rows:
        return ["当前暂无人工反馈；后续若有修订，应优先补上下文和来源约束。"]
    return [
        f"{str(row['feedback_type'] or '').strip()}：{str(row['feedback_text'] or '').strip()}"
        for row in feedback_rows[:3]
    ]


def _build_event_open_questions(*, claim_count: int, procedure_count: int, feedback_count: int) -> list[str]:
    items: list[str] = []
    if claim_count == 0:
        items.append("尚未沉淀稳定 claim，需要继续确认事件的长期判断。")
    if procedure_count == 0:
        items.append("尚未沉淀 procedure，可继续观察是否形成可复用做法。")
    if feedback_count == 0:
        items.append("还没有人工治理记录，需观察该事件是否已达到 formal/promoted 条件。")
    return items or ["当前主问题已较稳定，可继续跟踪后续增量。"]


def _build_timeline_line(row: sqlite3.Row) -> str:
    object_type = str(row["object_type"] or "").strip()
    title = str(row["title"] or row["id"] or "").strip()
    object_slug = _sanitize_slug(title or str(row["id"] or ""))
    return f"[[{object_slug}]] · `{object_type}` · authority={row['authority_level']} · {str(row['canonical_text'] or '').strip()}"


def _build_topic_active_threads(rows: list[sqlite3.Row]) -> list[str]:
    ranked = sorted(
        rows,
        key=lambda row: (
            -_authority_rank(str(row["authority_level"] or "").strip()),
            -_object_priority(str(row["object_type"] or "").strip()),
            str(row["updated_at"] or ""),
        ),
    )
    return [
        f"{str(row['object_type'] or '').strip()}：{str(row['title'] or row['id'] or '').strip()}"
        for row in ranked[:4]
    ] or ["当前暂无突出主线。"]


def _build_topic_open_questions(rows: list[sqlite3.Row]) -> list[str]:
    object_types = {str(row["object_type"] or "").strip() for row in rows}
    items: list[str] = []
    if "claim" not in object_types:
        items.append("该主题仍缺稳定 claim，尚未形成足够可复用判断。")
    if "procedure" not in object_types:
        items.append("该主题尚未沉淀 procedure，可继续补方法层经验。")
    return items or ["需要继续观察是否出现新的事件转折，推动本主题重写 chronicle。"]


def _build_period_summary(*, title: str, topic_slug: str, grouped: dict[str, list[sqlite3.Row]], object_count: int, min_authority: str) -> str:
    topic_label = f"[[{topic_slug}]]" if topic_slug else "all"
    return (
        f"{title} 共纳入 {object_count} 个 CKR 对象，"
        f"topic 范围为 {topic_label}，最小 authority 为 `{min_authority or 'any'}`。"
    )


def _build_period_main_threads(grouped: dict[str, list[sqlite3.Row]]) -> list[str]:
    items: list[str] = []
    for object_type in ("event", "claim", "procedure", "topic"):
        rows = list(grouped.get(object_type, []))
        if not rows:
            continue
        top = rows[0]
        items.append(
            f"{object_type}：{str(top['title'] or top['id'] or '').strip()} · {str(top['canonical_text'] or '').strip()[:80]}"
        )
    return items or ["当前周期暂无突出主线。"]


def _build_period_watchpoints(grouped: dict[str, list[sqlite3.Row]]) -> list[str]:
    items: list[str] = []
    if not grouped.get("claim"):
        items.append("本周期缺少 claim，说明判断层仍偏薄。")
    if not grouped.get("procedure"):
        items.append("本周期缺少 procedure，说明可复用做法尚未沉淀。")
    if not grouped.get("event"):
        items.append("本周期缺少 event，需核对是否只是知识维护窗口而非新增观察。")
    return items or ["主线较完整，可继续关注下个周期是否出现新的偏移。"]


def _render_event_dossier_page(payload: EventDossierPayload) -> str:
    topic_link = f"[[{payload.topic_slug}]]" if payload.topic_slug else "无"
    lines = [
        "<!-- SOLO-INFRA-HUMAN-RENDER: EVENT DOSSIER -->",
        "",
        f"# {payload.title}",
        "",
        f"- knowledge_id: `{payload.knowledge_id}`",
        "- object_type: `event`",
        f"- authority_level: `{payload.authority_level}`",
        f"- confidence: `{payload.confidence}`",
        f"- status: `{payload.status}`",
        f"- topic: {topic_link}",
        "",
        "> [!summary] 事件摘要",
        f"> {payload.overview}",
        "",
        "## Canonical Text",
        "",
        payload.canonical_text or "暂无正文。",
        "",
        "## Current Status",
        "",
    ]
    for item in payload.current_status or ["暂无状态摘要。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Related Claims", ""])
    for item in payload.key_claims or []:
        lines.append(f"- [[{item.slug}]] · authority={item.authority_level} · {item.summary}")
    if not payload.key_claims:
        lines.append("- 暂无关联 claim。")
    lines.extend(["", "## Related Procedures", ""])
    for item in payload.operating_procedures or []:
        lines.append(f"- [[{item.slug}]] · authority={item.authority_level} · {item.summary}")
    if not payload.operating_procedures:
        lines.append("- 暂无关联 procedure。")
    lines.extend(["", "## Source Threads", ""])
    for item in payload.source_threads or ["暂无来源线索。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Feedback Watch", ""])
    for item in payload.feedback_watchpoints or ["暂无反馈关注点。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Feedback Ledger", ""])
    for item in payload.feedback_ledger or ["暂无反馈记录。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Open Questions", ""])
    for item in payload.open_questions or ["暂无开放问题。"]:
        lines.append(f"- {item}")
    return "\n".join(lines).strip() + "\n"


def _render_topic_chronicle_page(payload: TopicChroniclePayload) -> str:
    lines = [
        "<!-- SOLO-INFRA-HUMAN-RENDER: TOPIC CHRONICLE -->",
        "",
        f"# {payload.title} — Topic Chronicle",
        "",
        f"- topic: [[{payload.topic_slug}]]",
        f"- object_count: {sum(len(section.items) for section in payload.timeline_sections)}",
        f"- time_span: {payload.timeline_sections[0].date} ~ {payload.timeline_sections[-1].date}",
        "",
        "> [!summary] 主题综述",
        f"> {payload.overview}",
        "",
        "## Active Threads",
        "",
    ]
    for item in payload.active_threads or ["暂无突出主线。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Open Questions", ""])
    for item in payload.open_questions or ["暂无开放问题。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Timeline", ""])
    for section in payload.timeline_sections:
        lines.extend([f"### {section.date}", ""])
        for item in section.items:
            lines.append(f"- {item}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _render_period_index_page(payload: PeriodIndexPayload) -> str:
    lines = [
        "<!-- SOLO-INFRA-HUMAN-RENDER: PERIOD INDEX -->",
        "",
        f"# {payload.title}",
        "",
        f"← [[{payload.prev_slug}]] | [[{payload.next_slug}]] →",
        "",
        "> [!summary] 周期概览",
        f"> {payload.summary}",
        "",
        "## Main Threads",
        "",
    ]
    for item in payload.main_threads or ["暂无突出主线。"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            "## Watchpoints",
            "",
        ]
    )
    for item in payload.watchpoints or ["暂无额外关注点。"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            "## Summary",
            "",
            f"- object_count: {payload.object_count}",
            f"- topic: {'[[' + payload.topic_slug + ']]' if payload.topic_slug else 'all'}",
            f"- min_authority: `{payload.min_authority}`",
            "",
        ]
    )
    for section in payload.sections:
        lines.extend([f"## {section.heading}", ""])
        if not section.items:
            lines.append("- 暂无。")
            lines.append("")
            continue
        for item in section.items:
            lines.append(f"- [[{item.slug}]] · authority={item.authority_level} · {item.summary}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _resolve_workspace_config(
    runtime_config: dict | None,
    *,
    human_notes_path: str,
    source_types: list[str] | None,
) -> _WorkspaceConfig:
    config = dict(runtime_config or {})
    human_notes = Path(str(human_notes_path or "~/.solo-infra/human/notes")).expanduser()
    human_root = human_notes.parent if human_notes.name == "notes" else human_notes
    workspace_root = human_root / "knowledge-wiki"
    knowledge_wiki_config = dict(config.get("knowledge_wiki", {}) or {})
    knowledge_base_config = dict(config.get("knowledge_base", {}) or {})
    archive_root = str(knowledge_wiki_config.get("archive_documents_path", "") or "").strip()
    if not archive_root:
        solo_archive_path = str(__import__("os").environ.get("SOLO_ARCHIVE_PATH", "") or "").strip()
        if solo_archive_path:
            archive_root = str(Path(solo_archive_path).expanduser() / "knowledge" / "documents")
    raw_dir = Path(str(knowledge_wiki_config.get("raw_dir", workspace_root / "raw") or workspace_root / "raw")).expanduser()
    wiki_dir = Path(str(knowledge_wiki_config.get("wiki_dir", workspace_root / "wiki") or workspace_root / "wiki")).expanduser()
    outputs_dir = Path(str(knowledge_wiki_config.get("outputs_dir", workspace_root / "outputs") or workspace_root / "outputs")).expanduser()
    staging_dir = Path(str(knowledge_wiki_config.get("staging_dir", workspace_root / "staging" / "wiki") or workspace_root / "staging" / "wiki")).expanduser()
    effective_source_types = tuple(
        item.strip()
        for item in (
            source_types
            or list(knowledge_wiki_config.get("source_types", []) or [])
            or list(DEFAULT_SOURCE_TYPES)
        )
        if str(item).strip()
    )
    llm_config = dict(config.get("llm", {}) or {})
    return _WorkspaceConfig(
        human_root=human_root,
        workspace_root=workspace_root,
        raw_dir=raw_dir,
        wiki_dir=wiki_dir,
        outputs_dir=outputs_dir,
        staging_dir=staging_dir,
        claude_path=workspace_root / "CLAUDE.md",
        index_path=wiki_dir / "INDEX.md",
        kb_db_path=Path(
            str(knowledge_wiki_config.get("db_path", knowledge_base_config.get("db_path", DEFAULT_KNOWLEDGE_BASE_DB_PATH)) or DEFAULT_KNOWLEDGE_BASE_DB_PATH)
        ).expanduser(),
        archive_documents_path=Path(archive_root).expanduser() if archive_root else None,
        llm_base_url=str(knowledge_wiki_config.get("llm_base_url", llm_config.get("base_url", "")) or ""),
        llm_api_key=str(knowledge_wiki_config.get("llm_api_key", llm_config.get("api_key", "")) or ""),
        llm_model=str(
            knowledge_wiki_config.get("llm_model", llm_config.get("model", "qwen3-max-2026-01-23"))
            or "qwen3-max-2026-01-23"
        ),
        llm_timeout_seconds=float(knowledge_wiki_config.get("llm_timeout_seconds", 3.0) or 3.0),
        source_types=effective_source_types,
    )


def _ensure_workspace_layout(config: _WorkspaceConfig) -> None:
    config.raw_dir.mkdir(parents=True, exist_ok=True)
    config.wiki_dir.mkdir(parents=True, exist_ok=True)
    config.outputs_dir.mkdir(parents=True, exist_ok=True)
    config.staging_dir.mkdir(parents=True, exist_ok=True)
    (config.outputs_dir / "runs").mkdir(parents=True, exist_ok=True)
    if not config.claude_path.exists():
        config.claude_path.write_text(_default_claude_md(), encoding="utf-8")
    if not config.index_path.exists():
        config.index_path.write_text("# Knowledge Wiki Index\n\n暂无主题页。\n", encoding="utf-8")


def _default_claude_md() -> str:
    return (
        "# Knowledge Wiki Constitution\n\n"
        "## 目标\n"
        "- 这是一层长期认知沉淀，不是文章收件箱。\n"
        "- 页面对象必须是主题 / 问题 / 概念，不是单篇文章。\n"
        "- 保留来源、冲突、未决问题，不输出无出处定论。\n\n"
        "## 结构规则\n"
        "- 所有主题页都放在 `wiki/`。\n"
        "- 页面必须包含 `## Current Understanding`、`## Open Questions`、`## Source Threads` 三节。\n"
        "- 页面之间用 `[[slug]]` 互链。\n"
        "- `INDEX.md` 维护全部主题页索引。\n"
    )


def _load_sources(
    config: _WorkspaceConfig,
    *,
    window_days: int,
    limit: int,
    now: datetime | None,
) -> list[KnowledgeSource]:
    current = now or datetime.now(UTC)
    cutoff = current - timedelta(days=max(1, int(window_days or 1)))
    kb_sources = _load_kb_sources(config, cutoff=cutoff, limit=limit)
    raw_sources = _load_raw_sources(config.raw_dir, cutoff=cutoff, limit=limit)
    merged: dict[str, KnowledgeSource] = {}
    for source in list(kb_sources) + list(raw_sources):
        if source.doc_id not in merged:
            merged[source.doc_id] = source
    ordered = sorted(
        merged.values(),
        key=lambda item: item.created_at,
        reverse=True,
    )
    return ordered[: max(1, int(limit or 1))]


def _load_kb_sources(config: _WorkspaceConfig, *, cutoff: datetime, limit: int) -> list[KnowledgeSource]:
    if not config.kb_db_path.exists():
        return []
    conn = _open_readonly_knowledge_db(config.kb_db_path)
    try:
        table_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='documents'"
        ).fetchone()
        if table_row is None:
            return []
        rows = conn.execute(
            """
            SELECT id, title, url, source_type, tags, metadata_json, file_path, created_at
            FROM documents
            WHERE source_type IN ({placeholders})
              AND created_at >= ?
            ORDER BY created_at DESC
            LIMIT ?
            """.format(placeholders=",".join("?" for _ in config.source_types)),
            [*config.source_types, cutoff.isoformat(), max(1, int(limit or 1))],
        ).fetchall()
    finally:
        conn.close()

    sources: list[KnowledgeSource] = []
    for row in rows:
        metadata = _safe_json_dict(row["metadata_json"])
        body = _read_document_body(
            doc_id=str(row["id"]),
            file_path=str(row["file_path"] or ""),
            archive_documents_path=config.archive_documents_path,
        )
        sources.append(
            KnowledgeSource(
                doc_id=str(row["id"]),
                title=str(row["title"] or ""),
                source_type=str(row["source_type"] or ""),
                created_at=str(row["created_at"] or ""),
                url=str(row["url"] or ""),
                tags=_safe_json_list(row["tags"]),
                summary=str(metadata.get("summary", "") or "")[:400],
                content=body[:DEFAULT_MAX_SOURCE_BODY_CHARS],
                origin_path=str(_resolve_document_path(
                    doc_id=str(row["id"]),
                    file_path=str(row["file_path"] or ""),
                    archive_documents_path=config.archive_documents_path,
                ) or ""),
            )
        )
    return sources


def _load_raw_sources(raw_dir: Path, *, cutoff: datetime, limit: int) -> list[KnowledgeSource]:
    if not raw_dir.exists():
        return []
    items: list[tuple[datetime, Path]] = []
    for file_path in raw_dir.rglob("*.md"):
        modified_at = datetime.fromtimestamp(file_path.stat().st_mtime, tz=UTC)
        if modified_at >= cutoff:
            items.append((modified_at, file_path))
    items.sort(key=lambda item: item[0], reverse=True)
    sources: list[KnowledgeSource] = []
    for modified_at, file_path in items[: max(1, int(limit or 1))]:
        text = file_path.read_text(encoding="utf-8")
        title = _extract_markdown_title(text) or file_path.stem
        _, body = _split_frontmatter(text)
        sources.append(
            KnowledgeSource(
                doc_id=f"raw:{file_path.relative_to(raw_dir)}",
                title=title,
                source_type="human_raw",
                created_at=modified_at.isoformat(),
                summary=body[:300],
                content=body[:DEFAULT_MAX_SOURCE_BODY_CHARS],
                origin_path=str(file_path),
            )
        )
    return sources


def _read_document_body(*, doc_id: str, file_path: str, archive_documents_path: Path | None) -> str:
    resolved = _resolve_document_path(doc_id=doc_id, file_path=file_path, archive_documents_path=archive_documents_path)
    if resolved is None or not resolved.exists():
        return ""
    text = resolved.read_text(encoding="utf-8")
    _, body = _split_frontmatter(text)
    return body.strip()


def _resolve_document_path(*, doc_id: str, file_path: str, archive_documents_path: Path | None) -> Path | None:
    explicit = Path(file_path).expanduser() if str(file_path or "").strip() else None
    if explicit and explicit.exists():
        return explicit
    if archive_documents_path is None or not archive_documents_path.exists():
        return None
    matches = list(archive_documents_path.rglob(f"{doc_id}.md"))
    if matches:
        return matches[0]
    return None


def _build_compile_plan(
    config: _WorkspaceConfig,
    *,
    sources: list[KnowledgeSource],
    existing_pages: dict[str, str],
    topic_limit: int,
    llm_runner,
) -> CompilePlan:
    payload = {
        "existing_pages": sorted(existing_pages),
        "sources": [
            {
                "doc_id": source.doc_id,
                "title": source.title,
                "source_type": source.source_type,
                "created_at": source.created_at,
                "tags": source.tags,
                "summary": source.summary,
                "content_excerpt": source.content[:700],
            }
            for source in sources
        ],
        "topic_limit": int(topic_limit),
    }
    messages = [
        {"role": "system", "content": _plan_system_prompt()},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]
    plan = _run_structured_llm(
        config,
        response_model=CompilePlan,
        messages=messages,
        llm_runner=llm_runner,
    )
    sanitized_pages: list[TopicPagePlan] = []
    for item in plan.pages:
        slug = _sanitize_slug(item.slug or item.title)
        if not slug:
            slug = f"topic-{uuid.uuid4().hex[:8]}"
        document_ids = [doc_id for doc_id in item.document_ids if doc_id in {source.doc_id for source in sources}]
        if not document_ids:
            continue
        sanitized_pages.append(
            TopicPagePlan(
                slug=slug,
                title=str(item.title).strip(),
                why_update=str(item.why_update).strip(),
                document_ids=document_ids,
            )
        )
    if not sanitized_pages:
        first = sources[0]
        sanitized_pages.append(
            TopicPagePlan(
                slug=_sanitize_slug(first.title) or "topic-fallback",
                title=first.title,
                why_update="首个候选来源触发了最小主题页编译。",
                document_ids=[first.doc_id],
            )
        )
    return CompilePlan(pages=sanitized_pages[: max(1, int(topic_limit or 1))])


def _build_topic_page(
    config: _WorkspaceConfig,
    *,
    page_plan: TopicPagePlan,
    sources: list[KnowledgeSource],
    existing_markdown: str,
    llm_runner,
) -> TopicPagePayload:
    payload = {
        "page_slug": page_plan.slug,
        "page_title": page_plan.title,
        "why_update": page_plan.why_update,
        "existing_markdown": existing_markdown,
        "sources": [
            {
                "doc_id": source.doc_id,
                "title": source.title,
                "source_type": source.source_type,
                "created_at": source.created_at,
                "url": source.url,
                "tags": source.tags,
                "summary": source.summary,
                "content_excerpt": source.content[:1200],
            }
            for source in sources
        ],
    }
    messages = [
        {"role": "system", "content": _page_system_prompt()},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)},
    ]
    try:
        page = _run_structured_llm(
            config,
            response_model=TopicPagePayload,
            messages=messages,
            llm_runner=llm_runner,
        )
    except Exception as exc:
        return _build_source_topic_page_fallback(page_plan=page_plan, sources=sources, reason=str(exc))
    return TopicPagePayload(
        title=page.title.strip(),
        slug=_sanitize_slug(page.slug or page_plan.slug or page.title) or page_plan.slug,
        overview=page.overview.strip(),
        key_concepts=_clean_lines(page.key_concepts),
        core_claims=_clean_lines(page.core_claims or page.current_understanding),
        evidence_chain=_clean_lines(page.evidence_chain),
        counterpoints=_clean_lines(page.counterpoints or page.open_questions),
        related_topics=_clean_lines(page.related_topics),
        current_understanding=_clean_lines(page.current_understanding),
        open_questions=_clean_lines(page.open_questions),
        source_threads=_clean_lines(page.source_threads),
        related_pages=[
            slug for slug in [_sanitize_slug(item) for item in page.related_pages] if slug and slug != page_plan.slug
        ],
    )


def _build_source_topic_page_fallback(
    *,
    page_plan: TopicPagePlan,
    sources: list[KnowledgeSource],
    reason: str,
) -> TopicPagePayload:
    source_lines = [
        f"{source.title}（{source.source_type}，{source.created_at}）"
        for source in sources
        if str(source.title or "").strip()
    ]
    excerpts = [
        str(source.summary or source.content or "").strip().replace("\n", " ")
        for source in sources
        if str(source.summary or source.content or "").strip()
    ]
    overview = str(page_plan.why_update or "").strip() or f"围绕《{page_plan.title}》的来源材料形成的只读知识笔记。"
    core_claims = [item[:240] for item in excerpts[:5]]
    return TopicPagePayload(
        title=page_plan.title,
        slug=page_plan.slug,
        overview=overview,
        key_concepts=[f"{page_plan.title}：由 {len(sources)} 条来源材料触发的主题页。"],
        core_claims=core_claims or ["暂无稳定核心论述。"],
        evidence_chain=[f"来源材料：{line}" for line in source_lines[:8]] or ["暂无可追溯证据链。"],
        counterpoints=["LLM 结构化编译失败，本页使用确定性 fallback；关键结论需人工复核。"],
        current_understanding=core_claims or ["暂无稳定结论。"],
        open_questions=[f"LLM 结构化编译失败原因：{reason[:240]}"],
        source_threads=source_lines or ["暂无来源线索。"],
        related_pages=[],
    )


def _run_structured_llm(
    config,
    *,
    response_model: type[BaseModel],
    messages: list[dict[str, str]],
    llm_runner,
):
    if llm_runner is not None:
        return llm_runner(response_model=response_model, messages=messages, config=config)
    client = OpenAI(
        base_url=getattr(config, "llm_base_url", "") or None,
        api_key=getattr(config, "llm_api_key", ""),
        timeout=getattr(config, "llm_timeout_seconds", 45.0),
    )
    enable_thinking = normalize_optional_bool(
        getattr(config, "llm_enable_thinking", os.getenv("QWEN_ENABLE_THINKING"))
    )
    try:
        response = client.beta.chat.completions.parse(**build_openai_chat_kwargs(
            base_url=getattr(config, "llm_base_url", "") or None,
            model=getattr(config, "llm_model", "qwen3-max-2026-01-23"),
            messages=messages,
            response_format=response_model,
            temperature=0,
            enable_thinking=enable_thinking,
        ))
        message = response.choices[0].message if response.choices else None
        parsed = getattr(message, "parsed", None)
        if isinstance(parsed, response_model):
            return parsed
        if parsed is not None:
            return response_model.model_validate(parsed)
        content = getattr(message, "content", None) or "{}"
        return response_model.model_validate(json.loads(content))
    except Exception:
        fallback = client.chat.completions.create(**build_openai_chat_kwargs(
            base_url=getattr(config, "llm_base_url", "") or None,
            model=getattr(config, "llm_model", "qwen3-max-2026-01-23"),
            messages=messages,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": f"{response_model.__name__}_payload",
                    "schema": response_model.model_json_schema(),
                    "strict": True,
                },
            },
            temperature=0,
            enable_thinking=enable_thinking,
        ))
        message = fallback.choices[0].message if fallback.choices else None
        content = getattr(message, "content", None) or "{}"
        try:
            return response_model.model_validate(json.loads(content))
        except ValidationError as exc:
            raise RuntimeError(f"knowledge wiki structured output invalid: {exc}") from exc


def _render_topic_page(payload: TopicPagePayload) -> str:
    related_links = [f"[[{slug}]]" for slug in payload.related_pages]
    related_plain = [str(item).strip() for item in payload.related_topics if str(item).strip()]
    related = "、".join([*related_links, *related_plain]) if (related_links or related_plain) else "无"
    core_claims = payload.core_claims or payload.current_understanding
    counterpoints = payload.counterpoints or payload.open_questions
    lines = [
        "<!-- SOLO-INFRA-HUMAN-RENDER: READ-ONLY -->",
        "",
        f"# {payload.title}",
        "",
        f"- slug: `{payload.slug}`",
        f"- related_pages: {related}",
        "",
        "## Overview / 概述",
        "",
        payload.overview.strip(),
        "",
        "## Key Concepts / 关键词与定义",
        "",
    ]
    for item in payload.key_concepts or ["暂无稳定关键词定义。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Current Understanding", ""])
    for item in payload.current_understanding or core_claims or ["暂无稳定结论。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Core Claims / 核心论述", ""])
    for item in core_claims or ["暂无稳定核心论述。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Evidence Chain / 证据链", ""])
    for item in payload.evidence_chain or ["暂无可追溯证据链。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Counterpoints or Uncertainties / 反证、限制、待验证点", ""])
    for item in counterpoints or ["暂无待确认问题。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Related Topics / 关联主题", ""])
    if related_links or related_plain:
        for item in [*related_links, *related_plain]:
            lines.append(f"- {item}")
    else:
        lines.append("- 无")
    lines.extend([
        "",
        "## Open Questions",
        "",
    ])
    for item in payload.open_questions or counterpoints or ["暂无待确认问题。"]:
        lines.append(f"- {item}")
    lines.extend(["", "## Source Threads", ""])
    for item in payload.source_threads or ["暂无来源线索。"]:
        lines.append(f"- {item}")
    return "\n".join(lines).strip() + "\n"


def _build_ckr_wiki_page(*, topic_key: str, rows: list[sqlite3.Row]) -> dict:
    topic_title = topic_key
    current_understanding: list[str] = []
    key_concepts: list[str] = []
    core_claims: list[str] = []
    evidence_chain: list[str] = []
    counterpoints: list[str] = []
    open_questions = ["哪些结论需要进一步验证，才能升级 authority。"]
    source_threads: list[str] = []
    seen_source_threads: set[str] = set()
    related_pages: list[str] = []
    seen_related_pages: set[str] = set()
    items_payload: list[dict] = []
    sorted_rows = sorted(
        rows,
        key=lambda row: (
            -_authority_rank(str(row["authority_level"] or "").strip()),
            -_object_priority(str(row["object_type"] or "").strip()),
            str(row["updated_at"] or ""),
        ),
    )
    for row in sorted_rows:
        source_refs = _safe_json_array(row["source_refs_json"])
        item_title = str(row["title"] or "")
        item_slug = _sanitize_slug(item_title) or _sanitize_slug(str(row["id"] or "")) or str(row["id"] or "")
        object_type = str(row["object_type"] or "")
        items_payload.append(
            {
                "id": str(row["id"] or ""),
                "object_type": object_type,
                "title": item_title,
                "slug": item_slug,
                "authority_level": str(row["authority_level"] or ""),
                "status": str(row["status"] or ""),
                "source_refs": source_refs,
            }
        )
        if object_type == "topic":
            topic_title = str(row["title"] or topic_key)
            topic_summary = str(row["canonical_text"] or "").strip()
            if topic_summary:
                key_concepts.append(f"{topic_title}：{topic_summary}")
                current_understanding.append(f"主题主旨：{topic_summary}")
                core_claims.append(f"主题主旨：{topic_summary}")
            if source_refs:
                for thread in _build_source_thread_lines(source_refs):
                    line = f"topic 来源：{thread}"
                    if line not in seen_source_threads:
                        seen_source_threads.add(line)
                        source_threads.append(line)
            continue
        if item_slug and item_slug not in seen_related_pages:
            related_pages.append(item_slug)
            seen_related_pages.add(item_slug)
        if object_type == "event":
            summary = str(row["canonical_text"] or "").strip()
            current_understanding.append(f"事件：[[{item_slug}]] · {summary}")
            evidence_chain.append(f"事件线索：[[{item_slug}]] · {summary}")
        elif object_type == "claim":
            summary = str(row["canonical_text"] or "").strip()
            current_understanding.append(f"结论：[[{item_slug}]] · {summary}")
            core_claims.append(f"[[{item_slug}]] · {summary}")
        elif object_type == "procedure":
            summary = str(row["canonical_text"] or "").strip()
            current_understanding.append(f"方法：[[{item_slug}]] · {summary}")
            evidence_chain.append(f"方法/操作证据：[[{item_slug}]] · {summary}")
        if source_refs:
            for thread in _build_source_thread_lines(source_refs):
                line = f"{object_type} 来源：{thread}"
                if line not in seen_source_threads:
                    seen_source_threads.add(line)
                    source_threads.append(line)

    topic_slug = _sanitize_slug(topic_title) or _sanitize_slug(topic_key) or "general"
    if source_threads:
        evidence_chain.extend([f"来源支撑：{line}" for line in source_threads[:5]])
    counterpoints.extend(open_questions)
    payload = TopicPagePayload(
        title=topic_title,
        slug=topic_slug,
        overview=f"从 CKR 汇总主题《{topic_title}》的只读知识笔记，覆盖主题主旨、事件、claim、procedure 与来源线索。",
        key_concepts=key_concepts or [f"{topic_title}：CKR 中 primary_topic=`{topic_key}` 的知识对象集合。"],
        core_claims=core_claims or current_understanding or ["暂无稳定核心论述。"],
        evidence_chain=evidence_chain or ["暂无可追溯证据链。"],
        counterpoints=counterpoints,
        related_topics=[f"关联对象：{slug}" for slug in related_pages],
        current_understanding=current_understanding or ["暂无稳定结论。"],
        open_questions=open_questions,
        source_threads=source_threads or ["暂无来源线索。"],
        related_pages=related_pages,
    )
    return {
        "slug": payload.slug,
        "title": payload.title,
        "content": _render_topic_page(payload),
        "items": items_payload,
    }


def _authority_rank(authority_level: str) -> int:
    return {
        "formal": 3,
        "promoted": 3,
        "compiled": 2,
        "raw": 1,
        "": 0,
    }.get(str(authority_level or "").strip(), 0)


def _object_priority(object_type: str) -> int:
    return {
        "claim": 4,
        "procedure": 3,
        "topic": 2,
        "event": 1,
    }.get(str(object_type or "").strip(), 0)


def _render_index_page(*, generated_pages: dict[str, str], existing_pages: dict[str, str]) -> str:
    page_titles = {}
    for slug, markdown in {**existing_pages, **generated_pages}.items():
        page_titles[slug] = _extract_markdown_title(markdown) or slug
    lines = [
        "# Knowledge Wiki Index",
        "",
        f"- 页面总数：{len(page_titles)}",
        "",
        "## Topics",
        "",
    ]
    for slug, title in sorted(page_titles.items(), key=lambda item: item[1].lower()):
        lines.append(f"- [[{slug}]] · {title}")
    return "\n".join(lines).strip() + "\n"


def _stage_compiled_pages(
    config: _WorkspaceConfig,
    *,
    run_id: str,
    generated_pages: dict[str, str],
    page_summaries: list[dict],
) -> list[dict]:
    inbox_dir = config.staging_dir / "inbox"
    inbox_dir.mkdir(parents=True, exist_ok=True)
    summary_by_slug = {
        str(item.get("slug", "") or ""): dict(item)
        for item in page_summaries
        if str(item.get("slug", "") or "").strip()
    }
    staged: list[dict] = []
    for slug, markdown in generated_pages.items():
        page_summary = summary_by_slug.get(slug, {})
        target = inbox_dir / f"{run_id}__{slug}.md"
        target.write_text(
            _render_compiled_page_artifact(
                run_id=run_id,
                slug=slug,
                title=_extract_markdown_title(markdown) or slug,
                markdown=markdown,
                document_ids=list(page_summary.get("document_ids", []) or []),
            ),
            encoding="utf-8",
        )
        staged.append(
            {
                "slug": slug,
                "page_slug": slug,
                "run_id": run_id,
                "title": _extract_markdown_title(markdown) or slug,
                "status": "staged",
                "staging_path": str(target),
                "source_type": "wiki_compiled",
                "authority_level": "compiled",
                "promotion_status": "published",
                "source_document_ids": list(page_summary.get("document_ids", []) or []),
            }
        )
    return staged


def _render_compiled_page_artifact(
    *,
    run_id: str,
    slug: str,
    title: str,
    markdown: str,
    document_ids: list[str],
) -> str:
    tags = [item for item in [slug, "knowledge-wiki", "compiled"] if item]
    lines = [
        "---",
        f'title: "{_escape_yaml(title)}"',
        f'page_slug: "{_escape_yaml(slug)}"',
        f'run_id: "{_escape_yaml(run_id)}"',
        'source_type: "wiki_compiled"',
        'authority_level: "compiled"',
        'promotion_status: "published"',
        "source_document_ids:",
    ]
    for document_id in document_ids:
        lines.append(f'  - "{_escape_yaml(document_id)}"')
    lines.append("tags:")
    for tag in tags:
        lines.append(f'  - "{_escape_yaml(tag)}"')
    lines.extend(["---", "", markdown.strip(), ""])
    return "\n".join(lines).strip() + "\n"


def _lint_existing_workspace(config: _WorkspaceConfig) -> dict:
    existing_pages = _load_existing_pages(config.wiki_dir)
    index_markdown = config.index_path.read_text(encoding="utf-8") if config.index_path.exists() else ""
    return _lint_workspace_content(config, generated_pages=existing_pages, index_markdown=index_markdown)


def _lint_workspace_content(
    config: _WorkspaceConfig,
    *,
    generated_pages: dict[str, str],
    index_markdown: str,
) -> dict:
    page_map = dict(generated_pages)
    broken_links: list[dict] = []
    missing_sections: list[dict] = []
    referenced_pages: set[str] = set()
    for slug, markdown in page_map.items():
        for section in (
            "## Overview / 概述",
            "## Key Concepts / 关键词与定义",
            "## Core Claims / 核心论述",
            "## Evidence Chain / 证据链",
            "## Counterpoints or Uncertainties / 反证、限制、待验证点",
            "## Related Topics / 关联主题",
            "## Source Threads",
        ):
            if section not in markdown:
                missing_sections.append({"slug": slug, "missing_section": section})
        for target in WIKI_LINK_RE.findall(markdown):
            referenced_pages.add(target)
            if target not in page_map and target != "INDEX":
                broken_links.append({"slug": slug, "target": target})
    for target in WIKI_LINK_RE.findall(index_markdown or ""):
        referenced_pages.add(target)
        if target not in page_map and target != "INDEX":
            broken_links.append({"slug": "INDEX", "target": target})
    orphan_pages = sorted(
        slug
        for slug in page_map
        if slug not in referenced_pages and f"[[{slug}]]" not in (index_markdown or "")
    )
    return {
        "status": "ok" if not (broken_links or missing_sections or orphan_pages) else "needs_attention",
        "workspace_root": str(config.workspace_root),
        "page_count": len(page_map),
        "broken_link_count": len(broken_links),
        "missing_section_count": len(missing_sections),
        "orphan_page_count": len(orphan_pages),
        "broken_links": broken_links[:20],
        "missing_sections": missing_sections[:20],
        "orphan_pages": orphan_pages[:20],
    }


def _load_existing_pages(wiki_dir: Path) -> dict[str, str]:
    pages: dict[str, str] = {}
    if not wiki_dir.exists():
        return pages
    for file_path in wiki_dir.glob("*.md"):
        if file_path.name == "INDEX.md":
            continue
        pages[file_path.stem] = file_path.read_text(encoding="utf-8")
    return pages


def _safe_json_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except (json.JSONDecodeError, TypeError):
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def _safe_json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    try:
        parsed = json.loads(str(value or "[]"))
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _safe_json_array(value: Any) -> list[Any]:
    if isinstance(value, list):
        return list(value)
    try:
        parsed = json.loads(str(value or "[]"))
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return parsed


def _extract_markdown_title(text: str) -> str:
    for line in str(text or "").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _split_frontmatter(text: str) -> tuple[str, str]:
    raw = str(text or "")
    if not raw.startswith("---\n"):
        return "", raw
    _, remainder = raw.split("---\n", 1)
    frontmatter, separator, body = remainder.partition("\n---\n")
    if not separator:
        return "", raw
    return frontmatter, body


def _clean_lines(items: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in items or []:
        line = " ".join(str(item or "").split()).strip()
        if not line or line in seen:
            continue
        seen.add(line)
        cleaned.append(line)
    return cleaned


def _escape_yaml(value: object) -> str:
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def _sanitize_slug(value: str) -> str:
    normalized = str(value or "").strip().lower().replace("_", "-").replace(" ", "-")
    normalized = SLUG_RE.sub("-", normalized)
    normalized = normalized.strip("-")
    normalized = re.sub(r"-{2,}", "-", normalized)
    if not normalized:
        return ""
    if len(normalized.encode("utf-8")) <= MAX_WIKI_SLUG_BYTES:
        return normalized
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:8]
    suffix = f"-{digest}"
    budget = max(MAX_WIKI_SLUG_BYTES - len(suffix.encode("utf-8")), 1)
    prefix_chars: list[str] = []
    used = 0
    for char in normalized:
        char_len = len(char.encode("utf-8"))
        if used + char_len > budget:
            break
        prefix_chars.append(char)
        used += char_len
    prefix = "".join(prefix_chars).strip("-")
    return f"{prefix}{suffix}" if prefix else digest


def _compose_slug(*parts: object) -> str:
    return _sanitize_slug("-".join(str(part or "").strip("-") for part in parts if str(part or "").strip("-")))


def _parse_iso_datetime(value: str) -> datetime:
    normalized = str(value or "").strip()
    if not normalized:
        return datetime(1970, 1, 1, tzinfo=UTC)
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _adjacent_iso_week(year: int, week: int, delta: int) -> tuple[int, int]:
    anchor = datetime.fromisocalendar(int(year), int(week), 4).replace(tzinfo=UTC)
    shifted = anchor + timedelta(weeks=delta)
    iso = shifted.isocalendar()
    return iso.year, iso.week


def _plan_system_prompt() -> str:
    return (
        "你是一个长期知识库编译器。\n"
        "任务：基于输入来源，决定应该更新哪些主题页。\n"
        "硬规则：\n"
        "- 页面对象必须是主题/概念/问题，不允许生成单篇文章页。\n"
        "- slug 必须是小写 ASCII kebab-case。\n"
        "- 同一页面可以聚合多篇来源。\n"
        "- 只输出严格符合 schema 的 JSON。\n"
    )


def _page_system_prompt() -> str:
    return (
        "你是一个长期知识库主题页编译器。\n"
        "任务：把多篇来源编译成一页可追溯的主题页。\n"
        "硬规则：\n"
        "- 保留来源线索，不要把观点抹平为无出处定论。\n"
        "- key_concepts 写关键词与定义，core_claims 写核心论述。\n"
        "- evidence_chain 写支撑这些论述的事件、材料或操作线索。\n"
        "- counterpoints 与 open_questions 必须保留冲突、未知、待验证点。\n"
        "- source_threads 需要显式提到来源标题或来源线索。\n"
        "- related_pages 只返回可能相关的 slug，不要返回自己。\n"
        "- 只输出严格符合 schema 的 JSON。\n"
    )


def _event_dossier_system_prompt() -> str:
    return (
        "你是 Solo-Infra 的事件档案编译器。\n"
        "任务：根据 CKR 事件、关联 claim/procedure、来源线索和反馈记录，"
        "为人类生成可读但克制的事件档案叙事。\n"
        "硬规则：\n"
        "- overview 只能总结已给事实，不得脑补。\n"
        "- current_status 只写当前已知状态，不要重复原文。\n"
        "- feedback_watchpoints 要优先吸收人工反馈。\n"
        "- open_questions 必须保留未决问题，不得写成已解决。\n"
        "- 只输出严格符合 schema 的 JSON。\n"
    )


def _topic_chronicle_system_prompt() -> str:
    return (
        "你是 Solo-Infra 的主题编年页编译器。\n"
        "任务：根据时间线素材，为人类读者提炼主题演化概览。\n"
        "硬规则：\n"
        "- overview 要解释这条时间线为什么值得看。\n"
        "- active_threads 只总结当前仍在延续的主线。\n"
        "- open_questions 保留仍未闭合的主题分歧或未知。\n"
        "- 不要改写时间线条目本身。\n"
        "- 只输出严格符合 schema 的 JSON。\n"
    )


def _period_index_system_prompt() -> str:
    return (
        "你是 Solo-Infra 的周期知识视图编译器。\n"
        "任务：基于周期内的 CKR 对象，为人类总结主线与关注点。\n"
        "硬规则：\n"
        "- summary 先交代本页覆盖范围与核心状态。\n"
        "- main_threads 只保留最值得优先阅读的主线。\n"
        "- watchpoints 只写风险、缺口或需要继续观察的点。\n"
        "- 不要输出 Markdown，只输出严格符合 schema 的 JSON。\n"
    )
