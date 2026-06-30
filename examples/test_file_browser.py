"""项目文件浏览 + git diff 单测(确定性,tmp 目录,不联网)。

  ① list_dir:列一层、过滤噪音目录(node_modules 等)。
  ② 越界守卫:.. / 绝对路径 / 逃逸 → PathRejected(不读项目外文件)。
  ③ read_file:读文本内容;大文件截断标记。
  ④ git_diff:非 git 仓库 → {git:False}。

跑:.venv\\Scripts\\python.exe examples\\test_file_browser.py → ALL_PASS = True
"""
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import file_browser as fb   # noqa: E402

results = {}
root = Path(tempfile.mkdtemp(prefix="filebrowse_"))
(root / "src").mkdir()
(root / "src" / "a.py").write_text("print('hi')\n", encoding="utf-8")
(root / "node_modules").mkdir()
(root / "node_modules" / "junk.js").write_text("x", encoding="utf-8")
(root / "README.md").write_text("# Title\n", encoding="utf-8")

# ① 列一层 + 过滤噪音
top = fb.list_dir(str(root), "")
names = [e["name"] for e in top["entries"]]
results["list_dir 列一层 + 过滤 node_modules"] = ("src" in names and "README.md" in names and "node_modules" not in names)
sub = fb.list_dir(str(root), "src")
results["list_dir 子目录懒展开"] = ([e["name"] for e in sub["entries"]] == ["a.py"])

# ② 越界守卫
rej = 0
for bad in ("..", "../..", str(Path(root).parent)):
    try:
        fb.list_dir(str(root), bad)
    except fb.PathRejected:
        rej += 1
try:
    fb.read_file(str(root), "../../../etc/passwd")
except fb.PathRejected:
    rej += 1
results["越界 .. / 绝对路径 / 逃逸 全拒 PathRejected"] = (rej == 4)

# ③ 读文件
rf = fb.read_file(str(root), "src/a.py")
results["read_file 读到文本内容"] = (rf["content"].startswith("print(") and rf["truncated"] is False)

# ④ git_diff 非 git 仓
gd = fb.git_diff(str(root))
results["git_diff 非 git 仓 → {git:False}"] = (gd["git"] is False)

print("=== 项目文件浏览契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
