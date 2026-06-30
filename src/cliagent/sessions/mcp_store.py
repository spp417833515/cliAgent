"""MCP 库持久化(中间层,CRUD 原子)—— 全局 + 项目,系统默认路径(用户 2026-06-02 锁定)。

落点:
  - 项目级:`<cwd>/.mcp.json`,格式 `{"mcpServers": {<name>: <config>}}`(CLI 标准,随项目走/可入仓)。
  - 全局级:`~/.claude.json` 顶层 `mcpServers`(CLI 标准,用户私有)。

⚠ 全局文件是 CLI 的总配置(几十个键)。写入**一律读-改-写 + 原子替换,只动 mcpServers 子树,保全其它所有键**;
JSON 损坏则抛错中止(绝不返回空覆盖销毁,= workbench 同款 fail-fast)。校验/解析在业务层,store 只做 CRUD。
"""
from __future__ import annotations

import json
import os
from pathlib import Path


class McpCorrupt(Exception):
    """MCP 配置文件存在但 JSON 损坏 → 写中止,原文件不动(防覆盖销毁)。"""

    def __init__(self, path: Path, detail: str):
        self.path = str(path)
        self.detail = detail
        super().__init__(f"MCP 配置损坏,已保留原文件:{path}({detail})")


class McpNotFound(Exception):
    """要删的 MCP server 不存在 → 端点 404。"""

    def __init__(self, name: str):
        self.name = name
        super().__init__(f"MCP server 不存在:{name}")


def project_mcp_file(cwd: str | Path) -> Path:
    return Path(cwd).expanduser().resolve() / ".mcp.json"


def global_mcp_file() -> Path:
    return Path.home() / ".claude.json"


def _read(path: Path) -> dict:
    """读整个 JSON 文件。不存在→空骨架(合法首建);损坏→抛 McpCorrupt(不返回空,防覆盖)。"""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError) as e:
        raise McpCorrupt(path, str(e)) from e
    if not isinstance(data, dict):
        raise McpCorrupt(path, "顶层不是 JSON 对象")
    return data


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)   # 原子替换:写整份(其它键已读入并原样回写 → 保全)


# ----------------------------- 只读 -----------------------------
def list_servers(path: Path) -> dict:
    """某文件的 mcpServers 子树(name -> config)。"""
    return _read(path).get("mcpServers") or {}


# ----------------------------- 写(读-改-写 · 保全其它键 · 原子) -----------------------------
def set_server(path: Path, name: str, config: dict) -> dict:
    """新增/覆盖一个 server。只动 mcpServers[name],其它键原样保全。"""
    data = _read(path)
    servers = dict(data.get("mcpServers") or {})
    servers[name] = config
    data["mcpServers"] = servers
    _write(path, data)
    return {"name": name, "config": config}


def set_servers(path: Path, new_servers: dict) -> list[str]:
    """批量新增/覆盖多个 server —— **一次读、一次改、一次原子替换**(全有或全无,无部分写)。"""
    data = _read(path)
    servers = dict(data.get("mcpServers") or {})
    servers.update(new_servers)
    data["mcpServers"] = servers
    _write(path, data)
    return list(new_servers)


def substitute_vars(obj, variables: dict):
    """递归把 MCP 配置里的 ${var} 占位替换成实值(${projectDir}/${home} 等)。纯函数。
    全局库存"带洞"的可靠配置, 导入到项目时按本项目实路径实例化 —— 单一信源、按项目落地。"""
    if isinstance(obj, str):
        for k, v in variables.items():
            obj = obj.replace("${" + k + "}", v)
        return obj
    if isinstance(obj, dict):
        return {k: substitute_vars(v, variables) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute_vars(x, variables) for x in obj]
    return obj


def delete_server(path: Path, name: str) -> None:
    data = _read(path)
    servers = dict(data.get("mcpServers") or {})
    if name not in servers:
        raise McpNotFound(name)
    del servers[name]
    data["mcpServers"] = servers
    _write(path, data)
