"""团队编排是否可用(passthrough):workbench 会话能否用 Task 工具派生子代理并拿回结果。

我们的策略是"只封装 Claude Code" —— 原生子代理编排(Task 工具)应随 passthrough 直接可用,
无需我们另造编排层。本测确认这一点(需后端在 :8000)。
    .venv\\Scripts\\python.exe examples\\test_team.py
"""
import json
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_team_")
from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
c = httpx.Client(base_url=BASE, timeout=240, headers=H)

sid = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]["id"]

tools_seen = set()
text = []
with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd,
              "message": "用 Task 工具启动一个 general-purpose 子代理,让它计算 6 乘以 7,"
                         "把子代理返回的数字原样告诉我。只回那个数字。"}) as s:
    for line in s.iter_lines():
        if not line.startswith("data: "):
            continue
        d = json.loads(line[6:])
        if d.get("type") == "tool_call":
            tools_seen.add(d.get("name"))
        elif d.get("type") == "text_delta":
            text.append(d["text"])
        elif d.get("type") == "turn_end" and not "".join(text).strip():
            text.append(d.get("result") or "")
        elif d.get("type") in ("done", "error"):
            break
ans = "".join(text)

verdict = {
    "子代理编排工具被调用(Task/Agent,原生编排可用)": bool(tools_seen & {"Task", "Agent"}),
    "子代理算对并回传(42)": "42" in ans,
}
print(f"tools_seen={sorted(tools_seen)}\n回答={ans[:60]!r}")
print("\n================ TEAM(passthrough) VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
