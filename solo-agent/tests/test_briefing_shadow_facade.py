"""Tests for shadow facade synchronization helpers."""

import solo_agent.tools.briefing_shadow_facade as briefing_shadow_facade


def test_sync_shadow_dependencies_updates_underlying_shadow_module():
    def fake_prepare_articles(**kwargs):
        return []

    def fake_render_briefing(*args, **kwargs):
        return "preview"

    briefing_shadow_facade.sync_shadow_dependencies(
        {
            "prepare_briefing_articles": fake_prepare_articles,
            "render_briefing": fake_render_briefing,
        }
    )

    assert briefing_shadow_facade._shadow.prepare_briefing_articles is fake_prepare_articles
    assert briefing_shadow_facade._shadow.render_briefing is fake_render_briefing


def test_shadow_facade_delegates_to_underlying_functions(monkeypatch):
    monkeypatch.setattr(
        briefing_shadow_facade._shadow,
        "prepare_shadow_daily_plan",
        lambda *args, **kwargs: {"entry": "daily-plan", "args": args, "kwargs": kwargs},
    )
    monkeypatch.setattr(
        briefing_shadow_facade._shadow,
        "_build_shadow_relation_llm_judgements",
        lambda *args, **kwargs: [{"entry": "relation-llm", "args": args, "kwargs": kwargs}],
    )

    assert briefing_shadow_facade.prepare_shadow_daily_plan("fact.db", run_id="run-1") == {
        "entry": "daily-plan",
        "args": ("fact.db",),
        "kwargs": {"run_id": "run-1"},
    }
    assert briefing_shadow_facade.build_shadow_relation_llm_judgements("pairs") == [
        {"entry": "relation-llm", "args": ("pairs",), "kwargs": {}}
    ]


def test_resolve_export_returns_known_shadow_alias():
    assert (
        briefing_shadow_facade.resolve_export("_prepare_window_articles")
        is briefing_shadow_facade.prepare_window_articles
    )


def test_call_with_dependencies_syncs_before_delegate(monkeypatch):
    def fake_prepare_articles(**kwargs):
        return []

    monkeypatch.setattr(
        briefing_shadow_facade._shadow,
        "prepare_shadow_daily_plan",
        lambda *args, **kwargs: briefing_shadow_facade._shadow.prepare_briefing_articles,
    )

    delegated = briefing_shadow_facade.call_with_dependencies(
        "prepare_shadow_daily_plan",
        {"prepare_briefing_articles": fake_prepare_articles},
        "fact.db",
        run_id="run-2",
    )

    assert delegated is fake_prepare_articles