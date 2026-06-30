"""交互式逐工具批准: default 模式弹批准请求, 允许→工具执行 / 拒绝→被挡; bypass 不弹(需后端在 :8000)。

测试脚本充当"用户":流里看到 permission_request 就并发回 allow/deny 决策。
    .venv\\Scripts\\python.exe examples\\test_permission_interactive.py
"""
import asyncio
import json
import os
import sys
import tempfile

import httpx

from _e2e import H  # 带令牌请求头(默认强制鉴权)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def run_turn(c, ctrl, sid, cwd, msg, decision):
    """跑一轮;每遇 permission_request 就回 decision。返回是否见到过批准请求。"""
    saw = False
    async with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd, "message": msg}) as s:
        async for line in s.aiter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if d.get("type") == "permission_request":
                saw = True
                await ctrl.post("/api/session/permission-decision",
                                json={"session_id": sid, "request_id": d["request_id"], "decision": decision})
            elif d.get("type") in ("done", "error"):
                break
    return saw


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_perm_")
    async with httpx.AsyncClient(base_url=BASE, timeout=120, headers=H) as c, httpx.AsyncClient(base_url=BASE, timeout=30, headers=H) as ctrl:
        # default 模式(不设 permission_mode)
        sid = (await c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "你是助手"}})).json()["session"]["id"]

        saw_allow = await run_turn(c, ctrl, sid, cwd, f"用 Write 工具在 {cwd} 建 ok.txt 内容 HI,然后回 done", "allow")
        allow_ok = saw_allow and os.path.exists(os.path.join(cwd, "ok.txt"))

        saw_deny = await run_turn(c, ctrl, sid, cwd, f"用 Write 工具在 {cwd} 建 no.txt 内容 X,然后回 done", "deny")
        deny_ok = saw_deny and not os.path.exists(os.path.join(cwd, "no.txt"))

        # bypass 模式:不该弹批准
        sid2 = (await c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}})).json()["session"]["id"]
        saw_bypass = await run_turn(c, ctrl, sid2, cwd, f"用 Write 工具在 {cwd} 建 by.txt 内容 Y,然后回 done", "allow")
        bypass_ok = (not saw_bypass) and os.path.exists(os.path.join(cwd, "by.txt"))

        await ctrl.post("/api/session/close", json={"session_id": sid})
        await ctrl.post("/api/session/close", json={"session_id": sid2})

        verdict = {
            "default 弹批准 + 允许→工具执行": allow_ok,
            "default 拒绝→工具被挡": deny_ok,
            "bypass 不弹批准、直接执行": bypass_ok,
        }
        print(f"saw: allow={saw_allow} deny={saw_deny} bypass={saw_bypass}")
        print("\n================ INTERACTIVE PERMISSION VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
