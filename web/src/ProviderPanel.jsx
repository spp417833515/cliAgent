import { useState } from 'react'

// 提供商管理面板(软件级全局库)。列表 KEY 脱敏;新建/编辑表单;编辑时 KEY 留空 = 保留原值(脱敏值无法回填)。
// 数据流:本组件只收 providers(只读投影)+ 回调 onSave/onDelete(经 App→后端关口);自身不直接 fetch。
const BLANK = { name: '', base_url: '', api_key: '', auth_token: '', model: '', models_text: '' }

export default function ProviderPanel({ providers = [], onSave, onDelete, onReferences, onClose }) {
  const [editing, setEditing] = useState(null)   // null=列表 | 'new' | <provider id>
  const [form, setForm] = useState(BLANK)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const set = (patch) => setForm((f) => ({ ...f, ...patch }))

  function startNew() { setEditing('new'); setForm(BLANK); setErr('') }
  function startEdit(p) {
    setEditing(p.id)
    setForm({ name: p.name || '', base_url: p.base_url || '', api_key: '', auth_token: '',
              model: p.model || '', models_text: (p.models || []).join('\n') })
    setErr('')
  }

  async function save() {
    if (!form.name.trim()) { setErr('请填写名称'); return }
    setBusy(true); setErr('')
    const body = {
      name: form.name.trim(), mode: 'claude',
      base_url: form.base_url.trim(), model: form.model.trim(),
      models: form.models_text.split(/\n+/).map((s) => s.trim()).filter(Boolean),
    }
    if (form.api_key.trim()) body.api_key = form.api_key.trim()       // 留空=保留原 KEY
    if (form.auth_token.trim()) body.auth_token = form.auth_token.trim()
    try {
      await onSave(editing === 'new' ? null : editing, body)
      setEditing(null)
    } catch (e) {
      setErr(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function remove(p) {
    // R2:删前尽力扫真实引用 → 诚实告知(不再谎称"回落 reclaude")。
    let warn = ''
    try {
      const r = onReferences ? await onReferences(p.id) : null
      const refs = r?.refs || []
      if (refs.length) {
        const n = refs.length
        const maybe = r?.complete ? '' : '(可能还有未列出的)'
        warn = `\n\n被 ${n} 处引用${maybe}:删除后这些会话激活时会失效,需改选渠道。`
      } else if (r && r.complete === false) {
        warn = '\n\n未扫到引用(会话集非全,可能仍有未列出的引用)。'
      }
    } catch { /* 预警失败不阻断删除,降级为无 warn */ }
    if (!window.confirm(`删除提供商「${p.name}」?${warn}`)) return
    setErr('')
    try { await onDelete(p.id) } catch (e) { setErr(String(e.message || e)) }
  }

  return (
    <div className="drawer-backdrop">{/* 不点空白关闭:避免设置中途误关,只能按「关闭」 */}
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <strong>提供商库 <span className="sub">软件级 · KEY 脱敏不入仓</span></strong>
          <button className="ghost" onClick={onClose}>关闭</button>
        </div>

        <div className="drawer-body">
          {err && <div className="banner err">⚠ {err}</div>}

          {editing === null ? (
            <>
              <button className="new-session" onClick={startNew}>＋ 新建提供商</button>
              {providers.length === 0 && <p className="sub">还没有自定义提供商。默认用内置 reclaude(零配)。</p>}
              {providers.map((p) => (
                <div className="prov-row" key={p.id}>
                  <div className="prov-info">
                    <span className="prov-name">{p.name}</span>
                    <span className="sub prov-sub">{p.base_url || '(无 base_url)'} · KEY {p.api_key || '(未设)'}</span>
                  </div>
                  <button className="ghost" onClick={() => startEdit(p)}>编辑</button>
                  <button className="ghost danger" onClick={() => remove(p)}>删</button>
                </div>
              ))}
            </>
          ) : (
            <>
              <div className="field">
                <label>名称</label>
                <input className="inp" value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="例如:我的中转渠道" />
              </div>
              <div className="field">
                <label>Base URL</label>
                <input className="inp" value={form.base_url} onChange={(e) => set({ base_url: e.target.value })} placeholder="https://api.example.com" />
              </div>
              <div className="field">
                <label>API Key <span className="sub">{editing === 'new' ? '' : '留空 = 保留原 KEY'}</span></label>
                <input className="inp" type="password" value={form.api_key} onChange={(e) => set({ api_key: e.target.value })} placeholder={editing === 'new' ? 'sk-…' : '••••(留空不改)'} />
              </div>
              <div className="field">
                <label>Auth Token <span className="sub">可选(与 API Key 二选一)</span></label>
                <input className="inp" type="password" value={form.auth_token} onChange={(e) => set({ auth_token: e.target.value })} placeholder={editing === 'new' ? '可选' : '••••(留空不改)'} />
              </div>
              <div className="field">
                <label>默认模型(全名)</label>
                <input className="inp" value={form.model} onChange={(e) => set({ model: e.target.value })} placeholder="claude-opus-4-xxxx" />
              </div>
              <div className="field">
                <label>模型全名列表 <span className="sub">每行一个 → 模型下拉(C-4)</span></label>
                <textarea className="ta mono" rows={4} value={form.models_text} onChange={(e) => set({ models_text: e.target.value })} placeholder={'claude-opus-4-xxxx\nclaude-sonnet-4-yyyy'} />
              </div>
            </>
          )}
        </div>

        <div className="drawer-foot">
          {editing === null ? (
            <span className="sub">提供商定义与 KEY 只住软件级 data/,会话仅存 provider_id 引用。</span>
          ) : (
            <>
              <button className="ghost" onClick={() => setEditing(null)}>返回</button>
              <button className="send" onClick={save} disabled={busy}>{busy ? '保存中…' : '保存'}</button>
            </>
          )}
        </div>
      </aside>
    </div>
  )
}
