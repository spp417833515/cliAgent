"""SSE 帧通道(逻辑层:纯异步缓冲, 不感知调用方)。

单生产者(driver)→ 单消费者(SSE gen)的**有界**帧缓冲。设计 = 三不变量:
  I1 终帧(结构帧)必达 → 消费者必能读到 done/error → 流必关。
  I2 生产者 **put() 永不阻塞**;内存有界(CAP)。
  I3 "消费者走了"只由 close() 显式标记(真断连)→ 不靠任何计时器猜。

帧分两类(由注入的 is_droppable 判定):
  · 增量帧(text/thinking delta)= 高频可降级:缓冲满时丢最旧增量(放入的若是增量则丢自身)。
  · 结构帧(tool/turn_end/done/error/permreq/hook)= 不可丢:满时挤掉最旧增量腾位;
    若无增量可挤(病态结构洪泛)则挤掉**最旧结构帧**——终帧是最新、永不被挤 → I1 仍成立;
    被挤掉的旧帧以 transcript 为准可重载(数据不丢)。

为何不是补丁:不含任何 wait_for(timeout) 时间猜测;兜底是**内存上限**(资源界),
不是"5s 没动就当人走了"(时间界,必误判)。生产者永不 await 消费者。
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Any, Callable


class FrameChannel:
    def __init__(self, cap: int, is_droppable: Callable[[str, Any], bool]) -> None:
        self._cap = max(1, cap)
        self._is_droppable = is_droppable
        self._buf: deque[tuple[str, Any]] = deque()
        self._event = asyncio.Event()
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        """消费者走了(真断连)→ 之后 put 变黑洞;唤醒可能在等的 get()。幂等。"""
        self._closed = True
        self._event.set()

    def put(self, kind: str, payload: Any) -> None:
        """生产者:永不阻塞、永不抛。满了按降级规则腾位(增量优先被丢)。"""
        if self._closed:
            return
        if len(self._buf) < self._cap:
            self._buf.append((kind, payload))
            self._event.set()
            return
        # 满 —— 放入的是增量 → 丢自身(保留已缓冲的,不阻塞)
        if self._is_droppable(kind, payload):
            return
        # 结构帧:从最旧端找一个增量挤掉腾位
        for i, (k, p) in enumerate(self._buf):
            if self._is_droppable(k, p):
                del self._buf[i]
                self._buf.append((kind, payload))
                self._event.set()
                return
        # 无增量可挤(病态:全是结构帧)→ 挤掉最旧结构帧(绝不丢最新的终帧 → I1)
        self._buf.popleft()
        self._buf.append((kind, payload))
        self._event.set()

    async def get(self) -> tuple[str, Any] | None:
        """消费者:取下一帧;无帧则等。close() 且排空后返回 None(消费者据此关流)。"""
        while True:
            if self._buf:
                return self._buf.popleft()
            if self._closed:
                return None
            self._event.clear()
            if self._buf or self._closed:   # clear 与 wait 之间的竞态兜底
                continue
            await self._event.wait()
