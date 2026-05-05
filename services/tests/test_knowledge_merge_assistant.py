from __future__ import annotations

import sqlite3

from knowledge_base.store import get_knowledge_object, init_db, record_knowledge_feedback, upsert_knowledge_object

from services.app.knowledge_index_sync import get_dirty_objects
from services.app.knowledge_merge_assistant import MergeJudgment, apply_merge, run_merge_health_check


def _seed_merge_pair(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    topic_id = upsert_knowledge_object(
        conn,
        object_id="topic-homelab",
        object_type="topic",
        title="Homelab",
        canonical_text="个人 homelab 主题。",
        authority_level="formal",
        confidence="high",
        primary_topic="homelab",
        source_refs=[{"document_id": "doc-topic"}],
        status="approved",
    )
    target_id = upsert_knowledge_object(
        conn,
        object_id="claim-target",
        object_type="claim",
        title="Mac mini M4 适合做家庭基础设施节点",
        canonical_text="Mac mini M4 适合承担家庭基础设施中的轻量常驻服务。",
        authority_level="formal",
        confidence="high",
        primary_topic="homelab",
        source_refs=[{"document_id": "doc-1"}],
        status="approved",
    )
    source_id = upsert_knowledge_object(
        conn,
        object_id="claim-source",
        object_type="claim",
        title="Mac mini M4 适合做家庭基础设施节点",
        canonical_text="Mac mini M4 可以承担家庭基础设施里的轻量常驻工作负载。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="homelab",
        source_refs=[{"document_id": "doc-1"}, {"document_id": "doc-2"}],
        status="review_pending",
    )
    conn.execute(
        """
        INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("rel-source", source_id, "belongs_to", topic_id, "2026-04-20T00:00:00+00:00"),
    )
    conn.execute(
        """
        INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("rel-target", target_id, "belongs_to", topic_id, "2026-04-20T00:00:00+00:00"),
    )
    record_knowledge_feedback(
        conn,
        knowledge_id=source_id,
        feedback_type="review_note",
        feedback_text="来源重复，等待合并。",
        created_by="operator",
    )
    conn.execute("DELETE FROM knowledge_index_dirty")
    conn.commit()
    conn.close()
    return db_path, source_id, target_id, topic_id


def test_run_merge_health_check_surfaces_llm_backed_candidate(tmp_path):
    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    report = run_merge_health_check(
        db_path,
        limit=5,
        lookback_days=30,
        llm_runner=lambda candidate: MergeJudgment(
            verdict="merge",
            confidence="high",
            rationale=f"same-object:{candidate['source']['id']}->{candidate['target']['id']}",
        ),
    )

    assert report["status"] == "ok"
    assert report["summary"]["llm_used"] is True
    assert report["summary"]["suggestion_count"] == 1
    assert report["items"][0]["source_id"] == source_id
    assert report["items"][0]["target_id"] == target_id
    assert report["items"][0]["suggested_action"] == "merge"
    assert report["items"][0]["reason"].startswith("same-object:")


def test_apply_merge_absorbs_source_and_marks_dirty(tmp_path):
    db_path, source_id, target_id, topic_id = _seed_merge_pair(tmp_path)

    result = apply_merge(
        db_path,
        source_id=source_id,
        target_id=target_id,
        merged_by="claude_code",
        merge_note="重复结论，保留 formal target。",
    )

    assert result["status"] == "ok"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    target = get_knowledge_object(conn, target_id)
    assert target is not None
    assert get_knowledge_object(conn, source_id) is None
    source_ref_ids = {ref["document_id"] for ref in target["source_refs"]}
    assert source_ref_ids == {"doc-1", "doc-2"}
    relation_count = conn.execute(
        """
        SELECT COUNT(*)
        FROM knowledge_relations
        WHERE subject_id = ? AND relation_type = 'belongs_to' AND object_id = ?
        """,
        (target_id, topic_id),
    ).fetchone()[0]
    assert relation_count == 1
    feedback_rows = conn.execute(
        "SELECT feedback_type, feedback_text FROM knowledge_feedback WHERE knowledge_id = ? ORDER BY feedback_type",
        (target_id,),
    ).fetchall()
    feedback_types = {row["feedback_type"] for row in feedback_rows}
    assert {"merge_applied", "review_note"} <= feedback_types
    merge_feedback = [row["feedback_text"] for row in feedback_rows if row["feedback_type"] == "merge_applied"][0]
    assert source_id in merge_feedback
    dirty = get_dirty_objects(conn)
    assert any(item["object_id"] == target_id and item["mutation_type"] == "merge" for item in dirty)
    assert any(item["object_id"] == source_id and item["mutation_type"] == "delete" for item in dirty)
    conn.close()


def test_run_merge_health_check_surfaces_near_duplicate_with_reordered_title(tmp_path):
    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_id="claim-a",
        object_type="claim",
        title="Mac mini M4 适合作为家庭基础设施节点",
        canonical_text="Mac mini M4 适合作为家庭基础设施中的轻量常驻节点。",
        authority_level="formal",
        confidence="high",
        primary_topic="homelab",
        source_refs=[{"document_id": "doc-a"}],
        status="approved",
    )
    upsert_knowledge_object(
        conn,
        object_id="claim-b",
        object_type="claim",
        title="家庭基础设施节点首选 Mac mini M4",
        canonical_text="家庭基础设施节点可优先选择 Mac mini M4 承担轻量常驻工作负载。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="homelab",
        source_refs=[{"document_id": "doc-b"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    report = run_merge_health_check(
        db_path,
        limit=5,
        lookback_days=30,
        llm_runner=lambda candidate: MergeJudgment(
            verdict="review_manually",
            confidence="high",
            rationale=f"near-duplicate:{candidate['source']['id']}->{candidate['target']['id']}",
        ),
    )

    assert report["status"] == "ok"
    assert report["summary"]["suggestion_count"] == 1
    assert report["items"][0]["reason"].startswith("near-duplicate:")
    assert report["items"][0]["shared_title_tokens"] >= 3


# ── preview_knowledge_merge_actions tests ──────────────────────────────


def test_preview_merge_actions_read_only(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "duplicate claim",
            }
        ],
    )

    assert payload["status"] == "ok"
    assert payload["mode"] == "preview"
    assert payload["summary"]["db_write_count"] == 0
    assert payload["summary"]["ready_count"] == 1
    assert payload["summary"]["blocked_count"] == 0
    # Verify no write happened
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    receipt_count = conn.execute(
        "SELECT COUNT(*) FROM knowledge_governance_receipts"
    ).fetchone()[0]
    conn.close()
    assert receipt_count == 0


def test_preview_merge_actions_ready(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "duplicate claim",
            }
        ],
    )

    assert payload["items"][0]["status"] == "ready"
    assert payload["items"][0]["action_type"] == "merge"
    assert payload["items"][0]["source"]["knowledge_id"] == source_id
    assert payload["items"][0]["target"]["knowledge_id"] == target_id
    assert payload["items"][0]["source"]["title"]
    assert payload["items"][0]["target"]["title"]
    assert "expected_impact" in payload["items"][0]
    assert payload["items"][0]["expected_impact"]["source_will_be_deleted"] is True


