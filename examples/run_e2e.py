"""统一 e2e 运行器:起后端 → 顺序跑各 online e2e → 汇总 PASS/FAIL 表 → 任一失败退出码 1。

这些测试依赖**真实模型 + 运行中后端**,不进每次 push 的门禁(见 .github/workflows/ci.yml 分层);
本运行器让它们一键可跑:本地复跑、或在装了 reclaude+凭证的 runner 上手动触发 CI 跑。

用法:
    .venv\\Scripts\\python.exe examples\\run_e2e.py                # 自起后端(端口 8011)跑"新特性 7 件套"
    .venv\\Scripts\\python.exe examples\\run_e2e.py --all          # 跑全部 online e2e
    .venv\\Scripts\\python.exe examples\\run_e2e.py --base http://127.0.0.1:8000   # 用已在跑的后端,不自起
    .venv\\Scripts\\python.exe examples\\run_e2e.py test_fork.py test_model.py     # 只跑指定几个
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 工作台"完全替代终端"新特性的 7 个端到端测试(P1①~P3⑦,P2⑤客户端命令是纯前端走 vitest)
NEW_E2E = [
    "test_permission_interactive.py",   # P1① 交互式逐工具批准
    "test_attachment.py",               # P1② 图片/文件附件(多模态)
    "test_model.py",                    # P2③ 模型选择器(热切)
    "test_rewind.py",                   # P2④ 文件检查点回退
    "test_fork.py",                     # P3⑥ 会话分叉
    "test_team.py",                     # P3⑦ 原生子代理编排(passthrough)
    "test_composer_controls.py",        # 内联控件(思考力度 + 授权热切)
    "test_new_conversation.py",         # /new = 同会话切新空白记忆(开新对话)
    "test_slash_commands.py",           # 斜杠命令(/goal /context …)经引擎真执行, 未知命令被拒
]
# 纯单元(无需后端/模型,确定性):卡住根治的帧通道不变量 —— 始终先跑,快且稳
UNIT = [
    "test_frame_channel.py",            # FrameChannel:终帧必达 / put 不阻塞 / 内存有界 / close 语义
]
# 更早的 online e2e(--all 时一并跑);其余纯单元在 tests/ 里走 pytest,不在此列
OLDER_E2E = [
    "test_serving.py", "test_sessions.py", "test_concurrent.py", "test_tools.py",
    "test_config.py", "test_interrupt.py", "test_skills.py", "test_security.py",
    "test_stop_disconnect.py", "test_workbench.py", "test_workbench_corrupt.py",
    "test_workbench_mutex.py",
]


def wait_health(base: str, timeout: float = 40.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=3) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001 — 后端还没起来, 重试
            time.sleep(1)
    return False


def main() -> int:
    args = sys.argv[1:]
    base = None
    port = "8011"
    run_all = False
    picked: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--base":
            base = args[i + 1]; i += 2; continue
        if a == "--port":
            port = args[i + 1]; i += 2; continue
        if a == "--all":
            run_all = True; i += 1; continue
        picked.append(a if a.endswith(".py") else a + ".py"); i += 1

    tests = picked or (UNIT + NEW_E2E + OLDER_E2E if run_all else UNIT + NEW_E2E)

    # 默认强制鉴权(P0-1):自起后端时生成一个令牌, 经环境变量同时喂给后端与各测试子进程。
    # 复用已跑后端(--base)时, 用环境里现成的 CLIAGENT_TOKEN(需与该后端启动时一致)。
    token = os.environ.get("CLIAGENT_TOKEN") or secrets.token_urlsafe(16)
    child_env = {**os.environ, "CLIAGENT_TOKEN": token}

    proc = None
    own_server = base is None
    if own_server:
        base = f"http://127.0.0.1:{port}"
        print(f"[run_e2e] 起后端 {base}(已启用强制令牌)…")
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "cliagent.serving.app:app", "--host", "127.0.0.1", "--port", port],
            env=child_env,
        )
        if not wait_health(base):
            print("[run_e2e] 后端未在限期内就绪 → 放弃")
            proc.terminate()
            return 2
    else:
        print(f"[run_e2e] 复用已在跑的后端 {base}")
        if not os.environ.get("CLIAGENT_TOKEN"):
            print("[run_e2e] 注意:未设 CLIAGENT_TOKEN,若该后端开了强制鉴权,改动型请求会 401")
        if not wait_health(base, timeout=5):
            print(f"[run_e2e] {base} 不可达 → 放弃")
            return 2

    results: list[tuple[str, bool, str]] = []
    try:
        for t in tests:
            print(f"\n[run_e2e] >> {t}")
            try:
                r = subprocess.run(
                    [sys.executable, "examples/" + t, base],
                    capture_output=True, text=True, timeout=420, encoding="utf-8", errors="replace",
                    env=child_env,
                )
                tail = "\n".join((r.stdout or "").strip().splitlines()[-3:])
                ok = "ALL_PASS = True" in (r.stdout or "")
                note = "" if ok else (tail or (r.stderr or "")[-200:])
            except subprocess.TimeoutExpired:
                ok, note = False, "TIMEOUT(420s)"
            except Exception as e:  # noqa: BLE001
                ok, note = False, f"{type(e).__name__}: {e}"
            results.append((t, ok, note))
            print(f"[run_e2e]   {'PASS' if ok else 'FAIL'}  {t}" + (f"  · {note}" if not ok else ""))
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                proc.kill()

    passed = sum(1 for _, ok, _ in results if ok)
    print("\n================ E2E SUMMARY ================")
    for t, ok, note in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {t}" + (f"   ← {note}" if not ok else ""))
    print(f"\n{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
