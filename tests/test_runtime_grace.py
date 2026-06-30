"""B1 断连宽限期:`SessionManager._reap_select` 选择逻辑单测(确定性,不等真实 grace 计时)。

守护四条语义:
  ① 在途轮 + SSE 流已断 + 超宽限      → 中断(止血)
  ② 在途轮 + 流仍开(有人看)         → 永不中断(不违反 R4,即便极陈旧)
  ③ 在途轮 + 流断但近期有轮询心跳     → 不中断(bgRunning/刷新心跳续命)
  ④ 空闲会话超 30min                  → 回收(pop);新鲜空闲 → 保留
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving.runtime import (  # noqa: E402
    SessionManager, _STREAM_GRACE_SEC, _IDLE_REAP_SEC,
)

NOW = 1_000_000.0


class _Out:
    def __init__(self, closed): self.closed = closed


class _Req:
    def __init__(self, closed): self.out = _Out(closed)


class _Sess:
    """最小假会话:只暴露 _reap_select 读到的属性。"""
    def __init__(self, *, inflight: bool, stream_closed: bool, last_activity: float):
        self._current = _Req(stream_closed) if inflight else None
        self.last_activity = last_activity
        self._flag = inflight

    @property
    def busy(self) -> bool: return self._flag

    @property
    def inflight(self) -> bool: return self._flag


def _mgr(sessions: dict) -> SessionManager:
    m = SessionManager()
    m._sessions = dict(sessions)
    return m


def test_abandoned_turn_selected_for_interrupt():
    s = _Sess(inflight=True, stream_closed=True, last_activity=NOW - _STREAM_GRACE_SEC - 5)
    m = _mgr({"a": s})
    victims, abandoned = m._reap_select(NOW)
    assert victims == []
    assert abandoned == [s]            # 断连僵尸轮被选中中断


def test_open_stream_never_interrupted():
    s = _Sess(inflight=True, stream_closed=False, last_activity=NOW - 99999)
    _, abandoned = _mgr({"a": s})._reap_select(NOW)
    assert abandoned == []             # 流仍开 = 有人看,绝不杀(R4)


def test_recent_heartbeat_not_interrupted():
    s = _Sess(inflight=True, stream_closed=True, last_activity=NOW - 5)
    _, abandoned = _mgr({"a": s})._reap_select(NOW)
    assert abandoned == []             # 近期轮询心跳续命


def test_idle_session_reaped_and_popped():
    s = _Sess(inflight=False, stream_closed=False, last_activity=NOW - _IDLE_REAP_SEC - 5)
    m = _mgr({"a": s})
    victims, abandoned = m._reap_select(NOW)
    assert victims == [s]
    assert "a" not in m._sessions      # 空闲会话已 pop 待 close
    assert abandoned == []


def test_fresh_idle_kept():
    s = _Sess(inflight=False, stream_closed=False, last_activity=NOW - 10)
    m = _mgr({"a": s})
    victims, abandoned = m._reap_select(NOW)
    assert victims == [] and abandoned == []
    assert "a" in m._sessions
