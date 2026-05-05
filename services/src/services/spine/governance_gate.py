"""Spine governance gate protocol.

gate 是自动判定：
- 根据预设条件自动通过或阻断
- 不承载人工审批语义
- 只输出结构化 verdict，供更上层消费
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True, slots=True)
class GatePolicy:
    gate_name: str
    required_conditions: dict[str, Any]
    block_action: str
    pass_action: str


@dataclass(frozen=True, slots=True)
class GateVerdict:
    passed: bool
    blocked: bool
    reason: str
    checked_at: str
    gate_name: str
    block_action: str
    pass_action: str


_REGISTERED_GATES: dict[str, dict[str, GatePolicy]] = {}


def register_gate(domain: str, policy: GatePolicy) -> GatePolicy:
    """Register one domain-specific automatic gate policy."""
    normalized_domain = str(domain or "").strip()
    if not normalized_domain:
        raise ValueError("domain cannot be empty")
    normalized_gate_name = str(policy.gate_name or "").strip()
    if not normalized_gate_name:
        raise ValueError("gate_name cannot be empty")
    _REGISTERED_GATES.setdefault(normalized_domain, {})[normalized_gate_name] = policy
    return policy


def evaluate_gate(
    policy: GatePolicy,
    context: dict[str, Any] | None,
    *,
    checked_at: datetime | None = None,
) -> GateVerdict:
    """Evaluate one automatic governance gate against one context payload."""
    normalized_context = dict(context or {})
    current_time = _normalize_checked_at(checked_at)

    missing_conditions: list[str] = []
    mismatched_conditions: list[str] = []
    for key, expected in dict(policy.required_conditions or {}).items():
        if key not in normalized_context:
            missing_conditions.append(key)
            continue
        actual = normalized_context.get(key)
        if not _condition_matches(expected, actual, normalized_context):
            mismatched_conditions.append(key)

    failed_conditions = missing_conditions + mismatched_conditions
    if failed_conditions:
        reason_parts = []
        if missing_conditions:
            reason_parts.append(f"missing={','.join(sorted(missing_conditions))}")
        if mismatched_conditions:
            reason_parts.append(f"mismatch={','.join(sorted(mismatched_conditions))}")
        return GateVerdict(
            passed=False,
            blocked=True,
            reason="; ".join(reason_parts),
            checked_at=current_time.isoformat(),
            gate_name=policy.gate_name,
            block_action=policy.block_action,
            pass_action=policy.pass_action,
        )

    return GateVerdict(
        passed=True,
        blocked=False,
        reason="all_required_conditions_satisfied",
        checked_at=current_time.isoformat(),
        gate_name=policy.gate_name,
        block_action=policy.block_action,
        pass_action=policy.pass_action,
    )


def get_registered_gate(domain: str, gate_name: str) -> GatePolicy | None:
    """Fetch one registered gate policy by domain and gate name."""
    return _REGISTERED_GATES.get(str(domain or "").strip(), {}).get(str(gate_name or "").strip())


def _condition_matches(expected: Any, actual: Any, context: dict[str, Any]) -> bool:
    if callable(expected):
        return bool(expected(actual, context))
    if isinstance(expected, (set, frozenset, list, tuple)):
        return actual in expected
    return actual == expected


def _normalize_checked_at(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


__all__ = [
    "GatePolicy",
    "GateVerdict",
    "evaluate_gate",
    "get_registered_gate",
    "register_gate",
]
