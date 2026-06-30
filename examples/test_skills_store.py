"""技能库底座单元测试(确定性,不连后端/不烧模型)。

证明:
  ① save 傻瓜式自动建目录 + SKILL.md(frontmatter + 正文)。
  ② list/get frontmatter 往返(name/description/body)。
  ③ upsert 覆盖;delete 移除整个技能目录;删缺失 → SkillNotFound。
  ④ 防目录穿越:技能名只取末段。

跑:.venv\\Scripts\\python.exe examples\\test_skills_store.py → ALL_PASS = True
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import skill_store as ss   # noqa: E402

results = {}
root = Path(tempfile.mkdtemp(prefix="skill_test_")) / "skills"

# ① save 自动建目录 + SKILL.md
sk = ss.save(root, "代码审查", "审查代码并给出建议", "# 代码审查\n\n逐行看 diff。")
f = root / "代码审查" / "SKILL.md"
results["save 傻瓜式自动建 <root>/<name>/SKILL.md"] = f.exists() and "name: 代码审查" in f.read_text(encoding="utf-8")

# ② list + get frontmatter 往返
lst = ss.list_skills(root)
got = ss.get(root, "代码审查")
results["list/get frontmatter 往返(name/description/body)"] = (
    len(lst) == 1 and lst[0]["name"] == "代码审查" and lst[0]["description"] == "审查代码并给出建议"
    and got["body"].startswith("# 代码审查"))

# ③ upsert 覆盖
ss.save(root, "代码审查", "改了描述", "新正文")
results["upsert 覆盖(同名)"] = (
    ss.get(root, "代码审查")["description"] == "改了描述" and len(ss.list_skills(root)) == 1)

# ③ delete 移除整目录 + 删缺失抛错
ss.delete(root, "代码审查")
emptied = ss.list_skills(root) == [] and not (root / "代码审查").exists()
try:
    ss.delete(root, "不存在"); nf = False
except ss.SkillNotFound:
    nf = True
results["delete 移除整目录 + 删缺失 SkillNotFound"] = emptied and nf

# ④ 防穿越根因:危险名一律拒(SkillInvalid),save+delete 都拒,root 不被 . / .. 破坏
parent_before = root.parent.exists()
all_rejected = True
for bn in ("", ".", "..", "../evil", "..\\evil", "a/b", "a\\b", "   "):
    for op in (lambda n: ss.save(root, n, "x", "y"), lambda n: ss.delete(root, n)):
        try:
            op(bn); all_rejected = False           # 不该成功
        except ss.SkillInvalid:
            pass                                    # 期望:校验阶段就拒
        except ss.SkillNotFound:
            all_rejected = False                    # 不该走到 NotFound(应更早 SkillInvalid)
results["危险技能名(空/./../分隔符)save+delete 全拒 SkillInvalid"] = all_rejected
results["root 及其父目录未被 . / .. 删除/逃逸"] = root.exists() and root.parent.exists() and parent_before
# 合法 unicode 名仍可用(不误伤)
ss.save(root, "正常技能", "ok", "b")
results["合法技能名不误伤"] = (root / "正常技能" / "SKILL.md").exists()

print("=== 技能库底座契约 ===")
for k, v in results.items():
    print(f"  [{'PASS' if v else 'FAIL'}] {k}")
print("\nALL_PASS =", all(results.values()))
sys.exit(0 if all(results.values()) else 1)
