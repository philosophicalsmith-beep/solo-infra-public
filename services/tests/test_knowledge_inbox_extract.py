import logging
import time

from knowledge_base.store import enqueue_knowledge_inbox_item, get_knowledge_inbox_item, init_db
from services.app.knowledge_pipeline.inbox_extract import run_inbox_extract_worker
from services.app.knowledge_process import archive_material_document


def test_extract_worker_promotes_url_item_to_document(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    archive_path = tmp_path / "archive"
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-1",
            "title": "异步知识摄取改造",
            "url": "https://example.com/inbox",
            "raw_content": "上下文摘要",
            "content_hash": "hash-article-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "抽取后的标题",
            "text": "这是抽取后的正文内容，用于 triage。",
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(archive_path)},
        limit=10,
    )

    assert report["claimed"] == 1
    assert report["done"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["document_id"] != ""
    assert inbox_item["title"] == "抽取后的标题"
    assert inbox_item["raw_content"] == "这是抽取后的正文内容，用于 triage。"
    doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    assert doc_count == 1
    conn.close()


def test_extract_worker_deduplicates_existing_documents(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    existing = archive_material_document(
        conn=conn,
        title="已存在长文",
        body="这是一篇已经存档过的长文内容。",
        source_type="telegram_longtext",
        provenance={"capture_mode": "manual_paste"},
        archive_path=str(tmp_path / "archive"),
    )
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-2",
            "title": "已存在长文",
            "raw_content": "这是一篇已经存档过的长文内容。",
            "content_hash": "hash-msg-2",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    assert report["done"] == 1
    assert report["duplicates"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["document_id"] == existing["document_id"]
    doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    assert doc_count == 1
    conn.close()


def test_extract_worker_dead_letters_telegram_image_without_vision_extract(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_image",
            "source_channel": "telegram",
            "source_item_id": "tg:7004:image:photo-uniq",
            "title": "Telegram 图片",
            "raw_content": "这段 caption 不应被当成图片正文成功。",
            "content_hash": "hash-tg-image-1",
            "provenance": {
                "telegram_update_id": 304,
                "telegram_chat_id": "12345",
                "telegram_message_id": "7004",
                "telegram_file_id": "photo-file-id",
                "telegram_file_unique_id": "photo-uniq",
                "attachment_kind": "image",
                "caption": "这段 caption 不应被当成图片正文成功。",
                "vision_extract_status": "pending",
            },
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        max_attempts=3,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["claimed"] == 1
    assert report["done"] == 0
    assert report["dead_letter"] == 1
    assert report["results"][0]["error_kind"] == "unsupported_vision_extract"
    assert report["results"][0]["error_category"] == "unsupported_content"
    assert report["results"][0]["max_attempts"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "dead_letter"
    assert inbox_item["triage_status"] == "pending"
    assert inbox_item["write_status"] == "pending"
    assert inbox_item["document_id"] == ""
    assert inbox_item["last_error"].startswith("unsupported_vision_extract:")
    assert inbox_item["provenance"]["last_error_kind"] == "unsupported_vision_extract"
    assert inbox_item["provenance"]["extract_error_kind"] == "unsupported_vision_extract"
    assert inbox_item["provenance"]["vision_extract_status"] == "unsupported"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    conn.close()


def test_extract_worker_localizes_foreign_material_before_triage(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-1",
            "title": "AI safety guidance",
            "raw_content": "This transcript explains attack acceleration and defensive guardrails.",
            "content_hash": "hash-yt-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.build_material_localization_runner",
        lambda runtime_config: (
            lambda *, title, body, source_type: {
                "title": "AI 安全指引",
                "body": "这份材料解释攻击加速风险与防护护栏。",
            }
        ),
        raising=False,
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"qwen_api_key": "sk-test"},
        limit=10,
    )

    assert report["done"] == 1
    assert report["localized_count"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["title"] == "AI 安全指引"
    assert inbox_item["raw_content"] == "这份材料解释攻击加速风险与防护护栏。"
    conn.close()


def test_extract_worker_skips_longform_video_lane_for_dedicated_worker(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_url",
            "source_channel": "telegram",
            "source_item_id": "yt-1",
            "title": "一条长视频",
            "url": "https://www.youtube.com/watch?v=abc",
            "content_hash": "hash-yt-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {"title": "should not run", "text": "should not run", "url": url},
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    row = conn.execute("SELECT lane, extract_status FROM knowledge_inbox").fetchone()
    assert report["claimed"] == 0
    assert row["lane"] == "longform_video"
    assert row["extract_status"] == "pending"
    conn.close()


def test_extract_worker_does_not_claim_longform_video_with_only_context_text(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_url",
            "source_channel": "telegram",
            "source_item_id": "yt-context-only",
            "title": "一条长视频",
            "url": "https://www.youtube.com/watch?v=context-only",
            "raw_content": "这条值得以后看。",
            "content_hash": "hash-yt-context-only",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    row = conn.execute("SELECT lane, extract_status FROM knowledge_inbox").fetchone()
    assert report["claimed"] == 0
    assert row["lane"] == "longform_video"
    assert row["extract_status"] == "pending"
    conn.close()


def test_extract_worker_uses_embedded_longform_transcript_without_url_refetch(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-transcript-url",
            "title": "AI safety guidance",
            "url": "https://www.youtube.com/watch?v=transcript-ready",
            "raw_content": "完整 transcript：第一段。第二段。第三段。",
            "content_hash": "hash-yt-transcript-url",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    assert report["done"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["raw_content"] == "完整 transcript：第一段。第二段。第三段。"
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_ready"
    conn.close()


def test_extract_worker_marks_interactive_verification_page_failed(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "tg-verify-1",
            "title": "长文渠道文章",
            "url": "https://mp.weixin.qq.com/s/verify-page",
            "raw_content": "补充上下文：这篇文章以后可能有用。",
            "content_hash": "hash-tg-verify-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "环境异常",
            "text": "环境异常，如需继续访问，请去验证后返回当前页面。",
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["triage_status"] == "pending"
    assert inbox_item["write_status"] == "pending"
    assert inbox_item["document_id"] == ""
    assert inbox_item["next_retry_at"] != ""
    assert inbox_item["provenance"]["last_error_kind"] == "blocked_page"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    conn.close()


def test_extract_worker_classifies_timeout_as_retryable_network_failure(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-timeout-1",
            "title": "会超时的网页",
            "url": "https://example.com/timeout",
            "content_hash": "hash-timeout-1",
        },
    )

    def raise_timeout(url):
        raise TimeoutError(f"fetch timed out: {url}")

    monkeypatch.setattr("services.app.knowledge_pipeline.inbox_extract.extract_from_url", raise_timeout)

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=1,
        timeout_retry_after_seconds=900,
        max_attempts=3,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert report["dead_letter"] == 0
    assert report["results"][0]["error_kind"] == "network_timeout"
    assert report["results"][0]["error_category"] == "network_timeout"
    assert report["results"][0]["max_attempts"] == 8
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["next_retry_at"] != ""
    assert inbox_item["provenance"]["last_error_kind"] == "network_timeout"
    assert inbox_item["provenance"]["last_error_category"] == "network_timeout"
    assert inbox_item["provenance"]["extract_retry_after_seconds"] == 900
    assert inbox_item["provenance"]["extract_max_attempts"] == 8
    conn.close()


def test_extract_worker_parser_error_uses_bounded_dead_letter_attempts(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-parser-1",
            "title": "无法解析的网页",
            "url": "https://example.com/parser",
            "content_hash": "hash-parser-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(RuntimeError(f"无法从网页中提取正文: {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=0,
        max_attempts=3,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert report["results"][0]["error_kind"] == "parser_error"
    assert report["results"][0]["error_category"] == "parser_error"
    assert report["results"][0]["max_attempts"] == 2
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["provenance"]["last_error_category"] == "parser_error"
    assert inbox_item["provenance"]["extract_max_attempts"] == 2

    conn.execute(
        """
        UPDATE knowledge_inbox
        SET extract_status = 'pending', next_retry_at = ''
        WHERE id = ?
        """,
        (enqueue_result["inbox_id"],),
    )
    conn.commit()

    second_report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=0,
        max_attempts=3,
    )
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert second_report["dead_letter"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "dead_letter"
    assert inbox_item["attempt_count"] == 2
    conn.close()


def test_extract_worker_marks_longform_without_transcript_failed(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-shell-1",
            "title": "看完这个视频",
            "url": "https://www.youtube.com/watch?v=no-transcript",
            "raw_content": "YouTube Terms Privacy Policy About Press Copyright Contact us Creators Advertise Developers",
            "content_hash": "hash-yt-shell-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["document_id"] == ""
    assert inbox_item["next_retry_at"] != ""
    assert inbox_item["provenance"]["last_error_kind"] == "transcript_missing"
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_missing"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    conn.close()


def test_extract_worker_marks_youtube_description_only_body_as_missing_transcript(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-description-only",
            "title": "看这个视频",
            "url": "https://www.youtube.com/watch?v=description-only",
            "raw_content": (
                "本期聊 AI 安全与部署策略。\n"
                "欢迎点赞、订阅并打开小铃铛。\n"
                "更多内容见简介区。"
            ),
            "content_hash": "hash-yt-description-only",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["provenance"]["last_error_kind"] == "transcript_missing"
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_missing"
    conn.close()


def test_extract_worker_accepts_short_youtube_transcript_without_transcript_keyword(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-short-transcript",
            "title": "short english body",
            "url": "https://www.youtube.com/watch?v=short2",
            "raw_content": (
                "First point explains the setup.\n"
                "Second point explains the method.\n"
                "Third point explains the result."
            ),
            "content_hash": "hash-yt-short-transcript",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["document_id"] != ""
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_ready"
    conn.close()


def test_extract_worker_accepts_real_transcript_even_with_cta_mentions(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "youtube_transcript",
            "source_channel": "youtube",
            "source_item_id": "yt-transcript-with-cta",
            "title": "视频正文",
            "url": "https://www.youtube.com/watch?v=real-transcript-with-cta",
            "raw_content": (
                "今天我们先讲核心结论。\n"
                "如果你喜欢这类内容欢迎点赞订阅。\n"
                "接着讲第二部分方法。\n"
                "相关链接我放在简介区。\n"
                "最后总结适用边界。"
            ),
            "content_hash": "hash-yt-transcript-with-cta",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError(f"should not fetch {url}")),
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["document_id"] != ""
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_ready"
    conn.close()


def test_extract_worker_marks_fetched_longform_shell_page_failed_when_claimed(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    archive_path = tmp_path / "archive"
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "hn-yt-shell",
            "title": "- YouTube",
            "url": "https://www.youtube.com/watch?v=shell-page",
            "raw_content": "订阅源上下文：这条视频以后可能有用。",
            "content_hash": "hash-hn-yt-shell",
        },
    )

    claimed = {"used": False}

    def fake_claim(conn, *, stage, worker_name, limit, allowed_lanes, extra_where_sql="", extra_params=(), max_attempts=0):
        if claimed["used"]:
            return []
        claimed["used"] = True
        item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
        assert item is not None
        return [item]

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.claim_knowledge_inbox_items",
        fake_claim,
    )
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "- YouTube",
            "text": "简介 新闻中心 版权 联系我们 创作者 刊登广告 开发者 条款 隐私 政策与安全 YouTube 的运作方式 测试新功能 © 2026 Google LLC",
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(archive_path)},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["document_id"] == ""
    assert inbox_item["next_retry_at"] != ""
    assert inbox_item["provenance"]["last_error_kind"] == "transcript_missing"
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_missing"
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    conn.close()


def test_extract_worker_marks_fetched_longform_blocked_page_failed_when_claimed(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "hn-yt-blocked",
            "title": "受限视频",
            "url": "https://www.youtube.com/watch?v=blocked-page",
            "raw_content": "订阅源上下文：这是一个受限视频。",
            "content_hash": "hash-hn-yt-blocked",
        },
    )

    claimed = {"used": False}

    def fake_claim(conn, *, stage, worker_name, limit, allowed_lanes, extra_where_sql="", extra_params=(), max_attempts=0):
        if claimed["used"]:
            return []
        claimed["used"] = True
        item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
        assert item is not None
        return [item]

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.claim_knowledge_inbox_items",
        fake_claim,
    )
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "Just a moment...",
            "text": "Checking if the site connection is secure. Verify you are human before continuing.",
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "failed"
    assert inbox_item["provenance"]["last_error_kind"] == "longform_blocked"
    assert inbox_item["provenance"]["longform_detail_status"] == "longform_blocked"
    conn.close()


def test_extract_worker_accepts_fetched_longform_transcript_with_cta_when_claimed(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "hn-yt-real-transcript",
            "title": "真实视频正文",
            "url": "https://www.youtube.com/watch?v=real-transcript",
            "raw_content": "订阅源上下文：这是一条值得处理的视频。",
            "content_hash": "hash-hn-yt-real-transcript",
        },
    )

    claimed = {"used": False}

    def fake_claim(conn, *, stage, worker_name, limit, allowed_lanes, extra_where_sql="", extra_params=(), max_attempts=0):
        if claimed["used"]:
            return []
        claimed["used"] = True
        item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
        assert item is not None
        return [item]

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.claim_knowledge_inbox_items",
        fake_claim,
    )
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "真实视频正文 - YouTube",
            "text": (
                "今天先讲核心结论。\n"
                "如果你喜欢这类内容欢迎点赞订阅。\n"
                "接着解释方法、边界和适用前提。\n"
                "更多链接我放在简介区。\n"
                "最后总结风险与建议。"
            ),
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
    )

    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert inbox_item is not None
    assert inbox_item["extract_status"] == "done"
    assert inbox_item["document_id"] != ""
    assert inbox_item["provenance"]["longform_detail_status"] == "transcript_ready"
    conn.close()


def test_extract_timeout_delays_retry_without_creating_knowledge_object(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "rss-timeout",
            "title": "会超时的网页",
            "url": "https://example.com/timeout",
            "content_hash": "hash-timeout",
        },
    )

    def raise_timeout(url):
        raise TimeoutError("Request timed out.")

    monkeypatch.setattr("services.app.knowledge_pipeline.inbox_extract.extract_from_url", raise_timeout)

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
        retry_after_seconds=120,
        timeout_retry_after_seconds=900,
        max_attempts=3,
    )

    row = conn.execute("SELECT extract_status, next_retry_at, document_id FROM knowledge_inbox").fetchone()
    assert report["failed"] == 1
    assert row["extract_status"] == "failed"
    assert row["next_retry_at"] != ""
    assert row["document_id"] == ""
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 0
    conn.close()


def test_extract_worker_times_out_one_item_and_continues_batch(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "rss-slow",
            "title": "慢网页",
            "url": "https://example.com/slow",
            "content_hash": "hash-slow",
        },
    )
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "rss-fast",
            "title": "快网页",
            "url": "https://example.com/fast",
            "content_hash": "hash-fast",
        },
    )

    def extract_with_slow_first(url):
        if url.endswith("/slow"):
            time.sleep(2)
        return {
            "title": "快网页正文",
            "text": "这是抽取后的可用正文，慢网页不应拖死后续条目。",
            "url": url,
            "extraction_method": "stub",
        }

    monkeypatch.setattr("services.app.knowledge_pipeline.inbox_extract.extract_from_url", extract_with_slow_first)

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={
            "archive_documents_path": str(tmp_path / "archive"),
            "knowledge_extract_item_timeout_seconds": 1,
        },
        limit=10,
        retry_after_seconds=120,
        timeout_retry_after_seconds=900,
        max_attempts=3,
    )

    rows = {
        row["source_item_id"]: row
        for row in conn.execute(
            "SELECT source_item_id, extract_status, next_retry_at, document_id FROM knowledge_inbox"
        ).fetchall()
    }
    assert report["claimed"] == 2
    assert report["failed"] == 1
    assert report["done"] == 1
    assert report["item_timeout_seconds"] == 1
    assert rows["rss-slow"]["extract_status"] == "failed"
    assert rows["rss-slow"]["next_retry_at"] != ""
    assert rows["rss-slow"]["document_id"] == ""
    assert rows["rss-fast"]["extract_status"] == "done"
    assert rows["rss-fast"]["document_id"] != ""
    assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    conn.close()


