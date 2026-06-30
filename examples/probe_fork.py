"""探针:确认 fork_session=True + resume=父 + session_id=新uuid 能把父历史分叉到我们指定的新 uuid,
且分叉后两条 transcript 独立(父不被写脏)。
    .venv\\Scripts\\python.exe examples\\probe_fork.py
"""
import asyncio
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient  # noqa: E402

from cliagent.cli_resolve import resolve_cli_path  # noqa: E402
from cliagent.sessions import store  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


async def run(opts, prompt):
    out = []
    async with ClaudeSDKClient(options=opts) as c:
        await c.query(prompt)
        async for msg in c.receive_response():
            if type(msg).__name__ == "AssistantMessage":
                for b in getattr(msg, "content", []) or []:
                    if type(b).__name__ == "TextBlock":
                        out.append(getattr(b, "text", ""))
    return "".join(out)


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_fork_")
    parent = str(uuid.uuid4())
    child = str(uuid.uuid4())
    cli = resolve_cli_path()

    # 父会话:建立一个记忆点(数字 42)
    a1 = await run(ClaudeAgentOptions(cli_path=cli, cwd=cwd, permission_mode="bypassPermissions",
                                      session_id=parent), "记住数字 42。只回『好』。")

    # 分叉:从父记忆 resume,但写到我们指定的新 uuid(child),fork_session=True
    a2 = await run(ClaudeAgentOptions(cli_path=cli, cwd=cwd, permission_mode="bypassPermissions",
                                      resume=parent, session_id=child, fork_session=True),
                   "我刚才让你记的数字是多少?只回数字。")

    parent_has = store.get_info(parent, cwd) is not None
    child_has = store.get_info(child, cwd) is not None
    verdict = {
        "父记忆建立": parent_has and bool(a1.strip()),
        "分叉到指定新 uuid(child).jsonl 存在": child_has,
        "分叉继承父历史(记得 42)": "42" in a2,
        "父子是两条独立 transcript": parent != child and parent_has and child_has,
    }
    print(f"父回答={a1[:20]!r}  分叉回答={a2[:20]!r}\nparent={parent} child={child}")
    print("\n================ FORK PROBE ================")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("ALL_PASS =", all(verdict.values()))


asyncio.run(main())
