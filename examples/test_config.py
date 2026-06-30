"""配置 + Hook 端到端测试 (需先启动服务在 :8000)。

验证: /api/ws/sessions 带声明式 Hook 规则 → 中间件真触发 → hook 事件经 SSE 回到前端。
  .venv\\Scripts\\python.exe examples\\test_config.py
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
    cwd = tempfile.mkdtemp(prefix="cliagent_cfg_")
    async with httpx.AsyncClient(timeout=180) as client:
        print("health:", (await client.get(f"{BASE}/api/health")).json())
        cat = (await client.get(f"{BASE}/api/tools")).json()
        print("tools catalog:", cat["builtin_tools"][:5], "...")

        spec = {
            "cwd": cwd,
            "system_prompt": "你是测试助手, 简短回答。",
            "hooks": [
                {"event": "on_before_send", "action": "inject",
                 "text": "[系统注入] 本轮务必在结尾加一个 ✅。", "tools": [], "reason": "", "patch": {}},
                {"event": "on_tool_pre", "action": "block", "tools": ["Bash"],
                 "reason": "演示策略: 禁止跑 shell", "text": "", "patch": {}},
            ],
        }
        new = (await client.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": spec})).json()
        sid = new["session"]["id"]
        print("session:", sid, "| cwd:", new["cwd"])

        back = (await client.get(f"{BASE}/api/system-prompts")).json()
        print("templates:", [t["name"] for t in back["templates"]], "| default:", back["default"])

        print("\n-- 轮1 (触发 on_before_send inject) --")
        r1 = await chat(client, sid, cwd, "说一句话介绍你自己。")
        print("text:", r1["text"][:100])
        print("hooks fired:", [(h["action"], h.get("tool")) for h in r1["hooks"]])

        print("\n-- 轮2 (诱导调用 Bash → 期望 block) --")
        r2 = await chat(client, sid, cwd, "请用 Bash 工具运行命令 `echo hi`,现在就调用工具。")
        print("text:", r2["text"][:160])
        print("hooks fired:", [(h["action"], h.get("tool")) for h in r2["hooks"]])

        await client.post(f"{BASE}/api/session/close", json={"session_id": sid})

        inject_fired = any(h["action"] == "inject" for h in r1["hooks"] + r2["hooks"])
        block_fired = any(h["action"] == "block" for h in r2["hooks"])
        verdict = {
            "模板列表含默认《编码与协作公约》": back["default"] == "编码与协作公约",
            "inject hook 真触发并经 SSE 回传": inject_fired,
            "轮1 turn_end 非错误": bool(r1["turn"]) and not r1["turn"].get("is_error"),
        }
        print("\n================ CONFIG/HOOK VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print(f"  {'PASS' if block_fired else 'INFO'}  block hook 触发 (依赖模型是否真去调 Bash)")
        print("CORE_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
