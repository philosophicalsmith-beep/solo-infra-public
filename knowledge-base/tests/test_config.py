"""配置模块测试"""

import os
import pytest
from unittest.mock import patch


class TestLoadConfig:
    """测试配置加载"""

    def test_缺少env文件时报错(self, tmp_path, monkeypatch):
        """找不到 .env 文件时，应抛出 FileNotFoundError"""
        from knowledge_base.config import load_config

        # 隔离前序测试可能通过 dotenv / 系统环境注入的关键变量，
        # 否则 load_config 会因 QWEN_API_KEY 仍存在而提前通过 .env 缺失校验。
        for _key in ("QWEN_API_KEY", "SOLO_INFRA_ENV_FILE", "ENV_FILE"):
            monkeypatch.delenv(_key, raising=False)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            with patch("knowledge_base.config.SYSTEM_ENV_FILE", tmp_path / "__missing_system__.env"):
                with pytest.raises(FileNotFoundError, match="找不到 .env 文件"):
                    load_config()

    def test_缺少qwen_api_key时报错(self, tmp_path):
        """QWEN_API_KEY 未设置时，应抛出 ValueError"""
        from knowledge_base.config import load_config

        # 创建空 .env 文件
        (tmp_path / ".env").write_text("")
        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            with patch.dict(os.environ, {}, clear=True):
                with pytest.raises(ValueError, match="QWEN_API_KEY 未设置"):
                    load_config()

    def test_缺少embedding_api_key时仍可加载(self, tmp_path):
        """embedding API key 缺失时不再报错，只是 embedding_api_key 为空"""
        from knowledge_base.config import load_config

        (tmp_path / ".env").write_text("QWEN_API_KEY=sk-test")
        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            with patch.dict(os.environ, {"QWEN_API_KEY": "sk-test"}, clear=True):
                config = load_config()
                assert config["embedding_api_key"] == ""

    def test_成功加载完整配置(self, tmp_path):
        """所有必要配置都设置时，应成功返回配置字典"""
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test-qwen\n"
            "SILICONFLOW_API_KEY=sk-test-dash\n"
            "TELEGRAM_BOT_TOKEN=bot-token\n"
            "TELEGRAM_CHAT_ID=12345\n"
            "SOLO_HOT_DATA_PATH=/tmp/test-hot\n"
            "SOLO_ARCHIVE_PATH=/tmp/test-archive\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            env_vars = {
                "QWEN_API_KEY": "sk-test-qwen",
                "SILICONFLOW_API_KEY": "sk-test-dash",
                "TELEGRAM_BOT_TOKEN": "bot-token",
                "TELEGRAM_CHAT_ID": "12345",
                "SOLO_HOT_DATA_PATH": "/tmp/test-hot",
                "SOLO_ARCHIVE_PATH": "/tmp/test-archive",
            }
            with patch.dict(os.environ, env_vars, clear=True):
                config = load_config()

        assert config["qwen_api_key"] == "sk-test-qwen"
        assert config["qwen_model"] == "qwen3-max-2026-01-23"
        assert config["embedding_api_key"] == "sk-test-dash"
        assert config["siliconflow_api_key"] == "sk-test-dash"
        assert config["telegram_bot_token"] == "bot-token"
        assert config["telegram_chat_id"] == "12345"
        assert config["db_path"] == "/tmp/test-hot/knowledge_base.db"
        assert config["vector_store_path"] == "/tmp/test-hot/knowledge/vectors"
        assert config["human_notes_path"] == "/tmp/test-hot/human/notes"
        assert config["registered_views_path"] == "/tmp/test-archive/human/knowledge-views"
        assert "knowledge/documents" in config["archive_documents_path"]
        assert "knowledge/staging/youtube-knowledge-intake/inbox" in config["youtube_staging_inbox_path"]
        assert "knowledge/staging/youtube-knowledge-intake/processed" in config["youtube_staging_processed_path"]
        assert "knowledge/staging/youtube-knowledge-intake/failed" in config["youtube_staging_failed_path"]
        assert "knowledge/staging/youtube-knowledge-intake/receipts" in config["youtube_staging_receipts_path"]

    def test_generic_qwen_model不会覆盖知识层默认模型(self, tmp_path):
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test-qwen\n"
            "QWEN_MODEL=qwen3-coder-next\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            with patch.dict(
                os.environ,
                {
                    "QWEN_API_KEY": "sk-test-qwen",
                    "QWEN_MODEL": "qwen3-coder-next",
                },
                clear=True,
            ):
                config = load_config()

        assert config["qwen_model"] == "qwen3-max-2026-01-23"

    def test_generic_embedding_api_key可脱离legacy键加载(self, tmp_path):
        """配置应接受 EMBEDDING_API_KEY，而不强依赖 legacy 的 SILICONFLOW_API_KEY。"""
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test-qwen\n"
            "EMBEDDING_API_KEY=sk-embed-generic\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            env_vars = {
                "QWEN_API_KEY": "sk-test-qwen",
                "EMBEDDING_API_KEY": "sk-embed-generic",
            }
            with patch.dict(os.environ, env_vars, clear=True):
                config = load_config()

        assert config["embedding_api_key"] == "sk-embed-generic"
        assert config["siliconflow_api_key"] == "sk-embed-generic"

    def test_archive_path未设置时归档路径为空(self, tmp_path):
        """SOLO_ARCHIVE_PATH 未设置时，archive_documents_path 应为空字符串"""
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test\n"
            "SILICONFLOW_API_KEY=sk-test-dash\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            env_vars = {
                "QWEN_API_KEY": "sk-test",
                "SILICONFLOW_API_KEY": "sk-test-dash",
            }
            with patch.dict(os.environ, env_vars, clear=True):
                config = load_config()

        assert config["archive_documents_path"] == ""
        assert config["registered_views_path"] == ""

    def test_显式registered_views_path优先于archive_path(self, tmp_path):
        from knowledge_base.config import load_config

        env_content = (
            "QWEN_API_KEY=sk-test\n"
            "SOLO_ARCHIVE_PATH=/tmp/archive\n"
            "KNOWLEDGE_REGISTERED_VIEWS_PATH=/tmp/views\n"
        )
        (tmp_path / ".env").write_text(env_content)

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path):
            env_vars = {
                "QWEN_API_KEY": "sk-test",
                "SOLO_ARCHIVE_PATH": "/tmp/archive",
                "KNOWLEDGE_REGISTERED_VIEWS_PATH": "/tmp/views",
            }
            with patch.dict(os.environ, env_vars, clear=True):
                config = load_config()

        assert config["registered_views_path"] == "/tmp/views"

    def test_显式env_file可作为手工运维入口回退(self, tmp_path):
        """SOLO_INFRA_ENV_FILE 应允许手工探测复用生产 EnvironmentFile。"""
        from knowledge_base.config import load_config

        env_file = tmp_path / "solo-infra.env"
        env_file.write_text(
            "QWEN_API_KEY=sk-prod\n"
            "SOLO_ARCHIVE_PATH=/tmp/archive\n"
            "SOLO_HOT_DATA_PATH=/tmp/hot\n"
        )

        with patch("knowledge_base.config.PROJECT_ROOT", tmp_path / "knowledge-base"):
            env_vars = {
                "SOLO_INFRA_ENV_FILE": str(env_file),
            }
            with patch.dict(os.environ, env_vars, clear=True):
                config = load_config()

        assert config["qwen_api_key"] == "sk-prod"
        assert config["db_path"] == "/tmp/hot/knowledge_base.db"
        assert config["archive_documents_path"] == "/tmp/archive/knowledge/documents"
        assert config["registered_views_path"] == "/tmp/archive/human/knowledge-views"


class TestValidateTelegramConfig:
    """测试 Telegram 配置校验"""

    def test_缺少bot_token时报错(self):
        """缺少 TELEGRAM_BOT_TOKEN 时应抛出 ValueError"""
        from knowledge_base.config import validate_telegram_config

        with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN 未设置"):
            validate_telegram_config({"telegram_bot_token": "", "telegram_chat_id": "123"})

    def test_缺少chat_id时报错(self):
        """缺少 TELEGRAM_CHAT_ID 时应抛出 ValueError"""
        from knowledge_base.config import validate_telegram_config

        with pytest.raises(ValueError, match="TELEGRAM_CHAT_ID 未设置"):
            validate_telegram_config({"telegram_bot_token": "token", "telegram_chat_id": ""})

    def test_配置完整时不报错(self):
        """配置完整时不应抛出异常"""
        from knowledge_base.config import validate_telegram_config

        # 不应抛异常
        validate_telegram_config({"telegram_bot_token": "token", "telegram_chat_id": "123"})
