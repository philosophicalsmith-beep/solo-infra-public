"""KO governance policy evaluation — B1 conservative thresholds.

Phase 1: shadow preview only. Evaluates candidate KOs against B1 rules
and returns decisions without writing to the database.

Rules (from plan 3.2.3):
  auto_promote:       authority ∈ {compiled,formal} ∧ confidence=high
                      ∧ primary_topic 非空 ∧ object_type ∈ {claim,procedure,topic,event}
  recommended_promote: same but confidence=mid (flagged for human, not auto-promoted)
  shadow_reject:      confidence=low ∧ primary_topic='' ∧ age≥72h → held (not true reject in phase 1)
  candidate:          everything else (fallthrough)
"""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from typing import Any

# ── B1 rule constants ──────────────────────────────────────────────

AUTO_PROMOTE_AUTHORITY_LEVELS = frozenset({"compiled", "formal"})
AUTO_PROMOTE_CONFIDENCE_LEVELS = frozenset({"high"})
AUTO_PROMOTE_OBJECT_TYPES = frozenset({"claim", "procedure", "topic", "event"})

RECOMMENDED_PROMOTE_AUTHORITY_LEVELS = frozenset({"compiled", "formal"})
RECOMMENDED_PROMOTE_CONFIDENCE_LEVELS = frozenset({"mid"})
RECOMMENDED_PROMOTE_OBJECT_TYPES = frozenset({"claim", "procedure", "topic", "event"})

SHADOW_REJECT_CONFIDENCE_LEVELS = frozenset({"low"})
SHADOW_REJECT_AGE_HOURS_MIN = 72

DECISION_LABELS: dict[str, str] = {
    "auto_promote": "自动放行",
    "recommended_promote": "推荐放行",
    "shadow_reject": "影子拒收",
    "candidate": "候选待审",
}

DECISION_PRIORITY = {
    "auto_promote": 0,
    "recommended_promote": 1,
    "shadow_reject": 2,
    "candidate": 3,
}


def _parse_iso_to_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _age_hours(created_at_str: str | None, *, now: datetime) -> float:
    created = _parse_iso_to_datetime(created_at_str)
    if created is None:
        return 0.0
    return (now - created).total_seconds() / 3600.0


def evaluate_ko_policy(
    row: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate B1 governance policy against a single KO row.

    Args:
        row: dict with keys id, authority_level, confidence, primary_topic,
             object_type, governance_status, created_at, title
        now: reference datetime for age calculation (defaults to now)

    Returns:
        {"decision": str, "reason": str, "ko_id": str}
    """
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)

    ko_id = str(row.get("id", "") or "").strip()
    authority = str(row.get("authority_level", "") or "").strip().lower()
    confidence = str(row.get("confidence", "") or "").strip().lower()
    primary_topic = str(row.get("primary_topic", "") or "").strip()
    object_type = str(row.get("object_type", "") or "").strip().lower()
    governance_status = str(row.get("governance_status", "") or "").strip().lower()
    title = str(row.get("title", "") or "").strip()
    created_at = str(row.get("created_at", "") or "") or None

    # Already resolved — skip evaluation
    if governance_status in {"promoted", "rejected", "held"}:
        return {
            "decision": governance_status,
            "reason": f"已治理: governance_status={governance_status}",
            "ko_id": ko_id,
            "title": title,
            "skipped": True,
        }

    age_h = _age_hours(created_at, now=now)

    # Rule 1: auto_promote
    if (
        authority in AUTO_PROMOTE_AUTHORITY_LEVELS
        and confidence in AUTO_PROMOTE_CONFIDENCE_LEVELS
        and primary_topic
        and object_type in AUTO_PROMOTE_OBJECT_TYPES
    ):
        return {
            "decision": "auto_promote",
            "reason": f"authority={authority} confidence={confidence} topic={primary_topic} type={object_type}",
            "ko_id": ko_id,
            "title": title,
            "skipped": False,
        }

    # Rule 2: recommended_promote
    if (
        authority in RECOMMENDED_PROMOTE_AUTHORITY_LEVELS
        and confidence in RECOMMENDED_PROMOTE_CONFIDENCE_LEVELS
        and primary_topic
        and object_type in RECOMMENDED_PROMOTE_OBJECT_TYPES
    ):
        return {
            "decision": "recommended_promote",
            "reason": f"confidence=mid topic={primary_topic} type={object_type} — 等人工确认",
            "ko_id": ko_id,
            "title": title,
            "skipped": False,
        }

    # Rule 3: shadow_reject (write held, not true reject in phase 1)
    if (
        confidence in SHADOW_REJECT_CONFIDENCE_LEVELS
        and not primary_topic
        and age_h >= SHADOW_REJECT_AGE_HOURS_MIN
    ):
        return {
            "decision": "shadow_reject",
            "reason": f"confidence=low no_topic age={age_h:.0f}h → held+shadow_reject_reason",
            "ko_id": ko_id,
            "title": title,
            "skipped": False,
        }

    # Fallthrough
    return {
        "decision": "candidate",
        "reason": "未命中任何策略规则",
        "ko_id": ko_id,
        "title": title,
        "skipped": False,
    }


def run_policy_preview(
    conn: sqlite3.Connection,
    *,
    sample_limit: int = 5,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run B1 policy evaluation against all eligible KOs in shadow preview mode.

    Queries all knowledge_objects with governance_status=candidate or under_review
    and evaluates each against the B1 rules. Does NOT write to the database.

    Returns a report dict with counts and samples per decision category.
    """
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)

    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects' LIMIT 1"
    ).fetchone()
    if table_row is None:
        return {"status": "empty", "total_candidate": 0, "evaluated_at": now.isoformat()}

    # Only evaluate unresolved KOs: candidate, under_review
    rows = conn.execute(
        """
        SELECT id, title, object_type, authority_level, confidence,
               primary_topic, governance_status, status, created_at, updated_at
        FROM knowledge_objects
        WHERE governance_status IN ('candidate', 'under_review', '')
           OR (governance_status = '' AND status NOT IN ('promoted', 'rejected', 'shadow'))
        ORDER BY updated_at DESC
        """
    ).fetchall()

    decisions: dict[str, list[dict]] = {
        "auto_promote": [],
        "recommended_promote": [],
        "shadow_reject": [],
        "candidate": [],
    }
    skipped_count = 0

    for row in rows:
        if isinstance(row, dict):
            item = row
        elif hasattr(row, "keys"):
            item = {k: row[k] for k in row.keys()}
        else:
            # Fallback for plain tuples — use column names from query
            item = {
                "id": row[0], "title": row[1], "object_type": row[2],
                "authority_level": row[3], "confidence": row[4],
                "primary_topic": row[5], "governance_status": row[6],
                "status": row[7], "created_at": row[8], "updated_at": row[9],
            }
        result = evaluate_ko_policy(item, now=now)
        if result.get("skipped"):
            skipped_count += 1
            # Include skipped as already-resolved KOs in a separate bucket
            decision_key = result["decision"]
            if decision_key not in decisions:
                decisions[decision_key] = []
            decisions[decision_key].append(result)
            continue
        decision_key = result["decision"]
        decisions[decision_key].append(result)

    total_evaluated = sum(len(v) for v in decisions.values())

    # Build report: counts + top samples per category
    report: dict[str, Any] = {
        "status": "ok",
        "mode": "preview",
        "evaluated_at": now.isoformat(),
        "total_candidate": len(rows),
        "total_evaluated": total_evaluated,
        "total_skipped": skipped_count,
        "categories": {},
    }

    for decision_key, items in decisions.items():
        report["categories"][decision_key] = {
            "count": len(items),
            "label": DECISION_LABELS.get(decision_key, decision_key),
            "samples": items[: max(1, int(sample_limit))],
        }

    return report


