"""P0-3/P0-4 回归: 客户端断开 SSE → 后端真正打断当前轮(不是假停止),会话仍可用(需后端在 :8000)。

判据: A 轮长任务,出字后断开;紧接 B 轮短任务。若后端在断连时打断了 A,B 会很快返回;
      若 A 仍在后台跑(假停止),B 会被 driver 排在 A 之后、要等 A 整篇跑完才轮到。
    .venv\\Scripts\\python.exe examples\\test_stop_disconnect.py
"""
import asyncio
import json
import sys
import tempfile
import time

import httpx

from _e2e import H   # 带令牌请求头(默认强制鉴权下,改动型 /api 必须带)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_disc_")
    async with httpx.AsyncClient(timeout=120, headers=H) as c:
        r = (await c.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手。"}})).json()
        sid = r["session"]["id"]
        print("session:", sid)

        # A 轮:长任务,出字后立即断开(离开 stream 上下文 = 断连)
        got_text = False
        async with c.stream("POST", f"{BASE}/api/chat", json={
            "session_id": sid, "cwd": cwd,
            "message": "请写一篇不少于5000字的长文, 主题城市的四季, 详尽展开, 慢慢写。",
        }) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        got_text = True
                        break          # 出字了 → 断开(后端应据此打断 A)
        # 上下文已退出 → 连接关闭

        # B 轮:短任务,计时。若 A 已被停,B 应很快;若 A 还在跑,B 要等 A 整篇。
        tb0 = time.monotonic()
        btext = []
        async with c.stream("POST", f"{BASE}/api/chat", json={
            "session_id": sid, "cwd": cwd, "message": "用三个字回答:你好吗",
        }) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        btext.append(d["text"])
                    elif d.get("type") in ("done", "error"):
                        break
        b_elapsed = time.monotonic() - tb0
        print(f"A 出字={got_text} | B 用时={b_elapsed:.1f}s | B 回:{''.join(btext)[:20]!r}")

        await c.post(f"{BASE}/api/session/close", json={"session_id": sid})

        verdict = {
            "A 轮确实出字后断连": got_text,
            "断连后 B 很快返回(<20s, 证明 A 被真停而非排队)": b_elapsed < 20,
            "会话仍可用(B 有回复)": bool("".join(btext).strip()),
        }
        print("\n================ DISCONNECT-STOP VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
