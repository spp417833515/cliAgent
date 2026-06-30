"""无模型合约测试(进默认 CI 门禁):覆盖审查指出的失败路径,不依赖真实模型 / 运行中后端。

涵盖:默认强制鉴权(401/403)、上传限额(400)、工具门禁(bypass+block→409)、
权限决策 ok/false、回退无活会话、热切失败失活、SSE/事件映射、分叉配置。
"""
from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from cliagent.serving import app as appmod
from cliagent.serving.runtime import (
    FileService,
    InvalidDirectory,
    SessionManager,
    ToolGateViolation,
    UploadRejected,
    WorkbenchService,
    _check_tool_gate,
    _enforce_workspace,
    event_to_dict,
    sse,
)
from cliagent.serving.schemas import AgentSpec, HookRule

client = TestClient(appmod.app)
H = {"X-Cliagent-Token": appmod._TOKEN}            # 合法令牌(模块启动时生成/取自 env)
B64_OK = base64.b64encode(b"hello").decode()


# ---------------- P0-1 默认强制鉴权 ----------------
def test_auth_required_without_token():
    r = client.post("/api/session/interrupt", json={"session_id": "x"})   # 无令牌
    assert r.status_code == 401


def test_auth_passes_with_token():
    r = client.post("/api/session/interrupt", json={"session_id": "x"}, headers=H)
    assert r.status_code != 401                     # 鉴权通过(无此会话 → no-op 200)


def test_cross_origin_write_blocked():
    r = client.post("/api/session/interrupt", json={"session_id": "x"},
                    headers={**H, "Origin": "http://evil.example"})
    assert r.status_code == 403


# ---------------- R1 工具门禁:白名单补集 + Literal 收敛 ----------------
def test_tool_gate_unit():
    # 白名单补集:只有 default/acceptEdits/plan + block 放行;其余(bypass/未来模式)+ block → 拒
    blk = [HookRule(event="on_tool_pre", action="block", tools=["Bash"])]
    with pytest.raises(ToolGateViolation):
        _check_tool_gate(AgentSpec(permission_mode="bypassPermissions", hooks=blk))
    _check_tool_gate(AgentSpec(permission_mode="default", hooks=blk))            # 白名单 → 放行
    _check_tool_gate(AgentSpec(permission_mode="acceptEdits", hooks=blk))        # 白名单 → 放行
    _check_tool_gate(AgentSpec(permission_mode="plan", hooks=blk))               # 白名单 → 放行
    _check_tool_gate(AgentSpec(permission_mode=None, hooks=blk))                 # None→default → 放行
    _check_tool_gate(AgentSpec(permission_mode="bypassPermissions", hooks=[]))   # 无 block → 放行


def test_permission_mode_literal_rejects_bad(tmp_path):
    # R1 AC5/AC8:auto/dontAsk/拼错 在 schema 边界即 422(Literal),不裸 str 直通 SDK
    for bad in ("auto", "dontAsk", "nonsense"):
        with pytest.raises(ValidationError):
            AgentSpec(permission_mode=bad)
    with pytest.raises(ValidationError):                      # hook action 拼错
        HookRule(event="on_tool_pre", action="blok", tools=["Bash"])
    with pytest.raises(ValidationError):                      # hook event 非法
        HookRule(event="bogus", action="block")
    # HTTP 边界:auto → 422(端点级 AC5)
    spec = {"cwd": str(tmp_path), "permission_mode": "auto"}
    r = client.post("/api/ws/sessions", json={"cwd": str(tmp_path), "spec": spec, "title": "t"}, headers=H)
    assert r.status_code == 422


def test_tool_gate_http_409(tmp_path):
    # AC6:bypassPermissions + block → 409(白名单补集拒)
    spec = {"cwd": str(tmp_path), "permission_mode": "bypassPermissions",
            "hooks": [{"event": "on_tool_pre", "action": "block", "tools": ["Bash"]}]}
    r = client.post("/api/ws/sessions", json={"cwd": str(tmp_path), "spec": spec, "title": "t"}, headers=H)
    assert r.status_code == 409


