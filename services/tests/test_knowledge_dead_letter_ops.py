"""Part B 管理层测试：knowledge dead letter ops（db_path 级别接口）。"""

from __future__ import annotations

from knowledge_base.store import (
    enqueue_knowledge_inbox_item,
    get_knowledge_inbox_item,
    init_db,
)
from services.app.knowledge.knowledge_dead_letter_ops import (
    execute_approved_knowledge_dead_letter_actions,
    ignore_knowledge_dead_letter,
    inspect_knowledge_dead_letter_action_receipts,
    preview_knowledge_dead_letter_actions,
    rescue_knowledge_dead_letter,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _setup_dead_letter_db(tmp_path, stage="triage") -> tuple[str, str]:
    """创建 knowledge.db，插入一条 item 并 mark 成 dead_letter。返回 (db_path, inbox_id)。"""
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "ops-item-1",
            "title": "Knowledge Ops Test",
            "url": "https://example.com/ops",
            "raw_content": "content",
            "content_hash": "hash-ops-1",
            "extract_status": "done" if stage in ("triage", "write") else "pending",
        },
    )
    inbox_id = result["inbox_id"]
    conn.execute(
        f"UPDATE knowledge_inbox SET {stage}_status = 'dead_letter', attempt_count = 3 WHERE id = ?",
        (inbox_id,),
    )
    conn.commit()
    conn.close()
    return db_path, inbox_id


# ---------------------------------------------------------------------------
# rescue_knowledge_dead_letter (db_path level)
# ---------------------------------------------------------------------------


