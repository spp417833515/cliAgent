"""P0-5 互斥锁并发回归: 两个会话并发抢同一段空闲记忆,锁必须串行化 → 恰好一个成功(需后端在 :8000)。

并发口径在同进程内验证 read-check-write 原子性(filelock + asyncio 锁串行);跨进程同一保证由 filelock 机制提供。
    PYTHONPATH=src .venv\\Scripts\\python.exe examples\\test_workbench_mutex.py
"""
import asyncio
import sys
import tempfile

import httpx

from cliagent.sessions import project_paths

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


async def mk(c, cwd, title):
    r = (await c.post(f"{BASE}/api/ws/sessions", json={"cwd": cwd, "spec": {"cwd": cwd}, "title": title})).json()
    return r["session"]["id"], r["session"]["memory"]


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_mtx_")
    async with httpx.AsyncClient(timeout=30) as c:
        a, _ = await mk(c, cwd, "甲")
        b, _ = await mk(c, cwd, "乙")
        cslot, mc = await mk(c, cwd, "丙")
        await c.delete(f"{BASE}/api/ws/sessions/{cslot}", params={"directory": cwd})   # 释放 mc

        # 两个会话并发抢同一空闲记忆 mc
        ra, rb = await asyncio.gather(
            c.post(f"{BASE}/api/ws/sessions/{a}/memory", json={"cwd": cwd, "memory": mc}),
            c.post(f"{BASE}/api/ws/sessions/{b}/memory", json={"cwd": cwd, "memory": mc}),
        )
        codes = sorted([ra.status_code, rb.status_code])
        exactly_one = codes == [200, 409]

        # 最终态:mc 只有一个持有者
        sessions = (await c.get(f"{BASE}/api/ws/sessions", params={"directory": cwd})).json()["sessions"]
        owners = [s["id"] for s in sessions if s.get("memory") == mc]
        single_owner = len(owners) == 1

        # 落点确实在 <cwd>/.pp/(数据隔离 P0-1)
        in_pp = project_paths.workbench_file(cwd).exists()

        verdict = {
            "并发抢同一记忆 → 恰好一成功一409": exactly_one,
            "最终唯一持有者": single_owner,
            "配置落 <cwd>/.pp/sessions/(隔离)": in_pp,
        }
        print("codes:", codes, "| owners of mc:", owners)
        print("\n================ MUTEX/ISOLATION VERDICT ================")
        for k, v in verdict.items():
            print(f"  {'PASS' if v else 'FAIL'}  {k}")
        print("ALL_PASS =", all(verdict.values()))


if __name__ == "__main__":
    asyncio.run(main())
