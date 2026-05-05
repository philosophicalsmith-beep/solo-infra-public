"""Skill loader tests."""

from pathlib import Path

import pytest

from solo_agent.core.skill_loader import load_skill


def test_daily_briefing_skill_is_marked_legacy_compatibility():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill(
        "daily-briefing",
        str(skills_dir),
    )

    assert skill["description"] == "legacy 日报预演 skill（兼容旧 CLI 路径）"
    assert "legacy compatibility skill" in skill["body"]
    assert "get_event_clusters" in skill["tools_required"]
    assert "get_event_cluster_detail" in skill["tools_required"]


def test_event_followup_skill_declares_public_private_tool_phases():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill(
        "event-followup",
        str(skills_dir),
    )

    assert skill["tools_required"] == [
        "web_search",
        "get_articles",
        "get_event_clusters",
        "get_event_cluster_detail",
        "get_article_detail",
        "find_related_historical_events",
        "search_private_knowledge_base",
    ]
    assert skill["tool_phases"] == [
        {
            "name": "public_research",
            "tools": [
                "web_search",
                "get_articles",
                "get_event_clusters",
                "get_event_cluster_detail",
                "get_article_detail",
            ],
        },
        {
            "name": "private_synthesis",
            "tools": ["find_related_historical_events", "search_private_knowledge_base"],
        },
    ]
    assert skill["profiles_required"] == ["interests"]
    assert skill["staged_operator_contract"] == {
        "boundary_kind": "public_private_context_boundary",
        "operator_gate": "phase_summary_required",
        "private_phase_reason": "公开信息确认后，才允许带着事件摘要进入私有历史/KB 检索",
        "handoff_required": True,
        "phase_boundaries": [
            {
                "from_phase": "public_research",
                "to_phase": "private_synthesis",
                "approval_mode": "operator_summary",
                "required_summary_fields": [
                    "selected_event",
                    "why_it_matters",
                    "public_evidence",
                ],
            }
        ],
    }


def test_load_skill_defaults_profiles_and_normalizes_staged_operator_contract(tmp_path):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "demo.md").write_text(
        "---\n"
        "name: demo\n"
        "tools_required:\n"
        "  - web_search\n"
        "tool_phases:\n"
        "  - name: public_research\n"
        "    tools:\n"
        "      - web_search\n"
        "staged_operator_contract:\n"
        "  boundary_kind: public_private_context_boundary\n"
        "  operator_gate: phase_summary_required\n"
        "---\n\n"
        "body\n",
        encoding="utf-8",
    )

    skill = load_skill("demo", str(skills_dir))

    assert skill["profiles_required"] == ["interests"]
    assert skill["tool_phases"] == [
        {"name": "public_research", "tools": ["web_search"]},
    ]
    assert skill["staged_operator_contract"] == {
        "boundary_kind": "public_private_context_boundary",
        "operator_gate": "phase_summary_required",
        "private_phase_reason": "",
        "handoff_required": True,
        "phase_boundaries": [],
    }


def test_load_skill_rejects_phase_tools_outside_declared_tools(tmp_path):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "bad-skill.md").write_text(
        "---\n"
        "name: bad-skill\n"
        "tools_required:\n"
        "  - web_search\n"
        "tool_phases:\n"
        "  - name: private_synthesis\n"
        "    tools:\n"
        "      - search_private_knowledge_base\n"
        "---\n\n"
        "body\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="tool_phases 声明了未在 tools_required 中列出的工具"):
        load_skill("bad-skill", str(skills_dir))
