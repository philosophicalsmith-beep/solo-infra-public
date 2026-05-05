"""配置加载模块：读取 .env 环境变量，提供 knowledge-base 所需的全部配置"""

import os
from pathlib import Path

from dotenv import load_dotenv
from services.app.llm_runtime_config import resolve_embedding_runtime, resolve_llm_runtime


# 项目根目录（knowledge-base/）
PROJECT_ROOT = Path(__file__).parent.parent.parent
REPO_ROOT = PROJECT_ROOT.parent
SYSTEM_ENV_FILE = Path("~/.config/solo-infra/solo-infra.env")


def _env_truthy(name: str) -> bool:
    return str(os.getenv(name, "") or "").strip().lower() in {"1", "true", "yes", "on"}


def _supported_env_files() -> list[Path]:
    explicit_env = str(os.getenv("SOLO_INFRA_ENV_FILE", "") or os.getenv("ENV_FILE", "")).strip()
    candidates: list[Path] = []
    if explicit_env:
        candidates.append(Path(explicit_env).expanduser())
    elif SYSTEM_ENV_FILE.exists():
        candidates.append(SYSTEM_ENV_FILE)

    candidates.append(PROJECT_ROOT / ".env")

    if _env_truthy("SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK"):
        candidates.extend(
            [
                REPO_ROOT / "solo-agent" / ".env",
            ]
        )

    resolved: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        normalized = str(path.expanduser().resolve(strict=False))
        if normalized in seen:
            continue
        seen.add(normalized)
        resolved.append(Path(normalized))
    return resolved


def _load_supported_env_files() -> None:
    for env_path in _supported_env_files():
        if env_path.exists():
            load_dotenv(env_path, override=False)


