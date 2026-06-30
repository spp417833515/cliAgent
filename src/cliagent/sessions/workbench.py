"""工作台「会话层」持久化 —— 每项目一个 JSON 配置文件,**单一真相源**。

存:这个项目里有哪些会话(slot)、每个会话的标题 / 参数 spec / **当前记忆指针**、谁在激活。
位置:`<cwd>/.pp/sessions/workbench.json`(随对话项目走,经 project_paths.workbench_file 解析;
**不再用** `~/.cliagent`。对话历史 transcript 仍在 `~/.claude/projects`,由 reclaude 拥有,这里只存指针)。

关键概念:
- **slot(会话)** = 工作台自己的持久槽,id 形如 `ws_<hex>`(≠ transcript uuid),长期存在。
- **memory(当前记忆)** = 一段 Claude transcript 的 uuid;建会话即预生成一个(空白,直到首条消息落地 .jsonl)。
- **互斥锁**:同一项目内,任意两个 slot 不能绑同一段 memory(set_memory 处强制,违反抛 MemoryBusy)。

所有写经**模块级 asyncio.Lock + 临时文件 os.replace 原子替换**(单写者,读永远看到完整文件)。
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid

from filelock import FileLock

from . import project_paths

_lock = asyncio.Lock()   # 进程内串行(在跨进程 filelock 之上再加一层, 杜绝同进程 filelock 复用歧义)


class MemoryBusy(Exception):
    """目标记忆已被同项目别的会话占用(互斥锁)。"""

    def __init__(self, memory: str, owner: str):
        self.memory = memory
        self.owner = owner
        super().__init__(f"记忆 {memory} 已被会话 {owner} 占用")


class SlotNotFound(Exception):
    """会话(slot)不存在。→ 端点 404。"""

    def __init__(self, slot_id: str):
        self.slot_id = slot_id
        super().__init__(f"会话不存在:{slot_id}")


class WorkbenchCorrupt(Exception):
    """会话配置文件存在但 JSON 损坏 / schema 不符。

    绝不可当成空项目:任何写路径(create/update_spec/set_memory…)都先 _read,
    此处 raise 即让写中止 —— **原文件保持不动**,避免被原子写覆盖销毁(修复 P0-2)。
    """

    def __init__(self, path: "Path", detail: str):
        self.path = str(path)
        self.detail = detail
        super().__init__(f"会话配置损坏:{path}({detail})")


# ----------------------------- 文件读写(原子 + 跨进程锁) -----------------------------
def _path(cwd: str | None):
    return project_paths.workbench_file(cwd)   # <cwd>/.pp/sessions/workbench.json


def _file_lock(cwd: str | None) -> FileLock:
    """跨进程 OS 文件锁(read-check-write + 原子写整体在此锁内,防多 worker/重启重叠绕过互斥)。"""
    lp = project_paths.lock_file(cwd)
    lp.parent.mkdir(parents=True, exist_ok=True)
    return FileLock(str(lp), timeout=15)


class _guard:
    """写临界区:进程内 asyncio 锁 + 跨进程文件锁。read-check-write 全程持有。"""

    def __init__(self, cwd: str | None):
        self._cwd = cwd
        self._fl: FileLock | None = None

    async def __aenter__(self):
        await _lock.acquire()
        try:
            self._fl = _file_lock(self._cwd)
            self._fl.acquire()
        except BaseException:
            _lock.release()
            raise
        return self

    async def __aexit__(self, *exc):
        try:
            if self._fl is not None:
                self._fl.release()
        finally:
            _lock.release()


def _empty(cwd: str | None) -> dict:
    return {"version": 1, "cwd": cwd, "active_id": None, "sessions": []}


def _read(cwd: str | None) -> dict:
    """读会话配置。**fail-fast 区分两类**(修复 P0-2 数据丢失):
    - 文件不存在 → 空骨架(合法首建)。
    - 文件存在但损坏/schema 不符 → raise WorkbenchCorrupt(绝不返回空, 否则后续原子写会覆盖销毁)。
    其它读错误(权限等)向上抛, 不掩盖。
    """
    p = _path(cwd)
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty(cwd)            # 合法首建
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as e:
        raise WorkbenchCorrupt(p, f"JSON 解析失败: {e}") from e
    if not (isinstance(data, dict) and isinstance(data.get("sessions"), list)):
        raise WorkbenchCorrupt(p, "schema 不符:缺 sessions[] 数组")
    data.setdefault("cwd", cwd)
    data.setdefault("active_id", None)
    return data


def _write(cwd: str | None, data: dict) -> None:
    p = _path(cwd)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)  # 原子替换


def _find_in(data: dict, slot_id: str) -> dict | None:
    return next((s for s in data["sessions"] if s.get("id") == slot_id), None)


def _default_title(data: dict) -> str:
    return f"新会话 {len(data['sessions']) + 1}"


# ----------------------------- 只读 -----------------------------
async def load(cwd: str | None) -> dict:
    return _read(cwd)


async def list_sessions(cwd: str | None) -> list[dict]:
    return _read(cwd)["sessions"]


async def get(cwd: str | None, slot_id: str) -> dict | None:
    return _find_in(_read(cwd), slot_id)


# ----------------------------- 写(进程内锁 + 跨进程锁 + 原子) -----------------------------
async def create(cwd: str | None, spec: dict, title: str | None = None) -> dict:
    async with _guard(cwd):
        data = _read(cwd)
        now = time.time()
        slot = {
            "id": "ws_" + uuid.uuid4().hex,
            "title": title or _default_title(data),
            "memory": str(uuid.uuid4()),  # 预生成空白记忆 uuid(我们说了算, 无 readback)
            "spec": spec,
            "created": now,
            "updated": now,
        }
        data["sessions"].append(slot)
        data["active_id"] = slot["id"]
        data["cwd"] = cwd
        _write(cwd, data)
        return slot


async def fork(cwd: str | None, slot_id: str, title: str | None = None) -> dict:
    """从某 slot 分叉出新 slot:复制其 spec,新建空白 memory uuid,并记 fork_from=父记忆。

    新 slot 首次 chat 时(build_config 见 fork_from + 父有转写)把父历史分叉进这个新 uuid,
    父子两条 transcript 独立 —— 不违反"一记忆一 slot"互斥(新 uuid 谁都没占)。"""
    async with _guard(cwd):
        data = _read(cwd)
        parent = _find_in(data, slot_id)
        if parent is None:
            raise SlotNotFound(slot_id)
        now = time.time()
        slot = {
            "id": "ws_" + uuid.uuid4().hex,
            "title": title or (parent.get("title", "会话") + " 的分叉"),
            "memory": str(uuid.uuid4()),          # 新空白 uuid(分叉落点, 我们说了算)
            "fork_from": parent.get("memory"),    # 一次性提示:从父记忆分叉(物化后失效)
            "spec": dict(parent.get("spec") or {}),
            "created": now,
            "updated": now,
        }
        data["sessions"].append(slot)
        data["active_id"] = slot["id"]
        _write(cwd, data)
        return slot


async def update_spec(cwd: str | None, slot_id: str, spec: dict) -> dict:
    async with _guard(cwd):
        data = _read(cwd)
        slot = _find_in(data, slot_id)
        if slot is None:
            raise SlotNotFound(slot_id)
        slot["spec"] = spec
        slot["updated"] = time.time()
        _write(cwd, data)
        return slot


async def rename(cwd: str | None, slot_id: str, title: str) -> dict:
    async with _guard(cwd):
        data = _read(cwd)
        slot = _find_in(data, slot_id)
        if slot is None:
            raise SlotNotFound(slot_id)
        slot["title"] = title
        slot["updated"] = time.time()
        _write(cwd, data)
        return slot


async def set_memory(cwd: str | None, slot_id: str, memory: str) -> dict:
    """把 slot 的当前记忆改为 memory。互斥:被别的 slot 占用则抛 MemoryBusy。"""
    async with _guard(cwd):
        data = _read(cwd)
        for s in data["sessions"]:
            if s["id"] != slot_id and s.get("memory") == memory:
                raise MemoryBusy(memory, s["id"])
        slot = _find_in(data, slot_id)
        if slot is None:
            raise SlotNotFound(slot_id)
        slot["memory"] = memory
        slot["updated"] = time.time()
        _write(cwd, data)
        return slot


async def set_active(cwd: str | None, slot_id: str | None) -> None:
    async with _guard(cwd):
        data = _read(cwd)
        data["active_id"] = slot_id
        _write(cwd, data)


async def delete(cwd: str | None, slot_id: str) -> None:
    async with _guard(cwd):
        data = _read(cwd)
        data["sessions"] = [s for s in data["sessions"] if s.get("id") != slot_id]
        if data.get("active_id") == slot_id:
            data["active_id"] = data["sessions"][-1]["id"] if data["sessions"] else None
        _write(cwd, data)
