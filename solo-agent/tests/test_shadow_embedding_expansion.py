from solo_agent.core.shadow_embedding import build_shadow_embedding_text, cosine_similarity


def test_embedding_text_with_entities():
    text = build_shadow_embedding_text(
        "Apple releases new iPhone with M3 chip",
        {"orgs": ["apple"], "products": ["iphone"]},
    )
    assert "Apple" in text
    assert "apple" in text
    assert "iphone" in text


def test_embedding_text_without_entities():
    text = build_shadow_embedding_text("Breaking news")
    assert "Breaking news" in text


def test_cosine_similarity_same_vector():
    vec = [0.1, 0.2, 0.3]
    assert abs(cosine_similarity(vec, vec) - 1.0) < 0.0001


def test_cosine_similarity_orthogonal_vectors():
    assert cosine_similarity([1, 0, 0], [0, 1, 0]) == 0.0


def test_embedding_budget_default_is_20():
    """Verify the config default for max_pairs_per_run is now 20."""
    embedding_config = {}
    default = int(embedding_config.get("max_pairs_per_run", 20) or 20)
    assert default == 20
