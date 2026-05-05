from unittest.mock import patch


def test_hybrid_merges_both_sources():
    from knowledge_base.retriever import hybrid_search

    with patch(
        "knowledge_base.retriever.fts_search",
        return_value=[
            {"document_id": "doc-a", "title": "Alpha", "score": 0.6},
            {"document_id": "doc-b", "title": "Beta", "score": 0.4},
        ],
    ):
        with patch(
            "knowledge_base.retriever._vector_search",
            return_value=[
                {"document_id": "doc-a", "title": "Alpha", "score": 0.9},
                {"document_id": "doc-c", "title": "Gamma", "score": 0.8},
            ],
            create=True,
        ):
            results = hybrid_search("/tmp/test.db", "/tmp/chroma", "long semantic question", top_k=10)

    assert [item["document_id"] for item in results[:3]] == ["doc-a", "doc-c", "doc-b"]
    assert results[0]["sources"] == ["fts", "vector"]


def test_simple_query_skips_vector():
    from knowledge_base.retriever import hybrid_search

    with patch(
        "knowledge_base.retriever.fts_search",
        return_value=[{"document_id": "doc-a", "title": "Alpha", "score": 0.7}],
    ) as mock_fts:
        with patch("knowledge_base.retriever._vector_search", create=True) as mock_vector:
            results = hybrid_search("/tmp/test.db", "/tmp/chroma", "python", top_k=5)

    assert mock_fts.called is True
    assert mock_vector.called is False
    assert results == [{"document_id": "doc-a", "title": "Alpha", "score": 0.7, "sources": ["fts"]}]


def test_hybrid_deduplicates_results():
    from knowledge_base.retriever import hybrid_search

    with patch(
        "knowledge_base.retriever.fts_search",
        return_value=[
            {"document_id": "doc-a", "title": "Alpha", "score": 0.55},
            {"document_id": "doc-b", "title": "Beta", "score": 0.45},
        ],
    ):
        with patch(
            "knowledge_base.retriever._vector_search",
            return_value=[
                {"document_id": "doc-a", "title": "Alpha", "score": 0.95},
                {"document_id": "doc-b", "title": "Beta", "score": 0.7},
            ],
            create=True,
        ):
            results = hybrid_search("/tmp/test.db", "/tmp/chroma", "semantic retrieval question", top_k=10)

    doc_ids = [item["document_id"] for item in results]
    assert doc_ids.count("doc-a") == 1
    assert doc_ids.count("doc-b") == 1


def test_hybrid_search_applies_lightweight_rerank():
    from knowledge_base.retriever import hybrid_search

    with patch(
        "knowledge_base.retriever.fts_search",
        return_value=[
            {
                "document_id": "doc-a",
                "title": "系统设计综述",
                "text": "泛化系统设计。",
                "score": 0.82,
                "authority_level": "raw",
            },
            {
                "document_id": "doc-b",
                "title": "Hermes 前台权限",
                "text": "说明 Hermes 前台权限边界。",
                "score": 0.79,
                "authority_level": "promoted",
            },
        ],
    ):
        with patch(
            "knowledge_base.retriever._vector_search",
            return_value=[],
            create=True,
        ):
            results = hybrid_search("/tmp/test.db", "/tmp/chroma", "Hermes 前台权限", top_k=5)

    assert [item["document_id"] for item in results[:2]] == ["doc-b", "doc-a"]
