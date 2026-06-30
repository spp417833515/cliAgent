"""Agent —— 一会话一实例, 内部持有一个 ClaudeSDKClient。

并发铁律 (ARCHITECTURE.md §0 原理5, 实测坐实):
  ClaudeSDKClient 无内部锁, 接收侧是单条不按 session 过滤的流。
  → 一个 client 同一时刻只允许一轮在途: query()+receive_response() 在
    turn 锁内串行。

控制面 / 数据面分离 (修复 review #1):
  interrupt() / set_model() / set_permission_mode() 都是控制面操作
  (SDK 内部均为 _send_control_request, 不消费 receive 流), **不持 turn 锁**,
  因此可从 chat() 消费循环里安全调用, 不会自锁。

生命周期: 优先用 `async with Agent(...) as a:`。直接 connect()/chat() 也支持,
  但直接路径下你必须自己 try/finally 调 disconnect(), 否则子进程可能泄漏。
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import AsyncIterator, Sequence

import anyio
from claude_agent_sdk import ClaudeSDKClient

from ..cli_resolve import resolve_cli_path
from ..config import AgentConfig
from ..events import (
    AgentEvent, AssistantText, AssistantThinking, TaskNotification, TaskProgress, TaskStarted,
    TextDelta, ThinkingDelta, TurnEnd, UsageSnapshot, map_message,
)
from ..middleware.base import Middleware, MwContext, overrides
from ..middleware.compiler import compile_pipeline
from ..middleware.guard import guarded_observe
from .options_builder import build_options

# 活跃 task 无更新超此秒数 → 视为终态通知丢失的幽灵 task, 自动剔除(防 _tasks 无界泄漏)。
_TASK_TTL_SEC = int(os.environ.get("CLIAGENT_TASK_TTL_SEC", "3600"))

_log = logging.getLogger("cliagent.agent")


def _is_result(msg) -> bool:
    return type(msg).__name__ == "ResultMessage"


def _session_msg_to_dict(m) -> dict:
    """SDK SessionMessage(子代理 transcript)→ 精简 {role, uuid, text}(供前端回看)。"""
    role = getattr(m, "type", "") or getattr(m, "role", "")
    content = getattr(m, "content", None)
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for b in content:
            bn = type(b).__name__
            if bn == "TextBlock":
                parts.append(getattr(b, "text", ""))
            elif bn == "ThinkingBlock":
                parts.append("[思考] " + getattr(b, "thinking", ""))
            elif bn in ("ToolUseBlock", "ServerToolUseBlock"):
                parts.append("[工具 " + str(getattr(b, "name", "")) + "]")
            elif bn in ("ToolResultBlock", "ServerToolResultBlock"):
                c = getattr(b, "content", "")
                parts.append("[结果] " + (c if isinstance(c, str) else str(c))[:500])
    return {"role": role, "uuid": getattr(m, "uuid", ""), "text": "\n".join(p for p in parts if p)}


class Agent:
    def __init__(self, config: AgentConfig, middleware: Sequence[Middleware] = (), memory_id: str | None = None):
        self.config = config
        self._middleware = list(middleware)
        self._memory_id = memory_id or ""    # 稳定记忆 uuid(=Session.memory):回填进 UsageSnapshot 做按记忆记账(R-T/T6)
        self._lock = asyncio.Lock()         # turn 锁: 保护单 client 单流
        self._connected = False
        # 上一轮未跑到 ResultMessage 就被丢弃 → 标记需要排空残帧 (修复 #2)
        self._needs_drain = False
        # 当前是否有一轮在途(query 已发、ResultMessage 未读到)。_needs_drain 由它精确驱动,
        # 而非"发过 interrupt"就置位 —— 否则空闲态被迟到 interrupt 钉成需排空, 下轮空等满 drain_timeout (修复 P1-6)。
        self._inflight = False

        cli_path = resolve_cli_path(config.model.cli_path or config.cli_path, names=config.model.cli_names)
        if config.model.backend == "proxy" and not cli_path:
            raise RuntimeError(
                "代理模式需要标准 claude 二进制(reclaude 锁官方端点、无视 ANTHROPIC_BASE_URL),"
                "但未找到。请把 claude 放到 PATH,或在该 provider 填 cli_path。")
        self.cli_path = cli_path
        hooks, can_use_tool = compile_pipeline(
            self._middleware,
            hook_timeout=config.hook_timeout,
            fail_closed=config.fail_closed,
            permission_default_deny=config.permission_default_deny,
        )
        self._options = build_options(config, hooks, can_use_tool, cli_path)
        self._client = ClaudeSDKClient(options=self._options)
        self._session_id: str | None = None   # 活会话的 SDK 会话 UUID(轮末捕获,供 list_subagents 等磁盘查询)
        self._last_total = 0.0                 # 上一轮的累计成本(算单轮 turn_cost 差值;agent 重建即归零 → 跨子进程安全)
        self._tasks: dict[str, dict] = {}      # 活跃 task 注册表(子代理+后台shell):刷新重挂时从这里重建 dock(R2/L3)

    # ---------- 生命周期 ----------
    async def connect(self) -> "Agent":
        if not self._connected:
            await self._client.connect()
            self._connected = True
        return self

    async def disconnect(self) -> None:
        # try/finally: 即使 session-end 钩子抛 BaseException, 也务必关闭子进程 (修复 #4)
        if not self._connected:
            return
        try:
            await self._run_session_end()
        finally:
            await self._client.disconnect()
            self._connected = False

    async def __aenter__(self) -> "Agent":
        return await self.connect()

    async def __aexit__(self, *exc) -> None:
        await self.disconnect()

    # ---------- 核心流式对话 ----------
    async def chat(self, prompt: str) -> AsyncIterator[AgentEvent]:
        """发送一轮输入, 流式产出 AgentEvent (产出直到并包含 TurnEnd)。

        turn 锁用显式 acquire/release + try/finally 管理 (修复 #5): 无论正常结束、
        消费者 break(触发 GeneratorExit)还是抛异常, async for 都会 aclose() 本
        生成器, finally 必定释放锁, 不会把锁锁死给后续 chat()/set_*。

        注意: 若你手动驱动本生成器 (agen=chat(); await agen.__anext__()) 而既不
        读完也不 aclose(), 锁会等生成器被 GC 才释放 —— 请始终用 `async for`。
        """
        if not self._connected:
            raise RuntimeError("Agent 未连接, 请先 connect() 或用 async with。")
        await self._lock.acquire()
        try:
            # 上一轮被中断/丢弃 → 先排空残留帧, 避免串到这一轮 (修复 #2)
            if self._needs_drain:
                await self._drain_locked()
            await self._client.query(prompt)
            self._inflight = True            # 已发 query, 进入在途
            # R-V 流式可见契约:本轮是否流式发过 text/thinking 增量(局部变量=每轮天然重置,不进 self,无跨轮泄漏)。
            # 零增量轮(如代理静默)→ 轮末完整块是唯一文本,回落转发(补底层"文本永达"),否则丢弃避免与增量重复。
            saw_text = False
            saw_thinking = False
            async for msg in self._client.receive_response():
                for ev in map_message(msg):
                    if isinstance(ev, TurnEnd):
                        total = ev.total_cost_usd or 0.0
                        ev.turn_cost = max(0.0, total - self._last_total)   # 本轮成本=差值;max 防子进程复位时变负
                        self._last_total = total
                    elif isinstance(ev, UsageSnapshot):
                        ev.memory_id = self._memory_id   # 回填稳定记忆 uuid(单一信源,从构造即有,无 None 漂移)
                    elif isinstance(ev, TextDelta):
                        saw_text = True
                    elif isinstance(ev, ThinkingDelta):
                        saw_thinking = True
                    elif isinstance(ev, AssistantText):
                        if saw_text:
                            continue                      # 本轮已逐字流式过 → 完整块是重复,丢弃(仅布尔判定,不做文本 diff)
                        # 本轮零 text_delta(代理静默)→ 完整块是唯一文本,回落转发(serving 转成 text_delta 帧)
                    elif isinstance(ev, AssistantThinking):
                        if saw_thinking:
                            continue
                    elif isinstance(ev, (TaskStarted, TaskProgress, TaskNotification)):
                        self._track_task(ev)   # 维护活跃 task 注册表,供刷新重挂重建 dock
                    yield ev
                if _is_result(msg):
                    self._inflight = False   # 读到 ResultMessage = 本轮干净结束
                    self._needs_drain = False
                    await self._run_turn_end(msg)
        finally:
            # 若 query 已发却没读到 ResultMessage(异常/break/aclose 提前退出)→ 残帧待下轮排空。
            # 正常结束/被 interrupt(CLI 会发 interrupted ResultMessage)→ _inflight 已 False, 不排空。
            if self._inflight:
                self._needs_drain = True
                self._inflight = False
            self._lock.release()

    async def _drain_locked(self) -> None:
        """排空上一轮遗留的帧 (直到并包含其 ResultMessage), 带超时上限。

        必须在持有 turn 锁时调用, 以免与 SDK 后台读任务竞争同一单流。
        """
        try:
            with anyio.move_on_after(self.config.drain_timeout):
                async for msg in self._client.receive_response():
                    if _is_result(msg):
                        break
        except Exception as e:  # noqa: BLE001 — 排空 best-effort 不阻断新一轮,但不静默吞:留证据(与 reaper 口径统一)
            _log.warning("排空残帧失败(不阻断新一轮): %s: %s", type(e).__name__, e)
        finally:
            self._needs_drain = False

    # ---------- 控制面 (不持 turn 锁, 可从 chat() 消费循环安全调用) ----------
    async def interrupt(self) -> None:
        """发停止信号。**不再**无条件置 _needs_drain —— 是否需排空由 chat() 的 finally
        按 _inflight 真实态决定(修复 P1-6:空闲态被迟到 interrupt 钉成排空 → 下轮卡满 drain)。"""
        if self._connected:
            await self._client.interrupt()

    async def set_model(self, model: str | None) -> None:
        # 控制面操作, 不持 turn 锁 (修复 #1: 否则从 chat() 消费循环里调用会自锁)
        if self._connected:
            await self._client.set_model(model)

    async def set_permission_mode(self, mode: str) -> None:
        if self._connected:
            await self._client.set_permission_mode(mode)

    async def rewind_files(self, user_message_id: str) -> None:
        # 控制面: 把被跟踪文件回退到某检查点(user message uuid)的状态。需 enable_file_checkpointing。
        if self._connected:
            await self._client.rewind_files(user_message_id)

    async def stop_task(self, task_id: str) -> None:
        # 控制面: 直接停止一个在途 task(后台 shell=local_bash 或子代理)。像真终端点 X 即停,
        # 不持 turn 锁(主 Agent 跑轮时也能停)。停完 CLI 自动发 task_notification(status="stopped")
        # 回流到消息流 → AI 自动知晓"xx 已停",前端据此置该 task 为 stopped。
        if self._connected:
            await self._client.stop_task(task_id)

    # ---------- 控制面只读查询(需活连接;无连接返回空,不抛)----------
    def _track_task(self, ev) -> None:
        """维护活跃 task 注册表(供刷新重挂重建 dock):started 建/留, progress 更新工具, notification 终态移除。"""
        tid = getattr(ev, "task_id", None)
        if not tid:
            return
        if isinstance(ev, TaskStarted):
            self._tasks[tid] = {"task_id": tid, "desc": ev.desc, "task_type": ev.task_type,
                                "status": "running", "lastTool": None, "ts": time.monotonic()}
        elif isinstance(ev, TaskProgress):
            t = self._tasks.get(tid)
            if t:
                t["ts"] = time.monotonic()   # 有进展 → 刷新存活时间戳
                if ev.last_tool_name:
                    t["lastTool"] = ev.last_tool_name
                if ev.desc:
                    t["desc"] = ev.desc
        elif isinstance(ev, TaskNotification):
            self._tasks.pop(tid, None)   # 终态(completed/failed/stopped)→ 从活跃移除

    def list_active_tasks(self) -> list[dict]:
        """活跃 task 快照(子代理+后台shell)。纯内存读 → 在途/空闲都安全。供刷新重挂重建 dock(R2/L3)。
        顺手剔除超 TTL 无更新的幽灵 task(终态通知丢失时防 _tasks 泄漏);单线程 asyncio 内无并发改, 安全。"""
        now = time.monotonic()
        stale = [tid for tid, t in self._tasks.items() if now - t.get("ts", now) >= _TASK_TTL_SEC]
        for tid in stale:
            self._tasks.pop(tid, None)
        return [dict(t) for t in self._tasks.values() if t.get("status") == "running"]

    async def get_context_usage(self) -> dict:
        """精确上下文用量(= CLI /context):totalTokens/maxTokens/percentage/categories/mcpTools/memoryFiles/agents。"""
        if self._connected:
            return dict(await self._client.get_context_usage() or {})
        return {}

    async def get_mcp_status(self) -> dict:
        """各 MCP 服务实时连接状态:{'mcpServers':[{name,status(connected/pending/failed/needs-auth/disabled),tools,error,...}]}。"""
        if self._connected:
            return dict(await self._client.get_mcp_status() or {})
        return {}

    async def get_server_info(self) -> dict:
        """活连接的 server 初始化信息(commands/output_styles/capabilities 等)。
        = client connect 时已捕获的 init 结果,纯读不抢流(控制面只读,与 get_context_usage 同风格)。无连接 → {}。
        S5:归一为 Agent 方法,消灭业务层另起临时 ClaudeSDKClient 的越层。"""
        if self._connected:
            return dict(await self._client.get_server_info() or {})
        return {}

    async def list_subagents(self) -> list[str]:
        """列当前会话的子代理 id(读磁盘 transcript;无活会话 id 则空)。"""
        if not self._session_id:
            return []
        from claude_agent_sdk import list_subagents as _ls
        sid = self._session_id
        try:
            return await asyncio.to_thread(lambda: list(_ls(sid)))   # 同步读盘移出事件循环(不卡 loop)
        except Exception as e:  # noqa: BLE001 — 查询尽力而为,但不静默吞:留证据
            _log.warning("列子代理失败(不阻断): %s: %s", type(e).__name__, e)
            return []

    async def get_subagent_messages(self, agent_id: str, limit: int = 200) -> list[dict]:
        """读某子代理的完整对话(role+text);补主流 sidechain 过滤掉的内部细节。"""
        if not self._session_id:
            return []
        from claude_agent_sdk import get_subagent_messages as _gm
        sid = self._session_id
        try:
            msgs = await asyncio.to_thread(lambda: list(_gm(sid, agent_id, limit=limit)))
            return [_session_msg_to_dict(m) for m in msgs]
        except Exception as e:  # noqa: BLE001 — 查询尽力而为,但不静默吞:留证据
            _log.warning("读子代理消息失败(不阻断): %s: %s", type(e).__name__, e)
            return []

    # ---------- 控制面热切(失败抛,由业务层转译)----------
    async def reconnect_mcp_server(self, server_name: str) -> None:
        if not self._connected:
            raise RuntimeError("会话未连接,无法重连 MCP")
        await self._client.reconnect_mcp_server(server_name)

    async def toggle_mcp_server(self, server_name: str, enabled: bool) -> None:
        if not self._connected:
            raise RuntimeError("会话未连接,无法启停 MCP")
        await self._client.toggle_mcp_server(server_name, enabled)

    # 注:就地 reconfigure 已移除 —— 工作台采用 "live = SoT 纯投影"(close + 懒重建),
    # 改参数/换记忆只提交 SoT、失活活实例,下次用时按 SoT 重建,物理上不可能与 SoT 发散。

    # ---------- observe-only 钩子 ----------
    async def _run_turn_end(self, result_msg) -> None:
        sid = getattr(result_msg, "session_id", None)
        if sid:
            self._session_id = sid   # 捕获 SDK 会话 UUID,供 list_subagents/get_subagent_messages 磁盘查询
        ctx = MwContext(session_id=sid, raw=result_msg)
        for mw in self._middleware:
            if overrides(mw, "on_turn_end"):
                await guarded_observe(mw.on_turn_end, ctx, timeout=self.config.hook_timeout)

    async def _run_session_end(self) -> None:
        ctx = MwContext()
        for mw in self._middleware:
            if overrides(mw, "on_session_end"):
                await guarded_observe(mw.on_session_end, ctx, timeout=self.config.hook_timeout)
