# 构建与打包

## 运行方式总览

| 方式 | 命令 | 说明 |
|---|---|---|
| 开发(双进程) | `start-cliagent.bat` | 后端 :8000 + Vite :5173(热更),桌面快捷方式 |
| 生产(单进程·源码) | `python -m cliagent` | 一个 uvicorn **同源**托管前端 dist + API(:8000),无需 Vite |
| 生产(可执行文件) | `dist\cliagent\cliagent.exe` | PyInstaller 打包,双击即起,无需装 Python |

> 三种方式都**需要机器上有已认证的 `reclaude`**(在 PATH 上)。这是 Claude Code 网关/设备认证的 CLI,
> 与 SDK 自带的 `claude.exe`(未认证 / 401)不同 —— 后者已被打包排除(省 223MB)。

## 单进程同源(生产推荐,跨平台)

```bash
npm --prefix web run build        # 1) 构建前端 → web/dist
pip install -e ".[serving]"       # 2) 安装含 web 栈(fastapi/uvicorn 在 serving extra,核心=Agent 库)
cliagent                          # 3) 起单进程(= python -m cliagent),浏览器自动打开带令牌链接
```
- 前端由 FastAPI 的 StaticFiles 托管(`data_paths.frontend_dist()`),`/api/*` 优先匹配,其余 → 前端。
- 令牌:`CLIAGENT_TOKEN`(不设则自动生成并打印);端口:`CLIAGENT_PORT`(默认 8000)。
- data/ 落点:默认可写根/data;`CLIAGENT_DATA_DIR` 可显式覆盖(部署可配 / 测试隔离,单一信源)。

## 打包可执行文件(生产唯一入口:`python build.py`)

```bash
.venv\Scripts\python.exe build.py          # 唯一【可信】生产打包路径
```
`build.py` 是单一信源的打包编排,任一步不达期望即非 0 退出(绝不发"半成品 exe"):
① 强制 `npm run build` 重建前端 → ② 校验 web/dist → ③ PyInstaller → ④ **打包前端 hash == 源前端 hash**
→ ⑤ 起 exe 做 HTTP smoke(/api/health 200 · /api/tools 无令牌 401/带令牌 200 · **POST /api/providers 跑加解密 roundtrip 200**)。
- 规格见 `cliagent.spec`:入口 `src/cliagent/__main__.py`(绝对导入),`web/dist` 作为数据打入,
  `collect_all` 收 uvicorn/fastapi/starlette/pydantic/claude_agent_sdk/anyio/filelock/**cryptography**,
  **排除** 223MB 的 `_bundled/claude.exe`。
- 运行:`cliagent.exe`(读 `CLIAGENT_TOKEN/PORT/NO_BROWSER`);data/ 落在 exe 同级目录(可写持久)。

### 仅调试用(跳过校验,不满足生产验收)
```bash
npm --prefix web run build                 # 手动:必须先有 web/dist
pyinstaller cliagent.spec --noconfirm       # 裸打包:【跳过】hash/smoke 校验 → 不可作为生产产物
```
> 裸 `pyinstaller` 不做前端 hash 比对、不做 exe smoke,可能发旧前端或漏 cryptography 后端。生产一律走 `python build.py`。

### Linux 可执行
PyInstaller **不跨平台交叉编译**。在 Linux 机器上用**同一份 `cliagent.spec`** 执行
`pyinstaller cliagent.spec` 即得 Linux 可执行(`dist/cliagent/cliagent`)。本仓库的路径解析、
单进程托管、frozen 资源定位均已 Linux 兼容(`sys.frozen`/`sys._MEIPASS`/`sys.executable`)。

## 已验证(本机 Windows)
- `python -m cliagent`:`/`→200(出 index)、`/api/*` 带令牌 200 / 无令牌 401、`/api/file-search` 200。
- `dist\cliagent\cliagent.exe`(40MB):同上全通过。
