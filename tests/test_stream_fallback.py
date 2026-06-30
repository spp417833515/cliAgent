"""R-V 流式可见契约 + H4/TESTING-03 turn 锁 / 排空状态机回归。

R-V:① 零 delta 轮(代理静默)→ AssistantText 回落转发(文本永达);② 有 delta 轮 → 完整块重复丢弃。
H4:③ 消费者中途 break → finally 必释放锁 + 标 _needs_drain;④ receive 异常 → finally 仍释放锁;
    ⑤ 下一轮 _needs_drain=True → 真 _drain_locked 排空残帧(**不 stub _drain_locked**)。
驱动真实 Agent.chat(假 client 喂消息序列),不连真 CLI。
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.config import AgentConfig  # noqa: E402
from cliagent.core.agent import Agent  # noqa: E402
from cliagent.events import AssistantText, TextDelta  # noqa: E402
from cliagent.serving.runtime import event_to_dict  # noqa: E402


def _named(name, **attrs):
    obj = type(name, (), {})()
    for k, v in attrs.items():
        setattr(obj, k, v)
    return obj


def _stream_event(event):
    return _named("StreamEvent", event=event)


def _assistant_text_msg(text):
    blk = _named("TextBlock", text=text)
    return _named("AssistantMessage", content=[blk], parent_tool_use_id=None)


def _result_msg():
    return _named("ResultMessage", subtype="success", is_error=False, result="",
                  num_turns=1, duration_ms=1, total_cost_usd=0.0, usage={})


class _FakeClient:
    """单轮:receive_response() 顺序吐 msgs。"""

    def __init__(self, msgs):
        self._msgs = msgs

    async def query(self, prompt):
        pass

    async def receive_response(self):
        for m in self._msgs:
            yield m


class _MultiTurnClient:
    """多轮:每次 receive_response() 取下一段 (msgs, exc);exc 非空则该段吐完后 raise。
    用于 H4:第1段=残帧/中途异常,第2段=正常,验证排空与锁状态机。"""

    def __init__(self, turns):
        self._turns = list(turns)
        self._i = 0

    async def query(self, prompt):
        pass

    async def receive_response(self):
        msgs, exc = self._turns[self._i]
        self._i += 1
        for m in msgs:
            yield m
        if exc is not None:
            raise exc


def _bare_agent(client):
    """绕 __init__ 造裸 Agent(不连真 CLI)。

    ★必设 a.config:不 stub 的 _drain_locked 读 self.config.drain_timeout(agent.py:185),不设则
    AttributeError 会被 _drain_locked 的 `except Exception: pass`(agent.py:189)吞掉 → 排空测试
    伪装通过实则没执行(子代理对抗发现的假绿陷阱)。"""
    a = Agent.__new__(Agent)
    a._connected = True
    a._lock = asyncio.Lock()
    a._needs_drain = False
    a._inflight = False
    a._last_total = 0.0
    a._memory_id = "mem-uuid"
    a._tasks = {}
    a._middleware = []
    a.config = AgentConfig(name="t")    # drain_timeout 默认 30.0(config.py:116)
    a._client = client
    return a


async def _collect(msgs):
    return [ev async for ev in _bare_agent(_FakeClient(msgs)).chat("hi")]


# ---------- R-V 流式可见 ----------
async def test_zero_delta_assistant_text_fallback():
    evs = await _collect([_assistant_text_msg("完整回答"), _result_msg()])
    texts = [e for e in evs if isinstance(e, AssistantText)]
    assert len(texts) == 1 and texts[0].text == "完整回答"
    assert event_to_dict(texts[0]) == {"type": "text_delta", "text": "完整回答"}


async def test_with_delta_assistant_text_dropped():
    evs = await _collect([
        _stream_event({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "完整"}}),
        _assistant_text_msg("完整回答"),
        _result_msg(),
    ])
    assert any(isinstance(e, TextDelta) for e in evs)
    assert not any(isinstance(e, AssistantText) for e in evs)


# ---------- H4 turn 锁 / 排空状态机 ----------
async def test_break_marks_drain_and_releases_lock():
    a = _bare_agent(_FakeClient([_assistant_text_msg("partial"), _result_msg()]))
    agen = a.chat("hi")
    await agen.__anext__()       # 取一帧就停(模拟消费者 break,未读到 ResultMessage)
    await agen.aclose()          # 显式关闭 → 触发 finally(否则锁等 GC,见 agent.py:130)
    assert a._needs_drain is True
    assert not a._lock.locked()
    await asyncio.wait_for(a._lock.acquire(), 0.5)   # 锁可立即再获取(没被锁死)
    a._lock.release()


async def test_exception_releases_lock_and_marks_drain():
    a = _bare_agent(_MultiTurnClient([([_assistant_text_msg("x")], RuntimeError("boom"))]))
    with pytest.raises(RuntimeError):
        async for _ in a.chat("hi"):
            pass
    assert a._needs_drain is True
    assert not a._lock.locked()


async def test_next_turn_drains_residual():
    client = _MultiTurnClient([
        ([_assistant_text_msg("residual"), _result_msg()], None),   # 第1段:上一轮残帧(排空时消费)
        ([_assistant_text_msg("clean"), _result_msg()], None),      # 第2段:本轮正常
    ])
    a = _bare_agent(client)
    a._needs_drain = True        # 模拟上一轮遗留待排空
    evs = [ev async for ev in a.chat("turn2")]
    texts = [e.text for e in evs if isinstance(e, AssistantText)]
    assert "residual" not in texts   # 残帧被真 _drain_locked 消费,未串入本轮
    assert "clean" in texts
    assert a._needs_drain is False


async def test_drain_failure_is_logged_not_swallowed(caplog):
    # 排空段抛异常 → _drain_locked 不再静默吞(agent.py:189 修复):记 warning + 不阻断本轮 + 复位 _needs_drain
    client = _MultiTurnClient([
        ([_assistant_text_msg("residual")], RuntimeError("drain boom")),   # 排空段中途抛
        ([_assistant_text_msg("clean"), _result_msg()], None),             # 本轮正常
    ])
    a = _bare_agent(client)
    a._needs_drain = True
    with caplog.at_level("WARNING", logger="cliagent.agent"):
        evs = [ev async for ev in a.chat("turn2")]
    texts = [e.text for e in evs if isinstance(e, AssistantText)]
    assert "clean" in texts                  # 排空失败不阻断本轮
    assert a._needs_drain is False            # finally 仍复位
    assert any("排空残帧失败" in r.message for r in caplog.records)   # 留了证据,非静默 pass
