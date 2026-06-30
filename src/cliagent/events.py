"""库自定义的稳定 UI 事件 + SDK 消息 → AgentEvent 映射。

对外只暴露 AgentEvent, 不暴露 SDK 原始 dataclass (流式消息在 SDK 层是
observe-only, 当遥测/渲染数据正合适)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentEvent:
    type: str = "event"


@dataclass
class TextDelta(AgentEvent):
    text: str = ""
    type: str = "text_delta"


@dataclass
class ThinkingDelta(AgentEvent):
    text: str = ""
    type: str = "thinking_delta"


@dataclass
class AssistantText(AgentEvent):
    """一条完整的 assistant 文本块 (非增量)。"""

    text: str = ""
    type: str = "assistant_text"


@dataclass
class AssistantThinking(AgentEvent):
    """一条完整的 thinking 块 (非增量)。与 ThinkingDelta 分型, 避免 serving 在
    include_partial_messages 下把『流式增量』和『完整块』当同一 type 重复转发。"""

    text: str = ""
    type: str = "assistant_thinking"


@dataclass
class ToolCall(AgentEvent):
    id: str = ""
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)
    parent: str | None = None   # 子代理(sidechain)工具=父 Agent 工具 id;主代理=None(用于 UI 分流)
    server: bool = False        # 服务器侧工具(web_search/web_fetch 等 ServerToolUseBlock)
    type: str = "tool_call"


@dataclass
class ToolResult(AgentEvent):
    tool_use_id: str = ""
    content: Any = None
    is_error: bool | None = None
    parent: str | None = None   # 同 ToolCall.parent
    server: bool = False        # 同 ToolCall.server
    type: str = "tool_result"


@dataclass
class UsageSnapshot(AgentEvent):
    """累计【快照】(非增量):每帧携带当下累计的四项 token 原样【独立】+ 账本总量 + memory_id 记账键。
    四项独立(不再把 cache 合并进 input);total=四项算术和(本轮账本总量,≠上下文占用——占用唯一源是 /context.totalTokens)。
    memory_id 由 agent.chat 回填(=Session.memory 稳定 uuid)。高频, 可降级丢弃。"""

    memory_id: str = ""
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    type: str = "usage_snapshot"


@dataclass
class TurnEnd(AgentEvent):
    subtype: str = ""
    is_error: bool = False
    result: str = ""
    num_turns: int = 0
    duration_ms: int = 0
    total_cost_usd: float | None = None   # 会话(子进程)累计成本;子进程重建会归零
    turn_cost: float | None = None        # 本轮成本 = 本轮 total − 上轮 total(由 agent 算,跨重建安全)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    total_tokens: int = 0                  # 账本总量=四项算术和(≠上下文占用)
    type: str = "turn_end"


@dataclass
class RateLimit(AgentEvent):
    info: Any = None
    type: str = "rate_limit"


@dataclass
class SystemEvent(AgentEvent):
    subtype: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    type: str = "system"


# ---------- 任务生命周期(子代理 Agent/Task + 后台 shell 统一)----------
# SDK 把"子代理"和"后台 shell"都建模成 task:task_type="local_bash"=后台 shell,
# 其余(如 subagent/agent)=子代理。三连事件驱动输入框下方运行列表。
@dataclass
class TaskStarted(AgentEvent):
    task_id: str = ""
    desc: str = ""
    task_type: str | None = None    # "local_bash"=后台shell;其余=子代理
    tool_use_id: str | None = None
    type: str = "task_started"


@dataclass
class TaskProgress(AgentEvent):
    task_id: str = ""
    desc: str = ""
    usage: dict[str, Any] = field(default_factory=dict)   # {total_tokens, tool_uses, duration_ms}
    last_tool_name: str | None = None                     # 该 task 当前正在用的工具(如 WebSearch)
    type: str = "task_progress"


@dataclass
class TaskNotification(AgentEvent):
    task_id: str = ""
    status: str = ""                # completed | failed | stopped
    summary: str = ""
    usage: dict[str, Any] | None = None
    type: str = "task_notification"


@dataclass
class MirrorError(AgentEvent):
    """SessionStore.append 失败(非致命:本地转写仍 durable,仅外部镜像缺批)。让前端可感知。"""

    error: str = ""
    type: str = "mirror_error"


@dataclass
class HookEvent(AgentEvent):
    """CLI 侧 hook 生命周期(需 include_hook_events=True):phase=started/response,name=hook 事件名。
    与 cliAgent 自身中间件 hook(m.hookLog)是两条不同通道——这是 CLI/用户配置的 hook 的可观测性。"""

    phase: str = ""                 # hook_started | hook_response
    name: str = ""                  # PreToolUse / PostToolUse / ...
    type: str = "hook_event"


@dataclass
class Checkpoint(AgentEvent):
    """一个文件检查点 = 一条带 uuid 的 UserMessage(需 enable_file_checkpointing
    + extra_args replay-user-messages)。每轮首个即该轮的"改动前"快照, 供 rewind_files 回退。"""

    user_message_id: str = ""
    type: str = "checkpoint"


@dataclass
class ErrorEvent(AgentEvent):
    message: str = ""
    type: str = "error"


def _block_events(block: Any, parent: str | None = None):
    name = type(block).__name__
    if name == "TextBlock":
        yield AssistantText(text=getattr(block, "text", ""))
    elif name == "ThinkingBlock":
        # 完整块用 AssistantThinking(被 serving 丢弃), 流式增量才是 ThinkingDelta → 不重复
        yield AssistantThinking(text=getattr(block, "thinking", ""))
    elif name == "ToolUseBlock":
        yield ToolCall(
            id=getattr(block, "id", ""),
            name=getattr(block, "name", ""),
            input=getattr(block, "input", {}) or {},
            parent=parent,
        )
    elif name == "ToolResultBlock":
        yield ToolResult(
            tool_use_id=getattr(block, "tool_use_id", ""),
            content=getattr(block, "content", None),
            is_error=getattr(block, "is_error", None),
            parent=parent,
        )
    elif name == "ServerToolUseBlock":   # 服务器侧工具(web_search/web_fetch 等)
        yield ToolCall(
            id=getattr(block, "id", ""),
            name=getattr(block, "name", ""),
            input=getattr(block, "input", {}) or {},
            parent=parent,
            server=True,
        )
    elif name == "ServerToolResultBlock":
        yield ToolResult(
            tool_use_id=getattr(block, "tool_use_id", ""),
            content=getattr(block, "content", None),
            is_error=getattr(block, "is_error", None),
            parent=parent,
            server=True,
        )


def _usage_fields(usage: Any) -> tuple[int, int, int, int, int]:
    """SDK usage 块 → (input, cache_read, cache_creation, output, total)。四项原样【独立】不合并;
    total=四项算术和(本轮账本总量,≠上下文占用)。口径单一信源:UsageSnapshot 与 TurnEnd 共用。"""
    u = usage if isinstance(usage, dict) else {}
    inp = int(u.get("input_tokens", 0) or 0)
    cr = int(u.get("cache_read_input_tokens", 0) or 0)
    cc = int(u.get("cache_creation_input_tokens", 0) or 0)
    out = int(u.get("output_tokens", 0) or 0)
    return inp, cr, cc, out, inp + cr + cc + out


def map_message(msg: Any):
    """把一条 SDK 消息映射成 0..N 个 AgentEvent。"""
    name = type(msg).__name__

    if name == "StreamEvent":
        ev = getattr(msg, "event", None) or {}
        et = ev.get("type")
        if et == "content_block_delta":
            delta = ev.get("delta", {}) or {}
            dt = delta.get("type")
            if dt == "text_delta":
                yield TextDelta(text=delta.get("text", ""))
            elif dt == "thinking_delta":
                yield ThinkingDelta(text=delta.get("thinking", ""))
        elif et == "message_start":      # 轮首:完整 input 上下文 + 起始 output
            i, cr, cc, o, tot = _usage_fields((ev.get("message") or {}).get("usage"))
            yield UsageSnapshot(input_tokens=i, cache_read_tokens=cr, cache_creation_tokens=cc, output_tokens=o, total_tokens=tot)
        elif et == "message_delta":      # 流式途中:output 累计刷新
            i, cr, cc, o, tot = _usage_fields(ev.get("usage"))
            yield UsageSnapshot(input_tokens=i, cache_read_tokens=cr, cache_creation_tokens=cc, output_tokens=o, total_tokens=tot)
        return

    if name in ("AssistantMessage", "UserMessage"):
        # replay-user-messages 开启时, UserMessage 带 uuid → 作文件检查点(供 rewind_files)。
        if name == "UserMessage":
            uid = getattr(msg, "uuid", None)
            if uid:
                yield Checkpoint(user_message_id=uid)
        parent = getattr(msg, "parent_tool_use_id", None)   # 子代理(sidechain)消息=父 Agent 工具 id;主代理=None
        content = getattr(msg, "content", None)
        if isinstance(content, list):
            for b in content:
                yield from _block_events(b, parent)
        elif isinstance(content, str) and name == "AssistantMessage":
            yield AssistantText(text=content)
        return

    if name == "ResultMessage":
        i, cr, cc, o, tot = _usage_fields(getattr(msg, "usage", None))
        yield TurnEnd(
            subtype=getattr(msg, "subtype", ""),
            is_error=bool(getattr(msg, "is_error", False)),
            result=getattr(msg, "result", None) or "",
            num_turns=getattr(msg, "num_turns", 0),
            duration_ms=getattr(msg, "duration_ms", 0),
            total_cost_usd=getattr(msg, "total_cost_usd", None),
            input_tokens=i,
            output_tokens=o,
            cache_read_tokens=cr,
            cache_creation_tokens=cc,
            total_tokens=tot,
        )
        return

    if name == "RateLimitEvent":
        # SDK 每轮都报配额状态;status=='allowed'=正常放行(非限流)→ 抑制,避免每轮误报"触发限流"。
        # 仅真被限流/排队/拒绝(status 非 allowed)才产出 → UI 才提示。
        info = getattr(msg, "rate_limit_info", None)
        if getattr(info, "status", None) != "allowed":
            yield RateLimit(info=info)
        return

    # 任务生命周期(SystemMessage 子类, type(msg).__name__ 即子类名)。
    if name == "TaskStartedMessage":
        yield TaskStarted(
            task_id=getattr(msg, "task_id", ""),
            desc=getattr(msg, "description", "") or "",
            task_type=getattr(msg, "task_type", None),
            tool_use_id=getattr(msg, "tool_use_id", None),
        )
        return

    if name == "TaskProgressMessage":
        yield TaskProgress(
            task_id=getattr(msg, "task_id", ""),
            desc=getattr(msg, "description", "") or "",
            usage=dict(getattr(msg, "usage", None) or {}),
            last_tool_name=getattr(msg, "last_tool_name", None),
        )
        return

    if name == "TaskNotificationMessage":
        u = getattr(msg, "usage", None)
        yield TaskNotification(
            task_id=getattr(msg, "task_id", ""),
            status=getattr(msg, "status", "") or "",
            summary=getattr(msg, "summary", "") or "",
            usage=dict(u) if u else None,
        )
        return

    if name == "MirrorErrorMessage":
        yield MirrorError(error=getattr(msg, "error", "") or "")
        return

    if name == "HookEventMessage":
        yield HookEvent(
            phase=getattr(msg, "subtype", "") or "",
            name=getattr(msg, "hook_event_name", "") or "",
        )
        return

    if name == "SystemMessage":
        yield SystemEvent(
            subtype=getattr(msg, "subtype", ""),
            data=getattr(msg, "data", {}) or {},
        )
        return
    # 未知类型: 忽略 (前向兼容)
