"""技能库持久化(中间层,CRUD 原子)—— 管「正常 claude code 的全局 + 项目」技能,系统默认路径。

落点(用户 2026-06-02 锁定):
  - 全局技能:`~/.claude/skills/<name>/SKILL.md`
  - 项目技能:`<cwd>/.claude/skills/<name>/SKILL.md`
一技能一目录,目录内 `SKILL.md`(frontmatter: name/description[/allowed-tools] + markdown 正文)。
**添加即自动生成对应目录 + SKILL.md(傻瓜式)**;技能存在即被底层 CLI 自动加载、对话中可用。

root 参数注入(全局/项目两套路径都经下面 *_skills_dir 解析,单一信源;测试可传 tmp root)。
"""
from __future__ import annotations

from pathlib import Path


class SkillNotFound(Exception):
    """技能不存在 → 端点 404。"""

    def __init__(self, name: str):
        self.name = name
        super().__init__(f"技能不存在:{name}")


class SkillInvalid(Exception):
    """技能名非法(空 / `.` / `..` / 含分隔符 / 控制字符 / 纯空白)→ 端点 400。

    防穿越根因守卫:技能名必须是单一干净目录段。绝不靠 `Path(name).name` 静默取末段
    ——那对 '.'(→'')与 '..'(→'..')失效,会写/删到技能根目录本身或其父目录(可 rmtree ~/.claude)。"""

    def __init__(self, name: str):
        self.name = name
        super().__init__(f"非法技能名:{name!r}(不可为空/./../含 / 或 \\/控制字符)")


def _safe_name(name: str) -> str:
    n = (name or "").strip()
    if (not n) or n in (".", "..") or "/" in n or "\\" in n or any(ord(c) < 32 for c in n):
        raise SkillInvalid(name)
    return n


def global_skills_dir() -> Path:
    return Path.home() / ".claude" / "skills"


def project_skills_dir(cwd: str | Path) -> Path:
    return Path(cwd).expanduser().resolve() / ".claude" / "skills"


def _file(root: Path, name: str) -> Path:
    return root / _safe_name(name) / "SKILL.md"   # 防穿越:技能名先过严格校验(拒 ./../分隔符…)


def _parse_front(text: str) -> dict:
    """极简 frontmatter 提取(name/description);非完整 YAML —— 仅供列表展示。正文在 '---' 之后。"""
    meta: dict = {"name": "", "description": "", "body": text}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            front = text[3:end]
            meta["body"] = text[end + 4:].lstrip("\n")
            for line in front.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    k = k.strip()
                    if k in ("name", "description"):
                        meta[k] = v.strip()
    return meta


def _compose(name: str, description: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body or ''}"


# ----------------------------- 只读 -----------------------------
def list_skills(root: Path) -> list[dict]:
    """列某根下技能 [{name, description}](name 缺省取目录名)。"""
    if not root.exists():
        return []
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        f = d / "SKILL.md"
        if not f.exists():
            continue
        m = _parse_front(f.read_text(encoding="utf-8"))
        out.append({"name": m["name"] or d.name, "description": m["description"]})
    return out


def get(root: Path, name: str) -> dict | None:
    f = _file(root, name)
    if not f.exists():
        return None
    m = _parse_front(f.read_text(encoding="utf-8"))
    return {"name": m["name"] or Path(name).name, "description": m["description"], "body": m["body"]}


# ----------------------------- 写(傻瓜式:自动建目录 + SKILL.md) -----------------------------
def save(root: Path, name: str, description: str, body: str) -> dict:
    """新建/覆盖技能:自动建 `<root>/<name>/` 并写 SKILL.md(upsert by name)。"""
    f = _file(root, name)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(_compose(name, description, body), encoding="utf-8")
    import os
    os.replace(tmp, f)   # 原子替换
    return {"name": name, "description": description, "body": body}


def delete(root: Path, name: str) -> None:
    d = _file(root, name).parent
    if not d.exists():
        raise SkillNotFound(name)
    import shutil
    shutil.rmtree(d)
