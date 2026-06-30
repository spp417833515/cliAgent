"""R3 会话级 live 续流契约(刷新重连):
  ① _broadcast_live 前向广播给订阅者,done 结束、订阅自摘除(不泄漏);无订阅 → no-op。
  ② close → _close_live_subs 广播终帧解挂挂着的订阅(F1:不泄漏)。
  ③ _approve:无在途轮 → 拒;有在途轮(即便原通道关、无订阅)→ permreq 一律入 _pending(snapshot 可重建),
     不靠广播可达性当闸门(F2:不静默拒刷新重连间隙的连环权限),await 决策。
驱动裸 Session(绕过 __init__,不连真 CLI),只测 live 机制 + 守卫。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving._frame_channel import FrameChannel  # noqa: E402
from cliagent.serving.runtime import Session  # noqa: E402


def _bare_session():
    s = Session.__new__(Session)          # 绕过 __init__(不建真 Agent)
    s._live_subs = set()
    s._always_allow = set()
    s._pending = {}
    s._perm_seq = 0
    return s


async def _wait(cond):
    for _ in range(200):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("条件未在限时内成立")


async def test_live_broadcast_forward_done_and_cleanup():
    s = _bare_session()
    got = []

    async def consume():
        async for frame in s.subscribe_live():
            got.append(frame)

    task = asyncio.create_task(consume())
    await _wait(lambda: bool(s._live_subs))
    s._broadcast_live("event", "a")
    s._broadcast_live("permreq", {"request_id": "p1"})
    s._broadcast_live("done", None)
    await asyncio.wait_for(task, timeout=1)
    assert got == [("event", "a"), ("permreq", {"request_id": "p1"}), ("done", None)]
    assert not s._live_subs                        # done 后订阅自摘除(不泄漏)


async def test_live_no_subscriber_is_noop():
    s = _bare_session()
    s._broadcast_live("event", "x")                # 无订阅 → no-op,不抛、不泄漏
    assert not s._live_subs


async def test_close_unblocks_live_subscriber():
    # F1:会话关闭 → _close_live_subs 广播终帧 → 挂在 get() 的订阅解挂(不泄漏)
    s = _bare_session()
    got = []

    async def consume():
        async for f in s.subscribe_live():
            got.append(f)

    task = asyncio.create_task(consume())
    await _wait(lambda: bool(s._live_subs))
    s._close_live_subs()                           # 模拟 close() 的解挂广播
    await asyncio.wait_for(task, timeout=1)
    assert got and got[-1] == ("done", None)
    assert not s._live_subs


async def test_approve_denies_when_no_inflight():
    s = _bare_session()
    s._current = None
    assert await s._approve("Bash", {}) is False   # 无在途轮 → 拒


async def test_approve_registers_permreq_even_when_channel_closed():
    # F2:刷新后原通道关、订阅尚未注册 → permreq 仍入 _pending(snapshot 可重建),不静默拒
    s = _bare_session()
    out = FrameChannel(16, lambda k, p: False)
    out.close()
    s._current = type("R", (), {"out": out})()
    task = asyncio.create_task(s._approve("Bash", {}))
    await _wait(lambda: bool(s._pending))          # permreq 已注册(可经 runtime_snapshot 重建卡片)
    rid = next(iter(s._pending))
    s.resolve_permission(rid, "allow")             # 重连端答复
    assert await asyncio.wait_for(task, timeout=1) is True


async def test_approve_permreq_reaches_live_consumer():
    # 重连后:permreq 经广播到达 live 订阅端 → 可答 → _approve 返真
    s = _bare_session()
    out = FrameChannel(16, lambda k, p: False)
    out.close()
    s._current = type("R", (), {"out": out})()

    async def consume():
        async for kind, payload in s.subscribe_live():
            if kind == "permreq":
                s.resolve_permission(payload["request_id"], "allow")

    task = asyncio.create_task(consume())
    await _wait(lambda: bool(s._live_subs))
    assert await asyncio.wait_for(s._approve("Bash", {}), timeout=1) is True
    s._broadcast_live("done", None)
    await asyncio.wait_for(task, timeout=1)
