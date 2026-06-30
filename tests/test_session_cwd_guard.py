"""M3 会话 cwd 一致性护栏:同 slot_id 落在两个项目目录(复制含 .pp 的项目所致)→ 缓存命中时
fail-closed 抛 SlotCwdConflict,不返回错 cwd 的活会话;同一 cwd 的规范化变体(尾斜杠/分隔符)→
经 project_paths._norm 归一,不误判,正常命中缓存。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving.runtime import SessionManager, SlotCwdConflict  # noqa: E402


class _CachedSess:
    """最小缓存会话:暴露 _owned 守卫读到的属性(cwd / _fatal)+ 控制方法桩(interrupt)。"""
    def __init__(self, cwd):
        self.cwd = cwd
        self._fatal = None

    async def interrupt(self):
        pass


async def test_cwd_conflict_on_cache_hit(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    m = SessionManager()
    m._sessions = {"ws_x": _CachedSess(str(a))}
    with pytest.raises(SlotCwdConflict):
        await m.get("ws_x", str(b))                 # 同 slot_id 另一项目目录 → 冲突


async def test_cwd_normalized_variant_no_false_positive(tmp_path):
    a = tmp_path / "A"
    a.mkdir()
    m = SessionManager()
    sess = _CachedSess(str(a))
    m._sessions = {"ws_x": sess}
    got = await m.get("ws_x", str(a) + "\\")         # 尾斜杠变体 → 规范化后相等
    assert got is sess                               # 命中缓存,不误判、不重建


async def test_owned_guards_control_method(tmp_path):
    """R-B:控制方法(interrupt)也经 _owned 守卫 —— 别项目 cwd → SlotCwdConflict(不只 get)。"""
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    m = SessionManager()
    m._sessions = {"ws_x": _CachedSess(str(a))}
    with pytest.raises(SlotCwdConflict):
        await m.interrupt("ws_x", str(b))            # 别项目 cwd → 拒
    await m.interrupt("ws_x", str(a))                # 正确 cwd → 命中,正常打断(noop)


def test_control_api_cross_project_409():
    """R-B HTTP 级:持别项目 cwd 调 /api/session/interrupt → 409;正确 cwd → 200(彻底了结 W1)。"""
    import tempfile
    from fastapi.testclient import TestClient
    from cliagent.serving import app as appmod
    from cliagent.serving.runtime import manager
    H = {"X-Cliagent-Token": appmod._TOKEN}
    cli = TestClient(appmod.app)
    cwd_a = tempfile.mkdtemp(prefix="rbA_")
    cwd_b = tempfile.mkdtemp(prefix="rbB_")
    manager._sessions["ws_rb"] = _CachedSess(cwd_a)
    try:
        r = cli.post("/api/session/interrupt", json={"session_id": "ws_rb", "cwd": cwd_b}, headers=H)
        assert r.status_code == 409, r.text          # 别项目 → 归属守卫拒
        r2 = cli.post("/api/session/interrupt", json={"session_id": "ws_rb", "cwd": cwd_a}, headers=H)
        assert r2.status_code == 200, r2.text         # 正确 cwd → 命中
    finally:
        manager._sessions.pop("ws_rb", None)
