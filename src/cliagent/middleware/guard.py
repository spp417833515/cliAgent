"""中间件调用的超时 / 异常隔离 (ARCHITECTURE.md §4.8)。

- 决策类钩子 (返回 Decision): 超时/抛错时按 fail_closed 决定 → block 或 passthrough。
- 观测类钩子 (返回 None): 超时/抛错一律吞掉, 不影响主流程。
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from .base import Decision, MwContext


async def guarded_decision(
    fn: Callable[[MwContext], Awaitable[Decision]],
    ctx: MwContext,
    *,
    timeout: float,
    fail_closed: bool,
) -> Decision:
    try:
        result = await asyncio.wait_for(fn(ctx), timeout=timeout)
        return result if isinstance(result, Decision) else Decision.passthrough()
    except asyncio.TimeoutError:
        if fail_closed:
            return Decision.block(f"中间件超时 ({timeout}s)")
        return Decision.passthrough()
    except Exception as e:  # noqa: BLE001 — 隔离单个中间件的异常
        if fail_closed:
            return Decision.block(f"中间件异常: {type(e).__name__}: {e}")
        return Decision.passthrough()


async def guarded_observe(
    fn: Callable[[MwContext], Awaitable[Any]],
    ctx: MwContext,
    *,
    timeout: float,
) -> None:
    try:
        await asyncio.wait_for(fn(ctx), timeout=timeout)
    except Exception:  # noqa: BLE001 — 观测钩子失败绝不影响主流程
        return None
