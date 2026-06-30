"""serving 业务层 + 运行时。

业务层 = WorkbenchService(**唯一关口**,所有会话/项目操作收口,HTTP 端点一行调,不直连 store/workbench)
        + SessionManager / Session(活实例生命周期)。
逻辑层胶水 = build_config/build_agent(spec+记忆→Agent)、event_to_dict(AgentEvent→前端 JSON)、SSE 工具。

数据源唯一化(单一真相源):
  - 会话列表/标题/参数 spec/当前记忆 → workbench 配置文件(<cwd>/.pp/sessions/workbench.json,随项目走)。
  - 对话历史 → Claude transcript(<记忆 uuid>.jsonl,reclaude 拥有,只读回放)。
  - 是否运行中 → 活的 Session/Agent 实例(内存,按 slot id);**live = SoT 的纯投影**。

并发模型(实测约束):每会话一个 Session + 一个长生命周期 driver 协程独占该 Agent;HTTP 处理器只经
  有界 asyncio.Queue 投递/取回,不跨任务驱动单流。改参数/换记忆 = 提交 SoT → 失活 live(close)→
  下次 chat 懒重建(_invalidate,纯投影事务,物理上不可能与 SoT 发散)。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
from dataclasses import dataclass

from ..cli_resolve import resolve_cli_path
from ..config import AgentConfig, MemorySpec, ModelSpec, PermissionSpec
from ._frame_channel import FrameChannel
from ..core.agent import Agent
from ..events import (
    AssistantText, AssistantThinking, Checkpoint, ErrorEvent, HookEvent, MirrorError, RateLimit,
    TaskNotification, TaskProgress, TaskStarted,
    TextDelta, ThinkingDelta, ToolCall, ToolResult, TurnEnd, UsageSnapshot,
)
from ..middleware.base import Decision, Middleware
from pathlib import Path

from ..sessions import file_browser, mcp_health, mcp_store, project_paths, provider_refs, provider_store, skill_store, skill_sync, store, template_store, workbench
from . import templates
from .policy import build_policy_middlewares
from .schemas import AgentSpec, _setting_sources

_log = logging.getLogger("cliagent.runtime")

_PERMISSION_TIMEOUT = 300.0   # 交互式批准给人留的时间(超时 fail-closed 拒绝)


class ApproverMiddleware(Middleware):
    """交互式逐工具批准:on_permission → 问用户(经 SSE)→ 允许/拒绝。

    仅在 CLI 真要问时被调(default 模式、acceptEdits 的非编辑工具);bypass 模式 CLI 自动放行、不调本回调(实测)。"""

    def __init__(self, ask):
        self._ask = ask   # async (tool_name, tool_input) -> bool

    async def on_permission(self, ctx) -> Decision:
        ans = await self._ask(ctx.tool_name, ctx.tool_input)
        if isinstance(ans, str):   # AskUserQuestion 的用户答案 → 以 deny.message 回传给模型(SDK 能稳定送回文本的通道)
            return Decision.block(ans)
        return Decision.authorize() if ans else Decision.block("用户拒绝了该工具调用")


# ----------------------------- spec/记忆 → Agent -----------------------------
def _apply_1m(model: str | None, on: bool) -> str | None:
    """开 1M 上下文 = 模型名加 [1m] 后缀(reclaude 官方模型)。空模型默认 opus(1M 仅 opus/sonnet)。"""
    if not on:
        return model or None
    base = model or "opus"
    return base if base.endswith("[1m]") else base + "[1m]"


def _model_spec(spec: AgentSpec, provider: dict | None) -> ModelSpec:
    """模型后端装配(逻辑层,纯):
      - 提供商模式(provider.mode=="claude")→ proxy 后端,注 base_url/key/model/cli_path(标准 claude)。
      - 否则(reclaude / 无 provider)→ anthropic 后端,零配,模型走别名(空=CLI 默认)。
    provider 已由业务层据 provider_id 解析好传入,逻辑层不读 store(分层)。"""
    if provider and provider.get("mode") == "claude":
        # T2 钉死:代理后端【不应用】context_1m([1m] 仅 reclaude 官方模型有意义)。代理的真实上下文上限
        # 由 SDK /context 的 maxTokens 决定(前端主胶囊分母已改读它,不再按 context_1m 猜 1M)。
        return ModelSpec(
            model=provider.get("model") or spec.model or None,
            backend="proxy",
            base_url=provider.get("base_url") or None,
            api_key=provider.get("api_key") or None,
            auth_token=provider.get("auth_token") or None,
            cli_path=provider.get("cli_path") or None,
            cli_names=("claude",),   # 代理必须用标准 claude(认 ANTHROPIC_BASE_URL);reclaude 不认
        )
    return ModelSpec(model=_apply_1m(spec.model, spec.context_1m))   # reclaude:按 context_1m 加 [1m]


def build_config(spec: AgentSpec, memory: str, cwd: str | None, fork_from: str | None = None,
                 provider: dict | None = None) -> AgentConfig:
    """spec + 当前记忆 memory + cwd → AgentConfig。

    关键(单一信源): 用「磁盘上该 **记忆 uuid** 是否已有转写」决定 resume vs session_id。
      - 有转写(续聊 / /resume 到已存在记忆)→ resume=memory(对已存在 uuid 用 --session-id 会报
        『session id already in use』, 会话直接 brick)。
      - 无转写但带 fork_from 且父有转写 → **分叉**:resume=父记忆 + session_id=memory(我们指定的新 uuid)
        + fork_session=True,把父历史分叉进我们说了算的新 uuid(实测可行,父子独立)。
      - 否则(纯空白/全新)→ session_id=memory, CLI 据此建 <memory>.jsonl。
    """
    resume_exists = store.get_info(memory, cwd) is not None
    fork = (not resume_exists) and bool(fork_from) and (store.get_info(fork_from, cwd) is not None)
    resuming = resume_exists or fork    # 续接历史(含分叉)→ 不强加大模板, 历史已带上下文
    sp = spec.system_prompt or (None if resuming else templates.default_template_text())
    return AgentConfig(
        name="workbench",
        model=_model_spec(spec, provider),           # reclaude(零配) 或 提供商(proxy 注入)
        system_prompt=sp,
        permissions=PermissionSpec(
            allowed_tools=list(spec.allowed_tools),
            disallowed_tools=list(spec.disallowed_tools),
            permission_mode=spec.permission_mode or None,
        ),
        memory=MemorySpec(
            claude_md_dir=cwd or None,
            setting_sources=_setting_sources(spec.setting_sources_mode),
        ),
        mcp_servers=dict(spec.mcp_servers or {}),
        include_partial_messages=True,            # → 逐 token 流式
        effort=spec.effort or None,               # 思考力度(会话级,(重)建时生效)
        hook_timeout=_PERMISSION_TIMEOUT,         # 交互式批准要等人,放宽 hook 超时
        session_id=(None if resume_exists else memory),   # 续聊用 resume;新建/分叉用我们指定的 uuid
        resume=(memory if resume_exists else (fork_from if fork else None)),
        fork_session=fork,
        enable_file_checkpointing=True,           # 跟踪文件改动 → 支持逐轮回退(rewind_files)
        extra_args={"replay-user-messages": None},  # 让回放的 UserMessage 带 uuid 当检查点
        # SDK 直通配置(Wave5;空→SDK 默认)
        fallback_model=spec.fallback_model or None,
        skills=(list(spec.skills) if spec.skills else None),
        betas=list(spec.betas or []),
        agents=(dict(spec.agents) if spec.agents else None),
        include_hook_events=bool(spec.include_hook_events),
        strict_mcp_config=bool(spec.strict_mcp_config),
        max_budget_usd=spec.max_budget_usd,
        output_format=(spec.output_format or None),
        user=spec.user or None,
        max_buffer_size=spec.max_buffer_size,
        settings=spec.settings or None,
        # SDK 全展(R-S):配置面补齐([] 保留=禁用全部工具的边界,不转 None)
        tools=(list(spec.tools) if spec.tools is not None else None),
        permission_prompt_tool_name=spec.permission_prompt_tool_name or None,
        max_thinking_tokens=spec.max_thinking_tokens,
        load_timeout_ms=spec.load_timeout_ms,
        thinking=(spec.thinking or None),
        sandbox=(spec.sandbox or None),
        plugins=list(spec.plugins or []),
        task_budget=(spec.task_budget or None),
    )


def _middlewares(spec: AgentSpec, emit=None):
    # 零规则 → 空中间件 → hooks=None → 不改 CLI 的 hook 面。
    return build_policy_middlewares([h.model_dump() for h in spec.hooks], emit) if spec.hooks else []


def build_agent(spec: AgentSpec, memory: str, cwd: str | None, emit=None, approve=None,
                fork_from: str | None = None, provider: dict | None = None) -> Agent:
    mws = _middlewares(spec, emit)
    if approve is not None:                       # 永远挂审批中间件:只在 CLI 该问时触发(bypass 自动跳过)
        mws = list(mws) + [ApproverMiddleware(approve)]
    return Agent(build_config(spec, memory, cwd, fork_from, provider), middleware=mws, memory_id=memory)


def _turn_end_dict(ev) -> dict:
    """turn_end 帧的【单点】组装。R-T/R-V 等若要往 turn_end 加字段一律改这里、event_to_dict 一行调
    → 物理上消除多根抽象同改一个 return 字面量的互相覆盖。"""
    return {
        "type": "turn_end",
        "is_error": ev.is_error,
        "result": ev.result,
        "cost_usd": ev.total_cost_usd,   # 会话累计(子进程级)
        "turn_cost": ev.turn_cost,       # 本轮成本(差值,跨重建安全)
        "input": ev.input_tokens,
        "output": ev.output_tokens,
        "cache_read": ev.cache_read_tokens,
        "cache_creation": ev.cache_creation_tokens,
        "total": ev.total_tokens,        # 账本总量(四项算术和,≠上下文占用)
    }


def event_to_dict(ev) -> dict | None:
    """AgentEvent → 前端 JSON。只转发 UI 需要的事件(用 delta 做流式)。"""
    if isinstance(ev, TextDelta):
        return {"type": "text_delta", "text": ev.text}
    if isinstance(ev, ThinkingDelta):
        return {"type": "thinking_delta", "text": ev.text}
    if isinstance(ev, ToolCall):
        return {"type": "tool_call", "id": ev.id, "name": ev.name, "input": ev.input, "parent": ev.parent, "server": ev.server}
    if isinstance(ev, ToolResult):
        return {
            "type": "tool_result",
            "tool_use_id": ev.tool_use_id,
            "is_error": ev.is_error,
            "content": store.tool_result_text(ev.content),
            "parent": ev.parent,
            "server": ev.server,
        }
    if isinstance(ev, TaskStarted):
        return {"type": "task_started", "task_id": ev.task_id, "desc": ev.desc,
                "task_type": ev.task_type, "tool_use_id": ev.tool_use_id}
    if isinstance(ev, TaskProgress):
        return {"type": "task_progress", "task_id": ev.task_id, "desc": ev.desc,
                "usage": ev.usage, "last_tool_name": ev.last_tool_name}
    if isinstance(ev, TaskNotification):
        return {"type": "task_notification", "task_id": ev.task_id, "status": ev.status,
                "summary": ev.summary, "usage": ev.usage}
    if isinstance(ev, MirrorError):
        return {"type": "mirror_error", "error": ev.error}
    if isinstance(ev, HookEvent):
        return {"type": "hook_event", "phase": ev.phase, "name": ev.name}
    if isinstance(ev, UsageSnapshot):
        return {"type": "usage_snapshot", "memory_id": ev.memory_id,
                "input": ev.input_tokens, "cache_read": ev.cache_read_tokens,
                "cache_creation": ev.cache_creation_tokens, "output": ev.output_tokens,
                "total": ev.total_tokens}
    if isinstance(ev, TurnEnd):
        return _turn_end_dict(ev)
    if isinstance(ev, RateLimit):
        return {"type": "rate_limit", "info": ev.info}     # 限流信息 → UI 可提示(用户相关)
    if isinstance(ev, Checkpoint):
        return {"type": "checkpoint", "user_message_id": ev.user_message_id}   # 文件检查点 → 该轮可回退
    if isinstance(ev, ErrorEvent):
        return {"type": "error", "message": ev.message}
    if isinstance(ev, AssistantText):
        return {"type": "text_delta", "text": ev.text}      # 零 delta 轮的【回落】:agent 仅在本轮无 text_delta 时才送来 → 复用流式通道,前端零新分支(R-V/V2)
    if isinstance(ev, AssistantThinking):
        return {"type": "thinking_delta", "text": ev.text}
    # 故意不转发:
    #   SystemEvent(init/status/thinking_tokens…)= CLI 遥测噪音,思考时每 token 一条会刷屏,非对话内容。
    #   (AssistantText/AssistantThinking 已上移有条件转发:仅 agent 在零 delta 轮回落时才送来,非恒不转发。)
    return None


# ----------------------------- SSE 工具 -----------------------------
def sse(d: dict) -> str:
    # default=str:rate_limit/system 等事件可能带非 JSON 原生对象 → 兜底字符串化, 永不让一帧崩掉整流。
    return f"data: {json.dumps(d, ensure_ascii=False, default=str)}\n\n"


_bg_tasks: set = set()


def _bg_done(task: "asyncio.Task") -> None:
    """后台任务完成回调:摘引用 + 异常留证据(不静默吞,与 reaper 口径统一)。"""
    _bg_tasks.discard(task)
    try:
        exc = task.exception()
    except asyncio.CancelledError:
        return                                   # 正常取消,无需告警
    if exc is not None:
        _log.warning("后台任务异常 name=%s: %s", task.get_name(), exc)


def fire(coro) -> None:
    """脱离当前任务跑一个协程到底(持引用防 GC)。

    用于 SSE 断连时打断当前轮:gen 的 finally 在任务被取消的上下文里,直接 await 会被一并取消
    导致 interrupt 跑不完 → 后端没真停。create_task 让 interrupt 在独立任务里完成。"""
    t = asyncio.create_task(coro)
    _bg_tasks.add(t)
    t.add_done_callback(_bg_done)


# ----------------------------- 会话运行时 -----------------------------
_QUEUE_MAX = 512                       # 帧缓冲上限(有界:防慢/断客户端致后端无界增长)
_DROPPABLE = (TextDelta, ThinkingDelta, UsageSnapshot)  # 可降级的中间增量(结构帧 tool/turn_end/done/error 永不丢)
_IDLE_REAP_SEC = 1800                   # 空闲会话回收阈值(30 min):超时无活动且无在途轮 → 关子进程
# 断连宽限(B1 止血):在途轮的 SSE 流已断(无消费者)且无轮询心跳超此秒数 → 中断该轮,
# 不再烧 API 到 30min 空闲回收。有 tab 在看(开流 or bgRunning 轮询心跳)则不杀,不违反 R4。
_STREAM_GRACE_SEC = int(os.environ.get("CLIAGENT_STREAM_GRACE_SEC", "180"))


def _is_droppable(kind: str, payload) -> bool:
    # 仅 text/thinking 增量可丢;done/error/tool/permreq/hook 等结构帧不可丢(终帧必达)。
    return kind == "event" and isinstance(payload, _DROPPABLE)


@dataclass
class _Req:
    prompt: str
    out: FrameChannel                  # 有界帧通道(逻辑层):put 永不阻塞 + 终帧必达 + close 由真断连置位


class Session:
    """一个会话(slot)= 一个 Agent + 一个独占 driver 协程。持 slot_id + 当前 spec/memory/cwd。"""

    def __init__(self, slot_id: str, spec: AgentSpec, memory: str, cwd: str | None,
                 fork_from: str | None = None, provider: dict | None = None):
        self.slot_id = slot_id
        self.spec = spec
        self.memory = memory
        self.cwd = cwd
        self.fork_from = fork_from                          # 一次性分叉提示(memory 物化后即失效)
        self.provider = provider                            # 已解析的提供商定义(None=reclaude 零配)
        self.inbound: asyncio.Queue = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self._current: _Req | None = None                 # 本轮请求(供 hook 推送 + 在途判定)
        self._fatal: str | None = None                    # connect/致命错误
        self._closing = False                             # 关闭中 → ask 立即回终帧, 不进队列(防 A3 假死)
        self._deferred_invalidate = False                 # 改配置时本轮在途 → 标记本轮跑完再失活(不杀在途轮)
        self.last_activity = time.monotonic()             # 空闲回收用(每次 ask 刷新)
        self._pending: dict[str, tuple] = {}              # 待决批准 req_id -> (future, tool_name)
        self._always_allow: set[str] = set()              # 本会话「always 允许」的工具名
        self._perm_seq = 0
        self._live_subs: set[asyncio.Queue] = set()       # R3:会话级 live 订阅(刷新重连续推);有界、前向、无订阅即 no-op
        self.agent = build_agent(spec, memory, cwd, self._emit_hook, self._approve, fork_from, provider)

    @property
    def busy(self) -> bool:
        return self._current is not None                  # 有在途轮 → 不被空闲回收器关掉

    def _emit(self, req: _Req, kind: str, payload) -> None:
        """把一帧投给该请求的帧通道 + 广播给 live 订阅者(刷新重连续推)。永不阻塞、永不抛。"""
        req.out.put(kind, payload)
        self._broadcast_live(kind, payload)

    def _emit_hook(self, payload: dict) -> None:
        """中间件命中时把 hook 事件推回当前这一轮的 SSE 出口(结构帧, 不阻塞)。"""
        req = self._current
        if req is not None:
            req.out.put("hookevent", payload)
            self._broadcast_live("hookevent", payload)

    def _broadcast_live(self, kind: str, payload) -> None:
        """R3:把一帧【前向】广播给所有 live 订阅者。有界(满则丢最旧,transcript 兜底)、永不阻塞。
        无订阅 → no-op(不写无人队列,不回退断连黑洞防泄漏的已根治成果)。
        遍历 tuple 快照:免疫"遍历中 discard"(且循环体禁 await,保持原子)。"""
        for q in tuple(self._live_subs):
            if q.full():
                try: q.get_nowait()          # 丢最旧,保最新(终帧/续写优先到达)
                except Exception: pass        # noqa: BLE001
            try: q.put_nowait((kind, payload))
            except Exception: pass            # noqa: BLE001

    def _close_live_subs(self) -> None:
        """R3:会话不再产出(close)→ 给每个 live 订阅广播终帧解挂(F1:避免订阅永久挂在 get() 泄漏)。"""
        self._broadcast_live("done", None)

    async def subscribe_live(self):
        """R3:订阅当轮 live 帧(前向,从订阅时刻起)。历史靠前端 transcript 回填,这里只续推新帧;
        收到 done 即结束(本轮跑完 / 会话关闭)。客户端断开 → finally 摘除订阅(不泄漏)。"""
        q: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAX)
        self._live_subs.add(q)
        try:
            while True:
                kind, payload = await q.get()
                yield kind, payload
                if kind == "done":
                    return
        finally:
            self._live_subs.discard(q)

    async def _approve(self, tool_name: str, tool_input) -> bool:
        """交互式逐工具批准:本会话 always 直接放行;否则发 permreq(入 _pending)经 SSE/广播问用户、await 决策。
        R3:permreq 一律入 _pending —— 刷新断连后经 runtime_snapshot(list_pending_permissions)重建卡片,
        live 广播只是"更快到达"的优化,不作"是否发 permreq"的闸门(否则刷新重连间隙的连环权限会被静默拒)。
        真无人应答(关页签/永久断连)由 stream-grace reaper(180s)兜底中断,不靠此处 deny。"""
        if tool_name in self._always_allow:
            return True
        req = self._current
        if req is None:                       # 无在途轮 → 无处发 → 拒(理论上不会到)
            return False
        self._perm_seq += 1
        rid = f"p{self._perm_seq}"
        fut = asyncio.get_event_loop().create_future()
        self._pending[rid] = (fut, tool_name)
        try:
            self._emit(req, "permreq", {"request_id": rid, "tool": tool_name, "input": tool_input})
            return await fut
        finally:
            self._pending.pop(rid, None)

    def resolve_permission(self, request_id: str, decision: str, answer: str | None = None) -> bool:
        """用户点了允许/拒绝/本会话always → 解析对应 future。返回是否命中一个待决项。
        answer 非空 = AskUserQuestion 的选项答案 → 字符串回传(on_permission 转 deny.message 给模型)。"""
        entry = self._pending.get(request_id)
        if not entry:
            return False
        fut, tool_name = entry
        if fut.done():
            return False
        if answer is not None:
            fut.set_result(answer)
        elif decision == "always":
            self._always_allow.add(tool_name)
            fut.set_result(True)
        else:
            fut.set_result(decision == "allow")
        return True

    def list_pending_permissions(self) -> list[dict]:
        """当前未决权限请求快照(只读,不动 future)。重挂时前端据此重建 ActionDock 卡片(R2/L2)。"""
        return [{"request_id": rid, "tool": name}
                for rid, (fut, name) in self._pending.items() if not fut.done()]

    @property
    def inflight(self) -> bool:
        """是否有在途轮(_current 非空)。供 R2 快照判断刷新前的轮是否还在后台跑。"""
        return self._current is not None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            async with self.agent:  # connect 一次, 同一协程驱动全部 chat()
                while True:
                    req = await self.inbound.get()
                    if req is None:
                        break
                    self._current = req
                    try:
                        async for ev in self.agent.chat(req.prompt):
                            self._emit(req, "event", ev)
                    except Exception as e:  # noqa: BLE001
                        self._emit(req, "error", f"{type(e).__name__}: {e}")
                    finally:
                        self._current = None
                        self._emit(req, "done", None)        # 终帧:结构帧必达 → 流必关 → busy 必退
                        if self._deferred_invalidate:        # 改配置时本轮在途 → 此刻(本轮已跑完)再失活
                            self._deferred_invalidate = False
                            fire(manager._invalidate(self.slot_id))   # 独立任务关自己(driver 不能 await 自身)
        except Exception as e:  # noqa: BLE001 — connect 失败/致命: 让所有请求都拿到错误
            self._fatal = f"{type(e).__name__}: {e}"
            while not self.inbound.empty():
                req = self.inbound.get_nowait()
                if req is not None:
                    req.out.put("error", self._fatal)
                    req.out.put("done", None)

    async def ask(self, prompt: str) -> "_Req":
        self.last_activity = time.monotonic()
        out = FrameChannel(_QUEUE_MAX, _is_droppable)   # 有界帧通道:put 不阻塞 + 终帧必达
        req = _Req(prompt, out)
        if self._fatal is not None or self._closing:    # 死/关闭中会话 → 立即回终帧, 不进队列(防假死)
            out.put("error", self._fatal or "会话已关闭")
            out.put("done", None)
            return req
        await self.inbound.put(req)
        return req

    async def interrupt(self) -> None:
        """打断当前在途轮, 但保留会话(driver 继续活, 可接下一条)。= 终端 ESC(用户显式停)。
        注: 文本流式途中打断 0s 生效;极早期(出字前)CLI 可能不立即响应, 再按一次即可。"""
        try:
            await self.agent.interrupt()
        except Exception:  # noqa: BLE001 — 无在途轮等情形, 不应 500
            pass

    async def interrupt_if_current(self, req: "_Req") -> None:
        """仅当 req 就是当前在途轮才打断(SSE 断连专用):防同一会话另一请求的断连误杀正在跑的轮(A1)。"""
        if req is self._current:
            await self.interrupt()

    async def rewind(self, user_message_id: str) -> None:
        """把被跟踪文件回退到某检查点(控制面 rewind_files)。会话/历史不变, 仅文件改动被撤销。"""
        await self.agent.rewind_files(user_message_id)

    async def stop_task(self, task_id: str) -> None:
        """直接强杀一个在途 task(后台 shell=local_bash 或子代理)。控制面, 不持 turn 锁
        → 主 Agent 跑轮时也能停。停完 CLI 自动发 task_notification(stopped) 经消息流回流。"""
        await self.agent.stop_task(task_id)

    async def close(self) -> None:
        self._closing = True   # 先封口:之后到来的 ask 直接回终帧, 不进将死的队列(A3)
        self._close_live_subs()  # R3/F1:先给 live 订阅广播终帧解挂(空闲会话被关时本轮无 done 广播,防订阅泄漏)
        # 先打断在途轮(控制面, 不持 turn 锁)让 driver 立即返回去读 None。
        try:
            await self.agent.interrupt()
        except Exception:  # noqa: BLE001
            pass
        await self.inbound.put(None)
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=10)
            except Exception:  # noqa: BLE001
                self._task.cancel()
        # 排空残余排队请求:给每个未处理的 req 补终帧, 否则其 SSE 永久挂起(A2 假死根治)。
        while not self.inbound.empty():
            try:
                req = self.inbound.get_nowait()
            except Exception:  # noqa: BLE001
                break
            if req is not None:
                req.out.put("error", "会话已关闭")
                req.out.put("done", None)


class SlotCwdConflict(Exception):
    """同一 slot_id 在不同项目目录被请求(通常因复制了含 .pp 的项目目录,slot_id 被复制而非重新生成)。
    该 slot 已在 live_cwd 活动 → fail-closed 拒绝在 req_cwd 复用,防串到错目录的会话/转写。映射 HTTP 409。"""

    def __init__(self, slot_id: str, live_cwd: str, req_cwd: str | None):
        self.slot_id, self.live_cwd, self.req_cwd = slot_id, live_cwd, req_cwd
        super().__init__(f"会话 {slot_id} 正在另一个项目目录活动({live_cwd}),不能在 {req_cwd} 复用")


class SessionManager:
    """业务层:只持**运行时**活会话(按 slot id)。spec/memory 的家在 workbench 配置文件(SoT)。

    不再有 _specs —— 要建/重建一个 Session, 都由业务层携带 cwd, 从 workbench.get(cwd, slot_id) 取 spec/memory。"""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}   # slot_id -> 活 Session
        self._lock = asyncio.Lock()
        self._reaper: asyncio.Task | None = None

    def _owned(self, slot_id: str, cwd: str | None) -> Session | None:
        """会话归属【唯一守卫】(R-B · 调用方须持 self._lock)。所有按 slot 寻址(get + 全部控制/查询)
        统一经此,消灭裸 _sessions.get:
          · 死实例(_fatal)→ pop 驱逐,返 None(触发重建);
          · 两侧均有 cwd 且 project_paths._norm 不一致(复制 .pp 致同 slot_id 落两项目)→ raise SlotCwdConflict;
          · 否则返 Session|None。比对必经 _norm(规范化路径,防尾斜杠/分隔符差异误判)。"""
        s = self._sessions.get(slot_id)
        if s is not None and s._fatal is not None:
            self._sessions.pop(slot_id, None)   # 驱逐死会话, 下次重建重试(修复 #2)
            return None
        if s is not None and s.cwd and cwd and project_paths._norm(s.cwd) != project_paths._norm(cwd):
            raise SlotCwdConflict(slot_id, s.cwd, cwd)
        return s

    async def get(self, slot_id: str, cwd: str | None) -> Session:
        """取/懒建活会话。cwd 由调用方(业务层)携带 —— 不再全局扫描(.pp/ 落点)。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)       # 归属守卫:别项目→SlotCwdConflict;死实例→None 触发重建
            if s is None:
                slot = await workbench.get(cwd, slot_id)
                if slot is None:
                    raise workbench.SlotNotFound(slot_id)
                spec = AgentSpec(**(slot.get("spec") or {}))
                provider = None
                if spec.provider_id:                       # 引用了某 provider
                    provider = provider_store.get(spec.provider_id)
                    if provider is None:                   # 但该 provider 已失踪 → fail-closed,不静默降级默认后端
                        raise provider_store.ProviderNotFound(spec.provider_id)
                s = Session(slot_id, spec, slot["memory"], cwd, slot.get("fork_from"), provider)
                s.start()
                self._sessions[slot_id] = s
            return s

    async def _invalidate(self, slot_id: str) -> None:
        """失活活会话(关子进程)。**live = SoT 纯投影**(P0-6 事务):变更只提交到 workbench(SoT),
        活实例失活,下次 chat 由 get() 从 SoT 懒重建(resume 当前记忆保历史)。物理上不可能与 SoT 发散
        → 消灭"配置说A/活实例B/UI以为C"和重配 TOCTOU(D8-3/4)。"""
        async with self._lock:
            s = self._sessions.pop(slot_id, None)
        if s:
            await s.close()

    async def configure(self, slot_id: str, cwd: str | None, spec: AgentSpec) -> None:
        """改参数 = 提交 SoT → 失活 live(下次 chat 从 SoT 重建)。
        **在途轮不杀**:该会话正在跑一轮 → 只写 SoT + 标记延迟失活, 让本轮自然跑完, driver 在轮末 close
        → 下一条消息从 SoT 重建(新配置生效)。空闲则立即失活。"""
        spec = spec.model_copy(update={"cwd": cwd})   # cwd 创建期定型, 重配保留
        _check_tool_gate(spec)                        # P0-2:block 钩子 + bypass 共存 → 拒(不写 SoT)
        await workbench.update_spec(cwd, slot_id, spec.model_dump())   # 提交 SoT(立即持久);不存在 → SlotNotFound
        async with self._lock:
            s = self._owned(slot_id, cwd)
            if s is not None and s.busy:
                s._deferred_invalidate = True         # 本轮跑完再失活(见 Session._run finally)
                return
        await self._invalidate(slot_id)               # 空闲 → 立即失活, 下轮重建

    async def set_memory(self, slot_id: str, cwd: str | None, memory: str) -> None:
        """换记忆(/resume)= 提交 SoT(互斥校验)→ 失活 live。"""
        await workbench.set_memory(cwd, slot_id, memory)   # 提交 SoT;占用 → MemoryBusy;不存在 → SlotNotFound
        await self._invalidate(slot_id)

    async def apply_permission_live(self, slot_id: str, cwd: str | None, mode: str) -> bool:
        """热切权限模式(控制面 set_permission_mode,不重启)。返回是否真热切成功(P0-3 失败可见)。
        - 无活子进程 → False(无需热切, 下次 chat 从 SoT 重建即生效)。
        - 有活子进程但热切抛错 → **失活该陈旧实例**(下次从 SoT 重建), 返回 False —— 绝不留"活实例还用旧值"。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        try:
            await s.agent.set_permission_mode(mode)
            return True
        except Exception:  # noqa: BLE001 — 热切失败 → 丢弃陈旧活实例(否则 SoT/UI 说新值而活 Agent 仍旧值)
            await self._invalidate(slot_id)
            return False

    async def apply_model_live(self, slot_id: str, cwd: str | None, model: str | None) -> bool:
        """热切模型(控制面 set_model,不重启,下一轮生效)。返回是否真热切成功(P0-3 失败可见)。
        语义同 apply_permission_live:无活实例 → False;热切抛错 → 失活陈旧实例 + False。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        try:
            await s.agent.set_model(model or None)
            return True
        except Exception:  # noqa: BLE001 — 热切失败 → 丢弃陈旧活实例, 下次从 SoT 重建
            await self._invalidate(slot_id)
            return False

    async def resolve_permission(self, slot_id: str, cwd: str | None, request_id: str, decision: str, answer: str | None = None) -> bool:
        """把用户的逐工具批准决策(allow/deny/always)或 AskUserQuestion 答案送给活会话。无活会话则忽略。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        return s.resolve_permission(request_id, decision, answer) if s else False

    async def interrupt(self, slot_id: str, cwd: str | None) -> None:
        """打断该会话在途轮(不关会话)。无活子进程则忽略。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s:
            await s.interrupt()

    async def rewind(self, slot_id: str, cwd: str | None, user_message_id: str) -> bool:
        """文件回退到某检查点。需活会话(检查点跟踪在活子进程里)。无活会话 → False。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        await s.rewind(user_message_id)
        return True

    async def stop_task(self, slot_id: str, cwd: str | None, task_id: str) -> bool:
        """直接强杀活会话里的一个在途 task(后台 shell / 子代理)。无活会话 → False
        (任务必在活子进程里;无活实例即任务早不存在)。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        await s.stop_task(task_id)
        return True

    # ---- 控制面只读查询 / MCP 热切(需活会话;无活会话返回空/False)----
    async def get_context_usage(self, slot_id: str, cwd: str | None) -> dict:
        """精确上下文用量(= /context;含 isAutoCompactEnabled/autoCompactThreshold 给前端只读显示)。无活会话 → {}。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return {}
        return await s.agent.get_context_usage() or {}

    async def live_session(self, slot_id: str, cwd: str | None) -> "Session | None":
        """R3:取活会话(peek,不重建)。无活会话 → None。供 events 端点订阅 live 帧续流。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is not None:
            s.last_activity = time.monotonic()   # 订阅续流也算"有人看"(观看心跳,不被宽限期中断)
        return s

    async def runtime_snapshot(self, slot_id: str, cwd: str | None) -> dict:
        """运行态一次性快照(R2:刷新/重挂时前端从后端真相重建,不靠会丢的本地副本)。
        含:在途轮 inflight + 未决权限 + 精确上下文 + MCP 健康。无活会话 → inflight=False + 空。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return {"inflight": False, "pendingPerms": [], "tasks": [], "context": {}, "mcpServers": []}
        s.last_activity = time.monotonic()   # 观看心跳(B1):刷新重挂/bgRunning 轮询经此 → 在途轮有人看就不被宽限期中断
        inflight = s.inflight
        pending = s.list_pending_permissions()      # 纯内存读, 任何时候安全
        tasks = s.agent.list_active_tasks()         # 活跃子代理/后台shell, 纯内存读, 在途也安全(L3 刷新重建 dock)
        # SDK 控制查询(get_context_usage/get_mcp_status)与在途轮的消息流抢同一 CLI 连接 →
        # 只在【空闲】时拉;在途时只回 inflight+pending+tasks(前端轮末会再拉精确上下文)。
        ctx: dict = {}
        mcp: list = []
        if not inflight:
            try:
                ctx = await s.agent.get_context_usage() or {}
            except Exception:  # noqa: BLE001
                ctx = {}
            try:
                mcp = (await s.agent.get_mcp_status() or {}).get("mcpServers", [])
            except Exception:  # noqa: BLE001
                mcp = []
        return {"inflight": inflight, "pendingPerms": pending, "tasks": tasks, "context": ctx, "mcpServers": mcp}

    async def get_mcp_status(self, slot_id: str, cwd: str | None) -> dict:
        """各 MCP 实时状态。无活会话 → 空列表。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        return await s.agent.get_mcp_status() if s else {"mcpServers": []}

    async def get_server_info(self, slot_id: str, cwd: str | None) -> dict:
        """活会话 server 信息(commands/output_styles 等,= 活 Agent 缓存的 init 结果)。无活会话 → {}。S5。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        return await s.agent.get_server_info() if s else {}

    async def list_subagents(self, slot_id: str, cwd: str | None) -> list:
        async with self._lock:
            s = self._owned(slot_id, cwd)
        return await s.agent.list_subagents() if s else []

    async def get_subagent_messages(self, slot_id: str, cwd: str | None, agent_id: str) -> list:
        async with self._lock:
            s = self._owned(slot_id, cwd)
        return await s.agent.get_subagent_messages(agent_id) if s else []

    async def reconnect_mcp(self, slot_id: str, cwd: str | None, name: str) -> bool:
        """热重连某 MCP(不重启会话)。无活会话或失败 → False。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        try:
            await s.agent.reconnect_mcp_server(name)
            return True
        except Exception:  # noqa: BLE001 — 单个 MCP 重连失败不影响会话
            return False

    async def toggle_mcp(self, slot_id: str, cwd: str | None, name: str, enabled: bool) -> bool:
        """热启停某 MCP(不重启会话)。无活会话或失败 → False。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)
        if s is None:
            return False
        try:
            await s.agent.toggle_mcp_server(name, enabled)
            return True
        except Exception:  # noqa: BLE001
            return False

    async def close_session(self, slot_id: str, cwd: str | None) -> None:
        """关掉在途子进程(**保留** workbench 记录 + 转写),用于卸载页签/关页。"""
        async with self._lock:
            s = self._owned(slot_id, cwd)        # 守卫先于 pop:别项目→SlotCwdConflict,不误删别项目会话
            if s is not None:
                self._sessions.pop(slot_id, None)
        if s:
            await s.close()

    # ---- 空闲会话回收(P1-7:子进程不再只靠前端 beforeunload best-effort 关)----
    def start_reaper(self) -> None:
        if self._reaper is None:
            self._reaper = asyncio.create_task(self._reap_loop())

    def _reap_select(self, now: float) -> tuple[list, list]:
        """选回收对象(单一信源 · 可单测)。调用方须持 self._lock。
        返回 (victims, abandoned):
          victims  = 空闲超 30min 的会话 → pop 出登记簿待 close(关子进程)。
          abandoned= 在途轮但 SSE 流已断(无消费者)且无轮询心跳超宽限的会话 → 待 interrupt 止血(B1)。
                     会话留存(结果已落 transcript,下轮可续);开流 or bgRunning 轮询心跳的轮被 out.closed/心跳排除,不误杀。"""
        stale = [sid for sid, s in self._sessions.items()
                 if not s.busy and (now - s.last_activity) > _IDLE_REAP_SEC]
        victims = [self._sessions.pop(sid) for sid in stale]
        abandoned = [s for s in self._sessions.values()
                     if s.inflight and s._current is not None and s._current.out.closed
                     and (now - s.last_activity) > _STREAM_GRACE_SEC]
        return victims, abandoned

    async def _reap_loop(self) -> None:
        while True:
            await asyncio.sleep(120)
            now = time.monotonic()
            async with self._lock:
                victims, abandoned = self._reap_select(now)
            for s in victims:                 # 关子进程(保留 workbench 记录 → 下次 chat 懒重建续接)
                try:
                    await s.close()
                except Exception:  # noqa: BLE001
                    pass
            for s in abandoned:               # 仅中断在途轮(控制面 interrupt),会话留存
                try:
                    await s.agent.interrupt()
                except Exception as e:  # noqa: BLE001 — 不让一个会话的中断失败卡停整个回收循环,但不静默吞:留证据
                    _log.warning("reaper 中断被遗弃在途轮失败 slot=%s: %s", s.slot_id, e)

    async def shutdown(self) -> None:
        if self._reaper is not None:
            self._reaper.cancel()
        for s in list(self._sessions.values()):
            await s.close()


class InvalidDirectory(Exception):
    """目录无效 → 端点 400。"""


class UploadRejected(Exception):
    """上传被拒(体积/类型/编码/文件名超限)→ 端点 400(受控错误, 非 500)。"""


class ToolGateViolation(Exception):
    """安全门禁冲突(P0-2):存在 block 安全中间件却用"非交互门禁"权限模式 → 拒(端点 409)。

    只有 default/acceptEdits/plan 确定走 can_use_tool/PreToolUse, block 才真正生效;
    其余模式(bypassPermissions / auto / dontAsk / 未来新模式)下门禁可能不触发, block 被静默绕过 ——
    绝不能让用户以为 on_tool_pre+block 仍是安全边界。配置层直接拒绝, 不靠 UI 警告。"""


# R1 白名单补集:只有这三种模式确定走门禁。其余一律视为"可能绕过门禁",
# 与 block 共存即拒 —— fail-closed,杜绝黑名单枚举遗漏(auto/未来模式自动落入拒绝侧)。
_GATED_SAFE_MODES = {"default", "acceptEdits", "plan"}


def _check_tool_gate(spec: AgentSpec) -> None:
    has_block = any(getattr(h, "action", None) == "block" for h in (spec.hooks or []))
    if has_block and (spec.permission_mode or "default") not in _GATED_SAFE_MODES:
        raise ToolGateViolation(
            f"存在 block 安全中间件时不可用 {spec.permission_mode}:该模式下工具门禁可能不触发, "
            "block 会被静默绕过。请改用 default/acceptEdits/plan,或移除 block 规则。"
        )


# 附件限额(P1-1):可经 env 调;默认 25MB、文件名 ≤255、扩展名白名单(图片 + 文本/代码/数据/文档)。
_MAX_ATTACH_BYTES = int(os.environ.get("CLIAGENT_MAX_UPLOAD_MB", "25")) * 1024 * 1024
_ALLOWED_ATTACH_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg",                       # 图片
    ".txt", ".md", ".json", ".csv", ".tsv", ".log", ".yaml", ".yml", ".toml",       # 文本/数据
    ".ini", ".xml", ".html", ".css", ".pdf",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".sql",  # 代码
}


# 可选硬白名单(P0-1):设了 CLIAGENT_WORKSPACE_ROOT 则新建会话/上传的 cwd 必须落其下;默认不限。
_WORKSPACE_ROOT = os.environ.get("CLIAGENT_WORKSPACE_ROOT") or None


def _enforce_workspace(abspath: str) -> None:
    if not _WORKSPACE_ROOT:
        return
    # resolve()+parents 语义判定(消解 ~/./../symlink),与 file_browser._safe 同口径;
    # 不用 commonpath 字符串前缀(/a/user 会误判 /a/user123 在其下)。
    root = Path(_WORKSPACE_ROOT).expanduser().resolve()
    target = Path(abspath or "").expanduser().resolve()
    if target != root and root not in target.parents:
        raise InvalidDirectory(f"目录不在允许的工作区根之下:{root}")


class WorkbenchService:
    """业务层**唯一关口**:工作台所有会话/项目操作收口于此。

    HTTP 端点只一行调用本服务,**不再直连** store/workbench(消除越级,红线7)。
    互斥/事务/错误转译/校验都在这一层,后续鉴权也挂这层。"""

    def __init__(self, manager: "SessionManager"):
        self._m = manager

    # ---- 会话(slot)----
    @staticmethod
    def _with_memory_titles(sessions: list[dict], cwd: str | None) -> list[dict]:
        """给每个 slot 注入其记忆标题(memory_title);空白/无记忆 → None。
        卡片首屏直出真标题,不再靠 recent 异步二次跳(数据源唯一)。同步读 transcript head/tail,
        必须在 to_thread 里调用(见 list_sessions),不阻塞事件循环。"""
        out = []
        for s in sessions:
            mem = s.get("memory")
            info = store.get_info(mem, cwd) if mem else None
            out.append({**s, "memory_title": (info or {}).get("title")})
        return out

    async def list_sessions(self, cwd: str | None) -> dict:
        data = await workbench.load(cwd)
        sessions = await asyncio.to_thread(self._with_memory_titles, data["sessions"], cwd)
        return {"sessions": sessions, "active_id": data.get("active_id")}

    async def create(self, cwd: str | None, spec: AgentSpec, title: str | None) -> dict:
        v = store.validate_dir(cwd or "")
        if not v["ok"]:
            raise InvalidDirectory(v.get("error", "目录无效"))
        _enforce_workspace(v["abspath"])         # 可选硬白名单(P0-1)
        spec = spec.model_copy(update={"cwd": v["abspath"]})
        _check_tool_gate(spec)                   # P0-2:block 钩子 + bypass 共存 → 拒(不建会话)
        slot = await workbench.create(v["abspath"], spec.model_dump(), title)
        return {"session": slot, "cwd": v["abspath"]}

    async def patch(self, slot_id: str, cwd: str | None, spec: AgentSpec | None, title: str | None) -> dict:
        if title is not None:
            await workbench.rename(cwd, slot_id, title)
        if spec is not None:
            await self._m.configure(slot_id, cwd, spec)   # 写 SoT + 失活 live(纯投影)
        slot = await workbench.get(cwd, slot_id)
        if slot is None:
            raise workbench.SlotNotFound(slot_id)
        return {"session": slot}

    async def switch_memory(self, slot_id: str, cwd: str | None, memory: str) -> dict:
        await self._m.set_memory(slot_id, cwd, memory)   # MemoryBusy / SlotNotFound 透传
        return {
            "session": await workbench.get(cwd, slot_id),
            "messages": store.get_messages(memory, directory=cwd),
        }

    async def fork(self, slot_id: str, cwd: str | None, title: str | None) -> dict:
        """从某会话分叉出新会话(继承历史 + 参数,独立 transcript)。"""
        src = await workbench.get(cwd, slot_id)
        if src is None:
            raise workbench.SlotNotFound(slot_id)
        _check_tool_gate(AgentSpec(**(src.get("spec") or {})))   # R1-c:防御一致性(门禁翻新后复查源 spec)
        slot = await workbench.fork(cwd, slot_id, title)   # SlotNotFound 透传
        return {"session": slot, "cwd": cwd}

    async def delete(self, slot_id: str, cwd: str | None) -> dict:
        await self._m.close_session(slot_id, cwd)        # 关活子进程
        await workbench.delete(cwd, slot_id)             # 删记录(transcript 不动)
        return {"ok": True}

    async def messages(self, slot_id: str, cwd: str | None) -> dict:
        slot = await workbench.get(cwd, slot_id)
        if slot is None:
            raise workbench.SlotNotFound(slot_id)
        return {"session": slot, "cwd": cwd, "messages": store.get_messages(slot["memory"], directory=cwd)}

    async def hydrate(self, slot_id: str, cwd: str | None) -> dict:
        """一次水合(归一):并发取『对话 + 运行态』,刷新/重挂单端点到位,根治分批跳。
        复用底层 store.get_messages(R1,包 to_thread 防阻塞)‖ runtime_snapshot(R2)。
        错误如实抛(不吞、不半空回落):前端 loading → 错误态显示(铁律1/8)。"""
        slot = await workbench.get(cwd, slot_id)
        if slot is None:
            raise workbench.SlotNotFound(slot_id)
        messages, runtime = await asyncio.gather(
            asyncio.to_thread(store.get_messages, slot["memory"], cwd),
            self._m.runtime_snapshot(slot_id, cwd),
        )
        return {"session": slot, "cwd": cwd, "messages": messages, "runtime": runtime}

    async def set_active(self, slot_id: str, cwd: str | None) -> dict:
        await workbench.set_active(cwd, slot_id)
        return {"ok": True}

    async def set_permission(self, slot_id: str, cwd: str | None, mode: str) -> dict:
        """改授权模式:写 SoT(spec.permission_mode)+ **热切**应用到活会话(不重启)。
        权限是可热切参数 → 不走 close+重建,体验更顺;SoT 与 live 都更新,保持一致。"""
        slot = await workbench.get(cwd, slot_id)
        if slot is None:
            raise workbench.SlotNotFound(slot_id)
        spec = AgentSpec(**(slot.get("spec") or {}))
        spec.permission_mode = mode or None
        _check_tool_gate(spec)                                        # P0-2:block 钩子 + bypass 共存 → 拒
        await workbench.update_spec(cwd, slot_id, spec.model_dump())   # 提交 SoT
        live = await self._m.apply_permission_live(slot_id, cwd, mode)    # 热切;失败可见(P0-3)
        # live_applied=False:无活实例或热切失败已失活 → 下一轮 chat 从 SoT 重建生效(不谎称已即时生效)
        return {"session": await workbench.get(cwd, slot_id), "live_applied": live}

    async def set_model(self, slot_id: str, cwd: str | None, model: str | None) -> dict:
        """改模型:写 SoT(spec.model)+ **热切**应用到活会话(不重启,下一轮生效)。
        模型同权限属可热切参数 → 不走 close+重建;SoT 与 live 都更新,保持一致。"""
        slot = await workbench.get(cwd, slot_id)
        if slot is None:
            raise workbench.SlotNotFound(slot_id)
        spec = AgentSpec(**(slot.get("spec") or {}))
        spec.model = model or None
        await workbench.update_spec(cwd, slot_id, spec.model_dump())   # 提交 SoT
        live = await self._m.apply_model_live(slot_id, cwd, model)        # 热切;失败可见(P0-3)
        return {"session": await workbench.get(cwd, slot_id), "live_applied": live}

    # ---- 运行时 ----
    async def open_runtime(self, slot_id: str, cwd: str | None) -> "Session":
        return await self._m.get(slot_id, cwd)

    async def interrupt(self, slot_id: str, cwd: str | None) -> dict:
        await self._m.interrupt(slot_id, cwd)
        return {"ok": True}

    async def resolve_permission(self, slot_id: str, cwd: str | None, request_id: str, decision: str, answer: str | None = None) -> dict:
        return {"ok": await self._m.resolve_permission(slot_id, cwd, request_id, decision, answer)}

    async def rewind(self, slot_id: str, cwd: str | None, user_message_id: str) -> dict:
        """文件回退到检查点。ok=False 表示无活会话(检查点已随子进程回收 → 无法回退)。"""
        return {"ok": await self._m.rewind(slot_id, cwd, user_message_id)}

    async def stop_task(self, slot_id: str, cwd: str | None, task_id: str) -> dict:
        """直接强杀一个在途 task(后台 shell / 子代理)。ok=False 表示无活会话(任务早不存在)。
        停完 CLI 自动回 task_notification(stopped) 经 SSE 流回前端。"""
        return {"ok": await self._m.stop_task(slot_id, cwd, task_id)}

    async def get_context_usage(self, slot_id: str, cwd: str | None) -> dict:
        """精确上下文用量(= /context)。无活会话 → usage 为空 dict。"""
        return {"usage": await self._m.get_context_usage(slot_id, cwd)}

    async def runtime_snapshot(self, slot_id: str, cwd: str | None) -> dict:
        """运行态快照(R2:重挂从后端真相重建)。无活会话 → inflight=False。"""
        return await self._m.runtime_snapshot(slot_id, cwd)

    async def live_session(self, slot_id: str, cwd: str | None) -> "Session | None":
        """R3:取活会话(peek)供 events 端点订阅 live 续流。无活会话 → None。"""
        return await self._m.live_session(slot_id, cwd)

    async def get_mcp_status(self, slot_id: str, cwd: str | None) -> dict:
        """各 MCP 实时状态(健康灯用)。无活会话 → 空列表。"""
        return await self._m.get_mcp_status(slot_id, cwd)

    async def reconnect_mcp(self, slot_id: str, cwd: str | None, name: str) -> dict:
        return {"ok": await self._m.reconnect_mcp(slot_id, cwd, name)}

    async def toggle_mcp(self, slot_id: str, cwd: str | None, name: str, enabled: bool) -> dict:
        return {"ok": await self._m.toggle_mcp(slot_id, cwd, name, enabled)}

    async def list_subagents(self, slot_id: str, cwd: str | None) -> dict:
        return {"subagents": await self._m.list_subagents(slot_id, cwd)}

    async def get_subagent_messages(self, slot_id: str, cwd: str | None, agent_id: str) -> dict:
        return {"messages": await self._m.get_subagent_messages(slot_id, cwd, agent_id)}

    async def server_info(self, slot_id: str, cwd: str | None) -> dict:
        """活会话 server 信息(S5:经活 Agent,消灭临时 client 越层)。无活会话 → {}。"""
        return await self._m.get_server_info(slot_id, cwd)

    # ---- 会话 transcript 级写操作(S2:store 纯函数 + 错误转译。区别于 slot 级 create/fork/delete)----
    async def fork_transcript(self, session_id: str, cwd: str | None, up_to: str | None, title: str | None) -> dict:
        """从 transcript 任意点拉独立分支(新 uuid,父不变)。"""
        return store.fork_transcript(session_id, directory=cwd, up_to_message_id=up_to, title=title)

    async def rename_transcript(self, session_id: str, cwd: str | None, title: str) -> dict:
        store.rename_transcript(session_id, title, directory=cwd)
        return {"ok": True}

    async def tag_transcript(self, session_id: str, cwd: str | None, tag: str | None) -> dict:
        store.tag_transcript(session_id, tag, directory=cwd)
        return {"ok": True}

    async def delete_transcript(self, session_id: str, cwd: str | None) -> dict:
        """**硬删**单条 transcript(不可逆)。前端需二次确认。"""
        store.delete_transcript(session_id, directory=cwd)
        return {"ok": True}

    async def close_runtime(self, slot_id: str, cwd: str | None) -> dict:
        await self._m.close_session(slot_id, cwd)
        return {"ok": True}

    # ---- 只读编排收口(替代端点直连 store)----
    async def projects(self, limit: int) -> dict:
        return {"projects": store.list_projects(limit=limit)}

    async def delete_project(self, cwd: str | None) -> dict:
        # 物理删除项目对话历史目录(~/.claude/projects/<key>/)。不碰用户项目目录的 .pp/。
        return store.delete_project(cwd)

    async def recent(self, cwd: str | None, limit: int) -> dict:
        # 后端算"记忆被哪个会话占用"(互斥业务规则归后端,UI 只渲染 status,P1-5)。
        tasks = store.list_recent(directory=cwd, limit=limit)
        owner = {s["memory"]: s.get("title") for s in (await workbench.load(cwd))["sessions"]}
        for t in tasks:
            t["occupied_by"] = owner.get(t.get("session_id"))   # 占用它的会话标题, 空闲则 None
        return {"tasks": tasks}

    async def save_attachment(self, cwd: str | None, name: str, data: str) -> dict:
        """存上传文件到 <cwd>/.pp/attachments/,返回路径(Agent 之后用 Read 工具查看,= 多模态输入)。

        P1-1 服务端硬约束(不靠前端):文件名长度、扩展名白名单、解码体积上限、合法 base64(非法 → 受控 400)。"""
        v = store.validate_dir(cwd or "")
        if not v["ok"]:
            raise InvalidDirectory(v.get("error", "目录无效"))
        _enforce_workspace(v["abspath"])              # 可选硬白名单(P0-1)
        if not name or len(name) > 255:
            raise UploadRejected("文件名为空或过长(>255)")
        ext = os.path.splitext(name)[1].lower()
        if ext and ext not in _ALLOWED_ATTACH_EXT:    # 无扩展名按文本放行;有则须在白名单
            raise UploadRejected(f"不支持的文件类型:{ext}(仅图片/文本/代码/数据/文档)")
        if data.strip().startswith("data:") and "," in data:
            data = data.split(",", 1)[1]              # 去 data:URL 前缀
        if len(data) > _MAX_ATTACH_BYTES * 1.4:       # base64 约 1.37x;先按串长挡掉超大体, 不进解码
            raise UploadRejected(f"附件过大(上限 {_MAX_ATTACH_BYTES // 1024 // 1024}MB)")
        try:
            raw = base64.b64decode(data, validate=True)
        except Exception as e:                        # noqa: BLE001 — 非法 base64 → 400 而非 500
            raise UploadRejected(f"非法的 base64 数据:{e}") from e
        if len(raw) > _MAX_ATTACH_BYTES:
            raise UploadRejected(f"附件过大(上限 {_MAX_ATTACH_BYTES // 1024 // 1024}MB)")
        d = project_paths.attachments_dir(v["abspath"])
        d.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.\-]", "_", name) or "file"
        p = d / f"{int(time.time() * 1000)}_{safe}"
        p.write_bytes(raw)
        return {"path": str(p), "name": name}

    async def workspace_recent(self) -> dict:
        return {"dirs": store.recent_dirs(20)}

    async def validate_dir(self, path: str) -> dict:
        return store.validate_dir(path)

    async def commands(self) -> dict:
        cmds, error = await _probe_commands()
        # P2-2:返回探测错误 → UI 能区分"确实没命令" vs "探测失败"(不再一律空菜单)。
        return {"commands": cmds, "error": error}


class ProviderService:
    """业务层关口:提供商库 CRUD 收口。HTTP 端点一行调,不直连 provider_store(红线7)。

    读一律走脱敏投影 public()(KEY 不出后端);写做最小默认填充 + 错误转译(ProviderNotFound→404)。
    patch 只更新「显式给出」的字段(None 不覆盖)→ 编辑时省略 api_key 即保留原 KEY(脱敏值无法回填)。"""

    async def list(self) -> dict:
        return {"providers": [provider_store.public(p) for p in provider_store.list_providers()]}

    async def create(self, body: dict) -> dict:
        definition = {k: v for k, v in body.items() if v is not None}
        definition.setdefault("name", "未命名渠道")
        definition.setdefault("mode", "claude")
        return {"provider": provider_store.public(provider_store.create(definition))}

    async def update(self, pid: str, body: dict) -> dict:
        patch = {k: v for k, v in body.items() if v is not None}   # 省略字段=不变(KEY 脱敏不回填)
        return {"provider": provider_store.public(provider_store.update(pid, patch))}

    async def delete(self, pid: str) -> dict:
        # B-精简:删除保持简单。完整性由 get() fail-closed 钉死(删后引用会话激活即 404+真因),
        # 不在此硬拦(会话集无法穷举,硬拦做不到完整且与 get() 冗余)。删前预警走 references()。
        provider_store.delete(pid)
        return {"ok": True}

    async def references(self, pid: str) -> dict:
        """删前尽力预警:扫模板(全集)+ 可达项目(recent_dirs)的会话引用。complete=False。"""
        return await provider_refs.find_references(pid, store.recent_dirs(limit=200))


class TemplateService:
    """业务层关口:Agent 模板库 CRUD 收口。HTTP 端点一行调,不直连 template_store(红线7)。

    模板=全量 spec 蓝图(name 为键,upsert);含 provider_id 引用、不含 KEY → 无需脱敏。
    新建会话时由前端把模板 spec 拷进会话(copy 脱钩),后端只做纯 CRUD。"""

    async def list(self) -> dict:
        return {"templates": template_store.list_templates()}

    async def save(self, name: str, spec: AgentSpec) -> dict:
        return {"template": template_store.save(name, spec.model_dump())}

    async def delete(self, name: str) -> dict:
        template_store.delete(name)
        return {"ok": True}


class ScopeInvalid(Exception):
    """scope 非法(只允许 global / project)→ 端点 400。防止 'GLOBAL'/'xxx' 等错值静默落全局。"""

    def __init__(self, scope: str):
        self.scope = scope
        super().__init__(f"非法 scope:{scope!r}(只允许 global / project)")


def _check_scope(scope: str) -> str:
    if scope not in ("global", "project"):
        raise ScopeInvalid(scope)
    return scope


class SkillService:
    """技能库关口:枚举(全局 + 项目分组)+ CRUD。傻瓜式建目录在 skill_store。

    scope: "global"(~/.claude/skills)| "project"(<cwd>/.claude/skills)。项目 scope 必须带 cwd。"""

    def _root(self, scope: str, cwd: str | None):
        if _check_scope(scope) == "project":
            if not cwd:
                raise InvalidDirectory("项目技能需要项目目录(cwd)")
            return skill_store.project_skills_dir(cwd)
        return skill_store.global_skills_dir()

    async def list(self, cwd: str | None) -> dict:
        proj = skill_store.list_skills(skill_store.project_skills_dir(cwd)) if cwd else []
        return {"global": skill_store.list_skills(skill_store.global_skills_dir()), "project": proj}

    async def save(self, scope: str, cwd: str | None, name: str, description: str, body: str) -> dict:
        return {"skill": skill_store.save(self._root(scope, cwd), name, description, body)}

    async def delete(self, scope: str, cwd: str | None, name: str) -> dict:
        skill_store.delete(self._root(scope, cwd), name)
        return {"ok": True}

    async def sync(self, repo_url: str, subdir: str | None) -> dict:
        # C-iii 单向只读 pull:git clone 阻塞 → 丢线程池,不卡事件循环。落全局技能库。
        return await asyncio.to_thread(skill_sync.pull_skills, repo_url, subdir or None)


class McpInvalid(Exception):
    """粘贴的 MCP JSON 结构/字段非法(校验未通过)→ 端点 400。"""


def _normalize_mcp(config: dict) -> dict:
    """把粘贴的 MCP JSON 归一成 {name: server_config}。接受 {"mcpServers":{...}} 或 {name:config} 两形态。"""
    if not isinstance(config, dict) or not config:
        raise McpInvalid("MCP JSON 必须是非空对象")
    servers = config["mcpServers"] if isinstance(config.get("mcpServers"), dict) else config
    if not isinstance(servers, dict) or not servers:
        raise McpInvalid("未找到任何 MCP server 定义")
    return servers


def _validate_mcp(servers: dict) -> None:
    """全部 server 必须是带 command 或 url 的对象(否则全拒,不半加)。"""
    for name, cfg in servers.items():
        if not isinstance(cfg, dict) or not (cfg.get("command") or cfg.get("url")):
            raise McpInvalid(f"server「{name}」缺少 command 或 url(非法 MCP 配置)")


class McpService:
    """MCP 库关口:枚举(全局 + 项目)+ 粘贴 JSON 校验安装 + 删除。

    scope: "global"(~/.claude.json mcpServers)| "project"(<cwd>/.mcp.json)。写经 store 读-改-写保全其它键。"""

    def _file(self, scope: str, cwd: str | None):
        if _check_scope(scope) == "project":
            if not cwd:
                raise InvalidDirectory("项目 MCP 需要项目目录(cwd)")
            return mcp_store.project_mcp_file(cwd)
        return mcp_store.global_mcp_file()

    async def list(self, cwd: str | None) -> dict:
        proj = mcp_store.list_servers(mcp_store.project_mcp_file(cwd)) if cwd else {}
        return {"global": mcp_store.list_servers(mcp_store.global_mcp_file()), "project": proj}

    async def install(self, scope: str, cwd: str | None, config: dict) -> dict:
        servers = _normalize_mcp(config)
        _validate_mcp(servers)                         # 全部通过才加(否则 McpInvalid,一个不加)
        # 单次事务:一次读-改-写原子替换(全有或全无,杜绝部分 server 写入)
        return {"added": mcp_store.set_servers(self._file(scope, cwd), servers)}

    async def delete(self, scope: str, cwd: str | None, name: str) -> dict:
        mcp_store.delete_server(self._file(scope, cwd), name)
        return {"ok": True}

    async def import_to_project(self, cwd: str | None, names: list[str]) -> dict:
        """从全局 MCP 库继承选中项到项目 .mcp.json:按本项目实路径替换 ${projectDir}/${home} 占位。"""
        if not cwd:
            raise InvalidDirectory("项目 MCP 导入需要项目目录(cwd)")
        g = mcp_store.list_servers(mcp_store.global_mcp_file())
        variables = {"projectDir": str(Path(cwd).expanduser().resolve()), "home": str(Path.home())}
        chosen = {n: mcp_store.substitute_vars(g[n], variables) for n in (names or []) if n in g}
        if not chosen:
            raise McpInvalid("没有可导入的全局 MCP(名字不存在?)")
        mcp_store.set_servers(mcp_store.project_mcp_file(cwd), chosen)
        return {"imported": list(chosen)}

    async def health(self, scope: str, cwd: str | None, name: str) -> dict:
        """真试跑该 MCP server 看能否启动(b 档);阻塞探测走线程池, 不卡事件循环。"""
        cfg = mcp_store.list_servers(self._file(scope, cwd)).get(name)
        if cfg is None:
            raise mcp_store.McpNotFound(name)
        return {"name": name, **(await asyncio.to_thread(mcp_health.check_server, cfg))}


class FileService:
    """项目文件浏览 + 真磁盘 diff 关口(只读)。补齐终端的文件可见性。

    R4:项目级读端点(list_dir/read_file/git_diff/search_files)统一过 workspace 围栏 + to_thread
    (磁盘 IO 不卡事件循环);browse 全机选择器,默认不接围栏,但设了 WORKSPACE_ROOT 时同样受限(SECURITY-01)。"""

    async def list_dir(self, cwd: str | None, sub: str | None) -> dict:
        _enforce_workspace(cwd or "")
        return await asyncio.to_thread(file_browser.list_dir, cwd or "", sub or "")

    async def read_file(self, cwd: str | None, path: str) -> dict:
        _enforce_workspace(cwd or "")
        return await asyncio.to_thread(file_browser.read_file, cwd or "", path)

    async def git_diff(self, cwd: str | None) -> dict:
        _enforce_workspace(cwd or "")
        return await asyncio.to_thread(file_browser.git_diff, cwd or "")   # git 子进程走线程池

    async def browse(self, path: str | None) -> dict:
        # SECURITY-01:设了 WORKSPACE_ROOT 则 browse 也受围栏(消除"配围栏却有端点裸奔");未设维持全机选择器。
        # 空 path:有围栏 → 从围栏根起(home 可能在围栏外),无围栏 → file_browser 默认(home)。
        p = path or ""
        if _WORKSPACE_ROOT:
            p = p or _WORKSPACE_ROOT
            _enforce_workspace(p)
        return await asyncio.to_thread(file_browser.browse, p)

    async def search_files(self, cwd: str | None, q: str | None) -> dict:
        _enforce_workspace(cwd or "")
        return await asyncio.to_thread(file_browser.search_files, cwd or "", q or "")   # 项目内文件模糊搜(@ 补全)


manager = SessionManager()
wb = WorkbenchService(manager)
provider_svc = ProviderService()
file_svc = FileService()
template_svc = TemplateService()
skill_svc = SkillService()
mcp_svc = McpService()


# ----------------------------- CLI 命令探测(缓存) -----------------------------
_commands_cache: tuple[list, str | None] | None = None
_commands_lock = asyncio.Lock()


async def _probe_commands() -> tuple[list, str | None]:
    """探一次 reclaude 暴露的命令清单并缓存(get_server_info().commands)。返回 (命令, 错误原因)。
    命令大多是全局的(内置 + 技能);项目自定义命令的细分留待后续按会话取。"""
    global _commands_cache
    if _commands_cache is not None:
        return _commands_cache
    async with _commands_lock:
        if _commands_cache is not None:
            return _commands_cache
        cmds: list = []
        error: str | None = None
        try:
            from claude_agent_sdk import ClaudeAgentOptions as _O, ClaudeSDKClient as _C
            client = _C(options=_O(cli_path=resolve_cli_path()))
            try:
                await asyncio.wait_for(client.connect(), timeout=15)   # 坏/慢 CLI 不无限卡死锁(与 mcp_health 15s 统一)
                info = (await asyncio.wait_for(client.get_server_info(), timeout=15)) or {}
                cmds = info.get("commands") or []
            finally:
                await client.disconnect()
        except asyncio.TimeoutError:
            error = "TimeoutError: 探测超时(15s)"
        except Exception as e:  # noqa: BLE001 — 探测失败原因回传 UI(不静默成空菜单)
            error = f"{type(e).__name__}: {e}"
        _commands_cache = (cmds, error)
        return _commands_cache