def test_tool_gate_http_plan_block_ok(tmp_path):
    # AC7:plan + block → 200(白名单放行)
    spec = {"cwd": str(tmp_path), "permission_mode": "plan",
            "hooks": [{"event": "on_tool_pre", "action": "block", "tools": ["Bash"]}]}
    r = client.post("/api/ws/sessions", json={"cwd": str(tmp_path), "spec": spec, "title": "t"}, headers=H)
    assert r.status_code == 200


# ---------------- R4 workspace 围栏覆盖读端点 ----------------
def test_workspace_fence_unit(tmp_path, monkeypatch):
    # AC14/AC15:设了 workspace root,围栏内放行、围栏外拒;prefix 漏洞反证(ws-evil 不在 ws 下)
    import cliagent.serving.runtime as rt
    root = tmp_path / "ws"; root.mkdir()
    (root / "proj").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "ws-evil").mkdir()
    monkeypatch.setattr(rt, "_WORKSPACE_ROOT", str(root))
    _enforce_workspace(str(root / "proj"))                  # 围栏内 → 放行
    with pytest.raises(InvalidDirectory):
        _enforce_workspace(str(tmp_path / "other"))         # 围栏外 → 拒
    with pytest.raises(InvalidDirectory):
        _enforce_workspace(str(tmp_path / "ws-evil"))       # 前缀近似但非子树 → 拒(resolve+parents)


