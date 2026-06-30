"""/new(= 同一会话切新空白记忆)端到端:同会话、配置不变、上下文清空,旧对话仍在(需后端在 :8000)。

模拟前端 /new:对当前 slot 调 POST /api/ws/sessions/{slot}/memory 换一段全新空白 uuid。
验证:① 换后 messages 清空、spec(配置)保留;② 新对话不记得旧数字(全新上下文);
      ③ 切回旧记忆仍记得(旧对话没被毁,只是开了新的)。
    .venv\\Scripts\\python.exe examples\\test_new_conversation.py
"""
import json
import sys
import tempfile
import uuid

import httpx

from _e2e import H  # 带令牌请求头(默认强制鉴权)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_new_")
c = httpx.Client(base_url=BASE, timeout=180, headers=H)


def chat(sid, msg):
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


def switch_memory(sid, mem):
    return c.post(f"/api/ws/sessions/{sid}/memory", json={"cwd": cwd, "memory": mem}).json()


# 建会话(bypass),记一个数字 → 记忆 A 物化
slot = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]
sid, memA = slot["id"], slot["memory"]
chat(sid, "记住数字 88。只回『好』。")

# /new:切到全新空白记忆 B(= 前端 /new)
memB = str(uuid.uuid4())
r = switch_memory(sid, memB)
sess, msgs = r["session"], r.get("messages", [])
spec_kept = (sess.get("spec") or {}).get("permission_mode") == "bypassPermissions"
mem_changed = sess.get("memory") == memB and memB != memA

# 新对话里问旧数字 → 应不知道(全新上下文)
a_new = chat(sid, "我之前让你记的数字是多少?如果没有就只回『不知道』。")
fresh = "88" not in a_new

# 切回旧记忆 A → 历史回放 + 仍记得 88
r2 = switch_memory(sid, memA)
replayed = len(r2.get("messages", [])) > 0
a_old = chat(sid, "我先前让你记的数字是多少?只回数字。")
old_kept = "88" in a_old

verdict = {
    "/new 后 messages 清空": len(msgs) == 0,
    "/new 后配置(spec)保留": spec_kept,
    "/new 换到全新空白记忆(uuid 变)": mem_changed,
    "新对话不记得旧数字(全新上下文)": fresh,
    "切回旧记忆有历史回放": replayed,
    "旧对话仍记得 88(没被毁)": old_kept,
}
print(f"memA={memA}\nmemB={memB}\n新对话答={a_new[:30]!r}  旧对话答={a_old[:20]!r}")
print("\n================ /new VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
