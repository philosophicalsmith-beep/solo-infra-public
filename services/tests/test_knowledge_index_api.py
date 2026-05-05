from unittest.mock import patch

from services.knowledge.index_api import refresh_index


def test_refresh_index_forwards_batch_size_and_runtime_config():
    conn = object()
    expected = {"dirty_count": 1, "flags_cleared": 1}

    with patch(
        "services.app.knowledge.index_sync.refresh_index",
        return_value=expected,
    ) as mock_refresh:
        result = refresh_index(
            conn,
            batch_size=64,
            runtime_config={"existing": "value"},
            chroma_path="/tmp/vectors",
            embedding_api_key="sk-embed",
            embedding_base_url="https://embed.example/v1",
        )

    assert result == expected
    assert mock_refresh.call_args.kwargs == {
        "batch_size": 64,
        "runtime_config": {
            "existing": "value",
            "vector_store_path": "/tmp/vectors",
            "embedding_api_key": "sk-embed",
            "embedding_base_url": "https://embed.example/v1",
        },
    }