def apply_ko_policy(
    conn: sqlite3.Connection,
    *,
    limit: int = 50,
    reviewed_by: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Apply B1 governance policy decisions to candidate KOs (Phase 2: write).

    Evaluates unresolved KOs and writes governance_status changes:
      auto_promote       → governance_status='promoted', status='promoted'
      recommended_promote → governance_status='under_review'
      shadow_reject      → governance_status='held'
      candidate          → skipped (no change)

    Idempotent: only processes KOs with governance_status IN
    ('candidate', '').

    Args:
        conn: writable SQLite connection
        limit: max KOs to process (safety cap)
        reviewed_by: operator identifier for audit trail
        now: reference datetime

    Returns:
        report dict with applied counts and per-decision samples
    """
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)

    table_row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_objects' LIMIT 1"
    ).fetchone()
    if table_row is None:
        return {"status": "empty", "applied": 0, "applied_at": now.isoformat()}

    cursor = conn.execute(
        """
        SELECT id, title, object_type, authority_level, confidence,
               primary_topic, governance_status, status, created_at, updated_at
        FROM knowledge_objects
        WHERE governance_status IN ('candidate', '')
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (max(1, int(limit)),),
    )
    rows = cursor.fetchall()

    applied: dict[str, list[dict]] = {
        "auto_promote": [],
        "recommended_promote": [],
        "shadow_reject": [],
    }
    skipped = 0
    changed_ids: list[str] = []
    reviewed_at = now.isoformat()
    reviewed_by_clean = str(reviewed_by or "").strip() or "operator"

    for row in rows:
        if isinstance(row, dict):
            item = row
        elif hasattr(row, "keys"):
            item = {k: row[k] for k in row.keys()}
        else:
            item = {
                "id": row[0], "title": row[1], "object_type": row[2],
                "authority_level": row[3], "confidence": row[4],
                "primary_topic": row[5], "governance_status": row[6],
                "status": row[7], "created_at": row[8], "updated_at": row[9],
            }

        result = evaluate_ko_policy(item, now=now)
        if result.get("skipped"):
            skipped += 1
            continue

        decision = result["decision"]
        if decision == "candidate":
            skipped += 1
            continue

        ko_id = result["ko_id"]

        # governance_status 使用 governance 命名空间；legacy status 通过
        # _governance_to_legacy_status() 映射保持双轨一致
        new_governance = {
            "auto_promote": "promoted",
            "recommended_promote": "under_review",
            "shadow_reject": "held",
        }.get(decision, "candidate")

        new_status = {
            "auto_promote": "promoted",
            "recommended_promote": "review_pending",
            "shadow_reject": "shadow",
        }.get(decision, "review_pending")

        review_note = f"B1 policy auto-applied: {result.get('reason', '')}"

        conn.execute(
            """
            UPDATE knowledge_objects
            SET governance_status = ?,
                status = ?,
                processing_status = 'written',
                index_sync_status = 'pending',
                reviewed_by = ?,
                reviewed_at = ?,
                review_note = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_governance,
                new_status,
                reviewed_by_clean,
                reviewed_at,
                review_note,
                reviewed_at,
                ko_id,
            ),
        )
        changed_ids.append(ko_id)
        applied[decision].append({
            "ko_id": ko_id,
            "title": result.get("title", ""),
            "governance_status": new_governance,
            "status": new_status,
            "reason": result.get("reason", ""),
        })

    conn.commit()

    if changed_ids:
        from services.knowledge.index_api import mark_index_dirty

        mark_index_dirty(conn, object_ids=changed_ids, mutation_type="policy_apply")
        conn.commit()

    total_applied = sum(len(v) for v in applied.values())
    return {
        "status": "ok",
        "mode": "apply",
        "applied_at": now.isoformat(),
        "reviewed_by": str(reviewed_by or "").strip() or "operator",
        "total_candidate_scanned": len(rows),
        "total_applied": total_applied,
        "total_skipped": skipped,
        "applied": {
            decision: {
                "count": len(items),
                "label": DECISION_LABELS.get(decision, decision),
                "samples": items[:5],
            }
            for decision, items in applied.items()
            if items
        },
    }


def format_apply_report(report: dict[str, Any]) -> str:
    """Format a policy apply report as a readable string."""
    lines = [
        "=" * 64,
        "  KO 治理策略应用报告 (B1 Phase 2)",
        "=" * 64,
        f"  应用时间: {report.get('applied_at', '?')}",
        f"  操作者:   {report.get('reviewed_by', '?')}",
        f"  扫描候选: {report.get('total_candidate_scanned', 0)}",
        f"  已应用:   {report.get('total_applied', 0)}",
        f"  已跳过:   {report.get('total_skipped', 0)}",
        "",
    ]

    applied = report.get("applied", {})
    for decision_key in ("auto_promote", "recommended_promote", "shadow_reject"):
        cat = applied.get(decision_key, {})
        count = cat.get("count", 0)
        if count == 0:
            continue
        label = DECISION_LABELS.get(decision_key, decision_key)
        lines.append(f"  [{label}] {count} 条")
        for sample in cat.get("samples", []):
            title = sample.get("title", "?")
            ko_id = sample.get("ko_id", "?")
            new_status = sample.get("governance_status", "?")
            lines.append(f"    - [{ko_id[:20]}] {title[:60]} → {new_status}")
        lines.append("")

    lines.append("─" * 64)
    lines.append("  策略已应用。可通过 ckr-governance-preview 查看治理面最新分布。")
    lines.append("=" * 64)
    return "\n".join(lines)


def format_preview_report(report: dict[str, Any]) -> str:
    """Format a policy preview report as a readable string."""
    lines = [
        "=" * 64,
        "  KO 治理策略预览报告 (B1 Shadow Preview)",
        "=" * 64,
        f"  评估时间: {report.get('evaluated_at', '?')}",
        f"  候选总数: {report.get('total_candidate', 0)}",
        f"  已跳过(已治理): {report.get('total_skipped', 0)}",
        "",
    ]

    categories = report.get("categories", {})
    for decision_key in ("auto_promote", "recommended_promote", "shadow_reject", "candidate"):
        cat = categories.get(decision_key, {})
        label = DECISION_LABELS.get(decision_key, decision_key)
        count = cat.get("count", 0)
        lines.append(f"  [{label}] {count} 条")
        for sample in cat.get("samples", []):
            title = sample.get("title", "?")
            ko_id = sample.get("ko_id", "?")
            lines.append(f"    - [{ko_id[:20]}] {title[:60]}")
        lines.append("")

    # Also list already-resolved categories if any
    for decision_key, cat in categories.items():
        if decision_key in ("auto_promote", "recommended_promote", "shadow_reject", "candidate"):
            continue
        label = DECISION_LABELS.get(decision_key, decision_key)
        count = cat.get("count", 0)
        if count > 0:
            lines.append(f"  [{label}] (已治理, 跳过) {count} 条")
            for sample in cat.get("samples", []):
                title = sample.get("title", "?")
                ko_id = sample.get("ko_id", "?")
                lines.append(f"    - [{ko_id[:20]}] {title[:60]}")
            lines.append("")

    lines.append("─" * 64)
    lines.append("  这是预览报告，未写入任何数据。")
    lines.append("  确认阈值后，使用 ckr-governance-apply 执行策略回放。")
    lines.append("=" * 64)
    return "\n".join(lines)
