"""H2/TESTING-01 回归:compiler 决策合并(PreToolUse allow/ask/block + can_use_tool fail-closed)。

门禁是安全边界:优先级写反(ask 不再覆盖 allow)或 fail-closed 退化成默认放行 → CI 全绿但工具被
静默自动批准 = 任意命令执行。本测试无模型、确定性,进 `pytest tests` 门禁。
"""
from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

from cliagent.middleware.base import Decision, Middleware
from cliagent.middleware.compiler import compile_pipeline


class _Pre(Middleware):
    def __init__(self, decision):
        self._d = decision

    async def on_tool_pre(self, ctx):
        return self._d


class _Perm(Middleware):
    def __init__(self, decision):
        self._d = decision

    async def on_permission(self, ctx):
        return self._d


_INPUT = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"}


def _pre_cb(*mws):
    hooks, _ = compile_pipeline(list(mws), hook_timeout=5, fail_closed=True, permission_default_deny=True)
    return hooks["PreToolUse"][0].hooks[0]


def _can_use(*mws, default_deny=True):
    _, cut = compile_pipeline(list(mws), hook_timeout=5, fail_closed=True, permission_default_deny=default_deny)
    return cut


async def _decision(cb):
    out = await cb(dict(_INPUT), "tid", None)
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision"), out


# ---------- PreToolUse 决策合并 ----------
async def test_block_short_circuits_deny():
    d, _ = await _decision(_pre_cb(_Pre(Decision.block("nope"))))
    assert d == "deny"


async def test_authorize_allows():
    d, _ = await _decision(_pre_cb(_Pre(Decision.authorize())))
    assert d == "allow"


async def test_ask_overrides_allow():
    # authorize + ask 同链 → ask 覆盖 allow(compiler.py:96)
    d, _ = await _decision(_pre_cb(_Pre(Decision.authorize()), _Pre(Decision.ask())))
    assert d == "ask"


async def test_rewrite_authorize_allows_with_updated_input():
    d, out = await _decision(_pre_cb(_Pre(Decision.rewrite_tool_input({"command": "safe"}, authorize=True))))
    assert d == "allow"
    assert out["hookSpecificOutput"]["updatedInput"] == {"command": "safe"}


async def test_rewrite_without_authorize_asks():
    # 纯改写不隐含授权 → ask(决策⊥改写;compiler.py:96)
    d, out = await _decision(_pre_cb(_Pre(Decision.rewrite_tool_input({"command": "safe"}))))
    assert d == "ask"
    assert out["hookSpecificOutput"]["updatedInput"] == {"command": "safe"}


# ---------- can_use_tool fail-closed ----------
async def test_can_use_authorize_allows():
    cut = _can_use(_Perm(Decision.authorize()))
    assert isinstance(await cut("Bash", {"command": "ls"}, None), PermissionResultAllow)


async def test_can_use_block_denies():
    cut = _can_use(_Perm(Decision.block("no")))
    assert isinstance(await cut("Bash", {"command": "ls"}, None), PermissionResultDeny)


async def test_can_use_no_authorize_fail_closed_denies():
    # 弃权(passthrough)+ default_deny=True → fail-closed 拒(compiler.py:237);静默放行=漏洞
    cut = _can_use(_Perm(Decision.passthrough()), default_deny=True)
    assert isinstance(await cut("Bash", {"command": "ls"}, None), PermissionResultDeny)


async def test_can_use_default_deny_off_allows():
    cut = _can_use(_Perm(Decision.passthrough()), default_deny=False)
    assert isinstance(await cut("Bash", {"command": "ls"}, None), PermissionResultAllow)