def test_preview_merge_actions_blocks_missing_source(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, _, target_id, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_id": "nonexistent-source",
                "target_id": target_id,
                "reason": "test",
            }
        ],
    )

    assert payload["items"][0]["status"] == "blocked"
    assert payload["items"][0]["reason"] == "knowledge_object_not_found"
    assert payload["summary"]["blocked_count"] == 1
    assert payload["summary"]["ready_count"] == 0


def test_preview_merge_actions_blocks_same_id(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, source_id, _, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": source_id,
                "reason": "same id",
            }
        ],
    )

    assert payload["items"][0]["status"] == "blocked"
    assert payload["items"][0]["reason"] == "source_and_target_must_differ"


def test_preview_merge_actions_blocks_type_mismatch(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, source_id, _, topic_id = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": topic_id,
                "reason": "different types",
            }
        ],
    )

    assert payload["items"][0]["status"] == "blocked"
    assert payload["items"][0]["reason"] == "object_type_mismatch"


def test_preview_merge_actions_blocks_unsupported_action_type(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(
        db_path,
        actions=[
            {
                "action_type": "split",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "not merge",
            }
        ],
    )

    assert payload["items"][0]["status"] == "blocked"
    assert payload["items"][0]["reason"] == "unsupported_action_type"


def test_preview_merge_actions_empty_actions_invalid(tmp_path):
    from services.app.knowledge_merge_assistant import preview_knowledge_merge_actions

    db_path, _, _, _ = _seed_merge_pair(tmp_path)

    payload = preview_knowledge_merge_actions(db_path, actions=[])

    assert payload["status"] == "invalid_input"
    assert payload["reason"] == "actions_required"


# ── execute_approved_knowledge_merge_actions tests ─────────────────────


def test_execute_merge_actions_success(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path, source_id, target_id, topic_id = _seed_merge_pair(tmp_path)

    payload = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-001",
        reviewed_by="operator",
        reason="dedup test",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "duplicate",
            }
        ],
    )

    assert payload["status"] == "ok"
    assert payload["summary"]["success_count"] == 1
    assert payload["summary"]["failed_count"] == 0
    assert payload["receipt"]["request_id"] == "merge-001"
    assert payload["receipt"]["receipt_id"] == "knowledge-merge:merge-001"
    assert payload["receipt"]["decision_fingerprint"]
    assert payload["items"][0]["status"] == "applied"

    # Verify source deleted, target updated
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    from knowledge_base.store import get_knowledge_object

    assert get_knowledge_object(conn, source_id) is None
    target = get_knowledge_object(conn, target_id)
    assert target is not None
    # Verify relations remapped
    relation_count = conn.execute(
        "SELECT COUNT(*) FROM knowledge_relations WHERE subject_id = ? AND relation_type = 'belongs_to' AND object_id = ?",
        (target_id, topic_id),
    ).fetchone()[0]
    assert relation_count == 1
    conn.close()


