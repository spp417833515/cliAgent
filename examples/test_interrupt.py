"""中断测试(HTTP): 文本流式中调用 /api/session/interrupt → 该轮立即停, 会话仍可用。

    .venv\\Scripts\\python.exe examples\\test_interrupt.py
"""
import asyncio
import json
import sys
import tempfile
import time

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def new_session(client, cwd):
    r = await client.post(f"{BASE}/api/ws/sessions",
                          json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手。"}})
    r.raise_for_status()
    return r.json()["session"]["id"]


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_int_")
    # 两个独立 client: 一个跑流, 一个发 interrupt(避免共享连接干扰)
    async with httpx.AsyncClient(timeout=120) as c_stream, httpx.AsyncClient(timeout=30) as c_ctrl:
        print("health:", (await c_stream.get(f"{BASE}/api/health")).json())
        sid = await new_session(c_stream, cwd)
        print("session:", sid)

        chars = [0]
        first_evt = asyncio.Event()
        done_evt = asyncio.Event()
        t0 = time.monotonic()
        done_at = [None]

        async def stream():
            async with c_stream.stream("POST", f"{BASE}/api/chat",
                                       json={"session_id": sid, "cwd": cwd, "message":
                                             "请写一篇不少于5000字的长文, 主题城市的四季, 详尽展开, 慢慢写。"}) as r:
                async for line in r.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        chars[0] += len(d["text"])
                        if not first_evt.is_set():
                            first_evt.set()
                    elif d.get("type") in ("done", "error"):
                        done_at[0] = time.monotonic() - t0
                        done_evt.set()
                        break

        task = asyncio.create_task(stream())
        await asyncio.wait_for(first_evt.wait(), timeout=40)   # 等真出字
        await asyncio.sleep(1.0)
        before = chars[0]
        ti = time.monotonic()
        ir = await c_ctrl.post(f"{BASE}/api/session/interrupt", json={"session_id": sid})
        print(f"interrupt 前已收 {before} 字 | resp {ir.json()}")

        try:
            await asyncio.wait_for(done_evt.wait(), timeout=15)
            stop_lat = (t0 + done_at[0]) - ti
            print(f"该轮结束 @ {done_at[0]:.2f}s | interrupt→结束 {stop_lat:.2f}s | 之后又收 {chars[0]-before} 字")
            stopped_fast = stop_lat < 8
        except asyncio.TimeoutError:
            print("15s 仍未结束 → interrupt 无效")
            stopped_fast = False
            task.cancel()

        # 会话没被 brick: 还能再答
        r2txt = ""
        async with c_stream.stream("POST", f"{BASE}/api/chat",
                                   json={"session_id": sid, "cwd": cwd, "message": "用三个字回答:你还在吗"}) as r:
            async for line in r.aiter_lines():
                if line.startswith("data: "):
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        r2txt += d["text"]
                    elif d.get("type") in ("done", "error"):
                        break
        print("中断后再问:", r2txt[:40].replace("\n", " "))

        await c_ctrl.post(f"{BASE}/api/session/close", json={"session_id": sid})

        verdict = {
            "interrupt 时正在出字": before > 0,
            "interrupt 后该轮迅速结束(<8s)": stopped_fast,
            "中断后会话仍可用": bool(r2txt.strip()),
        }
        print("\n================ INTERRUPT VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
