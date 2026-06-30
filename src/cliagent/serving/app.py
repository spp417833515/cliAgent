"""FastAPI serving —— 工作台 HTTP 入口(用户层)。

只做:FastAPI app + 安全/CORS + 异常转译 + 路由。每个端点**一行调业务层** wb,不直连 store/workbench(红线7)。
  - 数据模型/常量 → .schemas
  - 业务层(WorkbenchService 唯一关口)+ 运行时(SessionManager/Session)+ SSE 工具 → .runtime

数据源唯一化、并发模型、纯投影事务等设计详见 .runtime 模块文档。
运行:uvicorn cliagent.serving.app:app --port 8000
"""
from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..cli_resolve import resolve_cli_path
from ..sessions import data_paths, file_browser, mcp_store, provider_store, secret_box, skill_store, skill_sync, template_store, workbench
from . import templates
from .runtime import InvalidDirectory, McpInvalid, ScopeInvalid, SlotCwdConflict, ToolGateViolation, UploadRejected, event_to_dict, file_svc, fire, manager, mcp_svc, provider_svc, skill_svc, sse, template_svc, wb
from .schemas import (
    BUILTIN_TOOLS,
    EFFORT_LEVELS,
    HOOK_ACTIONS,
    HOOK_EVENTS,
    MODELS,
    PERMISSION_MODES,
    SETTING_SOURCES_MODES,
    ChatBody,
    CloseBody,
    McpImportBody,
    McpInstallBody,
    McpReconnectBody,
    McpToggleBody,
    ModelBody,
    PermissionBody,
    PermissionDecisionBody,
    ProviderBody,
    RewindBody,
    SkillBody,
    SkillSyncBody,
    StopTaskBody,
    TemplateBody,
    TranscriptDeleteBody,
    TranscriptForkBody,
    TranscriptRenameBody,
    TranscriptTagBody,
    UploadBody,
    WsCreateBody,
    WsForkBody,
    WsMemoryBody,
    WsPatchBody,
)


