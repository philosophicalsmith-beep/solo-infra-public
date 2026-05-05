"""Part A 测试：情报层 classification dead letter rescue。"""

from __future__ import annotations

import json
import sqlite3

from services.app.world_intelligence_classification_rescue import (
    list_classification_dead_letters,
    rescue_classification_dead_letter,
    _resolve_rescue_timeout,
)
from services.app.world_intelligence_ingest import (
    init_world_intelligence_tables,
    record_world_intel_raw_items,
)
from services.app.intelligence.build_classification import (
    _find_rescue_precomputed_classification,
    _prepare_default_classification_map,
)


# ---------------------------------------------------------------------------
# 测试 fixtures / helpers
# ---------------------------------------------------------------------------


def _insert_dead_letter(db_path: str, *, story_key: str, source_name: str = "test_feed",
                         source_item_id: str | None = None, title: str = "Test Story",
                         last_error_kind: str = "classification_timeout",
                         source_type: str = "rss",
                         published_at: str = "2026-05-01T00:00:00Z",
                         raw_payload: dict | None = None) -> None:
    """插入一条 raw item 并直接 UPDATE 成 dead_letter 状态（用于测试）。"""
    sid = source_item_id or f"{source_name}-{story_key}"
    record_world_intel_raw_items(
        db_path,
        run_id="run-test",
        source_name=source_name,
        items=[
            {
                "source_item_id": sid,
                "source_type": source_type,
                "title_original": title,
                "snippet_original": "A snippet about something.",
                "url": f"https://example.com/{story_key}",
                "publisher": "Test Publisher",
                "language": "English",
                "published_at": published_at,
                "raw_payload": dict(raw_payload or {}),
            }
        ],
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET process_state = 'dead_letter',
                story_key = ?,
                last_error_kind = ?,
                last_error = 'classification_not_ready',
                process_attempts = 3
            WHERE source_name = ? AND source_item_id = ?
            """,
            (story_key, last_error_kind, source_name, sid),
        )
        conn.commit()


def _make_mock_classifier(source: str = "cloud_model"):
    """返回一个总是声称 classification_source=source 的 mock 分类器。"""
    def mock_fn(*, items, config=None, **kwargs):
        return [{"classification_source": source, "classification_confidence": 0.9} for _ in items]
    return mock_fn


def _make_failing_classifier():
    """返回一个总是 timeout 的 mock 分类器（返回 rules）。"""
    def mock_fn(*, items, config=None, **kwargs):
        return [{"classification_source": "rules", "classification_confidence": 0.3} for _ in items]
    return mock_fn


def _make_exploding_classifier():
    """返回一个会抛异常的 mock 分类器。"""
    def mock_fn(*, items, config=None, **kwargs):
        raise TimeoutError("LLM timeout in test")
    return mock_fn


# ---------------------------------------------------------------------------
# list_classification_dead_letters
# ---------------------------------------------------------------------------


def test_list_classification_dead_letters_returns_empty_when_no_dead_letters(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    result = list_classification_dead_letters(db_path)

    assert result == []


def test_list_classification_dead_letters_returns_dead_letter_stories(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-abc", title="AI News Story")
    _insert_dead_letter(db_path, story_key="story-def", title="Market Update")

    result = list_classification_dead_letters(db_path)

    story_keys = {r["story_key"] for r in result}
    assert "story-abc" in story_keys
    assert "story-def" in story_keys
    for r in result:
        assert r["item_count"] >= 1
        assert r["rescue_attempts"] == 0
        assert r["rescue_give_up"] is False


def test_list_classification_dead_letters_excludes_non_timeout_dead_letters(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    # dead_letter 但 last_error_kind 是 'other'，不应出现在结果中
    _insert_dead_letter(db_path, story_key="story-other", last_error_kind="other")
    _insert_dead_letter(db_path, story_key="story-timeout", last_error_kind="classification_timeout")

    result = list_classification_dead_letters(db_path)

    story_keys = {r["story_key"] for r in result}
    assert "story-timeout" in story_keys
    assert "story-other" not in story_keys


def test_list_classification_dead_letters_shows_rescue_attempts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-xyz")
    # 手动写入 _rescue 元数据到 raw_payload_json
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET raw_payload_json = ?
            WHERE story_key = 'story-xyz'
            """,
            (json.dumps({"_rescue": {"attempts": 2, "give_up": False}}),),
        )
        conn.commit()

    result = list_classification_dead_letters(db_path)

    xyz = next(r for r in result if r["story_key"] == "story-xyz")
    assert xyz["rescue_attempts"] == 2
    assert xyz["rescue_give_up"] is False


