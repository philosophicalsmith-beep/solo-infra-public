"""内容提取模块：从 URL 或本地文件提取纯文本和标题"""

import re
from pathlib import Path
from typing import Any

import httpx

trafilatura: Any | None
try:
    import trafilatura
except ModuleNotFoundError:
    trafilatura = None


# 支持的本地文件格式
SUPPORTED_EXTENSIONS = {".md", ".txt", ".html", ".htm"}
MIN_EXTRACTED_TEXT_LENGTH = 20
JINA_READER_BASE_URL = "https://r.jina.ai/"


class KnowledgeExtractionError(RuntimeError):
    """URL extraction failed with a machine-readable category."""

    def __init__(self, message: str, *, category: str) -> None:
        super().__init__(message)
        self.category = str(category or "parser_error").strip() or "parser_error"


def extract_from_url(url: str) -> dict:
    """
    从 URL 提取网页正文和标题。

    参数：
        url: 网页 URL

    返回：
        {"title": str, "text": str, "url": str}

    异常：
        RuntimeError: 网络请求失败或正文提取为空
    """
    print(f"[提取] 正在获取网页内容: {url}")
    if trafilatura is None:
        fallback_result = _extract_via_jina_reader(url)
        if fallback_result is not None:
            print(f"[提取] 成功提取: {fallback_result['title']} ({len(fallback_result['text'])} 字符)")
            return {**fallback_result, "url": url}
        raise KnowledgeExtractionError(
            "无法获取网页内容: trafilatura 未安装，URL 提取功能不可用",
            category="unsupported_content",
        )

    # 下载网页
    downloaded = trafilatura.fetch_url(url)
    extracted_text = ""
    title = url
    extraction_method = "trafilatura"
    if downloaded is not None:
        extracted_text = trafilatura.extract(downloaded) or ""
        title = _extract_title_from_downloaded(downloaded, fallback=url)

    should_fallback = downloaded is None or not extracted_text or len(extracted_text.strip()) < MIN_EXTRACTED_TEXT_LENGTH
    if should_fallback:
        fallback_result = _extract_via_jina_reader(url)
        if fallback_result is not None:
            extracted_text = fallback_result["text"]
            title = fallback_result["title"] or title
            extraction_method = fallback_result["extraction_method"]

    if downloaded is None and not extracted_text:
        raise KnowledgeExtractionError(
            f"无法获取网页内容: {url}（请检查 URL 是否正确、网络是否可用）",
            category="source_timeout",
        )
    if not extracted_text:
        raise KnowledgeExtractionError(
            f"无法从网页中提取正文: {url}（页面可能为空或格式不支持）",
            category="parser_error",
        )

    print(f"[提取] 成功提取: {title} ({len(extracted_text)} 字符)")
    return {"title": title, "text": extracted_text, "url": url, "extraction_method": extraction_method}


def extract_from_file(file_path: str) -> dict:
    """
    从本地文件提取文本和标题。

    支持格式：.md、.txt、.html、.htm

    参数：
        file_path: 文件路径

    返回：
        {"title": str, "text": str, "file_path": str}

    异常：
        FileNotFoundError: 文件不存在
        ValueError: 不支持的文件格式
    """
    path = Path(file_path)

    # 检查文件是否存在
    if not path.exists():
        raise FileNotFoundError(f"找不到文件: {file_path}")

    # 检查文件格式
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"不支持的文件格式: {ext}（当前支持: {', '.join(sorted(SUPPORTED_EXTENSIONS))}）"
        )

    print(f"[提取] 正在读取文件: {file_path}")

    # 读取文件内容
    content = path.read_text(encoding="utf-8")

    # 根据格式提取标题和正文
    if ext in (".html", ".htm"):
        title, text = _extract_html(content, path)
    elif ext == ".md":
        title, text = _extract_markdown(content, path)
    else:  # .txt
        title = path.stem  # 文件名（不含扩展名）作为标题
        text = content

    print(f"[提取] 成功提取: {title} ({len(text)} 字符)")
    return {"title": title, "text": text, "file_path": str(path)}


def _extract_title_from_downloaded(downloaded: str, *, fallback: str) -> str:
    title = fallback
    if trafilatura is None:
        return title
    try:
        metadata = trafilatura.extract_metadata(downloaded)
        if metadata and metadata.title:
            title = metadata.title
    except Exception:
        pass
    return title


def _extract_via_jina_reader(url: str) -> dict | None:
    try:
        response = httpx.get(_build_jina_reader_url(url), timeout=30.0)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise KnowledgeExtractionError(
            f"Jina Reader network/source timeout: {url}",
            category="network_timeout",
        ) from exc
    except httpx.RequestError as exc:
        raise KnowledgeExtractionError(
            f"Jina Reader network error: {url}",
            category="source_timeout",
        ) from exc
    except Exception:
        return None

    text = str(response.text or "").strip()
    if not text:
        return None

    title, body = _parse_jina_reader_payload(text, fallback_title=url)
    if not body:
        return None

    return {
        "title": title,
        "text": body,
        "extraction_method": "jina_reader",
    }


def _build_jina_reader_url(url: str) -> str:
    normalized = str(url or "").strip()
    if normalized.startswith(("http://", "https://")):
        return f"{JINA_READER_BASE_URL}{normalized}"
    return f"{JINA_READER_BASE_URL}https://{normalized}"


def _parse_jina_reader_payload(payload: str, *, fallback_title: str) -> tuple[str, str]:
    normalized = payload.replace("\r\n", "\n").strip()
    if not normalized:
        return fallback_title, ""

    lines = [line.strip() for line in normalized.split("\n")]
    title = fallback_title
    body_lines = lines
    first_line = next((line for line in lines if line), "")
    if first_line.lower().startswith("title:"):
        parsed_title = first_line.split(":", 1)[1].strip()
        title = parsed_title or fallback_title
        body_lines = lines[1:]
    elif first_line.startswith("# "):
        title = first_line[2:].strip() or fallback_title
        body_lines = lines[1:]

    body = "\n".join(line for line in body_lines if line).strip()
    return title, body


def _extract_html(content: str, path: Path) -> tuple[str, str]:
    """
    从 HTML 内容中提取标题和纯文本。

    参数：
        content: HTML 原始内容
        path: 文件路径（兜底标题用）

    返回：
        (title, text)
    """
    # 提取标题：优先从 <title> 标签获取
    title = path.stem
    title_match = re.search(r"<title>(.*?)</title>", content, re.IGNORECASE | re.DOTALL)
    if title_match:
        title = title_match.group(1).strip()

    # 用 trafilatura 提取正文（它能很好地清理 HTML 标签）
    text = trafilatura.extract(content) if trafilatura is not None else None
    if not text:
        # 兜底：简单去除 HTML 标签
        text = re.sub(r"<[^>]+>", "", content)
        text = re.sub(r"\s+", " ", text).strip()

    return title, text


def _extract_markdown(content: str, path: Path) -> tuple[str, str]:
    """
    从 Markdown 内容中提取标题和正文。

    参数：
        content: Markdown 原始内容
        path: 文件路径（兜底标题用）

    返回：
        (title, text)
    """
    # 提取标题：第一个 # 开头的行
    title = path.stem  # 兜底用文件名
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            title = stripped[2:].strip()
            break

    # Markdown 正文就是原始内容（保留格式，向量搜索时语义更完整）
    text = content

    return title, text
