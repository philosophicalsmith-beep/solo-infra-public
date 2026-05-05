"""RAG 问答模块：检索相关段落 → 喂给大模型 → 生成回答"""

from typing import Any

from openai import OpenAI

from knowledge_base.embedder import resolve_embedding_runtime_settings
from knowledge_base.retriever import SearchDiagnostics, search


class SearchFailureError(Exception):
    """检索系统故障时抛出，让调用方区分"没搜到"和"系统坏了"。"""


# RAG Prompt 模板
RAG_SYSTEM_PROMPT = """你是一个知识库助手。请根据以下参考资料回答用户的问题。
如果参考资料中没有相关信息，请如实说明"参考资料中未找到相关信息"。
回答时请在末尾标注信息来源（文档标题）。
用中文回答。"""

RAG_USER_PROMPT_TEMPLATE = """## 参考资料

{context}

## 用户问题

{question}"""


def ask(
    question: str,
    conn,
    collection: Any,
    config: dict,
    top_k: int = 5,
    filters: dict | None = None,
    include_raw: bool = False,
) -> str:
    """
    RAG 问答：检索相关段落，拼装 prompt，调用 LLM 生成回答。

    参数：
        question: 用户问题
        conn: SQLite 连接
        collection: ChromaDB 集合
        config: 配置字典，需包含 qwen_api_key, qwen_base_url, qwen_model, embedding_api_key 或 siliconflow_api_key
        top_k: 检索最相关的前 K 条段落
        filters: 元数据过滤条件

    返回：
        LLM 生成的回答文本

    异常：
        RuntimeError: LLM API 调用失败
    """
    print(f"[问答] 收到问题: {question}")

    # 第一步：检索相关段落
    embedding_settings = resolve_embedding_runtime_settings(config)
    diag = SearchDiagnostics()
    results = search(
        query=question,
        conn=conn,
        collection=collection,
        api_key=embedding_settings["api_key"],
        model=embedding_settings["model"],
        base_url=embedding_settings["base_url"],
        top_k=top_k,
        filters=filters,
        include_raw=include_raw,
        diagnostics=diag,
    )

    # 区分"检索系统故障"和"正常无结果"
    if not results:
        has_system_error = diag.fts_status == "error" or diag.vector_status == "error"
        if has_system_error:
            error_parts = []
            if diag.fts_status == "error":
                error_parts.append(f"FTS: {diag.fts_error}")
            if diag.vector_status == "error":
                error_parts.append(f"向量: {diag.vector_error}")
            error_detail = "; ".join(error_parts)
            msg = f"检索系统故障，无法完成问答（{error_detail}）。请检查知识库状态。"
            print(f"[问答] {msg}")
            raise SearchFailureError(msg)
        msg = "未找到与您的问题相关的资料。请尝试换个关键词；若要把原始材料也纳入问答，请显式使用 --include-raw。"
        print(f"[问答] {msg}")
        return msg

    # 第二步：拼装上下文
    context = _build_context(results)

    # 第三步：调用 LLM
    user_prompt = RAG_USER_PROMPT_TEMPLATE.format(
        context=context,
        question=question,
    )

    print(f"[问答] 已检索到 {len(results)} 条参考资料，正在调用 LLM...")

    try:
        client = OpenAI(
            api_key=config["qwen_api_key"],
            base_url=config["qwen_base_url"],
        )

        response = client.chat.completions.create(
            model=config["qwen_model"],
            messages=[
                {"role": "system", "content": RAG_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,  # 偏低温度，回答更精确
            max_tokens=2000,
        )

        answer = response.choices[0].message.content or ""
        print(f"[问答] LLM 回答完成 ({len(answer)} 字符)")
        return answer

    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"问答失败: LLM API 调用出错 - {e}") from e


def _build_context(results: list[dict]) -> str:
    """
    将搜索结果拼装为 LLM 可读的上下文文本。

    参数：
        results: search() 返回的结果列表

    返回：
        格式化的上下文文本
    """
    context_parts = []
    for i, r in enumerate(results, 1):
        context_parts.append(
            f"### 资料 {i}（来源：{r['title']}）\n{r['text']}"
        )
    return "\n\n".join(context_parts)
