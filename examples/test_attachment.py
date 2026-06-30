"""图片附件端到端: 上传图片 → Agent 用 Read 工具看图 → 答对颜色(= 多模态输入)(需后端在 :8000)。

用 1x1 纯红 PNG 验证模型真"看到"了图。
    .venv\\Scripts\\python.exe examples\\test_attachment.py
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
# 1x1 纯红 PNG
RED_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="

cwd = tempfile.mkdtemp(prefix="cliagent_att_")
from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
c = httpx.Client(base_url=BASE, timeout=120, headers=H)

# ① 上传
up = c.post("/api/upload", json={"cwd": cwd, "name": "red.png", "data": RED_PNG_B64}).json()
path = up.get("path", "")
import os
upload_ok = bool(path) and os.path.exists(path)

# ② 建会话(bypass:让 Read 自动放行)
sid = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]["id"]

# ③ 让 Agent Read 这张图,只回颜色
text = []
with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd,
              "message": f"用 Read 工具查看图片 {path},然后只用一个词回答它是什么颜色。"}) as s:
    for line in s.iter_lines():
        if not line.startswith("data: "):
            continue
        d = json.loads(line[6:])
        if d.get("type") == "text_delta":
            text.append(d["text"])
        elif d.get("type") == "turn_end" and not "".join(text).strip():
            text.append(d.get("result") or "")
        elif d.get("type") in ("done", "error"):
            break
ans = "".join(text)
saw_red = ("红" in ans) or ("red" in ans.lower())

verdict = {
    "上传保存到 .pp/attachments": upload_ok,
    "Agent 读图并答对颜色(红)": saw_red,
}
print(f"path={path}\nAgent 回答: {ans[:60]!r}")
print("\n================ ATTACHMENT VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
