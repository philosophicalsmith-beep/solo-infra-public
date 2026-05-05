"""Archive staging writer tests."""

from pathlib import Path

from services.app.archive_staging import export_archives


def test_export_archives_writes_markdown_files(tmp_path):
    staging_root = tmp_path / "staging"
    staging_root.mkdir()
    records = [
        {
            "article_id": "tag:google.com,2005:reader/item/abc",
            "title": "测试标题",
            "url": "https://example.com",
            "source": "来源",
            "published_at": "123",
            "score": 88,
            "ai_category": "AI",
            "summary": "摘要",
            "content": "正文",
            "tags": ["ai", "daily-briefing"],
            "archive_reason": "high_score",
            "promotion_status": "archived",
            "merged_ids": ["tag:google.com,2005:reader/item/abc"],
        }
    ]

    results = export_archives("run-1", records, str(staging_root))

    assert results[0]["status"] == "exported"
    exported_path = Path(results[0]["staging_path"])
    assert exported_path.exists()
    content = exported_path.read_text(encoding="utf-8")
    assert 'title: "测试标题"' in content
    assert "## 原文" in content


def test_export_archives_fails_when_staging_root_missing(tmp_path):
    records = [
        {
            "article_id": "a1",
            "title": "测试标题",
            "url": "https://example.com",
            "source": "来源",
            "published_at": "123",
            "score": 88,
            "ai_category": "AI",
            "summary": "摘要",
            "content": "正文",
            "tags": ["ai"],
            "archive_reason": "high_score",
            "promotion_status": "archived",
            "merged_ids": ["a1"],
        }
    ]

    results = export_archives("run-2", records, str(tmp_path / "missing-staging"))

    assert results[0]["status"] == "failed"
    assert "staging 根目录不存在" in results[0]["error_message"]
