"""单元(无模型,进 CI):CLI 二进制族决策上移 ModelSpec 后的不变式 + resolve_cli_path 纯函数行为。

对应方案"架构级根治":
  - cli_resolve 退化为纯 (explicit, names) → 路径,不感知 proxy/backend;
  - _model_spec 是唯一装配点,proxy ⇒ cli_names==("claude",) 这条不变式在此钉死;
  - agent 构造期对"代理模式却找不到 claude"明确早失败(不落 SDK 晦涩 CLINotFound)。
"""
from __future__ import annotations

import pytest

from cliagent import cli_resolve
from cliagent.config import AgentConfig, ModelSpec
from cliagent.core.agent import Agent
from cliagent.serving.runtime import _model_spec
from cliagent.serving.schemas import AgentSpec


class _DummyClient:           # 隔离真 ClaudeSDKClient(构造期不触发任何子进程)
    def __init__(self, *a, **k):
        pass


# ---------------- resolve_cli_path 纯函数 ----------------
def test_explicit_short_circuits(monkeypatch):
    monkeypatch.delenv("CLIAGENT_CLI_PATH", raising=False)
    # 显式参数最高优先,连 which/env 都不查
    monkeypatch.setattr(cli_resolve.shutil, "which", lambda n: pytest.fail("不该查 which"))
    assert cli_resolve.resolve_cli_path(r"X:\custom\claude.exe") == r"X:\custom\claude.exe"


def test_names_branch_picks_by_family(monkeypatch):
    monkeypatch.delenv("CLIAGENT_CLI_PATH", raising=False)
    monkeypatch.setattr(cli_resolve.shutil, "which",
                        lambda n: f"/bin/{n}" if n in ("claude", "reclaude") else None)
    assert cli_resolve.resolve_cli_path(names=("claude",)) == "/bin/claude"   # 代理族 → 只认 claude
    assert cli_resolve.resolve_cli_path() == "/bin/reclaude"                  # 默认族 → reclaude(订阅)


def test_env_var_over_which(monkeypatch):
    # 已知限制(plan §2.5):CLIAGENT_CLI_PATH 全局优先于 names,会跨族强拉(连代理族也被拉走)。
    monkeypatch.setenv("CLIAGENT_CLI_PATH", r"E:\env\reclaude.exe")
    monkeypatch.setattr(cli_resolve.shutil, "which", lambda n: "/bin/" + n)
    assert cli_resolve.resolve_cli_path(names=("claude",)) == r"E:\env\reclaude.exe"


def test_none_when_nothing_found(monkeypatch):
    monkeypatch.delenv("CLIAGENT_CLI_PATH", raising=False)
    monkeypatch.setattr(cli_resolve.shutil, "which", lambda n: None)
    assert cli_resolve.resolve_cli_path(names=("claude",)) is None


# ---------------- _model_spec 不变式(钉死 backend ⇒ cli_names)----------------
def test_model_spec_proxy_uses_claude_family():
    provider = {"mode": "claude", "model": "gpt-5.5", "base_url": "http://10.0.0.1:8080", "api_key": "sk-x"}
    ms = _model_spec(AgentSpec(model="gpt-5.5"), provider)
    assert ms.backend == "proxy"
    assert ms.cli_names == ("claude",)            # 不变式:proxy ⇒ claude 族


def test_model_spec_reclaude_default_family():
    ms = _model_spec(AgentSpec(model="opus"), None)
    assert ms.backend == "anthropic"
    assert ms.cli_names == ("reclaude", "rec")    # 默认族不变(向后兼容)


# ---------------- 代理早失败 ----------------
def test_proxy_without_claude_raises(monkeypatch):
    # 代理模式但找不到 claude → 构造期清晰早失败(不落 SDK 误导的 npm install)
    monkeypatch.setattr("cliagent.core.agent.resolve_cli_path", lambda *a, **k: None)
    monkeypatch.setattr("cliagent.core.agent.ClaudeSDKClient", _DummyClient)
    cfg = AgentConfig(name="t", model=ModelSpec(backend="proxy", base_url="http://x", model="gpt-5.5"))
    with pytest.raises(RuntimeError, match="代理"):
        Agent(cfg)


def test_reclaude_without_cli_does_not_raise(monkeypatch):
    # 对照:非代理模式 cli_path 为空 → 不早失败(交 SDK 自动发现),行为不变
    monkeypatch.setattr("cliagent.core.agent.resolve_cli_path", lambda *a, **k: None)
    monkeypatch.setattr("cliagent.core.agent.ClaudeSDKClient", _DummyClient)
    Agent(AgentConfig(name="t", model=ModelSpec(backend="anthropic")))   # 不抛即通过
