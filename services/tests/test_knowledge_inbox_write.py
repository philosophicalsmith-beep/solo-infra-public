import json
from unittest.mock import patch

from knowledge_base.store import enqueue_knowledge_inbox_item, get_knowledge_inbox_item, init_db
from services.app.knowledge_pipeline.inbox_write import run_inbox_write_worker


def test_write_worker_writes_ckr_for_knowledge_lane_only(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    knowledge_item = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-knowledge",
            "title": "知识候选",
            "raw_content": "AI workflow 发布了新的部署方法。",
            "content_hash": "hash-knowledge",
            "document_id": "doc-knowledge",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "triage_payload": {
                "route": "knowledge",
                "primary_topic": "deployment",
                "object_candidates": [
                    {
                        "object_type": "event",
                        "title": "部署方法更新",
                        "canonical_text": "发布了新的部署工作流。",
                        "confidence": "mid",
                        "facets": {"topics": ["deployment"]},
                    },
                    {
                        "object_type": "topic",
                        "title": "deployment",
                        "canonical_text": "部署主题聚合。",
                        "confidence": "mid",
                        "facets": {"topics": ["deployment"]},
                    },
                ],
            },
            "write_status": "pending",
        },
    )
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "scratchpad_note",
            "source_channel": "manual",
            "source_item_id": "msg-note",
            "title": "只是笔记",
            "raw_content": "这只是笔记，不应进入 CKR。",
            "content_hash": "hash-note",
            "document_id": "doc-note",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "archive_only",
            "triage_payload": {"route": "archive_only", "primary_topic": None, "object_candidates": []},
            "write_status": "done",
        },
    )

    report = run_inbox_write_worker(conn=conn, limit=10)

    assert report["claimed"] == 1
    assert report["done"] == 1
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 2
    written_item = get_knowledge_inbox_item(conn, knowledge_item["inbox_id"])
    assert written_item is not None
    assert written_item["write_status"] == "done"
    conn.close()


def test_write_worker_marks_dirty_without_inline_refresh(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-dirty",
            "title": "需要标 dirty 的知识",
            "raw_content": "这里有一条需要进入索引刷新的知识。",
            "content_hash": "hash-dirty",
            "document_id": "doc-dirty",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "triage_payload": {
                "route": "knowledge",
                "primary_topic": "general",
                "object_candidates": [
                    {
                        "object_type": "event",
                        "title": "索引刷新事件",
                        "canonical_text": "写 worker 只负责标 dirty。",
                        "confidence": "mid",
                        "facets": {"topics": ["general"]},
                    }
                ],
            },
            "write_status": "pending",
        },
    )

    report = run_inbox_write_worker(conn=conn, limit=10)

    assert report["done"] == 1
    assert report["dirty_marked"] == 1
    dirty_count = conn.execute("SELECT COUNT(*) FROM knowledge_index_dirty").fetchone()[0]
    assert dirty_count == 1
    conn.close()


def test_write_worker_marks_freshrss_knowledge_items_read_after_successful_write(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry-knowledge",
            "title": "值得沉淀的知识",
            "raw_content": "这里有一条正式知识候选。",
            "content_hash": "hash-entry-knowledge",
            "document_id": "doc-entry-knowledge",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "provenance": {"freshrss_id": "entry-knowledge", "url": "https://example.com/knowledge"},
            "triage_payload": {
                "route": "knowledge",
                "primary_topic": "general",
                "object_candidates": [
                    {
                        "object_type": "event",
                        "title": "正式知识事件",
                        "canonical_text": "完成知识写入后应回写已读。",
                        "confidence": "mid",
                        "facets": {"topics": ["general"]},
                    }
                ],
            },
            "write_status": "pending",
        },
    )

    with patch(
        "services.app.knowledge_pipeline.inbox_write.mark_consumed_knowledge_freshrss_items_read",
        return_value={"candidate_count": 1, "marked_count": 1, "failed_count": 0, "skipped_count": 0},
    ) as mock_readback:
        report = run_inbox_write_worker(conn=conn, limit=10)

    assert report["done"] == 1
    assert report["readback"]["candidate_count"] == 1
    mock_readback.assert_called_once()
    assert len(mock_readback.call_args.kwargs["inbox_items"]) == 1
    conn.close()


