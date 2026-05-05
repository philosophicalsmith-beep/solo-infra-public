import json
from datetime import datetime, timedelta

from knowledge_base.store import (
    claim_knowledge_inbox_items,
    enqueue_knowledge_inbox_item,
    get_knowledge_inbox_item,
    init_db,
    list_knowledge_inbox_backlog,
    mark_knowledge_inbox_extract_done,
    mark_knowledge_inbox_failed,
    mark_knowledge_inbox_triage_done,
    mark_knowledge_inbox_write_done,
    requeue_stale_knowledge_inbox_claims,
)
from knowledge_base.store_inbox import (
    ignore_knowledge_inbox_dead_letter,
    rescue_knowledge_inbox_dead_letter,
)


def test_init_db_creates_knowledge_inbox(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_inbox'"
    ).fetchone()
    assert row is not None

    status_columns = {
        item["name"]
        for item in conn.execute("PRAGMA table_info(knowledge_inbox)").fetchall()
    }
    assert {"ingest_status", "extract_status", "triage_status", "write_status"} <= status_columns
    conn.close()


def test_enqueue_knowledge_inbox_item_deduplicates_by_source_item_id(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    first = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-1",
            "title": "Test title",
            "url": "https://example.com/1",
            "raw_content": "body",
            "content_hash": "hash-1",
        },
    )
    second = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-1",
            "title": "Test title",
            "url": "https://example.com/1",
            "raw_content": "body",
            "content_hash": "hash-1",
        },
    )

    assert first["status"] == "received"
    assert second["status"] == "duplicate"
    count = conn.execute("SELECT COUNT(*) FROM knowledge_inbox").fetchone()[0]
    assert count == 1
    conn.close()


def test_claim_retry_and_dead_letter_flow(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-1",
            "title": "Long text",
            "raw_content": "long text body",
            "content_hash": "hash-msg-1",
            "extract_status": "done",
            "document_id": "doc-1",
        },
    )
    inbox_id = enqueue_result["inbox_id"]

    claimed = claim_knowledge_inbox_items(
        conn,
        stage="triage",
        worker_name="triage-worker-1",
        limit=10,
    )
    assert len(claimed) == 1
    assert claimed[0]["id"] == inbox_id
    assert claimed[0]["triage_status"] == "processing"

    failed = mark_knowledge_inbox_failed(
        conn,
        inbox_id=inbox_id,
        stage="triage",
        error_message="timeout",
        retry_after_seconds=30,
        max_attempts=3,
    )
    assert failed["status"] == "failed"
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["triage_status"] == "failed"
    assert item["attempt_count"] == 1
    assert item["last_error"] == "timeout"
    assert item["next_retry_at"] != ""

    dead_letter = mark_knowledge_inbox_failed(
        conn,
        inbox_id=inbox_id,
        stage="triage",
        error_message="timeout again",
        retry_after_seconds=0,
        max_attempts=2,
    )
    assert dead_letter["status"] == "dead_letter"
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["triage_status"] == "dead_letter"
    assert item["attempt_count"] == 2
    assert item["claimed_by"] == ""
    conn.close()


def test_enqueue_knowledge_inbox_item_persists_cleanup_provenance_markers(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "manual",
            "source_item_id": "cleanup-1",
            "title": "演示材料",
            "raw_content": "这是一条用于演示清理标记的材料。",
            "content_hash": "cleanup-hash-1",
            "cleanup_scope": "local-demo",
            "cleanup_note": "仅用于演示环境验证",
            "provenance_tags": ["demo", "fixture"],
            "cleanup_candidate": True,
        },
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])

    assert item is not None
    assert item["provenance"]["cleanup_scope"] == "local-demo"
    assert item["provenance"]["cleanup_note"] == "仅用于演示环境验证"
    assert item["provenance"]["cleanup_candidate"] is True
    assert item["provenance"]["synthetic"] is True
    assert item["provenance"]["provenance_tags"] == ["demo", "fixture"]
    conn.close()


