"""SDK-03 回归:thinking / plugins / task_budget 对象型配置 —— 边界校验 + 逻辑层归一为纯 dict。

与 agents(SDK-01)同根:SDK 在 subprocess_cli 用下标取子键(thinking["type"]/["budget_tokens"]、
task_budget["total"]、plugin["type"]/["path"]),缺子键 / pydantic 实例不可下标 → 崩。修法 = schema
边界子模型(缺/非法 422)+ options_builder 归一 dict。无模型、确定性,进 `pytest tests` 门禁。
"""
import pytest
from pydantic import ValidationError

from cliagent.config import AgentConfig
from cliagent.core.options_builder import build_options
from cliagent.serving.schemas import AgentSpec


def _opts(**kw):
    return build_options(AgentConfig(name="t", **kw), None, None, None)


# ---------- thinking ----------
def test_thinking_enabled_becomes_subscriptable_dict():
    spec = AgentSpec(thinking={"type": "enabled", "budget_tokens": 2000})
    t = _opts(thinking=spec.thinking).thinking
    assert t["type"] == "enabled" and t["budget_tokens"] == 2000   # 复现 SDK subprocess_cli:376/379


def test_thinking_enabled_missing_budget_rejected():
    with pytest.raises(ValidationError):
        AgentSpec(thinking={"type": "enabled"})        # 缺 budget_tokens → 边界 422


def test_thinking_bad_type_rejected():
    with pytest.raises(ValidationError):
        AgentSpec(thinking={"type": "bogus"})


def test_thinking_none_stays_none():
    assert _opts(thinking=None).thinking is None


# ---------- task_budget ----------
def test_task_budget_becomes_subscriptable_dict():
    spec = AgentSpec(task_budget={"total": 5000})
    assert _opts(task_budget=spec.task_budget).task_budget["total"] == 5000   # 复现 subprocess_cli:269


def test_task_budget_missing_total_rejected():
    with pytest.raises(ValidationError):
        AgentSpec(task_budget={})                      # 缺 total → 422


# ---------- plugins ----------
def test_plugins_local_becomes_subscriptable_dict():
    spec = AgentSpec(plugins=[{"type": "local", "path": "/p"}])
    p = _opts(plugins=list(spec.plugins)).plugins[0]
    assert p["type"] == "local" and p["path"] == "/p"   # 复现 subprocess_cli:358

def test_plugins_non_local_rejected():
    with pytest.raises(ValidationError):
        AgentSpec(plugins=[{"type": "remote", "path": "/p"}])   # SDK 非 local 会 raise → 边界即 422
