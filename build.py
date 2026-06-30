"""一条命令出**可信** exe(单一信源的打包编排)。

顺序(任一步不达期望 → 非 0 退出 + 明确原因,绝不发"旧前端 exe"):
  ① 强制 npm run build → 重建 web/dist
  ② 校验 web/dist/index.html 存在
  ③ PyInstaller cliagent.spec → dist/cliagent/cliagent.exe
  ④ 前端 hash 比对:打包内 _internal/web/dist == 源 web/dist(防发旧前端)
  ⑤ 起 exe 做 HTTP smoke:/api/health 免令牌 200 · /api/tools 无令牌 401 · 带令牌 200
     · POST /api/providers(带 KEY)→ 200:真实跑 secret_box 加密+解密自检,验 cryptography 后端打进了 exe

跑:.venv\\Scripts\\python.exe build.py
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB_DIST = ROOT / "web" / "dist"
EXE = ROOT / "dist" / "cliagent" / "cliagent.exe"
BUNDLED_DIST = ROOT / "dist" / "cliagent" / "_internal" / "web" / "dist"
PY = sys.executable   # 当前解释器(.venv),用于 `python -m PyInstaller`


def _run(cmd: list[str]) -> int:
    print(f"[build] $ {' '.join(str(c) for c in cmd)}", flush=True)
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _get(url: str, token: str | None) -> int | None:
    req = urllib.request.Request(url)
    if token:
        req.add_header("x-cliagent-token", token)
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def _post(url: str, token: str | None, body: dict) -> int | None:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("x-cliagent-token", token)
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def step_frontend() -> None:
    npm = "npm.cmd" if os.name == "nt" else "npm"
    if _run([npm, "--prefix", "web", "run", "build"]) != 0:
        raise SystemExit("[build] FAIL ①: npm run build 失败")
    if not (WEB_DIST / "index.html").exists():
        raise SystemExit("[build] FAIL ②: web/dist/index.html 不存在(前端没构建出来)")
    print("[build] OK ①② 前端已构建", flush=True)


def step_pyinstaller() -> None:
    if _run([PY, "-m", "PyInstaller", "cliagent.spec", "--noconfirm"]) != 0:
        raise SystemExit("[build] FAIL ③: PyInstaller 失败")
    if not EXE.exists():
        raise SystemExit(f"[build] FAIL ③: 未产出 {EXE}")
    print(f"[build] OK ③ exe 已产出 {EXE}", flush=True)


def step_hash() -> None:
    src, bundled = WEB_DIST / "index.html", BUNDLED_DIST / "index.html"
    if not bundled.exists():
        raise SystemExit(f"[build] FAIL ④: 打包内前端缺失 {bundled}")
    if _sha(src) != _sha(bundled):
        raise SystemExit("[build] FAIL ④: 打包前端 hash ≠ 源前端 hash(发了旧前端!)")
    print("[build] OK ④ 打包前端 hash == 源前端 hash", flush=True)


def step_smoke() -> None:
    token, port = "smoke-build-token", "8765"
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "CLIAGENT_TOKEN": token, "CLIAGENT_PORT": port,
           "CLIAGENT_NO_BROWSER": "1",
           "CLIAGENT_DATA_DIR": tempfile.mkdtemp(prefix="smoke_data_")}
    proc = subprocess.Popen([str(EXE)], env=env, cwd=str(EXE.parent))
    try:
        for _ in range(60):                        # 等就绪 ≤30s
            if _get(f"{base}/api/health", None) == 200:
                break
            time.sleep(0.5)
        else:
            raise SystemExit("[build] FAIL ⑤: exe 起后 /api/health 30s 内不返回 200")
        # 带 KEY 建 provider:走 secret_box.encrypt + 写前自检 decrypt(provider_store._write)
        # → 真实跑一遍 Fernet 加解密。若 cryptography 的 Rust 后端没打进 exe,这一步会崩(非 200)。
        create_body = {"name": "smoke", "mode": "claude", "api_key": "sk-smoke-roundtrip-1234"}
        checks = [
            ("/api/health 免令牌", _get(f"{base}/api/health", None), 200),
            ("/api/tools 无令牌应拒", _get(f"{base}/api/tools", None), 401),
            ("/api/tools 带令牌应通", _get(f"{base}/api/tools", token), 200),
            ("POST /api/providers 加解密roundtrip", _post(f"{base}/api/providers", token, create_body), 200),
            ("/api/providers 带令牌应通", _get(f"{base}/api/providers", token), 200),
        ]
        for name, got, exp in checks:
            print(f"[build] smoke {name}: got={got} exp={exp} "
                  f"{'OK' if got == exp else 'FAIL'}", flush=True)
        bad = [(n, g, e) for n, g, e in checks if g != e]
        if bad:
            raise SystemExit(f"[build] FAIL ⑤: smoke 不达期望 {bad}")
        print("[build] OK ⑤ exe HTTP smoke 通过", flush=True)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def main() -> int:
    step_frontend()
    step_pyinstaller()
    step_hash()
    step_smoke()
    print(f"[build] ALL OK — 可信 exe 已就绪:{EXE}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