def test_write_worker_separates_processing_governance_and_index_status(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-governance",
            "title": "治理状态拆分",
            "raw_content": "写入后应同时保留处理态、治理态与索引同步态。",
            "content_hash": "hash-governance",
            "document_id": "doc-governance",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "triage_payload": {
                "route": "knowledge",
                "primary_topic": "knowledge-governance",
                "object_candidates": [
                    {
                        "object_type": "event",
                        "title": "治理状态拆分",
                        "canonical_text": "写入后不应把治理态和索引态混成一个字段。",
                        "confidence": "mid",
                        "facets": {"topics": ["knowledge-governance"]},
                    }
                ],
            },
            "write_status": "pending",
        },
    )

    report = run_inbox_write_worker(conn=conn, limit=10)

    assert report["done"] == 1
    row = conn.execute(
        """
        SELECT processing_status, governance_status, index_sync_status
        FROM knowledge_objects
        ORDER BY updated_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert row is not None
    assert row["processing_status"] == "written"
    assert row["governance_status"] == "candidate"
    assert row["index_sync_status"] == "pending"
    conn.close()


def test_write_worker_writes_review_route_into_under_review_governance(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry-review-governance",
            "title": "OpenAI 推出新的订阅方案",
            "raw_content": "这条资讯主要介绍发布时间、用户覆盖范围和市场反应，属于短周期产品动态。",
            "content_hash": "hash-review-governance",
            "document_id": "doc-review-governance",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "review",
            "provenance": {"freshrss_id": "entry-review-governance", "url": "https://example.com/review"},
            "triage_payload": {
                "route": "review",
                "primary_topic": "OpenAI 订阅方案",
                "object_candidates": [
                    {
                        "object_type": "topic",
                        "title": "OpenAI 订阅方案",
                        "canonical_text": "主题聚合：OpenAI 订阅方案",
                        "confidence": "mid",
                        "facets": {"topics": ["OpenAI 订阅方案"]},
                    },
                    {
                        "object_type": "event",
                        "title": "OpenAI 推出新的订阅方案",
                        "canonical_text": "产品订阅方案发生变化，仍需人工判断是否值得长期保留。",
                        "confidence": "mid",
                        "facets": {"topics": ["OpenAI 订阅方案"]},
                    },
                ],
            },
            "write_status": "pending",
        },
    )

    with patch(
        "services.app.knowledge_pipeline.inbox_write.mark_consumed_knowledge_freshrss_items_read",
        return_value={"candidate_count": 1, "marked_count": 1, "failed_count": 0, "skipped_count": 0},
    ) as mock_readback:
        report = run_inbox_write_worker(conn=conn, limit=10)

    row = conn.execute(
        """
        SELECT governance_status, status
        FROM knowledge_objects
        ORDER BY updated_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert report["done"] == 1
    assert report["readback"]["candidate_count"] == 1
    mock_readback.assert_called_once()
    assert mock_readback.call_args.kwargs["inbox_items"][0]["route_decision"] == "review"
    assert row is not None
    assert row["governance_status"] == "under_review"
    assert row["status"] == "review_pending"
    conn.close()


def test_write_worker_rejects_payload_route_mismatch_without_marking_done(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-mismatch",
            "title": "路由不一致",
            "raw_content": "这条材料的 route_decision 与 payload route 不一致。",
            "content_hash": "hash-mismatch",
            "document_id": "doc-mismatch",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "triage_payload": {"route": "archive_only", "primary_topic": None, "object_candidates": []},
            "write_status": "pending",
        },
    )

    report = run_inbox_write_worker(conn=conn, limit=10, retry_after_seconds=0, max_attempts=3)

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert report["results"][0]["error_kind"] == "contract_error"
    assert item is not None
    assert item["write_status"] == "failed"
    assert item["provenance"]["write_error_kind"] == "contract_error"
    assert conn.execute("SELECT COUNT(*) FROM knowledge_objects").fetchone()[0] == 0
    conn.close()


def test_write_worker_preserves_inbox_and_source_provenance_in_source_refs(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-provenance",
            "title": "来源保留",
            "raw_content": "写入 CKR 时需要保留 inbox 和来源 provenance。",
            "content_hash": "hash-provenance",
            "document_id": "doc-provenance",
            "extract_status": "done",
            "triage_status": "done",
            "route_decision": "knowledge",
            "provenance": {"url": "https://example.com/source", "run_id": "run-1", "custom": "keep-me"},
            "triage_payload": {
                "route": "knowledge",
                "primary_topic": "provenance",
                "object_candidates": [
                    {
                        "object_type": "claim",
                        "title": "来源必须保留",
                        "canonical_text": "CKR source_refs 需要包含 inbox id、document id、url 和 provenance。",
                        "confidence": "mid",
                        "facets": {"topics": ["provenance"]},
                    }
                ],
            },
            "write_status": "pending",
        },
    )

    report = run_inbox_write_worker(conn=conn, limit=10)

    row = conn.execute("SELECT source_refs_json FROM knowledge_objects LIMIT 1").fetchone()
    assert report["done"] == 1
    assert row is not None
    source_ref = json.loads(row["source_refs_json"])[0]
    assert source_ref["inbox_id"] == enqueue_result["inbox_id"]
    assert source_ref["document_id"] == "doc-provenance"
    assert source_ref["source_item_id"] == "msg-provenance"
    assert source_ref["url"] == "https://example.com/source"
    assert source_ref["provenance"]["custom"] == "keep-me"
    conn.close()
