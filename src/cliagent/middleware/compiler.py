"""把 Middleware 链编译成 SDK 的 hooks dict + can_use_tool 回调。

只为**被覆盖过**的钩子挂载对应 SDK hook, 避免无谓地改变 CLI 行为
(例如挂了 can_use_tool 会触发 permission_prompt_tool_name='stdio')。

核心: PreToolUse 实现「决策 ⊥ 改写」(§4.5):
  - 任一中间件 block → permissionDecision='deny' 立即短路。
  - 纯 rewrite_input 不隐含授权 → 配 'ask' (不是 'allow'), 交回正常权限流。
  - 仅当显式 authorize 且无人要求 ask 时, 才发 'allow'。
"""
from __future__ import annotations

from typing import Any

from claude_agent_sdk import (
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
)

from .base import (
    ASK,
    AUTHORIZE,
    BLOCK,
    INJECT_CONTEXT,
    REWRITE_INPUT,
    REWRITE_OUTPUT,
    Decision,
    Middleware,
    MwContext,
    overrides,
)
from .guard import guarded_decision


def _input_tool(data: dict) -> dict:
    return dict(data.get("tool_input") or {})


def _tool_output(data: dict) -> Any:
    if "tool_response" in data:
        return data["tool_response"]
    return data.get("tool_output")


