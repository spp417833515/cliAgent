"""声明式 Hook 规则 → 中间件 (serving 层)。

UI 不可能下发任意 Python (RCE + 浏览器跑不了 Python)。所以 UI 配的是
**声明式规则**, 由本模块翻译成统一 Middleware 的决策。任意逻辑仍走库层:
自己 `class X(Middleware)` 即可。

规则 (HookRule, 由 UI 下发):
  event:  on_tool_pre | on_tool_post | on_before_send | on_turn_end
  action: block | audit | rewrite_input | inject
  tools:  list[str]   工具类事件: 留空 = 匹配所有工具
  reason: str         block 用
  text:   str         inject 用
  patch:  dict        rewrite_input 用 (浅合并进 tool_input)

设计 (修复审查 #4/#5): **按事件拆成聚焦的小中间件**, 只为用户真正配了规则的事件
挂对应钩子, 不污染 CLI 的 hook 面 —— 零规则 → 不返回任何中间件 → hooks=None。
命中时通过 emit 把 {"type":"hook",...} 推回前端 SSE, 让 UI 看到 hook 真触发。
"""
from __future__ import annotations

import logging
from typing import Callable

from ..middleware.base import Decision, Middleware, MwContext

Emit = Callable[[dict], None]


def _match_tool(rule: dict, tool_name: str | None) -> bool:
    tools = rule.get("tools") or []
    return (not tools) or (tool_name in tools)


def _safe_emit(emit: Emit | None, payload: dict) -> None:
    if emit is None:
        return
    try:
        emit(payload)
    except Exception:  # noqa: BLE001 — 推送失败绝不影响中间件决策
        pass


class _ToolPreGate(Middleware):
    """on_tool_pre: block (拦截) / audit (观测) / rewrite_input (改写并放行)。"""

    def __init__(self, rules: list[dict], emit: Emit | None = None):
        self._rules = list(rules)
        self._emit = emit

    async def on_tool_pre(self, ctx: MwContext) -> Decision:
        merged: dict | None = None
        for r in self._rules:
            if not _match_tool(r, ctx.tool_name):
                continue
            action = r.get("action")
            if action == "block":
                reason = r.get("reason") or f"策略禁止工具 {ctx.tool_name}"
                _safe_emit(self._emit, {"type": "hook", "action": "block", "tool": ctx.tool_name, "detail": reason})
                return Decision.block(reason)   # deny 优先, 立即短路
            if action == "audit":
                # P1-3 脱敏:只记工具名 + 入参键(值可能含 secret/token/路径/命令),不打印 input 值。
                keys = sorted((ctx.tool_input or {}).keys()) if isinstance(ctx.tool_input, dict) else []
                logging.getLogger("cliagent.audit").info("tool=%s input_keys=%s", ctx.tool_name, keys)
                _safe_emit(self._emit, {"type": "hook", "action": "audit", "tool": ctx.tool_name, "detail": ""})
            elif action == "rewrite_input" and isinstance(r.get("patch"), dict) and r["patch"]:
                base = dict(ctx.tool_input or {}) if merged is None else merged
                base.update(r["patch"])
                merged = base
        if merged is not None:
            _safe_emit(self._emit, {"type": "hook", "action": "rewrite_input", "tool": ctx.tool_name, "detail": ""})
            # serving 语义: 用户显式配「改写入参」规则 = 改写并放行 (修复 #2: opt-in authorize,
            # 否则在无 can_use_tool 的 headless driver 里会降级成 'ask' → 工具被拒、改写落空)。
            return Decision.rewrite_tool_input(merged, authorize=True)
        return Decision.passthrough()


class _ToolPostObserver(Middleware):
    """on_tool_post: audit (观测工具结果)。"""

    def __init__(self, rules: list[dict], emit: Emit | None = None):
        self._rules = list(rules)
        self._emit = emit

    async def on_tool_post(self, ctx: MwContext) -> Decision:
        for r in self._rules:
            if _match_tool(r, ctx.tool_name) and r.get("action") == "audit":
                _safe_emit(self._emit, {"type": "hook", "action": "audit", "tool": ctx.tool_name, "detail": "post"})
        return Decision.passthrough()


class _BeforeSendInjector(Middleware):
    """on_before_send: inject (每轮用户消息前注入上下文)。"""

    def __init__(self, rules: list[dict], emit: Emit | None = None):
        self._rules = list(rules)
        self._emit = emit

    async def on_before_send(self, ctx: MwContext) -> Decision:
        texts = [r.get("text", "") for r in self._rules if r.get("action") == "inject" and r.get("text")]
        if texts:
            _safe_emit(
                self._emit,
                {"type": "hook", "action": "inject", "tool": None, "detail": " / ".join(t[:40] for t in texts)},
            )
            return Decision.inject_context("\n".join(texts))
        return Decision.passthrough()


class _TurnObserver(Middleware):
    """on_turn_end: audit (观测每轮结束)。"""

    def __init__(self, rules: list[dict], emit: Emit | None = None):
        self._rules = list(rules)
        self._emit = emit

    async def on_turn_end(self, ctx: MwContext) -> None:
        if any(r.get("action") == "audit" for r in self._rules):
            _safe_emit(self._emit, {"type": "hook", "action": "audit", "tool": None, "detail": "turn_end"})
        return None


def build_policy_middlewares(rules: list[dict], emit: Emit | None = None) -> list[Middleware]:
    """把声明式规则编成聚焦中间件; 只挂用户真正配了规则的事件 (零规则 → 空列表)。"""
    rules = [dict(r) for r in rules]
    pre = [r for r in rules if r.get("event") == "on_tool_pre"]
    post = [r for r in rules if r.get("event") == "on_tool_post"]
    before = [r for r in rules if r.get("event") == "on_before_send"]
    turn = [r for r in rules if r.get("event") == "on_turn_end"]
    mws: list[Middleware] = []
    if pre:
        mws.append(_ToolPreGate(pre, emit))
    if post:
        mws.append(_ToolPostObserver(post, emit))
    if before:
        mws.append(_BeforeSendInjector(before, emit))
    if turn:
        mws.append(_TurnObserver(turn, emit))
    return mws
