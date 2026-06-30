"""斜杠命令/技能执行: /context、/usage 真执行(不当文本回显),输出经 turn_end.result 可见(需后端在 :8000)。"""
import json
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_skill_")
c = httpx.Client(base_url=BASE, timeout=90)
sid = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "permission_mode": "bypassPermissions"}, "title": "t"}).json()["session"]["id"]


def run(msg):
    text, result, types = [], "", {}
    with c.stream("POST", "/api/chat", json={"session_id": sid, "cwd": cwd, "message": msg}) as s:
        for line in s.iter_lines():
            if not line.startswith("data: "):
                continue
            d = json.loads(line[6:])
            t = d.get("type")
            types[t] = types.get(t, 0) + 1
            if t == "text_delta":
                text.append(d["text"])
            elif t == "turn_end":
                result = d.get("result") or ""
            elif t in ("done", "error"):
                break
    return "".join(text), result, types


ctx_text, ctx_res, ctx_ty = run("/context")
usage_text, usage_res, usage_ty = run("/usage")
# 普通消息照常流式(对照:技能走 result,普通走 text_delta)
norm_text, _, norm_ty = run("用一个字回答:好")

verdict = {
    "/context 执行且有输出(turn_end.result)": bool(ctx_res.strip()) and "context" in ctx_res.lower(),
    "/context 不被当文本回显(无 '/context' 字面)": "/context" not in ctx_text,
    "/usage 执行且有输出": bool(usage_res.strip()),
    "普通消息照常流式(有 text_delta)": norm_ty.get("text_delta", 0) > 0,
}
print(f"/context result[:50]={ctx_res[:50]!r} | /usage result[:40]={usage_res[:40]!r} | 普通回:{norm_text[:10]!r}")
print("\n================ SKILLS VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
