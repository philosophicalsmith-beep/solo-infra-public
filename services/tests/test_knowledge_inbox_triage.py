from knowledge_base.store import enqueue_knowledge_inbox_item, get_knowledge_inbox_item, init_db
from services.app.knowledge_pipeline.inbox_triage import run_inbox_triage_worker
from services.app.knowledge_pipeline.schemas import TriageCandidate, TriageResult
from datetime import datetime
from unittest.mock import patch


def test_triage_worker_claims_ready_items_only(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    ready = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-ready",
            "title": "可分诊材料",
            "raw_content": "AI agents 发布了新的工作流方法。",
            "content_hash": "hash-ready",
            "document_id": "doc-ready",
            "extract_status": "done",
        },
    )
    waiting = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_url",
            "source_channel": "telegram",
            "source_item_id": "msg-waiting",
            "title": "待抽取材料",
            "url": "https://example.com/waiting",
            "content_hash": "hash-waiting",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="ai-agents",
            object_candidates=[
                TriageCandidate(
                    object_type="event",
                    title="AI Agents 进展",
                    canonical_text="有新的 agent workflow 发布。",
                )
            ],
        ),
        limit=10,
    )

    assert report["claimed"] == 1
    assert report["done"] == 1
    assert report["triage_mode"] == "llm"
    assert report["warnings"] == []
    ready_item = get_knowledge_inbox_item(conn, ready["inbox_id"])
    waiting_item = get_knowledge_inbox_item(conn, waiting["inbox_id"])
    assert ready_item is not None
    assert ready_item["triage_status"] == "done"
    assert ready_item["route_decision"] == "knowledge"
    assert waiting_item is not None
    assert waiting_item["triage_status"] == "pending"
    conn.close()


def test_triage_timeout_marks_retry_instead_of_drop(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-timeout",
            "title": "会超时的材料",
            "raw_content": "这条材料会触发 triage 超时。",
            "content_hash": "hash-timeout",
            "document_id": "doc-timeout",
            "extract_status": "done",
        },
    )

    def _raise_timeout(**_kwargs):
        raise TimeoutError("llm timeout")

    report = run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=_raise_timeout,
        limit=10,
        retry_after_seconds=30,
        timeout_retry_after_seconds=900,
        max_attempts=5,
    )

    assert report["claimed"] == 1
    assert report["failed"] == 1
    inbox_item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert inbox_item is not None
    assert inbox_item["triage_status"] == "failed"
    assert inbox_item["attempt_count"] == 1
    assert inbox_item["next_retry_at"] != ""
    retry_after = datetime.fromisoformat(inbox_item["next_retry_at"]) - datetime.fromisoformat(inbox_item["updated_at"])
    assert retry_after.total_seconds() >= 900
    conn.close()


def test_triage_worker_defers_whole_batch_on_rate_limit(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    first = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-rate-limit-1",
            "title": "限流材料 1",
            "raw_content": "第一条限流测试材料。",
            "content_hash": "hash-rate-limit-1",
            "document_id": "doc-rate-limit-1",
            "extract_status": "done",
        },
    )
    second = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-rate-limit-2",
            "title": "限流材料 2",
            "raw_content": "第二条限流测试材料。",
            "content_hash": "hash-rate-limit-2",
            "document_id": "doc-rate-limit-2",
            "extract_status": "done",
        },
    )

    def _raise_rate_limit(*, materials, now=None):
        del materials, now
        raise RuntimeError("Error code: 429 - concurrency allocated quota exceeded")

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=_raise_rate_limit,
        llm_extract_runner=lambda **_: (_ for _ in ()).throw(AssertionError("single runner should not be used")),
        limit=10,
        retry_after_seconds=30,
        rate_limit_retry_after_seconds=1800,
        max_attempts=5,
    )

    assert report["claimed"] == 2
    assert report["failed"] == 2
    assert "llm_batch_runner_rate_limit" in report["warnings"]
    for inbox_id in (first["inbox_id"], second["inbox_id"]):
        item = get_knowledge_inbox_item(conn, inbox_id)
        assert item is not None
        assert item["triage_status"] == "failed"
        retry_after = datetime.fromisoformat(item["next_retry_at"]) - datetime.fromisoformat(item["updated_at"])
        assert retry_after.total_seconds() >= 1800
    conn.close()


