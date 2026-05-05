"""Vector repair tests."""

from pathlib import Path
from unittest.mock import MagicMock, patch


def test_find_archived_document_file_finds_year_month_archive(tmp_path):
    from knowledge_base.vector_repair import find_archived_document_file

    archive_root = tmp_path / "documents"
    target = archive_root / "2026" / "03" / "doc-1.md"
    target.parent.mkdir(parents=True)
    target.write_text("content", encoding="utf-8")

    found = find_archived_document_file(str(archive_root), "doc-1")

    assert found == target


def test_list_documents_missing_vectors_detects_incomplete_docs():
    from knowledge_base.vector_repair import list_documents_missing_vectors

    conn = MagicMock()
    collection = MagicMock()
    collection.get.side_effect = [
        {"ids": ["doc-1_chunk_0"]},
        {"ids": ["doc-2_chunk_0", "doc-2_chunk_1"]},
    ]

    with patch(
        "knowledge_base.vector_repair.list_documents",
        return_value=[
            {"id": "doc-1", "title": "缺向量", "chunk_count": 3},
            {"id": "doc-2", "title": "完整", "chunk_count": 2},
        ],
    ):
        missing = list_documents_missing_vectors(conn, collection, limit=10)

    assert len(missing) == 1
    assert missing[0]["id"] == "doc-1"
    assert missing[0]["vector_chunk_count"] == 1


def test_repair_stored_vectors_repairs_candidate(tmp_path):
    from knowledge_base.vector_repair import repair_stored_vectors

    archive_root = tmp_path / "documents"
    archive_file = archive_root / "2026" / "03" / "doc-1.md"
    archive_file.parent.mkdir(parents=True)
    archive_file.write_text(
        "---\nurl: https://example.com\n---\n\n正文内容",
        encoding="utf-8",
    )

    collection = MagicMock()
    conn = MagicMock()
    config = {
        "archive_documents_path": str(archive_root),
        "siliconflow_api_key": "sk-test",
    }

    with patch(
        "knowledge_base.vector_repair.list_documents_missing_vectors",
        return_value=[{"id": "doc-1", "title": "测试文档", "chunk_count": 1}],
    ):
        with patch("knowledge_base.vector_repair.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.vector_repair.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.vector_repair.update_document_chunk_count") as mock_update:
                    result = repair_stored_vectors(conn, collection, config)

    assert result == {"scanned": 1, "repaired": 1, "failed": 0, "skipped": 0}
    collection.delete.assert_called_once_with(where={"document_id": "doc-1"})
    collection.add.assert_called_once()
    mock_update.assert_called_once_with(conn, "doc-1", 1)
