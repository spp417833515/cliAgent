import { j as jsxRuntimeExports } from './status-B9PRjlHr.js';
import { r as reactExports } from './index-CFbPqoyw.js';
import RunStatusDock from './RunStatusDock-C4NFgS5Z.js';

// 用户层↔后端唯一边界:所有 /api 调用收口于此。组件不直接 fetch、不拼协议。

// 可选令牌(后端设了 CLIAGENT_TOKEN 时才需要):从 ?token= 收进 localStorage,之后随请求带头。
// 默认后端不开令牌(CORS 白名单 + Origin 守卫已挡浏览器威胁),此处为开启令牌时无缝可用。
;(function captureToken() {
  try {
    const t = new URLSearchParams(window.location.search).get('token');
    if (t) {
      localStorage.setItem('cliagent_token', t);
      const u = new URL(window.location.href);
      u.searchParams.delete('token');
      window.history.replaceState({}, '', u);
    }
  } catch {}
})();

function authHeaders() {
  try {
    const t = localStorage.getItem('cliagent_token');
    return t ? { 'X-Cliagent-Token': t } : {}
  } catch {
    return {}
  }
}

async function jget(url) {
  const r = await fetch(url, { headers: authHeaders() });
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jpost(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jpatch(url, body) {
  const r = await fetch(url, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jput(url, body) {
  const r = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw await toError(r)
  return r.json()
}

async function jdel(url) {
  const r = await fetch(url, { method: 'DELETE', headers: authHeaders() });
  if (!r.ok) throw await toError(r)
  return r.json()
}

// 统一错误:带上 .status;401 → 全局派发事件,让 App 顶部弹明确鉴权横幅(替代各处静默吞 401)。
async function toError(r) {
  let detail;
  try { const d = await r.json(); detail = d.detail || d.message; } catch { /* 非 JSON 错误体 */ }
  const e = new Error(detail || ('HTTP ' + r.status));
  e.status = r.status;
  if (r.status === 401) { try { window.dispatchEvent(new CustomEvent('cliagent-auth-error')); } catch {} }
  return e
}

const qs = (o) => new URLSearchParams(Object.fromEntries(Object.entries(o).filter(([, v]) => v != null && v !== ''))).toString();

const api = {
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
};

// 聊天是 SSE 流,需 reader + AbortController,单独给原始 fetch。cwd = slot 所属项目目录。
function chatRequest(session_id, cwd, message, signal) {
  return fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ session_id, cwd, message }),
    signal,
  })
}

// 客户端命令(本地处理,不发模型)—— 像原生 CLI 的 /resume、/clear、/help。
// 单独成**纯模块**以便单测(与 spec.js 同款),把"哪些是本地命令 + 如何识别"收口在此。

const CLIENT_CMDS = {
  resume: 'switch', sessions: 'switch',                         // 调出"切换/新建记忆"
  new: 'newmem', clear: 'newmem',                               // 同一会话开新空白记忆(= Claude Code /new、/clear)
  help: 'help', config: 'config', cost: 'cost', doctor: 'doctor',
  subagents: 'subagents',                                       // 回看本会话子代理的完整对话(读磁盘 transcript)
};

// 让本地命令出现在 `/` 补全菜单(CLI 的 get_server_info 不含这些)。
const CLIENT_CMD_LIST = [
  { name: 'new', description: '开新对话:同一会话、空白记忆(= /new)', client: true },
  { name: 'clear', description: '清空上下文,开新空白对话(= Claude Code /clear)', client: true },
  { name: 'resume', description: '切换 / 新建当前会话的记忆', client: true },
  { name: 'config', description: '打开会话配置面板', client: true },
  { name: 'cost', description: '本会话累计花费(本地汇总)', client: true },
  { name: 'doctor', description: '诊断:后端 / CLI / 会话状态', client: true },
  { name: 'subagents', description: '回看本会话子代理的完整对话', client: true },
  { name: 'help', description: '查看可用命令与内联控件', client: true },
];