def load_config() -> dict:
    """
    加载所有配置，返回统一的配置字典。

    返回格式：
    {
        "qwen_api_key": "sk-...",
        "qwen_base_url": "https://...",
        "qwen_model": "qwen3-max-2026-01-23",
        "embedding_api_key": "sk-...",
        "siliconflow_api_key": "sk-...",
        "embedding_model": "BAAI/bge-m3",
        "embedding_base_url": "https://api.siliconflow.cn/v1",
        "embedding_provider": "openai-compatible",
        "telegram_bot_token": "...",
        "telegram_chat_id": "...",
        "hot_data_path": "~/.solo-infra",
        "archive_path": "",
        "db_path": "~/.solo-infra/knowledge_base.db",
        "vector_store_path": "~/.solo-infra/knowledge/vectors",
        "archive_documents_path": "",
        "staging_inbox_path": "",
        "staging_processed_path": "",
        "staging_failed_path": "",
        "youtube_staging_inbox_path": "",
        "youtube_staging_processed_path": "",
        "youtube_staging_failed_path": "",
        "youtube_staging_receipts_path": "",
        "topic_research_staging_inbox_path": "",
        "topic_research_staging_processed_path": "",
        "topic_research_staging_failed_path": "",
        "topic_research_staging_receipts_path": "",
        "wiki_staging_inbox_path": "",
        "wiki_staging_processed_path": "",
        "wiki_staging_failed_path": "",
        "wiki_staging_receipts_path": "",
        "parent_staging_inbox_path": "",
        "parent_staging_processed_path": "",
        "parent_staging_failed_path": "",
        "parent_staging_receipts_path": "",
    }
    """
    # 加载 .env 文件（systemd 部署时环境变量已由 EnvironmentFile 注入，可跳过）
    supported_env_files = _supported_env_files()
    _load_supported_env_files()
    env_path = PROJECT_ROOT / ".env"
    if not os.getenv("QWEN_API_KEY"):
        if any(path.exists() for path in supported_env_files):
            raise ValueError("QWEN_API_KEY 未设置，请在 .env 中配置")
        raise FileNotFoundError(
            f"找不到 .env 文件：{env_path}\n"
            "请复制 .env.example 为 .env 并填入你的 API Key，\n"
            "或设置 SOLO_INFRA_ENV_FILE=~/.config/solo-infra/solo-infra.env，\n"
            "或通过 systemd EnvironmentFile 注入环境变量"
        )

    # 读取必需的环境变量
    qwen_api_key = os.getenv("QWEN_API_KEY")
    if not qwen_api_key:
        raise ValueError("QWEN_API_KEY 未设置，请在 .env 中配置")

    llm_runtime = resolve_llm_runtime("knowledge_triage", env=dict(os.environ), project_root=PROJECT_ROOT.parent)
    embedding_runtime = resolve_embedding_runtime("knowledge_default", env=dict(os.environ), project_root=PROJECT_ROOT.parent)
    embedding_api_key = str(embedding_runtime.get("api_key") or "")
    siliconflow_api_key = embedding_api_key

    # 存储路径
    hot_data_path = Path(os.getenv("SOLO_HOT_DATA_PATH", "~/.solo-infra")).expanduser()
    archive_path_str = os.getenv("SOLO_ARCHIVE_PATH", "")
    explicit_registered_views_path = (
        os.getenv("KNOWLEDGE_REGISTERED_VIEWS_PATH", "")
        or os.getenv("SOLO_INFRA_REGISTERED_VIEWS_PATH", "")
    ).strip()
    registered_views_path = (
        explicit_registered_views_path
        or (
            str(Path(archive_path_str) / "human" / "knowledge-views")
            if archive_path_str
            else ""
        )
    )

    # 构建配置字典。
    # 这里仍保留少量 `daily-briefing` staging 默认路径，只用于兼容历史资产与既有目录布局；
    # 当前正式知识层主线应按 async knowledge layer 理解，而不是再把这些路径当成主入口语义。
    config = {
        "qwen_api_key": str(llm_runtime.get("api_key") or qwen_api_key),
        "qwen_base_url": str(llm_runtime.get("base_url") or os.getenv("QWEN_BASE_URL", "https://coding.dashscope.aliyuncs.com/v1")),
        "qwen_model": str(llm_runtime.get("model") or "qwen3-max-2026-01-23"),
        "qwen_timeout_seconds": float(llm_runtime.get("timeout_seconds") or os.getenv("QWEN_TIMEOUT_SECONDS", "120") or 120),
        "knowledge_triage_llm_batch_size": int(os.getenv("KNOWLEDGE_TRIAGE_LLM_BATCH_SIZE", "8") or 8),
        "knowledge_triage_retry_after_seconds": int(os.getenv("KNOWLEDGE_TRIAGE_RETRY_AFTER_SECONDS", "300") or 300),
        "knowledge_triage_timeout_retry_after_seconds": int(
            os.getenv("KNOWLEDGE_TRIAGE_TIMEOUT_RETRY_AFTER_SECONDS", "900") or 900
        ),
        "knowledge_triage_rate_limit_retry_after_seconds": int(
            os.getenv("KNOWLEDGE_TRIAGE_RATE_LIMIT_RETRY_AFTER_SECONDS", "1800") or 1800
        ),
        "knowledge_triage_max_attempts": int(os.getenv("KNOWLEDGE_TRIAGE_MAX_ATTEMPTS", "8") or 8),
        "knowledge_pipeline_worker_limit": int(os.getenv("KNOWLEDGE_PIPELINE_WORKER_LIMIT", "8") or 8),
        "embedding_api_key": embedding_api_key,
        "siliconflow_api_key": siliconflow_api_key,
        "embedding_model": str(embedding_runtime.get("model") or "Pro/BAAI/bge-m3"),
        "embedding_base_url": str(embedding_runtime.get("base_url") or "https://api.siliconflow.cn/v1"),
        "embedding_provider": str(embedding_runtime.get("provider") or os.getenv("EMBEDDING_PROVIDER", "")),
        "telegram_bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
        "hot_data_path": str(hot_data_path),
        "archive_path": archive_path_str,
        "db_path": str(hot_data_path / "knowledge_base.db"),
        "vector_store_path": str(hot_data_path / "knowledge" / "vectors"),
        "human_notes_path": os.getenv(
            "SOLO_INFRA_HUMAN_NOTES",
            str(hot_data_path / "human" / "notes"),
        ),
        "registered_views_path": registered_views_path,
        "world_intelligence_db_path": os.getenv(
            "WORLD_INTELLIGENCE_DB_PATH",
            str(hot_data_path / "world-intelligence.fact.db"),
        ),
        "archive_documents_path": (
            str(Path(archive_path_str) / "knowledge" / "documents")
            if archive_path_str
            else ""
        ),
        "staging_inbox_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "daily-briefing" / "inbox")
            if archive_path_str
            else ""
        ),
        "staging_processed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "daily-briefing" / "processed")
            if archive_path_str
            else ""
        ),
        "staging_failed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "daily-briefing" / "failed")
            if archive_path_str
            else ""
        ),
        "youtube_staging_inbox_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "youtube-knowledge-intake" / "inbox")
            if archive_path_str
            else ""
        ),
        "youtube_staging_processed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "youtube-knowledge-intake" / "processed")
            if archive_path_str
            else ""
        ),
        "youtube_staging_failed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "youtube-knowledge-intake" / "failed")
            if archive_path_str
            else ""
        ),
        "youtube_staging_receipts_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "youtube-knowledge-intake" / "receipts")
            if archive_path_str
            else ""
        ),
        "topic_research_staging_inbox_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "topic-research" / "inbox")
            if archive_path_str
            else ""
        ),
        "topic_research_staging_processed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "topic-research" / "processed")
            if archive_path_str
            else ""
        ),
        "topic_research_staging_failed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "topic-research" / "failed")
            if archive_path_str
            else ""
        ),
        "topic_research_staging_receipts_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "topic-research" / "receipts")
            if archive_path_str
            else ""
        ),
        "wiki_staging_inbox_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "wiki" / "inbox")
            if archive_path_str
            else ""
        ),
        "wiki_staging_processed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "wiki" / "processed")
            if archive_path_str
            else ""
        ),
        "wiki_staging_failed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "wiki" / "failed")
            if archive_path_str
            else ""
        ),
        "wiki_staging_receipts_path": (
            str(Path(archive_path_str) / "knowledge" / "staging" / "wiki" / "receipts")
            if archive_path_str
            else ""
        ),
        "parent_staging_inbox_path": (
            str(Path(archive_path_str) / "knowledge" / "staging-parent" / "daily-briefing" / "inbox")
            if archive_path_str
            else ""
        ),
        "parent_staging_processed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging-parent" / "daily-briefing" / "processed")
            if archive_path_str
            else ""
        ),
        "parent_staging_failed_path": (
            str(Path(archive_path_str) / "knowledge" / "staging-parent" / "daily-briefing" / "failed")
            if archive_path_str
            else ""
        ),
        "parent_staging_receipts_path": (
            str(Path(archive_path_str) / "knowledge" / "staging-parent" / "daily-briefing" / "receipts")
            if archive_path_str
            else ""
        ),
    }

    print(f"[配置] 已加载配置 | LLM: {config['qwen_model']} | Embedding: {config['embedding_model']} (OpenAI-compatible)")
    print(f"[配置] 热数据路径: {config['hot_data_path']}")
    if config["archive_path"]:
        print(f"[配置] 归档路径: {config['archive_documents_path']}")
    else:
        print("[配置] 警告：SOLO_ARCHIVE_PATH 未设置，原始文档将不会归档到外部归档目录")

    return config


def validate_telegram_config(config: dict) -> None:
    """
    校验 Telegram 配置是否完整。
    仅在需要使用 Telegram 功能时调用。
    """
    if not config.get("telegram_bot_token"):
        raise ValueError("TELEGRAM_BOT_TOKEN 未设置，请在 .env 中配置")

    if not config.get("telegram_chat_id"):
        raise ValueError("TELEGRAM_CHAT_ID 未设置，请在 .env 中配置")
