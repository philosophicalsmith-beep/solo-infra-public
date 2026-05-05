from __future__ import annotations

import sqlite3
import json

from services.app.content_workspace import (
    build_openchronicle_recent_work_cases,
    build_content_headline_candidates,
    build_content_headline_draft_context,
    create_content_headline_project,
    record_content_headline_draft,
)


def _seed_sources(db_path: str) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE frontdoor_hotlist_items (
                source_item_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                publisher TEXT DEFAULT '',
                fetched_at TEXT DEFAULT '',
                rank INTEGER DEFAULT 0,
                hot_score TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE world_intel_events (
                event_id TEXT PRIMARY KEY,
                title_cn TEXT NOT NULL,
                summary_cn TEXT DEFAULT '',
                importance_judgement TEXT DEFAULT '',
                source_count INTEGER DEFAULT 0,
                window_end TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE knowledge_objects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT DEFAULT '',
                object_type TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE openchronicle_entries (
                entry_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT DEFAULT '',
                url TEXT DEFAULT '',
                captured_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE openchronicle_recent_work_cases (
                entry_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                project TEXT DEFAULT '',
                timestamp TEXT NOT NULL,
                ref_url TEXT DEFAULT '',
                case_type TEXT NOT NULL,
                writing_value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE content_history (
                content_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT DEFAULT '',
                published_at TEXT DEFAULT ''
            )
            """
        )
        conn.executemany(
            "INSERT INTO frontdoor_hotlist_items VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("hot-1", "AI Agent 写作工作流正在替代素材搬运", "https://hot.example/agent-writing", "知乎", "2026-05-03T08:00:00Z", 1, "9000"),
                ("hot-2", "普通人用 AI 做副业的真实成本", "https://hot.example/side-business", "微博", "2026-05-03T08:05:00Z", 2, "7000"),
            ],
        )
        conn.executemany(
            "INSERT INTO world_intel_events VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("wi-1", "AI 搜索产品开始把网页流量留在答案页", "多家产品更新让创作者更难获得原始点击。", "high", 3, "2026-05-03T09:00:00Z"),
                ("wi-2", "企业内部知识库重新成为 AI 落地焦点", "工具从聊天框转向可审计知识工作流。", "medium", 2, "2026-05-03T09:30:00Z"),
            ],
        )
        conn.executemany(
            "INSERT INTO knowledge_objects VALUES (?, ?, ?, ?, ?)",
            [
                ("ko-1", "AI 写作的核心不是提效而是判断前置", "好文章先有问题、读者、证据和反面风险。", "principle", "2026-05-02T12:00:00Z"),
                ("ko-2", "个人知识库需要保留决策现场", "只存结论会丢掉真实案例和失败路径。", "concept", "2026-05-02T13:00:00Z"),
            ],
        )
        conn.executemany(
            "INSERT INTO openchronicle_entries VALUES (?, ?, ?, ?, ?)",
            [
                ("oc-1", "重建 Content Workspace 时拒绝复用旧 loose skill", "现场决策是先删除旧内容生产线，再用合同和状态机重建。", "", "2026-05-03T10:00:00Z"),
                ("oc-2", "调试知识库写作上下文时发现伪亲历风险", "没有一手案例时，草稿必须写成观察而不是亲历。", "https://local.example/oc-2", "2026-05-03T10:30:00Z"),
            ],
        )
        conn.executemany(
            "INSERT INTO openchronicle_recent_work_cases VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "case-1",
                    "Content Workspace dry-run 发现真实库缺少创作输入表",
                    "真实 fact db 只有旧 ContentMill 表，V1 候选会退化为空源候选。",
                    "Content Workspace",
                    "2026-05-03T11:00:00Z",
                    "",
                    "踩坑记录",
                    "支撑观点：创作工作区必须先有稳定 read model，不能长期猜表结构。",
                ),
                (
                    "case-2",
                    "补强重复检测时保留可换切口",
                    "高重复不应该直接丢弃，而要告诉作者换成什么角度还能写。",
                    "Content Workspace",
                    "2026-05-03T11:30:00Z",
                    "https://local.example/case-2",
                    "决策现场",
                    "支撑观点：内容资产库的价值在于保存判断演化，而不只是存标题。",
                ),
            ],
        )
        conn.execute("INSERT INTO content_history VALUES (?, ?, ?, ?)", ("hist-1", "为什么 AI 写作不能只靠提示词", "旧稿谈过提示词和写作流程。", "2026-04-20"))


def test_content_headline_candidates_aggregate_sources_and_chronicle_cases(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)

    payload = build_content_headline_candidates(db_path, limit=4, focus_hint="AI 写作")

    assert payload["status"] == "ok"
    assert payload["contract_name"] == "content_headline_candidates_v1"
    assert 3 <= payload["count"] <= 4
    candidate = payload["candidates"][0]
    assert {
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
    } <= set(candidate)
    assert {ref["source_type"] for ref in candidate["evidence_refs"]} >= {"hotlist", "world_intelligence", "knowledge"}
    assert candidate["chronicle_refs"][0]["source_type"] == "openchronicle"
    assert candidate["chronicle_refs"][0]["url"]
    assert candidate["fresh_cases"][0]["source_type"] == "openchronicle"
    assert candidate["counterpoints"]
    assert candidate["duplicate_risk"]["level"] in {"low", "medium", "high"}


def test_openchronicle_recent_work_cases_read_model_is_stable(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)

    payload = build_openchronicle_recent_work_cases(db_path, limit=2, focus_hint="重复检测", since_days=7)

    assert payload["status"] == "ok"
    assert payload["contract_name"] == "openchronicle_recent_work_cases_v1"
    assert payload["input"] == {"limit": 2, "focus_hint": "重复检测", "since_days": 7}
    assert payload["count"] == 2
    first = payload["cases"][0]
    assert {
        "entry_id",
        "title",
        "summary",
        "project",
        "timestamp",
        "ref_url",
        "case_type",
        "writing_value",
    } <= set(first)
    assert first["entry_id"] == "case-2"
    assert first["ref_url"] == "https://local.example/case-2"
    assert payload["cases"][1]["ref_url"] == "openchronicle://entry/case-1"


def test_candidates_filter_focus_mismatched_seeds_when_focus_hint_is_available(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO frontdoor_hotlist_items VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("hot-geo", "完全无关的地缘政治新闻", "https://hot.example/geo", "微博", "2026-05-03T08:10:00Z", 0, "99999"),
        )

    payload = build_content_headline_candidates(db_path, limit=6, focus_hint="AI 写作")

    titles = [candidate["title"] for candidate in payload["candidates"]]
    assert titles
    assert all("完全无关的地缘政治新闻" not in title for title in titles)
    assert all(candidate["score"] < 100 for candidate in payload["candidates"] if "missing_chronicle_case" in candidate["quality_flags"])


def test_project_create_is_idempotent_and_persists_evidence(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    candidate = build_content_headline_candidates(db_path, limit=1)["candidates"][0]

    first = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120000",
        candidate=candidate,
        created_by="hermes",
        reason="选这个题",
    )
    replay = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120000",
        candidate=candidate,
        created_by="hermes",
        reason="选这个题",
    )
    changed = dict(candidate)
    changed["title"] = "换一个标题"
    conflict = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120000",
        candidate=changed,
        created_by="hermes",
        reason="选这个题",
    )

    assert first["status"] == "ok"
    assert first["project_status"] == "ready_to_draft"
    assert first["quality_state"] == "ready_to_draft"
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["project_id"] == first["project_id"]
    assert conflict["status"] == "conflict"
    assert conflict["reason"] == "request_id_conflict"

    with sqlite3.connect(db_path) as conn:
        evidence_rows = conn.execute(
            "SELECT source_type, evidence_role FROM content_headline_evidence WHERE project_id = ?",
            (first["project_id"],),
        ).fetchall()
    assert ("openchronicle", "example") in evidence_rows
    assert ("knowledge", "support") in evidence_rows


def test_draft_context_blocks_missing_evidence_but_allows_missing_chronicle_with_limits(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    good = build_content_headline_candidates(db_path, limit=1)["candidates"][0]
    without_chronicle = dict(good)
    without_chronicle["chronicle_refs"] = []
    without_chronicle["fresh_cases"] = []
    without_chronicle["quality_flags"] = ["missing_chronicle_case"]
    limited_project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120001",
        candidate=without_chronicle,
        created_by="hermes",
        reason="测试缺少一手案例",
    )
    lacking = dict(good)
    lacking["evidence_refs"] = lacking["evidence_refs"][:1]
    lacking["quality_flags"] = ["needs_research"]
    blocked_project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120002",
        candidate=lacking,
        created_by="hermes",
        reason="测试证据不足",
    )

    limited = build_content_headline_draft_context(db_path, project_id=limited_project["project_id"])
    blocked = build_content_headline_draft_context(db_path, project_id=blocked_project["project_id"])

    assert limited["status"] == "ok"
    assert limited["project"]["quality_state"] == "usable_with_limits"
    assert "body" not in limited
    assert any("OpenChronicle MCP" in action for action in limited_project["next_actions"])
    assert limited["openchronicle_mcp_guidance"]["should_search"] is True
    assert "search_captures" in limited["openchronicle_mcp_guidance"]["suggested_tools"]
    assert "fresh_cases" in limited["openchronicle_mcp_guidance"]["case_contract"]
    assert any("OpenChronicle MCP" in step for step in limited["draft_workflow"])
    assert "不得冒充亲历案例" in " ".join(limited["must_not_do"])
    assert blocked["status"] == "blocked"
    assert blocked["project"]["status"] == "needs_research"
    assert "evidence_refs" in blocked["missing_requirements"]


def test_draft_record_is_idempotent_and_increments_versions(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    candidate = build_content_headline_candidates(db_path, limit=1)["candidates"][0]
    project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120003",
        candidate=candidate,
        created_by="hermes",
        reason="准备写稿",
    )

    first = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-121000",
        project_id=project["project_id"],
        title="AI 写作不是提示词游戏",
        body="这是第一版母稿正文。",
        self_review={"has_core_question": True, "has_counterpoint": True},
        revision_notes="第一版",
        created_by="hermes",
        reason="用户确认保存第一版母稿",
    )
    replay = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-121000",
        project_id=project["project_id"],
        title="AI 写作不是提示词游戏",
        body="这是第一版母稿正文。",
        self_review={"has_core_question": True, "has_counterpoint": True},
        revision_notes="第一版",
        created_by="hermes",
        reason="用户确认保存第一版母稿",
    )
    second = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-122000",
        project_id=project["project_id"],
        title="AI 写作不是提示词游戏",
        body="这是第二版母稿正文。",
        self_review={"has_core_question": True, "has_counterpoint": True},
        revision_notes="第二版",
        created_by="hermes",
        reason="用户确认保存第二版母稿",
    )

    assert first["status"] == "ok"
    assert first["version"] == 1
    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["draft_id"] == first["draft_id"]
    assert second["version"] == 2

    context = build_content_headline_draft_context(db_path, project_id=project["project_id"])
    assert context["project"]["status"] == "drafted"


def test_duplicate_risk_uses_written_judgement_and_blocks_draft_context(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    original = build_content_headline_candidates(db_path, limit=1, focus_hint="AI 写作")["candidates"][0]
    first_project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120004",
        candidate=original,
        created_by="hermes",
        reason="先写过一篇",
    )
    record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-123000",
        project_id=first_project["project_id"],
        title=original["title"],
        body="这一版正文已经写过相同判断。",
        self_review={"has_core_question": True, "has_counterpoint": True},
        revision_notes="第一篇",
        created_by="hermes",
        reason="用户确认保存第一篇母稿",
    )

    duplicate = dict(original)
    duplicate["title"] = "换个标题但仍然讲 AI 写作不能只靠提示词"
    duplicate["core_judgement"] = original["core_judgement"]
    duplicate["writing_angle"] = original["writing_angle"]
    refreshed = build_content_headline_candidates(db_path, limit=3, focus_hint="AI 写作")
    manual_risk = refreshed["duplicate_index_preview"][0]
    duplicate["duplicate_risk"] = manual_risk
    duplicate["quality_flags"] = ["duplicate_risk_high"]
    blocked_project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120005",
        candidate=duplicate,
        created_by="hermes",
        reason="验证高重复阻断",
    )

    assert manual_risk["level"] == "high"
    assert "core_judgement" in manual_risk["matched_fields"]
    assert manual_risk["alternative_angles"]
    assert blocked_project["project_status"] == "needs_research"

    context = build_content_headline_draft_context(db_path, project_id=blocked_project["project_id"])
    assert context["status"] == "blocked"
    assert "duplicate_risk" in context["missing_requirements"]


def test_draft_record_blocks_needs_research_without_override_and_allows_risk_override(tmp_path):
    db_path = str(tmp_path / "fact.db")
    _seed_sources(db_path)
    good = build_content_headline_candidates(db_path, limit=1)["candidates"][0]
    lacking = dict(good)
    lacking["evidence_refs"] = lacking["evidence_refs"][:1]
    lacking["quality_flags"] = ["needs_research"]
    project = create_content_headline_project(
        db_path,
        request_id="content-headline-create-20260503-120006",
        candidate=lacking,
        created_by="hermes",
        reason="验证风险草稿门",
    )

    blocked = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-124000",
        project_id=project["project_id"],
        title="风险草稿",
        body="证据不足的风险草稿正文。",
        self_review={"has_core_question": True},
        revision_notes="尝试无 override",
        created_by="hermes",
        reason="用户尝试保存风险草稿",
    )
    override = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-124500",
        project_id=project["project_id"],
        title="风险草稿",
        body="证据不足的风险草稿正文。",
        self_review={"has_core_question": True},
        revision_notes="用户明确要求风险草稿",
        created_by="hermes",
        reason="用户明确要求保存风险草稿",
        quality_override_reason="用户确认先保存风险草稿，后续补研究",
    )
    replay = record_content_headline_draft(
        db_path,
        request_id="content-headline-draft-20260503-124500",
        project_id=project["project_id"],
        title="风险草稿",
        body="证据不足的风险草稿正文。",
        self_review={"has_core_question": True},
        revision_notes="用户明确要求风险草稿",
        created_by="hermes",
        reason="用户明确要求保存风险草稿",
        quality_override_reason="用户确认先保存风险草稿，后续补研究",
    )

    assert blocked["status"] == "blocked"
    assert blocked["reason"] == "needs_research"
    assert blocked["draft_recorded"] is False
    assert blocked["receipt"] == {}
    assert blocked["next_suggested_action"] == "enrich_research"
    assert override["status"] == "ok"
    assert override["draft_quality_state"] == "risk_override"
    assert override["quality_override_reason"] == "用户确认先保存风险草稿，后续补研究"
    assert override["receipt"]["draft_quality_state"] == "risk_override"
    assert replay["idempotent_replay"] is True
    assert replay["version"] == override["version"]

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT self_review_json FROM content_headline_drafts WHERE project_id = ?",
            (project["project_id"],),
        ).fetchall()

    assert len(rows) == 1
    review_payload = json.loads(rows[0][0])
    assert review_payload["content_workspace_quality_gate"]["draft_quality_state"] == "risk_override"
    assert review_payload["content_workspace_quality_gate"]["requires_review"] is True
