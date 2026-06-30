"""探针:斜杠命令(/context 等)在 Agent 层产出什么事件 + system subtype(决定 UI 该保留哪些)。"""
import asyncio
import sys

from cliagent.config import AgentConfig, MemorySpec, PermissionSpec
from cliagent.core.agent import Agent

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


async def main():
    cfg = AgentConfig(
        name="probe",
        permissions=PermissionSpec(permission_mode="bypassPermissions"),
        memory=MemorySpec(setting_sources=None),   # 加载全部(含技能)
    )
    agent = Agent(cfg)
    async with agent:
        for cmd in ["/context", "/usage"]:
            print(f"\n===== {cmd} =====")
            async for ev in agent.chat(cmd):
                n = type(ev).__name__
                sub = getattr(ev, "subtype", "")
                data = getattr(ev, "data", "")
                res = getattr(ev, "result", "")
                txt = getattr(ev, "text", "")
                summary = (str(sub) and f"subtype={sub} ") + (str(data)[:120] if data else "") + (str(res)[:120] if res else "") + (txt[:60] if txt else "")
                print(f"  {n:18} {summary}")


if __name__ == "__main__":
    asyncio.run(main())
