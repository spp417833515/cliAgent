"""会话分叉端到端: 父会话建记忆 → 分叉出子会话 → 子继承父历史且与父独立(需后端在 :8000)。
    .venv\\Scripts\\python.exe examples\\test_fork.py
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
cwd = tempfile.mkdtemp(prefix="cliagent_fork_")
from _e2e import H  # noqa: E402  带令牌请求头(默认强制鉴权)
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


# 父会话:记一个数字
parent = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "父"}).json()["session"]
pid, pmem = parent["id"], parent["memory"]
a1 = chat(pid, "记住数字 73。只回『好』。")

# 分叉
forked = c.post(f"/api/ws/sessions/{pid}/fork", json={"cwd": cwd, "title": "子"}).json()["session"]
fid, fmem = forked["id"], forked["memory"]

# 子会话:应记得父的数字(继承历史)
a2 = chat(fid, "我刚让你记的数字是多少?只回数字。")

# 父会话:再问,父不该被子写脏(父也仍记得 73,且 active 等不被破坏)
a3 = chat(pid, "刚才那个数字是多少?只回数字。")

# 列表里父子都在,且 memory 不同(独立 transcript)
lst = c.get("/api/ws/sessions", params={"directory": cwd}).json()["sessions"]
ids = {s["id"] for s in lst}

verdict = {
    "父建立记忆": bool(a1.strip()),
    "分叉出新会话(独立 memory)": fmem != pmem and bool(fmem),
    "子继承父历史(记得 73)": "73" in a2,
    "父未被写脏(仍记得 73)": "73" in a3,
    "列表里父子并存": pid in ids and fid in ids,
}
print(f"父={a1[:10]!r} 子答={a2[:10]!r} 父再答={a3[:10]!r}\npmem={pmem}\nfmem={fmem}")
print("\n================ FORK VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
