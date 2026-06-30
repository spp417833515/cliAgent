"""技能 GitHub 同步(单向只读 pull · C-8 · 用户 2026-06-02:从 GitHub 拉技能落盘)。

一键拉取:`git clone --depth 1 <repo>` → 扫出所有含 SKILL.md 的目录 → 拷进全局技能库
(`~/.claude/skills/<name>/`,远端权威:同名覆盖)。鉴权走系统 git 的环境(公开仓直接克隆;
私有仓用用户已配的 git 凭据/gh)。扫描+拷贝是纯文件逻辑(可单测),git 子进程薄封装。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import skill_store


class SyncError(Exception):
    """同步失败(git 不可用 / clone 失败 / 仓库无技能 / 子目录不存在)→ 端点 400。"""


def _resolve_subdir(repo: Path, subdir: str | None) -> Path:
    """把 subdir 解析为 clone 仓库内的绝对路径;越界(.. / 绝对路径)→ SyncError。可单测纯逻辑。"""
    base = repo.resolve()
    root = (repo / subdir).resolve() if subdir else base
    try:
        root.relative_to(base)
    except ValueError as e:
        raise SyncError(f"subdir 必须位于仓库内:{subdir}") from e
    return root


def _collect_skill_dirs(src: Path) -> list[Path]:
    """src 下所有「含 SKILL.md 的目录」(每个=一个技能),按名排序去重。"""
    return sorted({f.parent for f in src.rglob("SKILL.md")}, key=lambda p: p.name)


def _install(skill_dirs: list[Path], dest: Path) -> list[str]:
    """把技能目录拷进 dest(同名先删后拷 = 远端权威),返回落盘的技能名。"""
    dest.mkdir(parents=True, exist_ok=True)
    names = []
    for d in skill_dirs:
        target = dest / d.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(d, target)
        names.append(d.name)
    return names


_ALLOWED_SCHEMES = ("https://", "http://", "ssh://", "git://", "git@")


def pull_skills(repo_url: str, subdir: str | None = None, dest: Path | None = None) -> dict:
    """clone 仓库 → 扫 SKILL.md → 拷进 dest(默认全局技能库)。返回 {pulled:[名…]}。"""
    u = (repo_url or "").strip()
    if not u:
        raise SyncError("请填写 GitHub 仓库地址")
    # 安全:只允许常规网络传输;拒绝 ext::(=任意命令执行)/ file://(本地信息泄漏)/ -开头(参数注入)。
    if not u.lower().startswith(_ALLOWED_SCHEMES):
        raise SyncError("仓库地址必须以 https:// / ssh:// / git@ 开头(拒绝 ext::/file:// 等危险 git 传输)")
    dest = dest or skill_store.global_skills_dir()
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}   # 不弹交互式认证(防挂起)
    with tempfile.TemporaryDirectory(prefix="skillsync_") as tmp:
        repo = Path(tmp) / "repo"
        try:
            r = subprocess.run(
                ["git", "-c", "protocol.ext.allow=never", "-c", "protocol.file.allow=never",
                 "clone", "--depth", "1", "--", u, str(repo)],
                capture_output=True, text=True, timeout=180, env=env,
            )
        except FileNotFoundError as e:
            raise SyncError("找不到 git 命令(请先安装 git)") from e
        except subprocess.TimeoutExpired as e:
            raise SyncError("git clone 超时(>180s)") from e
        if r.returncode != 0:
            raise SyncError(f"git clone 失败:{(r.stderr or '').strip()[:300]}")
        root = _resolve_subdir(repo, subdir)   # 边界:subdir 必须落在 clone 仓库内(拒 .. / 绝对路径)
        if not root.exists():
            raise SyncError(f"仓库内子目录不存在:{subdir}")
        dirs = _collect_skill_dirs(root)
        if not dirs:
            raise SyncError("仓库内未找到任何 SKILL.md(不是技能仓库?)")
        return {"pulled": _install(dirs, dest)}
