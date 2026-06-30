"""会话生命周期健壮性单测(确定性,不连子进程/不烧模型)。

构造一个 Session 但**不 start() driver**(不真连),验证审查发现的三个假死/串扰根治:
  A3 关闭中 ask → 立即回 error+done,不进队列。
  A1 interrupt_if_current:req 非当前在途轮 → 不动作(不误杀同会话别的轮)。
  A2 close 排空残余排队请求 → 它们都拿到终帧(否则 SSE 永久假死)。

跑:.venv\\Scripts\\python.exe examples\\test_session_lifecycle.py → ALL_PASS = True
"""
import asyncio
import sys
import tempfile
import uuid
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving.runtime import Session         # noqa: E402
from cliagent.serving.schemas import AgentSpec        # noqa: E402

results = {}


def kinds(ch):
    return [k for k, _ in list(ch._buf)]


async def flow():
    cwd = tempfile.mkdtemp(prefix="sesslife_")
    s = Session("ws_test", AgentSpec(), str(uuid.uuid4()), cwd)   # 不 start():不连子进程

    # A3:关闭中 ask → 立即终帧, 不入队
    s._closing = True
    r1 = await s.ask("hi")
    results["A3 关闭中 ask 立即回 error+done 不入队"] = (
        "error" in kinds(r1.out) and "done" in kinds(r1.out) and s.inbound.empty())
    s._closing = False

    # A1:interrupt_if_current 对非当前 req 不动作(不误杀)
    r2 = await s.ask("x")   # 进队列(driver 没跑, 不消费)
    await s.interrupt_if_current(r2)   # r2 != _current(None) → no-op, 不抛
    results["A1 interrupt_if_current 非当前轮不动作"] = (s._current is None)

    # A2:close 排空残余排队请求 → 补终帧(根治假死)
    await s.close()
    results["A2 close 给排队请求补 done(不假死)"] = ("done" in kinds(r2.out))
    results["close 后 inbound 已排空"] = s.inbound.empty()


asyncio.run(flow())

print("=== 会话生命周期健壮性 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
