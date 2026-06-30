"""无 UI 端到端测试运行器 —— 一条命令全面验证已对接的 SDK 能力,出 PASS/FAIL 报告。

用法:  .venv\\Scripts\\python.exe tests\\e2e\\run.py
要求:  PATH 上有已认证的 reclaude(会真起 reclaude 子进程,真跑模型,约 $0.3-0.8/次)。
覆盖:  Wave1(子代理/shell/强杀/回流/路由) · Wave3(精确上下文/子代理回看/MCP状态) · Wave5(配置持久化)。
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import tempfile
import traceback

try:                                          # Windows 控制台默认 GBK,强制 UTF-8 输出免编码崩溃
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))         # 让 `import harness` 生效
from harness import Backend, Client  # noqa: E402


class Checks:
    def __init__(self, group: str, info: bool = False) -> None:
        self.group = group
        self.info = info                 # info=True:依赖模型/CLI 行为的探针,报告但不计入 PASS/FAIL 总数
        self.items: list[tuple[str, bool, str]] = []

    def check(self, name: str, cond, detail: str = "") -> bool:
        ok = bool(cond)
        self.items.append((name, ok, detail))
        return ok


def _deep_has(obj, key: str, val) -> bool:
    """递归查 obj 里是否有 obj[key]==val(不依赖 workbench.json 具体结构)。"""
    if isinstance(obj, dict):
        if obj.get(key) == val:
            return True
        return any(_deep_has(v, key, val) for v in obj.values())
    if isinstance(obj, list):
        return any(_deep_has(x, key, val) for x in obj)
    return False


# ----------------------------- 场景 -----------------------------
WAVE1_PROMPT = (
    "Do exactly these two things, then immediately reply with the single word 'started' "
    "WITHOUT waiting for them to finish:\n"
    "1) Start a background shell (run_in_background=true) running: sleep 40\n"
    "2) Use the Task tool to launch a subagent whose only job is to answer 'what is 2+2'.\n"
    "Start both, do not wait, then reply 'started'."
)


async def scenario_wave1(client: Client, cwd: str, sid: str) -> Checks:
    ck = Checks("Wave1 子代理/后台shell/直接强杀/自动回流/路由")
    killed: dict[str, bool] = {}

    async def killer(ev):
        # 等价"用户在 dock 看到后台 shell → 点 X":一启动就直接 stop_task
        if ev.get("type") == "task_started" and ev.get("task_type") == "local_bash" and ev["task_id"] not in killed:
            r = await client.stop_task(sid, cwd, ev["task_id"])
            killed[ev["task_id"]] = bool(r.get("ok"))

    red = await client.chat(sid, cwd, WAVE1_PROMPT, on_event=killer)
    types = red.task_types_seen()
    ck.check("后台 shell 出现 task_type=local_bash(路由→shell)", "local_bash" in types, f"task_types={sorted(types)}")
    ck.check("子代理出现 task_type=local_agent(路由→子代理,非 local_bash 兜底命中)", "local_agent" in types, f"task_types={sorted(types)}")
    ck.check("中途 stop_task 直接强杀返回 ok(不发消息让 AI 停)", any(killed.values()), f"killed={killed}")
    stopped = red.notifications("stopped")
    ck.check("强杀后 CLI 自动回流 task_notification(status=stopped)", len(stopped) > 0,
             f"stopped_ids={[s.get('task_id') for s in stopped]}")
    ck.check("被杀任务从 live dock 自动消失(shells 投影)", len(red.shells()) == 0,
             f"live_shells={[s['task_id'] for s in red.shells()]}")
    bubble = red.main_tools(red.turns[-1]) if red.turns else []
    ck.check("子代理启动不进主气泡(MessageList 过滤 Agent/Task;后台 Bash chip 保留正常)",
             all((t.get("name") or "") not in ("Agent", "Task") for t in bubble),
             f"main_tools={[t.get('name') for t in bubble]}")
    return ck


async def scenario_wave3(client: Client, cwd: str, sid: str) -> Checks:
    ck = Checks("Wave3 精确上下文 / 子代理回看 / MCP 状态")
    cu = await client.context_usage(sid, cwd)
    u = cu.get("usage") or {}
    ck.check("get_context_usage 返回精确用量(totalTokens 或 maxTokens > 0)",
             (u.get("totalTokens", 0) or 0) > 0 or (u.get("maxTokens", 0) or 0) > 0, f"usage_keys={list(u)[:8]}")
    subs = (await client.subagents(sid, cwd)).get("subagents", [])
    ck.check("list_subagents 从磁盘读到刚才的子代理", len(subs) > 0, f"subagents={subs}")
    if subs:
        msgs = (await client.subagent_messages(sid, cwd, subs[0])).get("messages", [])
        ck.check("get_subagent_messages 读到子代理对话(role+text)", isinstance(msgs, list) and len(msgs) > 0,
                 f"n_msgs={len(msgs)} sample={(msgs[0] if msgs else None)}")
    st = await client.mcp_status(sid, cwd)
    ck.check("get_mcp_status 形状正确(mcpServers 为 list)", isinstance(st.get("mcpServers"), list), f"mcp={st}")
    return ck


async def scenario_hydrate(client: Client, cwd: str, sid: str) -> Checks:
    ck = Checks("刷新水合归一(hydrate 单端点 + memory_title)")
    h = await client.hydrate(sid, cwd)
    ck.check("hydrate 返回 session/cwd/messages/runtime 四顶层键",
             all(k in h for k in ("session", "cwd", "messages", "runtime")), f"keys={sorted(h)}")
    ck.check("messages 为 list(= 现 wsMessages 形状)", isinstance(h.get("messages"), list),
             f"type={type(h.get('messages')).__name__}")
    rt = h.get("runtime") or {}
    ck.check("runtime 含 inflight/pendingPerms/tasks/context/mcpServers(契约统一,无活也齐)",
             all(k in rt for k in ("inflight", "pendingPerms", "tasks", "context", "mcpServers")),
             f"rt_keys={sorted(rt)}")
    sessions = await client.list_sessions(cwd)
    ck.check("list_sessions 每项含 memory_title 字段(卡片首屏直出真标题)",
             bool(sessions) and all("memory_title" in s for s in sessions),
             f"sample_keys={sorted(sessions[0]) if sessions else None}")
    return ck


async def scenario_wave5(client: Client, cwd: str) -> Checks:
    ck = Checks("Wave5 SDK 配置持久化(落 workbench.json,全 11 字段)")
    spec = {
        "cwd": cwd, "permission_mode": "bypassPermissions",
        "fallback_model": "sonnet", "max_budget_usd": 3.5, "include_hook_events": True,
        "strict_mcp_config": True, "skills": ["all"], "betas": ["x-beta"], "user": "e2e-user",
        "agents": {"researcher": {"description": "r", "prompt": "p"}},
        "output_format": {"type": "json"}, "max_buffer_size": 2000000, "settings": "/tmp/s.json",
    }
    await client.create_session(cwd, spec, title="adv-sdk")
    wb = pathlib.Path(cwd) / ".pp" / "sessions" / "workbench.json"
    ck.check("workbench.json 已落盘", wb.exists(), str(wb))
    data = json.loads(wb.read_text(encoding="utf-8")) if wb.exists() else {}
    ck.check("fallback_model 持久化", _deep_has(data, "fallback_model", "sonnet"))
    ck.check("max_budget_usd 持久化", _deep_has(data, "max_budget_usd", 3.5))
    ck.check("include_hook_events 持久化", _deep_has(data, "include_hook_events", True))
    ck.check("strict_mcp_config 持久化", _deep_has(data, "strict_mcp_config", True))
    ck.check("skills 持久化", _deep_has(data, "skills", ["all"]))
    ck.check("betas 持久化", _deep_has(data, "betas", ["x-beta"]))
    ck.check("user 持久化", _deep_has(data, "user", "e2e-user"))
    ck.check("agents 预置子代理持久化", _deep_has(data, "description", "r"))
    ck.check("output_format 持久化", _deep_has(data, "output_format", {"type": "json"}))
    ck.check("max_buffer_size 持久化", _deep_has(data, "max_buffer_size", 2000000))
    ck.check("settings 持久化", _deep_has(data, "settings", "/tmp/s.json"))
    return ck


async def scenario_mcp_live(client: Client) -> Checks:
    ck = Checks("MCP 实跑(最小 stdio echo 服:状态/启停/重连)")
    cwd = tempfile.mkdtemp(prefix="cliagent_e2e_mcp_")
    server = str(pathlib.Path(__file__).resolve().parent / "mcp_echo_server.py")
    mcp_cfg = {"echo": {"type": "stdio", "command": sys.executable, "args": [server]}}
    sess = await client.create_session(cwd, {"cwd": cwd, "permission_mode": "bypassPermissions", "mcp_servers": mcp_cfg}, "mcp")
    sid = sess["id"]
    await client.chat(sid, cwd, "Reply with just the word ok.")     # 激活会话 + 连 MCP
    st = await client.mcp_status(sid, cwd)
    servers = st.get("mcpServers", [])
    echo = next((s for s in servers if s.get("name") == "echo"), None)
    ck.check("get_mcp_status 看到 echo 服且 connected", bool(echo) and echo.get("status") == "connected",
             f"servers={[(s.get('name'), s.get('status')) for s in servers]}")
    ck.check("echo 服暴露工具", bool(echo) and len(echo.get("tools") or []) > 0, f"tools={echo.get('tools') if echo else None}")
    r = await client.toggle_mcp(sid, cwd, "echo", False)
    ck.check("toggle 禁用返回 ok", r.get("ok"), str(r))
    st2 = await client.mcp_status(sid, cwd)
    e2 = next((s for s in st2.get("mcpServers", []) if s.get("name") == "echo"), None)
    ck.check("禁用后状态=disabled 或消失", (e2 is None) or e2.get("status") == "disabled", f"echo={e2}")
    r2 = await client.toggle_mcp(sid, cwd, "echo", True)
    ck.check("toggle 启用返回 ok", r2.get("ok"), str(r2))
    r3 = await client.reconnect_mcp(sid, cwd, "echo")
    ck.check("reconnect 返回 ok", r3.get("ok"), str(r3))
    return ck


async def scenario_web_tool(client: Client, cwd: str, sid: str) -> Checks:
    ck = Checks("网络工具可见(web_fetch/web_search · 探针)", info=True)
    red = await client.chat(sid, cwd,
                            "Use the WebFetch tool to fetch https://example.com and tell me the page title. "
                            "You MUST use the tool, do not answer from memory.")
    web = [t for turn in red.turns for t in turn["tools"]
           if t.get("server") or "fetch" in (t.get("name") or "").lower() or "search" in (t.get("name") or "").lower()]
    ck.check("出现网络工具 chip(server 或 client 均算)", len(web) > 0,
             f"web_tools={[(t.get('name'), t.get('server')) for t in web]}")
    return ck


async def scenario_hook_events(client: Client) -> Checks:
    ck = Checks("hook 生命周期可观测(include_hook_events · 探针)", info=True)
    cwd = tempfile.mkdtemp(prefix="cliagent_e2e_hook_")
    spec = {"cwd": cwd, "permission_mode": "bypassPermissions", "include_hook_events": True,
            "hooks": [{"event": "on_tool_pre", "action": "audit", "tools": ["Bash"]}]}
    sess = await client.create_session(cwd, spec, "hook")
    sid = sess["id"]
    red = await client.chat(sid, cwd, "Run the bash command: echo hi")
    hook_evs = [e for e in red.events if e.get("type") in ("hook_event", "hook")]
    ck.check("出现 hook 事件(SDK hook_event 或 cliagent hook)", len(hook_evs) > 0,
             f"hook_events={[e.get('type') for e in hook_evs][:6]}")
    return ck


# ----------------------------- 运行 + 报告 -----------------------------
async def main() -> int:
    backend = Backend()
    print(f"启动后端子进程 … (port {backend.port})", flush=True)
    base = backend.start()
    print(f"后端就绪:{base}", flush=True)
    client = Client(base, backend.token)
    cwd = tempfile.mkdtemp(prefix="cliagent_e2e_")
    groups: list[Checks] = []
    try:
        # R1(SDK-01 真链路):e2e-main 带编程式 agents → 后续 scenario 的 chat 触发 SDK connect,
        # 验证 agents 经 _build_agents 归一为 AgentDefinition、connect 的 asdict() 不再崩(纯持久化的 Wave5 碰不到)。
        sess = await client.create_session(cwd, {
            "cwd": cwd, "permission_mode": "bypassPermissions",
            "agents": {"researcher": {"description": "research helper", "prompt": "You research topics."}},
        }, title="e2e-main")
        sid = sess["id"]
        print(f"会话已建:{sid}  cwd={cwd}\n真跑 reclaude 中(派生子代理+后台shell,会花几十秒)…", flush=True)

        for scen in (
            lambda: scenario_wave1(client, cwd, sid),
            lambda: scenario_wave3(client, cwd, sid),
            lambda: scenario_hydrate(client, cwd, sid),
            lambda: scenario_wave5(client, cwd),
            lambda: scenario_mcp_live(client),
            lambda: scenario_web_tool(client, cwd, sid),
            lambda: scenario_hook_events(client),
        ):
            try:
                groups.append(await scen())
            except Exception as e:  # noqa: BLE001 — 单场景崩溃不终止全局
                ck = Checks("场景异常")
                ck.check(f"场景执行异常:{type(e).__name__}: {e}", False, traceback.format_exc().splitlines()[-1])
                groups.append(ck)
    finally:
        await client.aclose()
        backend.stop()

    # 报告
    total = passed = 0
    print("\n" + "=" * 68)
    print("cliAgent 无 UI 端到端测试报告")
    print("=" * 68)
    for g in groups:
        tag = " (探针,不计入总数)" if g.info else ""
        print(f"\n[{g.group}]{tag}")
        for name, ok, detail in g.items:
            if not g.info:
                total += 1
                passed += 1 if ok else 0
            mark = ("INFO-OK" if ok else "INFO--") if g.info else ("PASS" if ok else "FAIL")
            line = f"  [{mark}] {name}"
            if (not ok) and detail:
                line += f"   ← {detail}"
            elif ok and detail:
                line += f"   ({detail})"
            print(line)
    print("\n" + "-" * 68)
    print(f"总计(硬断言):{passed}/{total} 通过  ·  探针组仅报告不计入")
    print("-" * 68)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
