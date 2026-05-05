"""CLI for manual event operations: merge, split, relink."""

from __future__ import annotations

import argparse
import json

from services.app.world_intelligence_governance_contract import apply_world_intel_governance_action
from services.app.world_intelligence_models import stable_source_item_id


def _normalize_governance_result(
    result: dict,
    *,
    action_type: str,
    source_event_id: str,
    target_event_id: str = "",
) -> dict:
    status = str(result.get("status") or "")
    if status in {"ok", "idempotent_replay"}:
        payload = {
            **dict(result),
            "ok": True,
            "action_type": action_type,
            "source_event_id": source_event_id,
            "target_event_id": target_event_id,
        }
        if action_type in {"merge", "relink_as_increment"}:
            payload.setdefault("source_deactivated", True)
        if action_type == "split":
            payload.setdefault("original_event_id", source_event_id)
            payload.setdefault("new_event_id", target_event_id or str(result.get("new_event_id") or ""))
        return payload
    return {
        **dict(result),
        "ok": False,
        "action_type": action_type,
        "source_event_id": source_event_id,
        "target_event_id": target_event_id,
        "error": str(result.get("reason") or result.get("error") or "governance_action_failed"),
    }


def run_manual_event_operation(
    *,
    fact_db_path: str,
    command: str,
    operator: str = "cli",
    source_event_id: str = "",
    target_event_id: str = "",
    event_id: str = "",
    new_title_cn: str = "",
    new_summary_cn: str = "",
    expected_source_version: int | None = None,
    expected_target_version: int | None = None,
    reason: str = "",
) -> dict:
    normalized_command = str(command or "").strip().lower()
    if normalized_command == "merge":
        result = apply_world_intel_governance_action(
            str(fact_db_path),
            action_type="merge",
            source_event_id=str(source_event_id),
            target_event_id=str(target_event_id),
            expected_source_version=expected_source_version,
            expected_target_version=expected_target_version,
            actor=str(operator or "cli"),
            idempotency_key=stable_source_item_id(
                "world-intel-cli:merge",
                str(source_event_id),
                str(target_event_id),
                str(operator or "cli"),
            ),
            reason=str(reason or "merge"),
        )
        return _normalize_governance_result(
            dict(result or {}),
            action_type="merge",
            source_event_id=str(source_event_id),
            target_event_id=str(target_event_id),
        )
    if normalized_command == "split":
        result = apply_world_intel_governance_action(
            str(fact_db_path),
            action_type="split",
            source_event_id=str(event_id),
            expected_source_version=expected_source_version,
            actor=str(operator or "cli"),
            idempotency_key=stable_source_item_id(
                "world-intel-cli:split",
                str(event_id),
                str(new_title_cn),
                str(operator or "cli"),
            ),
            reason=str(reason or "split"),
            new_title_cn=str(new_title_cn),
            new_summary_cn=str(new_summary_cn),
        )
        return _normalize_governance_result(
            dict(result or {}),
            action_type="split",
            source_event_id=str(event_id),
            target_event_id=str(result.get("new_event_id") or ""),
        )
    if normalized_command == "relink":
        result = apply_world_intel_governance_action(
            str(fact_db_path),
            action_type="relink_as_increment",
            source_event_id=str(source_event_id),
            target_event_id=str(target_event_id),
            expected_source_version=expected_source_version,
            expected_target_version=expected_target_version,
            actor=str(operator or "cli"),
            idempotency_key=stable_source_item_id(
                "world-intel-cli:relink",
                str(source_event_id),
                str(target_event_id),
                str(operator or "cli"),
            ),
            reason=str(reason or "relink"),
        )
        return _normalize_governance_result(
            dict(result or {}),
            action_type="relink_as_increment",
            source_event_id=str(source_event_id),
            target_event_id=str(target_event_id),
        )
    return {"ok": False, "error": f"unknown command: {normalized_command}"}


def main() -> None:
    parser = argparse.ArgumentParser(description="manual event operations: merge / split / relink")
    parser.add_argument("--fact-db", required=True, help="path to world-intelligence.fact.db")
    sub = parser.add_subparsers(dest="command", required=True)

    merge_p = sub.add_parser("merge", help="merge source event into target")
    merge_p.add_argument("--source", required=True, help="source event_id (will be deactivated)")
    merge_p.add_argument("--target", required=True, help="target event_id (will absorb source)")
    merge_p.add_argument("--operator", default="cli", help="operator id for audit trail")
    merge_p.add_argument("--reason", default="merge", help="governance reason")
    merge_p.add_argument("--expected-source-version", type=int, default=None, help="optional optimistic-lock source version")
    merge_p.add_argument("--expected-target-version", type=int, default=None, help="optional optimistic-lock target version")

    split_p = sub.add_parser("split", help="split: create new event from existing")
    split_p.add_argument("--event-id", required=True, help="original event_id")
    split_p.add_argument("--title", required=True, help="title for the new event")
    split_p.add_argument("--summary", default="", help="summary for the new event")
    split_p.add_argument("--operator", default="cli", help="operator id for audit trail")
    split_p.add_argument("--reason", default="split", help="governance reason")
    split_p.add_argument("--expected-source-version", type=int, default=None, help="optional optimistic-lock source version")

    relink_p = sub.add_parser("relink", help="relink source as increment of target")
    relink_p.add_argument("--source", required=True, help="source event_id (will be deactivated)")
    relink_p.add_argument("--target", required=True, help="target event_id (will gain increment)")
    relink_p.add_argument("--operator", default="cli", help="operator id for audit trail")
    relink_p.add_argument("--reason", default="relink", help="governance reason")
    relink_p.add_argument("--expected-source-version", type=int, default=None, help="optional optimistic-lock source version")
    relink_p.add_argument("--expected-target-version", type=int, default=None, help="optional optimistic-lock target version")

    args = parser.parse_args()

    result = run_manual_event_operation(
        fact_db_path=str(args.fact_db),
        command=str(args.command),
        operator=str(getattr(args, "operator", "cli") or "cli"),
        source_event_id=str(getattr(args, "source", "") or ""),
        target_event_id=str(getattr(args, "target", "") or ""),
        event_id=str(getattr(args, "event_id", "") or ""),
        new_title_cn=str(getattr(args, "title", "") or ""),
        new_summary_cn=str(getattr(args, "summary", "") or ""),
        expected_source_version=getattr(args, "expected_source_version", None),
        expected_target_version=getattr(args, "expected_target_version", None),
        reason=str(getattr(args, "reason", "") or ""),
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