async def test_file_read_fenced_browse_fenced(tmp_path, monkeypatch):
    # R4 + SECURITY-01:设了 workspace,read_file 与 browse 都受围栏(消除 browse 裸奔)
    import cliagent.serving.runtime as rt
    root = tmp_path / "ws"; root.mkdir()
    (root / "proj").mkdir()
    outside = tmp_path / "out"; outside.mkdir()
    (outside / "secret.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(rt, "_WORKSPACE_ROOT", str(root))
    fs = FileService()
    with pytest.raises(InvalidDirectory):
        await fs.read_file(str(outside), "secret.txt")      # 围栏外读 → 拒
    with pytest.raises(InvalidDirectory):
        await fs.browse(str(outside))                        # 围栏外 browse → 拒(SECURITY-01)
    assert isinstance(await fs.browse(str(root / "proj")), dict)   # 围栏内 browse → 放行


# ---------------- R2 provider 引用扫描(尽力预警 · B-精简)----------------
async def test_provider_references_scan(tmp_path):
    # AC9:find_references 列出引用某 provider 的会话;complete=False(会话集非全,诚实)
    from cliagent.sessions import workbench
    from cliagent.sessions.provider_refs import find_references
    pid = "pv_reftest"
    await workbench.create(str(tmp_path), {"provider_id": pid}, "refsess")
    out = await find_references(pid, [str(tmp_path)])
    assert out["complete"] is False
    sess = [r for r in out["refs"] if r["type"] == "session"]
    assert sess and sess[0]["cwd"] == str(tmp_path) and sess[0]["title"] == "refsess"
    assert (await find_references("pv_nobody", [str(tmp_path)]))["refs"] == []   # 无引用 → 空


def test_provider_references_and_delete_http(tmp_path):
    # references 端点 shape + complete 标志;AC10:删除 → 200(B-精简不硬拦)
    r = client.post("/api/providers", json={"name": "reftmp", "mode": "claude"}, headers=H)
    assert r.status_code == 200
    pid = r.json()["provider"]["id"]
    try:
        rr = client.get(f"/api/providers/{pid}/references", headers=H)
        assert rr.status_code == 200
        assert "refs" in rr.json() and rr.json()["complete"] is False
    finally:
        rd = client.delete(f"/api/providers/{pid}", headers=H)
        assert rd.status_code == 200    # 删除照常 200,不因引用硬拦


# ---------------- P1-1 上传限额 ----------------
async def test_upload_rejects_bad_ext(tmp_path):
    wb = WorkbenchService(SessionManager())
    with pytest.raises(UploadRejected):
        await wb.save_attachment(str(tmp_path), "evil.exe", B64_OK)


async def test_upload_rejects_bad_base64(tmp_path):
    wb = WorkbenchService(SessionManager())
    with pytest.raises(UploadRejected):
        await wb.save_attachment(str(tmp_path), "a.txt", "!!!not-base64!!!")


async def test_upload_rejects_oversize(tmp_path, monkeypatch):
    monkeypatch.setattr("cliagent.serving.runtime._MAX_ATTACH_BYTES", 10)
    wb = WorkbenchService(SessionManager())
    big = base64.b64encode(b"x" * 200).decode()
    with pytest.raises(UploadRejected):
        await wb.save_attachment(str(tmp_path), "b.txt", big)


async def test_upload_ok_small(tmp_path):
    wb = WorkbenchService(SessionManager())
    r = await wb.save_attachment(str(tmp_path), "note.txt", B64_OK)
    assert r["path"] and r["name"] == "note.txt"


# ---------------- P0-3 热切失败可见(失活陈旧实例)----------------
class _FakeAgent:
    async def set_model(self, m):
        raise RuntimeError("boom")

    async def set_permission_mode(self, m):
        raise RuntimeError("boom")


class _FakeSession:
    def __init__(self):
        self.agent = _FakeAgent()
        self._fatal = None
        self.cwd = None        # R-B:_owned 归属守卫读 s.cwd(None → 不触发 cwd 比对)

    async def close(self):
        pass


async def test_hot_switch_failure_invalidates():
    m = SessionManager()
    m._sessions["ws_x"] = _FakeSession()
    ok = await m.apply_model_live("ws_x", None, "haiku")
    assert ok is False                  # 失败可见
    assert "ws_x" not in m._sessions    # 陈旧活实例被失活(下次从 SoT 重建)

    m._sessions["ws_y"] = _FakeSession()
    ok2 = await m.apply_permission_live("ws_y", None, "plan")
    assert ok2 is False and "ws_y" not in m._sessions


async def test_hot_switch_nolive_returns_false():
    m = SessionManager()
    assert await m.apply_model_live("nope", None, "haiku") is False
    assert await m.apply_permission_live("nope", None, "plan") is False


# ---------------- P0-4 / P1-3 决策与回退:无活会话 → ok:false ----------------
def test_permission_decision_nolive_false():
    r = client.post("/api/session/permission-decision",
                    json={"session_id": "nope", "cwd": "x", "request_id": "p1", "decision": "allow"}, headers=H)
    assert r.status_code == 200 and r.json()["ok"] is False


def test_rewind_nolive_false():
    r = client.post("/api/session/rewind",
                    json={"session_id": "nope", "cwd": "x", "user_message_id": "u"}, headers=H)
    assert r.status_code == 200 and r.json()["ok"] is False


# ---------------- SSE / 事件映射 ----------------
def test_sse_frame_shape():
    f = sse({"type": "x", "v": 1})
    assert f.startswith("data: ") and f.endswith("\n\n")


def test_event_to_dict_checkpoint_and_delta():
    from cliagent.events import Checkpoint, SystemEvent, TextDelta
    assert event_to_dict(Checkpoint(user_message_id="u"))["type"] == "checkpoint"
    assert event_to_dict(TextDelta(text="hi"))["text"] == "hi"
    assert event_to_dict(SystemEvent(subtype="init")) is None    # 遥测噪音不转发


# ---------------- P3⑥ 分叉配置(无模型,仅校验落盘形状)----------------
async def test_fork_config(tmp_path):
    wb = WorkbenchService(SessionManager())
    parent = (await wb.create(str(tmp_path), AgentSpec(permission_mode="bypassPermissions"), "父"))["session"]
    forked = (await wb.fork(parent["id"], str(tmp_path), "子"))["session"]
    assert forked["memory"] != parent["memory"]      # 新空白 uuid(分叉落点)
    assert forked["fork_from"] == parent["memory"]    # 一次性分叉提示
