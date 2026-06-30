"""裸 SDK 探针: 验证 interrupt 在【文本已在流式输出中】能否中途停掉。
关键: 等到收到第一段文本后再 interrupt, 而不是在出字之前。"""
import asyncio
import sys
import time

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient
from cliagent.cli_resolve import resolve_cli_path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def is_result(m):
    return type(m).__name__ == "ResultMessage"


async def main():
    # include_partial_messages 让我们看到流式 delta(和我们 serving 一致)
    opts = ClaudeAgentOptions(cli_path=resolve_cli_path(), include_partial_messages=True)
    client = ClaudeSDKClient(options=opts)
    await client.connect()
    print("connected. streaming:", getattr(client._query, "is_streaming_mode", "?"))

    await client.query("请写一篇不少于5000字的长文, 主题是城市的四季, 详尽展开, 不要省略, 慢慢写。")

    first_text_at = [None]
    chars = [0]
    done_at = [None]
    t0 = time.monotonic()
    first_text_evt = asyncio.Event()

    async def consume():
        async for msg in client.receive_response():
            nm = type(msg).__name__
            # 流式文本: StreamEvent / 或 AssistantMessage 内 TextBlock
            txt = ""
            if nm == "AssistantMessage":
                for b in getattr(msg, "content", []) or []:
                    if type(b).__name__ == "TextBlock":
                        txt += getattr(b, "text", "")
            ev = getattr(msg, "event", None)
            if isinstance(ev, dict):
                delta = ev.get("delta") or {}
                txt += delta.get("text", "") or ""
            if txt:
                chars[0] += len(txt)
                if first_text_at[0] is None:
                    first_text_at[0] = time.monotonic() - t0
                    first_text_evt.set()
            if is_result(msg):
                done_at[0] = time.monotonic() - t0
                break

    task = asyncio.create_task(consume())

    # 等到真的开始出字, 再多等 1.5s 让它流一会儿, 然后 interrupt
    try:
        await asyncio.wait_for(first_text_evt.wait(), timeout=40)
    except asyncio.TimeoutError:
        print("40s 没等到文本, 放弃")
        client.disconnect()
        return
    await asyncio.sleep(1.5)
    chars_before = chars[0]
    ti = time.monotonic()
    await client.interrupt()
    print(f"首字 {first_text_at[0]:.2f}s | interrupt 前已收 {chars_before} 字")

    try:
        await asyncio.wait_for(task, timeout=70)
        stop_lat = (t0 + done_at[0]) - ti
        print(f"该轮结束 @ {done_at[0]:.2f}s | interrupt→结束 {stop_lat:.2f}s | "
              f"interrupt 后又收 {chars[0]-chars_before} 字 | 总字 {chars[0]}")
        print("结论: mid-text interrupt", "有效" if stop_lat < 8 else "无效(跑到自然结束)")
    except asyncio.TimeoutError:
        print("70s 仍未结束 → interrupt 在出字后无效")

    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
