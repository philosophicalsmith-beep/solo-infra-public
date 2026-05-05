"""Staging import tests."""

from unittest.mock import MagicMock, patch

from knowledge_base.staging_import import parse_staging_markdown, poll_staging_import


def test_parse_staging_markdown_reads_frontmatter(tmp_path):
    file_path = tmp_path / "sample.md"
    file_path.write_text(
        """---
title: "测试标题"
url: "https://example.com"
tags:
  - "ai"
  - "daily-briefing"
archive_reason: "high_score"
---

# 测试标题

正文内容
""",
        encoding="utf-8",
    )

    metadata, body = parse_staging_markdown(file_path)

    assert metadata["title"] == "测试标题"
    assert metadata["tags"] == ["ai", "daily-briefing"]
    assert "正文内容" in body


def test_poll_staging_import_imports_and_moves_file(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    inbox.mkdir()
    file_path = inbox / "article.md"
    file_path.write_text(
        """---
title: "测试标题"
url: "https://example.com"
tags:
  - "ai"
score: "85"
ai_category: "AI Infra"
archive_reason: "high_score"
source_skill: "daily-briefing"
run_id: "20260324-064500-daily-briefing"
promotion_status: "promote_candidate"
---

# 测试标题

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
                with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                    with patch("knowledge_base.staging_import.save_document", return_value="doc-1") as mock_save:
                        result = poll_staging_import(MagicMock(), MagicMock(), config)

    assert result["imported"] == 1
    assert len(result["normalized_items"]) == 1
    assert result["normalized_items"][0]["content_hash"]
    assert result["normalized_items"][0]["provenance"]["file_name"] == "article.md"
    assert (processed / "article.md").exists()
    assert not (failed / "article.md").exists()
    mock_save.assert_called_once()
    saved_doc = mock_save.call_args.args[2]
    assert saved_doc["metadata"]["score"] == 85
    assert saved_doc["metadata"]["ai_category"] == "AI Infra"
    assert saved_doc["metadata"]["archive_reason"] == "high_score"
    assert saved_doc["metadata"]["source_skill"] == "daily-briefing"
    assert saved_doc["metadata"]["run_id"] == "20260324-064500-daily-briefing"
    assert saved_doc["metadata"]["promotion_status"] == "promote_candidate"
    assert saved_doc["metadata"]["staging_tags"] == ["ai"]


def test_poll_staging_import_moves_failed_files(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    inbox.mkdir()
    file_path = inbox / "broken.md"
    file_path.write_text("# 没有 frontmatter 也没关系", encoding="utf-8")

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", side_effect=ValueError("boom")):
            result = poll_staging_import(MagicMock(), MagicMock(), config)

    assert result["failed"] == 1
    assert (failed / "broken.md").exists()


def test_poll_staging_import_supports_custom_parent_paths(tmp_path):
    default_inbox = tmp_path / "inbox"
    default_processed = tmp_path / "processed"
    default_failed = tmp_path / "failed"
    parent_inbox = tmp_path / "parent-inbox"
    parent_processed = tmp_path / "parent-processed"
    parent_failed = tmp_path / "parent-failed"
    default_inbox.mkdir()
    parent_inbox.mkdir()
    file_path = parent_inbox / "parent-article.md"
    file_path.write_text(
        """---
title: "Parent 测试标题"
url: "https://example.com/parent"
tags:
  - "ai"
run_id: "20260327-parent-run"
---

# Parent 测试标题

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(default_inbox),
        "staging_processed_path": str(default_processed),
        "staging_failed_path": str(default_failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.staging_import.save_document", return_value="doc-parent"):
                    result = poll_staging_import(
                        MagicMock(),
                        MagicMock(),
                        config,
                        inbox_path=str(parent_inbox),
                        processed_path=str(parent_processed),
                        failed_path=str(parent_failed),
                    )

    assert result["imported"] == 1
    assert (parent_processed / "parent-article.md").exists()
    assert not (default_processed / "parent-article.md").exists()


def test_poll_staging_import_writes_receipt_and_staging_lane(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    receipts = tmp_path / "receipts"
    inbox.mkdir()
    file_path = inbox / "article.md"
    file_path.write_text(
        """---
title: "测试标题"
url: "https://example.com/receipt"
run_id: "20260327-parent-run"
---

# 测试标题

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.staging_import.save_document", return_value="doc-1") as mock_save:
                    result = poll_staging_import(
                        MagicMock(),
                        MagicMock(),
                        config,
                        metadata_overrides={"staging_lane": "parent_staging"},
                        receipts_path=str(receipts),
                    )

    assert result["imported"] == 1
    assert result["receipt_count"] == 1
    assert result["receipts"][0]["run_id"] == "20260327-parent-run"
    assert (receipts / "20260327-parent-run.json").exists()
    saved_doc = mock_save.call_args.args[2]
    assert saved_doc["metadata"]["staging_lane"] == "parent_staging"


def test_poll_staging_import_preserves_youtube_metadata_and_source_type(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    inbox.mkdir()
    file_path = inbox / "youtube-brief.md"
    file_path.write_text(
        """---
title: "Agent 工作流方法"
url: "https://www.youtube.com/watch?v=abc123"
source_type: "youtube_video_brief"
source_skill: "youtube-knowledge-intake"
channel_name: "Example Creator"
channel_id: "UC_TEST"
discovery_source: "channel_videos_page"
video_id: "abc123"
transcript_language: "英文"
qwen_base_url: "https://example.com/v1"
qwen_model: "qwen3-coder-next"
qwen_timeout_seconds: "120"
learning_value: "88"
archive_value: "91"
brief_generation_mode: "fallback"
brief_fallback_reason: "llm_read_timeout"
tags:
  - "youtube"
  - "agent"
---

# Agent 工作流方法

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.staging_import.save_document", return_value="doc-youtube") as mock_save:
                    result = poll_staging_import(MagicMock(), MagicMock(), config)

    assert result["imported"] == 1
    saved_doc = mock_save.call_args.args[2]
    assert saved_doc["source_type"] == "youtube_video_brief"
    assert saved_doc["metadata"]["source_skill"] == "youtube-knowledge-intake"
    assert saved_doc["metadata"]["channel_name"] == "Example Creator"
    assert saved_doc["metadata"]["channel_id"] == "UC_TEST"
    assert saved_doc["metadata"]["discovery_source"] == "channel_videos_page"
    assert saved_doc["metadata"]["video_id"] == "abc123"
    assert saved_doc["metadata"]["transcript_language"] == "英文"
    assert saved_doc["metadata"]["qwen_base_url"] == "https://example.com/v1"
    assert saved_doc["metadata"]["qwen_model"] == "qwen3-coder-next"
    assert saved_doc["metadata"]["qwen_timeout_seconds"] == "120"
    assert saved_doc["metadata"]["learning_value"] == "88"
    assert saved_doc["metadata"]["archive_value"] == "91"
    assert saved_doc["metadata"]["brief_generation_mode"] == "fallback"
    assert saved_doc["metadata"]["brief_fallback_reason"] == "llm_read_timeout"


def test_poll_staging_import_preserves_youtube_event_signal_metadata(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    inbox.mkdir()
    file_path = inbox / "youtube-event-brief.md"
    file_path.write_text(
        """---
title: "OpenAI 发布新模型能力更新"
url: "https://www.youtube.com/watch?v=event123"
source_type: "youtube_video_brief"
source_skill: "youtube-knowledge-intake"
channel_name: "OpenAI"
video_id: "event123"
event_signal_summary: "OpenAI 公布了新模型能力更新与发布时间窗口。"
time_sensitivity: "timely"
event_entities:
  - "OpenAI"
  - "model context window"
tags:
  - "youtube"
  - "ai"
---

# OpenAI 发布新模型能力更新

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.staging_import.save_document", return_value="doc-youtube-event") as mock_save:
                    result = poll_staging_import(MagicMock(), MagicMock(), config)

    assert result["imported"] == 1
    saved_doc = mock_save.call_args.args[2]
    assert saved_doc["metadata"]["event_signal_summary"] == "OpenAI 公布了新模型能力更新与发布时间窗口。"
    assert saved_doc["metadata"]["time_sensitivity"] == "timely"
    assert saved_doc["metadata"]["event_entities"] == ["OpenAI", "model context window"]


def test_poll_staging_import_preserves_topic_research_and_wiki_provenance_fields(tmp_path):
    inbox = tmp_path / "inbox"
    processed = tmp_path / "processed"
    failed = tmp_path / "failed"
    inbox.mkdir()
    file_path = inbox / "topic-research.md"
    file_path.write_text(
        """---
title: "AI Agent Observability"
url: "https://example.com/topic-research"
source_type: "topic_research_brief"
source_skill: "topic-research"
authority_level: "high"
watchlist_set: "ai-infra"
source_run_ids:
  - "topic-run-1"
  - "topic-run-2"
page_slug: "ai-agent-observability"
tags:
  - "research"
  - "agent"
---

# AI Agent Observability

正文内容
""",
        encoding="utf-8",
    )

    config = {
        "staging_inbox_path": str(inbox),
        "staging_processed_path": str(processed),
        "staging_failed_path": str(failed),
        "archive_documents_path": "",
        "siliconflow_api_key": "sk-test",
    }

    with patch("knowledge_base.staging_import.document_exists", return_value=False):
        with patch("knowledge_base.staging_import.chunk_text", return_value=["正文内容"]):
            with patch("knowledge_base.staging_import.embed_texts", return_value=[[0.1, 0.2]]):
                with patch("knowledge_base.staging_import.save_document", return_value="doc-topic") as mock_save:
                    result = poll_staging_import(
                        MagicMock(),
                        MagicMock(),
                        config,
                        metadata_overrides={"staging_lane": "topic_research_staging"},
                    )

    assert result["imported"] == 1
    saved_doc = mock_save.call_args.args[2]
    assert saved_doc["source_type"] == "topic_research_brief"
    assert saved_doc["metadata"]["source_skill"] == "topic-research"
    assert saved_doc["metadata"]["authority_level"] == "high"
    assert saved_doc["metadata"]["watchlist_set"] == "ai-infra"
    assert saved_doc["metadata"]["source_run_ids"] == ["topic-run-1", "topic-run-2"]
    assert saved_doc["metadata"]["page_slug"] == "ai-agent-observability"
    assert saved_doc["metadata"]["staging_lane"] == "topic_research_staging"
