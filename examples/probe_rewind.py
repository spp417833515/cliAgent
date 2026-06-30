"""探针:确认 enable_file_checkpointing + replay-user-messages 能拿到 UserMessage.uuid,
且 rewind_files(uuid) 能把文件回退到该检查点状态。

直接驱 SDK(不经 serving),先把整条链路坐实再决定怎么封。
    .venv\\Scripts\\python.exe examples\\probe_rewind.py
"""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[0] / ".." / "src"))

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient  # noqa: E402

from cliagent.cli_resolve import resolve_cli_path  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


async def main():
    cwd = tempfile.mkdtemp(prefix="cliagent_rewind_")
    target = Path(cwd) / "note.txt"
    target.write_text("ORIGINAL\n", encoding="utf-8")

    opts = ClaudeAgentOptions(
        cli_path=resolve_cli_path(),
        cwd=cwd,
        permission_mode="bypassPermissions",
        enable_file_checkpointing=True,
        extra_args={"replay-user-messages": None},
    )
    checkpoints = []
    async with ClaudeSDKClient(options=opts) as client:
        # 轮1:不改文件,只拿到这条 user message 的 uuid 作为检查点
        await client.query("只回一个字:好。不要改任何文件。")
        async for msg in client.receive_response():
            if type(msg).__name__ == "UserMessage" and getattr(msg, "uuid", None):
                checkpoints.append(msg.uuid)
        ck = checkpoints[0] if checkpoints else None

        # 轮2:让它把 note.txt 改成 CHANGED
        await client.query(f"用 Write 工具把 {target} 的内容改成一行:CHANGED")
        async for msg in client.receive_response():
            if type(msg).__name__ == "UserMessage" and getattr(msg, "uuid", None):
                checkpoints.append(msg.uuid)
        after_change = target.read_text(encoding="utf-8")

        # 回退文件到轮1检查点
        rewind_ok = False
        if ck:
            try:
                await client.rewind_files(ck)
                rewind_ok = True
            except Exception as e:  # noqa: BLE001
                print("rewind_files 抛错:", e)
        after_rewind = target.read_text(encoding="utf-8")

    print(f"captured checkpoints = {checkpoints}")
    print(f"轮2后内容 = {after_change!r}")
    print(f"回退后内容 = {after_rewind!r}")
    verdict = {
        "拿到 UserMessage.uuid 检查点": bool(ck),
        "轮2确实改了文件(CHANGED)": "CHANGED" in after_change,
        "rewind_files 未抛错": rewind_ok,
        "回退后文件回到 ORIGINAL": "ORIGINAL" in after_rewind and "CHANGED" not in after_rewind,
    }
    print("\n================ REWIND PROBE ================")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print("ALL_PASS =", all(verdict.values()))


asyncio.run(main())
