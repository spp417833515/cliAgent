"""进程内自定义 MCP 工具工厂(逻辑层 · S4)。

工具实现是纯 async 函数(参数 dict 进 → {"content":[...]} 出,用 @tool 装饰),不读全局/不感知调用方
(逻辑层铁律:参数进→结果出)。本工厂用 SDK create_sdk_mcp_server 把工具列表组装成 type='sdk' 的
【进程内】server 配置(无 IPC,直接在本进程跑),业务层把它塞进 build_config 的 mcp_servers——
复用既有 mcp_servers 透传链 + client 对 type=='sdk' 的识别,零新管道。

用法(调用方):
    from cliagent.core.mcp_tools import build_inproc_mcp_server, tool

    @tool("ping", "回 pong", {})
    async def ping(args):
        return {"content": [{"type": "text", "text": "pong"}]}

    cfg = build_inproc_mcp_server("demo", [ping])   # → McpSdkServerConfig(type='sdk')
    # 业务层:spec.mcp_servers = {**spec.mcp_servers, "demo": cfg}
"""
from __future__ import annotations

from claude_agent_sdk import create_sdk_mcp_server, tool  # noqa: F401 — tool 重导出供调用方装饰工具


def build_inproc_mcp_server(name: str, tools: list, version: str = "1.0.0") -> dict:
    """工具列表 → type='sdk' 的 McpSdkServerConfig(可直接塞进 mcp_servers dict)。
    tools 为 @tool 装饰的纯 async 函数列表。"""
    return create_sdk_mcp_server(name=name, version=version, tools=tools)
