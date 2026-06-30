"""确定性单元测试(无模型 / 无后端 / 无网络)—— 作为 CI 门禁。

直接测逻辑/持久层:project_paths 路径解析 + workbench Store(create/get/mutex/corruption/delete)。
快、纯、可重复。模型相关的端到端在 examples/(online,不进门禁)。
    .venv\\Scripts\\python.exe -m pytest tests -q
"""
import tempfile

import pytest

from cliagent.sessions import project_paths, workbench


@pytest.fixture
def cwd(tmp_path):
    return str(tmp_path)


def test_paths_resolve():
    p = project_paths.workbench_file("D:/x/proj")
    assert p.name == "workbench.json"
    assert ".pp" in p.parts and "sessions" in p.parts
    assert project_paths.lock_file("D:/x/proj").name == "workbench.lock"


def test_paths_require_cwd():
    with pytest.raises(ValueError):
        project_paths.workbench_file(None)


async def test_create_get_list(cwd):
    slot = await workbench.create(cwd, {"system_prompt": "x"}, "甲")
    assert slot["id"].startswith("ws_") and slot["memory"]
    got = await workbench.get(cwd, slot["id"])
    assert got["title"] == "甲" and got["spec"]["system_prompt"] == "x"
    assert len(await workbench.list_sessions(cwd)) == 1
    assert project_paths.workbench_file(cwd).exists()      # 落点在 <cwd>/.pp/(隔离)


async def test_mutex_and_release(cwd):
    a = await workbench.create(cwd, {}, "A")
    b = await workbench.create(cwd, {}, "B")
    with pytest.raises(workbench.MemoryBusy):               # b 抢 a 的记忆 → 互斥
        await workbench.set_memory(cwd, b["id"], a["memory"])
    await workbench.delete(cwd, a["id"])                    # 删 a 释放
    res = await workbench.set_memory(cwd, b["id"], a["memory"])
    assert res["memory"] == a["memory"]                    # 释放后可绑


async def test_corruption_fail_fast(cwd):
    await workbench.create(cwd, {}, "A")
    p = project_paths.workbench_file(cwd)
    good = p.read_text(encoding="utf-8")
    p.write_text("{ broken json", encoding="utf-8")        # 弄坏
    with pytest.raises(workbench.WorkbenchCorrupt):         # 读 → raise(不静默空)
        await workbench.list_sessions(cwd)
    with pytest.raises(workbench.WorkbenchCorrupt):         # 写 → _read 先 raise → 中止
        await workbench.create(cwd, {}, "B")
    assert p.read_text(encoding="utf-8") == "{ broken json"  # 原文件未被空骨架覆盖(P0-2 核心)
    p.write_text(good, encoding="utf-8")                   # 恢复
    assert len(await workbench.list_sessions(cwd)) == 1


async def test_slot_not_found(cwd):
    with pytest.raises(workbench.SlotNotFound):
        await workbench.rename(cwd, "ws_nope", "x")


async def test_missing_file_is_empty_not_error(cwd):
    # 文件不存在 = 合法首建 → 空骨架(不 raise)
    assert await workbench.list_sessions(cwd) == []