# ---------------------------------------------------------------------------
# rescue_classification_dead_letter
# ---------------------------------------------------------------------------


def test_rescue_classification_dead_letter_succeeds_when_llm_returns_non_rules(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-1")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-1",
        request_id="rescue-test-001",
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "success"
    assert result["classification_source"] == "cloud_model"
    assert result["items_reset"] == 1
    assert result["idempotent_replay"] is False
    assert result["dry_run"] is False

    # 验证 DB 状态：items 应已 reset 到 pending
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state, process_attempts FROM world_intel_raw_items WHERE story_key = 'story-1'"
        ).fetchone()
    assert row[0] == "pending"
    assert row[1] == 0


def test_rescue_classification_dead_letter_fails_when_llm_returns_rules(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-2")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-2",
        request_id="rescue-test-002",
        batch_classification_fn=_make_failing_classifier(),
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "failed"
    assert result["items_reset"] == 0
    assert result["rescue_attempts"] == 1

    # 验证 DB 状态：items 仍是 dead_letter
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE story_key = 'story-2'"
        ).fetchone()
    assert row[0] == "dead_letter"


def test_rescue_classification_dead_letter_records_give_up_after_max_attempts(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-3")

    # 跑 3 次（max_rescue_attempts=3），每次失败
    for i in range(1, 4):
        result = rescue_classification_dead_letter(
            db_path,
            story_key="story-3",
            request_id=f"rescue-fail-{i:03d}",
            max_rescue_attempts=3,
            batch_classification_fn=_make_failing_classifier(),
        )

    assert result["rescue_result"] == "give_up"
    assert result["rescue_attempts"] == 3

    # 第 4 次调用，新 request_id，应直接返回 give_up
    result4 = rescue_classification_dead_letter(
        db_path,
        story_key="story-3",
        request_id="rescue-fail-004",
        max_rescue_attempts=3,
        batch_classification_fn=_make_mock_classifier("cloud_model"),  # 即使 mock 能成功
    )
    assert result4["rescue_result"] == "give_up"
    assert result4["items_reset"] == 0  # give_up 时不 reset


def test_rescue_classification_dead_letter_is_idempotent_on_same_request_id(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-4")

    first = rescue_classification_dead_letter(
        db_path,
        story_key="story-4",
        request_id="rescue-idem-001",
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )
    second = rescue_classification_dead_letter(
        db_path,
        story_key="story-4",
        request_id="rescue-idem-001",  # 同一 request_id
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert second["rescue_result"] == first["rescue_result"]
    assert second["items_reset"] == first["items_reset"]


def test_rescue_classification_dead_letter_no_items_when_story_key_not_found(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    result = rescue_classification_dead_letter(
        db_path,
        story_key="nonexistent-key",
        request_id="rescue-noitem-001",
        batch_classification_fn=_make_mock_classifier(),
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "no_items"
    assert result["items_reset"] == 0


def test_rescue_classification_dead_letter_dry_run_does_not_modify_db(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-dry")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-dry",
        request_id="rescue-dry-001",
        dry_run=True,
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert result["dry_run"] is True
    assert result["rescue_result"] == "success"
    assert result["items_reset"] == 0  # dry_run 不写 DB

    # DB 状态应保持 dead_letter
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT process_state FROM world_intel_raw_items WHERE story_key = 'story-dry'"
        ).fetchone()
    assert row[0] == "dead_letter"

    # dry_run 时 rescue 元数据也不应写入 raw_payload_json
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT raw_payload_json FROM world_intel_raw_items WHERE story_key = 'story-dry'"
        ).fetchone()
    payload = json.loads(row[0] or "{}")
    assert "_rescue" not in payload


def test_rescue_classification_dead_letter_handles_llm_exception(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-exc")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-exc",
        request_id="rescue-exc-001",
        batch_classification_fn=_make_exploding_classifier(),
    )

    assert result["status"] == "ok"
    assert result["rescue_result"] == "failed"
    assert "LLM timeout" in result["error"]
    assert result["items_reset"] == 0


def test_rescue_classification_dead_letter_requires_nonempty_story_key(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)

    result = rescue_classification_dead_letter(
        db_path,
        story_key="",
        request_id="rescue-empty-001",
        batch_classification_fn=_make_mock_classifier(),
    )

    assert result["status"] == "error"
    assert "required" in result["error"]


def test_rescue_only_resets_classification_timeout_items_not_other_dead_letters(tmp_path):
    """同一 story_key 下，只有 classification_timeout 的 items 应被 reset。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    # 插入两条同 story_key 的 items：一条 classification_timeout，一条 other
    _insert_dead_letter(
        db_path,
        story_key="story-mixed",
        source_name="feed-a",
        source_item_id="item-a",
        last_error_kind="classification_timeout",
    )
    _insert_dead_letter(
        db_path,
        story_key="story-mixed",
        source_name="feed-b",
        source_item_id="item-b",
        last_error_kind="other",
    )

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-mixed",
        request_id="rescue-mixed-001",
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert result["rescue_result"] == "success"
    assert result["items_reset"] == 1  # 只 reset 了 classification_timeout 那条

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT source_item_id, process_state FROM world_intel_raw_items WHERE story_key = 'story-mixed' ORDER BY source_item_id"
        ).fetchall()
    states = {r[0]: r[1] for r in rows}
    assert states["item-a"] == "pending"      # classification_timeout → reset
    assert states["item-b"] == "dead_letter"  # other → untouched


# ---------------------------------------------------------------------------
# _resolve_rescue_timeout
# ---------------------------------------------------------------------------


def test_resolve_rescue_timeout_returns_60_on_first_attempt():
    assert _resolve_rescue_timeout(0) == 60


def test_resolve_rescue_timeout_returns_90_on_second_attempt():
    assert _resolve_rescue_timeout(1) == 90


def test_resolve_rescue_timeout_returns_120_on_third_and_beyond():
    assert _resolve_rescue_timeout(2) == 120
    assert _resolve_rescue_timeout(3) == 120
    assert _resolve_rescue_timeout(99) == 120


def test_resolve_rescue_timeout_handles_negative_and_zero():
    assert _resolve_rescue_timeout(-1) == 60
    assert _resolve_rescue_timeout(0) == 60


# ---------------------------------------------------------------------------
# rescue 使用自动计算的 timeout（验证 timeout_seconds 字段和 LLM config 传入）
# ---------------------------------------------------------------------------


def test_rescue_passes_correct_timeout_for_first_attempt(tmp_path):
    """首次 rescue (attempts=0)，应使用 60s timeout 调用 LLM。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-timeout-1")

    received_configs: list[dict] = []

    def capture_config_classifier(*, items, config=None, **kwargs):
        received_configs.append(dict(config or {}))
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-timeout-1",
        request_id="rescue-timeout-001",
        batch_classification_fn=capture_config_classifier,
    )

    assert result["timeout_seconds"] == 60
    assert len(received_configs) == 1
    assert received_configs[0].get("cloud_timeout_seconds") == 60


def test_rescue_uses_90s_timeout_after_one_failed_attempt(tmp_path):
    """第二次 rescue (attempts=1)，应使用 90s timeout。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-timeout-2")

    # 模拟第一次失败
    rescue_classification_dead_letter(
        db_path,
        story_key="story-timeout-2",
        request_id="rescue-t2-fail-001",
        batch_classification_fn=_make_failing_classifier(),
    )

    received_configs: list[dict] = []

    def capture_config_classifier(*, items, config=None, **kwargs):
        received_configs.append(dict(config or {}))
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-timeout-2",
        request_id="rescue-t2-success-002",
        batch_classification_fn=capture_config_classifier,
    )

    assert result["timeout_seconds"] == 90
    assert received_configs[0].get("cloud_timeout_seconds") == 90


def test_rescue_attempts_use_same_representative_item_order_for_multi_item_story(tmp_path):
    """多 raw item story 读写同一个代表行，避免 attempts 读不到而一直停在 60s。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(
        db_path,
        story_key="story-representative-order",
        source_name="feed-a",
        source_item_id="item-a",
        published_at="2026-05-02T10:00:00Z",
    )
    _insert_dead_letter(
        db_path,
        story_key="story-representative-order",
        source_name="feed-b",
        source_item_id="item-b",
        published_at="2026-05-01T10:00:00Z",
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET fetched_at = ?
            WHERE source_name = ? AND source_item_id = ?
            """,
            ("2026-05-01T00:00:00Z", "feed-a", "item-a"),
        )
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET fetched_at = ?
            WHERE source_name = ? AND source_item_id = ?
            """,
            ("2026-05-03T00:00:00Z", "feed-b", "item-b"),
        )
        conn.commit()

    first = rescue_classification_dead_letter(
        db_path,
        story_key="story-representative-order",
        request_id="rescue-representative-order-001",
        batch_classification_fn=_make_failing_classifier(),
    )
    assert first["timeout_seconds"] == 60

    received_configs: list[dict] = []

    def capture_config_classifier(*, items, config=None, **kwargs):
        received_configs.append(dict(config or {}))
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    second = rescue_classification_dead_letter(
        db_path,
        story_key="story-representative-order",
        request_id="rescue-representative-order-002",
        batch_classification_fn=capture_config_classifier,
    )

    assert second["timeout_seconds"] == 90
    assert received_configs[0].get("cloud_timeout_seconds") == 90


def test_rescue_result_includes_duration_ms(tmp_path):
    """rescue 结果应包含 duration_ms 字段（整数，≥0）。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-dur-1")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-dur-1",
        request_id="rescue-dur-001",
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert "duration_ms" in result
    assert isinstance(result["duration_ms"], int)
    assert result["duration_ms"] >= 0


def test_rescue_passes_classification_config_and_rescue_timeout_overrides_input_timeout(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-config-1")

    received_configs: list[dict] = []

    def capture_config_classifier(*, items, config=None, **kwargs):
        received_configs.append(dict(config or {}))
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    rescue_classification_dead_letter(
        db_path,
        story_key="story-config-1",
        request_id="rescue-config-001",
        classification_config={
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "secret-key-123",
            "cloud_model": "base-model",
            "classification_cloud_model": "classification-model",
            "disable_cloud": False,
            "cloud_timeout_seconds": 5,
        },
        batch_classification_fn=capture_config_classifier,
    )

    assert len(received_configs) == 1
    assert received_configs[0]["cloud_base_url"] == "https://api.example.com/v1"
    assert received_configs[0]["cloud_api_key"] == "secret-key-123"
    assert received_configs[0]["cloud_model"] == "base-model"
    assert received_configs[0]["classification_cloud_model"] == "classification-model"
    assert received_configs[0]["disable_cloud"] is False
    assert received_configs[0]["cloud_timeout_seconds"] == 60


def test_rescue_returns_sanitized_diagnostics_without_secret_values(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-diagnostics-1")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-diagnostics-1",
        request_id="rescue-diag-001",
        classification_config={
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "top-secret-key",
            "cloud_model": "shared-model",
            "disable_cloud": False,
        },
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    diagnostics = result["diagnostics"]
    assert diagnostics["cloud_base_url"] == {
        "present": True,
        "expected": True,
        "fallback_reason": "",
    }
    assert diagnostics["cloud_api_key"] == {
        "present": True,
        "expected": True,
        "fallback_reason": "",
    }
    assert diagnostics["classification_cloud_model"] == {
        "present": False,
        "expected": False,
        "fallback_reason": "fallback_to_cloud_model",
    }
    assert diagnostics["cloud_runner"] == {
        "present": True,
        "expected": True,
        "fallback_reason": "",
    }
    assert "top-secret-key" not in json.dumps(result, ensure_ascii=False)
    assert "https://api.example.com/v1" not in json.dumps(result, ensure_ascii=False)


def test_rescue_builds_payload_contract_fields_for_classification(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(
        db_path,
        story_key="story-payload-1",
        source_name="feed-a",
        source_item_id="item-a",
        title="Global Markets Rally",
        source_type="rss",
        published_at="2026-05-02T10:00:00Z",
    )
    _insert_dead_letter(
        db_path,
        story_key="story-payload-1",
        source_name="feed-b",
        source_item_id="item-b",
        title="Global Markets Rally Update",
        source_type="wire",
        published_at="2026-05-02T09:30:00Z",
    )

    received_items: list[dict] = []

    def capture_items_classifier(*, items, config=None, **kwargs):
        received_items.extend(items)
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    rescue_classification_dead_letter(
        db_path,
        story_key="story-payload-1",
        request_id="rescue-payload-001",
        batch_classification_fn=capture_items_classifier,
    )

    event = received_items[0]["event"]
    assert event["normalized_title"] != ""
    assert event["published_at"] == "2026-05-02T10:00:00Z"
    assert event["source_mix"] == ["rss", "wire"]
    assert event["merge_strategy"] == "story_key_rescue_rebuild"
    assert event["merge_confidence"] == 0.85
    assert event["sources"][0]["source_type"] == "rss"
    assert event["sources"][0]["published_at"] == "2026-05-02T10:00:00Z"
    assert event["sources"][0]["title_original"] == "Global Markets Rally"


def test_rescue_diagnostics_show_classification_cloud_model_present_when_supplied(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-classify-model-1")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-classify-model-1",
        request_id="rescue-classify-model-001",
        classification_config={
            "cloud_base_url": "https://api.example.com/v1",
            "cloud_api_key": "secret-key-456",
            "cloud_model": "shared-model",
            "classification_cloud_model": "classification-only-model",
            "disable_cloud": False,
        },
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert result["diagnostics"]["classification_cloud_model"] == {
        "present": True,
        "expected": True,
        "fallback_reason": "",
    }


def test_rescue_uses_same_representative_row_for_attempt_progression_across_multi_item_story(tmp_path):
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(
        db_path,
        story_key="story-representative-1",
        source_name="feed-a",
        source_item_id="item-a",
        title="Representative A",
        source_type="rss",
        published_at="2026-05-02T10:00:00Z",
    )
    _insert_dead_letter(
        db_path,
        story_key="story-representative-1",
        source_name="feed-b",
        source_item_id="item-b",
        title="Representative B",
        source_type="wire",
        published_at="2026-05-02T09:00:00Z",
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET fetched_at = ?
            WHERE story_key = ? AND source_item_id = ?
            """,
            ("2026-05-02T08:00:00Z", "story-representative-1", "item-a"),
        )
        conn.execute(
            """
            UPDATE world_intel_raw_items
            SET fetched_at = ?
            WHERE story_key = ? AND source_item_id = ?
            """,
            ("2026-05-02T11:00:00Z", "story-representative-1", "item-b"),
        )
        conn.commit()

    first = rescue_classification_dead_letter(
        db_path,
        story_key="story-representative-1",
        request_id="rescue-representative-001",
        batch_classification_fn=_make_failing_classifier(),
    )
    second_configs: list[dict] = []

    def capture_second_config(*, items, config=None, **kwargs):
        second_configs.append(dict(config or {}))
        return [{"classification_source": "rules", "classification_confidence": 0.3}]

    second = rescue_classification_dead_letter(
        db_path,
        story_key="story-representative-1",
        request_id="rescue-representative-002",
        batch_classification_fn=capture_second_config,
    )

    assert first["rescue_result"] == "failed"
    assert first["rescue_attempts"] == 1
    assert first["timeout_seconds"] == 60
    assert second["rescue_attempts"] == 2
    assert second["timeout_seconds"] == 90
    assert len(second_configs) == 1
    assert second_configs[0]["cloud_timeout_seconds"] == 90


# ---------------------------------------------------------------------------
# rescue 成功后写入 precomputed_classification（核心修复：90s rescue 不触发 45s 主链重分类）
# ---------------------------------------------------------------------------


def test_rescue_writes_precomputed_classification_on_success(tmp_path):
    """rescue 成功后，raw_payload['_rescue']['precomputed_classification'] 应写入分类结果。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-precomp-1")

    result = rescue_classification_dead_letter(
        db_path,
        story_key="story-precomp-1",
        request_id="rescue-precomp-001",
        batch_classification_fn=_make_mock_classifier("cloud_model"),
    )

    assert result["rescue_result"] == "success"

    # 验证 DB：raw_payload["_rescue"]["precomputed_classification"] 应存在
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT raw_payload_json FROM world_intel_raw_items WHERE story_key = 'story-precomp-1'"
        ).fetchone()
    payload = json.loads(row[0] or "{}")
    precomputed = payload.get("_rescue", {}).get("precomputed_classification", {})
    assert precomputed.get("classification_source") == "cloud_model"


def test_rescue_does_not_write_precomputed_on_failure(tmp_path):
    """rescue 失败时，不应写入 precomputed_classification。"""
    db_path = str(tmp_path / "fact.db")
    init_world_intelligence_tables(db_path)
    _insert_dead_letter(db_path, story_key="story-precomp-fail")

    rescue_classification_dead_letter(
        db_path,
        story_key="story-precomp-fail",
        request_id="rescue-precomp-fail-001",
        batch_classification_fn=_make_failing_classifier(),
    )

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT raw_payload_json FROM world_intel_raw_items WHERE story_key = 'story-precomp-fail'"
        ).fetchone()
    payload = json.loads(row[0] or "{}")
    assert "precomputed_classification" not in payload.get("_rescue", {})


# ---------------------------------------------------------------------------
# _find_rescue_precomputed_classification + _prepare_default_classification_map
# ---------------------------------------------------------------------------


def test_find_rescue_precomputed_classification_returns_none_when_no_items():
    story_context: dict = {"story_key": "sk1", "raw_items": []}
    assert _find_rescue_precomputed_classification(story_context) is None


def test_find_rescue_precomputed_classification_returns_none_when_source_is_rules():
    story_context = {
        "story_key": "sk2",
        "raw_items": [
            {"raw_payload": {"_rescue": {"precomputed_classification": {"classification_source": "rules"}}}}
        ],
    }
    assert _find_rescue_precomputed_classification(story_context) is None


def test_find_rescue_precomputed_classification_returns_result_when_valid():
    precomputed = {"classification_source": "cloud_model", "classification_confidence": 0.9}
    story_context = {
        "story_key": "sk3",
        "raw_items": [
            {"raw_payload": {"_rescue": {"precomputed_classification": precomputed}}}
        ],
    }
    result = _find_rescue_precomputed_classification(story_context)
    assert result is not None
    assert result["classification_source"] == "cloud_model"


def test_prepare_classification_map_uses_rescue_precomputed_and_skips_llm():
    """rescue 成功后主链 build 应直接使用预计算结果，LLM 不被调用（核心防重复 timeout 验证）。"""
    precomputed = {"classification_source": "cloud_model", "classification_confidence": 0.9}
    story_contexts = [
        {
            "story_key": "precomp-story-1",
            "group": {"title_original": "Test Story"},
            "raw_items": [
                {"raw_payload": {"_rescue": {"precomputed_classification": precomputed}}}
            ],
        }
    ]

    llm_call_count = [0]

    def counting_classifier(*, items, config=None, **kwargs):
        llm_call_count[0] += 1
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    result_map, stats = _prepare_default_classification_map(
        story_contexts=story_contexts,
        classification_story_budget=None,
        batch_classification_fn=counting_classifier,
    )

    # LLM 不应被调用
    assert llm_call_count[0] == 0
    # 结果应使用预计算分类
    assert result_map["precomp-story-1"]["classification_source"] == "cloud_model"
    # 统计中不计为 attempted（precomputed 跳过 LLM）
    assert stats["attempted_count"] == 0


def test_prepare_classification_map_calls_llm_when_no_precomputed():
    """没有 rescue 预计算结果时，主链应正常调用 LLM。"""
    story_contexts = [
        {
            "story_key": "normal-story-1",
            "group": {"title_original": "Normal Story"},
            "raw_items": [],  # 无 precomputed
        }
    ]

    llm_call_count = [0]

    def counting_classifier(*, items, config=None, **kwargs):
        llm_call_count[0] += 1
        return [{"classification_source": "cloud_model", "classification_confidence": 0.9}]

    _prepare_default_classification_map(
        story_contexts=story_contexts,
        classification_story_budget=None,
        batch_classification_fn=counting_classifier,
    )

    assert llm_call_count[0] == 1
