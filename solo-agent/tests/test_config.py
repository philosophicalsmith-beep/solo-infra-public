"""Configuration loader tests."""

from pathlib import Path

import yaml
import pytest

from solo_agent.core import config as config_module


def _write_temp_runtime_layout(tmp_path: Path) -> tuple[Path, Path]:
    project_root = tmp_path / "project"
    package_root = project_root / "solo-agent"
    package_root.mkdir(parents=True)
    (project_root / "pyproject.toml").write_text("[project]\nname='solo-infra'\n", encoding="utf-8")
    (package_root / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "llm": {"provider": "qwen", "model": "qwen3", "base_url": "https://example.com", "max_tokens": 1024, "temperature": 0.1},
                "embedding": {"enabled": False, "provider": "siliconflow", "model": "bge", "base_url": "https://embed.example.com"},
                "state": {
                    "fact_db": "~/.solo-infra/fact/solo_agent.db",
                    "machine_vectors": "~/.solo-infra/machine/vectors",
                    "human_notes": "~/.solo-infra/human/notes",
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return project_root, package_root


def test_load_runtime_config_supports_state_env_overrides(monkeypatch):
    monkeypatch.setenv("QWEN_API_KEY", "test-key")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "embed-key")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily-key")
    monkeypatch.setenv("TAVILY_BASE_URL", "https://search.example.com")
    monkeypatch.setenv("SOLO_INFRA_FACT_DB", "/tmp/solo-agent-test/fact.db")
    monkeypatch.setenv("SOLO_INFRA_MACHINE_VECTORS", "/tmp/solo-agent-test/vectors")
    monkeypatch.setenv("SOLO_INFRA_HUMAN_NOTES", "/tmp/solo-agent-test/notes")

    config = config_module.load_runtime_config()

    assert config["state"]["fact_db"] == "/tmp/solo-agent-test/fact.db"
    assert config["state"]["machine_vectors"] == "/tmp/solo-agent-test/vectors"
    assert config["state"]["human_notes"] == "/tmp/solo-agent-test/notes"
    assert config["embedding"]["api_key"] == "embed-key"
    assert config["web_search"]["api_key"] == "tavily-key"
    assert config["web_search"]["base_url"] == "https://search.example.com"
    assert config["paths"]["workspace_root"] == str(Path(config_module.PROJECT_ROOT))


def test_load_runtime_config_supports_world_intel_env_aliases(monkeypatch, tmp_path):
    hot_data_path = tmp_path / "solo-data"
    monkeypatch.setenv("FACT_DB_PATH", str(hot_data_path / "world-intelligence.fact.db"))
    monkeypatch.setenv("SOLO_HOT_DATA_PATH", str(hot_data_path))
    monkeypatch.delenv("SOLO_INFRA_FACT_DB", raising=False)
    monkeypatch.delenv("SOLO_INFRA_KNOWLEDGE_BASE_DB", raising=False)
    monkeypatch.delenv("KNOWLEDGE_BASE_DB_PATH", raising=False)
    monkeypatch.delenv("KNOWLEDGE_DB_PATH", raising=False)

    config = config_module.load_runtime_config()

    assert config["state"]["fact_db"] == str(hot_data_path / "world-intelligence.fact.db")
    assert config["knowledge_base"]["db_path"] == str(hot_data_path / "knowledge_base.db")


def test_load_runtime_config_loads_solo_agent_env_only(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    (package_root / ".env").write_text(
        "QWEN_API_KEY=solo-key\nSILICONFLOW_API_KEY=solo-embed\nTELEGRAM_BOT_TOKEN=solo-bot\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    config = config_module.load_runtime_config()

    assert config["llm"]["api_key"] == "solo-key"
    assert config["embedding"]["api_key"] == "solo-embed"
    assert config["telegram"]["bot_token"] == "solo-bot"


def test_load_runtime_config_does_not_fall_back_to_shared_project_env_files_without_opt_in(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    knowledge_dir = project_root / "knowledge-base"
    knowledge_dir.mkdir(parents=True)
    (knowledge_dir / ".env").write_text(
        "QWEN_API_KEY=shared-key\nSILICONFLOW_API_KEY=shared-embed\nTELEGRAM_BOT_TOKEN=shared-bot\nQWEN_MODEL=qwen3-coder-next\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK", raising=False)

    config = config_module.load_runtime_config()

    assert config["llm"]["api_key"] == ""
    assert config["llm"]["model"] == "qwen3"
    assert config["embedding"]["api_key"] == ""
    assert config["telegram"]["bot_token"] == ""


def test_load_runtime_config_loads_shared_project_env_files_when_opted_in(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    knowledge_dir = project_root / "knowledge-base"
    knowledge_dir.mkdir(parents=True)
    (knowledge_dir / ".env").write_text(
        "QWEN_API_KEY=shared-key\nSILICONFLOW_API_KEY=shared-embed\nTELEGRAM_BOT_TOKEN=shared-bot\nQWEN_MODEL=qwen3-coder-next\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK", "1")

    config = config_module.load_runtime_config()

    assert config["llm"]["api_key"] == "shared-key"
    assert config["llm"]["model"] == "qwen3-coder-next"
    assert config["embedding"]["api_key"] == "shared-embed"
    assert config["telegram"]["bot_token"] == "shared-bot"


def test_load_runtime_config_prefers_solo_agent_env_over_opted_in_shared_fallback(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    knowledge_dir = project_root / "knowledge-base"
    knowledge_dir.mkdir(parents=True)
    (knowledge_dir / ".env").write_text("QWEN_API_KEY=shared-key\nQWEN_MODEL=shared-model\n", encoding="utf-8")
    (package_root / ".env").write_text(
        "QWEN_API_KEY=solo-key\nQWEN_MODEL=solo-model\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    monkeypatch.setenv("SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK", "1")

    config = config_module.load_runtime_config()

    assert config["llm"]["api_key"] == "solo-key"
    assert config["llm"]["model"] == "solo-model"


def test_load_runtime_config_supports_explicit_env_file(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    explicit_env = project_root / "runtime.env"
    explicit_env.write_text("QWEN_API_KEY=explicit-key\nQWEN_MODEL=explicit-model\n", encoding="utf-8")

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)
    monkeypatch.setenv("SOLO_INFRA_ENV_FILE", str(explicit_env))

    config = config_module.load_runtime_config()

    assert config["llm"]["api_key"] == "explicit-key"
    assert config["llm"]["model"] == "explicit-model"


def test_load_runtime_config_supports_explicit_control_plane_config_path(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    explicit_config = project_root / "runtime-config.yaml"
    explicit_config.write_text(
        yaml.safe_dump(
            {
                "llm": {"provider": "qwen", "model": "external-model", "base_url": "https://external.example.com"},
                "embedding": {"enabled": False},
                "state": {
                    "fact_db": "/tmp/external/fact.db",
                    "machine_vectors": "/tmp/external/vectors",
                    "human_notes": "/tmp/external/notes",
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (package_root / "config.yaml").unlink()

    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)
    monkeypatch.setenv("CONTROL_PLANE_CONFIG_PATH", str(explicit_config))
    monkeypatch.delenv("QWEN_MODEL", raising=False)

    config = config_module.load_runtime_config()

    assert config["llm"]["model"] == "external-model"
    assert config["state"]["fact_db"] == "/tmp/external/fact.db"
    assert config["state"]["machine_vectors"] == "/tmp/external/vectors"
    assert config["state"]["human_notes"] == "/tmp/external/notes"


def test_load_runtime_config_reports_missing_private_config(tmp_path, monkeypatch):
    project_root = tmp_path / "project"
    package_root = project_root / "solo-agent"
    package_root.mkdir(parents=True)
    (project_root / "pyproject.toml").write_text("[project]\nname='solo-infra'\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)

    with pytest.raises(RuntimeError, match="missing private solo-agent runtime config"):
        config_module.load_runtime_config()


def test_load_runtime_config_reports_missing_required_state_fields(tmp_path, monkeypatch):
    project_root, package_root = _write_temp_runtime_layout(tmp_path)
    (package_root / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "llm": {"provider": "qwen", "model": "qwen3", "base_url": "https://example.com"},
                "embedding": {"enabled": False},
                "state": {"fact_db": "/tmp/fact.db"},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config_module, "PACKAGE_ROOT", package_root)

    with pytest.raises(RuntimeError, match="machine_vectors, human_notes"):
        config_module.load_runtime_config()


def test_load_runtime_config_supports_embedding_env_overrides(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "local-embed-key")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3:latest")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local-openai-compatible")
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)

    config = config_module.load_runtime_config()

    assert config["embedding"]["api_key"] == "local-embed-key"
    assert config["embedding"]["model"] == "bge-m3:latest"
    assert config["embedding"]["base_url"] == "http://localhost:11434/v1"
    assert config["embedding"]["provider"] == "local-openai-compatible"
