#!/usr/bin/env python
"""Shadow-eval helper for governance suggestions.

默认行为是 **dry-run**：只读统计 baseline 规则会产出多少建议，不创建 DB、不
建表、不写 suggestions。--write 才真正持久化到 world_intel_governance_suggestions
（仍是 suggestion-only，绝不会触发任何 merge / dismiss / resolve / relink）。

**不写 knowledge inbox / 不创建人工待办**：本脚本只与情报层 advisory 队列交互；
后台是否把 suggestion 暴露给人是 agent/control-plane 消费面的事，与 knowledge / inbox 无关。

用法：

  # 离线评估，只看会产生多少建议（read-only，连 DB 文件都不会被创建）
  uv run python scripts/world_intel_suggestion_shadow_eval.py --db /path/to/fact.db

  # 真正写入 advisory 队列
  uv run python scripts/world_intel_suggestion_shadow_eval.py --db /path/to/fact.db --write

LLM 注入说明：
  本脚本不内嵌 LLM 调用，也不会启动新 worker。LLM advisor 是现有 world
  intelligence governance worker 的 advisory step。如需 shadow-eval LLM advisor，
  在外部实现 callable 后通过 generate_llm_duplicate_suggestion(..., llm_callable=...)
  显式调用。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from services.app.world_intelligence_governance_suggestions import (
    BASELINE_GENERATOR,
    _AUTO_MERGE_HINT_THRESHOLD,
    _KEEP_OBSERVING_FLOOR,
    generate_baseline_duplicate_suggestions,
    list_governance_suggestions,
)


def _dry_run_count(db_path: str, limit: int) -> dict[str, int]:
    """Read-only preview: never opens a writable connection, never runs DDL.

    If the file or table is missing, returns a zeroed report instead of bootstrapping.
    """
    p = Path(db_path)
    base = {
        "considered": 0,
        "would_recommend_merge": 0,
        "would_recommend_keep_observing": 0,
        "would_skip": 0,
    }
    if not p.exists():
        return base
    uri = f"file:{p.resolve().as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.OperationalError:
        return base
    try:
        try:
            rows = conn.execute(
                "SELECT score FROM world_intel_duplicate_candidates "
                "WHERE status = 'open' ORDER BY score DESC, updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        except sqlite3.OperationalError:
            return base
    finally:
        conn.close()
    merge = keep = skip = 0
    for (score,) in rows:
        s = float(score or 0.0)
        if s >= _AUTO_MERGE_HINT_THRESHOLD:
            merge += 1
        elif s >= _KEEP_OBSERVING_FLOOR:
            keep += 1
        else:
            skip += 1
    return {
        "considered": len(rows),
        "would_recommend_merge": merge,
        "would_recommend_keep_observing": keep,
        "would_skip": skip,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate governance suggestions (advisory only). Dry-run by default."
    )
    parser.add_argument("--db", required=True, help="Path to fact db (world intel)")
    parser.add_argument("--limit", type=int, default=200, help="Max open candidates to consider")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary on stdout")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Persist baseline suggestions to world_intel_governance_suggestions. "
             "Default is dry-run (no DB writes).",
    )
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Reserved flag; LLM advisor is not wired here. Will exit 2 if set without callable.",
    )
    args = parser.parse_args(argv)

    if args.llm:
        print(
            "ERROR: --llm requires a callable injection that this CLI does not provide. "
            "Wire it in your own driver via generate_llm_duplicate_suggestion(...).",
            file=sys.stderr,
        )
        return 2

    if not args.write:
        summary = {
            "mode": "dry_run",
            "generator": BASELINE_GENERATOR,
            **_dry_run_count(args.db, args.limit),
        }
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print("DRY RUN (no DB writes). Pass --write to persist.")
            print(f"Baseline preview: considered={summary['considered']} "
                  f"would_merge={summary['would_recommend_merge']} "
                  f"would_keep_observing={summary['would_recommend_keep_observing']} "
                  f"would_skip={summary['would_skip']}")
        return 0

    report = generate_baseline_duplicate_suggestions(args.db, limit=args.limit)
    pending = list_governance_suggestions(
        args.db, status="suggested", limit=max(args.limit, 50)
    )
    summary = {
        "mode": "write",
        "generator": BASELINE_GENERATOR,
        "considered": report["considered"],
        "written": report["written"],
        "skipped": report["skipped"],
        "currently_pending": len(pending),
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"WRITE mode: considered={summary['considered']} "
              f"written={summary['written']} skipped={summary['skipped']}")
        print(f"Suggestions currently pending: {summary['currently_pending']}")
        for s in pending[:10]:
            print(f"  - [{s['recommended_action']}] {s['subject_id']} :: {s['reason'][:80]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
