"""文本分块模块：将长文本切成适合 embedding 的段落，保护代码块完整性"""

import re


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    """
    将长文本切分为适合向量化的段落。

    切分策略（按优先级）：
    1. 识别并保护 ``` 包裹的代码块，不从中间切断
    2. 按段落（双换行）切分
    3. 超长段落/代码块按滑动窗口切分（代码块优先在函数间空行处切分）

    参数：
        text: 待切分的文本
        chunk_size: 每个分块的目标字符数（默认 500）
        overlap: 相邻分块的重叠字符数（默认 50）

    返回：
        分块文本列表
    """
    # 空文本直接返回
    if not text or not text.strip():
        return []

    # 第一步：将文本拆分为「段落」和「代码块」两种片段
    segments = _split_into_segments(text)

    # 第二步：将每个片段控制在 chunk_size 以内
    chunks = []
    for segment in segments:
        if len(segment) <= chunk_size:
            chunks.append(segment)
        elif _is_code_block(segment):
            # 代码块超长时，在函数间空行处切分
            chunks.extend(_split_code_block(segment, chunk_size, overlap))
        else:
            # 普通文本超长时，滑动窗口切分
            chunks.extend(_sliding_window_split(segment, chunk_size, overlap))

    return chunks


def _split_into_segments(text: str) -> list[str]:
    """
    将文本拆分为段落和代码块片段。
    代码块（``` 包裹的区域）作为独立片段保留。

    参数：
        text: 原始文本

    返回：
        片段列表
    """
    segments = []
    # 匹配 ``` 开头到 ``` 结尾的代码块（含首尾标记）
    code_block_pattern = re.compile(r"(```[\s\S]*?```)", re.MULTILINE)

    last_end = 0
    for match in code_block_pattern.finditer(text):
        start, end = match.span()

        # 代码块之前的普通文本，按段落切分
        if start > last_end:
            before_text = text[last_end:start].strip()
            if before_text:
                paragraphs = _split_paragraphs(before_text)
                segments.extend(paragraphs)

        # 代码块本身作为独立片段
        code_block = match.group(0).strip()
        if code_block:
            segments.append(code_block)

        last_end = end

    # 最后一个代码块之后的普通文本
    if last_end < len(text):
        remaining = text[last_end:].strip()
        if remaining:
            paragraphs = _split_paragraphs(remaining)
            segments.extend(paragraphs)

    return segments


def _split_paragraphs(text: str) -> list[str]:
    """
    按双换行将文本切分为段落。

    参数：
        text: 普通文本

    返回：
        段落列表（过滤空段落）
    """
    paragraphs = re.split(r"\n\s*\n", text)
    return [p.strip() for p in paragraphs if p.strip()]


def _is_code_block(text: str) -> bool:
    """判断文本是否为代码块（以 ``` 开头和结尾）"""
    stripped = text.strip()
    return stripped.startswith("```") and stripped.endswith("```")


def _split_code_block(code_block: str, chunk_size: int, overlap: int) -> list[str]:
    """
    超长代码块切分：优先在函数间空行处切分。

    参数：
        code_block: 完整代码块文本（含 ``` 标记）
        chunk_size: 目标块大小
        overlap: 重叠字符数

    返回：
        切分后的代码块片段列表
    """
    # 去掉首尾的 ``` 标记
    lines = code_block.split("\n")
    first_line = lines[0] if lines else "```"  # 保留语言标记如 ```python
    closing_line = "```"

    # 提取代码主体
    if len(lines) >= 2:
        body_lines = lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
    else:
        return [code_block]

    # 找到函数间空行的位置（适合切分的点）
    split_points = [0]  # 起始位置
    for i, line in enumerate(body_lines):
        # 空行、或以 def/class 开头的行，视为切分点
        if line.strip() == "" or re.match(r"^(def |class )", line.strip()):
            split_points.append(i)

    # 按切分点尝试组装块
    chunks = []
    current_lines = []
    current_len = 0

    for line in body_lines:
        line_len = len(line) + 1  # +1 for newline
        if current_len + line_len > chunk_size and current_lines:
            # 当前块已满，输出并开始新块
            chunk_code = "\n".join(current_lines)
            chunks.append(f"{first_line}\n{chunk_code}\n{closing_line}")

            # 重叠：保留最后几行作为上下文
            overlap_lines = []
            overlap_len = 0
            for prev_line in reversed(current_lines):
                if overlap_len + len(prev_line) + 1 > overlap:
                    break
                overlap_lines.insert(0, prev_line)
                overlap_len += len(prev_line) + 1
            current_lines = overlap_lines
            current_len = overlap_len

        current_lines.append(line)
        current_len += line_len

    # 剩余部分
    if current_lines:
        chunk_code = "\n".join(current_lines)
        chunks.append(f"{first_line}\n{chunk_code}\n{closing_line}")

    return chunks if chunks else [code_block]


def _sliding_window_split(text: str, chunk_size: int, overlap: int) -> list[str]:
    """
    超长文本滑动窗口切分。

    参数：
        text: 超长文本
        chunk_size: 目标块大小
        overlap: 重叠字符数

    返回：
        切分后的文本片段列表
    """
    chunks = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = start + chunk_size

        if end >= text_len:
            # 最后一块
            chunks.append(text[start:])
            break

        # 尽量在句号、换行处断开
        best_break = _find_break_point(text, start, end)
        chunks.append(text[start:best_break])

        # 下一块起始位置：当前断点 - 重叠
        start = max(start + 1, best_break - overlap)

    return chunks


def _find_break_point(text: str, start: int, end: int) -> int:
    """
    在 [start, end] 范围内找到最佳断句点。
    优先级：换行 > 句号 > 空格 > 强制截断。

    参数：
        text: 全文
        start: 搜索起始
        end: 搜索结束

    返回：
        最佳断点位置
    """
    # 在末尾附近（最后 20% 范围）寻找断点
    search_start = start + int((end - start) * 0.8)
    search_region = text[search_start:end]

    # 优先找换行
    last_newline = search_region.rfind("\n")
    if last_newline != -1:
        return search_start + last_newline + 1

    # 其次找句号（中英文）
    for sep in ["。", ".", "！", "!", "？", "?"]:
        last_sep = search_region.rfind(sep)
        if last_sep != -1:
            return search_start + last_sep + 1

    # 再找空格
    last_space = search_region.rfind(" ")
    if last_space != -1:
        return search_start + last_space + 1

    # 找不到就强制截断
    return end


def _merge_short_chunks(chunks: list[str], chunk_size: int) -> list[str]:
    """
    合并过短的相邻片段，避免产生大量碎片。
    片段小于 chunk_size 的 30% 时尝试和前一个合并。

    参数：
        chunks: 原始分块列表
        chunk_size: 目标块大小

    返回：
        合并后的分块列表
    """
    if not chunks:
        return []

    min_size = int(chunk_size * 0.1)
    merged = [chunks[0]]

    for chunk in chunks[1:]:
        if len(chunk) < min_size and len(merged[-1]) + len(chunk) + 2 <= chunk_size:
            # 合并到前一个块
            merged[-1] = merged[-1] + "\n\n" + chunk
        else:
            merged.append(chunk)

    return merged
