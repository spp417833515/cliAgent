"""探针: 用我们自己的 cliagent.core.agent.Agent(非裸 SDK)做 mid-text interrupt。
目的: 定位 bug 在 Agent 封装层, 还是 Session/driver 层。"""
import asyncio
import sys
import time

from cliagent.config import AgentConfig
from cliagent.core.agent import Agent
from cliagent.events import TextDelta, TurnEnd

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


async def main():
    cfg = AgentConfig(name="probe", system_prompt="你是测试助手。", include_partial_messages=True)
    agent = Agent(cfg)
    await agent.connect()
    print("connected")

    chars = [0]
    first_at = [None]
    done_at = [None]
    first_evt = asyncio.Event()
    t0 = time.monotonic()

    async def consume():
        async for ev in agent.chat("请写一篇不少于5000字的长文, 主题城市的四季, 详尽展开, 慢慢写。"):
            if isinstance(ev, TextDelta):
                chars[0] += len(ev.text)
                if first_at[0] is None:
                    first_at[0] = time.monotonic() - t0
                    first_evt.set()
            if isinstance(ev, TurnEnd):
                done_at[0] = time.monotonic() - t0

    task = asyncio.create_task(consume())
    try:
        await asyncio.wait_for(first_evt.wait(), timeout=40)
    except asyncio.TimeoutError:
        print("没等到文本"); await agent.disconnect(); return
    await asyncio.sleep(1.5)
    before = chars[0]
    ti = time.monotonic()
    await agent.interrupt()
    print(f"首字 {first_at[0]:.2f}s | interrupt 前已收 {before} 字")

    try:
        await asyncio.wait_for(task, timeout=70)
        lat = (t0 + done_at[0]) - ti if done_at[0] else 99
        print(f"结束 @ {done_at[0]} | interrupt→结束 {lat:.2f}s | 之后又收 {chars[0]-before} 字")
        print("结论: Agent 层 mid-text interrupt", "有效" if lat < 8 else "无效")
    except asyncio.TimeoutError:
        print(f"70s 未结束 → Agent 层 interrupt 无效 | 期间共收 {chars[0]} 字")

    await agent.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
