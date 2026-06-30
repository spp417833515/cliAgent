# cliagent

单一 **Claude Code harness** 封装的多模型、多智能体 Python 库。
完整设计见 [`ARCHITECTURE.md`](./ARCHITECTURE.md)。

当前进度: **Phase 0 — 单 Agent 直驱 + 流式 + 统一中间件**(已实测通过)。

## 安装

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

## 快速上手

```python
import anyio
from cliagent import Agent, AgentConfig, Middleware, Decision

class BlockShell(Middleware):
    async def on_tool_pre(self, ctx):
        if ctx.tool_name == "Bash":
            return Decision.block("此 Agent 禁止跑 shell")
        return Decision.passthrough()

async def main():
    cfg = AgentConfig(name="demo", system_prompt="You are a helpful assistant.")
    async with Agent(cfg, middleware=[BlockShell()]) as agent:
        async for ev in agent.chat("你好,用一句话介绍你自己"):
            if ev.type == "assistant_text":
                print(ev.text)

anyio.run(main)
```

## 本机说明

- 库默认通过 `reclaude`(PATH 上,已认证)驱动 harness;`~/.local/bin/claude.exe`
  未认证(401),不要用。可用 `CLIAGENT_CLI_PATH` 或 `ModelSpec.cli_path` 覆盖。

## 已实现 (Phase 0)

- `Agent`:一会话一实例,串行锁保证单 client 一轮在途,异步流式 `AgentEvent`。
- 配置:`system_prompt` 覆盖、工具权限、MCP、记忆路径、`cli_path`。
- 中间件(统一 `Middleware`/`Decision`):`on_before_send` / `on_tool_pre`(主门禁)
  / `on_tool_post` / `on_tool_failure` / `on_permission` / `on_turn_end` /
  `on_session_end`;支持 observe + block + 改写(决策⊥改写)。

## 工作台 Demo (React + FastAPI)

`web/` 是 Vite + React 工作台界面(亮色),`src/cliagent/serving/` 是 FastAPI SSE 后端。
后端用 **driver-task 模式**:每个会话一个长生命周期协程独占一个 `Agent`
(connect 与所有 chat 都在同一协程,满足 SDK 的同上下文约束),HTTP 处理器只经
`asyncio.Queue` 投递 prompt / 取回事件,绝不跨任务驱动同一单流。

运行(两个终端):

```powershell
# 终端 1 — 后端 (:8000)
.venv\Scripts\python.exe -m uvicorn cliagent.serving.app:app --port 8000

# 终端 2 — 前端 (:5173, /api 自动代理到 :8000)
npm --prefix web run dev
```

然后浏览器打开 **http://localhost:5173**。

### 主页:选目录建会话 / 最近任务真恢复

会话**以 Claude session_id(UUID)为键**,reclaude 已把每个会话持久化为
`~/.claude/projects/<编码dir>/<uuid>.jsonl` —— 逻辑层 `sessions/store.py` 单点封装
SDK 的 `claude_agent_sdk._internal.sessions`(列举/读取/恢复),不另建存储。

- **新建会话**:选**工作目录**(手输 + 最近目录补全 + 实时校验)→ 选系统提示词模板 →
  Agent 在该目录内执行(文件/命令工具"在项目内");MCP/CLAUDE.md/设置按 `setting_sources_mode`
  默认从该目录 + 全局加载(`all` / `project` / `isolated`)。
- **最近任务**:`/api/recent` 列出历史会话;点开 → `ClaudeAgentOptions(resume=<uuid>, cwd=<原目录>)`
  **真恢复**(带完整上下文续聊)+ **回放历史消息**到界面。
- **默认模板**:`serving/prompts/编码与协作公约.md`(整段工程公约);丢一个 `.md` 进 `prompts/` 即新增模板。

> 关键约束:`build_agent` 用「磁盘上该 sid 是否已有转写」决定 `resume` vs `session_id`——
> 有转写必须 `resume`(否则 CLI 对已存在 uuid 报 *session id already in use*)。

### ⚙ 配置面板(UI 里设 系统提示词 / 工具·MCP / Hooks)

聊天页右上 **⚙ 配置** 抽屉(建会话页"高级配置"同款字段)可在不写代码的前提下配置该会话 Agent:

- **系统提示词** 完整覆盖
- **权限模式** `default / acceptEdits / plan / bypassPermissions`(选 bypass 有警告)
- **工具** 点芯片循环 `默认 → 允许 → 禁止`(映射 `allowed_tools/disallowed_tools`),+ 自定义名
- **MCP servers** 贴 JSON,透传给 SDK 子进程
- **Hooks** 声明式规则表:`事件 × 动作`
  - `on_tool_pre + block` 拦截工具(deny,理由回传模型)
  - `on_before_send + inject` 每轮注入上下文
  - `on_tool_pre + rewrite_input` 改写入参并放行(serving 用 `Decision.rewrite_tool_input(.., authorize=True)`)
  - `on_tool_post / on_turn_end + audit` 仅观测

> UI 的 Hooks 是**声明式规则**(后端 `serving/policy.py` 翻译成统一中间件),不是浏览器跑任意
> Python(那是 RCE)。任意逻辑仍走库层子类化 `Middleware`。命中规则实时经 SSE 推回前端 `🪝` 命中条。
> 「应用并重建」= 用新 spec 重建该会话 Agent(`cwd` 创建期定型,其余可改);重建后 resume 续接,**历史保留**。

纯后端可单测(需后端已启动):
- `examples\test_sessions.py` — 建会话→聊→最近任务→回放→**恢复后记得上下文**→重配不 brick
- `examples\test_serving.py` — 流式 + 多轮上下文
- `examples\test_config.py` — Hook → block/inject 真触发 → SSE 回传
- `examples\test_rewrite_authorize.py` — 离线单测 `rewrite_input` 的 `authorize` 语义

## 待办 (后续 Phase)

- Phase 1 多模型隔离(LiteLLM 代理 + 全量显式 `ANTHROPIC_*` env)
- Phase 3 proxy 线级别请求/响应改写(thin_proxy)
- Phase 4 多 Agent 团队编排
- Phase 5 UI serving(SSE + ⚙ 配置面板 + 工作台主页/选目录/最近任务恢复 已落地;待加:WS 中断按钮、剩余 SDK hook)
