"""向量生成模块：调用 OpenAI 兼容 embedding API 生成文本向量。"""

from openai import OpenAI


# 默认 embedding 配置
DEFAULT_EMBEDDING_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_EMBEDDING_MODEL = "Pro/BAAI/bge-m3"
LOCAL_OPENAI_COMPATIBLE_API_KEY = "local-openai-compatible"


def embed_texts(
    texts: list[str],
    api_key: str,
    model: str = DEFAULT_EMBEDDING_MODEL,
    base_url: str = DEFAULT_EMBEDDING_BASE_URL,
    provider: str | None = None,
) -> list[list[float]]:
    """
    批量生成文本向量。

    参数：
        texts: 待向量化的文本列表
        api_key: embedding provider API Key
        model: embedding 模型名称（默认 BAAI/bge-m3，支持 8192 token）
        base_url: API 基础地址

    返回：
        向量列表，与输入文本一一对应

    异常：
        RuntimeError: API 调用失败
    """
    if not texts:
        return []

    print(f"[向量化] 正在生成 {len(texts)} 条文本的向量...")

    try:
        response = _call_embedding_api(texts, api_key, model, base_url, provider=provider)
        # OpenAI 兼容格式：response.data[i].embedding
        embeddings = [item.embedding for item in response.data]
        print(f"[向量化] 成功生成 {len(embeddings)} 个向量")
        return embeddings
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"向量生成失败: {e}") from e


def embed_query(
    query: str,
    api_key: str,
    model: str = DEFAULT_EMBEDDING_MODEL,
    base_url: str = DEFAULT_EMBEDDING_BASE_URL,
    provider: str | None = None,
) -> list[float]:
    """
    生成单条查询文本的向量（用于搜索时）。

    参数：
        query: 查询文本
        api_key: embedding provider API Key
        model: embedding 模型名称
        base_url: API 基础地址

    返回：
        查询向量

    异常：
        RuntimeError: API 调用失败
    """
    results = embed_texts([query], api_key, model, base_url, provider=provider)
    return results[0]


def _call_embedding_api(
    texts: list[str],
    api_key: str,
    model: str = DEFAULT_EMBEDDING_MODEL,
    base_url: str = DEFAULT_EMBEDDING_BASE_URL,
    provider: str | None = None,
):
    """
    调用 OpenAI 兼容 embedding API。

    参数：
        texts: 文本列表
        api_key: API Key
        model: 模型名称
        base_url: API 基础地址

    返回：
        OpenAI Embedding 响应对象

    异常：
        RuntimeError: API 调用失败
    """
    provider_label = resolve_embedding_provider_label(base_url, provider=provider)
    print(f"[向量化] 调用 OpenAI-compatible Embedding API | Provider: {provider_label} | 模型: {model} | 文本数: {len(texts)}")

    try:
        client = OpenAI(
            api_key=_resolve_embedding_api_key(api_key=api_key, base_url=base_url),
            base_url=base_url,
        )
        response = client.embeddings.create(
            model=model,
            input=texts,
        )
        return response
    except Exception as e:
        raise RuntimeError(f"向量生成失败: OpenAI 兼容 embedding API 请求出错 - {e}") from e


def resolve_embedding_provider_label(base_url: str, *, provider: str | None = None) -> str:
    normalized_provider = str(provider or "").strip().lower()
    if normalized_provider:
        return normalized_provider

    normalized_url = str(base_url or "").strip().lower()
    if "siliconflow" in normalized_url:
        return "siliconflow"
    if normalized_url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")):
        return "local-openai-compatible"
    if "ollama" in normalized_url:
        return "ollama-openai-compatible"
    return "openai-compatible"


def _resolve_embedding_api_key(*, api_key: str, base_url: str) -> str:
    normalized_key = str(api_key or "").strip()
    if normalized_key:
        return normalized_key

    normalized_url = str(base_url or "").strip().lower()
    if normalized_url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")):
        return LOCAL_OPENAI_COMPATIBLE_API_KEY
    if "ollama" in normalized_url:
        return LOCAL_OPENAI_COMPATIBLE_API_KEY
    return normalized_key


def resolve_embedding_runtime_settings(config: dict) -> dict:
    """从 runtime config 中解析统一的 embedding 调用参数，兼容旧 SiliconFlow 键名。"""
    runtime_config = dict(config or {})
    return {
        "api_key": str(
            runtime_config.get("embedding_api_key")
            or runtime_config.get("siliconflow_api_key")
            or ""
        ),
        "model": str(runtime_config.get("embedding_model") or DEFAULT_EMBEDDING_MODEL),
        "base_url": str(runtime_config.get("embedding_base_url") or DEFAULT_EMBEDDING_BASE_URL),
        "provider": runtime_config.get("embedding_provider"),
    }
