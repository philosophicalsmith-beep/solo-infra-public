from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from unittest.mock import patch

from solo_agent.interfaces.world_intelligence_collect import (
    run_world_intelligence_collect,
    main as collect_main,
)
from solo_agent.interfaces.world_intelligence_process import main as process_main


def test_world_intelligence_collect_cli_returns_collect_report(tmp_path):
    seen: dict[str, object] = {}

    payload = run_world_intelligence_collect(
        fact_db_path=str(tmp_path / "fact.db"),
        since_hours=24,
        sources=["intel_feed", "cn_hotlist"],
        collect_fn=lambda db_path, since_hours=24, sources=None: seen.update({"sources": sources}) or {
            "status": "ok",
            "source": "cn_wire",
            "enabled_sources": list(sources or []),
            "inserted_raw_count": 12,
        },
    )

    assert payload["status"] == "ok"
    assert payload["source"] == "cn_wire"
    assert payload["enabled_sources"] == ["intel_feed", "cn_hotlist"]
    assert payload["inserted_raw_count"] == 12
    assert seen["sources"] == ["intel_feed", "cn_hotlist"]


def test_world_intelligence_collect_cli_accepts_intel_feed_alias(tmp_path):
    seen: dict[str, object] = {}

    payload = run_world_intelligence_collect(
        fact_db_path=str(tmp_path / "fact.db"),
        since_hours=24,
        sources=["intel_feed", "cn_hotlist"],
        collect_fn=lambda db_path, since_hours=24, sources=None: seen.update({"sources": sources}) or {
            "status": "ok",
            "source": "federated",
            "enabled_sources": list(sources or []),
            "inserted_raw_count": 12,
        },
    )

    assert payload["enabled_sources"] == ["intel_feed", "cn_hotlist"]
    assert seen["sources"] == ["intel_feed", "cn_hotlist"]


def test_collect_cli_main_prints_concise_summary_not_full_payload(tmp_path, monkeypatch):
    """P1 回归: collect CLI 应打印精简摘要（单行或少量行），
    不应把完整 per-source details 树状 JSON 打到 stdout/journalctl 污染日志。
    """
    fact_db = str(tmp_path / "fact.db")

    bloated_report = {
        "status": "ok",
        "source": "federated",
        "enabled_sources": ["cn_wire"],
        "inserted_raw_count": 37,
        # 模拟线上真实 payload: 每个 source 都嵌套大量 per-site 详情
        "details": [
            {
                "source": "cn_hotlist",
                "sites": [
                    {"site": f"site-{i}", "status": "ok", "item_count": 30}
                    for i in range(20)
                ],
            },
            {"source": "cn_wire", "export_rows": [["a"] * 60 for _ in range(50)]},
        ],
    }

    import solo_agent.interfaces.world_intelligence_collect as mod
    monkeypatch.setattr(mod, "execute_world_intelligence_collect",
                        lambda db_path, since_hours=24, sources=None: dict(bloated_report))
    monkeypatch.setattr("sys.argv", ["collect", "--fact-db", fact_db, "--since-hours", "24"])

    buf = io.StringIO()
    with redirect_stdout(buf):
        collect_main()
    out = buf.getvalue()

    # 核心断言: stdout 必须简短 — 不得包含原始嵌套 details
    assert "export_rows" not in out, f"CLI 把完整 export_rows 打到 stdout: {len(out)} chars"
    assert "sites" not in out or out.count("\n") < 15, (
        f"CLI 打印过于啰嗦: {out.count(chr(10))} 行, {len(out)} 字符"
    )
    # 但核心信息必须保留
    assert "ok" in out
    assert "37" in out  # inserted_raw_count


def test_process_cli_main_prints_concise_summary_not_full_payload(tmp_path, monkeypatch):
    """P1 回归: process CLI 同样精简。线上每 15s 一次 tick，
    每次把全部 processed_events（含 rank_tuple、sources、窗口等）dump 到日志，
    journalctl 被淹没。
    """
    fact_db = str(tmp_path / "fact.db")

    bloated_summary = {
        "status": "ok",
        "run_id": "wi-process:2026-04-17T08:46:39Z",
        "claimed_story_count": 15,
        "processed_story_count": 15,
        "review_count": 0,
        "pending_raw_count": 100,
        "window_raw_item_count": 623,
        "llm_classification_failed_count": 0,
        "llm_importance_failed_count": 0,
        # 模拟线上真实情况: events 带完整 payload
        "events": [
            {
                "event_id": f"wi_{i:012x}",
                "title_cn": f"事件{i}",
                "rank_tuple": [1, 1, 0, 1],
                "sources": [{"publisher": "x", "url": f"https://x/{i}"}],
                "window_bucket_day": "2026-04-17",
                "window_bucket_week": "2026-W16",
                "window_bucket_month": "2026-04",
                "created_at": "2026-04-17T08:51:10Z",
            }
            for i in range(20)
        ],
    }

    import solo_agent.interfaces.world_intelligence_process as mod
    monkeypatch.setattr(mod, "execute_world_intelligence_processing_pass",
                        lambda db_path, since_hours=24: dict(bloated_summary))
    monkeypatch.setattr("sys.argv", ["process", "--fact-db", fact_db, "--since-hours", "24"])

    buf = io.StringIO()
    with redirect_stdout(buf):
        process_main()
    out = buf.getvalue()

    # 不应把每个 event 的细节全都 dump 出来
    assert "window_bucket_week" not in out, (
        f"CLI 把完整 events[].rank_tuple/window_bucket 打到 stdout: {len(out)} chars"
    )
    assert "rank_tuple" not in out
    # 核心统计必须保留
    assert "ok" in out
    assert "15" in out  # processed_story_count
