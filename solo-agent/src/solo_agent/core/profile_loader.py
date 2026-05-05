"""Load structured profiles for prompt injection."""

from pathlib import Path

import yaml


def load_profile(profile_name: str, profiles_dir: str) -> dict:
    """Load a YAML profile by name."""
    profile_path = Path(profiles_dir) / f"{profile_name}.yaml"
    if not profile_path.exists():
        raise FileNotFoundError(f"找不到 profile：{profile_path}")
    with open(profile_path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def render_profile_for_prompt(profile: dict) -> str:
    """Render profile data into deterministic YAML text for the prompt."""
    return yaml.safe_dump(profile, allow_unicode=True, sort_keys=False)
