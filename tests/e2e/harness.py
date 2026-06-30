"""无 UI 的端到端测试骨架 —— 替代前端浏览器。

三块:
  1. Reducer  : ChatView.handleEvent 的 Python 等价物。把 SSE 事件归约成与前端
                **相同的投影**(tasks → live shells/subagents、上下文、消息),断言即断在
                "UI 会显示什么"上。
  2. Backend  : 自起一个 uvicorn 子进程(独立端口 + 临时 data + 已知令牌),跑完即停。
                真服务器 → 真 reclaude 子进程 → 真 SSE,和生产路径一致。
  3. Client   : httpx 异步客户端,镜像 api.js 的每个调用 + chat 的 SSE 读取(支持
                on_event 中途回调,等价于"用户看到事件后点了按钮")。
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import time

import httpx

PROJ = pathlib.Path(__file__).resolve().parents[2]
PY = str(PROJ / ".venv" / "Scripts" / "python.exe")


# ----------------------------- 1. Reducer(= 前端 handleEvent)-----------------------------
class Reducer:
    """单一信源地把 SSE 事件归约成前端同款投影。跨轮保留 tasks/上下文;每轮新建 assistant 消息。"""

    def __init__(self) -> None:
        self.tasks: dict[str, dict] = {}      # task_id -> {task_id,desc,task_type,status,lastTool,usage,summary}
        self.ctx_tokens = 0
        self.turn: dict | None = None
        self.turns: list[dict] = []
        self.events: list[dict] = []          # 本次会话所有原始事件(供断言)

    def begin_turn(self) -> None:
        self.turn = {"content": "", "thinking": "", "tools": [], "hookLog": [], "sys": [],
                     "perms": [], "checkpoint": None, "tokensIn": 0, "tokensOut": 0,
                     "cost": None, "error": None, "streaming": True}

    def end_turn(self) -> None:
        if self.turn is not None:
            self.turn["streaming"] = False
            self.turns.append(self.turn)
            self.turn = None

    def _upsert_task(self, tid: str | None, patch: dict) -> None:
        if not tid:
            return
        t = self.tasks.get(tid)
        if t is None:
            t = {"task_id": tid, "status": "running", "desc": "", "task_type": None,
                 "lastTool": None, "usage": None, "summary": None}
            self.tasks[tid] = t
        t.update(patch)

    def handle(self, ev: dict) -> None:
        self.events.append(ev)
        t = ev.get("type")
        m = self.turn or {}
        if t == "text_delta":
            m["content"] += ev.get("text", "")
        elif t == "thinking_delta":
            m["thinking"] += ev.get("text", "")
        elif t == "tool_call":
            m["tools"].append({"id": ev.get("id"), "name": ev.get("name"), "input": ev.get("input") or {},
                               "server": ev.get("server", False), "result": None, "is_error": None})
        elif t == "tool_result":
            tid = ev.get("tool_use_id")
            hit = next((x for x in m["tools"] if x.get("id") == tid), None)
            if hit:
                hit["result"] = ev.get("content"); hit["is_error"] = ev.get("is_error")
            else:
                m["tools"].append({"id": tid, "name": "(result)", "result": ev.get("content"),
                                   "is_error": ev.get("is_error"), "server": ev.get("server", False)})
        elif t == "task_started":
            self._upsert_task(ev.get("task_id"), {"desc": ev.get("desc", ""), "task_type": ev.get("task_type"), "status": "running"})
        elif t == "task_progress":
            patch = {"lastTool": ev.get("last_tool_name"), "usage": ev.get("usage")}
            if ev.get("desc"):
                patch["desc"] = ev["desc"]
            self._upsert_task(ev.get("task_id"), patch)
        elif t == "task_notification":
            self._upsert_task(ev.get("task_id"), {"status": ev.get("status") or "completed", "summary": ev.get("summary")})
        elif t == "mirror_error":
            m["sys"].append("mirror_error:" + (ev.get("error") or ""))
        elif t == "hook_event":
            m["sys"].append("hook:" + (ev.get("name") or "") + "/" + (ev.get("phase") or ""))
        elif t == "rate_limit":
            m["sys"].append("rate_limit")
        elif t == "permission_request":
            m["perms"].append(ev)
        elif t == "checkpoint":
            if not m.get("checkpoint"):
                m["checkpoint"] = ev.get("user_message_id")
        elif t == "usage_snapshot":
            if ev.get("input"):
                m["tokensIn"] = ev["input"]            # 四项独立:input 不再含 cache(R-T/T4)。上下文占用唯一源=/context,不再用 usage 帧驱动 ctx_tokens
            if ev.get("output") is not None:
                m["tokensOut"] = ev["output"]
            m["cacheRead"] = ev.get("cache_read"); m["cacheCreation"] = ev.get("cache_creation"); m["total"] = ev.get("total")
        elif t == "turn_end":
            if ev.get("result"):
                m["content"] = ev["result"]
            # 2.1 去固化:m.cost = 本轮成本 turn_cost(差值),非累计 cost_usd(同步前端修正)
            m["cost"] = ev.get("turn_cost") if ev.get("turn_cost") is not None else ev.get("cost_usd")
            m["total_cost"] = ev.get("cost_usd")   # 会话累计(子进程级),供断言对照
            if ev.get("is_error"):
                m["error"] = m.get("error") or "(turn error)"
        elif t == "error":
            m["error"] = ev.get("message")

    # ---- 前端同款派生 ----
    def live_tasks(self) -> list[dict]:
        return [t for t in self.tasks.values() if t["status"] == "running"]

    def shells(self) -> list[dict]:
        return [t for t in self.live_tasks() if t["task_type"] == "local_bash"]

    def subagents(self) -> list[dict]:
        return [t for t in self.live_tasks() if t["task_type"] != "local_bash"]

    @staticmethod
    def main_tools(turn: dict) -> list[dict]:
        """= MessageList.mainTools:主气泡只渲染非 Agent/Task 的工具(子代理在 dock)。
        注:原始 turn['tools'] 存全部(同 ChatView.m.tools);过滤只发生在展示层。"""
        return [t for t in turn.get("tools", []) if (t.get("name") or "") not in ("Agent", "Task")]

    def task_types_seen(self) -> set[str]:
        return {t["task_type"] for t in self.tasks.values() if t["task_type"]}

    def notifications(self, status: str | None = None) -> list[dict]:
        ns = [e for e in self.events if e.get("type") == "task_notification"]
        return [e for e in ns if status is None or e.get("status") == status]


# ----------------------------- 2. Backend(自起 uvicorn 子进程)-----------------------------
def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Backend:
    def __init__(self, token: str = "e2e-token-stable") -> None:
        self.token = token
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen | None = None

    def start(self, ready_timeout: float = 40.0) -> str:
        env = dict(os.environ)
        env["CLIAGENT_TOKEN"] = self.token            # 引号无尾空格(由 dict 赋值,天然干净)
        self.proc = subprocess.Popen(
            [PY, "-m", "uvicorn", "cliagent.serving.app:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(PROJ), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + ready_timeout
        while time.monotonic() < deadline:
            try:
                if httpx.get(self.base + "/api/health", timeout=1).status_code == 200:
                    return self.base
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
        self.stop()
        raise RuntimeError("backend 未在超时内就绪")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except Exception:  # noqa: BLE001
                self.proc.kill()
        self.proc = None


# ----------------------------- 3. Client(= api.js + chat reader)-----------------------------
class Client:
    """镜像 api.js 每个调用 + chat 的 SSE 读取。chat 支持 on_event 中途回调(= 用户看到事件后操作)。"""

    def __init__(self, base: str, token: str) -> None:
        self.http = httpx.AsyncClient(base_url=base, headers={"X-Cliagent-Token": token},
                                      timeout=httpx.Timeout(300.0, read=300.0))
        self.reducer = Reducer()

    async def aclose(self) -> None:
        await self.http.aclose()

    # ---- 工作台会话 ----
    async def create_session(self, cwd: str, spec: dict, title: str = "e2e") -> dict:
        r = await self.http.post("/api/ws/sessions", json={"cwd": cwd, "spec": spec, "title": title})
        r.raise_for_status()
        return r.json()["session"]

    async def list_sessions(self, cwd: str) -> list[dict]:
        r = await self.http.get("/api/ws/sessions", params={"directory": cwd})
        r.raise_for_status()
        return r.json().get("sessions", r.json())

    async def hydrate(self, session_id: str, cwd: str) -> dict:
        r = await self.http.get(f"/api/ws/sessions/{session_id}/hydrate", params={"directory": cwd})
        r.raise_for_status()
        return r.json()

    # ---- chat(SSE)----
    async def chat(self, session_id: str, cwd: str, message: str, on_event=None) -> Reducer:
        self.reducer.begin_turn()
        async with self.http.stream("POST", "/api/chat",
                                    json={"session_id": session_id, "cwd": cwd, "message": message}) as resp:
            resp.raise_for_status()
            buf = ""
            async for chunk in resp.aiter_text():
                buf += chunk
                while "\n\n" in buf:
                    frame, buf = buf.split("\n\n", 1)
                    line = next((ln for ln in frame.split("\n") if ln.startswith("data: ")), None)
                    if not line:
                        continue
                    ev = json.loads(line[6:])
                    if ev.get("type") == "done":
                        self.reducer.end_turn()
                        return self.reducer
                    self.reducer.handle(ev)
                    if on_event is not None:
                        await on_event(ev)
        self.reducer.end_turn()
        return self.reducer

    # ---- 控制面(Wave1/3)。R-B:所有运行时调用必带 cwd(后端归属守卫)。----
    async def stop_task(self, session_id: str, cwd: str, task_id: str) -> dict:
        return (await self.http.post("/api/session/stop-task", json={"session_id": session_id, "cwd": cwd, "task_id": task_id})).json()

    async def context_usage(self, session_id: str, cwd: str) -> dict:
        return (await self.http.get("/api/session/context-usage", params={"session_id": session_id, "cwd": cwd})).json()

    async def mcp_status(self, session_id: str, cwd: str) -> dict:
        return (await self.http.get("/api/session/mcp-status", params={"session_id": session_id, "cwd": cwd})).json()

    async def reconnect_mcp(self, session_id: str, cwd: str, name: str) -> dict:
        return (await self.http.post("/api/session/mcp-reconnect", json={"session_id": session_id, "cwd": cwd, "name": name})).json()

    async def toggle_mcp(self, session_id: str, cwd: str, name: str, enabled: bool) -> dict:
        return (await self.http.post("/api/session/mcp-toggle", json={"session_id": session_id, "cwd": cwd, "name": name, "enabled": enabled})).json()

    async def subagents(self, session_id: str, cwd: str) -> dict:
        return (await self.http.get("/api/session/subagents", params={"session_id": session_id, "cwd": cwd})).json()

    async def subagent_messages(self, session_id: str, cwd: str, agent_id: str) -> dict:
        return (await self.http.get("/api/session/subagent-messages", params={"session_id": session_id, "cwd": cwd, "agent_id": agent_id})).json()

    async def interrupt(self, session_id: str, cwd: str) -> dict:
        return (await self.http.post("/api/session/interrupt", json={"session_id": session_id, "cwd": cwd})).json()
