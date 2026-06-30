# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包规格(onedir)。入口 = src/cliagent/__main__.py(单进程同源托管 UI + API)。
#
# 关键决策(读事实):
#   - SDK 自带 claude_agent_sdk/_bundled/claude.exe 高达 ~223MB 且【未认证(401)】(见 cli_resolve.py),
#     打包它无用 → 排除。运行机器需 PATH 上有【已认证的 reclaude】(cli_resolve 优先用它)。
#   - 前端构建产物 web/dist 作为只读数据打进包(data_paths.frontend_dist() 用 sys._MEIPASS 解析)。
#
# 构建:  .venv\Scripts\pyinstaller cliagent.spec --noconfirm
# 产物:  dist\cliagent\cliagent.exe   (双击即起;需 PATH 上有 reclaude)
# Linux:  在 Linux 机上用【同一份 spec】构建即得 Linux 可执行(PyInstaller 不跨平台交叉编译)。

from PyInstaller.utils.hooks import collect_all

datas = [("web/dist", "web/dist")]
binaries = []
hiddenimports = []
# cryptography 必须 collect_all:其 Rust 后端(_rust.*.pyd)裸模块图追踪会漏 → 打进 exe 后 encrypt/decrypt 崩。
for pkg in ("uvicorn", "fastapi", "starlette", "pydantic", "claude_agent_sdk", "anyio", "filelock", "cryptography"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# 排除 401 的 223MB 自带 claude.exe(靠 PATH 上已认证的 reclaude;大幅瘦身)
datas = [(s, d) for (s, d) in datas if "claude.exe" not in s.replace("\\", "/").lower()]
binaries = [(s, d) for (s, d) in binaries if "claude.exe" not in s.replace("\\", "/").lower()]

a = Analysis(
    ["src/cliagent/__main__.py"],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="cliagent", console=True)
coll = COLLECT(exe, a.binaries, a.datas, name="cliagent")
