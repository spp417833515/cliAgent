"""P0-2 回归: 会话配置损坏时不静默当空、不被原子写覆盖销毁(需后端在 :8000)。

    PYTHONPATH=src .venv\\Scripts\\python.exe examples\\test_workbench_corrupt.py
"""
import sys
import tempfile

import httpx

from cliagent.sessions import workbench   # 仅用 _path 定位配置文件(同机)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_corrupt_")
    c = httpx.Client(base_url=BASE, timeout=30)

    # 1) 建一个会话 → 配置文件落地
    r = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd, "system_prompt": "x"}, "title": "甲"}).json()
    slot = r["session"]["id"]
    path = workbench._path(cwd)
    good = path.read_text(encoding="utf-8")     # 备份原始有效内容
    print("配置文件:", path, "| 原会话:", slot[:14])

    # 2) 把文件写坏(非法 JSON)
    garbage = "{ this is NOT valid json !!! "
    path.write_text(garbage, encoding="utf-8")

    # 3a) 只读列表 → 409(不再静默空 200)
    list_resp = c.get("/api/ws/sessions", params={"directory": cwd})
    list_409 = list_resp.status_code == 409

    # 3b) 写路径(再建会话)→ 409,写被中止
    create_resp = c.post("/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd}, "title": "乙"})
    create_409 = create_resp.status_code == 409

    # 3c) 核心:损坏文件未被覆盖销毁(仍是 garbage,非空骨架)
    after = path.read_text(encoding="utf-8")
    not_overwritten = after == garbage

    # 4) 恢复有效内容 → 列表恢复,原会话仍在(证明无数据丢失)
    path.write_text(good, encoding="utf-8")
    restored = c.get("/api/ws/sessions", params={"directory": cwd}).json()
    survived = any(s["id"] == slot for s in restored.get("sessions", []))

    verdict = {
        "损坏时列表 409 不静默空": list_409,
        "损坏时写会话 409 中止": create_409,
        "损坏文件未被覆盖销毁(P0-2 核心)": not_overwritten,
        "恢复后原会话仍在(无数据丢失)": survived,
    }
    print("\n================ CORRUPT GUARD VERDICT ================")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    main()
