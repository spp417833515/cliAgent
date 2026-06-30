"""会话存储适配层(逻辑层)—— 唯一封装 SDK 的会话持久化/恢复 API。

reclaude/Claude Code 把每个会话持久化为 ~/.claude/projects/<project_key>/<uuid>.jsonl。
SDK 的 ``claude_agent_sdk._internal.sessions`` 提供稳定的只读列举/读取函数(head/tail
读取, 不全量解析)。本模块是**唯一**导入该 _internal 模块的地方(单一信源:SDK 改版
只改这里), 把 SDKSessionInfo / SessionMessage 映射成普通 dict 给上层。纯函数, 无状态。
"""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Any

from claude_agent_sdk._internal.sessions import (  # noqa: PLC2701 — 单点隔离 _internal 导入
    get_session_info as _sdk_get_session_info,
    get_session_messages as _sdk_get_session_messages,
    list_sessions as _sdk_list_sessions,
    project_key_for_directory as _sdk_project_key,
)
from claude_agent_sdk import (  # 会话【写】操作公共 API(S2 · 仍归本模块单点隔离)
    delete_session as _sdk_delete_session,
    fork_session as _sdk_fork_session,
    rename_session as _sdk_rename_session,
    tag_session as _sdk_tag_session,
)


# --------------------------- 列举 ---------------------------
def _info_to_dict(info: Any) -> dict[str, Any]:
    title = info.custom_title or info.summary or info.first_prompt or "(未命名会话)"
    return {
        "session_id": info.session_id,
        "title": title,
        "summary": info.summary,
        "first_prompt": info.first_prompt,
        "cwd": info.cwd,
        "last_modified": info.last_modified,   # epoch ms
        "created_at": info.created_at,
        "git_branch": info.git_branch,
        "tag": info.tag,
        "file_size": info.file_size,
    }


def list_recent(directory: str | None = None, limit: int = 30) -> list[dict]:
    """最近会话(directory 省略 = 跨全部项目;按 last_modified 降序)。"""
    infos = _sdk_list_sessions(directory=directory or None, limit=limit)
    return [_info_to_dict(i) for i in infos]


def get_info(session_id: str, directory: str | None = None) -> dict | None:
    info = _sdk_get_session_info(session_id, directory=directory or None)
    return _info_to_dict(info) if info else None


def recent_dirs(limit: int = 20) -> list[str]:
    """最近用过的工作目录:全局会话的 cwd 去重(最近优先)。复用会话即信源, 不另建存储。"""
    seen: list[str] = []
    for info in _sdk_list_sessions(limit=200):
        d = info.cwd
        if d and d not in seen:
            seen.append(d)
            if len(seen) >= limit:
                break
    return seen


def list_projects(limit: int = 30) -> list[dict]:
    """最近项目 = 全局会话按 cwd 分组。返回 [{cwd, sessions(数量), last_modified, recent_title}],按最近活动降序。"""
    groups: dict[str, dict] = {}
    for i in _sdk_list_sessions(limit=500):   # 已按 last_modified 降序
        d = i.cwd
        if not d:
            continue
        g = groups.get(d)
        title = i.custom_title or i.summary or i.first_prompt or ""
        if g is None:
            groups[d] = {"cwd": d, "sessions": 1, "last_modified": i.last_modified, "recent_title": title}
        else:
            g["sessions"] += 1   # 首次出现即最近(列表已降序), 故 last_modified/title 保留首条
    return sorted(groups.values(), key=lambda x: x["last_modified"] or 0, reverse=True)[:limit]


def project_key(directory: str | None = None) -> str:
    return _sdk_project_key(directory)


def _projects_root() -> Path:
    return Path.home() / ".claude" / "projects"


def delete_project(directory: str | None, root: Path | None = None) -> dict:
    """**物理删除**该项目的对话历史目录 `~/.claude/projects/<key>/`(不可逆)。

    主页项目即从此处按 cwd 分组加载;删它 → 该项目从主页消失、聊天记录永久删除。
    **不碰** `<cwd>/.pp/`(用户项目目录里的工作台/知识库)。
    容器守卫:只允许删 projects 根下的子目录(d==根 或越界 → 拒),防 key 异常误删。"""
    base = (root or _projects_root()).resolve()
    d = (base / project_key(directory)).resolve()
    if d == base or base not in d.parents:
        raise ValueError(f"拒绝删除:{d} 不在项目历史根 {base} 之下")
    removed = d.exists()
    if removed:
        shutil.rmtree(d, onerror=_force_rm)   # Windows 只读/属性位导致删不掉 → 改可写重试
    return {"ok": True, "removed": removed, "dir": str(d), "lingered": d.exists()}


def _force_rm(func, path, _exc):
    # rmtree 失败回调:多为 Windows 只读位 → 置可写再删;实在被占用则跳过(尽力而为)。
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


# --------------------------- 会话【写】操作(S2 · transcript 级,薄包装,业务层转译错误)---------------------------
def fork_transcript(session_id: str, directory: str | None = None,
                    up_to_message_id: str | None = None, title: str | None = None) -> dict:
    """从某会话 transcript 分叉出独立新会话(新 uuid,复制截止某消息的历史;父 transcript 不变)。
    返回 {session_id: 新uuid}。区别于工作台 slot 级 wb.fork(那是新空白 memory + fork_from 提示)。"""
    r = _sdk_fork_session(session_id, directory=directory, up_to_message_id=up_to_message_id, title=title)
    return {"session_id": r.session_id}


