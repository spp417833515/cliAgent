import { useEffect, useState } from 'react'
import { api } from './api.js'

// 技能管理器:TAB 切「全局(~/.claude/skills) / 项目内(<cwd>/.claude/skills)」(都是系统默认固定路径)。
// 当前 TAB 即"落点":新建/列表都作用于该 scope。傻瓜式添加(自动建目录+SKILL.md);对话中技能由 CLI 自动加载。
export default function SkillPanel({ cwd, onClose }) {
  const [data, setData] = useState({ global: [], project: [] })
  const [tab, setTab] = useState('global')        // 'global' | 'project'(= scope)
  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState({ name: '', description: '', body: '' })
  const [err, setErr] = useState('')
  const [ok, setOk] = useState('')
  const [repo, setRepo] = useState('')
  const [subdir, setSubdir] = useState('')
  const [syncing, setSyncing] = useState(false)
  const set = (patch) => setForm((f) => ({ ...f, ...patch }))

  function load() {
    api.skills(cwd).then(setData).catch((e) => setErr(String(e.message || e)))
  }
  useEffect(load, [cwd])

  async function save() {
    if (!form.name.trim()) { setErr('请填写技能名'); return }
    setErr('')
    try {
      await api.saveSkill(tab, form.name.trim(), cwd, { description: form.description, body: form.body })
      setForm({ name: '', description: '', body: '' }); setAdding(false); load()
    } catch (e) { setErr(String(e.message || e)) }
  }
  async function remove(scope, name) {
    if (!window.confirm(`删除${scope === 'global' ? '全局' : '项目'}技能「${name}」?`)) return
    setErr('')
    try { await api.deleteSkill(scope, name, cwd); load() } catch (e) { setErr(String(e.message || e)) }
  }
  async function sync() {   // C-iii 单向只读 pull → 全局技能
    if (!repo.trim()) { setErr('请填写 GitHub 仓库地址'); return }
    setErr(''); setOk(''); setSyncing(true)
    try {
      const r = await api.syncSkills(repo.trim(), subdir.trim())
      setOk('已拉取技能:' + (r.pulled || []).join(', ')); load()
    } catch (e) { setErr(String(e.message || e)) } finally { setSyncing(false) }
  }

  const items = tab === 'global' ? (data.global || []) : (data.project || [])

  return (
    <div className="drawer-backdrop">{/* 不点空白关闭:只能按「关闭」 */}
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>技能管理 <span className="sub">对话中自动可用</span></strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>
        <div className="panel-tabs">
          <button className={'ptab' + (tab === 'global' ? ' active' : '')} onClick={() => { setTab('global'); setAdding(false) }}>全局技能</button>
          {cwd && <button className={'ptab' + (tab === 'project' ? ' active' : '')} onClick={() => { setTab('project'); setAdding(false) }}>项目内技能</button>}
        </div>
        <div className="drawer-body">
          {err && <div className="banner err">⚠ {err}</div>}
          {ok && <div className="banner" style={{ color: 'var(--ok)' }}>✓ {ok}</div>}

          {tab === 'global' && (
            <div className="adv" style={{ marginBottom: 10 }}>
              <div className="s-list-head"><span className="sub">从 GitHub 同步(单向只读 pull → 全局技能)</span></div>
              <div className="field"><input className="inp" value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="https://github.com/user/skills-repo.git" /></div>
              <div className="tpl-row">
                <input className="inp" value={subdir} onChange={(e) => setSubdir(e.target.value)} placeholder="子目录(可空,如 skills/)" />
                <button className="send" onClick={sync} disabled={syncing || !repo.trim()}>{syncing ? '拉取中…' : '一键拉取'}</button>
              </div>
            </div>
          )}

          {!adding ? (
            <button className="new-session" onClick={() => { setErr(''); setAdding(true) }}>＋ 新建{tab === 'global' ? '全局' : '项目'}技能</button>
          ) : (
            <div className="adv">
              <div className="field"><label>技能名</label><input className="inp" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="如 代码审查" /></div>
              <div className="field"><label>描述 <span className="sub">何时使用(给模型看)</span></label><input className="inp" value={form.description} onChange={(e) => set({ description: e.target.value })} placeholder="审查代码并给出建议…" /></div>
              <div className="field"><label>正文 <span className="sub">技能指令(SKILL.md 正文,可空)</span></label><textarea className="ta mono" rows={8} value={form.body} onChange={(e) => set({ body: e.target.value })} placeholder="# 技能步骤…" /></div>
              <div className="row-head">
                <button className="ghost" onClick={() => setAdding(false)}>取消</button>
                <button className="send" onClick={save}>保存(自动建目录)</button>
              </div>
            </div>
          )}

          <div className="s-list-head"><span className="sub">{tab === 'global' ? '全局技能' : '项目内技能'}（{items.length}）</span></div>
          {items.length === 0 && <p className="sub" style={{ padding: '2px 2px 8px' }}>无</p>}
          {items.map((s) => (
            <div className="prov-row" key={tab + '/' + s.name}>
              <div className="prov-info">
                <span className="prov-name">{s.name}</span>
                <span className="sub prov-sub">{s.description || '(无描述)'}</span>
              </div>
              <button className="ghost danger" onClick={() => remove(tab, s.name)}>删</button>
            </div>
          ))}
        </div>
        <div className="drawer-foot">
          <span className="sub">技能 = `&lt;root&gt;/&lt;名&gt;/SKILL.md`;保存即傻瓜式自动建目录。</span>
        </div>
      </aside>
    </div>
  )
}
