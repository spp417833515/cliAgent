"""工具解析端到端: tool_call + tool_result(带 content) 经 SSE 正确转发(需后端在 :8000)。

    .venv\\Scripts\\python.exe examples\\test_tools.py
"""
import asyncio
import json
import os
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_tool_")
    async with httpx.AsyncClient(timeout=180) as client:
        spec = {"cwd": cwd, "system_prompt": "你是测试助手, 极简回答。", "permission_mode": "bypassPermissions"}
        sid = (await client.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": spec})).json()["session"]["id"]
        print("session:", sid, "| cwd:", cwd)

        calls, results, thinking_deltas, text = [], [], 0, []
        async with client.stream(
            "POST", f"{BASE}/api/chat",
            json={"session_id": sid, "cwd": cwd, "message": "用 Write 工具在工作目录创建文件 probe.txt, 内容只写 HELLO。然后只回 done。"},
        ) as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: "):
                    continue
                d = json.loads(line[6:])
                t = d.get("type")
                if t == "tool_call":
                    calls.append({"id": d.get("id"), "name": d.get("name")})
                elif t == "tool_result":
                    results.append({"tool_use_id": d.get("tool_use_id"), "is_error": d.get("is_error"), "len": len(d.get("content") or "")})
                elif t == "thinking_delta":
                    thinking_deltas += 1
                elif t == "text_delta":
                    text.append(d["text"])
                elif t in ("done",):
                    break

        await client.post(f"{BASE}/api/session/close", json={"session_id": sid})

        print("tool_calls:", calls)
        print("tool_results:", results)
        print("thinking_delta 数:", thinking_deltas)
        print("text:", ("".join(text))[:60])

        wrote = any(c["name"] == "Write" for c in calls)
        got_result = any(r["len"] > 0 for r in results)
        # id 能对上(call.id 出现在某个 result.tool_use_id)
        ids = {c["id"] for c in calls if c["id"]}
        matched = any(r["tool_use_id"] in ids for r in results) if (ids and results) else False
        f = os.path.join(cwd, "probe.txt")
        file_ok = os.path.exists(f) and "HELLO" in open(f, encoding="utf-8", errors="ignore").read()

        verdict = {
            "有 Write 工具调用(tool_call)": wrote,
            "有工具结果且 content 非空(tool_result)": got_result,
            "call.id 与 result.tool_use_id 能对上": matched,
            "文件真被创建且含 HELLO": file_ok,
        }
        print("\n================ TOOLS VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
