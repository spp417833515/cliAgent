"""统一中间件接口 + 决策对象。

设计要点 (ARCHITECTURE.md §4.5 修正(f)): 权限决策 (block/authorize/ask) 与
输入/输出改写 (rewrite_*) 是**两条正交的轴**。纯 redaction 改写不隐含授权。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MwContext:
    """统一中间件上下文 (屏蔽 SDK 细节)。"""

    session_id: str | None = None
    tool_name: str | None = None
    tool_input: dict[str, Any] | None = None
    tool_output: Any = None
    tool_error: Any = None
    prompt: str | None = None          # on_before_send 时填充
    raw: Any = None                    # 原始 SDK hook input / message
    extra: dict[str, Any] = field(default_factory=dict)


# Decision.kind 取值
PASSTHROUGH = "passthrough"
BLOCK = "block"
REWRITE_INPUT = "rewrite_input"
REWRITE_OUTPUT = "rewrite_output"
INJECT_CONTEXT = "inject_context"
AUTHORIZE = "authorize"
ASK = "ask"


@dataclass
class Decision:
    kind: str = PASSTHROUGH
    reason: str = ""
    interrupt: bool = False
    new_input: dict[str, Any] | None = None
    new_output: Any = None
    text: str = ""
    authorize: bool = False   # 仅 REWRITE_INPUT 用: True=「改写并放行」(显式 opt-in, 不破坏决策⊥改写默认)

    # --- 构造器 ---
    @staticmethod
    def passthrough() -> "Decision":
        return Decision(PASSTHROUGH)

    @staticmethod
    def block(reason: str, *, interrupt: bool = False) -> "Decision":
        return Decision(BLOCK, reason=reason, interrupt=interrupt)

    @staticmethod
    def rewrite_tool_input(new_input: dict[str, Any], *, authorize: bool = False) -> "Decision":
        # authorize=False (默认): 纯改写 → compiler 配 'ask', 不隐含授权 (§4.5 决策⊥改写)。
        # authorize=True: 调用方明确「改写并放行」→ compiler 配 'allow' + updatedInput。
        return Decision(REWRITE_INPUT, new_input=dict(new_input), authorize=authorize)

    @staticmethod
    def rewrite_tool_output(new_output: Any) -> "Decision":
        return Decision(REWRITE_OUTPUT, new_output=new_output)

    @staticmethod
    def inject_context(text: str) -> "Decision":
        return Decision(INJECT_CONTEXT, text=text)

    @staticmethod
    def authorize() -> "Decision":
        return Decision(AUTHORIZE)

    @staticmethod
    def ask() -> "Decision":
        return Decision(ASK)


class Middleware:
    """统一中间件基类 —— 任一钩子默认 passthrough / no-op。

    覆盖你需要的方法即可。库的编译器只会为**被覆盖过**的钩子挂载对应的
    SDK hook / can_use_tool 回调。
    """

    async def on_before_send(self, ctx: MwContext) -> Decision:   # UserPromptSubmit
        return Decision.passthrough()

    async def on_tool_pre(self, ctx: MwContext) -> Decision:      # PreToolUse (主门禁)
        return Decision.passthrough()

    async def on_tool_post(self, ctx: MwContext) -> Decision:     # PostToolUse
        return Decision.passthrough()

    async def on_tool_failure(self, ctx: MwContext) -> Decision:  # PostToolUseFailure
        return Decision.passthrough()

    async def on_permission(self, ctx: MwContext) -> Decision:    # can_use_tool ('ask')
        return Decision.passthrough()

    async def on_turn_end(self, ctx: MwContext) -> None:          # observe-only
        return None

    async def on_session_end(self, ctx: MwContext) -> None:       # observe-only
        return None


def overrides(mw: Middleware, method: str) -> bool:
    """该中间件是否覆盖了基类的某个钩子。"""
    return getattr(type(mw), method) is not getattr(Middleware, method)
