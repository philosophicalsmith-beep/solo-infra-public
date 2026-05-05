"""Topic research skill tests."""

from pathlib import Path

from solo_agent.core.skill_loader import load_skill


def test_topic_research_skill_declares_topic_tools():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill("topic-research", str(skills_dir))

    assert "upsert_topic_watchlist" in skill["tools_required"]
    assert "preview_topic_research" in skill["tools_required"]
    assert "execute_topic_research" in skill["tools_required"]


def test_monthly_topic_landscape_skill_declares_watchlist_tools():
    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    skill = load_skill("monthly-topic-landscape", str(skills_dir))

    assert "get_topic_watchlist_registry" in skill["tools_required"]
    assert "upsert_topic_watchlist" in skill["tools_required"]
    assert "execute_monthly_topic_landscape" in skill["tools_required"]
