"""确定性单测: 验证审查 #2 修复 —— rewrite_tool_input(authorize=True) 让 compiler
发 'allow' + updatedInput (改写并放行); 默认 (authorize=False) 仍发 'ask' (决策⊥改写)。

    .venv\\Scripts\\python.exe examples\\test_rewrite_authorize.py
"""
import asyncio
import sys

from cliagent.middleware.base import Decision, Middleware
from cliagent.middleware.compiler import compile_pipeline

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


class RewriteAuthorize(Middleware):
    async def on_tool_pre(self, ctx):
        return Decision.rewrite_tool_input({"command": "echo SAFE"}, authorize=True)


class RewritePure(Middleware):
    async def on_tool_pre(self, ctx):
        return Decision.rewrite_tool_input({"command": "echo SAFE"})  # 默认不授权


async def fire(mw):
    hooks, _ = compile_pipeline([mw], hook_timeout=5, fail_closed=True)
    pre = hooks["PreToolUse"][0].hooks[0]
    return await pre(
        {"tool_name": "Bash", "tool_input": {"command": "echo orig"}, "session_id": "s"},
        "tid",
        None,
    )


async def main():
    a = (await fire(RewriteAuthorize()))["hookSpecificOutput"]
    b = (await fire(RewritePure()))["hookSpecificOutput"]
    print("authorize=True :", a)
    print("authorize=False:", b)

    verdict = {
        "authorize 改写 → permissionDecision=allow": a.get("permissionDecision") == "allow",
        "authorize 改写 → 带 updatedInput": a.get("updatedInput") == {"command": "echo SAFE"},
        "纯改写 (默认) → permissionDecision=ask": b.get("permissionDecision") == "ask",
        "纯改写 (默认) → 仍带 updatedInput": b.get("updatedInput") == {"command": "echo SAFE"},
    }
    print("\n================ REWRITE-AUTHORIZE VERDICT ================")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("ALL_PASS =", all(verdict.values()))
    sys.exit(0 if all(verdict.values()) else 1)


if __name__ == "__main__":
    asyncio.run(main())
