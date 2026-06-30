"""会话生命周期端到端(新会话层, 需服务在 :8000)。

验证: ws 建会话 → 聊一轮 → 其记忆出现在 /api/recent(Claude 互通) → 重配不 brick →
       关活子进程后会话仍持久 → 重拉列表/回放仍在 → 续聊仍记得上下文。
  .venv\\Scripts\\python.exe examples\\test_sessions.py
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


async def chat(client, slot_id, cwd, message):
    text, turn = [], None
    async with client.stream(
        "POST", f"{BASE}/api/chat", json={"session_id": slot_id, "cwd": cwd, "message": message}
    ) as r:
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
    cwd = tempfile.mkdtemp(prefix="cliagent_sess_")
    async with httpx.AsyncClient(timeout=180) as client:
        print("health:", (await client.get(f"{BASE}/api/health")).json())

        # 1) 校验目录 + ws 建会话(slot id = ws_…, 预生成空白记忆)
        v = (await client.get(f"{BASE}/api/workspace/validate", params={"path": cwd})).json()
        new = (await client.post(
            f"{BASE}/api/ws/sessions",
            json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手, 简短回答。"}},
        )).json()
        slot, mem = new["session"]["id"], new["session"]["memory"]
        print("new slot:", slot, "| memory:", mem[:8], "| cwd:", new["cwd"])

        # 2) 聊一轮(埋记忆点)
        r1 = await chat(client, slot, cwd, "请记住:暗号是 蓝色河马 42。只回一句确认。")
        print("轮1:", r1["text"][:80], "| err:", r1["turn"] and r1["turn"].get("is_error"))

        # 3) 重配(PATCH spec)不应 brick, 且历史保留
        await client.patch(
            f"{BASE}/api/ws/sessions/{slot}",
            json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是测试助手, 极简回答。"}},
        )
        rcfg = await chat(client, slot, cwd, "重配后:暗号的数字是几?只回那个数字。")
        reconfig_ok = bool(rcfg["turn"]) and not rcfg["turn"].get("is_error")
        reconfig_remembers = "42" in rcfg["text"]
        print("重配后:", rcfg["text"][:50], "| ok:", reconfig_ok)

        # 4) 该会话的记忆(transcript)应出现在 /api/recent(与原生 Claude 互通)
        tasks = (await client.get(f"{BASE}/api/recent", params={"directory": cwd})).json()["tasks"]
        in_recent = any(t["session_id"] == mem for t in tasks)
        print("记忆在 recent:", in_recent)

        # 5) 关活子进程(回主页)→ 会话仍持久(workbench 还在)
        await client.post(f"{BASE}/api/session/close", json={"session_id": slot})
        listed = (await client.get(f"{BASE}/api/ws/sessions", params={"directory": cwd})).json()["sessions"]
        still_there = any(s["id"] == slot for s in listed)

        # 6) 回放历史 + 续聊仍记得(关后 get 会懒重建续接)
        msgs = (await client.get(f"{BASE}/api/ws/sessions/{slot}/messages", params={"directory": cwd})).json()["messages"]
        flat = " ".join(b.get("text", "") for m in msgs for b in m["blocks"])
        r2 = await chat(client, slot, cwd, "暗号的数字是几?只回那个数字。")
        print("回放消息数:", len(msgs), "| 续聊:", r2["text"][:40])

        verdict = {
            "目录校验通过": v.get("ok") is True,
            "建会话拿到 slot id(ws_)": isinstance(slot, str) and slot.startswith("ws_"),
            "轮1 非错误": bool(r1["turn"]) and not r1["turn"].get("is_error"),
            "重配不 brick": reconfig_ok,
            "重配后仍记得(含 42)": reconfig_remembers,
            "记忆出现在 /api/recent(互通)": in_recent,
            "关活子进程后会话仍持久": still_there,
            "历史回放含轮1内容": ("蓝色河马" in flat) or ("42" in flat),
            "关后续聊仍记得(含 42)": "42" in r2["text"],
        }
        print("\n================ SESSIONS VERDICT ================")
        for k, val in verdict.items():
            print(f"  {'PASS' if val else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
