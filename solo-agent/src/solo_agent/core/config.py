"""Configuration loader for solo-agent."""

from pathlib import Path
import os

import yaml  # type: ignore[import-untyped]
from dotenv import load_dotenv


PACKAGE_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT = Path(__file__).resolve().parents[4]
SYSTEM_ENV_FILE = Path("~/.config/solo-infra/solo-infra.env")
CONFIG_FILE_NAME = "config.yaml"
REQUIRED_STATE_FIELDS = ("fact_db", "machine_vectors", "human_notes")

if not (PROJECT_ROOT / "pyproject.toml").exists():
    raise RuntimeError(f"项目根目录异常：{PROJECT_ROOT}")


def _state_path(env_name: str, default: str) -> str:
    """Return a configurable state path, preferring env overrides."""
    return os.getenv(env_name, default)


def _first_env(*names: str, default: str = "") -> str:
    """Return the first non-empty env var from *names*."""
    for name in names:
        value = str(os.getenv(name, "") or "").strip()
        if value:
            return value
    return default


def _load_supported_env_files() -> None:
    """Load solo-agent env first, then optionally shared project env fallback.

    Precedence:
    1. Existing process environment
    2. solo-agent/.env
    3. knowledge-base/.env when explicitly opted in
    """
    env_paths: list[Path] = []
    explicit_env = _first_env("SOLO_INFRA_ENV_FILE", "ENV_FILE")
    if explicit_env:
        env_paths.append(Path(explicit_env).expanduser())
    elif SYSTEM_ENV_FILE.exists():
        env_paths.append(SYSTEM_ENV_FILE)
    env_paths.append(PACKAGE_ROOT / ".env")
    if str(os.getenv("SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK", "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        env_paths.append(PROJECT_ROOT / "knowledge-base" / ".env")
    for env_path in env_paths:
        if env_path.exists():
            load_dotenv(env_path, override=False)


def load_runtime_config() -> dict:
    """Load .env and config.yaml into one runtime config dict."""
    _load_supported_env_files()

    config_path = _runtime_config_path()
    _validate_runtime_config_file(config_path)
    with open(config_path, "r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    if not isinstance(config, dict):
        raise RuntimeError(f"solo-agent runtime config must be a YAML mapping: {config_path}")

    web_search = config.setdefault("web_search", {})
    embedding = config.setdefault("embedding", {})
    llm = config.setdefault("llm", {})
    llm["api_key"] = os.getenv("QWEN_API_KEY", "")
    llm["model"] = os.getenv("QWEN_MODEL", llm.get("model", ""))
    llm["base_url"] = os.getenv("QWEN_BASE_URL", llm.get("base_url", ""))
    embedding["api_key"] = _first_env("EMBEDDING_API_KEY", "SILICONFLOW_API_KEY")
    embedding["model"] = _first_env(
        "EMBEDDING_MODEL",
        "SILICONFLOW_EMBEDDING_MODEL",
        default=str(embedding.get("model", "") or ""),
    )
    embedding["base_url"] = _first_env(
        "EMBEDDING_BASE_URL",
        "SILICONFLOW_BASE_URL",
        default=str(embedding.get("base_url", "") or ""),
    )
    embedding["provider"] = _first_env(
        "EMBEDDING_PROVIDER",
        default=str(embedding.get("provider", "") or ""),
    )
    web_search["api_key"] = os.getenv("TAVILY_API_KEY", "")
    web_search["base_url"] = os.getenv("TAVILY_BASE_URL", web_search.get("base_url", ""))
    config["freshrss"] = {
        "url": os.getenv("FRESHRSS_URL", "").rstrip("/"),
        "user": os.getenv("FRESHRSS_USER", ""),
        "api_password": os.getenv("FRESHRSS_API_PASSWORD", ""),
    }
    config["telegram"] = {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
    }
    config["paths"] = {
        "workspace_root": str(PROJECT_ROOT),
        "skills": str(PROJECT_ROOT / "skills"),
        "profiles": str(PROJECT_ROOT / "profiles"),
    }
    knowledge_base = config.setdefault("knowledge_base", {})
    hot_data_path = str(os.getenv("SOLO_HOT_DATA_PATH", "") or "").strip()
    default_knowledge_db_path = str(knowledge_base.get("db_path", "~/.solo-infra/knowledge_base.db") or "~/.solo-infra/knowledge_base.db")
    if hot_data_path:
        default_knowledge_db_path = str(Path(hot_data_path).expanduser() / "knowledge_base.db")
    knowledge_base["db_path"] = _first_env(
        "SOLO_INFRA_KNOWLEDGE_BASE_DB",
        "KNOWLEDGE_BASE_DB_PATH",
        "KNOWLEDGE_DB_PATH",
        default=default_knowledge_db_path,
    )
    state = config.setdefault("state", {})
    _validate_runtime_config_state(config_path=config_path, state=state)
    config["state"] = {
        "fact_db": _first_env("SOLO_INFRA_FACT_DB", "FACT_DB_PATH", default=state["fact_db"]),
        "machine_vectors": _state_path("SOLO_INFRA_MACHINE_VECTORS", state["machine_vectors"]),
        "human_notes": _state_path("SOLO_INFRA_HUMAN_NOTES", state["human_notes"]),
    }
    return config


def _validate_runtime_config_file(config_path: Path) -> None:
    if not config_path.exists():
        raise RuntimeError(
            "missing private solo-agent runtime config: "
            f"{config_path}. Do not commit private solo-agent/config.yaml; "
            f"copy the no-secret template from {PACKAGE_ROOT / 'config.yaml.example'} "
            "and deploy the real file through a secure channel, or set CONTROL_PLANE_CONFIG_PATH."
        )
    if not os.access(config_path, os.R_OK):
        raise RuntimeError(f"private solo-agent runtime config is not readable: {config_path}")


def _validate_runtime_config_state(*, config_path: Path, state: dict) -> None:
    missing = [key for key in REQUIRED_STATE_FIELDS if not str(state.get(key, "") or "").strip()]
    if missing:
        raise RuntimeError(
            f"private solo-agent runtime config {config_path} is missing required state fields: {', '.join(missing)}"
        )


def _runtime_config_path() -> Path:
    explicit_config = str(os.getenv("CONTROL_PLANE_CONFIG_PATH", "") or "").strip()
    if explicit_config:
        path = Path(explicit_config).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path
    return PACKAGE_ROOT / CONFIG_FILE_NAME
