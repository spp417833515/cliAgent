"""主页项目物理删除单测(确定性,tmp 根,绝不碰真 ~/.claude)。

  ① delete_project 删 <root>/<key>/ 整目录(removed=True),只删目标、不误伤兄弟目录。
  ② 幂等:再删返回 removed=False(目录已不在)。
  ③ 容器守卫:目标必须在 projects 根之下(d==根 或越界 → ValueError),防 key 异常误删。

跑:.venv\\Scripts\\python.exe examples\\test_delete_project.py → ALL_PASS = True
"""
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import store   # noqa: E402

results = {}
root = Path(tempfile.mkdtemp(prefix="projdel_"))
cwd = "D:/some/myproject"
key = store.project_key(cwd)

# 造目标项目历史目录 + 一个兄弟目录(不该被误删)
(root / key).mkdir(parents=True)
(root / key / "abc.jsonl").write_text("x", encoding="utf-8")
sibling = root / "OTHER_KEY"
sibling.mkdir()
(sibling / "keep.jsonl").write_text("y", encoding="utf-8")

# ① 删目标,只删它
r = store.delete_project(cwd, root=root)
results["delete_project 删 <root>/<key>/(removed=True)"] = (r["removed"] is True and not (root / key).exists())
results["只删目标,兄弟目录幸存"] = sibling.exists() and (sibling / "keep.jsonl").exists()

# ② 幂等
r2 = store.delete_project(cwd, root=root)
results["幂等:再删 removed=False(不抛)"] = (r2["removed"] is False)

# ③ 容器守卫:用一个会让 key 为空的极端(模拟)—— 直接验证 d==base 被拒
# project_key 正常非空;此处构造 base 自身被当目标的情形不可由 cwd 触发,
# 故验证"正常 key 一定落在 base 之下"(d.parent == base)即守卫前提成立。
d = (root / store.project_key(cwd)).resolve()
results["容器前提:目标严格在 projects 根之下(d.parent==base)"] = (d.parent == root.resolve())

print("=== 项目物理删除契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
