"""技能/MCP 业务关口单元测试(确定性,不连后端/不烧模型)。

只碰 tmp(项目 scope);全局只读不写(绝不污染真 ~/.claude.json / ~/.claude/skills)。
  ① SkillService:scope=project 路由到 <cwd>/.claude/skills,save/list(分组)/delete。
  ② _normalize_mcp:{"mcpServers":{...}} 与 {name:cfg} 两形态归一;非法 → McpInvalid。
  ③ _validate_mcp:缺 command/url → McpInvalid(全拒不半加)。
  ④ McpService:install(project) 写 <cwd>/.mcp.json;delete。

跑:.venv\\Scripts\\python.exe examples\\test_skills_mcp_service.py → ALL_PASS = True
"""
import asyncio
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.serving.runtime import (   # noqa: E402
    SkillService, McpService, McpInvalid, ScopeInvalid, _normalize_mcp, _validate_mcp,
)

results = {}
cwd = tempfile.mkdtemp(prefix="cii_svc_")
sk = SkillService()
mc = McpService()


async def _flow():
    # ① SkillService 项目 scope
    await sk.save("project", cwd, "审查", "审查代码", "# 审查\n看 diff")
    f = Path(cwd) / ".claude" / "skills" / "审查" / "SKILL.md"
    listed = await sk.list(cwd)
    results["SkillService project save → <cwd>/.claude/skills + list 分组"] = (
        f.exists() and any(s["name"] == "审查" for s in listed["project"]) and isinstance(listed["global"], list))
    await sk.delete("project", cwd, "审查")
    results["SkillService project delete"] = not (Path(cwd) / ".claude" / "skills" / "审查").exists()

    # ② 归一两形态
    n1 = _normalize_mcp({"mcpServers": {"fs": {"command": "npx"}}})
    n2 = _normalize_mcp({"fs": {"url": "https://x/sse"}})
    results["_normalize_mcp 接受 {mcpServers:{}} 与 {name:cfg}"] = ("fs" in n1 and "fs" in n2)
    try:
        _normalize_mcp({}); bad = False
    except McpInvalid:
        bad = True
    results["_normalize_mcp 空对象 → McpInvalid"] = bad

    # ③ 校验缺 command/url → 全拒
    try:
        _validate_mcp({"good": {"command": "x"}, "bad": {"type": "stdio"}}); v = False
    except McpInvalid:
        v = True
    results["_validate_mcp 缺 command/url → McpInvalid(全拒)"] = v

    # ④ McpService 项目安装 + 删除
    r = await mc.install("project", cwd, {"mcpServers": {"fs": {"command": "npx"}, "asana": {"url": "https://mcp.asana.com/sse"}}})
    pj = Path(cwd) / ".mcp.json"
    installed = set(r["added"]) == {"fs", "asana"} and pj.exists()
    lst = await mc.list(cwd)
    results["McpService install(project) → <cwd>/.mcp.json + list 分组"] = (
        installed and set(lst["project"]) == {"fs", "asana"} and isinstance(lst["global"], dict))
    await mc.delete("project", cwd, "fs")
    results["McpService delete(project)"] = list((await mc.list(cwd))["project"]) == ["asana"]

    # ⑤ scope 严格枚举:错值不静默落全局,直接 ScopeInvalid
    bad_scope = True
    for s in ("GLOBAL", "gloabl", "xxx", ""):
        try:
            await sk.save(s, cwd, "n", "d", "b"); bad_scope = False
        except ScopeInvalid:
            pass
        try:
            await mc.install(s, cwd, {"fs": {"command": "x"}}); bad_scope = False
        except ScopeInvalid:
            pass
    results["scope 严格枚举:未知 scope → ScopeInvalid(不落全局)"] = bad_scope


asyncio.run(_flow())

print("=== 技能/MCP 关口契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
