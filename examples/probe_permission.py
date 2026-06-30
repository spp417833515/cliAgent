"""探针:on_permission 中间件在 default 模式是否被调 + authorize 后工具是否真跑(设计交互式批准用)。"""
import asyncio
import os
import sys
import tempfile

from cliagent.config import AgentConfig, MemorySpec, PermissionSpec
from cliagent.core.agent import Agent
from cliagent.middleware.base import Decision, Middleware

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


class Approver(Middleware):
    def __init__(self):
        self.calls = []

    async def on_permission(self, ctx):
        self.calls.append((ctx.tool_name, str(ctx.tool_input)[:50]))
        print(f"  ON_PERMISSION -> {ctx.tool_name} {str(ctx.tool_input)[:50]}")
        return Decision.authorize()


async def trial(mode):
    cwd = tempfile.mkdtemp(prefix=f"perm_{mode}_")
    ap = Approver()
    agent = Agent(
        AgentConfig(name="t", permissions=PermissionSpec(permission_mode=mode), memory=MemorySpec(claude_md_dir=cwd)),
        middleware=[ap],
    )
    fname = os.path.join(cwd, "b.txt")
    async with agent:
        async for _ in agent.chat(f"用 Write 工具在 {cwd} 建 b.txt 内容 HI,然后回 done"):
            pass
    print(f"[{mode}] on_permission 调用次数={len(ap.calls)} | 文件建成={os.path.exists(fname)}")


async def main():
    for mode in ["default", "bypassPermissions"]:
        print(f"===== permission_mode={mode} =====")
        await trial(mode)


if __name__ == "__main__":
    asyncio.run(main())
