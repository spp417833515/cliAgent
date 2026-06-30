import { useEffect, useState } from 'react'
import { api } from './api.js'
import { defaultUiSpec, serverSpecToUi } from './spec.js'
import AgentConfigPanel from './AgentConfigPanel.jsx'
import ChatView from './ChatView.jsx'
import SkillPanel from './SkillPanel.jsx'
import McpPanel from './McpPanel.jsx'
import FilesPanel from './FilesPanel.jsx'
import RunningBar from './RunningBar.jsx'

function timeAgo(ms) {
  if (!ms) return ''
  const s = Math.floor((Date.now() - ms) / 1000)
  if (s < 60) return '刚刚'
  if (s < 3600) return Math.floor(s / 60) + ' 分钟前'
  if (s < 86400) return Math.floor(s / 3600) + ' 小时前'
  return Math.floor(s / 86400) + ' 天前'
}
function shortDir(d) {
  if (!d) return '?'
  const parts = d.replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts.length <= 2 ? d : '…/' + parts.slice(-2).join('/')
}
// 目录末段名(决策#4:顶栏快切只名,无路径)
function baseName(d) {
  if (!d) return '(未命名)'
  const parts = d.replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts[parts.length - 1] || d
}

// 项目壳:topbar + 左侧【会话】列表(workbench)+ 常驻 ChatView 宿主 + /resume 记忆选择器。
// 会话列表来自 App(workbench SoT);transcript 文件只在 /resume 弹窗里出现(给某会话挑记忆)。
export default function ProjectView({
  hidden, cwd, sessions, loadErr, open, run, activeId, creating, catalog, templates, commands,
  providers, onSaveProvider, onDeleteProvider,
  agentTemplates = [], onSaveAgentTemplate, onDeleteAgentTemplate,
  runningList = [], onJumpSession, onStopSession,
  onBack, onSwitchProject, onSelect, onStartCreate, onCancelCreate, onCreate, onFork, onCloseTab, onDelete, onApplyMemory, onApplySpec, onHydrated, onApplySessionConfig, onRunningChange,
}) {
  const [spec, setSpec] = useState(defaultUiSpec)
  const [title, setTitle] = useState('')
  const [showResume, setShowResume] = useState(false)
  const [showProjects, setShowProjects] = useState(false)   // 顶栏项目名下拉(快切,C-5)
  const [projects, setProjects] = useState([])              // 最近项目列表(/api/projects)
  const [topPanel, setTopPanel] = useState('')              // '' | 'skills' | 'mcp'(顶栏管理器抽屉)
  const [recent, setRecent] = useState([])     // 该项目的 transcript 列表(记忆选择器源)
  const [search, setSearch] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [tpl, setTpl] = useState('')           // 新建会话时选中的 Agent 模板名
  // ✎ 会话配置编辑(session 模式统一面板):cfgId = 正在编辑配置的会话 id(null=未开)
  const [cfgId, setCfgId] = useState(null)
  const [cfgSpec, setCfgSpec] = useState(defaultUiSpec)
  const [cfgTitle, setCfgTitle] = useState('')
  const [cfgBusy, setCfgBusy] = useState(false)
  const [cfgErr, setCfgErr] = useState('')

  useEffect(() => {
    if (cwd) loadRecent()
    setShowResume(false)
  }, [cwd])

  useEffect(() => {
    api.systemPrompt('编码与协作公约').then((d) => setSpec((s) => ({ ...s, system_prompt: d.text }))).catch(() => {})
  }, [])

  function loadRecent() {
    api.recent(cwd, 100).then((d) => setRecent(d.tasks || [])).catch(() => {})
  }

  // 顶栏项目名 → 拉最近项目清单(只名,无路径)→ 点选秒切(C-5,经 App.openProject 单一切换路径)
  function toggleProjects() {
    const next = !showProjects
    setShowProjects(next)
    if (next) api.projects(50).then((d) => setProjects(d.projects || [])).catch(() => {})
  }
  function pickProject(p) {
    setShowProjects(false)
    if (p.cwd !== cwd) onSwitchProject(p.cwd)   // /api/projects 项含 cwd(非 path)
  }

  // slotById:open(运行态)与 sessions(spec/memory 唯一源)按 id 合并给 ChatView(P1-9 单一源)
  const slotById = {}
  for (const s of sessions) slotById[s.id] = s
  // 互斥占用由**后端**算(recent[].occupied_by,P1-5);当前会话的记忆从 sessions 取
  const activeMemory = (slotById[activeId] || {}).memory

  function lightClass(id) {
    const r = run[id]
    if (!r) return ''
    if (r.running) return 'dot-yellow breathe'
    if (r.unseen && id !== activeId) return 'dot-green'
    return ''
  }

  const isOpen = (id) => open.some((s) => s.id === id)

  async function doCreate() {
    setErr('')
    setBusy(true)
    try {
      await onCreate(spec, title.trim() || null)   // 传 UI 草稿;build 在 App 业务层(JSON 错会抛到这里)
      setTitle('')
    } catch (e) {
      setErr(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  // 选用 Agent 模板 = 把模板全量 spec 拷进表单(copy 脱钩:可编辑、不与模板联动)
  function useTemplate(name) {
    setTpl(name)
    if (!name) return
    const t = agentTemplates.find((x) => x.name === name)
    if (t && t.spec) setSpec(serverSpecToUi(t.spec))
  }
  // 存为 Agent 模板(全量 spec 蓝图,name 为键 upsert)
  async function saveAsTemplate() {
    const name = (window.prompt('保存为 Agent 模板,输入名称:', tpl || '') || '').trim()
    if (!name) return
    setErr('')
    try {
      await onSaveAgentTemplate(name, spec)   // 传 UI 草稿;build 在 App 业务层
      setTpl(name)
    } catch (e) {
      setErr('保存模板失败:' + String(e.message || e))
    }
  }
  async function deleteTemplate() {
    if (!tpl) return
    if (!window.confirm(`删除 Agent 模板「${tpl}」?(已建会话不受影响)`)) return
    setErr('')
    try {
      await onDeleteAgentTemplate(tpl)
      setTpl('')
    } catch (e) {
      setErr('删除模板失败:' + String(e.message || e))
    }
  }

  // ✎ 打开某会话的配置编辑(session 模式统一面板):预填该会话已持久化的 spec + 标题
  function openSessionConfig(s) {
    if (!s) return
    setCfgErr('')
    setCfgId(s.id)
    setCfgSpec(serverSpecToUi(s.spec || {}))
    setCfgTitle(s.title || '')
  }
  // 应用会话配置:UI 草稿一行交给业务层(build / wsPatch / 重建 / 投影都在 App)
  async function applyCfg() {
    if (!cfgId) return
    setCfgBusy(true); setCfgErr('')
    try {
      await onApplySessionConfig(cfgId, cwd, cfgSpec, cfgTitle)
      setCfgId(null)
    } catch (e) {
      setCfgErr(String(e.message || e))
    } finally {
      setCfgBusy(false)
    }
  }

  // /resume:把目标记忆绑给当前会话(占用的禁用;选空闲 → 切换 + 回放)
  async function bindMemory(memory) {
    if (!activeId) return
    setErr('')
    try {
      const r = await api.wsSetMemory(activeId, cwd, memory)
      onApplyMemory(activeId, r.session, r.messages || [])
      setShowResume(false)
      loadRecent()
    } catch (e) {
      setErr(String(e.message || e))
    }
  }

  // C1:重命名 / 打标签某段记忆(transcript 元数据,不动对话内容)。用原生 prompt(与 saveAsTemplate 同惯例,零新 UI)。
  async function renameTx(t) {
    const title = (window.prompt('重命名这段记忆:', t.title || '') || '').trim()
    if (!title || title === t.title) return
    setErr('')
    try { await api.renameTranscript(t.session_id, cwd, title); loadRecent() }
    catch (e) { setErr('重命名失败:' + String(e.message || e)) }
  }
  async function tagTx(t) {
    const tag = window.prompt('设置标签(留空清除):', t.tag || '')
    if (tag === null) return   // 点了取消
    setErr('')
    try { await api.tagTranscript(t.session_id, cwd, tag.trim() || null); loadRecent() }
    catch (e) { setErr('设置标签失败:' + String(e.message || e)) }
  }

  function newBlankMemory() {
    // 把当前会话切到一段全新空白记忆(= 在本会话里开新对话)
    const id = (window.crypto && window.crypto.randomUUID) ? window.crypto.randomUUID() : ('' + Date.now() + Math.floor(Math.random() * 1e9))
    bindMemory(id)
  }

  // /new、/clear:指定会话切到全新空白记忆 = 真·开新对话(同一会话、配置不变、清空上下文)
  async function newBlankMemoryFor(id) {
    setErr('')
    const mem = (window.crypto && window.crypto.randomUUID) ? window.crypto.randomUUID() : ('' + Date.now() + Math.floor(Math.random() * 1e9))
    try {
      const r = await api.wsSetMemory(id, cwd, mem)
      onApplyMemory(id, r.session, r.messages || [])
      loadRecent()
    } catch (e) {
      setErr('开新对话失败:' + String(e.message || e))
    }
  }

  // 分叉会话:从该会话拉出一条独立分支(继承历史 + 参数)
  async function doFork(id) {
    setErr('')
    try {
      await onFork(id)
    } catch (e) {
      setErr('分叉失败:' + String(e.message || e))
    }
  }

  // 删会话:二次确认 + 失败可见(不乐观移除,P1-10)
  async function doDelete(id) {
    setErr('')
    if (!window.confirm('删除这个会话?(对话历史 transcript 保留,可日后用 /resume 找回)')) return
    try {
      await onDelete(id, cwd)
    } catch (e) {
      setErr('删除失败:' + String(e.message || e))
    }
  }

  const filteredRecent = search.trim()
    ? recent.filter((t) => (t.title || '').toLowerCase().includes(search.toLowerCase()))
    : recent

  return (
    <div className="project" style={{ display: hidden ? 'none' : 'flex' }}>
      <header className="topbar">
        <div className="left">
          <button className="ghost" onClick={onBack}>← 项目</button>
          <div className="brand-wrap">
            <button className="brand brand-btn" onClick={toggleProjects} title={cwd}>
              <span className="brand-name">📁 {baseName(cwd)} <span className="pill-caret">⌄</span></span>
              <span className="brand-path">{cwd}</span>
            </button>
            {showProjects && (
              <>
                <div className="proj-backdrop" onClick={() => setShowProjects(false)} />
                <div className="proj-menu">
                  {projects.length === 0 && <div className="proj-empty sub">没有其他项目</div>}
                  {projects.map((p) => (
                    <button className={'proj-item' + (p.cwd === cwd ? ' current' : '')} key={p.cwd} onClick={() => pickProject(p)} title={p.cwd}>
                      📁 {baseName(p.cwd)}{p.cwd === cwd ? '  ✓' : ''}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
        <div className="meta">
          <RunningBar items={runningList} onJump={onJumpSession} onStop={onStopSession} />
          <nav className="menubar">
            <button className="menu-item" onClick={() => setTopPanel('files')} title="项目文件树 + 真磁盘 diff(git 改动)">📁 文件</button>
            <button className="menu-item" onClick={() => setTopPanel('skills')} title="技能管理(全局 + 项目)">🛠 技能</button>
            <button className="menu-item" onClick={() => setTopPanel('mcp')} title="MCP 管理(全局 + 项目)">🔗 MCP</button>
            <button className="menu-item" onClick={() => { setSearch(''); setShowResume(true) }} disabled={!activeId} title={activeId ? '切换当前会话的记忆(= /resume)' : '先选一个会话'}>
              ⇄ 切换记忆 <span className="kbd">/resume</span>
            </button>
          </nav>
          <span className="cli" title={cwd}>{cwd}</span>
        </div>
      </header>

      {topPanel === 'files' && <FilesPanel cwd={cwd} onClose={() => setTopPanel('')} />}
      {topPanel === 'skills' && <SkillPanel cwd={cwd} onClose={() => setTopPanel('')} />}
      {topPanel === 'mcp' && <McpPanel cwd={cwd} onClose={() => setTopPanel('')} />}

      {(err || loadErr) && <div className="banner err">⚠ {err || loadErr}</div>}

      <div className="project-body">
        <aside className="sessions-pane">
          <div className="s-list-head">
            <span className="sub">会话</span>
            <button className="add-icon" onClick={onStartCreate} title="新建 Agent">＋</button>
          </div>
          <div className="session-list">
            {sessions.length === 0 && <p className="sub empty-s">还没有会话,点「＋ 新建会话」。</p>}
            {sessions.map((s) => {
              const memTitle = s.memory_title
              return (
                <div className={'session-row ' + (activeId === s.id ? 'active' : '')} key={s.id}>
                  <button className={'s-main' + (activeId === s.id ? ' active' : '')} onClick={() => onSelect(s, cwd)} title={s.id}>
                    <span className={'dot ' + lightClass(s.id)} />
                    <span className="s-body">
                      <span className="s-title">{s.title || '(未命名)'}</span>
                      <span className="s-meta">
                        {memTitle ? '🧠 ' + memTitle : '🧠 空白记忆'}{isOpen(s.id) ? ' · 已打开' : ''}
                      </span>
                    </span>
                  </button>
                  <button className="s-cfg" title="编辑该 Agent 配置(系统提示 / 权限 / 工具 / MCP)" onClick={() => openSessionConfig(s)}>✎</button>
                  <button className="s-fork" title="分叉:从这个会话拉出独立分支(继承历史与参数)" onClick={() => doFork(s.id)}>⑂</button>
                  <button className="s-close" title="删除会话(transcript 保留)" onClick={() => doDelete(s.id)}>×</button>
                </div>
              )
            })}
          </div>
        </aside>

        <main className="chat-pane">
          {open.map((s) => (
            <ChatView
              key={s.id}
              session={{ ...s, ...(slotById[s.id] || {}) }}
              active={!creating && s.id === activeId}
              onRunningChange={onRunningChange}
              onResume={() => { setSearch(''); setShowResume(true) }}
              onNewMemory={() => newBlankMemoryFor(s.id)}
              onOpenConfig={() => openSessionConfig(slotById[s.id] || s)}
              onApplySpec={onApplySpec}
              onHydrated={onHydrated}
              onCloseTab={onCloseTab}
              catalog={catalog}
              commands={commands}
              providers={providers}
              onSaveProvider={onSaveProvider}
              onDeleteProvider={onDeleteProvider}
            />
          ))}
          {!creating && !activeId && <div className="empty"><p>选择左侧会话,或「＋ 新建 Agent」。</p></div>}
        </main>
      </div>

      {creating && (
        <AgentConfigPanel
          title={<>新建 Agent <span className="sub">· {baseName(cwd)}</span></>}
          spec={spec} setSpec={setSpec}
          templates={templates} catalog={catalog} providers={providers}
          error={err}
          header={
            <>
              <label className="fld">
                <span>Agent 模板 <span className="sub">选用=自动填充全部参数(可改);不选=系统默认补全</span></span>
                <div className="tpl-row">
                  <select className="inp" value={tpl} onChange={(e) => useTemplate(e.target.value)}>
                    <option value="">(不用模板 / 默认补全)</option>
                    {agentTemplates.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
                  </select>
                  <button className="ghost" type="button" onClick={saveAsTemplate}>存为模板</button>
                  {tpl && <button className="ghost danger" type="button" onClick={deleteTemplate}>删模板</button>}
                </div>
              </label>
              <label className="fld">
                <span>Agent 标题(可空)</span>
                <input className="inp" placeholder="例如:调试后端" value={title} onChange={(e) => setTitle(e.target.value)} />
              </label>
            </>
          }
          footer={<button className="send" onClick={doCreate} disabled={busy}>{busy ? '创建中…' : '创建 Agent(空白记忆)'}</button>}
          onClose={onCancelCreate}
        />
      )}

      {cfgId && (() => {
        const s = sessions.find((x) => x.id === cfgId)
        return (
          <AgentConfigPanel
            title={<>编辑 Agent 配置 <span className="sub">· 应用 = 用新配置重建会话(历史保留)</span></>}
            spec={cfgSpec} setSpec={setCfgSpec}
            templates={templates} catalog={catalog} providers={providers}
            error={cfgErr}
            header={
              <div className="fld-row">
                <label className="fld">
                  <span>Agent 标题</span>
                  <input className="inp" value={cfgTitle} onChange={(e) => setCfgTitle(e.target.value)} placeholder="(未命名)" />
                </label>
                <label className="fld">
                  <span>工作目录 <span className="sub">创建期定型, 不可改</span></span>
                  <div className="cwd-ro" title={cwd}>{cwd || '(进程默认目录)'}</div>
                </label>
              </div>
            }
            footer={<button className="send" onClick={applyCfg} disabled={cfgBusy}>{cfgBusy ? '应用中…' : '应用并重建'}</button>}
            onClose={() => setCfgId(null)}
          />
        )
      })()}

      {showResume && (
        <div className="modal-backdrop" onClick={() => setShowResume(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <strong>切换记忆 <span className="sub">/resume · 当前会话</span></strong>
              <button className="ghost" onClick={() => setShowResume(false)}>取消</button>
            </div>
            <p className="modal-hint sub">给当前会话挑一段记忆(点一行即选中)。<b>🔒 已被别的会话占用</b>的不可选(避免写坏);选空闲的即切换并回放历史。点空白处或「取消」关闭。</p>
            <button className="new-memory" onClick={newBlankMemory}>＋ 切到新空白记忆(本会话开新对话)</button>
            <input className="inp modal-search" autoFocus placeholder="搜索记忆标题…" value={search} onChange={(e) => setSearch(e.target.value)} />
            <div className="modal-list">
              {filteredRecent.length === 0 && <p className="sub">该项目还没有历史记忆</p>}
              {filteredRecent.map((t) => {
                const isCurrent = t.session_id === activeMemory          // 当前会话的记忆
                const occupiedByOther = !!t.occupied_by && !isCurrent    // 后端算的占用(P1-5)
                return (
                  <div
                    className={'session-row modal-row-wrap' + (occupiedByOther ? ' occupied' : '') + (isCurrent ? ' active' : '')}
                    key={t.session_id}
                  >
                    <button
                      className="s-main"
                      disabled={occupiedByOther}
                      onClick={() => !occupiedByOther && bindMemory(t.session_id)}
                      title={t.session_id}
                    >
                      <span className={'dot ' + (occupiedByOther ? '' : 'dot-green')} />
                      <span className="s-body">
                        <span className="s-title">{t.title || '(未命名)'}{t.tag ? ' · 🏷 ' + t.tag : ''}</span>
                        <span className="s-meta">
                          {isCurrent ? '当前记忆' : occupiedByOther ? '被「' + t.occupied_by + '」占用' : (t.last_modified ? timeAgo(t.last_modified) : '空闲')}
                        </span>
                      </span>
                    </button>
                    <button className="s-cfg" title="重命名这段记忆" onClick={() => renameTx(t)}>✎</button>
                    <button className="s-cfg" title="标签(留空清除)" onClick={() => tagTx(t)}>🏷</button>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
