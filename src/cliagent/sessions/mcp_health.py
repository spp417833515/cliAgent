"""MCP 健康检测(底层 · 真试跑 server)—— 用户选 b 档:不只校验 JSON,而是实际拉起看能否启动。

  - url 型(sse/http):HTTP 试连 url,有响应即"可达"。
  - stdio 型(command/args):拉起子进程,发一个 MCP `initialize` JSON-RPC 握手,在超时内:
      收到合法响应 → ✅ 握手成功;进程崩/命令未找到 → ❌;进程存活但未及握手(如 npx 首次下载)→ ✅ 已启动。
    结束一律杀掉子进程(只做探活,不留后台进程)。
阻塞操作(子进程/HTTP),业务层用 asyncio.to_thread 调,不卡事件循环。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import urllib.error
import urllib.request

_log = logging.getLogger("cliagent.mcp_health")

_INIT = json.dumps({
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2024-11-05", "capabilities": {},
               "clientInfo": {"name": "cliagent-healthcheck", "version": "1"}},
})


def check_server(cfg: dict, timeout: float = 15.0) -> dict:
    """返回 {ok: bool, detail: str}。"""
    if not isinstance(cfg, dict):
        return {"ok": False, "detail": "配置不是对象"}
    if cfg.get("url"):
        return _check_url(cfg["url"], timeout)
    if cfg.get("command"):
        return _check_stdio(cfg, timeout)
    return {"ok": False, "detail": "配置缺少 command 或 url"}


def _check_url(url: str, timeout: float) -> dict:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=min(timeout, 8)) as r:
            return {"ok": True, "detail": f"HTTP {r.status} · 服务可达"}
    except urllib.error.HTTPError as e:
        return {"ok": True, "detail": f"HTTP {e.code} · 服务可达(有响应)"}
    except Exception as e:  # noqa: BLE001 — 连不上 = 不可达
        return {"ok": False, "detail": f"不可达:{type(e).__name__}: {e}"}


def _check_stdio(cfg: dict, timeout: float) -> dict:
    cmd = [cfg["command"], *[str(a) for a in (cfg.get("args") or [])]]
    base = {k: v for k, v in os.environ.items() if k not in ("CLIAGENT_TOKEN",)}  # 不把工作台令牌泄给被探测进程
    env = {**base, **{k: str(v) for k, v in (cfg.get("env") or {}).items()}}
    _log.info("MCP health 探测启动:command=%s args=%s", cmd[0], cmd[1:])   # S06 纵深:留证据(谁/什么命令被拉起)
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env, text=True)
    except FileNotFoundError:
        return {"ok": False, "detail": f"命令未找到:{cfg['command']}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"启动失败:{type(e).__name__}: {e}"}

    line: list[str] = []

    def _read():
        try:
            line.append(p.stdout.readline())
        except Exception:  # noqa: BLE001
            pass

    try:
        try:
            p.stdin.write(_INIT + "\n")
            p.stdin.flush()
        except Exception:  # noqa: BLE001 — 进程可能已退,交给下面判定
            pass
        t = threading.Thread(target=_read, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            # 线程仍阻塞在 readline = 进程存活但未及输出(如 npx 首次下载依赖)→ 已启动
            return {"ok": True, "detail": "进程已启动存活(未及完成握手, 可能正在下载依赖)"}
        if line and line[0].strip():
            try:
                msg = json.loads(line[0])
                if "result" in msg:
                    return {"ok": True, "detail": "MCP initialize 握手成功"}
                return {"ok": True, "detail": "进程有响应(非标准 initialize 结果)"}
            except Exception:  # noqa: BLE001
                return {"ok": True, "detail": "进程已输出(未解析为 JSON-RPC)"}
        # 线程已结束但无有效输出(stdout EOF)→ 进程已退;用 wait 拿准确退出码,避免 poll() 竞态误判存活
        try:
            rc = p.wait(timeout=2)
        except Exception:  # noqa: BLE001
            rc = p.poll()
        if rc is None:
            return {"ok": True, "detail": "进程已启动存活(未及完成握手, 可能正在下载依赖)"}
        err = ((p.stderr.read() or "").strip()[:200]) if p.stderr else ""
        return {"ok": False, "detail": f"进程退出码 {rc}{(' · ' + err) if err else ''}"}
    finally:
        # ROBUST-01:kill + wait + 关三管道 —— 根治子进程僵尸(defunct)/ fd 泄漏 / readline 线程被钉住
        # (关 stdout 让阻塞的 readline 收 EOF 退出,线程释放对 p 的引用)。
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            p.wait(timeout=2)   # 回收子进程,避免僵尸累积
        except Exception:  # noqa: BLE001
            pass
        for _s in (p.stdin, p.stdout, p.stderr):
            try:
                if _s:
                    _s.close()
            except Exception:  # noqa: BLE001
                pass
