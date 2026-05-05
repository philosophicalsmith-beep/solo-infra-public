"""Compatibility checks for the extracted event cluster signal helpers."""

from services.app import event_cluster_hints, event_cluster_lexical, event_cluster_signals


def test_event_cluster_signals_module_exports_core_helpers():
    assert callable(event_cluster_signals._prepare_article)
    assert callable(event_cluster_signals.extract_event_quality_hints)
    assert callable(event_cluster_signals._token_similarity)


def test_event_cluster_signals_module_matches_existing_hint_shape():
    article = {
        "id": "a1",
        "title": "Apple iPhone 18 begins age checks in the UK",
        "content": "Apple confirms the iPhone update will first ship in the UK.",
        "published": 2_000_000_000,
    }

    prepared = event_cluster_signals._prepare_article(article)
    hints = event_cluster_signals.extract_event_quality_hints(article["title"], article["content"])

    assert prepared["_primary_entity"] == "apple"
    assert prepared["_entity_hints"]["countries_regions"] == ["uk"]
    assert hints["primary_entity"] == "apple"
    assert "iphone" in hints["entity_hints"]["products"]


def test_event_cluster_hints_delegates_signal_helpers_to_module(monkeypatch):
    captured = {}

    def fake_prepare_article(article):
        captured["article"] = article
        return {"id": article["id"], "_primary_entity": "apple"}

    def fake_extract_event_quality_hints(title, content=""):
        captured["title"] = title
        captured["content"] = content
        return {"primary_entity": "apple", "entity_hints": {"orgs": ["apple"]}}

    monkeypatch.setattr(event_cluster_signals, "_prepare_article", fake_prepare_article)
    monkeypatch.setattr(event_cluster_signals, "extract_event_quality_hints", fake_extract_event_quality_hints)

    prepared = event_cluster_hints._prepare_article(
        {
            "id": "a1",
            "title": "Apple iPhone 18 begins age checks in the UK",
            "content": "Apple confirms the iPhone update will first ship in the UK.",
        }
    )
    hints = event_cluster_hints.extract_event_quality_hints(
        "Apple iPhone 18 begins age checks in the UK",
        "Apple confirms the iPhone update will first ship in the UK.",
    )

    assert prepared == {"id": "a1", "_primary_entity": "apple"}
    assert hints["primary_entity"] == "apple"
    assert captured["article"]["id"] == "a1"
    assert captured["title"] == "Apple iPhone 18 begins age checks in the UK"
    assert captured["content"].startswith("Apple confirms")


def test_event_cluster_signals_delegates_lexical_helpers_to_module(monkeypatch):
    captured = {}

    def fake_extract_title_tokens(text):
        captured["title"] = text
        return {"title-token"}

    def fake_extract_anchor_tokens(text):
        captured["anchor"] = text
        return {"anchor-token"}

    def fake_extract_content_tokens(text):
        captured["content"] = text
        return {"content-token"}

    def fake_extract_shadow_lexical_tokens(text):
        captured["shadow"] = text
        return {"shadow-token"}

    monkeypatch.setattr(event_cluster_lexical, "extract_title_tokens", fake_extract_title_tokens)
    monkeypatch.setattr(event_cluster_lexical, "extract_anchor_tokens", fake_extract_anchor_tokens)
    monkeypatch.setattr(event_cluster_lexical, "extract_content_tokens", fake_extract_content_tokens)
    monkeypatch.setattr(event_cluster_lexical, "extract_shadow_lexical_tokens", fake_extract_shadow_lexical_tokens)

    prepared = event_cluster_signals._prepare_article(
        {
            "id": "a1",
            "title": "Apple iPhone 18 begins age checks in the UK",
            "content": "Apple confirms the iPhone update will first ship in the UK.",
            "published": 2_000_000_000,
        }
    )
    hints = event_cluster_signals.extract_event_quality_hints(
        "Apple iPhone 18 begins age checks in the UK",
        "Apple confirms the iPhone update will first ship in the UK.",
    )

    assert prepared["_title_tokens"] == {"title-token"}
    assert prepared["_anchor_tokens"] == {"anchor-token"}
    assert prepared["_content_tokens"] == {"content-token"}
    assert hints["shadow_lexical_tokens"] == ["shadow-token"]
    assert captured == {
        "title": "Apple iPhone 18 begins age checks in the UK",
        "anchor": "Apple iPhone 18 begins age checks in the UK",
        "content": "Apple confirms the iPhone update will first ship in the UK.",
        "shadow": "Apple iPhone 18 begins age checks in the UK",
    }


def test_event_cluster_signals_marks_slash_roundup_titles_as_roundup():
    prepared = event_cluster_signals._prepare_article(
        {
            "id": "a1",
            "title": "早报｜国内五大手机厂商全线涨价/奇瑞宣布放1天春假，但要用年假来换/广州早茶新规：茶位费必须配茶、传统点心须24小时现制",
            "content": "国内五大手机厂商全线涨价；奇瑞宣布放1天春假；广州早茶新规。",
            "published": 2_000_000_000,
        }
    )

    assert prepared["_is_roundup_title"] is True
    assert prepared["_format_hint"] == "roundup"


def test_event_cluster_signals_marks_share_reduction_announcements_with_template_family():
    prepared = event_cluster_signals._prepare_article(
        {
            "id": "a1",
            "title": "百纳千成：股东拟减持不超1.1%公司股份",
            "content": "百纳千成公告称股东拟减持不超过1.1%公司股份。",
            "published": 2_000_000_000,
        }
    )

    assert prepared["_subject_hint"] == "百纳千成"
    assert prepared["_subject_template_family"] == "share_reduction_announcement"


def test_event_cluster_signals_marks_visual_guide_titles_as_explainers():
    prepared = event_cluster_signals._prepare_article(
        {
            "id": "a1",
            "title": "Claude Code Unpacked : A visual guide",
            "content": "Related ongoing threads: The Claude Code Source Leak.",
            "published": 2_000_000_000,
        }
    )

    assert prepared["_format_hint"] == "explainer"