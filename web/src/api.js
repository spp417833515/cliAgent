// 用户层↔后端唯一边界:所有 /api 调用收口于此。组件不直接 fetch、不拼协议。

// 可选令牌(后端设了 CLIAGENT_TOKEN 时才需要):从 ?token= 收进 localStorage,之后随请求带头。
// 默认后端不开令牌(CORS 白名单 + Origin 守卫已挡浏览器威胁),此处为开启令牌时无缝可用。
;(function captureToken() {
  try {
    const t = new URLSearchParams(window.location.search).get('token')
    if (t) {
      localStorage.setItem('cliagent_token', t)
      const u = new URL(window.location.href)
      u.searchParams.delete('token')
      window.history.replaceState({}, '', u)
    }
  } catch {}
})()

export function authHeaders() {
  try {
    const t = localStorage.getItem('cliagent_token')
    return t ? { 'X-Cliagent-Token': t } : {}
  } catch {
    return {}
  }
}

async function jget(url) {
  const r = await fetch(url, { headers: authHeaders() })
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jpost(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  })
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jpatch(url, body) {
  const r = await fetch(url, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  })
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jput(url, body) {
  const r = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  })
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jdel(url) {
  const r = await fetch(url, { method: 'DELETE', headers: authHeaders() })
  if (!r.ok) throw await toError(r)
  return r.json()
}

// 统一错误:带上 .status;401 → 全局派发事件,让 App 顶部弹明确鉴权横幅(替代各处静默吞 401)。
async function toError(r) {
  let detail
  try { const d = await r.json(); detail = d.detail || d.message } catch { /* 非 JSON 错误体 */ }
  const e = new Error(detail || ('HTTP ' + r.status))
  e.status = r.status
  if (r.status === 401) { try { window.dispatchEvent(new CustomEvent('cliagent-auth-error')) } catch {} }
  return e
}

const qs = (o) => new URLSearchParams(Object.fromEntries(Object.entries(o).filter(([, v]) => v != null && v !== ''))).toString()

