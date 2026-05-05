"""Quota wiring tests for briefing_shadow helpers."""

from solo_agent.tools import briefing_shadow


def test_get_max_daily_resolver_articles_consumes_spine_quota(monkeypatch):
    monkeypatch.setattr(
        briefing_shadow,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {"max_daily_resolver_articles": 4},
    )

    result = briefing_shadow._get_max_daily_resolver_articles(
        {"event_resolver": {"max_daily_resolver_articles": 1}}
    )

    assert result == 4


def test_get_max_daily_resolver_articles_falls_back_when_spine_quota_missing(monkeypatch):
    monkeypatch.setattr(
        briefing_shadow,
        "resolve_runtime_quota",
        lambda domain, **kwargs: {},
    )

    result = briefing_shadow._get_max_daily_resolver_articles(
        {"event_resolver": {"max_daily_resolver_articles": 2}}
    )

    assert result == 2
