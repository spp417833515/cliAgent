import { useEffect, useRef, useState } from 'react'
import { api, authHeaders } from './api.js'
import { buildServerSpec } from './spec.js'
import Home from './Home.jsx'
import ProjectView from './ProjectView.jsx'

function baseName(d) {
  if (!d) return '(项目)'
  const parts = String(d).replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts[parts.length - 1] || d
}

// 顶层全局态。「会话(slot)」是工作台持久层(后端 <cwd>/.pp/sessions/workbench.json),左侧导航 = 会话列表。
// open[] = 已挂载 ChatView 的会话(懒挂载,跨项目并发后台跑);run/activeId 按 slot id。
export default function App() {
  const [view, setView] = useState('home')                 // 'home' | 'project'
  const [currentProject, setCurrentProject] = useState(null)
  const [sessions, setSessions] = useState([])             // 当前项目会话列表(workbench SoT 投影,spec/memory 唯一住这)
  const [open, setOpen] = useState([])                     // 已挂载会话的**运行态** [{id, cwd, messages}](不再存 spec/memory,P1-9)
  const [loadErr, setLoadErr] = useState('')               // 会话列表加载失败 → 可见(不伪装空,P1-10)
  const [run, setRun] = useState({})                       // id -> {running, unseen}
  const [activeId, setActiveId] = useState(null)
  const [creating, setCreating] = useState(false)
  const [catalog, setCatalog] = useState({
    builtin_tools: [], permission_modes: [], hook_events: [], hook_actions: [], setting_sources_modes: [],
  })
  const [templates, setTemplates] = useState([])
  const [commands, setCommands] = useState([])
  const [providers, setProviders] = useState([])   // 软件级提供商库(脱敏投影,全局共享)
  const [agentTemplates, setAgentTemplates] = useState([])   // 软件级 Agent 模板库(全量 spec 蓝图)
  const [cli, setCli] = useState('')
  const [authError, setAuthError] = useState(false)   // 任一 /api 撞 401 → 顶部明确鉴权横幅(替代静默吞)

  const openRef = useRef(open)
  openRef.current = open
  const activeIdRef = useRef(activeId)
  activeIdRef.current = activeId
  const openingRef = useRef(new Set())   // 防双击竞态重复挂载

  useEffect(() => {
    api.tools().then(setCatalog).catch(() => {})
    api.systemPrompts().then((d) => setTemplates(d.templates || [])).catch(() => {})
    api.commands().then((d) => setCommands(d.commands || [])).catch(() => {})
    api.providers().then((d) => setProviders(d.providers || [])).catch(() => {})
    api.agentTemplates().then((d) => setAgentTemplates(d.templates || [])).catch(() => {})
    api.health().then((d) => setCli(d.cli_path || '')).catch(() => {})
    // 刷新后停留在当前页:恢复上次路由(在项目里就回到那个项目, 而不是回主页)
    try {
      const saved = JSON.parse(localStorage.getItem('cliagent_route') || '{}')
      if (saved.view === 'project' && saved.cwd) openProject(saved.cwd)
    } catch { /* 无/损坏的路由 → 留主页 */ }
    const onUnload = () => {
      // 用 fetch(keepalive) 而非 sendBeacon:默认强制鉴权后必须带 X-Cliagent-Token,beacon 发不了自定义头(P0-1)。
      for (const s of openRef.current) {
        try {
          fetch('/api/session/close', {
            method: 'POST', keepalive: true,
            headers: { 'Content-Type': 'application/json', ...authHeaders() },
            body: JSON.stringify({ session_id: s.id }),
          })
        } catch {}
      }
    }
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [])

  // 路由持久化:view + 当前项目变化即存,供刷新后恢复
  useEffect(() => {
    try { localStorage.setItem('cliagent_route', JSON.stringify({ view, cwd: currentProject })) } catch {}
  }, [view, currentProject])

  // 401 监听:api.js 边界统一派发 → 顶部弹明确鉴权横幅(替代各处静默吞 401 / 误显"校验失败")
  useEffect(() => {
    const on = () => setAuthError(true)
    window.addEventListener('cliagent-auth-error', on)
    return () => window.removeEventListener('cliagent-auth-error', on)
  }, [])

  async function refreshSessions(cwd) {
    try {
      const d = await api.wsSessions(cwd)
      setSessions(d.sessions || [])
      setLoadErr('')
      return d
    } catch (e) {
      // 失败**不伪装成空项目**(否则误导用户新建、与已有会话冲突)→ 保留旧列表 + 显式报错(P1-10)
      setLoadErr('加载会话失败:' + String(e.message || e))
      return null
    }
  }

  // 进项目:拉会话列表;空 → 进新建;否则自动选激活的(或第一个)
  async function openProject(cwd) {
    setCurrentProject(cwd)
    setView('project')
    setCreating(false)
    setActiveId(null)
    const d = await refreshSessions(cwd)
    if (!d) return                       // 加载失败 → loadErr 显示, 不自动进新建/误判空
    const list = d.sessions || []
    if (list.length === 0) {
      setCreating(true)
      return
    }
    const act = list.find((s) => s.id === d.active_id) || list[0]
    selectSession(act, cwd)
  }

  function backHome() {
    setView('home') // 不关会话:后台继续(全局并发)
  }

  function onRunningChange(id, running) {
    setRun((prev) => {
      const was = prev[id]?.running
      let unseen = prev[id]?.unseen || false
      if (running) unseen = false
      else if (was && id !== activeIdRef.current) unseen = true
      return { ...prev, [id]: { running, unseen } }
    })
  }

  function markSeen(id) {
    setRun((prev) => ({ ...prev, [id]: { running: prev[id]?.running || false, unseen: false } }))
  }

  // 选会话:未挂载则拉回放挂载, 否则仅切 active。cwd = slot 所属项目(.pp/ 落点后必须携带)
  async function selectSession(slot, cwd) {
    setCreating(false)
    const id = slot.id
    if (openRef.current.find((s) => s.id === id)) {
      setActiveId(id)
      markSeen(id)
      api.wsActive(id, cwd).catch(() => {})
      return
    }
    if (openingRef.current.has(id)) return
    openingRef.current.add(id)
    try {
      // 不再拉 messages:对话 + slot 元信息由 ChatView.hydrate 一次取(单一水合,根治刷新分批跳)。
      // open 初值 messages=[],ChatView hydrating 期间显示加载;hydrate 成功回调 onHydrated 补 slot + open.messages。
      setOpen((o) => (o.some((s) => s.id === id) ? o : [...o, { id, cwd, messages: [] }]))
      setActiveId(id)
      markSeen(id)
      api.wsActive(id, cwd).catch(() => {})
    } finally {
      openingRef.current.delete(id)
    }
  }

  // hydrate 成功回调:补 slot(upsert,含 memory_title 等元信息)+ 同步 open.messages(单一信源)。
  // 必须同时更 open.messages:否则 jumpToSession 让 memory 从 undefined→真值时,ChatView 的
  // session.memory effect 会用 open 旧 messages([]) 重放,覆盖 hydrate 刚填的对话。
  function applyHydrate(id, slot, messages) {
    setSessions((ss) => (ss.some((x) => x.id === id) ? ss.map((x) => (x.id === id ? slot : x)) : [...ss, slot]))
    setOpen((o) => o.map((s) => (s.id === id ? { ...s, messages: messages || [] } : s)))
  }

  async function createSession(uiSpec, title) {
    const serverSpec = buildServerSpec({ ...uiSpec, cwd: currentProject })   // build 收口业务层(JSON 非法会抛 → 冒泡给 UI)
    const r = await api.wsCreate(currentProject, serverSpec, title)
    // 模板/配置里"继承的全局 MCP" → 建会话时导入项目 .mcp.json(按本项目路径替换占位)
    if (serverSpec.mcp_refs && serverSpec.mcp_refs.length) {
      await api.importMcp(currentProject, serverSpec.mcp_refs).catch(() => {})
    }
    const slot = r.session
    setSessions((s) => [...s, slot])
    setOpen((o) => [...o, { id: slot.id, cwd: r.cwd, messages: [] }])
    setActiveId(slot.id)
    markSeen(slot.id)
    api.wsActive(slot.id, currentProject).catch(() => {})
    setCreating(false)
    return r
  }

  // 分叉会话:继承父历史 + 参数,落到新会话(独立 transcript),并打开它
  async function forkSession(id) {
    const r = await api.wsFork(id, currentProject)
    const slot = r.session
    setSessions((s) => [...s, slot])
    setOpen((o) => [...o, { id: slot.id, cwd: r.cwd, messages: [] }])
    setActiveId(slot.id)
    markSeen(slot.id)
    api.wsActive(slot.id, currentProject).catch(() => {})
    return r
  }

  // 关页签(关活子进程, **保留**会话记录)
  function closeTab(id, cwd) {
    api.sessionClose(id, cwd).catch(() => {})
    setOpen((o) => o.filter((s) => s.id !== id))
    setRun((prev) => { const n = { ...prev }; delete n[id]; return n })
    if (activeIdRef.current === id) setActiveId(null)
  }

  // 删会话(从 workbench 移除, transcript 不动)。失败**不乐观移除**(冒泡给 UI 报错,P1-10)
  async function deleteSession(id, cwd) {
    await api.wsDelete(id, cwd)                 // 抛错则不往下走, 列表不动
    setOpen((o) => o.filter((s) => s.id !== id))
    setSessions((s) => s.filter((x) => x.id !== id))
    setRun((prev) => { const n = { ...prev }; delete n[id]; return n })
    if (activeIdRef.current === id) setActiveId(null)
  }

  // /resume 绑记忆后:memory 唯一住 sessions[](open 只更运行态 messages,P1-9)
  function applyMemory(id, slot, messages) {
    setSessions((ss) => ss.map((s) => (s.id === id ? slot : s)))
    setOpen((o) => o.map((s) => (s.id === id ? { ...s, messages: messages || [] } : s)))
  }

  // ⚙ 改配置后:spec 唯一住 sessions[](open 不存 spec,P1-9)
  function applySpec(id, slot) {
    setSessions((ss) => ss.map((s) => (s.id === id ? slot : s)))
  }

  // 应用会话配置(✎ 编辑面板):收 UI 草稿 → build → 写 SoT(重建会话, 历史保留)→ 同步投影。
  // 业务层装配:UI 只把草稿一行交进来, 序列化 / IO / 投影更新全在此。
  async function applySessionConfig(id, cwd, uiSpec, title) {
    const serverSpec = buildServerSpec({ ...uiSpec, cwd })   // JSON 非法会抛 → 冒泡给 UI 显示
    const body = { spec: serverSpec }
    if (title && title.trim()) body.title = title.trim()     // 标题非空才更新(空=保留原, 与内联快切一致)
    const r = await api.wsPatch(id, cwd, body)
    applySpec(id, r.session)
    return r
  }

  // 提供商库 CRUD(经后端关口),成功后刷新只读投影。id 为空=新建。
  function refreshProviders() {
    return api.providers().then((d) => setProviders(d.providers || []))
  }
  async function saveProvider(id, body) {
    if (id) await api.updateProvider(id, body)
    else await api.createProvider(body)
    await refreshProviders()
  }
  async function deleteProvider(id) {
    await api.deleteProvider(id)
    await refreshProviders()
  }

  // Agent 模板库 CRUD(经后端关口),成功后刷新只读投影。
  function refreshAgentTemplates() {
    return api.agentTemplates().then((d) => setAgentTemplates(d.templates || []))
  }
  async function saveAgentTemplate(name, uiSpec) {
    await api.saveAgentTemplate(name, buildServerSpec({ ...uiSpec, cwd: '' }))   // 模板=蓝图, 不绑 cwd;build 收口业务层
    await refreshAgentTemplates()
  }
  async function deleteAgentTemplate(name) {
    await api.deleteAgentTemplate(name)
    await refreshAgentTemplates()
  }

  // 每项目呼吸灯状态(聚合该项目已挂载会话的运行态):有在途→running(黄呼吸), 有未读结束→unseen(绿), 否则无
  const projectStatus = {}
  for (const s of open) {
    const r = run[s.id]
    if (!r) continue
    if (r.running) projectStatus[s.cwd] = 'running'
    else if (r.unseen && projectStatus[s.cwd] !== 'running') projectStatus[s.cwd] = 'unseen'
  }

  // 运行终端列表(跨项目):已挂载会话里 running 或 unseen 的(一会话=一终端)
  const runningList = open
    .map((s) => ({
      id: s.id, cwd: s.cwd,
      running: !!run[s.id]?.running, unseen: !!run[s.id]?.unseen,
      title: (sessions.find((x) => x.id === s.id)?.title) || baseName(s.cwd),
      projectName: baseName(s.cwd),
    }))
    .filter((it) => it.running || it.unseen)

  // 跨项目跳到某会话:切项目 + 选中它(它在 open 里, selectSession 直接置 active)
  function jumpToSession(cwd, id) {
    setCreating(false)
    if (currentProject !== cwd) { setCurrentProject(cwd); refreshSessions(cwd) }
    setView('project')
    selectSession({ id }, cwd)
  }
  function stopSession(id, cwd) { api.sessionInterrupt(id, cwd).catch(() => {}) }

  return (
    <div className="app-root">
      {authError && (
        <div className="auth-bar">
          ⚠ 鉴权失败(401):请用桌面快捷方式「cliAgent 工作台」打开,或在地址栏加 <code>?token=&lt;令牌&gt;</code>(令牌见 <code>data\.devtoken</code>)。
          <button className="auth-bar-x" onClick={() => setAuthError(false)} title="关闭">×</button>
        </div>
      )}
      {view === 'home' && (
        <Home
          onOpenProject={openProject}
          cli={cli}
          projectStatus={projectStatus}
          runningList={runningList}
          onJumpSession={jumpToSession}
          onStopSession={stopSession}
          providers={providers}
          onSaveProvider={saveProvider}
          onDeleteProvider={deleteProvider}
          catalog={catalog}
          systemPrompts={templates}
          agentTemplates={agentTemplates}
          onSaveAgentTemplate={saveAgentTemplate}
          onDeleteAgentTemplate={deleteAgentTemplate}
        />
      )}
      <ProjectView
        hidden={view !== 'project'}
        cwd={currentProject}
        sessions={sessions}
        loadErr={loadErr}
        open={open}
        run={run}
        activeId={activeId}
        creating={creating}
        catalog={catalog}
        templates={templates}
        commands={commands}
        providers={providers}
        onSaveProvider={saveProvider}
        onDeleteProvider={deleteProvider}
        agentTemplates={agentTemplates}
        onSaveAgentTemplate={saveAgentTemplate}
        onDeleteAgentTemplate={deleteAgentTemplate}
        runningList={runningList}
        onJumpSession={jumpToSession}
        onStopSession={stopSession}
        onBack={backHome}
        onSwitchProject={openProject}
        onSelect={selectSession}
        onStartCreate={() => { setActiveId(null); setCreating(true) }}
        onCancelCreate={() => setCreating(false)}
        onCreate={createSession}
        onFork={forkSession}
        onCloseTab={closeTab}
        onDelete={deleteSession}
        onApplyMemory={applyMemory}
        onApplySpec={applySpec}
        onHydrated={applyHydrate}
        onApplySessionConfig={applySessionConfig}
        onRunningChange={onRunningChange}
      />
    </div>
  )
}
