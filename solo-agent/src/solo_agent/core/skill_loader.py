"""Load skill markdown files with simple YAML frontmatter support."""

from pathlib import Path

import yaml

from solo_agent.core.skill_contract import normalize_skill_contract


def load_skill(skill_name: str, skills_dir: str) -> dict:
    """Load a skill document and return metadata plus body."""
    skill_path = Path(skills_dir) / f"{skill_name}.md"
    if not skill_path.exists():
        raise FileNotFoundError(f"找不到 skill：{skill_path}")

    text = skill_path.read_text(encoding="utf-8")
    frontmatter, body = _split_frontmatter(text)
    metadata = yaml.safe_load(frontmatter) if frontmatter else {}
    metadata = normalize_skill_contract(metadata)
    metadata["body"] = body.strip()
    metadata["path"] = str(skill_path)
    return metadata


def _split_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    _, rest = text.split("---\n", 1)
    frontmatter, _, body = rest.partition("\n---\n")
    return frontmatter, body
