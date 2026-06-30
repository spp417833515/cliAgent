"""文件检查点/回退端到端: 经 serving 改文件 → 用该轮检查点回退 → 文件复原(需后端在 :8000)。

链路: /api/chat 流里捕获 type=checkpoint 的 user_message_id(该轮"改动前"快照)
      → /api/session/rewind 回退 → 磁盘文件回到改前内容。
    .venv\\Scripts\\python.exe examples\\test_rewind.py
"""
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
cwd = tempfile.mkdtemp(prefix="cliagent_rw_")
note = os.path.join(cwd, "note.txt")
with open(note, "w", encoding="utf-8") as f:
    f.write("ORIGINAL\n")

from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
c = httpx.Client(base_url=BASE, timeout=180, headers=H)
sid = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]["id"]

# 一轮: 让 Agent 改文件;同时抓本轮第一个 checkpoint(= 改动前快照)
checkpoint = None
with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd,
              "message": f"用 Write 工具把 {note} 内容整体替换成一行:CHANGED。改完只回『好』。"}) as s:
    for line in s.iter_lines():
        if not line.startswith("data: "):
            continue
        d = json.loads(line[6:])
        if d.get("type") == "checkpoint" and checkpoint is None:
            checkpoint = d.get("user_message_id")
        elif d.get("type") in ("done", "error"):
            break

with open(note, encoding="utf-8") as f:
    after_change = f.read()

# 回退到该检查点
rw = c.post("/api/session/rewind", json={"session_id": sid, "cwd": cwd, "user_message_id": checkpoint or ""}).json()
with open(note, encoding="utf-8") as f:
    after_rewind = f.read()

verdict = {
    "流里拿到 checkpoint(user_message_id)": bool(checkpoint),
    "Agent 确实改了文件(CHANGED)": "CHANGED" in after_change,
    "rewind 端点 ok": rw.get("ok") is True,
    "回退后文件回到 ORIGINAL": "ORIGINAL" in after_rewind and "CHANGED" not in after_rewind,
}
print(f"checkpoint={checkpoint}\n改后={after_change!r}  回退后={after_rewind!r}")
print("\n================ REWIND VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
