import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import ProviderPanel from './ProviderPanel.jsx'
import TemplatePanel from './TemplatePanel.jsx'
import SkillPanel from './SkillPanel.jsx'
import McpPanel from './McpPanel.jsx'
import RunningBar from './RunningBar.jsx'
import DirBrowser from './DirBrowser.jsx'
import { extractDroppedPath } from './dropPath.js'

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
function baseName(d) {
  if (!d) return '(未命名)'
  const parts = d.replace(/[\\/]+$/, '').split(/[\\/]/)
  return parts[parts.length - 1] || d
}

// 主页 = 最近项目(工作目录)列表 + 打开/新建目录 + 全局设置(提供商库 / Agent 模板库)。
export default function Home({ onOpenProject, cli, projectStatus = {}, runningList = [], onJumpSession, onStopSession, providers = [], onSaveProvider, onDeleteProvider, catalog = {}, systemPrompts = [], agentTemplates = [], onSaveAgentTemplate, onDeleteAgentTemplate }) {
  const [projects, setProjects] = useState([])
  const [dirs, setDirs] = useState([])
  const [path, setPath] = useState('')
  const [valid, setValid] = useState(null)
  const [err, setErr] = useState('')
  const [globalPanel, setGlobalPanel] = useState('')   // '' | 'providers' | 'templates' | 'skills' | 'mcp'(全部居中悬浮窗)
  const [showNew, setShowNew] = useState(false)        // 新建项目弹窗
  const [dragging, setDragging] = useState(false)      // 拖拽目录到主页高亮
  const [showBrowse, setShowBrowse] = useState(false)  // 应用内目录浏览器(选项目目录)
  const [armedCwd, setArmedCwd] = useState('')         // 待二次确认删除的项目(两次点击起效)
  const latestPath = useRef('')
  const disarmRef = useRef(null)

  // 删除项目:第一次点击"武装"(显示确认), 3s 内第二次点击才真删(物理删除对话历史, 不可逆)
  function armDelete(cwd) {
    setArmedCwd(cwd)
    clearTimeout(disarmRef.current)
    disarmRef.current = setTimeout(() => setArmedCwd(''), 3000)
  }
  async function doDelete(cwd) {
    clearTimeout(disarmRef.current)
    setArmedCwd('')
    setErr('')
    try {
      const r = await api.deleteProject(cwd)
      await loadProjects()   // 以后端真列表为准,不乐观删 → 根治"刷新恢复"
      if (r && r.lingered) setErr('该项目历史部分文件被占用未删净(可能正在该项目里有活动会话),已尽力删除')
    } catch (e) {
      setErr('删除失败:' + String(e.message || e))
    }
  }

  function loadProjects() {
    return api.projects(40).then((d) => setProjects(d.projects || [])).catch(() => {})
  }
  useEffect(() => {
    loadProjects()
    api.workspaceRecent().then((d) => setDirs(d.dirs || [])).catch(() => {})
  }, [])

  useEffect(() => {
    const p = path.trim()
    latestPath.current = p
    if (!p) {
      setValid(null)
      return
    }
    const id = setTimeout(() => {
      api.validateDir(p)
        .then((r) => { if (latestPath.current === p) setValid(r) })
        .catch((e) => { if (latestPath.current === p) setValid({ ok: false, error: e && e.status === 401 ? '鉴权失败:请用桌面快捷方式打开' : '校验失败' }) })
    }, 350)
    return () => clearTimeout(id)
  }, [path])

  function openNew() {
    setErr('')
    const p = path.trim()
    if (!p) { setErr('请填写目录'); return }
    if (valid && !valid.ok) { setErr(valid.error || '目录无效'); return }
    onOpenProject(valid?.abspath || p)
  }

  // 校验路径后直接打开/创建项目(openProject 按路径幂等:已有则打开, 新路径进新建 Agent)
  async function openPath(p) {
    if (!p) return
    setErr('')
    try {
      const r = await api.validateDir(p)
      if (r.ok) { onOpenProject(r.abspath || p); return }
      setShowNew(true); setPath(p); setErr('目录无效:' + (r.error || p))
    } catch {
      setShowNew(true); setPath(p); setErr('校验失败,请确认路径')
    }
  }
  // 应用内目录浏览器选中 → 回填路径(现有 validateDir effect 自动校验)
  function onBrowsePick(p) { setShowBrowse(false); if (p) { setErr(''); setPath(p) } }
  // 拖拽目录到主页:尽力取绝对路径 → 直接打开;取不到(浏览器限制)→ 开弹窗提示用选择器
  function onHomeDrop(e) {
    e.preventDefault(); setDragging(false)
    const p = extractDroppedPath(e.dataTransfer)
    if (p) openPath(p)
    else { setShowNew(true); setErr('拖拽没拿到路径(浏览器安全限制)。请点「📁 选择目录」或直接输入。') }
  }
  function onHomeDragOver(e) {
    if (e.dataTransfer && Array.from(e.dataTransfer.types || []).some((t) => t === 'Files' || t.startsWith('text/'))) {
      e.preventDefault(); setDragging(true)
    }
  }

  return (
    <div className="home" onDragOver={onHomeDragOver} onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false) }} onDrop={onHomeDrop}>
      {dragging && <div className="home-drop-overlay">松开以打开 / 创建项目(拖入的目录)</div>}
      <header className="topbar">
        <div className="brand">cliagent · 工作台</div>
        <div className="meta">
          <RunningBar items={runningList} onJump={onJumpSession} onStop={onStopSession} />
          <nav className="menubar">
            <button className="menu-item" onClick={() => setGlobalPanel('providers')} title="全局提供商库(URL/KEY/模型,KEY 脱敏不入仓)">🔌 提供商库</button>
            <button className="menu-item" onClick={() => setGlobalPanel('templates')} title="全局 Agent 模板库(全量 spec 蓝图)">📋 Agent 模板</button>
            <button className="menu-item" onClick={() => setGlobalPanel('skills')} title="全局技能(~/.claude/skills)">🛠 技能</button>
            <button className="menu-item" onClick={() => setGlobalPanel('mcp')} title="全局 MCP(~/.claude.json)">🔗 MCP</button>
          </nav>
          <span className="cli" title={cli}>{cli ? 'harness: ' + cli.split('\\').pop() : '...'}</span>
        </div>
      </header>

      {globalPanel === 'providers' && (
        <ProviderPanel providers={providers} onSave={onSaveProvider} onDelete={onDeleteProvider} onReferences={(id) => api.providerReferences(id)} onClose={() => setGlobalPanel('')} />
      )}
      {globalPanel === 'templates' && (
        <TemplatePanel templates={agentTemplates} catalog={catalog} systemPrompts={systemPrompts} providers={providers}
          onSave={onSaveAgentTemplate} onDelete={onDeleteAgentTemplate} onClose={() => setGlobalPanel('')} />
      )}
      {globalPanel === 'skills' && <SkillPanel onClose={() => setGlobalPanel('')} />}{/* 无 cwd = 仅全局 */}
      {globalPanel === 'mcp' && <McpPanel onClose={() => setGlobalPanel('')} />}

      {err && <div className="banner err">⚠ {err}</div>}

      <div className="home-main">
        <h3 className="sec-title">项目</h3>
        <div className="projgrid">
          <div className="projcard new" onClick={() => { setErr(''); setShowNew(true) }} title="新建 / 打开项目(拖入目录 / 选择目录 / 输入路径)">
            <div className="plus">＋</div>
          </div>
          {projects.map((p) => {
            const armed = armedCwd === p.cwd
            const st = projectStatus[p.cwd]   // 'running'(黄呼吸) | 'unseen'(绿) | undefined(无灯)
            const dotCls = st === 'running' ? 'dot-yellow breathe' : st === 'unseen' ? 'dot-green' : ''
            return (
              <div className="projcard" key={p.cwd} onClick={() => onOpenProject(p.cwd)} title={p.cwd}>
                <button
                  className={'card-del' + (armed ? ' armed' : '')}
                  title={armed ? '再点一次 = 物理删除该项目对话历史(不可逆)' : '删除项目(物理删除对话历史)'}
                  onClick={(e) => { e.stopPropagation(); armed ? doDelete(p.cwd) : armDelete(p.cwd) }}
                >{armed ? '确认删除' : '×'}</button>
                <div className="card-head">
                  {dotCls && <span className={'dot ' + dotCls} title={st === 'running' ? '对话进行中' : '有未查看的新回复'} />}
                  <span className="card-name">📁 {baseName(p.cwd)}</span>
                </div>
                <div className="card-path" title={p.cwd}>{p.cwd}</div>
                <div className="card-sub">{p.sessions} 会话 · 最近 {timeAgo(p.last_modified)}{p.recent_title ? ' · ' + p.recent_title : ''}</div>
              </div>
            )
          })}
        </div>
      </div>

      {showNew && (
        <div className="modal-backdrop">{/* 设置类:点空白不关(防丢已输入路径), 只「取消」关 */}
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <strong>新建 / 打开项目 <span className="sub">Agent 在该目录内执行</span></strong>
              <button className="ghost" onClick={() => setShowNew(false)}>取消</button>
            </div>
            <div className="modal-form"
              onDragOver={(e) => { e.preventDefault() }}
              onDrop={(e) => { e.preventDefault(); const p = extractDroppedPath(e.dataTransfer); if (p) setPath(p); else setErr('拖拽没拿到路径,请点「选择目录」或输入'); }}>
              <div className="dirpick-row">
                <input className="inp" list="recent-dirs" autoFocus value={path}
                  onChange={(e) => setPath(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') openNew() }}
                  placeholder="拖入目录 / 选择目录 / 输入绝对路径(如 D:/work/myproject)" />
                <button className="ghost" type="button" onClick={() => setShowBrowse(true)} title="在浏览器内挑选文件夹(跨平台可靠)">📁 选择目录</button>
              </div>
              <datalist id="recent-dirs">{dirs.map((d) => <option key={d} value={d} />)}</datalist>
              {valid && (
                <div className={'valid ' + (valid.ok ? 'ok' : 'bad')}>
                  {valid.ok ? '✓ ' + valid.abspath : '✗ ' + (valid.error || '无效')}
                </div>
              )}
              {err && <div className="banner err" style={{ margin: '8px 0 0' }}>⚠ {err}</div>}
            </div>
            <div className="modal-foot">
              <button className="send" onClick={openNew} disabled={!path.trim() || (valid && !valid.ok)}>打开 / 创建</button>
            </div>
          </div>
        </div>
      )}

      {showBrowse && (
        <DirBrowser start={path.trim()} onPick={onBrowsePick} onClose={() => setShowBrowse(false)} />
      )}
    </div>
  )
}