def rename_transcript(session_id: str, title: str, directory: str | None = None) -> None:
    """改会话标题(追加 custom-title 条目,最近者生效)。"""
    _sdk_rename_session(session_id, title, directory=directory)


def delete_transcript(session_id: str, directory: str | None = None) -> None:
    """**硬删**单会话 transcript(<id>.jsonl + 子代理目录,不可逆)。
    与 delete_project(整项目目录)、wb.delete(slot 登记)三层语义区分:本函数只删一条 transcript。"""
    _sdk_delete_session(session_id, directory=directory)


def tag_transcript(session_id: str, tag: str | None, directory: str | None = None) -> None:
    """给会话打标签(tag=None 清除)。Unicode 净化由 SDK 做。"""
    _sdk_tag_session(session_id, tag, directory=directory)


# --------------------------- 目录校验 ---------------------------
def validate_dir(path: str) -> dict:
    """校验服务端路径:存在 / 是目录 / 可读。返回 {ok, abspath?, error?}。"""
    p = (path or "").strip()
    if not p:
        return {"ok": False, "error": "路径为空"}
    ap = os.path.abspath(os.path.expanduser(p))
    if not os.path.exists(ap):
        return {"ok": False, "abspath": ap, "error": "目录不存在"}
    if not os.path.isdir(ap):
        return {"ok": False, "abspath": ap, "error": "不是目录"}
    if not os.access(ap, os.R_OK):
        return {"ok": False, "abspath": ap, "error": "不可读"}
    return {"ok": True, "abspath": ap}


# --------------------------- 历史回放 ---------------------------
def _s(v: Any) -> str:
    """强制成字符串:None→''、str 原样、其它 str()。修复 `null≠缺失` 的 .get(k,'') 盲点
    (块里 text=JSON null 时 .get('text','') 返回 None, 不是 '')。"""
    if v is None:
        return ""
    return v if isinstance(v, str) else str(v)


def _trunc(s: str, n: int = 2000) -> str:
    return s if len(s) <= n else s[:n] + f"\n…(已截断 {len(s) - n} 字)"


def tool_result_text(content: Any) -> str:
    """工具结果 content(str / 块列表)→ 截断后的纯文本。store 回放与 serving 实时共用(单一信源)。"""
    return _trunc(_stringify(content))


def _stringify(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        parts: list[str] = []
        for x in v:
            if isinstance(x, dict):
                xt = x.get("type")
                if xt == "text":
                    parts.append(_s(x.get("text")))
                elif xt in ("image", "document"):
                    parts.append(f"[{xt}]")            # 不物化 base64
                else:
                    parts.append(_trunc(_s(x), 200))
            else:
                parts.append(_trunc(_s(x), 200))
        return "\n".join(parts)
    return _s(v)


# 内部脚手架消息(slash 命令 / 续接摘要 / 本地命令输出)不是用户真发的, 回放里跳过
_SCAFFOLD_MARKERS = (
    "<command-name>", "<command-message>", "<local-command-stdout>",
    "<session-start-hook>", "This session is being continued",
    "Caveat: The messages below",
)


def _is_scaffold(text: str) -> bool:
    t = (text or "").lstrip()[:200]
    return any(mk in t for mk in _SCAFFOLD_MARKERS)


def _blocks_from_content(content: Any) -> list[dict]:
    """把一条消息的 content(str 或块列表)抽成前端可渲染的块。"""
    blocks: list[dict] = []
    if isinstance(content, str):
        if content.strip():
            blocks.append({"kind": "text", "text": content})
        return blocks
    if not isinstance(content, list):
        return blocks
    for b in content:
        if not isinstance(b, dict):
            blocks.append({"kind": "text", "text": _s(b)})
            continue
        btype = b.get("type")
        if btype == "text":
            txt = _s(b.get("text"))
            if txt.strip():
                blocks.append({"kind": "text", "text": txt})
        elif btype == "thinking":
            blocks.append({"kind": "thinking", "text": _s(b.get("thinking"))})
        elif btype == "tool_use":
            blocks.append({"kind": "tool_use", "id": _s(b.get("id")), "name": _s(b.get("name")), "input": b.get("input")})
        elif btype == "tool_result":
            blocks.append({
                "kind": "tool_result",
                "tool_use_id": _s(b.get("tool_use_id")),
                "is_error": bool(b.get("is_error")),
                "text": tool_result_text(b.get("content")),
            })
    return blocks


def get_messages(session_id: str, directory: str | None = None, limit: int | None = None) -> list[dict]:
    """回放历史:[{role, blocks}], role ∈ user/assistant。

    - limit=None 取全部(含最近, 修复『取最早 500 条』);
    - 相邻同 role 合并成一条(对齐实时『一轮一气泡』, 修复回放碎片化);
    - 跳过内部脚手架 user 消息(/compact、<command-name> 等);
    - 单条坏记录(畸形块)被跳过, 不击穿整批回放。
    """
    msgs = _sdk_get_session_messages(session_id, directory=directory or None, limit=limit)
    out: list[dict] = []
    for m in msgs:
        role = getattr(m, "type", None)
        msg = getattr(m, "message", None)
        content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
        try:
            blocks = _blocks_from_content(content)
        except Exception:  # noqa: BLE001 — 单条坏块不应让 /open、/messages 端点 500
            continue
        if not blocks:
            continue
        if role == "user" and all(b["kind"] == "text" and _is_scaffold(b["text"]) for b in blocks):
            continue
        if out and out[-1]["role"] == role:
            out[-1]["blocks"].extend(blocks)
        else:
            out.append({"role": role, "blocks": blocks})
    return out
