"""MCP 继承架构单测(确定性):变量替换 + 全局→项目导入 + 健康检测(真试跑)。

  ① substitute_vars:嵌套配置里 ${projectDir}/${home} 按实值替换。
  ② McpService.import_to_project:全局"带洞"配置 → 项目 .mcp.json 按本项目实路径实例化(隔离 tmp 全局)。
  ③ mcp_health.check_server:命令未找到 → ❌;url 不可达 → ❌;python 回 JSON-RPC result → ✅ 握手成功。

跑:.venv\\Scripts\\python.exe examples\\test_mcp_inherit.py → ALL_PASS = True
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import mcp_store as ms, mcp_health   # noqa: E402
from cliagent.serving.runtime import McpService             # noqa: E402

results = {}
tmp = Path(tempfile.mkdtemp(prefix="mcpinh_"))

# ① 变量替换(嵌套)
cfg = {"command": "npx", "args": ["-y", "server-fs", "${projectDir}"], "env": {"ROOT": "${home}/x"}}
out = ms.substitute_vars(cfg, {"projectDir": "D:/work/p", "home": "C:/Users/me"})
results["substitute_vars 替换嵌套 ${projectDir}/${home}"] = (
    out["args"][2] == "D:/work/p" and out["env"]["ROOT"] == "C:/Users/me/x" and out["command"] == "npx")

# ② 全局→项目导入(隔离:把全局文件指到 tmp)
g = tmp / "fake_claude.json"
g.write_text(json.dumps({"mcpServers": {
    "fs": {"command": "npx", "args": ["-y", "server-fs", "${projectDir}"]},
    "other": {"url": "https://x/sse"},
}}), encoding="utf-8")
orig_global = ms.global_mcp_file
ms.global_mcp_file = lambda: g          # 测试期重定向全局源(不碰真 ~/.claude.json)
proj = str(tmp / "myproj")
svc = McpService()
imp = asyncio.run(svc.import_to_project(proj, ["fs"]))
pj = ms.list_servers(ms.project_mcp_file(proj))
ms.global_mcp_file = orig_global
results["import_to_project:fs 导入 + ${projectDir} 实例化为本项目路径"] = (
    imp["imported"] == ["fs"] and pj["fs"]["args"][2] == str(Path(proj).expanduser().resolve()))

# ③ 健康检测
r1 = mcp_health.check_server({"command": "definitely-not-a-real-cmd-xyz123"}, timeout=5)
results["health:命令未找到 → ❌"] = (r1["ok"] is False and "未找到" in r1["detail"])

r2 = mcp_health.check_server({"url": "http://127.0.0.1:1/"}, timeout=3)
results["health:url 不可达 → ❌"] = (r2["ok"] is False)

# python 假装 MCP server:读 init 行 → 回一个带 result 的 JSON-RPC → 握手成功
echo = "import sys,json; sys.stdin.readline(); print(json.dumps({'jsonrpc':'2.0','id':1,'result':{'ok':1}}), flush=True)"
r3 = mcp_health.check_server({"command": sys.executable, "args": ["-c", echo]}, timeout=10)
results["health:回 JSON-RPC result → ✅ 握手成功"] = (r3["ok"] is True and "握手" in r3["detail"])

print("=== MCP 继承架构契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}  {('' if v else '← '+str(locals().get('r3') if 'JSON-RPC' in k else ''))}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
