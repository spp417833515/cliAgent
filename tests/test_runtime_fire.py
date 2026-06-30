"""ROBUST-05 回归:fire() 后台任务异常不再静默吞,记 warning(不阻断、不误报取消)。

修前 done_callback 仅 _bg_tasks.discard;_invalidate 等后台协程抛异常被默认吞掉、无证据。
"""
import asyncio

from cliagent.serving import runtime


async def test_fire_normal_completes_and_discards():
    done = []

    async def ok():
        done.append(1)

    runtime.fire(ok())
    await asyncio.sleep(0.05)
    assert done == [1]
    assert len(runtime._bg_tasks) == 0          # 引用已摘除


async def test_fire_exception_logged_not_swallowed(caplog):
    async def boom():
        raise RuntimeError("bg boom")

    with caplog.at_level("WARNING", logger="cliagent.runtime"):
        runtime.fire(boom())
        await asyncio.sleep(0.05)
    assert len(runtime._bg_tasks) == 0
    assert any("后台任务异常" in r.message for r in caplog.records)   # 留证据,非静默 discard


async def test_fire_cancel_is_not_reported_as_error(caplog):
    async def slow():
        await asyncio.sleep(10)

    with caplog.at_level("WARNING", logger="cliagent.runtime"):
        runtime.fire(slow())
        await asyncio.sleep(0.02)
        for t in list(runtime._bg_tasks):
            t.cancel()
        await asyncio.sleep(0.02)
    assert not any("后台任务异常" in r.message for r in caplog.records)   # 正常取消不误报
