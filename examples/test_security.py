"""P0-7 安全回归: 跨源写被 Origin 守卫挡(403),合法/无 Origin 放行(需后端在 :8000,不调模型)。

    .venv\\Scripts\\python.exe examples\\test_security.py
"""
import sys
import tempfile

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
cwd = tempfile.mkdtemp(prefix="cliagent_sec_")
c = httpx.Client(base_url=BASE, timeout=15)
body = {"cwd": cwd, "spec": {"cwd": cwd}}

# ① 恶意网页跨源写 → 403
r_evil = c.post("/api/ws/sessions", json=body, headers={"Origin": "http://evil.example:9999"})
# ② 合法前端 Origin → 放行(非 403)
r_ok = c.post("/api/ws/sessions", json=body, headers={"Origin": "http://localhost:5173"})
# ③ 服务端工具/测试(无 Origin)→ 放行
r_none = c.post("/api/ws/sessions", json=body)
# ④ 跨源【读】不被 403(读由 CORS 在浏览器侧挡响应,服务端不拒)
r_read = c.get("/api/ws/sessions", params={"directory": cwd}, headers={"Origin": "http://evil.example:9999"})
# ⑤ CORS 响应头不再 '*'(allowlist)
r_cors = c.get("/api/health", headers={"Origin": "http://localhost:5173"})
acao = r_cors.headers.get("access-control-allow-origin")

verdict = {
    "跨源写被 403": r_evil.status_code == 403,
    "合法前端 Origin 写放行": r_ok.status_code != 403,
    "无 Origin(工具/测试)放行": r_none.status_code != 403,
    "跨源读不被 403(CORS 管读)": r_read.status_code != 403,
    "CORS allow-origin 非 '*'": acao != "*",
}
print(f"codes: evil={r_evil.status_code} ok={r_ok.status_code} none={r_none.status_code} read={r_read.status_code} | ACAO={acao!r}")
print("\n================ SECURITY VERDICT ================")
for k, v in verdict.items():
    print(f"  {'PASS' if v else 'FAIL'}  {k}")
print("ALL_PASS =", all(verdict.values()))