def test_triage_worker_reports_fallback_mode_without_llm_runner(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-fallback",
            "title": "OpenAI 发布新的 agent workflow 方法",
            "raw_content": "这份材料介绍新的 agent workflow 方法与部署经验。",
            "content_hash": "hash-fallback",
            "document_id": "doc-fallback",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        limit=10,
    )

    assert report["claimed"] == 1
    assert report["done"] == 1
    assert report["triage_mode"] == "fallback"
    assert report["warnings"] == ["llm_runner_unavailable"]
    item = conn.execute("SELECT triage_payload_json FROM knowledge_inbox").fetchone()
    assert item is not None
    assert '"triage_mode": "fallback"' in item["triage_payload_json"]
    assert '"triage_fallback": true' in item["triage_payload_json"]
    conn.close()


def test_triage_failure_persists_error_kind_in_provenance(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-error-kind",
            "title": "会限流的材料",
            "raw_content": "这条材料会触发 triage 限流。",
            "content_hash": "hash-error-kind",
            "document_id": "doc-error-kind",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=lambda **_: (_ for _ in ()).throw(RuntimeError("429 rate limit")),
        limit=10,
        retry_after_seconds=30,
        rate_limit_retry_after_seconds=1800,
        max_attempts=5,
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["failed"] == 1
    assert item is not None
    assert item["triage_status"] == "failed"
    assert item["provenance"]["last_error_kind"] == "rate_limit"
    assert item["provenance"]["triage_error_kind"] == "rate_limit"
    assert item["write_status"] == "pending"
    conn.close()


def test_triage_worker_uses_batch_runner_when_available(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-batch-1",
            "title": "材料 1",
            "raw_content": "这是第一条需要批量分诊的材料。",
            "content_hash": "hash-batch-1",
            "document_id": "doc-batch-1",
            "extract_status": "done",
        },
    )
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-batch-2",
            "title": "材料 2",
            "raw_content": "这是第二条需要批量分诊的材料。",
            "content_hash": "hash-batch-2",
            "document_id": "doc-batch-2",
            "extract_status": "done",
        },
    )
    calls: list[list[str]] = []

    report = run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=lambda **_: (_ for _ in ()).throw(AssertionError("single runner should not be used")),
        llm_batch_runner=lambda *, materials, now=None: calls.append([item["title"] for item in materials]) or [
            TriageResult(
                route="knowledge",
                primary_topic="topic-1",
                object_candidates=[
                    TriageCandidate(
                        object_type="topic",
                        title="topic-1",
                        canonical_text="主题聚合：topic-1",
                    )
                ],
            ),
            TriageResult(route="archive_only", primary_topic=None, object_candidates=[]),
        ],
        limit=10,
    )

    assert report["claimed"] == 2
    assert report["done"] == 2
    assert report["triage_mode"] == "llm_batch"
    assert report["llm_batch_calls"] == 1
    assert report["llm_batch_items"] == 2
    assert report["llm_single_fallbacks"] == 0
    assert calls == [["材料 1", "材料 2"]]
    conn.close()


