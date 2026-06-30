"""输入框内联控件回归: 思考力度 effort(端到端,含 CLI 接受)+ 授权热切端点(需后端在 :8000)。

    .venv\\Scripts\\python.exe examples\\test_composer_controls.py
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
cwd = tempfile.mkdtemp(prefix="cliagent_cbar_")
from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
c = httpx.Client(base_url=BASE, timeout=120, headers=H)

# ① /api/tools 暴露 effort_levels
tools = c.get("/api/tools").json()
has_effort = "effort_levels" in tools and "xhigh" in (tools.get("effort_levels") or [])

# ② 建会话带 effort=xhigh → 落盘
r = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "effort": "xhigh", "system_prompt": "你是测试助手。"}, "title": "甲"}).json()
sid = r["session"]["id"]
effort_persisted = r["session"]["spec"].get("effort") == "xhigh"

# ③ 带 effort 的会话能正常聊(证明 reclaude CLI 接受 effort 选项,端到端不崩)
text = []
with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd, "message": "用一个字回答:好"}) as s:
    for line in s.iter_lines():
        if not line.startswith("data: "):
            continue
        d = json.loads(line[6:])
        if d.get("type") == "text_delta":
            text.append(d["text"])
        elif d.get("type") == "error":
            text.append("[ERR]" + str(d.get("message")))
            break
        elif d.get("type") == "done":
            break
joined = "".join(text)
chat_ok = bool(joined.strip()) and "[ERR]" not in joined

# ④ 授权热切端点:bypassPermissions → SoT 更新
pr = c.post("/api/session/permission", json={"session_id": sid, "cwd": cwd, "permission_mode": "bypassPermissions"})
perm_ok = pr.status_code == 200 and pr.json()["session"]["spec"].get("permission_mode") == "bypassPermissions"

# ⑤ 思考力度改 max(经 patch)→ 落盘
ep = c.patch(f"/api/ws/sessions/{sid}", json={"cwd": cwd, "spec": {"cwd": cwd, "effort": "max", "system_prompt": "你是测试助手。"}}).json()
effort_changed = ep["session"]["spec"].get("effort") == "max"

c.post("/api/session/close", json={"session_id": sid})

verdict = {
    "/api/tools 暴露 effort_levels": has_effort,
    "建会话 effort 落盘": effort_persisted,
    "带 effort 会话端到端可聊(CLI 接受)": chat_ok,
    "授权热切端点写 SoT(bypass)": perm_ok,
    "思考力度可改(max 落盘)": effort_changed,
}
print(f"chat 回:{joined[:20]!r} | perm code:{pr.status_code}")
print("\n================ COMPOSER CONTROLS VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
