"""Skill declaration normalization helpers."""

from __future__ import annotations


DEFAULT_PROFILE_NAME = "interests"
DEFAULT_BOUNDARY_KIND = "public_private_context_boundary"
DEFAULT_OPERATOR_GATE = "phase_summary_required"


def normalize_skill_contract(metadata: dict | None) -> dict:
    """Normalize skill declaration fields at load time."""
    skill = dict(metadata or {})
    tools_required = _normalize_tools_required(skill.get("tools_required"))
    tool_phases = _normalize_tool_phases(skill.get("tool_phases"))
    profiles_required = _normalize_profiles_required(skill.get("profiles_required"))
    staged_operator_contract = _normalize_staged_operator_contract(
        skill.get("staged_operator_contract"),
        tool_phases=tool_phases,
    )

    _validate_declared_phase_tools(tools_required=tools_required, tool_phases=tool_phases)

    skill["tools_required"] = tools_required
    skill["tool_phases"] = tool_phases
    skill["profiles_required"] = profiles_required
    skill["staged_operator_contract"] = staged_operator_contract
    return skill


def _normalize_tools_required(raw_tools: object) -> list[str]:
    tools: list[str] = []
    for tool_name in list(raw_tools or []):
        normalized = str(tool_name or "").strip()
        if normalized:
            tools.append(normalized)
    return tools


def _normalize_tool_phases(raw_phases: object) -> list[dict]:
    phases: list[dict] = []
    for index, phase in enumerate(list(raw_phases or []), start=1):
        phase_dict = dict(phase or {})
        name = str(phase_dict.get("name", "") or "").strip() or f"phase_{index}"
        tools = _normalize_tools_required(phase_dict.get("tools"))
        if tools:
            phases.append({"name": name, "tools": tools})
    return phases


def _normalize_profiles_required(raw_profiles: object) -> list[str]:
    profiles = [
        str(profile_name or "").strip()
        for profile_name in list(raw_profiles or [])
        if str(profile_name or "").strip()
    ]
    return profiles or [DEFAULT_PROFILE_NAME]


def _normalize_staged_operator_contract(raw_contract: object, *, tool_phases: list[dict]) -> dict:
    contract = dict(raw_contract or {})
    phase_boundaries = _normalize_phase_boundaries(contract.get("phase_boundaries"))

    if not phase_boundaries and len(tool_phases) >= 2:
        for index in range(len(tool_phases) - 1):
            phase_boundaries.append(
                {
                    "from_phase": str(tool_phases[index]["name"]),
                    "to_phase": str(tool_phases[index + 1]["name"]),
                    "approval_mode": "operator_summary",
                    "required_summary_fields": [],
                }
            )

    return {
        "boundary_kind": str(contract.get("boundary_kind", "") or "").strip() or DEFAULT_BOUNDARY_KIND,
        "operator_gate": str(contract.get("operator_gate", "") or "").strip() or DEFAULT_OPERATOR_GATE,
        "private_phase_reason": str(contract.get("private_phase_reason", "") or "").strip(),
        "handoff_required": bool(contract.get("handoff_required", True)),
        "phase_boundaries": phase_boundaries,
    }


def _normalize_phase_boundaries(raw_boundaries: object) -> list[dict]:
    boundaries: list[dict] = []
    for boundary in list(raw_boundaries or []):
        boundary_dict = dict(boundary or {})
        from_phase = str(boundary_dict.get("from_phase", "") or "").strip()
        to_phase = str(boundary_dict.get("to_phase", "") or "").strip()
        if not from_phase or not to_phase:
            continue
        boundaries.append(
            {
                "from_phase": from_phase,
                "to_phase": to_phase,
                "approval_mode": str(boundary_dict.get("approval_mode", "") or "").strip() or "operator_summary",
                "required_summary_fields": [
                    str(field_name or "").strip()
                    for field_name in list(boundary_dict.get("required_summary_fields") or [])
                    if str(field_name or "").strip()
                ],
            }
        )
    return boundaries


def _validate_declared_phase_tools(*, tools_required: list[str], tool_phases: list[dict]) -> None:
    undeclared_phase_tools = [
        tool_name
        for phase in tool_phases
        for tool_name in phase["tools"]
        if tool_name not in tools_required
    ]
    if undeclared_phase_tools:
        missing_list = ", ".join(undeclared_phase_tools)
        raise ValueError(f"tool_phases 声明了未在 tools_required 中列出的工具：{missing_list}")
