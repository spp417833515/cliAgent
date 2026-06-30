"""Agent 模板库持久化(中间层,CRUD 原子)—— 软件级,落 `data/templates/<name>.json`,单一真相源。

一模板一文件,**name 即标识**(05 十五锁定)。模板 = 一份**全量 spec 蓝图**(系统提示/模型/权限/工具/
MCP/提供商引用…),新建会话时**拷贝**进会话 spec(copy 脱钩:改模板不动已建会话 —— 该脱钩由前端落,
后端只做纯 CRUD)。模板含 provider_id 引用、**不含 KEY**(KEY 只住提供商库),故无需脱敏。

与系统提示库(`serving/prompts/*.md`,SoT=提示文本)物理隔离、数据域不重叠(05 十五)。
写经临时文件 + os.replace 原子替换。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import data_paths


class TemplateNotFound(Exception):
    """模板不存在 → 端点 404。"""

    def __init__(self, name: str):
        self.name = name
        super().__init__(f"模板不存在:{name}")


def _root(root: Path | None) -> Path:
    return root or data_paths.templates_dir()


def _file(name: str, root: Path | None) -> Path:
    return _root(root) / f"{Path(name).name}.json"   # 防目录穿越:只取文件名部分


# ----------------------------- 只读 -----------------------------
def list_templates(root: Path | None = None) -> list[dict]:
    d = _root(root)
    if not d.exists():
        return []
    out = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))]
    out.sort(key=lambda x: x.get("created", 0))
    return out


def get(name: str, root: Path | None = None) -> dict | None:
    p = _file(name, root)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


# ----------------------------- 写(原子 · upsert by name) -----------------------------
def save(name: str, spec: dict, root: Path | None = None) -> dict:
    """按 name 落模板(存在即覆盖 spec,保留 created;不存在即新建)。name=标识,无单独 id。"""
    prev = get(name, root)
    now = time.time()
    tpl = {"name": name, "spec": spec, "created": (prev or {}).get("created", now), "updated": now}
    p = _file(name, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)   # 原子替换
    return tpl


def delete(name: str, root: Path | None = None) -> None:
    p = _file(name, root)
    if not p.exists():
        raise TemplateNotFound(name)
    p.unlink()