def test_triage_worker_marks_freshrss_archive_only_items_read_after_triage(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry/archive-only",
            "title": "普通资讯",
            "raw_content": "这是一条不值得沉淀到正式知识层的资讯。",
            "content_hash": "hash-archive-only",
            "document_id": "doc-archive-only",
            "extract_status": "done",
            "provenance": {"freshrss_id": "entry/archive-only", "url": "https://example.com/archive-only"},
        },
    )

    with patch(
        "services.app.knowledge_pipeline.inbox_triage.mark_consumed_knowledge_freshrss_items_read",
        return_value={"candidate_count": 1, "marked_count": 1, "failed_count": 0, "skipped_count": 0},
    ) as mock_readback:
        report = run_inbox_triage_worker(
            conn=conn,
            llm_extract_runner=lambda **_: TriageResult(
                route="archive_only",
                primary_topic=None,
                object_candidates=[],
            ),
            limit=10,
        )

    assert report["done"] == 1
    assert report["readback"]["candidate_count"] == 1
    mock_readback.assert_called_once()
    assert len(mock_readback.call_args.kwargs["inbox_items"]) == 1
    conn.close()


def test_triage_worker_keeps_ambiguous_freshrss_items_for_review_without_early_readback(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "freshrss_knowledge",
            "source_channel": "freshrss",
            "source_item_id": "entry/review",
            "title": "OpenAI 推出新的订阅方案",
            "raw_content": "这条资讯主要介绍发布时间、用户覆盖范围和市场反应，属于短周期产品动态。",
            "content_hash": "hash-review",
            "document_id": "doc-review",
            "extract_status": "done",
            "provenance": {"freshrss_id": "entry/review", "url": "https://example.com/review"},
        },
    )

    with patch(
        "services.app.knowledge_pipeline.inbox_triage.mark_consumed_knowledge_freshrss_items_read",
        return_value={"candidate_count": 0, "marked_count": 0, "failed_count": 0, "skipped_count": 0},
    ) as mock_readback:
        report = run_inbox_triage_worker(
            conn=conn,
            llm_extract_runner=lambda **_: TriageResult(
                route="knowledge",
                primary_topic="OpenAI 订阅方案",
                object_candidates=[],
            ),
            limit=10,
        )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert report["routes"]["review"] == 1
    assert report["readback"]["candidate_count"] == 0
    mock_readback.assert_not_called()
    assert item is not None
    assert item["route_decision"] == "review"
    assert item["triage_payload"]["primary_topic"] == "OpenAI 订阅方案"
    assert item["triage_payload"]["object_candidates"]
    conn.close()
def test_triage_worker_hydrates_empty_knowledge_objects_from_batch_result(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-batch-hydrate",
            "title": "模型部署方法更新",
            "raw_content": "这份材料介绍模型部署方法、适用边界与工作流变化。",
            "content_hash": "hash-batch-hydrate",
            "document_id": "doc-batch-hydrate",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=lambda *, materials, now=None: [
            TriageResult(route="knowledge", primary_topic="模型部署方法更新", object_candidates=[])
        ],
        limit=10,
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert report["object_hydration_fallbacks"] == 1
    assert item is not None
    assert item["triage_status"] == "done"
    assert item["route_decision"] == "knowledge"
    assert item["triage_payload"]["primary_topic"] == "模型部署方法更新"
    assert item["triage_payload"]["object_candidates"]
    assert {candidate["object_type"] for candidate in item["triage_payload"]["object_candidates"]} >= {"event", "topic"}
    conn.close()


def test_triage_worker_repairs_incomplete_batch_result_with_single_runner(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-batch-repair",
            "title": "模型部署方法更新",
            "raw_content": "这份材料介绍模型部署方法、适用边界与工作流变化。",
            "content_hash": "hash-batch-repair",
            "document_id": "doc-batch-repair",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=lambda *, materials, now=None: [
            TriageResult(route="knowledge", primary_topic="模型部署方法更新", object_candidates=[])
        ],
        llm_extract_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="模型部署方法更新",
            object_candidates=[
                TriageCandidate(
                    object_type="topic",
                    title="模型部署方法更新",
                    canonical_text="主题聚合：模型部署方法更新",
                ),
                TriageCandidate(
                    object_type="claim",
                    title="模型部署方法更新的结论",
                    canonical_text="部署方法需要明确适用边界与工作流变化。",
                ),
            ],
        ),
        limit=10,
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert report["llm_single_repairs"] == 1
    assert report["object_hydration_fallbacks"] == 0
    assert item is not None
    assert {candidate["object_type"] for candidate in item["triage_payload"]["object_candidates"]} == {"topic", "claim"}
    conn.close()


def test_triage_worker_shrinks_failed_batches_before_single_fallback(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    for index in range(4):
        enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "telegram_longtext",
                "source_channel": "telegram",
                "source_item_id": f"msg-batch-{index}",
                "title": f"材料 {index}",
                "raw_content": f"这是第 {index} 条需要批量分诊的材料。",
                "content_hash": f"hash-batch-{index}",
                "document_id": f"doc-batch-{index}",
                "extract_status": "done",
            },
        )

    def _batch_runner(*, materials, now=None):
        if len(materials) > 2:
            raise ValueError("schema drift in large batch")
        return [
            TriageResult(
                route="knowledge",
                primary_topic=item["title"],
                object_candidates=[
                    TriageCandidate(
                        object_type="topic",
                        title=item["title"],
                        canonical_text=f"主题聚合：{item['title']}",
                    )
                ],
            )
            for item in materials
        ]

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=_batch_runner,
        llm_extract_runner=lambda **_: (_ for _ in ()).throw(AssertionError("single runner should not be used")),
        limit=10,
        llm_batch_size=4,
    )

    assert report["done"] == 4
    assert report["llm_batch_calls"] == 2
    assert report["llm_batch_attempts"] >= 3
    assert report["llm_batch_shrinks"] == 1
    assert report["llm_single_fallbacks"] == 0
    conn.close()


