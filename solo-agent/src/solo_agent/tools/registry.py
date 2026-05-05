"""Simple tool registry with JSON-schema-like metadata extraction."""

from dataclasses import dataclass
import inspect


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict
    kind: str
    continuation_mode: str
    snapshot_fields_required: list[str]
    func: callable


class ToolRegistry:
    """Register callables as tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(
        self,
        name: str | None = None,
        description: str = "",
        kind: str = "read",
        continuation_mode: str | None = None,
        snapshot_fields_required: list[str] | None = None,
    ):
        def decorator(func):
            tool_name = name or func.__name__
            schema = _signature_to_schema(func)
            effective_continuation_mode = continuation_mode or _default_continuation_mode(kind)
            if effective_continuation_mode not in {"replay_safe", "snapshot_required"}:
                raise ValueError(f"不支持的 continuation_mode: {effective_continuation_mode}")
            effective_snapshot_fields_required = list(
                snapshot_fields_required
                if snapshot_fields_required is not None
                else _default_snapshot_fields_required(effective_continuation_mode)
            )
            self._tools[tool_name] = ToolSpec(
                name=tool_name,
                description=description or inspect.getdoc(func) or "",
                schema=schema,
                kind=kind,
                continuation_mode=effective_continuation_mode,
                snapshot_fields_required=effective_snapshot_fields_required,
                func=func,
            )
            return func

        return decorator

    def list_for_llm(self, allowed_tools: list[str] | None = None) -> list[dict]:
        allowed_set = set(allowed_tools) if allowed_tools is not None else None
        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.schema,
                },
            }
            for spec in self._tools.values()
            if allowed_set is None or spec.name in allowed_set
        ]

    def call(self, tool_name: str, **kwargs):
        """Invoke a registered tool by name."""
        if tool_name not in self._tools:
            raise KeyError(f"未注册的工具：{tool_name}")
        return self._tools[tool_name].func(**kwargs)

    def get_spec(self, name: str) -> ToolSpec:
        """Return a tool specification by name."""
        return self._tools[name]

    def has_tool(self, name: str) -> bool:
        """Return whether the registry contains the named tool."""
        return name in self._tools

    def is_write_tool(self, name: str) -> bool:
        """Return whether the named tool performs writes/side effects."""
        return self.get_spec(name).kind == "write"

    def is_replay_safe_for_continuation(self, name: str) -> bool:
        """Return whether the named tool can be replayed during continuation."""
        return self.get_spec(name).continuation_mode == "replay_safe"

    def get_continuation_contract(self, name: str) -> dict:
        """Return the persisted continuation contract for one tool."""
        spec = self.get_spec(name)
        return {
            "tool_name": spec.name,
            "kind": spec.kind,
            "continuation_mode": spec.continuation_mode,
            "snapshot_fields_required": list(spec.snapshot_fields_required),
        }


def _signature_to_schema(func) -> dict:
    signature = inspect.signature(func)
    properties = {}
    required: list[str] = []
    for name, parameter in signature.parameters.items():
        properties[name] = {"type": _annotation_to_json_type(parameter.annotation)}
        if parameter.default is inspect._empty:
            required.append(name)
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _annotation_to_json_type(annotation) -> str:
    if annotation in (int,):
        return "integer"
    if annotation in (float,):
        return "number"
    if annotation in (bool,):
        return "boolean"
    if annotation in (list, tuple):
        return "array"
    if annotation in (dict,):
        return "object"
    return "string"


def _default_continuation_mode(kind: str) -> str:
    return "snapshot_required" if kind == "write" else "replay_safe"


def _default_snapshot_fields_required(continuation_mode: str) -> list[str]:
    if continuation_mode == "snapshot_required":
        return ["args", "result", "round", "phase"]
    return []
