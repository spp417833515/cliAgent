"""provider→会话/模板 引用扫描(R2 · 轻 IO 编排)。

尽力扫:模板库(全集) + 给定项目的 workbench slots。会话散在各项目 .pp/sessions/,
无法穷举所有曾建过 slot 的项目(transcript 历史 ≠ slot 落点)→ 故返回 complete=False,诚实标注。
真正的"删了不静默用错后端"由 get() fail-closed(SessionManager.get)钉死;本扫描只为删前预警。
"""
from __future__ import annotations

from . import template_store, workbench


async def find_references(pid: str, project_cwds: list[str]) -> dict:
    """返回 {"refs": [...], "complete": False}。

    refs 每条:模板 {type:"template", name};会话 {type:"session", cwd, slot_id, title}。
    complete 恒 False —— 会话只扫"可达项目"(传入的 cwds),非全集,UI 据此提示"可能还有未列出"。
    """
    refs: list[dict] = []
    for tpl in template_store.list_templates():               # 模板:全集(全局 data/templates/)
        if (tpl.get("spec") or {}).get("provider_id") == pid:
            refs.append({"type": "template", "name": tpl.get("name")})
    seen: set[str] = set()
    for cwd in project_cwds:                                   # 会话:尽力(只扫可达项目)
        if not cwd or cwd in seen:
            continue
        seen.add(cwd)
        for slot in await workbench.list_sessions(cwd):
            if (slot.get("spec") or {}).get("provider_id") == pid:
                refs.append({"type": "session", "cwd": cwd,
                             "slot_id": slot.get("id"), "title": slot.get("title")})
    return {"refs": refs, "complete": False}                   # 会话集非全 → 诚实标注