def test_triage_worker_repairs_missing_batch_results_without_shrinking(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    for index in range(2):
        enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "telegram_longtext",
                "source_channel": "telegram",
                "source_item_id": f"msg-missing-{index}",
                "title": f"材料 {index}",
                "raw_content": f"这是第 {index} 条需要批量分诊的材料。",
                "content_hash": f"hash-missing-{index}",
                "document_id": f"doc-missing-{index}",
                "extract_status": "done",
            },
        )

    def _batch_runner(*, materials, now=None):
        return [
            TriageResult(
                route="knowledge",
                primary_topic=materials[0]["title"],
                object_candidates=[
                    TriageCandidate(
                        object_type="topic",
                        title=materials[0]["title"],
                        canonical_text=f"主题聚合：{materials[0]['title']}",
                    )
                ],
            )
        ]

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=_batch_runner,
        llm_extract_runner=lambda *, title, **_: TriageResult(
            route="knowledge",
            primary_topic=title,
            object_candidates=[
                TriageCandidate(
                    object_type="claim",
                    title=f"{title} 结论",
                    canonical_text=f"{title} 需要单条修复。",
                )
            ],
        ),
        limit=10,
        llm_batch_size=2,
    )

    items = [
        tuple(row)
        for row in conn.execute(
        "SELECT triage_status, route_decision FROM knowledge_inbox ORDER BY source_item_id ASC"
        ).fetchall()
    ]
    assert report["done"] == 2
    assert report["llm_batch_calls"] == 1
    assert report["llm_batch_shrinks"] == 0
    assert report["llm_single_fallbacks"] == 1
    assert items == [("done", "knowledge"), ("done", "knowledge")]
    conn.close()


