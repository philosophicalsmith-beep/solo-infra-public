"""Compatibility checks for extracted shadow window helpers."""

from solo_agent.tools import briefing_shadow
from solo_agent.tools import briefing_shadow_window


def test_briefing_shadow_window_module_exports_core_helpers():
    assert callable(briefing_shadow_window._prepare_window_articles)
    assert callable(briefing_shadow_window._order_daily_candidate_clusters)
    assert callable(briefing_shadow_window._representative_cluster_meta_by_article_id)
    assert callable(briefing_shadow_window._build_daily_window_audit)
    assert callable(briefing_shadow_window._build_shadow_daily_batches)


def test_briefing_shadow_window_module_preserves_published_desc_order():
    articles = briefing_shadow_window._prepare_window_articles(
        [
            {"id": "a1", "title": "older", "published": 10},
            {"id": "a2", "title": "newer", "published": 20},
        ],
        dedup_title_threshold=0.8,
    )

    assert [article["id"] for article in articles] == ["a2", "a1"]


def test_order_daily_candidate_clusters_breaks_ties_deterministically():
    articles_by_id = {
        "a1": {"id": "a1", "published": 100},
        "a2": {"id": "a2", "published": 100},
    }
    clusters = [
        {
            "event_id": "event-2",
            "representative_article_id": "a2",
            "cluster_size": 1,
            "members": [{"article_id": "a2"}],
        },
        {
            "event_id": "event-1",
            "representative_article_id": "a1",
            "cluster_size": 1,
            "members": [{"article_id": "a1"}],
        },
    ]

    ordered = briefing_shadow_window._order_daily_candidate_clusters(clusters, articles_by_id)
    reversed_ordered = briefing_shadow_window._order_daily_candidate_clusters(list(reversed(clusters)), articles_by_id)

    assert [cluster["representative_article_id"] for cluster in ordered] == ["a1", "a2"]
    assert [cluster["representative_article_id"] for cluster in reversed_ordered] == ["a1", "a2"]


def test_prepare_window_articles_filters_only_obvious_promotions():
    articles = briefing_shadow_window._prepare_window_articles(
        [
            {"id": "a1", "title": "本周 AI 芯片价格战升级", "published": 30},
            {"id": "a2", "title": "今晚限时优惠：云主机折扣码汇总", "published": 40},
            {"id": "a3", "title": "英超转播权谈判再起波澜", "published": 20},
        ],
        dedup_title_threshold=0.8,
    )

    assert [article["id"] for article in articles] == ["a1", "a3"]


def test_obvious_promo_filter_does_not_drop_normal_news_with_promo_terms():
    assert briefing_shadow_window._looks_like_obvious_promo(
        {
            "title": "美国司法部起诉 coupon fraud 团伙",
            "source": "NYT",
            "url": "https://example.com/news/coupon-fraud",
        }
    ) is False
    assert briefing_shadow_window._looks_like_obvious_promo(
        {
            "title": "黑五销售额创新高，亚马逊称北美订单增长 18%",
            "source": "Reuters",
            "url": "https://example.com/news/black-friday-sales",
        }
    ) is False
    assert briefing_shadow_window._looks_like_obvious_promo(
        {
            "title": "今晚限时优惠：云主机折扣码汇总",
            "source": "DealSite",
            "url": "https://deal.example/coupon",
        }
    ) is True


def test_briefing_shadow_delegates_window_helpers_to_module(monkeypatch):
    captured = {}

    def fake_representative_cluster_meta_by_article_id(
        clusters,
        articles_by_id,
        include_serial_digest=False,
        serial_handoff_history=None,
        *,
        build_serial_batch_digest=None,
    ):
        captured["meta"] = {
            "clusters": list(clusters),
            "articles_by_id": dict(articles_by_id),
            "include_serial_digest": include_serial_digest,
            "serial_handoff_history": list(serial_handoff_history or []),
            "build_serial_batch_digest": build_serial_batch_digest,
        }
        return {"a1": {"event_id": "event-1"}}

    def fake_build_shadow_daily_batches(
        full_window_clusters,
        articles_by_id,
        batch_size,
        *,
        order_daily_candidate_clusters=None,
    ):
        captured["batches"] = {
            "clusters": list(full_window_clusters),
            "articles_by_id": dict(articles_by_id),
            "batch_size": batch_size,
            "order_daily_candidate_clusters": order_daily_candidate_clusters,
        }
        return [{"batch_index": 1}]

    monkeypatch.setattr(
        briefing_shadow_window,
        "_representative_cluster_meta_by_article_id",
        fake_representative_cluster_meta_by_article_id,
    )
    monkeypatch.setattr(
        briefing_shadow_window,
        "_build_shadow_daily_batches",
        fake_build_shadow_daily_batches,
    )

    meta = briefing_shadow._representative_cluster_meta_by_article_id(
        [{"event_id": "event-1", "representative_article_id": "a1", "members": []}],
        {"a1": {"id": "a1"}},
        include_serial_digest=True,
        serial_handoff_history=[{"items": []}],
    )
    batches = briefing_shadow._build_shadow_daily_batches(
        [{"event_id": "event-1"}],
        {"a1": {"id": "a1"}},
        3,
    )

    assert meta == {"a1": {"event_id": "event-1"}}
    assert batches == [{"batch_index": 1}]
    assert captured["meta"]["include_serial_digest"] is True
    assert callable(captured["meta"]["build_serial_batch_digest"])
    assert callable(captured["batches"]["order_daily_candidate_clusters"])
