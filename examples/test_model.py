"""模型选择器端到端: 切模型写 SoT + 热切应用,不重启、历史不丢(需后端在 :8000)。

验证:
  ① /api/tools 暴露 models 目录。
  ② 切到 haiku → 返回 session.spec.model == 'haiku'(SoT 落盘)。
  ③ 活会话上热切切模型(set_model 控制面)不报错,chat 仍可跑。
  ④ 切回默认(空)→ spec.model 清空。
    .venv\\Scripts\\python.exe examples\\test_model.py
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
cwd = tempfile.mkdtemp(prefix="cliagent_model_")
from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
c = httpx.Client(base_url=BASE, timeout=120, headers=H)

# ① 目录
models = c.get("/api/tools").json().get("models") or []
catalog_ok = "haiku" in models and "sonnet" in models and "opus" in models

# 建会话(bypass:chat 不卡在批准)
sid = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]["id"]

# 先发一条让活实例起来(之后热切才有活会话可切)
def chat(msg):
    out = []
    with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd, "message": msg}) as s:
        for line in s.iter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            if d.get("type") == "text_delta":
                out.append(d["text"])
            elif d.get("type") == "turn_end" and not "".join(out).strip():
                out.append(d.get("result") or "")
            elif d.get("type") in ("done", "error"):
                break
    return "".join(out)

a1 = chat("只回一个字:好")
live_chat_ok = bool(a1.strip())

# ② 热切到 haiku(活会话在 → 走 set_model 控制面)
r2 = c.post("/api/session/model", json={"session_id": sid, "cwd": cwd, "model": "haiku"}).json()
model_set = (r2.get("session") or {}).get("spec", {}).get("model")
set_haiku_ok = model_set == "haiku"

# ③ 切完还能继续聊(热切不该把会话搞坏)
a2 = chat("只回一个字:行")
chat_after_switch_ok = bool(a2.strip())

# ④ 切回默认(空)
r3 = c.post("/api/session/model", json={"session_id": sid, "cwd": cwd, "model": ""}).json()
back_default_ok = (r3.get("session") or {}).get("spec", {}).get("model") in (None, "")

verdict = {
    "/api/tools 暴露 models 目录": catalog_ok,
    "活会话可聊(热切前)": live_chat_ok,
    "切到 haiku 写 SoT(spec.model)": set_haiku_ok,
    "热切后仍可聊(不重启/不坏)": chat_after_switch_ok,
    "切回默认清空 spec.model": back_default_ok,
}
print(f"models={models}\n热切前: {a1[:30]!r}  热切后: {a2[:30]!r}")
print("\n================ MODEL VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
