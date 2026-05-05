"""Tests for shadow-only embedding helpers."""

from solo_agent.core.shadow_embedding import build_shadow_embedding_text, cosine_similarity


def test_build_shadow_embedding_text_uses_title_and_normalized_entities():
    text = build_shadow_embedding_text(
        "苹果 iPhone 18 在英国引入强制年龄验证",
        {
            "orgs": ["apple"],
            "persons": [],
            "products": ["iphone"],
            "countries_regions": ["uk"],
        },
    )

    assert "苹果 iPhone 18 在英国引入强制年龄验证" in text
    assert "orgs: apple" in text
    assert "products: iphone" in text
    assert "countries_regions: uk" in text


def test_cosine_similarity_handles_basic_vectors():
    assert round(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 4) == 1.0
    assert round(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 4) == 0.0