def test_rescue_knowledge_dead_letter_resets_item_to_pending(tmp_path):
    db_path, inbox_id = _setup_dead_letter_db(tmp_path, stage="triage")

    result = rescue_knowledge_dead_letter(
        db_path,
        inbox_id=inbox_id,
        stage="triage",
        request_id="ops-rescue-001",
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "success"
    assert result["idempotent_replay"] is False

    # 验证 DB 状态
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["triage_status"] == "pending"
    assert item["attempt_count"] == 0
    assert item["claimed_by"] == ""
    assert item["last_error"] == ""


def test_rescue_knowledge_dead_letter_is_idempotent(tmp_path):
    db_path, inbox_id = _setup_dead_letter_db(tmp_path, stage="triage")

    first = rescue_knowledge_dead_letter(
        db_path, inbox_id=inbox_id, stage="triage", request_id="ops-rescue-idem-001"
    )
    second = rescue_knowledge_dead_letter(
        db_path, inbox_id=inbox_id, stage="triage", request_id="ops-rescue-idem-001"
    )

    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert second["rescue_result"] == "success"


def test_rescue_knowledge_dead_letter_fails_gracefully_when_db_not_found(tmp_path):
    result = rescue_knowledge_dead_letter(
        str(tmp_path / "nonexistent.db"),
        inbox_id="some-id",
        stage="triage",
        request_id="ops-rescue-nofile-001",
    )

    assert result["status"] == "error"
    assert "not found" in result["error"]


def test_rescue_knowledge_dead_letter_fails_on_empty_db_path(tmp_path):
    result = rescue_knowledge_dead_letter(
        "",
        inbox_id="some-id",
        stage="triage",
        request_id="ops-rescue-empty-path-001",
    )

    assert result["status"] == "error"
    assert "required" in result["error"]


def test_rescue_knowledge_dead_letter_validates_stage(tmp_path):
    db_path, inbox_id = _setup_dead_letter_db(tmp_path)

    result = rescue_knowledge_dead_letter(
        db_path, inbox_id=inbox_id, stage="unknown", request_id="ops-rescue-badstage-001"
    )

    assert result["status"] == "error"
    assert "invalid stage" in result["error"]


# ---------------------------------------------------------------------------
# ignore_knowledge_dead_letter (db_path level)
# ---------------------------------------------------------------------------


def test_ignore_knowledge_dead_letter_marks_provenance(tmp_path):
    db_path, inbox_id = _setup_dead_letter_db(tmp_path, stage="extract")

    result = ignore_knowledge_dead_letter(
        db_path,
        inbox_id=inbox_id,
        reason="wechat_verify_expected",
        request_id="ops-ignore-001",
    )

    assert result["status"] == "ok"
    assert result["ignore_result"] == "success"
    assert result["idempotent_replay"] is False

    # 验证：status 不变，provenance 写入 ignored=True
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["extract_status"] == "dead_letter"  # 状态不变
    assert item["provenance"]["ignored"] is True
    assert item["provenance"]["ignore_reason"] == "wechat_verify_expected"


def test_ignore_knowledge_dead_letter_is_idempotent(tmp_path):
    db_path, inbox_id = _setup_dead_letter_db(tmp_path, stage="extract")

    first = ignore_knowledge_dead_letter(
        db_path, inbox_id=inbox_id, reason="reason_one", request_id="ops-ignore-idem-001"
    )
    second = ignore_knowledge_dead_letter(
        db_path, inbox_id=inbox_id, reason="reason_two", request_id="ops-ignore-idem-001"
    )

    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True

    # reason 不应被第二次调用覆盖
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["provenance"]["ignore_reason"] == "reason_one"


def test_ignore_knowledge_dead_letter_fails_gracefully_when_db_not_found(tmp_path):
    result = ignore_knowledge_dead_letter(
        str(tmp_path / "nonexistent.db"),
        inbox_id="some-id",
        reason="test",
        request_id="ops-ignore-nofile-001",
    )

    assert result["status"] == "error"
    assert "not found" in result["error"]


def test_ignore_knowledge_dead_letter_item_not_found_returns_no_op(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    init_db(db_path)

    result = ignore_knowledge_dead_letter(
        db_path,
        inbox_id="ghost-id",
        reason="testing",
        request_id="ops-ignore-ghost-001",
    )

    assert result["status"] == "ok"
    assert result["ignore_result"] == "no_op"


# ---------------------------------------------------------------------------
# rescue dry_run（管理层级别）
# ---------------------------------------------------------------------------


def test_rescue_knowledge_dead_letter_dry_run_does_not_modify_db(tmp_path):
    """dry_run=True 时，管理层 rescue 不应改变 DB 状态。"""
    db_path, inbox_id = _setup_dead_letter_db(tmp_path, stage="triage")

    result = rescue_knowledge_dead_letter(
        db_path,
        inbox_id=inbox_id,
        stage="triage",
        request_id="ops-dry-001",
        dry_run=True,
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "success"
    assert result["dry_run"] is True

    # DB 状态不变
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["triage_status"] == "dead_letter"


# ---------------------------------------------------------------------------
# rescue 非可重试（管理层级别）
# ---------------------------------------------------------------------------


def _setup_dead_letter_with_error_kind(tmp_path, *, stage: str, last_error_kind: str) -> tuple[str, str]:
    """创建 dead_letter item 并注入 last_error_kind 到 provenance。"""
    import json as _json
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": f"ops-nr-{last_error_kind[:8]}",
            "title": "Non-Retryable Ops Test",
            "url": "https://example.com/ops-nr",
            "raw_content": "content",
            "content_hash": f"hash-ops-nr-{last_error_kind[:8]}",
            "extract_status": "done" if stage in ("triage", "write") else "pending",
        },
    )
    inbox_id = result["inbox_id"]
    provenance_data = _json.dumps({"last_error_kind": last_error_kind})
    conn.execute(
        f"UPDATE knowledge_inbox SET {stage}_status = 'dead_letter', attempt_count = 3, provenance_json = ? WHERE id = ?",
        (provenance_data, inbox_id),
    )
    conn.commit()
    conn.close()
    return db_path, inbox_id


def test_rescue_knowledge_dead_letter_blocked_page_is_non_retryable(tmp_path):
    """blocked_page 在管理层也应返回 non_retryable，不改变 DB。"""
    db_path, inbox_id = _setup_dead_letter_with_error_kind(
        tmp_path, stage="extract", last_error_kind="blocked_page"
    )

    result = rescue_knowledge_dead_letter(
        db_path,
        inbox_id=inbox_id,
        stage="extract",
        request_id="ops-nr-blocked-001",
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "non_retryable"
    assert "blocked_page" in result["non_retryable_reason"]

    # stage 状态不变
    conn = init_db(db_path)
    item = get_knowledge_inbox_item(conn, inbox_id)
    conn.close()
    assert item["extract_status"] == "dead_letter"


# ---------------------------------------------------------------------------
# Batch dead letter lane: preview → execute → inspect → replay
# ---------------------------------------------------------------------------


def test_batch_dead_letter_preview_execute_inspect_replay(tmp_path):
    """真实 DB 集成：preview → execute → inspect → replay。
    验证 inspect 不崩、receipt 可读、重复 request_id 不新增 receipt、
    多个 inbox_ids 的子 request_id 不冲突。"""
    from services.app.world_intelligence_models import stable_source_item_id

    db_path, inbox_1 = _setup_dead_letter_db(tmp_path, stage="extract")
    _, inbox_2 = _setup_dead_letter_db(tmp_path, stage="triage")

    preview = preview_knowledge_dead_letter_actions(
        db_path,
        actions=[
            {"action_type": "retry", "inbox_ids": [inbox_1, inbox_2], "stage": "extract", "limit": 10},
            {"action_type": "dismiss", "inbox_ids": [inbox_1], "limit": 5},
        ],
        actor="operator",
        reason="batch rescue test",
    )

    assert preview["status"] == "ok"
    assert preview["summary"]["ready_count"] == 3
    assert preview["items"][0]["action_type"] == "retry"
    assert preview["items"][0]["inbox_id"] == inbox_1
    assert preview["items"][0]["sub_index"] == 0
    assert preview["items"][0]["stage"] == "extract"
    assert preview["items"][1]["action_type"] == "retry"
    assert preview["items"][1]["inbox_id"] == inbox_2
    assert preview["items"][1]["sub_index"] == 1
    assert preview["items"][2]["action_type"] == "dismiss"

    request_id = "ops-batch-test-20260502-000001"
    execute = execute_approved_knowledge_dead_letter_actions(
        db_path,
        request_id=request_id,
        reviewed_by="operator",
        reason="batch rescue test",
        actions=[
            {"action_type": "retry", "inbox_ids": [inbox_1, inbox_2], "stage": "extract", "limit": 10},
        ],
    )

    assert execute["status"] in ("ok", "partial")
    receipt = execute["receipt"]
    assert receipt["request_id"] == request_id
    assert receipt["success_count"] >= 0
    expected_receipt_id = stable_source_item_id("kb-dead-letter-receipt", request_id, "", "")
    assert receipt["receipt_id"] == expected_receipt_id

    inspect = inspect_knowledge_dead_letter_action_receipts(
        db_path,
        request_id=request_id,
    )
    assert inspect["status"] == "ok"
    assert inspect["count"] == 1
    assert inspect["items"][0]["request_id"] == request_id
    assert inspect["items"][0]["success_count"] >= 0
    assert "created_at" in inspect["items"][0]

    replay = execute_approved_knowledge_dead_letter_actions(
        db_path,
        request_id=request_id,
        reviewed_by="operator",
        reason="batch rescue test replay",
        actions=[
            {"action_type": "retry", "inbox_ids": [inbox_1], "stage": "extract", "limit": 5},
        ],
    )

    assert replay["status"] == "ok"
    assert replay["idempotent_replay"] is True
    assert replay["receipt"]["receipt_id"] == expected_receipt_id

    inspect2 = inspect_knowledge_dead_letter_action_receipts(
        db_path,
        request_id=request_id,
    )
    assert inspect2["count"] == 1


def test_batch_dead_letter_inspect_empty_db_returns_degraded(tmp_path):
    """空 DB 或无 receipt 表时 inspect 不抛异常。"""
    db_path = str(tmp_path / "nonexistent.db")
    result = inspect_knowledge_dead_letter_action_receipts(
        db_path,
        request_id="ops-batch-ghost-001",
    )
    assert result["status"] == "degraded"
    assert "count" in result


def test_batch_dead_letter_preview_with_inbox_ids_array_and_limit(tmp_path):
    """验证 inbox_ids 数组 + limit 截断行为。"""
    from knowledge_base.store import init_db, enqueue_knowledge_inbox_item

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    ids = []
    for i in range(5):
        result = enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "freshrss_knowledge",
                "source_channel": "freshrss",
                "source_item_id": f"batch-limit-{i}",
                "title": f"Batch Limit Test {i}",
                "url": f"https://example.com/limit-{i}",
                "raw_content": "content",
                "content_hash": f"hash-limit-{i}",
                "extract_status": "done",
            },
        )
        ids.append(result["inbox_id"])
        conn.execute(
            "UPDATE knowledge_inbox SET extract_status = 'dead_letter', attempt_count = 2 WHERE id = ?",
            (result["inbox_id"],),
        )
    conn.commit()
    conn.close()

    preview = preview_knowledge_dead_letter_actions(
        db_path,
        actions=[
            {"action_type": "retry", "inbox_ids": ids, "limit": 3},
        ],
        actor="operator",
        reason="limit test",
    )

    assert preview["status"] == "ok"
    assert preview["summary"]["ready_count"] == 3
    assert preview["items"][0]["truncated"] is True
    assert preview["items"][0]["sub_index"] == 0
    assert preview["items"][1]["sub_index"] == 1
    assert preview["items"][2]["sub_index"] == 2
