"""技能 GitHub 同步的扫描/拷贝逻辑单测(确定性,不联网;git clone 子进程走人工/live)。

  ① _collect_skill_dirs:递归扫出所有含 SKILL.md 的目录(每个=一个技能),非技能目录忽略。
  ② _install:拷进 dest;同名先删后拷(远端权威覆盖)。
  ③ pull_skills 空 repo_url → SyncError(早拦,不进 git)。

跑:.venv\\Scripts\\python.exe examples\\test_skill_sync.py → ALL_PASS = True
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import skill_sync as sk   # noqa: E402

results = {}
tmp = Path(tempfile.mkdtemp(prefix="sync_test_"))

# 造一个"仓库":两个技能(其一在子目录)+ 一个非技能目录
repo = tmp / "repo"
(repo / "alpha").mkdir(parents=True)
(repo / "alpha" / "SKILL.md").write_text("---\nname: alpha\n---\nA", encoding="utf-8")
(repo / "nested" / "beta").mkdir(parents=True)
(repo / "nested" / "beta" / "SKILL.md").write_text("---\nname: beta\n---\nB", encoding="utf-8")
(repo / "docs").mkdir()
(repo / "docs" / "readme.txt").write_text("not a skill", encoding="utf-8")

# ① 扫描
dirs = sk._collect_skill_dirs(repo)
names = [d.name for d in dirs]
results["_collect_skill_dirs 找出 alpha/beta(忽略非技能 docs)"] = names == ["alpha", "beta"]

# ② 拷贝到 dest
dest = tmp / "global_skills"
pulled = sk._install(dirs, dest)
results["_install 拷进 dest(两技能落盘 + SKILL.md)"] = (
    sorted(pulled) == ["alpha", "beta"]
    and (dest / "alpha" / "SKILL.md").exists() and (dest / "beta" / "SKILL.md").exists())

# ② 同名覆盖(远端权威):改源再拷,dest 被替换
(repo / "alpha" / "SKILL.md").write_text("---\nname: alpha\n---\nA2", encoding="utf-8")
sk._install([repo / "alpha"], dest)
results["_install 同名先删后拷(远端权威覆盖)"] = "A2" in (dest / "alpha" / "SKILL.md").read_text(encoding="utf-8")

# ③ 空 repo_url 早拦
try:
    sk.pull_skills("   "); guarded = False
except sk.SyncError:
    guarded = True
results["pull_skills 空 repo_url → SyncError(不进 git)"] = guarded

# ④ subdir 必须落在 clone 仓库内:合法放行,.. / 绝对路径 拒(防扫装本机任意目录)
ok_in = (sk._resolve_subdir(repo, "alpha") == (repo / "alpha").resolve()) and (sk._resolve_subdir(repo, "") == repo.resolve())
rejected = True
for bad in ("..", "../x", str(tmp / "OUTSIDE"), str(repo.resolve().anchor or "/") + "absolute"):
    try:
        sk._resolve_subdir(repo, bad); rejected = False
    except sk.SyncError:
        pass
results["_resolve_subdir:仓库内放行 / .. + 绝对路径拒(SyncError)"] = ok_in and rejected

print("=== 技能同步(pull)契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