// 判定整条输入是否一个"光秃的本地命令"(无参数 → 本地处理;带参 / 非本地 → 交给模型/服务端)。
// 返回 { local:true, name, action } 或 { local:false }。
function classifyInput(text) {
  const m = /^\/(\S+)\s*$/.exec((text || '').trim());
  if (m) {
    const name = m[1].toLowerCase();
    const action = CLIENT_CMDS[name];
    if (action) return { local: true, name, action }
  }
  return { local: false }
}

// 内联控件标签(单一信源):ChatView 的 /doctor 与 Composer 的胶囊共用。
const PERM_LABEL = { bypassPermissions: 'Full access', acceptEdits: '接受编辑', plan: '计划', default: '默认' };
const EFFORT_LABEL = { low: '低', medium: '中', high: '高', xhigh: '超高', max: '最大' };
const MODEL_LABEL = { opus: 'Opus', sonnet: 'Sonnet', haiku: 'Haiku' };

function safeJson(v) {
  try {
    return JSON.stringify(v, null, 2);
  } catch {
    return String(v);
  }
}
function ActionDock({ perms = [], queue = [], bgRunning = false, onPerm, onAnswer, onEditQueued, onCancelQueued }) {
  if (perms.length === 0 && queue.length === 0 && !bgRunning) return null;
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "action-dock", children: [
    bgRunning && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "bg-running", children: "⏳ 上一个回答在后台继续生成(刷新没中断它)· 完成后自动显示" }),
    perms.map((p) => p.tool === "AskUserQuestion" ? /* @__PURE__ */ jsxRuntimeExports.jsx(QuestionCard, { p, onAnswer }, p.request_id) : /* @__PURE__ */ jsxRuntimeExports.jsx(PermCard, { p, onPerm }, p.request_id)),
    queue.length > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "queue-list", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "queue-head", children: [
        "📥 排队中(",
        queue.length,
        ")· 上一轮结束后自动发送"
      ] }),
      queue.map((q, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "queue-item", children: [
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "queue-text", title: q.text, children: q.text || (q.atts && q.atts.length ? "📎 " + q.atts.map((a) => a.name).join(", ") : "(空)") }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "queue-edit", title: "取回输入框重新编辑", onClick: () => onEditQueued(i), children: "✏ 编辑" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "queue-cancel", title: "撤销这条", onClick: () => onCancelQueued(i), children: "✕" })
      ] }, q.id))
    ] })
  ] });
}
function QuestionCard({ p, onAnswer }) {
  const qs = p.input && p.input.questions || [];
  const [sel, setSel] = reactExports.useState({});
  const single = qs.length === 1 && !qs[0].multiSelect;
  function toggle(qi, q, label) {
    setSel((s) => {
      const cur = s[qi] || [];
      if (q.multiSelect) return { ...s, [qi]: cur.includes(label) ? cur.filter((l) => l !== label) : [...cur, label] };
      return { ...s, [qi]: [label] };
    });
  }
  function submit(immQi, immLabel) {
    const parts = qs.map((q, qi) => {
      const chosen = immQi === qi ? [immLabel] : sel[qi] || [];
      return `「${q.question}」→ ${chosen.length ? chosen.join("、") : "(未选)"}`;
    });
    onAnswer(p.request_id, "用户回答:" + parts.join(";"));
  }
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "question-card", children: [
    qs.map((q, qi) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "q-block", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "q-text", children: [
        "❓ ",
        q.header ? q.header + " · " : "",
        q.question,
        q.multiSelect ? "(可多选)" : ""
      ] }),
      /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "q-options", children: (q.options || []).map((o, oi) => {
        const picked = (sel[qi] || []).includes(o.label);
        return /* @__PURE__ */ jsxRuntimeExports.jsxs(
          "button",
          {
            className: "q-option" + (picked ? " picked" : ""),
            title: o.description || "",
            onClick: single ? () => submit(qi, o.label) : () => toggle(qi, q, o.label),
            children: [
              q.multiSelect ? picked ? "☑ " : "☐ " : "",
              o.label
            ]
          },
          oi
        );
      }) })
    ] }, qi)),
    !single && /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "q-submit", onClick: () => submit(), children: "提交回答" }),
    p.failed && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "perm-result err", children: [
      "⚠ ",
      p.failed
    ] })
  ] });
}
function PermCard({ p, onPerm }) {
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "perm-card", children: [
    /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "perm-head", children: [
      "⚠ Agent 请求权限:",
      /* @__PURE__ */ jsxRuntimeExports.jsx("strong", { children: p.tool })
    ] }),
    p.input && Object.keys(p.input).length > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs("details", { className: "tool-det", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsx("summary", { children: "入参" }),
      /* @__PURE__ */ jsxRuntimeExports.jsx("pre", { children: safeJson(p.input) })
    ] }),
    p.failed && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "perm-result err", children: [
      "⚠ ",
      p.failed
    ] }),
    /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "perm-actions", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "perm-btn allow", onClick: () => onPerm(p.request_id, "allow"), children: "允许" }),
      /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "perm-btn always", onClick: () => onPerm(p.request_id, "always"), children: "本会话 always" }),
      /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "perm-btn deny", onClick: () => onPerm(p.request_id, "deny"), children: "拒绝" })
    ] })
  ] });
}

