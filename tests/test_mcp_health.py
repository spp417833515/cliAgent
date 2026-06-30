"""ROBUST-01 回归:_check_stdio 探测判定正确 + 不挂死(资源回收 kill+wait+close 见源码 finally)。

真起子进程(sys.executable -c），确定性、无外网。重点:对"持续运行不退出"的 MCP server,必须靠
"读一行即判定"而非等进程结束(否则每次探测必超时),且超时分支按时返回不挂死。
"""
import sys

from cliagent.sessions.mcp_health import _check_stdio


def test_command_not_found():
    r = _check_stdio({"command": "/nonexistent/xyz_mcp"}, timeout=5)
    assert r["ok"] is False and "命令未找到" in r["detail"]


def test_process_crash_nonzero_exit():
    r = _check_stdio({"command": sys.executable, "args": ["-c", "import sys; sys.exit(3)"]}, timeout=5)
    assert r["ok"] is False and "退出码" in r["detail"]


def test_initialize_handshake_success():
    # 回一行带 result 的 JSON-RPC 即判握手成功(不需进程退出 —— 复刻真实 MCP server 行为)
    code = ("import sys, json; sys.stdin.readline(); "
            "sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':1,'result':{}}) + chr(10)); sys.stdout.flush()")
    r = _check_stdio({"command": sys.executable, "args": ["-c", code]}, timeout=10)
    assert r["ok"] is True and "握手成功" in r["detail"]


def test_long_running_server_alive_returns_fast():
    # 持续运行不退出(MCP 典型):超时内无完整响应但进程活 → ok「已启动」;且必须按时返回不挂死
    r = _check_stdio({"command": sys.executable, "args": ["-c", "import time; time.sleep(30)"]}, timeout=1)
    assert r["ok"] is True
