from __future__ import annotations

import ast
from pathlib import Path


def test_services_do_not_import_solo_agent_runtime() -> None:
    services_src = Path("services/src/services")
    offenders: list[str] = []
    for path in services_src.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "solo_agent" or alias.name.startswith("solo_agent."):
                        offenders.append(f"{path}:{node.lineno}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "solo_agent" or module.startswith("solo_agent."):
                    offenders.append(f"{path}:{node.lineno}")

    assert offenders == []