function Toast({ toasts = [], onClose }) {
  if (toasts.length === 0) return null;
  return /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "toast-stack", children: toasts.map((t) => /* @__PURE__ */ jsxRuntimeExports.jsx(ToastItem, { t, onClose }, t.id)) });
}
function ToastItem({ t, onClose }) {
  reactExports.useEffect(() => {
    const ms = t.level === "err" ? 8e3 : t.level === "warn" ? 6e3 : 4e3;
    const timer = setTimeout(() => onClose(t.id), ms);
    return () => clearTimeout(timer);
  }, [t.id, t.n]);
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "toast " + (t.level || "info"), children: [
    /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "toast-text", children: [
      t.text,
      t.n > 1 ? ` ×${t.n}` : ""
    ] }),
    /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "toast-x", title: "关闭", onClick: () => onClose(t.id), children: "×" })
  ] });
}

function Composer({
  session,
  cwd,
  busy,
  stopping,
  ctxTokens,
  sessionCost = 0,
  lastTurnCost = null,
  running = null,
  now = 0,
  rewindTarget = null,
  onRewind,
  shells = [],
  subagents = [],
  mcpServers = [],
  ctxUsage = null,
  commands = [],
  catalog = {},
  providers = [],
  onSend,
  onStop,
  onStopTask,
  onCtxClick,
  onLoadMcp,
  onReconnectMcp,
  onToggleMcp,
  onSetProvider,
  onSetPerm,
  onSetEffort,
  onSetModel,
  onManageProviders,
  perms = [],
  queue = [],
  toasts = [],
  editDraft = null,
  bgRunning = false,
  onPerm,
  onAnswer,
  onEnqueue,
  onEditQueued,
  onCancelQueued,
  onDismissToast
}) {
  const [input, setInput] = reactExports.useState("");
  const [attachments, setAttachments] = reactExports.useState([]);
  const [dragging, setDragging] = reactExports.useState(false);
  const [uploadErr, setUploadErr] = reactExports.useState("");
  const [cmdIdx, setCmdIdx] = reactExports.useState(0);
  const [cmdDismissed, setCmdDismissed] = reactExports.useState(false);
  const [fileMatches, setFileMatches] = reactExports.useState([]);
  const [fileIdx, setFileIdx] = reactExports.useState(0);
  const [atDismissed, setAtDismissed] = reactExports.useState(false);
  const fileRef = reactExports.useRef(null);
  const taRef = reactExports.useRef(null);
  function autoGrow() {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 160) + "px";
  }
  reactExports.useEffect(() => {
    autoGrow();
  }, [input]);
  const draftKey = "cliagent:draft:" + (session?.id || "");
  reactExports.useEffect(() => {
    const d = localStorage.getItem(draftKey);
    if (d) setInput(d);
  }, [draftKey]);
  reactExports.useEffect(() => {
    if (input) localStorage.setItem(draftKey, input);
    else localStorage.removeItem(draftKey);
  }, [input, draftKey]);
  const slashMatch = /^\/(\S*)$/.exec(input);
  const cmdMatches = slashMatch ? [...CLIENT_CMD_LIST, ...commands || []].filter((c) => (c.name || "").toLowerCase().startsWith(slashMatch[1].toLowerCase())).slice(0, 8) : [];
  const showCmdMenu = cmdMatches.length > 0 && !cmdDismissed;
  const atMatch = /(?:^|\s)@([^\s@]*)$/.exec(input);
  const atQuery = atMatch ? atMatch[1] : null;
  reactExports.useEffect(() => {
    if (atQuery == null || atDismissed) {
      setFileMatches([]);
      return;
    }
    let cancelled = false;
    const id = setTimeout(() => {
      api.fileSearch(cwd, atQuery).then((d) => {
        if (!cancelled) setFileMatches((d.files || []).slice(0, 8));
      }).catch(() => {
        if (!cancelled) setFileMatches([]);
      });
    }, 150);
    return () => {
      cancelled = true;
      clearTimeout(id);
    };
  }, [atQuery, atDismissed, cwd]);
  const showFileMenu = fileMatches.length > 0 && atQuery != null && !atDismissed;
  function chooseFile(path) {
    const at = input.lastIndexOf("@");
    if (at < 0) return;
    setInput(input.slice(0, at) + "@" + path + " ");
    setAtDismissed(true);
    setFileMatches([]);
  }
  const selProvider = (providers || []).find((p) => p.id === (session.spec?.provider_id || ""));
  const modelOptions = selProvider && (selProvider.models || []).length ? [{ value: "", label: "默认" }].concat(selProvider.models.map((m) => ({ value: m, label: m }))) : [{ value: "", label: "默认" }].concat((catalog.models || ["opus", "sonnet", "haiku"]).map((mo) => ({ value: mo, label: MODEL_LABEL[mo] || mo })));
  function doSend(override) {
    const text = (override !== void 0 ? override : input).trim();
    if (!text && attachments.length === 0) return;
    const atts = attachments;
    setInput("");
    setAttachments([]);
    setCmdDismissed(true);
    setAtDismissed(true);
    if (busy) {
      onEnqueue(text, atts);
      return;
    }
    onSend(text, atts);
  }
  reactExports.useEffect(() => {
    if (editDraft && editDraft.text != null) {
      setInput(editDraft.text);
      setAttachments(editDraft.atts || []);
    }
  }, [editDraft && editDraft._k]);
  function completeCmd(c) {
    if (c.client) {
      doSend("/" + c.name);
      return;
    }
    setInput("/" + c.name + " ");
    setCmdDismissed(true);
  }
  function chooseCmd(c) {
    if (!c) return;
    if (c.client) {
      doSend("/" + c.name);
      return;
    }
    if (c.argumentHint) {
      completeCmd(c);
      return;
    }
    doSend("/" + c.name);
  }
  function onComposerKey(e) {
    if (showFileMenu) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setFileIdx((i) => Math.min(i + 1, fileMatches.length - 1));
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setFileIdx((i) => Math.max(i - 1, 0));
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        chooseFile(fileMatches[fileIdx] || fileMatches[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setAtDismissed(true);
        return;
      }
    }
    if (showCmdMenu) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setCmdIdx((i) => Math.min(i + 1, cmdMatches.length - 1));
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setCmdIdx((i) => Math.max(i - 1, 0));
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        chooseCmd(cmdMatches[cmdIdx] || cmdMatches[0]);
        return;
      }
      if (e.key === "Tab") {
        e.preventDefault();
        completeCmd(cmdMatches[cmdIdx] || cmdMatches[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setCmdDismissed(true);
        return;
      }
    }
    if (e.key === "Escape" && busy) {
      e.preventDefault();
      onStop();
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      doSend();
    }
  }
  async function uploadFiles(files) {
    setUploadErr("");
    for (const f of Array.from(files || [])) {
      const fname = f.name && f.name.trim() ? f.name : "pasted-" + Date.now() + "." + (f.type && f.type.split("/")[1] || "png");
      try {
        const data = await new Promise((res, rej) => {
          const r2 = new FileReader();
          r2.onload = () => res(r2.result);
          r2.onerror = rej;
          r2.readAsDataURL(f);
        });
        const r = await api.upload(cwd, fname, data);
        setAttachments((a) => [...a, { path: r.path, name: r.name }]);
      } catch (e) {
        setUploadErr(`上传「${fname}」失败:` + String(e.message || e));
      }
    }
  }
  function onPaste(e) {
    const items = e.clipboardData?.items || [];
    const imgs = [];
    for (const it of items) {
      if (it.kind === "file" && (it.type || "").startsWith("image/")) {
        const f = it.getAsFile();
        if (f) imgs.push(f);
      }
    }
    if (imgs.length) {
      e.preventDefault();
      uploadFiles(imgs);
    }
  }
  return /* @__PURE__ */ jsxRuntimeExports.jsxs(
    "footer",
    {
      className: "composer",
      onDragOver: (e) => {
        e.preventDefault();
        setDragging(true);
      },
      onDragLeave: (e) => {
        if (e.currentTarget === e.target) setDragging(false);
      },
      onDrop: (e) => {
        e.preventDefault();
        setDragging(false);
        if (e.dataTransfer.files?.length) uploadFiles(e.dataTransfer.files);
      },
      children: [
        /* @__PURE__ */ jsxRuntimeExports.jsx(Toast, { toasts, onClose: onDismissToast }),
        /* @__PURE__ */ jsxRuntimeExports.jsx(ActionDock, { perms, queue, bgRunning, onPerm, onAnswer, onEditQueued, onCancelQueued }),
        showFileMenu && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "cmd-menu file-menu", children: fileMatches.map((f, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs(
          "div",
          {
            className: "cmd-item " + (i === fileIdx ? "active" : ""),
            onMouseEnter: () => setFileIdx(i),
            onMouseDown: (e) => {
              e.preventDefault();
              chooseFile(f);
            },
            children: [
              /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "cmd-name", children: [
                "📄 ",
                f.split("/").pop()
              ] }),
              /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "cmd-desc", children: f })
            ]
          },
          f
        )) }),
        showCmdMenu && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "cmd-menu", children: cmdMatches.map((c, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs(
          "div",
          {
            className: "cmd-item " + (i === cmdIdx ? "active" : ""),
            onMouseEnter: () => setCmdIdx(i),
            onMouseDown: (e) => {
              e.preventDefault();
              chooseCmd(c);
            },
            children: [
              /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "cmd-name", children: [
                "/",
                c.name
              ] }),
              c.argumentHint && /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "cmd-hint", children: c.argumentHint }),
              c.description && /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "cmd-desc", children: c.description })
            ]
          },
          c.name
        )) }),
        attachments.length > 0 && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "att-chips", children: attachments.map((a, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "att-chip", title: a.path, children: [
          "📎 ",
          a.name,
          /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "att-x", onClick: () => setAttachments((arr) => arr.filter((_, j) => j !== i)), children: "×" })
        ] }, a.path)) }),
        uploadErr && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "upload-err", children: [
          "⚠ ",
          uploadErr,
          " ",
          /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "upload-err-x", onClick: () => setUploadErr(""), children: "×" })
        ] }),
        dragging && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "att-drop-hint", children: "松开以添加附件(图片/文件)" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx(
          "input",
          {
            type: "file",
            ref: fileRef,
            multiple: true,
            style: { display: "none" },
            onChange: (e) => {
              if (e.target.files?.length) uploadFiles(e.target.files);
              e.target.value = "";
            }
          }
        ),
        /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "composer-input-row", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            "textarea",
            {
              ref: taRef,
              value: input,
              onChange: (e) => {
                setInput(e.target.value);
                setCmdDismissed(false);
                setCmdIdx(0);
                setAtDismissed(false);
                setFileIdx(0);
              },
              onKeyDown: onComposerKey,
              onPaste,
              placeholder: "输入消息,/ 唤出命令,@ 引用项目文件,Enter 发送,Esc 停止,Shift+Enter 换行;可拖拽 / 粘贴图片",
              rows: 1
            }
          ),
          busy ? /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "send stop", onClick: onStop, disabled: stopping, title: "停止当前响应 (Esc)", children: stopping ? "停止中…" : "⏹ 停止" }) : /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "send", onClick: () => doSend(), disabled: !input.trim() && attachments.length === 0, children: "发送" })
        ] }),
        /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "composer-bar", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("button", { type: "button", className: "pill att-add", title: "添加附件(图片/文件)", onClick: () => fileRef.current?.click(), children: "＋" }),
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            PillSelect,
            {
              prefix: "渠道: ",
              value: session.spec?.provider_id || "",
              onChange: (v) => v === "__manage__" ? onManageProviders() : onSetProvider(v),
              title: "提供商(切换=重建会话;reclaude=内置零配)",
              options: [{ value: "", label: "reclaude" }].concat((providers || []).map((p) => ({ value: p.id, label: p.name }))).concat([{ value: "__manage__", label: "⚙ 管理提供商…" }])
            }
          ),
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            PillSelect,
            {
              value: session.spec?.permission_mode || "default",
              danger: (session.spec?.permission_mode || "default") === "bypassPermissions",
              onChange: onSetPerm,
              title: "授权模式(热切,不重启)",
              options: (catalog.permission_modes || ["default", "acceptEdits", "plan", "bypassPermissions"]).map((m) => ({ value: m, label: (m === "bypassPermissions" ? "⚠ " : "") + ({ bypassPermissions: "Full access", acceptEdits: "接受编辑", plan: "计划", default: "默认" }[m] || m) }))
            }
          ),
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            PillSelect,
            {
              prefix: "思考: ",
              value: session.spec?.effort || "",
              onChange: onSetEffort,
              title: "思考力度(下一轮起生效)",
              options: [{ value: "", label: "默认" }].concat(
                (catalog.effort_levels || ["low", "medium", "high", "xhigh", "max"]).map((lv) => ({ value: lv, label: { low: "低", medium: "中", high: "高", xhigh: "超高", max: "最大" }[lv] || lv }))
              )
            }
          ),
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            PillSelect,
            {
              prefix: "模型: ",
              value: session.spec?.model || "",
              onChange: onSetModel,
              title: "模型(热切,下一轮起生效)",
              options: modelOptions
            }
          ),
          /* @__PURE__ */ jsxRuntimeExports.jsx(
            RunStatusDock,
            {
              ctxTokens,
              sessionCost,
              lastTurnCost,
              running,
              now,
              rewindTarget,
              onRewind,
              shells,
              subagents,
              mcpServers,
              ctxUsage,
              onStopTask,
              onCtxClick,
              onLoadMcp,
              onReconnectMcp,
              onToggleMcp
            }
          )
        ] })
      ]
    }
  );
}
function PillSelect({ value, options, onChange, danger, prefix = "", title }) {
  const [open, setOpen] = reactExports.useState(false);
  const ref = reactExports.useRef(null);
  reactExports.useEffect(() => {
    if (!open) return;
    const onDoc = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);
  const cur = options.find((o) => o.value === value) || options[0] || { label: "" };
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "pill-wrap", ref, children: [
    /* @__PURE__ */ jsxRuntimeExports.jsxs("button", { type: "button", className: "pill" + (danger ? " danger" : ""), title, onClick: () => setOpen((v) => !v), children: [
      prefix,
      cur.label,
      " ",
      /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "pill-caret", children: "⌄" })
    ] }),
    open && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "pill-menu", children: options.map((o) => /* @__PURE__ */ jsxRuntimeExports.jsxs(
      "div",
      {
        className: "pill-item" + (o.value === value ? " active" : ""),
        onMouseDown: (e) => {
          e.preventDefault();
          onChange(o.value);
          setOpen(false);
        },
        children: [
          o.label,
          o.value === value ? "  ✓" : ""
        ]
      },
      o.value
    )) })
  ] });
}

export { Composer as default };
//# sourceMappingURL=Composer-BeISlhUm.js.map
