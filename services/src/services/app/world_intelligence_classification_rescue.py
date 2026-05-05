"""情报层 classification dead letter rescue。

当 world_intel_raw_items.last_error_kind = 'classification_timeout' 时，
说明原始 LLM 调用在 45s timeout 内未返回，process_state 最终升级为 'dead_letter'。

本模块提供两个公开函数：
  - list_classification_dead_letters: 列出当前所有 classification_timeout dead letter story_key
  - rescue_classification_dead_letter: 单条 story_key，用递增 timeout 重试 classification；
      成功后 reset 回 pending 并把分类结果写入 raw_payload["_rescue"]["precomputed_classification"]，
      让主链下次 build 直接读取预计算结果，跳过 LLM 调用，避免再次 timeout。

rescue 元数据存入 raw_payload_json["_rescue"] 字段（各 item 的代表行，即 fetched_at 最晚一行）：
  {
    "attempts": N,
    "last_at": "2026-05-02T10:00:00+08:00",
    "give_up": false,
    "precomputed_classification": {...},   # 仅成功后写入，供主链 build 读取
    "last_receipt": {"request_id": "...", "status": "...", "classification_source": "...",
                     "timeout_seconds": N, "duration_ms": N, "attempted_at": "..."}
  }
若同一 request_id 再次调用，直接返回上次结果（幂等 replay）。

timeout 自动升级策略（由 _resolve_rescue_timeout 计算，不暴露给调用者）：
  attempts=0 → 60s，attempts=1 → 90s，attempts≥2 → 120s
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from services.app.intelligence.inference import batch_world_intelligence_classification
from services.app.intelligence.schema import (
    connect_world_intelligence_db,
    init_world_intelligence_tables,
)
from services.app.world_intelligence_models import format_dt, normalize_title

logger = logging.getLogger(__name__)

# 最多尝试 rescue 几次后放弃
DEFAULT_MAX_RESCUE_ATTEMPTS = 3

# rescue timeout 递增策略：attempts=0→60s，1→90s，≥2→120s
_RESCUE_TIMEOUT_BY_ATTEMPT: tuple[int, ...] = (60, 90, 120)
_RESCUE_REPRESENTATIVE_ORDER_SQL = "COALESCE(NULLIF(published_at, ''), fetched_at) DESC, fetched_at DESC"
_SUPPORTED_CLASSIFICATION_CONFIG_KEYS = {
    "cloud_base_url",
    "cloud_api_key",
    "cloud_model",
    "classification_cloud_model",
    "disable_cloud",
    "cloud_timeout_seconds",
}


def _resolve_rescue_timeout(attempts: int) -> int:
    """根据已有 rescue 次数选择 timeout（不暴露给调用者）。

    attempts=0（首次）→ 60s，1 → 90s，≥2 → 120s。
    """
    idx = min(max(0, int(attempts or 0)), len(_RESCUE_TIMEOUT_BY_ATTEMPT) - 1)
    return _RESCUE_TIMEOUT_BY_ATTEMPT[idx]


# ---------------------------------------------------------------------------
# 内部查询 helpers
# ---------------------------------------------------------------------------


def _read_dead_letter_items_for_story(
    conn,
    story_key: str,
) -> list[dict[str, Any]]:
    """返回该 story_key 所有仍处于 dead_letter + classification_timeout 状态的 raw items。"""
    rows = conn.execute(
        f"""
        SELECT
            source_name, source_item_id, source_type, url, domain,
            title_original, snippet_original, publisher, language,
            published_at, fetched_at, raw_payload_json
        FROM world_intel_raw_items
        WHERE story_key = ?
          AND process_state = 'dead_letter'
          AND last_error_kind = 'classification_timeout'
        ORDER BY {_RESCUE_REPRESENTATIVE_ORDER_SQL}
        """,
        (str(story_key or "").strip(),),
    ).fetchall()
    return [
        {
            "source_name": row[0],
            "source_item_id": row[1],
            "source_type": row[2],
            "url": row[3],
            "domain": row[4],
            "title_original": row[5],
            "snippet_original": row[6],
            "publisher": row[7],
            "language": row[8],
            "published_at": row[9],
            "fetched_at": row[10],
            "raw_payload": json.loads(row[11] or "{}"),
        }
        for row in rows
    ]


def _build_event_for_classification(
    story_key: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """从 dead letter items 重建接近主链 group 合同的 event dict。"""
    # 取 fetched_at 最晚的 item 作为代表（items 已按 fetched_at DESC 排序）
    primary = items[0]
    sources = [
        {
            "url": item["url"],
            "domain": item["domain"],
            "publisher": item["publisher"],
            "source_name": item["source_name"],
            "source_type": str(item.get("source_type") or ""),
            "published_at": str(item.get("published_at") or ""),
            "title_original": str(item.get("title_original") or ""),
        }
        for item in items
    ]
    source_mix = sorted({str(item.get("source_type") or "unknown") for item in items})
    source_count = len(items)
    return {
        "normalized_title": normalize_title(primary.get("title_original")),
        "title_original": str(primary["title_original"] or ""),
        "snippet_original": str(primary["snippet_original"] or ""),
        "story_key": story_key,
        "source_count": source_count,
        "sources": sources,
        "merge_strategy": "story_key_rescue_rebuild",
        "merge_confidence": 0.85 if source_count > 1 else 0.72,
        "source_mix": source_mix,
        "published_at": str(primary.get("published_at") or primary.get("fetched_at") or ""),
    }


def _build_rescue_classification_config(
    classification_config: dict[str, Any] | None,
    *,
    timeout_seconds: int,
) -> dict[str, Any]:
    config: dict[str, Any] = {}
    for key in _SUPPORTED_CLASSIFICATION_CONFIG_KEYS:
        if classification_config and key in classification_config:
            config[key] = classification_config[key]
    # rescue 的自动 timeout 优先级最高，始终覆盖外部传入 timeout。
    config["cloud_timeout_seconds"] = float(timeout_seconds)
    return config


def _diag_entry(*, present: bool, expected: bool, fallback_reason: str = "") -> dict[str, Any]:
    return {
        "present": bool(present),
        "expected": bool(expected),
        "fallback_reason": str(fallback_reason or ""),
    }


def _build_rescue_diagnostics(classification_config: dict[str, Any]) -> dict[str, Any]:
    disable_cloud = bool(classification_config.get("disable_cloud"))
    cloud_base_url_present = bool(str(classification_config.get("cloud_base_url") or "").strip())
    cloud_api_key_present = bool(str(classification_config.get("cloud_api_key") or "").strip())
    cloud_model_present = bool(str(classification_config.get("cloud_model") or "").strip())
    classification_cloud_model_present = bool(
        str(classification_config.get("classification_cloud_model") or "").strip()
    )

    classification_cloud_model_expected = classification_cloud_model_present
    classification_cloud_model_fallback = ""
    if not classification_cloud_model_present and cloud_model_present:
        classification_cloud_model_fallback = "fallback_to_cloud_model"

    cloud_runner_present = (
        not disable_cloud
        and cloud_base_url_present
        and cloud_api_key_present
        and (classification_cloud_model_present or cloud_model_present)
    )
    cloud_runner_expected = not disable_cloud
    cloud_runner_fallback_reason = ""
    if disable_cloud:
        cloud_runner_fallback_reason = "disable_cloud"
    elif not cloud_base_url_present:
        cloud_runner_fallback_reason = "missing_cloud_base_url"
    elif not cloud_api_key_present:
        cloud_runner_fallback_reason = "missing_cloud_api_key"
    elif not classification_cloud_model_present and not cloud_model_present:
        cloud_runner_fallback_reason = "missing_cloud_model"

    return {
        "cloud_base_url": _diag_entry(
            present=cloud_base_url_present,
            expected=not disable_cloud,
        ),
        "cloud_api_key": _diag_entry(
            present=cloud_api_key_present,
            expected=not disable_cloud,
        ),
        "cloud_model": _diag_entry(
            present=cloud_model_present,
            expected=not disable_cloud,
        ),
        "classification_cloud_model": _diag_entry(
            present=classification_cloud_model_present,
            expected=classification_cloud_model_expected,
            fallback_reason=classification_cloud_model_fallback,
        ),
        "cloud_runner": _diag_entry(
            present=cloud_runner_present,
            expected=cloud_runner_expected,
            fallback_reason=cloud_runner_fallback_reason,
        ),
    }


def _read_rescue_meta(items: list[dict[str, Any]]) -> dict[str, Any]:
    """从代表 item（第一行）的 raw_payload['_rescue'] 读取 rescue 元数据。"""
    if not items:
        return {}
    return dict(items[0]["raw_payload"].get("_rescue") or {})


def _read_rescue_meta_for_story(conn, story_key: str) -> dict[str, Any]:
    """不限 process_state，从 story_key 任意一行读取 rescue 元数据（用于幂等检查）。"""
    row = conn.execute(
        f"""
        SELECT raw_payload_json
        FROM world_intel_raw_items
        WHERE story_key = ?
        ORDER BY {_RESCUE_REPRESENTATIVE_ORDER_SQL}
        LIMIT 1
        """,
        (str(story_key or "").strip(),),
    ).fetchone()
    if row is None:
        return {}
    raw_payload = json.loads(row[0] or "{}")
    return dict(raw_payload.get("_rescue") or {})


def _write_rescue_meta(
    conn,
    story_key: str,
    meta: dict[str, Any],
    now: str,
) -> None:
    """将 rescue 元数据 merge 写回代表 item 的 raw_payload_json。"""
    row = conn.execute(
        f"""
        SELECT source_name, source_item_id, raw_payload_json
        FROM world_intel_raw_items
        WHERE story_key = ?
          AND process_state = 'dead_letter'
          AND last_error_kind = 'classification_timeout'
        ORDER BY {_RESCUE_REPRESENTATIVE_ORDER_SQL}
        LIMIT 1
        """,
        (story_key,),
    ).fetchone()
    if row is None:
        # story_key 已被 reset 回 pending，写入任意一行（state 无限制）
        row = conn.execute(
            f"""
            SELECT source_name, source_item_id, raw_payload_json
            FROM world_intel_raw_items
            WHERE story_key = ?
            ORDER BY {_RESCUE_REPRESENTATIVE_ORDER_SQL}
            LIMIT 1
            """,
            (story_key,),
        ).fetchone()
    if row is None:
        return
    source_name, source_item_id, raw_payload_json = row
    raw_payload = json.loads(raw_payload_json or "{}")
    raw_payload["_rescue"] = meta
    conn.execute(
        """
        UPDATE world_intel_raw_items
        SET raw_payload_json = ?
        WHERE source_name = ? AND source_item_id = ?
        """,
        (json.dumps(raw_payload, ensure_ascii=False), source_name, source_item_id),
    )


def _reset_story_to_pending(conn, story_key: str, now: str) -> int:
    """将 story_key 的所有 dead_letter + classification_timeout items reset 回 pending。

    Returns: 被 reset 的行数。
    """
    conn.execute(
        """
        UPDATE world_intel_raw_items
        SET
            process_state = 'pending',
            process_attempts = 0,
            last_error = '',
            last_error_kind = '',
            next_retry_at = '',
            claimed_at = '',
            claimed_by = '',
            processor_run_id = '',
            last_attempted_at = ?
        WHERE story_key = ?
          AND process_state = 'dead_letter'
          AND last_error_kind = 'classification_timeout'
        """,
        (now, story_key),
    )
    changed = conn.execute("SELECT changes()").fetchone()
    return int((changed or [0])[0] or 0)


# ---------------------------------------------------------------------------
# 公开接口
# ---------------------------------------------------------------------------


def list_classification_dead_letters(db_path: str) -> list[dict[str, Any]]:
    """列出所有 classification_timeout dead letter story_key（每个 story_key 一条摘要）。

    返回结构（按 fetched_at DESC 排序）：
    [
      {
        "story_key": "...",
        "title_original": "...",
        "item_count": N,       # 该 story_key 下的 dead letter 行数
        "first_fetched_at": "...",
        "rescue_attempts": N,  # 已尝试 rescue 次数
        "rescue_give_up": bool,
      },
      ...
    ]
    """
    init_world_intelligence_tables(db_path)
    with connect_world_intelligence_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                story_key,
                title_original,
                COUNT(*) AS item_count,
                MIN(fetched_at) AS first_fetched_at,
                raw_payload_json
            FROM world_intel_raw_items
            WHERE process_state = 'dead_letter'
              AND last_error_kind = 'classification_timeout'
              AND story_key <> ''
            GROUP BY story_key
            ORDER BY first_fetched_at DESC
            """,
        ).fetchall()
    result = []
    for row in rows:
        story_key, title_original, item_count, first_fetched_at, raw_payload_json = row
        raw_payload = json.loads(raw_payload_json or "{}")
        rescue_meta = dict(raw_payload.get("_rescue") or {})
        result.append(
            {
                "story_key": str(story_key or ""),
                "title_original": str(title_original or ""),
                "item_count": int(item_count or 0),
                "first_fetched_at": str(first_fetched_at or ""),
                "rescue_attempts": int(rescue_meta.get("attempts") or 0),
                "rescue_give_up": bool(rescue_meta.get("give_up")),
            }
        )
    return result


