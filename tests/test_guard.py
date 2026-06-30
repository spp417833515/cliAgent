"""H3/TESTING-02 回归:guarded_decision 的 fail-closed(超时/异常 → block)。

安全网底座:中间件慢/崩时必须拦截(block)而非放行,否则门禁形同虚设且 CI 不报警。当前代码正确,
这是回归保护缺失。本测试纯 asyncio、毫秒级,进 `pytest tests` 门禁。
"""
import asyncio

from cliagent.middleware.base import AUTHORIZE, BLOCK, PASSTHROUGH, Decision
from cliagent.middleware.guard import guarded_decision


async def _slow(ctx):
    await asyncio.sleep(10)
    return Decision.authorize()


async def _boom(ctx):
    raise RuntimeError("middleware exploded")


async def _ok(ctx):
    return Decision.authorize()


async def _bad(ctx):
    return "not a decision"


async def _g(fn, fail_closed):
    return await guarded_decision(fn, None, timeout=0.01, fail_closed=fail_closed)


async def test_timeout_fail_closed_blocks():
    assert (await _g(_slow, True)).kind == BLOCK


async def test_exception_fail_closed_blocks():
    assert (await _g(_boom, True)).kind == BLOCK


async def test_timeout_fail_open_passthrough():
    assert (await _g(_slow, False)).kind == PASSTHROUGH


async def test_exception_fail_open_passthrough():
    assert (await _g(_boom, False)).kind == PASSTHROUGH


async def test_non_decision_passthrough():
    # 钩子返回非 Decision → passthrough(guard.py:23),不污染主流程
    assert (await _g(_bad, True)).kind == PASSTHROUGH


async def test_normal_decision_passes_through_untouched():
    assert (await _g(_ok, True)).kind == AUTHORIZE
