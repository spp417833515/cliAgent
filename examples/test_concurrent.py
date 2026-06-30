"""并发探针:两个会话同时在途, 互不干扰、各记各的上下文(需后端在 :8000)。

    .venv\\Scripts\\python.exe examples\\test_concurrent.py
"""
import asyncio
import json
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def new_session(client, cwd):
    r = await client.post(f"{BASE}/api/ws/sessions",
                          json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手, 极简回答。"}})
    r.raise_for_status()
    return r.json()["session"]["id"]


async def chat(client, sid, cwd, message):
    text, turn = [], None
    async with client.stream("POST", f"{BASE}/api/chat", json={"session_id": sid, "cwd": cwd, "message": message}) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            t = d.get("type")
            if t == "text_delta":
                text.append(d["text"])
            elif t == "turn_end":
                turn = d
            elif t == "error":
                turn = {"is_error": True, "result": d["message"]}
                break
            elif t == "done":
                break
    return {"text": "".join(text), "turn": turn}


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_conc_")
    async with httpx.AsyncClient(timeout=180) as client:
        a = await new_session(client, cwd)
        b = await new_session(client, cwd)
        print("A:", a, "\nB:", b)

        # 两会话各埋一个不同暗号(并发)
        ra, rb = await asyncio.gather(
            chat(client, a, cwd, "记住:我的暗号是 红苹果。只回一句确认。"),
            chat(client, b, cwd, "记住:我的暗号是 绿乌龟。只回一句确认。"),
        )
        print("A 轮1:", ra["text"][:40], "| err:", ra["turn"] and ra["turn"].get("is_error"))
        print("B 轮1:", rb["text"][:40], "| err:", rb["turn"] and rb["turn"].get("is_error"))

        # 并发追问:各自该只记得自己的暗号
        qa, qb = await asyncio.gather(
            chat(client, a, cwd, "我的暗号是什么?只回那三个字。"),
            chat(client, b, cwd, "我的暗号是什么?只回那三个字。"),
        )
        print("A 轮2:", qa["text"][:40])
        print("B 轮2:", qb["text"][:40])

        for sid in (a, b):
            await client.post(f"{BASE}/api/session/close", json={"session_id": sid})

        verdict = {
            "两会话轮1都非错误": all(x["turn"] and not x["turn"].get("is_error") for x in (ra, rb)),
            "A 只记得红苹果(不串到绿乌龟)": ("红苹果" in qa["text"]) and ("绿乌龟" not in qa["text"]),
            "B 只记得绿乌龟(不串到红苹果)": ("绿乌龟" in qb["text"]) and ("红苹果" not in qb["text"]),
        }
        print("\n================ CONCURRENT VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
