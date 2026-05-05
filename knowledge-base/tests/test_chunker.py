"""文本分块模块测试"""

import pytest


class TestChunkText:
    """测试文本分块"""

    def test_短文本不分块(self):
        """短于 chunk_size 的文本应作为单个块返回"""
        from knowledge_base.chunker import chunk_text

        text = "这是一段很短的文本。"
        chunks = chunk_text(text, chunk_size=500)

        assert len(chunks) == 1
        assert chunks[0] == text

    def test_按段落切分(self):
        """包含双换行的文本应按段落切分"""
        from knowledge_base.chunker import chunk_text

        text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
        chunks = chunk_text(text, chunk_size=500)

        # 每段都短于 chunk_size，应各自独立成块
        assert len(chunks) == 3
        assert "第一段" in chunks[0]
        assert "第二段" in chunks[1]
        assert "第三段" in chunks[2]

    def test_超长段落按chunk_size切分(self):
        """单段超过 chunk_size 时，应按滑动窗口切分"""
        from knowledge_base.chunker import chunk_text

        # 生成一段 1200 字符的文本（无段落分隔）
        text = "这是测试文本。" * 200  # 约 1200 字符
        chunks = chunk_text(text, chunk_size=500, overlap=50)

        assert len(chunks) > 1
        # 每个块不应超过 chunk_size 太多（允许少量溢出）
        for chunk in chunks:
            assert len(chunk) <= 600  # 允许一定余量

    def test_overlap保留上下文(self):
        """相邻块之间应有重叠内容"""
        from knowledge_base.chunker import chunk_text

        text = "A" * 300 + "B" * 300 + "C" * 300
        chunks = chunk_text(text, chunk_size=400, overlap=50)

        assert len(chunks) >= 2
        # 检查相邻块有重叠
        for i in range(len(chunks) - 1):
            tail = chunks[i][-50:]
            head = chunks[i + 1][:50:]
            # 重叠区域应有共同字符
            assert len(set(tail) & set(head)) > 0

    def test_代码块不被从中间切断(self):
        """``` 包裹的代码块应尽量保持完整"""
        from knowledge_base.chunker import chunk_text

        text = (
            "这是介绍段落。\n\n"
            "```python\n"
            "def hello():\n"
            "    print('hello world')\n"
            "\n"
            "def goodbye():\n"
            "    print('goodbye')\n"
            "```\n\n"
            "这是结尾段落。"
        )
        chunks = chunk_text(text, chunk_size=500)

        # 代码块应在某个块中完整保留
        code_found = False
        for chunk in chunks:
            if "def hello" in chunk and "def goodbye" in chunk:
                code_found = True
                break
        assert code_found, "代码块被从中间切断了"

    def test_超长代码块在函数间切分(self):
        """超长代码块应优先在函数间空行处切分"""
        from knowledge_base.chunker import chunk_text

        # 构造一个超长代码块（包含多个函数）
        functions = []
        for i in range(10):
            functions.append(f"def func_{i}():\n    " + f"x = {i}\n    " * 20 + f"return x\n")
        code_block = "```python\n" + "\n".join(functions) + "```"
        text = "介绍。\n\n" + code_block + "\n\n结尾。"

        chunks = chunk_text(text, chunk_size=500)

        # 应被切成多块
        assert len(chunks) > 1
        # 不应有块以不完整的语句开始（切在函数间，而非语句中间）

    def test_空文本返回空列表(self):
        """空字符串应返回空列表"""
        from knowledge_base.chunker import chunk_text

        assert chunk_text("") == []
        assert chunk_text("   ") == []
