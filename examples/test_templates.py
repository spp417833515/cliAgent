"""Agent 模板库单元测试(确定性,不连后端/不烧模型)。

证明三契约:
  ① template_store:save(upsert by name)→ get → list → delete;覆盖保留 created;404。
  ② 全量 spec 蓝图往返:存什么取什么(系统提示/模型/权限/工具/provider_id 引用)。
  ③ TemplateService 关口:list/save/delete + 404 转译。
两库不重叠:模板落 data/templates/,与系统提示库 prompts/*.md 物理隔离(此处只验模板库)。

跑:.venv\\Scripts\\python.exe examples\\test_templates.py → ALL_PASS = True
"""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import data_paths, template_store as ts   # noqa: E402
from cliagent.serving.schemas import AgentSpec                   # noqa: E402
from cliagent.serving.runtime import TemplateService            # noqa: E402

results = {}
root = Path(tempfile.mkdtemp(prefix="tpl_test_"))

# ① save → get → list(name 为键,tmp root 隔离)
spec1 = {"system_prompt": "你是审查助手", "model": "opus", "permission_mode": "plan",
         "allowed_tools": ["Read", "Grep"], "provider_id": "pv_abc"}
t = ts.save("代码审查", spec1, root=root)
got = ts.get("代码审查", root=root)
lst = ts.list_templates(root=root)
results["save→get→list(name 键)"] = (
    t["name"] == "代码审查" and got and got["spec"]["model"] == "opus" and len(lst) == 1)

# ② 全量 spec 往返:provider_id 引用 + 工具 + 系统提示原样
results["全量 spec 蓝图往返(含 provider_id 引用/工具/提示)"] = (
    got["spec"]["provider_id"] == "pv_abc" and got["spec"]["allowed_tools"] == ["Read", "Grep"]
    and got["spec"]["system_prompt"] == "你是审查助手")

# ① upsert:同名覆盖 spec,created 保留,列表仍 1
created0 = t["created"]
t2 = ts.save("代码审查", {"system_prompt": "改了", "model": "sonnet"}, root=root)
results["upsert 覆盖 spec 但保留 created"] = (
    t2["created"] == created0 and ts.get("代码审查", root=root)["spec"]["model"] == "sonnet"
    and len(ts.list_templates(root=root)) == 1)

# ① delete + 404
ts.delete("代码审查", root=root)
emptied = ts.list_templates(root=root) == []
try:
    ts.delete("不存在", root=root); nf = False
except ts.TemplateNotFound:
    nf = True
results["delete 清空 + 删缺失抛 TemplateNotFound"] = emptied and nf

# ③ TemplateService 关口(重定向 data/ 根到 tmp,不污染真 data/)
data_paths._REPO_ROOT = Path(tempfile.mkdtemp(prefix="tpl_repo_"))
svc = TemplateService()


async def _svc_flow():
    sv = await svc.save("默认审查", AgentSpec(model="opus", system_prompt="x"))
    saved = sv["template"]["name"] == "默认审查" and sv["template"]["spec"]["model"] == "opus"
    listed = len((await svc.list())["templates"]) == 1
    await svc.delete("默认审查")
    cleared = (await svc.list())["templates"] == []
    try:
        await svc.delete("nope"); nf2 = False
    except ts.TemplateNotFound:
        nf2 = True
    return saved and listed and cleared and nf2


results["TemplateService 关口:save/list/delete + 404"] = asyncio.run(_svc_flow())

print("=== Agent 模板库契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
