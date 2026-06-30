"""最小单 Agent 流式对话示例 (Phase 0)。

运行:
    .venv\\Scripts\\python.exe examples\\single_agent_chat.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import anyio

from cliagent import Agent, AgentConfig, Decision, Middleware


class AuditTools(Middleware):
    """观测 + 阻断: 记录每次工具调用, 禁止 Bash。"""

    async def on_tool_pre(self, ctx):
        print(f"  [audit] 工具调用: {ctx.tool_name} {ctx.tool_input}")
        if ctx.tool_name == "Bash":
            return Decision.block("示例策略: 禁止 Bash")
        return Decision.passthrough()

    async def on_turn_end(self, ctx):
        print("  [audit] 一轮结束")


async def main():
    cfg = AgentConfig(
        name="demo",
        system_prompt="You are a concise assistant. Answer in Chinese, one short paragraph.",
    )
    async with Agent(cfg, middleware=[AuditTools()]) as agent:
        print(f"(驱动二进制: {agent.cli_path})\n")
        async for ev in agent.chat("用一句话介绍 Claude Code 是什么。"):
            if ev.type == "text_delta":
                print(ev.text, end="", flush=True)
            elif ev.type == "turn_end":
                print(f"\n\n[完成] is_error={ev.is_error} cost_usd={ev.total_cost_usd}")


if __name__ == "__main__":
    anyio.run(main)