def test_execute_merge_actions_idempotent_replay(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    actions = [
        {
            "action_type": "merge",
            "source_id": source_id,
            "target_id": target_id,
            "reason": "dup",
        }
    ]

    r1 = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-replay",
        reviewed_by="op",
        reason="dedup",
        actions=actions,
    )
    assert r1["status"] == "ok"

    r2 = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-replay",
        reviewed_by="op",
        reason="dedup",
        actions=actions,
    )
    assert r2["idempotent_replay"] is True
    assert r2["receipt"]["request_id"] == "merge-replay"


def test_execute_merge_actions_fingerprint_conflict(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    r1 = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-conflict",
        reviewed_by="op",
        reason="dedup v1",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "dup",
            }
        ],
    )
    assert r1["status"] == "ok"

    r2 = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-conflict",
        reviewed_by="op",
        reason="dedup v2 different",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "dup revised",
            }
        ],
    )
    assert r2["status"] == "request_id_conflict"
    assert r2["reason"] == "request_fingerprint_mismatch"


def test_execute_merge_actions_empty_request_id_invalid(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    r = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="",
        reviewed_by="op",
        reason="test",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "dup",
            }
        ],
    )
    assert r["status"] == "invalid_input"
    assert r["reason"] == "request_id_required"


def test_execute_merge_actions_skips_blocked(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    payload = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-skip",
        reviewed_by="op",
        reason="test",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "valid",
            },
            {
                "action_type": "merge",
                "source_id": "nonexistent",
                "target_id": target_id,
                "reason": "invalid",
            },
        ],
    )

    assert payload["status"] == "partial"
    assert payload["summary"]["success_count"] == 1
    assert payload["summary"]["failed_count"] == 1
    assert payload["items"][0]["status"] == "applied"
    assert payload["items"][1]["status"] == "failed"
    assert payload["items"][1]["reason"] == "knowledge_object_not_found"