def test_triage_worker_shrinks_timeout_batches_before_deferring_items(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    for index in range(4):
        enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "telegram_longtext",
                "source_channel": "telegram",
                "source_item_id": f"msg-timeout-batch-{index}",
                "title": f"超时材料 {index}",
                "raw_content": f"这是第 {index} 条会触发 batch timeout 缩批的材料。",
                "content_hash": f"hash-timeout-batch-{index}",
                "document_id": f"doc-timeout-batch-{index}",
                "extract_status": "done",
            },
        )

    def _batch_runner(*, materials, now=None):
        if len(materials) > 1:
            raise TimeoutError("llm batch timeout")
        return [
            TriageResult(
                route="knowledge",
                primary_topic=materials[0]["title"],
                object_candidates=[
                    TriageCandidate(
                        object_type="topic",
                        title=materials[0]["title"],
                        canonical_text=f"主题聚合：{materials[0]['title']}",
                    )
                ],
            )
        ]

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=_batch_runner,
        llm_extract_runner=lambda **_: (_ for _ in ()).throw(AssertionError("single runner should not be used")),
        limit=10,
        llm_batch_size=4,
    )

    items = [
        tuple(row)
        for row in conn.execute(
            "SELECT triage_status, route_decision FROM knowledge_inbox ORDER BY source_item_id ASC"
        ).fetchall()
    ]
    assert report["done"] == 4
    assert report["failed"] == 0
    assert report["llm_batch_shrinks"] >= 3
    assert "llm_batch_runner_timeout" in report["warnings"]
    assert report["llm_single_fallbacks"] == 0
    assert items == [("done", "knowledge")] * 4
    conn.close()


def test_triage_worker_repairs_invalid_batch_payload_with_single_runner(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-invalid-batch-payload",
            "title": "模型部署方法更新",
            "raw_content": "这份材料介绍模型部署方法、适用边界与工作流变化。",
            "content_hash": "hash-invalid-batch-payload",
            "document_id": "doc-invalid-batch-payload",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_batch_runner=lambda *, materials, now=None: [
            {
                "route": "knowledge",
                "primary_topic": "模型部署方法更新",
                "object_candidates": [
                    {
                        "object_type": "memo",
                        "title": "错误对象",
                        "canonical_text": "这是一条不合法的 object_type。",
                    }
                ],
            }
        ],
        llm_extract_runner=lambda **_: TriageResult(
            route="knowledge",
            primary_topic="模型部署方法更新",
            object_candidates=[
                TriageCandidate(
                    object_type="topic",
                    title="模型部署方法更新",
                    canonical_text="主题聚合：模型部署方法更新",
                ),
                TriageCandidate(
                    object_type="claim",
                    title="模型部署方法更新的结论",
                    canonical_text="部署方法需要明确适用边界与工作流变化。",
                ),
            ],
        ),
        limit=10,
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert report["failed"] == 0
    # P1-1: _normalize_candidate_object_type now repairs 'memo' → 'topic' in the
    # batch result directly, so no single-runner fallback repair is needed.
    assert report["llm_single_repairs"] == 0
    assert item is not None
    assert item["triage_status"] == "done"
    # Batch result had only one candidate (memo→topic after normalization).
    assert {candidate["object_type"] for candidate in item["triage_payload"]["object_candidates"]} == {"topic"}
    conn.close()


def test_triage_worker_falls_back_after_single_runner_contract_error(tmp_path):
    conn = init_db(str(tmp_path / "knowledge.db"))
    enqueue_result = enqueue_knowledge_inbox_item(
        conn,
        {
            "source_type": "telegram_longtext",
            "source_channel": "telegram",
            "source_item_id": "msg-invalid-single-payload",
            "title": "OpenAI 发布新的 agent workflow 方法",
            "raw_content": "这份材料介绍新的 agent workflow 方法与部署经验。",
            "content_hash": "hash-invalid-single-payload",
            "document_id": "doc-invalid-single-payload",
            "extract_status": "done",
        },
    )

    report = run_inbox_triage_worker(
        conn=conn,
        llm_extract_runner=lambda **_: '{"route": "knowledge", "object_candidates": [{"object_type": "memo"}]',
        limit=10,
    )

    item = get_knowledge_inbox_item(conn, enqueue_result["inbox_id"])
    assert report["done"] == 1
    assert report["failed"] == 0
    assert "triage_contract_fallback" in report["warnings"]
    assert item is not None
    assert item["triage_status"] == "done"
    assert item["route_decision"] == "knowledge"
    assert all(candidate["object_type"] in {"event", "topic", "claim", "procedure"} for candidate in item["triage_payload"]["object_candidates"])
    conn.close()