export const api = {
  health: () => jget('/api/health'),
  tools: () => jget('/api/tools'),
  commands: () => jget('/api/commands'),
  systemPrompts: () => jget('/api/system-prompts'),
  systemPrompt: (name) => jget('/api/system-prompts/' + encodeURIComponent(name)),

  projects: (limit = 30) => jget('/api/projects?' + qs({ limit })),
  deleteProject: (dir) => jdel('/api/projects?' + qs({ directory: dir })),   // 物理删除对话历史(不可逆)
  recent: (directory, limit = 30) => jget('/api/recent?' + qs({ directory, limit })),

  // 提供商库(软件级 · 列表/返回均脱敏 KEY)
  providers: () => jget('/api/providers'),
  createProvider: (body) => jpost('/api/providers', body),
  updateProvider: (id, body) => jpatch('/api/providers/' + encodeURIComponent(id), body),
  deleteProvider: (id) => jdel('/api/providers/' + encodeURIComponent(id)),
  providerReferences: (id) => jget('/api/providers/' + encodeURIComponent(id) + '/references'),   // R2 删前尽力预警

  // Agent 模板库(软件级 · 全量 spec 蓝图 · name 为键 · 与系统提示库不重叠)
  agentTemplates: () => jget('/api/agent-templates'),
  saveAgentTemplate: (name, spec) => jput('/api/agent-templates/' + encodeURIComponent(name), { spec }),
  deleteAgentTemplate: (name) => jdel('/api/agent-templates/' + encodeURIComponent(name)),

  // 技能库(全局 ~/.claude/skills + 项目 .claude/skills · scope=global|project)
  skills: (dir) => jget('/api/skills?' + qs({ directory: dir })),
  saveSkill: (scope, name, dir, body) => jput('/api/skills/' + scope + '/' + encodeURIComponent(name) + '?' + qs({ directory: dir }), body),
  deleteSkill: (scope, name, dir) => jdel('/api/skills/' + scope + '/' + encodeURIComponent(name) + '?' + qs({ directory: dir })),
  syncSkills: (repo_url, subdir) => jpost('/api/skills/sync', { repo_url, subdir }),   // C-iii 单向只读 pull

  // MCP 库(全局 ~/.claude.json + 项目 .mcp.json · 粘贴 JSON 安装)
  mcp: (dir) => jget('/api/mcp?' + qs({ directory: dir })),
  installMcp: (scope, dir, config) => jpost('/api/mcp/' + scope + '/install?' + qs({ directory: dir }), { config }),
  deleteMcp: (scope, name, dir) => jdel('/api/mcp/' + scope + '/' + encodeURIComponent(name) + '?' + qs({ directory: dir })),
  importMcp: (cwd, names) => jpost('/api/mcp/import', { cwd, names }),                 // 全局→项目继承(替换 ${projectDir})
  mcpHealth: (scope, name, dir) => jpost('/api/mcp/health/' + scope + '/' + encodeURIComponent(name) + '?' + qs({ directory: dir }), {}),  // 真试跑

  browse: (path) => jget('/api/browse?' + qs({ path })),   // 应用内目录浏览器:列某目录子目录(选项目目录用)

  // 项目文件浏览 + 真磁盘 diff(只读)
  files: (dir, sub) => jget('/api/files?' + qs({ directory: dir, sub })),
  fileSearch: (dir, q) => jget('/api/file-search?' + qs({ directory: dir, q })),   // @ 引用:项目内文件模糊搜
  fileRead: (dir, path) => jget('/api/file?' + qs({ directory: dir, path })),
  gitDiff: (dir) => jget('/api/git-diff?' + qs({ directory: dir })),

  workspaceRecent: () => jget('/api/workspace/recent'),
  validateDir: (path) => jget('/api/workspace/validate?' + qs({ path })),
  upload: (cwd, name, data) => jpost('/api/upload', { cwd, name, data }),

  // 工作台会话(持久层 SoT)。下面 id 一律是 slot id(ws_…)。
  wsSessions: (directory) => jget('/api/ws/sessions?' + qs({ directory })),
  wsCreate: (cwd, spec, title) => jpost('/api/ws/sessions', { cwd, spec, title }),
  wsPatch: (id, cwd, body) => jpatch('/api/ws/sessions/' + encodeURIComponent(id), { cwd, ...body }),
  wsSetMemory: (id, cwd, memory) => jpost('/api/ws/sessions/' + encodeURIComponent(id) + '/memory', { cwd, memory }),
  wsFork: (id, cwd, title) => jpost('/api/ws/sessions/' + encodeURIComponent(id) + '/fork', { cwd, title }),
  wsDelete: (id, cwd) => jdel('/api/ws/sessions/' + encodeURIComponent(id) + '?' + qs({ directory: cwd })),
  wsMessages: (id, cwd) => jget('/api/ws/sessions/' + encodeURIComponent(id) + '/messages?' + qs({ directory: cwd })),
  wsHydrate: (id, cwd) => jget('/api/ws/sessions/' + encodeURIComponent(id) + '/hydrate?' + qs({ directory: cwd })),   // 一次性水合:对话+运行态(刷新/重挂)
  wsActive: (id, cwd) => jpost('/api/ws/sessions/' + encodeURIComponent(id) + '/active?' + qs({ directory: cwd }), {}),

  // 运行时(按 slot id)。所有调用必带 cwd:后端 R-B 归属守卫校验活实例属本项目(别项目→409)。
  sessionClose: (session_id, cwd) => jpost('/api/session/close', { session_id, cwd }),
  sessionInterrupt: (session_id, cwd) => jpost('/api/session/interrupt', { session_id, cwd }),
  setPermission: (session_id, cwd, permission_mode) => jpost('/api/session/permission', { session_id, cwd, permission_mode }),
  setModel: (session_id, cwd, model) => jpost('/api/session/model', { session_id, cwd, model }),
  rewind: (session_id, cwd, user_message_id) => jpost('/api/session/rewind', { session_id, cwd, user_message_id }),
  permissionDecision: (session_id, cwd, request_id, decision, answer = null) => jpost('/api/session/permission-decision', { session_id, cwd, request_id, decision, answer }),
  stopTask: (session_id, cwd, task_id) => jpost('/api/session/stop-task', { session_id, cwd, task_id }),   // 直接强杀后台 shell/子代理
  // 控制面只读查询 / MCP 热切(需活会话)
  contextUsage: (session_id, cwd) => jget('/api/session/context-usage?' + qs({ session_id, cwd })),
  runtime: (session_id, cwd) => jget('/api/session/runtime?' + qs({ session_id, cwd })),   // R2 运行态快照(刷新/重挂水合)
  mcpStatus: (session_id, cwd) => jget('/api/session/mcp-status?' + qs({ session_id, cwd })),
  mcpReconnect: (session_id, cwd, name) => jpost('/api/session/mcp-reconnect', { session_id, cwd, name }),
  mcpToggle: (session_id, cwd, name, enabled) => jpost('/api/session/mcp-toggle', { session_id, cwd, name, enabled }),
  subagents: (session_id, cwd) => jget('/api/session/subagents?' + qs({ session_id, cwd })),
  subagentMessages: (session_id, cwd, agent_id) => jget('/api/session/subagent-messages?' + qs({ session_id, cwd, agent_id })),
  // 会话 transcript 级元数据(C1:rename/tag;此处 session_id = transcript uuid,非 slot id)
  renameTranscript: (session_id, cwd, title) => jpost('/api/session/transcript-rename', { session_id, cwd, title }),
  tagTranscript: (session_id, cwd, tag) => jpost('/api/session/transcript-tag', { session_id, cwd, tag }),
}

// 聊天是 SSE 流,需 reader + AbortController,单独给原始 fetch。cwd = slot 所属项目目录。
export function chatRequest(session_id, cwd, message, signal) {
  return fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ session_id, cwd, message }),
    signal,
  })
}

// R3:刷新/切页后重连【当轮 live 续流】(GET SSE)。历史靠 transcript 回填,这里只续推新帧。
export function chatEvents(session_id, cwd, signal) {
  const q = new URLSearchParams({ session_id })
  if (cwd) q.set('cwd', cwd)
  return fetch('/api/session/events?' + q.toString(), { headers: authHeaders(), signal })
}
