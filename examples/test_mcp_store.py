"""MCP 库底座单元测试(确定性,不连后端/不烧模型)。

证明(尤其全局文件安全):
  ① project .mcp.json set/list/delete 往返(mcpServers 子树)。
  ② ⚠ 全局读-改-写**保全其它所有键**(模拟 ~/.claude.json 几十键 → 只动 mcpServers,其它原样)。
  ③ delete 缺失 → McpNotFound;损坏 JSON → McpCorrupt(不返回空覆盖销毁)。

跑:.venv\\Scripts\\python.exe examples\\test_mcp_store.py → ALL_PASS = True
"""
import json
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import mcp_store as ms   # noqa: E402

results = {}
tmp = Path(tempfile.mkdtemp(prefix="mcp_test_"))

# ① project .mcp.json 往返
proj = ms.project_mcp_file(tmp)
ms.set_server(proj, "fs", {"type": "stdio", "command": "npx", "args": ["-y", "server-fs"]})
ms.set_server(proj, "asana", {"type": "sse", "url": "https://mcp.asana.com/sse"})
servers = ms.list_servers(proj)
results["project .mcp.json set/list 往返"] = (
    len(servers) == 2 and servers["asana"]["url"].endswith("/sse")
    and json.loads(proj.read_text(encoding="utf-8"))["mcpServers"]["fs"]["command"] == "npx")
ms.delete_server(proj, "fs")
results["project delete 移除单个 server"] = (list(ms.list_servers(proj)) == ["asana"])

# ② ⚠ 全局读-改-写保全其它键(核心安全):伪造一个"几十键"的 ~/.claude.json
gfile = tmp / "fake_claude.json"
gfile.write_text(json.dumps({
    "numStartups": 42, "theme": "dark", "oauthAccount": {"x": 1},
    "projects": {"/a": {"y": 2}}, "mcpServers": {"existing": {"type": "sse", "url": "u"}},
}, ensure_ascii=False), encoding="utf-8")
ms.set_server(gfile, "newsrv", {"type": "stdio", "command": "node"})
after = json.loads(gfile.read_text(encoding="utf-8"))
results["⚠ 全局写保全其它键(numStartups/theme/oauthAccount/projects 原样)"] = (
    after["numStartups"] == 42 and after["theme"] == "dark"
    and after["oauthAccount"] == {"x": 1} and after["projects"] == {"/a": {"y": 2}}
    and set(after["mcpServers"]) == {"existing", "newsrv"})

# ③ delete 缺失 → McpNotFound
try:
    ms.delete_server(gfile, "nope"); nf = False
except ms.McpNotFound:
    nf = True
results["delete 缺失 server → McpNotFound"] = nf

# ③ 损坏 JSON → McpCorrupt(不覆盖销毁)
bad = tmp / "bad.json"
bad.write_text("{ not valid json", encoding="utf-8")
try:
    ms.set_server(bad, "x", {"type": "stdio"}); corrupt = False
except ms.McpCorrupt:
    corrupt = True
results["损坏 JSON → McpCorrupt(写中止,原文件不动)"] = corrupt and bad.read_text(encoding="utf-8") == "{ not valid json"

print("=== MCP 库底座契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