def test_execute_merge_actions_reports_rolled_back_batch_when_later_action_fails(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
    )

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    for object_id, title, authority_level, document_id in (
        ("claim-a", "Claim A", "compiled", "doc-a"),
        ("claim-b", "Claim B", "formal", "doc-b"),
        ("claim-c", "Claim C", "compiled", "doc-c"),
    ):
        upsert_knowledge_object(
            conn,
            object_id=object_id,
            object_type="claim",
            title=title,
            canonical_text=f"{title} canonical text.",
            authority_level=authority_level,
            confidence="mid",
            primary_topic="rollback-test",
            source_refs=[{"document_id": document_id}],
            status="review_pending",
        )
    conn.commit()
    conn.close()

    payload = execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-rollback-batch",
        reviewed_by="operator",
        reason="batch rollback semantics",
        actions=[
            {
                "action_type": "merge",
                "source_id": "claim-a",
                "target_id": "claim-b",
                "reason": "A -> B",
            },
            {
                "action_type": "merge",
                "source_id": "claim-c",
                "target_id": "claim-a",
                "reason": "C -> A",
            },
        ],
    )

    assert payload["status"] == "failed"
    assert payload["summary"]["success_count"] == 0
    assert payload["summary"]["failed_count"] == 2
    assert "receipt" not in payload
    assert payload["diagnostics"]["receipt_stored"] is False
    assert payload["diagnostics"]["transaction_rolled_back"] is True
    assert payload["items"][0]["status"] == "rolled_back"
    assert payload["items"][1]["status"] == "failed"
    assert all(item["status"] != "applied" for item in payload["items"])

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    assert get_knowledge_object(conn, "claim-a") is not None
    assert get_knowledge_object(conn, "claim-b") is not None
    assert get_knowledge_object(conn, "claim-c") is not None
    receipt_count = conn.execute(
        "SELECT COUNT(*) FROM knowledge_governance_receipts WHERE request_id = ?",
        ("merge-rollback-batch",),
    ).fetchone()[0]
    conn.close()
    assert receipt_count == 0


# ── inspect_knowledge_merge_action_receipts tests ──────────────────────


def test_inspect_merge_receipts_by_request_id(tmp_path):
    from services.app.knowledge_merge_assistant import (
        execute_approved_knowledge_merge_actions,
        inspect_knowledge_merge_action_receipts,
    )

    db_path, source_id, target_id, _ = _seed_merge_pair(tmp_path)

    execute_approved_knowledge_merge_actions(
        db_path,
        request_id="merge-inspect-1",
        reviewed_by="op",
        reason="dedup",
        actions=[
            {
                "action_type": "merge",
                "source_id": source_id,
                "target_id": target_id,
                "reason": "dup",
            }
        ],
    )

    receipts = inspect_knowledge_merge_action_receipts(
        db_path, request_id="merge-inspect-1"
    )

    assert receipts["status"] == "ok"
    assert receipts["count"] == 1
    assert receipts["items"][0]["receipt"]["request_id"] == "merge-inspect-1"


def test_inspect_merge_receipts_empty_when_no_match(tmp_path):
    from services.app.knowledge_merge_assistant import (
        inspect_knowledge_merge_action_receipts,
    )

    db_path, _, _, _ = _seed_merge_pair(tmp_path)

    receipts = inspect_knowledge_merge_action_receipts(
        db_path, request_id="nonexistent-req"
    )

    assert receipts["status"] == "ok"
    assert receipts["count"] == 0
    assert receipts["items"] == []


# ── health check cross-topic recall tests ──────────────────────────────