def test_stage_completion_updates_followup_statuses(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-2",
            "title": "Inbox progression",
            "url": "https://example.com/2",
            "raw_content": "body",
            "content_hash": "hash-2",
        },
    )
    inbox_id = enqueue_result["inbox_id"]

    claimed = claim_knowledge_inbox_items(conn, stage="extract", worker_name="extract-1", limit=1)
    assert claimed[0]["extract_status"] == "processing"

    mark_knowledge_inbox_extract_done(conn, inbox_id=inbox_id, document_id="doc-2")
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["extract_status"] == "done"
    assert item["document_id"] == "doc-2"
    assert item["triage_status"] == "pending"

    claimed = claim_knowledge_inbox_items(conn, stage="triage", worker_name="triage-1", limit=1)
    assert claimed[0]["id"] == inbox_id
    mark_knowledge_inbox_triage_done(
        conn,
        inbox_id=inbox_id,
        route_decision="knowledge",
        triage_payload={"route": "knowledge", "primary_topic": "AI"},
    )
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["route_decision"] == "knowledge"
    assert json.loads(item["triage_payload_json"])["primary_topic"] == "AI"
    assert item["write_status"] == "pending"

    claimed = claim_knowledge_inbox_items(conn, stage="write", worker_name="write-1", limit=1)
    assert claimed[0]["write_status"] == "processing"
    mark_knowledge_inbox_write_done(conn, inbox_id=inbox_id)
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["write_status"] == "done"
    conn.close()


def test_requeue_stale_knowledge_inbox_claims_returns_processing_rows_to_pending(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "article-stale-triage",
            "title": "Stale triage row",
            "raw_content": "body",
            "content_hash": "hash-stale-triage",
            "extract_status": "done",
            "document_id": "doc-stale",
        },
    )
    inbox_id = enqueue_result["inbox_id"]
    stale_claimed_at = (datetime.now().astimezone() - timedelta(minutes=45)).isoformat()
    conn.execute(
        """
        UPDATE knowledge_inbox
        SET triage_status = 'processing',
            claimed_by = 'triage-worker-old',
            claimed_at = ?,
            updated_at = ?,
            last_error = 'old_error'
        WHERE id = ?
        """,
        (stale_claimed_at, stale_claimed_at, inbox_id),
    )
    conn.commit()

    reclaimed = requeue_stale_knowledge_inbox_claims(
        conn,
        stage="triage",
        stale_after_minutes=30,
    )
    assert reclaimed == 1
    item = get_knowledge_inbox_item(conn, inbox_id)
    assert item is not None
    assert item["triage_status"] == "pending"
    assert item["claimed_by"] == ""
    assert item["claimed_at"] == ""
    assert item["next_retry_at"] == ""
    assert item["last_error"] == "stale_claim_requeued"
    conn.close()