# 安全(P0-1 / P0-7):后端能驱动 Agent 读写文件 / 跑命令 = 终端级权限,**绝不可默认裸奔**。
#   ① CORS 白名单 → 恶意网页读不到响应(会话列表/历史)。
#   ② Origin 守卫 → 恶意网页的跨源写(驱动/改配置/删除)被 403。
#   ③ 强制令牌(默认开)→ 未显式设 CLIAGENT_TOKEN 就自动生成回环令牌, 所有改动型 /api 必须带正确
#      X-Cliagent-Token, 挡掉同源 XSS / 本机其他进程 / 无 Origin 的本地客户端。启动时打印带令牌的链接。
_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("CLIAGENT_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000").split(",")
    if o.strip()
]
_TOKEN = os.environ.get("CLIAGENT_TOKEN") or secrets.token_urlsafe(24)   # 默认强制鉴权(P0-1):没设就自动生成
_MUTATING = {"POST", "PATCH", "PUT", "DELETE"}
_log = logging.getLogger("cliagent.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager.start_reaper()    # 启动空闲会话回收(P1-7)
    try:
        _migrated = provider_store.migrate()   # C1:一次性把历史明文 KEY 加密回写(幂等,无明文则 0)
        if _migrated:
            print(f"[cliagent] provider KEY 加密迁移:{_migrated} 条", flush=True)
    except secret_box.SecretKeyMismatch as e:
        # 密钥损坏不阻断启动:留证据;后续访问 provider 时由 exception_handler 报 409(可读)
        _log.error("provider KEY 迁移失败(.secretkey 可能损坏),跳过迁移不阻断启动:%s", e)
    # P0-1:打印访问令牌与带令牌的前端链接(默认强制鉴权,显式设了 CLIAGENT_TOKEN 则用你的)。
    print(f"[cliagent] X-Cliagent-Token = {_TOKEN}", flush=True)
    print(f"[cliagent] 前端打开: http://localhost:5173/?token={_TOKEN}", flush=True)
    yield
    await manager.shutdown()


app = FastAPI(title="cliagent workbench", lifespan=lifespan)


@app.middleware("http")
async def _security_guard(request, call_next):
    # 鉴权覆盖**所有 /api**(含 GET):读也要——否则对话历史/项目/provider 等可被本机任意进程或
    # 非浏览器客户端裸拉(CORS 只挡浏览器跨源读, 挡不住非浏览器/本机进程)。仅放行 /api/health 探活。
    path = request.url.path
    if path.startswith("/api") and path != "/api/health":
        origin = request.headers.get("origin")
        if origin is not None and origin not in _ALLOWED_ORIGINS:   # 跨源 → 拒(CSRF/恶意网页驱动/DNS rebinding)
            return JSONResponse(status_code=403, content={"detail": f"跨源请求被拒绝(origin={origin})"})
        if not secrets.compare_digest(request.headers.get("x-cliagent-token") or "", _TOKEN):  # 强制令牌(恒定时比较)
            return JSONResponse(status_code=401, content={"detail": "缺少或错误的 X-Cliagent-Token(默认强制鉴权,见启动日志里的链接)"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----------------------------- 异常 → HTTP 状态(用户层转译) -----------------------------
@app.exception_handler(workbench.WorkbenchCorrupt)
async def _on_workbench_corrupt(request, exc: workbench.WorkbenchCorrupt):
    # 配置损坏 → 409 可见错误(原文件未被覆盖, 待人工修复/恢复), 不静默当空项目。
    return JSONResponse(
        status_code=409,
        content={"detail": f"工作台会话配置损坏, 已保留原文件待修复: {exc.path}", "corrupt_path": exc.path, "reason": exc.detail},
    )


@app.exception_handler(secret_box.SecretKeyMismatch)
async def _on_secret_key_mismatch(request, exc: secret_box.SecretKeyMismatch):
    # KEY 解密失败 → 409(配置层损坏不可自愈,非服务器 500),明文提示修复方向。
    return JSONResponse(status_code=409, content={"detail": f"provider KEY 解密失败(密钥可能被更换/损坏): {exc}"})


@app.exception_handler(workbench.SlotNotFound)
async def _on_slot_not_found(request, exc: workbench.SlotNotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(SlotCwdConflict)
async def _on_slot_cwd_conflict(request, exc: SlotCwdConflict):
    # 同 slot_id 在另一项目目录活动(复制 .pp 所致)→ 409,不串到错 cwd 的会话。
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(workbench.MemoryBusy)
async def _on_memory_busy(request, exc: workbench.MemoryBusy):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(provider_store.ProviderNotFound)
async def _on_provider_not_found(request, exc: provider_store.ProviderNotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(template_store.TemplateNotFound)
async def _on_template_not_found(request, exc: template_store.TemplateNotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(skill_store.SkillNotFound)
async def _on_skill_not_found(request, exc: skill_store.SkillNotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(skill_store.SkillInvalid)
async def _on_skill_invalid(request, exc: skill_store.SkillInvalid):
    # 技能名非法(空/./../分隔符/控制字符)→ 400(防穿越根因守卫)。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ScopeInvalid)
async def _on_scope_invalid(request, exc: ScopeInvalid):
    # scope 非 global/project → 400(防错值静默落全局)。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(mcp_store.McpNotFound)
async def _on_mcp_not_found(request, exc: mcp_store.McpNotFound):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(mcp_store.McpCorrupt)
async def _on_mcp_corrupt(request, exc: mcp_store.McpCorrupt):
    # MCP 配置损坏 → 409 可见错误(原文件未被覆盖,待修复),不静默。
    return JSONResponse(status_code=409, content={"detail": str(exc), "corrupt_path": exc.path})


@app.exception_handler(McpInvalid)
async def _on_mcp_invalid(request, exc: McpInvalid):
    # 粘贴的 MCP JSON 校验失败 → 400(一个不加)。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(skill_sync.SyncError)
async def _on_sync_error(request, exc: skill_sync.SyncError):
    # 技能同步失败(git 不可用 / clone 失败 / 无技能)→ 400 可见错误。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(file_browser.PathRejected)
async def _on_path_rejected(request, exc: file_browser.PathRejected):
    # 文件浏览路径越界/非法 → 400。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(InvalidDirectory)
async def _on_invalid_dir(request, exc: InvalidDirectory):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(UploadRejected)
async def _on_upload_rejected(request, exc: UploadRejected):
    # 附件超限/类型不符/非法编码 → 受控 400(不当 500)。
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ToolGateViolation)
async def _on_tool_gate(request, exc: ToolGateViolation):
    # block 安全中间件 + bypass/dontAsk 冲突 → 409(配置层拒绝, 不靠 UI 警告)。
    return JSONResponse(status_code=409, content={"detail": str(exc)})


# ----------------------------- 元信息 -----------------------------
@app.get("/api/health")
async def health():
    return {"ok": True, "cli_path": resolve_cli_path()}


@app.get("/api/tools")
async def tools():
    return {
        "builtin_tools": BUILTIN_TOOLS,
        "permission_modes": PERMISSION_MODES,
        "hook_events": HOOK_EVENTS,
        "hook_actions": HOOK_ACTIONS,
        "setting_sources_modes": SETTING_SOURCES_MODES,
        "effort_levels": EFFORT_LEVELS,
        "models": MODELS,
    }


@app.get("/api/commands")
async def commands():
    return await wb.commands()


@app.get("/api/system-prompts")
async def system_prompts():
    return {"templates": templates.list_templates(), "default": templates.DEFAULT_TEMPLATE}


@app.get("/api/system-prompts/{name}")
async def system_prompt_one(name: str):
    text = templates.get_template(name)
    if text is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    return {"name": name, "text": text}


# 以下端点全部一行调业务层 WorkbenchService(wb),不再直连 store/workbench(消除越级 P0-8)。
# ----------------------------- 工作目录 -----------------------------
@app.get("/api/workspace/recent")
async def workspace_recent():
    return await wb.workspace_recent()


@app.get("/api/workspace/validate")
async def workspace_validate(path: str):
    return await wb.validate_dir(path)


@app.post("/api/upload")
async def upload(body: UploadBody):
    # 图片/文件附件 → 存 <cwd>/.pp/attachments/,返回路径(Agent 用 Read 看 = 多模态输入)。
    return await wb.save_attachment(body.cwd, body.name, body.data)


# ----------------------------- 项目 / 最近任务 -----------------------------
@app.get("/api/projects")
async def projects(limit: int = 30):
    return await wb.projects(limit)


@app.delete("/api/projects")
async def project_delete(directory: str):
    # 物理删除该项目对话历史(~/.claude/projects/<key>/,不可逆)。前端两次点击确认后调用。
    return await wb.delete_project(directory)


@app.get("/api/recent")
async def recent(directory: str | None = None, limit: int = 30):
    return await wb.recent(directory, limit)


# ----------------------------- 项目文件浏览 + 真磁盘 diff(只读)-----------------------------
@app.get("/api/files")
async def files_list(directory: str, sub: str = ""):
    # 列项目某目录一层(懒展开);越界守卫。
    return await file_svc.list_dir(directory, sub)


@app.get("/api/file")
async def file_read(directory: str, path: str):
    # 读文本文件(只读,体积上限)。
    return await file_svc.read_file(directory, path)


@app.get("/api/git-diff")
async def git_diff(directory: str):
    # 未提交真实改动(git diff,含 Bash/外部工具改的)。非 git 仓 → {git:false}。
    return await file_svc.git_diff(directory)


@app.get("/api/browse")
async def browse(path: str | None = None):
    # 应用内目录浏览器:列某目录的子目录(供"选择项目目录")。path 空=主目录。本机本地工具,令牌守卫。
    # PathRejected(非目录/无权限)由全局处理器 → 400。
    return await file_svc.browse(path)


@app.get("/api/file-search")
async def file_search(directory: str, q: str | None = None):
    # 项目内文件模糊搜(供输入框 @ 引用补全)。PathRejected(非目录)由全局处理器 → 400。
    return await file_svc.search_files(directory, q)


# ----------------------------- 工作台会话(经业务层关口) -----------------------------
@app.get("/api/ws/sessions")
async def ws_list(directory: str | None = None):
    return await wb.list_sessions(directory)


@app.post("/api/ws/sessions")
async def ws_create(body: WsCreateBody):
    return await wb.create(body.cwd, body.spec, body.title)


@app.patch("/api/ws/sessions/{slot_id}")
async def ws_patch(slot_id: str, body: WsPatchBody):
    return await wb.patch(slot_id, body.cwd, body.spec, body.title)


@app.post("/api/ws/sessions/{slot_id}/memory")
async def ws_set_memory(slot_id: str, body: WsMemoryBody):
    return await wb.switch_memory(slot_id, body.cwd, body.memory)


@app.post("/api/ws/sessions/{slot_id}/fork")
async def ws_fork(slot_id: str, body: WsForkBody):
    # 分叉:继承该会话历史 + 参数,落到新会话(独立 transcript)。
    return await wb.fork(slot_id, body.cwd, body.title)


@app.delete("/api/ws/sessions/{slot_id}")
async def ws_delete(slot_id: str, directory: str | None = None):
    return await wb.delete(slot_id, directory)


@app.get("/api/ws/sessions/{slot_id}/messages")
async def ws_messages(slot_id: str, directory: str | None = None):
    return await wb.messages(slot_id, directory)


@app.get("/api/ws/sessions/{slot_id}/hydrate")
async def ws_hydrate(slot_id: str, directory: str | None = None):
    # 一次水合:对话 + 运行态(刷新/重挂单端点到位,根治分批跳)。
    return await wb.hydrate(slot_id, directory)


@app.post("/api/ws/sessions/{slot_id}/active")
async def ws_active(slot_id: str, directory: str | None = None):
    return await wb.set_active(slot_id, directory)


# ----------------------------- 提供商库(软件级 · 经业务层关口)-----------------------------
@app.get("/api/providers")
async def providers_list():
    # 列表一律脱敏(KEY 仅留尾4位);定义/KEY 只住软件级 data/providers/,会话只存 provider_id 引用。
    return await provider_svc.list()


@app.post("/api/providers")
async def providers_create(body: ProviderBody):
    return await provider_svc.create(body.model_dump())


@app.patch("/api/providers/{pid}")
async def providers_update(pid: str, body: ProviderBody):
    # 仅更新给出的字段(省略 api_key 即保留原 KEY,脱敏值无法回填)。不存在 → ProviderNotFound→404。
    return await provider_svc.update(pid, body.model_dump())


@app.get("/api/providers/{pid}/references")
async def providers_references(pid: str):
    # R2 删前尽力预警:返回 {refs:[...], complete:false}。complete=false → 会话集非全(诚实)。
    return await provider_svc.references(pid)


@app.delete("/api/providers/{pid}")
async def providers_delete(pid: str):
    return await provider_svc.delete(pid)


# ----------------------------- Agent 模板库(软件级 · name 为键 · 经关口)-----------------------------
@app.get("/api/agent-templates")
async def agent_templates_list():
    # 全量 spec 蓝图列表(含 provider_id 引用,不含 KEY)。系统提示库见 /api/system-prompts(两库不重叠)。
    return await template_svc.list()


@app.put("/api/agent-templates/{name}")
async def agent_templates_save(name: str, body: TemplateBody):
    # upsert:按 name 落模板(存在即覆盖 spec,保留 created)。
    return await template_svc.save(name, body.spec)


@app.delete("/api/agent-templates/{name}")
async def agent_templates_delete(name: str):
    return await template_svc.delete(name)


# ----------------------------- 技能库(全局 ~/.claude/skills + 项目 .claude/skills · 经关口)-----------------------------
@app.get("/api/skills")
async def skills_list(directory: str | None = None):
    # {global:[...], project:[...]};对话中技能由底层 CLI 自动加载、可用。
    return await skill_svc.list(directory)


@app.put("/api/skills/{scope}/{name}")
async def skills_save(scope: str, name: str, body: SkillBody, directory: str | None = None):
    # 傻瓜式:后端自动建 <root>/<name>/SKILL.md。scope=global|project(project 需 directory)。
    return await skill_svc.save(scope, directory, name, body.description, body.body)


@app.delete("/api/skills/{scope}/{name}")
async def skills_delete(scope: str, name: str, directory: str | None = None):
    return await skill_svc.delete(scope, directory, name)


@app.post("/api/skills/sync")
async def skills_sync(body: SkillSyncBody):
    # C-iii 单向只读 pull:从 GitHub 拉技能落全局技能库(git clone → 扫 SKILL.md → 拷盘)。
    return await skill_svc.sync(body.repo_url, body.subdir)


# ----------------------------- MCP 库(全局 ~/.claude.json + 项目 .mcp.json · 经关口)-----------------------------
@app.get("/api/mcp")
async def mcp_list(directory: str | None = None):
    return await mcp_svc.list(directory)


@app.post("/api/mcp/{scope}/install")
async def mcp_install(scope: str, body: McpInstallBody, directory: str | None = None):
    # 粘贴 JSON → 归一 + 校验全部通过 → 加到 scope(global 写 ~/.claude.json 读-改-写保全其它键)。
    return await mcp_svc.install(scope, directory, body.config)


@app.post("/api/mcp/import")
async def mcp_import(body: McpImportBody):
    # 从全局 MCP 库继承选中项到项目 .mcp.json(按本项目实路径替换 ${projectDir}/${home})。
    return await mcp_svc.import_to_project(body.cwd, body.names)


@app.post("/api/mcp/health/{scope}/{name}")
async def mcp_health_check(scope: str, name: str, directory: str | None = None):
    # 真试跑该 MCP server 看能否启动(b 档)。
    return await mcp_svc.health(scope, directory, name)


@app.delete("/api/mcp/{scope}/{name}")
async def mcp_delete(scope: str, name: str, directory: str | None = None):
    return await mcp_svc.delete(scope, directory, name)


# ----------------------------- 运行时(按 slot id) -----------------------------
@app.post("/api/session/close")
async def session_close(body: CloseBody):
    return await wb.close_runtime(body.session_id, body.cwd)


@app.post("/api/session/interrupt")
async def session_interrupt(body: CloseBody):
    # 无活子进程→no-op;有则打断当前轮、保留会话。= 终端 ESC。
    return await wb.interrupt(body.session_id, body.cwd)


@app.post("/api/session/permission")
async def session_permission(body: PermissionBody):
    # 内联授权切换:写 SoT + 热切应用(不重启)。= 输入框下方「Full access ⌄」。
    return await wb.set_permission(body.session_id, body.cwd, body.permission_mode)


@app.post("/api/session/permission-decision")
async def session_permission_decision(body: PermissionDecisionBody):
    # 交互式逐工具批准:用户点 允许/拒绝/本会话always → 解析对应在途请求。
    return await wb.resolve_permission(body.session_id, body.cwd, body.request_id, body.decision, body.answer)


@app.post("/api/session/model")
async def session_model(body: ModelBody):
    # 内联模型切换:写 SoT + 热切应用(不重启,下一轮生效)。= 输入框下方「模型 ⌄」。
    return await wb.set_model(body.session_id, body.cwd, body.model)


@app.post("/api/session/rewind")
async def session_rewind(body: RewindBody):
    # 文件回退到某检查点(撤销该轮起的文件改动)。ok=False = 无活会话(检查点已回收)。
    return await wb.rewind(body.session_id, body.cwd, body.user_message_id)


@app.post("/api/session/stop-task")
async def session_stop_task(body: StopTaskBody):
    # 直接强杀一个在途 task(后台 shell / 子代理)= 点 X 像真终端即停(不发消息让 AI 结束)。
    # 停完 CLI 自动回 task_notification(stopped) 经 SSE 流回前端 + AI。ok=False = 无活会话。
    return await wb.stop_task(body.session_id, body.cwd, body.task_id)


# ---- 控制面只读查询 / MCP 热切(需活会话)----
@app.get("/api/session/context-usage")
async def session_context_usage(session_id: str, cwd: str):
    # 精确上下文用量(= CLI /context):totalTokens/maxTokens/percentage/categories/分项。无活会话 → usage={}。
    return await wb.get_context_usage(session_id, cwd)


@app.get("/api/session/runtime")
async def session_runtime(session_id: str, cwd: str):
    # R2 运行态快照(刷新/重挂从后端真相重建):{inflight, pendingPerms, context, mcpServers}。无活会话 → inflight=False。
    return await wb.runtime_snapshot(session_id, cwd)


@app.get("/api/session/mcp-status")
async def session_mcp_status(session_id: str, cwd: str):
    # 各 MCP 实时连接状态(健康灯):{mcpServers:[{name,status,tools,error,...}]}。无活会话 → 空列表。
    return await wb.get_mcp_status(session_id, cwd)


@app.post("/api/session/mcp-reconnect")
async def session_mcp_reconnect(body: McpReconnectBody):
    # 热重连某 MCP(不重启会话)。ok=False = 无活会话或重连失败。
    return await wb.reconnect_mcp(body.session_id, body.cwd, body.name)


@app.post("/api/session/mcp-toggle")
async def session_mcp_toggle(body: McpToggleBody):
    # 热启停某 MCP(不重启会话;禁用会断开并移除其工具)。ok=False = 无活会话或失败。
    return await wb.toggle_mcp(body.session_id, body.cwd, body.name, body.enabled)


@app.get("/api/session/subagents")
async def session_subagents(session_id: str, cwd: str):
    # 列当前会话的子代理 id(读磁盘 transcript)。无活会话 → 空。
    return await wb.list_subagents(session_id, cwd)


@app.get("/api/session/subagent-messages")
async def session_subagent_messages(session_id: str, cwd: str, agent_id: str):
    # 读某子代理的完整对话(role+text;补主流 sidechain 过滤的内部细节)。
    return await wb.get_subagent_messages(session_id, cwd, agent_id)


@app.get("/api/session/server-info")
async def session_server_info(session_id: str, cwd: str):
    # S5:活会话 server 信息(commands/output_styles/capabilities,= 活 Agent 缓存的 init 结果)。无活会话 → {}。
    return await wb.server_info(session_id, cwd)


# ---- 会话 transcript 级写操作(S2;session_id = transcript uuid)----
@app.post("/api/session/transcript-fork")
async def session_transcript_fork(body: TranscriptForkBody):
    # 从 transcript 任意点拉独立分支(新 uuid,父不变)。区别于 slot 级 /api/ws/sessions/{id}/fork。
    return await wb.fork_transcript(body.session_id, body.cwd, body.up_to_message_id, body.title)


@app.post("/api/session/transcript-rename")
async def session_transcript_rename(body: TranscriptRenameBody):
    return await wb.rename_transcript(body.session_id, body.cwd, body.title)


@app.post("/api/session/transcript-tag")
async def session_transcript_tag(body: TranscriptTagBody):
    return await wb.tag_transcript(body.session_id, body.cwd, body.tag)


@app.post("/api/session/transcript-delete")
async def session_transcript_delete(body: TranscriptDeleteBody):
    # 硬删单条 transcript(jsonl + 子代理目录,不可逆)。前端两次点击确认后调用。
    return await wb.delete_transcript(body.session_id, body.cwd)


def _frame_sse(kind: str, payload) -> str | None:
    """一帧 → SSE 文本(或 None=跳过)。done/error/hookevent/permreq/event 统一格式化。
    /api/chat 与 /api/session/events 共用此格式化 —— 单一信源,不各写一套。"""
    if kind == "done":
        return sse({"type": "done"})
    if kind == "error":
        return sse({"type": "error", "message": payload})
    if kind == "hookevent":
        return sse(payload)
    if kind == "permreq":              # 逐工具批准请求 → UI 弹卡片
        return sse({"type": "permission_request", **payload})
    d = event_to_dict(payload)
    return sse(d) if d else None


_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@app.post("/api/chat")
async def chat(body: ChatBody):
    # session_id = slot id;cwd 由前端携带(.pp/ 落点后按 cwd 定位)。
    # open_runtime 经 workbench 自愈重建(含后端重启后);slot 不存在 → SlotNotFound→404。
    session = await wb.open_runtime(body.session_id, body.cwd)
    req = await session.ask(body.message)
    out = req.out

    async def gen():
        normal = False
        try:
            while True:
                item = await out.get()
                if item is None:        # 通道 close 且排空(客户端已断)→ 收尾
                    break
                kind, payload = item
                s = _frame_sse(kind, payload)
                if s is not None:
                    yield s
                if kind == "done":
                    normal = True
                    break
        finally:
            # 客户端断开(刷新 / 切页 / 网络抖动)→ gen 被 aclose/cancel, normal 仍 False。
            # R4 铁律4:【传输断连 ≠ 用户中止】。前端只是视图,刷新不该杀后端 Agent。
            #   - 标记脱离让本地流后续帧黑洞丢弃(P0-4 不写无人队列,有界);
            #   - 【不再 interrupt 在途轮】:轮继续跑完、结果落 transcript(reclaude 持久化),
            #   - R3:刷新后经 /api/session/events 订阅 live 续流 + transcript 回填恢复;关页签才关会话。
            if not normal:
                req.out.close()

    return StreamingResponse(gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@app.get("/api/session/events")
async def session_events(session_id: str, cwd: str | None = None):
    # R3:刷新/切页后重连续流。订阅会话【当轮 live 帧】(前向);历史靠前端 transcript 回填。
    # peek 不重建:无活会话(已回收/无在途)→ 空流即关,前端回落 2.5s 轮询做轮末校正。
    session = await wb.live_session(session_id, cwd)

    async def gen():
        if session is None:
            return
        async for kind, payload in session.subscribe_live():
            s = _frame_sse(kind, payload)
            if s is not None:
                yield s
            if kind == "done":
                break

    return StreamingResponse(gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


# ----------------------------- 前端托管(单进程同源:UI + API 同端口)-----------------------------
# 必须在所有 /api 路由之后:/api/* 先匹配,其余路径 → 前端 dist(html=True 让 "/" 出 index.html)。
# 仅当 dist 存在(已 npm build / 打包内置)时挂载;dev 模式(Vite :5173 反代 /api)不受影响。
_DIST = data_paths.frontend_dist()
if _DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="frontend")
