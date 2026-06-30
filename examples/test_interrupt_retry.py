"""兜底重试验证: 在"出字前的极早期"打断(可能不灵), 然后照前端逻辑每 1.2s 重发,
最多 8 次 → 验证一旦进入出字阶段 interrupt 必生效、轮被停下, 且会话仍可用。

    .venv\\Scripts\\python.exe examples\\test_interrupt_retry.py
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


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_retry_")
    async with httpx.AsyncClient(timeout=120) as c_stream, httpx.AsyncClient(timeout=30) as c_ctrl:
        r = await c_stream.post(f"{BASE}/api/ws/sessions",
                                json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手。"}})
        sid = r.json()["session"]["id"]
        print("session:", sid)

        chars = [0]
        done_evt = asyncio.Event()
        t0 = time.monotonic()
        done_at = [None]

        async def stream():
            async with c_stream.stream("POST", f"{BASE}/api/chat",
                                       json={"session_id": sid, "cwd": cwd, "message":
                                             "请写一篇不少于6000字的长文, 主题城市的四季, 详尽展开, 慢慢写。"}) as resp:
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        chars[0] += len(d["text"])
                    elif d.get("type") in ("done", "error"):
                        done_at[0] = time.monotonic() - t0
                        done_evt.set()
                        break

        task = asyncio.create_task(stream())
        await asyncio.sleep(1.0)             # 极早期: 大概率还没出字
        early_chars = chars[0]
        ti = time.monotonic()
        sends = 0
        # 镜像前端 stop(): 只要还没 done 就每 1.2s 发一次 interrupt, 最多 8 次
        for i in range(8):
            if done_evt.is_set():
                break
            await c_ctrl.post(f"{BASE}/api/session/interrupt", json={"session_id": sid})
            sends += 1
            try:
                await asyncio.wait_for(done_evt.wait(), timeout=1.2)
            except asyncio.TimeoutError:
                pass
        stopped = done_evt.is_set()
        lat = (t0 + done_at[0]) - ti if done_at[0] else None
        print(f"打断时已收 {early_chars} 字 | 发了 {sends} 次 interrupt | 停下={stopped} | "
              f"首次打断→停 {lat:.2f}s" if lat else f"打断时已收 {early_chars} 字 | 发了 {sends} 次 | 未停")
        if not stopped:
            task.cancel()

        # 会话仍可用
        r2 = ""
        async with c_stream.stream("POST", f"{BASE}/api/chat",
                                   json={"session_id": sid, "cwd": cwd, "message": "用三个字回答:你还在吗"}) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    d = json.loads(line[6:])
                    if d.get("type") == "text_delta":
                        r2 += d["text"]
                    elif d.get("type") in ("done", "error"):
                        break
        print("中断后再问:", r2[:30].replace("\n", " "))

        await c_ctrl.post(f"{BASE}/api/session/close", json={"session_id": sid})

        verdict = {
            "重试后该轮最终被停下": stopped,
            "停止发生在重试窗口内(<12s)": stopped and lat is not None and lat < 12,
            "中断后会话仍可用": bool(r2.strip()),
        }
        print("\n================ RETRY VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
