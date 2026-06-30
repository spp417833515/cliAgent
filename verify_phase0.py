"""Phase-0 最小可行性验证 (claude-agent-sdk 0.2.87, Windows).

证明在本机 (reclaude / claude.exe = Claude Code 2.1.158) 上:
  T1  SDK 能驱动 harness + 认证 + 流式 + 系统提示词覆盖 + hooks 被接受
  T2  PreToolUse hook 真正 fire 且能 block 一个工具调用
  T3  can_use_tool 真正 fire (走 'ask' 路径)
  T4  connect("字符串") + can_use_tool 抛 ValueError (设计修正(b) 的依据)

用法:
  python verify_phase0.py            # 自动发现 (会找到 ~/.local/bin/claude.exe)
  python verify_phase0.py <cli_path> # 显式指定, 例如 reclaude.exe
"""
import sys
import json
import os
from pathlib import Path

import anyio
from claude_agent_sdk import (
    ClaudeSDKClient,
    ClaudeAgentOptions,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
)

CLI_PATH = sys.argv[1] if len(sys.argv) > 1 else None
WORKDIR = Path(__file__).parent / "_vtmp"
WORKDIR.mkdir(exist_ok=True)

hook_events: list[tuple] = []


async def pre_tool_use(input_data, tool_use_id, context):
    tn = input_data.get("tool_name")
    hook_events.append(("PreToolUse", tn))
    if tn in ("Write", "Edit", "MultiEdit", "Bash"):
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "verify: blocked by PreToolUse hook",
            }
        }
    return {}


async def can_use_tool(tool_name, tool_input, ctx):
    hook_events.append(("can_use_tool", tool_name))
    return PermissionResultDeny(message="verify: denied by can_use_tool")


def summarize(msgs):
    types_seen, texts, result = set(), [], None
    for msg in msgs:
        name = type(msg).__name__
        types_seen.add(name)
        content = getattr(msg, "content", None)
        if isinstance(content, list):
            for b in content:
                t = getattr(b, "text", None)
                if isinstance(t, str):
                    texts.append(t)
        if name == "ResultMessage":
            result = {
                "subtype": getattr(msg, "subtype", None),
                "is_error": getattr(msg, "is_error", None),
                "result": (getattr(msg, "result", None) or "")[:160],
            }
    return sorted(types_seen), "".join(texts)[:200], result


async def run(label, prompt, options, timeout=150):
    msgs = []
    try:
        with anyio.fail_after(timeout):
            async with ClaudeSDKClient(options=options) as client:
                await client.query(prompt)
                async for m in client.receive_response():
                    msgs.append(m)
        types_seen, text, result = summarize(msgs)
        print(f"\n[{label}] OK")
        print(f"  msg_types = {types_seen}")
        print(f"  text      = {text!r}")
        print(f"  result    = {result}")
        return {"ok": True, "types": types_seen, "text": text, "result": result}
    except Exception as e:
        print(f"\n[{label}] FAILED: {type(e).__name__}: {e}")
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


async def main():
    print(f"cli_path = {CLI_PATH or '(auto-discover)'}")
    common = dict(cli_path=CLI_PATH, include_partial_messages=True, cwd=str(WORKDIR))

    # T1 — 基本: 认证/harness/流式/系统提示词/hooks 被接受
    t1 = await run(
        "T1-basic",
        "Reply with exactly: OK",
        ClaudeAgentOptions(
            **common,
            system_prompt="You are a verification bot. Answer in one short line only.",
            max_turns=2,
            hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[pre_tool_use])]},
        ),
    )

    # T2 — PreToolUse hook fire + block
    vfile = WORKDIR / "vtest.txt"
    if vfile.exists():
        vfile.unlink()
    t2 = await run(
        "T2-hook-block",
        "Use the Write tool to create a file named vtest.txt containing the text hi. "
        "If the write is blocked, reply with exactly: BLOCKED.",
        ClaudeAgentOptions(
            **common,
            system_prompt="You are a verification bot.",
            max_turns=5,
            allowed_tools=["Write"],
            permission_mode="default",
            hooks={"PreToolUse": [HookMatcher(matcher="Write", hooks=[pre_tool_use])]},
        ),
    )
    t2["pre_tool_fired"] = any(e == ("PreToolUse", "Write") for e in hook_events)
    t2["file_blocked"] = not vfile.exists()

    # T3 — can_use_tool fire (走 ask 路径: Write 不在 allow 列表)
    t3 = await run(
        "T3-can-use-tool",
        "Use the Write tool to create a file named vtest2.txt containing hi. "
        "If you cannot, reply with exactly: DENIED.",
        ClaudeAgentOptions(
            **common,
            system_prompt="You are a verification bot.",
            max_turns=5,
            permission_mode="default",
            can_use_tool=can_use_tool,
        ),
    )
    t3["can_use_tool_fired"] = any(e[0] == "can_use_tool" for e in hook_events)

    # T4 — connect("字符串") + can_use_tool 应抛 ValueError
    t4_raised = False
    try:
        async with ClaudeSDKClient(
            options=ClaudeAgentOptions(**common, can_use_tool=can_use_tool)
        ) as client:
            await client.connect("a plain string prompt")
    except ValueError as e:
        t4_raised = "streaming mode" in str(e)
        print(f"\n[T4-gotcha] OK 抛出预期 ValueError: {e}")
    except Exception as e:
        print(f"\n[T4-gotcha] 抛了别的: {type(e).__name__}: {e}")

    print("\n================ VERDICT ================")
    verdict = {
        "harness_spawn+auth+streaming (T1)": t1.get("ok"),
        "system_prompt_override (T1 followed)": t1.get("ok") and bool(t1.get("text")),
        "hooks_accepted (T1)": t1.get("ok"),
        "PreToolUse_fires (T2)": t2.get("pre_tool_fired"),
        "PreToolUse_blocks (T2 no file)": t2.get("file_blocked"),
        "can_use_tool_fires (T3)": t3.get("can_use_tool_fired"),
        "string+can_use_tool_raises (T4)": t4_raised,
    }
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("hook_events =", hook_events)
    print("verdict_json =", json.dumps(verdict))


if __name__ == "__main__":
    anyio.run(main)
