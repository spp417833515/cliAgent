"""后端 SSE 测试: 新建会话 → 流式 + 多轮上下文 (需先启动服务在 :8000)。

    .venv\\Scripts\\python.exe examples\\test_serving.py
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


async def new_session(client, cwd, **spec):
    body = {"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手, 简短回答。", **spec}}
    r = await client.post(f"{BASE}/api/ws/sessions", json=body)
    r.raise_for_status()
    return r.json()["session"]["id"]


async def chat(client, sid, cwd, message):
    text, hooks, turn = [], [], None
    async with client.stream(
        "POST", f"{BASE}/api/chat", json={"session_id": sid, "cwd": cwd, "message": message}
    ) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            t = d.get("type")
            if t == "text_delta":
                text.append(d["text"])
            elif t == "hook":
                hooks.append(d)
            elif t == "turn_end":
                turn = d
            elif t == "error":
                turn = {"is_error": True, "result": d["message"]}
                break
            elif t == "done":
                break
    return {"text": "".join(text), "hooks": hooks, "turn": turn}


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_test_")
    async with httpx.AsyncClient(timeout=120) as client:
        print("health:", (await client.get(f"{BASE}/api/health")).json())
        sid = await new_session(client, cwd)
        print("session:", sid, "| cwd:", cwd)

        print("\n-- 轮1 --")
        r1 = await chat(client, sid, cwd, "请记住:我最喜欢的数字是 7。只回一句确认。")
        print("text:", r1["text"][:100], "| turn:", r1["turn"])

        print("\n-- 轮2 (考上下文记忆) --")
        r2 = await chat(client, sid, cwd, "我最喜欢的数字是几?只回那个数字。")
        print("text:", r2["text"][:100], "| turn:", r2["turn"])

        await client.post(f"{BASE}/api/session/close", json={"session_id": sid})

        verdict = {
            "轮1 流式有文本": bool(r1["text"].strip()),
            "轮1 turn_end 非错误": bool(r1["turn"]) and not r1["turn"].get("is_error"),
            "轮2 流式有文本": bool(r2["text"].strip()),
            "轮2 记住了上下文 (含 7)": "7" in r2["text"],
        }
        print("\n================ SERVING VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
