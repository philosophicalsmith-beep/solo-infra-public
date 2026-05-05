"""Shared artifact publishing helpers for TaskForge reviews and plans."""

from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime


def write_taskforge_artifact(
    *,
    human_notes_path: str,
    artifact_type: str,
    stem: str,
    content: str,
) -> Path:
    """Write one TaskForge artifact under the human review directory."""
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    taskforge_root = human_root / "reviews" / "taskforge"
    output_dir = taskforge_root / artifact_type
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{stem}.md"
    output_path.write_text(content, encoding="utf-8")
    _update_taskforge_artifact_index(
        taskforge_root=taskforge_root,
        artifact_type=artifact_type,
        output_path=output_path,
    )
    return output_path


def load_taskforge_artifact_index(*, human_notes_path: str) -> dict:
    """Load the shared TaskForge artifact index."""
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    index_path = human_root / "reviews" / "taskforge" / "_index.json"
    if not index_path.exists():
        return {"latest": {}, "entries": []}
    return json.loads(index_path.read_text(encoding="utf-8"))


def _update_taskforge_artifact_index(*, taskforge_root: Path, artifact_type: str, output_path: Path) -> None:
    index_path = taskforge_root / "_index.json"
    if index_path.exists():
        payload = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        payload = {"latest": {}, "entries": []}
    relative_path = str(output_path.relative_to(taskforge_root))
    payload["latest"][artifact_type] = relative_path
    payload["entries"].append(
        {
            "artifact_type": artifact_type,
            "path": relative_path,
            "updated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        }
    )
    payload["entries"] = payload["entries"][-100:]
    index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
