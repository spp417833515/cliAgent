"""H1/SDK-01 回归:agents dict → AgentDefinition 归一。

不归一则 SDK connect 对每个 value 调 dataclasses.asdict() 抛 TypeError → 配了 agents 的会话首条
消息必崩(文档教的用法)。本测试无模型、确定性,进 `pytest tests` 门禁;直接复现 SDK
_internal/client.py:157 的 asdict 序列化行为。
"""
from dataclasses import asdict

import pytest
from claude_agent_sdk import AgentDefinition
from pydantic import ValidationError

from fastapi.testclient import TestClient

from cliagent.config import AgentConfig
from cliagent.core.options_builder import build_options
from cliagent.serving import app as appmod
from cliagent.serving.schemas import AgentSpec

_client = TestClient(appmod.app)
_H = {"X-Cliagent-Token": appmod._TOKEN}


def _opts(agents):
    return build_options(AgentConfig(name="t", agents=agents), None, None, None)


# ---------- 逻辑层归一(库用户路径:纯 dict) ----------
def test_agents_dict_becomes_agentdefinition():
    opts = _opts({"researcher": {"description": "r", "prompt": "p"}})
    ad = opts.agents["researcher"]
    assert isinstance(ad, AgentDefinition)
    assert ad.description == "r" and ad.prompt == "p"


def test_agents_survive_sdk_asdict():
    # 复现 SDK connect(_internal/client.py:157):纯 dict 会在此 asdict() 抛 TypeError
    opts = _opts({"researcher": {"description": "r", "prompt": "p"}})
    dumped = {n: {k: v for k, v in asdict(d).items() if v is not None}
              for n, d in opts.agents.items()}
    assert dumped["researcher"]["description"] == "r"


def test_agents_none_stays_none():
    assert _opts(None).agents is None


def test_agents_empty_stays_none():
    assert _opts({}).agents is None


# ---------- schema 边界(serving 路径:AgentDefSpec) ----------
def test_schema_path_builds_definition():
    spec = AgentSpec(agents={"x": {"description": "d", "prompt": "p"}})
    cfg = AgentConfig(name="t", agents=dict(spec.agents))   # 同 build_config(runtime.py:134)
    opts = build_options(cfg, None, None, None)
    assert isinstance(opts.agents["x"], AgentDefinition)


def test_schema_rejects_missing_required():
    # 缺必填 description → 边界 422(ValidationError),而非会话 connect 期 brick
    with pytest.raises(ValidationError):
        AgentSpec(agents={"x": {"prompt": "p"}})


def test_schema_camel_alias_roundtrip():
    # snake 输入(与顶层 spec 一致)→ model_dump(by_alias) 出 SDK camelCase → AgentDefinition 接受
    spec = AgentSpec(agents={"x": {"description": "d", "prompt": "p", "disallowed_tools": ["Bash"]}})
    cfg = AgentConfig(name="t", agents=dict(spec.agents))
    ad = build_options(cfg, None, None, None).agents["x"]
    assert ad.disallowedTools == ["Bash"]


# ---------- 真实链路(HTTP → schema → service → 持久化;非纯 mock,不起 reclaude) ----------
def test_agents_dirty_key_http_422(tmp_path):
    # 缺必填 description → FastAPI 把 ValidationError 转 422(创建期可读拒,而非会话 connect 期 brick)
    spec = {"cwd": str(tmp_path), "agents": {"r": {"prompt": "p"}}}
    r = _client.post("/api/ws/sessions", json={"cwd": str(tmp_path), "spec": spec, "title": "t"}, headers=_H)
    assert r.status_code == 422


def test_agents_valid_http_200_persists(tmp_path):
    # 合法 agents 走完整请求链路落盘成功(connect 行为由 test_agents_survive_sdk_asdict 用真 SDK 覆盖)
    spec = {"cwd": str(tmp_path), "agents": {"r": {"description": "d", "prompt": "p"}}}
    r = _client.post("/api/ws/sessions", json={"cwd": str(tmp_path), "spec": spec, "title": "t"}, headers=_H)
    assert r.status_code == 200
