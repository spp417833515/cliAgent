"""自定义 OpenAI 兼容模型(gpt-5.5 经代理)端到端真测 —— 打“正在运行的后端”。

覆盖生产关心的四件事:
  1. Provider 增删 + KEY 在 HTTP 边界脱敏(安全红线)
  2. 多轮对话:跨 /api/chat 调用保留上下文记忆
  3. 工具调用:自定义模型经 Anthropic 协议能真正驱动 Bash 工具
  4. 上下文压缩:/compact 真跑 + 压缩后记忆仍在(压缩的真实价值)

用法:  .venv\\Scripts\\python.exe tests\\e2e\\test_custom_model.py
前提:  设 CLIAGENT_TEST_PROVIDER_URL/_KEY 为可达的 OpenAI 兼容代理凭证(缺则自动跳过);后端由本脚本自起。
说明:  provider 会真落盘到 data/providers/(故意保留,跑完你 UI 里就有这个模型)。
"""
from __future__ import annotations

import asyncio
import os
import pathlib
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import Backend, Client  # noqa: E402

PROJ = pathlib.Path(__file__).resolve().parents[2]

# —— 被测自定义模型 ——
# 凭证只从环境读(不硬编码真实 KEY/内网 IP):CLIAGENT_TEST_PROVIDER_URL / _KEY / _MODEL。缺则 main() 跳过。
_TEST_MODEL = os.environ.get("CLIAGENT_TEST_PROVIDER_MODEL", "gpt-5.5")
PROV = {
    "name": "自定义 gpt-5.5",
    "mode": "claude",
    "base_url": os.environ.get("CLIAGENT_TEST_PROVIDER_URL", ""),
    "api_key": os.environ.get("CLIAGENT_TEST_PROVIDER_KEY", ""),
    "model": _TEST_MODEL,
    "models": [_TEST_MODEL],
}
SECRET = "菠萝罐头7392"      # 多轮记忆暗号
MARKER = "CLIAGENT_TOOL_OK_7392"  # 工具调用回显标记

results: list[tuple[str, bool, str]] = []


def ck(name: str, cond, detail: str = "") -> bool:
    ok = bool(cond)
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"   <- {detail}" if (detail and not ok) else (f"   ({detail})" if detail else "")), flush=True)
    return ok


def last(red):
    return red.turns[-1] if red.turns else {"content": "", "tools": [], "error": "no-turn"}


async def main() -> int:
    if not PROV["base_url"] or not PROV["api_key"]:
        print("跳过:未设 CLIAGENT_TEST_PROVIDER_URL / CLIAGENT_TEST_PROVIDER_KEY"
              "(自定义模型 e2e 需真实代理凭证,去敏后改为按需提供)", flush=True)
        return 0
    backend = Backend()
    print(f"启动后端子进程(加载当前代码)… port {backend.port}", flush=True)
    base = backend.start()
    client = Client(base, backend.token)
    http = client.http
    pid = None
    try:
        h = (await http.get("/api/health")).json()
        print(f"后端就绪: {base}  {h}\n", flush=True)

        # --- 1. 创建 provider + 脱敏 ---
        print("[1] Provider 创建 + KEY 脱敏", flush=True)
        r = await http.post("/api/providers", json=PROV)
        r.raise_for_status()
        prov = r.json()["provider"]
        pid = prov["id"]
        masked = str(prov.get("api_key", ""))
        full = PROV["api_key"]
        ck("创建返回 provider id", bool(pid), pid)
        ck("HTTP 边界 KEY 已脱敏(不回明文全文)", full not in masked, f"returned={masked!r}")
        lst = (await http.get("/api/providers")).json().get("providers", [])
        mine = next((p for p in lst if p.get("id") == pid), None)
        ck("列表里能看到该 provider 且 KEY 仍脱敏", bool(mine) and full not in str(mine.get("api_key", "")),
           f"list_key={mine.get('api_key') if mine else None!r}")
        disk = PROJ / "data" / "providers" / f"{pid}.json"
        ck("磁盘 data/providers/<id>.json 存在(明文只在软件层)", disk.exists(), str(disk))

        # --- 2. 用该 provider 建会话 ---
        cwd = tempfile.mkdtemp(prefix="cliagent_custom_")
        sess = await client.create_session(cwd, {"cwd": cwd, "provider_id": pid, "permission_mode": "bypassPermissions"}, "custom-gpt55")
        sid = sess["id"]
        print(f"\n会话: {sid}  cwd={cwd}\n", flush=True)

        # --- 3. 多轮对话(跨调用记忆) ---
        print("[2] 多轮对话(自定义模型真跑)", flush=True)
        red = await client.chat(sid, cwd, f"记住一个暗号:{SECRET}。现在只回复 OK 两个字,别的不要说。")
        t1 = last(red)
        ck("第1轮 自定义模型有响应且无错", bool(t1.get("content")) and not t1.get("error"),
           f"reply={t1.get('content')[:40]!r} err={t1.get('error')}")
        red = await client.chat(sid, cwd, "我刚才让你记的暗号是什么?只回答那串,不要解释。")
        t2 = last(red)
        ck("第2轮 记得上一轮暗号(=多轮上下文生效)", ("菠萝" in t2.get("content", "")) or ("7392" in t2.get("content", "")),
           f"reply={t2.get('content')[:60]!r}")

        # --- 4. 工具调用 ---
        print("\n[3] 工具调用(经 Anthropic 协议驱动 Bash)", flush=True)
        red = await client.chat(sid, cwd, f"用 Bash 工具执行命令: echo {MARKER}。你必须真的调用 Bash 工具,不许凭空编造输出。")
        t3 = last(red)
        tools = t3.get("tools", [])
        used_bash = any((x.get("name") or "") == "Bash" for x in tools)
        tool_echoed = any(MARKER in str(x.get("result") or "") for x in tools) or (MARKER in t3.get("content", ""))
        ck("自定义模型发起了 Bash 工具调用", used_bash, f"tools={[x.get('name') for x in tools]}")
        ck("工具真实执行并回显标记(非编造)", tool_echoed,
           f"results={[str(x.get('result'))[:30] for x in tools]}")

        # --- 5. 压缩 ---
        print("\n[4] 上下文压缩 /compact", flush=True)
        cu1 = (await client.context_usage(sid, cwd)).get("usage", {})
        red = await client.chat(sid, cwd, "/compact")
        t4 = last(red)
        ck("/compact 这一轮跑完无错(真压缩,非报错)", not t4.get("error"), f"err={t4.get('error')}")
        cu2 = (await client.context_usage(sid, cwd)).get("usage", {})
        red = await client.chat(sid, cwd, "压缩之后再确认一次:那个暗号是什么?只回答那串。")
        t5 = last(red)
        ck("压缩后仍记得暗号(=压缩保留记忆,不是清空)", ("菠萝" in t5.get("content", "")) or ("7392" in t5.get("content", "")),
           f"reply={t5.get('content')[:60]!r}")
        print(f"  [INFO] 压缩前后上下文 token: {cu1.get('totalTokens')} -> {cu2.get('totalTokens')} "
              f"(maxTokens={cu2.get('maxTokens')})", flush=True)

        # provider 故意保留(=交付:你 UI 里就能选这个模型)
        print(f"\n>> provider 已保留: id={pid} name={PROV['name']} (UI 渠道列表可见)", flush=True)

    finally:
        await client.aclose()
        backend.stop()

    total = len(results)
    passed = sum(1 for _, ok, _ in results if ok)
    print("\n" + "=" * 64)
    print(f"自定义模型 gpt-5.5 端到端:{passed}/{total} 通过")
    print("=" * 64)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
