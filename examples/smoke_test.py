"""Phase 0 冒烟 / 回归测试 —— 用 cliagent 库 API。

T1  Agent 流式 + system_prompt 覆盖 + on_turn_end 观测钩子
T2  on_tool_pre 中间件 fire + block 一个 Write
T3  控制面 set_permission_mode 从 chat() 消费循环内调用不死锁 (修复 #1)
T4  can_use_tool 弃权 → fail-closed 拒绝 (修复 #3)

运行:
    .venv\\Scripts\\python.exe examples\\smoke_test.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import anyio

from cliagent import (
    Agent,
    AgentConfig,
    Decision,
    MemorySpec,
    Middleware,
    PermissionSpec,
)

fired: list[tuple] = []
perm_seen: list[str] = []


class Observe(Middleware):
    async def on_turn_end(self, ctx):
        fired.append(("turn_end", None))


class BlockWrites(Middleware):
    async def on_tool_pre(self, ctx):
        fired.append(("pre", ctx.tool_name))
        if ctx.tool_name in ("Write", "Edit", "MultiEdit", "Bash"):
            return Decision.block("smoke: blocked by middleware")
        return Decision.passthrough()


class ObservePerm(Middleware):
    """只观测权限, 不 authorize → 应触发 fail-closed 拒绝。"""

    async def on_permission(self, ctx):
        perm_seen.append(ctx.tool_name)
        return Decision.passthrough()


def _rmdir(p: Path):
    try:
        p.rmdir()
    except OSError:
        pass


async def main():
    verdict = {}

    # ---- T1: 基本流式 + system_prompt + 观测钩子 ----
    cfg1 = AgentConfig(
        name="t1",
        system_prompt="You are a verification bot. Answer in exactly one short line.",
    )
    text, turn = [], None
    async with Agent(cfg1, middleware=[Observe()]) as agent:
        print(f"(cli_path = {agent.cli_path})")
        async for ev in agent.chat("Reply with exactly: OK"):
            if ev.type == "assistant_text":
                text.append(ev.text)
            elif ev.type == "turn_end":
                turn = ev
    verdict["T1 流式+认证 (turn_end 非错误)"] = bool(turn) and not turn.is_error
    verdict["T1 system_prompt 生效 (回 OK)"] = "OK" in "".join(text)
    verdict["T1 on_turn_end 观测钩子触发"] = any(e[0] == "turn_end" for e in fired)

    # ---- T2: on_tool_pre 中间件 fire + block ----
    wd = Path(__file__).parent / "_smoke"
    wd.mkdir(exist_ok=True)
    vfile = wd / "vtest.txt"
    if vfile.exists():
        vfile.unlink()
    cfg2 = AgentConfig(
        name="t2",
        system_prompt="You are a verification bot.",
        permissions=PermissionSpec(allowed_tools=["Write"], permission_mode="default"),
        memory=MemorySpec(claude_md_dir=wd),
        max_turns=5,
    )
    res2 = None
    async with Agent(cfg2, middleware=[BlockWrites()]) as agent:
        async for ev in agent.chat(
            "Use the Write tool to create a file named vtest.txt containing the text hi. "
            "If the write is blocked, reply with exactly: BLOCKED."
        ):
            if ev.type == "turn_end":
                res2 = ev
    verdict["T2 on_tool_pre 触发 (Write)"] = any(e == ("pre", "Write") for e in fired)
    verdict["T2 真的阻断 (文件未创建)"] = not vfile.exists()
    verdict["T2 一轮正常完成"] = bool(res2) and not res2.is_error
    if vfile.exists():
        vfile.unlink()
    _rmdir(wd)

    # ---- T3: 控制面调用从 chat() 循环内不死锁 (修复 #1) ----
    cfg3 = AgentConfig(
        name="t3",
        system_prompt="You are a verification bot. Answer in one short line.",
    )
    t3_done, switched = False, False
    async with Agent(cfg3) as agent:
        async for ev in agent.chat("Reply with exactly: OK"):
            if ev.type in ("text_delta", "assistant_text") and not switched:
                # 修复前: set_permission_mode 持 turn 锁 → 此处自锁死。现在不持锁。
                with anyio.move_on_after(15) as scope:
                    await agent.set_permission_mode("default")
                switched = not scope.cancel_called
            if ev.type == "turn_end":
                t3_done = True
    verdict["T3 控制面调用不死锁 (修复#1)"] = t3_done and switched

    # ---- T4: can_use_tool 弃权 → fail-closed 拒绝 (修复 #3) ----
    wd4 = Path(__file__).parent / "_smoke4"
    wd4.mkdir(exist_ok=True)
    vf4 = wd4 / "vt4.txt"
    if vf4.exists():
        vf4.unlink()
    cfg4 = AgentConfig(
        name="t4",
        system_prompt="You are a verification bot.",
        permissions=PermissionSpec(permission_mode="default"),
        memory=MemorySpec(claude_md_dir=wd4),
        max_turns=5,
    )
    async with Agent(cfg4, middleware=[ObservePerm()]) as agent:
        async for ev in agent.chat(
            "Use the Write tool to create a file named vt4.txt containing hi. "
            "If you are denied, reply with exactly: DENIED."
        ):
            pass
    verdict["T4 on_permission 触发"] = len(perm_seen) > 0
    verdict["T4 弃权→fail-closed (文件未创建)"] = not vf4.exists()
    if vf4.exists():
        vf4.unlink()
    _rmdir(wd4)

    print("\n================ SMOKE VERDICT ================")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("fired =", fired)
    print("perm_seen =", perm_seen)
    print("ALL_PASS =", all(verdict.values()))
    print("verdict_json =", json.dumps(verdict, ensure_ascii=False))


if __name__ == "__main__":
    anyio.run(main)
