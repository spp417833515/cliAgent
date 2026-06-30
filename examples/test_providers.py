"""提供商库底座单元测试(确定性,不连后端/不烧模型)。

证明片段2-A 四契约:
  ① provider_store:CRUD 往返(create/get/list/update/delete)+ 身份不可篡改(id/created 锁定)。
  ② public():KEY 脱敏只读投影(api_key/auth_token 仅留尾 4 位,其余字段原样)。
  ③ _build_env:双模式 —— proxy 注 BASE_URL/AUTH_TOKEN/API_KEY/MODEL;anthropic(reclaude)零注入。
  ④ build_config/_model_spec:provider.claude→proxy 装配;provider=None→reclaude 零回归。

跑:.venv\\Scripts\\python.exe examples\\test_providers.py
判据:全部断言通过 → 打印 ALL_PASS = True。
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import data_paths, provider_store as ps   # noqa: E402
from cliagent.config import AgentConfig, ModelSpec            # noqa: E402
from cliagent.core.options_builder import _build_env          # noqa: E402
from cliagent.serving.schemas import AgentSpec                # noqa: E402
from cliagent.serving.runtime import _model_spec, build_config, ProviderService  # noqa: E402

results = {}
root = Path(tempfile.mkdtemp(prefix="pv_test_"))

# ① CRUD 往返(隔离 tmp root,不污染真 data/)
p = ps.create({"name": "我的渠道", "mode": "claude", "base_url": "https://api.x.com",
               "api_key": "sk-secret-ABCD", "model": "claude-opus-4-xxxx",
               "models": ["claude-opus-4-xxxx", "claude-sonnet-4-yyyy"]}, root=root)
pid = p["id"]
got = ps.get(pid, root=root)
lst = ps.list_providers(root=root)
ok = (pid.startswith("pv_") and got and got["api_key"] == "sk-secret-ABCD"
      and len(lst) == 1 and lst[0]["id"] == pid)
results["create→get→list 往返(原文含 KEY)"] = ok

# ① 身份不可篡改:update 改 name + key,但 id/created 锁定
upd = ps.update(pid, {"name": "改名", "api_key": "sk-new-WXYZ", "id": "pv_HACK", "created": 0}, root=root)
results["update 改字段但 id/created 不可被篡改"] = (
    upd["id"] == pid and upd["created"] == p["created"] and upd["name"] == "改名" and upd["api_key"] == "sk-new-WXYZ")

# ② 脱敏投影:KEY 仅留尾 4 位,其余原样
pub = ps.public(ps.get(pid, root=root))
results["public() 脱敏 KEY(尾4位)、保留其余字段"] = (
    pub["api_key"] == "••••WXYZ" and pub["name"] == "改名" and pub["base_url"] == "https://api.x.com")

# ① 删除
ps.delete(pid, root=root)
results["delete 后列表空"] = (ps.list_providers(root=root) == [] and ps.get(pid, root=root) is None)

# ④ _model_spec:provider.claude → proxy 装配(逻辑层纯函数)
spec = AgentSpec(model="opus")
prov = {"mode": "claude", "base_url": "https://api.x.com", "api_key": "sk-K",
        "auth_token": "tok-T", "model": "claude-opus-4-xxxx"}
ms = _model_spec(spec, prov)
results["_model_spec(provider.claude) → proxy + 注 base_url/key/model"] = (
    ms.backend == "proxy" and ms.base_url == "https://api.x.com" and ms.api_key == "sk-K"
    and ms.auth_token == "tok-T" and ms.model == "claude-opus-4-xxxx")

# ④ _model_spec:provider=None → reclaude 零回归(anthropic 后端 + 别名)
ms2 = _model_spec(spec, None)
results["_model_spec(None) → reclaude(anthropic, 别名 opus, 无 url/key)"] = (
    ms2.backend == "anthropic" and ms2.model == "opus" and ms2.base_url is None and ms2.api_key is None)

# ③ _build_env:proxy 注全套
env = _build_env(AgentConfig(name="t", model=ms))
results["_build_env(proxy) 注 BASE_URL/AUTH_TOKEN/API_KEY/MODEL"] = (
    env.get("ANTHROPIC_BASE_URL") == "https://api.x.com" and env.get("ANTHROPIC_API_KEY") == "sk-K"
    and env.get("ANTHROPIC_AUTH_TOKEN") == "tok-T" and env.get("ANTHROPIC_MODEL") == "claude-opus-4-xxxx")

# ③ _build_env:anthropic(reclaude)零注入(开箱即用)
env2 = _build_env(AgentConfig(name="t", model=ms2))
results["_build_env(reclaude) 零注入 ANTHROPIC_*"] = (
    not any(k.startswith("ANTHROPIC_") for k in env2))

# ④ build_config 集成:provider 透传到 cfg.model → _build_env 注入(端到端装配)
cfg = build_config(spec, memory=str(Path(root) / "nomem"), cwd=str(root), provider=prov)
results["build_config(provider) → cfg.model 注入可经 _build_env 出 env"] = (
    cfg.model.backend == "proxy" and _build_env(cfg).get("ANTHROPIC_API_KEY") == "sk-K")

# ④ build_config 零回归:无 provider → reclaude(anthropic, 无注入)
cfg2 = build_config(spec, memory=str(Path(root) / "nomem2"), cwd=str(root))
results["build_config(无 provider) → reclaude 零回归"] = (
    cfg2.model.backend == "anthropic" and not any(k.startswith("ANTHROPIC_") for k in _build_env(cfg2)))

# ⑤ ProviderService 业务关口:CRUD 一律脱敏 + patch 保留未给 KEY + 404(把 data/ 根重定向到 tmp,不污染真 data/)
os.environ["CLIAGENT_DATA_DIR"] = tempfile.mkdtemp(prefix="pv_repo_")
svc = ProviderService()


async def _svc_flow():
    cr = await svc.create({"name": "渠道A", "base_url": "https://a", "api_key": "sk-AAAA1111"})
    pid = cr["provider"]["id"]
    created_masked = cr["provider"]["api_key"] == "••••1111"          # 创建返回即脱敏
    lst = await svc.list()
    listed_masked = len(lst["providers"]) == 1 and lst["providers"][0]["api_key"] == "••••1111"
    up = await svc.update(pid, {"name": "渠道B"})                     # patch 不带 key → 原 KEY 保留
    patch_kept_key = up["provider"]["name"] == "渠道B" and up["provider"]["api_key"] == "••••1111"
    await svc.delete(pid)
    emptied = (await svc.list())["providers"] == []
    try:
        await svc.delete("pv_nope")
        not_found = False
    except ps.ProviderNotFound:
        not_found = True
    return created_masked and listed_masked and patch_kept_key and emptied and not_found


results["ProviderService 关口:CRUD 脱敏 + patch 保留 KEY + 404"] = asyncio.run(_svc_flow())

print("=== 提供商库底座契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