def test_health_check_cross_topic_recall(tmp_path):
    from services.app.knowledge_merge_assistant import run_merge_health_check

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_id="claim-copyfail-hn",
        object_type="claim",
        title="CopyFail 漏洞影响数百万设备",
        canonical_text="CopyFail 是一个严重的硬件漏洞，影响数百万设备。来源：Hacker News。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="security",
        source_refs=[{"document_id": "hn-copyfail"}],
        status="review_pending",
    )
    upsert_knowledge_object(
        conn,
        object_id="claim-copyfail-ars",
        object_type="claim",
        title="CopyFail 漏洞影响数百万设备",
        canonical_text="CopyFail 是一个严重的硬件漏洞，影响数百万设备。来源：Ars Technica。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="hardware",
        source_refs=[{"document_id": "ars-copyfail"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    report = run_merge_health_check(
        db_path,
        limit=10,
        lookback_days=30,
        llm_runner=lambda candidate: MergeJudgment(
            verdict="review_manually",
            confidence="mid",
            rationale=f"cross-topic candidate: {candidate['source']['id']}->{candidate['target']['id']}",
        ),
    )

    assert report["status"] == "ok"
    assert "diagnostics" in report
    diag = report["diagnostics"]
    assert "candidate_pair_count" in diag
    assert "cross_topic_candidate_count" in diag
    assert "near_miss_count" in diag


def test_health_check_cross_topic_same_keyword(tmp_path):
    from services.app.knowledge_merge_assistant import run_merge_health_check

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_id="claim-amino-bio",
        object_type="claim",
        title="19 氨基酸新发现改写教科书",
        canonical_text="19 amino acids breakthrough in Nature.",
        authority_level="compiled",
        confidence="high",
        primary_topic="biology",
        source_refs=[{"document_id": "nature-amino"}],
        status="review_pending",
    )
    upsert_knowledge_object(
        conn,
        object_id="claim-amino-chem",
        object_type="claim",
        title="19氨基酸改写教科书结论",
        canonical_text="19 amino acid discovery published in Science.",
        authority_level="compiled",
        confidence="high",
        primary_topic="chemistry",
        source_refs=[{"document_id": "science-amino"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    report = run_merge_health_check(
        db_path,
        limit=10,
        lookback_days=30,
        llm_runner=lambda candidate: MergeJudgment(
            verdict="review_manually",
            confidence="mid",
            rationale=f"cross-topic candidate: {candidate['source']['id']}->{candidate['target']['id']}",
        ),
    )

    assert report["status"] == "ok"
    # With same-keyword cross-topic, should find at least 1 candidate
    assert report["diagnostics"]["cross_topic_candidate_count"] >= 1
    # Should suggest review_manually for cross-topic
    cross_topic_items = [
        item
        for item in report["items"]
        if item.get("source_primary_topic") != item.get("target_primary_topic")
    ]
    if cross_topic_items:
        assert cross_topic_items[0]["suggested_action"] == "review_manually"


def test_health_check_cross_topic_recall_asserts_candidates_returned(tmp_path):
    """CopyFail cross-topic test: assert candidates are actually returned, not just diagnostics."""
    from services.app.knowledge_merge_assistant import run_merge_health_check

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_id="claim-copyfail-hn",
        object_type="claim",
        title="CopyFail 漏洞影响数百万设备",
        canonical_text="CopyFail 是一个严重的硬件漏洞，影响数百万设备。来源：Hacker News。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="security",
        source_refs=[{"document_id": "hn-copyfail"}],
        status="review_pending",
    )
    upsert_knowledge_object(
        conn,
        object_id="claim-copyfail-ars",
        object_type="claim",
        title="CopyFail 漏洞影响数百万设备",
        canonical_text="CopyFail 是一个严重的硬件漏洞，影响数百万设备。来源：Ars Technica。",
        authority_level="compiled",
        confidence="mid",
        primary_topic="hardware",
        source_refs=[{"document_id": "ars-copyfail"}],
        status="review_pending",
    )
    conn.commit()
    conn.close()

    report = run_merge_health_check(
        db_path,
        limit=10,
        lookback_days=30,
        llm_runner=lambda candidate: MergeJudgment(
            verdict="review_manually",
            confidence="mid",
            rationale=f"cross-topic candidate: {candidate['source']['id']}->{candidate['target']['id']}",
        ),
    )

    assert report["status"] == "ok"
    diag = report["diagnostics"]
    assert diag["cross_topic_candidate_count"] >= 1, (
        f"Expected cross-topic candidates but got {diag['cross_topic_candidate_count']}"
    )
    cross_topic_items = [
        item
        for item in report["items"]
        if item.get("source_primary_topic") != item.get("target_primary_topic")
    ]
    assert len(cross_topic_items) >= 1, (
        f"Expected cross-topic items in report but got {len(cross_topic_items)}"
    )
    assert all(item["suggested_action"] == "review_manually" for item in cross_topic_items)


def test_execute_merge_actions_rollback_on_receipt_write_failure(tmp_path):
    """Simulate receipt write failure: merge must be rolled back, no orphan state.

    We test this by creating a broken receipt table schema (dropping a column)
    so the INSERT in _store_merge_receipt fails with an OperationalError.
    Since merge + receipt share one transaction, the merge must roll back.
    """
    from services.app.knowledge.merge_assistant import (
        execute_approved_knowledge_merge_actions,
        inspect_knowledge_merge_action_receipts,
        _open_read_db,
    )
    from services.knowledge.store_api import get_knowledge_object

    db_path = str(tmp_path / "knowledge.db")
    conn = init_db(db_path)
    upsert_knowledge_object(
        conn,
        object_id="claim-src",
        object_type="claim",
        title="Source Claim",
        canonical_text="Source text for atomicity test.",
        authority_level="compiled",
        confidence="mid",
        primary_topic="test",
        source_refs=[{"document_id": "doc-1"}],
        status="review_pending",
    )
    upsert_knowledge_object(
        conn,
        object_id="claim-tgt",
        object_type="claim",
        title="Target Claim",
        canonical_text="Target text for atomicity test.",
        authority_level="compiled",
        confidence="mid",
        primary_topic="test",
        source_refs=[{"document_id": "doc-2"}],
        status="review_pending",
    )
    conn.commit()

    # Install a BEFORE INSERT trigger that aborts the receipt INSERT.
    # This causes _store_merge_receipt to raise an sqlite3.OperationalError
    # inside the same transaction as the merge, testing atomic rollback.
    conn.execute(
        """CREATE TRIGGER force_receipt_failure
           BEFORE INSERT ON knowledge_governance_receipts
           FOR EACH ROW
           BEGIN
               SELECT RAISE(ABORT, 'simulated receipt write failure');
           END"""
    )
    conn.commit()
    conn.close()

    try:
        result = execute_approved_knowledge_merge_actions(
            db_path,
            request_id="atomicity-test-1",
            reviewed_by="test-operator",
            reason="test atomicity on receipt failure",
            actions=[{
                "action_type": "merge",
                "source_id": "claim-src",
                "target_id": "claim-tgt",
            }],
            max_retries=1,
        )
    except sqlite3.IntegrityError:
        result = {"status": "integrity_error_raised"}

    # The execute should NOT have succeeded
    assert result.get("status") != "ok", (
        f"Execute should have failed, got status={result.get('status')}"
    )

    # Verify: source still exists (merge was rolled back atomically)
    with _open_read_db(db_path) as check_conn:
        source = get_knowledge_object(check_conn, "claim-src")
        assert source is not None, (
            "Source was deleted despite receipt write failure — orphan merge!"
        )
        target = get_knowledge_object(check_conn, "claim-tgt")
        assert target is not None, "Target should still exist after rollback"