def test_extract_worker_keeps_feed_context_when_url_extract_is_low_quality(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-low-quality",
            "title": "AI 安全分析",
            "url": "https://example.com/low-quality",
            "raw_content": "这份材料讨论模型越狱、攻击链放大与企业防护策略。",
            "content_hash": "hash-article-low-quality",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "Example Domain",
            "text": (
                "URL Source: https://example.com/low-quality\n"
                "Warning: Target URL returned error 404: Not Found\n"
                "Markdown Content:\n"
                "Example Domain"
            ),
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    assert report["done"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["title"] == "AI 安全分析"
    assert inbox_item["raw_content"] == "这份材料讨论模型越狱、攻击链放大与企业防护策略。"
    conn.close()


def test_extract_worker_keeps_original_context_when_x_page_requires_javascript(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "tweet-login-wall",
            "title": "OpenAI 发布新图像模型",
            "url": "https://x.com/openai/status/1",
            "raw_content": "OpenAI 发布了新一代图像模型，并强调更强的编辑一致性。",
            "content_hash": "hash-tweet-login-wall",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "JavaScript 不可用。",
            "text": "我们检测到该浏览器已禁用 JavaScript。请启用 JavaScript 或切换到受支持的浏览器。帮助中心 服务条款 Cookie 政策 © 2026 X Corp.",
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    assert report["done"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["title"] == "OpenAI 发布新图像模型"
    assert inbox_item["raw_content"] == "OpenAI 发布了新一代图像模型，并强调更强的编辑一致性。"
    conn.close()


def test_extract_worker_trims_flash_rollup_boilerplate_from_extracted_material(tmp_path, monkeypatch):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-36kr-cleanup",
            "title": "宁德时代：钠电将在乘用车换电体系中率先搭载",
            "url": "https://36kr.com/newsflashes/3777395578982915?f=rss",
            "raw_content": "宁德时代首席技术官高焕表示，钠电将在乘用车换电体系中率先搭载。",
            "content_hash": "hash-article-36kr-cleanup",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: {
            "title": "宁德时代：钠电将在乘用车换电体系中率先搭载-36氪",
            "text": (
                "宁德时代首席技术官高焕今日表示，钠电已经走过了验证期，续航在增程车型上可以实现300公里、纯电车型500公里。"
                "今年底到明年上半年，宁德时代计划在乘用车换电体系中率先搭载，储能领域也会形成一定规模的供应。（财联社）原文链接\n"
                "昨天\n8点1氪丨张雪机车发布召回通告；哪吒汽车创始人已被列为“老赖”\n"
                "推送和解读前沿、有料的科技创投资讯\n"
                "聚焦全球优秀创业者，项目融资率接近97%，领跑行业"
            ),
            "url": url,
            "extraction_method": "stub",
        },
    )

    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=10,
    )

    assert report["done"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert "8点1氪" not in inbox_item["raw_content"]
    assert "推送和解读前沿" not in inbox_item["raw_content"]
    assert "原文链接" not in inbox_item["raw_content"]
    assert "钠电已经走过了验证期" in inbox_item["raw_content"]
    conn.close()


def test_build_material_localization_runner_truncates_body_before_llm(monkeypatch):
    from services.app.knowledge_pipeline import inbox_extract

    captured: dict[str, object] = {}

    def _fake_runtime(config):
        return {"model": "stub"}

    def _fake_call(*, model_cls, schema_name, messages, runtime):
        captured["schema_name"] = schema_name
        captured["runtime"] = runtime
        captured["messages"] = messages
        return model_cls(title="中文标题", body="中文正文")

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage._build_structured_triage_runtime",
        _fake_runtime,
    )
    monkeypatch.setattr(
        "services.app.knowledge_pipeline.semantic_triage._call_structured_triage_model",
        _fake_call,
    )

    runner = inbox_extract.build_material_localization_runner({"qwen_api_key": "sk-test"})
    assert runner is not None

    long_body = "A" * (inbox_extract.MAX_LOCALIZATION_BODY_CHARS + 321)
    result = runner(title="English title", body=long_body, source_type="youtube_transcript")

    assert result == {"title": "中文标题", "body": "中文正文"}
    user_message = captured["messages"][1]["content"]
    assert f"title: English title" in user_message
    assert "body:\n" in user_message
    assert long_body[: inbox_extract.MAX_LOCALIZATION_BODY_CHARS] in user_message
    assert long_body not in user_message


# ---------------------------------------------------------------------------
# Goal A: interactive lane priority + heartbeat logging
# ---------------------------------------------------------------------------

def test_extract_worker_processes_interactive_before_routine(tmp_path, monkeypatch):
    """Interactive telegram_text items must be claimed and processed before routine URL items."""
    conn = init_db(str(tmp_path / "knowledge.db"))
    processed_order: list[str] = []

    # Routine URL item — enqueued first so it would be "first" by created_at if lanes were equal
    routine_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "routine-url-1",
            "title": "订阅 RSS 材料",
            "url": "https://example.com/routine",
            "content_hash": "hash-routine-1",
        },
        now="2026-04-25T10:00:00+00:00",
    )

    # Interactive telegram_note — enqueued second, but should be processed first
    interactive_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "telegram",
            "source_item_id": "tg-note-1",
            "title": "Telegram 灵感",
            "raw_content": "这条笔记要优先处理。",
            "content_hash": "hash-tg-note-1",
        },
        now="2026-04-25T10:01:00+00:00",
    )

    original_extract = None

    def _tracking_extract(url: str) -> dict:
        processed_order.append(url)
        return {
            "title": f"抓取 {url}",
            "text": "这是抓取的正文，用于测试。",
            "url": url,
            "extraction_method": "stub",
        }

    monkeypatch.setattr("services.app.knowledge_pipeline.inbox_extract.extract_from_url", _tracking_extract)

    # Run with limit=1 — must pick the interactive item first
    report = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=1,
    )

    assert report["claimed"] == 1
    assert report["done"] == 1
    # Interactive item was processed first
    interactive_item = get_knowledge_inbox_item(conn, interactive_result["inbox_id"])
    routine_item = get_knowledge_inbox_item(conn, routine_result["inbox_id"])
    assert interactive_item is not None
    assert interactive_item["extract_status"] == "done"
    assert routine_item is not None
    assert routine_item["extract_status"] == "pending"

    # Run second time — routine item can now be processed (no starvation)
    report2 = run_inbox_extract_worker(
        conn=conn,
        runtime_config={"archive_documents_path": str(tmp_path / "archive")},
        limit=1,
    )
    assert report2["claimed"] == 1
    assert report2["done"] == 1
    routine_item = get_knowledge_inbox_item(conn, routine_result["inbox_id"])
    assert routine_item is not None
    assert routine_item["extract_status"] == "done"

    conn.close()


