"""工作台会话层端到端: 持久化 + 一对话一记忆 + 互斥锁 + reconfigure 保历史(需后端在 :8000)。

    .venv\\Scripts\\python.exe examples\\test_workbench.py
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
    text = []
    async with client.stream("POST", f"{BASE}/api/chat",
                             json={"session_id": slot_id, "cwd": cwd, "message": message}) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if d.get("type") == "text_delta":
                text.append(d["text"])
            elif d.get("type") in ("done", "error"):
                break
    return "".join(text)


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_wb_")
    async with httpx.AsyncClient(timeout=120) as c:
        print("health:", (await c.get(f"{BASE}/api/health")).json()["ok"], "| cwd:", cwd)

        # 1) 建会话 → 持久化, memory 预生成, spec 落盘
        spec = {"cwd": cwd, "system_prompt": "你是测试助手, 简短回答。"}
        r = (await c.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": spec, "title": "会话甲"})).json()
        slot1, mem1 = r["session"]["id"], r["session"]["memory"]
        lst = (await c.get(f"{BASE}/api/ws/sessions", params={"directory": cwd})).json()
        created_ok = (len(lst["sessions"]) == 1 and lst["sessions"][0]["id"] == slot1
                      and lst["sessions"][0]["memory"] == mem1
                      and lst["sessions"][0]["spec"]["system_prompt"].startswith("你是测试助手"))
        print(f"1) 建会话: slot={slot1[:14]}… memory={mem1[:8]}… 持久={created_ok}")

        # 2) 首条消息落地 transcript=memory; 上下文记得
        await chat(c, slot1, cwd, "请记住:我最喜欢的数字是 7。只回一句确认。")
        a2 = await chat(c, slot1, cwd, "我最喜欢的数字是几?只回那个数字。")
        ctx_ok = "7" in a2
        # transcript 落地到 memory uuid(经 store 回放可见)
        msgs = (await c.get(f"{BASE}/api/ws/sessions/{slot1}/messages", params={"directory": cwd})).json()["messages"]
        landed = len(msgs) > 0
        print(f"2) 首条落地 transcript={landed} | 轮2 记得7={ctx_ok}(回:{a2[:20]!r})")

        # 3) reconfigure 改系统提示 → 历史保留 + 新提示生效
        spec2 = {"cwd": cwd, "system_prompt": "重要:无论问什么, 你的每条回复都必须以 ★ 结尾。"}
        await c.patch(f"{BASE}/api/ws/sessions/{slot1}", json={"cwd": cwd, "spec": spec2})
        a3 = await chat(c, slot1, cwd, "我最喜欢的数字是几?")
        hist_kept = "7" in a3
        newsp_ok = "★" in a3
        print(f"3) reconfigure: 历史保留(含7)={hist_kept} 新系统提示生效(★)={newsp_ok}(回:{a3[:30]!r})")

        # 4) 互斥锁: 第二个会话不能绑 slot1 的记忆
        r2 = (await c.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": spec, "title": "会话乙"})).json()
        slot2, mem2 = r2["session"]["id"], r2["session"]["memory"]
        await chat(c, slot2, cwd, "你好, 记住我叫小明。")  # 让 slot2 落地自己的 transcript
        busy = await c.post(f"{BASE}/api/ws/sessions/{slot2}/memory", json={"cwd": cwd, "memory": mem1})
        lock_ok = busy.status_code == 409
        print(f"4) 互斥: slot2 绑 slot1 记忆 → {busy.status_code}(期望409)={lock_ok}")

        # 5) 释放后可绑: 建 slot3, 删 slot2(释放 mem2), slot3 绑 mem2 → 回放到小明
        r3 = (await c.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": spec, "title": "会话丙"})).json()
        slot3 = r3["session"]["id"]
        await c.delete(f"{BASE}/api/ws/sessions/{slot2}", params={"directory": cwd})   # 释放 mem2
        bind = await c.post(f"{BASE}/api/ws/sessions/{slot3}/memory", json={"cwd": cwd, "memory": mem2})
        rebind_ok = bind.status_code == 200 and len(bind.json().get("messages", [])) > 0
        # slot3 现在续 mem2 的上下文 → 记得小明
        a5 = await chat(c, slot3, cwd, "我叫什么名字?只回名字。")
        resumed_ctx = "小明" in a5
        print(f"5) 释放后改绑: {bind.status_code} 回放非空+续聊记得小明={rebind_ok and resumed_ctx}(回:{a5[:16]!r})")

        # 6) 持久: 重新拉列表, 会话还在; 删 slot1 后剩余
        before = {s["id"] for s in (await c.get(f"{BASE}/api/ws/sessions", params={"directory": cwd})).json()["sessions"]}
        persist_ok = slot1 in before and slot3 in before and slot2 not in before
        await c.delete(f"{BASE}/api/ws/sessions/{slot1}", params={"directory": cwd})
        after = {s["id"] for s in (await c.get(f"{BASE}/api/ws/sessions", params={"directory": cwd})).json()["sessions"]}
        del_ok = slot1 not in after and slot3 in after
        print(f"6) 持久={persist_ok} 删会话保留其它={del_ok}")

        verdict = {
            "建会话持久化(spec+memory)": created_ok,
            "一会话一记忆·首条落地·上下文": landed and ctx_ok,
            "reconfigure 历史保留": hist_kept,
            "reconfigure 新系统提示生效": newsp_ok,
            "互斥锁(同记忆 409)": lock_ok,
            "释放后改绑+续聊": rebind_ok and resumed_ctx,
            "列表持久 + 删会话不连累其它": persist_ok and del_ok,
        }
        print("\n================ WORKBENCH VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
