"""项目级数据落点的**唯一解析**(逻辑层,纯函数,无状态)。

第一性(《公约》项目级数据隔离):会话元数据 = 对话项目数据 → 落 `<cwd>/.pp/sessions/`,
随项目走、自包含、不依赖全局 `~/.xxx`。任何模块要 `.pp/` 路径都经这里,
不各自硬编码 `Path.home()` 或拼 `.pp` —— 单一信源。

(对话历史 transcript 仍由 reclaude 落 `~/.claude`,是外部资产,不在此模块管辖。)
"""
from __future__ import annotations

from pathlib import Path

PP_DIR = ".pp"
SESSIONS_SUBDIR = "sessions"
WORKBENCH_FILE = "workbench.json"
LOCK_FILE = "workbench.lock"


def _norm(cwd: str | Path | None) -> Path:
    if not cwd:
        raise ValueError("project_paths 需要一个具体项目目录(cwd 不能为空)")
    return Path(cwd).expanduser().resolve()


def project_pp(cwd: str | Path | None) -> Path:
    return _norm(cwd) / PP_DIR


def sessions_dir(cwd: str | Path | None) -> Path:
    return project_pp(cwd) / SESSIONS_SUBDIR


def workbench_file(cwd: str | Path | None) -> Path:
    return sessions_dir(cwd) / WORKBENCH_FILE


def lock_file(cwd: str | Path | None) -> Path:
    return sessions_dir(cwd) / LOCK_FILE


def attachments_dir(cwd: str | Path | None) -> Path:
    return project_pp(cwd) / "attachments"   # <cwd>/.pp/attachments/(上传的图片/文件,Agent 用 Read 看)
