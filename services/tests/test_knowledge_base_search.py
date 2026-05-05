"""Tests for private knowledge-base search wrapper."""

from services.app.knowledge_base_search import search_private_knowledge_base


def test_search_private_knowledge_base_returns_disabled_when_embedding_key_missing(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()

    result = search_private_knowledge_base(
        "MCP protocol",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="",
    )

    assert result["status"] == "disabled"
    assert result["error"] == "embedding_api_key_missing"
    assert result["results"] == []


def test_search_private_knowledge_base_normalizes_results(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()
    captured = {}

    class FakeConnection:
        def close(self):
            captured["closed"] = True

    def fake_open_db(path):
        captured["db_path"] = path
        return FakeConnection()

    def fake_open_vector_store(path, *, collection_name):
        captured["vector_store_path"] = path
        captured["collection_name"] = collection_name
        return object()

    def fake_search(*, query, conn, collection, api_key, model, base_url, top_k, filters, read_only):
        captured["query"] = query
        captured["api_key"] = api_key
        captured["model"] = model
        captured["base_url"] = base_url
        captured["top_k"] = top_k
        captured["filters"] = filters
        captured["read_only"] = read_only
        assert conn is not None
        assert collection is not None
        return [
            {
                "title": "MCP briefing note",
                "document_id": "doc-1",
                "text": "A long private knowledge snippet",
                "score": 0.87,
                "source_type": "daily_briefing_archive",
                "authority_level": "raw",
                "metadata": {"source_type": "daily_briefing_archive", "run_id": "run-1"},
            }
        ]

    result = search_private_knowledge_base(
        "MCP protocol",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="embed-key",
        embedding_model="bge-m3",
        embedding_base_url="https://embed.example.com",
        top_k=3,
        filters={"source_type": "daily_briefing_archive"},
        open_db_fn=fake_open_db,
        open_vector_store_fn=fake_open_vector_store,
        search_fn=fake_search,
    )

    assert captured == {
        "db_path": str(db_path),
        "vector_store_path": str(vector_store_path),
        "collection_name": "knowledge_base",
        "query": "MCP protocol",
        "api_key": "embed-key",
        "model": "bge-m3",
        "base_url": "https://embed.example.com",
        "top_k": 3,
        "filters": {"source_type": "daily_briefing_archive"},
        "read_only": True,
        "closed": True,
    }
    assert result == {
        "status": "ok",
        "query": "MCP protocol",
        "search_mode": "vector_semantic",
        "diagnostics": {
            "search_mode": "vector_semantic",
            "zero_score_count": 0,
            "low_relevance_count": 0,
            "scoring_note": "score comes from the vector backend; score=0 is treated as low relevance, not as a confident match.",
        },
        "result_count": 1,
        "results": [
            {
                "title": "MCP briefing note",
                "document_id": "doc-1",
                "snippet": "A long private knowledge snippet",
                "score": 0.87,
                "search_mode": "vector_semantic",
                "scoring_reason": "vector_similarity",
                "relevance_label": "normal",
                "data_quality_flags": [],
                "source_type": "daily_briefing_archive",
                "authority_level": "raw",
                "object_type": "",
                "source_refs": [],
                "promotion_status": "unreviewed",
                "metadata": {
                    "source_type": "daily_briefing_archive",
                    "run_id": "run-1",
                    "authority_level": "raw",
                    "promotion_status": "unreviewed",
                },
            }
        ],
    }


def test_search_private_knowledge_base_exposes_ckr_metadata(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()

    result = search_private_knowledge_base(
        "claim query",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="embed-key",
        open_db_fn=lambda path: type("FakeConnection", (), {"close": lambda self: None})(),
        open_vector_store_fn=lambda path, *, collection_name: object(),
        search_fn=lambda **kwargs: [
            {
                "title": "Claim page",
                "document_id": "doc-1",
                "text": "claim text",
                "score": 0.91,
                "source_type": "daily_briefing_archive",
                "authority_level": "compiled",
                "object_type": "claim",
                "source_refs": [{"document_id": "doc-1"}],
                "metadata": {"source_type": "daily_briefing_archive"},
            }
        ],
    )

    assert result["results"][0]["object_type"] == "claim"
    assert result["results"][0]["source_refs"] == [{"document_id": "doc-1"}]


def test_search_private_knowledge_base_derives_compiled_authority_for_wiki_results(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()

    result = search_private_knowledge_base(
        "wiki query",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="embed-key",
        open_db_fn=lambda path: type("FakeConnection", (), {"close": lambda self: None})(),
        open_vector_store_fn=lambda path, *, collection_name: object(),
        search_fn=lambda **kwargs: [
            {
                "title": "Wiki page",
                "document_id": "wiki-1",
                "text": "compiled text",
                "score": 0.91,
                "source_type": "wiki_compiled",
                "metadata": {"promotion_status": "unreviewed"},
            }
        ],
    )

    assert result["results"][0]["source_type"] == "wiki_compiled"
    assert result["results"][0]["authority_level"] == "compiled"
    assert result["results"][0]["promotion_status"] == "unreviewed"


def test_search_private_knowledge_base_preserves_top_level_metadata_semantics(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()

    result = search_private_knowledge_base(
        "promoted wiki query",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="embed-key",
        open_db_fn=lambda path: type("FakeConnection", (), {"close": lambda self: None})(),
        open_vector_store_fn=lambda path, *, collection_name: object(),
        search_fn=lambda **kwargs: [
            {
                "title": "Wiki page",
                "document_id": "wiki-2",
                "text": "compiled text",
                "score": 0.93,
                "source_type": "wiki_compiled",
                "authority_level": "promoted",
                "promotion_status": "published",
                "metadata": {"promotion_status": "unreviewed"},
            }
        ],
    )

    assert result["results"][0]["source_type"] == "wiki_compiled"
    assert result["results"][0]["authority_level"] == "promoted"
    assert result["results"][0]["promotion_status"] == "published"
    assert result["results"][0]["metadata"]["authority_level"] == "promoted"
    assert result["results"][0]["metadata"]["promotion_status"] == "published"


def test_search_private_knowledge_base_marks_zero_score_test_noise_low_relevance(tmp_path):
    db_path = tmp_path / "knowledge_base.db"
    vector_store_path = tmp_path / "vectors"
    db_path.write_text("placeholder", encoding="utf-8")
    vector_store_path.mkdir()

    result = search_private_knowledge_base(
        "咖啡",
        db_path=str(db_path),
        vector_store_path=str(vector_store_path),
        embedding_api_key="embed-key",
        open_db_fn=lambda path: type("FakeConnection", (), {"close": lambda self: None})(),
        open_vector_store_fn=lambda path, *, collection_name: object(),
        search_fn=lambda **kwargs: [
            {
                "title": "Telegram heartbeat 测试数据",
                "document_id": "doc-test",
                "text": "heartbeat test message，不是咖啡相关知识。",
                "score": 0,
                "source_type": "telegram",
                "metadata": {"source_channel": "telegram"},
            }
        ],
    )

    item = result["results"][0]
    assert result["diagnostics"]["zero_score_count"] == 1
    assert result["diagnostics"]["low_relevance_count"] == 1
    assert item["score"] == 0
    assert item["scoring_reason"] == "zero_score_from_vector_backend_low_relevance"
    assert item["relevance_label"] == "low"
    assert item["data_quality_flags"] == ["possible_test_or_heartbeat_data", "telegram_source"]
