"""斜杠命令端到端:证明 CLI 命令(/goal 等)是被 reclaude 引擎**真执行**, 而非当文本喂模型。

判别用确定性信号(不依赖模型发挥):
  ① /context           → 命令引擎产出 "Context Usage / Tokens" 表(执行才有)
  ② /zz-不存在命令      → 命令引擎回 "Unknown command"(有解析层才会拒)
  ③ GET /api/commands  → 清单含 "goal"(工作台把它当可执行命令暴露/转发)
注:/goal 是"提示扩展型"命令(把目标喂给模型), 输出由模型发挥, 不适合做子串断言;
   故第三条改查命令清单这一确定性信号。
需后端在 :8000(或传 base);默认强制鉴权,令牌经 _e2e.H 注入。
    .venv\\Scripts\\python.exe examples\\test_slash_commands.py
"""
import json
import sys
import tempfile

import httpx

from _e2e import H

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_slash_")
c = httpx.Client(base_url=BASE, timeout=180, headers=H)


def send(sid, msg):
    """发一条 → 返回 (合并文本 + turn_end.result) 的拼接, 供做包含判定。"""
    text, result = [], ""
    with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd, "message": msg}) as s:
        for line in s.iter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            t = d.get("type")
            if t == "text_delta":
                text.append(d.get("text", ""))
            elif t == "turn_end":
                result = d.get("result") or ""
            elif t in ("done", "error"):
                break
    return ("".join(text) + "\n" + result)


slot = c.post("/api/ws/sessions", json={
    "cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "slash"
}).json()["session"]
sid = slot["id"]

ctx = send(sid, "/context")
unknown = send(sid, "/zz-nonexistent-cmd-xyz")

# 第三条:确定性查清单(不发模型), 看 goal 是否被工作台暴露为可执行命令
cmd_payload = c.get("/api/commands").json()
cmd_names = [(x.get("name") if isinstance(x, dict) else x) for x in (cmd_payload.get("commands") or [])]
goal_listed = "goal" in cmd_names

verdict = {
    "/context 被执行(产出 Context/Tokens 用量)": ("Context Usage" in ctx) or ("Tokens" in ctx),
    "未知命令被命令引擎拒绝(证明有真解析层)": "Unknown command" in unknown,
    "/goal 在工作台命令清单(暴露并可转发执行)": goal_listed,
}
print(f"/context 头: {ctx.strip()[:80]!r}")
print(f"未知命令回: {unknown.strip()[:80]!r}")
print(f"命令清单 {len(cmd_names)} 条, 含 goal={goal_listed}")
print("\n================ SLASH VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
