"""项目文件浏览 + 真磁盘 diff(底层 · 只读)。供"看项目里有什么/改了什么"——补齐终端的文件可见性。

  - list_dir:列某目录一层(懒展开),过滤噪音目录;越界守卫(resolve 后必须在 cwd 之内,连 symlink 逃逸也挡)。
  - read_file:读文本文件(体积上限,二进制 errors=replace),只读。
  - git_diff:跑 `git diff` + `git status --short` 拿**未提交的真实改动**(含 Bash/外部工具改的,不是"拟变更")。
  - browse:应用内目录浏览器(列盘符/任意目录的子目录),供"选择项目目录"——替代 Windows 抢不到前台的原生对话框,跨平台可靠。
只读、不写盘;阻塞操作(git 子进程)由业务层走 to_thread。
"""
from __future__ import annotations

import os
import string
import subprocess
from pathlib import Path

_IGNORE = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".pp", ".idea", ".pytest_cache"}
_MAX_READ = 512 * 1024   # 512KB 文本上限


class PathRejected(Exception):
    """路径越界 / 非法 → 端点 400。"""


def _safe(cwd: str, sub: str | None) -> tuple[Path, Path]:
    if not cwd:
        raise PathRejected("缺少项目目录")
    base = Path(cwd).expanduser().resolve()
    target = (base / (sub or "")).resolve()
    if target != base and base not in target.parents:
        raise PathRejected(f"路径越出项目目录:{sub}")
    return base, target


def list_dir(cwd: str, sub: str = "") -> dict:
    _base, target = _safe(cwd, sub)
    if not target.is_dir():
        raise PathRejected("不是目录")
    entries = []
    try:
        children = list(target.iterdir())
    except PermissionError as e:
        raise PathRejected(f"无法读取目录:{e}") from e
    for p in sorted(children, key=lambda x: (x.is_file(), x.name.lower())):
        if p.name in _IGNORE:
            continue
        is_dir = p.is_dir()
        entries.append({
            "name": p.name,
            "dir": is_dir,
            "size": (p.stat().st_size if (not is_dir and p.exists()) else 0),
            "rel": str((Path(sub or "") / p.name)).replace("\\", "/"),
        })
    return {"sub": (sub or ""), "entries": entries}


def read_file(cwd: str, path: str) -> dict:
    _base, target = _safe(cwd, path)
    if not target.is_file():
        raise PathRejected("不是文件")
    size = target.stat().st_size
    raw = target.read_text(encoding="utf-8", errors="replace")
    truncated = size > _MAX_READ
    return {"path": path, "size": size, "truncated": truncated, "content": raw[:_MAX_READ] if truncated else raw}


_BROWSE_CAP = 2000   # 单层子目录上限(防病态超大目录卡死前端)


def _list_roots() -> list[dict]:
    """浏览起点:Windows 各存在盘符 + 主目录;POSIX 根 / + 主目录。"""
    roots: list[dict] = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            d = f"{letter}:\\"
            if os.path.exists(d):
                roots.append({"name": d, "path": d})
    else:
        roots.append({"name": "/", "path": "/"})
    roots.append({"name": "~ 主目录", "path": str(Path.home())})
    return roots


def browse(path: str = "") -> dict:
    """**应用内目录浏览器**(替代不可靠的原生对话框):列某目录下的子目录供点选。
    本机本地工具(localhost + 令牌守卫),可浏览整机——与原生对话框同等权限,无路径越界概念。
    path 空 → 主目录;过滤噪音目录(_IGNORE);返回当前/上级/子目录/可选根。"""
    if not path:
        path = str(Path.home())
    cur = Path(path).expanduser().resolve()
    if not cur.is_dir():
        raise PathRejected(f"不是目录:{path}")
    dirs: list[dict] = []
    try:
        children = sorted(cur.iterdir(), key=lambda x: x.name.lower())
    except (PermissionError, OSError) as e:
        raise PathRejected(f"无法读取目录:{e}") from e
    for p in children:
        if p.name in _IGNORE:
            continue
        try:
            if p.is_dir():
                dirs.append({"name": p.name, "path": str(p)})
        except OSError:
            continue   # 无权限/失效链接的条目跳过
        if len(dirs) >= _BROWSE_CAP:
            break
    parent = str(cur.parent) if cur.parent != cur else None
    return {"path": str(cur), "parent": parent, "dirs": dirs, "roots": _list_roots()}


def search_files(cwd: str, query: str = "", limit: int = 30) -> dict:
    """模糊找项目内文件(供输入框 @ 引用补全)。遍历 cwd(过滤 _IGNORE 噪音目录),
    相对路径含 query(忽略大小写)即命中;basename 命中 / 短路径优先;限 limit 个。"""
    base = Path(cwd).expanduser().resolve()
    if not base.is_dir():
        raise PathRejected(f"不是目录:{cwd}")
    q = (query or "").lower()
    hits: list[str] = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in _IGNORE]   # 原地剪枝, 不进噪音目录
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), base).replace("\\", "/")
            if not q or q in rel.lower():
                hits.append(rel)
        if len(hits) > 600:   # 硬上限, 防超大仓走全程
            break
    hits.sort(key=lambda r: (q not in os.path.basename(r).lower(), len(r), r.lower()))
    return {"files": hits[:limit], "truncated": len(hits) > limit}


def git_diff(cwd: str) -> dict:
    """未提交真实改动。非 git 仓库 → {git:false}。"""
    base = Path(cwd).expanduser().resolve()
    if not (base / ".git").exists():
        return {"git": False, "diff": "", "status": ""}
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        diff = subprocess.run(["git", "-C", str(base), "diff"], capture_output=True, text=True, timeout=20, env=env).stdout
        status = subprocess.run(["git", "-C", str(base), "status", "--short"], capture_output=True, text=True, timeout=20, env=env).stdout
    except Exception as e:  # noqa: BLE001
        return {"git": True, "error": f"{type(e).__name__}: {e}", "diff": "", "status": ""}
    return {"git": True, "diff": diff[:200000], "status": status[:20000]}
