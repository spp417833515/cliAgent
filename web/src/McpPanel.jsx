import { useEffect, useState } from 'react'
import { api } from './api.js'

// MCP 管理器:TAB 切「全局(~/.claude.json) / 项目内(<cwd>/.mcp.json)」(系统默认固定路径)。
// 架构:全局 = 我们负责"确保可靠"的源(检测=真试跑 server;配置可用 ${projectDir} 占位)。
//       项目内 = 从全局"继承"(导入时按本项目实路径替换占位);Agent 运行时 CLI 自动加载项目 .mcp.json。
export default function McpPanel({ cwd, onClose }) {
  const [data, setData] = useState({ global: {}, project: {} })
  const [tab, setTab] = useState('global')          // 'global' | 'project'(= 安装/列表 scope)
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const [ok, setOk] = useState('')
  const [health, setHealth] = useState({})          // name -> {ok, detail, checking}
  const [picks, setPicks] = useState({})            // 导入勾选:global name -> true

  function load() { api.mcp(cwd).then(setData).catch((e) => setErr(String(e.message || e))) }
  useEffect(load, [cwd])

  async function install() {
    setErr(''); setOk('')
    let config
    try { config = JSON.parse(text) } catch (e) { setErr('JSON 解析失败:' + String(e.message || e)); return }
    try {
      const r = await api.installMcp(tab, cwd, config)
      setOk('已添加到' + (tab === 'global' ? '全局' : '项目') + ':' + (r.added || []).join(', ')); setText(''); load()
    } catch (e) { setErr(String(e.message || e)) }
  }
  async function remove(scope, name) {
    if (!window.confirm(`删除${scope === 'global' ? '全局' : '项目'} MCP「${name}」?`)) return
    setErr('')
    try { await api.deleteMcp(scope, name, cwd); load() } catch (e) { setErr(String(e.message || e)) }
  }
  async function checkHealth(scope, name) {
    setHealth((h) => ({ ...h, [name]: { checking: true } }))
    try {
      const r = await api.mcpHealth(scope, name, cwd)
      setHealth((h) => ({ ...h, [name]: r }))
    } catch (e) {
      setHealth((h) => ({ ...h, [name]: { ok: false, detail: String(e.message || e) } }))
    }
  }
  async function importPicked() {
    const names = Object.keys(picks).filter((n) => picks[n])
    if (!names.length) { setErr('请勾选要从全局继承的 MCP'); return }
    setErr(''); setOk('')
    try {
      const r = await api.importMcp(cwd, names)
      setOk('已继承到项目(已按本项目路径替换):' + (r.imported || []).join(', ')); setPicks({}); load()
    } catch (e) { setErr(String(e.message || e)) }
  }

  const servers = tab === 'global' ? (data.global || {}) : (data.project || {})
  const names = Object.keys(servers)
  const globalNames = Object.keys(data.global || {})

  return (
    <div className="drawer-backdrop">{/* 不点空白关闭 */}
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>MCP 管理 <span className="sub">全局=可靠源(检测真试跑) · 项目=从全局继承</span></strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>
        <div className="panel-tabs">
          <button className={'ptab' + (tab === 'global' ? ' active' : '')} onClick={() => setTab('global')}>全局 MCP</button>
          {cwd && <button className={'ptab' + (tab === 'project' ? ' active' : '')} onClick={() => setTab('project')}>项目内 MCP</button>}
        </div>
        <div className="drawer-body">
          {err && <div className="banner err">⚠ {err}</div>}
          {ok && <div className="banner" style={{ color: 'var(--ok)' }}>✓ {ok}</div>}

          {tab === 'global' && <p className="sub note">全局是"可靠源":配置可用 <code>${'{projectDir}'}</code> / <code>${'{home}'}</code> 占位,导入项目时按本项目实路径替换。点「检测」会真试跑 server 看能否启动。</p>}

          {tab === 'project' && cwd && (
            <div className="adv" style={{ marginBottom: 10 }}>
              <div className="s-list-head"><span className="sub">从全局继承(勾选 → 导入,自动替换 ${'{projectDir}'})</span></div>
              {globalNames.length === 0 && <p className="sub" style={{ padding: '2px 2px 8px' }}>全局还没有 MCP</p>}
              {globalNames.map((n) => (
                <label className="pick-row" key={n}>
                  <input type="checkbox" checked={!!picks[n]} onChange={(e) => setPicks((p) => ({ ...p, [n]: e.target.checked }))} />
                  <span className="prov-name">{n}</span>
                </label>
              ))}
              {globalNames.length > 0 && <button className="send" style={{ marginTop: 6 }} onClick={importPicked}>导入到项目</button>}
            </div>
          )}

          <div className="field">
            <label>粘贴 MCP server JSON <span className="sub">{'支持 {"mcpServers":{…}} 或 {名:配置};可写 ${projectDir} 占位'}</span></label>
            <textarea className="ta mono" rows={6} value={text} onChange={(e) => setText(e.target.value)}
              placeholder={'{\n  "fs": {"command":"npx","args":["-y","@modelcontextprotocol/server-filesystem","${projectDir}"]}\n}'} />
          </div>
          <div className="row-head">
            <span className="sub">添加到「{tab === 'global' ? '全局' : '项目内'}」· 校验全过才加</span>
            <button className="send" onClick={install} disabled={!text.trim()}>＋ 安装 MCP</button>
          </div>

          <div className="s-list-head"><span className="sub">{tab === 'global' ? '全局 MCP' : '项目内 MCP'}（{names.length}）</span></div>
          {names.length === 0 && <p className="sub" style={{ padding: '2px 2px 8px' }}>无</p>}
          {names.map((n) => {
            const hp = health[n]
            return (
              <div className="prov-row" key={tab + '/' + n}>
                <div className="prov-info">
                  <span className="prov-name">{n}{hp && !hp.checking && <span className={'mcp-badge ' + (hp.ok ? 'ok' : 'bad')} title={hp.detail}>{hp.ok ? '✅ 可用' : '❌ 失败'}</span>}</span>
                  <span className="sub prov-sub">{servers[n].url || servers[n].command || servers[n].type || ''}{hp && hp.checking ? ' · 检测中…' : (hp && hp.detail ? ' · ' + hp.detail : '')}</span>
                </div>
                <button className="ghost" onClick={() => checkHealth(tab, n)} disabled={hp && hp.checking}>检测</button>
                <button className="ghost danger" onClick={() => remove(tab, n)}>删</button>
              </div>
            )
          })}
        </div>
        <div className="drawer-foot">
          <span className="sub">全局写 ~/.claude.json 仅动 mcpServers 子树,保全其它配置。Agent 运行时用项目 .mcp.json。</span>
        </div>
      </aside>
    </div>
  )
}
