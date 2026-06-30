"""快速校验前端依赖的 ws 端点形状(不调模型)。"""
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_shape_")
c = httpx.Client(base_url=BASE, timeout=30)

create = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "x"}, "title": "甲"}).json()
sid = create["session"]["id"]
lst = c.get("/api/ws/sessions", params={"directory": cwd}).json()
msgs = c.get(f"/api/ws/sessions/{sid}/messages", params={"directory": cwd}).json()
act = c.post(f"/api/ws/sessions/{sid}/active", params={"directory": cwd}).json()
pat = c.patch(f"/api/ws/sessions/{sid}", json={"cwd": cwd, "title": "甲改"}).json()
after = c.get("/api/ws/sessions", params={"directory": cwd}).json()
dele = c.delete(f"/api/ws/sessions/{sid}", params={"directory": cwd}).json()
empty = c.get("/api/ws/sessions", params={"directory": cwd}).json()

checks = {
    "create→{session{id,memory,spec},cwd}": ("session" in create and create["session"]["id"].startswith("ws_")
                                              and "memory" in create["session"] and "spec" in create["session"]
                                              and create.get("cwd")),
    "list→{sessions,active_id} 且 active=新会话": (sid in [s["id"] for s in lst["sessions"]] and lst["active_id"] == sid),
    "messages→{session{memory,spec},cwd,messages}": ("memory" in msgs["session"] and "spec" in msgs["session"]
                                                     and "cwd" in msgs and "messages" in msgs),
    "active→ok": act.get("ok") is True,
    "patch title→{session.title 改}": pat["session"]["title"] == "甲改",
    "patch 后 list 标题持久": any(s["id"] == sid and s["title"] == "甲改" for s in after["sessions"]),
    "delete→空且 active 清空": (not empty["sessions"]) and empty["active_id"] is None,
}
print("================ WS SHAPES ================")
for k, v in checks.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(checks.values()))
