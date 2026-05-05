"""Compatibility checks for the extracted event cluster entity helpers."""

from services.app import event_cluster_entities, event_cluster_hints


def test_event_cluster_entities_module_exports_core_helpers():
    assert callable(event_cluster_entities.extract_entity_hints)
    assert callable(event_cluster_entities.primary_entity_from_hints)


def test_event_cluster_entities_module_matches_existing_entity_behavior():
    entity_hints = event_cluster_entities.extract_entity_hints(
        title="Apple iPhone 18 begins age checks in the UK",
        content="Apple confirms the iPhone update will first ship in the UK.",
        strip_title_prefixes=event_cluster_hints._strip_title_prefixes,
        content_compare_limit=event_cluster_hints.CONTENT_COMPARE_LIMIT,
        extract_model_hints=event_cluster_hints._extract_model_hints,
        extract_shadow_lexical_tokens=event_cluster_hints._extract_shadow_lexical_tokens,
    )

    assert entity_hints["orgs"] == ["apple"]
    assert "iphone" in entity_hints["products"]
    assert entity_hints["countries_regions"] == ["uk"]
    assert event_cluster_entities.primary_entity_from_hints(entity_hints) == "apple"


def test_event_cluster_hints_delegates_entity_extraction_to_module(monkeypatch):
    captured = {}

    def fake_extract_entity_hints(**kwargs):
        captured.update(kwargs)
        return {
            "orgs": ["apple"],
            "persons": [],
            "products": ["iphone"],
            "countries_regions": ["uk"],
        }

    monkeypatch.setattr(event_cluster_entities, "extract_entity_hints", fake_extract_entity_hints)

    entity_hints = event_cluster_hints._extract_entity_hints(
        "Apple iPhone 18 begins age checks in the UK",
        "Apple confirms the iPhone update will first ship in the UK.",
    )

    assert entity_hints["orgs"] == ["apple"]
    assert captured["title"] == "Apple iPhone 18 begins age checks in the UK"
    assert captured["content"].startswith("Apple confirms")
    assert captured["strip_title_prefixes"] is event_cluster_hints._strip_title_prefixes
    assert captured["content_compare_limit"] == event_cluster_hints.CONTENT_COMPARE_LIMIT
    assert captured["extract_model_hints"] is event_cluster_hints._extract_model_hints
    assert captured["extract_shadow_lexical_tokens"] is event_cluster_hints._extract_shadow_lexical_tokens