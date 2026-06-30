"""系统提示词模板装载(逻辑层)。

模板就是 ``prompts/*.md`` 文件,文件名(去扩展名)= 模板名。新增模板 = 丢一个 .md
进去,无需改代码(单一信源:文件系统)。默认模板 = 《编码与协作公约》。
"""
from __future__ import annotations

from pathlib import Path

_PROMPTS_DIR = Path(__file__).parent / "prompts"
DEFAULT_TEMPLATE = "编码与协作公约"


def _path(name: str) -> Path:
    # 防目录穿越:只取文件名部分
    return _PROMPTS_DIR / f"{Path(name).name}.md"


def list_templates() -> list[dict]:
    """返回 [{name, preview}],默认模板排在最前。"""
    items: list[dict] = []
    for p in sorted(_PROMPTS_DIR.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        items.append({"name": p.stem, "preview": text[:120].replace("\n", " ").strip()})
    items.sort(key=lambda x: (x["name"] != DEFAULT_TEMPLATE, x["name"]))
    return items


def get_template(name: str) -> str | None:
    """取模板全文;不存在返回 None。"""
    p = _path(name)
    if not p.exists():
        return None
    return p.read_text(encoding="utf-8")


def default_template_text() -> str:
    return get_template(DEFAULT_TEMPLATE) or "你是一个友好、简洁的中文助手。回答尽量直接。"
