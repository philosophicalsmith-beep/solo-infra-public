"""LifeLog 人类层产物写入辅助。"""

from __future__ import annotations

from pathlib import Path


def write_lifelog_artifact(
    *,
    human_notes_path: str,
    artifact_type: str,
    stem: str,
    content: str,
) -> Path:
    """将 LifeLog 产物写到 human/reviews/lifelog/ 下。"""
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "reviews" / "lifelog" / artifact_type
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{stem}.md"
    output_path.write_text(content, encoding="utf-8")
    return output_path
