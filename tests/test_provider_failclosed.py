"""M2 provider 失踪 fail-closed:spec.provider_id 非空但 provider 已失踪(被删/坏)→ 抛 ProviderNotFound,
不静默降级默认后端;provider_id 为空(根本没配)→ 不抛,走默认(reclaude)。

注:失踪分支在构造 Session 之前抛 → 不会真起 Agent 子进程,纯单测安全。
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving.runtime import SessionManager  # noqa: E402
from cliagent.sessions import provider_store, workbench  # noqa: E402


async def test_dangling_provider_id_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIAGENT_DATA_DIR", str(tmp_path / "data"))   # 空 provider 库 → pv_ghost 必失踪
    cwd = tmp_path / "proj"
    cwd.mkdir()
    slot = await workbench.create(str(cwd), {"provider_id": "pv_ghost"}, "t")
    m = SessionManager()
    with pytest.raises(provider_store.ProviderNotFound):
        await m.get(slot["id"], str(cwd))                            # 引用了失踪 provider → 拒,不降级


async def test_empty_provider_id_no_raise(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIAGENT_DATA_DIR", str(tmp_path / "data"))
    cwd = tmp_path / "proj"
    cwd.mkdir()
    slot = await workbench.create(str(cwd), {}, "t")                 # 没配 provider
    captured = {}

    class _DummySession:                                            # 拦下真 Agent:只记录解析出的 provider
        def __init__(self, slot_id, spec, memory, cwd, fork_from, provider):
            captured["provider"] = provider
            self._fatal = None
            self.cwd = cwd

        def start(self):
            pass

    monkeypatch.setattr("cliagent.serving.runtime.Session", _DummySession)
    m = SessionManager()
    await m.get(slot["id"], str(cwd))                                # 不应抛
    assert captured["provider"] is None                             # 没配 → None(走默认),非"失踪"