def rescue_classification_dead_letter(
    db_path: str,
    *,
    story_key: str,
    request_id: str,
    max_rescue_attempts: int = DEFAULT_MAX_RESCUE_ATTEMPTS,
    dry_run: bool = False,
    now: str | None = None,
    classification_config: dict[str, Any] | None = None,
    batch_classification_fn: Callable[..., list[dict[str, Any]]] = batch_world_intelligence_classification,
) -> dict[str, Any]:
    """对单条 story_key 执行 classification rescue。

    成功条件：重新跑 classification 后 classification_source != 'rules'（即 LLM 成功返回）。
    成功后：
      - reset 所有 dead_letter + classification_timeout items 回 pending
      - 分类结果写入 raw_payload["_rescue"]["precomputed_classification"]，供主链跳过 LLM
    失败后：更新 rescue 元数据（attempts++），达到 max_rescue_attempts 后设 give_up=True。

    timeout 自动升级（不暴露参数）：attempts=0→60s，1→90s，≥2→120s。

    幂等：同一 request_id 调用多次，第二次起返回 idempotent_replay=True + 上次结果。

    dry_run=True：完整执行 LLM 调用，但不写入 DB（用于安全预检）。

    Returns dict：
    {
        "status": "ok" | "error",
        "story_key": "...",
        "request_id": "...",
        "idempotent_replay": bool,
        "dry_run": bool,
        "rescue_result": "success" | "failed" | "give_up" | "no_items",
        "classification_source": "...",  # 仅 success 时有意义
        "items_reset": N,                # dry_run 时为 0
        "rescue_attempts": N,
        "timeout_seconds": N,            # 本次调用使用的 LLM timeout（0 代表未到达 LLM 阶段）
        "duration_ms": N,                # LLM 调用耗时（0 代表未到达 LLM 阶段）
        "diagnostics": {...},            # 仅返回 present/expected/fallback_reason，不返回 secret 明文
        "error": "...",                  # 仅 status="error" 或 LLM 异常时
    }
    """
    normalized_key = str(story_key or "").strip()
    if not normalized_key:
        return {
            "status": "error",
            "story_key": normalized_key,
            "request_id": request_id,
            "idempotent_replay": False,
            "dry_run": dry_run,
            "rescue_result": "error",
            "classification_source": "",
            "items_reset": 0,
            "rescue_attempts": 0,
            "timeout_seconds": 0,
            "duration_ms": 0,
            "diagnostics": {},
            "error": "story_key is required",
        }

    timestamp = str(now or format_dt())
    init_world_intelligence_tables(db_path)

    with connect_world_intelligence_db(db_path) as conn:
        items = _read_dead_letter_items_for_story(conn, normalized_key)

        # 幂等检查优先于 no_items：成功 rescue 后 items 已变 pending，
        # 此时仍需通过 rescue meta 识别同一 request_id
        rescue_meta = (
            _read_rescue_meta(items)
            if items
            else _read_rescue_meta_for_story(conn, normalized_key)
        )

        last_receipt = dict(rescue_meta.get("last_receipt") or {})
        if str(last_receipt.get("request_id") or "") == str(request_id or ""):
            return {
                "status": "ok",
                "story_key": normalized_key,
                "request_id": request_id,
                "idempotent_replay": True,
                "dry_run": dry_run,
                "rescue_result": str(last_receipt.get("status") or ""),
                "classification_source": str(last_receipt.get("classification_source") or ""),
                "items_reset": int(last_receipt.get("items_reset") or 0),
                "rescue_attempts": int(rescue_meta.get("attempts") or 0),
                "timeout_seconds": int(last_receipt.get("timeout_seconds") or 0),
                "duration_ms": int(last_receipt.get("duration_ms") or 0),
                "diagnostics": dict(last_receipt.get("diagnostics") or {}),
                "error": "",
            }

        if not items:
            return {
                "status": "ok",
                "story_key": normalized_key,
                "request_id": request_id,
                "idempotent_replay": False,
                "dry_run": dry_run,
                "rescue_result": "no_items",
                "classification_source": "",
                "items_reset": 0,
                "rescue_attempts": 0,
                "timeout_seconds": 0,
                "duration_ms": 0,
                "diagnostics": {},
                "error": "",
            }

        # give_up 检查
        if bool(rescue_meta.get("give_up")):
            return {
                "status": "ok",
                "story_key": normalized_key,
                "request_id": request_id,
                "idempotent_replay": False,
                "dry_run": dry_run,
                "rescue_result": "give_up",
                "classification_source": "",
                "items_reset": 0,
                "rescue_attempts": int(rescue_meta.get("attempts") or 0),
                "timeout_seconds": 0,
                "duration_ms": 0,
                "diagnostics": dict(last_receipt.get("diagnostics") or {}),
                "error": "",
            }

        # 根据当前 attempts 决定本次 timeout（在 conn 关闭前读取，不影响 DB）
        current_attempts = int(rescue_meta.get("attempts") or 0)
        timeout_seconds = _resolve_rescue_timeout(current_attempts)

    # --- LLM 调用（在 conn 关闭后执行，避免长时间持锁）---
    event = _build_event_for_classification(normalized_key, items)
    effective_classification_config = _build_rescue_classification_config(
        classification_config,
        timeout_seconds=timeout_seconds,
    )
    diagnostics = _build_rescue_diagnostics(effective_classification_config)
    classification_source = "rules"
    classification_result: dict[str, Any] = {}
    classification_error = ""
    t_start = time.monotonic()
    try:
        batch_result = batch_classification_fn(
            items=[
                {
                    "item_id": f"rescue-{normalized_key}",
                    "story_key": normalized_key,
                    "event": event,
                    "rule_result": {},
                }
            ],
            config=effective_classification_config,
        )
        if batch_result:
            classification_result = dict(batch_result[0])
            classification_source = str(classification_result.get("classification_source") or "rules")
    except Exception as exc:
        classification_error = str(exc)
        logger.warning(
            "rescue_classification_dead_letter: LLM 调用异常 story_key=%s error=%s",
            normalized_key,
            classification_error,
        )
    duration_ms = int((time.monotonic() - t_start) * 1000)

    classification_succeeded = classification_source not in ("", "rules")

    # --- 写回 DB ---
    with connect_world_intelligence_db(db_path) as conn:
        # 重新读 meta（防止并发修改）
        items_now = _read_dead_letter_items_for_story(conn, normalized_key)
        rescue_meta_now = _read_rescue_meta(items_now) if items_now else dict(rescue_meta)

        new_attempts = int(rescue_meta_now.get("attempts") or 0) + 1
        items_reset = 0

        if classification_succeeded:
            rescue_result_str = "success"
            # 写入预计算分类结果，供主链 build 跳过 LLM（避免二次 45s timeout）
            rescue_meta_now["precomputed_classification"] = classification_result
            if not dry_run:
                items_reset = _reset_story_to_pending(conn, normalized_key, timestamp)
        else:
            rescue_result_str = "failed"
            give_up = new_attempts >= max(1, int(max_rescue_attempts or DEFAULT_MAX_RESCUE_ATTEMPTS))
            if give_up:
                rescue_result_str = "give_up"
                rescue_meta_now["give_up"] = True

        rescue_meta_now["attempts"] = new_attempts
        rescue_meta_now["last_at"] = timestamp
        if not classification_succeeded and classification_error:
            rescue_meta_now["last_error"] = classification_error
        rescue_meta_now["last_receipt"] = {
            "request_id": str(request_id or ""),
            "status": rescue_result_str,
            "classification_source": classification_source,
            "items_reset": items_reset,
            "timeout_seconds": timeout_seconds,
            "duration_ms": duration_ms,
            "diagnostics": diagnostics,
            "attempted_at": timestamp,
        }

        if not dry_run:
            _write_rescue_meta(conn, normalized_key, rescue_meta_now, timestamp)
            conn.commit()

    return {
        "status": "ok",
        "story_key": normalized_key,
        "request_id": request_id,
        "idempotent_replay": False,
        "dry_run": dry_run,
        "rescue_result": rescue_result_str,
        "classification_source": classification_source,
        "items_reset": items_reset,
        "rescue_attempts": new_attempts,
        "timeout_seconds": timeout_seconds,
        "duration_ms": duration_ms,
        "diagnostics": diagnostics,
        "error": classification_error,
    }
