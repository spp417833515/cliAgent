"""最小 stdio MCP 测试服(FastMCP):一个 echo 工具。供 e2e 真测 MCP 状态/启停/重连。
reclaude 会把它当作一个外部 MCP 服务连接。"""
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("echo-test")


@mcp.tool()
def echo(text: str) -> str:
    """Echo back the given text."""
    return text


if __name__ == "__main__":
    mcp.run()   # 默认 stdio 传输