def test_extract_worker_heartbeat_result_includes_source_type_and_lane(tmp_path, monkeypatch):
    """Worker result entries carry inbox_id; structured log calls include source_type and lane."""
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "telegram",
            "source_item_id": "tg-hb-1",
            "title": "心跳测试",
            "raw_content": "测试正文，用于心跳日志验证。",
            "content_hash": "hash-hb-1",
        },
    )

    monkeypatch.setattr(
        "services.app.knowledge_pipeline.inbox_extract.extract_from_url",
        lambda url: (_ for _ in ()).throw(AssertionError("should not be called")),
    )

    log_records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(record)

    handler = _Capture()
    extract_logger = logging.getLogger("services.app.knowledge_pipeline.inbox_extract")
    extract_logger.addHandler(handler)
    original_level = extract_logger.level
    extract_logger.setLevel(logging.DEBUG)

    try:
        report = run_inbox_extract_worker(
            conn=conn,
            runtime_config={"archive_documents_path": str(tmp_path / "archive")},
            limit=5,
        )
    finally:
        extract_logger.removeHandler(handler)
        extract_logger.setLevel(original_level)

    assert report["done"] == 1
    result = report["results"][0]
    assert result["inbox_id"] == enqueue_result["inbox_id"]

    messages = [r.getMessage() for r in log_records]
    start_msgs = [m for m in messages if "knowledge_extract_start" in m]
    done_msgs = [m for m in messages if "knowledge_extract_done" in m]
    assert start_msgs, "expected knowledge_extract_start log"
    assert done_msgs, "expected knowledge_extract_done log"
    assert enqueue_result["inbox_id"] in start_msgs[0]
    assert "telegram_note" in start_msgs[0]
    assert "interactive" in start_msgs[0]
    assert enqueue_result["inbox_id"] in done_msgs[0]
    assert "elapsed_ms=" in done_msgs[0]

    conn.close()
