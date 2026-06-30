"""PPAI **软件自身**资源落点的唯一解析(中间层,纯路径,无状态)。

第一性(《公约》项目级数据隔离):软件级配置(提供商库 / 模板库 / 全局开关)= 跨所有对话共享,
落 `<可写根>/data/`(**不**随对话项目走,**不**用 `~/.xxx`)。与 project_paths(管 `<cwd>/.pp/`,
对话项目数据)物理隔离、职责不重叠。任何软件级 store 要 data/ 路径都经这里 —— 单一信源。

打包(PyInstaller)感知(单一信源):
  - 可写资产(data/)→ exe 同级目录(持久、可写);源码运行 → 仓库根。
  - 只读资产(前端 dist)→ onefile 解包目录 sys._MEIPASS;源码运行 → 仓库根。
`data/` 不入仓(KEY 永不进 git):由 data/.gitignore 强制屏蔽。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_SRC_REPO_ROOT = Path(__file__).resolve().parents[3]   # 源码:src/cliagent/sessions/data_paths.py → 仓库根

DATA_SUBDIR = "data"
PROVIDERS_SUBDIR = "providers"
TEMPLATES_SUBDIR = "templates"


def _writable_base() -> Path:
    """可写持久资产根。打包 → exe 同级;源码 → 仓库根。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _SRC_REPO_ROOT


def _bundle_base() -> Path:
    """只读打包资产根。onefile → sys._MEIPASS 解包目录;源码/onedir → 仓库根。"""
    mp = getattr(sys, "_MEIPASS", None)
    return Path(mp) if mp else _SRC_REPO_ROOT


def data_dir() -> Path:
    """可写 data/ 落点(单一信源)。CLIAGENT_DATA_DIR 显式覆盖 = 一等能力:
    测试隔离 + 部署可配数据目录共用此口。未设 → 行为与改前逐字节一致(可写根/data)。"""
    override = os.environ.get("CLIAGENT_DATA_DIR")
    return Path(override) if override else _writable_base() / DATA_SUBDIR


def providers_dir() -> Path:
    return data_dir() / PROVIDERS_SUBDIR


def templates_dir() -> Path:
    return data_dir() / TEMPLATES_SUBDIR


def frontend_dist() -> Path:
    """前端构建产物(单进程同源托管 / 打包内置)。"""
    return _bundle_base() / "web" / "dist"