def test_claim_knowledge_inbox_items_auto_reclaims_stale_processing_rows(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-stale-processing",
            "title": "Stale processing",
            "raw_content": "body",
            "content_hash": "hash-stale-processing",
            "extract_status": "done",
            "document_id": "doc-stale-processing",
        },
    )
    inbox_id = enqueue_result["inbox_id"]
    stale_claimed_at = (datetime.now().astimezone() - timedelta(minutes=45)).isoformat()
    conn.execute(
        """
        UPDATE knowledge_inbox
        SET triage_status = 'processing',
            claimed_by = 'triage-worker-old',
            claimed_at = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (stale_claimed_at, stale_claimed_at, inbox_id),
    )
    conn.commit()

    claimed = claim_knowledge_inbox_items(
        conn,
        stage="triage",
        worker_name="triage-worker-new",
        limit=10,
    )
    assert len(claimed) == 1
    assert claimed[0]["id"] == inbox_id
    assert claimed[0]["triage_status"] == "processing"
    assert claimed[0]["claimed_by"] == "triage-worker-new"
    conn.close()


def test_list_knowledge_inbox_backlog_filters_stage(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    first = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_note",
            "source_channel": "telegram",
            "source_item_id": "note-1",
            "title": "Note",
            "raw_content": "note body",
            "content_hash": "hash-note-1",
            "extract_status": "done",
            "triage_status": "done",
            "write_status": "done",
        },
    )
    second = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "url-1",
            "title": "URL item",
            "url": "https://example.com/url-1",
            "content_hash": "hash-url-1",
        },
    )

    backlog = list_knowledge_inbox_backlog(conn, stage="extract", limit=10)
    backlog_ids = {item["id"] for item in backlog}
    assert second["inbox_id"] in backlog_ids
    assert first["inbox_id"] not in backlog_ids
    conn.close()


# ---------------------------------------------------------------------------
# rescue_knowledge_inbox_dead_letter
# ---------------------------------------------------------------------------


def _enqueue_and_make_dead_letter(tmp_path, stage="triage"):
    """Helper：创建一个 knowledge.db，插入一条 item 并 mark 成 dead_letter。"""
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "kb-item-1",
            "title": "Test Knowledge Item",
            "url": "https://example.com/test",
            "raw_content": "some content",
            "content_hash": "hash-kb-1",
            "extract_status": "done" if stage in ("triage", "write") else "pending",
        },
    )
    inbox_id = result["inbox_id"]
    # 直接 UPDATE 到 dead_letter（绕过 claim 流程，方便测试）
    conn.execute(
        f"UPDATE knowledge_inbox SET {stage}_status = 'dead_letter', attempt_count = 3 WHERE id = ?",
        (inbox_id,),
    )
    conn.commit()
    conn.close()
    return db_path, inbox_id


def test_rescue_knowledge_inbox_dead_letter_resets_stage_to_pending(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="triage")
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn,
        inbox_id=inbox_id,
        stage="triage",
        request_id="rescue-kb-001",
    )
    conn.close()

    assert result["status"] == "ok"
    assert result["rescue_result"] == "success"
    assert result["idempotent_replay"] is False

    # 验证 DB 状态
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["triage_status"] == "pending"
    assert item["attempt_count"] == 0
    assert item["last_error"] == ""
    assert item["claimed_by"] == ""
    assert item["next_retry_at"] == ""


def test_rescue_knowledge_inbox_dead_letter_is_idempotent_on_same_request_id(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="triage")
    conn = init_db(db_path)

    first = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="triage", request_id="rescue-kb-idem-001"
    )
    second = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="triage", request_id="rescue-kb-idem-001"
    )
    conn.close()

    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert second["rescue_result"] == first["rescue_result"]


def test_rescue_knowledge_inbox_dead_letter_no_op_when_not_dead_letter(tmp_path):
    """如果 stage 状态不是 dead_letter，rescue 返回 no_op（不修改任何东西）。"""
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "kb-pending",
            "title": "Still Pending",
            "content_hash": "hash-pending",
        },
    )
    inbox_id = result["inbox_id"]

    # triage_status = 'pending'，不是 dead_letter
    rescue_result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="triage", request_id="rescue-no-op-001"
    )
    conn.close()

    assert rescue_result["rescue_result"] == "no_op"

    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    # 状态不变
    assert item["triage_status"] == "pending"
    assert item["attempt_count"] == 0


def test_rescue_knowledge_inbox_dead_letter_not_found_returns_no_op(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id="nonexistent-id", stage="extract", request_id="rescue-notfound-001"
    )
    conn.close()

    assert result["status"] == "ok"
    assert result["rescue_result"] == "no_op"
    assert "not found" in result["error"]


def test_rescue_knowledge_inbox_dead_letter_validates_stage(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path)
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="invalid_stage", request_id="rescue-bad-stage-001"
    )
    conn.close()

    assert result["status"] == "error"
    assert "invalid stage" in result["error"]


def test_rescue_knowledge_inbox_dead_letter_requires_inbox_id(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id="", stage="triage", request_id="rescue-empty-001"
    )
    conn.close()

    assert result["status"] == "error"
    assert "required" in result["error"]


def test_rescue_writes_receipt_to_provenance(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="extract")
    conn = init_db(db_path)

    rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-prov-001"
    )
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()

    provenance = item["provenance"]
    assert "rescue_receipts" in provenance
    assert "rescue-prov-001" in provenance["rescue_receipts"]
    receipt = provenance["rescue_receipts"]["rescue-prov-001"]
    assert receipt["rescue_result"] == "success"
    assert receipt["stage"] == "extract"
    assert receipt["previous_status"] == "dead_letter"


# ---------------------------------------------------------------------------
# ignore_knowledge_inbox_dead_letter
# ---------------------------------------------------------------------------


def test_ignore_knowledge_inbox_dead_letter_writes_provenance(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="triage")
    conn = init_db(db_path)

    result = ignore_knowledge_inbox_dead_letter(
        conn,
        inbox_id=inbox_id,
        reason="reuters_paywall_structural",
        request_id="ignore-kb-001",
    )
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()

    assert result["status"] == "ok"
    assert result["ignore_result"] == "success"
    assert result["idempotent_replay"] is False

    # 状态不变
    assert item["triage_status"] == "dead_letter"
    # provenance 写入了 ignore 标记
    assert item["provenance"]["ignored"] is True
    assert item["provenance"]["ignore_reason"] == "reuters_paywall_structural"
    assert item["provenance"]["ignore_request_id"] == "ignore-kb-001"
    assert "ignore_at" in item["provenance"]


def test_ignore_knowledge_inbox_dead_letter_is_idempotent(tmp_path):
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="triage")
    conn = init_db(db_path)

    first = ignore_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, reason="test_reason", request_id="ignore-idem-001"
    )
    second = ignore_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, reason="different_reason", request_id="ignore-idem-001"
    )
    conn.close()

    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    # 第二次不应覆盖原来的 reason
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["provenance"]["ignore_reason"] == "test_reason"


def test_ignore_knowledge_inbox_dead_letter_not_found(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    result = ignore_knowledge_inbox_dead_letter(
        conn, inbox_id="nonexistent", reason="test", request_id="ignore-notfound-001"
    )
    conn.close()

    assert result["status"] == "ok"
    assert result["ignore_result"] == "no_op"
    assert "not found" in result["error"]


def test_ignore_requires_inbox_id(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)

    result = ignore_knowledge_inbox_dead_letter(
        conn, inbox_id="", reason="test", request_id="ignore-empty-001"
    )
    conn.close()

    assert result["status"] == "error"
    assert "required" in result["error"]


# ---------------------------------------------------------------------------
# rescue dry_run
# ---------------------------------------------------------------------------


def test_rescue_dry_run_does_not_reset_stage(tmp_path):
    """dry_run=True 时，stage 状态不应被修改。"""
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="extract")
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn,
        inbox_id=inbox_id,
        stage="extract",
        request_id="rescue-dry-001",
        dry_run=True,
    )
    conn.close()

    assert result["status"] == "ok"
    assert result["rescue_result"] == "success"
    assert result["dry_run"] is True

    # DB 状态应保持 dead_letter
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["extract_status"] == "dead_letter"


def test_rescue_dry_run_does_not_write_receipt(tmp_path):
    """dry_run=True 时，不应写入 rescue_receipts（无 DB 副作用）。"""
    db_path, inbox_id = _enqueue_and_make_dead_letter(tmp_path, stage="triage")
    conn = init_db(db_path)

    rescue_knowledge_inbox_dead_letter(
        conn,
        inbox_id=inbox_id,
        stage="triage",
        request_id="rescue-dry-noreceipt-001",
        dry_run=True,
    )
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()

    provenance = item["provenance"]
    rescue_receipts = provenance.get("rescue_receipts", {})
    assert "rescue-dry-noreceipt-001" not in rescue_receipts


# ---------------------------------------------------------------------------
# rescue 非可重试（结构性错误）
# ---------------------------------------------------------------------------


def _enqueue_with_last_error_kind(tmp_path, *, stage: str, last_error_kind: str, source_item_id: str = "kb-nr-1"):
    """创建 dead_letter item 并在 provenance 里注入 last_error_kind。"""
    import json as _json
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": source_item_id,
            "title": "Non-Retryable Test Item",
            "url": "https://example.com/nr",
            "raw_content": "some content",
            "content_hash": f"hash-{source_item_id}",
            "extract_status": "done" if stage in ("triage", "write") else "pending",
        },
    )
    inbox_id = result["inbox_id"]
    # 直接写入 dead_letter + last_error_kind
    provenance_data = _json.dumps({"last_error_kind": last_error_kind})
    conn.execute(
        f"UPDATE knowledge_inbox SET {stage}_status = 'dead_letter', attempt_count = 3, provenance_json = ? WHERE id = ?",
        (provenance_data, inbox_id),
    )
    conn.commit()
    conn.close()
    return db_path, inbox_id


def test_rescue_returns_non_retryable_for_blocked_page(tmp_path):
    """blocked_page 是结构性错误，不应被 rescue。"""
    db_path, inbox_id = _enqueue_with_last_error_kind(
        tmp_path, stage="extract", last_error_kind="blocked_page"
    )
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn,
        inbox_id=inbox_id,
        stage="extract",
        request_id="rescue-nr-blocked-001",
    )
    conn.close()

    assert result["status"] == "ok"
    assert result["rescue_result"] == "non_retryable"
    assert "blocked_page" in result["non_retryable_reason"]

    # stage 状态不变
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["extract_status"] == "dead_letter"


def test_rescue_returns_non_retryable_for_unsupported_vision_extract(tmp_path):
    """unsupported_vision_extract 是结构性错误。"""
    db_path, inbox_id = _enqueue_with_last_error_kind(
        tmp_path, stage="extract", last_error_kind="unsupported_vision_extract", source_item_id="kb-nr-2"
    )
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-nr-vision-001"
    )
    conn.close()

    assert result["rescue_result"] == "non_retryable"
    assert "unsupported_vision_extract" in result["non_retryable_reason"]


def test_rescue_returns_non_retryable_for_ignored_item(tmp_path):
    """已被人工标记为 ignored=True 的 item，不应被 rescue。"""
    import json as _json
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "kb-ignored-1",
            "title": "Ignored Item",
            "url": "https://example.com/ignored",
            "raw_content": "content",
            "content_hash": "hash-ignored-1",
        },
    )
    inbox_id = result["inbox_id"]
    provenance_data = _json.dumps({"ignored": True, "ignore_reason": "test_manual_ignore"})
    conn.execute(
        "UPDATE knowledge_inbox SET extract_status = 'dead_letter', attempt_count = 3, provenance_json = ? WHERE id = ?",
        (provenance_data, inbox_id),
    )
    conn.commit()

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-ignored-001"
    )
    conn.close()

    assert result["rescue_result"] == "non_retryable"
    assert "ignored" in result["non_retryable_reason"]


def test_rescue_non_retryable_writes_receipt_for_idempotency(tmp_path):
    """non_retryable 也应写入 receipt，以保证同 request_id 第二次调用可幂等。"""
    db_path, inbox_id = _enqueue_with_last_error_kind(
        tmp_path, stage="extract", last_error_kind="blocked_page", source_item_id="kb-nr-idem-1"
    )
    conn = init_db(db_path)

    first = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-nr-idem-001"
    )
    second = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-nr-idem-001"
    )
    conn.close()

    assert first["rescue_result"] == "non_retryable"
    assert second["idempotent_replay"] is True
    assert second["rescue_result"] == "non_retryable"


def test_rescue_stale_claim_is_retryable(tmp_path):
    """stale_claim_dead_lettered 不在非可重试列表中，应正常 rescue。"""
    db_path, inbox_id = _enqueue_with_last_error_kind(
        tmp_path, stage="extract", last_error_kind="stale_claim_dead_lettered", source_item_id="kb-stale-1"
    )
    conn = init_db(db_path)

    result = rescue_knowledge_inbox_dead_letter(
        conn, inbox_id=inbox_id, stage="extract", request_id="rescue-stale-001"
    )
    conn.close()

    # stale_claim 应能 rescue 成功
    assert result["rescue_result"] == "success"