def compile_pipeline(chain, *, hook_timeout: float, fail_closed: bool, permission_default_deny: bool = True):
    """返回 (hooks_dict_or_None, can_use_tool_or_None)。"""
    chain = list(chain)
    hooks: dict[str, list[HookMatcher]] = {}

    def has(method: str) -> bool:
        return any(overrides(mw, method) for mw in chain)

    # ---------- PreToolUse (主门禁, 决策⊥改写) ----------
    if has("on_tool_pre"):
        async def pre_cb(input_data, tool_use_id, context):
            ctx = MwContext(
                session_id=input_data.get("session_id"),
                tool_name=input_data.get("tool_name"),
                tool_input=_input_tool(input_data),
                raw=input_data,
            )
            dirty = False
            allow_flag = False
            ask_flag = False
            injected: list[str] = []
            for mw in chain:
                if not overrides(mw, "on_tool_pre"):
                    continue
                d = await guarded_decision(
                    mw.on_tool_pre, ctx, timeout=hook_timeout, fail_closed=fail_closed
                )
                if d.kind == BLOCK:
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": d.reason or "被中间件阻断",
                        }
                    }
                if d.kind == REWRITE_INPUT and d.new_input is not None:
                    ctx.tool_input = d.new_input
                    dirty = True
                    if d.authorize:        # 显式「改写并放行」→ 让下方走 'allow' 分支
                        allow_flag = True
                elif d.kind == AUTHORIZE:
                    allow_flag = True
                elif d.kind == ASK:
                    ask_flag = True
                elif d.kind == INJECT_CONTEXT:
                    injected.append(d.text)

            hso: dict[str, Any] = {"hookEventName": "PreToolUse"}
            if dirty:
                hso["updatedInput"] = ctx.tool_input
                hso["permissionDecision"] = "allow" if (allow_flag and not ask_flag) else "ask"
            elif allow_flag and not ask_flag:
                hso["permissionDecision"] = "allow"
            elif ask_flag:
                hso["permissionDecision"] = "ask"
            if injected:
                hso["additionalContext"] = "\n".join(injected)
            return {"hookSpecificOutput": hso} if len(hso) > 1 else {}

        hooks["PreToolUse"] = [HookMatcher(matcher=None, hooks=[pre_cb], timeout=hook_timeout)]

    # ---------- PostToolUse ----------
    if has("on_tool_post"):
        _UNSET = object()

        async def post_cb(input_data, tool_use_id, context):
            ctx = MwContext(
                session_id=input_data.get("session_id"),
                tool_name=input_data.get("tool_name"),
                tool_input=_input_tool(input_data),
                tool_output=_tool_output(input_data),
                raw=input_data,
            )
            new_out = _UNSET
            injected: list[str] = []
            for mw in chain:
                if not overrides(mw, "on_tool_post"):
                    continue
                d = await guarded_decision(
                    mw.on_tool_post, ctx, timeout=hook_timeout, fail_closed=fail_closed
                )
                if d.kind == BLOCK:
                    return {"decision": "block", "reason": d.reason or "被中间件阻断"}
                if d.kind == REWRITE_OUTPUT:
                    new_out = d.new_output
                elif d.kind == INJECT_CONTEXT:
                    injected.append(d.text)

            hso: dict[str, Any] = {"hookEventName": "PostToolUse"}
            if new_out is not _UNSET:
                hso["updatedToolOutput"] = new_out
            if injected:
                hso["additionalContext"] = "\n".join(injected)
            return {"hookSpecificOutput": hso} if len(hso) > 1 else {}

        hooks["PostToolUse"] = [HookMatcher(matcher=None, hooks=[post_cb], timeout=hook_timeout)]

    # ---------- PostToolUseFailure (observe / inject) ----------
    if has("on_tool_failure"):
        async def fail_cb(input_data, tool_use_id, context):
            ctx = MwContext(
                session_id=input_data.get("session_id"),
                tool_name=input_data.get("tool_name"),
                tool_input=_input_tool(input_data),
                tool_error=input_data.get("error") or input_data.get("tool_error"),
                raw=input_data,
            )
            injected: list[str] = []
            for mw in chain:
                if not overrides(mw, "on_tool_failure"):
                    continue
                d = await guarded_decision(
                    mw.on_tool_failure, ctx, timeout=hook_timeout, fail_closed=False
                )
                if d.kind == INJECT_CONTEXT:
                    injected.append(d.text)
            if injected:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUseFailure",
                        "additionalContext": "\n".join(injected),
                    }
                }
            return {}

        hooks["PostToolUseFailure"] = [
            HookMatcher(matcher=None, hooks=[fail_cb], timeout=hook_timeout)
        ]

    # ---------- UserPromptSubmit (on_before_send) ----------
    if has("on_before_send"):
        async def ups_cb(input_data, tool_use_id, context):
            ctx = MwContext(
                session_id=input_data.get("session_id"),
                prompt=input_data.get("prompt"),
                raw=input_data,
            )
            injected: list[str] = []
            for mw in chain:
                if not overrides(mw, "on_before_send"):
                    continue
                d = await guarded_decision(
                    mw.on_before_send, ctx, timeout=hook_timeout, fail_closed=fail_closed
                )
                if d.kind == BLOCK:
                    return {"decision": "block", "reason": d.reason or "被中间件阻断"}
                if d.kind == INJECT_CONTEXT:
                    injected.append(d.text)
            if injected:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": "\n".join(injected),
                    }
                }
            return {}

        hooks["UserPromptSubmit"] = [
            HookMatcher(matcher=None, hooks=[ups_cb], timeout=hook_timeout)
        ]

    # ---------- can_use_tool (仅当有人覆盖 on_permission) ----------
    can_use_tool = None
    if has("on_permission"):
        async def _can_use_tool(tool_name, tool_input, perm_ctx):
            ctx = MwContext(
                tool_name=tool_name,
                tool_input=dict(tool_input or {}),
                raw=perm_ctx,
            )
            updated: dict | None = None
            authorized = False
            for mw in chain:
                if not overrides(mw, "on_permission"):
                    continue
                d = await guarded_decision(
                    mw.on_permission, ctx, timeout=hook_timeout, fail_closed=fail_closed
                )
                if d.kind == BLOCK:
                    return PermissionResultDeny(
                        message=d.reason or "被中间件拒绝", interrupt=d.interrupt
                    )
                if d.kind == REWRITE_INPUT and d.new_input is not None:
                    updated = d.new_input
                elif d.kind == AUTHORIZE:
                    authorized = True  # 不短路: 让后续中间件仍可 BLOCK (deny 优先)
            # 修复 #3: 弃权不再视为放行。can_use_tool 截获了整个 stdio 权限通道,
            # 默认放行 = 静默自动批准 = 安全漏洞。除非显式 authorize (或显式关掉
            # permission_default_deny), 否则 fail-closed 拒绝。
            if authorized or not permission_default_deny:
                return PermissionResultAllow(updated_input=updated)
            return PermissionResultDeny(
                message="未被任何 on_permission 中间件批准 (fail-closed)", interrupt=False
            )

        can_use_tool = _can_use_tool

    return (hooks or None), can_use_tool
