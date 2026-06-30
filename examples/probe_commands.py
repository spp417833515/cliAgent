"""探针:reclaude 暴露的命令清单 + 命令结构 + /compact 经 query 是否真压缩。"""
import sys

import anyio
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

from cliagent.cli_resolve import resolve_cli_path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _text(msg):
    return " ".join(getattr(b, "text", "") for b in (getattr(msg, "content", []) or []) if getattr(b, "text", None))


async def drain(c):
    kinds, txt, sysm = [], [], []
    async for m in c.receive_response():
        n = type(m).__name__
        kinds.append(n)
        if n == "AssistantMessage":
            txt.append(_text(m))
        if n == "SystemMessage":
            sysm.append({"subtype": getattr(m, "subtype", None), "keys": list((getattr(m, "data", {}) or {}).keys())})
    return kinds, " ".join(txt), sysm


async def main():
    opts = ClaudeAgentOptions(cli_path=resolve_cli_path(), include_partial_messages=False)
    async with ClaudeSDKClient(options=opts) as c:
        info = await c.get_server_info() or {}
        print("== server_info keys ==", list(info.keys()))
        cmds = info.get("commands") or info.get("slash_commands") or []
        print("== 命令数量 ==", len(cmds))
        names = [(x.get("name") if isinstance(x, dict) else str(x)) for x in cmds]
        print("== 全部命令名 ==")
        print(names)
        # 打印前几条完整结构, 看字段(判断 prompt 类 / local 类)
        print("== 前 5 条完整结构 ==")
        for x in cmds[:5]:
            print(" ", x)
        # 看 compact 那条的结构
        for x in cmds:
            if isinstance(x, dict) and x.get("name") in ("compact", "/compact"):
                print("== compact 命令结构 ==", x)

        print("\n-- warmup, 制造上下文 --")
        await c.query("用三个字回答:你好吗")
        _, t, _ = await drain(c)
        print("reply:", t[:40])

        print("\n-- 发 /compact, 看是真压缩还是被当文本 --")
        await c.query("/compact")
        k, t, s = await drain(c)
        print("after /compact kinds:", k)
        print("  assistant text:", t[:200])
        print("  system msgs:", s)


if __name__ == "__main__":
    anyio.run(main)
