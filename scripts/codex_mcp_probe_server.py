"""本地只读 MCP 探针服务器。

用途：
1. 验证 Codex CLI 是否能够真实完成一次最简单的本地 MCP 工具调用。
2. 该探针不访问文件系统、不访问网络、不修改仓库内容，只返回固定字符串。
"""

from __future__ import annotations

import sys

from fastmcp import FastMCP


# 这里故意只暴露一个最简单的只读工具，用来排除 CodeBrain 自身实现的干扰。
probe_server = FastMCP("CodexProbe")


@probe_server.tool
async def ping() -> str:
    """返回固定字符串，作为只读活体探针。"""

    return "pong"


def main() -> int:
    """启动 stdio MCP 服务，并在异常时输出中文错误。"""

    try:
        print("[probe-server] 启动本地只读 MCP 探针...", file=sys.stderr)
        probe_server.run(transport="stdio")
        return 0
    except Exception as exc:  # pragma: no cover - 仅用于进程级兜底
        print(f"[probe-server] 启动失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
